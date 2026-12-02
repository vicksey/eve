"""Summarize real recordings: python3 server/reliability_report.py --device eve-1.

Use --boot BOOT_ID to isolate one run. Receipt times are server-local; uptime
and sequence identify acquisition order even when uploads were delayed.
"""

import argparse
import csv
import math
from collections import defaultdict
from pathlib import Path


def number(row, key):
    try:
        value = float(row[key])
        return value if math.isfinite(value) else None
    except (KeyError, ValueError, TypeError):
        return None


def summarize(rows):
    runs = defaultdict(list)
    for row in rows:
        if row.get("boot_id") and number(row, "sequence") is not None:
            runs[row["boot_id"]].append(row)
    print(f"Recorded rows: {len(rows)}; boot sessions: {len(runs)}")
    if not runs:
        print("No reliability metadata. Upload the new firmware before the test.")
    for boot, samples in runs.items():
        unique = {int(number(r, "sequence")): r for r in samples}
        sequences = sorted(unique)
        ordered = [unique[s] for s in sequences]
        uptimes = [number(r, "uptime_ms") for r in ordered]
        uptimes = [v for v in uptimes if v is not None]
        span = (max(uptimes) - min(uptimes)) / 3600000 if uptimes else 0
        missing = max(sequences) - len(sequences)  # Includes missing initial samples.
        print(f"\nBoot {boot}: {len(unique)} unique samples; "
              f"{len(samples) - len(unique)} duplicate deliveries")
        print(f"  Observed sample span: {span:.3f} h (target: at least 24 h)")
        print(f"  Missing sequence numbers through {max(sequences)}: {missing}")
        print("  Nominal 24 h: 2,880 intervals; about 2,881 samples including start/end.")
        for key, label in (("sample_age_ms", "Maximum upload delay (ms)"),
                           ("dropped", "Maximum reported buffer drops")):
            values = [number(r, key) for r in samples]
            values = [v for v in values if v is not None]
            print(f"  {label}: {max(values) if values else 'unknown'}")
        for key in ("soil_pct", "temp_c", "humidity"):
            valid = sum(number(r, key) is not None and
                        (key != "soil_pct" or number(r, key) >= 0) for r in ordered)
            print(f"  Valid {key}: {valid}/{len(unique)} ({100 * valid / len(unique):.1f}%)")
    print("\nMissing samples after the last received sequence cannot be counted here.")
    print("A full test also requires checking the run duration, restarts, and sensor validity.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=Path(__file__).with_name("readings.csv"))
    parser.add_argument("--device", default="eve-1")
    parser.add_argument("--boot", help="boot ID printed in the Serial Monitor")
    args = parser.parse_args()
    with args.csv.open(newline="") as f:
        rows = [r for r in csv.DictReader(f) if r.get("device") == args.device
                and (not args.boot or r.get("boot_id") == args.boot)]
    summarize(rows)


if __name__ == "__main__":
    main()
