"""
Session-level console screens of the guided operator workflow (main.py): banner, Startup Safety
Summary, Hardware Availability Summary, Execute Test placeholder and Session Summary. Data in,
text out -- no hardware, no prompts. The step screens (battery presence, NTC) are in
test_control/scan_views.py. Operator screens use `out` (print); diagnostics go to the log file.
"""

from test_control import hardware_availability as ha
from test_control import step_results as sr
from test_control.check_result import Status
from test_control.preflight import PREFLIGHT_LABELS
from test_control.scan_views import ntc_counts, presence_counts
from utils import menu_status as _menu_status


def render_session_banner(project, version, mode, out=print) -> None:
    out()
    out("=" * 60)
    out(f"  {project}  v{version}")
    out("  Operator Workflow")
    out(f"  System mode: {mode}")
    out("=" * 60)


def _section(title, out):
    out()
    out("-" * 60)
    out(title)
    out("-" * 60)


def render_startup_summary(startup, out=print) -> None:
    """Startup Safety Summary from a startup_flow.StartupResult."""
    _section("Startup Safety Summary", out)

    by_module = {}
    for r in startup.config_results:
        by_module.setdefault(r.module, []).append(r)
    for module, results in by_module.items():
        failures = [r for r in results if r.status == Status.FAIL]
        warnings = [r for r in results if r.status == Status.WARNING]
        if failures:
            word, style = "FAIL", _menu_status.FAILED
        elif warnings:
            word, style = "WARNING", _menu_status.PARTIAL
        else:
            word, style = "OK", _menu_status.VERIFIED
        out(_menu_status.status_line(PREFLIGHT_LABELS.get(module, module), word, style))
        for r in failures + warnings:
            tag = "FAIL" if r.status == Status.FAIL else "WARN"
            out(f"    [{tag}] {r.device}: {r.details.splitlines()[0] if r.details else ''}")

    label = "Startup safety sweep"
    if startup.stage == "configuration":
        out(_menu_status.status_line(label, "NOT RUN", _menu_status.FAILED))
        out("  Configuration has FAIL errors. Fix config/ files and restart.")
    elif startup.stage == "dry_run":
        out(_menu_status.status_line(label, "NOT RUN (dry run)", _menu_status.PARTIAL))
    elif startup.stage == "safety_sweep":
        out(_menu_status.status_line(label, "BLOCKED", _menu_status.FAILED))
        out(f"  Startup blocked -- {startup.blocked_reason}")
    elif startup.sweep_faults:
        out(_menu_status.status_line(label, "FAULT", _menu_status.FAILED))
        for (kind, name), reason in startup.sweep_faults.items():
            out(f"    BLOCKED: {kind} {name} -- {reason}")
        out("    Groups using this hardware are refused until the fault is resolved and the")
        out("    application is restarted.")
        if startup.not_swept:
            out(f"    Also not reachable, not swept: {', '.join(startup.not_swept)}")
    elif startup.not_swept:
        out(_menu_status.status_line(label, "PARTIAL", _menu_status.PARTIAL))
        out(f"    Not reachable, not swept: {', '.join(startup.not_swept)}")
    else:
        out(_menu_status.status_line(label, "OK", _menu_status.VERIFIED))


_DEVICE_STYLE = {
    ha.AVAILABLE: _menu_status.VERIFIED,
    ha.UNREACHABLE: _menu_status.PARTIAL,
    ha.BLOCKED: _menu_status.FAILED,
    ha.NOT_CHECKED: None,
}
_DEVICE_WORD = {
    ha.AVAILABLE: "AVAILABLE",
    ha.UNREACHABLE: "UNREACHABLE",
    ha.BLOCKED: "BLOCKED",
    ha.NOT_CHECKED: "NOT CHECKED",
}


def render_hardware_availability(availability, out=print) -> None:
    """Hardware Availability Summary from hardware_availability.HardwareAvailability."""
    _section("Hardware Availability Summary", out)
    for d in availability.devices:
        word = _menu_status.style(_DEVICE_WORD[d.status], _DEVICE_STYLE[d.status])
        out(f"  {d.kind:<13}{d.name:<22}{word}")
        if d.reason and d.status in (ha.BLOCKED, ha.UNREACHABLE):
            out(f"                {d.reason}")
    out()
    out("Battery groups:")
    if not availability.groups:
        out("  (no group is enabled in config/devices.py)")
    for g in availability.groups:
        if g.status == ha.READY:
            out(_menu_status.status_line(f"Group {g.group}", "READY", _menu_status.VERIFIED))
        else:
            out(_menu_status.status_line(f"Group {g.group}", "NOT READY", _menu_status.FAILED))
            for reason in g.reasons:
                out(f"    {reason}")
    out()
    out("Relay matrices and SMUs are checked by the startup sweep; DMM and DAQ are connected")
    out("when a workflow starts.")


def render_execute_placeholder(out=print, reason=None) -> None:
    """`reason` (why the step did not run) is shown when the session is a limited workflow."""
    _section("Execute Test", out)
    out(_menu_status.status_line("Execute Test", "NOT EXECUTED", _menu_status.PARTIAL))
    out("  Not yet available in the guided workflow.")
    if reason:
        out(f"  Reason: {reason}")
    out("  No test was run: nothing was charged or discharged.")


_OUTCOME_STYLE = {
    sr.SESSION_COMPLETED: ("COMPLETED", _menu_status.VERIFIED),
    sr.SESSION_COMPLETED_WITH_WARNINGS: ("COMPLETED WITH WARNINGS", _menu_status.PARTIAL),
    sr.SESSION_FAILED: ("FAILED", _menu_status.FAILED),
    sr.SESSION_CANCELLED: ("CANCELLED", _menu_status.PARTIAL),
}


def _startup_line(startup):
    if startup is None:
        return "NOT RUN", _menu_status.FAILED
    if not startup.ok:
        return "FAILED", _menu_status.FAILED
    if startup.sweep_faults:
        return "FAULT", _menu_status.FAILED
    if startup.not_swept:
        return "PARTIAL", _menu_status.PARTIAL
    return "OK", _menu_status.VERIFIED


def _step_line(step, summarize):
    if step is None:
        return "NOT RUN", None
    if step.status == sr.COMPLETED:
        return summarize(step.rows), _menu_status.VERIFIED
    if step.status == sr.CANCELLED:
        return "CANCELLED", _menu_status.PARTIAL
    if step.status == sr.SKIPPED:
        return "SKIPPED", _menu_status.PARTIAL
    return f"FAILED ({step.status})", _menu_status.FAILED


def _presence_text(rows):
    c = presence_counts(rows)
    return f"OK -- {c['present']} present, {c['absent']} absent, {c['reversed']} reversed"


def _ntc_text(rows):
    c = ntc_counts(rows)
    return f"OK -- {c['present']} present, {c['absent']} absent, {c['fault']} fault"


_W = 21   # label column of the Session Summary


def render_session_summary(summary, out=print) -> None:
    """Session Summary from a step_results.SessionSummary."""
    _section("Session Summary", out)
    word, style = _startup_line(summary.startup)
    out(_menu_status.status_line("Startup safety sweep".ljust(_W), word, style))
    out(f"  {'Group'.ljust(_W)}: {summary.group or 'not selected'}")
    word, style = _step_line(summary.presence, _presence_text)
    out(_menu_status.status_line("Battery presence".ljust(_W), word, style))
    word, style = _step_line(summary.ntc, _ntc_text)
    out(_menu_status.status_line("NTC check".ljust(_W), word, style))
    out(_menu_status.status_line("Execute test".ljust(_W), "NOT EXECUTED (placeholder)", None))
    for warning in summary.warnings:
        out(f"  Warning: {warning}")
    if summary.reason:
        out(f"  Reason: {summary.reason}")
    word, style = _OUTCOME_STYLE[summary.outcome]
    out()
    out(_menu_status.status_line("Session", word, style, indent=""))
    out("-" * 60)
