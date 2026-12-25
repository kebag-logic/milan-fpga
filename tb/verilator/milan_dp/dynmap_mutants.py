#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Planted controls for the #658 [DYNMAP] leg in milan_dp: prove its checks can fail.

sim_nxn.cpp's [DYNMAP] section (the dynmap leg, shipping AX 1x1 TDM8 shape)
grades the power-on audio maps, a SET_STREAM_FORMAT under Milan v1.2 5.4.2.7
and the maps a restored 4-channel input format leaves. #658's ruling
(comment 5988843004, item 5) names two controls: an empty reset, and no clip
after the restore. Each must fail its check. Two more cover the arms the
ruling's two cannot reach: the output clip, which only the boot-window arm
exercises, and the crossbar RAMs, which only the CSR readback grades.

Seven more remove the boot window's guard arms, one each (review R490-1 F1):
the CSR writer's hold at all four sites, then at each store alone; the
CLOSED terminal; the sweep after the terminal; its drain clock; and the edit
face's wait. Each is caught by the staged arm that places its stimulus on
the clock the guard owns.

Twenty-four more, the #637 controls, plant one defect each in the parent's
channel-map record writer and restore (milan_datapath's amr_* blocks) or in
the device-face arbiter KL_pp_shadow adds in front of the backend, and each
is caught by its named [MAPREC] check: the trigger, the debounce, the empty
list read as an erased record (#763), every framed record refused, the
crc16 ignored, both roll-backs, the faces' waits, the change qualification
(DR2b), the taint, the restore's own writes, the entity enable, the three
DR2c arms, the restore's two deadlines, and four arbiter and glue arms.

The #637 round-2 controls follow (reviews R669-1 and R670-1): seven that
disconnect PP_STAT's composition of the map restore's verdict (busy, done,
fail, blank and the validated-record test), eleven on the restore's value
and recovery arms (the put-back of a refused set and of an erased record,
the hole rule, the layout and id, the ranges, both conflicting-key rules, a
D3 pass-0 abort, a refused put-back that does not roll back, and the record
id of each port), and the round-1 ordering, which REMOVEs a port's reset set
only just before its saved set: the maprec8 leg catches it with a stream
channel moved between output ports. Those that need several ports run on
the maprec8 and maprec4 legs (the 8x8 shape's output ports, the 4x4 shape's
input ports). A row may name several checks; it is caught only when every
one of them fails.

Three more remove one term each from the map restore's validated-record
test, the one PP_STAT blank reads (D3 section 3 rule 7, 8.7): the crc16, the
layout and id, and the magic and length. Each is caught by a window whose
only record is a framed map record failing that term alone, which must read
blank.

Three more, the #70 volatile set, make one of the three things Milan v1.2
5.3.4.1, 5.3.4.2 and 5.3.12 clear by a power cycle survive the [VOLATILE]
section's planted one: the lock, the registered-controller list and the
IDENTIFY value. Nothing the parent owns can carry them across (D3 section 9),
so each arm deletes that item's reset term in a COPY of the processor's hdl/
tree, the plant the processor's own d3_mutants.py VOLATILE arms make, and the
leg is rebuilt against the copy (PP_DIR). Each is caught by its own
[VOLATILE] check.

Twenty-nine more guard the [MAPREC] seam checks, which put one stimulus on one
clock of the record engine before the engine moves out of milan_datapath.
Four delete a reset term that matters only when a reset lands inside the map
restore: the walk's edit and record requests, its hold of the edit face and
the edit server's open transaction. The last two show only when the next
boot runs no map restore to take the face again. A fifth makes a completed
restore mark the output record dirty, so that it is rewritten with the same
bytes. Two let the done of the input record's write drop a change on its
clock: one that names the input record, and one that names the output
record. Three move the restore's per-wait deadline: a byte taken on its
clock no longer holds it off, or it fires a millisecond early or late. Eight
change what the reboot controller and the backend read of the engine during
the three failing writes: the tick, the alarm or the pend one clock late,
the alarm and the pend one clock late together, the alarm dropped on every
tick, the ticks stopped by the alarm, a millisecond restarted by a write
error, and a failure that rolls the maps back. The last drops an output
change on the clock the third failure gives the input record up.

Five more test the state an aimed edge leaves: the done and the give-up
keep their record dirty on another record's change, a boot with nothing to
restore or a reset's first clock gives the walk the edit face, and the
give-up drops a change that names its own record. Two test a change
against the input record's bit instead of the record in hand, at the done
and at the give-up, which only an aim at the output record shows. Three
move the writer's own bound: its expiry wins over a done on the deadline
clock, it fires a millisecond early, or it no longer abandons the write.

A seam row is caught only when the leg fails EXACTLY the checks
dynmap_seam_failures.py lists for it, each as often as listed, with the
tally's failure count equal to the list's length: an extra failure, a
missing one or a run with no tally refuses the row. So a seam row cannot
pass on collateral damage. Two of its rows (fourth attempt, no alarm) are
older rows that the seam checks also name, held to the same rule.

The empty reset is also planted under the two end-to-end checks the ruling
asks for, each in its own suite: the listener (tb/verilator/milan_dp_render,
whose `T18 POWER-ON` decodes stream channel c at TDM8 serial slot c) and the
talker (tb/verilator/capture_coherence's milan_datapath leg, whose columns
carry TDM capture slot c in stream channel c). Neither issues a map command,
so both must fail when the power-on map is empty.

Each defect is planted in a COPY of milan_datapath and the leg is rebuilt
through its suite's own recipe (`make dynmap-build`, `make tdm8render-build`
or `make dp-build`, with DP_SRC and the objdir overridden) and run. A mutant
is caught only when the leg FAILS by its own verdict (a `[FAIL]` line or a
tally with failures, read by scripts/suite_tally.py) AND the named check is
among the failures; a crash or an abort is not a catch. Each leg's positive
control is its clean build, run again here. Before it, the campaign makes the
generated inputs each selected leg reads (its LEGS entry's last field)
through that suite's own rules, and refuses the leg when one is still absent:
every build keeps them with `-o`, and a fresh clone has made none outside
milan_dp, so the listener leg ran with no ROM, microcode or entity image and
failed its control (#929).

What bounds a run: no host-time deadline. The leg is cycle-bounded by
construction (each AEM command waits a fixed number of cycles for its answer,
the restore wait is bounded, the AXI4-Lite BFM gives up after a fixed number
of cycles per handshake), so a mutant ends no later than the clean leg. This
is an explicit campaign outside the sweep (docs/testing/TESTING.md); the
SIGTERM handler turns a kill into an exit that removes the temporary
directory.

Usage: make -C tb/verilator/milan_dp dynmap-mutants
       (or python3 dynmap_mutants.py [--jobs J] [N ...] from
       tb/verilator/milan_dp, where each N selects one mutant by its 1-based
       place in MUTATIONS; the clean control of each selected leg runs every
       time; J mutants run at once, at most two of them building, default 1)
Exit 0 = every selected mutant was caught and the clean leg still passes.
"""

import collections
import concurrent.futures
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
DP_RTL = HERE / "../../../hdl/milan/milan_datapath.sv"
#: the #637 arbiter's file, planted through the suite's SHADOW_SRC
SHADOW_RTL = HERE / "../../../hdl/milan/KL_pp_shadow.sv"
#: the processor's hdl/ tree, copied whole for a "pp:<file>" arm and handed
#: to the recipe as PP_DIR; the submodule checkout is never edited
PP_HDL = HERE / "../../../protocol-processor/hdl"
#: each leg's suite, build target, objdir variable, clean objdir, executable,
#: the arguments it runs with and the generated inputs its build may not remake,
#: which prepare() makes first
LEGS = {
    "dynmap": (HERE, "dynmap-build", "DYNMAP_MDIR", "obj_dynmap",
               "Vmilan_dp_dynmap", (), ("ltn_rom.hex", "ucode.hex")),
    "maprec8": (HERE, "maprec8-build", "MAPREC8_MDIR", "obj_maprec8",
                "Vmilan_dp_maprec8", (), ("ltn_rom.hex", "ucode.hex")),
    "maprec4": (HERE, "maprec4-build", "MAPREC4_MDIR", "obj_maprec4",
                "Vmilan_dp_maprec4", (), ("ltn_rom.hex", "ucode.hex")),
    "listener": (HERE / "../milan_dp_render", "tdm8render-build", "TDM8R_MDIR",
                 "obj_tdm8r", "Vmilan_dp_tdm8r", (),
                 ("ltn_rom.hex", "ucode.hex", "tdm8r_aemi.bin")),
    "talker": (HERE / "../capture_coherence", "dp-build", "DP_MDIR", "obj_dp",
               "Vcoherence_dp", ("--quick",), ("ltn_rom.hex", "ucode.hex")),
}
sys.path.insert(0, str(HERE / "../../../scripts"))
from suite_tally import log_reports_failure, scan  # noqa: E402
import mutant_stage  # noqa: E402
from dynmap_seam_collateral import SEAM_COLLATERAL  # noqa: E402
from dynmap_seam_failures import SEAM_FAILURES, SEAM_TAGS  # noqa: E402

#: at most two mutant elaborations at once, whatever --jobs says: a build is
#: the larger share of a mutant's memory and of its CPU
BUILD_SLOTS = threading.Semaphore(2)

#: the two image constants: the stores' reset value and the window's source
IMG_IN = "  localparam logic [AMAP_IN_KEYS_C*8-1:0] AMAP_IN_IMAGE_C = amap_in_image();"
IMG_OUT = "  localparam logic [AMAP_OUT_KEYS_C-1:0] AMAP_OUT_IMAGE_C = amap_out_image();"
#: the clip's reading of the processor's published rows, per direction
ROW_IN = ("      if ((s < ACMP_SINKS_C) && pp_aecp_fmt_in_v_w[s])\n"
          "        amap_in_ch_w[s] = pp_aecp_fmt_in_w[64*s + 22 +: 10];\n")
ROW_OUT = ("      if ((s < ACMP_SRC_C) && pp_aecp_fmt_out_v_w[s])\n"
           "        amap_out_ch_w[s] = pp_aecp_fmt_out_w[64*s + 22 +: 10];\n")
#: the boot writer's enable onto the two crossbar write legs
WRITER = "  wire amap_boot_wr_w   = amap_boot_r || amap_boot_last_r;"

EMPTY = [(IMG_IN, IMG_IN.replace("amap_in_image()", "'0")),
         (IMG_OUT, IMG_OUT.replace("amap_out_image()", "'0"))]

#: the CSR writer's hold at its four sites: the two crossbar write muxes and
#: the two stores (review R490-1 F1). The RAM sites are not planted alone:
#: on this shape the boot writer drives both write legs on every busy clock
#: and each mux gives that leg priority, so neither RAM site can change a
#: write here (README, "The boot window's guard arms").
HOLD = "&& !amap_boot_busy_w && !aecp_locked"
HOLD_CAPTURE_RAM = ("(!aecp_odmap_wr_p_w && !amap_edit_txn_active_r\n"
                    f"                     {HOLD}")
HOLD_RENDER_RAM = ("(!aecp_dmap_wr_p_w && !amap_edit_txn_active_r\n"
                   f"                     {HOLD}")
HOLD_OUT_STORE = (f"          {HOLD}\n"
                  "          && cfg_chmap_wr_en && cfg_chmap_wr_side")
HOLD_IN_STORE = (f"          {HOLD}\n"
                 "          && cfg_chmap_wr_en && !cfg_chmap_wr_side")


def unheld(site: str) -> tuple[str, str]:
    """The edit that removes the hold's term at one site."""
    return (site, site.replace(HOLD, "&& !aecp_locked"))


#: the window's end: its terminal, its sweep and the sweep's drain clock
TERMINAL = "if (amap_boot_r && (pp_restore_done_w || pp_restore_closed_w)) begin"
SWEEP = "        amap_boot_last_r <= 1'b1;\n"
DRAIN = "      amap_boot_drain_r <= amap_boot_last_r && amap_boot_wrap_w;"
WAIT = "  assign pp_amap_edit_wait_w = amap_boot_busy_w;"

#: #637: PP_STAT's composition of the map restore (milan_datapath)
STAT_BUSY = "  assign pp_stat_busy_w  = pp_restore_busy_w || (pp_restore_done_w && amr_rs_hold_r);"
STAT_DONE = "  assign pp_stat_done_w  = pp_restore_done_w && !amr_rs_hold_r;"
STAT_FAIL = "  assign pp_stat_fail_w  = pp_restore_fail_w || amr_rs_fail_r;"
STAT_BLANK_HOLD = "  assign pp_stat_blank_w = pp_restore_blank_w && !amr_rs_hold_r"
STAT_BLANK_FAIL = "\n                           && !amr_rs_fail_r"
STAT_BLANK_VALID = " && !amr_rs_valid_r;"
#: the map restore's validated-record test (AS_RJDG)
VALID = "          if (amr_hframe_r && amr_hid_r && (amr_hcrc_r == amr_crc_r))\n"
#: the two marks that send a port to stage 2's put-back: a refused saved set
#: (AS_EEND) and an erased, unframed or refused record (AS_RJDG)
PB_REFUSED = "            if (!amr_ok_r) amr_pb_r <= amr_pb_r | amr_rmask_w;\n"
PB_RECORD = ("            //! port's reset set comes back in stage 2\n"
             "            amr_pb_r <= amr_pb_r | amr_rmask_w;\n")
#: The former restore order (#637): stage 0 takes nothing down, and stage 1
#: REMOVEs a well-formed record's port just before ADDing its saved set
ROUND1_ORDER = [
    ("                       || ((amr_stage_r == 2'd2) && !(|(amr_pb_r & amr_rmask_w)))) begin",
     "                       || (amr_stage_r == 2'd0)\n"
     "                       || ((amr_stage_r == 2'd2) && !(|(amr_pb_r & amr_rmask_w)))) begin"),
    ("            //! well formed: ADD the saved set to the port stage 0 emptied\n"
     "            amr_step_r <= 2'd1;\n"
     "            amr_src_r  <= 1'b0;\n",
     "            amr_step_r <= 2'd0;\n"
     "            amr_src_r  <= 1'b1;\n"),
    ("          if (amr_ok_r || (amr_step_r == 2'd1)) begin",
     "          if (amr_ok_r && (amr_stage_r == 2'd1) && (amr_step_r == 2'd0)) begin\n"
     "            amr_step_r <= 2'd1;\n"
     "            amr_src_r  <= 1'b0;\n"
     "            amr_st_r   <= AS_ECNT;\n"
     "          end else if (amr_ok_r || (amr_step_r == 2'd1)) begin"),
]

#: the seam checks: the restore's wait bound, and one-clock-late copies of
#: what the reboot controller and the backend read of the engine
SEAM_WAIT = "(32'(amr_wd_r) > (amr_rs_w ? AMR_RS_TMO_MS_P : AMR_MEM_TMO_MS_P))"
SEAM_LATE_REGS = ("  end : amr_ms_tick\n",
                  "  end : amr_ms_tick\n"
                  "  logic amr_tick_late_r, amr_alarm_late_r, amr_pend_late_r;\n"
                  "  always_ff @(posedge axis_clk) begin\n"
                  "    amr_tick_late_r  <= amr_tick_r;\n"
                  "    amr_alarm_late_r <= amr_alarm_r;\n"
                  "    amr_pend_late_r  <= |amr_dirty_r;\n"
                  "  end\n")
#: the two places a write's outcome updates the dirty bits, keeping every
#: change of that clock but the record's own: the done of a write, and the
#: third failure giving the record up; and the end of a completed restore
SEAM_KEEP = "amr_dirty_r <= (amr_dirty_r | amr_set_w) & ~amr_rmask_w;"
SEAM_DROP = "amr_dirty_r <= amr_dirty_r & ~amr_rmask_w;"
SEAM_DONE = ("            if (!amr_taint_r && !amr_set_r_w)\n"
             f"              {SEAM_KEEP}\n")
SEAM_GIVE_UP = ("            if (!amr_set_r_w)\n"
                f"              {SEAM_KEEP}\n"
                "            amr_alarm_r <= 1'b1;\n")
#: the boot that has nothing to restore, which never takes the edit face
SEAM_NO_RESTORE = ("            amr_rs_hold_r <= 1'b0;\n"
                   "            amr_st_r      <= AS_SVC;\n"
                   "          end else if (pp_restore_done_w) begin\n")
#: the engine's state machine, which the first-clock plant precedes with its register
SEAM_FSM = "  always_ff @(posedge axis_clk or negedge axis_resetn) begin : amr_fsm\n"
SEAM_RESTORED = ("              amr_own_r     <= 1'b0;\n"
                 "              amr_rs_hold_r <= 1'b0;\n"
                 "              amr_st_r      <= AS_SVC;\n")
#: the writer's wait for a record write's done, its expiry and the walk's
#: event that restarts the wait count
SEAM_PROGRESS = "  wire amr_prog_w = mrec_gnt_w || mrec_done_w || mrec_err_w\n"
SEAM_WWAIT = ("          if (mrec_done_w) begin\n"
              "            //! the backend holds the record from this done (D3 7.1); an\n"
              "            //! untainted write clears it, a change on this edge wins\n"
              + SEAM_DONE +
              "            amr_r_r  <= (32'(amr_r_r) >= AMR_NR_C - 1) ? '0 : amr_r_r + AMR_RW_C'(1);\n"
              "            amr_st_r <= AS_SVC;\n"
              "          end else if (mrec_err_w || amr_expire_w) begin\n"
              "            amr_abort_r <= amr_expire_w;\n"
              "            amr_st_r    <= AS_WBACK;\n"
              "          end\n"
              "        end\n"
              "        AS_WBACK: begin\n")
#: the same state with its expiry tested before its done
SEAM_WWAIT_EXPIRY_FIRST = ("          if (mrec_err_w || amr_expire_w) begin\n"
                           "            amr_abort_r <= amr_expire_w;\n"
                           "            amr_st_r    <= AS_WBACK;\n"
                           "          end else if (mrec_done_w) begin\n"
                           + SEAM_DONE +
                           "            amr_r_r  <= (32'(amr_r_r) >= AMR_NR_C - 1) ? '0 : amr_r_r + AMR_RW_C'(1);\n"
                           "            amr_st_r <= AS_SVC;\n"
                           "          end\n"
                           "        end\n"
                           "        AS_WBACK: begin\n")

# (leg, name, [(the text it replaces, its replacement)], the check it must fail,
#  or a tuple of checks that must all fail)
MUTATIONS = [
    ("dynmap", "an empty reset: the power-on image holds no mapping", EMPTY,
     "[DYNMAP] power-on SPI 0: number_of_mappings"),
    ("dynmap", "no clip after the restore: the window ignores a restored input format",
     [(ROW_IN, "")],
     "[DYNMAP] restored SPI 0: number_of_mappings"),
    ("dynmap", "no output clip: the window ignores a STREAM_OUTPUT row",
     [(ROW_OUT, "")],
     "[DYNMAP] window, output row staged at 4 ch: capture RAM keys 0..7 hold "
     "the output map"),
    ("dynmap", "the boot writer never fills the crossbar RAMs",
     [(WRITER, "  wire amap_boot_wr_w   = 1'b0;")],
     "[DYNMAP] power-on: render RAM keys 2..9 hold the input map"),
    ("dynmap", "the CSR writer is not held while the boot writer is busy",
     [unheld(HOLD_CAPTURE_RAM), unheld(HOLD_RENDER_RAM), unheld(HOLD_OUT_STORE),
      unheld(HOLD_IN_STORE)],
     "[DYNMAP] CSR hold, input: no CSR write splits the store from the RAM"),
    ("dynmap", "the input store alone takes a CSR write while the writer is busy",
     [unheld(HOLD_IN_STORE)],
     "[DYNMAP] CSR hold, input: no CSR write splits the store from the RAM"),
    ("dynmap", "the output store alone takes a CSR write while the writer is busy",
     [unheld(HOLD_OUT_STORE)],
     "[DYNMAP] CSR hold, output: no CSR write splits the store from the RAM"),
    ("dynmap", "the boot window ignores the CLOSED terminal",
     [(TERMINAL, "if (amap_boot_r && pp_restore_done_w) begin")],
     "[DYNMAP] CSR hold, input: CSR lands in both once the sweep after CLOSED "
     "has ended"),
    ("dynmap", "no sweep after the restore's terminal",
     [(SWEEP, "        amap_boot_last_r <= 1'b0;\n")],
     "[DYNMAP] CLOSED on the roll-back's clock: render RAM keys 2..9 hold the "
     "input map"),
    ("dynmap", "no drain clock: busy ends while the last boot write is in flight",
     [(DRAIN, "      amap_boot_drain_r <= 1'b0;")],
     "[DYNMAP] CSR hold, input: no CSR write splits the store from the RAM"),
    ("dynmap", "the edit face never waits for the boot writer",
     [(WAIT, "  assign pp_amap_edit_wait_w = 1'b0;")],
     "[DYNMAP] edit meets the sweep: the ADD is answered only after the sweep "
     "ends"),
    ("dynmap", "the map writer never marks a record dirty",
     [("      amr_dirty_r <= amr_dirty_r | amr_set_w;\n",
       "      amr_dirty_r <= amr_dirty_r;\n")],
     "[MAPREC] empty: the window holds the codec's records and the pend has fallen"),
    ("dynmap", "an empty saved list reads as an erased record (#763)",
     [("          if (!amr_hframe_r || !amr_hid_r || (amr_hcrc_r != amr_crc_r)\n",
       "          if (!amr_hframe_r || !((|amr_li_r) || (|amr_lo_r))\n"
       "              || !amr_hid_r || (amr_hcrc_r != amr_crc_r)\n")],
     "[MAPREC] empty, after the power cycle: SPI 0: number_of_mappings"),
    ("dynmap", "no first-dirty window: the change is written at the next tick",
     [("            if (amr_mscnt_r == 10'd500) begin", "            if (1'b1) begin")],
     "[MAPREC] empty: the write waited out the 500 ms first-dirty window"),
    ("dynmap", "the restore refuses every framed record",
     [("              || amr_malformed_r || amr_refuse_r) begin", "              || 1'b1) begin")],
     "[MAPREC] saved, after the power cycle: SPI 0: number_of_mappings"),
    ("dynmap", "the restore ignores the record's crc16",
     [("(amr_hcrc_r != amr_crc_r)", "1'b0")],
     "[MAPREC] torn input record: SPI 0: number_of_mappings"),
    ("dynmap", "a failed walk rolls nothing back",
     [("          amr_rb_r      <= 1'b1;\n", "          amr_rb_r      <= 1'b0;\n")],
     "[MAPREC] roll-back: SPI 0: number_of_mappings"),
    ("dynmap", "the roll-back sweeps the RAMs and leaves the stores",
     [("      if (amap_boot_r || amr_rb_r) begin", "      if (amap_boot_r) begin")],
     "[MAPREC] roll-back: SPI 0: number_of_mappings"),
    ("dynmap", "the roll-back puts the stores back and never sweeps the RAMs",
     [("        amap_boot_last_r <= amr_rb_r;", "        amap_boot_last_r <= 1'b0;")],
     "[MAPREC] roll-back: render RAM keys 2..9 hold the input list"),
    ("dynmap", "the map restore runs over the D3 walk's roll-back",
     [("(pp_restore_rb_w || (pp_rs_cause_w != 3'd0))", "(pp_rs_cause_w != 3'd0)")],
     "[MAPREC] D3 roll-back: SPI 0: number_of_mappings"),
    ("dynmap", "GET_AUDIO_MAP does not wait for the map restore",
     [("                          && (amr_rs_hold_r || !(amap_srv_r && amap_sel_match_w));",
       "                          && !(amap_srv_r && amap_sel_match_w);")],
     "[MAPREC] held GET: answered with the restored list"),
    ("dynmap", "the format judge does not wait for the map restore",
     [("                             || (amr_rs_run_w && (pp_gsi_kind_w == 2'd0)",
       "                             || (1'b0 && (pp_gsi_kind_w == 2'd0)")],
     "[MAPREC] held SET_STREAM_FORMAT: BAD_ARGUMENTS against the restored list"),
    ("dynmap", "the entity enable does not wait for the map restore",
     [("      .enable_i          ((pp_enable_w | cfg_adp_enable) && !amr_rs_hold_r),",
       "      .enable_i          (pp_enable_w | cfg_adp_enable),")],
     "[MAPREC] held GET: the entity enable waits for the map restore"),
    ("dynmap", "every phase-5 beat marks its record, changed or not (DR2b)",
     [("      if (amap_edit_live_wr_p && (amap_edit_type_r == DESC_STREAM_PORT_IN_C)",
       "      if (amap_edit_beat_w && (pp_amap_edit_phase_w == 3'd5) && amap_edit_context_w\n"
       "          && (amap_edit_type_r == DESC_STREAM_PORT_IN_C)")],
     "[MAPREC] unchanged: no record write follows an unchanged edit"),
    ("dynmap", "a restore write counts as a change",
     [("  assign amap_edit_live_wr_p = axis_resetn && amap_edit_beat_w && !amr_own_r",
       "  assign amap_edit_live_wr_p = axis_resetn && amap_edit_beat_w")],
     "[MAPREC] saved: the restore itself writes no record"),
    ("dynmap", "a change after the latch does not taint the write",
     [("      if (amr_set_r_w) amr_taint_r <= 1'b1;\n", "")],
     "[MAPREC] taint: the window ends on the final list"),
    ("dynmap", "a fourth attempt follows the third failure",
     [("          if (amr_fails_r == 2'd2) begin", "          if (amr_fails_r == 2'd3) begin")],
     ("[MAPREC] failing writes: three attempts, then no more",
      "[MAPREC] failing writes, clock by clock: three attempts, then the alarm")),
    ("dynmap", "no backoff between attempts",
     [("            amr_st_r    <= AS_WBWAIT;", "            amr_st_r    <= AS_WLAT;")],
     "[MAPREC] failing writes: the attempts are at least 500 ms apart"),
    ("dynmap", "the last failed attempt raises no alarm",
     [("            amr_alarm_r <= 1'b1;", "            amr_alarm_r <= 1'b0;")],
     ("[MAPREC] failing writes: PP_STAT[4], the alarm, is raised",
      "[MAPREC] failing writes, clock by clock: three attempts, then the alarm")),
    ("dynmap", "the map restore has no per-wait deadline",
     [("(amr_rs_w ? AMR_RS_TMO_MS_P : AMR_MEM_TMO_MS_P)",
       "(amr_rs_w ? 32'h7FFF_FFFF : AMR_MEM_TMO_MS_P)")],
     "[MAPREC] silent memory: the walk ends at its per-wait deadline"),
    ("dynmap", "the map restore has no aggregate deadline",
     [("          || (amr_rs_w && amr_agg_x_r));", "          || (1'b0 && amr_agg_x_r));")],
     "[MAPREC] slow memory: SPI 0: number_of_mappings"),
    ("dynmap", "the arbiter does not drain a read the map writer abandoned",
     [("        da_drain_r <= 1'b1;\n", "        da_drain_r <= 1'b0;\n")],
     "[MAPREC] silent memory, late answer: a later change reaches the window", "shadow"),
    ("dynmap", "the arbiter's selection moves while the backend serves a command",
     [("  assign da_free_w = !nvm_busy_w && !nvm_gnt_w && !nvm_done_w && !nvm_err_w\n",
       "  assign da_free_w = !nvm_gnt_w && !nvm_done_w && !nvm_err_w\n")],
     "[MAPREC] shared face: both writers' records are in the window", "shadow"),
    ("dynmap", "the map writer's pending is not reported",
     [("                    | amap_unflushed_i\n", "")],
     "[MAPREC] empty: PP_STAT pend rises with the accepted change", "shadow"),
    ("dynmap", "the map writer's alarm does not reach nvm_alarm",
     [("      .alarm_i         (nvm_alarm_w | amap_alarm_i),", "      .alarm_i         (nvm_alarm_w),"),
      ("  assign nvm_alarm_o     = nvm_alarm_w | amap_alarm_i;", "  assign nvm_alarm_o     = nvm_alarm_w;")],
     "[MAPREC] failing writes: PP_STAT[4], the alarm, is raised", "shadow"),
    ("listener", "an empty reset, under the listener's end-to-end check", EMPTY,
     "T18 POWER-ON: with no map command since the reset, the lane renders "
     "injected events"),
    ("talker", "an empty reset, under the talker's end-to-end check", EMPTY,
     "[V] every requested column was decoded"),
    # ---- #637: PP_STAT's composition (D3 3 rule 7, 8.7) ------------------
    ("dynmap", "the map restore's roll-back is not composed into PP_STAT fail",
     [(STAT_FAIL, "  assign pp_stat_fail_w  = pp_restore_fail_w;")],
     ("[MAPREC] roll-back: PP_STAT fail 1",
      "[MAPREC] first-record device error: PP_STAT fail 1",
      "[MAPREC] slow memory: PP_STAT fail 1",
      "[MAPREC] silent memory: PP_STAT fail 1")),
    ("dynmap", "PP_STAT blank ignores a validated map record",
     [(STAT_BLANK_VALID, ";")],
     ("[MAPREC] saved, after the power cycle: PP_STAT blank 0",
      "[MAPREC] empty, after the power cycle: PP_STAT blank 0")),
    ("dynmap", "PP_STAT blank ignores the map restore's failure",
     [(STAT_BLANK_FAIL, "\n                           ")],
     "[MAPREC] first-record device error: PP_STAT blank 0"),
    ("dynmap", "PP_STAT busy does not cover the map restore",
     [(STAT_BUSY, "  assign pp_stat_busy_w  = pp_restore_busy_w;")],
     "[MAPREC] saved: PP_STAT reads busy, not done, not blank, while the map "
     "restore holds"),
    ("dynmap", "PP_STAT done does not wait for the map restore",
     [(STAT_DONE, "  assign pp_stat_done_w  = pp_restore_done_w;")],
     "[MAPREC] saved: PP_STAT reads busy, not done, not blank, while the map "
     "restore holds"),
    ("dynmap", "PP_STAT blank is published before the map restore ends",
     [(STAT_BLANK_HOLD, "  assign pp_stat_blank_w = pp_restore_blank_w")],
     "[MAPREC] saved: PP_STAT reads busy, not done, not blank, while the map "
     "restore holds"),
    ("dynmap", "the map restore takes every record it reads for a validated one",
     [(VALID, "          if (1'b1)\n")],
     "[MAPREC] first boot: PP_STAT blank 1"),
    # ---- #637: the restore's value and recovery arms (D3 8.3, 18.4)
    ("dynmap", "a saved set the ADD rule refuses is never put back",
     [(PB_REFUSED, "")],
     "[MAPREC] put-back: SPI 0: number_of_mappings"),
    ("dynmap", "an erased or refused record's port is never put back",
     [(PB_RECORD, "")],
     "[MAPREC] first boot: SPI 0: number_of_mappings"),
    ("dynmap", "no hole rule: a mapping after an UNUSED entry is not refused",
     [("amr_malformed_r <= 1'b1;", "amr_malformed_r <= 1'b0;")],
     ("[MAPREC] hole, input: SPI 0: number_of_mappings",
      "[MAPREC] hole, output: SPO 0: number_of_mappings")),
    ("dynmap", "the layout version is not judged",
     [("11'd2: amr_hid_r    <= (mrec_rdata_w == AMR_LAYOUT_C);",
       "11'd2: amr_hid_r    <= 1'b1;")],
     ("[MAPREC] wrong layout, input: SPI 0: number_of_mappings",
      "[MAPREC] wrong layout, output: SPO 0: number_of_mappings")),
    ("dynmap", "the record id is not judged",
     [("amr_hid_r    <= amr_hid_r && (mrec_rdata_w == amr_rid_w);",
       "amr_hid_r    <= amr_hid_r;")],
     ("[MAPREC] wrong id, input: SPI 0: number_of_mappings",
      "[MAPREC] wrong id, output: SPO 0: number_of_mappings")),
    ("dynmap", "a field outside every ADD range is dropped, not refused",
     [("                    //! outside every range an ADD accepts\n"
       "                    amr_refuse_r <= 1'b1;",
       "                    //! outside every range an ADD accepts\n"
       "                    amr_refuse_r <= 1'b0;")],
     ("[MAPREC] range, input stream channel: SPI 0: number_of_mappings",
      "[MAPREC] range, input cluster: SPI 0: number_of_mappings",
      "[MAPREC] range, output stream: SPO 0: number_of_mappings",
      "[MAPREC] range, output cluster: SPO 0: number_of_mappings")),
    ("dynmap", "one input cluster, two mappings: not refused",
     [("amr_refuse_r <= 1'b1;   //! one cluster, two mappings",
       "amr_refuse_r <= 1'b0;   //! one cluster, two mappings")],
     "[MAPREC] conflicting keys, input: SPI 0: number_of_mappings"),
    ("dynmap", "one output stream channel, two clusters: not refused",
     [("amr_refuse_r <= 1'b1;   //! one stream channel, two clusters",
       "amr_refuse_r <= 1'b0;   //! one stream channel, two clusters")],
     "[MAPREC] conflicting keys, output: SPO 0: number_of_mappings"),
    ("dynmap", "the map restore runs over a D3 abort in pass 0",
     [("(pp_restore_rb_w || (pp_rs_cause_w != 3'd0))", "(pp_restore_rb_w)")],
     "[MAPREC] D3 pass-0 abort: SPI 0: number_of_mappings"),
    # ---- #637: across ports (the maprec8 and maprec4 legs) ---------------
    ("maprec8", "the round-1 ordering: a port's reset set comes down just before its saved set",
     ROUND1_ORDER,
     "[MAPREC] transfers, after the power cycle: port 0: the mappings are the "
     "expected list"),
    ("maprec8", "a refused put-back does not roll back",
     [("            amr_st_r <= AS_RB;   //! a refused take-down or put-back",
       "            amr_r_r  <= amr_r_r + AMR_RW_C'(1);\n"
       "            amr_st_r <= AS_RNEXT;")],
     "[MAPREC] refused put-back: port 7: number_of_mappings"),
    ("maprec8", "the map restore's roll-back is not composed into PP_STAT fail, 8x8",
     [(STAT_FAIL, "  assign pp_stat_fail_w  = pp_restore_fail_w;")],
     "[MAPREC] refused put-back: PP_STAT fail 1"),
    ("maprec8", "an output port refused a key another port holds is never put back",
     [(PB_REFUSED, "")],
     "[MAPREC] conflicting keys across ports: port 7: number_of_mappings"),
    ("maprec8", "every output port writes and reads output port 0's record",
     [("        amr_rid_w  = 8'h70 + 8'(p);", "        amr_rid_w  = 8'h70;")],
     "[MAPREC] transfers, after the power cycle: port 7: the mappings are the "
     "expected list"),
    ("maprec4", "every input port writes and reads input port 0's record",
     [("        amr_rid_w  = 8'h60 + 8'(p);", "        amr_rid_w  = 8'h60;")],
     ("[MAPREC] inputs: the window holds the codec's records and the pend has fallen",
      "[MAPREC] inputs, after the power cycle: port 0: the mappings are the "
      "expected list")),
    ("maprec4", "the last input port's refused saved set is never put back",
     [(PB_REFUSED, "")],
     "[MAPREC] put-back, last port: port 3: number_of_mappings"),
    # ---- #637: the validated-record test behind PP_STAT blank, a term each
    ("dynmap", "the validated-record test ignores the crc16",
     [(VALID, "          if (amr_hframe_r && amr_hid_r)\n")],
     "[MAPREC] lone crc-bad input record: PP_STAT blank 1"),
    ("dynmap", "the validated-record test ignores the layout and the id",
     [(VALID, "          if (amr_hframe_r && (amr_hcrc_r == amr_crc_r))\n")],
     ("[MAPREC] lone wrong-layout input record: PP_STAT blank 1",
      "[MAPREC] lone wrong-id output record: PP_STAT blank 1")),
    ("dynmap", "the validated-record test ignores the magic and the length",
     [(VALID, "          if (amr_hid_r && (amr_hcrc_r == amr_crc_r))\n")],
     "[MAPREC] lone wrong-magic output record: PP_STAT blank 1"),
    # ---- #70: the volatile set across the planted power cycle, a reset
    # term each deleted in a processor copy (Milan v1.2 5.3.4.1, 5.3.4.2, 5.3.12)
    ("dynmap", "the lock survives the power cycle",
     [("      lk_held_r   <= 1'b0;\n", "")],
     "[VOLATILE] the lock is clear after the restore: SET_NAME from B is SUCCESS",
     "pp:aecp/KL_aecp_notify.sv"),
    ("dynmap", "the registered-controller list survives the power cycle",
     [("      valid_r     <= '0;\n", "")],
     "[VOLATILE] the registry is empty after the restore",
     "pp:aecp/KL_aecp_notify.sv"),
    ("dynmap", "the IDENTIFY value survives the power cycle",
     [("      for (int unsigned i = 0; i < N_CONTROL_P;    i++) ident_r[i]  <= 8'd0;\n", "")],
     "[VOLATILE] IDENTIFY reads 0 after the restore",
     "pp:aecp/KL_aecp_dyn_state.sv"),
    # ---- the seam checks: one stimulus on one clock of the record engine
    ("dynmap", "the walk's edit request survives a reset",
     [("      amr_ed_req_r    <= 1'b0;\n", "")],
     ("[MAPREC] reset inside the restore, a reset set's take-down requested: PP_STAT fail 0",
      "[MAPREC] reset inside the restore, the input record's ADD requested: PP_STAT fail 0")),
    ("dynmap", "the walk's record request survives a reset",
     [("      amr_req_r       <= 1'b0;\n", "")],
     "[MAPREC] reset inside the restore, the output record's request, not yet granted: PP_STAT fail 0"),
    ("dynmap", "the walk keeps the edit face across a reset",
     [("      amr_own_r       <= 1'b0;\n", "")],
     ("[MAPREC] reset inside the restore, then a boot with no map restore: the walk never took the edit face",
      "[MAPREC] reset inside the restore, then a boot with no map restore: a controller's REMOVE is SUCCESS")),
    ("dynmap", "the edit server's open transaction survives a reset",
     [("\n      amap_edit_txn_active_r <= 1'b0;\n", "\n")],
     "[MAPREC] reset inside the restore, then a boot with no map restore: the CSR writer reaches the input store"),
    ("dynmap", "the done clears a record that a change names on its clock",
     [("            if (!amr_taint_r && !amr_set_r_w)\n", "            if (!amr_taint_r)\n")],
     "[MAPREC] edit at write completion: the window ends on the saved list after every try"),
    ("dynmap", "a byte on the deadline's clock does not hold the deadline off",
     [("  wire amr_expire_w = amr_waiting_w && !amr_prog_w\n", "  wire amr_expire_w = amr_waiting_w\n")],
     "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: number_of_mappings"),
    ("dynmap", "the restore's wait expires a millisecond early",
     [(SEAM_WAIT, SEAM_WAIT.replace(") > (", ") >= ("))],
     "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: number_of_mappings"),
    ("dynmap", "the restore's wait expires a millisecond late",
     [(SEAM_WAIT, SEAM_WAIT.replace("AMR_RS_TMO_MS_P :", "AMR_RS_TMO_MS_P + 1 :"))],
     "[MAPREC] expiry at the last beat, one clock late: SPI 0: number_of_mappings"),
    ("dynmap", "the reboot controller's tick is one clock late",
     [SEAM_LATE_REGS, ("      .ms_tick_i       (amr_tick_r),", "      .ms_tick_i       (amr_tick_late_r),")],
     "[MAPREC] failing writes, clock by clock: the reboot controller's tick is the writer's millisecond"),
    ("dynmap", "the alarm reaches the backend one clock late",
     [SEAM_LATE_REGS, ("      .amap_alarm_i      (amr_alarm_r),", "      .amap_alarm_i      (amr_alarm_late_r),")],
     "[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock the pend falls"),
    ("dynmap", "the pend reaches the backend one clock late",
     [SEAM_LATE_REGS, ("      .amap_unflushed_i  (|amr_dirty_r),", "      .amap_unflushed_i  (amr_pend_late_r),")],
     "[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock the pend falls"),
    ("dynmap", "a write error restarts the millisecond",
     [("      amr_ms_r   <= (32'(amr_ms_r) == AMR_MS_CYC_P - 1) ? '0",
       "      amr_ms_r   <= ((32'(amr_ms_r) == AMR_MS_CYC_P - 1) || mrec_err_w) ? '0")],
     "[MAPREC] failing writes, clock by clock: one tick every millisecond to the end, never moved by a failure"),
    ("dynmap", "a failed write rolls the maps back",
     [("            amr_alarm_r <= 1'b1;\n", "            amr_alarm_r <= 1'b1;\n            amr_rb_r    <= 1'b1;\n")],
     "[MAPREC] failing writes, clock by clock: the maps hold the REMOVE through the three failures"),
    # ---- the seam checks, round 2: each caught by exactly its listed failures
    ("dynmap", "the done drops another record's change on its clock",
     [(SEAM_DONE, SEAM_DONE.replace(SEAM_KEEP, SEAM_DROP))],
     "[MAPREC] edit at write completion, an output change: the window ends on both new lists"),
    ("dynmap", "the give-up drops another record's change on its clock",
     [(SEAM_GIVE_UP, SEAM_GIVE_UP.replace(SEAM_KEEP, SEAM_DROP))],
     "[MAPREC] a change on the give-up clock: the changed record holds its new list"),
    ("dynmap", "a completed restore marks the output record dirty",
     [(SEAM_RESTORED, SEAM_RESTORED + "              amr_dirty_r   <= amr_dirty_r | (AMR_NR_C'(1) << AMR_NI_C);\n")],
     "[MAPREC] reset inside the restore, the input record's read, a burst in flight: no record is dirty"),
    ("dynmap", "the alarm and the pend reach the backend one clock late together",
     [SEAM_LATE_REGS, ("      .amap_unflushed_i  (|amr_dirty_r),", "      .amap_unflushed_i  (amr_pend_late_r),"),
      ("      .amap_alarm_i      (amr_alarm_r),", "      .amap_alarm_i      (amr_alarm_late_r),")],
     "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock after the third error"),
    ("dynmap", "the alarm drops at every tick",
     [("      .amap_alarm_i      (amr_alarm_r),", "      .amap_alarm_i      (amr_alarm_r && !amr_tick_r),")],
     "[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock after the third error"),
    ("dynmap", "the ticks stop once the alarm is up",
     [("      amr_tick_r <= (32'(amr_ms_r) == AMR_MS_CYC_P - 1);",
       "      amr_tick_r <= (32'(amr_ms_r) == AMR_MS_CYC_P - 1) && !amr_alarm_r;")],
     "[MAPREC] failing writes, clock by clock: one tick every millisecond to the end"),
    # ---- the seam checks, round 3: the state each aimed edge leaves
    ("dynmap", "the done keeps its record dirty on another record's change",
     [(SEAM_DONE, SEAM_DONE.replace("!amr_set_r_w", "!(|amr_set_w)"))],
     "[MAPREC] edit at write completion, an output change: every try writes the input record once"),
    ("dynmap", "the give-up keeps its record dirty on another record's change",
     [(SEAM_GIVE_UP, SEAM_GIVE_UP.replace("!amr_set_r_w", "!(|amr_set_w)"))],
     "[MAPREC] a change on the give-up clock: the aimed try writes the input record three times"),
    ("dynmap", "a boot with nothing to restore takes the edit face for a clock",
     [(SEAM_NO_RESTORE, SEAM_NO_RESTORE.replace("            amr_st_r ",
                                                "            amr_own_r     <= pp_restore_done_w;\n"
                                                "            amr_st_r ")),
      ("        AS_SVC: begin\n", "        AS_SVC: begin\n          amr_own_r <= 1'b0;\n")],
     "[MAPREC] reset inside the restore, then a boot with no map restore: the walk never took the edit face"),
    ("dynmap", "the give-up drops a change that names its own record",
     [(SEAM_GIVE_UP, SEAM_GIVE_UP.replace("if (!amr_set_r_w)", "if (1'b1)"))],
     "[MAPREC] a change on the give-up clock, an input change: the aimed try writes the input record four times"),
    ("dynmap", "a reset gives the walk the edit face for its first clock",
     [(SEAM_FSM, "  logic amr_first_r;   //! high from the reset to the first clock after it\n"
                 "  always_ff @(posedge axis_clk or negedge axis_resetn)\n"
                 "    if (!axis_resetn) amr_first_r <= 1'b1;\n"
                 "    else              amr_first_r <= 1'b0;\n" + SEAM_FSM),
      ("        AS_BOOT: begin\n", "        AS_BOOT: begin\n          amr_own_r <= amr_first_r;\n")],
     "[MAPREC] reset inside the restore, then a boot with no map restore: the walk never took the edit face"),
    # ---- the seam checks, P0c gaps: the output record's own outcome, and the writer's expiry
    ("dynmap", "the done tests an input change, not the record in hand",
     [(SEAM_DONE, SEAM_DONE.replace("!amr_set_r_w", "!amr_set_w[0]"))],
     "[MAPREC] edit at the output record's write completion: that clock's edge leaves the output record dirty"),
    ("dynmap", "the give-up tests an input change, not the record in hand",
     [(SEAM_GIVE_UP, SEAM_GIVE_UP.replace("!amr_set_r_w", "!amr_set_w[0]"))],
     "[MAPREC] a change on the output record's give-up clock: the aimed try writes the output record four times"),
    ("dynmap", "the writer's expiry wins over a done on the deadline clock",
     [(SEAM_WWAIT, SEAM_WWAIT_EXPIRY_FIRST),
      (SEAM_PROGRESS, SEAM_PROGRESS.replace(" || mrec_done_w", ""))],
     "[MAPREC] expiry at the record's last byte, on the deadline clock: the done is progress"),
    ("dynmap", "the writer's wait expires a millisecond early",
     [(SEAM_WAIT, "(amr_rs_w ? (32'(amr_wd_r) > AMR_RS_TMO_MS_P) : (32'(amr_wd_r) >= AMR_MEM_TMO_MS_P))")],
     "[MAPREC] expiry at the record's last byte, on the deadline clock: the done is progress"),
    ("dynmap", "the writer's expiry does not abandon the write",
     [(SEAM_WWAIT, SEAM_WWAIT.replace("            amr_abort_r <= amr_expire_w;\n"
                                      "            amr_st_r    <= AS_WBACK;\n"
                                      "          end\n"
                                      "        end\n",
                                      "            amr_abort_r <= 1'b0;\n"
                                      "            amr_st_r    <= AS_WBACK;\n"
                                      "          end\n"
                                      "        end\n"))],
     "[MAPREC] three writes ended by expiry: three attempts, each ended by its expiry"),
]


def prepare(leg: str) -> str | None:
    """Make the generated inputs `leg` reads, through its suite's own rules, so every build of it (the clean
    control's and each mutant's, which keep them with `-o`) reads the inputs of this tree. None when each is
    there, else why not: a fresh clone has made none outside milan_dp, and a leg built without them runs with
    no ROM, microcode or entity image (#929)."""
    suite, *_rest, keep = LEGS[leg]
    out = subprocess.run(["make", "-s", "-C", str(suite), *keep], capture_output=True, text=True, check=False)
    missing = [name for name in keep if not (suite / name).is_file()]
    if out.returncode != 0 or missing:
        return (f"its suite did not make {', '.join(missing or keep)} (make rc {out.returncode}: "
                f"{(out.stdout + out.stderr)[-500:].strip()})")
    return None


def build(leg: str, dp_path: Path, mdir: Path,
          shadow_path: Path | None = None, log: list[str] | None = None,
          pp_dir: Path | None = None) -> Path | None:
    """Build `leg` against `dp_path` (and `shadow_path` for KL_pp_shadow and
    `pp_dir` for the processor's hdl/ tree, the suite's own when None)
    through its suite's own recipe; the executable, or None when the recipe
    failed or left none, its output's tail then appended to `log`. The
    generated inputs the leg reads are the clean build's: `-o` keeps them
    unmade."""
    suite, target, mvar, _clean, exe_name, _args, keep = LEGS[leg]
    cmd = ["make", "-s", "-C", str(suite)]
    for name in keep:
        cmd += ["-o", name]
    cmd += [target, f"DP_SRC={dp_path}", f"{mvar}={mdir}"]
    if shadow_path is not None:
        cmd += [f"SHADOW_SRC={shadow_path}"]
    if pp_dir is not None:
        cmd += [f"PP_DIR={pp_dir}"]
    with BUILD_SLOTS:
        out = subprocess.run(cmd, capture_output=True, text=True, check=False)
    exe = mdir / exe_name
    if out.returncode != 0 or not exe.is_file():
        if log is not None:
            log.append(out.stdout[-2000:] + out.stderr[-2000:])
        return None
    return exe


def run_leg(leg: str, exe: Path) -> tuple[int, str]:
    """(rc, stdout) of one run of `leg`, from its suite directory, with no
    host deadline: every leg is cycle-bounded (module docstring)."""
    suite, _t, _m, _c, _e, args, _k = LEGS[leg]
    out = subprocess.run([str(exe), *args], cwd=str(suite), capture_output=True,
                         text=True, check=False)
    return out.returncode, out.stdout + out.stderr


def failed_checks(out: str) -> collections.Counter:
    """Each `[FAIL]` line's check, the text before its got/exp values, with
    how many times it failed."""
    names: collections.Counter = collections.Counter()
    for line in out.splitlines():
        text = line.strip()
        if text.startswith("[FAIL] "):
            names[text[len("[FAIL] "):].split(" got=", 1)[0].rstrip()] += 1
    return names


def exact_verdict(out: str, listed: tuple[str, ...]) -> str:
    """'caught' when the run failed exactly the `listed` checks, each as often
    as listed, under a tally that counts as many failures; else what differs."""
    want = collections.Counter(listed)
    got = failed_checks(out)
    failures = scan(out)[1]
    if got == want and failures == len(listed):
        return "caught"
    missing = sorted((want - got).elements())
    extra = sorted((got - want).elements())
    return (f"failed, but not exactly its listed checks: the tally counts {failures} of "
            f"{len(listed)}; missing {missing}; extra {extra}")


#: the exit status of a leg whose harness counted a failure: sim_nxn's
#: main returns 1 then, so any other status is an abort or a crash
FAILING_EXIT = {"dynmap": 1, "maprec8": 1, "maprec4": 1}


def seam_failures(out: str) -> list[str]:
    """The failed checks of a run that fall under a seam case's tag, each as
    often as it failed."""
    return sorted(check for check in failed_checks(out).elements() if any(tag in check for tag in SEAM_TAGS))


def verdict(rc: int, out: str, must_fail: str | tuple[str, ...] | None,
            listed: tuple[str, ...] | None = None, failing_exit: int | None = None,
            collateral: tuple[str, ...] = ()) -> str:
    """'pass', 'caught', or why the run is not evidence. A signal is never a
    catch, nor an exit other than `failing_exit` when the leg has one.
    Every named check must be among the failures. A row with `listed`
    failures (a seam row) must fail exactly those; any other row must fail
    exactly the seam checks of its `collateral`, so no seam failure goes
    unlisted or missing."""
    reason, failed = log_reports_failure(out)
    if rc == 0:
        return "pass" if not failed else f"exited 0 but {reason} - a masked verdict is not evidence"
    if rc < 0:
        return f"died by signal {-rc} - a crash is not a catch"
    if failing_exit is not None and rc != failing_exit:
        return f"exited {rc}, not the harness's failing {failing_exit} - an abort is not a catch"
    if not failed:
        return f"exited {rc} with no harness verdict - a DUT abort is not a catch"
    named = (must_fail,) if isinstance(must_fail, str) else (must_fail or ())
    for check in named:
        if not any(line.strip().startswith("[FAIL]") and check in line for line in out.splitlines()):
            return f"failed, but not the named check ({check!r})"
    if listed is not None:
        return exact_verdict(out, listed)
    want = collections.Counter(collateral)
    got = collections.Counter(seam_failures(out))
    if got != want:
        return (f"failed seam checks other than its collateral list: missing "
                f"{sorted((want - got).elements())}; extra {sorted((got - want).elements())}")
    return "caught"


def plant(name: str, edits: list[tuple[str, str]], work: Path, tag: str,
          source: Path, log: list[str]) -> Path | None:
    """Write the mutant's copy of `source` (the datapath unless the arm names
    KL_pp_shadow); None when a pattern no longer matches exactly once, so the
    mutant would mutate nothing."""
    text = source.read_text()
    for pattern, replacement in edits:
        count = text.count(pattern)
        if count != 1:
            log.append(f"[FAIL] mutation {name!r}: a pattern appears {count} time(s) in "
                       f"{source.name}, expected exactly 1. The RTL moved and this "
                       f"mutant is no longer mutating anything - fix the pattern, do not "
                       f"delete the arm.")
            return None
        text = text.replace(pattern, replacement)
    out = work / f"{source.stem}_{tag}.sv"
    out.write_text(text)
    return out


def plant_pp(name: str, edits: list[tuple[str, str]], work: Path, tag: str,
             leaf: str, log: list[str]) -> Path | None:
    """Copy the processor's hdl/ tree and plant `edits` in its `leaf`; the
    copy, or None when a pattern no longer matches exactly once."""
    planted = plant(name, edits, work, tag, PP_HDL / leaf, log)
    if planted is None:
        return None
    pp_dir = work / f"pp_hdl_{tag}"
    shutil.copytree(PP_HDL, pp_dir)
    shutil.copyfile(planted, pp_dir / leaf)
    return pp_dir


def run_mutant(mutation: tuple, work: Path) -> tuple[bool, list[str]]:
    """Plant one mutation, build and run its leg; (caught, the lines to
    print). A fifth element "shadow" plants it in KL_pp_shadow instead of
    the datapath, and "pp:<file>" in that file of a processor copy."""
    leg, name, edits, breaks = mutation[:4]
    where = mutation[4] if len(mutation) > 4 else ""
    in_shadow = where == "shadow"
    tag = "".join(c if c.isalnum() else "_" for c in name)[:48]
    log: list[str] = []
    if where.startswith("pp:"):
        pp_dir = plant_pp(name, edits, work, tag, where[3:], log)
        if pp_dir is None:
            return False, log
        exe = build(leg, DP_RTL, work / f"obj_{tag}", None, log, pp_dir)
    else:
        planted = plant(name, edits, work, tag, SHADOW_RTL if in_shadow else DP_RTL, log)
        if planted is None:
            return False, log
        if in_shadow:
            exe = build(leg, DP_RTL, work / f"obj_{tag}", planted, log)
        else:
            exe = build(leg, planted, work / f"obj_{tag}", None, log)
    if exe is None:
        log.append(f"[FAIL] mutation {name!r} did not compile; a mutant that cannot build "
                   f"proves nothing about the leg")
        return False, log
    rc, out = run_leg(leg, exe)
    answer = verdict(rc, out, breaks, SEAM_FAILURES.get(name), FAILING_EXIT.get(leg),
                     SEAM_COLLATERAL.get(name, ()))
    if answer == "caught":
        log.append(f"[PASS] mutant caught: {name} - breaks \"{breaks}\" "
                   f"({log_reports_failure(out)[0]})")
        return True, log
    if answer == "pass":
        log.append(f"[FAIL] mutant SURVIVED: {name}. The leg does not prove \"{breaks}\".")
    else:
        log.append(f"[FAIL] mutant {name!r} {answer}")
    return False, log


def _fake_log(names: tuple[str, ...], tally: int | None) -> str:
    """A leg's log that fails `names` under a tally of `tally` failures, or
    under no tally at all when `tally` is None."""
    lines = [f"  [FAIL] {name:<46} got=0x1 exp=0x0" for name in names]
    if tally is None:
        return "\n".join(lines + [""])
    return "\n".join(lines + [f"checks: 9   failures: {tally}", "RESULT: FAIL", ""])


def _rule_cases() -> tuple[tuple[str, int, str, tuple[str, ...] | None, tuple[str, ...], bool], ...]:
    """Made-up runs of a dynmap row: what each is, its exit status, its log,
    the row's failure list (None for a row with none), its collateral seam
    failures, and whether the verdict must be a catch."""
    listed = ("[MAPREC] reset inside the restore, a: one", "[MAPREC] edit at write completion: two",
              "[MAPREC] edit at write completion: two")
    other = "[MAPREC] saved: three"
    seam = listed[:2]
    return (("the listed failures", 1, _fake_log(listed, 3), listed, (), True),
            ("an unrelated failure added", 1, _fake_log(listed + (other,), 4), listed, (), False),
            ("a listed failure missing", 1, _fake_log(listed[:2], 2), listed, (), False),
            ("one failure seen in place of another", 1, _fake_log(listed[:2] + listed[:1], 3), listed, (),
             False),
            ("a tally that disagrees", 1, _fake_log(listed, 4), listed, (), False),
            ("the listed failures under no tally", 1, _fake_log(listed, None), listed, (), False),
            ("the listed failures, then a signal", -11, _fake_log(listed, 3), listed, (), False),
            ("the listed failures, then exit 2", 2, _fake_log(listed, 3), listed, (), False),
            ("the listed failures, then exit 0", 0, _fake_log(listed, 3), listed, (), False),
            ("a row with no list failing its check alone", 1, _fake_log((other,), 1), None, (), True),
            ("a row with no list failing a seam check too", 1, _fake_log((other, seam[1]), 2), None, (), False),
            ("a row failing its check and its collateral", 1, _fake_log((other,) + seam, 3), None, seam, True),
            ("a collateral seam failure missing", 1, _fake_log((other, seam[0]), 2), None, seam, False),
            ("a seam failure beyond the collateral", 1, _fake_log((other,) + listed, 4), None, seam, False))


def exact_rule_problems() -> list[str]:
    """What the seam rows' exact rule fails to refuse, on made-up logs, and
    every seam row with no failure list or a list that misses its named
    checks; empty when the rule is sound."""
    problems = []
    for what, rc, out, listed, collateral, catch in _rule_cases():
        named = listed[0] if listed else "[MAPREC] saved: three"
        answer = verdict(rc, out, named, listed, FAILING_EXIT["dynmap"], collateral)
        if (answer == "caught") != catch:
            problems.append(f"{what}: {answer}")
    names = {m[1] for m in MUTATIONS}
    problems += [f"{name!r} has a failure list but no row" for name in (*SEAM_FAILURES, *SEAM_COLLATERAL)
                 if name not in names]
    problems += [f"{name!r} has both a failure list and a collateral list" for name in SEAM_FAILURES
                 if name in SEAM_COLLATERAL]
    problems += [f"the collateral list of {name!r} holds a check under no seam tag" for name, checks
                 in SEAM_COLLATERAL.items() if not all(any(t in c for t in SEAM_TAGS) for c in checks)]
    for m in MUTATIONS:
        named = (m[3],) if isinstance(m[3], str) else m[3]
        listed_m = SEAM_FAILURES.get(m[1])
        if listed_m is None and any(tag in check for check in named for tag in SEAM_TAGS):
            problems.append(f"the seam row {m[1]!r} has no failure list")
        elif listed_m is not None and not all(any(c in f for f in listed_m) for c in named):
            problems.append(f"the failure list of {m[1]!r} misses a check the row names")
    return problems


def selected(argv: list[str]) -> tuple[list[tuple], int] | None:
    """The mutants `argv` names by 1-based place, every one when it names
    none, and the --jobs it asks for (1 when it names none); None when an
    argument names no mutant or no job count."""
    jobs = 1
    if argv[:1] == ["--jobs"]:
        if len(argv) < 2 or not argv[1].isdigit() or int(argv[1]) < 1:
            print("[FAIL] --jobs needs a count of at least 1")
            return None
        jobs = int(argv[1])
        argv = argv[2:]
    if not argv:
        return MUTATIONS, jobs
    picks = []
    for arg in argv:
        if not arg.isdigit() or not 1 <= int(arg) <= len(MUTATIONS):
            print(f"[FAIL] {arg!r} names no mutant: use 1..{len(MUTATIONS)}")
            return None
        picks.append(MUTATIONS[int(arg) - 1])
    return picks, jobs


def main() -> int:
    """Run the positive control and the selected mutants; 1 if any survived."""
    picked = selected(sys.argv[1:])
    if picked is None:
        return 2
    mutations, jobs = picked

    def on_sigterm(*_: object) -> None:
        """Exit on a kill so the temporary directory is removed."""
        sys.exit(143)

    signal.signal(signal.SIGTERM, on_sigterm)
    passes = 0
    fails = 0
    problems = exact_rule_problems()
    for problem in problems:
        print(f"[FAIL] the seam rows' exact rule: {problem}")
    if problems:
        return 1
    print("[PASS] the seam rows' exact rule refuses an extra, a missing or a moved failure, an "
          "unlisted seam failure, a missing tally, and an exit other than the harness's")
    with mutant_stage.directory("dynmap-mutants-") as td:
        work = Path(td)
        for leg in dict.fromkeys(m[0] for m in mutations):
            suite, _t, _m, clean_mdir, exe_name, _a, _k = LEGS[leg]
            unmade = prepare(leg)
            if unmade is not None:
                fails += 1
                print(f"[FAIL] the {leg} leg's inputs are not made: {unmade} - its mutant results are "
                      f"meaningless")
                continue
            clean = suite / clean_mdir / exe_name
            exe = clean if clean.is_file() else build(leg, DP_RTL, work / f"obj_clean_{leg}",
                                                      None, None)
            answer = verdict(*run_leg(leg, exe), None) if exe else "did not compile"
            if answer == "pass":
                passes += 1
                print(f"[PASS] the unmutated gateware still passes the {leg} leg")
            else:
                fails += 1
                print(f"[FAIL] the unmutated gateware does NOT pass the {leg} leg "
                      f"({answer}) - its mutant results are meaningless")
        # the results print in MUTATIONS order, whatever order they end in
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
            for caught, log in pool.map(lambda m: run_mutant(m, work), mutations):
                for line in log:
                    print(line, flush=True)
                if caught:
                    passes += 1
                else:
                    fails += 1
    print(f"\n{passes + fails} checks: {passes} PASS, {fails} FAIL")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
