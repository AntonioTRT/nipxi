"""
Shared vocabulary for why a test run (or a single channel within one)
stopped -- kept orthogonal to whether it stopped successfully. A run can be
CANCELLED after 2 of 8 channels passed; "stop reason" and "how much
completed" are two different facts, not one enum (see docs/architecture.md
"Result State Model").

TIMEOUT is wired in the Sequence stack: battery_operation_sequence.py catches
NIPXITimeoutError (charge/discharge deadline) and records it. It is still NOT
propagated by the legacy main.py path (charge_cycle.py/discharge_cycle.py return
False on timeout and BatteryTestSequence.run() does not forward that outcome to
TestExecutor -- see test_executor.py's TODO on per-channel results).
"""


class StopReason:
    COMPLETED        = "COMPLETED"
    FAILED           = "FAILED"
    SAFETY_VIOLATION = "SAFETY_VIOLATION"
    TIMEOUT          = "TIMEOUT"
    CANCELLED        = "CANCELLED"
    # Group -> ALL Fault Classification Policy (see docs/architecture.md
    # and utils/errors.py::STATION_HARDWARE_EXCEPTIONS) -- a test-station
    # hardware fault (shared equipment, or any truly unclassified
    # exception), distinct from FAILED (a battery-under-test failure).
    STATION_FAULT    = "STATION_FAULT"
