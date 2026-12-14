"""
Startup Safety Sweep -- see docs/architecture.md "Startup Safety Sweep".

Connects, force-safes, verifies, and disconnects EVERY configured SMU
(config/devices.py::SMU_ASSIGNMENTS) and EVERY configured Numato relay
matrix (config/devices.py::NUMATO_RELAY_MATRIX_CONFIGS) -- broader than
HardwareManager.connect_all(), which only ever connects the ONE SMU/relay
pair resolved for whichever group is about to run. Called once, from
test.py::main(), before the Main Menu is ever shown.

Uses the SAME safety-fault reporting/display/acknowledgement primitives
(utils/safety_fault.py) that HardwareManager.disconnect_all()'s
Post-Workflow Safety Sweep escalation uses -- one shared implementation of
"what happens when a device that responded could not be verified safe",
reused by both entry points rather than duplicated.

A device that is simply MISSING/unreachable is tolerated in every mode
(logged at the mode's hardware_failure_log_level, sweep continues) -- this
is what lets a hardware-free laptop or CI run this sweep and see it no-op.

A device that DID connect and failed its safety verification is always
REPORTED (persisted, SAFETY FAULT screen, operator acknowledgement), and
the sweep always continues to the remaining devices -- relays are swept
FIRST so that batteries are isolated before an SMU that cannot be verified
off is dealt with. What happens afterwards depends on
ModePolicy.block_startup_on_sweep_fault (config/system_mode.py):

    PRODUCTION              raise SafetyFaultBlocked (hard stop), after every
                            device was swept and every fault acknowledged.
    DEVELOPMENT/VALIDATION  record each fault in utils/startup_faults.py and
                            return normally; the application continues and
                            group selection refuses any group whose SMU /
                            relay matrix / sense matrix is on that list.
"""

from __future__ import annotations

import logging

from config import devices as dev_cfg
from config.settings import Settings
from config.system_mode import get_mode_policy
from hardware.relay_factory import RelayFactory
from hardware.smu import SMU
from utils import startup_faults
from utils.safety_fault import acknowledge_safety_fault, display_safety_fault_screen, report_safety_fault

_log = logging.getLogger("nipxi.safety_sweep")


class SafetyFaultBlocked(Exception):
    """
    Raised by run_startup_safety_sweep() -- only when the active mode's
    ModePolicy.block_startup_on_sweep_fault is True (PRODUCTION) -- after
    EVERY configured device was swept and every fault was acknowledged by
    the operator. test.py::main() treats this as fatal and never shows the
    Main Menu.
    """


def _report_fault(settings, *, reason, source_method, name, device_type, smu_state, relay_state):
    """Persist + display + acknowledge one sweep fault. Never raises: a dead
    console or a failing log writer must not stop the sweep of the
    remaining devices."""
    try:
        fault_id = report_safety_fault(
            reason=reason, source_method=source_method, context="startup_sweep",
            device_name=name, device_type=device_type, settings=settings,
        )
        display_safety_fault_screen(smu_state=smu_state, relay_state=relay_state, reason=reason)
        acknowledge_safety_fault(fault_id=fault_id, settings=settings)
    except Exception as e:
        _log.critical("Startup safety sweep: could not report/acknowledge fault (%s): %s", reason, e)


def run_startup_safety_sweep(settings=Settings, *, smu_assignments=None, relay_matrix_configs=None,
                              smu_factory=SMU, relay_factory_create=None) -> list:
    """
    Sweeps every configured relay matrix, then every configured SMU (see
    module docstring for why relays come first), and returns the list of
    devices ("SMU <name>"/"Relay <name>") that could NOT be reached and so
    were not swept -- empty when every configured device was swept -- so a
    caller can report a clean sweep differently from a partial one.

    A device that connected but failed verification is recorded in
    utils/startup_faults.py (cleared at the start of every sweep; see
    startup_faults.faults()) and reported to the operator. Whether that
    stops the application is mode policy: raises SafetyFaultBlocked at the
    END of the sweep in PRODUCTION, returns normally otherwise.

    `smu_assignments`/`relay_matrix_configs`/`smu_factory`/
    `relay_factory_create` default to the real config/devices.py globals
    and hardware/smu.py::SMU / hardware/relay_factory.py::RelayFactory.create
    but accept overrides -- matching this codebase's established
    testability convention (see hardware/sense_router.py::
    ConfigDrivenSenseRouter.__init__()'s identical pattern) -- so this
    sweep can be exercised against synthetic devices in tests without
    touching real config or real hardware.
    """
    if smu_assignments is None:
        smu_assignments = dev_cfg.SMU_ASSIGNMENTS
    if relay_matrix_configs is None:
        relay_matrix_configs = getattr(dev_cfg, "RELAY_MATRIX_CONFIGS", dev_cfg.NUMATO_RELAY_MATRIX_CONFIGS)
    if relay_factory_create is None:
        relay_factory_create = RelayFactory.create

    mode_policy = get_mode_policy(settings)
    level = mode_policy.hardware_failure_log_level
    unavailable = []
    fault_reasons = []
    startup_faults.clear()

    for name, cfg in relay_matrix_configs.items():
        relay = relay_factory_create(cfg)
        try:
            relay.connect()
        except Exception as e:
            _log.log(
                level, "Startup safety sweep: Relay %s not available (%s mode, sweep "
                "continues): %s", name, mode_policy.mode.value, e,
            )
            unavailable.append(f"Relay {name}")
            continue
        try:
            try:
                relay.open_all()
            except Exception as e:
                fault_reason = f"startup_sweep: Relay {name}: open_all()/verify failed -- {e}"
                fault_reasons.append(fault_reason)
                startup_faults.record("RELAY", name, fault_reason)
                _report_fault(settings, reason=fault_reason, source_method="open_all", name=name,
                              device_type="RELAY", smu_state="UNKNOWN", relay_state="UNVERIFIED")
        finally:
            try:
                relay.disconnect()
            except Exception:
                pass

    for name, cfg in smu_assignments.items():
        smu = smu_factory(cfg)
        try:
            smu.connect()
        except Exception as e:
            _log.log(
                level, "Startup safety sweep: SMU %s not available (%s mode, sweep "
                "continues): %s", name, mode_policy.mode.value, e,
            )
            unavailable.append(f"SMU {name}")
            continue
        try:
            if not smu.emergency_output_off("startup safety sweep"):
                fault_reason = f"startup_sweep: SMU {name}: output could not be verified OFF."
                fault_reasons.append(fault_reason)
                startup_faults.record("SMU", name, fault_reason)
                _report_fault(settings, reason=fault_reason, source_method="emergency_output_off",
                              name=name, device_type="SMU", smu_state="UNKNOWN", relay_state="UNKNOWN")
        finally:
            # NOTE: unlike HardwareManager.disconnect_all(), the sweep closes the session even
            # when output could not be verified OFF -- it has no manager to keep it under
            # control, and the process-exit nets cannot reach a session it does not hold.
            try:
                smu.disconnect()
            except Exception:
                pass

    if fault_reasons and mode_policy.block_startup_on_sweep_fault:
        raise SafetyFaultBlocked("; ".join(fault_reasons))

    if fault_reasons:
        _log.error(
            "Startup safety sweep: %d device(s) failed verification and are BLOCKED from use "
            "(%s mode continues): %s", len(fault_reasons), mode_policy.mode.value, "; ".join(fault_reasons),
        )
    _log.info("Startup safety sweep complete.")
    return unavailable
