#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The planted defects the KL_stream_query harness must catch.

A harness that cannot go red proves nothing. Each control below plants one
defect in a private copy of hdl/milan/query/KL_stream_query.sv, builds the
harness against that copy through this directory's Makefile (STQ_SRC, MDIR),
at the default leg's shape unless the control names another, and requires the
run to fail on the control's OWN named check. The first four are the seam
bench's own stream-info arms (tb/verilator/milan_dp/query_seam_plants.py),
planted here at the module's ports.

The committed module is built first as the golden run and must pass. A
mutated copy that fails to build is not caught by a check, so it fails this
driver. Lint warnings do not stop a mutant's build (LINT_FLAGS): a planted
defect often leaves a signal unread. Mutant logs stay in the private
directory: their failing lines would otherwise read as failures of this suite.
The controls build and run --jobs at a time (4 by default), each in its own
directory; their lines print in the table's order, whatever order they end in.

Usage:
    python3 mutants.py              # the golden run, then every control
    python3 mutants.py --jobs 8     # eight controls at a time
    python3 mutants.py --list       # name the controls and build nothing

Exit 0 = the golden run passed and every control was caught by its check;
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
SOURCE = HERE.parents[2] / "hdl" / "milan" / "query" / "KL_stream_query.sv"

INPUTS = "A1 every AAF STREAM_INPUT row answers its flags and each field as stated"
OUTPUTS = "A1 every AAF STREAM_OUTPUT row answers its flags and each field as stated"
NO_ROW = "A2 an object with no row answers zero on every selector but the verdict"
AVB_SERVES = "A3 selectors 1 and 8 asked after it serve that snapshot, not the live values"
AVB_HELD = "A3 selector 0 reached with the request held captures nothing"
GATHER = "A4 a gather's entries come from that snapshot, past its count zero, not from a later publish"
LATENCY = "A5 a new request held with req is taken on the fourth clock"
RAISES = "A6 a request change on the accepting edge raises wait on the clock it appears"
FAMILY = "A7 an input supports its own base at 1, 2, 4, 6 or 8 channels with the ut bit clear, and no other"
OWN = "A7 an output supports exactly its declared format's channel count"
CRF_FORMAT = "A7 a CRF row supports exactly its own CRF format"
RESET_FORMAT = "A1 after a reset, each AAF row answers its own direction's declared format"
OWN_DIRECTION = "A7 each AAF row accepts its own direction's declared format and refuses the other's"
INPUT_NEED = "A7 an input's proposal survives only with the channels its render map uses"
OUTPUT_NEED = "A7 an output's proposal survives only with the channels its capture map uses"
NEXT_CLOCK = "A8 a capture map change reaches the verdict on the next clock"
HOLD = "A9 the verdict waits for the whole map restore"
OTHERS = "A9 every other selector, a GET_AVB_INFO selector 15 included, is served on its fourth clock"
CLEARS = "A10 a reset during a beat clears the answer"
REFERENCE = "R0 on every clock of every case, every output equals the reference's"

#: the Arty shape, 1 AAF input with the CRF input and 1 output: a defect that
#: takes one count for another is invisible where they are equal
ARTY = {"STREAMS_N": "1", "SINKS_N": "2", "CRF_N": "1", "SRC_N": "1", "KEYS_N": "8"}

#: the verdict's restore hold, as the module states it
HOLD_TERM = ("                             || (amr_rs_run_w && (pp_gsi_kind_w == 2'd0)\n"
             "                                 && (pp_gsi_sel_w == 4'd15)));")

#: (name, old text, new text, the named check this must break, the leg's
#: Makefile variables; none is the default leg)
MUTATIONS = [
    ("serves-one-stage-early",
     "      gsi_srv2_r   <= pp_gsi_req_w && gsi_sel_match_w && gsi_srv1_r;",
     "      gsi_srv2_r   <= pp_gsi_req_w && gsi_sel_match_w;", LATENCY, {}),
    ("takes-a-beat-without-the-live-match",
     "                         && (!(gsi_srv2_r && gsi_sel_match_w)",
     "                         && (!gsi_srv2_r", RAISES, {}),
    ("live-match-ignores-the-ordinal",
     "                      && (gsiq_sel_r   == pp_gsi_sel_w)\n"
     "                      && (gsiq_ord_r   == pp_gsi_ord_w);",
     "                      && (gsiq_sel_r   == pp_gsi_sel_w);", RAISES, {}),
    ("live-match-ignores-the-kind",
     "  wire gsi_sel_match_w = (gsiq_kind_r  == pp_gsi_kind_w)\n"
     "                      && (gsiq_type_r  == pp_gsi_desc_type_w)",
     "  wire gsi_sel_match_w = (gsiq_type_r  == pp_gsi_desc_type_w)", RAISES, {}),
    ("answer-not-registered",
     "  assign pp_gsi_data_w = gsi_data_r;",
     "  assign pp_gsi_data_w = gsi_ans_raw_w;", NEXT_CLOCK, {}),
    ("reset-leaves-an-answer",
     "gsi_srv2_r  <= 1'b0;  gsi_data_r <= 64'd0;",
     "gsi_srv2_r  <= 1'b0;  gsi_data_r <= '1;", CLEARS, {}),
    ("verdict-not-held-by-the-restore",
     HOLD_TERM,
     HOLD_TERM.replace("(amr_rs_run_w &&", "(1'b0 &&"), HOLD, {}),
    ("restore-holds-every-stream-info-selector",
     HOLD_TERM,
     "                             || (amr_rs_run_w && (pp_gsi_kind_w == 2'd0)));", OTHERS, {}),
    ("restore-holds-selector-15-of-any-kind",
     HOLD_TERM,
     "                             || (amr_rs_run_w && (pp_gsi_sel_w == 4'd15)));", OTHERS, {}),
    ("avb-snapshot-on-every-clock-of-selector-0",
     "  wire gsi_avb_capture_w = pp_gsi_req_w && !gsi_req_q_r\n",
     "  wire gsi_avb_capture_w = pp_gsi_req_w\n", AVB_HELD, {}),
    ("avb-snapshot-on-any-selector",
     "       && (pp_gsi_kind_w == 2'd1) && (pp_gsi_sel_w == 4'd0);",
     "       && (pp_gsi_kind_w == 2'd1);", AVB_SERVES, {}),
    ("avb-serves-the-live-link",
     "{3'd0, 1'b1, !gsi_link_snap_r, 1'b1, 1'b1,",
     "{3'd0, 1'b1, !eff_link_w, 1'b1, 1'b1,", AVB_SERVES, {}),
    ("path-snapshot-on-any-selector",
     "       pp_gsi_req_w && !gsi_req_q_r && (pp_gsi_kind_w == 2'd2)\n"
     "       && (pp_gsi_sel_w == 4'd0);",
     "       pp_gsi_req_w && !gsi_req_q_r && (pp_gsi_kind_w == 2'd2);", REFERENCE, {}),
    ("path-entry-one-slot-late",
     "            asp_served_entry_w = asp_resp_path_r[64*(k-1) +: 64];",
     "            asp_served_entry_w = asp_resp_path_r[64*k +: 64];", GATHER, {}),
    ("stream-id-valid-from-bound",
     "                     gsi_setl_w,              // STREAM_ID_VALID",
     "                     gsi_bnd_w,               // STREAM_ID_VALID", INPUTS, {}),
    ("stopped-read-as-started",
     "                     gsi_bnd_w && !pp_aecp_strm_started_w[gsi_six_w],",
     "                     gsi_bnd_w && pp_aecp_strm_started_w[gsi_six_w],", INPUTS, {}),
    ("accumulated-latency-ungated",
     "                              ? {32'd0, gsi_reging_w\n",
     "                              ? {32'd0, 1'b1\n", INPUTS, {}),
    ("output-registering-failed-on-a-failure",
     "                     gsi_decl_w && (gsi_lreg_w == 2'd1),  // REGISTERING_FAILED",
     "                     gsi_decl_w && (gsi_lreg_w == 2'd2),  // REGISTERING_FAILED", OUTPUTS, {}),
    ("output-address-without-its-claim",
     "{(maap_addr_valid ? gsi_odmac_w : 48'd0),",
     "{(gsi_odmac_w),", OUTPUTS, {}),
    ("family-takes-three-for-four",
     "                    || (sfv_ch_w == 10'd4) || (sfv_ch_w == 10'd6)",
     "                    || (sfv_ch_w == 10'd3) || (sfv_ch_w == 10'd6)", FAMILY, {}),
    ("output-admits-the-family",
     "                       && (sfv_ch_w == sfv_decl_w[31:22]))",
     "                       && sfv_fam_ch_w)", OWN, {}),
    ("crf-formats-swapped",
     "      sfv_crf_row_w ? (sfv_prop_w == (gsi_out_w ? ADP_CRF_OUT_FMT_C\n"
     "                                                : ADP_CRF_FMT_C))",
     "      sfv_crf_row_w ? (sfv_prop_w == (gsi_out_w ? ADP_CRF_FMT_C\n"
     "                                                : ADP_CRF_OUT_FMT_C))", CRF_FORMAT, {}),
    ("every-input-row-judged-by-row-0",
     "      if (gsiq_index_r == 16'(r)) sfv_decl_in_w = ADP_STRIN_FMT_C[r];",
     "      if (gsiq_index_r == 16'(r)) sfv_decl_in_w = ADP_STRIN_FMT_C[0];", FAMILY, {}),
    ("format-arrays-swapped",
     "sfv_decl_in_w = ADP_STRIN_FMT_C[r];\n"
     "    for (int r = 0; r < ADP_STROUT_NFMT_C; r++)\n"
     "      if (gsiq_index_r == 16'(r)) sfv_decl_out_w = ADP_STROUT_FMT_C[r];",
     "sfv_decl_in_w = ADP_STROUT_FMT_C[r];\n"
     "    for (int r = 0; r < ADP_STROUT_NFMT_C; r++)\n"
     "      if (gsiq_index_r == 16'(r)) sfv_decl_out_w = ADP_STRIN_FMT_C[r];", OWN_DIRECTION, {}),
    ("output-answers-the-input-declaration",
     "                           : sfv_decl_out_w)",
     "                           : sfv_decl_in_w)", RESET_FORMAT, {}),
    ("input-scan-never-publishes",
     "        sfv_need_in_r[s] <= sfv_nxt_w[s];",
     "        sfv_need_in_r[s] <= 4'd0;", INPUT_NEED, {}),
    ("capture-need-from-the-wrong-bit",
     "        if (cmap_flat_w[(s*8 + c)*13 + 12])",
     "        if (cmap_flat_w[(s*8 + c)*13 + 11])", OUTPUT_NEED, {}),
    ("crf-input-row-from-the-output-count",
     "                        && (ACMP_SINKS_C > N_STREAMS))",
     "                        && (ACMP_SRC_C > N_STREAMS))", CRF_FORMAT, ARTY),
    ("output-bound-from-the-input-rows",
     "                           && (32'(gsiq_index_r) < ACMP_SRC_C);",
     "                           && (32'(gsiq_index_r) < ACMP_SINKS_C);", NO_ROW, ARTY),
]


def run_harness(source: Path, work: Path, leg: dict[str, str]) -> tuple[int, str]:
    """Build and run the harness against `source` at the leg's shape; return
    (status, log)."""
    command = ["make", "--no-print-directory", "run",
               f"STQ_SRC={source}", f"MDIR={work / 'obj'}", "LINT_FLAGS=-Wno-fatal"]
    command += [f"{var}={value}" for var, value in leg.items()]
    log_path = work / "run.log"
    with log_path.open("w") as log:
        result = subprocess.run(command, cwd=HERE, stdout=log,
                                stderr=subprocess.STDOUT, check=False)
    return result.returncode, log_path.read_text()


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


def judge(root: Path, original: str, mutation: tuple) -> tuple[bool, list[str]]:
    """Plant one control in its own directory under root, build and run it;
    return (caught, the lines that report it)."""
    name, old, new, check, leg = mutation
    if original.count(old) != 1:
        return False, [f"{name}: REFUSED, its planted text occurs {original.count(old)} times"]
    work = root / name
    work.mkdir()
    mutant = work / SOURCE.name
    mutant.write_text(original.replace(old, new))
    status, text = run_harness(mutant, work, leg)
    labels = failed_checks(text)
    if status != 0 and caught_by(labels, check):
        return True, [f"{name}: KILLED by its named check, {len(labels)} failing checks",
                      f"  named check: {check}"]
    reason = "it built nothing to grade" if status != 0 and not labels else "its named check passed"
    return False, [f"{name}: SURVIVED, {reason} (exit {status})", *(f"  failing: {label}" for label in labels[:5])]


def main() -> int:
    """Run the golden build, then every control; 0 when all were caught."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="name the controls and stop")
    parser.add_argument("--jobs", type=int, default=4, help="controls built and run at once")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs needs a count of at least 1")
    if args.list:
        for name, _old, _new, check, leg in MUTATIONS:
            shape = " ".join(f"{var}={value}" for var, value in leg.items())
            print(f"{name}: {check}" + (f" ({shape})" if shape else ""))
        return 0

    original = SOURCE.read_text()
    missed = []
    with mutant_stage.directory("stream_query_mut_") as scratch:
        root = Path(scratch)
        golden = root / "golden"
        golden.mkdir()
        status, text = run_harness(SOURCE, golden, {})
        golden_ok = status == 0 and "RESULT: PASS" in text
        print(f"golden: {'PASS' if golden_ok else 'NOT PASS'} (exit {status})")
        if not golden_ok:
            print("\n".join(text.splitlines()[-20:]))
            missed.append("golden")
        with cf.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            verdicts = pool.map(lambda mutation: judge(root, original, mutation), MUTATIONS)
            for mutation, (caught, lines) in zip(MUTATIONS, verdicts):
                print("\n".join(lines), flush=True)
                if not caught:
                    missed.append(mutation[0])
    controls = len(MUTATIONS) + 1
    print(f"== stream_query mutants: checks: {controls}   failures: {len(missed)} ==")
    if missed:
        print("RESULT: FAIL (" + ", ".join(missed) + ")")
        return 1
    print(f"RESULT: PASS (golden PASS, {len(MUTATIONS)} of {len(MUTATIONS)} controls killed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
