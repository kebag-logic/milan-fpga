#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Planted defects for the phase runner's seam bench (sim_ps_seam.cpp).

Each plant changes one place of a copy of KL_mmcm_drp_servo.sv: the phase
runner itself, or the two servo arms the runner meets (the repair's quiesce
and its relock wait). The bench is rebuilt against the copy and must fail,
with every check the plant names among its [FAIL] lines. The clean build
must pass first, and every check it runs must be named by some plant, but
for the premises, which say a stimulus landed where it was aimed. A plant
that does not compile, or whose anchor is not in the source exactly once,
is not caught.

Run with `make ps-seam-plants`, or `python3 ps_seam_plants.py --jobs N`.
"""

import argparse
import concurrent.futures
import os
import signal
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import mutant_stage  # noqa: E402

RTL = HERE / "../../../hdl/ieee1722/crf/KL_mmcm_drp_servo.sv"
BINARY = "Vps_seam"
CLEAN_TALLY = "checks, 0 failures"

#: (name, anchor, replacement, the checks it must fail)
PLANTS = (
    ("a batch sent while the runner is busy is dropped",
     "      if (ps_req_w) begin",
     "      if (ps_req_w && pstate_r == P_IDLE_S) begin",
     ("[PS1] every phase: five PSEN",)),
    ("busy falls with the batch's last PSEN",
     "          ps_busy_ps_r <= 1'b1;",
     "          ps_busy_ps_r <= (ps_cnt_r > 14'd1);",
     ("[PS1] every phase: MCSRV_STAT busy covers each batch",
      "[PS4] the MMCM reset rose only after the batch's last PSDONE")),
    ("one PSEN fewer per batch",
     "            if (ps_cnt_r <= 14'd1) pstate_r <= P_IDLE_S;",
     "            if (ps_cnt_r <= 14'd2) pstate_r <= P_IDLE_S;",
     ("[PS1] every phase: five PSEN", "[PS4] the batch ran whole",
      "[PS2] a batch in the handshake: a fresh batch after the reset runs whole",
      "[PS2] mid-batch: a fresh batch after the reset runs whole",
      "[PS2] a batch in the pending slot: a fresh batch after the reset runs whole")),
    ("PSEN held a second PSCLK",
     "      ps_en_o <= 1'b0;\n      if (ps_req_w) begin",
     "      ps_en_o <= ps_en_o && (pstate_r == P_WAIT_S)\n"
     "                 && (ps_wd_r == ($bits(ps_wd_r))'(PS_TOUT_CYC_P));\n"
     "      if (ps_req_w) begin",
     ("[PS1] every phase: five PSEN", "[PS1] every phase: no PSEN while a shift is in flight")),
    ("the step direction inverted",
     "          ps_incdec_o <= ps_dir_r;",
     "          ps_incdec_o <= ~ps_dir_r;",
     ("[PS1] every phase: five PSEN",)),
    ("a step passes through IDLE before the next PSEN",
     "              ps_cnt_r <= ps_cnt_r - 14'd1;\n              pstate_r <= P_EN_S;",
     "              pend_v_r <= 1'b1;\n"
     "              pend_r   <= {ps_dir_r, ps_cnt_r - 14'd1};\n"
     "              pstate_r <= P_IDLE_S;",
     ("[PS1] every phase: each next PSEN of a batch comes on the PSCLK after its PSDONE",)),
    ("the watchdog fires a PSCLK early",
     "          end else if (ps_wd_r == '0) begin",
     "          end else if (ps_wd_r == ($bits(ps_wd_r))'(1)) begin",
     ("[PS3] PSDONE on the watchdog's last PSCLK: all three steps",
      "[PS3] PSDONE on the watchdog's last PSCLK: no fault")),
    ("the watchdog fires a PSCLK late",
     "            ps_wd_r <= ps_wd_r - 1'b1;",
     "            ps_wd_r <= ps_wd_r - (ps_en_o ? 1'b0 : 1'b1);",
     ("[PS3] PSDONE one PSCLK later: the batch ends at its first step",
      "[PS3] PSDONE one PSCLK later: MCSRV_STAT[7] reads the fault")),
    ("the next batch clears the fault",
     "          ps_busy_ps_r <= 1'b1;",
     "          ps_busy_ps_r <= 1'b1;\n          ps_fault_ps_r <= 1'b0;",
     ("[PS3] after the fault the runner still runs a batch, and the fault holds",)),
    ("the batch goes on after a fault",
     "            ps_fault_ps_r <= 1'b1;       //! sticky: PSDONE never came\n"
     "            pstate_r      <= P_IDLE_S;",
     "            ps_fault_ps_r <= 1'b1;       //! sticky: PSDONE never came\n"
     "            pstate_r      <= P_EN_S;",
     ("[PS3] PSDONE one PSCLK later: the batch ends at its first step",
      "[PS3] PSDONE one PSCLK later: busy falls")),
    ("the runner ignores its reset",
     "    if (!psrst_n_w) begin\n      pstate_r <= P_IDLE_S;",
     "    if (1'b0) begin\n      pstate_r <= P_IDLE_S;",
     ("[PS2] mid-batch: no PSEN once the reset reached the runner",
      "[PS2] mid-batch: busy and fault read 0 after the reset", "[PS3] a reset clears the fault")),
    ("the pending slot survives a reset",
     "      pend_v_r <= 1'b0; pend_r <= '0;",
     "      pend_r <= '0;",
     ("[PS2] a batch in the pending slot: no PSEN once the reset reached the runner",
      "[PS2] a batch in the pending slot: busy and fault read 0 after the reset")),
    ("the PSCLK side never sees the reset",
     "  wire        psrst_n_w = psrst_sync_r[1];",
     "  wire        psrst_n_w = 1'b1;",
     ("[PS2] a batch in the handshake: no PSEN once the reset reached the runner",
      "[PS2] a batch in the handshake: busy and fault read 0 after the reset")),
    ("the repair's quiesce does not wait for the runner",
     "        D_QUIESCE_S: if (!ps_busy_s_w && !hs_send_r) begin",
     "        D_QUIESCE_S: if (!hs_send_r) begin",
     ("[PS4] the MMCM reset rose only after the batch's last PSDONE",
      "[PS4] no PSEN while the MMCM is held in reset")),
    ("the relock deadline a clock early",
     "          end else if (relock_r == '0) begin",
     "          end else if (relock_r == ($bits(relock_r))'(1)) begin",
     ("[PS4] lock on the deadline's clock: verified, no DRP fault, ACQUIRE",)),
    ("the relock wait takes the lock a flop early",
     "          if (mmcm_locked_s_w) begin\n            verified_r  <= 1'b1;\n            ps_hold_r   <= 1'b0;",
     "          if (mmcm_locked_s_w || locked_sync_r[0]) begin\n"
     "            verified_r  <= 1'b1;\n            ps_hold_r   <= 1'b0;",
     ("[PS4] lock one clock late: DRP fault, FAULT state",)),
    ("the relock wait never takes the lock",
     "          if (mmcm_locked_s_w) begin\n            verified_r  <= 1'b1;\n            ps_hold_r   <= 1'b0;",
     "          if (1'b0) begin\n            verified_r  <= 1'b1;\n            ps_hold_r   <= 1'b0;",
     ("[PS4] the repair then completes: verified, ACQUIRE",)),
)


def build_and_run(work: Path, tag: str, source: str) -> tuple[int, str] | None:
    """Build the bench against `source` and run it: its exit status and
    output, or None (the build's tail printed) when it did not compile."""
    rtl = work / f"{tag}.sv"
    rtl.write_text(source)
    mdir = work / f"obj_{tag}"
    build = ["make", "--no-print-directory", "-s", "-C", str(HERE), "ps-seam-build",
             f"SERVO_RTL={rtl}", f"PS_SEAM_MDIR={mdir}",
             f"VERILATOR={os.environ.get('VERILATOR', 'verilator')}"]
    made = subprocess.run(build, capture_output=True, text=True, check=False)
    if made.returncode or not (mdir / BINARY).is_file():
        print((made.stdout + made.stderr)[-1500:])
        return None
    ran = subprocess.run([str(mdir / BINARY)], capture_output=True, text=True, check=False)
    return ran.returncode, ran.stdout + ran.stderr


def unnamed_checks(output: str) -> list[str]:
    """The checks of a clean run that no plant names, premises aside."""
    named = [c for plant in PLANTS for c in plant[3]]
    ran = [line.split("[ ok ] ", 1)[1].rsplit(" = ", 1)[0] for line in output.splitlines()
           if line.lstrip().startswith("[ ok ]")]
    return [c for c in ran if "(premise)" not in c and not any(n in c for n in named)]


def missing_checks(output: str, checks: tuple[str, ...]) -> list[str]:
    """The named checks no [FAIL] line of `output` reports."""
    failed = [line for line in output.splitlines() if "[FAIL]" in line]
    return [c for c in checks if not any(c in line for line in failed)]


def try_plant(work: Path, index: int, plant: tuple, source: str) -> tuple[bool, str]:
    """Plant one defect and grade the bench: whether it was caught, and the
    line that says so."""
    name, anchor, replacement, checks = plant
    if source.count(anchor) != 1:
        return False, f"[FAIL] {name}: its anchor is in the source {source.count(anchor)} times"
    result = build_and_run(work, f"p{index}", source.replace(anchor, replacement))
    if result is None:
        return False, f"[FAIL] {name}: did not compile, which proves nothing"
    rc, output = result
    missing = missing_checks(output, checks)
    if rc != 1 or missing:
        return False, f"[FAIL] {name}: SURVIVED (exit {rc}; not failed: {missing or 'none'})"
    failures = sum("[FAIL]" in line for line in output.splitlines())
    return True, f"[PASS] {name}: caught, {failures} failure(s)"


def main() -> int:
    """The clean bench must pass; then every plant must fail its named checks."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--jobs", type=int, default=4, help="plants built and run at once")
    jobs = max(1, parser.parse_args().jobs)

    def interrupted(_signum: int, _frame: object) -> None:
        """Unwind the temporary directory when the campaign is killed."""
        raise SystemExit(143)

    signal.signal(signal.SIGTERM, interrupted)
    source = RTL.read_text()
    with mutant_stage.directory("ps-seam-plants-") as directory:
        work = Path(directory)
        clean = build_and_run(work, "clean", source)
        if clean is None or clean[0] != 0 or CLEAN_TALLY not in clean[1]:
            print("[FAIL] the unchanged servo does not pass the bench: the plants prove nothing")
            return 1
        print("[PASS] the unchanged servo passes the bench", flush=True)
        unnamed = unnamed_checks(clean[1])
        if unnamed:
            print("[FAIL] checks no plant names:\n  " + "\n  ".join(unnamed))
            return 1
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(lambda item: try_plant(work, item[0], item[1], source),
                                    enumerate(PLANTS)))
    for _caught, line in results:
        print(line)
    caught = sum(ok for ok, _line in results)
    print(f"== ps_seam plants: {caught} of {len(PLANTS)} caught ==")
    return 0 if caught == len(PLANTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
