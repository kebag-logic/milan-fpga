#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The planted defects the KL_gptp_tsu harness must catch.

Each control plants one defect in a private copy of hdl/ieee8021as/gptp_tsu/KL_gptp_tsu.sv, builds it, runs the
harness on it, and requires the run to fail on the control's OWN named check. The committed module is built first as
the golden run and must pass. The controls link its harness, since only the module differs (the Makefile's
run-planted). A copy that fails to build is not caught by a check, so it fails this driver.

Usage:
    python3 mutants.py              # the golden run, then every control
    python3 mutants.py --jobs 8     # eight controls at a time
    python3 mutants.py --list       # name the controls and build nothing

Exit 0 = the golden run passed and every control was caught by its check; 1 = otherwise.
"""

import argparse
import concurrent.futures as cf
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import mutant_stage  # noqa: E402
SOURCE = HERE.parents[2] / "hdl" / "ieee8021as" / "gptp_tsu" / "KL_gptp_tsu.sv"

RX_GMII = "R1 GMII: the PHC at the first beat less the receive latency"
RX_MII = "R1 MII: the latency of MII"
GENERAL = "R3 messageType 4 to 15 is not timed"
ADDRESS = "R4 another destination is not timed"
ETHERTYPE = "R4 another EtherType is not timed"
SDO = "R4 majorSdoId 0 (IEEE 1588) is not timed"
TWO_BEATS = "R5 a frame of two beats is not timed"
ONE_BEAT = "R5 a frame of one beat is not timed"
BAD = "R6 a frame marked bad at its last beat is not timed"
OFFERED = "R7 a beat counts when it is taken, so the MAC's stream must not be stopped"
ONE_CLOCK = "R7 the event is high in one clock, that of the last beat's taking"
UNKNOWN = "R0 just after the reset the PHC's history is not known: no time"
RX_STEP = "R10 a step in the receive latency: an event message without a time, at every clock"
RX_BEFORE = "R10 a step before it leaves the time good"
UNSETTLED = "T0 no record before the first request for the seal"
REPEATED = "T0 the request is repeated, every 514 clocks"
NO_ECHO = "T1 before the echo a frame gets a record without a time"
COUNTED = "T1 and it is counted"
OTHER_ECHO = "T1 an echo of another generation does not lift the seal"
RESTS = "T1 after the echo the request rests"
TX_GMII = "T2 GMII: less 426 ns, plus the transmit latency"
TX_FIXED = "T2 the fixed MII shape: less 3770 ns, plus a latency that is longer"
FIXED_SPEED = "T2 a fixed shape does not read mii_i"
TX_MII = "T2 MII: less 3770 ns, plus the latency of MII"
GMII_AT_MII = "T3 MII: the distance of GMII gives no time"
WRONG_DELTA = "T3 a wrong distance gives no time"
ABORTED = "T3 an aborted frame gets no time"
TX_GENERAL = "T4 a general message gives no record"
NO_PLACE = "T5 the 33rd record finds no place and is counted"
BOTH = "T5 a launch without a time and without a place counts in both"
MISSED = "T5 the next record says that records before it were lost"
MISSED_ONCE = "T5 and the one after it does not"
FREED = "T5 a place that is freed in the same clock is used"
FREED_ORDER = "T5 and the 33 come out in order"
GENERATION_0 = "T6 a frame of generation 0 gets no time"
SEAL_OPEN = "T6 the seal is open again: a report of generation 1 needs the echo first"
ZEROS = "T7 a report of zeros makes no record"
ZEROS_ASK = "T7 but the seal is asked for again"
MISSED_NO_TIME = "T5 a record without a time says it too"
QUIET_10 = "T8 with a clock of 10 ns it is 28 clocks"
RX_FIXED = "R10 the fixed shape without a latency: no time only in the clock after a step"
BEHIND_ECHO = "T8 a report within 16 clocks after an echo gets no time"
AFTER_ECHO = "T8 a later one does"
NEAR_ECHO = "O6 a frame that leaves near the echo gets the right time or none"
AS_PLANE = "C1 the switching shape: every answer is the plane's"
AS_PLANE_MII = "C1 the fixed MII shape: every answer is the plane's"
WAITED = "O3 reports that waited for the end of the reset make no record"
BLANK = "O4 a reset of the observer makes no record of its own"

#: lines that several defects start from, as the module states them
STAMP = "        rx_stamp_ns_o <= phc_ns_i - (mii_w ? 64'(INGRESS_LAT_MII_NS_P) : 64'(INGRESS_LAT_NS_P));\n"
EVENT_HDR = "(rx_tdata_i[55:52] == 4'h1) && (rx_tdata_i[51:50] == 2'b00);"
RX_EVENT = "rx_cand_r & ~rx_first_r & ~rx_second_r & beat_w & rx_tlast_i & ~rx_tuser_i;"
OK = "  assign tx_ok_w    = echo_ok_r && !(|quiet_r) && (cap_gen_r == GEN_C) && !cap_abort_r && cap_elig_r &&\n"
LOST = "      if (tx_event_w & ~tx_ok_w) dbg_lost_o <= dbg_lost_o + 16'd1;\n"
MARK = "      if (tx_event_w)            missed_r   <= ~push_w;\n"
SEEN = "      if (frame_rec_w && (cap_gen_r != GEN_C)) echo_ok_r <= 1'b0;\n"
QUIET = "ECHO_QUIET_CYC_C = (6 * MAC_TICK_MAX_C + DP_DIV_C - 1) / DP_DIV_C + 4;"
ECHO = "      if (echo_rec_w && (cap_gen_r == GEN_C) && settled_r) echo_ok_r <= 1'b1;\n"
TX_EVENT = "frame_rec_w && settled_r && !blank_w && (cap_type_r[3:2] == 2'b00);"

#: (name, old text, new text, the named check this must break or a tuple of them)
MUTATIONS = [
    # receive
    ("stamp-at-the-second-beat", "      if (rx_first_r) begin\n" + STAMP,
     "      if (rx_second_r)\n" + STAMP + "      if (rx_first_r) begin\n", RX_GMII),
    ("receive-latency-added", STAMP, STAMP.replace("phc_ns_i - ", "phc_ns_i + "), (RX_GMII, RX_MII)),
    ("receive-latency-of-gmii-only", STAMP, STAMP.replace("mii_w ?", "1'b0 ?"), RX_MII),
    ("general-messages-timed", EVENT_HDR, "(rx_tdata_i[55:52] == 4'h1);", GENERAL),
    ("destination-not-read", "(da_w == DA_GPTP_C) & ~rx_tlast_i;", "~rx_tlast_i;", ADDRESS),
    ("ethertype-not-read", "({rx_tdata_i[39:32], rx_tdata_i[47:40]} == ET_GPTP_C) &&", "", ETHERTYPE),
    ("sdo-not-read", EVENT_HDR, "(rx_tdata_i[51:50] == 2'b00);", SDO),
    ("two-beats-timed", RX_EVENT, RX_EVENT.replace(" & ~rx_second_r", ""), TWO_BEATS),
    ("one-beat-timed", RX_EVENT, RX_EVENT.replace(" & ~rx_first_r", ""), ONE_BEAT),
    ("bad-frame-timed", RX_EVENT, RX_EVENT.replace(" & ~rx_tuser_i", ""), BAD),
    ("event-before-the-last-beat", RX_EVENT, RX_EVENT.replace(" & rx_tlast_i", ""), ONE_CLOCK),
    ("event-while-the-last-beat-is-offered", RX_EVENT, RX_EVENT.replace(" & beat_w", " & rx_tvalid_i"), ONE_CLOCK),
    ("receive-history-not-read", "        rx_ok_o       <= rx_elig_w;\n", "        rx_ok_o       <= 1'b1;\n",
     (UNKNOWN, RX_STEP)),
    ("receive-history-of-the-switching-shape-only", "        rx_ok_o       <= rx_elig_w;\n",
     "        rx_ok_o       <= rx_elig_w || !MII_SWITCH_P;\n", RX_FIXED),
    ("receive-history-too-short", "(RECON_GUARD_CYC_C - RX_NEED_CYC_C)",
     "(RECON_GUARD_CYC_C - RX_NEED_CYC_C + (RX_NEED_CYC_C > 2 ? 2 : 0))", RX_STEP),
    ("receive-history-of-gmii-only", "(MII_SWITCH_P && INGRESS_LAT_MII_NS_P > INGRESS_LAT_NS_P)", "(1'b0)", RX_STEP),
    ("receive-history-of-transmit", "GDW_C'(RECON_GUARD_CYC_C - RX_NEED_CYC_C);", "GDW_C'(0);", RX_BEFORE),
    ("beat-counts-when-offered", "assign beat_w = rx_tvalid_i & rx_tready_i;", "assign beat_w = rx_tvalid_i;", OFFERED),
    # the seal
    ("seal-asked-for-once", "        seal_req_o <= ~seal_req_o;\n", "        seal_req_o <= 1'b1;\n", REPEATED),
    ("time-before-the-echo", OK, OK.replace("echo_ok_r && ", ""), (NO_ECHO, SEAL_OPEN)),
    ("any-echo-lifts-the-seal", ECHO, ECHO.replace("(cap_gen_r == GEN_C) && ", ""), OTHER_ECHO),
    ("request-goes-on-after-the-echo", "      if (echo_ok_r) begin\n", "      if (1'b0) begin\n", RESTS),
    ("generation-not-read", OK, OK.replace("(cap_gen_r == GEN_C) && ", ""), GENERATION_0),
    ("observers-reset-not-seen", SEEN, "", SEAL_OPEN),
    ("zeros-do-not-ask-for-the-seal", SEEN,
     SEEN.replace("frame_rec_w &&", "frame_rec_w && cap_delta_r != 0 &&"), ZEROS_ASK),
    ("report-that-waited-behind-the-echo", OK, OK.replace("!(|quiet_r) && ", ""), (BEHIND_ECHO, NEAR_ECHO)),
    ("time-behind-the-echo-one-clock-early", QUIET, QUIET.replace("+ 4", "+ 3"), BEHIND_ECHO),
    ("time-behind-the-echo-one-clock-late", QUIET, QUIET.replace("+ 4", "+ 5"), AFTER_ECHO),
    ("time-behind-the-echo-for-20-ns-only", QUIET, "ECHO_QUIET_CYC_C = 16;", QUIET_10),
    ("time-behind-the-echo-not-for-pdelay", OK, OK.replace("!(|quiet_r)", "!((|quiet_r) && !cap_type_r[1])"),
     BEHIND_ECHO),
    # the resets
    ("record-before-the-first-request", TX_EVENT, TX_EVENT.replace("settled_r && ", ""),
     (UNSETTLED, WAITED)),
    ("old-echo-stops-the-first-request", ECHO, ECHO.replace(" && settled_r", ""), REPEATED),
    ("report-of-zeros-makes-a-record", TX_EVENT, TX_EVENT.replace("!blank_w && ", ""), (ZEROS, BLANK)),
    # the time
    ("half-a-clock-left-out", "    + DP_TICK_NS_P / 2;\n  //! the same with MII", "    + 0;\n  //! the same with MII",
     (TX_GMII, AS_PLANE)),
    ("half-a-clock-left-out-with-mii", "    + DP_TICK_NS_P / 2;\n  localparam int unsigned TXTS_CORR_MAX_NS_C",
     "    + 0;\n  localparam int unsigned TXTS_CORR_MAX_NS_C", (TX_MII, AS_PLANE)),
    ("second-clock-of-the-octet-left-out", "(TXTS_DELTA_EXP_P + OBS_LAT_E_CYC_P + ETH_CYC_PER_OCTET_P - 1)",
     "(TXTS_DELTA_EXP_P + OBS_LAT_E_CYC_P)", (TX_FIXED, AS_PLANE_MII)),
    ("transmit-latency-subtracted", "longint'(TXTS_CORR_NS_C) - longint'(EGRESS_LAT_NS_P);",
     "longint'(TXTS_CORR_NS_C) + longint'(EGRESS_LAT_NS_P);", (TX_GMII, AS_PLANE)),
    ("transmit-latency-of-gmii-with-mii", "longint'(TXTS_CORR_MII_NS_C) - longint'(EGRESS_LAT_MII_NS_P);",
     "longint'(TXTS_CORR_MII_NS_C) - longint'(EGRESS_LAT_NS_P);", (TX_MII, AS_PLANE)),
    ("correction-without-its-sign", ": 64'(TXTS_NET_NS_C);",
     ": 64'(unsigned'(32'(TXTS_NET_NS_C)));", (TX_FIXED, AS_PLANE_MII)),
    ("speed-read-by-a-fixed-shape", "assign mii_w       = MII_SWITCH_P && mii_i;", "assign mii_w       = mii_i;",
     (FIXED_SPEED, AS_PLANE_MII)),
    ("speed-not-read", "assign mii_w       = MII_SWITCH_P && mii_i;", "assign mii_w       = 1'b0;",
     (TX_MII, GMII_AT_MII, RX_MII, AS_PLANE)),
    # what refuses a time
    ("distance-not-read", OK + "                      (cap_delta_r == delta_exp_w);\n",
     OK.rstrip(" &\n") + ";\n", (WRONG_DELTA, GMII_AT_MII, AS_PLANE)),
    ("abort-not-read", OK, OK.replace("!cap_abort_r && ", ""), (ABORTED, AS_PLANE)),
    ("history-not-read", OK, OK.replace("cap_elig_r &&", "1'b1 &&"), (AS_PLANE, AS_PLANE_MII)),
    ("history-one-clock-short", "phc_dirty_r <= GDW_C'(RECON_GUARD_CYC_C);\n      else if",
     "phc_dirty_r <= GDW_C'(RECON_GUARD_CYC_C - 1);\n      else if", (AS_PLANE, AS_PLANE_MII)),
    ("history-of-gmii-only", "(MII_SWITCH_P && TXTS_CORR_MII_NS_C > TXTS_CORR_NS_C)", "(1'b0)", AS_PLANE),
    ("correction-limit-not-read", "                   && (longint'(adj_abs_w) <= PHC_ADJ_MAX_C);\n",
     "                   ;\n", (AS_PLANE, AS_PLANE_MII)),
    ("correction-limit-one-too-far", "(longint'(adj_abs_w) <= PHC_ADJ_MAX_C)",
     "(longint'(adj_abs_w) <= PHC_ADJ_MAX_C + 1)", (AS_PLANE, AS_PLANE_MII)),
    ("load-not-seen", "|| phc_load_eff_i || phc_adjust_eff_i;", "|| phc_adjust_eff_i;", (AS_PLANE, AS_PLANE_MII)),
    ("step-not-seen", "|| phc_load_eff_i || phc_adjust_eff_i;", "|| phc_load_eff_i;", (AS_PLANE, AS_PLANE_MII)),
    ("change-of-the-correction-not-seen", "                   || (phc_adj_eff_ns_i  != phc_adj_d_r)\n", "",
     (AS_PLANE, AS_PLANE_MII)),
    ("report-taken-a-clock-late", "        cap_phc_r   <= phc_ns_i;\n", "        cap_phc_r   <= phc_ns_i + 64'd20;\n",
     (TX_GMII, TX_FIXED, AS_PLANE)),
    # the record and the queue
    ("general-messages-recorded", TX_EVENT, "frame_rec_w && settled_r && !blank_w;", TX_GENERAL),
    ("loss-not-counted", LOST, "", COUNTED),
    ("loss-without-a-place-not-counted", LOST, LOST.replace("~tx_ok_w", "~tx_ok_w & push_w"), BOTH),
    ("lost-records-not-marked", MARK, "", MISSED),
    ("mark-only-on-a-time", "missed: missed_r,", "missed: missed_r && tx_ok_w,", MISSED_NO_TIME),
    ("mark-stays", MARK, MARK.replace("(tx_event_w)  ", "(tx_event_w & ~push_w)"), MISSED_ONCE),
    ("full-queue-overwritten", "assign push_w = tx_event_w & (~full_w | take_w);", "assign push_w = tx_event_w;",
     NO_PLACE),
    ("freed-place-not-used", "(~full_w | take_w)", "~full_w", FREED),
    ("newest-record-first-when-full", "  assign tx_stamp_o = queue_r[rd_r[PTR_W_C-1:0]];\n",
     "  assign tx_stamp_o = (full_w && push_w) ? tx_rec_w : queue_r[rd_r[PTR_W_C-1:0]];\n", FREED_ORDER),
]


#: the last two lines of a run that failed
TALLY = re.compile(r"^== .*checks: \d+   failures: (\d+) ==\nRESULT: FAIL$", re.M)


def run_harness(target: str, work: Path, variables: dict[str, Path]) -> tuple[int, str]:
    """Make `target` in `work`; return (status, log)."""
    command = ["make", "--no-print-directory", target, f"MDIR={work / 'obj'}"]
    command += [f"{var}={value}" for var, value in variables.items()]
    log_path = work / "run.log"
    with log_path.open("w") as log:
        result = subprocess.run(command, cwd=HERE, stdout=log, stderr=subprocess.STDOUT, check=False)
    return result.returncode, log_path.read_text()


def golden_run(work: Path) -> bool:
    """Build and run the committed module; True when it passes."""
    work.mkdir()
    status, text = run_harness("run", work, {})
    passed = status == 0 and "RESULT: PASS" in text
    print(f"golden: {'PASS' if passed else 'NOT PASS'} (exit {status})")
    if not passed:
        print("\n".join(text.splitlines()[-20:]))
    return passed


def failed_checks(text: str) -> list[str]:
    """The labels of the checks a run reports as failed."""
    lines = (line.strip() for line in text.splitlines())
    return [line[len("[FAIL] "):] for line in lines if line.startswith("[FAIL] ")]


def verdict(status: int, text: str, checks: tuple[str, ...]) -> tuple[bool, str]:
    """(caught, why) for one control's run: caught when it ran to its end, says so, and each named check failed."""
    labels = failed_checks(text)
    tally = TALLY.search(text)
    if status == 0 or not labels:
        return False, "SURVIVED: the run passed" if status == 0 else "NOT RUN TO ITS END: no check failed"
    if not tally or int(tally[1]) != len(labels):
        return False, "NOT RUN TO ITS END: no tally of its failing checks with RESULT: FAIL"
    open_checks = [check for check in checks if not any(label.startswith(check + " got=") for label in labels)]
    if open_checks:
        return False, "SURVIVED: " + "; ".join(open_checks)
    return True, f"KILLED by its named check, {len(labels)} failing checks"


#: What a run looks like, and whether its control is caught: the judge's own controls.
END = "== gPTP timestamp unit (KL_gptp_tsu): checks: 9   failures: 1 ==\nRESULT: FAIL\n"
VERDICTS = ((2, f"  [FAIL] {BAD} got=0 exp=0\n{END}", True), (2, f"  [FAIL] {SDO} got=0 exp=0\n{END}", False),
            (0, "", False), (2, "%Error: syntax\n", False), (2, f"  [FAIL] {BAD} got=0 exp=0\n", False),
            (2, f"  [FAIL] {BAD} got=0 exp=0\n{END.replace('failures: 1', 'failures: 2')}", False),
            (0, f"  [FAIL] {BAD} got=0 exp=0\n{END}", False))


def judge(root: Path, original: str, mutation: tuple) -> tuple[bool, list[str]]:
    """Plant one control in its own directory under root, build and run it; return (caught, its report)."""
    name, old, new, checks = mutation
    checks = checks if isinstance(checks, tuple) else (checks,)
    if original.count(old) != 1:
        return False, [f"{name}: REFUSED, its planted text occurs {original.count(old)} times"]
    work = root / name
    work.mkdir()
    mutant = work / SOURCE.name
    mutant.write_text(original.replace(old, new))
    status, text = run_harness("run-planted", work, {"TSU": mutant, "SHARED": root / "golden" / "obj"})
    caught, why = verdict(status, text, checks)
    if caught:
        return True, [f"{name}: {why}"]
    return False, [f"{name}: {why} (exit {status})", *(f"  {line}" for line in text.splitlines()[-6:])]


def main() -> int:
    """Run the golden build, then every control; 0 when all were caught."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="name the controls and stop")
    parser.add_argument("--jobs", type=int, default=4, help="controls built and run at once")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs needs a count of at least 1")
    if args.list:
        for name, _old, _new, checks in MUTATIONS:
            print(f"{name}: {checks if isinstance(checks, str) else ', and '.join(checks)}")
        return 0

    original = SOURCE.read_text()
    missed = [f"the judge on {text!r}" for status, text, caught in VERDICTS
              if verdict(status, text, (BAD,))[0] != caught]
    with mutant_stage.directory("gptp_tsu_mut_") as scratch:
        root = Path(scratch)
        if not golden_run(root / "golden"):
            print("RESULT: FAIL (the golden run)")
            return 1
        with cf.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            verdicts = pool.map(lambda mutation: judge(root, original, mutation), MUTATIONS)
            for mutation, (caught, lines) in zip(MUTATIONS, verdicts):
                print("\n".join(lines), flush=True)
                if not caught:
                    missed.append(mutation[0])
    print(f"== gptp_tsu mutants: checks: {len(MUTATIONS) + 1}   failures: {len(missed)} ==")
    if missed:
        print("RESULT: FAIL (" + ", ".join(missed) + ")")
        return 1
    print(f"RESULT: PASS (the golden run PASS, {len(MUTATIONS)} of {len(MUTATIONS)} controls killed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
