#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The defect controls the closed loop owns.

WHY THIS EXISTS. A green suite and a suite that cannot go red look the same
from the outside. Each control below plants ONE defect the design is
supposed to refuse, requires this suite to notice, and restores the exact
source afterwards - verified, not assumed. A control that leaves the suite
green is a finding about the suite.

WHAT IS HERE AND WHAT IS NOT. Only the defects that need the SHIPPING MAC
and the two real seams to show up: the observation point itself, the number
of register stages between the launch and the capture, and the measured
cycle distance that refuses a fragmented frame. The ledger's ownership,
recovery and PHC-history controls live with the plane-slice suite, which
carries them at a fraction of the build cost.

Each control names the check it must break, and the run prints whether that
check really failed rather than only that something did.

Usage:
    python3 mutants.py            # every control
    python3 mutants.py --list     # name them and change nothing

Exit 0 = every control was caught and every source restored; 1 = a control
was not caught, or a file was left modified; 2 = the tree was not clean to
start with, which is a refusal rather than a mutation of unknown work.
"""

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent.parent
PLANE = REPO / "hdl" / "ieee8021as" / "gptp_plane"
WRAP = HERE / "gptp_txts_wrap.sv"
#: What each shape's last control leaves built: its defect, after the source is
#: restored. Removing them makes the next `make` rebuild rather than a direct
#: run of a stale binary report false failures.
CONTROL_BINARIES = (HERE / "obj_dir" / "Vgptp_txts_sim",
                    HERE / "obj_mii" / "Vgptp_txts_sim",
                    HERE / "obj_sw1g" / "Vgptp_txts_sim",
                    HERE / "obj_sw100" / "Vgptp_txts_sim")

#: The record carries the EXPECTED distance instead of the one the observer
#: measured, which is how a fragmented frame earns a plausible timestamp instead
#: of an abort. Both shapes carry this control: a whole frame measures 45 clocks
#: on GMII and 90 on MII, so a refusal read against the wrong one cannot fail.
DELTA_FORCED_OLD = (
    "                        oidx_r, gen_r, type_r, seq_r, delta_r,\n"
    "                        (delta_r != delta_exp_w)};")
DELTA_FORCED_NEW = (
    "                        oidx_r, gen_r, type_r, seq_r,\n"
    "                        delta_exp_w,\n"
    "                        1'b0};  // MUTATION: forced, not measured")

#: The 10/100 shape's controls (issue #829), each run on the MII build. The first
#: is the fault itself: the observer reads one octet per clock, the delimiter
#: check fails on the held preamble, no record ever comes and the engine waits
#: for one.
MII_MUTATIONS = [
    (
        "mii_observer_ignores_ready",
        PLANE / "KL_gptp_gmii_launch.sv",
        "        if (gmii_tready_i) begin\n",
        "        if (1'b1) begin  // MUTATION: one octet per clock\n",
        "launch: an isolated exchange completes",
    ),
    (
        "mii_first_symbol_term_dropped",
        PLANE / "KL_gptp_txret.sv",
        "(TXTS_DELTA_EXP_P + OBS_LAT_E_CYC_P + ETH_CYC_PER_OCTET_P - 1) * ETH_TICK_NS_P",
        "(TXTS_DELTA_EXP_P + OBS_LAT_E_CYC_P) * ETH_TICK_NS_P  // MUTATION",
        "bias: the mean error is within 1.754 ns of zero",
    ),
    (
        "mii_transmit_tick_left_at_gmii",
        WRAP,
        "      .ETH_TICK_NS_P (ETH_TICK_NS_P),\n",
        "      .ETH_TICK_NS_P (8),  // MUTATION\n",
        "launch: every reconstruction is inside the published bound",
    ),
    (
        "mii_history_guard_left_at_the_gmii_floor",
        PLANE / "KL_gptp_txret.sv",
        "(RECON_NEED_CYC_C > RECON_GUARD_CYC_P) ? RECON_NEED_CYC_C : RECON_GUARD_CYC_P;",
        "RECON_GUARD_CYC_P;  // MUTATION",
        "phc window, first symbol: that frame's own result is an explicit loss",
    ),
    (
        #: a guard that stops short of the window, which a load late in the frame
        #: does not see: only the load on the first symbol reaches back that far
        "mii_history_guard_short_of_the_window",
        PLANE / "KL_gptp_txret.sv",
        "RECON_NEED_CYC_C = TXTS_CORR_MAX_NS_C / DP_TICK_NS_P + 15;",
        "RECON_NEED_CYC_C = 170;  // MUTATION",
        "phc window, first symbol: that frame's own result is an explicit loss",
    ),
    (
        #: one cycle short of what the document states, 202 where 203 is needed
        "mii_history_guard_just_below_its_need",
        PLANE / "KL_gptp_txret.sv",
        "RECON_NEED_CYC_C = TXTS_CORR_MAX_NS_C / DP_TICK_NS_P + 15;",
        "RECON_NEED_CYC_C = TXTS_CORR_MAX_NS_C / DP_TICK_NS_P + 14;  // MUTATION",
        "phc window, first symbol: the guard reloaded to the interval and its "
        "margin",
    ),
    (
        "mii_delta_forced_not_measured",
        PLANE / "KL_gptp_gmii_launch.sv",
        DELTA_FORCED_OLD,
        DELTA_FORCED_NEW,
        "fragment: the observer refused it, by measurement",
    ),
]

#: The AX7101's one bus at both speeds (#1032), each run on the switching build: the
#: speed switch skipped in the plane, so its 100 Mb/s reconstruction expects the
#: GMII distance and subtracts the GMII correction; and skipped in the observer,
#: so it refuses every whole MII frame as a fragment.
SWITCH_MUTATIONS = [
    (
        "switch_plane_not_switched",
        PLANE / "KL_gptp_txret.sv",
        "  assign mii_w       = MII_SWITCH_P && mii_i;",
        "  assign mii_w       = 1'b0;  // MUTATION",
        "launch: an isolated exchange completes",
    ),
    (
        "switch_observer_not_switched",
        PLANE / "KL_gptp_gmii_launch.sv",
        "  assign delta_exp_w = (MII_SWITCH_P && mii_i) ?",
        "  assign delta_exp_w = (1'b0 /* MUTATION */) ?",
        "launch: an isolated exchange completes",
    ),
    (
        "switch_mii_correction_term_dropped",
        PLANE / "KL_gptp_txret.sv",
        "      (2 * TXTS_DELTA_EXP_P + OBS_LAT_E_CYC_P + 1) * MII_TICK_NS_C",
        "      (2 * TXTS_DELTA_EXP_P + OBS_LAT_E_CYC_P) * MII_TICK_NS_C  // MUTATION",
        "bias: the mean error is within 1.754 ns of zero",
    ),
    (
        # the 100 Mb/s egress latency never applied: the reconstruction at MII adds GMII's
        "switch_mii_egress_unapplied",
        PLANE / "KL_gptp_txret.sv",
        "      longint'(TXTS_CORR_MII_NS_C) - longint'(EGRESS_LAT_MII_NS_P);",
        "      longint'(TXTS_CORR_MII_NS_C) - longint'(EGRESS_LAT_NS_P);  // MUTATION",
        "bias: the mean error is within 1.754 ns of zero",
    ),
]

#: Run on the switching build at 1 Gb/s, where the speed change takes the link down (#1347).
LINK_LOSS_MUTATIONS = [
    (
        #: a frame that waited across the barrier gets its send time all the same
        "barrier_leaves_the_waiting_entries",
        PLANE / "KL_gptp_txret.sv",
        "      if (barrier_w) begin\n"
        "        for (int unsigned li = 0; li < TXTS_CAP_N_P; li++) led_live_r[li] <= 1'b0;\n",
        "      if (barrier_w) begin  // MUTATION: nothing is marked\n",
        "old answer: the new one's turnaround is its own",
    ),
]

#: Three wrong marks of an arrival time (#1337), as an old and a new text. Two campaigns
#: plant them: the chosen moments of `run`, and the step at every clock.
ONLY_THE_OLDEST = ("        tsf_stale_r <= ring_occ_w + (TS_FIFO_LOG2_P+1)'(ff_good_w)"
                   " - (TS_FIFO_LOG2_P+1)'(tsf_take_w);\n",
                   "        tsf_stale_r <= (TS_FIFO_LOG2_P+1)'(|(ring_occ_w + (TS_FIFO_LOG2_P+1)'(ff_good_w)\n"
                   "                       - (TS_FIFO_LOG2_P+1)'(tsf_take_w)));  // MUTATION\n")
ARRIVAL_LOST = ("      if (phc_step_eff_w | (beat_w & (fw_S == FW_HEAD0))) ts_stale_r <= phc_step_eff_w;\n",
                "      if (beat_w & (fw_S == FW_HEAD0)) ts_stale_r <= 1'b0;  // MUTATION\n"
                "      else if (phc_step_eff_w) ts_stale_r <= 1'b1;\n")
ONE_TOO_MANY = ("(TS_FIFO_LOG2_P+1)'(ff_good_w) - (TS_FIFO_LOG2_P+1)'(tsf_take_w);\n",
                "(TS_FIFO_LOG2_P+1)'(ff_good_w);  // MUTATION\n")

#: (name, file, old text, new text, the check this must break)
MUTATIONS = [
    (
        "observer_disconnected",
        WRAP,
        "assign obs_valid_w = phy_sink_v_o & ~obs_bubble_i;",
        "assign obs_valid_w = 1'b0;  // MUTATION",
        "launch: every isolated frame was graded",
    ),
    (
        "observer_shifted_one_transmit_cycle",
        WRAP,
        "  assign obs_valid_w = phy_sink_v_o & ~obs_bubble_i;",
        "  logic mut_v_r;\n"
        "  logic [7:0] mut_d_r;\n"
        "  always_ff @(posedge eth_clk_i) begin\n"
        "    mut_v_r <= phy_sink_v_o & ~obs_bubble_i;\n"
        "    mut_d_r <= phy_sink_d_o;\n"
        "  end\n"
        "  assign obs_valid_w = mut_v_r;  // MUTATION: one cycle late",
        "bias: the mean error is within one nanosecond of zero",
    ),
    (
        "observer_latency_term_dropped",
        PLANE / "KL_gptp_txret.sv",
        "parameter int unsigned OBS_LAT_E_CYC_P  = 2,",
        "parameter int unsigned OBS_LAT_E_CYC_P  = 1,",
        "bias: the mean error is within one nanosecond of zero",
    ),
    (
        "crossing_latency_term_dropped",
        PLANE / "KL_gptp_txret.sv",
        "parameter int unsigned CDC_LAT_D_CYC_P  = 2,",
        "parameter int unsigned CDC_LAT_D_CYC_P  = 1,",
        "bias: the mean error is within one nanosecond of zero",
    ),
    (
        "mean_sampling_phase_term_dropped",
        PLANE / "KL_gptp_txret.sv",
        "    + CDC_LAT_D_CYC_P * DP_TICK_NS_P\n    + DP_TICK_NS_P / 2;",
        "    + CDC_LAT_D_CYC_P * DP_TICK_NS_P;  // MUTATION",
        "bias: the mean error is within one nanosecond of zero",
    ),
    (
        "delta_forced_not_measured",
        PLANE / "KL_gptp_gmii_launch.sv",
        DELTA_FORCED_OLD,
        DELTA_FORCED_NEW,
        "fragment: the observer refused it, by measurement",
    ),
    (
        #: #1337: the engine is not told of a step while the frame waited here
        "step_while_waiting_not_told",
        PLANE / "KL_gptp_shadow.sv",
        "      .rx_ts_stale_i      (|tsf_stale_r),\n",
        "      .rx_ts_stale_i      (1'b0),  // MUTATION\n",
        "own answer, settime: no Follow_Up when the PHC stepped between t2 and t3",
    ),
    (
        #: #1337: a step between the frame's first beat and its last one
        "step_while_arriving_not_told",
        PLANE / "KL_gptp_shadow.sv",
        "      if (phc_step_eff_w | (ff_good_w & ts_stale_r))\n",
        "      if (phc_step_eff_w)  // MUTATION\n",
        "own answer, settime: no Follow_Up when the PHC stepped between t2 and t3",
    ),
    (
        #: #1337: only the servo's steps count, not a settime
        "settime_not_taken_as_a_step",
        PLANE / "KL_gptp_shadow.sv",
        "  assign phc_step_eff_w = phc_load_eff_i | phc_adjust_eff_i;\n",
        "  assign phc_step_eff_w = phc_adjust_eff_i;  // MUTATION\n",
        "own answer, settime: no Follow_Up when the PHC stepped between t2 and t3",
    ),
    (
        #: #1337, the issue's own case: only a settime counts, not the servo's steps
        "servo_step_not_told",
        PLANE / "KL_gptp_shadow.sv",
        "  assign phc_step_eff_w = phc_load_eff_i | phc_adjust_eff_i;\n",
        "  assign phc_step_eff_w = phc_load_eff_i;  // MUTATION\n",
        "own answer, servo: no Follow_Up when the PHC stepped between t2 and t3",
    ),
    (
        #: #1337: several requests wait, and only the oldest one's time is marked
        "step_marks_only_the_oldest",
        PLANE / "KL_gptp_shadow.sv",
        *ONLY_THE_OLDEST,
        "three answers, settime: no Follow_Up when the PHC stepped between t2 and t3",
    ),
    (
        #: #1337: the time is the PHC's from before the step in that clock
        "step_with_the_arrival_lost",
        PLANE / "KL_gptp_shadow.sv",
        *ARRIVAL_LOST,
        "step with the arrival, settime: no Follow_Up when the PHC stepped between t2 and t3",
    ),
    (
        #: #1337: the time that leaves in the step's clock is counted among those that
        #: wait, so the mark falls on the next request
        "step_with_the_taking_marks_one_too_many",
        PLANE / "KL_gptp_shadow.sv",
        *ONE_TOO_MANY,
        "step with the taking: the next answer is complete",
    ),
    (
        #: #1337: the mark stays when its time has left, so good answers stay without
        #: their Follow_Up; an answer that is missing must fail as well as a wrong one
        "mark_never_leaves",
        PLANE / "KL_gptp_shadow.sv",
        "      else if (tsf_take_w & (|tsf_stale_r)) tsf_stale_r <= tsf_stale_r - 1'b1;\n",
        "",
        "own answer: the next one is complete",
    ),
]


#: The marks move in single clocks, so each of these is wrong in one clock, or only
#: while several times wait. The step at every clock must find each of them.
SWEEP_MUTATIONS = [
    (
        "sweep_marks_only_the_oldest",
        PLANE / "KL_gptp_shadow.sv",
        *ONLY_THE_OLDEST,
        "every clock, three requests: no Follow_Up when the PHC stepped between t2 and t3",
    ),
    (
        "sweep_step_with_the_arrival_lost",
        PLANE / "KL_gptp_shadow.sv",
        *ARRIVAL_LOST,
        "every clock, one request: no Follow_Up when the PHC stepped between t2 and t3",
    ),
    (
        #: the time that goes into the ring in the step's clock is not counted
        "sweep_step_with_the_entry_lost",
        PLANE / "KL_gptp_shadow.sv",
        "tsf_stale_r <= ring_occ_w + (TS_FIFO_LOG2_P+1)'(ff_good_w) - ",
        "tsf_stale_r <= ring_occ_w + (TS_FIFO_LOG2_P+1)'(ff_good_w & ts_stale_r) - ",
        "every clock, one request: no Follow_Up when the PHC stepped between t2 and t3",
    ),
    (
        "sweep_step_with_the_taking_marks_one_too_many",
        PLANE / "KL_gptp_shadow.sv",
        *ONE_TOO_MANY,
        "every clock, one request: the next answer is complete",
    ),
]


def tracked_clean(path: Path) -> bool:
    """Is `path` TRACKED and unmodified?

    Both halves matter. `git diff --quiet` says nothing about a file Git
    does not know, and `git checkout --` cannot restore one: the first
    version of this driver mutated an untracked wrapper and left the defect
    in the tree. An untracked file is refused rather than mutated.
    """
    known = subprocess.run(["git", "ls-files", "--error-unmatch", str(path)],
                           cwd=REPO, check=False, capture_output=True)
    if known.returncode != 0:
        return False
    done = subprocess.run(["git", "diff", "--quiet", "--", str(path)],
                          cwd=REPO, check=False)
    return done.returncode == 0


def restore(path: Path) -> None:
    """Put the file back exactly as Git has it. The caller re-checks."""
    subprocess.run(["git", "checkout", "--", str(path)], cwd=REPO, check=True)


def run_suite(target: str) -> str:
    """Build and run the suite's target, returning its whole output."""
    done = subprocess.run(["make", "-s", target], cwd=HERE, check=False,
                          capture_output=True, text=True)
    return done.stdout + done.stderr


def apply_control(path: Path, old: str, new: str) -> bool:
    """Plant one defect. False when its anchor is no longer in the source,
    which is a finding about this file and not a passing control."""
    text = path.read_text(encoding="utf-8")
    if old not in text:
        return False
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    return True


def main() -> int:
    """Run every control, or list them."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true",
                        help="name the controls and change nothing")
    args = parser.parse_args()

    controls = ([("run", *control) for control in MUTATIONS] +
                [("step-sweep", *control) for control in SWEEP_MUTATIONS] +
                [("run-mii", *control) for control in MII_MUTATIONS] +
                [("run-switch-100", *control) for control in SWITCH_MUTATIONS] +
                [("run-switch-1g", *control) for control in LINK_LOSS_MUTATIONS])
    if args.list:
        for _target, name, path, _old, _new, expect in controls:
            print(f"{name:40s} {path.relative_to(REPO)}  -> {expect}")
        return 0

    for _target, _name, path, _old, _new, _expect in controls:
        if not tracked_clean(path):
            print(f"REFUSED: {path.relative_to(REPO)} is untracked or "
                  f"already modified; a control must not mutate work in "
                  f"progress and must be able to restore what it mutated",
                  file=sys.stderr)
            return 2

    failures = 0
    for target, name, path, old, new, expect in controls:
        if not apply_control(path, old, new):
            print(f"[FAIL] {name}: its anchor is no longer in "
                  f"{path.relative_to(REPO)}")
            failures += 1
            continue
        output = run_suite(target)
        restore(path)
        if not tracked_clean(path):
            print(f"[FAIL] {name}: {path.relative_to(REPO)} was not restored")
            failures += 1
            continue
        caught = "RESULT: FAIL" in output
        named = expect in output and "[FAIL] " + expect in output
        if caught and named:
            print(f"[ ok ] {name}: caught by \"{expect}\"")
        elif caught:
            print(f"[ ok ] {name}: caught, though not by \"{expect}\"")
        else:
            print(f"[FAIL] {name}: the suite stayed green")
            failures += 1

    for binary in CONTROL_BINARIES:
        binary.unlink(missing_ok=True)

    print(f"controls: {len(controls)}   failures: {failures}")
    print(f"RESULT: {'PASS' if failures == 0 else 'FAIL'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
