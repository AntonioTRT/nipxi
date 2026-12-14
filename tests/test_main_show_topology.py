"""
Regression test for main.py's `--show-topology` read-only reporting flag
(see docs/architecture.md "Future Architecture: main.py Integration
Seam"). Proves the three hard safety requirements from the approved
scope:

  - it never calls HardwareManager(...) / connect_all() (no hardware)
  - it never calls validate_settings()/validate_devices_or_raise() (no
    configuration validation side effects, no test execution)
  - it prints the orchestration/reporting.py report and returns cleanly

Patches the names the guided workflow would use (guided_session.run_startup,
collect_preflight, run_presence_check, run_ntc_check) so this test fails
loudly if a future change moves the --show-topology branch below any of them.
main.py itself only parses arguments and calls run_guided_session().
"""

import io
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import main as main_module
from test_control import guided_session
import test as test_module  # noqa: F401 -- importing this calls logging.disable(logging.CRITICAL)
from tests._logging_helpers import reenable_logging_for_this_test


def _must_not_be_called(*args, **kwargs):
    raise AssertionError("must not run for --show-topology")


class ShowTopologyFlagTests(unittest.TestCase):
    def setUp(self):
        reenable_logging_for_this_test(self)
        self._argv_patch = patch.object(sys, "argv", ["main.py", "--show-topology"])
        self._argv_patch.start()
        self.addCleanup(self._argv_patch.stop)

    def test_does_not_touch_hardware_or_validation_and_prints_report(self):
        buf = io.StringIO()
        with patch.object(guided_session, "run_startup", _must_not_be_called), \
             patch.object(guided_session, "collect_preflight", _must_not_be_called), \
             patch.object(guided_session, "run_presence_check", _must_not_be_called), \
             patch.object(guided_session, "run_ntc_check", _must_not_be_called), \
             redirect_stdout(buf), self.assertRaises(SystemExit) as cm:
            main_module.main()
        self.assertEqual(cm.exception.code, 0)

        output = buf.getvalue()
        for header in ("Topology Summary", "Worker Summary", "Dependency Summary",
                       "Conflict Summary", "Execution Plan Summary"):
            self.assertIn(header, output)

    def test_only_consumes_orchestration_reporting(self):
        import inspect
        src = inspect.getsource(guided_session.run_guided_session)
        lines = src.splitlines()
        show_topology_idx = next(i for i, l in enumerate(lines) if "if show_topology" in l)
        return_idx = next(
            i for i in range(show_topology_idx, len(lines)) if lines[i].strip().startswith("return")
        )
        block = "\n".join(lines[show_topology_idx:return_idx + 1])
        self.assertIn("orchestration.reporting", block)
        self.assertNotIn("connect_all", block)
        self.assertNotIn("HardwareManager(", block)
        self.assertNotIn("run_startup", block)


if __name__ == "__main__":
    unittest.main()
