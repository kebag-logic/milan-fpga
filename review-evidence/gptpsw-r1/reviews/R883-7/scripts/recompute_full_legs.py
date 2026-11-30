#!/usr/bin/env python3
"""Recompute the RULING-1707 figures of PR #966's full legs from the author's published group grades.

Usage: recompute_full_legs.py RECEIPTS_DIR
RECEIPTS_DIR is author-r9/receipts of the published evidence. For each leg (gPTP image at 8x8/1if and 8x8/2if, the
plain image's groups at the same head, and the base 287bf06f's 2if groups) it prints: groups read, work passes, passes
over THE SHARE (200,000 cycles of the 100 MHz CPU) with each over-pass, the worst pass and the gPTP modules' cycles
in it, the largest gptp '*.last' probe, the largest pdelay_resp probe, and the egress rows of backlog-owed. It reads
the per-pass list `passes.share.over_passes`, not the author's summary, so it checks fullgrade.py independently.
"""
import json
import sys
from pathlib import Path

SHARE = 200_000


def leg(name: str, d: Path) -> None:
    groups = work = 0
    overs = []
    worst = (0, "", {})
    record = (0.0, "")
    turn = (0.0, "")
    rows = {}
    gptp_in_worst_over = []
    for f in sorted(d.glob("*.json")):
        if f.name == "results.json":
            continue
        g = json.loads(f.read_text())
        if "probes" not in g:
            continue
        groups += 1
        p = g.get("passes") or {}
        if p:
            work += p["share"].get("passes", 0)
            for o in p["share"].get("over_passes", []):
                overs.append((o["cycles"], g["group"]))
            if p["share"].get("over_passes"):
                assert max(o["cycles"] for o in p["share"]["over_passes"]) == p["worst"]["cycles"], f.name
                m = p["worst"].get("modules", {})
                gptp_in_worst_over.append((g["group"], m.get("gptp_mbx", 0), m.get("gptp", 0)))
            if p["worst"]["cycles"] > worst[0]:
                worst = (p["worst"]["cycles"], g["group"], p["worst"].get("modules", {}))
        for q in g["probes"]:
            ms = q.get("ms") or 0.0
            if "gptp" in q["probe"] and q["probe"].endswith(".last.if0") or ("gptp" in q["probe"] and ".last." in q["probe"]):
                record = max(record, (ms, f"{g['group']} {q['probe']}"))
            if "pdelay_resp" in q["probe"]:
                turn = max(turn, (ms, f"{g['group']} {q['probe']}"))
            if g["group"] == "backlog-owed" and q.get("status") == "measured":
                rows[q["probe"]] = ms
    print(f"## {name}: {groups} groups, {work} work passes, {len(overs)} over THE SHARE")
    for c, grp in sorted(overs, reverse=True):
        print(f"   over: {c:,} cycles = {c / 1e5:.3f} ms in {grp}")
    print(f"   worst: {worst[0]:,} cycles = {worst[0] / 1e5:.3f} ms in {worst[1]}; gptp_mbx {worst[2].get('gptp_mbx', 0)},"
          f" gptp {worst[2].get('gptp', 0)} cycles in it")
    if gptp_in_worst_over:
        print(f"   gPTP cycles (gptp_mbx, gptp) in each over-group's worst pass, most: "
              f"{max(a + b for _, a, b in gptp_in_worst_over)}; {gptp_in_worst_over}")
    print(f"   gptp record (largest gptp *.last* probe): {record[0]:.5f} ms ({record[1]})")
    print(f"   pdelay turnaround (largest pdelay_resp): {turn[0]:.5f} ms ({turn[1]})")
    for k in sorted(rows):
        if k.startswith("backlog"):
            print(f"   row {k}: {rows[k]:.5f} ms")


def main() -> int:
    r = Path(sys.argv[1])
    full = r / "full"
    for name, d in (("gPTP 8x8/1if at 336ed581", full / "8x8-1if-grades"), ("gPTP 8x8/2if at 336ed581", full / "8x8-grades"),
                    ("plain 8x8/1if backlog groups", full / "plain/8x8-1if-backlog-grades"),
                    ("plain 8x8/1if srp groups", full / "plain/8x8-1if-srp-grades"),
                    ("plain 8x8/2if groups", full / "plain/8x8-grades"), ("base 287bf06f 8x8/2if groups", full / "base287-8x8-grades")):
        if d.is_dir():
            leg(name, d)
        else:
            print(f"## {name}: ABSENT {d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
