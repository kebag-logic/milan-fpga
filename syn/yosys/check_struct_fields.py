#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Refuse a field of the datapath's struct inputs that is constant in silicon.

LiteX joins the struct inputs of milan_datapath as whole vectors (scripts/check_struct_inputs.py), so no wiring line
shows a dead field. The values are made in two places, and both are read here as netlists:

  KL_chi_top    with KL_mbx inside it, builds each struct from the registers that the firmware writes
  KL_mbx_cdc    carries it to the datapath's clock

Yosys elaborates each module and folds its constants. A bit of a struct output that is still a constant then is one
that no register and no input can change. A register that nothing loads counts as constant too. The sources are
those of run.sh, so what is judged here is what the gate synthesises.

Which bits a field has is not computed here: a small module sets one field at a time to ones, and the same tools say
which bits are 1.

A field that is constant on purpose needs a line in EXPECTED: the field, the output where it is constant, how many of
its bits, the reason, and the place that records it. The line holds a count, not positions: it excuses that many bits
of that field at that output, whichever they are. A line whose count no longer fits is refused.

Four plants run each time, two in a module. All must be found, and nothing beside them: a field that KL_mbx never
loads, one entry of an array that it holds at 0, a field that KL_mbx_cdc ties, and one that it leaves without a
driver. A plant in a field that is constant already would not show, so each takes a field without a line in EXPECTED.

Its limit: a bit that logic can still move counts as live, whether or not a meaning reaches it. With every load of
KL_mbx's registers removed at once, 61 of the 65 fields are reported. The other four are the `req` bits of the
windows: a write strobe sets them, not a value. A handshake that never starts is not seen either: its start bit can
only hold itself at 0, and Yosys does not fold that. The `split` bench contains the crossing and sees it. And no
netlist shows a field that the firmware never writes.

run.sh calls this as a part of its tied-input gate, in the one shard that runs the structural checks.

    syn/yosys/check_struct_fields.py     exit 0 clean, 1 a constant field or a stale line, 2 it could not judge
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "sw/litex")]

import ctrl_crossing  # noqa: E402
from check_struct_inputs import DATAPATH, Unreadable, struct_inputs  # noqa: E402
from sv_ports import code_only  # noqa: E402

HDL = ROOT / "hdl/milan"
MAILBOX, CROSSING, PACKAGE = (HDL / "mailbox" / f"{name}.sv" for name in ("KL_mbx", "KL_mbx_cdc", "KL_mbx_pkg"))
WINDOW = "KL_chi_top"

#: Fields that are constant on purpose. The key is "PORT.FIELD" of milan_datapath and the "MODULE.PORT" where it is
#: constant, as the finding prints them; the value is the number of constant bits, why, and where that is recorded.
EXPECTED: dict[tuple[str, str], tuple[int, str, str]] = {}


class Plant(NamedTuple):
    """One planted defect. An @ in `old`, `new` and `field` stands for one of `spots`."""

    what: str
    module: str             # the module that is judged
    source: Path            # the file that is changed: the pattern `old` becomes `new`
    old: str
    new: str
    field: str              # the field that is dead then, which stands for each field inside it too
    spots: tuple[str, ...]


PLANTS = (
    Plant("a register of KL_mbx that nothing loads", WINDOW, MAILBOX, r"pub_@_r\[wr_pub_if_r\] <= [^;]+;",
          "pub_@_r[wr_pub_if_r] <= '0;", "i_ctl_pub.@", ("licence", "da_gate", "talker_decl")),
    Plant("a field that KL_mbx_cdc ties", CROSSING.stem, CROSSING, r"assign d_face_o = fw_r;",
          "always_comb begin d_face_o = fw_r; d_face_o.@ = '0; end", "i_ctl_face.@",
          ("restore.busy", "identify", "nvm.dirty")),
    Plant("a field that KL_mbx_cdc leaves without a driver", CROSSING.stem, CROSSING, r"\.d_rq_o\(d_@_req_o\.q\)",
          ".d_rq_o()", "i_ctl_@_req.q", ("ctr", "amap", "edit")),
    Plant("one entry of an array that KL_mbx holds at 0", WINDOW, MAILBOX, r"pub_o\[i\]\.@\[e\] = ",
          "pub_o[i].@[e] = (e == 0) ? '0 : ", "i_ctl_pub.@", ("src_sid", "sid")),
)

Bits = list[int | str]
#: The constant bits of each field that has some, and how many bits the field has, by the key of EXPECTED.
Found = dict[tuple[str, str], tuple[int, int]]


class Judged(NamedTuple):
    """One struct output that is read: the module, its port, and the datapath's input it feeds."""

    module: str
    port: str
    feeds: str
    kind: str


def run(command: list[str], what: str) -> str:
    """The output of a tool that must succeed."""
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode:
        raise Unreadable(f"{what}: {(done.stderr or done.stdout).strip()[-600:]}")
    return done.stdout


def recipe(top: str) -> tuple[list[str], list[str]]:
    """The options and the sources with which run.sh reads `top`."""
    rows = [row.split("=", 1) for row in run(["bash", str(ROOT / "syn/yosys/run.sh"), "--emit", top],
                                             f"run.sh --emit {top}").splitlines()]
    options = [f"-D{value}" for key, value in rows if key == "define"]
    return options + [f"-I{value}" for key, value in rows if key == "incdir"], [v for k, v in rows if k == "src"]


def netlist(top: str, options: list[str], sources: list[str], work: Path) -> dict[str, Bits]:
    """The bits of each output of `top` after the constants are folded: a net's number, or "0", "1" or "x".

    The register arrays are taken apart first: behind a memory cell nothing is folded, and KL_mbx keeps most of its
    fields in arrays with one entry for each interface."""
    work.mkdir()
    (work / "top.v").write_text(run(["sv2v", f"--top={top}", *options, *sources], f"sv2v {top}"))
    run(["yosys", "-q", "-p", f"read_verilog {work}/top.v; hierarchy -check -top {top}; proc; flatten; opt; "
         f"memory; opt -full; write_json {work}/top.json"], f"yosys {top}")
    ports = json.loads((work / "top.json").read_text())["modules"][top]["ports"]
    return {name: port["bits"] for name, port in ports.items() if port["direction"] == "output"}


def struct_fields(package: str) -> dict[str, list[str]]:
    """The fields of each packed struct in the package's text; a field of a struct type gives FIELD.FIELD."""
    fields: dict[str, list[str]] = {}
    for body, name in re.findall(r"typedef\s+struct\s+packed\s*\{([^}]*)\}\s*(\w+)\s*;", code_only(package)):
        members = [entry.split() for entry in re.sub(r"\[[^\]]*\]", " ", body).split(";") if entry.strip()]
        if any(len(member) != 2 for member in members):
            raise Unreadable(f"a field of {name}")
        fields[name] = [leaf for kind, member in members
                        for leaf in ([f"{member}.{inner}" for inner in fields[kind]] if kind in fields else [member])]
    return fields


def field_bits(kinds: set[str], work: Path) -> dict[str, dict[str, list[int]]]:
    """The bits of each field of each type, as the tools place them."""
    fields = struct_fields(PACKAGE.read_text())
    probes = [(kind, field) for kind in sorted(kinds) for field in fields[kind]]
    ports = ", ".join(f"output {kind} p{at}" for at, (kind, _) in enumerate(probes))
    body = "\n".join(f"always_comb begin p{at} = '0; p{at}.{field} = '1; end" for at, (_, field) in enumerate(probes))
    source = work / "struct_probe.sv"
    source.write_text(f"module struct_probe import KL_mbx_pkg::*; ({ports});\n{body}\nendmodule\n")
    bits = netlist("struct_probe", [], [str(PACKAGE), str(source)], work / "probe")
    placed: dict[str, dict[str, list[int]]] = {kind: {} for kind in kinds}
    for at, (kind, field) in enumerate(probes):
        placed[kind][field] = [place for place, bit in enumerate(bits[f"p{at}"]) if bit == "1"]
    for kind, by_field in placed.items():       # a field that is missed would never be reported
        width = len(bits[next(f"p{at}" for at, probe in enumerate(probes) if probe[0] == kind)])
        if sorted(bit for places in by_field.values() for bit in places) != list(range(width)):
            raise Unreadable(f"the fields of {kind} do not cover its {width} bits once each")
    return placed


def judged() -> list[Judged]:
    """The outputs that make the datapath's struct inputs: the crossing's, and the window's that feed the crossing."""
    cdc, to_window, to_datapath = ctrl_crossing.crossing(HDL)
    inputs = struct_inputs(DATAPATH.read_text())
    if sorted(partner for name, partner in to_datapath.items() if cdc[name].out) != sorted(inputs):
        raise Unreadable(f"KL_mbx_cdc does not drive exactly the struct inputs {', '.join(inputs)}")
    rows = [Judged(CROSSING.stem, name, partner, cdc[name].kind) for name, partner in to_datapath.items()
            if cdc[name].out]
    for name, partner in to_window.items():
        if cdc[name].kind and not cdc[name].out:        # m_pub_i takes the window's pub_o and leaves as d_pub_o
            feeds = to_datapath[f"d_{name.removeprefix('m_').removesuffix('_i')}_o"]
            rows.append(Judged(WINDOW, partner, feeds, cdc[name].kind))
    if len(rows) != 2 * len(inputs):
        raise Unreadable(f"{len(rows)} struct outputs feed the {len(inputs)} struct inputs, not two for each")
    return rows


def constant_fields(rows: list[Judged], outputs: dict[str, Bits], places: dict[str, dict[str, list[int]]]) -> Found:
    """The fields of `rows` that hold a constant bit."""
    found = {}
    for row in rows:
        bits = outputs[row.port]
        if len(bits) != sum(len(own) for own in places[row.kind].values()):
            raise Unreadable(f"{row.module}.{row.port} has {len(bits)} bits, not one {row.kind}")
        for field, own in places[row.kind].items():
            dead = [bits[at] for at in own if isinstance(bits[at], str)]
            if dead:
                found[f"{row.feeds}.{field}", f"{row.module}.{row.port}"] = len(dead), len(own)
    return found


def overlap(one: str, other: str) -> bool:
    """Whether the two are the same field, or one holds the other."""
    return f"{one}.".startswith(f"{other}.") or f"{other}.".startswith(f"{one}.")


def spotted(plant: Plant, expected: dict[tuple[str, str], tuple[int, str, str]]) -> Plant:
    """`plant` at the first of its spots whose field has no line in `expected`."""
    for spot in plant.spots:
        field = plant.field.replace("@", spot)
        if not any(overlap(field, name) for name, _ in expected):
            return plant._replace(old=plant.old.replace("@", re.escape(spot)), new=plant.new.replace("@", spot),
                                  field=field)
    raise Unreadable(f"each spot of the plant `{plant.what}` has a line in EXPECTED: give it another")


def spotted_plants() -> list[Plant]:
    """The plants of this run. A made-up line for the field that a plant takes must move the plant away."""
    plants = [spotted(plant, EXPECTED) for plant in PLANTS]
    for plant, at in zip(PLANTS, plants):
        made_up = {(plant.field.replace("@", plant.spots[0]), at.module): (1, "made up", "nowhere")}
        if overlap(spotted(plant, made_up).field, next(iter(made_up))[0]):
            raise Unreadable(f"the plant `{plant.what}` stays in a field with a line in EXPECTED")
    return plants


def planted(plants: list[Plant], sources: list[str], work: Path) -> list[str]:
    """`sources` with a copy of each file that a plant changes."""
    work.mkdir()
    for plant in plants:
        copy = work / plant.source.name
        text, hits = re.subn(plant.old, lambda _, new=plant.new: new,
                             (copy if copy.exists() else plant.source).read_text())
        if hits != 1 or not {str(plant.source), str(copy)} & set(sources):
            raise Unreadable(f"{plant.source.name} has {hits} places for the plant `{plant.what}`, not one")
        copy.write_text(text)
        sources = [str(copy) if name == str(plant.source) else name for name in sources]
    return sources


def misjudged(plants: list[Plant], tree: Found, found: Found) -> list[str]:
    """The `plants` that `found` lacks, and what it holds beside them and the findings of the `tree`."""
    new = [name for (name, place), bits in found.items() if tree.get((name, place)) != bits]
    fields = {plant.field: plant.what for plant in plants}
    lost = [what for field, what in fields.items() if not any(f"{name}.".startswith(f"{field}.") for name in new)]
    beside = [name for name in new if not any(f"{name}.".startswith(f"{field}.") for field in fields)]
    return [f"plant not found: {what}" for what in lost] + [f"found beside the plants: {name}" for name in beside]


def judge(work: Path) -> tuple[Found, list[str]]:
    """The constant fields of the tree, and what is wrong with the verdict on the plants."""
    rows = judged()
    recipes = {top: recipe(top) for top in (WINDOW, CROSSING.stem)}
    plants = {top: [plant for plant in spotted_plants() if plant.module == top] for top in recipes}
    jobs = [(top, sources) for top, (_, sources) in recipes.items()]
    jobs += [(top, planted(plants[top], sources, work / f"plants_{top}")) for top, (_, sources) in recipes.items()]
    with ThreadPoolExecutor() as pool:
        placed = pool.submit(field_bits, {row.kind for row in rows}, work)
        nets = [pool.submit(netlist, top, recipes[top][0], sources, work / f"job{at}")
                for at, (top, sources) in enumerate(jobs)]
        found = [constant_fields([row for row in rows if row.module == top], net.result(), placed.result())
                 for (top, _), net in zip(jobs, nets)]
    tree = {key: bits for one in found[:len(recipes)] for key, bits in one.items()}
    return tree, [line for top, one in zip(recipes, found[len(recipes):]) for line in misjudged(plants[top], tree, one)]


def report(found: Found) -> int:
    """Print each constant field, with its reason where EXPECTED has one that fits, and count what is refused."""
    refused = 0
    for (name, place), (dead, bits) in found.items():
        words = f"{name}: {dead} of {bits} bits constant at {place}"
        excused, why, where = EXPECTED.get((name, place), (0, "", ""))
        if excused == dead and why.strip() and where.strip():
            print(f"  [expected] {words}\n            why:       {why}\n            recorded:  {where}")
            continue
        refused += 1
        print(f"  [WARNING] {words}  - dead in silicon, whatever a bench says")
        if (name, place) in EXPECTED:
            print(f"            its line in EXPECTED does not fit: {excused} bits, why `{why}`, record `{where}`")
    for name, place in EXPECTED:
        if (name, place) not in found:
            refused += 1
            print(f"  [STALE]   {name} is in EXPECTED for {place}, and it is not constant there")
    return refused


def main() -> int:
    """Judge the tree and the plants, and print the verdict with the time it took."""
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory() as folder:
            found, dead = judge(Path(folder))
    except (Unreadable, ValueError, OSError) as refusal:
        print(f"check_struct_fields: could not judge: {refusal}")
        return 2
    refused = report(found)
    for line in dead:
        print(f"check_struct_fields: {line}")
    print(f"struct fields: constant {len(found)}   refused: {refused}   plants: {len(PLANTS)}   "
          f"time: {time.monotonic() - started:.0f} s")
    if refused:
        print("STRUCT-FIELD GATE: FAIL. Drive the field where it is made, or give it a line in EXPECTED in "
              "syn/yosys/check_struct_fields.py.")
    return 2 if dead else int(bool(refused))


if __name__ == "__main__":
    sys.exit(main())
