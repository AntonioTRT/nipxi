"""
Estimate the series resistance between the SMU output terminals and the DMM's
sense tap for ONE run, from data already stored in `measurements`:

    charge     R = (smu_measured_v - dmm_measured_v) / current_a
    discharge  R = (dmm_measured_v - smu_measured_v) / |current_a|

The SMU regulates at its own terminals (local sense) while the DMM reads the
battery side of the fuse/relay/harness, so this delta is the live
fuse + relay contact + wiring drop. Read-only: reuses DataStorage.
open_for_forensic_export() -- never writes, never touches hardware.

Usage:
    python scripts/path_resistance.py RACK01-00000001
    python scripts/path_resistance.py RACK01-00000001 --min-current 0.2

Only samples with |current| >= --min-current (default 0.1 A) are used; below
that, ADC offset/noise dominates the quotient. Reports sample count, median,
min and max, and a hint when the median implies the SMU would clamp CC.
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.settings import Settings
from data.storage import DataStorage


def path_resistance_samples(rows, min_current_a: float = 0.1) -> list:
    """R_path estimates (ohm) from measurement rows (dicts). Pure -- no I/O."""
    samples = []
    for row in rows:
        smu_v, dmm_v, i = row.get("smu_measured_v"), row.get("dmm_measured_v"), row.get("current_a")
        if smu_v is None or dmm_v is None or i is None or abs(i) < min_current_a:
            continue
        test_type = row.get("test_type")
        if test_type == "charge":
            samples.append((smu_v - dmm_v) / i)
        elif test_type == "discharge":
            samples.append((dmm_v - smu_v) / abs(i))
    return samples


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Estimate SMU-to-DMM path resistance for one run.")
    parser.add_argument("run_id")
    parser.add_argument("--min-current", type=float, default=0.1, help="Ignore samples below this |A| (default 0.1)")
    args = parser.parse_args(argv)

    storage, error = DataStorage.open_for_forensic_export(Settings, args.run_id)
    if storage is None:
        print(f"Cannot read run {args.run_id}: {error}")
        return 1
    try:
        if storage.telemetry_unavailable_reason:
            print(f"Telemetry unavailable: {storage.telemetry_unavailable_reason}")
            return 1
        samples = path_resistance_samples(storage.get_measurements(run_id=args.run_id), args.min_current)
    finally:
        storage.close()

    if not samples:
        print(f"No usable samples (need smu_measured_v, dmm_measured_v and |I| >= {args.min_current} A).")
        return 1
    print(f"Run {args.run_id}: {len(samples)} samples with |I| >= {args.min_current} A")
    print(f"  R_path median: {statistics.median(samples):.3f} ohm")
    print(f"  R_path min/max: {min(samples):.3f} / {max(samples):.3f} ohm")
    return 0


if __name__ == "__main__":
    sys.exit(main())
