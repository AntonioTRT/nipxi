"""
Parity tests for the P0 extraction out of test.py into shared modules
(test_control/check_result.py, preflight.py, startup_flow.py, group_scans.py).

They prove the shared implementations behave as test.py's original code did
(exact console lines, call order, cleanup) and that test.py's names/patch
points still resolve to them. No hardware: devices, storage and the DAQ are
fakes.
"""

import io
import signal
import unittest
from contextlib import redirect_stdout
from unittest import mock

import test as test_module  # noqa: F401 -- importing this calls logging.disable(logging.CRITICAL)
from test_control import check_result, group_scans, preflight, startup_flow


class CheckResultReexportTests(unittest.TestCase):
    def test_test_py_names_are_the_shared_objects(self):
        self.assertIs(test_module.Status, check_result.Status)
        self.assertIs(test_module.TestResult, check_result.TestResult)
        self.assertIs(test_module._ok, check_result.ok)
        self.assertIs(test_module._warn, check_result.warn)
        self.assertIs(test_module._fail, check_result.fail)

    def test_helpers_build_the_right_status(self):
        self.assertEqual(test_module._ok("m", "d", "r").status, "PASS")
        self.assertEqual(test_module._warn("m", "d", "r", "x").status, "WARNING")
        r = test_module._fail("m", "d", "r", "x", raw={"a": 1})
        self.assertEqual((r.status, r.raw), ("FAIL", {"a": 1}))


class PreflightWrapperTests(unittest.TestCase):
    def test_preflight_check_uses_test_py_patch_points(self):
        sentinel = [check_result.ok("Configuration", "x", "ref", "fine")]
        with mock.patch.object(test_module, "test_configuration", lambda: sentinel), \
                mock.patch.object(test_module, "test_device_validation", lambda: []), \
                redirect_stdout(io.StringIO()):
            results, ok = test_module.preflight_check()
        self.assertEqual(results, sentinel)
        self.assertTrue(ok)

    def test_shared_run_preflight_flags_failures(self):
        results = [check_result.fail("Configuration", "x", "ref", "bad")]
        with redirect_stdout(io.StringIO()) as out:
            _, ok = preflight.run_preflight(results)
        self.assertFalse(ok)
        self.assertIn("FAIL", out.getvalue())

    def test_real_config_validation_results_match_test_py_wrappers(self):
        shared = preflight.config_validation_results() + preflight.device_validation_results()
        wrapped = test_module.test_configuration() + test_module.test_device_validation()
        self.assertEqual([(r.status, r.module, r.device) for r in shared],
                         [(r.status, r.module, r.device) for r in wrapped])


def _run_startup(preflight_ok=True, sweep=None, faults=None):
    lines = []
    from utils import startup_faults
    startup_faults.clear()
    for (kind, name), reason in (faults or {}).items():
        startup_faults.record(kind, name, reason)
    try:
        with mock.patch("utils.termination.install_termination_handlers") as handlers:
            result = startup_flow.run_startup(
                preflight_fn=lambda: ([], preflight_ok),
                sweep_fn=sweep or (lambda: []),
                out=lambda *a: lines.append(" ".join(str(x) for x in a)),
            )
        return result, "\n".join(lines), handlers
    finally:
        startup_faults.clear()


class RunStartupTests(unittest.TestCase):
    def test_clean_startup(self):
        result, out, handlers = _run_startup()
        self.assertTrue(result.ok)
        handlers.assert_called_once()
        self.assertIn("[Pre-flight: Configuration Validation]", out)
        self.assertIn("[Pre-flight: Startup Safety Sweep]", out)
        self.assertIn("Startup safety sweep", out)
        self.assertLess(out.index("Configuration Validation"), out.index("Startup Safety Sweep"))

    def test_configuration_failure_stops_before_the_sweep(self):
        swept = []
        result, out, _ = _run_startup(preflight_ok=False, sweep=lambda: swept.append(1) or [])
        self.assertFalse(result.ok)
        self.assertEqual(result.stage, "configuration")
        self.assertEqual(swept, [])
        self.assertIn("Configuration has FAIL errors.", out)
        self.assertNotIn("Startup Safety Sweep", out)

    def test_blocked_sweep_returns_not_ok(self):
        from test_control.safety_sweep import SafetyFaultBlocked

        def sweep():
            raise SafetyFaultBlocked("SMU1 not verified OFF")

        result, out, _ = _run_startup(sweep=sweep)
        self.assertFalse(result.ok)
        self.assertEqual(result.stage, "safety_sweep")
        self.assertIn("Startup blocked -- SMU1 not verified OFF", out)

    def test_partial_sweep_lists_unreachable_devices(self):
        result, out, _ = _run_startup(sweep=lambda: ["SMU X"])
        self.assertTrue(result.ok)
        self.assertEqual(result.not_swept, ["SMU X"])
        self.assertIn("Not available, not swept: SMU X", out)

    def test_recorded_faults_are_listed_as_blocked_and_startup_continues(self):
        result, out, _ = _run_startup(faults={("SMU", "AUX"): "not verified OFF"})
        self.assertTrue(result.ok)
        self.assertEqual(result.sweep_faults, {("SMU", "AUX"): "not verified OFF"})
        self.assertIn("BLOCKED: SMU AUX -- not verified OFF", out)

    def test_main_exits_1_when_startup_not_ok(self):
        with mock.patch("test_control.startup_flow.run_startup",
                        return_value=startup_flow.StartupResult(ok=False, stage="configuration")):
            with self.assertRaises(SystemExit) as ctx:
                test_module.main()
        self.assertEqual(ctx.exception.code, 1)


class _FakeStorage:
    def __init__(self):
        self.events = []
        self.finished = None
        self.closed = False

    def log_event(self, **kw):
        self.events.append(kw["message"])

    def finish_run_summary(self, **kw):
        self.finished = kw

    def close(self):
        self.closed = True


class _FakeDaq:
    instances = []

    def __init__(self, cfg, fail_connect=False):
        self.cfg = cfg
        self.connected = False
        self.disconnected = False
        self.fail_connect = fail_connect
        _FakeDaq.instances.append(self)

    def connect(self):
        if self.fail_connect:
            raise RuntimeError("no device")
        self.connected = True

    def disconnect(self):
        self.disconnected = True


_HW = {
    "ntc_daq_cfg": {"resource": "Dev1", "model": "PXIe-6363"}, "ntc_daq_name": "MAIN_DAQ",
}


class NtcGroupScanCoreTests(unittest.TestCase):
    def setUp(self):
        _FakeDaq.instances = []

    def _run(self, storage, snapshot_rows, start_ok=True, fail_connect=False):
        calls = []
        original_init = _FakeDaq.__init__

        def init(self_, cfg):
            original_init(self_, cfg, fail_connect=fail_connect)

        def snapshot(st, daq, group, size, source):
            calls.append(("snapshot", group, size, source))
            return snapshot_rows

        with mock.patch("hardware.daq.DAQ", _FakeDaq), mock.patch.object(_FakeDaq, "__init__", init), \
                redirect_stdout(io.StringIO()) as out:
            group_scans.run_ntc_group_scan(
                "B1", _HW, "HUB", snapshot=snapshot,
                open_storage=lambda: storage,
                start_run_summary=lambda st, **kw: calls.append(("start", kw["test_type"])) or start_ok,
            )
        return calls, out.getvalue()

    def test_happy_path_prints_table_finishes_run_and_cleans_up(self):
        from hardware.temperature import NTCPresence
        storage = _FakeStorage()
        rows = [{"position": 1, "presence": NTCPresence.PRESENT, "temp_c": 23.4},
                {"position": 2, "presence": NTCPresence.ABSENT, "temp_c": None}]
        calls, out = self._run(storage, rows)
        self.assertEqual(calls[0], ("start", "ntc_scan"))
        self.assertEqual(calls[1][0], "snapshot")
        self.assertEqual(storage.finished, {"stop_reason": "COMPLETED", "result": "PASS"})
        self.assertTrue(storage.closed)
        self.assertTrue(_FakeDaq.instances[0].disconnected)
        self.assertIn("NTC Group Scan -- Group B1", out)
        self.assertIn("23.4 C", out)
        self.assertIn("NO", out)

    def test_daq_connect_failure_prints_fail_and_never_opens_storage(self):
        opened = []
        with mock.patch("hardware.daq.DAQ", _FakeDaq), redirect_stdout(io.StringIO()) as out:
            original_init = _FakeDaq.__init__
            with mock.patch.object(_FakeDaq, "__init__", lambda s, cfg: original_init(s, cfg, fail_connect=True)):
                group_scans.run_ntc_group_scan(
                    "B1", _HW, "HUB", snapshot=lambda *a, **k: [],
                    open_storage=lambda: opened.append(1),
                    start_run_summary=lambda *a, **k: True,
                )
        self.assertIn("[FAIL] DAQ connection failed", out.getvalue())
        self.assertEqual(opened, [])

    def test_storage_unavailable_disconnects_the_daq(self):
        self._run(None, [])
        self.assertTrue(_FakeDaq.instances[0].disconnected)

    def test_run_summary_refused_still_closes_storage_and_daq(self):
        storage = _FakeStorage()
        self._run(storage, [], start_ok=False)
        self.assertTrue(storage.closed)
        self.assertTrue(_FakeDaq.instances[0].disconnected)
        self.assertIsNone(storage.finished)


class MonitorScanCoreTests(unittest.TestCase):
    def test_hardware_init_failure_prints_fail_and_restores_sigint_handler(self):
        from utils.errors import HardwareInitError

        class _Mgr:
            def __init__(self, *a, **k):
                pass

            def connect_all(self):
                raise HardwareInitError("no rack")

        hw = {
            "relay_matrix_cfg": {"ip": "1.2.3.4"}, "dmm_name": "D", "dmm_cfg": {"resource": "r"},
            "smu_name": "S", "smu_cfg": {"resource": "r"}, "daq_name": "A", "daq_cfg": {"resource": "r"},
        }
        before = signal.getsignal(signal.SIGINT)
        with mock.patch("test_control.hardware_manager.HardwareManager", _Mgr), redirect_stdout(io.StringIO()) as out:
            group_scans.run_monitor_battery_scan(
                "B1", hw, "HUB", {"voltage_max_v": 4.2},
                open_storage=lambda hw_mgr=None: self.fail("storage must not open"),
                start_run_summary=lambda *a, **k: True,
                snapshot_fields=lambda *a: {}, print_post_run_summary=lambda st: None,
            )
        self.assertIn("[FAIL] Hardware initialization failed: no rack", out.getvalue())
        self.assertEqual(signal.getsignal(signal.SIGINT), before)


class WrappersDelegateToSharedCoresTests(unittest.TestCase):
    def test_scan_wrappers_call_the_shared_cores_and_own_no_hardware_code(self):
        import inspect
        for wrapper, core_name in ((test_module._run_monitor_battery_scan, "_shared_run_monitor_battery_scan"),
                                   (test_module._run_ntc_group_scan, "_shared_run_ntc_group_scan")):
            src = inspect.getsource(wrapper)
            self.assertIn(core_name + "(", src)
            for forbidden in ("connect_all(", "install_sigint_handler(", "HardwareManager(", "DAQ("):
                self.assertNotIn(forbidden, src, f"{wrapper.__name__} must not re-implement {forbidden}")


if __name__ == "__main__":
    unittest.main()
