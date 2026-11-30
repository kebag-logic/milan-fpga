#!/usr/bin/env python3
"""Plant the committed admission mutants and the reviewer's own, one at a time, and run the port arm (R884-7 probe).

What it does: for each named entry of ctrl_mutants.MUTANTS, and for each reviewer plant below, copies the checkout's
sw/firmware/ctrl tree into the work directory, applies the one edit (its needle must occur exactly once), builds and
runs ctrl_arms.arm_port on the copy, and prints whether the arm failed and which Loop tests failed.
Inputs: --repo, the checkout with submodules; --work, an empty scratch directory outside the checkout.
Output: one line per plant: `<name> rc=<n> failed=[tests]`; exit 0 always (the reader judges).
Run: python3 admission_mutants.py --repo . --work /scratch/dir
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

COMMITTED = ("admission-ignored", "admission-not-last")
#: Reviewer plants: (name, file under the ctrl tree, needle, replacement).
OWN = (
    # the gptp adapter never states its channel's cost (the port arm does not build gptp_mbx.c, so this plant shows
    # only that no test of this arm depends on the binding)
    ("attach-states-no-cost", "gptp/gptp_mbx.c", "\tctrl_loop_set_rx_cost(l, MBX_CH_GPTP, GPTP_MBX_RECORD_US);\n", ""),
    # the stated channel served although tier 1's first channel left records it would take
    ("served-while-first-left-records", "loop/ctrl_loop.c", "\tif (open) {\n\t\tconst uint32_t cap = l->rx_cap;",
     "\tif (open || true) {\n\t\tconst uint32_t cap = l->rx_cap;"),
    # the stated channel's take past its due: every record the share holds, not the due
    ("served-past-its-due", "loop/ctrl_loop.c", "work += service_rx(l, ch, due, l->deadline, false);",
     "work += service_rx(l, ch, CTRL_LOOP_DRAIN_RECORDS, l->deadline, false);"),
    # the cap the others' takes left is not restored after the stated channel's take
    ("cap-not-restored", "loop/ctrl_loop.c", "\t\tl->rx_cap = cap;\n\t}\n#endif\n",
     "\t\t(void)cap;\n\t}\n#endif\n"),
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    repo = args.repo.resolve()
    sys.path[:0] = [str(repo / "sw/firmware/ctrl/test"), str(repo / "sw/firmware/gtest")]
    import ctrl_arms
    import ctrl_build
    import ctrl_mutants
    plants = [(m.name, m.path, m.old, m.new) for m in ctrl_mutants.MUTANTS if m.name in COMMITTED]
    if len(plants) != len(COMMITTED):
        parser.error("a committed admission mutant is missing from ctrl_mutants.MUTANTS")
    for name, path, needle, replacement in [("unplanted", None, "", ""), *plants, *OWN]:
        copy = args.work / name / "ctrl"
        shutil.copytree(ctrl_build.CTRL, copy)
        if path is not None:
            text = (copy / path).read_text()
            if text.count(needle) != 1:
                print(f"{name} REFUSED: needle occurs {text.count(needle)} times in {path}")
                continue
            (copy / path).write_text(text.replace(needle, replacement))
        try:
            outcome = ctrl_arms.arm_port(ctrl_build.Tree(copy, args.work / name / "build", args.work / name / "reuse"))
        except ctrl_build.Refusal as refusal:
            print(f"{name} DOES NOT BUILD: {str(refusal).splitlines()[-3][:160]}")
            continue
        failed = sorted(set(re.findall(r"\[  FAILED  \] (Loop\.\w+)", outcome.log)))
        print(f"{name} rc={outcome.rc} failed={failed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
