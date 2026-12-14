"""
P1 tests: step results, the group-level presence/NTC steps (test_control/group_checks.py),
the structured outcomes of the group_scans cores, and the operator prompts moved out of
test.py (test_control/operator_prompts.py). No hardware: every device/storage is a fake.
"""

import io
import unittest
from contextlib import redirect_stdout
from unittest import mock

import test as test_module  # noqa: F401 -- importing this calls logging.disable(logging.CRITICAL)
import config.devices as dev_cfg
from hardware.temperature import NTCPresence
from test_control import group_checks, group_scans, operator_prompts
from test_control import step_results as sr
from test_control.battery_diagnostics import BatteryPresence
from utils import startup_faults


def _row(position, voltage, phase="CLOSED", test_type="monitor_scan", relay=None):
    return {"test_type": test_type, "phase_detail": phase, "position_in_group": position,
            "voltage_v": voltage, "relay": relay if relay is not None else position}


class PresenceRowsTests(unittest.TestCase):
    def test_classifies_closed_readings_in_position_order(self):
        rows = sr.presence_rows_from_measurements([
            _row(2, 0.0), _row(1, 3.71), _row(3, -1.2), _row(4, None),
        ])
        self.assertEqual([r.position for r in rows], [1, 2, 3, 4])
        self.assertEqual([r.presence for r in rows],
                         [BatteryPresence.PRESENT, BatteryPresence.ABSENT, BatteryPresence.REVERSED, None])

    def test_ignores_other_phases_test_types_and_rows_without_a_position(self):
        rows = sr.presence_rows_from_measurements([
            _row(1, 3.7, phase="OPEN_BEFORE"), _row(1, 3.7, phase="MONITORING"),
            _row(1, 3.7, test_type="charge"), _row(None, 3.7),
        ])
        self.assertEqual(rows, [])

    def test_last_closed_reading_wins(self):
        rows = sr.presence_rows_from_measurements([_row(1, 0.0), _row(1, 3.8)])
        self.assertEqual(rows[0].voltage_v, 3.8)


class StepResultTests(unittest.TestCase):
    def test_ok_only_when_completed(self):
        self.assertTrue(sr.StepResult("s", "B1", sr.COMPLETED).ok)
        for status in (sr.BLOCKED, sr.ABORTED, sr.CANCELLED, sr.HARDWARE_INIT_FAILED):
            self.assertFalse(sr.StepResult("s", "B1", status).ok)


class _FakeStorage:
    run_id = "RUN-1"

    def __init__(self, measurements=None):
        self.measurements = measurements or []
        self.get_calls = 0
        self.closed = False

    def get_measurements(self, run_id=None):
        self.get_calls += 1
        return self.measurements

    def log_event(self, **kw):
        pass

    def close(self):
        self.closed = True


class _FakeHwMgr:
    instances = []

    def __init__(self, *a, **k):
        self.smu = self.dmm = self.daq = self.relay = object()
        self.disconnected = False
        _FakeHwMgr.instances.append(self)

    def connect_all(self):
        pass

    def disconnect_all(self):
        self.disconnected = True


def _fake_sequence(behavior):
    class _Seq:
        runs = []

        def __init__(self, **kw):
            pass

        def run(self, **kw):
            _Seq.runs.append(kw)
            if behavior is not None:
                raise behavior

    return _Seq


_HW = {
    "relay_matrix_cfg": {"ip": "1.2.3.4"}, "relay_matrix_name": "M",
    "dmm_name": "D", "dmm_cfg": {"resource": "r"}, "smu_name": "S", "smu_cfg": {"resource": "r"},
    "daq_name": "A", "daq_cfg": {"resource": "r"},
}
_BATTERY_CFG = {"voltage_max_v": 4.2, "voltage_min_v": 2.75, "max_charge_current_a": 1.0,
                "max_discharge_current_a": 1.0, "capacity_ah": 1.0}


class MonitorScanCoreOutcomeTests(unittest.TestCase):
    def setUp(self):
        _FakeHwMgr.instances = []

    def _run(self, behavior=None, storage=None, **kwargs):
        from utils.errors import OperationCancelledError  # noqa: F401
        seq = _fake_sequence(behavior)
        storage = storage or _FakeStorage()
        with mock.patch("test_control.hardware_manager.HardwareManager", _FakeHwMgr), \
                mock.patch("test_control.monitor_battery_scan_sequence.MonitorBatteryScanSequence", seq), \
                redirect_stdout(io.StringIO()):
            outcome = group_scans.run_monitor_battery_scan(
                "B1", _HW, "HUB", _BATTERY_CFG,
                open_storage=lambda hw_mgr=None: storage,
                start_run_summary=lambda st, **kw: True,
                snapshot_fields=lambda *a: {}, print_post_run_summary=lambda st: None, **kwargs,
            )
        return outcome, seq, storage

    def test_completed_scan_does_not_read_measurements_by_default(self):
        outcome, seq, storage = self._run()
        self.assertEqual(outcome.status, sr.COMPLETED)
        self.assertEqual(outcome.rows, [])
        self.assertEqual(storage.get_calls, 0)
        self.assertIsNone(seq.runs[0]["dwell_s"])      # default keeps Settings' dwell
        self.assertTrue(storage.closed)
        self.assertTrue(_FakeHwMgr.instances[0].disconnected)

    def test_collect_presence_and_dwell_are_passed_through(self):
        storage = _FakeStorage([_row(1, 3.7), _row(2, 0.0)])
        outcome, seq, _ = self._run(storage=storage, dwell_s=0, collect_presence=True)
        self.assertEqual(seq.runs[0]["dwell_s"], 0)
        self.assertEqual([r.presence for r in outcome.rows],
                         [BatteryPresence.PRESENT, BatteryPresence.ABSENT])

    def test_cancellation_is_reported_and_hardware_still_disconnected(self):
        from utils.errors import OperationCancelledError
        outcome, _, storage = self._run(behavior=OperationCancelledError("stop"))
        self.assertEqual(outcome.status, sr.CANCELLED)
        self.assertTrue(storage.closed)
        self.assertTrue(_FakeHwMgr.instances[0].disconnected)

    def test_scan_failure_is_reported_as_aborted(self):
        outcome, _, _ = self._run(behavior=RuntimeError("relay comms"))
        self.assertEqual(outcome.status, sr.ABORTED)
        self.assertIn("relay comms", outcome.detail)

    def test_storage_unavailable_status(self):
        with mock.patch("test_control.hardware_manager.HardwareManager", _FakeHwMgr), \
                redirect_stdout(io.StringIO()):
            outcome = group_scans.run_monitor_battery_scan(
                "B1", _HW, "HUB", _BATTERY_CFG, open_storage=lambda hw_mgr=None: None,
                start_run_summary=lambda *a, **k: True, snapshot_fields=lambda *a: {},
                print_post_run_summary=lambda st: None)
        self.assertEqual(outcome.status, sr.STORAGE_UNAVAILABLE)


class GroupChecksTests(unittest.TestCase):
    def setUp(self):
        startup_faults.clear()
        self.addCleanup(startup_faults.clear)

    def test_presence_check_runs_the_scan_core_without_dwell_and_collects_presence(self):
        captured = {}

        def fake_scan(group, hw, battery_type, battery_cfg, **kw):
            captured.update(kw, group=group, battery_type=battery_type)
            return sr.ScanOutcome(sr.COMPLETED, rows=[sr.PositionPresence(1, 1, 3.7, "PRESENT")])

        with mock.patch.object(group_checks, "run_monitor_battery_scan", fake_scan):
            result = group_checks.run_presence_check("B1", out=lambda *_: None)
        self.assertTrue(result.ok)
        self.assertEqual(result.step, group_checks.STEP_BATTERY_PRESENCE)
        self.assertEqual(captured["group"], "B1")
        self.assertEqual(captured["dwell_s"], 0)
        self.assertTrue(captured["collect_presence"])
        self.assertEqual(result.rows[0].voltage_v, 3.7)

    def test_ntc_check_uses_the_shared_snapshot(self):
        from test_control.ntc_snapshot import ntc_group_snapshot
        captured = {}

        def fake_scan(group, hw, battery_type, **kw):
            captured.update(kw)
            return sr.ScanOutcome(sr.COMPLETED, rows=[{"position": 1, "presence": NTCPresence.PRESENT,
                                                       "temp_c": 22.0}])

        with mock.patch.object(group_checks, "run_ntc_group_scan", fake_scan):
            result = group_checks.run_ntc_check("B1", out=lambda *_: None)
        self.assertTrue(result.ok)
        self.assertIs(captured["snapshot"], ntc_group_snapshot)

    def test_group_blocked_by_the_startup_sweep_is_refused_without_touching_hardware(self):
        startup_faults.record("SMU", dev_cfg.BATTERY_GROUPS["B1"]["smu"], "not verified OFF")
        scan = mock.Mock()
        messages = []
        with mock.patch.object(group_checks, "run_monitor_battery_scan", scan):
            result = group_checks.run_presence_check("B1", out=messages.append)
        self.assertEqual(result.status, sr.BLOCKED)
        self.assertIn("BLOCKED", result.detail)
        scan.assert_not_called()
        self.assertTrue(messages)

    def test_unknown_or_unwired_role_is_blocked_not_raised(self):
        scan = mock.Mock()
        with mock.patch.object(group_checks, "run_ntc_group_scan", scan):
            result = group_checks.run_ntc_check("A1", out=lambda *_: None)   # placeholder group, no hardware
        self.assertEqual(result.status, sr.BLOCKED)
        scan.assert_not_called()

    def test_step_helpers_forward_storage_arguments_to_the_shared_guards(self):
        calls = []

        def fake_scan(group, hw, battery_type, battery_cfg, *, open_storage, start_run_summary, **kw):
            open_storage("HWMGR")
            start_run_summary("ST", test_type="monitor_scan", group_name=group)
            return sr.ScanOutcome(sr.COMPLETED)

        def fake_ntc(group, hw, battery_type, *, open_storage, start_run_summary, **kw):
            open_storage()
            start_run_summary("ST", test_type="ntc_scan", group_name=group)
            return sr.ScanOutcome(sr.COMPLETED)

        with mock.patch.object(group_checks, "run_monitor_battery_scan", fake_scan),                 mock.patch.object(group_checks, "run_ntc_group_scan", fake_ntc),                 mock.patch.object(group_checks, "open_storage_guarded",
                                  lambda settings, hw_mgr=None, on_fail=None: calls.append(("open", hw_mgr))),                 mock.patch.object(group_checks, "start_run_summary_guarded",
                                  lambda st, test_type, on_fail=None, **f: calls.append(("start", test_type, f))):
            group_checks.run_presence_check("B1", out=lambda *_: None)
            group_checks.run_ntc_check("B1", out=lambda *_: None)
        self.assertEqual(calls, [
            ("open", "HWMGR"), ("start", "monitor_scan", {"group_name": "B1"}),
            ("open", None), ("start", "ntc_scan", {"group_name": "B1"}),
        ])


class OperatorPromptsTests(unittest.TestCase):
    def test_select_battery_group_uses_builtins_input_at_call_time(self):
        with mock.patch("builtins.input", return_value="b1"), redirect_stdout(io.StringIO()):
            self.assertEqual(operator_prompts.select_battery_group(), "B1")
            self.assertEqual(test_module._select_battery_group(), "B1")

    def test_select_battery_group_rejects_unknown_and_unwired_groups(self):
        for answer, message in (("ZZ", "Invalid selection."), ("A1", "not yet wired")):
            with mock.patch("builtins.input", return_value=answer), redirect_stdout(io.StringIO()) as out:
                self.assertIsNone(test_module._select_battery_group())
            self.assertIn(message, out.getvalue())

    def test_confirm_operation_enter_continues_and_c_cancels(self):
        args = ("Charge", "HUB", {"capacity_ah": 3.05}, "B1", "1", {
            "relay_matrix_name": "M", "smu_name": "S", "dmm_name": "D", "daq_name": "A"})
        with mock.patch("builtins.input", return_value=""), redirect_stdout(io.StringIO()) as out:
            self.assertTrue(test_module._confirm_operation(*args))
        self.assertIn("Operation Summary", out.getvalue())
        with mock.patch("builtins.input", return_value="c"), redirect_stdout(io.StringIO()):
            self.assertFalse(test_module._confirm_operation(*args))

    def test_group_with_hardware_summary_retries_until_confirmed(self):
        answers = iter(["N", "Y"])
        with mock.patch("builtins.input", lambda *_: next(answers)), redirect_stdout(io.StringIO()) as out:
            result = operator_prompts.select_group_with_hardware_summary(
                select_group=lambda: "B1",
                resolve=lambda g, required_roles: (
                    {"relay_matrix_name": "M", "dmm_name": "D", "smu_name": "S", "daq_name": "A"}, "HUB", {}))
        self.assertEqual(result[0], "B1")
        self.assertIn("Returning to Group selection.", out.getvalue())

    def test_test_py_wrappers_pass_their_own_patch_points(self):
        calls = []
        with mock.patch.object(test_module, "_select_battery_group", lambda: calls.append("sel") or None):
            self.assertIsNone(test_module._select_group_with_hardware_summary())
        self.assertEqual(calls, ["sel"])


if __name__ == "__main__":
    unittest.main()
