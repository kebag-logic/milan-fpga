#!/usr/bin/env python3
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Reviewer probe for FPGA-gPTP #116: the input cones of the Announce
context registers, before and after the change, in generic gates.

What it does
    For each source tree given, converts the engine RTL to Verilog with sv2v
    into a work directory, synthesises it with yosys into generic gates
    without ABC (`synth -flatten -noabc`), writes the netlist as JSON, and
    walks the combinational input cone of every bit of `ann_fin_wait_r` and
    `ann_ctx_busy_r` back to flip-flops, memories and ports. It prints, per
    register bit, the cone's cell count by type, its leaf count and its depth
    in cells. The source trees are only read.

Why
    The change claims to add no logic: one AND input leaves the countdown's
    load condition and the reservation register is untouched. Counting the
    cones of the two registers on both trees checks that claim without a
    vendor tool.

Usage
    cone_check.py --work DIR LABEL=TREE [LABEL=TREE ...]
"""
import argparse
import collections
import json
import re
import subprocess
import sys
from pathlib import Path

RTL = ["ucpu/gptp_ucpu_pkg.sv", "ucpu/KL_gptp_ucpu.sv",
       "wire/KL_gptp_rx_parser.sv", "wire/KL_gptp_tx_slot.sv",
       "common/KL_gptp_timer.sv", "top/KL_gptp_engine.sv"]
REGS = ("ann_fin_wait_r", "ann_ctx_busy_r")


def synth(tree: Path, work: Path) -> dict:
    """sv2v then yosys generic synthesis; return the JSON netlist."""
    work.mkdir(parents=True, exist_ok=True)
    (work / "gptp_ucode.hex").write_bytes(
        (tree / "tb/verilator/engine/gptp_ucode.hex").read_bytes())
    subprocess.run(["sv2v", "-w", "engine.v",
                    *[str(tree / "hdl" / f) for f in RTL]],
                   cwd=work, check=True)
    v = (work / "engine.v").read_text()
    # sv2v keeps simulation-only checks as $display("%0t", $time); yosys
    # rejects that pair and synthesis drops $display, so print a constant.
    (work / "engine.v").write_text(v.replace("$time", "0")
                                   .replace("%0t", "%0d"))
    subprocess.run(["yosys", "-q", "-l", "yosys.log", "-p",
                    "read_verilog engine.v; "
                    "synth -top KL_gptp_engine -flatten -noabc; "
                    "write_json net.json"], cwd=work, check=True)
    return json.loads((work / "net.json").read_text())


def cones(net: dict) -> list:
    """Per bit of each register in REGS: (name, ff type, cells, leaves,
    depth)."""
    mod = net["modules"]["KL_gptp_engine"]
    driver, cells = {}, mod["cells"]
    for cname, c in cells.items():
        for port, bits in c["connections"].items():
            if c["port_directions"].get(port) == "output":
                for b in bits:
                    driver[b] = cname
    seq = re.compile(r"DFF|DLATCH|MEM|\$mem", re.I)
    out = []
    for nname, n in mod["netnames"].items():
        base = nname.split(".")[-1]
        if base not in REGS:
            continue
        for i, bit in enumerate(n["bits"]):
            ff = driver.get(bit)
            if ff is None or not seq.search(cells[ff]["type"]):
                continue
            seen, leaves, depth_of = set(), set(), {}

            def walk(b, d=0):
                c = driver.get(b)
                if c is None or seq.search(cells[c]["type"]):
                    leaves.add(b if c is None else c)
                    return 0
                if c in depth_of:
                    return depth_of[c]
                seen.add(c)
                ins = [x for p, bs in cells[c]["connections"].items()
                       if cells[c]["port_directions"].get(p) == "input"
                       for x in bs if isinstance(x, int)]
                depth_of[c] = 1 + max([walk(x) for x in ins] or [0])
                return depth_of[c]

            ffc = cells[ff]
            ins = [x for p, bs in ffc["connections"].items()
                   if ffc["port_directions"].get(p) == "input"
                   for x in bs if isinstance(x, int)]
            depth = max([walk(x) for x in ins] or [0])
            types = collections.Counter(cells[c]["type"] for c in seen)
            out.append((f"{base}[{i}]", ffc["type"], len(seen),
                        dict(sorted(types.items())), len(leaves), depth))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("trees", nargs="+", help="LABEL=TREE")
    a = ap.parse_args()
    sys.setrecursionlimit(100000)
    for spec in a.trees:
        label, tree = spec.split("=", 1)
        print(f"== {label}")
        for name, ff, n, types, leaves, depth in cones(
                synth(Path(tree).resolve(), a.work.resolve() / label)):
            print(f"{name}: {ff}, cone {n} cells {types}, {leaves} leaves, "
                  f"depth {depth}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
