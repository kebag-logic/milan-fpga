#!/usr/bin/env python3
"""cone.py <netlist.json> <register>...: the input cone of each register's flip-flops in a flattened
yosys JSON netlist. For each register bit: the flip-flop driving it, then, walking back from every
flip-flop input but the clock through combinational cells only, the leaves the cone reads (flip-flop
outputs, RAM outputs, ports, constants), the number of combinational cells, and the longest path in
combinational cells. Scratch evidence for FPGA-gPTP #116, not part of the repository.
"""
import json
import sys
from functools import lru_cache

net = json.load(open(sys.argv[1]))
mod = next(m for n, m in net["modules"].items() if n == "KL_gptp_engine")
cells = mod["cells"]
SEQ = ("$_DFF", "$_SDFF", "$_DFFE", "$_SDFFE", "$_SDFFCE", "$_DFFSR", "$_ALDFF", "$dff", "$sdff",
       "$adff", "$dffe", "$sdffe", "FD", "RAM", "RAMB", "$mem", "$_SR")
CLOCKS = {"C", "CLK", "WCLK", "CLKARDCLK", "CLKBWRCLK"}


def sequential(t: str) -> bool:
    return t.startswith(SEQ)


driver = {}
for name, c in cells.items():
    for port, bits in c["connections"].items():
        if c.get("port_directions", {}).get(port) == "output":
            for b in bits:
                if isinstance(b, int):
                    driver[b] = name


@lru_cache(maxsize=None)
def depth(bit) -> int:
    if not isinstance(bit, int) or bit not in driver:
        return 0
    c = cells[driver[bit]]
    if sequential(c["type"]):
        return 0
    return 1 + max((depth(b) for p, bs in c["connections"].items()
                    if c["port_directions"].get(p) == "input" for b in bs), default=0)


def cone(bits):
    seen, leaves, stack = set(), set(), list(bits)
    while stack:
        b = stack.pop()
        if not isinstance(b, int) or b not in driver:
            leaves.add(str(b)); continue
        n = driver[b]; c = cells[n]
        if sequential(c["type"]):
            leaves.add(n); continue
        if n in seen:
            continue
        seen.add(n)
        for p, bs in c["connections"].items():
            if c["port_directions"].get(p) == "input":
                stack.extend(bs)
    return seen, leaves


for reg in sys.argv[2:]:
    q = mod["netnames"][reg]["bits"]
    for i, b in enumerate(q):
        ff = driver[b]; c = cells[ff]
        ins = [x for p, bs in c["connections"].items()
               if c["port_directions"].get(p) == "input" and p not in CLOCKS for x in bs]
        comb, leaves = cone(ins)
        kinds = {}
        for n in comb:
            kinds[cells[n]["type"]] = kinds.get(cells[n]["type"], 0) + 1
        print(f"{reg}[{i}]: {c['type']}, cone {len(comb)} cells "
              f"{dict(sorted(kinds.items()))}, {len(leaves)} leaves, depth {max(depth(x) for x in ins)}")
