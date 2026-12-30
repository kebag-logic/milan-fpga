#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The split CPU's generated region decode, read off its netlist and compared with the SoC's regions (#791).

A VexiiRiscv netlist decides whether a fetch or a load may reach the bus in
combinational fault terms, its PMAs:

  - fetch: FetchL1Plugin_logic_ctrl_pmaPort_rsp_fault, of the fetch address;
  - load: two terms of the one data address, and a load traps only when both
    fault. LsuPlugin_logic_onPma_cached_rsp_fault decides what the data cache
    may refill (its argument is {store}: a load is 1'b0), and
    LsuPlugin_logic_onPma_io_rsp_fault what may pass it by, uncached (its
    argument is {size, store}: a word load is 3'b100);
  - cache: the first of those two alone. The uncached term admits every
    readable region, so the load decode misses a cached term that admits a
    device or leaves out part of a cached region.

Stores are not graded: #791 is the fetch and load decode.

This reads each term's assign and every assign it uses from the netlist,
inlined, and evaluates it. The address may appear only masked by a constant,
(address & C), so the term reads only the bits of those masks. A region
[origin, origin + size) reads only the bits from the lowest set bit of
origin | size upward. Evaluating every combination of the union of those
bits, the other bits zero, therefore decides the term at every one of the
2^32 addresses. A port admits an address when any of its terms does, and its
decode is exact when the addresses it admits are exactly the regions of that
access's mode: x for a fetch, r for a load, c for the cache. Any other use of
the address, or a construct this reader does not know, is refused by name
rather than guessed. So is a ~ narrower than the value it is read in: Verilog
widens its operand before it complements, and this reader keeps no widths to
do that.

    python3 decode.py <VexiiRiscvLitex_*.v> <regions.json>

regions.json is [[origin, size, mode, bus], ...]: the SoC's own regions
(soc.json's memory_regions), then the CPU's own devices, which LiteX keeps
as linker regions and the CPU decodes too (soc.json's cpu_devices). Exit 0
when every port is exact, 1 when one is not, 2 when the netlist cannot be
read.
"""
from __future__ import annotations

import bisect
import functools
import json
import operator
import re
import sys
from pathlib import Path
from typing import NamedTuple

#: A signal at every enumerated address at once: one column for each bit, the lowest first. A column is an integer
#: whose bit r is the signal's bit at the r-th address.
Value = tuple[int, ...]

class Fault(NamedTuple):
    """One fault term: its signal, the address it reads, and its access argument (name, value) or None."""

    signal: str
    address: str
    argument: tuple[str, int] | None


#: Each port: its fault terms, which refuse an access only together, and the mode it needs.
PORTS = {
    'fetch': ((Fault('FetchL1Plugin_logic_ctrl_pmaPort_rsp_fault', 'FetchL1Plugin_pmaBuilder_addressBits', None),),
              'x'),
    'load': ((Fault('LsuPlugin_logic_onPma_cached_rsp_fault', 'LsuPlugin_pmaBuilder_l1_addressBits',
                    ('LsuPlugin_pmaBuilder_l1_argsBits', 0b0)),
              Fault('LsuPlugin_logic_onPma_io_rsp_fault', 'LsuPlugin_pmaBuilder_io_addressBits',
                    ('LsuPlugin_pmaBuilder_io_argsBits', 0b100))), 'r'),
    'cache': ((Fault('LsuPlugin_logic_onPma_cached_rsp_fault', 'LsuPlugin_pmaBuilder_l1_addressBits',
                     ('LsuPlugin_pmaBuilder_l1_argsBits', 0b0)),), 'c'),
}
#: More bits than this would make the enumeration slow; no shipping netlist comes near it.
MAX_BITS = 24
_TOKEN = re.compile(r"\s*(?:(\d+)'([bhd])([0-9a-fA-F_]+)|(\d+)|([A-Za-z_]\w*)|(==|!=|&&|\|\||[!~&|^(){},\[\]]))")


class Unreadable(RuntimeError):
    """The netlist holds something this reader does not decide."""


def tokens(text: str) -> list[tuple]:
    """The expression's tokens; a character no token starts with is refused, never skipped."""
    out, at = [], 0
    while text[at:].strip():
        match = _TOKEN.match(text, at)
        if not match or match.end() == at:
            raise Unreadable(f'unknown text {text[at:at + 20].strip()!r}')
        out.append(match.groups(''))
        at = match.end()
    return out


def assigns(text: str) -> tuple[dict[str, str], dict[str, int]]:
    """Every one-line continuous assign to a whole signal, and every declared width."""
    rhs = dict(re.findall(r'^\s*assign (\w+) = (.*);\s*$', text, re.M))
    widths = {name: int(hi) - int(lo) + 1 if hi else 1 for hi, lo, name in
              re.findall(r'^\s*(?:wire|reg)\s+(?:\[(\d+):(\d+)\]\s+)?(\w+)\s*;', text, re.M)}
    return rhs, widths


class Term:
    """One fault term, inlined to its free inputs: the address and the access argument."""

    def __init__(self, text: str, signal: str, address: str, argument: str | None) -> None:
        self.rhs, self.widths = assigns(text)
        self.free = {address, *([argument] if argument else [])}
        self.address = address
        self.tree = self.resolve(('ref', signal), set())
        self.masks: set[int] = set()
        self.collect(self.tree)

    def inline(self, name: str, seen: set[str]) -> tuple:
        """The signal's assign, parsed, with every signal it reads inlined."""
        if name in self.free:
            return ('id', name, self.widths.get(name))
        if name in seen:
            raise Unreadable(f'{name} reads itself')
        if name not in self.rhs:
            raise Unreadable(f'{name} has no one-line assign to read')
        self.tokens, self.at = tokens(self.rhs[name]), 0
        tree = self.expression()
        if self.at != len(self.tokens):
            raise Unreadable(f'{name}: unread text after its expression')
        return self.resolve(tree, seen | {name})

    def resolve(self, node: tuple, seen: set[str]) -> tuple:
        """Replace each signal of a parsed tree by its own inlined assign."""
        if node[0] == 'ref':
            inner = self.inline(node[1], seen)
            if inner[0] == 'id':
                return inner
            if node[1] not in self.widths:
                raise Unreadable(f'{node[1]} has no width declared to read')
            return ('wire', self.widths[node[1]], inner)
        if node[0] in ('const', 'id'):
            return node
        return (node[0], *[self.resolve(n, seen) if isinstance(n, tuple) else n for n in node[1:]])

    def take(self, want: str | None = None) -> tuple:
        """The next token, refused when it is not `want`."""
        if self.at >= len(self.tokens):
            raise Unreadable('the expression ends early')
        token = self.tokens[self.at]
        if want is not None and token[5] != want:
            raise Unreadable(f'expected {want!r}, read {"".join(token)!r}')
        self.at += 1
        return token

    def peek(self) -> str:
        """The next operator token, or ''."""
        return self.tokens[self.at][5] if self.at < len(self.tokens) else ''

    def expression(self) -> tuple:
        """Verilog precedence, lowest first: || && | ^ & == !=, then the unary operators."""
        return self.binary(0)

    LEVELS = (('||',), ('&&',), ('|',), ('^',), ('&',), ('==', '!='))

    def binary(self, level: int) -> tuple:
        """One precedence level, left associative."""
        if level == len(self.LEVELS):
            return self.unary()
        node = self.binary(level + 1)
        while self.peek() in self.LEVELS[level]:
            op = self.take()[5]
            node = ('bin', op, node, self.binary(level + 1))
        return node

    def unary(self) -> tuple:
        """! ~ and the reduction | and &, then a primary and its bit select."""
        if self.peek() in ('!', '~', '|', '&'):
            op = self.take()[5]
            return ('un', op, self.unary())
        node = self.primary()
        if self.peek() == '[':
            self.take('[')
            index = self.take()
            if not index[3]:
                raise Unreadable('a bit select that is not one constant index')
            self.take(']')
            node = ('bit', int(index[3]), node)
        return node

    def primary(self) -> tuple:
        """A sized constant, a signal, a parenthesised expression or a concatenation."""
        token = self.take()
        if token[0]:
            base = {'b': 2, 'h': 16, 'd': 10}[token[1]]
            return ('const', int(token[2].replace('_', ''), base), int(token[0]))
        if token[4]:
            return ('ref', token[4])
        if token[5] == '(':
            node = self.expression()
            self.take(')')
            return node
        if token[5] == '{':
            parts = [self.expression()]
            while self.peek() == ',':
                self.take(',')
                parts.append(self.expression())
            self.take('}')
            return ('cat', *parts)
        raise Unreadable(f'unexpected {"".join(token)!r}')

    def collect(self, node: tuple) -> None:
        """Every mask the address is read through; any other read of the address is refused."""
        if node[0] == 'id' and node[1] == self.address:
            raise Unreadable(f'{self.address} is read other than through a constant mask')
        if node[0] == 'bin' and node[1] == '&' and self.address in (self.name(node[2]), self.name(node[3])):
            other = node[3] if self.name(node[2]) == self.address else node[2]
            self.masks.add(self.constant(other))
            return
        for child in node[1:]:
            if isinstance(child, tuple):
                self.collect(child)

    @staticmethod
    def name(node: tuple) -> str | None:
        """The free input a node is, if it is one."""
        return node[1] if node[0] == 'id' else None

    def constant(self, node: tuple) -> int:
        """A subtree that reads no free input, as its value."""
        return sum(column << bit for bit, column in enumerate(self.evaluate(node, {}, 1)))

    def evaluate(self, node: tuple, env: dict[str, Value], every: int) -> Value:
        """The node's value at every address at once; the free inputs come from env."""
        kind = node[0]
        if kind == 'const':
            return constant_value(node[1], node[2], every)
        if kind == 'id':
            if node[1] not in env:
                raise Unreadable(f'{node[1]} has no value here')
            return env[node[1]]
        if kind == 'wire':
            return self.sized(node[2], self.evaluate(node[2], env, every), node[1])[:node[1]]
        if kind == 'cat':
            return tuple(column for part in reversed(node[1:]) for column in self.evaluate(part, env, every))
        if kind == 'bit':
            value = self.evaluate(node[2], env, every)
            if node[1] >= len(value):
                raise Unreadable(f'bit {node[1]} of a value of {len(value)} bits')
            return (value[node[1]],)
        if kind == 'un':
            return unary(node[1], self.evaluate(node[2], env, every), every)
        a, b = (self.evaluate(child, env, every) for child in node[2:])
        if node[1] not in ('&&', '||'):
            width = max(len(a), len(b))
            a, b = self.sized(node[2], a, width), self.sized(node[3], b, width)
        return binary(node[1], a, b, every)

    @staticmethod
    def sized(node: tuple, value: Value, width: int) -> Value:
        """The node's value in `width` bits or more; a complement of fewer bits is refused, not widened after it."""
        if len(value) < width and complemented(node):
            raise Unreadable(f'a ~ of {len(value)} bits where {width} are read')
        return widened(value, width)


def constant_value(number: int, width: int, every: int) -> Value:
    """A number, the same at every address."""
    return tuple(every if number >> bit & 1 else 0 for bit in range(width))


def widened(value: Value, width: int) -> Value:
    """The value with zeros above it, up to `width` bits."""
    return value + (0,) * (width - len(value))


def complemented(node: tuple) -> bool:
    """Whether a ~ in the node takes its width from the node's surroundings: Verilog widens its operand first."""
    return node[:2] == ('un', '~') or node[0] == 'bin' and node[1] in '&|^' and any(map(complemented, node[2:]))


def any_bit(value: Value) -> int:
    """Where the value is not zero."""
    return functools.reduce(operator.or_, value, 0)


def unary(op: str, value: Value, every: int) -> Value:
    """! ~ and the reductions | and &."""
    if op == '~':
        return tuple(column ^ every for column in value)
    return ({'!': every ^ any_bit(value), '|': any_bit(value),
             '&': functools.reduce(operator.and_, value, every)}[op],)


def binary(op: str, a: Value, b: Value, every: int) -> Value:
    """An operator between two values, of one width unless it is && or ||."""
    if op == '&&':
        return (any_bit(a) & any_bit(b),)
    if op == '||':
        return (any_bit(a) | any_bit(b),)
    pairs = list(zip(a, b))
    if op in ('==', '!='):
        differ = any_bit(tuple(x ^ y for x, y in pairs))
        return (differ if op == '!=' else differ ^ every,)
    return tuple({'&': operator.and_, '|': operator.or_, '^': operator.xor}[op](x, y) for x, y in pairs)


def region_bits(regions: list) -> int:
    """The address bits membership of every region reads: from the lowest set bit of origin | size up."""
    bits = 0
    for origin, size, *_ in regions:
        low = (origin | size) & -(origin | size)
        bits |= 0xFFFF_FFFF & ~(low - 1)
    return bits


class Representatives:
    """Every address whose bits outside `bits` are zero, in ascending order: the rows of a column."""

    def __init__(self, bits: int) -> None:
        self.positions = [b for b in range(32) if bits >> b & 1]
        if len(self.positions) > MAX_BITS:
            raise Unreadable(f'{len(self.positions)} address bits to enumerate, more than {MAX_BITS}')
        self.count = 1 << len(self.positions)
        self.every = (1 << self.count) - 1

    def address(self, row: int) -> int:
        """The address of one row; the end of the address space for the row past the last."""
        if row == self.count:
            return 1 << 32
        return sum((row >> j & 1) << b for j, b in enumerate(self.positions))

    def value(self) -> Value:
        """The address itself. Its j-th enumerated bit is 0 for 2**j rows, then 1 for 2**j rows, and so on."""
        columns = [0] * 32
        for j, b in enumerate(self.positions):
            half = 1 << j
            columns[b] = self.every // ((1 << 2 * half) - 1) * (((1 << half) - 1) << half)
        return tuple(columns)

    def within(self, origin: int, size: int) -> int:
        """Where the address is in [origin, origin + size)."""
        first, end = (bisect.bisect_left(range(self.count), bound, key=self.address)
                      for bound in (origin, origin + size))
        return (1 << end) - (1 << first)

    def spans(self, column: int) -> list[tuple[int, int]]:
        """The addresses where the column is set, as [start, end) spans of the rows."""
        edges, rows = column ^ column << 1, []
        while edges:
            rows.append(lowest(edges))
            edges &= edges - 1
        return [(self.address(a), self.address(b)) for a, b in zip(rows[::2], rows[1::2])]


def lowest(column: int) -> int:
    """The first row where the column is set."""
    return (column & -column).bit_length() - 1


def check(netlist: Path, regions: list) -> list[tuple[str, bool, str]]:
    """For each port, whether it admits exactly the SoC's regions of its mode, with the evidence."""
    text = netlist.read_text()
    results = []
    for port, (faults, mode) in PORTS.items():
        terms = [Term(text, f.signal, f.address, f.argument[0] if f.argument else None) for f in faults]
        want_regions = [r for r in regions if mode in r[2]]
        bits = region_bits(regions)
        for mask in {m for term in terms for m in term.masks}:
            bits |= mask
        rows = Representatives(bits)
        admitted = 0
        for term, fault in zip(terms, faults):
            env = {fault.address: rows.value()}
            if fault.argument:
                name, number = fault.argument
                env[name] = constant_value(number, term.widths.get(name) or 32, rows.every)
            admitted |= rows.every ^ any_bit(term.evaluate(term.tree, env, rows.every))
        want = functools.reduce(operator.or_, (rows.within(origin, size) for origin, size, *_ in want_regions), 0)
        wrong = admitted ^ want
        detail = (f'{rows.count} representatives of {len(rows.positions)} bits; admits '
                  + ', '.join(f'[0x{a:08x}, 0x{b:08x})' for a, b in rows.spans(admitted))
                  + f'; wants the {mode} regions '
                  + ', '.join(f'[0x{o:08x}, 0x{o + s:08x})' for o, s, *_ in want_regions))
        if wrong:
            first = lowest(wrong)
            detail += (f'; first difference 0x{rows.address(first):08x}, '
                       f'{"admitted outside" if admitted >> first & 1 else "refused inside"} the regions')
        results.append((f'the {port} decode admits exactly the SoC regions it may {port}', not wrong, detail))
    return results


def main(argv: list[str]) -> int:
    """Check one netlist against one region list; print each port's verdict."""
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[-4], file=sys.stderr)
        return 2
    try:
        results = check(Path(argv[0]), json.loads(Path(argv[1]).read_text()))
    except Unreadable as error:
        print(f'DECODE refused: {error}')
        return 2
    for name, ok, detail in results:
        print(f'DECODE {"PASS" if ok else "FAIL"} {name}: {detail}')
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
