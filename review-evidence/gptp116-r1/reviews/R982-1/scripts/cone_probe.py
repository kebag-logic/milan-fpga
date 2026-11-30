#!/usr/bin/env python3
"""cone_probe.py <netlist.json> <register>...: input cone of each bit of the named registers.

Reviewer-owned and written independently of the author's cone tool. Reads a flattened yosys
JSON netlist. For every flip-flop whose Q drives a bit of a named register, walks backwards
from all of its data and control inputs (clock excluded) through combinational cells until a
flip-flop output, a memory read port or a module port is reached, and prints
  cells   the combinational cells in the cone, by type,
  leaves  the distinct start points (flip-flop outputs, ports, constants excluded),
  depth   the largest number of combinational cells on any path into the flip-flop.
"""
import json
import sys
from collections import Counter
from functools import lru_cache

sys.setrecursionlimit(100000)
net = json.load(open(sys.argv[1], encoding="utf-8"))
(mod,) = [m for n, m in net["modules"].items() if m.get("cells")]
cells = mod["cells"]
SEQ = ("$_DFF", "$_SDFF", "$_DFFE", "$_SDFFE", "$_SDFFCE", "$dff", "$sdff", "$mem", "FD", "RAM")


def is_seq(kind: str) -> bool:
    return kind.startswith(SEQ) or kind.startswith("$_DFFSR") or kind.startswith("$_ALDFF")


driver = {}
for name, c in cells.items():
    for port, bits in c["connections"].items():
        if c["port_directions"].get(port) == "output":
            for b in bits:
                if isinstance(b, int):
                    driver[b] = name


def inputs(name):
    c = cells[name]
    return [b for port, bits in c["connections"].items()
            if c["port_directions"].get(port) == "input" and port not in ("C", "CLK")
            for b in bits if isinstance(b, int)]


@lru_cache(maxsize=None)
def depth(bit: int) -> int:
    d = driver.get(bit)
    if d is None or is_seq(cells[d]["type"]):
        return 0
    return 1 + max((depth(b) for b in inputs(d)), default=0)


def cone(ff):
    seen, leaves, stack = set(), set(), list(inputs(ff))
    while stack:
        b = stack.pop()
        d = driver.get(b)
        if d is None or is_seq(cells[d]["type"]):
            leaves.add(b)
        elif d not in seen:
            seen.add(d)
            stack.extend(inputs(d))
    return seen, leaves


for reg in sys.argv[2:]:
    bits = mod["netnames"][reg]["bits"]
    for i, q in enumerate(bits):
        ff = driver[q]
        seen, leaves = cone(ff)
        kinds = dict(sorted(Counter(cells[c]["type"] for c in seen).items()))
        print(f"{reg}[{i}]: {cells[ff]['type']}, cells {len(seen)} {kinds}, "
              f"leaves {len(leaves)}, depth {max((depth(b) for b in inputs(ff)), default=0)}")
