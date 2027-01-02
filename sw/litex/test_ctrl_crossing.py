#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The split placement's control face as the SoC builder joins it, read from the Verilog LiteX writes (#1308).

The builder finds the joins by the ports' types (ctrl_crossing.py). This test elaborates its mailbox with a stand-in
for the datapath and compares the nets at the instances with a list of its own.

  J1  each port of KL_mbx_cdc and its partner hang on one net
  J2  no other pair hangs on that net
  J3  the three headers hold no struct port of the mailbox's package beside these, whatever its name
  J4  the mailbox of each configuration has an entry for each stream that the configuration lists, the clock streams
      too, and for no other (#1431)

Each run also plants its defects: in copies of the module headers, which the builder must refuse by the port's name,
in the mailbox's numbers, which it must refuse too, and in the builder's joins, which J1 to J3 must catch, or J4
alone. A sweep declares each port of the join wrongly in every way that the test knows, one at a time, and none may
be accepted.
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
from unittest import mock

import yaml

from bench_verdicts import caught, replaced
import milan_soc
from sv_ports import code_only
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
#: The line of each port that takes part in the join: all of KL_mbx_cdc's, and of the others the structs, the
#: handshake and the two byte streams.
FACE = re.compile(
    r"^\s*(input|output)\s+(wire|logic)?[ ]*(mbx_\w+_t)?[ ]*(\[[^\]\n]+\])?[ ]*"
    r"((?:sys|dp)_(?:clk_i|rst_n)|(?!m_csr_)[md]_\w+_[io]|[io]_ctl_\w+|(?:pub|face|evt|\w+_req|\w+_ans)_[io]|"
    r"fw_send_o|fw_ack_p_i|[rt]x_(?:valid|ready|data|last)_[io])\b[ ]*(,?)", re.M)


class Joined(Module):
    """The builder's mailbox and crossing, and an instance with the datapath's control ports alone.

    The mailbox has the entries of the configuration whose generated folder is given."""

    def __init__(self, entity_gen_dir: str | None = None) -> None:
        for name in ("sys", "milan"):
            setattr(self.clock_domains, f"cd_{name}", ClockDomain(name))
        contract = milan_soc.ctrl_mailbox_contract()
        soc = SimpleNamespace(cpu=SimpleNamespace(name="vexiiriscv"), sys_clk_freq=100_000_000)
        ctl = milan_soc.ctrl_split_signals()
        with mock.patch.object(milan_soc, "add_milan_datapath"):     # MilanNIC without its sources and its instance
            entries = milan_soc.MilanNIC(None, None, entity_gen_dir=entity_gen_dir).mailbox_entries
        datapath = SimpleNamespace(ctl=ctl, milan_cd="milan", irq_csr=Signal(), num_streams=1,
                                   mailbox_entries=entries, entity_gen_dir=entity_gen_dir)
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


def struct_ports() -> set[tuple[str, str]]:
    """Each header line that declares a port of a mailbox type: the module and the port's name."""
    line = re.compile(r"^\s*(?:input|output|inout)\b[^/\n]*\bmbx_\w+_t\b(?:\s*\[[^\]\n]*\])*\s*(\w+)", re.M)
    return {(Path(header).stem, port) for header in HEADERS
            for port in line.findall((milan_soc.CTRL_HDL / header).read_text())}


def listed_streams() -> dict[str, tuple[int, int]]:
    """The sources and sinks of each configuration, counted in the file that a person writes."""
    found = {}
    for path in sorted((milan_soc.REPO_ROOT / "configs").glob("endstation_*.yaml")):
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
        streams, clocking = config["streams"], config["clocking"]
        found[path.stem] = (len(streams["talkers"]) + bool(clocking.get("crf_output")),
                            len(streams["listeners"]) + bool(clocking.get("crf_sink")))
    return found


def built_entries(config: str) -> tuple[int, int]:
    """The source and sink entries of the mailbox that the builder instantiates for a configuration."""
    top = Joined(str(milan_soc.REPO_ROOT / "configs/generated" / config))
    text = verilog.convert(top, top.ios, name="joined").main_source
    given = dict(re.findall(r"\.MBX_(SOURCES|SINKS)_P\s*\(\s*(?:\d+'d)?(\d+)\s*\)", text))
    return int(given["SOURCES"]), int(given["SINKS"])


def entries_held() -> bool:
    """Whether every configuration's mailbox has its own entries. A list without two numbers that differ inside one
    configuration and between two would not show them exchanged or fixed."""
    listed = listed_streams()
    telling = any(sources != sinks for sources, sinks in listed.values()) and len(set(listed.values())) > 1
    return telling and {config: built_entries(config) for config in listed} == listed


def check() -> dict[str, bool]:
    """Elaborate the join and compare its nets with JOINS, and JOINS with the ports the headers declare."""
    top = Joined()
    text = verilog.convert(top, top.ios, name="joined").main_source
    at = {module: nets(text, module) for module in ("KL_mbx_cdc", "KL_chi_top", "milan_datapath")}
    pairs = [(at["KL_mbx_cdc"].get(port), at[module].get(partner)) for port, module, partner in JOINS]
    known = {end for port, module, partner in JOINS if not port.startswith("m_fw_")
             for end in (("KL_mbx_cdc", port), (module, partner))}
    used = Counter(net for module in at.values() for net in module.values())
    return {"J1 each port and its partner hang on one net": all(a is not None and a == b for a, b in pairs),
            "J2 no other port hangs on that net": all(used[a] == 2 for a, _ in pairs),
            "J3 no other struct port of the mailbox's package": struct_ports() <= known,
            "J4 each configuration's mailbox has the entries of its streams": entries_held()}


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
    ("a second port for the settings, under a name of another kind", HEADERS[0],
     LAST, f"  input wire mbx_face_t i_settings,\n{LAST}", "d_face_o has 2 partners ['i_ctl_face', 'i_settings']"),
    ("a mailbox type that no port of the crossing has", HEADERS[0],
     LAST, f"  input wire mbx_ctr_sys_req_t i_question,\n{LAST}", "no port of the crossing joins i_question"),
    ("two sets of settings from the crossing", HEADERS[1],
     "output mbx_face_t             d_face_o", "output mbx_face_t [1:0]       d_face_o",
     "the port d_face_o has the range [1:0], not []"),
    ("two sets of settings at the datapath", HEADERS[0],
     "input  wire mbx_face_t         i_ctl_face", "input  wire mbx_face_t [1:0]   i_ctl_face",
     "the port i_ctl_face has the range [1:0], not []"),
    ("an unpacked array of settings", HEADERS[1],
     "d_face_o,", "d_face_o [2],", "cannot read the port `output mbx_face_t d_face_o [2]`"),
    ("one set of settings where the window has one for each interface", HEADERS[2],
     "output mbx_face_t [MBX_N_IF_C-1:0]", "output mbx_face_t",
     "the port face_o has the range [], not [MBX_N_IF_C-1:0]"),
    ("a frame byte of seven bits into the datapath", HEADERS[0],
     "input  wire [7:0]  i_ctl_tx_data", "input  wire [6:0]  i_ctl_tx_data",
     "the port i_ctl_tx_data is not a plain input of 8 bits"),
    ("a frame byte of nine bits out of the window", HEADERS[2],
     "output logic [7:0]                            tx_data_o", "output logic [8:0]  tx_data_o",
     "the port tx_data_o is not a plain output of 8 bits"),
    ("a frame flag of two bits", HEADERS[0],
     "output wire        o_ctl_rx_last", "output wire [1:0]  o_ctl_rx_last",
     "the port o_ctl_rx_last is not a plain output of 1 bits"),
    ("a question's type at the commit's send", HEADERS[1],
     "input  wire                    m_fw_send_i", "input  wire mbx_ctr_dp_req_t   m_fw_send_i",
     "the crossing's port m_fw_send_i has 0 partners"),
    ("an event's type at the commit's acknowledgement", HEADERS[1],
     "output logic                   m_fw_ack_p_o", "output mbx_evt_dp_t            m_fw_ack_p_o",
     "the crossing's port m_fw_ack_p_o has 0 partners"),
    ("the crossing loses the commit's send", HEADERS[1],
     "  input  wire                    m_fw_send_i,", "", "no port of the crossing joins fw_send_o"),
    ("a port whose declaration cannot be read", HEADERS[1],
     "m_evt_o,", "m_evt_o, m_evt2_o,", "cannot read the port `m_evt2_o`"),
)


def copy_headers(work: Path) -> None:
    """The three headers as they are tracked, under `work`."""
    shutil.rmtree(work, ignore_errors=True)
    for header in HEADERS:
        (work / header).parent.mkdir(parents=True, exist_ok=True)
        (work / header).write_text((TRACKED / header).read_text())


def on_headers(work: Path, name: str, old: str, new: str) -> dict[str, bool]:
    """The checks on a copy of the headers with one text replaced. The builder's refusal is a ValueError."""
    copy_headers(work)
    (work / name).write_text(replaced((work / name).read_text(), old, new))
    milan_soc.CTRL_HDL = work
    try:
        return check()
    finally:
        milan_soc.CTRL_HDL = TRACKED


def refused(what: str, words: str, build: Callable[[], object]) -> bool:
    """Whether the builder refuses a planted defect by the words given."""
    try:
        build()
        said = "accepted"
    except ValueError as error:
        said = str(error)
    ok = words in said
    print(f"[{'PASS' if ok else 'FAIL'}] planted: {what}: {said}")
    return ok


def edits(declared: re.Match, types: set[str]) -> list[str]:
    """Each wrong declaration of one port: gone, turned round, of each other type or none, and of other sizes."""
    direction, wire, kind, size, name, comma = declared.groups(default="")
    turned = {"input": "output", "output": "input"}[direction]
    sizes = {"", "[1:0]", "[6:0]", "[7:0]", "[8:0]", "[MBX_N_IF_C-1:0]"} - {size}
    wrong = [(turned, kind, size, name), (direction, kind, size, f"{name} [2]"),
             *((direction, other, size, name) for other in sorted({*types, ""} - {kind})),
             *((direction, kind, other, name) for other in sorted(sizes))]
    return ["", *(f"{way} {wire} {a_type} {range_} {named}{comma}" for way, a_type, range_, named in wrong)]


def accepted_edits(work: Path, headers: tuple[str, ...]) -> tuple[int, list[str]]:
    """Each port that the join reads in `headers`, declared wrongly in each way, one at a time: how many declarations
    were tried, and those that the builder accepts."""
    # the declarations alone, without comments and padding: each file is read over a thousand times
    tracked = {header: re.sub(r"\s*\n\s*", "\n", re.sub(r"[ \t]+", " ", code_only(
        (TRACKED / header).read_text().partition("\n);")[0]))) + "\n);\nendmodule\n" for header in HEADERS}
    types = {kind for text in tracked.values() for kind in re.findall(r"\bmbx_\w+_t\b", text)}
    copy_headers(work)
    for header, text in tracked.items():
        (work / header).write_text(text)
    accepted, tried = [], 0
    for header in headers:
        text = tracked[header]
        for declared in FACE.finditer(text):
            for edit in edits(declared, types):
                (work / header).write_text(text[:declared.start(1)] + edit + text[declared.end():])
                tried += 1
                try:
                    milan_soc.ctrl_crossing.crossing(work)
                    accepted.append(f"{Path(header).stem}.{declared[5]}: `{edit}`")
                except ValueError:
                    pass
        (work / header).write_text(text)
    milan_soc.ctrl_crossing.crossing(work)
    return tried, accepted


def swept(work: Path) -> bool:
    """Whether the builder refuses every wrong declaration, and the sweep sees a builder that does not look at the
    ports it joins by name."""
    tried, accepted = accepted_edits(work, HEADERS)
    held = not accepted and tried > 1000
    print(f"[{'PASS' if held else 'FAIL'}] planted: {tried} wrong declarations of one port: {len(accepted)} accepted")
    print("".join(f"  {what}\n" for what in accepted), end="")
    look = milan_soc.ctrl_crossing.plain_port
    milan_soc.ctrl_crossing.plain_port = lambda *_: None
    seen = accepted_edits(work, HEADERS[:1])[1]
    milan_soc.ctrl_crossing.plain_port = look
    print(f"[{'PASS' if seen else 'FAIL'}] planted: a builder that trusts its named ports: {len(seen)} accepted")
    return held and bool(seen)


def by_prefix(find: Callable, hdl: Path) -> dict:
    """The builder's ports of the datapath, without a struct port whose name lacks the usual prefix."""
    return {name: port for name, port in find(hdl).items() if name[1:].startswith("_ctl_")}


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
    results = [refused(what, words, functools.partial(on_headers, work, *edit)) for what, *edit, words in REFUSED]
    results.append(swept(work))
    find = milan_soc.ctrl_crossing.joins
    for what, wrong, expected in (("two windows' answers exchanged", swapped, ("J1",)),
                                  ("one answer at two windows", aliased, ("J1", "J2"))):
        milan_soc.ctrl_crossing.joins = functools.partial(wrong, find)
        verdicts = check()
        milan_soc.ctrl_crossing.joins = find
        results.append(caught(what, verdicts, {name for name in verdicts if name.startswith(expected)}))
    find = milan_soc.ctrl_crossing.split_ports
    milan_soc.ctrl_crossing.split_ports = functools.partial(by_prefix, find)
    verdicts = on_headers(work, HEADERS[0], LAST, f"  input wire mbx_face_t i_settings,\n{LAST}")
    milan_soc.ctrl_crossing.split_ports = find
    results.append(caught("a builder that knows a port by its name alone", verdicts,
                          {name for name in verdicts if name.startswith("J3")}))
    form = milan_soc._chi_form
    for what, wrong in (("every image with the contract's sixteen entries", lambda given: {
                             name: value for name, value in given.items() if not name.startswith("MBX_")}
                             | {"MBX_SOURCES_P": 16, "MBX_SINKS_P": 16}),
                        ("the sources given as the sinks", lambda given: given
                             | {"MBX_SOURCES_P": given["MBX_SINKS_P"], "MBX_SINKS_P": given["MBX_SOURCES_P"]})):
        with mock.patch.object(milan_soc, "_chi_form", lambda *args, wrong=wrong, **more: wrong(form(*args, **more))):
            results.append(refused(what, "the image's entity has", check))
            with mock.patch.object(milan_soc, "refuse_other_entries"):      # a builder that does not compare
                verdicts = check()
        results.append(caught(what, verdicts, {name for name in verdicts if name.startswith("J4")}))
    counts = milan_soc.entity_stream_counts
    with mock.patch.object(milan_soc, "entity_stream_counts", lambda _config: counts(None)):
        verdicts = check()
    results.append(caught("every image with the entries of the tracked header", verdicts,
                          {name for name in verdicts if name.startswith("J4")}))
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
