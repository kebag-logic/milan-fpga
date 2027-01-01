#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The instruction cache's own read port on the program memory (#1409), simulated from the product's own code.

Two designs (fetch_soc.py), each with its bench and its checks, which the bench's first lines name:

  memory   memory_bench.sv drives the program memory alone: M1 to M3
  cpu      cpu_bench.sv runs probe.S on the split CPU with that memory: C1 to C5

Without options both must pass every check. With --self-test each planted defect (DEFECTS) must fail exactly the
checks it names, the generator must refuse each setting that the port cannot serve (REFUSED), and no cut or doubled
record may be taken for a verdict.

Exit 0 = pass, 1 = a finding, 2 = nothing judged.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "sw/litex"))
sys.path.insert(0, str(ROOT / "sw/firmware/gtest"))
# pylint: disable=wrong-import-position
import ctrl_memory  # noqa: E402
import fw_rv32  # noqa: E402
from bench_verdicts import caught, replaced  # noqa: E402

CHECKS = {"memory": ("M1", "M2", "M3"), "cpu": ("C1", "C2", "C3", "C4", "C5", "C6")}
#: The CPUs one Verilator build takes, and the wall time one step may take in seconds. The first export may compile
#: the processor's generator.
BUILD_CPUS = 4
LIMIT_S = 1500

LINE_BYTES = 64
#: The probe's image: three banks, of 16, 8 and 4 KiB, every line from WALK_C on walked over.
IMAGE_BYTES = 0x4000 + 0x2000 + 0x1000
#: probe.S: the line that rom has at the offset of the function in sram, and the lines after it.
ALIAS_OFFSET = 0x400
SRAM_SOURCE = ALIAS_OFFSET + LINE_BYTES
#: The turns: the jumps from rom to sram, and as many back, each in a line of its own. The word that jumps is the one
#: at which the processor wants the other side's line while this one still comes, so that it asks as soon as it may.
TURNS = 4
TURN_IN_ROM, TURN_IN_SRAM = 5, 8
SRAM_CODE_BYTES = LINE_BYTES * (1 + TURNS)
TURNS_SRAM = ctrl_memory.RAM.origin + ALIAS_OFFSET + LINE_BYTES
TURNS_ROM = SRAM_SOURCE + SRAM_CODE_BYTES
TURNS_END = TURNS_ROM + TURNS * LINE_BYTES
WALK = TURNS_END + LINE_BYTES
SRAM_BYTES = 0x800
LINE_WORDS = LINE_BYTES // 4
WALK_LINES = (IMAGE_BYTES - WALK) // LINE_BYTES
LOAD_INDEX = 11
RET = 0x0000_8067
ENTRY_STEPS = 56
ROM_RESULT, SRAM_RESULT, DONE_WORD = 0x111, 0x222, 0x444F_4E45


class Defect(NamedTuple):
    """A planted defect: the design, the checks that must fail, and texts of one generated file with what replaces
    each."""

    design: str
    fails: frozenset[str]
    file: str
    edits: tuple[tuple[str, str], ...]


ROM_LINE = "FetchL1Plugin_logic_bus_split_ret_1_rom"
SPLIT = "FetchL1Plugin_logic_bus_split"


def late_split(kept_side: str) -> tuple[tuple[str, str], ...]:
    """The choice of the side that answers stays where it is for a line straight after one of `kept_side`."""
    return ((f"  reg                 {SPLIT}_selRsp;", f"""  reg                 {SPLIT}_selRsp;
  reg [1:0] since_word = 2'd3;
  always @(posedge litex_clk) since_word <= FetchL1Plugin_logic_bus_rsp_valid ? 2'd0 : since_word + (since_word != 3);
"""), (f"{SPLIT}_selRsp <= {SPLIT}_selCmd;",
       f"{SPLIT}_selRsp <= (since_word != 3 && {kept_side}) ? {SPLIT}_selRsp : {SPLIT}_selCmd;"))


#: In the processor bench a wrong word is also executed: what the program would have done after it may fail as well.
DEFECTS = {
    "bank-chosen-one-cycle-early": Defect("memory", frozenset({"M1"}), "dut.v", (
        ("case (read_bank)", "case (addressed_bank)"),)),
    "error-tied-to-0": Defect("memory", frozenset({"M2"}), "dut.v", (
        ("fetch_error <= (read_bank == 2'd3);", "fetch_error <= 1'd0;"),)),
    "fetch-port-at-the-bus-address": Defect("memory", frozenset({"M1"}), "dut.v", (
        ("<= rom_bank0[memory0_adr]", "<= rom_bank0[sram0_adr]"),)),
    "bus-at-the-fetch-port-address": Defect("memory", frozenset({"M3"}), "dut.v", (
        ("rom_bank0[sram0_adr]", "rom_bank0[memory0_adr]"),)),
    "error-tied-to-0-at-the-processor": Defect("cpu", frozenset({"C2"}), "dut.v", (
        ("fetch_error <= (ctrlmemory0_read_bank == 2'd3);", "fetch_error <= 1'd0;"),)),
    "count-not-reset": Defect("cpu", frozenset({"C3"}), "netlist.v", (
        (f"{ROM_LINE}_cycle <= 5'h0;", ""),)),
    "address-compare-one-bit-short": Defect("cpu", frozenset({"C4", "C6"}), "netlist.v", (
        ("(FetchL1Plugin_logic_bus_cmd_payload_address < 32'h00038000)",
         "(FetchL1Plugin_logic_bus_cmd_payload_address[27:0] < 28'h0038000)"),)),
    "rom-answers-the-sram-line-straight-after-it": Defect("cpu", frozenset({"C6"}), "netlist.v",
                                                          late_split(f"{SPLIT}_selRsp")),
    "the-bus-answers-the-rom-line-straight-after-it": Defect("cpu", frozenset({"C2", "C4", "C6"}), "netlist.v",
                                                             late_split(f"!{SPLIT}_selRsp")),
    "bank-chosen-one-cycle-early-at-the-processor": Defect("cpu", frozenset({"C1", "C5"}), "dut.v", (
        ("case (ctrlmemory0_read_bank)", "case (ctrlmemory0_addressed_bank)"),)),
    "bus-at-the-fetch-port-address-at-the-processor": Defect("cpu", frozenset({"C2", "C4", "C5", "C6"}), "dut.v", tuple(
        (f"rom_bank{n}[ctrlmemory0_sram{n}_adr]", f"rom_bank{n}[ctrlmemory0_memory{n}_adr]") for n in range(3))),
}
#: The settings that the generator must refuse beside the port: the arguments, and words of the refusal.
REFUSED = {
    "two refills at a time": (("--fetch-l1-refill-count=2",), "one refill at a time, not 2"),
    "a 64-bit memory word": (("--fetch-l1-mem-data-width-min=64",), "a memory word has 32 bits, not 64"),
    "a clock of its own": (("--with-cpu-clk",), "the processor must run on the memory's clock"),
}


def step(argv: list[str], log: Path, cwd: Path) -> str:
    """Run one step with its output in `log`; a step that fails has judged nothing."""
    with log.open("w", encoding="utf-8") as sink:
        done = subprocess.run(argv, cwd=cwd, stdout=sink, stderr=subprocess.STDOUT, timeout=LIMIT_S, check=False)
    text = log.read_text(encoding="utf-8", errors="replace")
    if done.returncode:
        raise RuntimeError(f"{Path(argv[0]).name} ended with {done.returncode}, see {log}:\n{text[-2000:]}")
    return text


# ---- the probe -----------------------------------------------------------------------------------------------

def entry_steps() -> tuple[list[str], int]:
    """The entry's instructions, which do not commute, and the value of a0 after them."""
    lines, value = [], 0
    for n in range(ENTRY_STEPS):
        operand = (n * 397 + 11) % 2048
        if n % 8 == 7:
            lines.append("slli a0, a0, 1")
            value = value << 1
        elif n % 2:
            lines.append(f"xori a0, a0, {operand}")
            value ^= operand
        else:
            lines.append(f"addi a0, a0, {operand}")
            value += operand
        value &= 0xFFFF_FFFF
    return lines, value


def filler(line: int, index: int) -> int:
    """The word at `index` of a line of the walk that is neither its sum, its load nor its return: a `lui t2` of a
    number of its own."""
    return ((line * LINE_WORDS + index) * 211 + 7) % (1 << 20) << 12 | 7 << 7 | 0x37


def last_word(line: int) -> int:
    """The word that the walk loads from a line: a filler, or the return at the end of the walk."""
    return RET if line == WALK_LINES - 1 else filler(line, LINE_WORDS - 1)


def walk_lines() -> list[str]:
    """Every line of the walk. Its load stands a few words before the next line, which the processor fetches ahead."""
    own = {0: "add s4, s4, t0", 1: "addi s3, s3, -64", LOAD_INDEX: "lw t0, 60(s3)"}
    out = []
    for line in range(WALK_LINES):
        out += [own.get(index, f".word 0x{filler(line, index):08x}") for index in range(LINE_WORDS - 1)]
        out.append(f".word 0x{last_word(line):08x}")
    return out


def turn_lines(side: int, jump_index: int, step: str, jump: str) -> list[str]:
    """One side's lines of the turns, side 0 or 1: fillers that no line of the walk has, a step and the jump."""
    first = WALK_LINES + side * TURNS
    own = {jump_index - 1: step, jump_index: jump}
    return [own.get(index, f".word 0x{filler(line, index):08x}")
            for line in range(first, first + TURNS) for index in range(LINE_WORDS)]


def turn_order() -> list[int]:
    """The address of each line that the processor asks for in the turns, in order."""
    return [side + turn * LINE_BYTES for turn in range(TURNS) for side in (TURNS_ROM, TURNS_SRAM)] + [TURNS_END]


def probe_tables() -> str:
    """probe_data.inc: what probe.S takes from here."""
    steps, result = entry_steps()
    names = {"ENTRY_RESULT": result, "REPORT_ADDRESS": ctrl_memory.RAM.origin, "ROM_BANKS_END": IMAGE_BYTES,
             "ROM_LAST_WORD": ctrl_memory.ROM.end - 4, "ALIAS_OFFSET": ALIAS_OFFSET,
             "SRAM_FUNCTION": ctrl_memory.RAM.origin + ALIAS_OFFSET, "SRAM_BYTES": SRAM_BYTES,
             "SRAM_CODE_WORDS": SRAM_CODE_BYTES // 4, "TURNS_SRAM": TURNS_SRAM,
             "ROM_RESULT": ROM_RESULT, "SRAM_RESULT": SRAM_RESULT, "DONE_WORD": DONE_WORD}
    lines = [f"#define {name} 0x{value:x}" for name, value in names.items()]
    for macro, body in (("ENTRY_STEPS", steps), ("WALK_LINES", walk_lines()),
                        ("TURNS_ROM_LINES", turn_lines(0, TURN_IN_ROM, f"addi s5, s5, {LINE_BYTES}", "jr s6")),
                        ("TURNS_SRAM_LINES", turn_lines(1, TURN_IN_SRAM, f"addi s6, s6, {LINE_BYTES}", "jr s5"))):
        lines += [f".macro {macro}", *("\t" + line for line in body), ".endm"]
    return "\n".join(lines) + "\n"


def beside(compiler: str, tool: str) -> str:
    """Another tool of the compiler's toolchain."""
    path = Path(compiler)
    return str(path.with_name(path.name.replace("gcc", tool)))


def link_probe(out: Path) -> tuple[Path, list[int], dict[str, int]]:
    """The probe's ELF, its words as the toolchain writes them, and its symbols."""
    compiler = fw_rv32.compiler()
    if compiler is None:
        raise RuntimeError("no RV32 compiler (sw/firmware/gtest/fw_rv32.py)")
    (out / "probe_data.inc").write_text(probe_tables(), encoding="utf-8")
    elf, binary = out / "probe.elf", out / "probe.bin"
    step([compiler, "-march=rv32i_zicsr", "-mabi=ilp32", "-nostdlib", "-nostartfiles", "-static", "-Wl,--no-relax",
          f"-Wl,-Ttext=0x{ctrl_memory.ROM.origin:x},-Tbss=0x{ctrl_memory.RAM.origin:x},--build-id=none",
          f"-I{out}", "-o", str(elf), str(HERE / "probe.S")], out / "probe.log", out)
    step([beside(compiler, "objcopy"), "-O", "binary", "-j", ".text", str(elf), str(binary)], out / "objcopy.log", out)
    raw = binary.read_bytes()
    table = step([beside(compiler, "nm"), str(elf)], out / "nm.log", out)
    symbols = {name: int(value, 16) for value, _, name in (line.split() for line in table.splitlines())}
    if len(raw) != IMAGE_BYTES or symbols["walk"] != WALK or symbols["sram_source"] != SRAM_SOURCE:
        raise RuntimeError(f"the probe is not laid out as run.py says: {len(raw)} bytes, {symbols}")
    return elf, list(struct.unpack(f"<{IMAGE_BYTES // 4}I", raw)), symbols


# ---- the designs ---------------------------------------------------------------------------------------------

def header(values: dict[str, int]) -> str:
    """expect.svh: numbers for the bench."""
    return "".join(f"localparam int {name} = 32'h{value:08X};\n" for name, value in values.items())


def export_memory(out: Path) -> None:
    """The memory alone in `out`."""
    step([sys.executable, "-B", str(HERE / "fetch_soc.py"), "memory", str(out)], out / "export.log", ROOT)
    facts = json.loads((out / "design.json").read_text(encoding="utf-8"))
    (out / "expect.svh").write_text(header({
        "WORDS_C": facts["words"], "ADDRESS_BITS_C": facts["address_bits"],
        "WINDOW_WORDS_C": 1 << facts["address_bits"]}), encoding="utf-8")
    (out / "sources.f").write_text("", encoding="utf-8")


def export_cpu(out: Path) -> None:
    """The split CPU with the probe in `out`, its netlist beside it as netlist.v."""
    elf, words, symbols = link_probe(out)
    soc = out / "soc"
    step([sys.executable, "-B", str(HERE / "fetch_soc.py"), "cpu", str(soc), str(elf)], out / "export.log", ROOT)
    facts = json.loads((soc / "design.json").read_text(encoding="utf-8"))
    if facts["rom_bytes"] != IMAGE_BYTES or len(facts["rom_banks"]) != 3:
        raise RuntimeError(f"the probe's memory has the banks {facts['rom_banks']}, not three of {IMAGE_BYTES} bytes")
    for made in (soc / "gateware").iterdir():
        if made.is_file():
            shutil.copy(made, out / ("dut.v" if made.name == "sim.v" else made.name))
    own = [path for path in facts["sources"] if Path(path).stem == facts["netlist"]]
    others = [path for path in facts["sources"] if path not in own and Path(path).name != "sim.v"]
    shutil.copy(own[0], out / "netlist.v")
    (out / "sources.f").write_text("\n".join([*others, "netlist.v"]) + "\n", encoding="utf-8")
    (out / "turns.hex").write_text("".join(f"{line:08x}\n" for line in turn_order()), encoding="utf-8")
    (out / "image.hex").write_text("".join(f"{word:08x}\n" for word in words), encoding="utf-8")
    (out / "expect.svh").write_text(f"`define CPU dut.{facts['netlist']}.vexiis_0_logic_core\n" + header({
        "ROM_BYTES_C": ctrl_memory.ROM.size, "ROM_BANKS_END_C": IMAGE_BYTES,
        "ROM_LAST_WORD_C": ctrl_memory.ROM.end - 4, "WALK_C": WALK, "WALK_LINES_C": WALK_LINES,
        "SRAM_SOURCE_C": SRAM_SOURCE, "SRAM_CODE_C": ctrl_memory.RAM.origin + ALIAS_OFFSET,
        "TURNS_ROM_C": TURNS_ROM, "TURNS_C": TURNS, "TURN_LINES_C": len(turn_order()), "SRAM_RESULT_C": SRAM_RESULT,
        "REPORT_C": ctrl_memory.RAM.origin, "GOOD_C": symbols["good"], "BAD_C": symbols["bad"],
        "WALK_SUM_C": sum(map(last_word, range(WALK_LINES))) & 0xFFFF_FFFF}), encoding="utf-8")


EXPORT = {"memory": export_memory, "cpu": export_cpu}


def exported(build: Path, design: str) -> None:
    """The design's own folder, written once; every run simulates a copy of it."""
    out = build / f"{design}-design"
    out.mkdir(parents=True, exist_ok=True)
    EXPORT[design](out)


# ---- one run -------------------------------------------------------------------------------------------------

def simulate(build: Path, name: str, design: str, defect: Defect | None) -> tuple[dict[str, bool], str]:
    """Build and run one bench: the verdict of each of its checks, and what it printed beside them."""
    out = build / name
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(build / f"{design}-design", out, ignore=shutil.ignore_patterns("soc"))
    if defect:
        planted = out / defect.file
        text = planted.read_text(encoding="utf-8")
        for edit in defect.edits:
            text = replaced(text, *edit)
        planted.write_text(text, encoding="utf-8")
    # the design's own lint is another gate's work (scripts/lint_rtl.py)
    step(["verilator", "--binary", "--timing", "-j", str(BUILD_CPUS), "-O3", "--timescale", "1ns/1ps", "-Wno-fatal",
          "-Wno-lint", "-Wno-style", "-Wno-MULTIDRIVEN", "-Wno-BLKANDNBLK", "--top-module", "bench", "--Mdir", "obj",
          f"+incdir+{out}", f"+incdir+{HERE}", str(HERE / f"{design}_bench.sv"), "-f", "sources.f", "dut.v"],
         out / "build.log", out)
    log = step([str(out / "obj/Vbench")], out / "run.log", out)
    verdicts = read_verdicts(log, design)
    if verdicts is None:
        raise RuntimeError(f"the {design} bench did not judge every check once, see {out / 'run.log'}")
    return verdicts, "\n".join(line for line in log.splitlines() if line.startswith("  "))


def read_verdicts(log: str, design: str) -> dict[str, bool] | None:
    """The verdict of each check, or None unless the bench judged every check once, in order, and came to its end."""
    printed = re.findall(r"^(?:([MC]\d) (PASS|FAIL)|END)$", log, re.M)
    if tuple(name for name, _ in printed) != (*CHECKS[design], ""):
        return None
    return {name: verdict == "PASS" for name, verdict in printed if name}


def judged(build: Path, name: str, design: str, defect: Defect | None) -> bool:
    """Simulate the product's design, or one with a defect, and print the verdict."""
    verdicts, notes = simulate(build, name, design, defect)
    print(f"{name}:\n{notes}")
    if defect:
        return caught(name, verdicts, set(defect.fails))
    for check, held in verdicts.items():
        print(f"[{'PASS' if held else 'FAIL'}] {check}, {design}")
    return all(verdicts.values())


# ---- the self-test's other controls --------------------------------------------------------------------------

def short_records_refused() -> bool:
    """Whether read_verdicts takes a whole record, and none that is empty, cut short or has a check twice."""
    lines = [f"{check} PASS" for check in CHECKS["cpu"]]
    records = {"nothing": [], "the end alone": ["END"], "no end": lines, "the last check missing": [*lines[:-1], "END"],
               "a check twice": [lines[0], *lines, "END"]}
    taken = [what for what, record in records.items() if read_verdicts("\n".join(record), "cpu") is not None]
    good = not taken and read_verdicts("\n".join([*lines, "END"]), "cpu") is not None
    print(f"[{'PASS' if good else 'FAIL'}] short records: {len(records) - len(taken)} of {len(records)} refused")
    return good


def generator_refuses(build: Path) -> bool:
    """Whether the processor's generator refuses the port beside each setting of REFUSED, in its words for it."""
    generator = json.loads((build / "cpu-design/soc/design.json").read_text(encoding="utf-8"))["generator"]
    good = True
    for number, (what, (args, words)) in enumerate(REFUSED.items()):
        out = build / f"refused-{number}"
        out.mkdir(exist_ok=True)
        command = shlex.join(["runMain", "vexiiriscv.soc.litex.SocGen", "--netlist-name=refused",
                              f"--netlist-directory={out}", *generator["args"], *args])
        done = subprocess.run(["sbt", "-batch", command], cwd=generator["folder"], capture_output=True, text=True,
                              timeout=LIMIT_S, check=False)
        (out / "generator.log").write_text(done.stdout + done.stderr, encoding="utf-8")
        refused = done.returncode != 0 and words in done.stdout + done.stderr and not (out / "refused.v").exists()
        print(f"[{'PASS' if refused else 'FAIL'}] the generator refuses the port beside {what}")
        good = good and refused
    return good


def main() -> int:
    """Run the product's designs, or with --self-test the planted defects and the other controls."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", maxsplit=1)[0])
    parser.add_argument("--build-dir", required=True, type=Path)
    parser.add_argument("--only", choices=sorted(CHECKS), help="one of the two designs")
    parser.add_argument("--self-test", nargs="*", choices=sorted(DEFECTS), metavar="DEFECT")
    parser.add_argument("--jobs", type=int, default=max(1, len(os.sched_getaffinity(0)) // BUILD_CPUS),
                        help="simulations at once")
    args = parser.parse_args()
    build = args.build_dir.resolve()
    if build.is_relative_to(ROOT):
        parser.error("keep the build directory outside the checkout")
    build.mkdir(parents=True, exist_ok=True)
    names = list(CHECKS) if args.self_test is None else args.self_test or list(DEFECTS)
    runs = [(name, DEFECTS[name].design if name in DEFECTS else name, DEFECTS.get(name)) for name in names]
    runs = [run for run in runs if args.only in (None, run[1])]
    try:
        with ThreadPoolExecutor(args.jobs) as pool:
            list(pool.map(lambda design: exported(build, design), sorted({design for _, design, _ in runs})))
            whole = args.self_test == [] and args.only in (None, "cpu")
            refusals = pool.submit(generator_refuses, build) if whole else None
            good = all(list(pool.map(lambda run: judged(build, *run), runs)))
            if args.self_test is not None:
                good = short_records_refused() and good
            if refusals:
                good = refusals.result() and good
    except (RuntimeError, ctrl_memory.Refusal, subprocess.TimeoutExpired) as problem:
        print(f"ctrl_fetch_port: nothing judged: {problem}", file=sys.stderr)
        return 2
    print(f"ctrl_fetch_port{'' if args.self_test is None else ' self-test'}: {'PASS' if good else 'FAIL'}")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
