#!/usr/bin/env python3
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Run the split platform's host test arms (plat, platboot at one and two interfaces, platmap, platrv32) on one
firmware tree.

Review probe for PR #1036 (#1032). The arms are the repository's own (sw/firmware/ctrl/test/plat_arms.py) and
are imported from CHECKOUT; only the firmware sources come from SRC, so a planted copy of sw/firmware/ctrl is
graded by the unchanged tests, as the repository's mutation campaign grades its plants.

Usage: plat_arms_run.py CHECKOUT SRC OUT
Exit 0 when every arm passes, 1 when one fails, 2 on a build refusal. Each arm's log is written to OUT/<arm>.log.
"""
from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    """Build and run the three arms on SRC, printing one verdict line per arm."""
    checkout, src, out = (Path(a).resolve() for a in sys.argv[1:4])
    sys.path.insert(0, str(checkout / "sw/firmware/ctrl/test"))
    sys.path.insert(0, str(checkout / "sw/firmware/gtest"))
    import fw_gtest  # noqa: E402
    import plat_arms  # noqa: E402
    from ctrl_build import Refusal, Tree  # noqa: E402
    out.mkdir(parents=True, exist_ok=True)
    tree = Tree(src, out / "build", out / "reuse", fw_gtest.Build(jobs=4))
    worst = 0
    for name, arm in (("plat", lambda: plat_arms.arm_plat(tree)),
                      ("platboot1", lambda: plat_arms.arm_platboot(tree, 1)),
                      ("platboot2", lambda: plat_arms.arm_platboot(tree, 2)),
                      ("platmap", lambda: plat_arms.arm_platmap(tree)),
                      ("platrv32", lambda: plat_arms.arm_platrv32(tree, True))):
        try:
            outcome = arm()
        except Refusal as exc:
            print(f"REFUSED {name}: {exc}")
            worst = 2
            continue
        (out / f"{name}.log").write_text(outcome.log)
        print(f"{'PASS' if outcome.rc == 0 else 'FAIL'} {name} rc={outcome.rc}")
        worst = max(worst, 1 if outcome.rc else 0)
    return worst


if __name__ == "__main__":
    sys.exit(main())
