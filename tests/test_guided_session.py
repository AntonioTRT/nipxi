"""
Guided operator workflow (main.py -> test_control/guided_session.py): step order, the single
group selection, ENTER acknowledgement, exit codes, deprecated --channels notice, thin main.py,
log/console separation, availability data and the operator screens. No hardware: the startup
sweep and both checks are injected.
"""

import inspect
import logging
import os
import tempfile
import unittest
from unittest import mock

from config.settings import Settings
from config.system_mode import MODE_POLICIES, SystemMode
from hardware.temperature import NTCPresence
from test_control import guided_session as gs
from test_control import hardware_availability as ha
from test_control import scan_views, session_views
from test_control import step_results as sr
from test_control.battery_diagnostics import BatteryPresence
from test_control.startup_flow import StartupResult
from utils import startup_faults


def _presence(rows=None, status=sr.COMPLETED, detail=None):
    rows = [sr.PositionPresence(1, 1, 3.81, BatteryPresence.PRESENT),
            sr.PositionPresence(2, 2, 0.0, BatteryPresence.ABSENT)] if rows is None else rows
    return sr.StepResult("battery_presence", "B1", status, rows=rows, detail=detail)


def _ntc(rows=None, status=sr.COMPLETED):
    rows = [{"position": 1, "presence": NTCPresence.PRESENT, "temp_c": 24.5},
            {"position": 2, "presence": NTCPresence.ABSENT, "temp_c": None}] if rows is None else rows
    return sr.StepResult("ntc_check", "B1", status, rows=rows)


class _Session:
    """Runs run_guided_session with injected steps and scripted operator input."""

    def __init__(self, startup=None, presence=None, ntc=None, answers=("", "B1", "Y")):
        self.events = []
        self.lines = []
        self.answers = list(answers)
        self.startup = startup if startup is not None else StartupResult(ok=True)
        self._presence = presence or _presence()
        self._ntc = ntc or _ntc()

    def _input(self, prompt=""):
        self.events.append(("input", prompt.strip()))
        if not self.answers:
            raise EOFError
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def _startup(self):
        self.events.append(("startup", None))
        return self.startup

    def _step(self, name, result):
        def run(group):
            self.events.append((name, group))
            return result
        return run

    def run(self, **kwargs):
        startup_faults.clear()
        code = gs.run_guided_session(
            out=lambda *a: self.lines.append(" ".join(str(x) for x in a)), input_fn=self._input,
            startup_fn=self._startup, presence_fn=self._step("presence", self._presence),
            ntc_fn=self._step("ntc", self._ntc), **kwargs)
        self.text = "\n".join(self.lines)
        return code

    def names(self):
        return [e[0] for e in self.events]


class WorkflowTests(unittest.TestCase):
    def test_happy_path_order_and_exit_code(self):
        s = _Session()
        self.assertEqual(s.run(), gs.EXIT_COMPLETED)
        self.assertEqual(s.names(), ["startup", "input", "input", "input", "presence", "ntc"])
        self.assertEqual(s.events[1], ("input", "Press ENTER to continue..."))   # before group selection
        self.assertEqual(s.events[4], ("presence", "B1"))
        self.assertEqual(s.events[5], ("ntc", "B1"))
        for screen in ("Startup Safety Summary", "Hardware Availability Summary", "Battery Presence Check",
                       "Execute Test", "Session Summary", "COMPLETED"):
            self.assertIn(screen, s.text)
        self.assertIn("NOT EXECUTED", s.text)

    def test_screens_appear_in_the_designed_order(self):
        s = _Session()
        s.run()
        order = [s.text.index(x) for x in ("Startup Safety Summary", "Hardware Availability Summary",
                                           "Hardware Summary", "Battery Presence Check", "NTC Group Scan",
                                           "Execute Test", "Session Summary")]
        self.assertEqual(order, sorted(order))

    def test_group_is_selected_exactly_once(self):
        s = _Session()
        s.run()
        self.assertEqual(sum(1 for e in s.events if e == ("input", "Group:")), 1)

    def test_startup_failure_stops_everything(self):
        s = _Session(startup=StartupResult(ok=False, stage="configuration"))
        self.assertEqual(s.run(), gs.EXIT_FAILED)
        self.assertEqual(s.names(), ["startup"])
        self.assertIn("FAILED", s.text)

    def test_production_sweep_block_stops_everything(self):
        s = _Session(startup=StartupResult(ok=False, stage="safety_sweep", blocked_reason="SMU X not safe"))
        self.assertEqual(s.run(), gs.EXIT_FAILED)
        self.assertEqual(s.names(), ["startup"])
        self.assertIn("SMU X not safe", s.text)

    def test_production_with_no_ready_group_stays_a_hard_stop(self):
        s = _Session(startup=StartupResult(ok=True, not_swept=["Relay MATRIX_NUMATO_202"]))
        with mock.patch.object(Settings, "SYSTEM_MODE", "PRODUCTION"):
            self.assertEqual(s.run(), gs.EXIT_FAILED)
        self.assertEqual(s.names(), ["startup"])          # no prompt, no step
        self.assertIn("NOT READY", s.text)
        self.assertNotIn("LIMITED WORKFLOW", s.text)
        self.assertNotIn("SKIPPED", s.text)

    def _limited(self, mode, **kwargs):
        s = _Session(startup=StartupResult(ok=True, not_swept=["Relay MATRIX_NUMATO_202"]),
                     answers=kwargs.pop("answers", [""]))
        with mock.patch.object(Settings, "SYSTEM_MODE", mode):
            s.code = s.run()
        return s

    def test_no_ready_group_runs_limited_workflow_in_development_and_validation(self):
        for mode in ("DEVELOPMENT", "VALIDATION"):
            with self.subTest(mode=mode):
                s = self._limited(mode)
                self.assertEqual(s.code, gs.EXIT_WARNINGS)
                # startup -> availability (reasons) -> ENTER -> skipped steps -> placeholder -> summary
                self.assertEqual(s.names(), ["startup", "input"])      # no group prompt, no hardware step
                self.assertEqual(s.events[1], ("input", "Press ENTER to continue..."))
                order = [s.text.index(x) for x in ("Startup Safety Summary", "Hardware Availability Summary",
                                                   "LIMITED WORKFLOW", "Battery Presence Check", "NTC Check",
                                                   "Execute Test", "Session Summary")]
                self.assertEqual(order, sorted(order))
                self.assertIn("not reachable at startup", s.text)    # why the group is blocked
                self.assertIn("SKIPPED", s.text)
                self.assertIn("NOT EXECUTED", s.text)
                self.assertIn("COMPLETED WITH WARNINGS", s.text)
                self.assertIn("limited workflow", s.text)

    def test_limited_workflow_shows_no_demo_data(self):
        s = self._limited("DEVELOPMENT")
        for demo in ("PRESENT", " V ", "24.5 C", "Present:"):
            self.assertNotIn(demo, s.text.replace("NOT READY", ""))

    def test_limited_workflow_cancel_at_enter_is_exit_3(self):
        s = self._limited("DEVELOPMENT", answers=[KeyboardInterrupt()])
        self.assertEqual(s.code, gs.EXIT_CANCELLED)
        self.assertNotIn("SKIPPED", s.text)

    def test_limited_trigger_is_only_zero_ready_groups(self):
        # A ready group exists: operator who selects nothing valid is a failure, not a limited run.
        s = _Session(answers=("", "ZZ", "ZZ", "ZZ"))
        self.assertEqual(s.run(), gs.EXIT_FAILED)
        self.assertNotIn("LIMITED WORKFLOW", s.text)

    def test_blocked_group_cannot_be_selected(self):
        s = _Session(startup=StartupResult(ok=True), answers=("", "B1", "Y", "B1", "Y", "B1", "Y"))
        availability = ha.HardwareAvailability(groups=[ha.GroupAvailability("B1", ha.NOT_READY, ["SMU: faulted"])])
        availability.groups.append(ha.GroupAvailability("B2", ha.READY))
        with mock.patch.object(gs, "collect_hardware_availability", return_value=availability):
            self.assertEqual(s.run(), gs.EXIT_FAILED)
        self.assertNotIn("presence", s.names())
        self.assertIn("Group B1 is not ready", s.text)

    def test_enter_acknowledgement_cancel_is_exit_3(self):
        s = _Session(answers=(KeyboardInterrupt(),))
        self.assertEqual(s.run(), gs.EXIT_CANCELLED)
        self.assertEqual(s.names(), ["startup", "input"])
        self.assertIn("CANCELLED", s.text)

    def test_presence_cancelled_is_exit_3_and_skips_ntc(self):
        s = _Session(presence=_presence(rows=[], status=sr.CANCELLED))
        self.assertEqual(s.run(), gs.EXIT_CANCELLED)
        self.assertNotIn("ntc", s.names())

    def test_presence_failure_is_exit_1_and_skips_ntc(self):
        s = _Session(presence=_presence(rows=[], status=sr.BLOCKED, detail="group blocked"))
        self.assertEqual(s.run(), gs.EXIT_FAILED)
        self.assertNotIn("ntc", s.names())
        self.assertIn("group blocked", s.text)

    def test_no_battery_present_is_exit_1(self):
        s = _Session(presence=_presence(rows=[sr.PositionPresence(1, 1, 0.0, BatteryPresence.ABSENT)]))
        self.assertEqual(s.run(), gs.EXIT_FAILED)
        self.assertNotIn("ntc", s.names())

    def test_reversed_battery_is_a_warning(self):
        rows = [sr.PositionPresence(1, 1, 3.8, BatteryPresence.PRESENT),
                sr.PositionPresence(2, 2, -3.8, BatteryPresence.REVERSED)]
        s = _Session(presence=_presence(rows=rows))
        self.assertEqual(s.run(), gs.EXIT_WARNINGS)
        self.assertIn("REVERSED", s.text)

    def test_ntc_scan_failure_is_exit_1(self):
        s = _Session(ntc=_ntc(rows=[], status=sr.DEVICE_UNAVAILABLE))
        self.assertEqual(s.run(), gs.EXIT_FAILED)
        self.assertNotIn("Execute Test", s.text)

    def test_ntc_sensor_fault_is_a_warning(self):
        rows = [{"position": 1, "presence": NTCPresence.PRESENT, "temp_c": 24.5},
                {"position": 2, "presence": "fault", "temp_c": None}]
        s = _Session(ntc=_ntc(rows=rows))
        self.assertEqual(s.run(), gs.EXIT_WARNINGS)
        self.assertIn("NTC sensor(s) in fault", s.text)

    def test_ntc_cancelled_is_exit_3(self):
        s = _Session(ntc=_ntc(rows=[], status=sr.CANCELLED))
        self.assertEqual(s.run(), gs.EXIT_CANCELLED)
        self.assertNotIn("Execute Test", s.text)

    def test_unexpected_error_is_exit_1_and_logged_not_printed_as_trace(self):
        s = _Session()
        s._startup = mock.Mock(side_effect=RuntimeError("boom"))
        self.assertEqual(s.run(), gs.EXIT_FAILED)
        self.assertIn("boom", s.text)
        self.assertNotIn("Traceback", s.text)

    def test_legacy_channels_notice(self):
        s = _Session(startup=StartupResult(ok=False, stage="configuration"))
        s.run(legacy_channels=[1, 2])
        self.assertIn(gs.LEGACY_CHANNELS_NOTICE, s.lines)
        s2 = _Session(startup=StartupResult(ok=False, stage="configuration"))
        s2.run()
        self.assertNotIn(gs.LEGACY_CHANNELS_NOTICE, s2.lines)

    def test_dry_run_touches_no_hardware(self):
        s = _Session()
        self.assertEqual(s.run(dry_run=True), gs.EXIT_COMPLETED)
        self.assertEqual(s.events, [])
        self.assertIn("No hardware was contacted", s.text)


class ModePolicyTests(unittest.TestCase):
    def test_limited_workflow_only_outside_production(self):
        self.assertTrue(MODE_POLICIES[SystemMode.DEVELOPMENT].allow_limited_workflow)
        self.assertTrue(MODE_POLICIES[SystemMode.VALIDATION].allow_limited_workflow)
        self.assertFalse(MODE_POLICIES[SystemMode.PRODUCTION].allow_limited_workflow)

    def test_skipped_step_renders_status_and_reason(self):
        step = sr.StepResult("battery_presence", "-", sr.SKIPPED, detail="no group is ready")
        lines = []
        scan_views.render_presence_summary(step, out=lambda *a: lines.append(" ".join(map(str, a))))
        text = "\n".join(lines)
        self.assertIn("SKIPPED", text)
        self.assertIn("no group is ready", text)
        self.assertNotIn("FAILED", text)


class MainIsThinTests(unittest.TestCase):
    def test_main_has_no_legacy_or_hardware_logic(self):
        import main
        src = inspect.getsource(main)
        for forbidden in ("HardwareManager", "TestExecutor", "ResultManager", "connect_all",
                          "import test\n", "from test import"):
            self.assertNotIn(forbidden, src)
        self.assertIn("run_guided_session", src)

    def test_main_disables_console_logging_and_exits_with_the_code(self):
        import main
        with mock.patch.object(main, "setup_logging") as setup, \
             mock.patch.object(main, "run_guided_session", return_value=2) as run, \
             mock.patch("sys.argv", ["main.py", "--channels", "1"]), \
             self.assertRaises(SystemExit) as cm:
            main.main()
        self.assertEqual(cm.exception.code, 2)
        self.assertIs(setup.call_args.kwargs["console"], False)
        self.assertEqual(run.call_args.kwargs["legacy_channels"], [1])

    def test_guided_session_does_not_use_the_legacy_executor(self):
        for forbidden in ("TestExecutor", "BatteryTestSequence", "ChargeCycle", "DischargeCycle",
                          "HardwareManager", "ResultManager"):
            self.assertFalse(hasattr(gs, forbidden), forbidden)


class LoggerSeparationTests(unittest.TestCase):
    def _handlers(self, console):
        from data import logger

        class S:
            LOG_FILE = os.path.join(tempfile.mkdtemp(), "x.log")
            LOG_LEVEL = "INFO"
        with mock.patch.object(logging, "basicConfig") as basic:
            logger.setup(S, console=console)
        handlers = basic.call_args.kwargs["handlers"]
        for h in handlers:
            h.close()
        return handlers

    def test_console_false_is_file_only(self):
        handlers = self._handlers(False)
        self.assertEqual([type(h) for h in handlers], [logging.FileHandler])

    def test_default_keeps_console_handler(self):
        handlers = self._handlers(True)
        self.assertEqual({type(h) for h in handlers}, {logging.FileHandler, logging.StreamHandler})


class AvailabilityTests(unittest.TestCase):
    def setUp(self):
        startup_faults.clear()
        self.addCleanup(startup_faults.clear)

    def test_clean_startup_makes_enabled_group_ready(self):
        a = ha.collect_hardware_availability(StartupResult(ok=True))
        self.assertIn("B1", a.ready_groups)
        self.assertTrue(any(d.status == ha.NOT_CHECKED and d.kind == "DMM" for d in a.devices))

    def test_unreachable_relay_makes_group_not_ready(self):
        from config import devices as dev_cfg
        matrix = dev_cfg.BATTERY_GROUPS["B1"]["relay_matrix"]
        a = ha.collect_hardware_availability(StartupResult(ok=True, not_swept=[f"Relay {matrix}"]))
        self.assertNotIn("B1", a.ready_groups)
        row = next(d for d in a.devices if d.name == matrix)
        self.assertEqual(row.status, ha.UNREACHABLE)

    def test_sweep_fault_blocks_device_and_group(self):
        from config import devices as dev_cfg
        smu = dev_cfg.BATTERY_GROUPS["B1"]["smu"]
        startup_faults.record("SMU", smu, "not verified off")
        a = ha.collect_hardware_availability(
            StartupResult(ok=True, sweep_faults={("SMU", smu): "not verified off"}))
        self.assertNotIn("B1", a.ready_groups)
        self.assertEqual(next(d for d in a.devices if d.name == smu).status, ha.BLOCKED)


class RendererTests(unittest.TestCase):
    def _lines(self, fn, *args):
        lines = []
        fn(*args, out=lambda *a: lines.append(" ".join(str(x) for x in a)))
        return "\n".join(lines)

    def test_presence_summary_rows_and_counts(self):
        text = self._lines(scan_views.render_presence_summary, _presence())
        self.assertIn("PRESENT", text)
        self.assertIn("3.810 V", text)
        self.assertIn("Present: 1   Absent: 1", text)

    def test_presence_summary_failure_shows_status(self):
        text = self._lines(scan_views.render_presence_summary, _presence(rows=[], status=sr.BLOCKED, detail="d"))
        self.assertIn("BLOCKED", text)
        self.assertIn("FAILED", text)

    def test_ntc_summary_reuses_the_ntc_table(self):
        text = self._lines(scan_views.render_ntc_summary, _ntc())
        self.assertIn("NTC Group Scan -- Group B1", text)
        self.assertIn("24.5 C", text)
        self.assertIn("Present: 1   Absent: 1   Fault: 0", text)

    def test_startup_summary_shows_faults_and_partial(self):
        startup = StartupResult(ok=True, not_swept=["SMU A"], sweep_faults={("RELAY", "M"): "stuck"})
        text = self._lines(session_views.render_startup_summary, startup)
        self.assertIn("FAULT", text)
        self.assertIn("BLOCKED: RELAY M -- stuck", text)
        self.assertIn("SMU A", text)

    def test_session_summary_without_steps(self):
        summary = sr.SessionSummary(outcome=sr.SESSION_FAILED, reason="r")
        text = self._lines(session_views.render_session_summary, summary)
        self.assertIn("NOT RUN", text)
        self.assertIn("Reason: r", text)

    def test_execute_placeholder_says_nothing_ran(self):
        text = self._lines(session_views.render_execute_placeholder)
        self.assertIn("No test was run", text)


class CoreVerboseTests(unittest.TestCase):
    def test_steps_ask_cores_for_quiet_output(self):
        from test_control import group_checks
        src = inspect.getsource(group_checks)
        self.assertEqual(src.count("verbose=False"), 2)


if __name__ == "__main__":
    unittest.main()
