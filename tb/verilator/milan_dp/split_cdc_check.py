#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""split_cdc_check.py - every crossing of KL_mbx_cdc goes through an approved primitive (#665).

CONTRIBUTING.md section 1 allows a clock-domain crossing only through
cdc_pulse, cdc_handshake or toggle+sync. A simulation cannot see a crossing
that skips them: a raw wire crosses in Verilator as well as a handshake does.
This check reads the structure instead.

THE NETLIST. sv2v lowers KL_mbx_cdc and KL_mbx_cdc_window, and Yosys
elaborates them with cdc_handshake and cdc_pulse read as blackboxes, so each
primitive stays a cell with port directions. ``proc`` and ``flatten`` open
the rest. A cell they leave that this check cannot judge is a finding.

THE DOMAINS. A flop is in the domain of the clock its CLK reads: sys_clk_i is
the mailbox's, dp_clk_i the datapath's. A port is in the domain its name
gives: m_* and sys_* the mailbox's, d_* and dp_* the datapath's. A
primitive's src_* ports are in the domain of the clock its src_clk reads, its
dest_* ports in the domain of the clock its dest_clk reads.

THE RULE. Each of these sinks must read, through combinational cells alone,
only sources of its own domain:

  - every flop's inputs other than its clock;
  - every output port;
  - every primitive's src_in, src_send, src_pulse and src_rst_n, in its
    source domain, and its dest_rst_n, in its destination domain.

Every flop's CLK and every primitive's src_clk and dest_clk must read one of
the two clock inputs, straight.

ONE CHANGE A CYCLE. A signal that changes between two rising edges is in the
right domain and still wrong: it can end a one-clock pulse before the
primitive's next rising edge. So these are refused, by name:

  - a flop on the falling edge;
  - a sink that reads a clock as data;
  - a loop of combinational cells, which can oscillate. A cell counts as a
    whole, so two words that feed each other's other bits are refused too;
  - every cell that is not in FLOPS, COMBINATIONAL or the two primitives. A
    latch, a flop with an asynchronous set, reset or load, a memory, and a
    module that ``flatten`` left in place are such cells. A memory can be
    right; this check does not read its ports, so it must be taught them
    before the crossing may hold one.

NOTHING IS LEFT BEHIND. Every bit of an input port is read by something, and
no bit of an output port is a constant. A new field of a struct port that the
crossing forgets, on either side, is refused by its port and its bit.

THE ONE ALLOWANCE is the settings capture. The flop ``fw_r`` may read the
bits of the bus KL_mbx holds, m_face_i, only through a ``$mux`` whose select
is u_fw_req's dest_pulse, straight, on the input that select takes. Any other reading of
those bits is a crossing without a primitive: on every datapath cycle, on
another select, on the select's other input, or by another flop.

NOT READ HERE. That KL_mbx holds the bus from its commit until the
acknowledgement, and refuses a face write or GO while busy, is KL_mbx's
behaviour, outside this netlist. The milan_dp split leg's [FACE] checks and
their mutants hold it.
That an m_* or d_* input changes on its own clock's rising edge alone is its
driver's behaviour, outside this netlist too. The inside of a primitive, its
clock edges among it, is not read either: each is a blackbox here.

    python3 split_cdc_check.py              # the tracked sources
    python3 split_cdc_check.py --selftest   # and every plant in PLANTS, each refused by its words

The tally line is ``checks: N   failures: M``.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PKG = ROOT / "hdl/milan/mailbox/KL_mbx_pkg.sv"
CDC = ROOT / "hdl/milan/mailbox/KL_mbx_cdc.sv"
WIN = ROOT / "hdl/milan/mailbox/KL_mbx_cdc_window.sv"
PRIMS = (ROOT / "hdl/common/cdc_handshake.sv", ROOT / "hdl/common/cdc_pulse.sv")
TOP = "KL_mbx_cdc"
CLOCKS = {"sys_clk_i": "sys", "dp_clk_i": "dp"}
#: a primitive's clock ports, and the domain each of its ports is in
PRIM_CLOCKS = {"cdc_handshake": ("src_clk", "dest_clk"), "cdc_pulse": ("src_clk", "dest_clk")}
SRC_SIDE = {"src_in", "src_send", "src_pulse", "src_rcv", "src_rst_n"}
#: a primitive's inputs judged in its source domain, and in its destination domain
SRC_SINKS = ("src_in", "src_send", "src_pulse", "src_rst_n")
DEST_SINKS = ("dest_rst_n",)
#: storage whose output changes on its clock's edge alone
FLOPS = {"$dff", "$dffe", "$sdff", "$sdffe", "$sdffce"}
#: cells without storage: their outputs follow their inputs
COMBINATIONAL = {
    "$not", "$pos", "$neg", "$and", "$or", "$xor", "$xnor", "$reduce_and", "$reduce_or", "$reduce_xor",
    "$reduce_xnor", "$reduce_bool", "$logic_not", "$logic_and", "$logic_or", "$eq", "$ne", "$eqx", "$nex",
    "$lt", "$le", "$ge", "$gt", "$add", "$sub", "$mul", "$shl", "$shr", "$sshl", "$sshr", "$shift", "$shiftx",
    "$mux", "$pmux"}
#: the one reading across the domains this design is allowed: the settings bus KL_mbx holds, the port HELD_BUS,
#: taken by the flop HELD_FLOP through a $mux whose select is GATE
HELD_BUS = "m_face_i"
HELD_FLOP = "fw_r"
GATE = ("u_fw_req", "dest_pulse")
#: the attribute Yosys gives every cell of a combinational loop
LOOP = "in_a_loop"


def lowered(*sources: Path) -> str:
    """These sources as Verilog."""
    return subprocess.run(["sv2v", *map(str, sources)], capture_output=True, text=True, check=True).stdout


def netlist(top: str, lib: str, work: Path) -> dict:
    """KL_mbx_cdc's flattened netlist, the primitives kept as cells."""
    (work / "top.v").write_text(top)
    (work / "lib.v").write_text(lib)
    subprocess.run(["yosys", "-q", "-p", "read_verilog -lib lib.v; read_verilog top.v; "
                    f"hierarchy -check -top {TOP}; proc; flatten -noscopeinfo; opt_clean; "
                    f"scc -set_attr {LOOP} 1; write_json net.json"],
                   cwd=work, check=True, capture_output=True, text=True)
    return json.loads((work / "net.json").read_text())["modules"][TOP]


class Netlist:
    """KL_mbx_cdc's flattened netlist, read for the domain of every source a sink reads."""

    def __init__(self, mod: dict) -> None:
        self.mod = mod
        self.aliases: dict[int, set[str]] = defaultdict(set)
        self.driver: dict[int, tuple[str, str]] = {}
        for n, v in mod["netnames"].items():
            for b in v["bits"]:
                if isinstance(b, int):
                    self.aliases[b].add(n)
        for p, v in mod["ports"].items():
            if v["direction"] == "input":
                for b in v["bits"]:
                    self.driver[b] = ("in", p)
        clock_bit = {mod["ports"][c]["bits"][0]: d for c, d in CLOCKS.items()}
        self.flop_dom: dict[str, str] = {}
        self.prim_dom: dict[str, tuple[str, str]] = {}
        for n, c in mod["cells"].items():
            dirs = c.get("port_directions", {})
            if c["type"] in FLOPS:
                self.flop_dom[n] = clock_bit.get(c["connections"]["CLK"][0], "?")
            elif c["type"] in PRIM_CLOCKS:
                s, d = (clock_bit.get(c["connections"][k][0], "?") for k in PRIM_CLOCKS[c["type"]])
                self.prim_dom[n] = (s, d)
            for p, bits in c["connections"].items():
                if dirs.get(p) == "output":
                    for b in bits:
                        if isinstance(b, int):
                            self.driver[b] = (n, p)
        self.memo: dict[tuple[str, bool], frozenset] = {}

    def domain_of(self, src: tuple[str, str]) -> str | None:
        """A source's domain: an input's by its name, a flop's by its clock, a primitive output's
        by its side; None for a combinational cell's output."""
        n, p = src
        if n == "in":
            by_name = "sys" if p.startswith(("m_", "sys_")) else "dp" if p.startswith(("d_", "dp_")) else "?"
            return CLOCKS.get(p, by_name)
        if n in self.flop_dom:
            return self.flop_dom[n]
        if n in self.prim_dom:
            return self.prim_dom[n][0] if p in SRC_SIDE else self.prim_dom[n][1]
        return None

    def gated(self, cell: dict) -> bool:
        """A $mux whose select is u_fw_req's dest_pulse, straight."""
        return (cell["type"] == "$mux" and self.mod["cells"].get(GATE[0], {}).get("type") == "cdc_pulse"
                and self.driver.get(cell["connections"]["S"][0]) == GATE)

    def sources(self, bit: int | str, taken: bool = False) -> frozenset:
        """The ((cell, port), taken) sources a bit reads through combinational cells alone.

        ``taken`` is true on a path that passed the B input of a gated $mux:
        the input it selects while u_fw_req's dest_pulse is high.
        """
        src = self.driver.get(bit) if isinstance(bit, int) else None
        if src is None:
            return frozenset()
        if self.domain_of(src) is not None:
            return frozenset({(src, taken)})
        # every output bit of a cell reads all its inputs, so one answer holds for the whole cell
        start = (src[0], taken)
        if start not in self.memo:
            self.memo[start] = self.behind(start)
        return self.memo[start]

    def behind(self, start: tuple[str, bool]) -> frozenset:
        """Every source behind one cell. Two cells may read each other's other bits, so the walk
        lists the cells it has met and returns when all are read: no part of an answer is kept."""
        found, met, todo = set(), {start}, [start]
        while todo:
            name, taken = todo.pop()
            cell = self.mod["cells"][name]
            gate = self.gated(cell)
            for port, bits in cell["connections"].items():
                if cell.get("port_directions", {}).get(port) == "output":
                    continue
                for src in {self.driver[b] for b in bits if b in self.driver}:
                    step = (src[0], taken or (gate and port == "B"))
                    if self.domain_of(src) is not None:
                        found.add((src, step[1]))
                    elif step not in met:
                        met.add(step)
                        todo.append(step)
        return frozenset(found)

    def cell_name(self, cell: str) -> str:
        """A cell by the signal it drives, or by its own name, and its type."""
        c = self.mod["cells"][cell]
        driven = {a for p, bits in c["connections"].items() if c.get("port_directions", {}).get(p) == "output"
                  for b in bits for a in self.aliases.get(b, ()) if "$" not in a}
        return f"{f'the cell driving {min(driven)}' if driven else cell} ({c['type']})"

    def unread_cells(self) -> list[str]:
        """Every cell this check cannot judge."""
        known = FLOPS | COMBINATIONAL | set(PRIM_CLOCKS)
        return sorted(self.cell_name(n) for n, c in self.mod["cells"].items() if c["type"] not in known)

    def loop_cells(self) -> list[str]:
        """Every cell of a combinational loop."""
        return sorted(self.cell_name(n) for n, c in self.mod["cells"].items() if LOOP in c["attributes"])

    def flop_name(self, cell: str) -> str:
        """A flop by a name of its Q net that is not a port's, else as the flop driving that port,
        so an output it drives does not read as reading itself; by its cell when the net has no name."""
        q = self.mod["cells"][cell]["connections"].get("Q", [None])[0]
        names = sorted(n for n in self.aliases.get(q, ()) if "$" not in n)
        own = [n for n in names if n not in self.mod["ports"]]
        return own[0] if own else f"driving {names[0]}" if names else cell

    def label_of(self, s: tuple[str, str]) -> str:
        """A source as a finding names it: an input by name, a flop by flop_name, a primitive by its port."""
        if s[0] == "in":
            return s[1]
        if s[0] in self.flop_dom:
            name = self.flop_name(s[0])
            return f"the flop {name}" if name.startswith("driving ") else name
        return f"{s[0]}.{s[1]}"

    def sinks(self) -> tuple[list[tuple[str, str, list, bool]], list[tuple[str, int, bool]]]:
        """(each sink: its label, domain, bits and whether it is the held flop; each clock pin, its bit and
        whether its cell takes the rising edge)."""
        sinks: list[tuple[str, str, list, bool]] = []
        clock_sinks: list[tuple[str, int, bool]] = []
        for n, c in self.mod["cells"].items():
            if n in self.flop_dom:
                q = c["connections"]["Q"][0]
                held = HELD_FLOP in self.aliases.get(q, ())
                label = f"flop {HELD_FLOP if held else self.flop_name(n)}"
                sinks.append((label, self.flop_dom[n],
                              [b for p, bits in c["connections"].items() if p not in ("CLK", "Q") for b in bits], held))
                rising = int(c["parameters"]["CLK_POLARITY"], 2) == 1
                clock_sinks.append((f"{label}'s CLK", c["connections"]["CLK"][0], rising))
            elif n in self.prim_dom:
                for p, bits in c["connections"].items():
                    if p in SRC_SINKS:
                        sinks.append((f"{n}.{p}", self.prim_dom[n][0], list(bits), False))
                    elif p in DEST_SINKS:
                        sinks.append((f"{n}.{p}", self.prim_dom[n][1], list(bits), False))
                for p in PRIM_CLOCKS[c["type"]]:
                    clock_sinks.append((f"{n}.{p}", c["connections"][p][0], True))
        for p, v in self.mod["ports"].items():
            if v["direction"] == "output":
                sinks.append((f"output {p}", "sys" if p.startswith("m_") else "dp", list(v["bits"]), False))
        return sinks, clock_sinks


def left_behind(net: Netlist) -> list[str]:
    """Every bit of an input port that nothing reads, and every bit of an output port that nothing drives."""
    read = {b for c in net.mod["cells"].values() for p, bits in c["connections"].items()
            if c.get("port_directions", {}).get(p) != "output" for b in bits}
    ports = net.mod["ports"].items()
    read |= {b for _name, v in ports if v["direction"] == "output" for b in v["bits"]}
    out = [f"an input that nothing reads: {name}[{i}]" for name, v in ports if v["direction"] == "input"
           for i, b in enumerate(v["bits"]) if b not in read]
    return out + [f"an output that nothing drives: {name}[{i}]" for name, v in ports if v["direction"] == "output"
                  for i, b in enumerate(v["bits"]) if b not in net.driver]


def findings(mod: dict) -> tuple[int, list[str]]:
    """(sinks checked, every crossing without a primitive, every signal that may change between two edges, and every
    port bit the crossing leaves behind)."""
    net = Netlist(mod)
    out = [f"a cell this check cannot judge: {cell}" for cell in net.unread_cells()]
    out += [f"a combinational loop: {cell}" for cell in net.loop_cells()]
    out += left_behind(net)
    sinks, clock_sinks = net.sinks()
    for label, dom, bits, held in sinks:
        bad, untaken, clocks = defaultdict(set), set(), set()
        for b in bits:
            for s, taken in net.sources(b):
                if s[0] == "in" and s[1] in CLOCKS:
                    clocks.add(s[1])
                    continue
                d = net.domain_of(s)
                if d in (dom, None):
                    continue
                if held and s[0] == "in" and s[1] == HELD_BUS:
                    if not taken:
                        untaken.add(s[1])
                    continue
                bad[d].add(net.label_of(s))
        out += [f"a crossing without a primitive: {label} ({dom}) reads {', '.join(sorted(v))} ({d})"
                for d, v in sorted(bad.items())]
        if clocks:
            out.append(f"a clock read as data: {label} ({dom}) reads {', '.join(sorted(clocks))}")
        if untaken:
            out.append(f"a crossing without a primitive: {label} ({dom}) takes the held bus "
                       f"{', '.join(sorted(untaken))} (sys) other than through a $mux selected by "
                       f"{GATE[0]}.{GATE[1]}")
    clock_src = {("in", c) for c in CLOCKS}
    for label, bit, rising in clock_sinks:
        src = net.driver.get(bit)
        if src not in clock_src:
            out.append(f"a clock that is not a clock input: {label} reads "
                       f"{net.label_of(src) if src else 'a constant'}")
        if not rising:
            out.append(f"a flop on the falling edge: {label}")
    return len(sinks) + len(clock_sinks), out


def redefined(top: str) -> list[str]:
    """Every primitive the crossing's own sources define again, also as an escaped name: such a cell is not it."""
    return [f"a primitive defined again: {p}" for p in PRIM_CLOCKS if re.search(rf"\bmodule\s+\\?{p}\b", top)]


def run(cdc: Path = CDC, win: Path = WIN) -> tuple[int, list[str]]:
    """(sinks checked, findings) of KL_mbx_cdc built from these two sources."""
    with tempfile.TemporaryDirectory(prefix="split-cdc-") as tmp:
        top = lowered(PKG, win, cdc)
        again = redefined(top)
        return (0, again) if again else findings(netlist(top, lowered(*PRIMS), Path(tmp)))


TAKE = "    else if (fw_take_p_w) fw_r <= m_face_i;"
REQUEST = "  cdc_pulse u_fw_req (.src_clk(sys_clk_i), .src_rst_n(sys_rst_n), .src_pulse(fw_req_p_w),"


def end_w_from(logic: str) -> str:
    """The settings request with `end_w`, driven by this logic, ending it."""
    return f"  logic end_w;\n  {logic}\n" + REQUEST.replace("fw_req_p_w", "fw_req_p_w & ~end_w")


#: a module of its own that ``flatten`` leaves in place; every planted copy holds it, one plant uses it
KEPT_MODULE = """
(* keep_hierarchy = "yes" *)
module falling_copy (input wire clk_i, input wire d_i, output logic q_o);
  always_ff @(negedge clk_i) q_o <= d_i;
endmodule
"""

#: (name, the source, its tracked text, the planted text, the words its findings must hold, each)
PLANTS = (
    ("the publication block wired straight across", CDC,
     "    .dest_clk(dp_clk_i), .dest_rst_n(dp_rst_n), .dest_out(d_pub_o), .dest_req());",
     "    .dest_clk(dp_clk_i), .dest_rst_n(dp_rst_n), .dest_out(), .dest_req());\n"
     "  assign d_pub_o = m_pub_i;",
     ("output d_pub_o (dp) reads m_pub_i (sys)",)),
    ("the LINK level taken straight across", CDC,
     "        link_up_r       <= ev_dst_w.bits.link_up;",
     "        link_up_r       <= d_evt_i.link_up;",
     ("flop link_up_r (sys) reads d_evt_i (dp)",)),
    ("an event the crossing never reads", CDC, "amap_wr: d_evt_i.amap_wr_p,", "amap_wr: 1'b0,",
     ("an input that nothing reads: d_evt_i[",)),
    ("an event the mailbox never sees", CDC, "amap_wr_p: amap_wr_p_r,", "amap_wr_p: 1'b0,",
     ("an output that nothing drives: m_evt_o[",)),
    ("the settings read without their capture", CDC,
     "  assign d_face_o = fw_r;",
     "  assign d_face_o = m_face_i;",
     ("output d_face_o (dp) reads m_face_i (sys)",)),
    ("a window's answer taken straight across", WIN,
     "  assign m_ans_data_o = out_w[ANS_W_P-1:0];",
     "  assign m_ans_data_o = ans_r;",
     ("output m_ctr_ans_o (sys) reads u_ctr.ans_r (dp)",)),
    ("the held bus taken on every datapath cycle", CDC, TAKE,
     "    else                  fw_r <= m_face_i;",
     ("flop fw_r (dp) takes the held bus",)),
    ("the held bus taken on the commit level, in the mailbox's clock", CDC, TAKE,
     "    else if (m_fw_send_i) fw_r <= m_face_i;",
     ("flop fw_r (dp) reads m_fw_send_i (sys)", "flop fw_r (dp) takes the held bus")),
    ("the held bus taken on the request pulse, in the mailbox's clock", CDC, TAKE,
     "    else if (fw_req_p_w) fw_r <= m_face_i;",
     ("flop fw_r (dp) reads fw_send_q_r, m_fw_send_i (sys)", "flop fw_r (dp) takes the held bus")),
    ("the held bus taken while the pulse is low", CDC, TAKE,
     "    else if (!fw_take_p_w) fw_r <= m_face_i;",
     ("flop fw_r (dp) takes the held bus",)),
    ("a datapath flop other than fw_r sampling the held bus", CDC,
     "      ev_dom_r  <= d_evt_i.gptp_domain;",
     "      ev_dom_r  <= m_face_i.identify;",
     ("flop ev_dom_r (dp) reads m_face_i (sys)",)),
    ("a destination reset from the other domain", CDC,
     "    .dest_clk(dp_clk_i), .dest_rst_n(dp_rst_n), .dest_out(d_pub_o), .dest_req());",
     "    .dest_clk(dp_clk_i), .dest_rst_n(sys_rst_n), .dest_out(d_pub_o), .dest_req());",
     ("u_pub.dest_rst_n (dp) reads sys_rst_n (sys)",)),
    ("a source reset from the other domain", CDC,
     "  cdc_pulse u_fw_ack (.src_clk(dp_clk_i), .src_rst_n(dp_rst_n), .src_pulse(fw_take_p_w),",
     "  cdc_pulse u_fw_ack (.src_clk(dp_clk_i), .src_rst_n(sys_rst_n), .src_pulse(fw_take_p_w),",
     ("u_fw_ack.src_rst_n (dp) reads sys_rst_n (sys)",)),
    ("a primitive clocked by a level", CDC,
     "                      .dest_clk(sys_clk_i), .dest_rst_n(sys_rst_n), .dest_pulse(m_fw_ack_p_o));",
     "                      .dest_clk(m_fw_send_i), .dest_rst_n(sys_rst_n), .dest_pulse(m_fw_ack_p_o));",
     ("a clock that is not a clock input: u_fw_ack.dest_clk reads m_fw_send_i",)),
    ("the settings request ended on the falling edge, before cdc_pulse sees it", CDC,
     "  always_ff @(posedge sys_clk_i) begin : fw_req",
     "  always_ff @(negedge sys_clk_i) begin : fw_req",
     ("a flop on the falling edge: flop fw_send_q_r's CLK",)),
    ("the settings request ended by a latch, open while the clock is low", CDC,
     """  always_ff @(posedge sys_clk_i) begin : fw_req
    if (!sys_rst_n) fw_send_q_r <= 1'b0;
    else            fw_send_q_r <= m_fw_send_i;
""",
     """  always_latch begin : fw_req
    if (!sys_clk_i) fw_send_q_r = sys_rst_n & m_fw_send_i;
""",
     ("a cell this check cannot judge: the cell driving fw_send_q_r ($dlatch)",)),
    ("the settings request ended by a flop's asynchronous set", CDC, REQUEST,
     end_w_from("always_ff @(posedge sys_clk_i or posedge m_fw_send_i) if (m_fw_send_i) end_w <= 1'b1; "
                "else end_w <= 1'b0;"),
     ("a cell this check cannot judge: the cell driving end_w ($adff)",)),
    ("the settings request gated by the clock itself", CDC, REQUEST,
     end_w_from("assign end_w = ~sys_clk_i;"),
     ("a clock read as data: u_fw_req.src_pulse (sys) reads sys_clk_i",)),
    ("the settings request ended in a module that stays closed", CDC, REQUEST,
     end_w_from("falling_copy u_copy (.clk_i(sys_clk_i), .d_i(m_fw_send_i), .q_o(end_w));"),
     ("a cell this check cannot judge: the cell driving end_w (falling_copy)",)),
    ("a memory beside the settings request", CDC, REQUEST,
     end_w_from("logic ram_r [16]; assign end_w = ram_r[m_ctr_req_i.q.word[3:0]];\n"
                "  always_ff @(posedge sys_clk_i) if (m_ctr_req_i.req) "
                "ram_r[m_ctr_req_i.q.desc_index[3:0]] <= m_edit_req_i.req;"),
     ("a cell this check cannot judge: the cell driving end_w ($memrd",)),
    ("the settings request in a combinational loop", CDC, REQUEST,
     end_w_from("assign end_w = m_fw_send_i & ~end_w;"),
     ("a combinational loop: the cell driving end_w ($",)),
    ("a raw crossing through two words that feed each other's other bits", CDC,
     """  assign fw_req_p_w = m_fw_send_i & ~fw_send_q_r;
  cdc_pulse u_fw_req (.src_clk(sys_clk_i), .src_rst_n(sys_rst_n), .src_pulse(fw_req_p_w),
                      .dest_clk(dp_clk_i), .dest_rst_n(dp_rst_n), .dest_pulse(fw_take_p_w));
  cdc_pulse u_fw_ack (.src_clk(dp_clk_i), .src_rst_n(dp_rst_n), .src_pulse(fw_take_p_w),
""",
     """  logic [1:0] a_w, b_w;
  assign a_w = {b_w[0], d_evt_i.link_up} & {2{d_evt_i.gptp_domain[0]}};
  assign b_w = ~a_w;
  assign fw_req_p_w = m_fw_send_i & ~fw_send_q_r & ~b_w[0];
  cdc_pulse u_fw_req (.src_clk(sys_clk_i), .src_rst_n(sys_rst_n), .src_pulse(fw_req_p_w),
                      .dest_clk(dp_clk_i), .dest_rst_n(dp_rst_n), .dest_pulse(fw_take_p_w));
  cdc_pulse u_fw_ack (.src_clk(dp_clk_i), .src_rst_n(dp_rst_n), .src_pulse(fw_take_p_w & ~a_w[1]),
""",
     ("a crossing without a primitive: u_fw_req.src_pulse (sys) reads d_evt_i (dp)",)),
    ("a cdc_pulse of the crossing's own, a bare wire", CDC, "\nendmodule\n",
     """
endmodule
(* blackbox = 0, keep_hierarchy = "yes" *)
module cdc_pulse (input wire src_clk, src_rst_n, src_pulse, dest_clk, dest_rst_n, output wire dest_pulse);
  assign dest_pulse = src_pulse;
endmodule
""",
     ("a primitive defined again: cdc_pulse",)),
    ("the same bare wire under an escaped name", CDC, "\nendmodule\n",
     """
endmodule
(* keep_hierarchy = "yes" *)
module \\cdc_pulse (input wire src_clk, src_rst_n, src_pulse, dest_clk, dest_rst_n, output wire dest_pulse);
  assign dest_pulse = src_pulse;
endmodule
""",
     ("a primitive defined again: cdc_pulse",)),
)


def main() -> int:
    """The tracked sources, and with --selftest every plant; the exit status is the verdict."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    checks = failures = 0
    n, found = run()
    checks += 1
    failures += bool(found)
    print(f"{'[ok]  ' if not found else '[FAIL]'} the tracked sources: {n} sinks read their own domain"
          + "".join(f"\n       {f}" for f in found))
    if args.selftest:
        for name, src, old, new, words in PLANTS:
            checks += 1
            text = src.read_text()
            if text.count(old) != 1:
                print(f"[FAIL] {name}: its anchor is not in {src.name} once")
                failures += 1
                continue
            with tempfile.TemporaryDirectory(prefix="split-cdc-plant-") as tmp:
                copy = Path(tmp) / src.name
                copy.write_text(text.replace(old, new) + (KEPT_MODULE if src == CDC else ""))
                _n, got = run(copy if src == CDC else CDC, copy if src == WIN else WIN)
            hits = [next((f for f in got if w in f), None) for w in words]
            caught = all(hits)
            failures += not caught
            print(f"{'[ok]  ' if caught else '[FAIL]'} planted {name}: "
                  + ("".join(f"\n       {h}" for h in hits) if caught
                     else f"not refused by {[w for w, h in zip(words, hits) if not h]}: {got}"))
    print(f"checks: {checks}   failures: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
