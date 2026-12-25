#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The planted defects the KL_ctr_change_arb harness must catch.

A harness that cannot go red proves nothing. Each control below plants one
defect in a private copy of hdl/milan/query/KL_ctr_change_arb.sv, builds the
harness against that copy through this directory's Makefile (ARB_SRC, MDIR),
at the default leg's shape unless the control names another, and requires the
run to fail on the control's OWN named check. The first two are the defects the arbiter's first review
planted: a pending bit that does not accumulate, and a clear that drops
every pending source of a kind at once.

The committed module is built first as the golden run and must pass. A
mutated copy that fails to build is not caught by a check, so it fails this
driver. Mutant logs stay in the private directory: their failing lines would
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
SOURCE = HERE.parents[2] / "hdl" / "milan" / "query" / "KL_ctr_change_arb.sv"

AT_ONCE = "A2 from pointer 0: every source pulsed on one clock is offered in the next N clocks"
ORDER = "A2 from pointer 0: in round-robin order from the pointer"
STARVE = "A3 the first two sources pulsing on every clock: each other source is offered within N clocks"
WRAP = "A6 with the pointer past the middle, a lone pulse below it is offered on the next clock"
QUIET = "A0 after a reset with no pulse, nothing is offered"
OUTPUT = "A1 a lone STREAM_OUTPUT pulse is offered once, on the next clock, as itself"
AVB = "A1 a lone AVB_INTERFACE pulse is offered once, on the next clock, as itself"
CKD = "A1 a lone CLOCK_DOMAIN pulse is offered once, on the next clock, as itself"
CLEARS = "A5 a reset clears every pending source: nothing is offered after it"
REFERENCE = "R0 on every clock of every case, the offer equals the reference's"
LATE = "R1 random pulses: every pulse is offered within N clocks of it"

#: the Arty shape, 2 STREAM_INPUT and 1 STREAM_OUTPUT rows: a defect that
#: swaps the two counts is invisible where they are equal
ARTY = {"SIN_N": "2", "SRC_N": "1"}

#: (name, old text, new text, the named check this must break, the leg's
#: Makefile variables; none is the default leg)
MUTATIONS = [
    ("no-accumulation",
     "pp_ctr_sin_pend_n  = pp_ctr_sin_pend_r  | pp_ctr_sin_dirty_w;",
     "pp_ctr_sin_pend_n  = pp_ctr_sin_dirty_w;", AT_ONCE, {}),
    ("clear-all-outputs",
     "&& (pp_ctr_evt_index_w == 16'(s))) pp_ctr_sout_pend_n[s] = 1'b0;",
     ") pp_ctr_sout_pend_n[s] = 1'b0;", AT_ONCE, {}),
    ("fixed-priority-pick",
     "pick = 32'(pp_ctr_rr_r) + off;",
     "pick = 32'(pp_ctr_rr_r & '0) + off;", STARVE, {}),
    ("pointer-stays",
     "pp_ctr_rr_r <= PP_CTR_RR_W_C'(32'(pp_ctr_evt_index_w) + 1);",
     "pp_ctr_rr_r <= PP_CTR_RR_W_C'(32'(pp_ctr_evt_index_w) + 0);", REFERENCE, {}),
    ("pointer-skips-one",
     "pp_ctr_rr_r <= PP_CTR_RR_W_C'(32'(pp_ctr_evt_index_w) + 1);",
     "pp_ctr_rr_r <= PP_CTR_RR_W_C'(32'(pp_ctr_evt_index_w) + 2);", ORDER, {}),
    ("pick-does-not-wrap",
     "if (pick >= PP_CTR_EVT_N_C) pick = pick - PP_CTR_EVT_N_C;",
     "if (1'b0) pick = pick - PP_CTR_EVT_N_C;", WRAP, {}),
    ("clock-domain-pointer-to-1",
     "          pp_ctr_rr_r <= '0;",
     "          pp_ctr_rr_r <= PP_CTR_RR_W_C'(1);", REFERENCE, {}),
    ("reset-sets-inputs-pending",
     "pp_ctr_sin_pend_r  <= '0;",
     "pp_ctr_sin_pend_r  <= '1;", QUIET, {}),
    ("reset-keeps-outputs-pending",
     "pp_ctr_sout_pend_r <= '0;",
     "pp_ctr_sout_pend_r <= pp_ctr_sout_pend_r;", CLEARS, {}),
    ("output-index-not-shifted",
     "pp_ctr_evt_index_w = 16'(pick - PP_CTR_SIN_N_C);",
     "pp_ctr_evt_index_w = 16'(pick);", OUTPUT, {}),
    ("talker-pulse-ignored",
     "pp_ctr_sout_pend_n = pp_ctr_sout_pend_r | tkd_dirty_p_w;",
     "pp_ctr_sout_pend_n = pp_ctr_sout_pend_r | (tkd_dirty_p_w & '0);", OUTPUT, {}),
    ("avb-offered-as-clock-domain",
     "          pp_ctr_evt_type_w  = DESC_AVB_INTERFACE_C;",
     "          pp_ctr_evt_type_w  = DESC_CLOCK_DOMAIN_C;", AVB, {}),
    ("clock-domain-pulse-ignored",
     "pp_ctr_ckd_pend_n  = pp_ctr_ckd_pend_r  | ctr_ckd_dirty_w;",
     "pp_ctr_ckd_pend_n  = pp_ctr_ckd_pend_r  | (ctr_ckd_dirty_w & 1'b0);", CKD, {}),
    ("output-index-from-the-output-count",
     "pp_ctr_evt_index_w = 16'(pick - PP_CTR_SIN_N_C);",
     "pp_ctr_evt_index_w = 16'(pick - ACMP_SRC_C);", OUTPUT, ARTY),
    ("output-pointer-from-the-output-count",
     "pp_ctr_rr_r <= PP_CTR_RR_W_C'(PP_CTR_SIN_N_C\n",
     "pp_ctr_rr_r <= PP_CTR_RR_W_C'(ACMP_SRC_C\n", REFERENCE, ARTY),
    ("reset-keeps-first-input-pending",
     "pp_ctr_sin_pend_r  <= '0;",
     "pp_ctr_sin_pend_r  <= pp_ctr_sin_pend_r & PP_CTR_SIN_N_C'(1);", CLEARS, {}),
    ("clock-domain-never-offered",
     "if (!pp_ctr_evt_valid_w && pp_ctr_all_pend_w[pick]) begin",
     "if (!pp_ctr_evt_valid_w && pp_ctr_all_pend_w[pick] && pick != PP_CTR_EVT_N_C - 1) begin",
     LATE, {}),
]


def run_harness(source: Path, work: Path, leg: dict[str, str]) -> tuple[int, str]:
    """Build and run the harness against `source` at the leg's shape; return
    (status, log)."""
    command = ["make", "--no-print-directory", "run",
               f"ARB_SRC={source}", f"MDIR={work / 'obj'}"]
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
    with mutant_stage.directory("ctr_change_arb_mut_") as scratch:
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
    print(f"== ctr_change_arb mutants: checks: {controls}   failures: {len(missed)} ==")
    if missed:
        print("RESULT: FAIL (" + ", ".join(missed) + ")")
        return 1
    print(f"RESULT: PASS (golden PASS, {len(MUTATIONS)} of {len(MUTATIONS)} controls killed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
