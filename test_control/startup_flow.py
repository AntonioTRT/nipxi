"""
Startup flow shared by every operator entry point (test.py today, the guided
main.py later): banner, termination handlers, pre-flight configuration/device
validation, and the Startup Safety Sweep -- in that order, with the exact
console output test.py::main() always printed.

Moved verbatim from test.py::main() (P0 extraction, no behavior change). It
never exits the process: it returns a StartupResult and the caller decides
(test.py::main() calls sys.exit(1) when `ok` is False, exactly as before).
Hardware is only touched by the sweep (test_control/safety_sweep.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from config.settings import Settings
from utils import menu_status as _menu_status


@dataclass
class StartupResult:
    #: False -> the caller must stop (test.py exits 1). Reasons: configuration FAIL, or a
    #: failed sweep in a mode whose policy is a hard stop (PRODUCTION).
    ok: bool
    #: "configuration" or "safety_sweep" when ok is False, else None.
    stage: str | None = None
    #: Text of SafetyFaultBlocked when stage == "safety_sweep".
    blocked_reason: str | None = None
    config_results: list = field(default_factory=list)
    #: Devices ("SMU <name>"/"Relay <name>") that could not be reached and were not swept.
    not_swept: list = field(default_factory=list)
    #: {(kind, name): reason} of devices that FAILED verification and are blocked from use
    #: (DEVELOPMENT/VALIDATION only; see utils/startup_faults.py).
    sweep_faults: dict = field(default_factory=dict)


def run_startup(*, preflight_fn=None, sweep_fn=None, banner: bool = True, out=print) -> StartupResult:
    """
    `preflight_fn() -> (results, ok)` defaults to test_control/preflight.py's
    config + device validation; test.py passes its own preflight_check() so the
    functions tests patch there stay the patch points. `sweep_fn` defaults to
    test_control/safety_sweep.py::run_startup_safety_sweep. `out` receives every
    line that is printed (default print).
    """
    if banner:
        out()
        out("=" * 60)
        out(f"  {Settings.PROJECT_NAME}  v{Settings.VERSION}")
        out("  Test Framework")
        out("=" * 60)

    # SIGTERM / Ctrl+Break / console close / logoff / shutdown -> cooperative
    # cancel, then forced hardware safing (utils/termination.py). Ctrl+C keeps
    # its per-operation handlers.
    from utils.termination import install_termination_handlers
    install_termination_handlers()

    if preflight_fn is None:
        from test_control.preflight import config_validation_results, device_validation_results, run_preflight

        def preflight_fn():
            return run_preflight(config_validation_results() + device_validation_results())

    out("\n[Pre-flight: Configuration Validation]")
    config_results, config_ok = preflight_fn()

    if not config_ok:
        out(_menu_status.style("\n  Configuration has FAIL errors.", _menu_status.FAILED))
        out("  Fix config/ files before running hardware tests.")
        return StartupResult(ok=False, stage="configuration", config_results=config_results)

    out("\n[Pre-flight: Startup Safety Sweep]")
    from test_control.safety_sweep import SafetyFaultBlocked, run_startup_safety_sweep
    if sweep_fn is None:
        sweep_fn = run_startup_safety_sweep
    try:
        not_swept = sweep_fn() or []
    except SafetyFaultBlocked as e:
        out(_menu_status.status_line("Startup safety sweep", "FAIL", _menu_status.FAILED))
        out(_menu_status.style(f"\n  Startup blocked -- {e}", _menu_status.FAILED))
        return StartupResult(ok=False, stage="safety_sweep", blocked_reason=str(e),
                             config_results=config_results)

    from utils import startup_faults as _startup_faults
    sweep_faults = _startup_faults.faults()
    if sweep_faults:
        # Only reachable in DEVELOPMENT/VALIDATION (PRODUCTION raised above): the operator
        # already acknowledged each SAFETY FAULT screen; the hardware stays refused.
        out(_menu_status.status_line("Startup safety sweep", "FAULT", _menu_status.FAILED))
        for (kind, dev_name), reason in sweep_faults.items():
            out(f"    BLOCKED: {kind} {dev_name} -- {reason}")
        out("    Groups using this hardware are refused until the fault is resolved and the")
        out("    application is restarted. Everything else remains available.")
        if not_swept:
            out(f"    Also not available, not swept: {', '.join(not_swept)}")
    elif not_swept:
        out(_menu_status.status_line("Startup safety sweep", "PARTIAL", _menu_status.PARTIAL))
        out(f"    Not available, not swept: {', '.join(not_swept)}")
    else:
        out(_menu_status.status_line("Startup safety sweep", "OK", _menu_status.VERIFIED))

    return StartupResult(ok=True, config_results=config_results, not_swept=list(not_swept),
                         sweep_faults=sweep_faults)
