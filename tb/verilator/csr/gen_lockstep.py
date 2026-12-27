#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Emit the read-path lockstep top for one CSR shape (lane M5 of #640).

The lockstep leg runs the current hdl/common/csr/milan_csr.sv beside
milan_csr_ref.sv, a frozen copy of the block as dev e8454e27 shipped it, with
the read path that lane M5 restructured. Both instances see the SAME inputs
every cycle and every output of the two is compared every cycle, so the
reference is an oracle for the whole module, not only for the read path.

The top is generated at build time, into the build directory, from the
module's own port list, so it can never omit a port the block grows:
  * every input except aclk/aresetn is a slice of one stimulus vector `stim`
    the harness writes as a whole (randomised) or by field name;
  * every DUT output is a slice of `dout`, which the harness reads by name;
  * `mism[k]` is 1 while output k differs between the two instances.
lockstep_ports.h carries the field tables the harness addresses them by, and
the map's register addresses so random traffic can aim at mapped words.

The reference is refused unless it is the e8454e27 block byte for byte
(module name aside): its SHA-256 with `milan_csr_ref` read back as
`milan_csr` must be REF_SHA256_C.

lockstep_differences.txt lists what differs on purpose: ports and addresses,
each with its reason. The other ports must be the same in both blocks.
`intended[e]` is 1 while entry e differs; the harness refuses an entry that
never does.

usage: gen_lockstep.py <dut.sv> <ref.sv> <differences.txt> <outdir> NAME=VALUE...
       (the NAME=VALUE pairs are the milan_csr parameters of the shape)
"""

import ast
import hashlib
import operator
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

#: SHA-256 of hdl/common/csr/milan_csr.sv at dev e8454e27 (git blob 3392e01a)
REF_SHA256_C = "c3106a1410035f33eef9e634750ffc534be4d04293263bdbfd4ea144dfd523d8"
REF_MODULE_C = "module milan_csr_ref #("
DUT_MODULE_C = "module milan_csr #("
#: inputs the harness drives as ports of their own, never through `stim`
OWN_PORTS_C = ("aclk", "aresetn")
PORT_RE = re.compile(r"^\s*(input|output)\s+(?:wire|logic)?\s*(\[[^\]]+\])?\s*(\w+)\s*,?",
                     re.M)
ADDR_RE = re.compile(r"\b(A_[A-Z0-9_]+)\s*=\s*'h([0-9A-Fa-f]+)")
ARITH = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
         ast.FloorDiv: operator.floordiv}
#: width of `intended`: Verilator gives the harness one 64-bit word for it
MAX_ENTRIES_C = 64

Port = tuple[str, str, int]     # direction, name, width


@dataclass
class Differences:
    """What differs from the frozen block on purpose."""

    ports: list[str] = field(default_factory=list)
    addresses: dict[str, int] = field(default_factory=dict)


def read_differences(text: str, address_map: dict[str, int]) -> Differences:
    """The entries of the list; each has a kind, a name and a reason."""
    listed = Differences()
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        kind, name, reason = (line.split(None, 2) + ["", ""])[:3]
        if kind not in ("port", "address") or not reason:
            raise SystemExit(f"gen_lockstep: not 'port <name> <reason>' or 'address <A_NAME> <reason>': {line!r}")
        if name in listed.ports or name in listed.addresses:
            raise SystemExit(f"gen_lockstep: {name} is listed twice")
        if kind == "port":
            listed.ports.append(name)
        elif name in address_map:
            listed.addresses[name] = address_map[name]
        else:
            raise SystemExit(f"gen_lockstep: {name} is listed and is no address of the block")
    if len(listed.ports) + len(listed.addresses) > MAX_ENTRIES_C:
        raise SystemExit(f"gen_lockstep: more than {MAX_ENTRIES_C} entries; time for a new reference")
    return listed


def check_ports(block: list[Port], reference: list[Port], listed: list[str]) -> None:
    """Refuse a port that differs and is not listed, and a listed one that cannot differ."""
    old = {name for _, name, _ in reference}
    new = [name for _, name, _ in block if name not in old]
    unlisted = [name for name in new if name not in listed]
    if unlisted:
        raise SystemExit(f"gen_lockstep: new and not in the list of differences: {', '.join(unlisted)}")
    if [port for port in block if port[1] in old] != reference:
        raise SystemExit("gen_lockstep: a port of the reference is gone, moved or has another width")
    outputs = {name for direction, name, _ in block if direction == "output"}
    idle = [name for name in listed if name not in new and name not in outputs]
    if idle:
        raise SystemExit(f"gen_lockstep: listed, but no new port and no output: {', '.join(idle)}")


def arith(expr: str, params: dict[str, int]) -> int:
    """Evaluate a port-width bound: integers, parameters, + - * and /."""
    def walk(node: ast.AST) -> int:
        """One node of the bound's expression tree."""
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            return node.value
        if isinstance(node, ast.Name) and node.id in params:
            return params[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in ARITH:
            return ARITH[type(node.op)](walk(node.left), walk(node.right))
        raise ValueError(f"port width bound not understood: {expr!r}")
    return walk(ast.parse(expr.replace("/", "//"), mode="eval").body)


def ports(text: str, params: dict[str, int]) -> list[tuple[str, str, int]]:
    """[(direction, name, width)] of the module header in `text`.

    The header runs from its `)(` line to its own `);` line; a `);` inside a
    port comment does not end it.
    """
    start = re.search(r"^\)\(\s*$", text, re.M)
    end = re.search(r"^\);\s*$", text[start.end():], re.M) if start else None
    if not start or not end:
        raise SystemExit("gen_lockstep: no `)(` ... `);` port header found")
    head = text[start.end():start.end() + end.start()]
    found = []
    for m in PORT_RE.finditer(head):
        width = 1
        if m.group(2):
            hi, lo = m.group(2)[1:-1].split(":")
            width = arith(hi.strip(), params) - arith(lo.strip(), params) + 1
        found.append((m.group(1), m.group(3), width))
    declared = len(re.findall(r"^\s*(?:input|output)\b", head, re.M))
    if len(found) != declared:
        raise SystemExit(f"gen_lockstep: parsed {len(found)} ports of {declared} declared; "
                         f"a port the top omits is an output nobody compares")
    return found


def checked_reference(ref_text: str) -> None:
    """Refuse a reference that is not the frozen e8454e27 block."""
    if ref_text.count(REF_MODULE_C) != 1:
        raise SystemExit(f"gen_lockstep: the reference must declare {REF_MODULE_C!r} once")
    digest = hashlib.sha256(ref_text.replace(REF_MODULE_C, DUT_MODULE_C).encode()).hexdigest()
    if digest != REF_SHA256_C:
        raise SystemExit(f"gen_lockstep: milan_csr_ref.sv is not the e8454e27 block "
                         f"(sha256 {digest}, expected {REF_SHA256_C}); the oracle "
                         f"must be the implementation the lane replaced, unedited")


def word_shown(address: int) -> str:
    """The condition that RDATA shows the word at `address`; a read of any of its four bytes answers the word."""
    return f"(shown_w[15:2] == 14'h{address >> 2:03X})"


def comparison(outs: list[tuple[str, int]], old: set[str], listed: Differences) -> list[str]:
    """The lines that drive mism and intended.

    RDATA belongs to the address of the last answered read, `shown_w`: it is
    excused for the word at a listed address, and only for that one. RVALID
    falls between two reads, so the address in flight is the shown one from its
    first cycle.
    """
    excused = " || ".join(map(word_shown, listed.addresses.values())) or "1'b0"
    lines = ["  reg  [15:0] asked_r, shown_r;",
             "  wire [15:0] shown_w = d_s_axi_rvalid ? asked_r : shown_r;",
             "  always @(posedge aclk) begin",
             "    if (d_s_axi_arready) asked_r <= d_araddr_w;",
             "    shown_r <= shown_w;",
             "  end",
             "  wire rdata_differs_w = d_s_axi_rdata != r_s_axi_rdata;"]
    entries = [f"rdata_differs_w && {word_shown(a)}" for a in listed.addresses.values()]
    for k, (name, _) in enumerate(outs):
        differs = f"(d_{name} != r_{name})"
        if name not in old:
            differs = "1'b0"            # the copy has no such output
        elif name in listed.ports:
            entries.append(differs)
            differs = "1'b0"
        elif name == "s_axi_rdata":
            differs = f"rdata_differs_w && !({excused})"
        lines.append(f"  assign mism[{k}] = {differs};")
    lines += [f"  assign intended[{e}] = {entry};" for e, entry in enumerate(entries)]
    if len(entries) < MAX_ENTRIES_C:
        lines.append(f"  assign intended[{MAX_ENTRIES_C - 1}:{len(entries)}] = '0;")
    return lines


def watched(listed: Differences, old: set[str]) -> list[str]:
    """The names behind the bits of `intended`, in its order: what must be seen to differ."""
    return list(listed.addresses) + [name for name in listed.ports if name in old]


def emit_top(plist: list[Port], old: set[str], listed: Differences, params: dict[str, int]) -> str:
    """The SystemVerilog lockstep top for one shape; `old` are the ports of the reference."""
    ins = [(n, w) for d, n, w in plist if d == "input" and n not in OWN_PORTS_C]
    outs = [(n, w) for d, n, w in plist if d == "output"]
    in_w = sum(w for _, w in ins)
    out_w = sum(w for _, w in outs)
    pmap = ", ".join(f".{k}({v})" for k, v in params.items())
    lines = ["// GENERATED by tb/verilator/csr/gen_lockstep.py - do not edit",
             "`default_nettype none", "module csr_lockstep_top (",
             "  input  wire aclk,", "  input  wire aresetn,",
             f"  input  wire [{in_w - 1}:0] stim,",
             f"  output wire [{out_w - 1}:0] dout,",
             f"  output wire [{len(outs) - 1}:0] mism,",
             f"  output wire [{MAX_ENTRIES_C - 1}:0] intended", ");"]
    for n, w in outs:
        lines.append(f"  wire [{w - 1}:0] d_{n};")
        if n in old:
            lines.append(f"  wire [{w - 1}:0] r_{n};")
    for inst, mod, pre in (("dut", "milan_csr", "d_"), ("ref_i", "milan_csr_ref", "r_")):
        conns = ["    .aclk(aclk)", "    .aresetn(aresetn)"]
        off = 0
        for n, w in ins:
            if n == "s_axi_araddr" and mod == "milan_csr":
                lines.append(f"  wire [15:0] d_araddr_w = 16'(stim[{off} +: {w}]);")
            if n in old or mod == "milan_csr":
                conns.append(f"    .{n}(stim[{off} +: {w}])")
            off += w
        conns += [f"    .{n}({pre}{n})" for n, _ in outs if n in old or mod == "milan_csr"]
        lines.append(f"  {mod} #({pmap}) {inst} (")
        lines.append(",\n".join(conns))
        lines.append("  );")
    off = 0
    for n, w in outs:
        lines.append(f"  assign dout[{off} +: {w}] = d_{n};")
        off += w
    lines += comparison(outs, old, listed)
    lines += ["endmodule", "`default_nettype wire", ""]
    return "\n".join(lines)


def emit_header(plist: list[Port], addrs: list[int], entries: list[str]) -> str:
    """The C++ field tables the harness addresses the vectors by."""
    ins = [(n, w) for d, n, w in plist if d == "input" and n not in OWN_PORTS_C]
    outs = [(n, w) for d, n, w in plist if d == "output"]
    lines = ["// GENERATED by tb/verilator/csr/gen_lockstep.py - do not edit",
             "#pragma once",
             "#include <vector>",
             "struct LockField { const char* name; int off; int width; };"]
    for tag, fields in (("IN", ins), ("OUT", outs)):
        lines.append(f"static const LockField LOCK_{tag}[] = {{")
        off = 0
        for n, w in fields:
            lines.append(f"  {{\"{n}\", {off}, {w}}},")
            off += w
        lines.append("};")
        lines.append(f"static const int LOCK_{tag}_N = {len(fields)};")
        lines.append(f"static const int LOCK_{tag}_W = {off};")
    lines.append("static const unsigned LOCK_ADDRS[] = {")
    lines += [f"  0x{a:03X}u," for a in addrs]
    lines.append("};")
    lines.append(f"static const int LOCK_ADDRS_N = {len(addrs)};")
    names = ", ".join('"' + entry + '"' for entry in entries)
    lines.append(f"static const std::vector<const char*> LOCK_INTENDED = {{{names}}};")
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    """Check the reference, then write the top and the header for one shape."""
    if len(argv) < 5:
        print(__doc__)
        return 2
    dut_text = Path(argv[1]).read_text()
    ref_text = Path(argv[2]).read_text()
    outdir = Path(argv[4])
    params = {}
    for pair in argv[5:]:
        name, value = pair.split("=", 1)
        params[name] = int(value, 0)
    checked_reference(ref_text)
    address_map = {name: int(value, 16) for name, value in ADDR_RE.findall(dut_text)}
    listed = read_differences(Path(argv[3]).read_text(), address_map)
    plist, reference = ports(dut_text, params), ports(ref_text, params)
    check_ports(plist, reference, listed.ports)
    old = {name for _, name, _ in reference}
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "csr_lockstep_top.sv").write_text(emit_top(plist, old, listed, params))
    (outdir / "lockstep_ports.h").write_text(
        emit_header(plist, sorted(set(address_map.values())), watched(listed, old)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
