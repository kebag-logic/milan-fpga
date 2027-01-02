# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Emit the register write of KL_mbx.sv: decoded once, at its request, and done in the next cycle (#1424).

Each register that a write acts on has one bit of ``wr_hit_r``. Its enable is that bit, so no path runs from the bus
through a decode to thousands of flip-flops. ``numbers`` gives the bits, and the blocks that hold the registers
(mailbox_skeleton.py, mailbox_face.py) take theirs from it. The bound talkers and the transmit rings are memories
that take a write in the cycle of its request; they are not in this list.
"""

from __future__ import annotations

from dataclasses import dataclass

import mailbox_face as face
from mailbox_model import Contract

AW = "AW2_C"


@dataclass(frozen=True)
class WriteTerm:
    """One select of the register write: the register's kind and name (MBX_<kind>_<name>_C is its offset), which
    interface or channel it is of, if each has a select of its own, and the decode."""

    kind: str
    name: str
    owner: str
    select: str


def write_terms(contract: Contract) -> list[WriteTerm]:
    """The registers that a write acts on, in the order of their selects. The selects of one register in every
    interface or channel are in a row."""
    terms = [WriteTerm("REG", r.name, "", f"off_w == {AW}'(MBX_REG_{r.name}_C)")
             for r in contract.registers if r.access != "ro"]
    for kind, registers, count, owner in (("CH", contract.ch_registers, len(contract.channels), "channel"),
                                          ("IFF", contract.iff_registers, contract.interfaces, "interface")):
        base = f"MBX_{kind}_BASE_C + {{}} * MBX_{kind}_STRIDE_C"
        terms += [WriteTerm(f"{kind}_REG", r.name, f" of {owner} {n}",
                            f"off_w == {AW}'({base.format(n)} + MBX_{kind}_REG_{r.name}_C)")
                  for r in registers if r.access != "ro" for n in range(count)]
    for kind, registers, area in (("PUB_REG", contract.pub_registers, "!pub_src_w && !pub_sink_w"),
                                  ("PUB_SRC_REG", contract.pub_source_registers, "pub_src_w"),
                                  ("PUB_SINK_REG", contract.pub_sink_registers, "pub_sink_w")):
        terms += [WriteTerm(kind, r.name, "", f"pub_at_w && {area} && pub_reg_w == {AW}'(MBX_{kind}_{r.name}_C)")
                  for r in registers]
    return terms + [WriteTerm(kind, name, "", select) for kind, name, select in face.written(contract)]


def numbers(contract: Contract) -> dict[tuple[str, str], int]:
    """Each written register's bit of wr_hit_r, by kind and name; the first of them if it has one in every interface
    or channel."""
    first: dict[tuple[str, str], int] = {}
    for k, t in enumerate(write_terms(contract)):
        first.setdefault((t.kind, t.name), k)
    return first


def block(contract: Contract) -> list[str]:
    """The decode of a write and the registers that hold it for the next cycle."""
    terms = write_terms(contract)
    return ["  // ---- the register write: decoded at its request, done in the next cycle ----------",
            "  // A timing cut (#1424): a register's enable is its bit of wr_hit_r, so no path",
            "  // runs from the bus to it. The write is done in the cycle of its ACK. A read",
            "  // asked for in that cycle is decoded one later, so it gives the new value.",
            f"  localparam int unsigned WR_TERMS_C = {len(terms)};   //! the registers a write acts on",
            "  logic [WR_TERMS_C-1:0] wr_hit_w;       //! the offset names register k: one-hot, none for a hole",
            "  logic [WR_TERMS_C-1:0] wr_hit_r;       //! register k is written in this cycle",
            "  logic                  wr_refused_r;   //! a write with a partial strobe is refused in this cycle",
            "  // The word goes to every entry, and the entries lie far apart on the chip, so the",
            "  // tool may drive them from copies of this register.",
            "  (* max_fanout = 32 *) logic [31:0] wr_data_r;  //! the word to write",
            "  logic [MBX_IF_W_C-1:0] wr_pub_if_r;    //! a publication register's interface",
            "  logic [PUB_SW_C-1:0]   wr_pub_s_r;     //! its source entry",
            "  logic [PUB_KW_C-1:0]   wr_pub_k_r;     //! its sink entry",
            "  logic [MBX_IF_W_C-1:0] wr_face_if_r;   //! a face register's interface",
            "  logic [FACE_SW_C-1:0]  wr_face_s_r;    //! its source entry",
            "  logic [FACE_KW_C-1:0]  wr_face_k_r;    //! its sink entry",
            "  always_comb begin : write_decode",
            *(f"    wr_hit_w[{k}] = {t.select};   // {t.name}{t.owner}" for k, t in enumerate(terms)),
            "  end : write_decode",
            "  always_ff @(posedge clk_i) begin : write_request",
            "    wr_hit_r     <= (rst_n && wr_w) ? wr_hit_w : '0;",
            "    wr_refused_r <= rst_n && refused_w;",
            "    wr_data_r    <= host_wdata_i;",
            "    wr_pub_if_r  <= pub_if_w;",
            "    wr_pub_s_r   <= pub_s_w;",
            "    wr_pub_k_r   <= pub_k_w;",
            "    wr_face_if_r <= face_if_w;",
            "    wr_face_s_r  <= face_s_w;",
            "    wr_face_k_r  <= face_k_w;",
            "  end : write_request",
            ""]
