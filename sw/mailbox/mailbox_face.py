# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Emit the face block of KL_mbx.sv: the settings, their commit, the windows.

The face block (contract 2.3; #665) carries the processor wrapper's faces
other than its class-D outputs. The settings leave as one ``mbx_face_t``, and
each window has a request, ``mbx_<window>_sys_req_t``, and an answer,
``mbx_<window>_sys_ans_t``, per interface. mailbox_types.py makes the types and
the assignment of each field from the contract.

THE ONE DECISION THAT MATTERS: nothing leaves without its qualifier. A commit
raises ``fw_send_o`` and the settings hold until ``fw_ack_p_i``; a window's
GO raises its request's ``req``, and the tag and the question hold until
the answer or the timeout. A write that would move a held value is refused
and counted in BUS_ERR, so the placement switch can cross every value with
cdc_handshake (its src_send and src_rcv) or toggle-plus-sync.
"""

from __future__ import annotations

import mailbox_types
from mailbox_bases import by_difference, check_block_base, check_table_base, find_interface, in_table
from mailbox_model import FACE_COMMIT, FACE_STATUS, Contract, ContractError, Register, Window

AW = "AW2_C"

#: The bit of wr_hit_r of each register that a write acts on, by kind and name (mailbox_write.py).
Numbers = dict[tuple[str, str], int]


def _bits(reg: Register) -> int:
    """The register's width up to its highest field bit: what storage of it keeps."""
    return max(f.lsb + f.width for f in reg.fields)


def _mask(reg: Register) -> str:
    """The union of a register's field masks, from the constants."""
    return " | ".join(f"mbx_place_f(32'hFFFF_FFFF, MBX_{reg.name}_{f.name}_LSB_C, MBX_{reg.name}_{f.name}_WIDTH_C)"
                      for f in reg.fields)


def _owned(contract: Contract) -> dict[str, Window]:
    """Each register a window holds, by name, and its window."""
    return {n: w for w in contract.face_windows for n in (w.go, w.status, *w.data, *w.request)}


def settings(contract: Contract) -> list[Register]:
    """The interface settings: the face block's rw registers no window holds."""
    owned = _owned(contract)
    return [r for r in contract.face_registers if r.name not in owned and r.access == "rw"]


def check(contract: Contract) -> None:
    """The face block is one the skeleton can decode and wire."""
    for label, stride in (("stride", contract.face_stride), ("source_stride", contract.face_source_stride),
                          ("sink_stride", contract.face_sink_stride)):
        if stride & (stride - 1):
            raise ContractError(f"the face {label} {stride:#x} is not a power of two: the skeleton decodes an "
                                "interface and an entry by its offset's bit fields")
    check_block_base("face", contract.face_base, contract.face_stride)
    check_table_base("face source_base", contract.face_source_base, contract.face_source_stride, contract.pub_sources)
    check_table_base("face sink_base", contract.face_sink_base, contract.face_sink_stride, contract.pub_sinks)
    regs = {r.name: r for r in contract.face_registers}
    for w in contract.face_windows:
        if any(r.fields[0].lsb != 0 or r.fields[0].width != 32 or len(r.fields) != 1
               for r in (regs[n] for n in w.data)):
            raise ContractError(f"window {w.name}: its data registers are one whole-word field each")
    if [f.width for f in regs["F_CTRL"].fields if f.name == "READY"] != [1]:
        raise ContractError("fw_ctrl_ready_o has one bit per interface; F_CTRL.READY is not one bit")


def ports(contract: Contract) -> list[str]:
    """The face block's ports: the settings and their commit, each window's request and answer, and the events."""
    out = ["  // the face block: the settings, held from a commit until its acknowledgement",
           "  output logic [MBX_N_IF_C-1:0] fw_send_o,   "
           "//! a commit waits for its acknowledgement: face_o holds",
           "  input  wire  [MBX_N_IF_C-1:0] fw_ack_p_i,   "
           "//! one-cycle pulse per interface: the datapath took the commit",
           "  output logic [MBX_N_IF_C-1:0] fw_ctrl_ready_o,   //! F_CTRL.READY per interface",
           "  output mbx_face_t [MBX_N_IF_C-1:0] face_o,   //! the settings per interface"]
    for w in contract.face_windows:
        low = w.name.lower()
        out += [f"  // the {w.name} window: the request holds from its GO until its answer or {w.wait_cycles} cycles",
                f"  output mbx_{low}_sys_req_t [MBX_N_IF_C-1:0] {low}_req_o,   //! the open request per interface",
                f"  input  wire mbx_{low}_sys_ans_t [MBX_N_IF_C-1:0] {low}_ans_i,   //! its answer per interface"]
    return out + ["  // what happens in the datapath: link, grandmaster, counters, AVB info, path and map",
                  "  input  wire mbx_evt_sys_t [MBX_N_IF_C-1:0] evt_i   //! the events per interface",
                  ");", ""]


def decode(contract: Contract, off: str = "off_w", pre: str = "") -> list[str]:
    """The face register an offset names: interface, region (the interface's
    registers, a source entry or a sink entry), entry and offset inside it,
    the strides being powers of two. The read side
    decodes the registered read offset, its signals under ``pre`` (#870, the
    register read's timing cut)."""
    reg, area = f"{pre}face_reg_w", f"{pre}face_area_w"
    regs = " || ".join(f"{reg} == {AW}'(MBX_FACE_REG_{r.name}_C)" for r in contract.face_registers)
    srcs = " || ".join(f"{reg} == {AW}'(MBX_FACE_SRC_REG_{r.name}_C)" for r in contract.face_source_registers)
    snks = " || ".join(f"{reg} == {AW}'(MBX_FACE_SNK_REG_{r.name}_C)" for r in contract.face_sink_registers)
    whose = "the registered read offset" if pre else "the offset"
    out = ["  // ---- the face block: decoded and held here, read by the datapath -------------------",
           "  // The strides are powers of two, so an offset's interface and entry are",
           "  // its bit fields; a hole between the registers names none.",
           "  localparam int unsigned FACE_SW_C = (MBX_N_PUB_SOURCES_C > 1) ? $clog2(MBX_N_PUB_SOURCES_C) : 1;"
           "   //! source index bits",
           "  localparam int unsigned FACE_KW_C = (MBX_N_PUB_SINKS_C > 1) ? $clog2(MBX_N_PUB_SINKS_C) : 1;"
           "   //! sink index bits"] if not pre else [
           "  // ---- the face register the registered read offset names -------------------------",
           "  // No base is subtracted, as in the publication block's read side.",
           "  localparam int unsigned FACE_SRC_SPAN_C = 1 << $clog2(MBX_N_PUB_SOURCES_C * MBX_FACE_SOURCE_STRIDE_C);"
           "   //! bytes of the source table, rounded up to a power of two",
           "  localparam int unsigned FACE_SINK_SPAN_C = 1 << $clog2(MBX_N_PUB_SINKS_C * MBX_FACE_SINK_STRIDE_C);"
           "   //! bytes of the sink table, rounded up to a power of two"]
    if pre:
        local = "    logic             in_block;"
        place = [*find_interface(off, "FACE", f"{pre}face_if_w", AW),
                 f"    in_if       = {off} & {AW}'(MBX_FACE_STRIDE_C - 1);"]
        sink = f"({in_table('MBX_FACE_SINK_BASE_C', 'FACE_SINK_SPAN_C', AW)})"
        src = f"({in_table('MBX_FACE_SOURCE_BASE_C', 'FACE_SRC_SPAN_C', AW)})"
        found, in_sinks, in_srcs = ["in_block"], "in_if", "in_if"
        in_sink_table, in_src_table = (f"(in_if & {AW}'(FACE_{table}_SPAN_C - 1))" for table in ("SINK", "SRC"))
    else:
        local = f"    logic [{AW}-1:0] rel;"
        place = [f"    rel         = {off} - {AW}'(MBX_FACE_BASE_C);",
                 f"    in_if       = rel & {AW}'(MBX_FACE_STRIDE_C - 1);",
                 "    face_if_w   = MBX_IF_W_C'(rel >> $clog2(MBX_FACE_STRIDE_C));"]
        sink, src = (f"(in_if >= {AW}'(MBX_FACE_{table}_BASE_C))" for table in ("SINK", "SOURCE"))
        in_sinks, in_srcs = (f"(in_if - {AW}'(MBX_FACE_{table}_BASE_C))" for table in ("SINK", "SOURCE"))
        found, in_sink_table, in_src_table = by_difference(off, "FACE", AW), in_sinks, in_srcs
    return out + [
            f"  logic                  {pre}face_at_w;     //! {whose} names a face register",
            f"  logic [1:0]            {area};   //! 0 the interface's registers, 1 a source entry, 2 a sink entry",
            f"  logic [MBX_IF_W_C-1:0] {pre}face_if_w;     //! its interface",
            f"  logic [FACE_SW_C-1:0]  {pre}face_s_w;      //! its source entry",
            f"  logic [FACE_KW_C-1:0]  {pre}face_k_w;      //! its sink entry",
            f"  logic [{AW}-1:0]      {reg};    //! its offset inside the interface's registers or the entry",
            f"  always_comb begin : {pre}face_decode",
            local,
            f"    logic [{AW}-1:0] in_if;",
            f"    logic [{AW}-1:0] entry;",
            *place,
            f"    {area} = {sink} ? 2'd2",
            f"                : {src} ? 2'd1 : 2'd0;",
            f"    entry       = ({area} == 2'd2)",
            f"                  ? ({in_sink_table} >> $clog2(MBX_FACE_SINK_STRIDE_C))",
            f"                  : ({in_src_table} >> $clog2(MBX_FACE_SOURCE_STRIDE_C));",
            f"    {pre}face_s_w    = FACE_SW_C'(entry);",
            f"    {pre}face_k_w    = FACE_KW_C'(entry);",
            f"    {reg}  = ({area} == 2'd2) ? ({in_sinks} & {AW}'(MBX_FACE_SINK_STRIDE_C - 1))",
            f"                : ({area} == 2'd1) ? ({in_srcs} & {AW}'(MBX_FACE_SOURCE_STRIDE_C - 1))",
            "                : in_if;",
            f"    {pre}face_at_w   = {found[0]}",
            *(f"                  && {term}" for term in found[1:]),
            f"                  && (({area} == 2'd0 && (" + regs + "))",
            f"                      || ({area} == 2'd1 && entry < {AW}'(MBX_N_PUB_SOURCES_C) && ({srcs}))",
            f"                      || ({area} == 2'd2 && entry < {AW}'(MBX_N_PUB_SINKS_C) && ({snks})));",
            f"  end : {pre}face_decode",
            ""]


def _hit(area: int, reg: str, kind: str = "REG", pre: str = "") -> str:
    """The decode term of one face register, on the write side's decode or (``pre``) the read side's."""
    return (f"{pre}face_at_w && {pre}face_area_w == 2'd{area} && {pre}face_reg_w == "
            f"{AW}'(MBX_FACE_{kind}_{reg}_C)")


def block(contract: Contract, number: Numbers) -> list[str]:
    """The face block's storage, its writes and their refusals, the commit, the
    windows' requests, answers and timeouts, and the outputs."""
    return (_storage(contract) + _refusal(contract, number) + _writes(contract, number) + _commit(number)
            + _windows(contract, number) + _outputs(contract))


def _storage(contract: Contract) -> list[str]:
    """Every register the face block stores, per interface, entry and window."""
    regs = {r.name: r for r in contract.face_registers}
    sets = settings(contract)
    out = ["  // ---- the face block's storage: the firmware writes it, the datapath reads it ---------"]
    for r in sets + [regs[n] for w in contract.face_windows for n in w.request]:
        out.append(f"  logic [{_bits(r) - 1}:0] face_{r.name.lower()}_r [MBX_N_IF_C];   //! {r.name} per interface")
    for r in contract.face_source_registers:
        out.append(f"  logic [{_bits(r) - 1}:0] face_{r.name.lower()}_r [MBX_N_IF_C][MBX_N_PUB_SOURCES_C];"
                   f"   //! {r.name} per source")
    for r in contract.face_sink_registers:
        out.append(f"  logic [{_bits(r) - 1}:0] face_{r.name.lower()}_r [MBX_N_IF_C][MBX_N_PUB_SINKS_C];"
                   f"   //! {r.name} per sink")
    out += ["  logic [MBX_N_IF_C-1:0] fw_busy_r;   //! F_STATUS.BUSY: a commit waits for its acknowledgement"]
    for w in contract.face_windows:
        lw = w.name.lower()
        out += [f"  logic [MBX_N_IF_C-1:0] {lw}_busy_r;   //! {w.status}.BUSY",
                f"  logic [MBX_N_IF_C-1:0] {lw}_done_r;   //! {w.status}.DONE",
                f"  logic [MBX_N_IF_C-1:0] {lw}_tmo_r;    //! {w.status}.TIMEOUT",
                f"  logic [MBX_{w.status}_TAG_WIDTH_C-1:0] {lw}_tag_r [MBX_N_IF_C];   //! {w.status}.TAG",
                f"  logic [15:0] {lw}_wait_r [MBX_N_IF_C];   //! cycles the open request has waited",
                f"  logic [{32 * len(w.data) - 1}:0] {lw}_data_r [MBX_N_IF_C];   //! the answer"]
    return out


def written(contract: Contract) -> list[tuple[str, str, str]]:
    """The registers that a write acts on, each as (kind, name, select on the write side's decode). Those that a
    commit holds come first, then those that each window holds, each of these groups in a row."""
    return ([("FACE_REG", name, _hit(0, name)) for name in (*(r.name for r in settings(contract)), FACE_COMMIT)]
            + [("FACE_SRC_REG", r.name, _hit(1, r.name, "SRC_REG")) for r in contract.face_source_registers]
            + [("FACE_SNK_REG", r.name, _hit(2, r.name, "SNK_REG")) for r in contract.face_sink_registers]
            + [("FACE_REG", name, _hit(0, name)) for w in contract.face_windows for name in (*w.request, w.go)])


def _refusal(contract: Contract, number: Numbers) -> list[str]:
    """The refusals: a write that would move a held value."""
    names = [(kind, name) for kind, name, _ in written(contract)]
    windows = [len(w.request) + 1 for w in contract.face_windows]   # the registers each of them holds
    out = ["", "  logic face_refused_w;   //! a write that would move a held value, refused and counted",
            "  always_comb begin : face_refusal", "    face_refused_w = 1'b0;"]
    at = 0
    for busy, held in zip(("fw", *(w.name.lower() for w in contract.face_windows)),
                          (len(names) - sum(windows), *windows)):
        low, high = number[names[at]], number[names[at + held - 1]]
        out.append(f"    if ({busy}_busy_r[wr_face_if_r] && |wr_hit_r[{high}:{low}]) face_refused_w = 1'b1;")
        at += held
    return out + ["  end : face_refusal", ""]


def _writes(contract: Contract, number: Numbers) -> list[str]:
    """The writes: each register takes its own fields, unless the write is refused."""
    regs = {r.name: r for r in contract.face_registers}
    single = settings(contract) + [regs[n] for w in contract.face_windows for n in w.request]
    out = ["  always_ff @(posedge clk_i) begin : face_write", "    if (!rst_n) begin",
           "      for (int i = 0; i < int'(MBX_N_IF_C); i++) begin"]
    out += [f"        face_{r.name.lower()}_r[i] <= '0;" for r in single]
    out.append("        for (int s = 0; s < int'(MBX_N_PUB_SOURCES_C); s++) begin")
    out += [f"          face_{r.name.lower()}_r[i][s] <= '0;" for r in contract.face_source_registers]
    out += ["        end", "        for (int k = 0; k < int'(MBX_N_PUB_SINKS_C); k++) begin"]
    out += [f"          face_{r.name.lower()}_r[i][k] <= '0;" for r in contract.face_sink_registers]
    out += ["        end", "      end", "    end else if (!face_refused_w) begin"]
    for registers, kind, entry in ((single, "FACE_REG", ""),
                                   (contract.face_source_registers, "FACE_SRC_REG", "[wr_face_s_r]"),
                                   (contract.face_sink_registers, "FACE_SNK_REG", "[wr_face_k_r]")):
        for r in registers:
            out += [f"      if (wr_hit_r[{number[kind, r.name]}])",
                    f"        face_{r.name.lower()}_r[wr_face_if_r]{entry} <= {_bits(r)}'(wr_data_r & ({_mask(r)}));"]
    return out + ["    end", "  end : face_write", ""]


def _commit(number: Numbers) -> list[str]:
    """The commit: GO raises fw_send_o until the acknowledgement."""
    go = f"mbx_field_f(wr_data_r, MBX_{FACE_COMMIT}_GO_LSB_C, MBX_{FACE_COMMIT}_GO_WIDTH_C) != 0"
    return ["  // the commit: GO raises fw_send_o until the acknowledgement; an acknowledgement",
            "  // with no commit waiting is not one",
            "  always_ff @(posedge clk_i) begin : face_commit",
            "    if (!rst_n) fw_busy_r <= '0;",
            "    else begin",
            "      for (int i = 0; i < int'(MBX_N_IF_C); i++) begin",
            "        if (fw_ack_p_i[i]) fw_busy_r[i] <= 1'b0;",
            "      end",
            f"      if (wr_hit_r[{number['FACE_REG', FACE_COMMIT]}] && !face_refused_w && {go})",
            "        fw_busy_r[wr_face_if_r] <= 1'b1;",
            "    end",
            "  end : face_commit", ""]


def _windows(contract: Contract, number: Numbers) -> list[str]:
    """Each window: GO opens a request under the next tag, its answer or its timeout closes it."""
    out = []
    for w in contract.face_windows:
        lw, tag = w.name.lower(), f"MBX_{w.status}_TAG_WIDTH_C"
        wgo = f"mbx_field_f(wr_data_r, MBX_{w.go}_GO_LSB_C, MBX_{w.go}_GO_WIDTH_C) != 0"
        out += [f"  // the {w.name} window: GO opens a request under the next tag; the answer that",
                "  // carries that tag closes it, any other answer is discarded, and the timeout",
                "  // closes it unanswered",
                f"  always_ff @(posedge clk_i) begin : win_{lw}",
                "    if (!rst_n) begin",
                f"      {lw}_busy_r <= '0;", f"      {lw}_done_r <= '0;", f"      {lw}_tmo_r  <= '0;",
                "      for (int i = 0; i < int'(MBX_N_IF_C); i++) begin",
                f"        {lw}_tag_r[i]  <= '0;", f"        {lw}_wait_r[i] <= '0;", f"        {lw}_data_r[i] <= '0;",
                "      end",
                "    end else begin",
                "      for (int i = 0; i < int'(MBX_N_IF_C); i++) begin",
                f"        if ({lw}_busy_r[i]) begin",
                f"          if ({lw}_ans_i[i].ans_p && {lw}_ans_i[i].tag == {lw}_tag_r[i]) begin",
                f"            {lw}_busy_r[i] <= 1'b0;",
                f"            {lw}_done_r[i] <= 1'b1;",
                f"            {lw}_data_r[i] <= {lw}_ans_i[i].data;",
                f"          end else if (32'({lw}_wait_r[i]) + 32'd1 >= MBX_WIN_{w.name}_WAIT_CYCLES_C) begin",
                f"            {lw}_busy_r[i] <= 1'b0;",
                f"            {lw}_tmo_r[i]  <= 1'b1;",
                "          end",
                f"          {lw}_wait_r[i] <= {lw}_wait_r[i] + 16'd1;",
                "        end",
                "      end",
                f"      if (wr_hit_r[{number['FACE_REG', w.go]}] && !face_refused_w && {wgo}) begin",
                f"        {lw}_busy_r[wr_face_if_r] <= 1'b1;",
                f"        {lw}_done_r[wr_face_if_r] <= 1'b0;",
                f"        {lw}_tmo_r[wr_face_if_r]  <= 1'b0;",
                f"        {lw}_tag_r[wr_face_if_r]  <= {lw}_tag_r[wr_face_if_r] + {tag}'(1);",
                f"        {lw}_wait_r[wr_face_if_r] <= '0;",
                "      end",
                "    end",
                f"  end : win_{lw}", ""]
    return out


def _outputs(contract: Contract) -> list[str]:
    """Every face output: the commit, the settings, and each window's request, per interface."""
    ready = "mbx_field_f(32'(face_f_ctrl_r[i]), MBX_F_CTRL_READY_LSB_C, MBX_F_CTRL_READY_WIDTH_C)"
    out = ["  always_comb begin : face_out", "    for (int i = 0; i < int'(MBX_N_IF_C); i++) begin",
           "      fw_send_o[i] = fw_busy_r[i];", f"      fw_ctrl_ready_o[i] = 1'({ready});"]
    out += [f"      {line}" for line in mailbox_types.assignments(contract, "mbx_face_t", "face_o[i]")]
    for w in contract.face_windows:
        low = w.name.lower()
        out += [f"      {low}_req_o[i].req = {low}_busy_r[i];", f"      {low}_req_o[i].tag = {low}_tag_r[i];"]
        out += [f"      {line}" for line in mailbox_types.assignments(contract, f"mbx_{low}_q_t", f"{low}_req_o[i].q")]
    return out + ["    end", "  end : face_out", ""]


def read(contract: Contract, pre: str = "") -> list[tuple[str, str, str, frozenset[int], bool]]:
    """The face block's read-back terms: the stored settings and requests, each status, each
    answer, each as (register, select on the decode whose signals carry ``pre``, the word it
    answers, every byte offset the contract gives the register, one per interface and entry,
    and whether it lies in an entry table), for the skeleton's AND-OR read multiplexer (#870)."""
    regs = {r.name: r for r in contract.face_registers}
    ifs = [contract.face_base + i * contract.face_stride for i in range(contract.interfaces)]

    def at(name: str) -> frozenset[int]:
        """The named interface register's offset in every interface's block."""
        return frozenset(b + regs[name].offset for b in ifs)

    def entries(r: Register, base: int, stride: int, count: int) -> frozenset[int]:
        """The entry register's offset in each of `count` entries of every interface's block."""
        return frozenset(b + base + e * stride + r.offset for b in ifs for e in range(count))

    out = []
    fi = f"{pre}face_if_w"
    for r in settings(contract):
        out.append((r.name, _hit(0, r.name, pre=pre), f"32'(face_{r.name.lower()}_r[{fi}])", at(r.name), False))
    out.append((FACE_STATUS, _hit(0, FACE_STATUS, pre=pre),
                f"mbx_place_f(32'(fw_busy_r[{fi}]), MBX_{FACE_STATUS}_BUSY_LSB_C, MBX_{FACE_STATUS}_BUSY_WIDTH_C)",
                at(FACE_STATUS), False))
    for w in contract.face_windows:
        lw = w.name.lower()
        for n in w.request:
            out.append((n, _hit(0, n, pre=pre), f"32'(face_{n.lower()}_r[{fi}])", at(n), False))
        st = w.status
        status = " | ".join(f"mbx_place_f(32'({src}), MBX_{st}_{fld}_LSB_C, MBX_{st}_{fld}_WIDTH_C)"
                            for fld, src in (("BUSY", f"{lw}_busy_r[{fi}]"), ("DONE", f"{lw}_done_r[{fi}]"),
                                             ("TIMEOUT", f"{lw}_tmo_r[{fi}]"), ("TAG", f"{lw}_tag_r[{fi}]")))
        out.append((st, _hit(0, st, pre=pre), status, at(st), False))
        for k, n in enumerate(w.data):
            out.append((n, _hit(0, n, pre=pre), f"{lw}_data_r[{fi}][32*{k} +: 32]", at(n), False))
    for r in contract.face_source_registers:
        out.append((r.name, _hit(1, r.name, 'SRC_REG', pre),
                    f"32'(face_{r.name.lower()}_r[{fi}][{pre}face_s_w])",
                    entries(r, contract.face_source_base, contract.face_source_stride, contract.pub_sources), True))
    for r in contract.face_sink_registers:
        out.append((r.name, _hit(2, r.name, 'SNK_REG', pre),
                    f"32'(face_{r.name.lower()}_r[{fi}][{pre}face_k_w])",
                    entries(r, contract.face_sink_base, contract.face_sink_stride, contract.pub_sinks), True))
    return out


def events(contract: Contract) -> list[str]:
    """The events of every interface as KL_mbx_evt takes them: one vector for each field of mbx_evt_sys_t."""
    fields = next(members for name, _, members in mailbox_types.side_types(contract) if name == "mbx_evt_sys_t")
    out = ["  // ---- the events, one vector for each field ----------------------------------------"]
    for f in fields:
        out.append(f"  logic [MBX_N_IF_C{f'*{f.bits}' if f.bits > 1 else ''}-1:0] {f.name}_w;   //! {f.doc}")
    out += ["  always_comb begin : evt_vectors", "    for (int i = 0; i < int'(MBX_N_IF_C); i++) begin"]
    for f in fields:
        out.append(f"      {f.name}_w[{f'{f.bits}*i +: {f.bits}' if f.bits > 1 else 'i'}] = evt_i[i].{f.name};")
    return out + ["    end", "  end : evt_vectors", ""]


def event_connections(contract: Contract) -> list[str]:
    """KL_mbx_evt's event inputs, each on its vector."""
    fields = next(members for name, _, members in mailbox_types.side_types(contract) if name == "mbx_evt_sys_t")
    return [f"    .{f.name + '_i':<17} ({f.name}_w)," for f in fields]
