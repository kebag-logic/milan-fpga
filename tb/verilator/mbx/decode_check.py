#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""decode_check.py - the emitted register decode and access of KL_mbx against the contract (#1321).

The generator proves from the contract that no two registers share an offset.
It does not read the SystemVerilog it writes. This check does: for each
contract below it emits KL_mbx.sv, builds it alone, and decode_main.cpp puts
every word of the host window on the port. The write side and the read side
must each name the register, interface and entry that the contract has there,
and the read multiplexer must set that register's select and no other.
Then access_checks.hpp puts reads and writes on successive clocks and beside
a reset, on every register the contract stores, and a write of the MAAP range
at each clock around a frame's end.

THE CONTRACTS. A decode can be right for the tree's contract and wrong for
another one that the generator accepts, so four are built:
  tree               the tracked contract; every entry table is full
  two-interfaces     the variant the mailbox suite builds
  eight-talkers      a table that is half empty: its unused entries are holes
  moved-publication  two interfaces and a base whose interface bits do not
                     start at 0

``--selftest`` plants one defect at a time in the emitted text and requires
exactly the checks it names to fail on it. It also gives the reader of the
bench's record one that is empty, cut short or without a comparison.

Usage (the Makefile's run-decode does both, and gives the build command):
    python3 tb/verilator/mbx/decode_check.py --out obj_decode [--selftest] [--jobs N]

Exit 0 = every contract holds (and every defect is caught); 1 = not.
"""

from __future__ import annotations

import argparse
import dataclasses
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RTL = ROOT / "hdl" / "milan" / "mailbox"
sys.path.insert(0, str(ROOT / "sw" / "mailbox"))

from mailbox_emit import emit_sv_package  # noqa: E402
from mailbox_model import FACE_COMMIT, FACE_STATUS, Contract, Register, load, with_interfaces  # noqa: E402
from mailbox_skeleton import BOUND_CODE, emit_sv_top, read_terms  # noqa: E402

#: The bench's checks, in the order it reports them.
CHECKS = ("W", "R", "S", "A1", "A2", "A3", "A4", "A5", "A6")
LEAVES = ("KL_mbx_ring.sv", "KL_mbx_rx.sv", "KL_mbx_tx.sv", "KL_mbx_evt.sv")


def contracts() -> dict[str, Contract]:
    """The contracts the decode is built for, by name."""
    tree = load()
    two = with_interfaces(tree, 2)
    return {
        "tree": tree,
        "two-interfaces": two,
        "eight-talkers": with_interfaces(dataclasses.replace(tree, bound_talkers=8), 1),
        "moved-publication": with_interfaces(dataclasses.replace(two, pub_base=0x0A00), 2),
    }


@dataclass(frozen=True)
class Defect:
    """A pattern planted wherever it occurs in one contract's KL_mbx.sv, and the checks that must fail, no other."""

    name: str
    contract: str
    pattern: str
    new: str
    count: int
    checks: tuple[str, ...]


DEFECTS = (
    Defect("a table's unused entries answer", "eight-talkers",
           r"\n +&& entry < AW2_C'\(MBX_N_BOUND_C\)", "", 2, ("W", "R", "S")),
    Defect("the interface is taken from the offset without its base", "moved-publication",
           r"    (rd_)?pub_if_w   = MBX_IF_W_C'\(rel >>", r"    \1pub_if_w   = MBX_IF_W_C'(\1off_w >>", 2, ("W", "R")),
    Defect("the read side alone names a wrong sink entry", "tree",
           r"(rd_pub_k_w    = PUB_KW_C'\(entry)\)", r"\1 ^ 1)", 1, ("R", "A1", "A2", "A4")),
    Defect("the write side alone names a wrong source entry", "tree",
           r"( pub_s_w    = PUB_SW_C'\(src_entry)\)", r"\1 ^ 1)", 1, ("W", "A1", "A2", "A4")),
    Defect("a select reads another register's offset", "tree",
           r"(rd_hit_w\[1\] = rd_off_w == AW2_C'\()MBX_REG_CAPS_C", r"\1MBX_REG_TMR_CMD_C", 1, ("S",)),
    Defect("no read is taken", "tree",
           r"(assign rd_w      = host_req_i && !host_we_i);", r"\1 && 1'b0;", 1,
           ("R", "S", "A1", "A2", "A3", "A4", "A6")),
    Defect("the event ring answers one word past its end", "tree",
           r"(MBX_EVT_BASE_C \+ 4 \* MBX_EVT_WORDS_C)\)", r"\1 + 4)", 1, ("R",)),
    Defect("a read right behind another access is lost", "tree",
           r"(assign rd_w      = host_req_i && !host_we_i);", r"\1 && !host_ack_o;", 1, ("A1", "A2", "A3", "A4")),
    Defect("a write right behind another access is lost", "tree",
           r"(assign wr_w      = host_req_i && host_we_i && \(host_be_i == 4'hF\));", r"\1 && !host_ack_o;", 1,
           ("A2", "A3")),
    Defect("a commit right behind another access is not refused", "two-interfaces",
           r"if \(wr_w && fw_busy_r", "if (wr_w && !host_ack_o && fw_busy_r", 1, ("A3",)),
    Defect("a write in a reset's last clock lands", "tree",
           r"own_eid_lo_r <= '0;", "own_eid_lo_r <= wr_w ? host_wdata_i : '0;", 1, ("A4",)),
    Defect("a refusal in a reset's last clock counts", "tree",
           r"bus_err_r <= '0;", "bus_err_r <= 16'(refused_w);", 1, ("A4",)),
    Defect("the interrupt stays when its cause is cleared", "tree",
           r"else irq_r <= \|\(", "else irq_r <= irq_r | |(", 1, ("A5",)),
    Defect("the MAAP range test takes a write past its register, a clock early", "tree",
           r"\.maap_count_i    \(maap_count_r\[15:0\]\)",
           ".maap_count_i    (wr_w && off_w == AW2_C'(MBX_REG_MAAP_COUNT_C)"
           " ? host_wdata_i[15:0] : maap_count_r[15:0])", 1, ("A6",)),
)


def named_words(contract: Contract) -> dict[int, tuple[str, str, int, int, int]]:
    """Offset -> (block, area, interface, entry, register) for every register of the three decoded blocks."""
    named: dict[int, tuple[str, str, int, int, int]] = {}

    def put(offset: int, *what: object) -> None:
        """One register's place, which no other may have."""
        assert offset not in named, f"two registers at {offset:#x}"
        named[offset] = what   # type: ignore[assignment]

    for i in range(contract.interfaces):
        base = contract.bnd_base + i * contract.bnd_stride
        for entry in range(contract.bound_talkers):
            for reg in contract.bnd_registers:
                put(base + entry * contract.bnd_entry_stride + reg.offset, "BOUND", "REGISTERS", i, entry,
                    BOUND_CODE[reg.name])
        for block, base, registers, sources, sinks in (
                ("PUBLICATION", contract.pub_base + i * contract.pub_stride, contract.pub_registers,
                 (contract.pub_source_base, contract.pub_source_stride, contract.pub_source_registers),
                 (contract.pub_sink_base, contract.pub_sink_stride, contract.pub_sink_registers)),
                ("FACE", contract.face_base + i * contract.face_stride, contract.face_registers,
                 (contract.face_source_base, contract.face_source_stride, contract.face_source_registers),
                 (contract.face_sink_base, contract.face_sink_stride, contract.face_sink_registers))):
            for reg in registers:
                put(base + reg.offset, block, "REGISTERS", i, 0, reg.offset)
            for area, entries, (start, stride, table) in (("SOURCE", contract.pub_sources, sources),
                                                           ("SINK", contract.pub_sinks, sinks)):
                for entry in range(entries):
                    for reg in table:
                        put(base + start + entry * stride + reg.offset, block, area, i, entry, reg.offset)
    return named


def ring_words(contract: Contract) -> set[int]:
    """The offsets that a host's read takes from a ring's memory: the event ring and the receive rings."""
    rings = [(contract.evt_base, contract.evt_words), *((c.rx_base, c.rx_words) for c in contract.channels)]
    return {offset for base, words in rings for offset in range(base, base + 4 * words, 4)}


def bits(reg: Register, field: str = "") -> int:
    """The bits of a register's field, or of all its fields."""
    return sum(((1 << f.width) - 1) << f.lsb for f in reg.fields if field in ("", f.name))


def stored_words(contract: Contract) -> dict[int, int]:
    """Offset -> stored bits, for every register that a write sets and a read gives back."""
    ifs = range(contract.interfaces)
    blocks = [(0, contract.registers)]
    blocks += [(contract.ch_base + c * contract.ch_stride, contract.ch_registers)
               for c in range(len(contract.channels))]
    for i in ifs:
        pub, face = contract.pub_base + i * contract.pub_stride, contract.face_base + i * contract.face_stride
        blocks += [(contract.iff_base + i * contract.iff_stride, contract.iff_registers), (pub, contract.pub_registers),
                   (face, contract.face_registers)]
        blocks += [(contract.bnd_base + i * contract.bnd_stride + e * contract.bnd_entry_stride, contract.bnd_registers)
                   for e in range(contract.bound_talkers)]
        for e in range(contract.pub_sources):
            blocks += [(pub + contract.pub_source_base + e * contract.pub_source_stride, contract.pub_source_registers),
                       (face + contract.face_source_base + e * contract.face_source_stride,
                        contract.face_source_registers)]
        for e in range(contract.pub_sinks):
            blocks += [(pub + contract.pub_sink_base + e * contract.pub_sink_stride, contract.pub_sink_registers),
                       (face + contract.face_sink_base + e * contract.face_sink_stride, contract.face_sink_registers)]
    return {base + reg.offset: bits(reg) for base, registers in blocks for reg in registers if reg.access == "rw"}


def access_table(contract: Contract) -> list[str]:
    """What access_checks.hpp reads: the stored registers, each GO with its BUSY, the interrupt and the MAAP range."""
    named = {r.name: r for r in contract.registers}
    face = {r.name: r for r in contract.face_registers}
    status = named["IRQ_STATUS"]
    commits = [(base + face[go].offset, bits(face[go], "GO"), base + face[st].offset, bits(face[st], "BUSY"))
               for base in (contract.face_base + i * contract.face_stride for i in range(contract.interfaces))
               for go, st in ((FACE_COMMIT, FACE_STATUS), *((w.go, w.status) for w in contract.face_windows))]
    stored = stored_words(contract)
    maap = contract.ch_base + contract.ch_stride * [c.name for c in contract.channels].index("maap")
    rx_pass = maap + next(r.offset for r in contract.ch_registers if r.name == "RX_PASS")
    return ["struct Stored {", "    unsigned offset, mask;", "};",
            f"constexpr unsigned STORED_WORDS = {len(stored)}u;", "constexpr Stored STORED[STORED_WORDS] = {",
            *(f"    {{{offset:#x}u, {mask:#x}u}}," for offset, mask in stored.items()), "};",
            "struct Commit {", "    unsigned go, go_bit, status, busy_bit;", "};",
            f"constexpr Commit COMMITS[{len(commits)}] = {{",
            *("    {" + ", ".join(f"{v:#x}u" for v in c) + "}," for c in commits), "};",
            *(f"constexpr unsigned {name} = {named[name].offset:#x}u;"
              for name in ("IRQ_STATUS", "IRQ_ENABLE", "EVT_TAIL", "BUS_ERR", "FILTER_EN", "MAAP_BASE_LO",
                           "MAAP_BASE_HI", "MAAP_COUNT")),
            f"constexpr unsigned MAAP_RX_PASS = {rx_pass:#x}u;",
            f"constexpr unsigned ALL_OPEN = {bits(named['FILTER_EN']):#x}u;",
            f"constexpr unsigned ERR_BIT = {bits(status, 'ERR'):#x}u;",
            f"constexpr unsigned EVT_BIT = {bits(status, 'EVT'):#x}u;"]


def table(contract: Contract) -> str:
    """decode_table.hpp: what every word of the window names, the read selects by number, and the access table."""
    terms = read_terms(contract)
    select = {offset: k for k, term in enumerate(terms) for offset in term.offsets}
    named = named_words(contract)
    rings = ring_words(contract)
    rows = []
    for offset in range(0, contract.window_bytes, 4):
        block, area, interface, entry, reg = named.get(offset, ("NONE", "REGISTERS", 0, 0, 0))
        rows.append(f"    {{{block}, {area}, {interface}, {entry}, {reg}, {select.get(offset, -1)}, "
                    f"{str(offset in rings).lower()}}},")
    names = ",\n".join(f'    "select {k} ({term.label})"' for k, term in enumerate(terms))
    return "\n".join([
        "// Generated by decode_check.py from the contract; not tracked.", "#pragma once", "",
        "enum Block : unsigned { NONE, BOUND, PUBLICATION, FACE };",
        "enum Area : unsigned { REGISTERS, SOURCE, SINK };",
        "struct Named {", "    unsigned block, area, interface, entry, reg;",
        "    int term;    // the read select, -1 for none",
        "    bool ring;   // a host's read is a ring's, not a register's", "};",
        f"constexpr unsigned WORDS = {len(rows)}u;", f"constexpr unsigned TERMS = {len(terms)}u;",
        "constexpr Named NAMED[WORDS] = {", *rows, "};",
        f"constexpr const char* TERM_NAMES[TERMS] = {{\n{names}}};", *access_table(contract), ""])


def build_and_run(contract: Contract, text: str, out: Path, command: list[str]) -> tuple[int, str]:
    """One KL_mbx.sv built alone and swept: the bench's exit code and its output (-1 when it does not build)."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "KL_mbx_pkg.sv").write_text(emit_sv_package(contract), encoding="utf-8")
    (out / "KL_mbx.sv").write_text(text, encoding="utf-8")
    (out / "decode_table.hpp").write_text(table(contract), encoding="utf-8")
    sources = [out / "KL_mbx_pkg.sv", *(RTL / leaf for leaf in LEAVES), out / "KL_mbx.sv", HERE / "decode_main.cpp"]
    build = subprocess.run([*command, "-CFLAGS", f"-I{out}", "--Mdir", str(out / "obj"), *map(str, sources),
                            "-o", "Vdecode"], capture_output=True, text=True, check=False)
    if build.returncode:
        return -1, build.stdout + build.stderr
    run = subprocess.run([str(out / "obj" / "Vdecode")], capture_output=True, text=True, check=False)
    return run.returncode, run.stdout + run.stderr


def failed_checks(code: int, output: str) -> tuple[str, ...] | None:
    """The checks that failed, or None unless every check reported once, in order, after at least one comparison."""
    verdicts = re.findall(r"^\[(PASS|FAIL)\] (\w+) .*: (\d+) comparisons, \d+ wrong$", output, re.MULTILINE)
    if tuple(name for _, name, _ in verdicts) != CHECKS or any(int(count) == 0 for _, _, count in verdicts):
        return None
    failed = tuple(name for verdict, name, _ in verdicts if verdict == "FAIL")
    return failed if code == (1 if failed else 0) else None


def short_records_refused() -> bool:
    """Whether failed_checks takes a whole record, and none that is short or says less than it seems to."""
    whole = [f"[PASS] {name} a check: 7 comparisons, 0 wrong" for name in CHECKS]
    records = {
        "nothing": (0, []),
        "the last check missing": (0, whole[:-1]),
        "a check twice": (0, [whole[0], *whole]),
        "a check without a comparison": (0, [*whole[:-1], "[PASS] A6 a check: 0 comparisons, 0 wrong"]),
        "no failure, and the exit code of one": (1, whole),
        "a failure, and the exit code of none": (0, [*whole[:-1], "[FAIL] A6 a check: 7 comparisons, 1 wrong"]),
    }
    wrong = [f"taken: {what}" for what, (code, lines) in records.items()
             if failed_checks(code, "\n".join(lines)) is not None]
    if failed_checks(0, "\n".join(whole)) != ():
        wrong.append("refused: a whole record")
    print(f"[{'FAIL' if wrong else 'PASS'}] short records: "
          + ("; ".join(wrong) or f"{len(records)} of {len(records)} refused, a whole one taken"))
    return not wrong


def planted(defect: Defect, text: str) -> str:
    """The emitted text with the defect in it, refused if it does not apply as often as it says."""
    out, count = re.subn(defect.pattern, defect.new, text)
    if count != defect.count:
        raise SystemExit(f"decode_check: the defect '{defect.name}' applies {count} times, not {defect.count}")
    return out


def main() -> int:
    """Every contract, then every planted defect if asked."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument("--out", type=Path, required=True, help="the build directory")
    parser.add_argument("--selftest", action="store_true", help="also plant the defects")
    parser.add_argument("--jobs", type=int, default=2, help="builds at once")
    args = parser.parse_args()
    command = subprocess.run(["make", "-s", "--no-print-directory", "-C", str(HERE), "print-decode-vflags"],
                             capture_output=True, text=True, check=True).stdout.split("\n")[:-1]
    built = contracts()
    emitted = {name: emit_sv_top(contract) for name, contract in built.items()}
    runs: list[tuple[str, str, str, tuple[str, ...]]] = [(name, name, emitted[name], ()) for name in built]
    if args.selftest:
        runs += [(f"defect-{n}", d.contract, planted(d, emitted[d.contract]), d.checks)
                 for n, d in enumerate(DEFECTS)]
    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(lambda r: build_and_run(built[r[1]], r[2], args.out.resolve() / r[0], command), runs))
    failures = 0 if not args.selftest or short_records_refused() else 1
    for (name, contract, _text, checks), (code, output) in zip(runs, results):
        failed = failed_checks(code, output)
        good = failed == checks
        said = "no whole record" if failed is None else ", ".join(failed) or "none"
        if not checks:
            print(f"[{'PASS' if good else 'FAIL'}] {name}: "
                  + ("the decode is the contract's" if good else f"checks that failed: {said}"))
        else:
            defect = DEFECTS[int(name.removeprefix("defect-"))]
            verdict = f"caught by {said}" + ("" if good else f", wanted {', '.join(checks)}")
            print(f"[{'PASS' if good else 'FAIL'}] planted in {contract}: {defect.name}: {verdict}")
        if not good or not checks:
            print(output.rstrip())
        failures += not good
    print(f"decode_check: {len(runs)} run(s), {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
