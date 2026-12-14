"""
Prompt-free cores of the group scans (P0 extraction from test.py -- no behavior
change): everything a scan does AFTER the operator has chosen the group and
confirmed. test.py keeps the interactive wrappers (group selection, confirmation
screen) and passes in the small helpers it already owned (open_storage,
start_run_summary, snapshot, snapshot_fields, print_post_run_summary) so the
patch points tests rely on are unchanged and the guided main.py flow can call
the same code with its own prompts.

The bodies below are test.py's original text, moved verbatim (only the helper
names became parameters). They still print (operator-facing console output) and
still own their SIGINT/cancellation setup, hardware lifecycle and shutdown.
"""

from config import devices as dev_cfg
from config.settings import Settings
from test_control import step_results as sr
from test_control.scan_views import render_ntc_scan_table


def run_ntc_group_scan(group, hw, battery_type, *, snapshot, open_storage, start_run_summary, verbose=True):
    """NTC Group Scan core -- see test.py::_run_ntc_group_scan() for the workflow description.
    `snapshot(storage, daq, group, size, source=...)`, `open_storage()` and
    `start_run_summary(storage, **fields)` are the helpers test.py passes in.
    `verbose=False` (guided main.py flow) skips the DAQ line and the result table -- the caller
    renders the returned rows itself; failure messages are always printed."""
    from hardware.daq import DAQ
    size = dev_cfg.group_size(group)

    ntc_daq_cfg = hw["ntc_daq_cfg"]
    if verbose:
        print(f"\nNTC DAQ:\n  {dev_cfg.device_display_name(ntc_daq_cfg)}\n  {ntc_daq_cfg.get('resource', '')}\n")

    daq = DAQ(ntc_daq_cfg)
    try:
        daq.connect()
    except Exception as e:
        print(f"[FAIL] DAQ connection failed: {e}")
        return sr.ScanOutcome(sr.DEVICE_UNAVAILABLE, detail=str(e))

    storage = open_storage()
    if storage is None:
        daq.disconnect()
        return sr.ScanOutcome(sr.STORAGE_UNAVAILABLE)

    try:
        if not start_run_summary(
            storage, test_type="ntc_scan",
            battery_type=battery_type,
            ntc_daq_name=hw["ntc_daq_name"],
            ntc_daq_resource=ntc_daq_cfg.get("resource"),
            ntc_daq_model=ntc_daq_cfg.get("model"),
            group_name=group,
        ):
            return sr.ScanOutcome(sr.RUN_SUMMARY_REFUSED)
        storage.log_event(level="INFO", source="ntc_scan", message="Run started")
        storage.log_event(level="INFO", source="ntc_scan", message=f"Group selected: {group}")
        storage.log_event(level="INFO", source="ntc_scan",
                           message=f"NTC DAQ selected: {hw['ntc_daq_name']}")

        rows = snapshot(storage, daq, group, size, source="ntc_scan")

        storage.log_event(level="INFO", source="ntc_scan", message="Scan complete")
        storage.finish_run_summary(stop_reason="COMPLETED", result="PASS")

        if verbose:
            render_ntc_scan_table(rows, group)
        return sr.ScanOutcome(sr.COMPLETED, rows=rows)

    finally:
        storage.close()
        daq.disconnect()


def run_monitor_battery_scan(group, hw, battery_type, battery_cfg, *, open_storage, start_run_summary,
                             snapshot_fields, print_post_run_summary,
                             owner="test.py:_run_monitor_battery_scan",
                             dwell_s=None, collect_presence=False, verbose=True):
    """Monitor Battery Scan core (relay/DMM/DAQ path validation, no charging) -- see
    test.py::_run_monitor_battery_scan() for the workflow description. Runs after group
    selection and operator confirmation. `owner` labels the cancellation token / SIGINT
    handler (unchanged default).

    Returns a step_results.ScanOutcome (test.py's wrapper ignores it). `dwell_s=None` keeps
    Settings.MONITOR_SCAN_DWELL_TIME_S; the guided presence check passes 0 for a quick,
    presence-only pass. `collect_presence=True` additionally derives per-position battery
    presence from the scan's own stored CLOSED readings (default False: no extra DB read).
    `verbose=False` (guided main.py flow) skips the hardware block, the completion line and the
    post-run summary -- the caller renders the outcome; failures/cancellation are always printed."""
    import signal
    from test_control.hardware_manager import HardwareManager
    from test_control.monitor_battery_scan_sequence import MonitorBatteryScanSequence
    from test_control.safety_monitor import SafetyMonitor
    from utils.cancellation import CancellationToken, install_sigint_handler
    from utils.errors import HardwareInitError, OperationCancelledError

    size = dev_cfg.group_size(group)
    positions_in_group = list(range(1, size + 1))

    relay_cfg = hw["relay_matrix_cfg"]
    dmm_name, dmm_cfg = hw["dmm_name"], hw["dmm_cfg"]
    smu_name, smu_cfg = hw["smu_name"], hw["smu_cfg"]
    daq_name, daq_cfg = hw["daq_name"], hw["daq_cfg"]
    if verbose:
        print("\nSelected Hardware\n")
        print(f"Relay:\n  {dev_cfg.device_display_name(relay_cfg)}  \n  {relay_cfg.get('ip', '')}\n")
        print(f"DMM:\n  {dev_cfg.device_display_name(dmm_cfg)}\n  {dmm_cfg.get('resource', '')}\n")
        print(f"DAQ:\n  {dev_cfg.device_display_name(daq_cfg)}\n  {daq_cfg.get('resource', '')}\n")
        print("PSU/SMU: connected for safety-shutdown only -- output never enabled.\n")

    # SIGINT handler installed BEFORE hw_mgr.connect_all()/storage init --
    # see run_proto_test_execution()'s identical comment / docs/
    # architecture.md's Ctrl+C review. Shutdown logic itself is unchanged;
    # only when the handler is active changes.
    token = CancellationToken(owner=owner)
    previous_sigint_handler = install_sigint_handler(token, owner=owner)
    try:
        hw_mgr = HardwareManager(Settings, relay_cfg=relay_cfg, smu_cfg=smu_cfg, daq_cfg=daq_cfg, dmm_cfg=dmm_cfg)
        try:
            hw_mgr.connect_all()
        except HardwareInitError as e:
            print(f"[FAIL] Hardware initialization failed: {e}")
            return sr.ScanOutcome(sr.HARDWARE_INIT_FAILED, detail=str(e))

        storage = open_storage(hw_mgr)
        if storage is None:
            return sr.ScanOutcome(sr.STORAGE_UNAVAILABLE)

        try:
            # Configuration Snapshot + Hardware Traceability Snapshot -- BEFORE
            # any relay activation, same requirement as _run_monitor_battery().
            hardware_snapshot = snapshot_fields(
                smu_name, smu_cfg, dmm_name, dmm_cfg, daq_name, daq_cfg, relay_cfg,
            )
            if not start_run_summary(
                storage, test_type="monitor_scan",
                battery_type=battery_type,
                battery_voltage_max_v=battery_cfg["voltage_max_v"],
                battery_voltage_min_v=battery_cfg["voltage_min_v"],
                battery_charge_current_limit_a=battery_cfg["max_charge_current_a"],
                battery_discharge_current_limit_a=battery_cfg["max_discharge_current_a"],
                capacity_ah=battery_cfg["capacity_ah"],
                group_name=group,
                **hardware_snapshot,
            ):
                return sr.ScanOutcome(sr.RUN_SUMMARY_REFUSED)
            storage.log_event(level="INFO", source="monitor_battery_scan", message="Run started")
            storage.log_event(level="INFO", source="monitor_battery_scan", message="Operation selected: Monitor Battery Scan")
            storage.log_event(level="INFO", source="monitor_battery_scan", message=f"Battery selected: {battery_type}")
            storage.log_event(level="INFO", source="monitor_battery_scan",
                               message=f"Battery capacity: {battery_cfg['capacity_ah'] * 1000:.0f} mAh")
            storage.log_event(level="INFO", source="monitor_battery_scan", message=f"Group selected: {group}")
            storage.log_event(level="INFO", source="monitor_battery_scan",
                               message=f"Scan scope: Single Group -- Group {group}, positions 1-{size}")
            storage.log_event(level="INFO", source="monitor_battery_scan",
                               message="Configuration snapshot recorded")
            storage.log_event(level="INFO", source="monitor_battery_scan", message="Hardware assignment resolved")
            storage.log_event(level="INFO", source="monitor_battery_scan", message=f"Relay matrix selected: {hw['relay_matrix_name']}")
            storage.log_event(level="INFO", source="monitor_battery_scan", message=f"SMU selected: {smu_name}")
            storage.log_event(level="INFO", source="monitor_battery_scan", message=f"DMM selected: {dmm_name}")
            storage.log_event(level="INFO", source="monitor_battery_scan", message=f"DAQ selected: {daq_name}")
            storage.log_event(level="INFO", source="monitor_battery_scan", message="Operator confirmed execution")
            for message in dev_cfg.hardware_traceability_messages(hardware_snapshot):
                storage.log_event(level="INFO", source="monitor_battery_scan", message=message)

            print("\nPress Ctrl+C to stop the scan safely.\n")

            safety = SafetyMonitor(Settings)
            sequence = MonitorBatteryScanSequence(
                smu=hw_mgr.smu, dmm=hw_mgr.dmm, daq=hw_mgr.daq, relay=hw_mgr.relay, safety=safety,
                storage=storage, settings=Settings, group_name=group,
            )
            outcome = sr.ScanOutcome(sr.COMPLETED)
            try:
                sequence.run(
                    battery_type=battery_type, group=group,
                    positions_in_group=positions_in_group, token=token,
                    dwell_s=dwell_s,
                )
                if verbose:
                    print("\nMonitor Battery Scan complete -- see event log / measurements for results.")
            except OperationCancelledError:
                print("\nMonitor Battery Scan stopped by operator -- hardware is in a verified safe state.")
                outcome = sr.ScanOutcome(sr.CANCELLED)
            except KeyboardInterrupt:
                print("\nMonitor Battery Scan interrupted by user (Ctrl+C).")
                outcome = sr.ScanOutcome(sr.CANCELLED)
            except Exception as e:
                print(f"\n[FAIL] Monitor Battery Scan aborted: {e}")
                outcome = sr.ScanOutcome(sr.ABORTED, detail=str(e))

            if verbose:
                print_post_run_summary(storage)

            if collect_presence:
                try:
                    outcome.rows = sr.presence_rows_from_measurements(
                        storage.get_measurements(run_id=storage.run_id))
                except Exception:
                    outcome.rows = []
            return outcome

        finally:
            try:
                storage.close()
            except Exception as e:
                print(f"[WARNING] Storage close failed: {e}")
            try:
                hw_mgr.disconnect_all()
            except Exception as shutdown_err:
                print(f"[CRITICAL] Hardware shutdown failed: {shutdown_err}")
                print("           Hardware may still be energized -- "
                      "physically disconnect power if this cannot be resolved immediately.")
    finally:
        signal.signal(signal.SIGINT, previous_sigint_handler)
