#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The defect controls the plane-slice suite owns.

WHY THIS EXISTS. A green suite and a suite that cannot go red look the same
from the outside. Each control below plants ONE defect the design is
supposed to refuse, requires this suite to notice, and writes only private
copies of the files the build reads (`make print-inputs`). Caller sources are
never modified, even under KILL.
A control that leaves the suite green is a finding about the suite, and is
reported as one.

WHAT IS HERE AND WHAT IS NOT. The plane's own laws: what a ledger entry is
and when it may be resolved, what a barrier destroys, what discharges a
recovery demand, and which measured terms the egress reconstruction is made
of. The defects that need the SHIPPING MAC and the two real seams - the
observation point itself and the register stages between the launch and the
capture - live with `tb/verilator/gptp_txts`, which pays for a converted MAC
to carry them. Two more restore defects of the pinned engine the parent
adopted a repair for: the first master Announce waiting for a beat
(FPGA-gPTP #106), and a mastership keeping a settled slave's rate (#107).
A third drops the Announce leg's transmit-credit gate. One more is planted
in this suite's own harness: its lane, held across the race, delivers the
master Announce only after the re-election. It shows the race check grades
that order, not only that the Announce exists. Three more grade phase 22 (FPGA-gPTP #109, #120): the
public bank's clamp of a negative link delay removed, the public bank
keeping a stale offset, and the harness not sending the graded
Follow_Up. Six grade phase 24 (#1086): a pause in the fast Sync, a lower bound
on its interval, fixed, learned from the stream's first spacing or kept for the
first second only, and one publication with another grandmaster or without
asCapable. The engine's own #109 defects are planted by
`tb/verilator/gptp_plane/link_delay.py`, to the nanosecond. Two more
plant the departure fence's defects (#1137): its transmit FIFO popped on the
raw downstream ready, and its frame boundary read before the clock's
transfer. One grades phase 25 (#1337): the servo's step kept from the engine.

Each control names the check it must break, and the run prints whether that
check really failed rather than only that something did.

Usage:
    python3 mutants.py            # every control
    python3 mutants.py --list     # name them and change nothing
    python3 mutants.py --whole-suite --shard 0/3 --receipt FILE
                                  # one CI leg of the whole default target

`--whole-suite` adds the default target's other parts to the controls: the
lifecycle test, the unchanged suite and the recorded reasons below. CI deals
these cases to its legs and proves their union (scripts/ci_suite_pieces.py).

Exit 0 = every control was caught and private work was cleaned; 1 = a control
was not caught; 2 = input or cleanup refusal; 130/143 = handled INT/TERM.
KILL can leave private scratch/children, but cannot modify caller source.
"""

import argparse
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent.parent
sys.path.insert(0, str(REPO / "scripts"))
from owned_process import Cancelled, OwnedProcesses  # noqa: E402
from private_inputs import InputRefused, copy_inputs  # noqa: E402
import mutant_stage  # noqa: E402

PLANE = REPO / "hdl" / "ieee8021as" / "gptp_plane"
RET = PLANE / "KL_gptp_txret.sv"
OBS = PLANE / "KL_gptp_gmii_launch.sv"
TIC = PLANE / "KL_gptp_txticket.sv"
#: the slice's public bank, whose clamp of a negative link delay one control removes
BANK = PLANE / "KL_gptp_shadow.sv"
#: The pinned engine and its micro-code generator. The two controls on them
#: restore the defects FPGA-gPTP #106 and #107 repaired, with the donor's
#: own anchors (its p106_mutants.py and p107_mutants.py), so this platform
#: suite is shown to notice the adopted behaviour, not only the donor's.
ENGINE = REPO / "gptp-processor" / "hdl" / "top" / "KL_gptp_engine.sv"
GENERATOR = REPO / "gptp-processor" / "hdl" / "ucode" / "gen_gptp_ucode.py"
#: SELF's tail, which continues into ANNTX since #106
SELF_TAIL = ("    p.emit(\"COMMIT\")\n"
             "    p.emit(\"BR\", label=LB[\"ANNTX\"])\n")
#: BECOME's Sync arm, behind which the old engine also armed the Announce beat
BECOME_SYNC = ("    p.emit(\"WRST\", ra=RT, imm=RG_TMR | 1, fmt=FMT_Q)"
               "  # sync now\n")
#: the verdict's -150 ns lower test (FPGA-gPTP #120), four words
LOWER_TEST = ("    p.emit(\"ALU\", rd=RT, ra=RD_, rb=0, cnd=ALU_ADD, imm=NPD_LO_C)\n"
              "    p.emit(\"ALU\", rd=RT, ra=RT, rb=0, cnd=ALU_SHR, imm=63)\n"
              "    p.emit(\"CMP\", ra=RT, rb=0, fmt=FMT_D, imm=1)\n"
              "    p.emit(\"BRS\", cnd=BRS_Z, label=\"bad\")            # D + NPD_LO_C < 0\n")
#: ANNTX's gates, whose credit gate the third control drops
ANNTX_GATES = ("    e_flag_gate(p, FL_ASCAP_C, FL_ASCAP_C, \"ac\", \"skip\")\n"
               "    e_credit_gate(p, \"skip\")\n"
               "    p.emit(\"RDST\", rd=RA, imm=RG_SCR | S_ASEQ, fmt=FMT_Q)\n")
#: this suite's own harness, and the race arm's queued Announce in it
HARNESS = HERE / "sim_main.cpp"
RACE_ANNOUNCE = ("        run_to(t0 + a1_after);\n"
                 "        announce(tk_seq++, 100, GMID, PEER_CID, 0x00);\n")
#: the engine's PHC word-3 rate write
WORD3 = ("                phc_addend_we_o <= 1'b1;\n"
         "                phc_addend_o    <= st_wdata_w[31:0];\n"
         "                phc_slew_left_r   <= 2'd0;\n")

#: the engine's acceptance of a parsed frame, at which the lower bounds on the Sync interval below refuse a Sync
SYNC_ACCEPT = (
    "  logic ann_reject_w, ann_deferred_capture_w, evq_full_w, push_w;\n",
    "      if (pev_valid_w && !evq_full_w && !ann_reject_w)\n        bank_sel_r <= !bank_sel_r;",
    "      push_w      = !evq_full_w && !ann_reject_w;",
    "  logic [39:0] push_data_w;\n",
)


def sync_refused_by(rule: str) -> tuple[str, ...]:
    """SYNC_ACCEPT's lines with `rule`, which drives `sync_reject_w`, in them."""
    declared, bank, push, data = SYNC_ACCEPT
    return (declared + "  logic sync_reject_w;\n", bank.replace("!ann_reject_w", "!ann_reject_w && !sync_reject_w"),
            push.replace("!ann_reject_w", "!ann_reject_w && !sync_reject_w"),
            "  wire sync_seen_w = pev_valid_w && (pev_code_w == EV_RX_SYNC_C);\n" + rule + data)


#: a Sync less than 100 ms after the last one used is refused
FLAT_BOUND = """  logic [31:0] bound_left_r;
  assign sync_reject_w = sync_seen_w && (bound_left_r != 0);
  always_ff @(posedge clk_i) begin : flat_bound
    if (!rst_n) bound_left_r <= '0;
    else if (sync_seen_w && !sync_reject_w) bound_left_r <= (CLK_HZ_P / 1000) * 100;
    else if (bound_left_r != 0) bound_left_r <= bound_left_r - 1;
  end
"""
#: a stream's first spacing sets the bound, 7/8 of it; 400 ms without a Sync end the stream
LEARNED_BOUND = """  logic [31:0] since_r, bound_r;
  logic        started_r;
  wire         silent_w = (since_r >= (CLK_HZ_P / 1000) * 400);
  assign sync_reject_w = sync_seen_w && started_r && !silent_w && (since_r < bound_r);
  always_ff @(posedge clk_i) begin : learned_bound
    if (!rst_n) begin
      since_r <= '0; bound_r <= '0; started_r <= 1'b0;
    end else if (sync_seen_w) begin
      since_r <= '0; started_r <= 1'b1;
      if (!started_r || silent_w) bound_r <= '0;
      else if (bound_r == 0) bound_r <= since_r - (since_r >> 3);
    end else if (!silent_w) since_r <= since_r + 1;
  end
"""
#: the flat bound, but only in the first second as a synchronized slave
STARTUP_BOUND = """  logic [31:0] bound_left_r, slave_r;
  wire         slave_w = pub_flags_o[3] && !pub_flags_o[1];
  assign sync_reject_w = sync_seen_w && slave_w && (slave_r < CLK_HZ_P) && (bound_left_r != 0);
  always_ff @(posedge clk_i) begin : startup_bound
    if (!rst_n || !slave_w) slave_r <= '0;
    else if (slave_r < CLK_HZ_P) slave_r <= slave_r + 1;
    if (!rst_n) bound_left_r <= '0;
    else if (sync_seen_w && !sync_reject_w) bound_left_r <= (CLK_HZ_P / 1000) * 100;
    else if (bound_left_r != 0) bound_left_r <= bound_left_r - 1;
  end
"""
#: the public bank's identity and flags, and a clock counter of its time as a synchronized slave
BANK_HEAD = "  always_ff @(posedge clk_i) begin : publication_commit\n"
BANK_GM = "        pub_gm_id_o     <= pub_gm_raw_w;\n"
BANK_FLAGS = "        pub_flags_o     <= pub_flags_raw_w;\n"
ONE_COMMIT = """  logic [31:0] slave_r;
  logic        flicked_r;
  wire         flick_w = pub_commit_raw_w && !flicked_r && (slave_r >= 32'd7_100_000);
  always_ff @(posedge clk_i) begin : one_publication
    if (!rst_n || !pub_flags_o[3] || pub_flags_o[1]) begin
      slave_r <= '0; flicked_r <= 1'b0;
    end else begin
      slave_r <= slave_r + 1; flicked_r <= flicked_r || flick_w;
    end
  end
"""

#: (name, file, old text, new text, the check this must break). A control
#: that edits two places gives a tuple of old texts and one of new texts.
MUTATIONS = [
    (
        "abort_counts_as_completion",
        RET,
        "if (epi_done_i && epi_cover_r) begin",
        "if ((epi_done_i || !epi_busy_i) && epi_cover_r) begin",
        "aborted episode: the demand survives it",
    ),
    (
        #: #1035: a frame with a wrong FCS taken like a good one
        "wrong_fcs_taken",
        BANK,
        "    fw_user_w  = rx_tuser_i;",
        "    fw_user_w  = 1'b0;",
        "wrong FCS: no arrival stamp is kept",
    ),
    (
        #: #1035: ...and one that finds the FIFO full counted as a loss
        "wrong_fcs_counted_as_fifo_loss",
        BANK,
        "(ff_ovf_w & last_good_r)",
        "ff_ovf_w",
        "wrong FCS, full FIFO: the bad ones are no loss",
    ),
    (
        #: #1035: ...or one that finds the stamp ring full
        "wrong_fcs_counted_as_ring_loss",
        BANK,
        "rx_tlast_i & ~rx_tuser_i & shed_gptp_w",
        "rx_tlast_i & shed_gptp_w",
        "wrong FCS, full stamp ring: the bad ones are no loss",
    ),
    (
        #: #1035: a refused frame holds its place in the ring one cycle too long
        "refused_frame_keeps_its_place",
        BANK,
        " & ~(ff_bad_w | ff_ovf_w);",
        ";",
        "wrong FCS before the last of 36: good ones with a stamp",
    ),
    (
        #: The WHOLE predicate, because its two terms are not separately
        #: observable: `gen_r` is 1..max by construction, so dropping the
        #: `!= 0` term alone still refuses generation zero. That term
        #: guards against a generation this design never produces, and it
        #: is kept as exactly that.
        "no_generation_check",
        RET,
        "assign gen_ok_w     = (cap_gen_r != '0) && (cap_gen_r == gen_r);",
        "assign gen_ok_w     = 1'b1;",
        "generation zero: the ledger refused it and raised a barrier",
    ),
    (
        "no_tag_check",
        RET,
        "  assign tag_ok_w     = cap_abort_r\n"
        "                     || ((cap_type_r == led_head_type_w) &&\n"
        "                         (cap_seq_r  == led_head_seq_w));",
        "  assign tag_ok_w     = 1'b1;",
        "foreign tag: the ledger refused it and raised a barrier",
    ),
    (
        #: THE EXPIRY ITSELF. Retiring the head on age cannot be written as
        #: a local edit that compiles - `age_hit_w` is declared after the
        #: ledger block that would have to read it - so the control here is
        #: the expiry NOT BEING NOTICED, which is the same machinery seen
        #: from the other side. That an expiry is not a retirement is
        #: carried by the phase below and, structurally, by the
        #: `push_res_w` line `scripts/check_gptp_docs.py` pins.
        "age_never_expires",
        RET,
        "  assign age_hit_w = (n_led_r != OCC_W_C'(0)) &&",
        "  assign age_hit_w = 1'b0 && (n_led_r != OCC_W_C'(0)) &&",
        "aged head: the age expired and was counted",
    ),
    (
        "observer_latency_off_by_one",
        RET,
        "parameter int unsigned OBS_LAT_E_CYC_P  = 2,",
        "parameter int unsigned OBS_LAT_E_CYC_P  = 1,",
        "launch: the reconstruction is the launch instant",
    ),
    (
        "crossing_latency_off_by_one",
        RET,
        "parameter int unsigned CDC_LAT_D_CYC_P  = 2,",
        "parameter int unsigned CDC_LAT_D_CYC_P  = 3,",
        "launch: the reconstruction is the launch instant",
    ),
    (
        "no_fence",
        RET,
        "        egress_hold_o <= 1'b1;\n        n_pre_v_r     <= 1'b0;",
        "        egress_hold_o <= 1'b0;\n        n_pre_v_r     <= 1'b0;",
        "torn frame: a frame was mid-egress when the fence closed",
    ),
    (
        "unseal_without_echo",
        RET,
        "n_pre_v_r & echo_ok_r;",
        "n_pre_v_r;",
        "echo: the seal outlasts it",
    ),
    (
        "credit_never_withheld",
        TIC,
        "assign tx_credit_o = ~credit_hold_i &",
        "assign tx_credit_o = 1'b1 | ~credit_hold_i &",
        "credit: the engine is held off at the reserve",
    ),
    (
        #: #106's defect: the first master Announce waits 2 ms for a beat,
        #: so an Announce queued at the receipt timeout instant re-elects
        #: first and disarms it. The ROM has no room for the beat's two
        #: words, so this image also leaves out the -150 ns lower test
        #: (FPGA-gPTP #120), which no #106 check reads
        "first_master_announce_waits_for_a_beat",
        GENERATOR,
        (SELF_TAIL, BECOME_SYNC, LOWER_TEST),
        ("    p.emit(\"COMMIT\")\n    p.emit(\"END\")\n",
         BECOME_SYNC + "    p.emit(\"MOVE\", rd=RT, ra=0, imm=2)\n"
                       "    p.emit(\"WRST\", ra=RT, imm=RG_TMR | 3, fmt=FMT_Q)\n",
         ""),
        "#106 race: one master Announce reaches the lane before the re-election",
    ),
    (
        #: #107's defect: word 3 applies only while a slew is active, so a
        #: settled slave's trim outlives its mastership
        "word3_applies_only_during_a_slew",
        ENGINE,
        WORD3,
        "                if (phc_slew_active_o) begin\n"
        "                  phc_addend_we_o <= 1'b1;\n"
        "                  phc_addend_o    <= st_wdata_w[31:0];\n"
        "                end\n"
        "                phc_slew_left_r   <= 2'd0;\n",
        "#107 settled +100 ppm: the mastership's PHC rate is this oscillator's, 0",
    ),
    (
        #: the Announce leg without its credit gate: with the credit
        #: withheld by the ticket reserve, which no fence backs, the first
        #: master Announce then reaches the lane
        "announce_leg_ignores_the_credit",
        GENERATOR,
        ANNTX_GATES,
        ANNTX_GATES.replace("    e_credit_gate(p, \"skip\")\n", ""),
        "#106 reserve: no master Announce reaches the lane without credit",
    ),
    (
        #: the bench's lane held from before the takeover until the queued
        #: Announce is sent: the master Announce still leaves, but its last
        #: beat follows the re-election
        "master_announce_reaches_the_lane_after_the_re_election",
        HARNESS,
        RACE_ANNOUNCE,
        "        dut->tx_tready_i = 0;\n" + RACE_ANNOUNCE +
        "        dut->tx_tready_i = 1;\n",
        "#106 race: one master Announce reaches the lane before the re-election",
    ),
    (
        #: the public bank without its clamp to 0: a negative link delay,
        #: which the engine publishes signed (FPGA-gPTP #109), reads as about
        #: 4.29 s at the CSR and in GET_AVB_INFO
        "public_bank_publishes_a_negative_delay",
        BANK,
        "        pub_pdelay_ns_o <= pub_pdelay_raw_w[31] ? 32'd0\n"
        "                                                : pub_pdelay_raw_w;\n",
        "        pub_pdelay_ns_o <= pub_pdelay_raw_w;\n",
        "#120 -263 ns: the public bank reads 0",
    ),
    (
        #: the public bank keeps a stale offset: every later Sync/Follow_Up
        #: pair, the graded ones included, leaves the published offset as it was
        "public_bank_keeps_a_stale_offset",
        BANK,
        "        pub_offset_ns_o <= pub_offset_raw_w;\n",
        "        pub_offset_ns_o <= pub_offset_ns_o;\n",
        "#109 -150 ns: the graded Follow_Up is used: its offset is fresh",
    ),
    (
        #: every commit moves the offset's time, so an old offset looks new (#1007)
        "every_commit_moves_the_offset_time",
        BANK,
        "if (pub_commit_raw_w && rate_written_r && !pub_flags_raw_w[1])",
        "if (pub_commit_raw_w)",
        "#1007 commits without a pair leave the offset's time",
    ),
    (
        #: the rate that a new grandmaster writes counts as a used pair (#1007)
        "mastership_moves_the_offset_time",
        BANK,
        "if (pub_commit_raw_w && rate_written_r && !pub_flags_raw_w[1])",
        "if (pub_commit_raw_w && rate_written_r)",
        "#107 repeated, no slave rate: the mastership leaves the last offset's time (#1007)",
    ),
    (
        #: a used pair leaves the time of the pair before it (#1007)
        "offset_time_never_moves",
        BANK,
        "if (pub_commit_raw_w && rate_written_r && !pub_flags_raw_w[1]) pub_offset_time_ns_o <= phc_ns_i;",
        "if (1'b0) pub_offset_time_ns_o <= phc_ns_i;",
        "#1007 the offset's time is the PHC at that commit",
    ),
    (
        #: only the lower half of the time is kept (#1007)
        "offset_time_loses_its_upper_half",
        BANK,
        "&& !pub_flags_raw_w[1]) pub_offset_time_ns_o <= phc_ns_i;",
        "&& !pub_flags_raw_w[1]) pub_offset_time_ns_o <= {32'd0, phc_ns_i[31:0]};",
        "#1007 beyond 2^32 ns: the time is the PHC at the commit",
    ),
    (
        #: the time of an offset from before a reset stands after it (#1007)
        "offset_time_outlives_a_reset",
        BANK,
        "      pub_offset_time_ns_o <= '0;\n",
        "",
        "#1007 a reset clears the offset's time",
    ),
    (
        #: this suite's own harness never sends the graded pair after a
        #: negative-delay exchange, so no Follow_Up is there to be used
        "graded_follow_up_not_sent",
        HARNESS,
        "    gm_pair(m, D_NOM - used_delay(d) + kGradedOffsetNs);\n",
        "",
        "#109 -150 ns: the graded Follow_Up is used: its offset is fresh",
    ),
    (
        #: ten Syncs of the 56.25 ms stretch stay out, so two that arrive are
        #: 11 intervals apart, 618.75 ms: longer than the receipt timeout (#1086)
        "fast_sync_pauses",
        HARNESS,
        "      gm_pair(m, moved, s.log_interval);\n",
        "      if (s.shortest != kSync56 || s.longest != kSync56 || k < 10 || k >= 20)\n"
        "        gm_pair(m, moved, s.log_interval);\n",
        "#1086 running stream: sync-ok stays at every clock",
    ),
    (
        #: a plane that keeps Milan v1.2's kind of lower limit uses only
        #: every second pair of a fast stream
        "sync_interval_below_100_ms_refused",
        ENGINE,
        SYNC_ACCEPT,
        sync_refused_by(FLAT_BOUND),
        "#1086 running stream, 56.25 ms: each pair is published once",
    ),
    (
        #: the bound fits the stream it was learned on, 125 ms, and refuses
        #: each pair once that stream turns fast
        "sync_interval_bound_learned_at_the_start",
        ENGINE,
        SYNC_ACCEPT,
        sync_refused_by(LEARNED_BOUND),
        "#1086 running stream: sync-ok stays at every clock",
    ),
    (
        #: the bound is gone before the stream has settled, and the gaps it
        #: leaves are shorter than the receipt timeout
        "sync_interval_below_100_ms_refused_at_the_start",
        ENGINE,
        SYNC_ACCEPT,
        sync_refused_by(STARTUP_BOUND),
        "#1086 fast from the start, pairs 2 to 40: each pair is published once",
    ),
    (
        #: one publication names a grandmaster one bit off; the next is right
        "one_publication_names_another_grandmaster",
        BANK,
        (BANK_HEAD, BANK_GM),
        (ONE_COMMIT + BANK_HEAD, BANK_GM.replace("pub_gm_raw_w", "pub_gm_raw_w ^ 64'(flick_w)")),
        "#1086 running stream: the grandmaster's whole identity stays at every clock",
    ),
    (
        #: one publication without asCapable; the next has it again
        "one_publication_without_ascapable",
        BANK,
        (BANK_HEAD, BANK_FLAGS),
        (ONE_COMMIT + BANK_HEAD, BANK_FLAGS.replace("pub_flags_raw_w", "pub_flags_raw_w & ~(32'(flick_w) << 2)")),
        "#1086 running stream: asCapable stays at every clock",
    ),
    (
        #: the transmit FIFO popped on the raw downstream ready (#1137, #714):
        #: a held fence then drops the frame it holds, uncounted, while the
        #: merge locked to the plane keeps ready high
        "fence_pops_on_raw_ready",
        BANK,
        "    .m_axis_tready      (txf_out_ready_w),\n",
        "    .m_axis_tready      (tx_tready_i),\n",
        "fence on a waiting frame: every entry was resolved, none left owed",
    ),
    (
        #: the fence decides on the boundary before the clock's transfer
        #: (#1137): a first beat taken as the hold rises is held, not torn
        "fence_decides_before_the_transfer",
        BANK,
        "  assign txo_sof_next_w = (txf_out_valid_w && txf_out_ready_w) ? txf_out_last_w : txo_sof_r;\n",
        "  assign txo_sof_next_w = txo_sof_r;\n",
        "fence on a first beat: the frame is torn and counted",
    ),
    (
        #: #1337: the plane tells the engine of a settime only. A request that
        #: waits across the servo's own step then gets a t3 of the other scale
        "servo_step_not_told",
        BANK,
        "  assign phc_step_eff_w = phc_load_eff_i | phc_adjust_eff_i;\n",
        "  assign phc_step_eff_w = phc_load_eff_i;\n",
        "#1337 servo step forward: no Follow_Up when it fell between t2 and t3",
    ),
]


#: Controls that pass only when their named check fails. Any failing check
#: is enough for the others. The first one also deletes a second, unrelated
#: piece of the image: without the #120 lower test, phase 22 fails by itself
#: (-151, -263, -801 and -5,000,000 ns keep asCapable), so "some check
#: failed" no longer shows that the #106 race check sees the beat defect.
#: The #1086 ones must fail in phase 24: a lower bound can also break an
#: older check, whose frames come in a burst no grandmaster sends.
NAMED_CHECK_REQUIRED = frozenset({
    "first_master_announce_waits_for_a_beat", "fast_sync_pauses", "sync_interval_below_100_ms_refused",
    "sync_interval_bound_learned_at_the_start", "sync_interval_below_100_ms_refused_at_the_start",
    "one_publication_names_another_grandmaster", "one_publication_without_ascapable", "servo_step_not_told"})

#: DEFECTS THIS SUITE CANNOT SEE, and why. Every one of them is a real
#: change to a real line, and every one of them leaves this suite green -
#: which is a fact about the suite and about the design, recorded here
#: rather than hidden by deleting the control. Each names where the law it
#: defends IS carried. `--list` prints them, and `main()` refuses a stale
#: entry: the anchor has to still be in the source, or the reason below has
#: stopped describing anything.
NOT_SEPARATELY_OBSERVABLE = [
    (
        "abort_outranks_completion",
        RET,
        "      if (!epi_busy_i && !epi_done_i)     epi_cover_r <= 1'b0;",
        "the two arms it reorders never apply on the same edge: the guard's "
        "`epi_busy_o` is already high on the cycle its start pulse is "
        "published, so the ordering is defence against an edge this guard "
        "cannot produce. The LAW - an aborted episode is not a completion - "
        "is carried by `abort_counts_as_completion` above.",
    ),
    (
        "no_departure_predicate",
        RET,
        "have_entry_w & departed_w & tag_ok_w;",
        "a record cannot reach the ledger before its frame is on the wire, "
        "so removing the predicate changes only WHEN an entry resolves "
        "relative to the departure it is already behind, and no interface "
        "here observes that order. Pinned structurally in "
        "scripts/check_gptp_docs.py, on the USE in `resolve_w` and not only "
        "on the declaration: until #360 round three the pin was the first "
        "line of that expression and the term is on the second, so the "
        "sentence above was true of a token that did not hold it.",
    ),
    (
        "no_position_check",
        RET,
        "assign oidx_ok_w    = (cap_oidx_r == exp_oidx_r);",
        "the position and the tag are two independent cross-checks on one "
        "fact, and every single-record anomaly this bench can produce - a "
        "lost record, a reset observer, a corrupted field - trips the tag "
        "as well, so the position cannot be isolated behaviourally. Pinned "
        "structurally in scripts/check_gptp_docs.py.",
    ),
    (
        "delta_forced_not_measured",
        OBS,
        "(delta_r != delta_exp_w)};",
        "this slice's framer emits only whole frames, so the measured "
        "distance is always the expected one. CARRIED, with a fragment "
        "injected on the wire, by tb/verilator/gptp_txts/mutants.py.",
    ),
    (
        "eof_acceptance_unqualified",
        TIC,
        "assign alloc_w = beat_w & tx_eof_i;",
        "the allocation seam is the ENGINE's byte face into the plane, and "
        "this bench can stall the plane's egress lane but not that face "
        "independently, so an offered-but-unaccepted EOF beat cannot be "
        "produced here. Pinned structurally in scripts/check_gptp_docs.py.",
    ),
    (
        "cancellation_frees_the_entry",
        RET,
        "        for (int unsigned li = 0; li < TXTS_CAP_N_P; li++) "
        "led_live_r[li] <= 1'b0;",
        "every barrier this bench can raise has an empty pre-fence prefix "
        "at the fence, so forgetting the entries and marking them not-live "
        "lead to the same observable close. Pinned structurally in "
        "scripts/check_gptp_docs.py.",
    ),
]

#: This suite counts in its own shape - `N checks: X PASS, Y FAIL`, with one
#: `FAIL <label> got ... exp ...` line per broken check - so this driver
#: reads THAT, and the process status beside it. A driver that grepped for
#: another suite's tally would report every control as uncaught.
TALLY_RE = re.compile(r"^\d+ checks: \d+ PASS, (\d+) FAIL", re.M)


#: the default target's parts beside the controls, by the make target that runs each one
PARTS = {"lifecycle": "lifecycle", "unchanged_suite": "run"}
#: the last case: the anchors of NOT_SEPARATELY_OBSERVABLE are still in the sources
REASONS = "recorded_reasons"


def run_suite(here: Path, owner: OwnedProcesses) -> tuple[int, str]:
    """Build in private scratch, then stop/reap all owned build descendants."""
    return owner.run(["make", "-s", "run"], cwd=here)


def suite_failed(status: int, output: str) -> bool:
    """Did the suite report a failure, rather than merely not finish?

    A non-zero status alone is not it: a build that did not compile also
    exits non-zero and proves nothing about the check the control aims at.
    A tally with a non-zero FAIL count is the suite noticing.
    """
    tally = TALLY_RE.search(output)
    if tally is not None:
        return int(tally.group(1)) != 0
    return False


def planted(text: str, old: str | tuple[str, ...],
            new: str | tuple[str, ...]) -> str | None:
    """The text with one control's edits made, each anchor's first
    occurrence; None when an anchor is no longer in it."""
    pairs = zip(old, new, strict=True) if isinstance(old, tuple) else [(old, new)]
    for anchor, replacement in pairs:
        if anchor not in text:
            return None
        text = text.replace(anchor, replacement, 1)
    return text


def apply_control(path: Path, old: str | tuple[str, ...],
                  new: str | tuple[str, ...]) -> bool:
    """Plant one defect. False when an anchor is no longer in the source,
    which is a finding about this file and not a passing control."""
    text = planted(path.read_text(encoding="utf-8"), old, new)
    if text is None:
        return False
    path.write_text(text, encoding="utf-8")
    return True


def main() -> int:
    """Run every control, list them, or run one CI leg of the whole suite."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true",
                        help="name the controls and change nothing")
    parser.add_argument("--whole-suite", action="store_true",
                        help="the whole default target as cases: its other parts and every control")
    parser.add_argument("--shard", help="INDEX/TOTAL of the whole suite's cases")
    parser.add_argument("--receipt", type=Path, help="where the executed cases are recorded")
    args = parser.parse_args()
    if not args.whole_suite and (args.shard or args.receipt):
        parser.error("--shard and --receipt need --whole-suite")

    if args.list and args.whole_suite:
        print(json.dumps(inventory()))
        return 0
    if args.list:
        for name, path, _old, _new, expect in MUTATIONS:
            print(f"{name:34s} {path.relative_to(REPO)}  -> {expect}")
        for name, path, _old, why in NOT_SEPARATELY_OBSERVABLE:
            print(f"{name:34s} {path.relative_to(REPO)}  -> NOT SEEN HERE: "
                  f"{why}")
        return 0

    try:
        if args.whole_suite:
            return whole_suite(args.shard, args.receipt)
        with OwnedProcesses() as owner:
            failures = sum(not case[0] for case in campaign(owner, [row[0] for row in MUTATIONS] + [REASONS]))
            owner.checkpoint()
        print(f"controls: {len(MUTATIONS)}   failures: {failures}")
        print(f"RESULT: {'PASS' if failures == 0 else 'FAIL'}")
        return 1 if failures else 0
    except Cancelled as exc:
        print(f"CANCELLED: signal {exc.signum}; no mutation verdict", file=sys.stderr)
        return 128 + exc.signum
    except (InputRefused, OSError, RuntimeError, ValueError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2


def inventory() -> list[str]:
    """Every part of the default target, by name: the cases CI deals to its legs."""
    return [*PARTS, *(row[0] for row in MUTATIONS), REASONS]


def whole_suite(shard: str | None, path: Path | None) -> int:
    """Run the selected cases of the default target and record what each one did."""
    from ci_case_receipts import Receipt, partition  # only a CI leg needs it
    names = inventory()
    selected = partition(names, shard)
    receipt = Receipt(REPO, "gptp_shadow", names, shard, path)
    failures = 0
    with OwnedProcesses() as owner:
        for name in selected:
            if name in PARTS:
                status, output = owner.run(["make", "--no-print-directory", PARTS[name]], cwd=HERE)
                print(output, end="")
                receipt.record(name, "pass" if status == 0 else "failed", status, output)
                failures += status != 0
        for name, (good, status, output) in zip(
                (name for name in selected if name not in PARTS),
                campaign(owner, [name for name in selected if name not in PARTS]), strict=True):
            passed = "pass" if name == REASONS else "caught"
            receipt.record(name, passed if good else "failed", status, output)
            failures += not good
        owner.checkpoint()
    print(f"== gptp_shadow cases: checks: {len(selected)}   failures: {failures} ==")
    receipt.finish()
    return 1 if failures else 0


def campaign(owner: OwnedProcesses, selected: list[str]) -> Iterator[tuple[bool, int, str]]:
    """The selected controls against private source bytes: each one's verdict, status and output."""
    if not selected:
        return
    with mutant_stage.directory("gptp-shadow-mutants-") as scratch:
        private = Path(scratch)
        targets = {row[1] for row in MUTATIONS + NOT_SEPARATELY_OBSERVABLE}
        copy_inputs(REPO, HERE, private, owner, targets)
        for row in MUTATIONS:
            if row[0] in selected:
                yield control(private, owner, row)
        if REASONS in selected:
            yield recorded_reasons(private)


def control(private: Path, owner: OwnedProcesses, row: tuple) -> tuple[bool, int, str]:
    """Plant one defect, a row of MUTATIONS, in the private copy, run the suite on it and grade what broke."""
    name, original, old, new, expect = row
    owner.checkpoint()
    path = private / original.relative_to(REPO)
    pristine = path.read_bytes()
    if not apply_control(path, old, new):
        print(f"[FAIL] {name}: its anchor is no longer in "
              f"{original.relative_to(REPO)}")
        return False, 1, ""
    status, output = run_suite(private / HERE.relative_to(REPO), owner)
    path.write_bytes(pristine)
    caught = suite_failed(status, output)
    named = any(line.startswith("FAIL " + expect)
                for line in output.splitlines())
    #: the checks this control really broke, so the expectation above is
    #: readable evidence rather than a claim
    broke = [line[len("FAIL "):].split(" got ")[0].strip()
             for line in output.splitlines() if line.startswith("FAIL ")]
    good = caught and (named or name not in NAMED_CHECK_REQUIRED)
    if caught and named:
        print(f"[ ok ] {name}: caught by \"{expect}\"")
    elif good:
        print(f"[ ok ] {name}: caught, though not by \"{expect}\"; "
              f"broke {sorted(set(broke))[:3]}")
    elif caught:
        print(f"[FAIL] {name}: \"{expect}\" stayed green; only "
              f"{sorted(set(broke))[:3]} broke")
    else:
        reason = "the suite stayed green" if TALLY_RE.search(output) else "no completed suite tally"
        print(f"[FAIL] {name}: {reason} (make exit {status})")
    return good, status, output


def recorded_reasons(private: Path) -> tuple[bool, int, str]:
    """A RECORDED REASON HAS TO STILL DESCRIBE SOMETHING. Each defect this
    suite cannot see is still a line in the source; if the line has gone,
    the reason has gone with it and the entry is a stale claim."""
    lines, good = [], True
    for name, original, old, _why in NOT_SEPARATELY_OBSERVABLE:
        path = private / original.relative_to(REPO)
        if old not in path.read_text(encoding="utf-8"):
            lines.append(f"[FAIL] {name}: recorded as not separately observable, "
                         f"but its anchor is no longer in {original.relative_to(REPO)}")
            good = False
        else:
            lines.append(f"[note] {name}: not separately observable here")
    print("\n".join(lines))
    return good, 0 if good else 1, "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
