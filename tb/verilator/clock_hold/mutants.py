#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Plants one defect at a time in the rule on uncertain PTP time; each must fail the check that it names.

  mutants.py [--mdir DIR] [--jobs N] [--phases N] [--select NAME ...]

A defect is planted in a copy of its source file, which the suite's own recipe then builds. It is caught only by a
[FAIL] line of the named check, at each of the `--phases` places in the servo's window: a build error, a crash or
another failed check is no catch.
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
           "QUEUE_SRC": RTL / "ieee1722/aaf/KL_render_queue.sv",
           "DEPKT_SRC": RTL / "ieee1722/aaf/KL_aaf_rx_depacketizer.sv"}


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
UNLOCKS = "unlocks of the clock domain"
HOLDS = "the number of holds"
HOLD_START = "each hold begins at its first uncertain moment"
HOLD_END = "each hold that ends does so with the 21st quarter of certain time"
MOVES = "the slips, and their frames"
WHEN = "the sound slips only when the hold ends, or where the row makes it"
HEARD = "real samples are heard but for lost PDUs and the slip"

PLANTS = (
    Plant("the rate goes to the servo in a hold", "DP_SRC",
          "ref_rate_valid_w && !mclk_hold_w;", "ref_rate_valid_w;", "crf", "change", CLOCK),
    Plant("a new uncertain moment does not restart the timer", "HOLD_SRC",
          "if (uncertain_w)                       left_r", "if (uncertain_w && (state_r != HOLD_S)) left_r",
          "aaf", "changes-for-5s", HOLD_ENDS),
    Plant("a hold without an end", "HOLD_SRC",
          "if (age_r == '0) ", "if (1'b0) ", "crf", "tu-for-20s", UNLOCKS),
    Plant("a hold that ends with its 61st quarter keeps the lock", "HOLD_SRC",
          "if (age_r == '0) ", "if ((age_r == '0) && ((left_r != '0) || uncertain_w)) ",
          "aaf", "tu-to-the-61st", UNLOCKS),
    Plant("the lock is given up a quarter late", "HOLD_SRC",
          "LOST_QTICK_P = 61", "LOST_QTICK_P = 62", "crf", "tu-for-20s",
          "the unlock comes with the 61st quarter of the hold"),
    Plant("the hold ends a quarter late", "HOLD_SRC",
          "HOLD_QTICK_P = 21", "HOLD_QTICK_P = 22", "aaf", "alone-talker-tu",
          HOLD_END),
    Plant("after the first hold only the fall of the talker's tu starts one", "HOLD_SRC",
          "wire src_u_w = src_tu_i ? !src_old_r : src_q_r;",
          "logic held_r;\n  always_ff @(posedge clk_i) held_r <= rst_n && (held_r || (state_r == HOLD_S));\n"
          "  wire src_u_w = src_tu_i ? !src_old_r && !(held_r && (state_r == FOLLOW_S)) : src_q_r;",
          "aaf", "two-holds", HOLD_START),
    Plant("after the first hold one begins only with a quarter", "HOLD_SRC",
          "wire uncertain_w = src_u_w || own_u_w;",
          "logic held_r;\n  always_ff @(posedge clk_i)\n"
          "    held_r <= rst_n && (state_r != FREE_S) && (held_r || (state_r == HOLD_S));\n"
          "  wire uncertain_w = (src_u_w || own_u_w) && !(held_r && (state_r == FOLLOW_S) && !qtick_i);",
          "aaf", "two-holds", HOLD_START),
    Plant("only the first hold ends a quarter late", "HOLD_SRC",
          "wire uncertain_w = src_u_w || own_u_w;",
          "logic held_r, tail_r;\n  always_ff @(posedge clk_i) begin\n"
          "    held_r <= rst_n && (held_r || ((state_r == HOLD_S) && (left_r == '0)));\n"
          "    tail_r <= src_u_w || own_u_w || (tail_r && !qtick_i);\n  end\n"
          "  wire uncertain_w = src_u_w || own_u_w || (tail_r && !held_r);",
          "aaf", "two-holds", HOLD_END),
    Plant("only the fall of the talker's tu counts", "HOLD_SRC",
          "src_tu_i ? !src_old_r : src_q_r", "src_tu_i ? 1'b0 : src_q_r", "aaf", "alone-talker-tu",
          HOLD_START),
    Plant("no sample is ever stored", "QUEUE_SRC",
          "we0_w = pw0_w || inval_w;\n    we1_w = pw1_w || inval_w;", "we0_w = inval_w;\n    we1_w = inval_w;",
          "aaf", "better-grandmaster", "the sound runs when the row begins"),
    Plant("a hold before the lock", "DP_SRC",
          ".servo_lock_i (mcsrv_locked_w),", ".servo_lock_i (1'b1),",
          "aaf", "bind-tu-falls", "no hold"),
    Plant("the talker's tu at the lock counts", "HOLD_SRC",
          "src_old_r <= src_tu_i;", "src_old_r <= 1'b0;", "aaf", "tu-first-our-change", HOLD_ENDS),
    Plant("our own verdict at the lock counts", "HOLD_SRC",
          "own_old_r <= own_tu_i;", "own_old_r <= 1'b0;", "aaf", "alone-talker-tu", HOLD_ENDS),
    Plant("the talker's tu at the lock never counts again", "HOLD_SRC",
          "if (!src_tu_i) src_old_r <= 1'b0;", "", "aaf", "tu-first-returns", UNLOCKS),
    Plant("the fall of our own verdict does not count if it was 1 at the lock", "HOLD_SRC",
          "own_tu_i ? !own_old_r : own_q_r", "own_tu_i ? !own_old_r : (own_q_r && !own_old_r)",
          "crf", "alone-then-grandmaster", HOLDS),
    Plant("the 15 s are counted over all holds since the lock", "HOLD_SRC",
          "if (state_r != HOLD_S)                 age_r <= LOST_W_C'(LOST_QTICK_P);\n      else if (qtick_i) ",
          "if (state_r == FREE_S)                 age_r <= LOST_W_C'(LOST_QTICK_P);\n"
          "      else if (qtick_i && (state_r == HOLD_S)) ", "aaf", "two-holds", UNLOCKS),
    Plant("our own verdict does not count", "HOLD_SRC",
          "wire uncertain_w = src_u_w || own_u_w;", "wire uncertain_w = src_u_w;", "aaf", "own-verdict", CLOCK),
    Plant("every PDU goes by its timestamp", "QUEUE_SRC",
          "count_r   <= hdr_count_i;", "count_r   <= 1'b0;", "aaf", "better-grandmaster", HEARD),
    Plant("after the first counted PDU every PDU is counted, for ever", "QUEUE_SRC",
          "count_r   <= hdr_count_i;", "count_r   <= hdr_count_i || count_r;", "aaf", "ten-frames-ahead",
          "the sound is at the timestamps' place in the end"),
    Plant("after the first counted PDU every PDU is counted, between two holds too", "QUEUE_SRC",
          "count_r   <= hdr_count_i;", "count_r   <= hdr_count_i || count_r;", "aaf", "tu-first-returns",
          "the sound is at the timestamps' place between two holds"),
    Plant("a place beyond the queue is a jump back over samples that wait", "QUEUE_SRC",
          ": beyond_w ? P_EARLY_S : P_OK_S;\n        if (near_w || (", ": P_OK_S;\n        if (near_w || far_w || (",
          "aaf", "jump-of-10-then-lost", "no sample is older than the one before it"),
    Plant("a new start believes a timestamp that is seconds in the future", "QUEUE_SRC",
          "no_time_r <= !hdr_tv_i || d_late_w || d_far_w;", "no_time_r <= !hdr_tv_i || d_late_w;",
          "aaf", "jump-of-100-near-by-wrap", MOVES),
    Plant("a new start believes a timestamp that is seconds in the past", "QUEUE_SRC",
          "no_time_r <= !hdr_tv_i || d_late_w || d_far_w;", "no_time_r <= !hdr_tv_i || d_far_w;",
          "aaf", "jump-of-100-late-by-wrap", MOVES),
    Plant("the depacketizer never says tu", "DEPKT_SRC",
          "tu_r  <= vlan_r ? ff_data[40] : ff_data[8];", "tu_r  <= 1'b0;", "aaf", "tu-first-apart", SLIPS),
    Plant("sequence_num from the next octet, behind a VLAN tag", "DEPKT_SRC",
          "seq_r <= vlan_r ? fbyte(ff_data, 3'd4)", "seq_r <= vlan_r ? fbyte(ff_data, 3'd5)",
          "aaf", "better-grandmaster", DROPPED),
    Plant("sequence_num from the next octet, without a tag", "DEPKT_SRC",
          "fbyte(ff_data, 3'd4) : fbyte(ff_data, 3'd0);", "fbyte(ff_data, 3'd4) : fbyte(ff_data, 3'd1);",
          "crf", "better-grandmaster", DROPPED),
    Plant("the queue is not told of the talker's tu", "DP_SRC",
          "(dpkt_hdr_tu_w || mclk_hold_w),", "(mclk_hold_w),", "crf", "tu-first-apart", SLIPS),
    Plant("the queue is not told of the hold", "DP_SRC",
          "(dpkt_hdr_tu_w || mclk_hold_w),", "(dpkt_hdr_tu_w),", "aaf", "two-lost", HEARD),
    Plant("the timestamps place the sound before the hold ends", "DP_SRC",
          "(dpkt_hdr_tu_w || mclk_hold_w),", "(dpkt_hdr_tu_w),", "aaf", "ten-frames-ahead", WHEN),
    Plant("the samples go to the first Stream Input", "DP_SRC",
          ".s_tuser_i    (dpkt_pcm_tuser_w),", ".s_tuser_i    (4'd0),", "aaf", "nothing",
          "the sound runs when the row begins"),
    Plant("a lost PDU is not counted", "QUEUE_SRC",
          "acc_r <= FW_C'(lost_w);", "acc_r <= '0;", "aaf", "one-in-1000-lost", SLIPS),
    Plant("a repeated PDU counts as 255 lost ones", "QUEUE_SRC",
          "stale_r <= (32'(acc_r) > LOST_MAX_C);", "stale_r <= 1'b0;", "aaf", "repeated", DROPPED),
    Plant("a late PDU counts as 254 lost ones", "QUEUE_SRC",
          "stale_r <= (32'(acc_r) > LOST_MAX_C);", "stale_r <= 1'b0;", "aaf", "swapped", DROPPED),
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


def survives(plant: Plant, mdir: Path, phases: int) -> str | None:
    """Runs the plant's row; the reason if the named check did not fail at each place."""
    why = build(plant, mdir)
    if why:
        return why
    run = subprocess.run([str(mdir / "Vclock_hold"), "--source", plant.reference, "--row", plant.row,
                          "--phases", str(phases)], capture_output=True, text=True, check=False)
    lines = {line.strip() for line in run.stdout.splitlines()}
    caught = all(f"[FAIL] {plant.reference} {plant.row} @{n}: {plant.check}" in lines for n in range(phases))
    return None if run.returncode == 1 and caught else run.stdout + run.stderr


def main() -> int:
    """Runs the plants; 1 if one of them was not caught."""
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("--mdir", type=Path, help="keep the builds here")
    options.add_argument("--jobs", type=int, default=4)
    options.add_argument("--phases", type=int, choices=range(1, 5), default=1)
    options.add_argument("--select", nargs="+", choices=[p.name for p in PLANTS])
    given = options.parse_args()
    plants = [p for p in PLANTS if not given.select or p.name in given.select]
    caught = 0
    with mutant_stage.directory("clock-hold-mutants-") as stage, cf.ThreadPoolExecutor(given.jobs) as pool:
        root = given.mdir or Path(stage)
        runs = {pool.submit(survives, p, root / f"obj_{PLANTS.index(p)}", given.phases): p for p in plants}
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
