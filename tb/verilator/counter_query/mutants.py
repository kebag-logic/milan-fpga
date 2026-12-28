#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The planted defects the KL_counter_query harness must catch.

A harness that cannot go red proves nothing. Each control below plants one
defect in a private copy of hdl/milan/query/KL_counter_query.sv, builds the
harness against that copy through this directory's Makefile (CTRQ_SRC, MDIR),
at the default leg's shape unless the control names another, and requires the
run to fail on the control's OWN named check. The first three are the seam
bench's own counter arms (query_seam_plants.py), planted here at the module's
ports.

The committed module is built first as the golden run and must pass. A
mutated copy that fails to build is not caught by a check, so it fails this
driver. Lint warnings do not stop a mutant's build (LINT_FLAGS): a planted
defect often leaves a signal unread. Mutant logs stay in the private directory: their failing lines would
otherwise read as failures of this suite.

Usage:
    python3 mutants.py            # the golden run, then every control
    python3 mutants.py --list     # name the controls and build nothing

Exit 0 = the golden run passed and every control was caught by its check;
1 = otherwise.
"""

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import mutant_stage  # noqa: E402
SOURCE = HERE.parents[2] / "hdl" / "milan" / "query" / "KL_counter_query.sv"

INPUTS = "A1 every STREAM_INPUT row answers its monitor counters in the standard's order, under mask 0xFFF"
CRF = "A1 the CRF input, where the shape has one, answers its ten tallies under mask 0xF3F"
OUTPUTS = "A1 every STREAM_OUTPUT row answers its five Table 5.17 counters under mask 0x1F"
AVB = "A1 AVB_INTERFACE 0 answers LINK_UP, LINK_DOWN and GPTP_GM_CHANGED under mask 0x23"
CKD = "A1 CLOCK_DOMAIN 0 answers LOCKED and UNLOCKED under mask 0x3"
NO_OUTPUT = "A2 a STREAM_OUTPUT index with no row answers zero data under an empty mask"
NO_SINGLE = "A2 AVB_INTERFACE and CLOCK_DOMAIN above index 0 answer zero data under an empty mask"
SINK = "A3 the monitor's sink is the STREAM_INPUT index, and 0 for any other row"
LATENCY = "A4 a new selector held with the request is taken on the fourth clock"
RAISES = "A5 a selector change on the accepting edge raises wait on the clock it appears"
AGE = "A6 the answer is the counter's value on the clock before it is read"
CLEARS = "A7 a reset during a beat clears the answer"
REFERENCE = "R0 on every clock of every case, every output equals the reference's"

#: the Arty shape, 1 AAF input with the CRF input and 1 output: a defect that
#: takes one count for another is invisible where they are equal
ARTY = {"STREAMS_N": "1", "SINKS_N": "2", "CRF_N": "1", "SRC_N": "1"}

#: (name, old text, new text, the named check this must break, the leg's
#: Makefile variables; none is the default leg)
MUTATIONS = [
    ("serves-one-stage-early",
     "      ctr_srv2_r   <= pp_ctr_req_w && ctr_sel_match_w && ctr_srv1_r;",
     "      ctr_srv2_r   <= pp_ctr_req_w && ctr_sel_match_w;", LATENCY, {}),
    ("takes-a-beat-without-the-live-match",
     "  assign pp_ctr_wait_w = pp_ctr_req_w && !(ctr_srv2_r && ctr_sel_match_w);",
     "  assign pp_ctr_wait_w = pp_ctr_req_w && !ctr_srv2_r;", RAISES, {}),
    ("live-match-ignores-the-word",
     "                      && (ctrq_index_r == pp_ctr_desc_index_w)\n"
     "                      && (ctrq_word_r  == pp_ctr_word_w);",
     "                      && (ctrq_index_r == pp_ctr_desc_index_w);", RAISES, {}),
    ("answer-not-registered",
     "  assign pp_ctr_data_w = ctr_data_r;",
     "  assign pp_ctr_data_w = ctr_ans_raw_w;", AGE, {}),
    ("reset-leaves-an-answer",
     "ctr_srv2_r   <= 1'b0;  ctr_data_r  <= 32'd0;",
     "ctr_srv2_r   <= 1'b0;  ctr_data_r  <= 32'hFFFF_FFFF;", CLEARS, {}),
    ("input-bound-takes-the-crf-row",
     "                && (ctrq_index_r < 16'(N_STREAMS));",
     "                && (ctrq_index_r <= 16'(N_STREAMS));", CRF, {}),
    ("timestamp-valid-read-as-unsupported-format",
     "      6'd6    : mon_diag_col_w = 4'(MON_TV_C);",
     "      6'd6    : mon_diag_col_w = 4'(MON_UF_C);", INPUTS, {}),
    ("input-mask-claims-the-milan-ten",
     "CTR_VALID_SIN_C = 32'h0000_0FFF;",
     "CTR_VALID_SIN_C = 32'h0000_0F3F;", INPUTS, {}),
    ("crf-late-and-early-swapped",
     "      6'd9    : ctr_crf_blk_w = crf_latecnt_w;",
     "      6'd9    : ctr_crf_blk_w = crf_earlycnt_w;", CRF, {}),
    ("crf-mask-claims-the-timestamps",
     "CTR_VALID_CRF_C = 32'h0000_0F3F;",
     "CTR_VALID_CRF_C = 32'h0000_0FFF;", CRF, {}),
    ("crf-row-at-the-next-index",
     "                && (32'(ctrq_index_r) == CRF_SNK_IDX_C);",
     "                && (32'(ctrq_index_r) == CRF_SNK_IDX_C + 1);", CRF, {}),
    ("output-bound-from-the-input-count",
     "                 && (32'(ctrq_index_r) < ACMP_SRC_C);",
     "                 && (32'(ctrq_index_r) < N_STREAMS);", OUTPUTS, {}),
    ("frames-tx-read-as-uncertain",
     "      6'd4    : ctr_sout_blk_w = tkdiag_cnt_w[4*32 +: 32];",
     "      6'd4    : ctr_sout_blk_w = tkdiag_cnt_w[3*32 +: 32];", OUTPUTS, {}),
    ("avb-answers-every-index",
     "  wire ctr_avb_w = (ctrq_type_r == DESC_AVB_INTERFACE_C)\n"
     "                && (ctrq_index_r == 16'd0);",
     "  wire ctr_avb_w = (ctrq_type_r == DESC_AVB_INTERFACE_C);", NO_SINGLE, {}),
    ("avb-mask-drops-the-gm-change",
     "CTR_VALID_AVB_C  = 32'h0000_0023;",
     "CTR_VALID_AVB_C  = 32'h0000_0003;", AVB, {}),
    ("locked-read-as-unlocked",
     "      6'd0    : ctr_ckd_blk_w = ctr_mlock_r;",
     "      6'd0    : ctr_ckd_blk_w = ctr_munlock_r;", CKD, {}),
    ("monitor-index-unguarded",
     "  assign aecp_diag_idx_w = ctr_sin_w ? ctrq_index_r[3:0] : 4'd0;",
     "  assign aecp_diag_idx_w = ctrq_index_r[3:0];", SINK, {}),
    ("talker-index-from-the-live-selector",
     "  assign ctrq_index_o   = ctrq_index_r;",
     "  assign ctrq_index_o   = pp_ctr_desc_index_w;", REFERENCE, {}),
    ("crf-row-from-the-output-count",
     "  wire ctr_crf_w = (ACMP_SINKS_C > N_STREAMS)",
     "  wire ctr_crf_w = (ACMP_SRC_C > N_STREAMS)", CRF, ARTY),
    ("output-bound-from-the-input-rows",
     "                 && (32'(ctrq_index_r) < ACMP_SRC_C);",
     "                 && (32'(ctrq_index_r) < ACMP_SINKS_C);", NO_OUTPUT, ARTY),
]


def run_harness(source: Path, work: Path, leg: dict[str, str]) -> tuple[int, str]:
    """Build and run the harness against `source` at the leg's shape; return
    (status, log)."""
    command = ["make", "--no-print-directory", "run",
               f"CTRQ_SRC={source}", f"MDIR={work / 'obj'}", "LINT_FLAGS=-Wno-fatal"]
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


def main() -> int:
    """Run the golden build, then every control; 0 when all were caught."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="name the controls and stop")
    args = parser.parse_args()
    if args.list:
        for name, _old, _new, check, leg in MUTATIONS:
            shape = " ".join(f"{var}={value}" for var, value in leg.items())
            print(f"{name}: {check}" + (f" ({shape})" if shape else ""))
        return 0

    original = SOURCE.read_text()
    missed = []
    with mutant_stage.directory("counter_query_mut_") as scratch:
        root = Path(scratch)
        golden = root / "golden"
        golden.mkdir()
        status, text = run_harness(SOURCE, golden, {})
        golden_ok = status == 0 and "RESULT: PASS" in text
        print(f"golden: {'PASS' if golden_ok else 'NOT PASS'} (exit {status})")
        if not golden_ok:
            print("\n".join(text.splitlines()[-20:]))
            missed.append("golden")
        for name, old, new, check, leg in MUTATIONS:
            if original.count(old) != 1:
                print(f"{name}: REFUSED, its planted text occurs {original.count(old)} times")
                missed.append(name)
                continue
            work = root / name
            work.mkdir()
            mutant = work / SOURCE.name
            mutant.write_text(original.replace(old, new))
            status, text = run_harness(mutant, work, leg)
            labels = failed_checks(text)
            if status != 0 and caught_by(labels, check):
                print(f"{name}: KILLED by its named check, {len(labels)} failing checks")
                print(f"  named check: {check}")
            else:
                reason = ("it built nothing to grade" if status != 0 and not labels
                          else "its named check passed")
                print(f"{name}: SURVIVED, {reason} (exit {status})")
                for label in labels[:5]:
                    print(f"  failing: {label}")
                missed.append(name)
    controls = len(MUTATIONS) + 1
    print(f"== counter_query mutants: checks: {controls}   failures: {len(missed)} ==")
    if missed:
        print("RESULT: FAIL (" + ", ".join(missed) + ")")
        return 1
    print(f"RESULT: PASS (golden PASS, {len(MUTATIONS)} of {len(MUTATIONS)} controls killed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
