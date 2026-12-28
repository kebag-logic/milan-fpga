#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Plant strict-priority defects in copies of adp_tx_arbiter.sv; require named failures (#1106).

sim_main.cpp is built with the higher source s_data, sim_super.cpp with
s_adp, sim_trunk.cpp on the trunk trunk_wrap.sv ranks as milan_datapath does
(one build per shipping image), sim_fifo.cpp on the control lane's frame FIFO
alone, sim_gate.cpp on the MAC's lower-frame gate alone and sim_torn.cpp on a
gPTP frame torn as the guard's reset starts. The clean control must pass all
six first; each mutant then runs the harnesses its row names,
and each of them must fail the check its row names for it. A compile error or
a crash never counts as a kill. No checkout file is edited. The FIFO rows
plant their defect in a copy of KL_ctl_tx_fifo.sv (#1115), the gate rows in a
copy of KL_mac_tx_gate.sv (#1118), the wrapper rows in a copy of
trunk_wrap.sv (a watchdog window shorter than the product's, the gate's
timeout or recovery), the torn rows in a copy of torn_wrap.sv (the merge
recovery's wiring, #1137), and the datapath rows in a copy of milan_datapath.sv
the trunk or the torn harness reads (the gate's derivation, gptp_ctl_mux's drain).
The run rows build nothing new: they pass the clean trunk harness an argument that
breaks what its run M (#1121) or N (#1252) rests on, and rows with the same argument share one
run. M takes most of the trunk harness's time, so it runs in the clean control and
in the rows that name an M check; every other row's trunk runs with +no_egress.
--after-run (make all) leaves M out of the clean control too: make run has just
passed it on the checkout's own build of the trunk. That build goes by file times:
after a copy that keeps them, run make clean first.
"""

import argparse
import os
import signal
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import mutant_stage  # noqa: E402
RTL = HERE / "../../../hdl/ieee17221/adp/adp_tx_arbiter.sv"
WRAP = HERE / "trunk_wrap.sv"
FIFO = HERE / "../../../hdl/milan/KL_ctl_tx_fifo.sv"
GATE = HERE / "../../../hdl/milan/KL_mac_tx_gate.sv"
P1_HI = "P1 every contested boundary granted to the higher source"
T_CLASS_A = "T 1 Gb/s class A takes every contested boundary at adp_tx_mux"
T_GPTP = "T 1 Gb/s gPTP takes every contested boundary at gptp_ctl_mux"
R_HOLD = "R 1 Gb/s class A waits at most one lower frame's beats, one a cycle"
T_WHOLE = "T 1 Gb/s every frame whole: data, keep and last as offered"
F_WHOLE = "F1 every beat as offered: data, keep and last"
F_OPEN = "F1 inside a frame the output is valid on every clock, its first transfer to its last"
F_HELD = "F1 a refused beat is held: valid, data, keep and last unchanged until it is taken"
#: the FIFO's output, the anchors a pause is planted at: the output lane's
#: declaration and the FIFO's output ports
M_TOP = "  wire [LANE_W_C-1:0] m_top_w;\n"
M_PORTS = "    .m_axis_tvalid      (m_tvalid),\n    .m_axis_tready      (m_tready),"
M_PAUSED = "    .m_axis_tvalid      (fifo_valid_w),\n    .m_axis_tready      (m_tready & ~pause_q),"
#: a pause of one clock on the output and the RAM's side of it, set by `pause`
PAUSE_LOGIC = """  wire  fifo_valid_w;
  logic refused_q, pause_q;
  always_ff @(posedge clk_i) begin
    if (!rst_n) begin
      refused_q <= 1'b0;
      pause_q   <= 1'b0;
    end else begin
      refused_q <= m_tvalid && !m_tready;
      pause_q   <= {pause};
    end
  end
  assign m_tvalid = fifo_valid_w & ~pause_q;
"""
#: the trunk harness's argument that leaves its run M out
NO_EGRESS = "+no_egress"
O_GPTP = "O 1 Gb/s every gPTP frame starts within its bound"
#: the watchdog's zeroing, the anchor of the recovery rows
RECOVERY_ZERO = ("      if ((!locked_r && !m_tvalid) || beat_accepted ||\n"
                 "          (recovery_i && !(locked_r && !flush_r && !src_tvalid_w))) to_cnt_r <= '0;")
#: each row: name, anchor, replacement, and the check each named harness must fail
MUTANTS = (
    # Alternate the grant on a contested boundary instead of using priority.
    ("round_robin_restored",
     "      if (data_valid && adp_valid) gsel = HI_SRC_P;  // both -> the higher",
     "      if (data_valid && adp_valid) gsel = ~sel_r;   // both -> alternate",
     {"main": P1_HI, "super": P1_HI, "trunk": T_CLASS_A}),
    # Invert which source wins a contested boundary.
    ("priority_inverted", "gsel = HI_SRC_P;", "gsel = !HI_SRC_P;",
     {"main": P1_HI, "super": P1_HI, "trunk": T_CLASS_A}),
    # Force the contested grant to the datapath, ignoring HI_SRC_P.
    ("parameter_ignored", "gsel = HI_SRC_P;", "gsel = 1'b0;",
     {"super": P1_HI, "trunk": T_GPTP}),
    # Re-arbitrate whenever both sources are valid, even while locked.
    ("frame_cut_for_higher",
     "    if (!locked_r) begin\n      active = data_valid | adp_valid;",
     "    if (!locked_r || (data_valid && adp_valid)) begin\n      active = data_valid | adp_valid;",
     {"main": "P2 frame in flight never cut", "super": "P2 frame in flight never cut",
      "trunk": T_WHOLE}),
    # Gate fresh grants to the higher source only. Not graded by sim_super: its
    # supervision cases wait on s_data, which this defect never serves.
    ("lower_never_granted", "      active = data_valid | adp_valid;",
     "      active = HI_SRC_P ? adp_valid : data_valid;",
     {"main": "P4 lower source progress under full admitted load",
      "trunk": "T 1 Gb/s gPTP frames all delivered"}),
    # Apply the MAC gate to a locked frame too, so a gate that closes
    # mid-frame stalls the frame in flight (#1118, M4).
    ("gate_cuts_a_frame", "  wire lo_held_w  = !locked_r && !lo_open_i;", "  wire lo_held_w  = !lo_open_i;",
     {"super": "c5: closing mid-frame never cuts the frame"}),
    # Ignore the MAC gate: the lower source starts a frame into a full MAC.
    ("gate_ignored", "  wire lo_held_w  = !locked_r && !lo_open_i;", "  wire lo_held_w  = 1'b0;",
     {"super": "c5: closed gate holds the lower first beat"}),
    # The whole watchdog paused under recovery, as before #1137 round 3: a
    # frame torn as a reset starts holds the merges until after it ends.
    ("watchdog_paused_in_recovery", RECOVERY_ZERO,
     "      if (recovery_i || (!locked_r && !m_tvalid) || beat_accepted) to_cnt_r <= '0;",
     {"super": "c6: a source silent in its locked frame is closed under recovery",
      "torn": "E1 gptp_ctl_mux closes the torn frame inside the reset"}),
    # The count runs through the parked close beat under recovery: a torn
    # episode on gmii_mii then sets lane 4's stall bit.
    ("stall_timed_through_flush_in_recovery", RECOVERY_ZERO,
     RECOVERY_ZERO.replace("!(locked_r && !flush_r && !src_tvalid_w)", "!(locked_r && !src_tvalid_w)"),
     {"super": "c6: its close beat parked at a refusing MAC is no stall", "torn": "E1 no merge reports a stall"}),
    # The stall verdict not paused at all under recovery.
    ("stall_reported_in_recovery", RECOVERY_ZERO,
     RECOVERY_ZERO.replace(" ||\n          (recovery_i && !(locked_r && !flush_r && !src_tvalid_w))", ""),
     {"super": "c6: a refusal under recovery is no stall"}),
)


#: the frame FIFO's rows: name, anchor, replacement, and the checks each harness must fail
FIFO_MUTANTS = (
    # Cut the control lane through the FIFO: a frame then holds the trunk for
    # its packer's whole fill.
    ("control_fifo_cut_through",
     "    .FRAME_FIFO          (1),\n    .DROP_OVERSIZE_FRAME (1),",
     "    .FRAME_FIFO          (0),\n    .DROP_OVERSIZE_FRAME (0),",
     {"fifo": "F1 no frame's first beat leaves before its last is in", "trunk": R_HOLD}),
    # Accept a frame's partial last beat without storing it: the tail is lost
    # and the frame runs into the next one.
    ("control_fifo_lost_tail",
     "    .s_axis_tvalid      (s_tvalid),",
     "    .s_axis_tvalid      (s_tvalid & ~(s_tlast & (s_top_w != LANE_W_C'(LANES_C - 1)))),",
     {"fifo": F_WHOLE, "trunk": T_WHOLE}),
    # Store every last beat as full: the final keep loses the frame's length.
    ("control_fifo_wrong_final_lane",
     "    .s_axis_tuser       (s_top_w),",
     "    .s_axis_tuser       (s_tlast ? LANE_W_C'(LANES_C - 1) : s_top_w),",
     {"fifo": F_WHOLE, "trunk": T_WHOLE}),
    # Leave the oversize drop unreported (lane 5's abort at A_TXARB_DIAG).
    ("control_fifo_overflow_disconnected",
     "    .status_overflow    (overflow_o),",
     "    .status_overflow    (),",
     {"fifo": "F6 one overflow pulse, for the 257-beat frame"}),
    # Pause one clock after a refused beat is taken, inside a frame: every
    # octet is kept and the refused beat held, but the frame no longer moves
    # one beat a clock, which #1121's T_egress counts on (the second review).
    ("control_fifo_pause_on_resume",
     (M_TOP, M_PORTS),
     (M_TOP + PAUSE_LOGIC.format(pause="refused_q && m_tvalid && m_tready && !m_tlast"), M_PAUSED),
     {"fifo": F_OPEN, "trunk": R_HOLD}),
    # Drop valid for the clock after a refused one: the refused beat is not
    # held, against AXI4-Stream's rule (the first review).
    ("control_fifo_valid_dropped_after_refusal",
     (M_TOP, M_PORTS),
     (M_TOP + PAUSE_LOGIC.format(pause="m_tvalid && !m_tready"), M_PAUSED),
     {"fifo": F_HELD}),
)

#: the MAC occupancy gate's rows (#1118): name, anchor, replacement, and the
#: sim_gate.cpp check it must fail, or the check each named harness must fail.
#: One row per edge of its count, its timer and its recovery.
OPEN = "  assign open_o  = !lo_r && !recovery_i && !rec_r && !quar_r;"
TAKE = "        if (took_w && !txend_w && cnt_r != CNT_W_C'(CNT_MAX_P)) cnt_r <= cnt_r + 1'b1;"
END = "        else if (txend_w && !took_w && cnt_r != '0)             cnt_r <= cnt_r - 1'b1;"
STUCK = "  assign stuck_o = (to_r == TO_W_C'(TO_CYC_P)) || quar_r;"
QUAR = "        if (rst_r && !reinit_i && !seen_r) begin"
PULSE = "          to_evt_o <= (to_r == TO_W_C'(TO_CYC_P - 1));"
V_REOPEN = "V 1 Gb/s the gate opens on the clock after it, with no frame end"
GATE_MUTANTS = (
    # A modular count: an end with nothing counted wraps it, so the next lower
    # frame counts phantom frames ahead of it.
    ("gate_count_wraps", END, END.replace(" && cnt_r != '0)", ")           "), "G5 and its end opens it"),
    # No top: past CNT_MAX_P frames the count wraps to none.
    ("gate_count_unbounded", TAKE, TAKE.replace(" && cnt_r != CNT_W_C'(CNT_MAX_P)", ""),
     "G9 closed one end short of CNT_MAX_P + 1"),
    # A take and an end on one clock count up: the next lower frame waits for
    # a frame that has left (#1137 round 1, X1).
    ("gate_take_and_end_counts_up", TAKE, TAKE.replace(" && !txend_w", ""),
     "G11 its own end opens it (no count gained)"),
    # A take and an end on one clock count down: the next lower frame's gate
    # opens on the frame ahead's end, so a second lower frame enters (X2).
    ("gate_take_and_end_counts_down", END, END.replace(" && !took_w", ""),
     "G11 the class A frame's end leaves it closed (no count lost)"),
    # Class A frames close the gate too: admitted class A can then hold it shut.
    ("gate_counts_class_a", "        if (took_w && mac_took_lo_i) begin",
     "        if (took_w) begin",
     {"gate": "G2 a class A frame taken leaves it open", "trunk": O_GPTP}),
    # The first end opens the gate, whichever frame it was.
    ("gate_ignores_position", "          if (ahead_r == '0) lo_r    <= 1'b0;",
     "          if (1'b1) lo_r    <= 1'b0;", "G3 closed while the two class A frames end"),
    # An end on the admission clock is counted as a frame still ahead.
    ("gate_end_counted_ahead", "(txend_w && cnt_r != '0) ? cnt_r - 1'b1 : cnt_r;",
     "cnt_r;", "G10 its own end, the next, opens it"),
    # The timer opens the gate (#1137 round 1, B2): a lost frame's successor
    # then enters with the lost one still counted nowhere.
    ("gate_timer_reopens", OPEN, OPEN.replace("!lo_r &&", "(!lo_r || stuck_o) &&"),
     "G6 the timeout leaves it closed"),
    # Every frame end restarts the timer: under steady class A a lost frame is
    # never reported.
    ("gate_timer_restarted_by_ends", "        if (!lo_r || left_w) begin",
     "        if (!lo_r || txend_w) begin", "G7 the ends did not restart it: the pulse at the timeout"),
    # The frame's own end does not stop the timer on its clock: an end on the
    # last clock short of the timeout reports a loss.
    ("gate_end_on_deadline_reported", "        if (!lo_r || left_w) begin",
     "        if (!lo_r) begin", "G6 with no pulse"),
    # The report a clock early (#1137 round 1, M3 moved it three).
    ("gate_pulse_early", PULSE, PULSE.replace("TO_CYC_P - 1", "TO_CYC_P - 2"),
     "G6 no pulse a clock short of the timeout"),
    # The report never comes: its compare past the count's last value.
    ("gate_pulse_never", PULSE, PULSE.replace("TO_CYC_P - 1", "TO_CYC_P"),
     "G6 the pulse on the timeout's clock"),
    # The stuck level a clock early.
    ("gate_stuck_early", STUCK, STUCK.replace("TO_CYC_P", "TO_CYC_P - 1"), "G6 and not stuck"),
    # No stuck level: the timer runs on and reports the same loss again.
    ("gate_stuck_never", STUCK, "  assign stuck_o = 1'b0;", "G6 stuck_o rises"),
    # The timer runs past the timeout and wraps.
    ("gate_timer_unbounded", "        end else if (!stuck_o) begin", "        end else begin",
     "G6 one pulse a closure"),
    # A forget leaves the counts standing: a frame its reset lost holds the
    # gate closed until the timeout and past it.
    ("gate_forget_ignored", "      if (forget_i) begin\n        cnt_r   <= '0;",
     "      if (1'b0) begin\n        cnt_r   <= '0;",
     {"gate": "G8 open the clock after, the counts cleared", "trunk": V_REOPEN}),
    # Every recovery forgets, a discard and the sys side's reset too (#1137
    # round 3, B3): a lower frame still in the MAC's eth side is forgotten and
    # a second enters.
    ("gate_forgets_on_any_recovery", "      if (forget_i) begin\n",
     "      if (forget_i || recovery_i) begin\n",
     "G14 a lower frame still in the MAC holds the gate past a discard"),
    # No end is counted through a discard: the frame that ends inside it holds
    # the gate after it.
    ("gate_ends_paused_in_recovery", "      end else begin\n        if (took_w",
     "      end else if (!recovery_i) begin\n        if (took_w",
     "G14 an end inside a discard is counted: open after it"),
    # No quarantine: after a reset of the sys side alone the next end, an old
    # frame's sent again or a class A frame's, opens the gate.
    ("gate_quarantine_never", "          quar_r   <= 1'b1;", "          quar_r   <= 1'b0;",
     "G13 closed after it, though its frame ended inside it"),
    # Quarantined, and open all the same.
    ("gate_quarantine_not_gating", OPEN, OPEN.replace(" && !quar_r", ""),
     "G13 an end after it opens nothing"),
    # Every reset quarantines, the guard's whole one too: no reset opens it.
    ("gate_quarantine_after_full_reset", QUAR, QUAR.replace(" && !seen_r", ""),
     "G14 forget_i first, then the reset level alone: open after it"),
    # A forget seen once excuses every later reset of the sys side alone.
    ("gate_forget_seen_forever", "        if (!reinit_i) seen_r <= 1'b0;", "        if (1'b0) seen_r <= 1'b0;",
     "G14 a sys-only reset after them is still quarantined"),
    # The quarantine outlives the next whole reset.
    ("gate_quarantine_outlives_forget", "        seen_r  <= 1'b1;\n        quar_r  <= 1'b0;\n",
     "        seen_r  <= 1'b1;\n", "G13 and opens it"),
    # A frame the crossing destroys is counted (#1137 round 3, B1, Opus's S2):
    # the next lower frame waits for an end that never comes.
    ("gate_counts_dropped", "  wire                took_w   = mac_took_i && !drop_i;",
     "  wire                took_w   = mac_took_i;", "G12 the class A frames it destroyed are not counted"),
    # The gate opens as the guard's reset falls, while the crossing still
    # destroys what it takes.
    ("gate_lag_unheld", "      rec_r        <= drop_i;", "      rec_r        <= recovery_i;",
     "G12 closed on its second"),
    # Open on the clock the recovery falls: a grant in the cycle of the
    # transition (#1137 round 1, B1).
    ("gate_recovery_not_held", OPEN, OPEN.replace(" && !rec_r", ""),
     {"gate": "G8 closed on the clock it falls", "trunk": V_REOPEN}),
    # Open on a recovery's first clock, until its register follows.
    ("gate_recovery_registered_only", OPEN, OPEN.replace(" && !recovery_i", ""),
     "G8 recovery closes an open gate on its first clock"),
    # A loss reported on a recovery's first clock, for a frame the reset, not
    # a loss, removed.
    ("gate_pulse_in_recovery", "      to_evt_o     <= 1'b0;\n      if (forget_i) begin",
     "      to_evt_o     <= forget_i && lo_r && to_r == TO_W_C'(TO_CYC_P - 1);\n      if (forget_i) begin",
     "G8 a timeout on recovery's first clock raises no pulse"),
)

#: the wrapper's rows: name, anchor, replacement, and the trunk check it must fail
WRAP_MUTANTS = (
    # The windows before #1135. Behind the lower-frame gate (#1118) no run
    # here reaches them, the review's trace included, so each is graded
    # against the longest stretch the bounds allow at 100 Mb/s; 2^17 would
    # clear both, and the windows stay at 2^18 (A_TXARB_DIAG).
    ("ctl_tx_window_2_15", "parameter int CT_TO_P    = 18,", "parameter int CT_TO_P    = 15,",
     "S 100 Mb/s ctl_tx_mux's window is over its longest stretch"),
    ("gptp_ctl_window_2_16", "parameter int GC_TO_P    = 18,", "parameter int GC_TO_P    = 16,",
     "S 100 Mb/s gptp_ctl_mux's window is over its longest stretch"),
    # No lower-frame gate (#1118): the lower lane fills the MAC ahead of class A.
    ("gate_absent", "parameter bit GATE_P     = 1'b1,", "parameter bit GATE_P     = 1'b0,",
     "T 1 Gb/s the MAC never holds a second lower frame"),
    # The MAC boundary's window equal to the gPTP merge's: both would close an
    # abandoned frame on the same cycle.
    ("adp_tx_window_unstaggered", "parameter int M_TO_P     = 19,", "parameter int M_TO_P     = 18,",
     "S adp_tx_mux's window is over gptp_ctl_mux's (the stagger)"),
    # The gate's timeout at a tenth of the image's line time (#1137 round 1,
    # M2): the AX7101's 1 Gb/s rows then see the gate time out.
    ("gate_timeout_tenth", "* 8 / REBOOT_MAC_MIN_MBPS_P + 1;", "* 8 / (REBOOT_MAC_MIN_MBPS_P * 10) + 1;",
     "V 1 Gb/s the gate never times out"),
    # The recovery not wired to the gate: only a lost frame's end reopens it.
    ("gate_recovery_unwired",
     ".recovery_i (recovery_i), .drop_i (recovery_i), .forget_i (recovery_i),\n      .reinit_i (recovery_i),",
     ".recovery_i (1'b0), .drop_i (1'b0), .forget_i (1'b0),\n      .reinit_i (1'b0),", V_REOPEN),
)

#: the torn wrapper's rows (#1137 round 3): name, anchor, replacement, and the torn check it must fail
TORN_WRAP = HERE / "torn_wrap.sv"
TORN_MUTANTS = (
    # gptp_ctl_mux drains after its abort, as on the switching build before:
    # gPTP's next whole frame is eaten as the torn one's suffix.
    ("torn_gptp_ctl_drains", "parameter bit GC_DRAIN_P = 1'b0,", "parameter bit GC_DRAIN_P = 1'b1,",
     "E2 gPTP's next frame, offered 3 clocks after the release, leaves whole"),
    # The gate not told of the crossing's reset: a close beat the crossing
    # destroys on edge +0 is counted, and the gate waits for its end.
    ("torn_xing_reset_unwired", ".drop_i (gate_recovery_w | xing_rst_i),", ".drop_i (gate_recovery_w),",
     "E3 close beat at +0: uncounted, the gate opens on +3"),
    # The boundary's discard taken as evidence the MAC is empty: a sys-only
    # reset forgets the frame still in the eth side (Fable's B3 counterexample).
    ("torn_discard_forgets", ".forget_i (reinit_i & eth_rst_i),", ".forget_i ((reinit_i & eth_rst_i) | discard_w),",
     "E5 the gate holds the second control frame past the first one's end"),
    # The gate not told of the guard's reset level: no quarantine, and the
    # first one's end lets the second in.
    ("torn_quarantine_unwired", ".reinit_i (reinit_i),", ".reinit_i (1'b0),",
     "E5 the gate holds the second control frame past the first one's end"),
)

#: milan_datapath's rows: name, anchor, replacement, and the trunk check it
#: must fail, or the check each named harness must fail. The harness reads the
#: planted copy (+datapath=) and requires it to read as its wrapper, which the
#: rows above grade: the trunk the gate's derivation, the torn harness
#: gptp_ctl_mux's drain.
DATAPATH = HERE / "../../../hdl/milan/milan_datapath.sv"
DATAPATH_MUTANTS = (
    # The timeout at 1000 Mb/s whatever the MAC's slowest rate: the Arty's
    # MII MAC would report a frame still leaving at 100 Mb/s as lost.
    ("datapath_timeout_at_gigabit", "* 8 / REBOOT_MAC_MIN_MBPS_P + 1;", "* 8 / 1000 + 1;",
     "S MAC_GATE_TO_US_C reads as milan_datapath's"),
    # The timeout's clocks at a 100 MHz clock's rate instead of the datapath's.
    ("datapath_timeout_clock", "int'((longint'(MILAN_CLK_FREQ_HZ) * MAC_GATE_TO_US_C",
     "int'((longint'(100_000_000) * MAC_GATE_TO_US_C", "S MAC_GATE_TO_CYC_C reads as milan_datapath's"),
    # The envelope frame without its preamble, start delimiter and gap.
    ("datapath_frame_unframed", "MAC_GATE_FRAME_OCTETS_C = 2_000 + 8 + 12;", "MAC_GATE_FRAME_OCTETS_C = 2_000;",
     "S the gate's frame is milan_soc.py's _ETH_MAX_FRAME_LINE_OCTETS"),
    # The count's top below the frames the MAC can hold.
    ("datapath_count_top", "MAC_GATE_CNT_MAX_C = REBOOT_MAC_TX_OCTETS_P / 84 + 2;",
     "MAC_GATE_CNT_MAX_C = 8;", "S MAC_GATE_CNT_MAX_C reads as milan_datapath's"),
    # gptp_ctl_mux drains after its abort on the switch build again: gPTP's
    # next whole frame is eaten there (E2), which the wrapper alone would miss.
    ("datapath_gptp_ctl_drains", ".DRAIN_ABORT_P(1'b0), .TO_LOG2_P(18)) gptp_ctl_mux (",
     ".DRAIN_ABORT_P(GPTP_MII_SWITCH_P), .TO_LOG2_P(18)) gptp_ctl_mux (",
     {"torn": "S gptp_ctl_mux drains after an abort as milan_datapath's does"}),
)

#: the runs' rows: name, the argument the clean trunk harness is given, and the check it must then fail
RUN_MUTANTS = (
    # One writer of the frame FIFO sends the contract's least record, 14
    # octets, under the driver's floor: twice the frames fit the FIFO (#1121).
    ("egress_writer_under_the_floor_1000", "+fifo_record=14",
     "M 1 Gb/s an SRP record leaves the line within T_egress of its commit"),
    ("egress_writer_under_the_floor_100", "+fifo_record=14",
     "M 100 Mb/s an SRP record leaves the line within T_egress of its commit"),
    # The firmware counts a notice's second at the mailbox output only (#1252).
    ("notice_second_at_the_mailbox_1000", "+notice_apart=1001",
     "N 1 Gb/s two counters notices are a second apart on the line"),
    ("notice_second_at_the_mailbox_100", "+notice_apart=1001",
     "N 100 Mb/s two counters notices are a second apart on the line"),
)


#: the make variable that names each mutable file, and its copy's suffix
OVERRIDES = {"TRUNK_WRAP": "trunk_wrap.sv", "FIFO_RTL": "KL_ctl_tx_fifo.sv", "GATE_RTL": "KL_mac_tx_gate.sv",
             "TORN_WRAP": "torn_wrap.sv"}


def edited(text: str, anchor: str | tuple[str, ...], replacement: str | tuple[str, ...]) -> str | None:
    """text with each anchor replaced by its replacement, or None where an anchor is not there exactly once."""
    pairs = zip(anchor, replacement) if isinstance(anchor, tuple) else ((anchor, replacement),)
    for a, r in pairs:
        if text.count(a) != 1:
            return None
        text = text.replace(a, r)
    return text


def run_harnesses(work: Path, name: str, source: str, checks: dict[str, str | None],
                  mutated: dict[str, str] | None = None,
                  run_args: tuple[str, ...] = ()) -> dict[str, tuple[int, str]] | None:
    """Build and run the harnesses checks names: each one's exit code and output, or None if one does not compile.

    mutated maps an OVERRIDES make variable to the text that replaces its file;
    run_args are passed to every harness run. The trunk is one build per
    shipping image (the Makefile's trunk-build); its outcome is all of theirs.
    Its run M is left out where a check is named and is not one of M's.
    """
    rtl = work / f"{name}.sv"
    rtl.write_text(source)
    wrap_args = []
    for variable, text in (mutated or {}).items():
        copy = work / f"{name}_{OVERRIDES[variable]}"
        copy.write_text(text)
        wrap_args.append(f"{variable}={copy}")
    builds = (
        ("main", "main-build", work / ("obj_main_" + name), "MAIN_MDIR",
         "Vadp_tx_sim"),
        ("super", "super-build", work / ("obj_super_" + name), "SUPER_MDIR",
         "Vadp_tx_super"),
        ("trunk", "trunk-build", work / ("obj_trunk_" + name), "TRUNK_MDIR",
         ("_ax7101/Vadp_tx_trunk", "_arty/Vadp_tx_trunk")),
        ("fifo", "fifo-build", work / ("obj_fifo_" + name), "FIFO_MDIR",
         "Vadp_tx_fifo"),
        ("gate", "gate-build", work / ("obj_gate_" + name), "GATE_MDIR",
         "Vadp_tx_gate"),
        ("torn", "torn-build", work / ("obj_torn_" + name), "TORN_MDIR",
         ("_fixed/Vadp_tx_torn", "_switch/Vadp_tx_torn")),
    )
    executables = {}
    for binary, target, mdir, option, executable in builds:
        if binary not in checks:
            continue
        build = ["make", "-s", "-C", str(HERE), target, f"ARB_RTL={rtl}",
                 f"{option}={mdir}", *wrap_args,
                 f"VERILATOR={os.environ.get('VERILATOR', 'verilator')}"]
        result = subprocess.run(build, capture_output=True, text=True, check=False)
        if result.returncode:
            print((result.stdout + result.stderr)[-2000:])
            print(f"FAIL {name}: compilation failed")
            return None
        executables[binary] = ([Path(f"{mdir}{suffix}") for suffix in executable]
                               if isinstance(executable, tuple) else [mdir / executable])
    outcomes = {}
    for binary in checks:
        rcs, output = [], ""
        check = checks[binary]
        without_m = binary == "trunk" and check is not None and not check.startswith("M ")
        args = (*run_args, NO_EGRESS) if without_m else run_args
        for executable in executables[binary]:
            result = subprocess.run([str(executable), *args], capture_output=True,
                                    text=True, check=False, cwd=HERE)
            rcs.append(result.returncode)
            output += result.stdout + result.stderr
        #: a failed check in any build is the harness's failure; a crash in any is never a kill
        rc = 1 if set(rcs) == {0, 1} else max(rcs)
        outcomes[binary] = (rc, output)
    return outcomes


def graded(name: str, checks: dict[str, str | None], outcomes: dict[str, tuple[int, str]] | None) -> bool:
    """Require the clean or failing outcome checks names of each harness, and print the verdict."""
    if outcomes is None:
        return False
    passed = all(
        (rc == 0 and "RESULT: PASS" in output) if checks[binary] is None
        else (rc == 1 and f"[FAIL] {checks[binary]}" in output)
        for binary, (rc, output) in outcomes.items())
    print(f"[{'PASS' if passed else 'FAIL'}] {name}")
    if passed:
        for binary, check in checks.items():
            if check is not None:
                print(f"  named rejection ({binary}): {check}")
    elif not passed:
        for _, output in outcomes.values():
            print(output)
    return passed


def run_case(work: Path, name: str, source: str, checks: dict[str, str | None],
             mutated: dict[str, str] | None = None, run_args: tuple[str, ...] = ()) -> bool:
    """Run the harnesses checks names (run_harnesses) and grade them."""
    return graded(name, checks, run_harnesses(work, name, source, checks, mutated, run_args))


def main() -> int:
    """Run the clean control first, then require every named defect to fail."""
    parser = argparse.ArgumentParser(description="Plant adp_tx's defects; require named failures.")
    parser.add_argument("--after-run", action="store_true",
                        help="make run has just passed: leave run M out of the clean control")
    after_run = parser.parse_args().after_run

    def interrupted(_signum: int, _frame: object) -> None:
        """Unwind temporary storage when the caller stops the campaign."""
        raise SystemExit(143)

    signal.signal(signal.SIGTERM, interrupted)
    source = RTL.read_text()
    killed = 0
    with mutant_stage.directory("adp-tx-mutants-") as directory:
        work = Path(directory)
        clean = {"main": None, "super": None, "trunk": None, "fifo": None, "gate": None, "torn": None}
        if after_run:
            print("clean control without run M (--after-run): make run graded it")
        if not run_case(work, "clean", source, clean, run_args=(NO_EGRESS,) if after_run else ()):
            return 1
        for name, anchor, replacement, checks in MUTANTS:
            if source.count(anchor) != 1:
                print(f"FAIL {name}: expected exactly one mutation anchor")
                continue
            if run_case(work, name, source.replace(anchor, replacement), checks):
                killed += 1
        fifo = FIFO.read_text()
        for name, anchor, replacement, checks in FIFO_MUTANTS:
            planted = edited(fifo, anchor, replacement)
            if planted is None:
                print(f"FAIL {name}: expected exactly one of each mutation anchor")
                continue
            if run_case(work, name, source, checks, {"FIFO_RTL": planted}):
                killed += 1
        gate = GATE.read_text()
        for name, anchor, replacement, check in GATE_MUTANTS:
            if gate.count(anchor) != 1:
                print(f"FAIL {name}: expected exactly one mutation anchor")
                continue
            checks = check if isinstance(check, dict) else {"gate": check}
            if run_case(work, name, source, checks, {"GATE_RTL": gate.replace(anchor, replacement)}):
                killed += 1
        wrap = WRAP.read_text()
        for name, anchor, replacement, check in WRAP_MUTANTS:
            if wrap.count(anchor) != 1:
                print(f"FAIL {name}: expected exactly one mutation anchor")
                continue
            if run_case(work, name, source, {"trunk": check}, {"TRUNK_WRAP": wrap.replace(anchor, replacement)}):
                killed += 1
        torn = TORN_WRAP.read_text()
        for name, anchor, replacement, check in TORN_MUTANTS:
            if torn.count(anchor) != 1:
                print(f"FAIL {name}: expected exactly one mutation anchor")
                continue
            if run_case(work, name, source, {"torn": check}, {"TORN_WRAP": torn.replace(anchor, replacement)}):
                killed += 1
        datapath = DATAPATH.read_text()
        for name, anchor, replacement, check in DATAPATH_MUTANTS:
            if datapath.count(anchor) != 1:
                print(f"FAIL {name}: expected exactly one mutation anchor")
                continue
            copy = work / f"{name}_milan_datapath.sv"
            copy.write_text(datapath.replace(anchor, replacement))
            checks = check if isinstance(check, dict) else {"trunk": check}
            if run_case(work, name, source, checks, run_args=(f"+datapath={copy}",)):
                killed += 1
        shared: dict[str, dict[str, tuple[int, str]] | None] = {}
        for name, argument, check in RUN_MUTANTS:
            if argument not in shared:
                shared[argument] = run_harnesses(work, name, source, {"trunk": check}, run_args=(argument,))
            if graded(name, {"trunk": check}, shared[argument]):
                killed += 1
    total = (len(MUTANTS) + len(FIFO_MUTANTS) + len(GATE_MUTANTS) + len(WRAP_MUTANTS) + len(TORN_MUTANTS)
             + len(DATAPATH_MUTANTS) + len(RUN_MUTANTS))
    print(f"adp_tx mutants: {killed}/{total} killed")
    return 0 if killed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
