"""
NIPXI - Battery Test System
============================
Operator entry point. Thin: parse arguments, set up logging, run the guided workflow, exit.

The workflow itself (startup safety sweep, hardware availability, group selection, battery
presence check, NTC check, execute-test placeholder, session summary) lives in
test_control/guided_session.py and the shared modules under it -- the same implementations
test.py (the engineering console) uses. The operator console shows screens only; logging goes
to the log file (see Settings.LOG_FILE).

Usage:
    python main.py
    python main.py --dry-run            # configuration validation only, no hardware
    python main.py --show-topology      # read-only topology report and exit
    python main.py --channels 1 2 3     # DEPRECATED: legacy execution path, currently ignored

Exit codes: 0 completed, 1 failed/blocked, 2 completed with warnings, 3 cancelled by operator.
"""

import argparse
import sys

from config.settings import Settings
from data.logger import setup as setup_logging
from test_control.guided_session import run_guided_session


def parse_args():
    parser = argparse.ArgumentParser(description="NIPXI Battery Test System")
    parser.add_argument(
        "--channels", nargs="+", type=int,
        help="DEPRECATED -- belongs to the legacy execution path; currently ignored."
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Validate configuration only -- do not connect to hardware"
    )
    parser.add_argument(
        "--show-topology", action="store_true",
        help="Print a read-only topology/worker/dependency/execution-plan "
             "report (orchestration/reporting.py) and exit -- does not "
             "connect hardware, validate configuration, or run any test."
    )
    return parser.parse_args()


def main():
    args = parse_args()
    setup_logging(Settings, console=False)
    sys.exit(run_guided_session(dry_run=args.dry_run, show_topology=args.show_topology,
                                legacy_channels=args.channels))


if __name__ == "__main__":
    main()
