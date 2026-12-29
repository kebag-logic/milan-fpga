# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Which port of the split placement's clock crossing joins which port of its two neighbours.

KL_mbx_cdc stands between the mailbox and the split datapath. Each part of the control face is one struct type of
KL_mbx_pkg, and a module has at most one port of it in each direction. So the type names the partner, and no list of
joins is kept: the ports are read from the modules' own headers.

A port without a partner, or with two, is refused before the SoC is written. LiteX itself would accept both: it gives
an input that nothing drives a register that stays 0.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

from sv_ports import module_headers, port_list

#: one port with its direction: a struct type of the mailbox's package or plain wires, then one range at most
_PORT = re.compile(r"(input|output)\s+(?:(?:wire|logic)\s+)?(?:(mbx_\w+_t)\b\s*)?(?:\[([^\]]+)\]\s*)?(\w+)")


class Port(NamedTuple):
    """One port of a module: whether the module drives it, its struct type or "", and its range as written or ""."""

    out: bool
    kind: str
    range: str

    def bits(self) -> int:
        """The width of a plain port, whose range must be a number."""
        read = re.fullmatch(r"(\d+):0", self.range or "0:0")
        if self.kind or not read:
            raise ValueError(f"no width can be read from the port type `{self.kind}[{self.range}]`")
        return int(read[1]) + 1


def ports(source: Path, module: str, wanted: str) -> dict[str, Port]:
    """The ports of a module whose declaration holds the pattern `wanted`, by name.

    A port that cannot be read is refused."""
    headers = [header for name, header, _line in module_headers(source.read_text()) if name == module]
    if len(headers) != 1:
        raise ValueError(f"{source.name} holds {len(headers)} modules {module}")
    found = {}
    for entry in re.split(r",(?![^\[]*\])", port_list(headers[0])):
        read = _PORT.fullmatch(entry.strip())
        # a name that shares the declaration before it shows neither type nor direction: never passed over in silence
        if re.match(r"\s*(input|output|inout)\b", entry) and not re.search(wanted, entry):
            continue
        if not read:
            raise ValueError(f"{module}: cannot read the port `{' '.join(entry.split())}`")
        found[read[4]] = Port(read[1] == "output", read[2] or "", read[3] or "")
    return found


def joins(near: dict[str, Port], far: dict[str, Port], plain: dict[str, str]) -> dict[str, str]:
    """The port of `far` that joins each port of `near`: the one of the same struct type and the other direction.

    `plain` names the partner of a port that is no struct. Every port of `near` and every struct port of `far` has
    exactly one partner, or the join is refused by the port's name."""
    joined = {}
    for name, port in near.items():
        hits = [other for other, there in far.items()
                if there.out != port.out and (there.kind == port.kind != "" or plain.get(name) == other)]
        if len(hits) != 1:
            raise ValueError(f"the crossing's port {name} has {len(hits)} partners {hits}, not one")
        if hits[0] in joined.values():
            raise ValueError(f"the crossing's port {name} would join {hits[0]}, which has a partner already")
        joined[name] = hits[0]
    alone = [name for name, port in far.items() if port.kind and name not in joined.values()]
    if alone:
        raise ValueError(f"no port of the crossing joins {', '.join(alone)}")
    return joined


#: KL_mbx_cdc's ports that no neighbour has: the clocks and resets, which the builder binds by name
CLOCKS = ("sys_clk_i", "sys_rst_n", "dp_clk_i", "dp_rst_n")
#: the commit's handshake, the two ports of the crossing that are no struct
HANDSHAKE = {"m_fw_send_i": "fw_send_o", "m_fw_ack_p_o": "fw_ack_p_i"}


def split_ports(hdl: Path) -> dict[str, Port]:
    """milan_datapath's ports of the control face, frames and structs."""
    return ports(hdl / "milan_datapath.sv", "milan_datapath", r"\b[io]_ctl_")


def crossing(hdl: Path) -> tuple[dict[str, Port], dict[str, str], dict[str, str]]:
    """KL_mbx_cdc's ports, and the partner of each: on the control host window's top, and on the split datapath."""
    cdc = ports(hdl / "mailbox/KL_mbx_cdc.sv", "KL_mbx_cdc", "")
    cdc = {name: port for name, port in cdc.items() if name not in CLOCKS}
    window = ports(hdl / "chi/KL_chi_top.sv", "KL_chi_top", r"\bmbx_\w+_t\b|\bfw_(send_o|ack_p_i)\b")
    mailbox_side = {name: port for name, port in cdc.items() if name.startswith("m_")}
    datapath_side = {name: port for name, port in cdc.items() if name not in mailbox_side}
    return cdc, joins(mailbox_side, window, HANDSHAKE), joins(datapath_side, split_ports(hdl), {})
