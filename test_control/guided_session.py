"""
Guided operator workflow behind main.py (main.py only parses arguments, sets up logging and
calls run_guided_session()). Orchestration only -- every step is a shared implementation also
usable from test.py:

    Startup Safety Sweep -> Hardware Availability Summary -> ENTER -> select group (once)
    -> Battery Presence Check -> NTC Check -> Execute Test (placeholder) -> Session Summary

Operator output goes through `out` (print) as screens; everything diagnostic goes to the log
file (main.py configures logging without a console handler). The legacy TestExecutor path
(test_control/test_executor.py) is NOT used here.

Exit codes: 0 completed, 1 failed/blocked, 2 completed with warnings, 3 cancelled by operator.
"""

from __future__ import annotations

import logging

from config.settings import Settings
from config.system_mode import get_mode_policy
from test_control import step_results as sr
from test_control.group_checks import run_ntc_check, run_presence_check
from test_control.hardware_availability import collect_hardware_availability
from test_control.operator_prompts import acknowledge, select_battery_group, select_group_with_hardware_summary
from test_control.preflight import collect_preflight
from test_control.scan_views import presence_counts, render_ntc_summary, render_presence_summary, ntc_counts
from test_control.session_views import (
    render_execute_placeholder, render_hardware_availability, render_session_banner,
    render_session_summary, render_startup_summary,
)
from test_control.startup_flow import StartupResult, run_startup
from utils.group_hardware import resolve_group_hardware

_log = logging.getLogger("nipxi.guided_session")

EXIT_COMPLETED = 0
EXIT_FAILED = 1
EXIT_WARNINGS = 2
EXIT_CANCELLED = 3

_EXIT_CODES = {
    sr.SESSION_COMPLETED: EXIT_COMPLETED,
    sr.SESSION_FAILED: EXIT_FAILED,
    sr.SESSION_COMPLETED_WITH_WARNINGS: EXIT_WARNINGS,
    sr.SESSION_CANCELLED: EXIT_CANCELLED,
}

MAX_GROUP_ATTEMPTS = 3

LEGACY_CHANNELS_NOTICE = ("The --channels option belongs to the legacy execution path and is not "
                          "currently used by the guided workflow.")


def run_guided_session(*, dry_run=False, show_topology=False, legacy_channels=None,
                       out=None, input_fn=None, startup_fn=None, presence_fn=None, ntc_fn=None) -> int:
    """
    Runs the guided workflow and returns the process exit code. `out`/`input_fn` default to
    print/input, resolved at call time; `startup_fn() -> StartupResult`, `presence_fn(group)` and
    `ntc_fn(group)` (-> StepResult) default to the shared implementations and exist for tests.
    """
    out = out if out is not None else print
    _log.info("NIPXI %s starting (guided workflow).", Settings.VERSION)

    if legacy_channels:
        out(LEGACY_CHANNELS_NOTICE)
        _log.warning("--channels %s ignored: %s", legacy_channels, LEGACY_CHANNELS_NOTICE)

    # Read-only report: no hardware, no validation, no test (orchestration/reporting.py).
    if show_topology:
        from orchestration.reporting import full_report
        out(full_report())
        return EXIT_COMPLETED

    if dry_run:
        return _dry_run(out)

    summary = sr.SessionSummary()
    try:
        _run_workflow(summary, out, input_fn,
                      startup_fn or _default_startup,
                      presence_fn or (lambda group: run_presence_check(group, out=out)),
                      ntc_fn or (lambda group: run_ntc_check(group, out=out)))
    except (KeyboardInterrupt, EOFError):
        summary.outcome = sr.SESSION_CANCELLED
        summary.reason = "interrupted by the operator"
        out("\nSession interrupted by the operator.")
    except Exception as e:
        _log.error("Unexpected error in guided session: %s", e, exc_info=True)
        summary.outcome = sr.SESSION_FAILED
        summary.reason = f"unexpected error: {e} (details in the log file)"
    _log.info("Guided session finished: %s (%s)", summary.outcome, summary.reason or "-")
    render_session_summary(summary, out)
    return _EXIT_CODES[summary.outcome]


def _default_startup() -> StartupResult:
    # Silent preflight + silent run_startup: the screens are rendered from the StartupResult.
    # (Safety-fault screens raised by the sweep itself are still shown to the operator.)
    return run_startup(preflight_fn=collect_preflight, banner=False, out=lambda *args: None)


def _dry_run(out) -> int:
    results, ok = collect_preflight()
    render_startup_summary(StartupResult(ok=ok, stage="dry_run" if ok else "configuration",
                                         config_results=results), out)
    if ok:
        out("\nDry run: configuration is valid. No hardware was contacted.")
        return EXIT_COMPLETED
    return EXIT_FAILED


def _fail(summary, reason):
    summary.outcome = sr.SESSION_FAILED
    summary.reason = reason


def _step_stopped(summary, step, label) -> bool:
    """True (and the summary is set) when `step` did not complete."""
    if step.ok:
        return False
    if step.status == sr.CANCELLED:
        summary.outcome = sr.SESSION_CANCELLED
        summary.reason = f"{label} stopped by the operator"
    else:
        _fail(summary, f"{label} did not complete: {step.status}" + (f" -- {step.detail}" if step.detail else ""))
    return True


def _limited_workflow(summary, reason, out, input_fn) -> None:
    """No group is ready and the mode allows it (ModePolicy.allow_limited_workflow): after an
    acknowledgement, the hardware steps are shown as SKIPPED with the reason (real states only, no
    demo data), Execute Test as NOT EXECUTED, and the session ends as completed with warnings."""
    out()
    out("LIMITED WORKFLOW: no group is ready -- hardware steps will not run.")
    out()
    acknowledge("Press ENTER to continue... ", input_fn=input_fn)
    _log.warning("Limited workflow: %s", reason)
    summary.presence = sr.StepResult("battery_presence", "", sr.SKIPPED, detail=reason)
    summary.ntc = sr.StepResult("ntc_check", "", sr.SKIPPED, detail=reason)
    render_presence_summary(summary.presence, out)
    render_ntc_summary(summary.ntc, out)
    render_execute_placeholder(out, reason=reason)
    summary.warnings.append(f"limited workflow: {reason}; no hardware step was executed")
    summary.outcome = sr.SESSION_COMPLETED_WITH_WARNINGS


def _select_group(availability, out, input_fn):
    """The single group selection of the session: group prompt + Hardware Summary confirmation,
    at most MAX_GROUP_ATTEMPTS times. Returns the group or None."""
    ready = set(availability.ready_groups)

    def select_group():
        group = select_battery_group(input_fn=input_fn, out=out)
        if group is not None and group not in ready:
            reasons = next((g.reasons for g in availability.groups if g.group == group), [])
            out(f"Group {group} is not ready -- {'; '.join(reasons) or 'not available'}.")
            return None
        return group

    def resolve(group, required_roles):
        return resolve_group_hardware(group, required_roles=required_roles, on_fail=out)

    for _ in range(MAX_GROUP_ATTEMPTS):
        selected = select_group_with_hardware_summary(
            select_group=select_group, resolve=resolve, input_fn=input_fn, out=out)
        if selected is not None:
            return selected[0]
    return None


def _run_workflow(summary, out, input_fn, startup_fn, presence_fn, ntc_fn) -> None:
    mode = get_mode_policy(Settings)
    _log.info("System mode: %s -- %s", mode.mode.value, mode.description)
    render_session_banner(Settings.PROJECT_NAME, Settings.VERSION, mode.mode.value, out)

    # 1. Startup Safety Sweep (global, independent of any group)
    out("\nRunning pre-flight validation and the Startup Safety Sweep -- this can take a moment...")
    startup = startup_fn()
    summary.startup = startup
    render_startup_summary(startup, out)
    if not startup.ok:
        _fail(summary, "pre-flight configuration validation failed" if startup.stage == "configuration"
              else "startup blocked by the safety sweep")
        return

    # 2-3. Hardware availability, acknowledgement
    availability = collect_hardware_availability(startup)
    render_hardware_availability(availability, out)
    if not availability.ready_groups:
        reason = "no battery group is ready (hardware unreachable or blocked)"
        if mode.allow_limited_workflow:
            _limited_workflow(summary, reason, out, input_fn)
        else:
            _fail(summary, reason)
        return
    out()
    acknowledge("Press ENTER to continue... ", input_fn=input_fn)

    # 4. Group (selected once for the whole session)
    group = _select_group(availability, out, input_fn)
    if group is None:
        _fail(summary, "no battery group was selected")
        return
    summary.group = group
    _log.info("Group selected: %s", group)

    # 5. Battery Presence Check
    out(f"\nRunning Battery Presence Check on group {group}...")
    presence = presence_fn(group)
    summary.presence = presence
    render_presence_summary(presence, out)
    if _step_stopped(summary, presence, "Battery Presence Check"):
        return
    counts = presence_counts(presence.rows)
    if counts["present"] == 0:
        _fail(summary, f"no battery detected in group {group}")
        return
    if counts["reversed"]:
        summary.warnings.append(f"{counts['reversed']} position(s) with REVERSED polarity -- "
                                f"check the batteries before any test")
    if counts["no_reading"]:
        summary.warnings.append(f"{counts['no_reading']} position(s) without a voltage reading")

    # 6. NTC Check -- a scan that does not complete stops the session (sensors in fault are a warning)
    out(f"\nRunning NTC Check on group {group}...")
    ntc = ntc_fn(group)
    summary.ntc = ntc
    render_ntc_summary(ntc, out)
    if _step_stopped(summary, ntc, "NTC Check"):
        return
    if ntc_counts(ntc.rows)["fault"]:
        summary.warnings.append(f"{ntc_counts(ntc.rows)['fault']} NTC sensor(s) in fault")

    # 7. Execute Test -- placeholder only
    render_execute_placeholder(out)
    summary.outcome = sr.SESSION_COMPLETED_WITH_WARNINGS if summary.warnings else sr.SESSION_COMPLETED
