"""
Hardware availability for the operator, derived from configuration and the outcome of the
Startup Safety Sweep -- pure data, no hardware access. The sweep (test_control/safety_sweep.py)
connects only relay matrices and SMUs, so those are the devices with a verified status; DMM and
DAQ are reported as NOT_CHECKED (they are connected when a group's workflow starts).

collect_hardware_availability() is consumed by test_control/session_views.py (screen) and by the
guided session (which groups may be selected). It does not replace the authoritative refusal in
utils/group_hardware.py::resolve_group_hardware().
"""

from __future__ import annotations

from dataclasses import dataclass, field

from config import devices as dev_cfg
from utils import startup_faults

# DeviceAvailability.status
AVAILABLE = "AVAILABLE"            # swept and verified safe
UNREACHABLE = "UNREACHABLE"        # could not be reached, not swept
BLOCKED = "BLOCKED"                # reached but failed safety verification
NOT_CHECKED = "NOT_CHECKED"        # not touched at startup

# GroupAvailability.status
READY = "READY"
NOT_READY = "NOT_READY"


@dataclass
class DeviceAvailability:
    kind: str                      # "Relay matrix" | "SMU" | "DMM" | "DAQ"
    name: str                      # config/devices.py key
    detail: str                    # operator-facing display name
    status: str
    reason: str | None = None


@dataclass
class GroupAvailability:
    group: str
    status: str                    # READY | NOT_READY
    reasons: list = field(default_factory=list)


@dataclass
class HardwareAvailability:
    devices: list = field(default_factory=list)
    groups: list = field(default_factory=list)

    @property
    def ready_groups(self) -> list:
        return [g.group for g in self.groups if g.status == READY]


def _device_status(kind_key, name, not_swept, faults):
    """(status, reason) for a swept device (kind_key 'RELAY' | 'SMU')."""
    fault = faults.get((kind_key, name))
    if fault is not None:
        return BLOCKED, fault
    label = "Relay" if kind_key == "RELAY" else "SMU"
    if f"{label} {name}" in not_swept:
        return UNREACHABLE, "not reachable at startup"
    return AVAILABLE, None


def collect_hardware_availability(startup) -> HardwareAvailability:
    """`startup` is a startup_flow.StartupResult (not_swept / sweep_faults are read from it)."""
    not_swept = list(startup.not_swept)
    faults = dict(startup.sweep_faults)
    result = HardwareAvailability()
    device_status = {}

    relay_configs = getattr(dev_cfg, "RELAY_MATRIX_CONFIGS", dev_cfg.NUMATO_RELAY_MATRIX_CONFIGS)
    for name, cfg in relay_configs.items():
        status, reason = _device_status("RELAY", name, not_swept, faults)
        device_status[("Relay", name)] = (status, reason)
        result.devices.append(DeviceAvailability("Relay matrix", name, dev_cfg.device_display_name(cfg),
                                                 status, reason))
    for name, cfg in dev_cfg.SMU_ASSIGNMENTS.items():
        status, reason = _device_status("SMU", name, not_swept, faults)
        device_status[("SMU", name)] = (status, reason)
        result.devices.append(DeviceAvailability("SMU", name, dev_cfg.device_display_name(cfg), status, reason))
    for kind, configs in (("DMM", dev_cfg.DMM_CONFIGS), ("DAQ", dev_cfg.DAQ_CONFIGS)):
        for name, cfg in configs.items():
            result.devices.append(DeviceAvailability(kind, name, dev_cfg.device_display_name(cfg), NOT_CHECKED,
                                                     "connected when a workflow starts"))

    for group, grp in dev_cfg.BATTERY_GROUPS.items():
        if not grp.get("enabled"):
            continue
        reasons = list(startup_faults.blocked_reasons_for_group(group))
        matrices = [grp["relay_matrix"]] if grp.get("relay_matrix") else []
        sense_channel = grp.get("sense_channel")
        if sense_channel is not None:
            sense_matrix = dev_cfg.SENSE_ROUTING.get(sense_channel, {}).get("relay_matrix")
            if sense_matrix and sense_matrix not in matrices:
                matrices.append(sense_matrix)
        for matrix in matrices:
            if device_status.get(("Relay", matrix), (None,))[0] == UNREACHABLE:
                reasons.append(f"Relay matrix {matrix}: not reachable at startup")
        smu = grp.get("smu")
        if device_status.get(("SMU", smu), (None,))[0] == UNREACHABLE:
            reasons.append(f"SMU {smu}: not reachable at startup")
        result.groups.append(GroupAvailability(group, NOT_READY if reasons else READY, reasons))
    return result
