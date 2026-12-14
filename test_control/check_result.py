"""
Check-result types shared by every validation/diagnostic entry point (test.py
today, the guided main.py flow later): one result object per check, with a
PASS / WARNING / FAIL status and a console renderer.

Moved verbatim from test.py (P0 extraction, no behavior change). test.py
re-exports these under their old names (Status, TestResult, _ok, _warn,
_fail), so every existing caller and test keeps working.
"""

from utils import menu_status as _menu_status



class Status:
    PASS    = "PASS"
    WARNING = "WARNING"
    FAIL    = "FAIL"


class TestResult:
    def __init__(self, status: str, module: str, device: str,
                 config_ref: str, details: str = "", raw: dict | None = None):
        self.status     = status
        self.module     = module
        self.device     = device
        self.config_ref = config_ref
        self.details    = details
        # Optional structured raw diagnostic values (e.g. expected/actual
        # relay bitmasks) -- opt-in per call site, never printed to console
        # (details already carries the human-readable summary); persisted
        # as JSON in test_execution_step.raw_data by
        # data/test_execution_log.py so a historical record can be
        # root-caused without the original console output. None for every
        # existing call site that doesn't pass raw= -- fully backward
        # compatible.
        self.raw        = raw

    def print_detail(self):
        tag = {"PASS": "PASS", "WARNING": "WARN", "FAIL": "FAIL"}[self.status]
        print(f"  {_menu_status.style(f'[{tag}]', _menu_status.result_style(self.status))} {self.device}")
        print(f"         Config : {self.config_ref}")
        if self.details:
            for line in self.details.splitlines():
                print(f"         {line}")


def ok(module, device, ref, detail="", raw=None):
    return TestResult(Status.PASS, module, device, ref, detail, raw=raw)

def warn(module, device, ref, detail, raw=None):
    return TestResult(Status.WARNING, module, device, ref, detail, raw=raw)

def fail(module, device, ref, detail, raw=None):
    return TestResult(Status.FAIL, module, device, ref, detail, raw=raw)
