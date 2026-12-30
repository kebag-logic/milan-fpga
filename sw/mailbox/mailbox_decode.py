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

import re
from collections.abc import Callable, Iterator
from functools import lru_cache

from mailbox_emit import all_constants
from mailbox_model import Contract, ContractError

#: One side's values of a block at one word, by the name of the signal without the side's prefix.
Values = dict[str, int]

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
#: The binary operators, the loosest first, with their Python form.
LEVELS = (("||",), ("&&",), ("|",), ("^",), ("&",), ("==", "!="), ("<", "<=", ">", ">="), ("<<", ">>"), ("+", "-"),
          ("*", "/"))
PYTHON = {"||": "or", "&&": "and", "/": "//"}


class Reader:
    """The text of one decode, turned into Python."""

    def __init__(self, text: str, mask: int) -> None:
        """Split the text into tokens; ``mask`` keeps an offset's bits."""
        text = re.sub(r"//.*", "", text)
        self.tokens, at = [], 0
        while text[at:].strip():
            found = TOKEN.match(text, at)
            if not found:
                raise ContractError(f"it holds {text[at:].split()[0]!r}, which this check does not read")
            self.tokens.append(found[1])
            at = found.end()
        self.at, self.mask = 0, mask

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

    def expression(self) -> str:
        """A whole expression, its choices included."""
        test = self.binary(0)
        if self.peek() != "?":
            return test
        self.take("?")
        yes = self.expression()
        self.take(":")
        return f"({yes} if {test} else {self.expression()})"

    def binary(self, level: int) -> str:
        """An expression of the operators from ``level`` on. A difference wraps as an offset does."""
        if level == len(LEVELS):
            return self.unary()
        left = self.binary(level + 1)
        while self.peek() in LEVELS[level]:
            operator = self.take()
            left = f"({left} {PYTHON.get(operator, operator)} {self.binary(level + 1)})"
            if operator == "-":
                left = f"({left} & {self.mask})"
        return left

    def unary(self) -> str:
        """A value with what stands before it: a negation, a cast to a width, or nothing."""
        token = self.take()
        if token == "!":
            return f"(not {self.unary()})"
        if token == "~":
            return f"(~{self.unary()} & {self.mask})"
        if token == "(" or token == "$clog2" or token.endswith("'"):
            if token != "(":
                self.take("(")
            inner = self.expression()
            self.take(")")
            if token == "$clog2":
                return f"(({inner}) - 1).bit_length()"
            return inner if token == "(" else f"({inner} & ((1 << {token[:-1]}) - 1))"
        if "'" in token:
            digits = token.split("'")[1]
            return "0" if digits == "0" else str(int(digits[1:], {"h": 16, "d": 10, "b": 2}[digits[0]]))
        if not re.fullmatch(r"\w+", token):
            raise ContractError(f"it has {token!r} where a value must stand")
        return token

    def statements(self, indent: str) -> Iterator[str]:
        """The statements up to the block's ``end`` or the text's."""
        while self.peek() not in ("", "end"):
            if self.peek() == "logic":
                while self.take() != ";":
                    pass
            elif self.peek() in ("if", "for"):
                yield indent + (self.condition() if self.peek() == "if" else self.loop())
                if self.peek() == "begin":
                    self.take()
                    yield from self.statements(indent + " ")
                    self.take("end")
                else:
                    yield indent + " " + self.assignment()
            else:
                yield indent + self.assignment()

    def condition(self) -> str:
        """An ``if`` and its test."""
        self.take("if")
        self.take("(")
        test = self.expression()
        self.take(")")
        return f"if {test}:"

    def loop(self) -> str:
        """The loop over the interfaces: from 0, by one, up to a constant."""
        for token in ("for", "(", "int", "unsigned"):
            self.take(token)
        name = self.take()
        for token in ("=", "0", ";", name, "<"):
            self.take(token)
        end = self.expression()
        for token in (";", name, "++", ")"):
            self.take(token)
        return f"for {name} in range({end}):"

    def assignment(self) -> str:
        """One assignment."""
        name = self.take()
        self.take("=")
        value = self.expression()
        self.take(";")
        return f"{name} = {value}"


def constants(contract: Contract, text: str) -> dict[str, int]:
    """The package's constants from the contract, and those that KL_mbx.sv works out for its decodes."""
    values = {f"MBX_{c.name}_C": c.value for c in all_constants(contract)}
    for name, value in re.findall(r"localparam int unsigned (\w+)\s*=\s*([^;]+);", text):
        reader = Reader(value, (1 << 32) - 1)
        python = reader.expression()
        if reader.peek():
            raise ContractError(f"its constant {name} goes on after its value")
        values[name] = int(eval(python, {"__builtins__": {}}, dict(values)))  # noqa: S307 - built above, from tokens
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
    reader = Reader(text, (1 << values["AW2_C"]) - 1)
    lines = [f"def decode({'rd_off_w' if side else 'off_w'}):", *reader.statements(" "), " return locals()"]
    if reader.peek():
        raise ContractError(f"it has {reader.peek()!r} after its last statement")
    space = {"__builtins__": {"range": range, "locals": locals}, **values}
    exec("\n".join(lines), space)  # noqa: S102 - built above, from tokens
    out = []
    for offset in range(0, values["MBX_WINDOW_BYTES_C"], 4):
        signals = {name.removeprefix(side): int(value) for name, value in space["decode"](offset).items()}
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
    except (ContractError, NameError) as exc:
        return [f"skeleton: the decodes' constants cannot be read: {exc}"]
    for block, count in words(contract).items():
        try:
            write, read = (table(body(text, side + block), known, block, side) for side in ("", "rd_"))
        except (ContractError, NameError, KeyError, UnboundLocalError) as exc:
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
