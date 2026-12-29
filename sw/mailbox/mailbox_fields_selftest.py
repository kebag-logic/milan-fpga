# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The planted defects of mailbox_fields.py's C++ header, each refused by its words.

gen_mailbox.py --selftest runs them."""

from __future__ import annotations

import re
from collections.abc import Callable

import mailbox_fields
from mailbox_model import ContractError

#: The finding of one planted header, by the plant's name: (name, header, finding).
Arm = tuple[str, str, str]


def _once(header: str, old: str, new: str) -> str:
    """The header with one substitution, refused if it does not apply."""
    if header.count(old) != 1:
        raise AssertionError(f"self-test fixture {old!r} does not occur exactly once in {mailbox_fields.PATH}")
    return header.replace(old, new)


def _row(header: str, field: str, lsb: int = 0, half: bool = False, times: int = 1) -> str:
    """The header with one field's line changed: moved up, its entries half as wide, or written more than once.

    The place is read from the header, so a new field that moves it needs no edit here."""
    old = re.search(rf"^    static constexpr (Field<\w+>) {field}\{{(\d+), (\d+), (\d+)\}};\n", header, re.M)
    kind, first, width, entries = old[1], *map(int, old.groups()[1:])
    new = f"    static constexpr {kind} {field}{{{first + lsb}, {width // (1 + half)}, {entries}}};\n"
    return _once(header, old[0], new * times)


def _bits(header: str, type_name: str) -> int:
    """The bits a type has in the header, as text: a new field that changes them needs no edit here."""
    return int(re.search(rf"^struct {type_name} \{{.*?\bkBits = (\d+);", header, re.M | re.S)[1])


def _short(header: str, type_name: str) -> str:
    """The header with one type a bit short, whatever other type has as many bits."""
    before, start, body = header.partition(f"struct {type_name} {{")
    bits = _bits(header, type_name)
    return before + start + body.replace(f"kBits = {bits};", f"kBits = {bits - 1};", 1)


def _arms(header: str) -> list[Arm]:
    """The header with a place, a width, a field, a type or a port wrong."""
    return [
        ("field one bit off", _row(header, "q_word", lsb=1), "mbx_ctr_dp_req_t differs from the package in q_word"),
        ("entries of half the width", _row(header, "fmt_in", half=True),
         "mbx_face_t differs from the package in fmt_in"),
        ("field dropped", _row(header, "gm_id", times=0), "mbx_evt_dp_t differs from the package in gm_id"),
        ("field given twice", _row(header, "q_word", times=2),
         "mbx_ctr_dp_req_t differs from the package in a field given twice"),
        ("field of another type", _once(header, "Field<mbx_evt_dp_t> gm_id{", "Field<mbx_pub_t> gm_id{"),
         "mbx_evt_dp_t differs from the package in gm_id"),
        ("type missing", _once(header, "struct mbx_pub_t {", "struct mbx_pub {"), "the type mbx_pub_t is missing"),
        ("type at another type's port", _once(header, "dut.o_ctl_amap_ans;", "dut.o_ctl_edit_ans;"),
         f"mbx_amap_dp_ans_t is not the {_bits(header, 'mbx_amap_dp_ans_t')} bits of o_ctl_amap_ans"),
        ("type a bit short", _short(header, "mbx_gsi_dp_req_t"),
         f"mbx_gsi_dp_req_t is not the {_bits(header, 'mbx_gsi_dp_req_t')} bits of i_ctl_gsi_req"),
    ]


def _wrong_count(write: Callable[[], str], check: Callable[[str], list[str]]) -> tuple[str, bool, object]:
    """The check finds an error in the writer's own count: (name, whether it did, what it said).

    The wrong count stays in place while the check runs, so a check that asked the writer would accept it."""
    right = mailbox_fields.places
    mailbox_fields.places = lambda types, name: [(field, lsb + (field == "nvm_dirty"), bits, entries)
                                                 for field, lsb, bits, entries in right(types, name)]
    try:
        said = check(write())
    finally:
        mailbox_fields.places = right
    return ("writer counts one flag a bit too high",
            said == ["bench header: mbx_face_t differs from the package in nvm_dirty"], said)


def _port_twice() -> tuple[str, bool, object]:
    """Two datapath ports of one type are refused: (name, whether they were, what was said)."""
    twice = "  input  wire mbx_pub_t i_ctl_pub,\n  input  wire mbx_pub_t i_ctl_face,\n"
    try:
        said: object = mailbox_fields.struct_ports(twice)
    except ContractError as exc:
        said = str(exc)
    return ("two datapath ports of one type",
            said == "i_ctl_pub and i_ctl_face of the datapath are both mbx_pub_t", said)


def failures(write: Callable[[], str], check: Callable[[str], list[str]]) -> int:
    """Run every arm. `write` gives the header, `check` the findings on one. Returns the arms that did not bite."""
    header = write()
    results = [_wrong_count(write, check), _port_twice()]
    for name, planted, finding in _arms(header):
        said = check(planted)
        results.append((name, f"bench header: {finding}" in said, said[0] if said else "accepted"))
    for name, bit, said in results:
        print(f"[{'ok' if bit else 'FAIL'}] bench header, {name}: {said}")
    return sum(not bit for _, bit, _ in results)
