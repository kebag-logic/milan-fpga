#!/usr/bin/env python3
"""Recompute the ruled figures of a CPU-budget full leg from its raw group grades (R884-7 reviewer check).

What it does: reads every <group>.json of one results directory (the harness's per-group grades; results.json is
skipped) and prints the group count, the work passes and those over THE SHARE (2.000 ms, 200,000 cycles) with each
over pass's group, cycles and gPTP adapter cycles, the worst pass, the largest gptp `.last` record service, the
largest Pdelay turnaround, and, with --rows, the named probes' measured milliseconds.
Inputs: DIR, a directory of group grades; --rows, probe names to print (repeatable).
Output: plain text on stdout; exit 0 when the directory held at least one grade, 2 otherwise.
Run: python3 -I regrade.py DIR [--rows PROBE ...]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SHARE_CYCLES = 200_000


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--rows", nargs="*", default=[])
    args = parser.parse_args()
    grades = [json.loads(f.read_text()) for f in sorted(args.directory.glob("*.json")) if f.name != "results.json"]
    grades = [g for g in grades if "probes" in g]
    if not grades:
        print(f"no group grade under {args.directory}", file=sys.stderr)
        return 2
    work = over = 0
    over_passes, worst, record, turn, rows = [], (0, ""), (0.0, ""), (0.0, ""), {}
    for grade in grades:
        passes = grade.get("passes") or {}
        if passes:
            share = passes["share"]
            work += share.get("passes", 0)
            over += share["over"]
            worst = max(worst, (passes["worst"]["cycles"], grade["group"]))
            if share["over"] and share.get("cycles") != SHARE_CYCLES:
                print(f"NOTE {grade['group']}: share stated as {share.get('cycles')} cycles")
            for one in share.get("over_passes", []):
                adapter = passes["worst"]["modules"].get("gptp_mbx") if one["cycles"] == passes["worst"]["cycles"] else None
                over_passes.append((one["cycles"], grade["group"], adapter))
        for probe in grade["probes"]:
            ms = probe.get("ms") or 0.0
            if "gptp" in probe["probe"] and "last" in probe["probe"]:
                record = max(record, (ms, probe["probe"]))
            if "pdelay_resp" in probe["probe"]:
                turn = max(turn, (ms, probe["probe"]))
            if probe["probe"] in args.rows:
                rows[probe["probe"]] = max(rows.get(probe["probe"], 0.0), ms)
    print(f"groups {len(grades)}; work passes {work}; over THE SHARE {over}; worst {worst[0]} cycles in {worst[1]}")
    for cycles, group, adapter in sorted(over_passes, reverse=True):
        print(f"  over: {cycles} cycles in {group}" + (f" (gptp_mbx {adapter} cycles in it)" if adapter is not None else ""))
    print(f"gptp record, last released, max {record[0]:.5f} ms ({record[1]})")
    print(f"Pdelay turnaround, max {turn[0]:.5f} ms ({turn[1]})")
    for name in args.rows:
        print(f"row {name} {rows.get(name, float('nan')):.5f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
