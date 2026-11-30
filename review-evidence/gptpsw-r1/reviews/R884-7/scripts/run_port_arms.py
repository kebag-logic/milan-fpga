#!/usr/bin/env python3
"""Run the firmware host gate's `port` and `portable` arms of a checkout (R884-7 reviewer probe).

What it does: builds and runs test_port_loop.cpp twice with the checkout's own builders (ctrl_arms.arm_port, the
loop with THE ADMISSION; ctrl_arms.arm_portable, the loop as a plain image builds it) and prints each arm's verdict.
Inputs: --repo, a milan-fpga checkout with its submodules; --out, an empty build directory outside the checkout.
Output: one line per arm (`arm rc=<n> <tally line>`); exit 0 only when both pass. With --log, each arm's full log
is written to <out>/<arm>.log.
Run: python3 run_port_arms.py --repo /path/to/checkout --out /path/to/scratch/port-arms
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    test_dir = args.repo.resolve() / "sw/firmware/ctrl/test"
    if not (test_dir / "ctrl_arms.py").is_file():
        parser.error(f"{test_dir} holds no ctrl_arms.py")
    args.out.mkdir(parents=True, exist_ok=True)
    sys.path[:0] = [str(test_dir), str(args.repo.resolve() / "sw/firmware/gtest")]
    import ctrl_arms
    import ctrl_build
    tree = ctrl_build.Tree(ctrl_build.CTRL, args.out / "build", args.out / "reuse")
    failed = 0
    for arm in (ctrl_arms.arm_port, ctrl_arms.arm_portable):
        outcome = arm(tree)
        (args.out / f"{outcome.arm}.log").write_text(outcome.log)
        tally = [line for line in outcome.log.splitlines() if "PASSED" in line or "FAILED" in line or "tests ran" in line]
        print(f"{outcome.arm} rc={outcome.rc} {' | '.join(tally[-3:])}")
        failed += outcome.rc != 0
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
