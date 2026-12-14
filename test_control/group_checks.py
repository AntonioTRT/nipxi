"""
Group-level checks for the guided main.py flow (steps 2 and 3 of: startup sweep ->
battery presence -> NTC -> execute test). Each takes ONLY a group name (selected
once by the caller), resolves its hardware through the shared
utils/group_hardware.resolve_group_hardware() -- which also refuses a group blocked by
the Startup Safety Sweep -- runs the SAME core test.py's workflows use
(test_control/group_scans.py), and returns a render-ready StepResult
(test_control/step_results.py). No prompts, no new hardware code.

Not wired into main.py or test.py yet. The cores still print their own progress and
tables (unchanged console output); the StepResult carries the same data for the
renderers P2 will add.
"""

from __future__ import annotations

from config.settings import Settings
from test_control import step_results as sr
from test_control.group_scans import run_monitor_battery_scan, run_ntc_group_scan
from test_control.ntc_snapshot import ntc_group_snapshot
from test_control.run_summary_report import print_post_run_summary
from test_control.storage_session import (
    hardware_snapshot_fields, open_storage_guarded, start_run_summary_guarded,
)
from utils.group_hardware import resolve_group_hardware

STEP_BATTERY_PRESENCE = "battery_presence"
STEP_NTC_CHECK = "ntc_check"

# Roles each step needs (same defaults/arguments test.py's own workflows use).
PRESENCE_ROLES = ("relay_matrix", "smu", "dmm", "daq")
NTC_ROLES = ("ntc_daq",)


def _resolve(group, roles, step, out):
    """(resolved, blocked StepResult | None). `out(message)` receives the refusal text."""
    messages = []

    def on_fail(message):
        messages.append(message.strip())
        if out is not None:
            out(message)

    resolved = resolve_group_hardware(group, required_roles=roles, on_fail=on_fail)
    if resolved is None:
        return None, sr.StepResult(step=step, group=group, status=sr.BLOCKED,
                                   detail=" ".join(messages) or "group could not be resolved")
    return resolved, None


def run_presence_check(group: str, *, out=print) -> sr.StepResult:
    """
    Step 2 -- Battery Presence Check. Reuses the Monitor Battery Scan core with no monitoring
    dwell (a quick pass: per position, relay closed -> settled DMM reading -> relay opened) and
    classifies each position's reading with battery_diagnostics.classify_battery_presence().
    SMU output is never enabled. rows = [PositionPresence].
    """
    resolved, blocked = _resolve(group, PRESENCE_ROLES, STEP_BATTERY_PRESENCE, out)
    if blocked is not None:
        return blocked
    hw, battery_type, battery_cfg = resolved
    outcome = run_monitor_battery_scan(
        group, hw, battery_type, battery_cfg,
        open_storage=lambda hw_mgr=None: open_storage_guarded(Settings, hw_mgr=hw_mgr, on_fail=print),
        start_run_summary=lambda storage, test_type, **fields: start_run_summary_guarded(
            storage, test_type, on_fail=print, **fields),
        snapshot_fields=hardware_snapshot_fields,
        print_post_run_summary=print_post_run_summary,
        owner="guided:battery_presence",
        dwell_s=0, collect_presence=True, verbose=False,
    )
    return sr.StepResult(step=STEP_BATTERY_PRESENCE, group=group, status=outcome.status,
                         rows=outcome.rows, detail=outcome.detail)


def run_ntc_check(group: str, *, out=print) -> sr.StepResult:
    """
    Step 3 -- NTC Check. Reuses the NTC Group Scan core (DAQ only: no relay, no SMU).
    rows = the dicts from ntc_snapshot.ntc_group_snapshot() (position, presence, temp_c, ...).
    """
    resolved, blocked = _resolve(group, NTC_ROLES, STEP_NTC_CHECK, out)
    if blocked is not None:
        return blocked
    hw, battery_type, _battery_cfg = resolved
    outcome = run_ntc_group_scan(
        group, hw, battery_type,
        snapshot=ntc_group_snapshot,
        open_storage=lambda: open_storage_guarded(Settings, on_fail=print),
        start_run_summary=lambda storage, test_type, **fields: start_run_summary_guarded(
            storage, test_type, on_fail=print, **fields),
        verbose=False,
    )
    return sr.StepResult(step=STEP_NTC_CHECK, group=group, status=outcome.status,
                         rows=outcome.rows, detail=outcome.detail)
