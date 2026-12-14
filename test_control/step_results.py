"""
Data structures returned by the reusable workflow cores/steps (test_control/
group_scans.py, test_control/group_checks.py). Pure data -- no I/O, no
hardware -- so the SAME objects can be rendered by test.py's UI Test (option 14,
with demo data) and by the guided main.py flow, using one set of renderers.

presence_rows_from_measurements() is the single place that turns the stored
Monitor Battery Scan readings into per-position battery presence; the rule
itself stays in test_control/battery_diagnostics.py::classify_battery_presence().
"""

from __future__ import annotations

from dataclasses import dataclass, field

from test_control.battery_diagnostics import classify_battery_presence

# ScanOutcome.status values (plain strings, same convention as StopReason/NTCPresence)
COMPLETED = "COMPLETED"                  # the scan ran to its end
CANCELLED = "CANCELLED"                  # operator stop (Ctrl+C); hardware was made safe
ABORTED = "ABORTED"                      # the scan raised; hardware was made safe
HARDWARE_INIT_FAILED = "HARDWARE_INIT_FAILED"
DEVICE_UNAVAILABLE = "DEVICE_UNAVAILABLE"        # e.g. the NTC DAQ could not connect
STORAGE_UNAVAILABLE = "STORAGE_UNAVAILABLE"
RUN_SUMMARY_REFUSED = "RUN_SUMMARY_REFUSED"
BLOCKED = "BLOCKED"                      # group refused (startup sweep fault, missing role...)
SKIPPED = "SKIPPED"                      # step not executed (limited workflow); `detail` = why


@dataclass
class ScanOutcome:
    """What a group-scan core did. `rows` is workflow-specific (NTC rows are the dicts
    from ntc_snapshot.ntc_group_snapshot(); presence rows are PositionPresence)."""
    status: str
    rows: list = field(default_factory=list)
    detail: str | None = None


@dataclass
class PositionPresence:
    position: int
    relay: int | None
    voltage_v: float | None      # settled DMM reading with the relay closed
    presence: str | None         # BatteryPresence.PRESENT / ABSENT / REVERSED, None if no reading


@dataclass
class StepResult:
    """One step of the guided session (presence check, NTC check...), render-ready."""
    step: str                    # e.g. "battery_presence", "ntc_check"
    group: str
    status: str                  # a ScanOutcome status
    rows: list = field(default_factory=list)
    detail: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == COMPLETED


def presence_rows_from_measurements(measurements) -> list:
    """
    PositionPresence for every position that has a settled CLOSED reading in a Monitor
    Battery Scan run's measurement rows (dicts as returned by DataStorage.get_measurements()),
    in position order. A position whose CLOSED row has no voltage keeps presence=None.
    """
    by_position = {}
    for row in measurements:
        if row.get("test_type") != "monitor_scan" or row.get("phase_detail") != "CLOSED":
            continue
        position = row.get("position_in_group")
        if position is None:
            continue
        by_position[position] = row   # last CLOSED row wins
    rows = []
    for position in sorted(by_position):
        row = by_position[position]
        voltage = row.get("voltage_v")
        rows.append(PositionPresence(
            position=position, relay=row.get("relay"), voltage_v=voltage,
            presence=classify_battery_presence(voltage) if voltage is not None else None,
        ))
    return rows


# SessionSummary.outcome values (guided main.py session)
SESSION_COMPLETED = "COMPLETED"
SESSION_COMPLETED_WITH_WARNINGS = "COMPLETED_WITH_WARNINGS"
SESSION_FAILED = "FAILED"
SESSION_CANCELLED = "CANCELLED"


@dataclass
class SessionSummary:
    """Everything the final Session Summary screen shows. A step that did not run is None."""
    outcome: str = SESSION_FAILED
    reason: str | None = None        # why the session stopped early (FAILED / CANCELLED)
    startup: object | None = None    # startup_flow.StartupResult
    group: str | None = None
    presence: StepResult | None = None
    ntc: StepResult | None = None
    executed: bool = False           # step 4 (Execute Test) -- always False until implemented
    warnings: list = field(default_factory=list)
