#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Plant strict-priority defects in copies of adp_tx_arbiter.sv; require named failures (#1106).

sim_main.cpp is built with the higher source s_data and sim_super.cpp with
s_adp. The clean control must pass both first; each mutant then runs the
harnesses its row names, and each of them must fail the named check. A compile
error or a crash never counts as a kill. No checkout file is edited.
"""

import os
import signal
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import mutant_stage  # noqa: E402
RTL = HERE / "../../../hdl/ieee17221/adp/adp_tx_arbiter.sv"
MUTANTS = (
    # Alternate the grant on a contested boundary instead of using priority.
    ("round_robin_restored",
     "      if (data_valid && adp_valid) gsel = HI_SRC_P;  // both -> the higher",
     "      if (data_valid && adp_valid) gsel = ~sel_r;   // both -> alternate",
     ("main", "super"), "P1 every contested boundary granted to the higher source"),
    # Invert which source wins a contested boundary.
    ("priority_inverted", "gsel = HI_SRC_P;", "gsel = !HI_SRC_P;",
     ("main", "super"), "P1 every contested boundary granted to the higher source"),
    # Force the contested grant to the datapath, ignoring HI_SRC_P.
    ("parameter_ignored", "gsel = HI_SRC_P;", "gsel = 1'b0;",
     ("super",), "P1 every contested boundary granted to the higher source"),
    # Re-arbitrate whenever both sources are valid, even while locked.
    ("frame_cut_for_higher",
     "    if (!locked_r) begin\n      active = data_valid | adp_valid;",
     "    if (!locked_r || (data_valid && adp_valid)) begin\n      active = data_valid | adp_valid;",
     ("main", "super"), "P2 frame in flight never cut"),
    # Gate fresh grants to the higher source only. Graded by sim_main alone: the
    # supervision cases of sim_super wait on s_data, which this defect never serves.
    ("lower_never_granted", "      active = data_valid | adp_valid;",
     "      active = HI_SRC_P ? adp_valid : data_valid;",
     ("main",), "P4 lower source progress under full admitted load"),
)


def run_case(work: Path, name: str, source: str, binaries: tuple[str, ...],
             check: str | None) -> bool:
    """Build both harnesses and check the required clean or failing outcomes."""
    rtl = work / f"{name}.sv"
    rtl.write_text(source)
    builds = (
        ("main", "main-build", work / ("obj_main_" + name), "MAIN_MDIR",
         "Vadp_tx_sim"),
        ("super", "super-build", work / ("obj_super_" + name), "SUPER_MDIR",
         "Vadp_tx_super"),
    )
    executables = {}
    for binary, target, mdir, option, executable in builds:
        if binary not in binaries:
            continue
        build = ["make", "-s", "-C", str(HERE), target, f"ARB_RTL={rtl}",
                 f"{option}={mdir}",
                 f"VERILATOR={os.environ.get('VERILATOR', 'verilator')}"]
        result = subprocess.run(build, capture_output=True, text=True, check=False)
        if result.returncode:
            print((result.stdout + result.stderr)[-2000:])
            print(f"FAIL {name}: compilation failed")
            return False
        executables[binary] = mdir / executable
    outcomes = {}
    for binary in binaries:
        result = subprocess.run([str(executables[binary])], capture_output=True,
                                text=True, check=False)
        outcomes[binary] = (result.returncode, result.stdout + result.stderr)
    if check is None:
        passed = all(rc == 0 and "RESULT: PASS" in output
                     for rc, output in outcomes.values())
    else:
        passed = all(outcomes[binary][0] == 1 and
                     f"[FAIL] {check}" in outcomes[binary][1]
                     for binary in binaries)
    print(f"[{'PASS' if passed else 'FAIL'}] {name}")
    if passed and check is not None:
        print(f"  named rejection: {check}")
    elif not passed:
        for _, output in outcomes.values():
            print(output)
    return passed


def main() -> int:
    """Run the clean control first, then require every named defect to fail."""
    def interrupted(_signum: int, _frame: object) -> None:
        """Unwind temporary storage when the caller stops the campaign."""
        raise SystemExit(143)

    signal.signal(signal.SIGTERM, interrupted)
    source = RTL.read_text()
    killed = 0
    with mutant_stage.directory("adp-tx-mutants-") as directory:
        work = Path(directory)
        if not run_case(work, "clean", source, ("main", "super"), None):
            return 1
        for name, anchor, replacement, binaries, check in MUTANTS:
            if source.count(anchor) != 1:
                print(f"FAIL {name}: expected exactly one mutation anchor")
                continue
            if run_case(work, name, source.replace(anchor, replacement),
                        binaries, check):
                killed += 1
    print(f"adp_tx mutants: {killed}/{len(MUTANTS)} killed")
    return 0 if killed == len(MUTANTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
