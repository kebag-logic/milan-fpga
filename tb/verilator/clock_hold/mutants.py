#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Plants one defect at a time in the rule on uncertain PTP time; each must fail the check that it names.

  mutants.py [--mdir DIR] [--jobs N] [--select NAME ...]

A defect is planted in a copy of its source file, which the suite's own recipe then builds. It is caught only by a
[FAIL] line of the named check: a build error, a crash or another failed check is no catch.
"""

import argparse
import concurrent.futures as cf
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "../../../scripts"))
import mutant_stage  # noqa: E402

RTL = HERE / "../../../hdl"
#: the Makefile variable that names a source file -> that file
SOURCES = {"DP_SRC": RTL / "milan/milan_datapath.sv",
           "HOLD_SRC": RTL / "ieee1722/crf/KL_media_clock_hold.sv",
           "QUEUE_SRC": RTL / "ieee1722/aaf/KL_render_queue.sv"}


class Plant(NamedTuple):
    """One defect: `old` becomes `new` in a source file, and `check` of a row must fail."""

    name: str
    source: str
    old: str
    new: str
    reference: str
    row: str
    check: str


CLOCK = "the audio clock stays with the talker's"
SLIPS = "the sound slips at most as often as allowed"
DROPPED = "a repeated or late PDU is dropped, and no other"
HOLD_ENDS = "the hold ends"

PLANTS = (
    Plant("the rate goes to the servo in a hold", "DP_SRC",
          "ref_rate_valid_w && !mclk_hold_w;", "ref_rate_valid_w;", "crf", "change", CLOCK),
    Plant("a new uncertain moment does not restart the timer", "HOLD_SRC",
          "if (uncertain_w)                       left_r", "if (uncertain_w && (state_r != HOLD_S)) left_r",
          "aaf", "changes-for-5s", HOLD_ENDS),
    Plant("a hold without an end", "HOLD_SRC",
          "else if (age_r == '0) ", "else if (1'b0) ", "crf", "tu-for-20s", "unlocks of the clock domain"),
    Plant("a hold before the lock", "DP_SRC",
          ".servo_lock_i (mcsrv_locked_w),", ".servo_lock_i (1'b1),",
          "aaf", "bind-tu-falls", "no hold"),
    Plant("the talker's tu at the lock counts", "HOLD_SRC",
          "src_old_r <= src_tu_i;", "src_old_r <= 1'b0;", "aaf", "tu-first-our-change", HOLD_ENDS),
    Plant("our own verdict at the lock counts", "HOLD_SRC",
          "own_old_r <= own_tu_i;", "own_old_r <= 1'b0;", "aaf", "alone-talker-tu", HOLD_ENDS),
    Plant("our own verdict does not count", "HOLD_SRC",
          "wire uncertain_w = src_u_w || own_u_w;", "wire uncertain_w = src_u_w;", "aaf", "own-verdict", CLOCK),
    Plant("every PDU goes by its timestamp", "QUEUE_SRC",
          "count_r   <= hdr_count_i;", "count_r   <= 1'b0;", "aaf", "better-grandmaster", SLIPS),
    Plant("a lost PDU is not counted", "QUEUE_SRC",
          "acc_r <= FW_C'(lost_w);", "acc_r <= '0;", "aaf", "one-in-1000-lost", SLIPS),
    Plant("a repeated PDU counts as 255 lost ones", "QUEUE_SRC",
          "stale_r <= (32'(acc_r) > LOST_MAX_C);", "stale_r <= 1'b0;", "aaf", "repeated", DROPPED),
    Plant("a late PDU counts as 254 lost ones", "QUEUE_SRC",
          "stale_r <= (32'(acc_r) > LOST_MAX_C);", "stale_r <= 1'b0;", "aaf", "swapped", DROPPED),
    Plant("the count goes on from the highest frame, not from the last PDU", "QUEUE_SRC",
          "wire        lw_set_w   = st0_w || st1_w;",
          "wire [FW_C-1:0] lwd_w  = fnew_w - lw_in_w;\n"
          "  wire        lw_set_w   = (st0_w || st1_w) && (!lwv_in_w || (!lwd_w[FW_C-1] && (lwd_w != '0)));",
          "aaf", "tu-first-apart", SLIPS),
)


def build(plant: Plant, mdir: Path) -> str | None:
    """Builds the bench with the defect in it; the reason if that fails."""
    source = SOURCES[plant.source]
    text = source.read_text()
    if text.count(plant.old) != 1:
        return f"{plant.old!r} is {text.count(plant.old)} times in {source.name}, not once"
    mdir.mkdir(parents=True, exist_ok=True)
    planted = mdir / source.name
    planted.write_text(text.replace(plant.old, plant.new))
    made = subprocess.run(["make", "-s", "-C", str(HERE), "build", f"MDIR={mdir}", f"{plant.source}={planted}"],
                          capture_output=True, text=True, check=False)
    return f"it does not build:\n{(made.stdout + made.stderr)[-2000:]}" if made.returncode else None


def survives(plant: Plant, mdir: Path) -> str | None:
    """Runs the plant's row; the reason if the named check did not fail."""
    why = build(plant, mdir)
    if why:
        return why
    run = subprocess.run([str(mdir / "Vclock_hold"), "--source", plant.reference, "--row", plant.row],
                         capture_output=True, text=True, check=False)
    failed = f"[FAIL] {plant.reference} {plant.row} @0: {plant.check}"
    return None if run.returncode == 1 and failed in run.stdout else run.stdout + run.stderr


def main() -> int:
    """Runs the plants; 1 if one of them was not caught."""
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--mdir", type=Path, help="keep the builds here")
    options.add_argument("--jobs", type=int, default=4)
    options.add_argument("--select", nargs="+", choices=[p.name for p in PLANTS])
    given = options.parse_args()
    plants = [p for p in PLANTS if not given.select or p.name in given.select]
    caught = 0
    with mutant_stage.directory("clock-hold-mutants-") as stage, cf.ThreadPoolExecutor(given.jobs) as pool:
        root = given.mdir or Path(stage)
        runs = {pool.submit(survives, p, root / f"obj_{PLANTS.index(p)}"): p for p in plants}
        for run in cf.as_completed(runs):
            plant, why = runs[run], run.result()
            caught += why is None
            verdict = "FAIL" if why else "PASS"
            print(f"[{verdict}] {plant.name}: {plant.reference} {plant.row}: {plant.check}", flush=True)
            if why:
                print(why)
    print(f"clock_hold mutants: {caught}/{len(plants)} caught")
    return 0 if caught == len(plants) else 1


if __name__ == "__main__":
    sys.exit(main())
