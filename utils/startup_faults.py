"""
Process-scoped record of devices that FAILED the Startup Safety Sweep
(test_control/safety_sweep.py) in a mode that lets the application continue
(DEVELOPMENT / VALIDATION -- see config/system_mode.py::ModePolicy.
block_startup_on_sweep_fault).

This is a deliberately SOFT block: it only makes group selection
(utils/group_hardware.py::resolve_group_hardware()) refuse a group whose
SMU / relay matrix / sense matrix is on the list, with a clear message,
before any hardware is touched. It is not a driver-level quarantine -- the
authoritative re-verification still happens every time HardwareManager
connects (a relay that cannot be verified all-off always aborts, in every
mode). Consequently the record can go stale once an operator repairs the
station: restarting the application re-runs the sweep and clears it.

Keys are the config/devices.py names used by the sweep: SMU_ASSIGNMENTS
nicknames and RELAY_MATRIX_CONFIGS names. No hardware imports -- safe to
import from anywhere.
"""

from __future__ import annotations

_FAULTS: dict = {}   # ("SMU"|"RELAY", name) -> reason


def clear() -> None:
    _FAULTS.clear()


def record(kind: str, name: str, reason: str) -> None:
    _FAULTS[(kind, name)] = reason


def faults() -> dict:
    """Copy of {(kind, name): reason}."""
    return dict(_FAULTS)


def blocked_reasons_for_group(group: str) -> list:
    """
    Human-readable reasons `group` must not be used, from the recorded sweep
    faults. Empty list = nothing recorded against this group's SMU, relay
    matrix or sense-routing matrix. A shared relay matrix blocks EVERY group
    on that matrix: a relay that may still be latched closed can parallel
    batteries with any other relay closed on the same matrix.
    """
    if not _FAULTS:
        return []
    from config import devices as dev_cfg

    grp = dev_cfg.BATTERY_GROUPS.get(group)
    if grp is None:
        return []
    reasons = []

    smu = grp.get("smu")
    if ("SMU", smu) in _FAULTS:
        reasons.append(f"SMU {smu}: {_FAULTS[('SMU', smu)]}")

    matrices = []
    if grp.get("relay_matrix"):
        matrices.append(grp["relay_matrix"])
    sense_channel = grp.get("sense_channel")
    if sense_channel is not None:
        sense_matrix = dev_cfg.SENSE_ROUTING.get(sense_channel, {}).get("relay_matrix")
        if sense_matrix:
            matrices.append(sense_matrix)
    for matrix in matrices:
        if ("RELAY", matrix) in _FAULTS:
            reasons.append(f"Relay matrix {matrix}: {_FAULTS[('RELAY', matrix)]}")
    return reasons
