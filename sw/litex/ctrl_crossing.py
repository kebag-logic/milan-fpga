# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Which port of the split placement's clock crossing joins which port of its two neighbours.

KL_mbx_cdc stands between the mailbox and the split datapath. Each part of the control face is one struct type of
KL_mbx_pkg, and a module has at most one port of it in each direction. So the type names the partner, and no list of
joins is kept: the ports are read from the modules' own headers.

A port of one of these types is found by its type, whatever its name. Refused before the SoC is written are a port
without a partner or with two, a port that is an array where one value is wanted, and a frame port of another width
than the bytes it carries. LiteX itself would accept them all: it gives an input that nothing drives a register that
stays 0, and it does not know the width of an instance's port.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

from sv_ports import module_headers, port_list

#: a port of one of the package's struct types, for ports(): its name says nothing about which ports there are
STRUCT = r"\bmbx_\w+_t\b"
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

    `plain` names the partner of a port that is no struct, and neither of the two may be one. Every port of `near` and
    of `far` has exactly one partner, or the join is refused by the port's name."""
    joined = {}
    for name, port in near.items():
        hits = [other for other, there in far.items()
                if (there.out, there.kind) == (not port.out, port.kind) and (port.kind or plain.get(name) == other)]
        if len(hits) != 1:
            raise ValueError(f"the crossing's port {name} has {len(hits)} partners {hits}, not one")
        if hits[0] in joined.values():
            raise ValueError(f"the crossing's port {name} would join {hits[0]}, which has a partner already")
        joined[name] = hits[0]
    alone = [name for name in far if name not in joined.values()]
    if alone:
        raise ValueError(f"no port of the crossing joins {', '.join(alone)}")
    return joined


#: KL_mbx_cdc's ports that no neighbour has: the clocks and resets, which the builder binds by name
CLOCKS = ("sys_clk_i", "sys_rst_n", "dp_clk_i", "dp_rst_n")
#: the commit's handshake, the two ports of the crossing that are no struct
HANDSHAKE = {"m_fw_send_i": "fw_send_o", "m_fw_ack_p_o": "fw_ack_p_i"}
#: the range of the window's ports: one value for each interface of the contract, of which the builder accepts one
PER_INTERFACE = "MBX_N_IF_C-1:0"
#: the wires of a byte stream and their bits. `ready` runs against the others
FRAME_BITS = {"valid": 1, "ready": 1, "data": 8, "last": 1}


def ranged(found: dict[str, Port], wanted: str) -> dict[str, Port]:
    """The ports unchanged, each of which must have the range `wanted`, "" for one value."""
    for name, port in found.items():
        if port.range != wanted:
            raise ValueError(f"the port {name} has the range [{port.range}], not [{wanted}]")
    return found


def plain_port(found: dict[str, Port], name: str, out: bool, bits: int) -> None:
    """Refuse a module without the plain port `name` of this direction and width."""
    port = found.get(name)
    if port is None or port.kind or port.out != out or port.bits() != bits:
        raise ValueError(f"the port {name} is not a plain {'output' if out else 'input'} of {bits} bits")


def frames(datapath: dict[str, Port], window: dict[str, Port]) -> None:
    """Refuse the split datapath's plain ports unless they are the two byte streams, and the window has their other
    ends: `o_ctl_rx_data` goes to `rx_data_i`, and `tx_data_o` to `i_ctl_tx_data`."""
    left = {name for name, port in datapath.items() if not port.kind}
    for way in ("rx", "tx"):
        for wire, bits in FRAME_BITS.items():
            out = (way == "rx") != (wire == "ready")
            name = f"{'o' if out else 'i'}_ctl_{way}_{wire}"
            plain_port(datapath, name, out, bits)
            plain_port(window, f"{way}_{wire}_{'i' if out else 'o'}", not out, bits)
            left.discard(name)
    if left:
        raise ValueError(f"nothing in the split placement joins the datapath's {', '.join(sorted(left))}")


def split_ports(hdl: Path) -> dict[str, Port]:
    """milan_datapath's ports of the control face: the frames, and every struct of the mailbox's package."""
    found = ports(hdl / "milan_datapath.sv", "milan_datapath", rf"\b[io]_ctl_|{STRUCT}")
    ranged({name: port for name, port in found.items() if port.kind}, "")
    return found


def crossing(hdl: Path) -> tuple[dict[str, Port], dict[str, str], dict[str, str]]:
    """KL_mbx_cdc's ports, and the partner of each: on the control host window's top, and on the split datapath."""
    cdc = ports(hdl / "mailbox/KL_mbx_cdc.sv", "KL_mbx_cdc", "")
    for name in CLOCKS:
        plain_port(cdc, name, False, 1)
    cdc = ranged({name: port for name, port in cdc.items() if name not in CLOCKS}, "")
    handshake = "|".join(HANDSHAKE.values())
    window = ranged(ports(hdl / "chi/KL_chi_top.sv", "KL_chi_top", rf"{STRUCT}|\b({handshake})\b"), PER_INTERFACE)
    datapath = split_ports(hdl)
    frames(datapath, ports(hdl / "chi/KL_chi_top.sv", "KL_chi_top", r"\b[rt]x_\w+_[io]\b"))
    structs = {name: port for name, port in datapath.items() if port.kind}
    mailbox_side = {name: port for name, port in cdc.items() if name.startswith("m_")}
    datapath_side = {name: port for name, port in cdc.items() if name not in mailbox_side}
    return cdc, joins(mailbox_side, window, HANDSHAKE), joins(datapath_side, structs, {})
