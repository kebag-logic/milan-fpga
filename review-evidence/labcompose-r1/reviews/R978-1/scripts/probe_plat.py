#!/usr/bin/env python3
"""probe_plat.py - run the split platform's host arm on a disposable copy, with reviewer probes planted.

What it does: builds and runs one platform arm (plat_arms.py's `platboot1` by default) of the control firmware's
host gate from a DISPOSABLE COPY of the reviewed tree, once per probe. A probe is a list of text edits to files
under sw/firmware/ctrl of that copy (the firmware) made in a planted copy of the firmware tree, exactly as the
repository's own campaign plants a defect (ctrl_mutants.plant). Reviewer-added tests live in the copy's own
test_plat_phy.cpp, which the arm compiles from the copy.

Inputs:  --repo   the disposable copy (its sw/firmware/ctrl/test modules are imported, never the review clone's)
         --work   an empty scratch directory for builds
         --spec   a JSON file: [{"name": str, "edits": [{"path": str, "old": str, "new": str}, ...]}, ...]
                  ("edits": [] runs the copy as it is)
         --arm    plat | platboot1 | platboot2
         --filter a substring: only [FAIL] lines containing it are printed (default: all)
Outputs: per probe, the arm's exit status and its [FAIL] lines on stdout. Exit 0 unless a probe is refused.

Run:     python3 probe_plat.py --repo <copy> --work <dir> --spec probes.json
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path


def main() -> int:
    """Run every probe of the spec; print each arm's verdict and failing checks."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--arm", default="platboot1", choices=("plat", "platboot1", "platboot2"))
    parser.add_argument("--filter", default="")
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()
    tests = args.repo.resolve() / "sw/firmware/ctrl/test"
    if not (tests / "plat_arms.py").is_file():
        parser.error(f"{args.repo} is not a copy of the tree")
    sys.path.insert(0, str(tests))
    from ctrl_build import CTRL, STACK, STACK_PARTS, Refusal, Tree  # noqa: E402  (puts the harness on the path)
    import fw_gtest  # noqa: E402  the copy's harness
    import plat_arms  # noqa: E402
    from ctrl_reuse import cut_reuse  # noqa: E402

    arms = {"plat": plat_arms.arm_plat, "platboot1": lambda tree: plat_arms.arm_platboot(tree, 1),
            "platboot2": lambda tree: plat_arms.arm_platboot(tree, 2)}
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    reuse = cut_reuse(work / "reuse").parent
    build = fw_gtest.Build(jobs=args.jobs)
    refused = 0
    for probe in json.loads(args.spec.read_text(encoding="utf-8")):
        copy, stack = work / "plant" / "ctrl", work / "plant" / "tsn-c-stack"
        for old in (copy, stack):
            if old.exists():
                shutil.rmtree(old)
        shutil.copytree(CTRL, copy, ignore=shutil.ignore_patterns("__pycache__"))
        for part in STACK_PARTS:
            shutil.copytree(STACK / part, stack / part)
        bad = False
        for edit in probe["edits"]:
            target = copy / edit["path"]
            text = target.read_text(encoding="utf-8")
            if text.count(edit["old"]) != 1:
                print(f"REFUSED {probe['name']}: its text occurs {text.count(edit['old'])} times in {edit['path']}")
                bad = True
                break
            target.write_text(text.replace(edit["old"], edit["new"]), encoding="utf-8")
        if bad:
            refused += 1
            continue
        try:
            outcome = arms[args.arm](Tree(copy, work / "build", reuse, build, stack))
            rc, log = outcome.rc, outcome.log
        except Refusal as exc:
            rc, log = 2, f"refused: {exc}"
        fails = [ln.strip() for ln in log.splitlines() if "[FAIL]" in ln and args.filter in ln]
        print(f"PROBE {probe['name']}: arm {args.arm} rc={rc}, {len(fails)} failing check line(s)")
        for line in fails[:12]:
            print(f"    {line[:260]}")
        if rc not in (0, 1):
            print("    " + log.strip()[-1500:].replace("\n", "\n    "))
        sys.stdout.flush()
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
