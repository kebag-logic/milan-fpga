#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Reviewer probe: does L29c's held and no-clock cases tell the stated channel's due from one record?

Usage: python3 -I held_due_probe.py <repo> <scratch-root> <log-dir>

Four copies of the firmware tree, the port arm run on each: the head's test with clean code and with the stated take
given a cap of one; and a test whose held and no-clock cases post the due's worth of stated records plus one (and
expect the due taken), with clean code and with the cap of one. The checkout under review is never edited.
"""
from __future__ import annotations

import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

TEST = "test/test_port_loop.cpp"
HELD_OLD = ("    post(1u, 0u, CTRL_LOOP_RX_PER_PASS + 1u);\n    loop_.rx_held = true;\n"
            "    static_cast<void>(ctrl_loop_service(&loop_));\n    loop_.rx_held = false;\n"
            "    EXPECT_EQ(probe.took, due_c + \"D\")")
HELD_NEW = ("    post(CTRL_LOOP_RX_PER_PASS + 1u, 0u, CTRL_LOOP_RX_PER_PASS + 1u);\n    loop_.rx_held = true;\n"
            "    static_cast<void>(ctrl_loop_service(&loop_));\n    loop_.rx_held = false;\n"
            "    EXPECT_EQ(probe.took, due_c + std::string(CTRL_LOOP_RX_PER_PASS, 'D'))")
CLOCK_OLD = ("    post(1u, 0u, CTRL_LOOP_RX_PER_PASS + 1u);\n    const ctrl_clock_fn clock = loop_.clock;\n"
             "    loop_.clock = nullptr;\n    static_cast<void>(ctrl_loop_service(&loop_));\n"
             "    loop_.clock = clock;\n    EXPECT_EQ(probe.took, due_c + \"D\")")
CLOCK_NEW = ("    post(CTRL_LOOP_RX_PER_PASS + 1u, 0u, CTRL_LOOP_RX_PER_PASS + 1u);\n"
             "    const ctrl_clock_fn clock = loop_.clock;\n"
             "    loop_.clock = nullptr;\n    static_cast<void>(ctrl_loop_service(&loop_));\n"
             "    loop_.clock = clock;\n    EXPECT_EQ(probe.took, due_c + std::string(CTRL_LOOP_RX_PER_PASS, 'D'))")
CODE_OLD, CODE_NEW = "\t\tl->rx_cap = due;\n", "\t\tl->rx_cap = 1u;\n"


def one(job: tuple) -> str:
    repo, root, logs, name, strong, cap_one = job
    sys.path[:0] = [str(Path(repo) / "sw/firmware/ctrl/test"), str(Path(repo) / "sw/firmware/gtest")]
    import ctrl_arms
    import ctrl_mutants
    import fw_gtest
    from ctrl_build import Tree
    from ctrl_mutant import Mutant
    from ctrl_reuse import cut_reuse
    root = Path(root) / name
    reuse = root / "reuse"
    reuse.mkdir(parents=True, exist_ok=True)
    cut_reuse(reuse)
    old, new = (CODE_OLD, CODE_NEW) if cap_one else ("\t\tl->rx_cap = cap;\n", "\t\tl->rx_cap = cap;\n")
    ctrl, stack = ctrl_mutants.plant(Mutant(name, "loop/ctrl_loop.c", old, new, "port", "", ""), root)
    if strong:
        t = ctrl / TEST
        text = t.read_text(encoding="utf-8")
        assert text.count(HELD_OLD) == 1 and text.count(CLOCK_OLD) == 1, "test fixtures not found once"
        t.write_text(text.replace(HELD_OLD, HELD_NEW).replace(CLOCK_OLD, CLOCK_NEW), encoding="utf-8")
        # the harness compiles its tests from the checkout's test/ (ctrl_build.test_source): read this copy's instead
        import ctrl_build
        ctrl_build.test_source = lambda n, _t=ctrl / "test": _t / n
    out = ctrl_arms.arm_port(Tree(ctrl, root / "work" / "build", reuse, fw_gtest.Build(jobs=2), stack))
    (Path(logs) / f"{name}.log").write_text(out.log, encoding="utf-8")
    fails = [ln.strip() for ln in out.log.splitlines() if "[FAIL]" in ln]
    return f"{name}: rc={out.rc}, {len(fails)} fail(s)" + "".join(f"\n    {f}" for f in fails)


def main() -> int:
    repo, root, logs = (Path(a) for a in sys.argv[1:4])
    logs.mkdir(parents=True, exist_ok=True)
    jobs = [(str(repo), str(root), str(logs), f"{'strong' if s else 'head'}-test-{'cap-one' if c else 'clean'}", s, c)
            for s in (False, True) for c in (False, True)]
    # one process a run: a strong run patches the harness's test_source in its own process alone
    with ProcessPoolExecutor(max_workers=4, max_tasks_per_child=1) as pool:
        for line in pool.map(one, jobs):
            print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
