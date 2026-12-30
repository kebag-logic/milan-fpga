#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Run the real-counter step regression and its isolated microcode defects."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ENGINE = ROOT / "gptp-processor/hdl/top/KL_gptp_engine.sv"
GENERATOR = ROOT / "gptp-processor/hdl/ucode/gen_gptp_ucode.py"


#: The seconds one arm may run. The longest takes about 170 s of processor time.
ARM_LIMIT_S = 900


def invoke(argv: list[str], cwd: Path, log: Path, limit: float | None = None) -> int:
    """Keep the complete command output and return its actual exit status."""
    with log.open("w") as stream:
        result = subprocess.run(argv, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT, check=False, timeout=limit)
    return result.returncode


def plant(source: str, name: str, scope: str | None, old: str, new: str) -> str:
    """Replace one anchor that is unique within the named function, or the file."""
    start, end = 0, len(source)
    if scope:
        start = source.index(f"\ndef {scope}(")
        end = source.find("\ndef ", start + 1)
        end = len(source) if end < 0 else end
    region = source[start:end]
    if region.count(old) != 1:
        raise RuntimeError(f"{name}: mutation anchor is not unique")
    return source[:start] + region.replace(old, new) + source[end:]


def build(work: Path, engine: Path) -> Path:
    """Compile the counter with this engine source; its ROM is read at the start of a run."""
    work.mkdir(parents=True, exist_ok=True)
    donor = ROOT / "gptp-processor/hdl"
    sources = [HERE / "gptp_plane_wrap.sv", ROOT / "hdl/ieee8021as/ptp_timestamp/timestamp_counter.sv"]
    sources.extend(donor / path for path in (
        "ucpu/gptp_ucpu_pkg.sv", "ucpu/KL_gptp_ucpu.sv",
        "wire/KL_gptp_rx_parser.sv", "wire/KL_gptp_tx_slot.sv",
        "common/KL_gptp_timer.sv"))
    sources.append(engine)
    binary = work / "obj/phc_step"
    command = [os.environ.get("VERILATOR", "verilator"), "--cc", "--exe", "--build", "-j",
               os.environ.get("VERILATOR_JOBS", "2"), "--top-module", "gptp_plane_wrap",
               "--Mdir", str(binary.parent), "-Wall", "-Wno-fatal", "-Wno-DECLFILENAME",
               "-Wno-UNUSEDSIGNAL", "-Wno-WIDTHEXPAND", "-Wno-WIDTHTRUNC", "-Wno-UNUSEDPARAM",
               "-GCLK_HZ_P=8000000", "-GPHC_INCR_P=2097152000",
               "-CFLAGS", "-std=c++17 -O2 -Wall -Wextra",
               *map(str, sources), str(HERE / "sim_phc_step.cpp"), "-o", binary.name]
    if invoke(command, ROOT, work / "build.log"):
        raise RuntimeError("step regression compilation failed; see build.log")
    return binary


def judge(work: Path, name: str, program: str, assertion: str | None, binary: Path) -> str:
    """Run one arm in a directory of its own: the lines it prints, or an error when it does not end as it must."""
    directory = work / name
    directory.mkdir(exist_ok=True)
    script = directory / "generate.py"
    script.write_text(program)
    if invoke(["python3", str(script), "--clk-hz", "8000000", "-o", "gptp_ucode.hex"],
              directory, directory / "generate.log"):
        raise RuntimeError(f"{name}: generation failed")
    try:
        rc = invoke([str(binary)], directory, directory / "run.log", ARM_LIMIT_S)
    except subprocess.TimeoutExpired as late:
        raise RuntimeError(f"{name}: the arm did not end within {ARM_LIMIT_S} s") from late
    log = (directory / "run.log").read_text()
    if assertion is None:
        if rc != 0 or "RESULT: PASS" not in log:
            raise RuntimeError(f"{name} step regression failed\n{log}")
        return log if name == "clean" else f"PASS control {name}: every check passes\n"
    if rc != 1 or f"[FAIL] {assertion}" not in log:
        raise RuntimeError(f"{name}: required runtime assertion did not reject the defect")
    return f"PASS planted defect {name}: {assertion}\n"


def run(work: Path, generator: Path, mutants: bool) -> None:
    """One compiled counter/engine model, independently generated ROM per arm. The arms run side by side, as many as
    VERILATOR_JOBS allows; their lines come in the arms' order."""
    binary = build(work, ENGINE)
    source = generator.read_text()
    unmarked = set()                     # arms that run on an engine without its own mark for the rate window
    arms = [("clean", source, None)]
    if mutants:
        credit = '    p.emit("WRST", ra=RT, imm=RG_SCR | S_PDGOT, fmt=FMT_Q)\n'
        liveness = "asCapable falls at the fifth unanswered request after a crossing exchange"
        behind = "asCapable falls at the fifth unanswered request after an answer behind the step"
        unanswered = "asCapable falls at the fourth unanswered request after an unanswered crossing request"
        # The timer program has no free ROM word, so the credit plant below
        # displaces the Milan cease rule. Removing only that rule must pass.
        cease = "    _tmr_cease_rule(p)\n"
        step_credit = ('    p.emit("RDST", rd=RT, imm=RG_SCR | S_PDSTEP, fmt=FMT_Q)\n'
                       '    p.emit("CMP", ra=RT, rb=0, fmt=FMT_D, imm=0)\n'
                       '    p.emit("BRS", cnd=BRS_Z, label="r571_skip")\n'
                       '    p.emit("WRST", ra=RT, imm=RG_SCR | S_PDGOT, fmt=FMT_Q)\n'
                       '    p.label("r571_skip")\n')
        arms.append(("nocease-control", plant(source, "nocease-control", "prog_tmr", cease, ""), None))
        window = '    p.emit("WRST", ra=0, imm=RG_SCR | S_NR3, fmt=FMT_Q)\n'
        defects = (
            # The engine itself also ends the rate window at every step (#1343),
            # so this defect takes both away. The engine then refuses the wrong
            # ratio (FPGA-gPTP #126), and what is left is one answer lost.
            ("stale-rate-window", None, window, "", behind),
            ("crossing-exchange", None, '    p.emit("RDST", rd=RT, imm=RG_SCR | S_PDSTEP, fmt=FMT_Q)\n',
             '    p.emit("MOVE", rd=RT, ra=0, imm=0)\n', "no invalid link-delay publication"),
            ("never-rearm-measurement", None, '    p.emit("WRST", ra=0, imm=RG_SCR | S_PDSTEP, fmt=FMT_Q)\n',
             "", "real excessive delay still clears asCapable"),
            # The two review rounds' plants delete the crossing exchange's
            # liveness credit through different anchors; both write the same
            # generator text, so five distinct defects run.
            ("liveness-not-marked", "prog_leg_pdepoch", credit, "", liveness),
            ("r571-no-liveness", None, credit + '    p.emit("END")\n    return p\n\n\ndef prog_leg_pdpair',
             '    p.emit("END")\n    return p\n\n\ndef prog_leg_pdpair', liveness),
            # Credit a request that a PHC step overlapped, whether or not its
            # exchange ever completed.
            ("credit-on-step", "prog_tmr", cease, step_credit, unanswered),
        )
        for name, scope, old, new, assertion in defects:
            arms.append((name, plant(source, name, scope, old, new), assertion))
        # The same window with the refusal off as well: its wrong ratio is used.
        used = "stale-rate-window-used"
        kept = plant(source, used, None, window, "")
        refusal = '    p.emit("END")                                    # a step: lost\n'
        arms.append((used, plant(kept, used, None, refusal, ""), "asCapable never falls after step"))
        # Two guards end the rate window at a servo step: the microcode's line and
        # the engine's mark. Each alone holds, so taking one away must pass. The
        # line is what holds in a parent that ties phc_step_eff_i to 0.
        arms.append(("mark-alone-control", kept, None))
        arms.append(("line-alone-control", source, None))
        unmarked = {"stale-rate-window", used, "line-alone-control"}
        altered = work / "unmarked/KL_gptp_engine.sv"
        altered.parent.mkdir(exist_ok=True)
        altered.write_text(plant(ENGINE.read_text(), "unmarked", None, "        nr3_void_r <= 1'b1;\n", ""))
        binary_unmarked = build(altered.parent, altered)
    with ThreadPoolExecutor(max_workers=max(1, int(os.environ.get("VERILATOR_JOBS", "2")))) as pool:
        verdicts = pool.map(lambda arm: judge(work, *arm, binary_unmarked if arm[0] in unmarked else binary), arms)
        for lines in verdicts:
            print(lines, end="", flush=True)
    print(f"phc_step campaign: {len(arms)} checks: {len(arms)} PASS, 0 FAIL", flush=True)


def main() -> None:
    """Use a retained external directory when requested, otherwise clean up."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--generator", type=Path, default=GENERATOR)
    parser.add_argument("--mutants", action="store_true")
    args = parser.parse_args()
    if args.work:
        run(args.work.resolve(), args.generator.resolve(), args.mutants)
    else:
        with tempfile.TemporaryDirectory(prefix="gptp-phc-step-") as directory:
            run(Path(directory), args.generator.resolve(), args.mutants)


if __name__ == "__main__":
    main()
