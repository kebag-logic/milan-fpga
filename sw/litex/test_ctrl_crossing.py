#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The split placement's control face as the SoC builder joins it, read from the Verilog LiteX writes (#1308).

The builder finds the joins by the ports' types (ctrl_crossing.py). This test elaborates its mailbox with a stand-in
for the datapath and compares the nets at the instances with a list of its own.

  J1  each port of KL_mbx_cdc and its partner hang on one net
  J2  no other pair hangs on that net

Each run also plants its defects: in copies of the module headers, which the builder must refuse by the port's name,
and in the builder's joins, which J1 and J2 must catch.
Exit 0 when every check holds and every defect is seen, 1 otherwise.
"""

from __future__ import annotations

import functools
import re
import shutil
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

from bench_verdicts import caught, replaced
import milan_soc
from migen import ClockDomain, ClockSignal, Instance, Module, Signal
from litex.gen.fhdl import verilog

#: What this test wants joined: the port of KL_mbx_cdc, the instance on its other side, and the partner there.
WINDOWS = ("ctr", "amap", "edit", "gsi")
JOINS = (("m_pub_i", "KL_chi_top", "pub_o"), ("m_face_i", "KL_chi_top", "face_o"),
         ("m_fw_send_i", "KL_chi_top", "fw_send_o"), ("m_fw_ack_p_o", "KL_chi_top", "fw_ack_p_i"),
         ("m_evt_o", "KL_chi_top", "evt_i"),
         *((f"m_{w}_req_i", "KL_chi_top", f"{w}_req_o") for w in WINDOWS),
         *((f"m_{w}_ans_o", "KL_chi_top", f"{w}_ans_i") for w in WINDOWS),
         ("d_pub_o", "milan_datapath", "i_ctl_pub"), ("d_face_o", "milan_datapath", "i_ctl_face"),
         ("d_evt_i", "milan_datapath", "o_ctl_evt"),
         *((f"d_{w}_req_o", "milan_datapath", f"i_ctl_{w}_req") for w in WINDOWS),
         *((f"d_{w}_ans_i", "milan_datapath", f"o_ctl_{w}_ans") for w in WINDOWS))
#: The headers the builder reads.
HEADERS = ("milan_datapath.sv", "mailbox/KL_mbx_cdc.sv", "chi/KL_chi_top.sv")


class Joined(Module):
    """The builder's mailbox and crossing, and an instance with the datapath's control ports alone."""

    def __init__(self) -> None:
        for name in ("sys", "milan"):
            setattr(self.clock_domains, f"cd_{name}", ClockDomain(name))
        contract = milan_soc.ctrl_mailbox_contract()
        soc = SimpleNamespace(cpu=SimpleNamespace(name="vexiiriscv"), sys_clk_freq=100_000_000)
        ctl = milan_soc.ctrl_split_signals()
        datapath = SimpleNamespace(ctl=ctl, milan_cd="milan", irq_csr=Signal(), num_streams=1)
        self.submodules.dma = milan_soc.CtrlMailboxDma((contract.window_bytes // 4 - 1).bit_length())
        self.submodules.mailbox = milan_soc.CtrlMailbox(soc, soc.sys_clk_freq, contract, self.dma, dp=datapath)
        self.specials += Instance("milan_datapath", i_axis_clk=ClockSignal("milan"),
                                  **{f"{name[0]}_{name}": signal for name, signal in ctl.items()})
        self.ios = {signal for domain in (self.cd_sys, self.cd_milan) for signal in (domain.clk, domain.rst)}


def nets(text: str, module: str) -> dict[str, str]:
    """The net at each port of the one instance of a module."""
    bodies = re.findall(rf"^{module}\b(.*?)^\);", text, re.M | re.S)
    if len(bodies) != 1:
        raise RuntimeError(f"the SoC holds {len(bodies)} instances of {module}")
    return dict(re.findall(r"\.(\w+)\s*\(\s*([^\s()]+)\s*\)", bodies[0]))


def check() -> dict[str, bool]:
    """Elaborate the join and compare its nets with JOINS."""
    top = Joined()
    text = verilog.convert(top, top.ios, name="joined").main_source
    at = {module: nets(text, module) for module in ("KL_mbx_cdc", "KL_chi_top", "milan_datapath")}
    pairs = [(at["KL_mbx_cdc"].get(port), at[module].get(partner)) for port, module, partner in JOINS]
    used = Counter(net for module in at.values() for net in module.values())
    return {"J1 each port and its partner hang on one net": all(a is not None and a == b for a, b in pairs),
            "J2 no other port hangs on that net": all(used[a] == 2 for a, _ in pairs)}


#: The last port of the datapath's control face, where a plant adds another one before it.
LAST = "  output wire mbx_evt_dp_t       o_ctl_evt"
#: The planted headers: what is wrong, the file, its text, the text instead, and the words the refusal must hold.
REFUSED = (
    ("the crossing loses the settings toward the datapath", HEADERS[1],
     "  output mbx_face_t             d_face_o,", "", "no port of the crossing joins i_ctl_face"),
    ("the crossing loses the settings from the mailbox", HEADERS[1],
     "  input  wire mbx_face_t         m_face_i,", "", "no port of the crossing joins face_o"),
    ("the EDIT answer takes the AMAP answer's type", HEADERS[1],
     "mbx_edit_dp_ans_t d_edit_ans_i", "mbx_amap_dp_ans_t d_edit_ans_i",
     "d_edit_ans_i would join o_ctl_amap_ans, which has a partner already"),
    ("a question that both sides drive", HEADERS[0],
     "input  wire mbx_gsi_dp_req_t   i_ctl_gsi_req", "output wire mbx_gsi_dp_req_t   i_ctl_gsi_req",
     "d_gsi_req_o has 0 partners"),
    ("a second port of one type on the datapath", HEADERS[0],
     LAST, f"  output wire mbx_evt_dp_t o_ctl_more,\n{LAST}", "d_evt_i has 2 partners"),
    ("a new wire of the datapath that nothing joins", HEADERS[0],
     LAST, f"  input wire i_ctl_new,\n{LAST}", "nothing in the split placement joins the datapath's i_ctl_new"),
    ("a port whose declaration cannot be read", HEADERS[1],
     "m_evt_o,", "m_evt_o, m_evt2_o,", "cannot read the port `m_evt2_o`"),
)


def refused(work: Path, what: str, name: str, old: str, new: str, words: str) -> bool:
    """Whether the builder refuses a planted header by the words given."""
    shutil.rmtree(work, ignore_errors=True)
    for header in HEADERS:
        (work / header).parent.mkdir(parents=True, exist_ok=True)
        (work / header).write_text((TRACKED / header).read_text())
    (work / name).write_text(replaced((work / name).read_text(), old, new))
    milan_soc.CTRL_HDL = work
    try:
        check()
        said = "accepted"
    except ValueError as error:
        said = str(error)
    finally:
        milan_soc.CTRL_HDL = TRACKED
    ok = words in said
    print(f"[{'PASS' if ok else 'FAIL'}] planted: {what}: {said}")
    return ok


def swapped(find: Callable, near: dict, far: dict, plain: dict) -> dict:
    """The builder's joins with the answers of two windows exchanged."""
    found = find(near, far, plain)
    if "d_edit_ans_i" in found:
        found["d_edit_ans_i"], found["d_amap_ans_i"] = found["d_amap_ans_i"], found["d_edit_ans_i"]
    return found


def aliased(find: Callable, near: dict, far: dict, plain: dict) -> dict:
    """The builder's joins with one mailbox answer given to two windows."""
    found = find(near, far, plain)
    if "m_edit_ans_o" in found:
        found["m_edit_ans_o"] = found["m_amap_ans_o"]
    return found


def planted(work: Path) -> bool:
    """Every planted defect refused by the builder or caught by the checks."""
    results = [refused(work, *plant) for plant in REFUSED]
    find = milan_soc.ctrl_crossing.joins
    for what, wrong, expected in (("two windows' answers exchanged", swapped, ("J1",)),
                                  ("one answer at two windows", aliased, ("J1", "J2"))):
        milan_soc.ctrl_crossing.joins = functools.partial(wrong, find)
        verdicts = check()
        milan_soc.ctrl_crossing.joins = find
        results.append(caught(what, verdicts, {name for name in verdicts if name.startswith(expected)}))
    return all(results)


def main() -> int:
    """The checks, then the planted defects: the exit code."""
    verdicts = check()
    for title, held in verdicts.items():
        print(f"[{'PASS' if held else 'FAIL'}] {title}")
    with tempfile.TemporaryDirectory(prefix="crossing_") as name:
        passed = planted(Path(name) / "hdl") and all(verdicts.values())
    print(f"RESULT: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1


#: The repository's own headers.
TRACKED = milan_soc.CTRL_HDL

if __name__ == "__main__":
    sys.exit(main())
