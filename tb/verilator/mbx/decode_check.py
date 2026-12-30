#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""decode_check.py - the emitted register decode and access of KL_mbx against the contract (#1321).

The generator proves from the contract that no two registers share an offset.
It does not read the SystemVerilog it writes. This check does: for each
contract below it emits KL_mbx.sv, builds it alone, and decode_main.cpp puts
every word of the host window on the port, as a write and as a read. In the
bound-talker, publication and face blocks the write side and the read side
must each name the register, interface and entry that the contract has there.
A word of a transmit ring must write that word of that ring, and no other
word any. The other registers have no decode of their own to look at, so
their writes are judged by what they do: see L7 below.
At every word that the contract lets a host read, the read multiplexer must
set that register's select and no other, and none at any other word.
Then access_checks.hpp puts reads and writes on successive clocks and beside
a reset, on every register the contract stores, and a write of the MAAP range
at each clock around a frame's end. It writes every word of the window, and no
register but the word's own may move. Each answer must come in its own clock.

What each word must do is worked out here from the contract alone. The
generator is asked only which number the read select of that name has.

THE CONTRACTS. A decode can be right for the tree's contract and wrong for
another one that the generator accepts, so four are built:
  tree               the tracked contract; every entry table is full
  two-interfaces     the variant the mailbox suite builds
  eight-talkers      a table that is half empty: its unused entries are holes
  moved-publication  two interfaces and a base whose interface bits do not
                     start at 0

``--selftest`` plants one defect at a time in the emitted text and requires
exactly the checks it names to fail on it. Two defects are in the generator's
own list of read selects, and one in the bench, which then covers less than
the contract has and must be refused. The reader of the bench's record also
gets records that are empty, cut short or at odds with themselves.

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
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
BENCH = HERE / "decode_main.cpp"
ROOT = HERE.parents[2]
RTL = ROOT / "hdl" / "milan" / "mailbox"
sys.path.insert(0, str(ROOT / "sw" / "mailbox"))

import mailbox_skeleton  # noqa: E402
from mailbox_emit import emit_sv_package  # noqa: E402
from mailbox_model import FACE_COMMIT, FACE_STATUS, Contract, Register, load, with_interfaces  # noqa: E402

#: The bench's checks, in the order it reports them.
CHECKS = ("W", "R", "S", "L1", "L2", "L3", "L4", "L5", "L6", "L7", "L8")
#: What the receiver takes on its port bnd_reg_i for each bound-talker register (KL_mbx_rx.sv).
BOUND_REGISTERS = {"BOUND_EID_LO": 0, "BOUND_EID_HI": 1, "BOUND_EN": 2}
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
    """A pattern planted wherever it occurs in one contract's KL_mbx.sv, and the checks that must fail, no other.

    With `bench` the pattern stands in decode_main.cpp. `checks` is None when the whole record must be refused.
    """

    name: str
    contract: str
    pattern: str
    new: str
    count: int
    checks: tuple[str, ...] | None
    bench: bool = False


DEFECTS = (
    Defect("a table's unused entries answer", "eight-talkers",
           r"\n +&& entry < AW2_C'\(MBX_N_BOUND_C\)", "", 2, ("W", "R", "S", "L7")),
    Defect("the read side takes the interface from the offset without its base", "moved-publication",
           r"        rd_pub_if_w = MBX_IF_W_C'\(i\)",
           r"        rd_pub_if_w = MBX_IF_W_C'(rd_off_w >> $clog2(MBX_PUB_STRIDE_C))", 1, ("R",)),
    Defect("the write side takes the interface from the offset without its base", "moved-publication",
           r"    pub_if_w   = MBX_IF_W_C'\(rel >>", r"    pub_if_w   = MBX_IF_W_C'(off_w >>", 1, ("W",)),
    Defect("the read side alone names a wrong sink entry", "tree",
           r"(rd_pub_k_w    = PUB_KW_C'\(entry)\)", r"\1 ^ 1)", 1, ("R", "L1", "L2", "L4", "L7")),
    Defect("the write side alone names a wrong source entry", "tree",
           r"( pub_s_w    = PUB_SW_C'\(src_entry)\)", r"\1 ^ 1)", 1, ("W", "L1", "L2", "L4", "L7")),
    Defect("the write side takes a hole of a bound entry for its first register while a write stands", "tree",
           r"(in_entry == AW2_C'\(MBX_BND_REG_BOUND_EN_C\))\);\n  end : bound_decode",
           r"\1 || (wr_w && in_entry == AW2_C'(12)));\n  end : bound_decode", 1, ("W", "L7")),
    Defect("the word past a transmit ring lands in the ring's first word", "tree",
           r"(MBX_CH_ADP_TX_BASE_C \+ 4 \* MBX_CH_ADP_TX_WORDS_C)\)", r"\1 + 4)", 1, ("W",)),
    Defect("a word of a transmit ring also writes FILTER_EN", "tree",
           r"wr_w && off_w == (AW2_C'\(MBX_REG_FILTER_EN_C\))", r"wr_w && (off_w & ~AW2_C'(32'h5000)) == \1", 1,
           ("L7",)),
    Defect("the write decode of the global registers forgets the window's top bit", "tree",
           r"wr_w && off_w == (AW2_C'\(MBX_REG_)", r"wr_w && {1'b0, off_w[AW2_C-2:0]} == \1", 11, ("L7",)),
    Defect("a write to a register also writes one that stands behind it", "tree",
           r"wr_w && off_w == (AW2_C'\(MBX_REG_OWN_EID_HI_C\))",
           r"wr_w && (off_w == \1 || off_w == AW2_C'(MBX_REG_OWN_EID_LO_C))", 1, ("L7",)),
    Defect("a write to a register also writes one that stands before it", "tree",
           r"wr_w && off_w == (AW2_C'\(MBX_REG_OWN_EID_LO_C\))",
           r"wr_w && (off_w == \1 || off_w == AW2_C'(MBX_REG_OWN_EID_HI_C))", 1, ("L2", "L7")),
    Defect("a select reads another register's offset", "tree",
           r"(rd_hit_w\[1\] = rd_off_w == AW2_C'\()MBX_REG_CAPS_C", r"\1MBX_REG_TMR_CMD_C", 1, ("S",)),
    Defect("no read is taken", "tree",
           r"(assign rd_w      = host_req_i && !host_we_i);", r"\1 && 1'b0;", 1,
           ("R", "S", "L1", "L2", "L3", "L4", "L6", "L7", "L8")),
    Defect("the event ring answers one word past its end", "tree",
           r"(MBX_EVT_BASE_C \+ 4 \* MBX_EVT_WORDS_C)\)", r"\1 + 4)", 1, ("R", "L8")),
    Defect("a read right behind another access is lost", "tree",
           r"(assign rd_w      = host_req_i && !host_we_i);", r"\1 && !host_ack_o;", 1,
           ("L1", "L2", "L3", "L4", "L8")),
    Defect("a write right behind another access is lost", "tree",
           r"(assign wr_w      = host_req_i && host_we_i && \(host_be_i == 4'hF\));", r"\1 && !host_ack_o;", 1,
           ("L2", "L3")),
    Defect("a commit right behind another access is not refused", "two-interfaces",
           r"if \(wr_w && fw_busy_r", "if (wr_w && !host_ack_o && fw_busy_r", 1, ("L3",)),
    Defect("a write in a reset's last clock lands", "tree",
           r"own_eid_lo_r <= '0;", "own_eid_lo_r <= wr_w ? host_wdata_i : '0;", 1, ("L4",)),
    Defect("a refusal in a reset's last clock counts", "tree",
           r"bus_err_r <= '0;", "bus_err_r <= 16'(refused_w);", 1, ("L4",)),
    Defect("the interrupt stays when its cause is cleared", "tree",
           r"else irq_r <= \|\(", "else irq_r <= irq_r | |(", 1, ("L5",)),
    Defect("the MAAP range test takes a write past its register, a clock early", "tree",
           r"\.maap_count_i    \(maap_count_r\[15:0\]\)",
           ".maap_count_i    (wr_w && off_w == AW2_C'(MBX_REG_MAAP_COUNT_C)"
           " ? host_wdata_i[15:0] : maap_count_r[15:0])", 1, ("L6",)),
    Defect("a write right behind another access gets no answer", "tree",
           r"\(host_req_i && !reg_rd_w\)", "(host_req_i && !reg_rd_w && !ack_r)", 1, ("L8",)),
    Defect("the bench leaves the window's last word out", "tree",
           r"for \(unsigned word = 0; word < WORDS; \+\+word\)", "for (unsigned word = 0; word + 1 < WORDS; ++word)", 2,
           None, bench=True),
)


def without_caps(terms: list[mailbox_skeleton.ReadTerm]) -> list[mailbox_skeleton.ReadTerm]:
    """The read selects without that of CAPS."""
    return [term for term in terms if term.label != "CAPS"]


def counters_exchanged(terms: list[mailbox_skeleton.ReadTerm]) -> list[mailbox_skeleton.ReadTerm]:
    """The read selects with two counters of the last channel each at the other's address."""
    last = max(term.label.rpartition(" of channel ")[2] for term in terms if " of channel " in term.label)
    one, other = (next(term for term in terms if term.label == f"{name} of channel {last}")
                  for name in ("RATE_DROP", "TX_ERR"))
    address = {one.label: other, other.label: one}
    return [dataclasses.replace(term, select=address[term.label].select, offsets=address[term.label].offsets)
            if term.label in address else term for term in terms]


#: The defects in the generator's list of read selects, each for one contract. KL_mbx.sv comes from the wrong list.
LIST_DEFECTS = (("no read select for CAPS", "eight-talkers", without_caps),
                ("two counters read at each other's address", "tree", counters_exchanged))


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
                    BOUND_REGISTERS[reg.name])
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


def written_rings(contract: Contract) -> dict[int, tuple[int, int]]:
    """Offset -> (channel, word) for every word of a transmit ring."""
    return {channel.tx_base + 4 * word: (c, word)
            for c, channel in enumerate(contract.channels) for word in range(channel.tx_words)}


def readable_words(contract: Contract) -> dict[int, str]:
    """Offset -> the name of its read select, for every register that a host may read, from the contract alone.

    A name says which of the interfaces or channels it is for where each has a select of its own. The two words of a
    bound identity share one, because the receiver reads both from one memory.
    """
    owner: dict[int, str] = {}

    def put(base: int, registers: Iterable[Register], name: str = "{}") -> None:
        """The readable ones of a block of registers."""
        for reg in registers:
            if reg.access == "wo":
                continue
            assert base + reg.offset not in owner, f"two registers at {base + reg.offset:#x}"
            owner[base + reg.offset] = name.format(reg.name)

    def entries(count: int, base: int, stride: int) -> range:
        """Where each entry of a table begins."""
        return range(base, base + count * stride, stride)

    put(0, contract.registers)
    for c, base in enumerate(entries(len(contract.channels), contract.ch_base, contract.ch_stride)):
        put(base, contract.ch_registers, f"{{}} of channel {c}")
    for i in range(contract.interfaces):
        put(contract.if_base + i * contract.if_stride, contract.if_registers, f"{{}} of interface {i}")
        put(contract.iff_base + i * contract.iff_stride, contract.iff_registers, f"{{}} of interface {i}")
        for base in entries(contract.bound_talkers, contract.bnd_base + i * contract.bnd_stride,
                            contract.bnd_entry_stride):
            identity = [reg for reg in contract.bnd_registers if reg.name != "BOUND_EN"]
            put(base, identity, "BOUND_EID_LO/BOUND_EID_HI")
            put(base, [reg for reg in contract.bnd_registers if reg not in identity])
        pub = contract.pub_base + i * contract.pub_stride
        put(pub, contract.pub_registers)
        for base in entries(contract.pub_sources, pub + contract.pub_source_base, contract.pub_source_stride):
            put(base, contract.pub_source_registers)
        for base in entries(contract.pub_sinks, pub + contract.pub_sink_base, contract.pub_sink_stride):
            put(base, contract.pub_sink_registers)
        face = contract.face_base + i * contract.face_stride
        put(face, contract.face_registers, "the face register {}")
        for base in entries(contract.pub_sources, face + contract.face_source_base, contract.face_source_stride):
            put(base, contract.face_source_registers, "the face register {}")
        for base in entries(contract.pub_sinks, face + contract.face_sink_base, contract.face_sink_stride):
            put(base, contract.face_sink_registers, "the face register {}")
    return owner


def acting_words(contract: Contract) -> list[int]:
    """The offsets where a write does something else than store: a command, or the clear of a status."""
    named = {reg.name: reg for reg in contract.registers}
    acting = [reg.offset for reg in contract.registers if reg.access not in ("rw", "ro")]
    assert named["IRQ_STATUS"].offset in acting
    return acting + [go for go, *_ in commits_of(contract)]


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


def commits_of(contract: Contract) -> list[tuple[int, int, int, int]]:
    """Every GO with its BUSY: (the offset and bit of the one, the offset and bit of the other)."""
    face = {r.name: r for r in contract.face_registers}
    return [(base + face[go].offset, bits(face[go], "GO"), base + face[st].offset, bits(face[st], "BUSY"))
            for base in (contract.face_base + i * contract.face_stride for i in range(contract.interfaces))
            for go, st in ((FACE_COMMIT, FACE_STATUS), *((w.go, w.status) for w in contract.face_windows))]


def ring_ports(contract: Contract) -> list[str]:
    """What decode_main.cpp reads at the write port of each transmit ring's memory."""
    def port(channel: str, signal: str) -> str:
        """The memory's write port as Verilator names it."""
        return f"root->KL_mbx__DOT__u_{channel}_tx__DOT__wr_{signal}_i"

    return [f"constexpr int CHANNELS = {len(contract.channels)};",
            "struct RingWrite {", "    bool enable;", "    unsigned word;", "};",
            "template <class Root>", "RingWrite ring_write(const Root* root, int channel) {", "    switch (channel) {",
            *(f"        case {c}: return {{{port(channel.name, 'en')} != 0, {port(channel.name, 'addr')}}};"
              for c, channel in enumerate(contract.channels)),
            "        default: return {};", "    }", "}"]


def access_table(contract: Contract) -> list[str]:
    """What access_checks.hpp reads: the stored registers, each GO with its BUSY, the interrupt and the MAAP range."""
    named = {r.name: r for r in contract.registers}
    status = named["IRQ_STATUS"]
    commits = commits_of(contract)
    stored = stored_words(contract)
    maap = contract.ch_base + contract.ch_stride * [c.name for c in contract.channels].index("maap")
    rx_pass = maap + next(r.offset for r in contract.ch_registers if r.name == "RX_PASS")
    return ["struct Stored {", "    unsigned offset, mask;", "};",
            f"constexpr unsigned STORED_WORDS = {len(stored)}u;", "constexpr Stored STORED[STORED_WORDS] = {",
            *(f"    {{{offset:#x}u, {mask:#x}u}}," for offset, mask in stored.items()), "};",
            "struct Commit {", "    unsigned go, go_bit, status, busy_bit;", "};",
            f"constexpr Commit COMMITS[{len(commits)}] = {{",
            *("    {" + ", ".join(f"{v:#x}u" for v in c) + "}," for c in commits), "};",
            f"constexpr unsigned ACTING[] = {{{', '.join(f'{offset:#x}u' for offset in acting_words(contract))}}};",
            *(f"constexpr unsigned {name} = {named[name].offset:#x}u;"
              for name in ("IRQ_STATUS", "IRQ_ENABLE", "EVT_TAIL", "BUS_ERR", "FILTER_EN", "MAAP_BASE_LO",
                           "MAAP_BASE_HI", "MAAP_COUNT")),
            f"constexpr unsigned MAAP_RX_PASS = {rx_pass:#x}u;",
            f"constexpr unsigned ALL_OPEN = {bits(named['FILTER_EN']):#x}u;",
            f"constexpr unsigned ERR_BIT = {bits(status, 'ERR'):#x}u;",
            f"constexpr unsigned EVT_BIT = {bits(status, 'EVT'):#x}u;"]


def cases(contract: Contract, terms: int) -> dict[str, int]:
    """How many different cases each check has with this contract. L8 has one an edge, so for it this is the least."""
    words, stored, commits = contract.window_bytes // 4, len(stored_words(contract)), len(commits_of(contract))
    count = {"W": words, "R": words, "S": words * terms,
             "L1": 2 * stored,                     # two patterns
             "L2": 2 * stored,                     # in a run, and twice in a row
             "L3": 2 * commits + 4,                # taken and refused; ERR and EVT, each set and cleared
             "L4": 5 * (stored + commits + 1),     # five clocks; the one more is a refused write
             "L5": 2,                              # up, and down again
             "L6": 2 * 13,                         # the range given or taken away, in thirteen clocks
             "L7": words + stored}                 # every word written; the stored ones in two orders
    return {**count, "L8": sum(count.values()) - count["S"]}


def table(contract: Contract, terms: list[str]) -> str:
    """decode_table.hpp: what every word of the window names, the read selects by number, and the access table.

    `terms` are the names of the emitted read selects. A register whose select is missing there gets a number that
    none has.
    """
    assert len(set(terms)) == len(terms), "two read selects of one name"
    number = {name: k for k, name in enumerate(terms)}
    select = {offset: number.get(name, len(terms)) for offset, name in readable_words(contract).items()}
    named = named_words(contract)
    rings = ring_words(contract)
    written = written_rings(contract)
    rows = []
    for offset in range(0, contract.window_bytes, 4):
        block, area, interface, entry, reg = named.get(offset, ("NONE", "REGISTERS", 0, 0, 0))
        rows.append(f"    {{{block}, {area}, {interface}, {entry}, {reg}, {select.get(offset, -1)}, "
                    f"{str(offset in select).lower()}, {str(offset in rings).lower()}, "
                    f"{', '.join(map(str, written.get(offset, (-1, 0))))}}},")
    names = ",\n".join(f'    "select {k} ({name})"' for k, name in enumerate(terms))
    return "\n".join([
        "// Generated by decode_check.py from the contract; not tracked.", "#pragma once", "",
        "enum Block : unsigned { NONE, BOUND, PUBLICATION, FACE };",
        "enum Area : unsigned { REGISTERS, SOURCE, SINK };",
        "struct Named {", "    unsigned block, area, interface, entry, reg;",
        "    int term;        // the read select, -1 for none",
        "    bool readable;   // the contract has a register here that a host may read",
        "    bool ring;       // a host's read is a ring's, not a register's",
        "    int written;     // the channel whose transmit ring a write of the host goes to, -1 for none",
        "    unsigned word;   // and the word of that ring", "};",
        f"constexpr unsigned WORDS = {len(rows)}u;", f"constexpr unsigned TERMS = {len(terms)}u;",
        "constexpr Named NAMED[WORDS] = {", *rows, "};",
        f"constexpr const char* TERM_NAMES[TERMS] = {{\n{names}}};",
        *access_table(contract), *ring_ports(contract), ""])


@dataclass(frozen=True)
class Run:
    """One build: the contract, its KL_mbx.sv, the names of the read selects in it, and the bench's main file."""

    contract: Contract
    text: str
    terms: list[str]
    bench: str


def build_and_run(run: Run, out: Path, command: list[str]) -> tuple[int, str]:
    """One KL_mbx.sv built alone and swept: the bench's exit code and its output (-1 when it does not build)."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "KL_mbx_pkg.sv").write_text(emit_sv_package(run.contract), encoding="utf-8")
    (out / "KL_mbx.sv").write_text(run.text, encoding="utf-8")
    (out / "decode_table.hpp").write_text(table(run.contract, run.terms), encoding="utf-8")
    (out / BENCH.name).write_text(run.bench, encoding="utf-8")
    sources = [out / "KL_mbx_pkg.sv", *(RTL / leaf for leaf in LEAVES), out / "KL_mbx.sv", out / BENCH.name]
    build = subprocess.run([*command, "-CFLAGS", f"-I{out} -I{HERE}", "--Mdir", str(out / "obj"), *map(str, sources),
                            "-o", "Vdecode"], capture_output=True, text=True, check=False)
    if build.returncode:
        return -1, build.stdout + build.stderr
    done = subprocess.run([str(out / "obj" / "Vdecode")], capture_output=True, text=True, check=False)
    return done.returncode, done.stdout + done.stderr


def failed_checks(code: int, output: str, wanted: dict[str, int]) -> tuple[str, ...] | None:
    """The checks that failed, or None unless the record is whole.

    Whole means: every check reported once, in order; it tried as many cases as `wanted` says, L8 at least as many, and
    compared something in each; its verdict fits its count of wrong ones, and the exit code fits the verdicts.
    """
    lines = re.findall(r"^\[(PASS|FAIL)\] (\w+) .*: (\d+) cases, (\d+) comparisons, (\d+) wrong$", output, re.MULTILINE)
    if tuple(name for _, name, *_ in lines) != CHECKS:
        return None
    for verdict, name, *numbers in lines:
        tried, compared, wrong = map(int, numbers)
        covered = tried >= wanted[name] if name == "L8" else tried == wanted[name]
        if not covered or compared < tried or wrong > compared or (verdict == "FAIL") != (wrong > 0):
            return None
    failed = tuple(name for verdict, name, *_ in lines if verdict == "FAIL")
    return failed if code == (1 if failed else 0) else None


def short_records_refused() -> bool:
    """Whether failed_checks takes a whole record, and none that is short or says less than it seems to."""
    def line(verdict: str, name: str, *numbers: int) -> str:
        """One line of the program's record."""
        return "[{}] {} a check: {} cases, {} comparisons, {} wrong".format(verdict, name, *numbers)

    wanted = dict.fromkeys(CHECKS, 7)
    whole = [line("PASS", name, 7, 9, 0) for name in CHECKS]
    records = {
        "nothing": (0, []),
        "the last check missing": (0, whole[:-1]),
        "a check twice": (0, [whole[0], *whole]),
        "one case too few": (0, [line("PASS", "W", 6, 9, 0), *whole[1:]]),
        "one edge too few": (0, [*whole[:-1], line("PASS", "L8", 6, 9, 0)]),
        "a case without a comparison": (0, [line("PASS", "W", 7, 6, 0), *whole[1:]]),
        "one comparison for each check": (0, [line("PASS", name, 1, 1, 0) for name in CHECKS]),
        "a pass with a wrong one": (0, [line("PASS", "W", 7, 9, 1), *whole[1:]]),
        "a failure with none": (1, [line("FAIL", "W", 7, 9, 0), *whole[1:]]),
        "no failure, and the exit code of one": (1, whole),
        "a failure, and the exit code of none": (0, [line("FAIL", "W", 7, 9, 1), *whole[1:]]),
    }
    wrong = [f"taken: {what}" for what, (code, lines) in records.items()
             if failed_checks(code, "\n".join(lines), wanted) is not None]
    if failed_checks(0, "\n".join(whole), wanted) != ():
        wrong.append("refused: a whole record")
    if failed_checks(1, "\n".join([line("FAIL", "W", 7, 9, 2), *whole[1:]]), wanted) != ("W",):
        wrong.append("refused: a whole record of a failure")
    print(f"[{'FAIL' if wrong else 'PASS'}] short records: "
          + ("; ".join(wrong) or f"{len(records)} of {len(records)} refused, two whole ones taken"))
    return not wrong


def emitted(contract: Contract, change: Callable[[list], list] = list) -> Run:
    """The contract's KL_mbx.sv as the generator writes it, or as it would with its read selects changed."""
    terms = change(mailbox_skeleton.read_terms(contract))
    with patch.object(mailbox_skeleton, "read_terms", lambda _contract: terms):
        text = mailbox_skeleton.emit_sv_top(contract)
    return Run(contract, text, [term.label for term in terms], BENCH.read_text(encoding="utf-8"))


def planted(defect: Defect, text: str) -> str:
    """The text with the defect in it, refused if it does not apply as often as it says."""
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
    built = {name: emitted(contract) for name, contract in contracts().items()}
    # (the build's folder, what is said of it, the build, the checks that must fail)
    runs: list[tuple[str, str, Run, tuple[str, ...] | None]] = [(name, name, run, ()) for name, run in built.items()]
    if args.selftest:
        for n, d in enumerate(DEFECTS):
            good = built[d.contract]
            change = {"bench": planted(d, good.bench)} if d.bench else {"text": planted(d, good.text)}
            runs.append((f"defect-{n}", f"planted in {d.contract}: {d.name}", dataclasses.replace(good, **change),
                         d.checks))
        runs += [(f"list-defect-{n}", f"planted in the generator, {contract}: {name}",
                  emitted(built[contract].contract, change), ("S",))
                 for n, (name, contract, change) in enumerate(LIST_DEFECTS)]
    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(lambda r: build_and_run(r[2], args.out.resolve() / r[0], command), runs))
    failures = 0 if not args.selftest or short_records_refused() else 1
    for (_folder, what, run, checks), (code, output) in zip(runs, results):
        failed = failed_checks(code, output, cases(run.contract, len(run.terms)))
        # a build that fails has no record either, and proves nothing
        good = failed == checks and code >= 0
        said = "no whole record" if failed is None else f"failed: {', '.join(failed) or 'none'}"
        if checks == ():
            said = "the decode is the contract's" if good else said
        elif not good:
            said += f", wanted {'no whole record' if checks is None else ', '.join(checks)}"
        print(f"[{'PASS' if good else 'FAIL'}] {what}: {said}")
        if not good or checks == ():
            print(output.rstrip())
        failures += not good
    print(f"decode_check: {len(runs)} run(s), {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
