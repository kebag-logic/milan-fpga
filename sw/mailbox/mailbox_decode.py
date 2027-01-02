# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""mailbox_decode.py - KL_mbx's two decodes name the same register at every word (#1321).

The write side and the read side of KL_mbx.sv decode an offset in two forms
(mailbox_bases.py says why). ``findings`` reads both out of the emitted text,
works each out at every word of the window and compares them: the block, the
interface, the entry and the register that a word names. It also counts the
words that each block names, against the contract: two decodes that are wrong
alike, and name too few or too many, are found too.

It reads the few forms of SystemVerilog that the generator writes for a decode:
an assignment, an ``if``, the loop over the interfaces, and expressions of
unsigned values. It refuses any other text by name, so no decode goes unread.
The Verilog bench judges the same decodes against the contract, register by
register (tb/verilator/mbx/decode_check.py).
"""

from __future__ import annotations

import operator
import re
from collections.abc import Callable
from functools import lru_cache

from mailbox_emit import all_constants
from mailbox_model import Contract, ContractError

#: The value of every signal at one word, or of every constant, by its name.
Values = dict[str, int]
#: An expression, and a statement, each made ready to be worked out at a word.
Expression = Callable[[Values], int]
Statement = Callable[[Values], None]

#: Each block's decode, by the name of its always_comb, with what it says of a word it names. An entry counts only in
#: an entry table: elsewhere its index has no meaning, and the two forms may differ there.
NAMES: dict[str, Callable[[Values], tuple[int, ...]]] = {
    "bound_decode": lambda v: (v["bnd_if_w"], v["bnd_entry_w"], v["bnd_reg_w"]),
    "pub_decode": lambda v: (v["pub_if_w"], v["pub_sink_w"], v["pub_src_w"],
                             v["pub_k_w"] if v["pub_sink_w"] else v["pub_s_w"] if v["pub_src_w"] else 0,
                             v["pub_reg_w"]),
    "face_decode": lambda v: (v["face_if_w"], v["face_area_w"],
                              (0, v["face_s_w"], v["face_k_w"])[v["face_area_w"]], v["face_reg_w"]),
}
#: Each block's signal that says it names the word.
AT = {"bound_decode": "bnd_at_w", "pub_decode": "pub_at_w", "face_decode": "face_at_w"}

TOKEN = re.compile(r"\s*(\d+'[hdb][0-9A-Fa-f_]+|\d+'(?=\()|'0|\d+|\w+'(?=\()|\$?\w+"
                   r"|<<|>>|<=|>=|==|!=|&&|\|\||\+\+|[-+*/&|^~!?:;=<>()\[\]])")
#: The binary operators, the loosest first.
LEVELS = (("||",), ("&&",), ("|",), ("^",), ("&",), ("==", "!="), ("<", "<=", ">", ">="), ("<<", ">>"), ("+", "-"),
          ("*", "/"))
#: What each works out of its two values, but the logical ones (Reader.joined).
MEANING: dict[str, Callable[[int, int], int]] = {
    "|": operator.or_, "^": operator.xor, "&": operator.and_, "==": operator.eq, "!=": operator.ne,
    "<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge, "<<": operator.lshift,
    ">>": operator.rshift, "+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.floordiv}


def _signal(name: str) -> Expression:
    """The value of a signal. One without a value at a word would be a latch, so it is refused."""
    def value(values: Values) -> int:
        """Its value at this word."""
        if name not in values:
            raise ContractError(f"{name} has no value")
        return values[name]
    return value


def _do_all(statements: list[Statement], values: Values) -> None:
    """Each of these statements, in order."""
    for statement in statements:
        statement(values)


class Reader:
    """The text of one decode, made ready to be worked out at every word."""

    def __init__(self, text: str, mask: int, known: Values) -> None:
        """Split the text into tokens; ``mask`` keeps an offset's bits, ``known`` has the constants."""
        text = re.sub(r"//.*", "", text)
        self.tokens, at = [], 0
        while text[at:].strip():
            found = TOKEN.match(text, at)
            if not found:
                raise ContractError(f"it holds {text[at:].split()[0]!r}, which this check does not read")
            self.tokens.append(found[1])
            at = found.end()
        self.at, self.mask, self.known = 0, mask, known

    def peek(self) -> str:
        """The next token, or "" at the end."""
        return self.tokens[self.at] if self.at < len(self.tokens) else ""

    def take(self, *wanted: str) -> str:
        """The next token, which must be one of those wanted if any is."""
        token = self.peek()
        if not token or wanted and token not in wanted:
            raise ContractError(f"it has {token or 'its end'!r} where {' or '.join(wanted) or 'more'} must stand")
        self.at += 1
        return token

    def expression(self) -> Expression:
        """A whole expression, its choices included."""
        test = self.binary(0)
        if self.peek() != "?":
            return test
        self.take("?")
        yes = self.expression()
        self.take(":")
        no = self.expression()
        return lambda values: yes(values) if test(values) else no(values)

    def binary(self, level: int) -> Expression:
        """An expression of the operators from ``level`` on."""
        if level == len(LEVELS):
            return self.unary()
        left = self.binary(level + 1)
        while self.peek() in LEVELS[level]:
            left = self.joined(self.take(), left, self.binary(level + 1))
        return left

    def joined(self, sign: str, left: Expression, right: Expression) -> Expression:
        """Two expressions with an operator between them. A difference wraps as an offset does. The right side of a
        logical one is left out when the left side decides, which most words of the window do at the first test."""
        if sign == "&&":
            return lambda values: int(bool(left(values)) and bool(right(values)))
        if sign == "||":
            return lambda values: int(bool(left(values)) or bool(right(values)))
        meaning = MEANING[sign]
        if sign == "-":
            return lambda values: (left(values) - right(values)) & self.mask
        return lambda values: int(meaning(left(values), right(values)))

    def unary(self) -> Expression:
        """A value with what stands before it: a negation, a cast to a width, or nothing."""
        token = self.take()
        if token in ("!", "~"):
            inner = self.unary()
            return (lambda values: int(not inner(values))) if token == "!" else (
                lambda values: ~inner(values) & self.mask)
        if token == "(":
            return self.closed()
        if token == "$clog2":
            self.take("(")
            inner = self.closed()
            return lambda values: (inner(values) - 1).bit_length()
        if token.endswith("'"):
            self.take("(")
            inner, width = self.closed(), self.number(token[:-1])
            return lambda values: inner(values) & ((1 << width(values)) - 1)
        return self.number(token)

    def closed(self) -> Expression:
        """The expression up to a closing parenthesis, which is taken."""
        inner = self.expression()
        self.take(")")
        return inner

    def number(self, token: str) -> Expression:
        """A number, or the value of a name."""
        if "'" in token:
            digits = token.split("'")[1]
            value = 0 if digits == "0" else int(digits[1:], {"h": 16, "d": 10, "b": 2}[digits[0]])
            return lambda _values: value
        if token.isdecimal() or token in self.known:
            value = self.known[token] if token in self.known else int(token)
            return lambda _values: value
        if not re.fullmatch(r"\w+", token):
            raise ContractError(f"it has {token!r} where a value must stand")
        return _signal(token)

    def statements(self) -> list[Statement]:
        """The statements up to the block's ``end`` or the text's."""
        out = []
        while self.peek() not in ("", "end"):
            if self.peek() == "logic":
                while self.take() != ";":
                    pass
            else:
                out.append(self.statement())
        return out

    def statement(self) -> Statement:
        """One assignment, ``if`` or loop."""
        if self.peek() == "if":
            return self.choice()
        return self.loop() if self.peek() == "for" else self.assignment()

    def inside(self) -> list[Statement]:
        """What an ``if`` or a loop holds: one statement, or those from ``begin`` to ``end``."""
        if self.peek() != "begin":
            return [self.assignment()]
        self.take("begin")
        held = self.statements()
        self.take("end")
        return held

    def choice(self) -> Statement:
        """An ``if`` without an ``else``."""
        self.take("if")
        self.take("(")
        test = self.closed()
        held = self.inside()

        def step(values: Values) -> None:
            """What it holds, if its test is met."""
            if test(values):
                _do_all(held, values)
        return step

    def loop(self) -> Statement:
        """The loop over the interfaces: from 0, by one, up to a constant."""
        for token in ("for", "(", "int", "unsigned"):
            self.take(token)
        name = self.take()
        for token in ("=", "0", ";", name, "<"):
            self.take(token)
        end = self.expression()
        for token in (";", name, "++", ")"):
            self.take(token)
        held = self.inside()

        def step(values: Values) -> None:
            """What it holds, once for each count."""
            for count in range(end(values)):
                values[name] = count
                _do_all(held, values)
        return step

    def assignment(self) -> Statement:
        """One assignment."""
        name = self.take()
        self.take("=")
        value = self.expression()
        self.take(";")

        def step(values: Values) -> None:
            """The signal's new value."""
            values[name] = value(values)
        return step


def constants(contract: Contract, text: str) -> dict[str, int]:
    """The package's constants from the contract, KL_mbx.sv's parameters at their defaults, which are every entry the
    contract has, and the constants that it works out for its decodes."""
    values = {f"MBX_{c.name}_C": c.value for c in all_constants(contract)}
    values |= {name: values[default] for name, default in
               re.findall(r"^  parameter int unsigned (\w+) = (\w+),?  //", text, re.M)}
    for name, value in re.findall(r"localparam int unsigned (\w+)\s*=\s*([^;]+);", text):
        reader = Reader(value, (1 << 32) - 1, values)
        worked_out = reader.expression()
        if reader.peek():
            raise ContractError(f"its constant {name} goes on after its value")
        values[name] = worked_out({})
    return values


def body(text: str, name: str) -> str:
    """The text of one always_comb, by its name."""
    found = re.findall(rf"always_comb begin : {name}\n(.*?)\n  end : {name}\n", text, re.DOTALL)
    if len(found) != 1:
        raise ContractError(f"it stands {len(found)} times")
    return found[0]


@lru_cache(maxsize=None)
def table(text: str, known: tuple[tuple[str, int], ...], block: str, side: str) -> tuple[tuple[int, ...] | None, ...]:
    """What one side's decode of one block says of each word of the window: None, or the register it names."""
    values = dict(known)
    reader = Reader(text, (1 << values["AW2_C"]) - 1, values)
    decode = reader.statements()
    if reader.peek():
        raise ContractError(f"it has {reader.peek()!r} after its last statement")
    out = []
    for offset in range(0, values["MBX_WINDOW_BYTES_C"], 4):
        word = {"rd_off_w" if side else "off_w": offset}
        _do_all(decode, word)
        signals = {name.removeprefix(side): value for name, value in word.items()}
        out.append(NAMES[block](signals) if signals[AT[block]] else None)
    return tuple(out)


def words(contract: Contract) -> dict[str, int]:
    """How many words each block names, by the contract."""
    entries = contract.pub_sources, contract.pub_sinks
    pub = len(contract.pub_registers), len(contract.pub_source_registers), len(contract.pub_sink_registers)
    face = len(contract.face_registers), len(contract.face_source_registers), len(contract.face_sink_registers)
    each = {"bound_decode": contract.bound_talkers * len(contract.bnd_registers),
            "pub_decode": pub[0] + entries[0] * pub[1] + entries[1] * pub[2],
            "face_decode": face[0] + entries[0] * face[1] + entries[1] * face[2]}
    return {block: contract.interfaces * count for block, count in each.items()}


def findings(contract: Contract, text: str) -> list[str]:
    """Every block whose two decodes differ, or name another number of words than the contract has."""
    out = []
    try:
        known = tuple(constants(contract, text).items())
    except ContractError as exc:
        return [f"skeleton: the decodes' constants cannot be read: {exc}"]
    for block, count in words(contract).items():
        try:
            write, read = (table(body(text, side + block), known, block, side) for side in ("", "rd_"))
        except (ContractError, KeyError) as exc:
            out.append(f"skeleton: the two sides of {block} cannot be compared: {exc}")
            continue
        apart = [at for at, (one, other) in enumerate(zip(write, read)) if one != other]
        if apart:
            at = apart[0]
            out.append(f"skeleton: {block} and rd_{block} differ at {len(apart)} words, first at offset {4 * at:#06x}: "
                       f"a write names {write[at]}, a read {read[at]}")
        named = sum(one is not None for one in write)
        if named != count:
            out.append(f"skeleton: {block} names {named} words, the contract has {count}")
    return out
