#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The planted defects the KL_map_records harness must catch.

A harness that cannot go red proves nothing. Each control below plants one
defect in a private copy of hdl/milan/map/KL_map_records.sv, builds it at the
shape the control names, runs the harness on it, and requires the run to fail
on the control's OWN named check. A defect that makes the harness crash before
it can report is caught as well. The same defects of the restore and the
writer are planted in the datapath by tb/verilator/milan_dp/dynmap_mutants.py,
and caught there at the processor's and the memory's far ends.

The committed module is built first at each shape as its golden run, and must
pass. The controls link its harness, since only the module differs (the
Makefile's run-planted). A mutated copy that fails to build is not caught by a
check, so it fails this driver. Mutant logs stay in the private directory:
their failing lines would otherwise read as failures of this suite.
The controls build and run --jobs at a time (4 by default), each in its own
directory; their lines print in the table's order, whatever order they end in.

Usage:
    python3 mutants.py              # the golden runs, then every control
    python3 mutants.py --jobs 8     # eight controls at a time
    python3 mutants.py --list       # name the controls and build nothing

Exit 0 = both golden runs passed and every control was caught by its check;
1 = otherwise.
"""

import argparse
import concurrent.futures as cf
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import mutant_stage  # noqa: E402
SOURCE = HERE.parents[2] / "hdl" / "milan" / "map" / "KL_map_records.sv"

NO_WALK = "A1 the reset sets stand, released on the next clock, when the processor's restore did not complete"
RESTORED = "A2 each port's map is its saved set, the empty one included"
STEPS = "A3 every reset set is taken down first, then each record is read once and its set added"
ERASED = "A5 an erased memory leaves the reset sets, and no record counts as validated"
REFUSED_SET = "A6 a set the datapath refuses is aborted, and its port gets its reset set back"
NEXT_RECORDS = "B3 a record it must not apply leaves the good records of the other ports to be applied"
BROKEN = "C1 a device error or a short read rolls every map back to its reset set, once"
NOT_ABANDONED = "C1 a command the memory ended is not abandoned"
SILENT = "C2 a silent memory rolls every map back, and the command is abandoned once"
SILENT_WAIT = "C2 the walk waits 20 ms for the memory's next move"
WHOLE = "C3 the restore ends one second after the processor's began"
TAKE_DOWN = "C4 a refused take-down of a reset set rolls every map back"
PUT_BACK = "C4 a refused put-back of a reset set rolls every map back"
WRITTEN = "D1 a change is written once, as the record of the whole set"
EARLY = "D2 no write starts within 500 ms of the first change"
LATE = "D2 a write starts when the 500 ms have passed"
EDIT_OPEN = "D4 no write starts while an edit is open or asked for"
STARVED = "D5 a record that changes in each of its writes does not hold another one back"
OTHER_SOURCE = "D6 an input cluster fed from another source is not saved as a mapping"
DURING = "E1 a change during a write is written after it"
AT_DONE = "E2 a change on the clock of the write's done is written after it"
AT_LATCH = "E3 a change on any clock from before the map is read to the request is in the memory at the end"
RETRIED = "F1 a write that fails once or twice is tried again, with no alarm"
SPACED = "F1 two attempts are at least 500 ms apart"
GIVEN_UP = "F2 the third failure gives the record up and raises the alarm"
AT_GIVE_UP = "F4 a change on the clock a record is given up is written"
OTHER_CHANGE = "F7 a record given up leaves another port's change dirty, with three attempts of its own"
WRITE_WAIT = "F5 a write the memory leaves is abandoned once, and tried again"
LONG_WRITE = "F6 a write that moves within each second is not abandoned, however long it takes"
RESET = "R1 a reset clears every flag and request at once, and holds the maps"
OWNER = "R2 the walk owns the edit face from its first clock to its last, and only then uses it"
SWEEP = "R3 no edit beat while the boot writer sweeps"
TORN = "G3 a record torn by a power cut is refused, and its port gets its reset set"
WELL_FORMED = "R4 every edit is a well-formed transaction, one beat a step"
COMMAND = ("R5 every command names a dynamic port's record at its length, reads in the walk, writes after it, "
           "and stands until its grant")
RAISED = "R6 a dirty bit rises with each change of its port, and with nothing else"

#: the AX7101 8x8 shape, the Makefile's default: many ports of one geometry
SHIPPED = {}
#: the shape of unequal ports with a static one in the middle: a defect in a
#: port's own geometry, or in the static ports, is invisible where every port
#: is dynamic and alike. It is also the faster of the two.
UNEVEN = {"STREAMS_N": "2", "SOURCES_N": "2", "KEYS_N": "24", "IN_PORTS_N": "3", "IN_CL_N": "11", "IN_STEP_N": "3",
          "IN_MASK_N": "5", "OUT_PORTS_N": "3", "OUT_CL_N": "5", "OUT_STEP_N": "7", "OUT_MASK_N": "5"}

GOLDEN = (SHIPPED, UNEVEN)

#: lines several defects start from, as the module states them
NOT_COMPLETE = "(pp_restore_rb_w || (pp_rs_cause_w != 3'd0))"
VALIDATED = "          if (amr_hframe_r && amr_hid_r && (amr_hcrc_r == amr_crc_r))\n"
REFUSED_RECORD = "          if (!amr_hframe_r || !amr_hid_r || (amr_hcrc_r != amr_crc_r)\n"
EXPIRED = "      && ((32'(amr_wd_r) > (amr_rs_w ? AMR_RS_TMO_MS_P : AMR_MEM_TMO_MS_P))\n"
LATCHES = "          if (!amap_edit_txn_active_r && !pp_amap_edit_req_w) begin"
NEXT_RECORD = "            amr_r_r  <= (32'(amr_r_r) >= AMR_NR_C - 1) ? '0 : amr_r_r + AMR_RW_C'(1);\n"

#: (name, old text, new text, the named check this must break or a tuple of
#: them, the leg's Makefile variables)
MUTATIONS = [
    # the restore's start and its steps
    ("walks-over-the-processors-roll-back", NOT_COMPLETE, "(pp_rs_cause_w != 3'd0)", NO_WALK, UNEVEN),
    ("walks-over-the-processors-defaults", NOT_COMPLETE, "pp_restore_rb_w", NO_WALK, UNEVEN),
    ("closed-processor-never-releases-the-maps",
     "          if (pp_restore_closed_w\n              || (", "          if (1'b0\n              || (", NO_WALK,
     UNEVEN),
    ("reset-sets-are-not-taken-down",
     "            amr_stage_r <= 2'd0;\n            amr_pb_r    <= '0;",
     "            amr_stage_r <= 2'd1;\n            amr_pb_r    <= '0;", STEPS, UNEVEN),
    ("walk-ends-before-the-put-back",
     "            if (amr_stage_r == 2'd2) begin", "            if (amr_stage_r == 2'd1) begin", ERASED, UNEVEN),
    ("static-ports-are-walked", "          end else if (!amr_dyn_w\n", "          end else if (1'b0\n", COMMAND,
     UNEVEN),
    ("edits-during-the-sweep", "            if (!amap_sweep_busy_w) begin", "            if (1'b1) begin", SWEEP,
     UNEVEN),
    ("reset-set-read-from-port-0s-clusters",
     "                  ? amap_in_boot_w[(32'(ADP_DMAP_IN_PBASE_C[p]) + c)*8 +: 8]",
     "                  ? amap_in_boot_w[c*8 +: 8]", STEPS, UNEVEN),
    ("every-reset-stream-channel-is-the-ports",
     "            amr_sv_w   = amap_out_boot_w[k] && ((k / 8) == 32'(amr_port_w));",
     "            amr_sv_w   = amap_out_boot_w[k];", STEPS, SHIPPED),
    # what a record must be to be applied
    ("first-magic-byte-not-judged", "amr_hframe_r <= (mrec_rdata_w == 8'h17);", "amr_hframe_r <= 1'b1;",
     "B1 another first magic byte", UNEVEN),
    ("second-magic-byte-not-judged", "amr_hframe_r && (mrec_rdata_w == 8'h22);", "amr_hframe_r;",
     "B1 another second magic byte", UNEVEN),
    ("layout-not-judged", "amr_hid_r    <= (mrec_rdata_w == AMR_LAYOUT_C);", "amr_hid_r    <= 1'b1;",
     "B1 another layout version", UNEVEN),
    ("record-id-not-judged", "amr_hid_r && (mrec_rdata_w == amr_rid_w);", "amr_hid_r;", "B1 another record's id",
     UNEVEN),
    ("length-high-byte-not-judged", "amr_hframe_r && (mrec_rdata_w == amr_plen_w[15:8]);", "amr_hframe_r;",
     "B1 another length, high byte", UNEVEN),
    ("length-low-byte-not-judged", "amr_hframe_r && (mrec_rdata_w == amr_plen_w[7:0]);", "amr_hframe_r;",
     "B1 another length, low byte", UNEVEN),
    ("crc-not-judged", REFUSED_RECORD, "          if (!amr_hframe_r || !amr_hid_r\n",
     ("B1 a wrong crc, high byte", TORN), UNEVEN),
    ("crc-covers-its-own-bytes",
     "            if ((amr_bi_r < 11'd6) || (amr_bi_r >= 11'd8))\n              amr_crc_r <= amr_crc_nx_w;",
     "            amr_crc_r <= amr_crc_nx_w;", RESTORED, UNEVEN),
    ("validated-without-the-frame", VALIDATED, "          if (amr_hid_r && (amr_hcrc_r == amr_crc_r))\n",
     "B1 another first magic byte", UNEVEN),
    ("validated-without-the-name", VALIDATED, "          if (amr_hframe_r && (amr_hcrc_r == amr_crc_r))\n",
     "B1 another record's id", UNEVEN),
    ("validated-without-the-crc", VALIDATED, "          if (amr_hframe_r && amr_hid_r)\n", "B1 a wrong crc, low byte",
     UNEVEN),
    ("high-bytes-not-judged", "                  end else if (!amr_e_z_r || (mrec_rdata_w != 8'd0)\n",
     "                  end else if ((mrec_rdata_w != 8'd0)\n", "B2 a stream index above 255", UNEVEN),
    ("last-byte-not-judged", "                  end else if (!amr_e_z_r || (mrec_rdata_w != 8'd0)\n",
     "                  end else if (!amr_e_z_r\n", "B2 a cluster channel other than 0", UNEVEN),
    ("channel-not-judged", "                               || (amr_e_b3_r >= 8'd8)\n", "",
     "B2 a channel no stream has", UNEVEN),
    ("cluster-not-judged", "                               || (amr_e_b5_r >= amr_pcls_w)\n", "",
     "B2 a cluster the port does not have", UNEVEN),
    ("input-stream-not-judged", "                               || (!amr_out_w && (amr_e_b1_r >= 8'd8))\n", "",
     "B2 a stream the entity does not have", UNEVEN),
    ("output-stream-not-judged",
     "                               || (amr_out_w && (32'(amr_e_b1_r) >= N_STREAMS))) begin",
     "                               ) begin", "B2 a stream the entity does not have", UNEVEN),
    ("mapping-after-an-unused-entry-taken", "amr_malformed_r <= 1'b1;", "amr_malformed_r <= 1'b0;",
     "B2 a mapping after an unused entry", UNEVEN),
    ("unused-entry-by-seven-bytes", "                  if (amr_e_ff_r && (mrec_rdata_w == 8'hFF)) begin",
     "                  if (amr_e_ff_r) begin", "B2 an entry of seven 0xFF bytes", UNEVEN),
    ("second-mapping-of-a-cluster-wins", "amr_refuse_r <= 1'b1;   //! one cluster, two mappings",
     "amr_refuse_r <= 1'b0;   //! one cluster, two mappings", "B2 one place with two mappings", UNEVEN),
    ("second-mapping-of-a-stream-channel-wins", "amr_refuse_r <= 1'b1;   //! one stream channel, two clusters",
     "amr_refuse_r <= 1'b0;   //! one stream channel, two clusters", "B2 one place with two mappings", UNEVEN),
    ("malformed-mark-kept-for-the-next-record", "            amr_malformed_r <= 1'b0;\n            amr_refuse_r ",
     "            amr_refuse_r ", NEXT_RECORDS, UNEVEN),
    ("refused-mark-kept-for-the-next-record", "            amr_refuse_r    <= 1'b0;\n", "", NEXT_RECORDS, UNEVEN),
    # sets and steps the datapath refuses
    ("refused-record-is-not-put-back", "            amr_pb_r <= amr_pb_r | amr_rmask_w;\n", "", ERASED, UNEVEN),
    ("refused-set-is-not-put-back", "            if (!amr_ok_r) amr_pb_r <= amr_pb_r | amr_rmask_w;\n", "", REFUSED_SET,
     UNEVEN),
    ("refused-mapping-not-seen", "          if (!amr_ph5_r && !pp_amap_edit_data_w[0]) begin",
     "          if (1'b0) begin",
     REFUSED_SET, UNEVEN),
    ("refused-commit-not-seen",
     "          amr_ph5_r <= 1'b1;\n          amr_st_r  <= pp_amap_edit_data_w[0] ? AS_ESCAN : AS_EP3;",
     "          amr_ph5_r <= 1'b1;\n          amr_st_r  <= AS_ESCAN;", REFUSED_SET, UNEVEN),
    ("refused-take-down-goes-on",
     "          if (amr_ok_r || (amr_step_r == 2'd1)) begin", "          if (amr_ok_r || (amr_step_r != 2'd2)) begin",
     TAKE_DOWN, UNEVEN),
    ("refused-put-back-goes-on",
     "          if (amr_ok_r || (amr_step_r == 2'd1)) begin", "          if (amr_ok_r || (amr_step_r != 2'd0)) begin",
     PUT_BACK, UNEVEN),
    # edits the datapath would not take as they are meant
    ("edit-ends-in-a-phase-that-does-nothing", "          amr_ed_phase_r <= 3'd2;", "          amr_ed_phase_r <= 3'd6;",
     WELL_FORMED, UNEVEN),
    ("edit-names-another-descriptor-type", "amr_out_w ? DESC_STREAM_PORT_OUT_C : DESC_STREAM_PORT_IN_C;",
     "amr_out_w ? DESC_STREAM_PORT_OUT_C : 16'h0000;", WELL_FORMED, UNEVEN),
    ("written-mapping-is-not-the-judged-one", "            amr_ed_record_r <= amr_srec_w;",
     "            amr_ed_record_r <= amr_srec_w | {63'd0, amr_ph5_r};", WELL_FORMED, UNEVEN),
    # a walk that fails
    ("failed-walk-rolls-nothing-back", "          amr_rb_r      <= 1'b1;", "          amr_rb_r      <= 1'b0;", BROKEN,
     UNEVEN),
    ("failed-walk-not-reported", "          amr_rs_fail_r <= 1'b1;", "          amr_rs_fail_r <= 1'b0;", BROKEN,
     UNEVEN),
    ("roll-back-keeps-the-edit-face", "        AS_RB2: begin\n          amr_own_r     <= 1'b0;\n",
     "        AS_RB2: begin\n", OWNER, UNEVEN),
    ("read-error-not-seen", "          if (mrec_err_w || (mrec_done_w && (amr_bi_r",
     "          if ((mrec_done_w && (amr_bi_r",
     NOT_ABANDONED, UNEVEN),
    ("short-read-taken-for-whole", "(mrec_done_w && (amr_bi_r != amr_plen_b_w + 11'd8))", "1'b0", BROKEN, UNEVEN),
    ("ended-read-is-abandoned", "            amr_abort_r <= amr_expire_w;\n            amr_st_r    <= AS_RB;",
     "            amr_abort_r <= 1'b1;\n            amr_st_r    <= AS_RB;", NOT_ABANDONED, UNEVEN),
    ("silent-read-is-not-abandoned", "            amr_abort_r <= amr_expire_w;\n            amr_st_r    <= AS_RB;",
     "            amr_abort_r <= 1'b0;\n            amr_st_r    <= AS_RB;", SILENT, UNEVEN),
    ("read-without-a-deadline", EXPIRED, EXPIRED.replace("AMR_RS_TMO_MS_P", "32'h7FFF_FFFF"), SILENT_WAIT, UNEVEN),
    ("restore-without-a-whole-deadline", "          || (amr_rs_w && amr_agg_x_r));", "          );", WHOLE, UNEVEN),
    ("whole-deadline-from-the-processors-end", "      if (pp_restore_go_w) amr_go_r <= 1'b1;",
     "      if (pp_restore_done_w) amr_go_r <= 1'b1;", WHOLE, UNEVEN),
    # what is written, and when
    ("input-ports-share-a-record", "        amr_rid_w  = 8'h60 + 8'(p);", "        amr_rid_w  = 8'h60;", RESTORED,
     SHIPPED),
    ("output-ports-share-a-record", "        amr_rid_w  = 8'h70 + 8'(p);", "        amr_rid_w  = 8'h70;", RESTORED,
     SHIPPED),
    ("output-record-as-long-as-its-clusters", "                          : ADP_TALKER_SRC_C * 8) * 8);",
     "                          : 32'(ADP_DMAP_OUT_PCLS_C[p])) * 8);", COMMAND, SHIPPED),
    ("another-ports-stream-channel-is-saved",
     "               && amr_owned(amap_out_owner_r[k*16 +: 16], amr_port_w),", "               && 1'b1,", WRITTEN,
     UNEVEN),
    ("another-source-is-saved-as-a-mapping",
     "                   && !amap_in_store_r[(32'(ADP_DMAP_IN_PBASE_C[p]) + c)*8 + 6],", "                   && 1'b1,",
     OTHER_SOURCE, UNEVEN),
    ("written-crc-covers-its-own-bytes", "          if (amr_bi_r == 11'd5) begin\n            amr_bi_r <= 11'd8;",
     "          if (amr_bi_r == 11'd5) begin\n            amr_bi_r <= 11'd6;", WRITTEN, UNEVEN),
    ("list-starts-again-after-its-end",
     "              if (amr_nxt_v_w) amr_gk_r <= amr_nxt_k_w + 8'd1;\n"
     "              else             amr_gk_r <= amr_keys_w;",
     "              if (amr_nxt_v_w) amr_gk_r <= amr_nxt_k_w + 8'd1;\n              else             amr_gk_r <= 8'd0;",
     WRITTEN, UNEVEN),
    ("change-marks-no-record", "      amr_dirty_r <= amr_dirty_r | amr_set_w;", "      amr_dirty_r <= amr_dirty_r;",
     RAISED, UNEVEN),
    ("change-marks-both-directions", "      if (amap_edit_live_wr_p && (amap_edit_type_r == DESC_STREAM_PORT_IN_C)\n",
     "      if (amap_edit_live_wr_p\n", RAISED, UNEVEN),
    ("no-first-dirty-window", "            if (amr_mscnt_r == 10'd500) begin", "            if (1'b1) begin", EARLY,
     UNEVEN),
    ("window-too-long", "            if (amr_mscnt_r == 10'd500) begin",
     "            if (amr_mscnt_r == 10'd520) begin",
     LATE, UNEVEN),
    ("burst-never-ends", "            if (32'(amr_scan_r) >= AMR_NR_C) begin\n              amr_armed_r <= 1'b0;",
     "            if (32'(amr_scan_r) >= AMR_NR_C) begin\n              amr_armed_r <= 1'b1;", EARLY, UNEVEN),
    ("map-read-inside-an-edit", LATCHES, "          if (!pp_amap_edit_req_w) begin", EDIT_OPEN, UNEVEN),
    ("map-read-under-a-request", LATCHES, "          if (!amap_edit_txn_active_r) begin", EDIT_OPEN, UNEVEN),
    ("written-record-is-looked-at-first-again",
     NEXT_RECORD + "            amr_st_r <= AS_SVC;\n          end else if",
     "            amr_st_r <= AS_SVC;\n          end else if",
     STARVED, UNEVEN),
    # a change that meets a write
    ("change-during-a-write-is-forgotten", "      if (amr_set_r_w) amr_taint_r <= 1'b1;\n", "", DURING, UNEVEN),
    ("change-while-the-crc-is-made-is-forgotten", "      if (amr_set_r_w) amr_taint_r <= 1'b1;",
     "      if (amr_set_r_w && (amr_st_r != AS_WCRC)) amr_taint_r <= 1'b1;", AT_LATCH, UNEVEN),
    ("change-at-the-done-is-forgotten", "            if (!amr_taint_r && !amr_set_r_w)",
     "            if (!amr_taint_r)",
     AT_DONE, UNEVEN),
    # a request withdrawn before its grant
    ("read-request-lasts-one-clock", "        AS_RREQ: begin\n",
     "        AS_RREQ: begin\n          amr_req_r <= 1'b0;\n", COMMAND, UNEVEN),
    ("write-request-lasts-one-clock", "        AS_WREQ: begin\n",
     "        AS_WREQ: begin\n          amr_req_r <= 1'b0;\n", COMMAND, UNEVEN),
    ("write-request-withdrawn-after-20-ms", "        AS_WREQ: begin\n",
     "        AS_WREQ: begin\n          if (amr_wd_r == 11'd20) amr_req_r <= 1'b0;\n", COMMAND, UNEVEN),
    # a write that fails
    ("no-wait-between-attempts", "            amr_st_r    <= AS_WBWAIT;", "            amr_st_r    <= AS_WLAT;", SPACED,
     UNEVEN),
    ("fourth-attempt", "          if (amr_fails_r == 2'd2) begin", "          if (amr_fails_r == 2'd3) begin", GIVEN_UP,
     UNEVEN),
    ("failures-counted-on-for-the-next-record", "              amr_fails_r <= 2'd0;\n", "", OTHER_CHANGE, UNEVEN),
    ("give-up-forgets-every-change", "              amr_dirty_r <= (amr_dirty_r | amr_set_w) & ~amr_rmask_w;\n"
     "            amr_alarm_r <= 1'b1;", "              amr_dirty_r <= amr_set_w;\n            amr_alarm_r <= 1'b1;",
     OTHER_CHANGE, UNEVEN),
    ("no-alarm", "            amr_alarm_r <= 1'b1;", "            amr_alarm_r <= 1'b0;", GIVEN_UP, UNEVEN),
    ("change-at-the-give-up-is-forgotten",
     "            if (!amr_set_r_w)\n              amr_dirty_r <= (amr_dirty_r | amr_set_w) & ~amr_rmask_w;\n"
     "            amr_alarm_r",
     "            amr_dirty_r <= (amr_dirty_r | amr_set_w) & ~amr_rmask_w;\n            amr_alarm_r", AT_GIVE_UP,
     UNEVEN),
    ("error-after-the-last-byte-not-seen", "          end else if (mrec_err_w || amr_expire_w) begin",
     "          end else if (amr_expire_w) begin", RETRIED, UNEVEN),
    ("write-without-a-deadline", EXPIRED, EXPIRED.replace("AMR_MEM_TMO_MS_P", "32'h7FFF_FFFF"), WRITE_WAIT, UNEVEN),
    ("ungranted-write-is-not-abandoned", "            amr_abort_r <= 1'b1;\n            amr_st_r    <= AS_WBACK;",
     "            amr_st_r    <= AS_WBACK;", WRITE_WAIT, UNEVEN),
    ("deadline-on-the-whole-write", "      if (!amr_waiting_w || amr_prog_w) amr_wd_r <= '0;",
     "      if (!amr_waiting_w || (amr_prog_w && amr_rs_w)) amr_wd_r <= '0;", LONG_WRITE, UNEVEN),
    # the reset
    ("reset-releases-the-maps", "      amr_rs_hold_r   <= 1'b1;", "      amr_rs_hold_r   <= 1'b0;", RESET, UNEVEN),
    ("reset-keeps-the-dirty-bits", "      amr_dirty_r     <= '0;\n", "", RESET, UNEVEN),
    ("reset-keeps-the-alarm", "      amr_alarm_r     <= 1'b0;\n", "", RESET, UNEVEN),
]


def run_harness(target: str, work: Path, leg: dict[str, str], variables: dict[str, Path]) -> tuple[int, str]:
    """Make `target` at the leg's shape in `work`; return (status, log)."""
    command = ["make", "--no-print-directory", target, f"MDIR={work / 'obj'}"]
    command += [f"{var}={value}" for var, value in {**leg, **variables}.items()]
    log_path = work / "run.log"
    with log_path.open("w") as log:
        result = subprocess.run(command, cwd=HERE, stdout=log,
                                stderr=subprocess.STDOUT, check=False)
    return result.returncode, log_path.read_text()


def golden_of(root: Path, leg: dict[str, str]) -> Path:
    """The directory of a leg's golden run."""
    return root / ("golden_uneven" if leg else "golden_shipped")


def golden_run(root: Path, leg: dict[str, str]) -> bool:
    """Build and run the committed module at a leg's shape; True when it passes."""
    work = golden_of(root, leg)
    work.mkdir()
    status, text = run_harness("run", work, leg, {})
    passed = status == 0 and "RESULT: PASS" in text
    print(f"{work.name}: {'PASS' if passed else 'NOT PASS'} (exit {status})")
    if not passed:
        print("\n".join(text.splitlines()[-20:]))
    return passed


def failed_checks(text: str) -> list[str]:
    """The labels of the checks a run reports as failed."""
    labels = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[FAIL] "):
            labels.append(stripped[len("[FAIL] "):])
    return labels


def caught_by(labels: list[str], check: str) -> bool:
    """A failed check matches its label exactly or carries it before its values."""
    return any(label == check or label.startswith(check + " ") for label in labels)


def verdict(status: int, text: str, built: bool, checks: tuple[str, ...]) -> tuple[bool, str]:
    """(caught, why) for one control's run: its named checks failed, or the harness that was built never reached
    its tally. A copy that does not build has shown nothing."""
    labels = failed_checks(text)
    if status != 0 and all(caught_by(labels, check) for check in checks):
        return True, f"KILLED by its named check, {len(labels)} failing checks"
    if status != 0 and built and "== map_records: checks:" not in text:
        return True, "KILLED, the harness crashed on it"
    return False, "SURVIVED, " + ("its named check passed" if built else "it built nothing to grade")


#: What a run looks like, and whether its control is caught: the judge's own controls.
TALLY = "== map_records: checks: 68   failures: 1 ==\n"
VERDICTS = ((2, f"  [FAIL] {GIVEN_UP} got 1\n{TALLY}", True, True), (2, "make: Segmentation fault\n", True, True),
            (2, f"  [FAIL] {RETRIED}\n{TALLY}", True, False), (0, TALLY, True, False),
            (2, "%Error: syntax\n", False, False))


def judge(root: Path, original: str, mutation: tuple) -> tuple[bool, list[str]]:
    """Plant one control in its own directory under root, build and run it;
    return (caught, the lines that report it)."""
    name, old, new, checks, leg = mutation
    checks = checks if isinstance(checks, tuple) else (checks,)
    if original.count(old) != 1:
        return False, [f"{name}: REFUSED, its planted text occurs {original.count(old)} times"]
    work = root / name
    work.mkdir()
    mutant = work / SOURCE.name
    mutant.write_text(original.replace(old, new))
    status, text = run_harness("run-planted", work, leg,
                               {"MAPR_SRC": mutant, "SHARED": golden_of(root, leg) / "obj"})
    caught, why = verdict(status, text, (work / "obj" / "Vmap_records_sim").is_file(), checks)
    if caught:
        return True, [f"{name}: {why}", *(f"  named check: {check}" for check in checks)]
    return False, [f"{name}: {why} (exit {status})", *(f"  failing: {label}" for label in failed_checks(text)[:5])]


def main() -> int:
    """Run the golden builds, then every control; 0 when all were caught."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="name the controls and stop")
    parser.add_argument("--jobs", type=int, default=4, help="controls built and run at once")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs needs a count of at least 1")
    if args.list:
        for name, _old, _new, check, leg in MUTATIONS:
            shape = " ".join(f"{var}={value}" for var, value in leg.items())
            check = check if isinstance(check, str) else ", and ".join(check)
            print(f"{name}: {check}" + (f" ({shape})" if shape else ""))
        return 0

    original = SOURCE.read_text()
    missed = [f"the judge on {text!r}" for status, text, built, caught in VERDICTS
              if verdict(status, text, built, (GIVEN_UP,))[0] != caught]
    with mutant_stage.directory("map_records_mut_") as scratch:
        root = Path(scratch)
        missed += [golden_of(root, leg).name for leg in GOLDEN if not golden_run(root, leg)]
        with cf.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            verdicts = pool.map(lambda mutation: judge(root, original, mutation), MUTATIONS)
            for mutation, (caught, lines) in zip(MUTATIONS, verdicts):
                print("\n".join(lines), flush=True)
                if not caught:
                    missed.append(mutation[0])
    controls = len(MUTATIONS) + len(GOLDEN)
    print(f"== map_records mutants: checks: {controls}   failures: {len(missed)} ==")
    if missed:
        print("RESULT: FAIL (" + ", ".join(missed) + ")")
        return 1
    print(f"RESULT: PASS (both golden runs PASS, {len(MUTATIONS)} of {len(MUTATIONS)} controls killed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
