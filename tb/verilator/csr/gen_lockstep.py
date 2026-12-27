#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Emit the read-path lockstep top for one CSR shape (lane M5 of #640).

The lockstep leg runs the current hdl/common/csr/milan_csr.sv beside
milan_csr_ref.sv, a frozen copy of the block as dev e8454e27 shipped it, with
the read path that lane M5 restructured. Both instances see the SAME inputs
every cycle and every output of the two is compared every cycle, so the
reference is an oracle for the whole module, not only for the read path.

The top is generated at build time, into the build directory. The port lists,
the widths and the register addresses come from Verilator's own reading of the
two modules (`--json-only`), so no form of a declaration can hide a port:
  * every input except aclk/aresetn is a slice of one stimulus vector `stim`
    the harness writes as a whole (randomised) or by field name;
  * every DUT output is a slice of `dout`, which the harness reads by name;
  * `mism[k]` is 1 while output k differs between the two instances.
lockstep_ports.h carries the field tables the harness addresses them by, and
the map's register addresses so random traffic can aim at mapped words.

The reference is refused unless it is the e8454e27 block byte for byte
(module name aside): its SHA-256 with `milan_csr_ref` read back as
`milan_csr` must be REF_SHA256_C.

lockstep_differences.txt lists what differs on purpose. Every other port must
be the same in both modules. The harness excuses a listed word or output, and
fails when it never differs.

usage: gen_lockstep.py <ref.sv> <differences.txt> <outdir> NAME=VALUE...
       (<outdir> holds the two trees, Vmilan_csr.tree.json and
       Vmilan_csr_ref.tree.json; the NAME=VALUE pairs are the parameters)
"""

import hashlib
import json
import re
import sys
from pathlib import Path

#: SHA-256 of hdl/common/csr/milan_csr.sv at dev e8454e27 (git blob 3392e01a)
REF_SHA256_C = "c3106a1410035f33eef9e634750ffc534be4d04293263bdbfd4ea144dfd523d8"
REF_MODULE_C = "module milan_csr_ref #("
DUT_MODULE_C = "module milan_csr #("
#: inputs the harness drives as ports of their own, never through `stim`
OWN_PORTS_C = ("aclk", "aresetn")

Port = tuple[str, int]     # direction, width


def refuse(why: str) -> None:
    """End the run: this pair of modules or this list cannot be judged."""
    raise SystemExit(f"gen_lockstep: {why}")


def elaborated(tree_path: Path) -> tuple[dict[str, Port], list[int]]:
    """({name: (direction, width)} of the ports, the register addresses) of the module in Verilator's tree."""
    tree = json.loads(tree_path.read_text())
    types = {node["addr"]: node for node in tree["miscsp"][0]["typesp"]}
    ports, addresses = {}, set()
    for node in tree["modulesp"][0]["stmtsp"]:
        if node["type"] != "VAR":
            continue
        name, direction = node["name"], node["direction"]
        if direction != "NONE":
            shape = types[node["dtypep"]]
            if direction not in ("INPUT", "OUTPUT") or shape["type"] != "BASICDTYPE":
                refuse(f"{name} is no plain input or output")
            high, low = map(int, shape.get("range", "0:0").split(":"))
            ports[name] = (direction, high - low + 1)
        elif name.startswith("A_") and node["varType"] == "LPARAM":
            addresses.add(int(node["valuep"][0]["name"].split("'h")[1], 16))
    return ports, sorted(addresses)


def read_differences(text: str) -> list[str]:
    """What the list names: ports, and addresses as 0x120. Each line has a reason."""
    listed = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        name, *reason = line.split(None, 1)
        if name.startswith("0x"):
            if not re.fullmatch(r"0x[0-9A-Fa-f]{1,4}", name):
                refuse(f"{name} is not an address like 0x120")
            if int(name, 16) % 4:
                refuse(f"{name} is not the address of a word")
            name = f"0x{int(name, 16):03X}"
        if not reason:
            refuse(f"{name} is listed without a reason")
        if name in listed:
            refuse(f"{name} is listed twice")
        listed.append(name)
    return listed


def check_ports(block: dict[str, Port], reference: dict[str, Port], listed: list[str]) -> None:
    """Refuse a port that differs and is not listed, and a listed name that cannot differ on purpose."""
    for name, port in reference.items():
        if block.get(name) != port:
            refuse(f"{name} of the reference is gone or has another direction or width")
    for name in block:
        if name not in reference and name not in listed:
            refuse(f"{name} is new and not in the list of differences")
    for name in listed:
        if name.startswith("s_axi_"):
            refuse(f"{name} belongs to the bus and is always compared; list the address of the word")
        new = name in block and name not in reference
        if not (name.startswith("0x") or new or block.get(name, ("", 0))[0] == "OUTPUT"):
            refuse(f"{name} is listed, but is no new port and no output")


def checked_reference(ref_text: str) -> None:
    """Refuse a reference that is not the frozen e8454e27 block."""
    if ref_text.count(REF_MODULE_C) != 1:
        refuse(f"the reference must declare {REF_MODULE_C!r} once")
    digest = hashlib.sha256(ref_text.replace(REF_MODULE_C, DUT_MODULE_C).encode()).hexdigest()
    if digest != REF_SHA256_C:
        refuse(f"milan_csr_ref.sv is not the e8454e27 block (sha256 {digest}, expected {REF_SHA256_C}); "
               f"the oracle must be the implementation the lane replaced, unedited")


def fields(ports: dict[str, Port], direction: str) -> list[tuple[str, int]]:
    """[(name, width)] of the ports that travel in a vector."""
    return [(name, width) for name, (way, width) in ports.items() if way == direction and name not in OWN_PORTS_C]


def emit_top(block: dict[str, Port], reference: dict[str, Port], params: dict[str, int]) -> str:
    """The SystemVerilog lockstep top for one shape."""
    ins, outs = fields(block, "INPUT"), fields(block, "OUTPUT")
    in_w = sum(w for _, w in ins)
    out_w = sum(w for _, w in outs)
    pmap = ", ".join(f".{k}({v})" for k, v in params.items())
    lines = ["// GENERATED by tb/verilator/csr/gen_lockstep.py - do not edit",
             "`default_nettype none", "module csr_lockstep_top (",
             "  input  wire aclk,", "  input  wire aresetn,",
             f"  input  wire [{in_w - 1}:0] stim,",
             f"  output wire [{out_w - 1}:0] dout,",
             f"  output wire [{len(outs) - 1}:0] mism", ");"]
    for n, w in outs:
        lines.append(f"  wire [{w - 1}:0] d_{n}, r_{n};")
    for inst, mod, pre, ports in (("dut", "milan_csr", "d_", block), ("ref_i", "milan_csr_ref", "r_", reference)):
        conns = ["    .aclk(aclk)", "    .aresetn(aresetn)"]
        off = 0
        for n, w in ins:
            if n in ports:
                conns.append(f"    .{n}(stim[{off} +: {w}])")
            off += w
        conns += [f"    .{n}({pre}{n})" for n, _ in outs if n in ports]
        lines.append(f"  {mod} #({pmap}) {inst} (")
        lines.append(",\n".join(conns))
        lines.append("  );")
    off = 0
    for k, (n, w) in enumerate(outs):
        lines.append(f"  assign dout[{off} +: {w}] = d_{n};")
        differs = f"(d_{n} != r_{n})" if n in reference else "1'b0"   # a new output has nothing to differ from
        lines.append(f"  assign mism[{k}] = {differs};")
        off += w
    lines += ["endmodule", "`default_nettype wire", ""]
    return "\n".join(lines)


def emit_header(block: dict[str, Port], reference: dict[str, Port], addrs: list[int], listed: list[str]) -> str:
    """The C++ tables: the fields of the vectors, the map's addresses, and what the list excuses."""
    lines = ["// GENERATED by tb/verilator/csr/gen_lockstep.py - do not edit",
             "#pragma once", "#include <vector>",
             "struct LockField { const char* name; int off; int width; bool listed; };"]
    for tag, table in (("IN", fields(block, "INPUT")), ("OUT", fields(block, "OUTPUT"))):
        lines.append(f"static const LockField LOCK_{tag}[] = {{")
        off = 0
        for n, w in table:
            lines.append(f"  {{\"{n}\", {off}, {w}, {str(n in listed and n in reference).lower()}}},")
            off += w
        lines.append("};")
        lines.append(f"static const int LOCK_{tag}_N = {len(table)};")
        lines.append(f"static const int LOCK_{tag}_W = {off};")
    lines.append("static const unsigned LOCK_ADDRS[] = {")
    lines += [f"  0x{a:03X}u," for a in addrs]
    lines.append("};")
    lines.append(f"static const int LOCK_ADDRS_N = {len(addrs)};")
    words = ", ".join(name + "u" for name in listed if name.startswith("0x"))
    lines.append(f"static const std::vector<unsigned> LOCK_LISTED_WORDS = {{{words}}};")
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    """Check the reference and the list, then write the top and the header for one shape."""
    if len(argv) < 4:
        print(__doc__)
        return 2
    outdir = Path(argv[3])
    params = {}
    for pair in argv[4:]:
        name, value = pair.split("=", 1)
        params[name] = int(value, 0)
    checked_reference(Path(argv[1]).read_text())
    listed = read_differences(Path(argv[2]).read_text())
    block, addrs = elaborated(outdir / "Vmilan_csr.tree.json")
    reference, _ = elaborated(outdir / "Vmilan_csr_ref.tree.json")
    check_ports(block, reference, listed)
    (outdir / "csr_lockstep_top.sv").write_text(emit_top(block, reference, params))
    (outdir / "lockstep_ports.h").write_text(emit_header(block, reference, addrs, listed))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
