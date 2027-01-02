# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""chi_top.py - emit KL_chi_top.sv, the control host interface wrapper (#1096).

WHY IT IS GENERATED. The wrapper holds KL_mbx, whose datapath side (the
publication block, the face block, its windows and events: over a hundred
ports) is itself generated from sw/mailbox/mailbox.yaml. A hand-written
wrapper would restate that port list and fall behind the next mailbox change.
So the wrapper is two modules:

  hdl/milan/chi/KL_chi_core.sv  hand-written: the bus adapters, the block
                                decode, the CHI block, the CSR master, the
                                record mover and its registers
  hdl/milan/chi/KL_chi_top.sv   this output: KL_chi_core beside KL_mbx

The top takes its parameters and ports from the two port lists themselves:
KL_chi_core's as written in its file, KL_mbx's as the mailbox generator emits
it (mailbox_skeleton.emit_sv_top, the same text gen_mailbox.py writes). Every
port of each is a port of the top under its own name, except the mailbox's
host port, its interrupt, and the clock, the reset and the millisecond tick
both share. The one fact written here is HOST_PORT, which core port drives
which mailbox port; the widths of each pair must be written the same way.

A line of either port list this reader does not understand, a name both
modules use for different ports, or a missing host port is refused by name
(TopError), so the top is never emitted from a port list read wrongly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from chi_model import CORE, REPO, Contract

import mailbox_skeleton  # noqa: E402  (importable once chi_model has put sw/mailbox on the path)

#: KL_chi_core's port -> the KL_mbx port it is wired to inside the top.
HOST_PORT = {
    "mbx_req_o": "host_req_i",
    "mbx_we_o": "host_we_i",
    "mbx_addr_o": "host_addr_i",
    "mbx_wdata_o": "host_wdata_i",
    "mbx_be_o": "host_be_i",
    "mbx_ack_i": "host_ack_o",
    "mbx_rdata_i": "host_rdata_o",
    "mbx_irq_i": "irq_o",
}
#: Ports both modules have, which the top has once and gives to both.
SHARED = ("clk_i", "rst_n", "ms_tick_p_i")

#: A port's kind is a net, a variable, or a struct type of the mailbox's package: an input's type stands behind `wire`.
PORT = re.compile(r"^\s*(input|output)\s+(wire\s+mbx_\w+_t|mbx_\w+_t|wire|logic)\s+(\[[^\]]+\]\s*)?(\w+)\s*,?\s*"
                  r"(//!.*)?$")
#: The type holds no `=` and the default no comma, so a line declaring two parameters is refused, never read as one.
PARAM = re.compile(r"^\s*parameter\s+([^=]+?)\s+(\w+)\s*=\s*([^,]+?)\s*,?\s*(//!.*)?$")
COMMENT = re.compile(r"^\s*(//.*)?$")


class TopError(Exception):
    """A port list the wrapper cannot be derived from."""


@dataclass(frozen=True)
class Port:
    """One port as declared: direction, net kind, range text (may be empty), name, doc comment."""

    direction: str
    kind: str
    width: str
    name: str
    doc: str

    def declaration(self) -> str:
        """The port's declaration in the top, aligned the house way, without its separator."""
        head = f"{self.direction:<6} {self.kind:<5} {self.width}"
        return f"  {head:<45} {self.name}"


def _header(text: str, module: str) -> tuple[list[str], list[str]]:
    """The parameter lines and the port lines of `module` in `text`."""
    start = re.search(rf"^module {module}\b", text, re.M)
    if start is None:
        raise TopError(f"{module}: no module header")
    body = text[start.end():]
    close = body.find("\n);")
    if close < 0:
        raise TopError(f"{module}: the port list does not close")
    head = body[:close]
    if "#(" in head:
        params, ports = head.split(") (", 1) if ") (" in head else (None, None)
        if params is None:
            raise TopError(f"{module}: the parameter list does not close with ') ('")
        params = params.split("#(", 1)[1]
    else:
        params, ports = "", head.split("(", 1)[1]
    return params.splitlines(), ports.splitlines()


def ports(text: str, module: str) -> list[Port]:
    """Every port of `module`, in order; a line that is neither a port nor a comment is refused."""
    _, lines = _header(text, module)
    out = []
    for line in lines:
        m = PORT.match(line)
        if m:
            width = (m[3] or "").strip()
            out.append(Port(m[1], m[2], width, m[4], (m[5] or "").strip()))
        elif not COMMENT.match(line) and line.strip() not in ("import KL_mbx_pkg::*;", "import KL_chi_pkg::*;"):
            raise TopError(f"{module}: a port line this reader does not understand: {line.strip()!r}")
    if not out:
        raise TopError(f"{module}: no ports")
    return out


def parameters(text: str, module: str) -> list[tuple[str, str, str, str]]:
    """(type, name, default, doc) of each parameter of `module`; a line that is neither is refused."""
    lines, _ = _header(text, module)
    out = []
    for line in lines:
        m = PARAM.match(line)
        if m:
            out.append((m[1], m[2], m[3], (m[4] or "").strip()))
        elif not COMMENT.match(line):
            raise TopError(f"{module}: a parameter line this reader does not understand: {line.strip()!r}")
    return out


def _mailbox_text(contract: Contract) -> str:
    """KL_mbx.sv as the mailbox generator emits it for this mailbox contract."""
    return mailbox_skeleton.emit_sv_top(contract.mailbox)


def emit_sv_wrapper(contract: Contract, core_text: str | None = None) -> str:
    """KL_chi_top.sv: KL_chi_core and KL_mbx, every outside port of each forwarded under its own name."""
    core_text = (REPO / CORE).read_text(encoding="utf-8") if core_text is None else core_text
    core = ports(core_text, "KL_chi_core")
    params = parameters(core_text, "KL_chi_core")
    mbx_text = _mailbox_text(contract)
    mbx = ports(mbx_text, "KL_mbx")
    mbx_params = [(kind, f"MBX_{name}", default, doc)
                  for kind, name, default, doc in parameters(mbx_text, "KL_mbx")]
    core_by, mbx_by = {p.name: p for p in core}, {p.name: p for p in mbx}
    for c, m in HOST_PORT.items():
        if c not in core_by or m not in mbx_by:
            raise TopError(f"the host port pair {c} -> {m} is missing from "
                           f"{'KL_chi_core' if c not in core_by else 'KL_mbx'}")
        if core_by[c].width != mbx_by[m].width:
            raise TopError(f"{c} is {core_by[c].width or '1 bit'} but {m} is {mbx_by[m].width or '1 bit'}")
    for name in SHARED:
        if name not in core_by or name not in mbx_by:
            raise TopError(f"{name} is not a port of both modules")
    outside_core = [p for p in core if p.name not in HOST_PORT]
    outside_mbx = [p for p in mbx if p.name not in HOST_PORT.values() and p.name not in SHARED]
    clash = sorted({p.name for p in outside_core} & {p.name for p in outside_mbx})
    if clash:
        raise TopError(f"both modules have the port name(s) {clash}")

    decls = [p.declaration() for p in outside_core + outside_mbx]
    docs = [p.doc for p in outside_core + outside_mbx]
    port_lines = []
    for i, (decl, doc) in enumerate(zip(decls, docs)):
        sep = "," if i < len(decls) - 1 else ""
        port_lines.append(f"{decl}{sep}  {doc}".rstrip())
    param_lines = []
    for i, (ptype, name, default, doc) in enumerate(params + mbx_params):
        sep = "," if i < len(params + mbx_params) - 1 else ""
        param_lines.append(f"  parameter {ptype} {name} = {default}{sep}  {doc}".rstrip())

    wires = [f"  logic {core_by[c].width + ' ' if core_by[c].width else ''}{c.rsplit('_', 1)[0]}_w;"
             f"  //! KL_chi_core.{c} <-> KL_mbx.{m}" for c, m in HOST_PORT.items()]
    core_conn = [f".{p.name}({p.name.rsplit('_', 1)[0]}_w)" if p.name in HOST_PORT else f".{p.name}"
                 for p in core]
    mbx_conn = []
    for p in mbx:
        if p.name in HOST_PORT.values():
            c = next(k for k, v in HOST_PORT.items() if v == p.name)
            mbx_conn.append(f".{p.name}({c.rsplit('_', 1)[0]}_w)")
        else:
            mbx_conn.append(f".{p.name}")
    param_conn = [f".{name}({name})" for _, name, _, _ in params]
    mbx_param_conn = [f".{name.removeprefix('MBX_')}({name})" for _, name, _, _ in mbx_params]

    def wrap(items: list[str], indent: str) -> list[str]:
        """The connections (or parameter overrides), comma-separated, a few to a line."""
        out, line = [], indent
        for i, item in enumerate(items):
            piece = item + ("," if i < len(items) - 1 else "")
            if len(line) + len(piece) + 1 > 112 and line.strip():
                out.append(line.rstrip())
                line = indent
            line += piece + " "
        out.append(line.rstrip())
        return out

    return "\n".join([
        "// SPDX-FileCopyrightText: 2026 Kebag Logic",
        "// SPDX-License-Identifier: CERN-OHL-W-2.0",
        "//",
        "// GENERATED by sw/chi/gen_chi.py (sw/chi/chi_top.py) from hdl/milan/chi/KL_chi_core.sv and the mailbox",
        "// generator's KL_mbx; DO NOT EDIT. Regenerate with: python3 sw/chi/gen_chi.py --write",
        "//---------------------------------------------------------------------------//",
        "//  The control host interface wrapper (#1096): KL_chi_core, the window's bus slave, decode and blocks,",
        "//  beside KL_mbx, the packet mailbox. Every port of each is a port of this module under its own name,",
        "//  except the mailbox's host port and interrupt, which KL_chi_core drives and reads.",
        "//---------------------------------------------------------------------------//",
        "",
        "`default_nettype none",
        "",
        "module KL_chi_top",
        "  import KL_chi_pkg::*;",
        "  import KL_mbx_pkg::*;",
        "#(",
        *param_lines,
        ") (",
        *port_lines,
        ");",
        "",
        *wires,
        "",
        "  KL_chi_core #(",
        *wrap(param_conn, "    "),
        "  ) u_core (",
        *wrap(core_conn, "    "),
        "  );",
        "",
        "  KL_mbx #(",
        *wrap(mbx_param_conn, "    "),
        "  ) u_mbx (",
        *wrap(mbx_conn, "    "),
        "  );",
        "",
        "endmodule : KL_chi_top",
        "",
        "`default_nettype wire",
        "",
    ])

