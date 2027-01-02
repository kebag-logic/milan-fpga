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
word any; a word of the event ring or of a receive ring must read that word of
that ring, and give it to the host. The other registers have no decode of
their own to look at, so their writes are judged by what they do: see L7 below.
At every word that the contract lets a host read, the read multiplexer must
set that register's select and no other, and none at any other word. The
grandmaster's snapshot is taken by a read of GM_LO and by no other access. A
read writes nothing and gives no command, and a word without a register
answers 0, whatever the read before it answered.
Then access_checks.hpp puts reads and writes on successive clocks and beside
a reset, on every register the contract stores, and a write of the MAAP range
at each clock around a frame's end. It writes every word of the window, and no
register but the word's own may move; a write with a strobe missing moves
nothing at all. Each answer must come in its own clock.

What each word must do is worked out here from the contract alone. The
generator is asked only which number the read select of that name has.

THE CONTRACTS. A decode can be right for the tree's contract and wrong for
another one that the generator accepts, so five are built:
  tree               the tracked contract; every entry table is full
  two-interfaces     the variant the mailbox suite builds
  eight-talkers      a table that is half empty: its unused entries are holes
  moved-publication  two interfaces and a base whose interface bits do not
                     start at 0
  five-sinks         two interfaces, five sinks and five talkers: a table that
                     does not end at a power of two; and a face and a
                     bound-talker block at an odd multiple of their stride

THE IMAGES (#1431). An image builds the entries that it has streams for, by
the parameters SOURCES_P and SINKS_P; the contract stays. Five images are
built, and every word of an entry that they have not must be a hole:
  nine-and-nine      the tracked contract, nine sources and nine sinks
  two-and-two        the same, two and two
  one-and-two        the same, one source and two sinks
  one-and-one        the same, one and one: the smallest that can be built
  two-interfaces-five-and-three
                     two interfaces, five sources and three sinks on each

``--selftest`` plants one defect at a time in the emitted text and requires
exactly the checks it names to fail on it. Two defects are in the generator's
own list of read selects. Two are in the bench, which then covers less than
the contract has: its record must have exactly the faults that they name. The
reader of the record also gets some that are empty, cut short or at odds with
themselves.

Usage (the Makefile's run-decode does both, and gives the build command):
    python3 tb/verilator/mbx/decode_check.py --out obj_decode [--selftest] [--jobs N]

Exit 0 = every contract holds (and every defect is caught); 1 = not.
"""

from __future__ import annotations

import argparse
import dataclasses
import re
import shutil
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
import mailbox_write  # noqa: E402
from mailbox_emit import emit_sv_package  # noqa: E402
from mailbox_model import FACE_COMMIT, FACE_STATUS, Contract, Register, load, with_interfaces  # noqa: E402
from mailbox_types import side_types  # noqa: E402

#: The bench's checks, in the order it reports them.
CHECKS = ("W", "R", "S", "G", "L1", "L2", "L3", "L4", "L5", "L6", "L7", "P", "Z", "L8")
#: What the receiver takes on its port bnd_reg_i for each bound-talker register (KL_mbx_rx.sv).
BOUND_REGISTERS = {"BOUND_EID_LO": 0, "BOUND_EID_HI": 1, "BOUND_EN": 2}
#: The names of the contracts, and how many defects are planted in all: a run with fewer is refused before it starts.
CONTRACTS = ("tree", "two-interfaces", "eight-talkers", "moved-publication", "five-sinks")
#: The images: the contract of each, its sources and its sinks.
IMAGES = {"nine-and-nine": ("tree", 9, 9), "two-and-two": ("tree", 2, 2), "one-and-two": ("tree", 1, 2),
          "one-and-one": ("tree", 1, 1),
          "two-interfaces-five-and-three": ("two-interfaces", 5, 3)}
PLANTS = 76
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
        "five-sinks": with_interfaces(dataclasses.replace(two, pub_sinks=5, bound_talkers=5, face_base=0x6400,
                                                          bnd_base=0x280, bnd_stride=0x80), 2),
    }


def with_entries(contract: Contract, sources: int, sinks: int) -> Contract:
    """The contract as an image of so many streams has it: each table in its place, with the first entries only."""
    return dataclasses.replace(contract, pub_sources=sources, pub_sinks=sinks,
                               bound_talkers=min(sinks, contract.bound_talkers))


@dataclass(frozen=True)
class Defect:
    """A pattern planted wherever it occurs in one contract's KL_mbx.sv, and the checks that must fail, no other.

    With `faults` the pattern stands in decode_main.cpp: the bench then covers less. No check fails, and the record
    has exactly the faults that this function gives for the cases it should have.
    """

    name: str
    contract: str
    pattern: str
    new: str
    count: int
    checks: tuple[str, ...] = ()
    faults: Callable[[dict[str, int]], list[str]] | None = None


def one_word_missing(wanted: dict[str, int]) -> list[str]:
    """The faults of a record whose W, R, S and G have left one word out."""
    lost = {"W": 1, "R": 1, "S": wanted["S"] // wanted["W"], "G": 2}
    return [f"{name}: {wanted[name] - n} of {wanted[name]} cases" for name, n in lost.items()]


def clocks_not_compared(_wanted: dict[str, int]) -> list[str]:
    """The fault of a record whose L8 has not looked at every clock."""
    return ["L8: not every clock is compared"]


#: The bit of wr_hit_r of each register that a write acts on, in the tree's contract.
WRITTEN = mailbox_write.numbers(load())
#: What lets a request set its bit of wr_hit_r: a write with every strobe.
WRITE_GATE = r"\(rst_n && wr_w\) \? wr_hit_w : '0"


def also_written(request: str, kind: str, name: str) -> str:
    """The gate that lets such a request write this register too."""
    return (f"(rst_n && wr_w) ? wr_hit_w : (rst_n && {request}) ? "
            f"wr_hit_w & (WR_TERMS_C'(1) << {WRITTEN[kind, name]}) : '0")


DEFECTS = (
    Defect("a table's unused entries answer", "eight-talkers",
           r"\n +&& entry < AW2_C'\(BOUND_PER_IF_C\)", "", 2, ("W", "R", "S", "L7")),
    Defect("the read side takes the interface from the offset without its base", "moved-publication",
           r"        rd_pub_if_w = MBX_IF_W_C'\(i\)",
           r"        rd_pub_if_w = MBX_IF_W_C'(rd_off_w >> $clog2(MBX_PUB_STRIDE_C))", 1,
           ("R", "L1", "L2", "L4", "L7", "P", "Z")),
    Defect("the write side takes the interface from the offset without its base", "moved-publication",
           r"    pub_if_w   = MBX_IF_W_C'\(rel >>", r"    pub_if_w   = MBX_IF_W_C'(off_w >>", 1,
           ("W", "L1", "L2", "L4", "L7", "P", "Z")),
    Defect("a sink table's span is not rounded up to a power of two", "five-sinks",
           r"1 << \$clog2\((MBX_N_PUB_SINKS_C \* MBX_(?:PUB|FACE)_SINK_STRIDE_C)\)", r"\1", 2,
           ("R", "S", "L1", "L2", "L4", "L7", "P", "Z")),
    Defect("the entries past the last sink answer", "five-sinks",
           r"entry < AW2_C'\(SINKS_P\) && ", "", 4, ("W", "R", "S", "L7")),
    Defect("the read side takes the face block's interface from the offset without its base", "five-sinks",
           r"        rd_face_if_w = MBX_IF_W_C'\(i\)",
           r"        rd_face_if_w = MBX_IF_W_C'(rd_off_w >> $clog2(MBX_FACE_STRIDE_C))", 1,
           ("R", "L1", "L2", "L3", "L4", "L7", "P", "Z")),
    Defect("the write side takes the face block's interface from the offset without its base", "five-sinks",
           r"    face_if_w   = MBX_IF_W_C'\(rel >>", r"    face_if_w   = MBX_IF_W_C'(off_w >>", 1,
           ("W", "L1", "L2", "L3", "L4", "L7", "P", "Z")),
    Defect("the read side takes the talkers' interface from the offset without its base", "five-sinks",
           r"        rd_bnd_if_w = MBX_IF_W_C'\(i\)",
           r"        rd_bnd_if_w = MBX_IF_W_C'(rd_off_w >> $clog2(MBX_BND_STRIDE_C))", 1, ("R",)),
    Defect("the write side takes the talkers' interface from the offset without its base", "five-sinks",
           r"    bnd_if_w    = MBX_IF_W_C'\(rel >>", r"    bnd_if_w    = MBX_IF_W_C'(off_w >>", 1,
           ("W",)),
    Defect("the read side alone names a wrong sink entry", "tree",
           r"(rd_pub_k_w    = PUB_KW_C'\(entry)\)", r"\1 ^ 1)", 1, ("R", "L1", "L2", "L4", "L7", "P", "Z")),
    Defect("the write side alone names a wrong source entry", "tree",
           r"( pub_s_w    = PUB_SW_C'\(src_entry)\)", r"\1 ^ 1)", 1, ("W", "L1", "L2", "L4", "L7", "P", "Z")),
    Defect("the write side takes a hole of a bound entry for its first register while a write stands", "tree",
           r"(in_entry == AW2_C'\(MBX_BND_REG_BOUND_EN_C\))\);\n  end : bound_decode",
           r"\1 || (wr_w && in_entry == AW2_C'(12)));\n  end : bound_decode", 1, ("W", "L7")),
    Defect("the word past a transmit ring lands in the ring's first word", "tree",
           r"(MBX_CH_ADP_TX_BASE_C \+ 4 \* MBX_CH_ADP_TX_WORDS_C)\)", r"\1 + 4)", 1, ("W",)),
    Defect("a word of a transmit ring also writes FILTER_EN", "tree",
           r"(wr_hit_w\[\d+\] = )off_w == (AW2_C'\(MBX_REG_FILTER_EN_C\))",
           r"\1(off_w & ~AW2_C'(32'h5000)) == \2", 1, ("L7",)),
    Defect("a word of a transmit ring also clears FILTER_EN", "tree",
           r"if \(wr_hit_r\[\d+\]\) filter_en_r <=",
           r"if (wr_w && off_w == AW2_C'(32'h5028)) filter_en_r <= '0; else \g<0>", 1, ("L7",)),
    Defect("the write decode of the global registers forgets the window's top bit", "tree",
           r"(wr_hit_w\[\d+\] = )off_w == (AW2_C'\(MBX_REG_)", r"\1{1'b0, off_w[AW2_C-2:0]} == \2", 12, ("L7",)),
    Defect("a write to a register also writes one that stands behind it", "tree",
           r"(wr_hit_w\[\d+\] = off_w == AW2_C'\(MBX_REG_OWN_EID_HI_C\))",
           r"\1 || off_w == AW2_C'(MBX_REG_OWN_EID_LO_C)", 1, ("L2", "L7", "P")),
    Defect("a write to a register also writes one that stands before it", "tree",
           r"(wr_hit_w\[\d+\] = off_w == AW2_C'\(MBX_REG_OWN_EID_LO_C\))",
           r"\1 || off_w == AW2_C'(MBX_REG_OWN_EID_HI_C)", 1, ("L2", "L7", "P")),
    Defect("a select reads another register's offset", "tree",
           r"(rd_hit_w\[1\] = rd_off_w == AW2_C'\()MBX_REG_CAPS_C", r"\1MBX_REG_TMR_CMD_C", 1, ("S", "L7")),
    Defect("no read is taken", "tree",
           r"(assign rd_w      = host_req_i && !host_we_i);", r"\1 && 1'b0;", 1,
           ("R", "S", "G", "L1", "L2", "L3", "L4", "L6", "L7", "P", "Z", "L8")),
    Defect("the event ring answers one word past its end", "tree",
           r"(MBX_EVT_BASE_C \+ 4 \* MBX_EVT_WORDS_C)\)", r"\1 + 4)", 1, ("R", "L7", "L8")),
    Defect("a read right behind another access is lost", "tree",
           r"(assign rd_w      = host_req_i && !host_we_i);", r"\1 && !host_ack_o;", 1,
           ("L1", "L2", "L3", "L4", "L7", "L8")),
    Defect("a group of the answer keeps its word while a word of another group is read", "tree",
           r"if \(rd_q_r\) rd_group_r <= rd_group_w;",
           "if (rd_q_r) begin rd_group_r <= rd_group_w;"
           " if (rd_group_w[2] != '0) rd_group_r[0] <= rd_group_r[0]; end", 1, ("P",)),
    Defect("a reset clears the first group of the answer only", "tree",
           r"rd_group_r  <= '0;", "rd_group_r[0] <= '0;", 1, ("Z",)),
    Defect("a write right behind another access is lost", "tree",
           r"(assign wr_w      = host_req_i && host_we_i && \(host_be_i == 4'hF\));", r"\1 && !host_ack_o;", 1,
           ("L2", "L3")),
    Defect("a write right behind one to a higher offset is lost", "tree",
           r"(  assign wr_w      = host_req_i && host_we_i && \(host_be_i == 4'hF\));",
           "  logic wrote_r;\n  logic [AW2_C-1:0] wrote_off_r;\n"
           "  always_ff @(posedge clk_i) begin wrote_r <= wr_w; wrote_off_r <= off_w; end\n"
           r"\1 && !(wrote_r && off_w < wrote_off_r);", 1, ("L2",)),
    Defect("a commit right behind another access is not refused", "two-interfaces",
           r"(  logic face_refused_w;.*\n.*\n.*\n    if \()(fw_busy_r)",
           r"  logic behind_r;\n  always_ff @(posedge clk_i) behind_r <= host_ack_o;\n\1!behind_r && \2", 1, ("L3",)),
    Defect("a register takes the word that is on the bus in the clock after the request", "tree",
           r"own_eid_lo_r <= wr_data_r", "own_eid_lo_r <= host_wdata_i", 1, ("L1", "L2", "L4", "L7", "P", "Z")),
    Defect("a publication register is written at the interface of the clock after the request", "two-interfaces",
           r"(pub_idle_slope_r)\[wr_pub_if_r\]", r"\1[pub_if_w]", 1, ("L7", "P", "Z")),
    Defect("a source's publication is written at the entry of the clock after the request", "tree",
           r"(pub_src_sid_lo_r\[wr_pub_if_r\])\[wr_pub_s_r\]", r"\1[pub_s_w]", 1, ("L2", "L7", "P", "Z")),
    Defect("a sink's publication is written at the entry of the clock after the request", "tree",
           r"(pub_sid_lo_r\[wr_pub_if_r\])\[wr_pub_k_r\]", r"\1[pub_k_w]", 1, ("L2", "L7", "P", "Z")),
    Defect("a face register is written at the interface of the clock after the request", "two-interfaces",
           r"(face_f_clock_r)\[wr_face_if_r\]", r"\1[face_if_w]", 1, ("L7", "P", "Z")),
    Defect("a source's setting is written at the entry of the clock after the request", "tree",
           r"(face_f_pt_offset_r\[wr_face_if_r\])\[wr_face_s_r\]", r"\1[face_s_w]", 1, ("L2", "L7", "P", "Z")),
    Defect("a sink's setting is written at the entry of the clock after the request", "tree",
           r"(face_f_fmt_in_lo_r\[wr_face_if_r\])\[wr_face_k_r\]", r"\1[face_k_w]", 1, ("L7", "P", "Z")),
    Defect("a partial strobe right behind a refused commit does not count", "tree",
           r"if \(\(wr_refused_r ", "if ((refused_w ", 1, ("L3",)),
    Defect("the held write outlives a reset", "tree",
           r"\(rst_n && wr_w\) \? wr_hit_w", "wr_w ? wr_hit_w", 1, ("L4",)),
    Defect("the held refusal outlives a reset", "tree", r"rst_n && refused_w;", "refused_w;", 1, ("L4",)),
    Defect("a write in a reset's last clock lands", "tree",
           r"own_eid_lo_r <= '0;", "own_eid_lo_r <= wr_w ? host_wdata_i : '0;", 1, ("L4",)),
    Defect("a refusal in a reset's last clock counts", "tree",
           r"bus_err_r <= '0;", "bus_err_r <= 16'(refused_w);", 1, ("L4",)),
    Defect("the interrupt stays when its cause is cleared", "tree",
           r"else irq_r <= \|\(", "else irq_r <= irq_r | |(", 1, ("L5",)),
    Defect("the interrupt rises a clock late", "tree", r"  assign irq_o = irq_r;",
           "  logic irq_late_r;\n  always_ff @(posedge clk_i) irq_late_r <= irq_r;\n"
           "  assign irq_o = irq_r && irq_late_r;", 1, ("L5",)),
    Defect("the MAAP range test takes a write past its register, a clock early", "tree",
           r"\.maap_count_i    \(maap_count_r\[15:0\]\)",
           f".maap_count_i    (wr_hit_r[{WRITTEN['REG', 'MAAP_COUNT']}] ? wr_data_r[15:0] : maap_count_r[15:0])", 1,
           ("L6",)),
    Defect("a write right behind another access gets no answer", "tree",
           r"\(host_req_i && !reg_rd_w\)", "(host_req_i && !reg_rd_w && !ack_r)", 1, ("L8",)),
    Defect("every answer comes a clock late", "tree", r"  assign host_ack_o = ack_r;",
           "  logic ack_late_r;\n  always_ff @(posedge clk_i) ack_late_r <= ack_r;\n"
           "  assign host_ack_o = ack_late_r;", 1,
           ("L1", "L2", "L3", "L4", "L6", "L7", "P", "Z", "L8")),
    Defect("every answer stands a clock longer", "tree", r"  assign host_ack_o = ack_r;",
           "  logic ack_late_r;\n  always_ff @(posedge clk_i) ack_late_r <= ack_r;\n"
           "  assign host_ack_o = ack_r || ack_late_r;", 1, ("L8",)),
    Defect("a receive ring is read without its top address bit", "tree",
           r"\.rd_addr_i \((\$clog2\((MBX_CH_SRP_RX_WORDS_C)\)'\(\(off_w - AW2_C'\(MBX_CH_SRP_RX_BASE_C\)\) >> 2\))\)",
           r".rd_addr_i (\1 & $clog2(\2)'(\2 / 2 - 1))", 1, ("R",)),
    Defect("the event ring is read without its top address bit", "tree",
           r"\.rd_addr_i \((\$clog2\((MBX_EVT_WORDS_C)\)'\(\(off_w - AW2_C'\(MBX_EVT_BASE_C\)\) >> 2\))\)",
           r".rd_addr_i (\1 & $clog2(\2)'(\2 / 2 - 1))", 1, ("R",)),
    Defect("a read of one receive ring gives the word of another", "tree",
           r"(4'd5:    host_rdata_o = )maap_rx_rdata_w", r"\1srp_rx_rdata_w", 1, ("R",)),
    Defect("a word without a register gives the answer before it", "tree",
           r"if \(rd_q_r\) (rd_group_r <= rd_group_w;)", r"if (rd_q_r && |rd_hit_w) \1", 1, ("L7",)),
    Defect("one word without a register gives the answer before it", "tree",
           r"if \(rd_q_r\) (rd_group_r <= rd_group_w;)", r"if (rd_q_r && rd_off_w != AW2_C'(32'h00FC)) \1", 1,
           ("L7",)),
    Defect("a read of F_COMMIT commits", "tree",
           WRITE_GATE, also_written("rd_w", "FACE_REG", "F_COMMIT"), 1, ("L7",)),
    Defect("a read of TMR_CMD gives the timer's command", "tree",
           WRITE_GATE, also_written("rd_w", "REG", "TMR_CMD"), 1, ("L7",)),
    Defect("a read of a word without a register clears ERR", "tree",
           r"else if \(wr_hit_r\[\d+\] && mbx_field_f\(wr_data_r, MBX_IRQ_STATUS_ERR",
           r"else if (rd_w && off_w == AW2_C'(32'h7024)) err_r <= 1'b0;\n      \g<0>", 1, ("L7",)),
    Defect("a whole write anywhere reads a receive ring too", "tree",
           r"\.rd_en_i   \(srp_rx_host_w\)", ".rd_en_i   (srp_rx_host_w || wr_w)", 1, ("R",)),
    Defect("a transmit ring takes the halves of its data exchanged", "tree",
           r"(\.wr_en_i   \(srp_tx_host_w\),\n.*\n    \.wr_data_i \()host_wdata_i\)",
           r"\1{host_wdata_i[15:0], host_wdata_i[31:16]})", 1, ("W",)),
    Defect("a transmit ring takes a write with a strobe missing", "tree",
           r"(assign srp_tx_host_w = )wr_w", r"\1host_req_i && host_we_i", 1, ("W",)),
    Defect("a read of a transmit ring's word writes it", "tree",
           r"(assign srp_tx_host_w = )wr_w", r"\1(wr_w || rd_w)", 1, ("W",)),
    Defect("a read of a transmit ring's word clears FILTER_EN", "tree",
           r"if \(wr_hit_r\[\d+\]\) filter_en_r <=",
           r"if (rd_w && off_w == AW2_C'(32'h5028)) filter_en_r <= '0; else \g<0>", 1, ("L7",)),
    Defect("a read of NOW_MS takes the grandmaster's snapshot too", "tree",
           r"if \(rd_q_r && (rd_off_w == AW2_C'\(MBX_IF_BASE_C \+ i \* MBX_IF_STRIDE_C \+ MBX_IF_REG_GM_LO_C\))\)",
           r"if (rd_q_r && (\1 || rd_off_w == AW2_C'(MBX_REG_NOW_MS_C)))", 1, ("G",)),
    Defect("the first interface's GM_LO takes the snapshot of every interface", "two-interfaces",
           r"(if \(rd_q_r && rd_off_w == AW2_C'\(MBX_IF_BASE_C) \+ i \* MBX_IF_STRIDE_C", r"\1", 1, ("G",)),
    Defect("GM_HI gives the grandmaster of now", "tree",
           r"32'\(gm_hi_snap_r\[0\]\)", "32'(evt_i[0].gm_id[63:32])", 1, ("G",)),
    Defect("FILTER_EN takes a write with a strobe missing", "tree",
           WRITE_GATE, also_written("host_req_i && host_we_i", "REG", "FILTER_EN"), 1, ("L7",)),
    Defect("a commit takes a write with a strobe missing", "tree",
           WRITE_GATE, also_written("host_req_i && host_we_i", "FACE_REG", "F_COMMIT"), 1, ("L7",)),
    Defect("the timer's command takes a write with a strobe missing", "tree",
           WRITE_GATE, also_written("host_req_i && host_we_i", "REG", "TMR_CMD"), 1, ("L7",)),
    Defect("a write of IRQ_ENABLE also clears ERR", "tree",
           r"(wr_hit_w\[\d+\] = off_w == AW2_C'\(MBX_REG_IRQ_STATUS_C\))",
           r"\1 || off_w == AW2_C'(MBX_REG_IRQ_ENABLE_C)", 1, ("L5", "L7")),
    Defect("a write of MAAP_COUNT also gives a timer's command", "tree",
           r"(wr_hit_w\[\d+\] = off_w == AW2_C'\(MBX_REG_TMR_CMD_C\))",
           r"\1 || off_w == AW2_C'(MBX_REG_MAAP_COUNT_C)", 1, ("L7",)),
    Defect("the write side answers for the sinks that the image has not", "two-and-two",
           r"(&& \(pub_sink_w \? \(entry < AW2_C'\()SINKS_P", r"\1MBX_N_PUB_SINKS_C", 1, ("W", "L7")),
    Defect("the read side answers for the sources that the image has not", "one-and-two",
           r"(rd_face_area_w == 2'd1 && entry < AW2_C'\()SOURCES_P", r"\1MBX_N_PUB_SOURCES_C", 1, ("R", "S", "L7")),
    Defect("the last sink that the image has is a hole", "nine-and-nine",
           r"(entry < AW2_C'\(SINKS_P)\)", r"\1 - 1)", 4, ("W", "R", "S", "L1", "L2", "L4", "L7", "P", "Z")),
    Defect("the sources are counted by the sinks", "two-interfaces-five-and-three",
           r"src_entry < AW2_C'\(SOURCES_P\)", "src_entry < AW2_C'(SINKS_P)", 2,
           ("W", "R", "S", "L1", "L2", "L4", "L7", "P", "Z")),
    Defect("the image's talkers are counted by its sources", "one-and-two",
           r"\(SINKS_P < MBX_N_BOUND_C\) \? SINKS_P", "(SOURCES_P < MBX_N_BOUND_C) ? SOURCES_P", 1,
           ("W", "R", "S", "L1", "L2", "L4", "L7", "P", "Z")),
    Defect("with one sink its entry is not compared", "one-and-one",
           r"entry < AW2_C'\(SINKS_P\)", "entry < AW2_C'(SINKS_P > 1 ? SINKS_P : MBX_N_PUB_SINKS_C)", 4,
           ("W", "R", "S", "L7")),
    Defect("the bench leaves the window's last word out", "tree",
           r"for \(unsigned word = 0; word < WORDS; \+\+word\)", "for (unsigned word = 0; word + 1 < WORDS; ++word)", 3,
           faults=one_word_missing),
    Defect("the bench looks at an answer only when one is due", "tree",
           r"answers_\.attempt\(edges_\+\+\);\n        answers_",
           "if (due || !top_->rst_n) answers_.attempt(edges_++);\n        if (due || !top_->rst_n) answers_", 1,
           faults=clocks_not_compared),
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


def read_rings(contract: Contract) -> list[tuple[str, int, int]]:
    """The rings whose memory a host's read takes a word from, each with the name of its instance, its base and size."""
    return [("evt_ring", contract.evt_base, contract.evt_words),
            *((f"{c.name}_rx", c.rx_base, c.rx_words) for c in contract.channels)]


def ring_words(contract: Contract) -> dict[int, tuple[int, int]]:
    """Offset -> (ring, word) for every word that a host's read takes from a ring's memory."""
    return {base + 4 * word: (n, word)
            for n, (_, base, words) in enumerate(read_rings(contract)) for word in range(words)}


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
    """What decode_main.cpp reads at the write port of each transmit ring's memory and at the read port of the others.

    It also fills the memories that the host reads.
    """
    def signal(ring: str, name: str) -> str:
        """A signal inside a ring as Verilator names it."""
        return f"root->KL_mbx__DOT__u_{ring}__DOT__{name}"

    def cases_of(rings: list[str], line: str) -> list[str]:
        """The body of a function that has one line for each of these rings."""
        return ["    switch (ring) {", *(f"        case {n}: {line.format(ring=ring)}" for n, ring in enumerate(rings))]

    written = [f"{c.name}_tx" for c in contract.channels]
    read = [name for name, *_ in read_rings(contract)]
    sizes = ", ".join(f"{words}u" for *_, words in read_rings(contract))
    write_port = ", ".join((signal("{ring}", "wr_en_i") + " != 0", signal("{ring}", "wr_addr_i"),
                            signal("{ring}", "wr_data_i")))
    read_port = ", ".join((signal("{ring}", "rd_en_i") + " != 0", signal("{ring}", "rd_addr_i"), "0u"))
    return [f"constexpr int CHANNELS = {len(written)};", f"constexpr int READ_RINGS = {len(read)};",
            f"constexpr unsigned READ_RING_WORDS[] = {{{sizes}}};",
            "struct RingPort {", "    bool enable;", "    unsigned word;", "    std::uint32_t data;   // of a write",
            "};",
            "template <class Root>", "RingPort ring_write(const Root* root, int ring) {",
            *cases_of(written, "return {{" + write_port + "}};"), "        default: return {};", "    }", "}",
            "template <class Root>", "RingPort ring_read(const Root* root, int ring) {",
            *cases_of(read, "return {{" + read_port + "}};"), "        default: return {};", "    }", "}",
            "template <class Root>", "void ring_fill(Root* root, int ring, unsigned word, std::uint32_t value) {",
            *cases_of(read, signal("{ring}", "mem_r") + "[word] = value; return;"), "        default: return;", "    }",
            "}"]


def grandmaster_table(contract: Contract) -> list[str]:
    """Where decode_main.cpp finds each interface's identity registers, and the identity on the event port."""
    members = next(members for name, _, members in side_types(contract) if name == "mbx_evt_sys_t")
    lsb, bits_of_one = {}, 0
    for member in reversed(members):     # the last field of a packed struct has the lowest bits
        lsb[member.name] = bits_of_one
        bits_of_one += member.bits
    at = {reg.name: reg.offset for reg in contract.if_registers}
    rows = []
    for i in range(contract.interfaces):
        base = contract.if_base + i * contract.if_stride
        offsets = [f"{base + at[name]:#x}u" for name in ("GM_LO", "GM_HI", "DOMAIN")]
        places = [f"{i * bits_of_one + lsb[name]}u" for name in ("gm_id", "gptp_domain")]
        rows.append("    {" + ", ".join(offsets + places) + "},")
    domain = next(member.bits for member in members if member.name == "gptp_domain")
    return ["struct Grandmaster {", "    unsigned gm_lo, gm_hi, domain;        // the offsets of its registers",
            "    unsigned identity_lsb, domain_lsb;    // its fields' places on the event port", "};",
            f"constexpr unsigned INTERFACES = {contract.interfaces}u;", f"constexpr unsigned DOMAIN_BITS = {domain}u;",
            "constexpr Grandmaster GRANDMASTER[INTERFACES] = {", *rows, "};"]


def access_table(contract: Contract) -> list[str]:
    """What access_checks.hpp reads: the stored registers, each GO with its BUSY, the interrupt and the MAAP range."""
    named = {r.name: r for r in contract.registers}
    status, timer = named["IRQ_STATUS"], named["TMR_CMD"]
    commits = commits_of(contract)
    stored = stored_words(contract)
    maap = contract.ch_base + contract.ch_stride * [c.name for c in contract.channels].index("maap")
    rx_pass = maap + next(r.offset for r in contract.ch_registers if r.name == "RX_PASS")
    doorbells = {named["EVT_TAIL"].offset}
    doorbells |= {contract.ch_base + c * contract.ch_stride + reg.offset for c in range(len(contract.channels))
                  for reg in contract.ch_registers if reg.name in ("RX_TAIL", "TX_HEAD")}
    return ["struct Stored {", "    unsigned offset, mask;", "    bool doorbell;   // a ring's tail or head", "};",
            f"constexpr unsigned STORED_WORDS = {len(stored)}u;", "constexpr Stored STORED[STORED_WORDS] = {",
            *(f"    {{{offset:#x}u, {mask:#x}u, {str(offset in doorbells).lower()}}},"
              for offset, mask in stored.items()), "};",
            "struct Commit {", "    unsigned go, go_bit, status, busy_bit;", "};",
            f"constexpr Commit COMMITS[{len(commits)}] = {{",
            *("    {" + ", ".join(f"{v:#x}u" for v in c) + "}," for c in commits), "};",
            f"constexpr unsigned ACTING[] = {{{', '.join(f'{offset:#x}u' for offset in acting_words(contract))}}};",
            *(f"constexpr unsigned {name} = {named[name].offset:#x}u;"
              for name in ("ID", "IRQ_STATUS", "IRQ_ENABLE", "TMR_CMD", "EVT_HEAD", "EVT_TAIL", "BUS_ERR", "FILTER_EN",
                           "MAAP_BASE_LO", "MAAP_BASE_HI", "MAAP_COUNT")),
            f"constexpr unsigned MAAP_RX_PASS = {rx_pass:#x}u;",
            f"constexpr unsigned ARM_TIMER_0 = {1 << next(f.lsb for f in timer.fields if f.name == 'OP'):#x}u;",
            f"constexpr unsigned ALL_OPEN = {bits(named['FILTER_EN']):#x}u;",
            f"constexpr unsigned ERR_BIT = {bits(status, 'ERR'):#x}u;",
            f"constexpr unsigned EVT_BIT = {bits(status, 'EVT'):#x}u;"]


def cases(contract: Contract, terms: int) -> dict[str, int]:
    """How many different cases each check has with this contract. L8 has one a clock, so for it this is the least."""
    words, stored, commits = contract.window_bytes // 4, len(stored_words(contract)), len(commits_of(contract))
    readable = len(readable_words(contract))
    empty = words - readable - len(ring_words(contract))
    count = {"W": words, "R": words, "S": words * terms,
             "G": 2 * words,                       # a read and a write of every word
             "L1": 2 * stored,                     # two patterns
             "L2": 3 * stored,                     # in a rising run, in a falling one, and twice in a row
             "L3": 3 * commits + 4,                # taken, refused, behind a refused one; ERR and EVT, set and cleared
             "L4": 5 * (stored + commits + 1),     # five clocks; the one more is a refused write
             "L5": 5,                              # up and down by the cause, up again, down and up by the enable
             "L6": 2 * 13,                         # the range given or taken away, in thirteen clocks
             # with zeros or ones held, and zeros or ones written: every word written, the stored ones in two orders;
             # every readable register looked at once, the stored ones four times more, and the others once more after
             # writes to the stored ones; every word without a register read, and every register looked at after a
             # read of every word; then, with zeros or ones held, writes with each of the fifteen sets of strobes
             # that are not all four, looked at in the stored registers, each BUSY, EVT_HEAD and BUS_ERR
             "L7": 2 * 2 * (words + stored + readable + 4 * stored + (readable - stored) + empty + readable)
                   + 2 * 15 * (stored + commits + 2),
             "P": stored * (stored - 1),             # each ordered pair
             "Z": stored}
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
    assert not set(rings) & set(written), "a word of two rings"
    rows = []
    for offset in range(0, contract.window_bytes, 4):
        block, area, interface, entry, reg = named.get(offset, ("NONE", "REGISTERS", 0, 0, 0))
        (ring_read, word_read), (ring_written, word_written) = (of.get(offset, (-1, 0)) for of in (rings, written))
        rows.append(f"    {{{block}, {area}, {interface}, {entry}, {reg}, {select.get(offset, -1)}, "
                    f"{str(offset in select).lower()}, {ring_read}, {ring_written}, {word_read + word_written}}},")
    names = ",\n".join(f'    "select {k} ({name})"' for k, name in enumerate(terms))
    return "\n".join([
        "// Generated by decode_check.py from the contract; not tracked.", "#pragma once", "", "#include <cstdint>", "",
        "enum Block : unsigned { NONE, BOUND, PUBLICATION, FACE };",
        "enum Area : unsigned { REGISTERS, SOURCE, SINK };",
        "struct Named {", "    unsigned block, area, interface, entry, reg;",
        "    int term;        // the read select, -1 for none",
        "    bool readable;   // the contract has a register here that a host may read",
        "    int read;        // the ring that a host's read takes a word from: 0 the event ring, 1 + c channel c's"
        " receive ring, -1 none",
        "    int written;     // the channel whose transmit ring a write of the host goes to, -1 for none",
        "    unsigned word;   // and the word of that ring", "};",
        f"constexpr unsigned WORDS = {len(rows)}u;", f"constexpr unsigned TERMS = {len(terms)}u;",
        "constexpr Named NAMED[WORDS] = {", *rows, "};",
        f"constexpr const char* TERM_NAMES[TERMS] = {{\n{names}}};",
        *access_table(contract), *ring_ports(contract), *grandmaster_table(contract), ""])


@dataclass(frozen=True)
class Run:
    """One build: the contract, its KL_mbx.sv, the names of the read selects in it, and the bench's main file.

    `image` is the contract as the image has it, where it has fewer entries.
    """

    contract: Contract
    text: str
    terms: list[str]
    bench: str
    image: Contract | None = None

    @property
    def held(self) -> Contract:
        """What the built mailbox must answer for."""
        return self.image or self.contract


def build_and_run(run: Run, out: Path, command: list[str], runtime: Path | None = None) -> tuple[int, str]:
    """One KL_mbx.sv built alone and swept: the bench's exit code and its output (-1 when it does not build).

    `runtime` is a finished build. Verilator's own library is the same in every build, so its objects come from there,
    and make is told with -o that they are not to be made again. The mailbox and the bench are always compiled.
    """
    (out / "obj").mkdir(parents=True, exist_ok=True)
    taken = []
    for library in sorted(runtime.glob("verilated*.o")) if runtime else []:
        shutil.copy2(library, out / "obj")
        taken += ["-MAKEFLAGS", f"-o {library.name}"]
    (out / "KL_mbx_pkg.sv").write_text(emit_sv_package(run.contract), encoding="utf-8")
    (out / "KL_mbx.sv").write_text(run.text, encoding="utf-8")
    (out / "decode_table.hpp").write_text(table(run.held, run.terms), encoding="utf-8")
    (out / BENCH.name).write_text(run.bench, encoding="utf-8")
    sources = [out / "KL_mbx_pkg.sv", *(RTL / leaf for leaf in LEAVES), out / "KL_mbx.sv", out / BENCH.name]
    entries = [f"-GSOURCES_P={run.image.pub_sources}", f"-GSINKS_P={run.image.pub_sinks}"] if run.image else []
    build = subprocess.run([*command, *taken, *entries, "-CFLAGS", f"-I{out} -I{HERE}", "--Mdir", str(out / "obj"),
                            *map(str, sources), "-o", "Vdecode"], capture_output=True, text=True, check=False)
    if build.returncode:
        return -1, build.stdout + build.stderr
    done = subprocess.run([str(out / "obj" / "Vdecode")], capture_output=True, text=True, check=False)
    return done.returncode, done.stdout + done.stderr


def judged(code: int, output: str, wanted: dict[str, int]) -> tuple[list[str], tuple[str, ...]]:
    """What is wrong with the record itself, and the checks that failed.

    A record without a fault has every check once, in order. Each tried as many cases as `wanted` says and compared
    something in each. L8 compared once at each of the clocks that the bench counted apart from it, and these are at
    least as many as wanted. Each verdict fits its count of wrong ones, and the exit code fits the verdicts.
    """
    lines = re.findall(r"^\[(PASS|FAIL)\] (\w+) .*: (\d+) cases, (\d+) comparisons, (\d+) wrong$", output, re.MULTILINE)
    clocks = re.findall(r"^clocks: (\d+)$", output, re.MULTILINE)
    if tuple(name for _, name, *_ in lines) != CHECKS or len(clocks) != 1:
        return ["not every check and the clocks once, in order"], ()
    faults = []
    for verdict, name, *numbers in lines:
        tried, compared, wrong = map(int, numbers)
        if name != "L8" and tried != wanted[name]:
            faults.append(f"{name}: {tried} of {wanted[name]} cases")
        if name == "L8" and not tried == compared == int(clocks[0]):
            faults.append("L8: not every clock is compared")
        if name == "L8" and int(clocks[0]) < wanted[name]:
            faults.append("L8: fewer clocks than the other checks have cases")
        if compared < tried:
            faults.append(f"{name}: more cases than comparisons")
        if wrong > compared or (verdict == "FAIL") != (wrong > 0):
            faults.append(f"{name}: the verdict does not fit the count")
    failed = tuple(name for verdict, name, *_ in lines if verdict == "FAIL")
    if code != (1 if failed else 0):
        faults.append("the exit code does not fit the verdicts")
    return faults, failed


def short_records_refused() -> bool:
    """Whether a whole record has no fault, and each that is short or at odds with itself has the one it should."""
    def line(verdict: str, name: str, *numbers: int) -> str:
        """One line of the program's record."""
        return "[{}] {} a check: {} cases, {} comparisons, {} wrong".format(verdict, name, *numbers)

    wanted = dict.fromkeys(CHECKS, 7)
    checks = [line("PASS", name, 7, 9, 0) for name in CHECKS[:-1]]
    eighth, clocks = line("PASS", "L8", 9, 9, 0), "clocks: 9"
    whole = [*checks, eighth, clocks]
    order = "not every check and the clocks once, in order"
    records = {
        "nothing": (0, [], [order]),
        "the last check missing": (0, [*checks, clocks], [order]),
        "a check twice": (0, [whole[0], *whole], [order]),
        "no count of the clocks": (0, whole[:-1], [order]),
        "one case too few": (0, [line("PASS", "W", 6, 9, 0), *whole[1:]], ["W: 6 of 7 cases"]),
        "one case too many": (0, [line("PASS", "W", 8, 9, 0), *whole[1:]], ["W: 8 of 7 cases"]),
        "a clock that L8 skips": (0, [*checks, line("PASS", "L8", 8, 8, 0), clocks],
                                  ["L8: not every clock is compared"]),
        "a clock that L8 has without a comparison": (
            0, [*checks, line("PASS", "L8", 9, 8, 0), clocks],
            ["L8: not every clock is compared", "L8: more cases than comparisons"]),
        "too few clocks": (0, [*checks, line("PASS", "L8", 6, 6, 0), "clocks: 6"],
                           ["L8: fewer clocks than the other checks have cases"]),
        "a case without a comparison": (0, [line("PASS", "W", 7, 6, 0), *whole[1:]],
                                        ["W: more cases than comparisons"]),
        "a pass with a wrong one": (0, [line("PASS", "W", 7, 9, 1), *whole[1:]],
                                    ["W: the verdict does not fit the count"]),
        "a failure with none": (1, [line("FAIL", "W", 7, 9, 0), *whole[1:]], ["W: the verdict does not fit the count"]),
        "no failure, and the exit code of one": (1, whole, ["the exit code does not fit the verdicts"]),
        "a failure, and the exit code of none": (0, [line("FAIL", "W", 7, 9, 1), *whole[1:]],
                                                 ["the exit code does not fit the verdicts"]),
    }
    wrong = []
    for what, (code, lines, faults) in records.items():
        got = judged(code, "\n".join(lines), wanted)[0]
        if got != faults:
            wrong.append(f"{what}: {got}")
        else:
            print(f"[CASE] decode record: {what}")
    if judged(0, "\n".join(whole), wanted) != ([], ()):
        wrong.append("a whole record refused")
    else:
        print("[CASE] decode record: whole passing")
    if judged(1, "\n".join([line("FAIL", "W", 7, 9, 2), *whole[1:]]), wanted) != ([], ("W",)):
        wrong.append("a whole record of a failure refused")
    else:
        print("[CASE] decode record: whole failing")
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


def complete(built: Iterable[str]) -> None:
    """Refuse to start without all the contracts, all the planted defects, and one defect at least for each check."""
    caught = {name for defect in DEFECTS for name in defect.checks}
    if tuple(built) != (*CONTRACTS, *IMAGES) or len(DEFECTS) + len(LIST_DEFECTS) != PLANTS or caught != set(CHECKS):
        raise SystemExit(f"decode_check: not the contracts and images {', '.join((*CONTRACTS, *IMAGES))}, "
                         f"or not {PLANTS} planted defects, or a check without one")


def part(text: str) -> tuple[int, int]:
    """INDEX/TOTAL as two numbers: INDEX below TOTAL, and TOTAL no more than the contracts, which are the first runs:
    so the first run of each part is an unchanged build, whose simulator runtime the other builds of the part use."""
    index, total = map(int, text.split("/"))
    if not 0 <= index < total <= len(CONTRACTS):
        raise ValueError(text)
    return index, total


def main() -> int:
    """Every contract, then every planted defect if asked; or one part of these runs."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument("--out", type=Path, required=True, help="the build directory")
    parser.add_argument("--selftest", action="store_true", help="also plant the defects")
    parser.add_argument("--jobs", type=int, default=2, help="builds at once")
    parser.add_argument("--part", type=part, default=(0, 1), metavar="INDEX/TOTAL",
                        help="every TOTAL-th run from INDEX on; part 0 also tries the short records")
    args = parser.parse_args()
    command = subprocess.run(["make", "-s", "--no-print-directory", "-C", str(HERE), "print-decode-vflags"],
                             capture_output=True, text=True, check=True).stdout.split("\n")[:-1]
    built = {name: emitted(contract) for name, contract in contracts().items()}
    built |= {name: dataclasses.replace(built[contract], image=with_entries(built[contract].contract, *entries))
              for name, (contract, *entries) in IMAGES.items()}
    complete(built)
    # (the build's folder, what is said of it, the build, the checks that must fail, the faults of its record)
    runs: list[tuple[str, str, Run, tuple[str, ...], list[str]]] = [(name, name, run, (), [])
                                                                   for name, run in built.items()]
    if args.selftest:
        for n, d in enumerate(DEFECTS):
            good = built[d.contract]
            change = {"bench": planted(d, good.bench)} if d.faults else {"text": planted(d, good.text)}
            runs.append((f"defect-{n}", f"planted in {d.contract}: {d.name}", dataclasses.replace(good, **change),
                         d.checks, d.faults(cases(good.held, len(good.terms))) if d.faults else []))
        runs += [(f"list-defect-{n}", f"planted in the generator, {contract}: {name}",
                  emitted(built[contract].contract, change), ("S",), [])
                 for n, (name, contract, change) in enumerate(LIST_DEFECTS)]
    index, total = args.part
    runs = runs[index::total]
    out = args.out.resolve()
    first = build_and_run(runs[0][2], out / runs[0][0], command)
    runtime = out / runs[0][0] / "obj"
    with ThreadPoolExecutor(args.jobs) as pool:
        results = [first, *pool.map(lambda r: build_and_run(r[2], out / r[0], command, runtime), runs[1:])]
    failures = 0 if not args.selftest or index or short_records_refused() else 1
    for (_folder, what, run, checks, faults), (code, output) in zip(runs, results):
        got, failed = judged(code, output, cases(run.held, len(run.terms)))
        good = code >= 0 and (got, failed) == (faults, checks)     # a build that fails proves nothing
        said = "; ".join([*got, f"failed: {', '.join(failed) or 'none'}"])
        if not good:
            said += f", wanted {'; '.join([*faults, ', '.join(checks) or 'none'])}"
        elif what in built:
            said = "the decode is the contract's"
        print(f"[{'PASS' if good else 'FAIL'}] {what}: {said}")
        if not good or what in built:
            print(output.rstrip())
        failures += not good
    print(f"decode_check: {len(runs)} run(s), {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
