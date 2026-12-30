#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The dynmap campaign's [MAPREC] seam rows, and the RTL text they plant.

The forty-two rows guard the [MAPREC] seam checks, which put one stimulus
on one clock of the record engine, KL_map_records, and of its edges in
milan_datapath. Four delete a reset term that matters only when a reset
lands inside the map restore: the walk's edit and record requests, its hold
of the edit face and the edit server's open transaction. The last two show
only when the next boot runs no map restore to take the face again. A fifth
makes a completed restore mark the output record dirty, so that it is
rewritten with the same bytes. Two let the done of the input record's write
drop a change on its clock: one that names the input record, and one that
names the output record. Three move the restore's per-wait deadline: a byte
taken on its clock no longer holds it off, or it fires a millisecond early
or late. Eight change what the reboot controller and the backend read of the
engine during the three failing writes: the tick, the alarm or the pend one
clock late, the alarm and the pend one clock late together, the alarm
dropped on every tick, the ticks stopped by the alarm, a millisecond
restarted by a write error, and a failure that rolls the maps back. The last
drops an output change on the clock the third failure gives the input record
up.

Five more test the state an aimed edge leaves: the done and the give-up
keep their record dirty on another record's change, a boot with nothing to
restore or a reset's first clock gives the walk the edit face, and the
give-up drops a change that names its own record. Two test a change
against the input record's bit instead of the record in hand, at the done
and at the give-up, which only an aim at the output record shows. Three
move the writer's own bound: its expiry wins over a done on the deadline
clock, it fires a millisecond early, or it no longer abandons the write.

Six more answer the second review of the writer's expiry cases, each a
defect the earlier cases let through: the wait counts from one after a
byte, so it expires a millisecond early only after a byte; a done on the
deadline clock still raises the abort; the second expiry raises the alarm;
the bound grows by 300 ms after a failure; a nonterminal failure rotates the
dirty bits onto another record; and a write byte's accept is no longer
progress, so the wait runs from the grant across the record's bytes.

Seven more answer the review after that, on the attempts after a failure: an
expiry before the last byte gives the record up at once, or raises the
alarm at once; the first expiry of a wait for a grant gives the record up;
the wait for a grant expires after 100 ms, or takes the restore's bound;
the back-off after a whole record relatches before its last millisecond;
and a byte accepted on the deadline clock is not progress.

dynmap_mutants.py appends SEAM_ROWS to its own rows, so the seam rows are
numbered from 67 on, and holds each to its list in dynmap_seam_failures.py
or dynmap_seam_writer_failures.py. This is data, not machinery.
"""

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
#: the datapath's millisecond counter, amr_ms_r, rebuilt inside the engine from the tick alone
SEAM_MS_HERE = (SEAM_FSM, "  logic [31:0] amr_ms_here_r;\n"
                          "  always_ff @(posedge axis_clk or negedge axis_resetn)\n"
                          "    if (!axis_resetn) amr_ms_here_r <= 32'd0;\n"
                          "    else              amr_ms_here_r <= amr_tick_r ? 32'd1 : amr_ms_here_r + 32'd1;\n"
                          + SEAM_FSM)
SEAM_RESTORED = ("              amr_own_r     <= 1'b0;\n"
                 "              amr_rs_hold_r <= 1'b0;\n"
                 "              amr_st_r      <= AS_SVC;\n")
#: the writer's wait for a record write's done, its expiry and the walk's
#: event that restarts the wait count
SEAM_PROGRESS = "  wire amr_prog_w = mrec_gnt_w || mrec_done_w || mrec_err_w\n"
SEAM_WWAIT = ("          if (mrec_done_w) begin\n"
              "            //! the backend holds the record from this done; an\n"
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
#: the writer's wait count's restart, its wait states' first lines, a
#: nonterminal failure's count and the byte accept among the progress terms
SEAM_WD_CLEAR = "      if (!amr_waiting_w || amr_prog_w) amr_wd_r <= '0;\n"
SEAM_WWAIT_OPEN = "        AS_WWAIT: begin\n"
SEAM_WBACK_OPEN = "        AS_WBACK: begin\n"
SEAM_FAIL_NEXT = "            amr_fails_r <= amr_fails_r + 2'd1;\n"
SEAM_PROG_ACCEPT = "                    || (amr_wvalid_w && mrec_wready_w);\n"
#: a failure before the last byte, the wait for a grant's expiry, the
#: back-off's first line and the abort a failure records
SEAM_WSTR_FAIL = ("          if (mrec_err_w || amr_expire_w) begin\n"
                  "            amr_abort_r <= amr_expire_w;\n"
                  "            amr_st_r    <= AS_WBACK;\n"
                  "          end\n"
                  "        end\n"
                  "        AS_WWAIT: begin\n")
SEAM_WREQ_FAIL = ("            amr_req_r   <= 1'b0;\n"
                  "            amr_abort_r <= 1'b1;\n"
                  "            amr_st_r    <= AS_WBACK;\n")
SEAM_WBWAIT_OPEN = "        AS_WBWAIT: begin\n"
SEAM_ABORT = "            amr_abort_r <= amr_expire_w;\n"
#: the bound the writer's wait takes: the restore's, else the port's
SEAM_BOUND = "(amr_rs_w ? AMR_RS_TMO_MS_P : AMR_MEM_TMO_MS_P)"

# (leg, name, [(the text it replaces, its replacement)], the check it must fail,
#  or a tuple of checks that must all fail[, "mapr" or "cmaps" for a plant
#  in KL_map_records or KL_chan_maps]), as dynmap_mutants.MUTATIONS
SEAM_ROWS = [
    # ---- the seam checks: one stimulus on one clock of the record engine
    ("dynmap", "the walk's edit request survives a reset",
     [("      amr_ed_req_r    <= 1'b0;\n", "")],
     ("[MAPREC] reset inside the restore, a reset set's take-down requested: PP_STAT fail 0",
      "[MAPREC] reset inside the restore, the input record's ADD requested: PP_STAT fail 0"), "mapr"),
    ("dynmap", "the walk's record request survives a reset",
     [("      amr_req_r       <= 1'b0;\n", "")],
     "[MAPREC] reset inside the restore, the output record's request, not yet granted: PP_STAT fail 0", "mapr"),
    ("dynmap", "the walk keeps the edit face across a reset",
     [("      amr_own_r       <= 1'b0;\n", "")],
     ("[MAPREC] reset inside the restore, then a boot with no map restore: the walk never took the edit face",
      "[MAPREC] reset inside the restore, then a boot with no map restore: a controller's REMOVE is SUCCESS"),
     "mapr"),
    ("dynmap", "the edit server's open transaction survives a reset",
     [("\n      amap_edit_txn_active_r <= 1'b0;\n", "\n")],
     "[MAPREC] reset inside the restore, then a boot with no map restore: the CSR writer reaches the input store",
     "cmaps"),
    ("dynmap", "the done clears a record that a change names on its clock",
     [("            if (!amr_taint_r && !amr_set_r_w)\n", "            if (!amr_taint_r)\n")],
     "[MAPREC] edit at write completion: the window ends on the saved list after every try", "mapr"),
    ("dynmap", "a byte on the deadline's clock does not hold the deadline off",
     [("  wire amr_expire_w = amr_waiting_w && !amr_prog_w\n", "  wire amr_expire_w = amr_waiting_w\n")],
     "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: number_of_mappings", "mapr"),
    ("dynmap", "the restore's wait expires a millisecond early",
     [(SEAM_WAIT, SEAM_WAIT.replace(") > (", ") >= ("))],
     "[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: number_of_mappings", "mapr"),
    ("dynmap", "the restore's wait expires a millisecond late",
     [(SEAM_WAIT, SEAM_WAIT.replace("AMR_RS_TMO_MS_P :", "AMR_RS_TMO_MS_P + 1 :"))],
     "[MAPREC] expiry at the last beat, one clock late: SPI 0: number_of_mappings", "mapr"),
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
     "[MAPREC] failing writes, clock by clock: the maps hold the REMOVE through the three failures", "mapr"),
    # ---- the seam checks, round 2: each caught by exactly its listed failures
    ("dynmap", "the done drops another record's change on its clock",
     [(SEAM_DONE, SEAM_DONE.replace(SEAM_KEEP, SEAM_DROP))],
     "[MAPREC] edit at write completion, an output change: the window ends on both new lists", "mapr"),
    ("dynmap", "the give-up drops another record's change on its clock",
     [(SEAM_GIVE_UP, SEAM_GIVE_UP.replace(SEAM_KEEP, SEAM_DROP))],
     "[MAPREC] a change on the give-up clock: the changed record holds its new list", "mapr"),
    ("dynmap", "a completed restore marks the output record dirty",
     [(SEAM_RESTORED, SEAM_RESTORED + "              amr_dirty_r   <= amr_dirty_r | (AMR_NR_C'(1) << AMR_NI_C);\n")],
     "[MAPREC] reset inside the restore, the input record's read, a burst in flight: no record is dirty", "mapr"),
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
     "[MAPREC] edit at write completion, an output change: every try writes the input record once", "mapr"),
    ("dynmap", "the give-up keeps its record dirty on another record's change",
     [(SEAM_GIVE_UP, SEAM_GIVE_UP.replace("!amr_set_r_w", "!(|amr_set_w)"))],
     "[MAPREC] a change on the give-up clock: the aimed try writes the input record three times", "mapr"),
    ("dynmap", "a boot with nothing to restore takes the edit face for a clock",
     [(SEAM_NO_RESTORE, SEAM_NO_RESTORE.replace("            amr_st_r ",
                                                "            amr_own_r     <= pp_restore_done_w;\n"
                                                "            amr_st_r ")),
      ("        AS_SVC: begin\n", "        AS_SVC: begin\n          amr_own_r <= 1'b0;\n")],
     "[MAPREC] reset inside the restore, then a boot with no map restore: the walk never took the edit face",
     "mapr"),
    ("dynmap", "the give-up drops a change that names its own record",
     [(SEAM_GIVE_UP, SEAM_GIVE_UP.replace("if (!amr_set_r_w)", "if (1'b1)"))],
     "[MAPREC] a change on the give-up clock, an input change: the aimed try writes the input record four times",
     "mapr"),
    ("dynmap", "a reset gives the walk the edit face for its first clock",
     [(SEAM_FSM, "  logic amr_first_r;   //! high from the reset to the first clock after it\n"
                 "  always_ff @(posedge axis_clk or negedge axis_resetn)\n"
                 "    if (!axis_resetn) amr_first_r <= 1'b1;\n"
                 "    else              amr_first_r <= 1'b0;\n" + SEAM_FSM),
      ("        AS_BOOT: begin\n", "        AS_BOOT: begin\n          amr_own_r <= amr_first_r;\n")],
     "[MAPREC] reset inside the restore, then a boot with no map restore: the walk never took the edit face",
     "mapr"),
    # ---- the seam checks, P0c gaps: the output record's own outcome, and the writer's expiry
    ("dynmap", "the done tests an input change, not the record in hand",
     [(SEAM_DONE, SEAM_DONE.replace("!amr_set_r_w", "!amr_set_w[0]"))],
     "[MAPREC] edit at the output record's write completion: that clock's edge leaves the output record dirty",
     "mapr"),
    ("dynmap", "the give-up tests an input change, not the record in hand",
     [(SEAM_GIVE_UP, SEAM_GIVE_UP.replace("!amr_set_r_w", "!amr_set_w[0]"))],
     "[MAPREC] a change on the output record's give-up clock: the aimed try writes the output record four times",
     "mapr"),
    ("dynmap", "the writer's expiry wins over a done on the deadline clock",
     [(SEAM_WWAIT, SEAM_WWAIT_EXPIRY_FIRST),
      (SEAM_PROGRESS, SEAM_PROGRESS.replace(" || mrec_done_w", ""))],
     "[MAPREC] expiry at the record's last byte, on the deadline clock: the done is progress", "mapr"),
    ("dynmap", "the writer's wait expires a millisecond early",
     [(SEAM_WAIT, "(amr_rs_w ? (32'(amr_wd_r) > AMR_RS_TMO_MS_P) : (32'(amr_wd_r) >= AMR_MEM_TMO_MS_P))")],
     "[MAPREC] expiry at the record's last byte, on the deadline clock: the done is progress", "mapr"),
    ("dynmap", "the writer's expiry does not abandon the write",
     [(SEAM_WWAIT, SEAM_WWAIT.replace("            amr_abort_r <= amr_expire_w;\n"
                                      "            amr_st_r    <= AS_WBACK;\n"
                                      "          end\n"
                                      "        end\n",
                                      "            amr_abort_r <= 1'b0;\n"
                                      "            amr_st_r    <= AS_WBACK;\n"
                                      "          end\n"
                                      "        end\n"))],
     "[MAPREC] three writes ended by expiry: three attempts, each ended by its expiry", "mapr"),
    # ---- the seam checks, the writer's expiry, review round 2
    ("dynmap", "the writer's wait counts from one after a byte",
     [(SEAM_WD_CLEAR, SEAM_WD_CLEAR.replace("<= '0;", "<= (amr_st_r == AS_WSTR) ? 11'd1 : 11'd0;"))],
     "[MAPREC] three writes ended by expiry: each expiry on the deadline clock of its own write's last byte",
     "mapr"),
    ("dynmap", "a done on the deadline clock still raises the abort",
     [(SEAM_WWAIT_OPEN, SEAM_WWAIT_OPEN + "          amr_abort_r <= (32'(amr_wd_r) > AMR_MEM_TMO_MS_P);\n")],
     "[MAPREC] expiry at the record's last byte, on the deadline clock: its edge took the done as "
     "progress, to service with no abort, the record clean and no alarm", "mapr"),
    ("dynmap", "the second expiry raises the alarm",
     [(SEAM_WBACK_OPEN, SEAM_WBACK_OPEN + "          if (amr_abort_r && amr_fails_r != 0) amr_alarm_r <= 1'b1;\n")],
     "[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, "
     "then the alarm with nothing dirty, on every clock", "mapr"),
    ("dynmap", "the writer's bound grows by 300 ms after a failure",
     [(SEAM_WAIT, SEAM_WAIT.replace(": AMR_MEM_TMO_MS_P)", ": (AMR_MEM_TMO_MS_P + ((amr_fails_r != 0) ? 300 : 0)))"))],
     "[MAPREC] three writes ended by expiry: each expiry on the deadline clock of its own write's last byte",
     "mapr"),
    ("dynmap", "a failure rotates the dirty bits onto another record",
     [(SEAM_FAIL_NEXT, SEAM_FAIL_NEXT + "            amr_dirty_r <= {amr_dirty_r[0], amr_dirty_r[AMR_NR_C-1:1]};\n")],
     "[MAPREC] failing writes, clock by clock: the input record alone is dirty to the second clock after "
     "the third error, then none, on every clock", "mapr"),
    ("dynmap", "a write byte's accept is not progress",
     [(SEAM_PROG_ACCEPT, "                    ;\n")],
     "[MAPREC] expiry at the last byte's accept, on the deadline clock: the last byte's accept is "
     "progress, so no abort, one write of the new list and no alarm", "mapr"),
    # ---- the seam checks, the writer's attempts after a failure, review round 3
    ("dynmap", "an expiry before the last byte gives the record up at once",
     [(SEAM_WSTR_FAIL, SEAM_WSTR_FAIL.replace(SEAM_ABORT, SEAM_ABORT
                                              + "            if (amr_expire_w) amr_fails_r <= 2'd2;\n"))],
     "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: two more "
     "attempts, each a request never granted and ended by its expiry on the deadline clock of its own "
     "request", "mapr"),
    ("dynmap", "the first expiry of a wait for a grant gives the record up",
     [(SEAM_WREQ_FAIL, SEAM_WREQ_FAIL + "            amr_fails_r <= 2'd2;\n")],
     "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: two more "
     "attempts, each a request never granted and ended by its expiry on the deadline clock of its own "
     "request", "mapr"),
    ("dynmap", "an expiry before the last byte raises the alarm at once",
     [(SEAM_WSTR_FAIL, SEAM_WSTR_FAIL.replace(SEAM_ABORT, SEAM_ABORT
                                              + "            if (amr_expire_w) amr_alarm_r <= 1'b1;\n"))],
     "[MAPREC] expiry at the last byte's accept, one clock late: the third failure gives the record up: the record "
     "dirty and no alarm to its edge, then the alarm, nothing dirty, no fourth attempt and one write in all",
     "mapr"),
    ("dynmap", "the wait for a grant expires after 100 ms",
     [(SEAM_BOUND, "(amr_rs_w ? AMR_RS_TMO_MS_P : ((amr_st_r == AS_WREQ) ? 100 : AMR_MEM_TMO_MS_P))")],
     "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: two more "
     "attempts, each a request never granted and ended by its expiry on the deadline clock of its own "
     "request", "mapr"),
    ("dynmap", "the wait for a grant takes the restore's bound",
     [(SEAM_BOUND, "(amr_rs_w || (amr_st_r == AS_WREQ) ? AMR_RS_TMO_MS_P : AMR_MEM_TMO_MS_P)")],
     "[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: two more "
     "attempts, each a request never granted and ended by its expiry on the deadline clock of its own "
     "request", "mapr"),
    ("dynmap", "the back-off after a whole record relatches before its last millisecond",
     [SEAM_MS_HERE,
      (SEAM_WBWAIT_OPEN, SEAM_WBWAIT_OPEN + "          if (amr_bi_r == amr_plen_b_w + 11'd8 && "
                                            "amr_mscnt_r == 10'd499 && amr_ms_here_r == 27) "
                                            "amr_st_r <= AS_WLAT;\n")],
     "[MAPREC] three writes ended by expiry: each next attempt relatched 500 ms or more after the last "
     "expiry, with no request or grant before it", "mapr"),
    ("dynmap", "a byte accepted on the deadline clock is not progress",
     [(SEAM_PROG_ACCEPT, "                    || (amr_wvalid_w && mrec_wready_w && "
                         "(32'(amr_wd_r) <= AMR_MEM_TMO_MS_P));\n")],
     "[MAPREC] expiry at the last byte's accept, on the deadline clock: the wait never expired", "mapr"),
]
