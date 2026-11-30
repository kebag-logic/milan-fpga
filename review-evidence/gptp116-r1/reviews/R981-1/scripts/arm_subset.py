#!/usr/bin/env python3
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Run a subset of the FPGA-gPTP engine mutation arm through its own driver.

What it does
    Imports `mutants.py` from the given engine suite directory, replaces its
    mutant list with the #116 controls (`--set p116`), a reviewer probe
    mutant (`--set over-release`) or the arm's own list from index `--from`
    on (`--set tail`), and calls the arm's own `main`, so
    the clean control, the staging, the build, the harness run and the
    named-check grading are exactly the arm's. Nothing in the suite
    directory is written; the arm stages under TMPDIR.

Why
    The whole arm (180 entries) takes hours on a loaded host. The #116
    controls and the probe mutant can be graded on their own, by the same
    code, while the whole arm runs beside them; `tail` lets a second driver
    take the end of the list while the first one covers its start.

    The over-release probe drops the frame's capture flag from the release
    countdown's arm condition, so the EOF of a frame that started while the
    context was owned also arms a release. If the arm reports it SURVIVED,
    the suite does not pin that boundary.

Usage
    arm_subset.py --engine DIR --set {p116,over-release,tail} [--from K]
                  [--jobs N]
"""
import argparse
import sys
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--engine", type=Path, required=True,
                    help="tb/verilator/engine of the tree under test")
    ap.add_argument("--set", choices=("p116", "over-release", "tail"),
                    required=True)
    ap.add_argument("--from", dest="start", type=int, default=0,
                    help="with --set tail: the first list index to run")
    ap.add_argument("--jobs", default="3")
    a = ap.parse_args()
    sys.path.insert(0, str(a.engine.resolve()))
    import mutants                                   # noqa: E402
    from p116_mutants import P116_MUTATIONS, ARM, ENGINE, lost  # noqa: E402
    if a.set == "p116":
        mutants.MUTATIONS = list(P116_MUTATIONS)
    elif a.set == "tail":
        print(f"arm entries {a.start}..{len(mutants.MUTATIONS) - 1} of "
              f"{len(mutants.MUTATIONS)}")
        mutants.MUTATIONS = mutants.MUTATIONS[a.start:]
    else:
        mutants.MUTATIONS = [
            ("the release countdown arms on every EOF, captured or not",
             ENGINE, ARM, ARM.replace("if (ann_frame_capture_r)",
                                      "if (1'b1)"),
             lost("67 octets")),
        ]
    return mutants.main(["--jobs", a.jobs])


if __name__ == "__main__":
    sys.exit(main())
