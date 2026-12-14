"""
Operator prompts shared by every interactive entry point (test.py today, the guided
main.py flow later): battery-group selection, the Operation Summary confirmation
screen, and the group + hardware-summary step that precedes every hardware workflow.

Moved from test.py (P1 extraction, no behavior change): bodies are the original
text; `print`/`input` became `out`/`ask`, resolved AT CALL TIME (never bound as
default arguments -- tests patch builtins.input, and a default-argument binding
would silently bypass the patch). test.py keeps wrappers under the original
names (_select_battery_group, _confirm_operation, _select_group_with_hardware_
summary) and passes its own _select_battery_group/_resolve_group_hardware into
select_group_with_hardware_summary() so they stay the patch points.
"""

from config import devices as dev_cfg


def select_battery_group(input_fn=None, out=None):
    """
    Battery group selection -- each group is a distinct relay-matrix
    routing section (see config/devices.py::BATTERY_GROUPS), not a purely
    logical grouping. Only groups with enabled=True can be selected.

    Group is the ONLY thing the operator selects for any battery workflow
    (Monitor Battery, Monitor Battery Scan, Charge Battery, Discharge
    Battery). Battery type, hardware assignment, and test setpoints are
    all engineering-configured per group and derived from it, never
    separately chosen at runtime -- see docs/architecture.md "Battery
    Group Test Configuration Architecture".
    """
    ask = input_fn if input_fn is not None else input    # resolved at call time (tests patch builtins.input)
    out = out if out is not None else print
    names = list(dev_cfg.BATTERY_GROUPS.keys())
    out("\nSelect Battery Group")
    for name in names:
        grp = dev_cfg.BATTERY_GROUPS[name]
        status = "" if grp["enabled"] else "  (not yet wired for battery routing)"
        size = dev_cfg.group_size(name)
        positions_label = f"Positions 1-{size}" if size else "(no positions configured)"
        out(f"  {name}. {positions_label}{status}")
    choice = ask("\nGroup: ").strip().upper()
    grp = dev_cfg.BATTERY_GROUPS.get(choice)
    if grp is None:
        out("Invalid selection.")
        return None
    if not grp["enabled"]:
        out(f"Group {choice} is not yet wired for battery routing -- cannot select.")
        return None
    return choice


def confirm_operation(operation: str, battery_type: str, battery_cfg: dict,
                        group: str, positions_label: str, hw: dict,
                        channel: int = None, relay_address: int = None,
                        extra_lines=None, input_fn=None, out=None):
    """
    Single operator confirmation screen shared by every hardware-activating
    workflow (Monitor Battery, Monitor Battery Scan, Charge/Discharge
    Battery, and future Cycle Battery) -- see config/devices.py::
    hardware_for_group() for how `hw` (its return dict) is resolved. No
    workflow builds its own hardware summary/confirmation format; this is
    the one place that does. `extra_lines` is for workflow-specific detail
    (e.g. battery limits) appended below the hardware summary.

    `battery_type`/`battery_cfg` are always derived from the selected
    group's own engineering configuration (config/devices.py::
    BATTERY_GROUPS[group]["battery_type"]) -- never operator input. This
    screen displays them so the operator can see and confirm what will
    run, but the only decision being confirmed here is "proceed with this
    group's configuration," not "which battery."

    `channel`/`relay_address` are the config/devices.py::
    BATTERY_GROUPS[group]["positions"][position]["relay_address"] result
    for the operator's selected position (channel == position_in_group) --
    omitted (None) by workflows like Monitor Battery Scan that operate over
    a position range rather than a single resolved channel.

    Returns True if the operator pressed ENTER (continue), False if the
    operator pressed C (cancel). Cancelling here happens before any relay/
    PSU/measurement action -- callers must not touch hardware until this
    returns True.
    """
    ask = input_fn if input_fn is not None else input
    out = out if out is not None else print
    out("\n" + "-" * 60)
    out("Operation Summary")
    out("-" * 60)
    out(f"\nOperation:\n{operation}")
    out(f"\nBattery Type (engineering-configured for this group):\n"
          f"{battery_type}  ({battery_cfg['capacity_ah'] * 1000:.0f} mAh)")
    out(f"\nGroup:\n{group}")
    out(f"\nSelected Position:\n{positions_label}")
    if channel is not None:
        out(f"\nResolved Relay Channel:\n{channel}  (Relay {relay_address})")
    out(f"\nRelay Matrix:\n{hw['relay_matrix_name'] or '(none assigned)'}")
    out(f"\nSMU:\n{hw['smu_name'] or '(none assigned)'}")
    out(f"\nDMM:\n{hw['dmm_name'] or '(none assigned)'}")
    out(f"\nDAQ:\n{hw['daq_name'] or '(none assigned)'}")
    for line in (extra_lines or []):
        out(line)
    out("\n" + "-" * 60)
    answer = ask("Press ENTER to continue, or C to cancel: ").strip().upper()
    return answer != "C"


def select_group_with_hardware_summary(required_roles=("relay_matrix", "smu", "dmm", "daq"), *,
                                      select_group, resolve, input_fn=None, out=None):
    """
    Standard first step for every hardware-activating workflow: select
    Battery Group, then immediately display the hardware that group
    resolves to (config/devices.py::BATTERY_GROUPS[group]) -- Relay
    Matrix, DMM, SMU, DAQ, Battery Type, Global Position Range -- before
    the operator picks a position. Display/confirmation only: the
    operator never chooses relay matrix/DMM/SMU/DAQ/battery_type
    directly, only whether to proceed with the selected group's
    engineering configuration.

    If the operator answers N, re-prompts Group selection rather than
    aborting the workflow -- picking the wrong group costs one extra
    loop, not a restart back at the main menu.

    Returns (group, hw, battery_type, battery_cfg) once confirmed, or
    None if the operator cancels at the Group prompt itself (invalid
    input / no groups enabled).
    """
    ask = input_fn if input_fn is not None else input
    out = out if out is not None else print
    while True:
        group = select_group()
        if group is None:
            return None

        resolved = resolve(group, required_roles=required_roles)
        if resolved is None:
            return None
        hw, battery_type, battery_cfg = resolved

        out("\n" + "-" * 60)
        out("Hardware Summary")
        out("-" * 60)
        out(f"\nGroup:\n{group}")
        out(f"\nBattery Type:\n{battery_type}")
        out(f"\nRelay Matrix:\n{hw['relay_matrix_name'] or '(none assigned)'}")
        out(f"\nDMM:\n{hw['dmm_name'] or '(none assigned)'}")
        out(f"\nSMU:\n{hw['smu_name'] or '(none assigned)'}")
        out(f"\nDAQ:\n{hw['daq_name'] or '(none assigned)'}")
        out(f"\nPositions:\n1-{dev_cfg.group_size(group)}")
        out("\n" + "-" * 60)
        answer = ask("Continue? (Y/N): ").strip().upper()
        if answer == "Y":
            return group, hw, battery_type, battery_cfg
        out("\nReturning to Group selection.")


def acknowledge(prompt="Press ENTER to continue... ", input_fn=None):
    """Blocks until the operator presses ENTER. Ctrl+C / EOF propagate (the caller treats
    them as a cancellation)."""
    ask = input_fn if input_fn is not None else input    # resolved at call time (tests patch builtins.input)
    ask(prompt)
