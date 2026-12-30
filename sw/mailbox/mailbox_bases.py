# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""mailbox_bases.py - where a block and an entry table may start, and how KL_mbx finds them (#1321).

KL_mbx decodes an offset by its bit fields: the block's interface, the entry
and the register inside it. That holds only while every base is a multiple of
the size of what starts there. The skeleton asks these rules before it writes
a decode; ``selftest`` breaks each of them once. ``find_interface`` and
``in_table`` write the two tests that every such decode starts with. Neither
subtracts a base, so neither costs a carry chain.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable

from mailbox_model import Contract, ContractError, with_interfaces


def check_block_base(block: str, base: int, stride: int) -> None:
    """A block's base is a multiple of its interface stride, so the interface and the offset inside its block are
    bit fields of the offset itself, with no subtraction of the base (#1321)."""
    if base % stride:
        raise ContractError(f"the {block} base {base:#x} is not a multiple of its stride {stride:#x}: the skeleton "
                            "decodes an interface by its offset's bit fields")


def check_table_base(table: str, base: int, stride: int, entries: int) -> None:
    """An entry table's base is a multiple of the table's size, rounded up to a power of two, so an entry is a
    bit field of the offset itself, with no subtraction of the base (#1321)."""
    size = stride << (entries - 1).bit_length()
    if base % size:
        raise ContractError(f"the {table} {base:#x} is not a multiple of the table's size {size:#x}: the skeleton "
                            "decodes an entry by its offset's bit fields")


def find_interface(off: str, block: str, interface: str, width: str) -> list[str]:
    """The lines that set ``in_block`` and the interface: one equality for each interface's block.

    The interface is the block's number, not the low bits of the offset's block field: those differ when the
    first block's number is not a multiple of the number of interfaces."""
    return ["    in_block = 1'b0;",
            f"    {interface} = '0;",
            "    for (int unsigned i = 0; i < MBX_N_IF_C; i++) begin",
            f"      if (({off} >> $clog2(MBX_{block}_STRIDE_C))"
            f" == {width}'(MBX_{block}_BASE_C / MBX_{block}_STRIDE_C + i)) begin",
            "        in_block = 1'b1;",
            f"        {interface} = MBX_IF_W_C'(i);",
            "      end",
            "    end"]


def in_table(base: str, span: str, width: str) -> str:
    """The test that ``in_if``, an offset inside an interface's block, lies in an entry table: one equality on the
    bits above the table's size ``span``, a power of two. It holds for a table's unused entries too."""
    return f"(in_if & ~{width}'({span} - 1)) == {width}'({base})"


#: Bases the skeleton could not decode by bit fields (#1321): (arm, the contract's fields changed). Each contract is
#: right in every other way, so the refusal must be the one about the base. The publication's sink entries fill the
#: block up to its end, so only a smaller table can stand at a wrong place.
BASE_ARMS: tuple[tuple[str, dict[str, int]], ...] = (
    ("bound-talker base off its stride", {"bnd_base": 0x280}),
    ("publication base off its stride", {"pub_base": 0x900}),
    ("publication source entries off their table's size", {"pub_source_base": 0x060}),
    ("publication sink entries off their table's size", {"pub_sink_base": 0x140, "pub_sinks": 8}),
    ("face base off its stride", {"face_base": 0x6100}),
    ("face source entries off their table's size", {"face_source_base": 0x0F0}),
    ("face sink entries off their table's size", {"face_sink_base": 0x280}),
)


def selftest(contract: Contract, emit: Callable[[Contract], str]) -> int:
    """Each contract of BASE_ARMS must be refused by these rules' words; returns how many were not."""
    failures = 0
    for arm, fields in BASE_ARMS:
        try:
            emit(with_interfaces(dataclasses.replace(contract, **fields), contract.interfaces))
            print(f"[FAIL] base arm {arm}: accepted")
            failures += 1
        except ContractError as exc:
            bit = "is not a multiple of" in str(exc)
            print(f"[{'ok' if bit else 'FAIL'}] base arm {arm}: refused ({exc})")
            failures += not bit
    return failures
