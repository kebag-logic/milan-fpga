# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Emit KL_mbx.sv, the fabric skeleton of the packet mailbox.

The skeleton is the part of the fabric the contract fixes: the port list, the
register decode (a storage register for every ``rw`` register, a pulse for
every ``wo`` register, a read for every readable one), the read multiplexer
and one ring instance per direction per channel. The read multiplexer decodes
a registered copy of the read's offset, never the bus (#870, a timing cut), so
the register window answers a read one cycle later than a ring or a write, and
it is the AND-OR of one-hot selects, one per register, which the generator
proves one-hot over the contract's address map (``check_read_onehot``) and
the cross-check finds in the tracked skeleton (``read_mux_findings``). The OR is
cut into four groups with an answer register each (``READ_GROUPS``, #1321).
The bound-talker registers are the exception: the skeleton decodes them and ``KL_mbx_rx`` holds them, in
distributed RAM beside the compare that reads them. The publication block is
decoded and held here, and leaves as one ``mbx_pub_t`` per interface, for the
datapath of the split placement. So is the face block (mailbox_face.py): the
settings, their commit and the request and answer windows. The leaves it instantiates
(``KL_mbx_ring``, ``KL_mbx_rx``, ``KL_mbx_tx``, ``KL_mbx_evt``) are written by
hand against ``KL_mbx_pkg`` and are the same for every contract.

A read-only field needs a fabric source. ``RO_SOURCES`` names the signal for
each one; a register added to the YAML with no source here is refused, so the
contract can never describe a field the skeleton silently reads as zero.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import mailbox_face as face
import mailbox_types
import mailbox_write
from mailbox_bases import by_difference, check_block_base, check_table_base, find_interface, in_table
from mailbox_emit import GENERATOR, SOURCE
from mailbox_model import Contract, ContractError, Register

#: Read-only global fields: register -> field -> SystemVerilog source.
RO_SOURCES = {
    "ID": {"MINOR": "MBX_VERSION_MINOR_C", "MAJOR": "MBX_VERSION_MAJOR_C", "MAGIC": "MBX_MAGIC_C"},
    "CAPS": {"N_CH": "MBX_N_CH_C", "N_IF": "MBX_N_IF_C", "N_TIMERS": "MBX_N_TIMERS_C",
             "EVT_WORDS_LOG2": "$clog2(MBX_EVT_WORDS_C)"},
    "IRQ_STATUS": {"RX": "rx_pending_w", "EVT": "evt_pending_w", "ERR": "err_r"},
    "NOW_MS": {"MS": "now_ms_r"},
    "LINK": {"UP": "link_up_w"},
    "EVT_HEAD": {"WORDS": "evt_head_w"},
    "BUS_ERR": {"COUNT": "bus_err_r"},
    "FILTER_MISMATCH": {"COUNT": "filter_mismatch_w"},
}

#: The interface filter registers the skeleton wires into KL_mbx_rx's own_mac_i:
#: register -> the MAC bits its one field carries, as (msb, lsb).
OWN_MAC_BITS = {"OWN_MAC_HI": (47, 32), "OWN_MAC_LO": (31, 0)}

#: The bound-talker registers KL_mbx_rx holds behind the skeleton's decode:
#: register -> the bits its one field carries, as (msb, lsb).
BOUND_BITS = {"BOUND_EID_HI": (63, 32), "BOUND_EID_LO": (31, 0), "BOUND_EN": (0, 0)}

#: The code KL_mbx_rx's bnd_reg_i gives each bound-talker register.
BOUND_CODE = {"BOUND_EID_LO": 0, "BOUND_EID_HI": 1, "BOUND_EN": 2}

#: The interface fields that carry one bit per talker source.
PUB_SOURCE_REGS = ("DA_GATE", "LICENCE", "TALKER_DECL")

#: Read-only interface fields; `{i}` is the interface index.
IF_SOURCES = {
    "GM_LO": {"ID": "evt_i[{i}].gm_id[31:0]"},
    "GM_HI": {"ID": "gm_hi_snap_r[{i}]"},
    "DOMAIN": {"NUMBER": "domain_snap_r[{i}]"},
}

#: Read-only channel fields; `{c}` is the channel id.
CH_SOURCES = {
    "RX_HEAD": {"WORDS": "rx_head_w[16*{c} +: 16]"},
    "TX_TAIL": {"WORDS": "tx_tail_w[16*{c} +: 16]"},
    "RX_DROP": {"COUNT": "rx_drop_w[16*{c} +: 16]"},
    "RATE_DROP": {"COUNT": "rate_drop_w[16*{c} +: 16]"},
    "TX_ERR": {"COUNT": "tx_err_w[16*{c} +: 16]"},
    "RX_PASS": {"COUNT": "rx_pass_w[16*{c} +: 16]"},
}

#: The rw1c fields a write of 1 clears; every other rw1c field is a level.
STICKY = {("IRQ_STATUS", "ERR"): "err_r"}

AW = "AW2_C"   # the byte-offset width localparam inside KL_mbx


def _place(reg: str, fld: str, src: str) -> str:
    """A source placed into its field of a 32-bit register."""
    return f"mbx_place_f(32'({src}), MBX_{reg}_{fld}_LSB_C, MBX_{reg}_{fld}_WIDTH_C)"


def _mask(reg: Register) -> str:
    """The union of a register's field masks, from the constants."""
    return " | ".join(f"mbx_place_f(32'hFFFF_FFFF, MBX_{reg.name}_{f.name}_LSB_C, MBX_{reg.name}_{f.name}_WIDTH_C)"
                      for f in reg.fields)


def _bits(reg: Register) -> int:
    """The register's width up to its highest field bit: what storage of it keeps."""
    return max(f.lsb + f.width for f in reg.fields)


def _sources(reg: Register, table: dict[str, dict[str, str]], fmt: dict[str, int]) -> str:
    """The read value of a read-only register, every field from its source."""
    srcs = table.get(reg.name)
    if srcs is None or set(srcs) != {f.name for f in reg.fields}:
        raise ContractError(f"register {reg.name}: the skeleton has no fabric source for every field")
    return " | ".join(_place(reg.name, f.name, srcs[f.name].format(**fmt)) for f in reg.fields)


def _banner() -> list[str]:
    """The file banner."""
    return [
        "// SPDX-FileCopyrightText: 2026 Kebag Logic",
        "// SPDX-License-Identifier: CERN-OHL-W-2.0",
        "//",
        f"// GENERATED by {GENERATOR} from {SOURCE}; DO NOT EDIT.",
        f"// Regenerate with: python3 {GENERATOR} --write",
        "//---------------------------------------------------------------------------//",
        "//  File        : KL_mbx.sv",
        "//  Project     : Milan FPGA Platform (packet mailbox, #665 lane F0)",
        "//",
        "//  Description : The fabric skeleton of the packet mailbox: the host",
        "//                window (registers, receive rings and the event ring to read,",
        "//                transmit rings to write), the ingress filter feeding the RX",
        "//                rings, the TX merge draining the transmit rings, the fabric",
        "//                timers and the event poster, and the one interrupt.",
        "//                Reachable only behind the SoC's default-off mailbox",
        "//                switch; the default build never elaborates it.",
        "//",
        "//                The one decision that matters: the host port answers a",
        "//                write, and a read of a receive ring or the event ring, one",
        "//                cycle after the request, and a read of any register two:",
        "//                the read multiplexer decodes a registered copy of the",
        "//                offset, never the bus (#870, a timing cut; Wishbone B4",
        "//                lets ACK come any cycle later). A bus adapter (KL_mbx_wb,",
        "//                KL_mbx_axil) holds one request in flight until its",
        "//                answer and adds nothing to the contract. A write without",
        "//                all four byte strobes is refused and counted in BUS_ERR.",
        "//---------------------------------------------------------------------------//",
        "",
        "`default_nettype none",
        "",
    ]


def _ports() -> list[str]:
    """The module header and port list."""
    return [
        "module KL_mbx",
        "  import KL_mbx_pkg::*;",
        "#(",
        "  parameter int unsigned SOURCES_P = MBX_N_PUB_SOURCES_C,  "
        "//! source entries the image has: its talker streams, the clock stream included",
        "  parameter int unsigned SINKS_P = MBX_N_PUB_SINKS_C  "
        "//! sink entries the image has: its listener streams, the clock stream included",
        ") (",
        "  input  wire                          clk_i,          //! the mailbox clock: host port and fabric side",
        "  input  wire                          rst_n,          //! synchronous active-low reset",
        "",
        "  input  wire                          host_req_i,     //! a host access this cycle, none until its answer",
        "  input  wire                          host_we_i,      //! the access is a write",
        "  input  wire  [MBX_ADDR_W_C-1:0]      host_addr_i,    "
        "//! word address inside the window, read with host_req_i only",
        "  input  wire  [31:0]                  host_wdata_i,   //! write data",
        "  input  wire  [3:0]                   host_be_i,      //! byte strobes; a write without all four is refused",
        "  output logic                         host_ack_o,     "
        "//! the access completes: 1 cycle after host_req_i, 2 for a register read",
        "  output logic [31:0]                  host_rdata_o,   //! read data, valid with host_ack_o",
        "  output logic                         irq_o,          //! the interrupt: OR of IRQ_STATUS AND IRQ_ENABLE",
        "",
        "  input  wire                          ms_tick_p_i,    //! one-cycle pulse per millisecond (NOW_MS)",
        "",
        "  input  wire                          rx_valid_i,     //! ingress: a frame byte is offered",
        "  output logic                         rx_ready_o,     //! ingress: the byte is taken this cycle",
        "  input  wire  [7:0]                   rx_data_i,      //! ingress: the byte, wire order",
        "  input  wire                          rx_last_i,      //! ingress: the frame's last byte (no FCS)",
        "  input  wire  [MBX_IF_W_C-1:0]        rx_if_i,        //! ingress: interface, held for the frame",
        "",
        "  output logic                         tx_valid_o,     //! egress: a frame byte is offered",
        "  input  wire                          tx_ready_i,     //! egress: the byte is taken this cycle",
        "  output logic [7:0]                   tx_data_o,      //! egress: the byte, wire order",
        "  output logic                         tx_last_o,      //! egress: the frame's last byte",
        "  output logic [MBX_IF_W_C-1:0]        tx_if_o,        //! egress: interface, held for the frame",
        "  output logic [MBX_CH_W_C-1:0]        tx_ch_o,        //! egress: channel, held for the frame",
        "",
    ]


def _pub_ports() -> list[str]:
    """The publication block's output."""
    return ["  // the publication block, what the firmware owner publishes for the datapath",
            "  output mbx_pub_t [MBX_N_IF_C-1:0] pub_o,   //! the values last written, per interface"]


def _core() -> list[str]:
    """NOW_MS, the request decode and the signals the leaves drive."""
    return [
        "  localparam int unsigned AW2_C = MBX_ADDR_W_C + 2;   //! byte-offset width",
        "",
        "  // ---- the entries the image has -------------------------------------------------",
        "  // The contract gives each table its place and its limit, the parameters how many",
        "  // of its entries are built: the first ones. The others are holes: they read 0,",
        "  // take no write, and are 0 at pub_o and face_o.",
        "  localparam int unsigned BOUND_ENTRIES_C = (SINKS_P < MBX_N_BOUND_C) ? SINKS_P : MBX_N_BOUND_C;"
        "   //! bound-talker entries: one for each sink",
        "  if (SOURCES_P < 1 || SOURCES_P > MBX_N_PUB_SOURCES_C || SINKS_P < 1 || SINKS_P > MBX_N_PUB_SINKS_C)"
        " begin : g_bad_entries",
        "    $error(\"KL_mbx: %0d sources and %0d sinks are not 1 to %0d and 1 to %0d\",",
        "           SOURCES_P, SINKS_P, MBX_N_PUB_SOURCES_C, MBX_N_PUB_SINKS_C);",
        "  end : g_bad_entries",
        "",
        "  // ---- NOW_MS --------------------------------------------------------------",
        "  logic [31:0] now_ms_r;",
        "  always_ff @(posedge clk_i) begin : now_ms",
        "    if (!rst_n) now_ms_r <= '0;",
        "    else if (ms_tick_p_i) now_ms_r <= now_ms_r + 32'd1;",
        "  end : now_ms",
        "",
        "  // ---- the request -------------------------------------------------------------",
        f"  logic [{AW}-1:0] off_w;      //! byte offset of the access",
        "  logic             wr_w;       //! an accepted write",
        "  logic             rd_w;       //! a read",
        "  logic             refused_w;  //! a write refused for a partial strobe",
        "  assign off_w     = {host_addr_i, 2'b00};",
        "  assign wr_w      = host_req_i && host_we_i && (host_be_i == 4'hF);",
        "  assign rd_w      = host_req_i && !host_we_i;",
        "  assign refused_w = host_req_i && host_we_i && (host_be_i != 4'hF);",
        "",
        "  // ---- the register read: decoded a cycle after its request ------------------------",
        "  // A timing cut (#870): the read multiplexer and the bound-talker read-back",
        "  // decode a registered copy of the read's offset, never the bus, so a read of",
        "  // a register is answered two cycles after its request; a ring read and a",
        "  // write keep one.",
        "  logic             rd_q_r;     //! a register read was requested last cycle: the read multiplexer answers it",
        f"  logic [{AW}-1:0] rd_off_r;   //! that read's byte offset, registered at its request",
        f"  logic [{AW}-1:0] rd_off_w;   //! the offset the read multiplexer decodes: rd_off_r, never the bus",
        "  assign rd_off_w = rd_off_r;",
        "",
        "  // ---- what the leaves drive ------------------------------------------------------",
        "  logic [MBX_N_CH_C*16-1:0] rx_head_w;",
        "  logic [MBX_N_CH_C*16-1:0] rx_drop_w;",
        "  logic [MBX_N_CH_C*16-1:0] rate_drop_w;",
        "  logic [MBX_N_CH_C*16-1:0] rx_pass_w;",
        "  logic [MBX_N_CH_C*16-1:0] tx_tail_w;",
        "  logic [MBX_N_CH_C*16-1:0] tx_err_w;",
        "  logic [MBX_N_CH_C*16-1:0] rx_tail_w;",
        "  logic [MBX_N_CH_C*16-1:0] tx_head_w;",
        "  logic [15:0]              evt_head_w;",
        "  logic                     rx_err_p_w;",
        "  logic                     tx_err_p_w;",
        "  logic                     tmr_bad_p_w;",
        "  logic                     rxw_en_w;",
        "  logic [MBX_CH_W_C-1:0]    rxw_ch_w;",
        "  logic [MBX_RING_AW_C-1:0] rxw_addr_w;",
        "  logic [31:0]              rxw_data_w;",
        "  logic                     txr_en_w;",
        "  logic [MBX_CH_W_C-1:0]    txr_ch_w;",
        "  logic [MBX_RING_AW_C-1:0] txr_addr_w;",
        "  logic                     evw_en_w;",
        "  logic [$clog2(MBX_EVT_WORDS_C)-1:0] evw_addr_w;",
        "  logic [31:0]              evw_data_w;",
        "  logic [MBX_N_CH_C-1:0]    rx_pending_w;",
        "  logic                     evt_pending_w;",
        "  logic [15:0]              filter_mismatch_w;",
        "  logic [MBX_N_IF_C*48-1:0] own_mac_w;      //! OWN_MAC per interface, the filter's `own` destination",
        "  logic [31:0]              bnd_eid_w;      //! the BOUND_EID word last cycle's read names, as stored",
        "  logic                     bnd_eid_vld_w;  //! that word was written since the reset (else it reads 0)",
        "  logic                     bnd_en_w;       //! the BOUND_EN of the entry last cycle's read names",
        "",
    ]


#: The read side's decodes: the same windows decoded from the registered read
#: offset, each signal under this prefix (#870, the register read's timing cut).
READ = ("rd_off_w", "rd_")


def _bound_decode(contract: Contract, off: str = "off_w", pre: str = "") -> list[str]:
    """The bound-talker register an offset names: its interface, entry and
    register, the strides being powers of two. The write side decodes the
    request's offset; the read side (``READ``) the registered one, its signals
    under its prefix. mailbox_bases.py says why the two find a block differently."""
    named = " || ".join(f"in_entry == {AW}'(MBX_BND_REG_{name}_C)" for name in BOUND_CODE)
    whose = "the registered read offset" if pre else "the offset"
    out = ["  // ---- the bound-talker tables: decoded here, held by KL_mbx_rx -------------------",
           "  // The strides are powers of two, so an offset's interface and entry are",
           "  // its bit fields; a hole between the registers names none."] if not pre else [
           "  // ---- the bound-talker register the registered read offset names ----------------",
           "  // The base is a multiple of the interface stride too, so no base is subtracted:",
           "  // each interface is one value of the bits above its block."]
    if pre:
        local = "    logic             in_block;"
        place = [*find_interface(off, "BND", f"{pre}bnd_if_w", AW),
                 f"    in_entry    = {off} & {AW}'(MBX_BND_ENTRY_STRIDE_C - 1);",
                 f"    entry       = ({off} & {AW}'(MBX_BND_STRIDE_C - 1)) >> $clog2(MBX_BND_ENTRY_STRIDE_C);"]
        found = ["in_block"]
    else:
        local = f"    logic [{AW}-1:0] rel;"
        place = [f"    rel         = {off} - {AW}'(MBX_BND_BASE_C);",
                 f"    in_entry    = rel & {AW}'(MBX_BND_ENTRY_STRIDE_C - 1);",
                 f"    entry       = (rel & {AW}'(MBX_BND_STRIDE_C - 1)) >> $clog2(MBX_BND_ENTRY_STRIDE_C);",
                 "    bnd_if_w    = MBX_IF_W_C'(rel >> $clog2(MBX_BND_STRIDE_C));"]
        found = by_difference(off, "BND", AW)
    out += [f"  logic                  {pre}bnd_at_w;      //! {whose} names a bound-talker register",
            f"  logic [MBX_IF_W_C-1:0] {pre}bnd_if_w;      //! its interface",
            f"  logic [4:0]            {pre}bnd_entry_w;   //! its entry (bound_talkers is at most 32)",
            f"  logic [1:0]            {pre}bnd_reg_w;     //! 0 BOUND_EID_LO, 1 BOUND_EID_HI, 2 BOUND_EN",
            f"  always_comb begin : {pre}bound_decode",
            local,
            f"    logic [{AW}-1:0] in_entry;",
            f"    logic [{AW}-1:0] entry;",
            *place,
            f"    {pre}bnd_entry_w = 5'(entry);",
            f"    {pre}bnd_reg_w   = '0;"]
    for name, code in BOUND_CODE.items():
        if code:
            out.append(f"    if (in_entry == {AW}'(MBX_BND_REG_{name}_C)) {pre}bnd_reg_w = 2'd{code};")
    out += [f"    {pre}bnd_at_w    = {found[0]}",
            *(f"                  && {term}" for term in found[1:]),
            f"                  && entry < {AW}'(BOUND_ENTRIES_C)",
            f"                  && ({named});",
            f"  end : {pre}bound_decode",
            ""]
    return out


def _pub_decode(contract: Contract, off: str = "off_w", pre: str = "") -> list[str]:
    """The publication register an offset names: its interface, whether it is a
    source entry's or a sink entry's, the entry, and its offset inside the block
    or the entry, the strides being powers of two. The read side (``READ``)
    decodes the registered read offset under its prefix."""
    reg = f"{pre}pub_reg_w"
    regs = " || ".join(f"{reg} == {AW}'(MBX_PUB_REG_{r.name}_C)" for r in contract.pub_registers)
    srcs = " || ".join(f"{reg} == {AW}'(MBX_PUB_SRC_REG_{r.name}_C)" for r in contract.pub_source_registers)
    sinks = " || ".join(f"{reg} == {AW}'(MBX_PUB_SINK_REG_{r.name}_C)" for r in contract.pub_sink_registers)
    whose = "the registered read offset" if pre else "the offset"
    out = ["  // ---- the publication block: decoded and held here, read by the datapath -----------",
           "  // The strides are powers of two, so an offset's interface, source entry and",
           "  // sink entry are its bit fields; a hole between the registers names none.",
           "  localparam int unsigned PUB_SW_C = (SOURCES_P > 1) ? $clog2(SOURCES_P) : 1;"
           "   //! source index bits",
           "  localparam int unsigned PUB_KW_C = (SINKS_P > 1) ? $clog2(SINKS_P) : 1;"
           "   //! sink index bits"] if not pre else [
           "  // ---- the publication register the registered read offset names -----------------",
           "  // The base is a multiple of the interface stride too, and each entry table starts",
           "  // at a multiple of its size rounded up to a power of two, so no base is subtracted.",
           "  localparam int unsigned PUB_SRC_SPAN_C = 1 << $clog2(MBX_N_PUB_SOURCES_C * MBX_PUB_SRC_STRIDE_C);"
           "   //! bytes of the source table, rounded up to a power of two",
           "  localparam int unsigned PUB_SINK_SPAN_C = 1 << $clog2(MBX_N_PUB_SINKS_C * MBX_PUB_SINK_STRIDE_C);"
           "   //! bytes of the sink table, rounded up to a power of two"]
    if pre:
        local = ["    logic             in_block;", f"    logic [{AW}-1:0] in_if;"]
        place = [*find_interface(off, "PUB", f"{pre}pub_if_w", AW),
                 f"    in_if      = {off} & {AW}'(MBX_PUB_STRIDE_C - 1);",
                 f"    src_entry  = (in_if & {AW}'(PUB_SRC_SPAN_C - 1)) >> $clog2(MBX_PUB_SRC_STRIDE_C);",
                 f"    entry      = (in_if & {AW}'(PUB_SINK_SPAN_C - 1)) >> $clog2(MBX_PUB_SINK_STRIDE_C);"]
        sink, src = (in_table(f"MBX_PUB_{table}_BASE_C", f"PUB_{table}_SPAN_C", AW) for table in ("SINK", "SRC"))
        found, in_sinks, in_srcs = ["in_block"], "in_if", "in_if"
    else:
        local = [f"    logic [{AW}-1:0] {name};" for name in ("rel", "in_if", "in_srcs", "in_sinks")]
        place = [f"    rel        = {off} - {AW}'(MBX_PUB_BASE_C);",
                 f"    in_if      = rel & {AW}'(MBX_PUB_STRIDE_C - 1);",
                 f"    in_srcs    = in_if - {AW}'(MBX_PUB_SRC_BASE_C);",
                 f"    in_sinks   = in_if - {AW}'(MBX_PUB_SINK_BASE_C);",
                 "    src_entry  = in_srcs >> $clog2(MBX_PUB_SRC_STRIDE_C);",
                 "    entry      = in_sinks >> $clog2(MBX_PUB_SINK_STRIDE_C);",
                 "    pub_if_w   = MBX_IF_W_C'(rel >> $clog2(MBX_PUB_STRIDE_C));"]
        sink, src = (f"in_if >= {AW}'(MBX_PUB_{table}_BASE_C)" for table in ("SINK", "SRC"))
        found, in_sinks, in_srcs = by_difference(off, "PUB", AW), "in_sinks", "in_srcs"
    return out + [
            f"  logic                  {pre}pub_at_w;     //! {whose} names a publication register",
            f"  logic                  {pre}pub_src_w;    //! a source entry's register",
            f"  logic                  {pre}pub_sink_w;   //! a sink entry's register; neither: an interface register",
            f"  logic [MBX_IF_W_C-1:0] {pre}pub_if_w;     //! its interface",
            f"  logic [PUB_SW_C-1:0]   {pre}pub_s_w;      //! its source entry",
            f"  logic [PUB_KW_C-1:0]   {pre}pub_k_w;      //! its sink entry",
            f"  logic [{AW}-1:0]      {reg};    //! its offset inside the interface block or the entry",
            f"  always_comb begin : {pre}pub_decode",
            *local,
            f"    logic [{AW}-1:0] src_entry;",
            f"    logic [{AW}-1:0] entry;",
            *place,
            f"    {pre}pub_sink_w = {sink};",
            f"    {pre}pub_src_w  = !{pre}pub_sink_w && {src};",
            f"    {pre}pub_s_w    = PUB_SW_C'(src_entry);",
            f"    {pre}pub_k_w    = PUB_KW_C'(entry);",
            f"    {reg}  = {pre}pub_sink_w ? ({in_sinks} & {AW}'(MBX_PUB_SINK_STRIDE_C - 1))",
            f"               : {pre}pub_src_w ? ({in_srcs} & {AW}'(MBX_PUB_SRC_STRIDE_C - 1)) : in_if;",
            f"    {pre}pub_at_w   = {found[0]}",
            *(f"                 && {term}" for term in found[1:]),
            f"                 && ({pre}pub_sink_w ? (entry < {AW}'(SINKS_P) && ({sinks}))",
            f"                   : {pre}pub_src_w ? (src_entry < {AW}'(SOURCES_P) && ({srcs}))",
            f"                   : ({regs}));",
            f"  end : {pre}pub_decode",
            ""]


def _pub_block(contract: Contract) -> list[str]:
    """The publication registers: storage per interface, per source and per sink,
    the host writes, and the outputs the datapath reads."""
    out = ["  // ---- the publication registers: the firmware writes them, the datapath reads them ---"]
    for r in contract.pub_registers:
        out.append(f"  logic [{_bits(r) - 1}:0] pub_{r.name.lower()}_r [MBX_N_IF_C];   //! {r.name} per interface")
    for r in contract.pub_source_registers:
        out.append(f"  logic [{_bits(r) - 1}:0] pub_{r.name.lower()}_r [MBX_N_IF_C][SOURCES_P];"
                   f"   //! {r.name} per source")
    for r in contract.pub_sink_registers:
        out.append(f"  logic [{_bits(r) - 1}:0] pub_{r.name.lower()}_r [MBX_N_IF_C][SINKS_P];"
                   f"   //! {r.name} per sink")
    out += ["", "  always_ff @(posedge clk_i) begin : pub_write", "    if (!rst_n) begin",
            "      for (int i = 0; i < int'(MBX_N_IF_C); i++) begin"]
    out += [f"        pub_{r.name.lower()}_r[i] <= '0;" for r in contract.pub_registers]
    out.append("        for (int s = 0; s < int'(SOURCES_P); s++) begin")
    out += [f"          pub_{r.name.lower()}_r[i][s] <= '0;" for r in contract.pub_source_registers]
    out.append("        end")
    out.append("        for (int k = 0; k < int'(SINKS_P); k++) begin")
    out += [f"          pub_{r.name.lower()}_r[i][k] <= '0;" for r in contract.pub_sink_registers]
    out += ["        end", "      end", "    end else begin"]
    number = mailbox_write.numbers(contract)
    for registers, kind, entry in ((contract.pub_registers, "PUB_REG", ""),
                                   (contract.pub_source_registers, "PUB_SRC_REG", "[wr_pub_s_r]"),
                                   (contract.pub_sink_registers, "PUB_SINK_REG", "[wr_pub_k_r]")):
        for r in registers:
            out.append(f"      if (wr_hit_r[{number[kind, r.name]}])")
            out.append(f"        pub_{r.name.lower()}_r[wr_pub_if_r]{entry} <= {_bits(r)}'(wr_data_r & ({_mask(r)}));")
    out += ["    end", "  end : pub_write", "",
            "  always_comb begin : pub_out",
            "    pub_o = '0;",
            "    for (int i = 0; i < int'(MBX_N_IF_C); i++) begin"]
    out += [f"      {line}" for line in mailbox_types.assignments(contract, "mbx_pub_t", "pub_o[i]")]
    return out + ["    end", "  end : pub_out", ""]


def _storage(contract: Contract) -> list[str]:
    """Declarations of every register the host writes, and the sticky state."""
    number = mailbox_write.numbers(contract)
    out = ["  // ---- what the host writes -----------------------------------------------------"]
    for reg in contract.registers:
        if reg.access == "rw":
            out.append(f"  logic [31:0] {reg.name.lower()}_r;   //! {reg.name}")
        if reg.access == "wo":
            out.append(f"  logic        {reg.name.lower()}_p_w;   //! {reg.name} written this cycle")
    for reg in contract.ch_registers:
        if reg.access == "rw":
            out.append(f"  logic [15:0] {reg.name.lower()}_r [MBX_N_CH_C];   //! {reg.name} per channel")
    for reg in contract.iff_registers:
        if reg.access == "rw":
            out.append(f"  logic [{_bits(reg) - 1}:0] {reg.name.lower()}_r [MBX_N_IF_C];"
                       f"   //! {reg.name} per interface")
    out += [
        "  logic        err_r;                          //! IRQ_STATUS.ERR, sticky",
        "  logic [15:0] bus_err_r;                      //! BUS_ERR",
        "  logic [31:0] gm_hi_snap_r  [MBX_N_IF_C];     //! GM_HI, snapshot taken by a GM_LO read",
        "  logic [7:0]  domain_snap_r [MBX_N_IF_C];     //! DOMAIN, snapshot taken by a GM_LO read",
        "",
    ]
    for reg in contract.registers:
        if reg.access == "wo":
            out.append(f"  assign {reg.name.lower()}_p_w = wr_hit_r[{number['REG', reg.name]}];")
    out.append("")
    return out


def _write_block(contract: Contract) -> list[str]:
    """The always_ff that applies host writes, the sticky error and the snapshots."""
    number = mailbox_write.numbers(contract)
    rw = [r for r in contract.registers if r.access == "rw"]
    ch_rw = [r for r in contract.ch_registers if r.access == "rw"]
    iff_rw = [r for r in contract.iff_registers if r.access == "rw"]
    out = ["  always_ff @(posedge clk_i) begin : host_write", "    if (!rst_n) begin"]
    out += [f"      {r.name.lower()}_r <= '0;" for r in rw]
    out += ["      err_r     <= 1'b0;", "      bus_err_r <= '0;",
            "      for (int c = 0; c < int'(MBX_N_CH_C); c++) begin"]
    out += [f"        {r.name.lower()}_r[c] <= '0;" for r in ch_rw]
    out += ["      end", "      for (int i = 0; i < int'(MBX_N_IF_C); i++) begin",
            "        gm_hi_snap_r[i]  <= '0;", "        domain_snap_r[i] <= '0;"]
    out += [f"        {r.name.lower()}_r[i] <= '0;" for r in iff_rw]
    out += ["      end", "    end else begin"]
    for r in rw:
        out.append(f"      if (wr_hit_r[{number['REG', r.name]}]) {r.name.lower()}_r <= wr_data_r & ({_mask(r)});")
    out.append("      for (int c = 0; c < int'(MBX_N_CH_C); c++) begin")
    for r in ch_rw:
        out.append(f"        if (wr_hit_r[{number['CH_REG', r.name]} + c])"
                   f" {r.name.lower()}_r[c] <= 16'(wr_data_r & ({_mask(r)}));")
    out += ["      end",
            "      // a refusal or a drop sets ERR; a write of 1 clears it; a set wins",
            "      if (rx_err_p_w || tx_err_p_w || tmr_bad_p_w || wr_refused_r || face_refused_w) err_r <= 1'b1;"]
    for (reg, fld), sig in STICKY.items():
        out.append(f"      else if (wr_hit_r[{number['REG', reg]}]"
                   f" && mbx_field_f(wr_data_r, MBX_{reg}_{fld}_LSB_C, MBX_{reg}_{fld}_WIDTH_C) != 0)")
        out.append(f"        {sig} <= 1'b0;")
    out += ["      if ((wr_refused_r || tmr_bad_p_w || face_refused_w) && bus_err_r != 16'hFFFF) "
            "bus_err_r <= bus_err_r + 16'd1;",
            "      for (int i = 0; i < int'(MBX_N_IF_C); i++) begin",
            "        // taken the cycle the read multiplexer samples GM_LO, so the two halves are one identity",
            f"        if (rd_q_r && rd_off_w == {AW}'(MBX_IF_BASE_C + i * MBX_IF_STRIDE_C + MBX_IF_REG_GM_LO_C)) begin",
            "          gm_hi_snap_r[i]  <= evt_i[i].gm_id[63:32];",
            "          domain_snap_r[i] <= evt_i[i].gptp_domain;",
            "        end"]
    for r in iff_rw:
        out.append(f"        if (wr_hit_r[{number['IFF_REG', r.name]} + i])"
                   f" {r.name.lower()}_r[i] <= {_bits(r)}'(wr_data_r & ({_mask(r)}));")
    out += ["      end", "    end", "  end : host_write", ""]
    return out


#: The groups of the read multiplexer, each with an answer register of its own (#1321). They follow the places the
#: storage takes on the routed chip, because most of this path's delay is wire: the counters and channel words lie
#: beside the receive and transmit engines, the single registers of an interface's blocks beside the windows, and
#: each block's entry tables, thousands of flip-flops, in an area of their own. The bound talkers are a table too, but
#: KL_mbx_rx reads theirs from distributed RAM, one word at a time, so they go with the single registers.
READ_GROUPS = (
    "the global, interface and channel registers",
    "the bound talkers, and the publication and face registers outside an entry table",
    "the publication block's entry tables",
    "the face block's entry tables",
)
GLOBAL_GROUP, SINGLE_GROUP, PUB_ENTRY_GROUP, FACE_ENTRY_GROUP = range(len(READ_GROUPS))


@dataclass(frozen=True)
class ReadTerm:
    """One term of the register read multiplexer (#870): the register it reads,
    its select on the read side's decode, the word it answers, every byte
    offset the contract gives that register (one per interface, entry or
    channel), which is where its select is set, and its place in ``READ_GROUPS``."""

    label: str
    select: str
    value: str
    offsets: frozenset[int]
    group: int = GLOBAL_GROUP


def read_terms(contract: Contract) -> list[ReadTerm]:
    """The register read multiplexer's terms, in the order the skeleton numbers
    their selects: from storage or from each field's source, decoded from the
    registered read offset (``READ``), so no path runs from the bus to
    ``rd_group_r``. The bound-talker words are KL_mbx_rx's read-back of the
    read it registered at the same request."""
    off, pre = READ
    terms: list[ReadTerm] = []
    for reg in contract.registers:
        if reg.access == "wo":
            continue
        value = f"{reg.name.lower()}_r" if reg.access == "rw" else _sources(reg, RO_SOURCES, {})
        terms.append(ReadTerm(reg.name, f"{off} == {AW}'(MBX_REG_{reg.name}_C)", value, frozenset({reg.offset})))
    for i in range(contract.interfaces):
        for reg in contract.if_registers:
            base = f"MBX_IF_BASE_C + {i} * MBX_IF_STRIDE_C + MBX_IF_REG_{reg.name}_C"
            terms.append(ReadTerm(f"{reg.name} of interface {i}", f"{off} == {AW}'({base})",
                                  _sources(reg, IF_SOURCES, {'i': i}),
                                  frozenset({contract.if_base + i * contract.if_stride + reg.offset})))
        for reg in contract.iff_registers:
            if reg.access != "rw":
                raise ContractError(f"interface filter register {reg.name}: the skeleton stores rw registers only")
            base = f"MBX_IFF_BASE_C + {i} * MBX_IFF_STRIDE_C + MBX_IFF_REG_{reg.name}_C"
            terms.append(ReadTerm(f"{reg.name} of interface {i}", f"{off} == {AW}'({base})",
                                  f"32'({reg.name.lower()}_r[{i}])",
                                  frozenset({contract.iff_base + i * contract.iff_stride + reg.offset})))
    for reg in contract.bnd_registers:
        if reg.access != "rw":
            raise ContractError(f"bound-talker register {reg.name}: KL_mbx_rx holds rw registers only")

    def bound(names: tuple[str, ...]) -> frozenset[int]:
        """The offsets of the named registers in every entry of every interface's table."""
        return frozenset(contract.bnd_base + i * contract.bnd_stride + e * contract.bnd_entry_stride + r.offset
                         for i in range(contract.interfaces) for e in range(contract.bound_talkers)
                         for r in contract.bnd_registers if r.name in names)
    en = BOUND_CODE["BOUND_EN"]
    terms.append(ReadTerm("BOUND_EN", f"{pre}bnd_at_w && {pre}bnd_reg_w == 2'd{en}",
                          _place("BOUND_EN", "EN", "bnd_en_w"), bound(("BOUND_EN",)), SINGLE_GROUP))
    terms.append(ReadTerm("BOUND_EID_LO/BOUND_EID_HI",
                          f"{pre}bnd_at_w && {pre}bnd_reg_w != 2'd{en} && bnd_eid_vld_w", "bnd_eid_w",
                          bound(("BOUND_EID_LO", "BOUND_EID_HI")), SINGLE_GROUP))
    at, src, sink, reg_w = f"{pre}pub_at_w", f"{pre}pub_src_w", f"{pre}pub_sink_w", f"{pre}pub_reg_w"
    pif, ps, pk = f"{pre}pub_if_w", f"{pre}pub_s_w", f"{pre}pub_k_w"
    ifs = [contract.pub_base + i * contract.pub_stride for i in range(contract.interfaces)]

    def pub(rel: int, stride: int = 0, count: int = 1) -> frozenset[int]:
        """The offsets `rel` (and `count` entries `stride` apart) into every interface's block."""
        return frozenset(b + rel + e * stride for b in ifs for e in range(count))
    for reg in contract.pub_registers:
        terms.append(ReadTerm(reg.name, f"{at} && !{src} && !{sink} && {reg_w} == {AW}'(MBX_PUB_REG_{reg.name}_C)",
                              f"32'(pub_{reg.name.lower()}_r[{pif}])", pub(reg.offset), SINGLE_GROUP))
    for reg in contract.pub_source_registers:
        terms.append(ReadTerm(reg.name, f"{at} && {src} && {reg_w} == {AW}'(MBX_PUB_SRC_REG_{reg.name}_C)",
                              f"32'(pub_{reg.name.lower()}_r[{pif}][{ps}])",
                              pub(contract.pub_source_base + reg.offset, contract.pub_source_stride,
                                  contract.pub_sources), PUB_ENTRY_GROUP))
    for reg in contract.pub_sink_registers:
        terms.append(ReadTerm(reg.name, f"{at} && {sink} && {reg_w} == {AW}'(MBX_PUB_SINK_REG_{reg.name}_C)",
                              f"32'(pub_{reg.name.lower()}_r[{pif}][{pk}])",
                              pub(contract.pub_sink_base + reg.offset, contract.pub_sink_stride, contract.pub_sinks),
                              PUB_ENTRY_GROUP))
    terms += [ReadTerm(f"the face register {label}", select, value, offsets,
                       FACE_ENTRY_GROUP if in_table else SINGLE_GROUP)
              for label, select, value, offsets, in_table in face.read(contract, pre)]
    for c in range(len(contract.channels)):
        for reg in contract.ch_registers:
            base = f"MBX_CH_BASE_C + {c} * MBX_CH_STRIDE_C + MBX_CH_REG_{reg.name}_C"
            value = (_place(reg.name, reg.fields[0].name, f"{reg.name.lower()}_r[{c}]") if reg.access == "rw"
                     else _sources(reg, CH_SOURCES, {"c": c}))
            terms.append(ReadTerm(f"{reg.name} of channel {c}", f"{off} == {AW}'({base})", value,
                                  frozenset({contract.ch_base + c * contract.ch_stride + reg.offset})))
    return terms


def check_read_onehot(terms: list[ReadTerm]) -> None:
    """The read multiplexer ORs every term's word under its own select, which is
    a multiplexer only while at most one select is set: no byte offset may be
    one two terms read. The contract's address map is disjoint, so this holds,
    and a window laid over another is refused here, by name (#870)."""
    owner: dict[int, str] = {}
    for t in terms:
        for at in sorted(t.offsets):
            if at in owner:
                raise ContractError(f"the register read multiplexer ORs one-hot selects, but {owner[at]} and "
                                    f"{t.label} both select offset {at:#06x}")
            owner[at] = t.label


#: The read multiplexer's two statement forms in the skeleton: a select, and
#: one term of a group's OR (the first opens the assignment, the last closes it).
READ_SELECT = re.compile(r"^    rd_hit_w\[(\d+)\] = ([^?]+);   // (.+)$")
READ_TERM = re.compile(r"^    (?:rd_group_w\[(\d+)\] = |              \| )"
                       r"\(\{32\{rd_hit_w\[(\d+)\]\}\} & 32'\(([^?]+)\)\)(;?)$")


#: The word of an entry table's term: its block's storage, indexed by the interface and by the entry.
ENTRY_WORD = re.compile(r"\b(pub|face)_\w+_r\[\w+\]\[\w+_[sk]_w\]")
ENTRY_GROUPS = {"pub": PUB_ENTRY_GROUP, "face": FACE_ENTRY_GROUP}


def grouped_terms(terms: list[ReadTerm]) -> list[list[int]]:
    """The numbers of each group's terms, in order. Refused: a register of an entry table outside its table's group,
    and any other register in a table's group. It would read right, but its path would be long again. So is a group
    that is not there, whose words would be in no OR and read 0, and a group without a register."""
    for t in terms:
        table = ENTRY_WORD.search(t.value)
        places = {ENTRY_GROUPS[table[1]]} if table else {GLOBAL_GROUP, SINGLE_GROUP}
        if t.group not in places:
            raise ContractError(f"{t.label} is in group {t.group} of the register read multiplexer, "
                                f"where its place is {' or '.join(map(str, sorted(places)))}")
    groups = [[k for k, t in enumerate(terms) if t.group == g] for g in range(len(READ_GROUPS))]
    if not all(groups):
        raise ContractError("a group of the register read multiplexer has no register")
    return groups


def read_mux_findings(contract: Contract, text: str) -> list[str]:
    """A skeleton's register read multiplexer, as a reader finds it: every
    one-hot select of the contract once and in order, then the AND-OR of each
    group, every term's own word once, under its own select and in its own group, and nothing
    else in the block (no if, case or ?:, which would make it a priority chain
    again). A word in a wrong group still reads right, because the answer ORs
    the groups, so only this check can see it."""
    m = re.search(r"\n  always_comb begin : reg_read\n(.*?)\n  end : reg_read\n", text, re.S)
    if m is None:
        return ["skeleton: the register read multiplexer (always_comb reg_read) is missing"]
    terms = read_terms(contract)
    n = len(terms)
    lines = m[1].split("\n")
    selects = [s and s.groups() for s in (READ_SELECT.match(ln) for ln in lines[:n])]
    words = [t and t.groups() for t in (READ_TERM.match(ln) for ln in lines[n:])]
    # (the group a line opens, its term, the term's word, the mark that closes the group)
    expected = [(str(g) if k == group[0] else None, str(k), terms[k].value, ";" if k == group[-1] else "")
                for g, group in enumerate(grouped_terms(terms)) for k in group]
    every_once = sorted(int(word[1]) for word in words if word) == list(range(n))
    if (selects != [(str(k), t.select, t.label) for k, t in enumerate(terms)] or words != expected or not every_once):
        return [f"skeleton: the register read multiplexer is not the AND-OR of the contract's {n} one-hot selects "
                "(#870): each select once in order, then each term's own word once, under its own select and in "
                "its own group (#1321), and no priority construct"]
    return []


def _read_block(contract: Contract) -> list[str]:
    """The register read multiplexer: the AND-OR of one-hot selects (#870, a
    timing cut), proven one-hot over the contract's address map first, in the
    groups of ``READ_GROUPS`` (#1321, a timing cut)."""
    terms = read_terms(contract)
    check_read_onehot(terms)
    out = ["  // ---- the register read multiplexer: an AND-OR of one-hot selects ---------------",
           "  // Term k answers its word while rd_hit_w[k] is set. The address map is",
           "  // disjoint, which the generator proves term by term (no offset selects two",
           "  // terms), so at most one select is set and the OR of the selected words is",
           "  // the multiplexer, with no priority chain (#870, a timing cut). It decodes",
           "  // the registered read offset, so no path runs from the bus to rd_group_r;",
           "  // the bound-talker words are KL_mbx_rx's read-back of the read it",
           "  // registered at the same request. The OR is cut into groups by where their",
           "  // registers lie on the chip, each group with an answer register of its own",
           "  // (#1321, a timing cut); a group the offset does not name gives 0:",
           *(f"  //   {g}: {what}" for g, what in enumerate(READ_GROUPS)),
           f"  localparam int unsigned RD_TERMS_C = {len(terms)};   //! the read multiplexer's terms",
           f"  localparam int unsigned RD_GROUPS_C = {len(READ_GROUPS)};   //! the groups its OR is cut into",
           "  logic [RD_TERMS_C-1:0]        rd_hit_w;     //! term k's select: one-hot, none for a hole",
           "  logic [RD_GROUPS_C-1:0][31:0] rd_group_w;   //! a group's word: its register the read names, else 0",
           "  always_comb begin : reg_read"]
    out += [f"    rd_hit_w[{k}] = {t.select};   // {t.label}" for k, t in enumerate(terms)]
    for g, group in enumerate(grouped_terms(terms)):
        for k in group:
            lead = f"    rd_group_w[{g}] = " if k == group[0] else "                  | "
            out.append(f"{lead}({{32{{rd_hit_w[{k}]}}}} & 32'({terms[k].value})){';' if k == group[-1] else ''}")
    out += ["  end : reg_read", ""]
    return out


def _ring_block(contract: Contract) -> list[str]:
    """The event ring and one RX and one transmit ring per channel, with their host windows."""
    out = ["  // ---- the rings ------------------------------------------------------------------",
           "  logic [31:0] evt_rdata_w;",
           "  logic        evt_host_w;   //! the host reads the event ring this cycle",
           f"  assign evt_host_w = rd_w && off_w >= {AW}'(MBX_EVT_BASE_C)",
           f"                      && off_w < {AW}'(MBX_EVT_BASE_C + 4 * MBX_EVT_WORDS_C);",
           "  KL_mbx_ring #(.WORDS_P(MBX_EVT_WORDS_C)) u_evt_ring (",
           "    .clk_i     (clk_i),", "    .rst_n     (rst_n),",
           "    .wr_en_i   (evw_en_w),", "    .wr_addr_i (evw_addr_w),", "    .wr_data_i (evw_data_w),",
           "    .rd_en_i   (evt_host_w),",
           f"    .rd_addr_i ($clog2(MBX_EVT_WORDS_C)'((off_w - {AW}'(MBX_EVT_BASE_C)) >> 2)),",
           "    .rd_data_o (evt_rdata_w)", "  );", ""]
    for ch in contract.channels:
        up, lo = ch.name.upper(), ch.name
        for d in ("RX", "TX"):
            words = f"MBX_CH_{up}_{d}_WORDS_C"
            base = f"MBX_CH_{up}_{d}_BASE_C"
            aw = f"$clog2({words})"
            host = f"{lo}_{d.lower()}_host_w"
            word = "receive" if d == "RX" else "transmit"
            out += [f"  // channel {lo} ({ch.ident}): {word} ring at 0x{ch.rx_base if d == 'RX' else ch.tx_base:04X}",
                    f"  logic [31:0] {lo}_{d.lower()}_rdata_w;",
                    f"  logic        {host};   //! the host {'reads' if d == 'RX' else 'writes'} this ring this cycle",
                    f"  assign {host} = {'rd_w' if d == 'RX' else 'wr_w'} && off_w >= {AW}'({base})",
                    f"                      && off_w < {AW}'({base} + 4 * {words});",
                    f"  KL_mbx_ring #(.WORDS_P({words})) u_{lo}_{d.lower()} (",
                    "    .clk_i     (clk_i),", "    .rst_n     (rst_n),"]
            if d == "RX":
                out += [f"    .wr_en_i   (rxw_en_w && rxw_ch_w == MBX_CH_W_C'(MBX_CH_{up}_C)),",
                        f"    .wr_addr_i (rxw_addr_w[{aw}-1:0]),", "    .wr_data_i (rxw_data_w),",
                        f"    .rd_en_i   ({host}),",
                        f"    .rd_addr_i ({aw}'((off_w - {AW}'({base})) >> 2)),"]
            else:
                out += [f"    .wr_en_i   ({host}),",
                        f"    .wr_addr_i ({aw}'((off_w - {AW}'({base})) >> 2)),", "    .wr_data_i (host_wdata_i),",
                        f"    .rd_en_i   (txr_en_w && txr_ch_w == MBX_CH_W_C'(MBX_CH_{up}_C)),",
                        f"    .rd_addr_i (txr_addr_w[{aw}-1:0]),"]
            out += [f"    .rd_data_o ({lo}_{d.lower()}_rdata_w)", "  );", ""]
    return out


def _mux_block(contract: Contract) -> list[str]:
    """The registered answer: register value or ring word, and the TX read return."""
    rx_sel = [f"{ch.name}_rx_host_w" for ch in contract.channels]
    ring = " && ".join(f"!{sig}" for sig in ["evt_host_w", *rx_sel])
    out = ["  // ---- the answer: one cycle after the request, two for a register read ------------",
           "  // A register read's offset is registered at its request (rd_off_r) and its",
           "  // value at the next cycle (rd_group_r), so its answer comes a cycle after a",
           "  // ring read's (#870); a ring read's word is the ring's registered read port.",
           "  // Every group loads at a register read, a group without the register loads 0,",
           "  // so the OR of the groups is the register's word (#1321).",
           "  logic        ack_r;",
           "  logic [RD_GROUPS_C-1:0][31:0] rd_group_r;   //! each group's word of the last register read",
           "  logic [3:0]  rsel_r;     //! 0 a register, 1 the event ring, 2 + c channel c's receive ring",
           "  logic [MBX_CH_W_C-1:0] txr_ch_r;   //! the transmit ring the merge read last cycle",
           "  logic        reg_rd_w;   //! the request is a read the register multiplexer answers, not a ring's",
           f"  assign reg_rd_w = rd_w && {ring};",
           "  always_ff @(posedge clk_i) begin : answer",
           "    if (!rst_n) begin",
           "      ack_r       <= 1'b0;", "      rd_group_r  <= '0;", "      rsel_r      <= '0;",
           "      txr_ch_r    <= '0;", "      rd_q_r      <= 1'b0;", "      rd_off_r    <= '0;",
           "    end else begin",
           "      ack_r       <= (host_req_i && !reg_rd_w) || rd_q_r;",
           "      rd_q_r      <= reg_rd_w;",
           "      if (reg_rd_w) rd_off_r <= off_w;",
           "      if (rd_q_r) rd_group_r <= rd_group_w;",
           "      txr_ch_r    <= txr_ch_w;",
           "      rsel_r      <= evt_host_w ? 4'd1"]
    for k, sig in enumerate(rx_sel):
        out.append(f"                   : {sig} ? 4'd{2 + k}")
    out += ["                   : 4'd0;", "    end", "  end : answer", "",
            "  assign host_ack_o = ack_r;", "  always_comb begin : answer_mux", "    unique case (rsel_r)",
            "      4'd1:    host_rdata_o = evt_rdata_w;"]
    for k, ch in enumerate(contract.channels):
        out.append(f"      4'd{2 + k}:    host_rdata_o = {ch.name}_rx_rdata_w;")
    answer = " | ".join(f"rd_group_r[{g}]" for g in range(len(READ_GROUPS)))
    out += [f"      default: host_rdata_o = {answer};", "    endcase", "  end : answer_mux", "",
            "  logic [31:0] txr_data_w;   //! the transmit ring word the merge asked for last cycle",
            "  always_comb begin : tx_return", "    unique case (txr_ch_r)"]
    for ch in contract.channels:
        out.append(f"      MBX_CH_W_C'(MBX_CH_{ch.name.upper()}_C): txr_data_w = {ch.name}_tx_rdata_w;")
    out += ["      default: txr_data_w = '0;", "    endcase", "  end : tx_return", ""]
    return out


def _check_wiring(contract: Contract) -> None:
    """The register sets the skeleton wires into the leaves by name are the contract's."""
    ch_rw = {r.name for r in contract.ch_registers if r.access == "rw"}
    if ch_rw != {"RX_TAIL", "TX_HEAD"}:
        raise ContractError("the skeleton wires RX_TAIL and TX_HEAD into the leaves; the channel rw set changed")
    iff = {r.name: r for r in contract.iff_registers}
    if set(iff) != set(OWN_MAC_BITS) or any(len(r.fields) != 1 or r.fields[0].lsb != 0 or _bits(r) != hi - lo + 1
                                            for name, r in iff.items() for hi, lo in (OWN_MAC_BITS[name],)):
        raise ContractError("the skeleton wires OWN_MAC_HI (MAC[47:32]) and OWN_MAC_LO (MAC[31:0]) into the "
                            "filter; the interface filter registers changed")
    bnd = {r.name: r for r in contract.bnd_registers}
    if set(bnd) != set(BOUND_BITS) or any(len(r.fields) != 1 or r.fields[0].lsb != 0 or _bits(r) != hi - lo + 1
                                          for name, r in bnd.items() for hi, lo in (BOUND_BITS[name],)):
        raise ContractError("KL_mbx_rx holds BOUND_EID_HI (EID[63:32]), BOUND_EID_LO (EID[31:0]) and BOUND_EN "
                            "(one bit); the bound-talker registers changed")
    for name, stride in (("stride", contract.bnd_stride), ("entry_stride", contract.bnd_entry_stride)):
        if stride & (stride - 1):
            raise ContractError(f"the bound-talker {name} {stride:#x} is not a power of two: the skeleton decodes "
                                "an entry by its offset's bit fields")
    check_block_base("bound-talker", contract.bnd_base, contract.bnd_stride)
    for name, stride in (("stride", contract.pub_stride), ("source_stride", contract.pub_source_stride),
                         ("sink_stride", contract.pub_sink_stride)):
        if stride & (stride - 1):
            raise ContractError(f"the publication {name} {stride:#x} is not a power of two: the skeleton decodes "
                                "an interface, a source entry and a sink entry by its offset's bit fields")
    check_block_base("publication", contract.pub_base, contract.pub_stride)
    check_table_base("publication source_base", contract.pub_source_base, contract.pub_source_stride,
                     contract.pub_sources)
    check_table_base("publication sink_base", contract.pub_sink_base, contract.pub_sink_stride, contract.pub_sinks)
    if any(r.access != "rw" for r in contract.pub_registers + contract.pub_source_registers
           + contract.pub_sink_registers):
        raise ContractError("the skeleton stores the publication block's registers, which are rw only")
    fields = {(r.name, f.name): f for r in contract.pub_registers for f in r.fields}
    for name in PUB_SOURCE_REGS:
        width = next(f for (reg, _), f in fields.items() if reg == name).width
        if width != contract.pub_sources:
            raise ContractError(f"{name} carries {width} sources, the contract publishes {contract.pub_sources}")
    face.check(contract)
    bound = {t.offset for ch in contract.channels for t in ch.terms if t.test == "eq_bound"}
    if len(bound) > 1:
        raise ContractError(f"eq_bound terms read the fields at {sorted(bound)}: KL_mbx_rx compares one "
                            "identity per frame against the bound-talker table")


def _leaves(contract: Contract) -> list[str]:
    """The pending levels, the interrupt and the three leaf instances."""
    _check_wiring(contract)
    mac = ", ".join(f"{name.lower()}_r[i]" for name in OWN_MAC_BITS)
    status = next(r for r in contract.registers if r.name == "IRQ_STATUS")
    return [
        "  always_comb begin : pending",
        "    for (int c = 0; c < int'(MBX_N_CH_C); c++) begin",
        "      rx_tail_w[16*c +: 16] = rx_tail_r[c];",
        "      tx_head_w[16*c +: 16] = tx_head_r[c];",
        "      rx_pending_w[c]       = rx_head_w[16*c +: 16] != rx_tail_r[c];",
        "    end",
        "    evt_pending_w = evt_head_w != evt_tail_r[15:0];",
        "    for (int i = 0; i < int'(MBX_N_IF_C); i++) begin",
        f"      own_mac_w[48*i +: 48] = {{{mac}}};",
        "    end",
        "  end : pending",
        "",
        "  logic irq_r;",
        "  always_ff @(posedge clk_i) begin : interrupt",
        "    if (!rst_n) irq_r <= 1'b0;",
        f"    else irq_r <= |(({_sources(status, RO_SOURCES, {})}) & irq_enable_r);",
        "  end : interrupt",
        "  assign irq_o = irq_r;",
        "",
        "  KL_mbx_rx #(.BOUND_PER_IF_P(BOUND_ENTRIES_C)) u_rx (",
        "    .clk_i           (clk_i),", "    .rst_n           (rst_n),",
        "    .ms_tick_p_i     (ms_tick_p_i),", "    .now_ms_i        (now_ms_r),",
        "    .own_eid_i       ({own_eid_hi_r, own_eid_lo_r}),",
        "    .own_mac_i       (own_mac_w),",
        "    .bnd_req_i       (host_req_i && bnd_at_w),",
        "    .bnd_we_i        (wr_w && bnd_at_w),",
        "    .bnd_if_i        (bnd_if_w),",
        "    .bnd_entry_i     (bnd_entry_w),",
        "    .bnd_reg_i       (bnd_reg_w),",
        "    .bnd_wdata_i     (host_wdata_i),",
        "    .bnd_eid_o       (bnd_eid_w),",
        "    .bnd_eid_vld_o   (bnd_eid_vld_w),",
        "    .bnd_en_o        (bnd_en_w),",
        "    .open_i          (filter_en_r[MBX_N_CH_C-1:0]),",
        "    .maap_base_i     ({maap_base_hi_r[15:0], maap_base_lo_r}),",
        "    .maap_count_i    (maap_count_r[15:0]),",
        "    .rx_valid_i      (rx_valid_i),", "    .rx_ready_o      (rx_ready_o),",
        "    .rx_data_i       (rx_data_i),", "    .rx_last_i       (rx_last_i),", "    .rx_if_i         (rx_if_i),",
        "    .wr_en_o         (rxw_en_w),", "    .wr_ch_o         (rxw_ch_w),",
        "    .wr_addr_o       (rxw_addr_w),", "    .wr_data_o       (rxw_data_w),",
        "    .rx_tail_words_i (rx_tail_w),", "    .rx_head_words_o (rx_head_w),",
        "    .rx_drop_cnt_o   (rx_drop_w),", "    .rate_drop_cnt_o (rate_drop_w),",
        "    .rx_pass_cnt_o   (rx_pass_w),", "    .mismatch_cnt_o  (filter_mismatch_w),",
        "    .err_p_o         (rx_err_p_w)",
        "  );",
        "",
        "  KL_mbx_tx u_tx (",
        "    .clk_i           (clk_i),", "    .rst_n           (rst_n),",
        "    .tx_head_words_i (tx_head_w),", "    .tx_tail_words_o (tx_tail_w),",
        "    .tx_err_cnt_o    (tx_err_w),", "    .err_p_o         (tx_err_p_w),",
        "    .rd_en_o         (txr_en_w),", "    .rd_ch_o         (txr_ch_w),",
        "    .rd_addr_o       (txr_addr_w),", "    .rd_data_i       (txr_data_w),",
        "    .tx_valid_o      (tx_valid_o),", "    .tx_ready_i      (tx_ready_i),",
        "    .tx_data_o       (tx_data_o),", "    .tx_last_o       (tx_last_o),",
        "    .tx_if_o         (tx_if_o),", "    .tx_ch_o         (tx_ch_o)",
        "  );",
        "",
        "  KL_mbx_evt u_evt (",
        "    .clk_i             (clk_i),", "    .rst_n             (rst_n),",
        "    .ms_tick_p_i       (ms_tick_p_i),",
        "    .now_ms_i          (now_ms_r),",
        "    .tick_en_i         (tick_ctl_r[MBX_TICK_CTL_EN_LSB_C]),",
        "    .tmr_cmd_p_i       (tmr_cmd_p_w),",
        "    .tmr_slot_i        (8'(mbx_field_f(wr_data_r, MBX_TMR_CMD_SLOT_LSB_C, MBX_TMR_CMD_SLOT_WIDTH_C))),",
        "    .tmr_tag_i         (16'(mbx_field_f(wr_data_r, MBX_TMR_CMD_TAG_LSB_C, MBX_TMR_CMD_TAG_WIDTH_C))),",
        "    .tmr_op_i          (2'(mbx_field_f(wr_data_r, MBX_TMR_CMD_OP_LSB_C, MBX_TMR_CMD_OP_WIDTH_C))),",
        "    .tmr_deadline_ms_i (tmr_deadline_r),",
        "    .tmr_bad_p_o       (tmr_bad_p_w),",
        *face.event_connections(contract),
        "    .evt_tail_words_i  (evt_tail_r[15:0]),", "    .evt_head_words_o  (evt_head_w),",
        "    .wr_en_o           (evw_en_w),", "    .wr_addr_o         (evw_addr_w),",
        "    .wr_data_o         (evw_data_w)",
        "  );",
        "",
        "  // the window bits a 16-bit register does not carry, the upper",
        "  // filter-enable, MAAP and TICK_CTL bits a narrower build does not use,",
        "  // the ring index bits above the narrower rings of this contract, and the",
        "  // read side's bound-talker interface and entry (KL_mbx_rx registers its",
        "  // own read address at the request)",
        "  logic unused_w;",
        "  assign unused_w = ^{evt_tail_r[31:16], maap_base_hi_r[31:16], maap_count_r[31:16],",
        "                      filter_en_r[31:MBX_N_CH_C], tick_ctl_r[31:1], rxw_addr_w, txr_addr_w,",
        "                      rd_bnd_if_w, rd_bnd_entry_w};",
        "",
        "endmodule : KL_mbx",
        "",
        "`default_nettype wire",
        "",
    ]


def emit_sv_top(contract: Contract) -> str:
    """KL_mbx.sv, the generated fabric skeleton."""
    _check_wiring(contract)
    mailbox_types.check(contract)   # the ports and the assignments below are its types
    lines = (_banner() + _ports() + _pub_ports() + face.ports(contract) + _core() + _bound_decode(contract)
             + _pub_decode(contract) + face.decode(contract) + _bound_decode(contract, *READ)
             + _pub_decode(contract, *READ) + face.decode(contract, *READ) + face.events(contract)
             + mailbox_write.block(contract) + face.block(contract, mailbox_write.numbers(contract))
             + _storage(contract)
             + _write_block(contract) + _pub_block(contract) + _read_block(contract) + _ring_block(contract)
             + _mux_block(contract) + _leaves(contract))
    return "\n".join(lines)
