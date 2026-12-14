"""
Console renderers for workflow results -- data in, text out, no hardware. Shared by
test.py's workflows and (in P2) its UI Test demos and the guided main.py flow, so a
screen is evaluated and used with the SAME code.

render_ntc_scan_table() is test.py's original NTC Group Scan table, moved verbatim.
render_presence_summary()/render_ntc_summary() render a guided-flow StepResult
(test_control/step_results.py) -- same data the UI Test demos will feed them.
"""

from hardware.temperature import NTCPresence
from test_control import step_results as sr
from test_control.battery_diagnostics import BatteryPresence
from utils import menu_status as _menu_status


def render_ntc_scan_table(rows, group, out=print) -> None:
    out()
    out("=" * 60)
    out(f"NTC Group Scan -- Group {group}")
    out("=" * 60)
    out(f"{'Position':<10}{'Present':<10}{'Temperature'}")
    out("-" * 40)
    for row in rows:
        if row["presence"] == NTCPresence.PRESENT:
            present_label = "YES"
        elif row["presence"] == NTCPresence.ABSENT:
            present_label = "NO"
        else:
            present_label = "FAULT"
        temp_c = row["temp_c"]
        temp_label = f"{temp_c:.1f} C" if temp_c is not None else "N/A"
        out(f"{row['position']:<10}{present_label:<10}{temp_label}")
    out("=" * 60)


def _step_state(step):
    """(word, menu_status style) for a StepResult."""
    if step.status == sr.COMPLETED:
        return "OK", _menu_status.VERIFIED
    if step.status == sr.CANCELLED:
        return "CANCELLED", _menu_status.PARTIAL
    if step.status == sr.SKIPPED:
        return "SKIPPED", _menu_status.PARTIAL
    return "FAILED", _menu_status.FAILED


def _step_header(title, step, out):
    out()
    out("=" * 60)
    out(f"{title} -- Group {step.group}" if step.group else title)
    out("=" * 60)


def _step_footer(step, out):
    word, style = _step_state(step)
    out(_menu_status.status_line("Result", word, style, indent=""))
    if step.status != sr.COMPLETED:
        out(f"  Status: {step.status}" + (f" -- {step.detail}" if step.detail else ""))
    out("=" * 60)


_PRESENCE_LABELS = {
    BatteryPresence.PRESENT: ("PRESENT", _menu_status.VERIFIED),
    BatteryPresence.ABSENT: ("ABSENT", None),
    BatteryPresence.REVERSED: ("REVERSED", _menu_status.FAILED),
    None: ("NO READING", _menu_status.PARTIAL),
}


def presence_counts(rows) -> dict:
    """{'present', 'absent', 'reversed', 'no_reading'} over PositionPresence rows."""
    return {
        "present": sum(1 for r in rows if r.presence == BatteryPresence.PRESENT),
        "absent": sum(1 for r in rows if r.presence == BatteryPresence.ABSENT),
        "reversed": sum(1 for r in rows if r.presence == BatteryPresence.REVERSED),
        "no_reading": sum(1 for r in rows if r.presence is None),
    }


def render_presence_summary(step, out=print) -> None:
    """Battery Presence Check screen from a StepResult whose rows are PositionPresence."""
    _step_header("Battery Presence Check", step, out)
    if step.rows:
        out(f"{'Position':<10}{'Relay':<8}{'Voltage':<12}{'Battery'}")
        out("-" * 40)
        for row in step.rows:
            word, style = _PRESENCE_LABELS.get(row.presence, _PRESENCE_LABELS[None])
            volts = f"{row.voltage_v:.3f} V" if row.voltage_v is not None else "N/A"
            relay = "-" if row.relay is None else str(row.relay)
            out(f"{row.position:<10}{relay:<8}{volts:<12}{_menu_status.style(word, style)}")
        out("-" * 40)
        c = presence_counts(step.rows)
        out(f"Present: {c['present']}   Absent: {c['absent']}   "
            f"Reversed: {c['reversed']}   No reading: {c['no_reading']}")
    _step_footer(step, out)


def ntc_counts(rows) -> dict:
    """{'present', 'absent', 'fault'} over NTC snapshot rows (dicts with a 'presence' key)."""
    return {
        "present": sum(1 for r in rows if r["presence"] == NTCPresence.PRESENT),
        "absent": sum(1 for r in rows if r["presence"] == NTCPresence.ABSENT),
        "fault": sum(1 for r in rows if r["presence"] not in (NTCPresence.PRESENT, NTCPresence.ABSENT)),
    }


def render_ntc_summary(step, out=print) -> None:
    """NTC Check screen from a StepResult whose rows are ntc_group_snapshot() dicts."""
    if step.rows:
        render_ntc_scan_table(step.rows, step.group, out)
        c = ntc_counts(step.rows)
        out(f"Present: {c['present']}   Absent: {c['absent']}   Fault: {c['fault']}")
        _step_footer(step, out)
    else:
        _step_header("NTC Check", step, out)
        _step_footer(step, out)
