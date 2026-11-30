#!/usr/bin/env python3
"""Run the firmware's port, portable and gptp arms on PR #966's head, then the port arm on copies with planted defects.

Usage: python3 -B admission_plants.py REPO SCRATCH [--plants-only]
REPO is the review clone at the exact head; SCRATCH a disposable directory. The arms are the gate's own
(ctrl_arms.arm_port, ctrl_arms.arm_portable, gptp_arms.arm_gptp), imported from REPO. Each plant edits one line of a
copy of sw/firmware/ctrl (never REPO) and prints the arm's rc and the failing assertion messages, so a plant no test
catches shows rc 0. The plants are the reviewer's own, aimed at THE ADMISSION's behaviour the delta claims:
  open-ignored   the stated channel served even while tier 1's first channel left records
  due-one        the stated channel served one record a pass, not its due
  boundary       a record admitted only with more than its cost left (<= in place of <)
  udiv-short     the port's divide one iteration short
"""
import shutil
import sys
from pathlib import Path

REPO, SCRATCH = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
TEST = REPO / "sw/firmware/ctrl/test"
sys.path[:0] = [str(TEST), str(REPO / "sw/firmware/gtest"), str(REPO / "scripts")]
import fw_gtest  # noqa: E402
from ctrl_build import CTRL, Tree  # noqa: E402
import ctrl_arms  # noqa: E402
import gptp_arms  # noqa: E402

PLANTS = {
    "open-ignored": ("loop/ctrl_loop.c", "\tif (open) {\n\t\tconst uint32_t cap = l->rx_cap;",
                     "\tif (open || true) {\n\t\tconst uint32_t cap = l->rx_cap;"),
    "due-one": ("loop/ctrl_loop.c", "work += service_rx(l, ch, due, l->deadline, false);",
                "work += service_rx(l, ch, 1u, l->deadline, false);"),
    "boundary": ("loop/ctrl_loop.c", "if ((int32_t)(l->deadline - now - l->rx[ch].cost_us) < 0) {",
                 "if ((int32_t)(l->deadline - now - l->rx[ch].cost_us) <= 0) {"),
    "udiv-short": ("gptp/gptp.c", "for (int i = 0; i < 64; i++) {", "for (int i = 0; i < 63; i++) {"),
}


def summary(outcome) -> str:
    lines = outcome.log.splitlines()
    head = [l for l in lines if "PASSED  ]" in l or "FAILED  ]" in l][:4]
    fails = sorted({l.strip() for l in lines if "[FAIL]" in l})[:6]
    return f"rc {outcome.rc}; {head}; {fails}"


def tree(src: Path, tag: str) -> Tree:
    return Tree(src, SCRATCH / f"out-{tag}", SCRATCH / f"reuse-{tag}", fw_gtest.Build(jobs=8))


def main() -> int:
    SCRATCH.mkdir(parents=True, exist_ok=True)
    print(f"head tree {CTRL}")
    if "--plants-only" not in sys.argv:
        print("head port", summary(ctrl_arms.arm_port(tree(CTRL, "head-port"))))
        print("head portable", summary(ctrl_arms.arm_portable(tree(CTRL, "head-portable"))))
        print("head gptp", summary(gptp_arms.arm_gptp(tree(CTRL, "head-gptp"))))
    for name, (rel, old, new) in PLANTS.items():
        copy = SCRATCH / f"plant-{name}"
        if copy.exists():
            shutil.rmtree(copy)
        shutil.copytree(CTRL, copy, ignore=shutil.ignore_patterns("__pycache__"))
        path = copy / rel
        text = path.read_text()
        assert text.count(old) == 1, f"{name}: needle found {text.count(old)} times"
        path.write_text(text.replace(old, new))
        arm = gptp_arms.arm_gptp if rel.startswith("gptp/") else ctrl_arms.arm_port
        print(f"plant {name}", summary(arm(tree(copy, name))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
