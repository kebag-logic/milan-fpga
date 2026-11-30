#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Reviewer probe: plant THE ADMISSION's defects into copies of the firmware tree and run the port arm on each.

Usage: python3 -I admission_probe.py <repo> <scratch-root> <log-dir> [--workers N]

Each plant is written into its own copy (the harness's ctrl_mutants.plant copies the checkout's sw/firmware/ctrl), so
the checkout under review is never edited. The table is the harness's own fourteen admission mutants plus the
reviewer's plants below; each line of the summary states whether the port arm caught the plant at the expected
assertion (a needle of None expects the port arm to pass, an equivalent edit).
"""
from __future__ import annotations

import argparse
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

LOOP_C = "loop/ctrl_loop.c"
LOOP_H = "loop/ctrl_loop.h"
STATED_TAKE = "work += service_rx(l, ch, due, l->deadline, false);"
REVIEWER = (
    # the stated take given a cap of one in place of its due where the rotation zeroed the cap: L29c claims "its due"
    ("rev-cap-one", LOOP_C, "\t\tl->rx_cap = due;\n", "\t\tl->rx_cap = 1u;\n", "L29c"),
    # the stated take's stop argument, which the comment says it never reads: an equivalent edit, all must pass
    ("rev-stop-unread", LOOP_C, STATED_TAKE, STATED_TAKE.replace("l->deadline", "0u"), None),
    # gated by the first channel and the rotation both
    ("rev-gate-both", LOOP_C, "\tif (open) {\n\t\tconst uint32_t cap", "\tif (open && l->rx_left == 0u) {\n"
     "\t\tconst uint32_t cap", "L29c"),
    # the per-pass due moved to three: L29c's literals derive from it, so L29c alone must still pass
    ("rev-rx-per-pass-3", LOOP_H, "#define CTRL_LOOP_RX_PER_PASS 2u", "#define CTRL_LOOP_RX_PER_PASS 3u", "!L29c"),
)


def one(job: tuple) -> str:
    """Plant one defect under its own root, run the port arm, and judge it."""
    repo, root, logs, name, path, old, new, needle, test = job
    sys.path[:0] = [str(Path(repo) / "sw/firmware/ctrl/test"), str(Path(repo) / "sw/firmware/gtest")]
    import ctrl_arms
    import ctrl_mutants
    import fw_gtest
    from ctrl_build import Outcome, Refusal, Tree
    from ctrl_mutant import Mutant
    from ctrl_reuse import cut_reuse
    root = Path(root) / name
    reuse = root / "reuse"
    reuse.mkdir(parents=True, exist_ok=True)
    cut_reuse(reuse)
    if path is None:
        ctrl, stack = ctrl_mutants.CTRL, ctrl_mutants.STACK
    else:
        ctrl, stack = ctrl_mutants.plant(Mutant(name, path, old, new, "port", test or "", needle or ""), root)
    tree = Tree(ctrl, root / "work" / "build", reuse, fw_gtest.Build(jobs=2), stack)
    try:
        out = ctrl_arms.arm_port(tree)
    except Refusal as exc:
        out = Outcome("port", 2, f"refused: {exc}")
    (Path(logs) / f"{name}.log").write_text(out.log, encoding="utf-8")
    fails = [ln.strip() for ln in out.log.splitlines() if "[FAIL]" in ln]
    if needle is None:
        ok = out.rc == 0 and not fails
        verdict = "PASS-as-expected" if ok else "UNEXPECTED-FAIL"
    elif needle == "!L29c":
        hit = [f for f in fails if "L29c" in f]
        ok = out.rc in (0, 1) and not hit
        verdict = f"L29c-unaffected ({len(fails)} other check(s) failed)" if ok else f"L29c-FAILED: {hit[:2]}"
    else:
        ok = ctrl_mutants.caught(test, needle, out)
        verdict = "caught" if ok else f"ESCAPED (rc={out.rc}, {len(fails)} fail(s))"
    first = f" | first: {fails[0]}" if fails else ""
    return f"[{'ok' if ok else 'NO'}] {name}: {verdict}{first}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("repo", type=Path)
    ap.add_argument("root", type=Path)
    ap.add_argument("logs", type=Path)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    sys.path[:0] = [str(args.repo / "sw/firmware/ctrl/test"), str(args.repo / "sw/firmware/gtest")]
    import ctrl_mutants
    args.logs.mkdir(parents=True, exist_ok=True)
    jobs = [(str(args.repo), str(args.root), str(args.logs), "baseline", None, None, None, None, None)]
    for m in ctrl_mutants.MUTANTS:
        if m.name.startswith("admission"):
            jobs.append((str(args.repo), str(args.root), str(args.logs), m.name, m.path, m.old, m.new, m.needle,
                         m.test))
    for name, path, old, new, needle in REVIEWER:
        jobs.append((str(args.repo), str(args.root), str(args.logs), name, path, old, new, needle,
                     "Loop.L29cAStatedChannelIsTierOnesLastAndTakesItsDue"))
    jobs[0] = jobs[0][:7] + (None, None)
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        lines = list(pool.map(one, jobs))
    for ln in lines:
        print(ln)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
