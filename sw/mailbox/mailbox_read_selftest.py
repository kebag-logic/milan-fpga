# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""mailbox_read_selftest.py - the planted defects of KL_mbx's register read multiplexer (#870, #1321).

The multiplexer is an AND-OR: a select for each register, and the selected
words ORed in four groups. ``text_arms`` changes that block in a copy of the
skeleton, and the cross-check must name each change. ``refusals`` gives the
generator a contract with two registers at one offset, or a list of registers
with one in a group that is not its place, and it must refuse to write a
skeleton at all. ``gen_mailbox.py --selftest`` runs both.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable
from unittest.mock import patch

import mailbox_skeleton
from mailbox_model import Contract, ContractError

TOP = "hdl/milan/mailbox/KL_mbx.sv"

#: One term of the skeleton's AND-OR read multiplexer: its select and its word.
READ_OR_TERM = re.compile(r"^    (?:rd_group_w\[\d+\] = |              \| )"
                          r"\(\{32\{(rd_hit_w\[\d+\])\}\} & (32'\(.*\))\);?$")


def _priority_chain(texts: dict[str, str]) -> dict[str, str]:
    """A copy of the outputs whose register read multiplexer is a priority
    chain over the same selects again, the form #870's AND-OR replaced."""
    head, rest = texts[TOP].split("  always_comb begin : reg_read\n", 1)
    body, tail = rest.split("\n  end : reg_read\n", 1)
    lines = body.split("\n")
    terms = [m for m in (READ_OR_TERM.match(ln) for ln in lines) if m]
    if not terms:
        raise AssertionError("self-test fixture: the skeleton's read multiplexer has no AND-OR term")
    chain = ([ln for ln in lines if ln.startswith("    rd_hit_w[")] + ["    rd_group_w = '0;"]
             + [f"    if ({m[1]}) rd_group_w[0] = {m[2]};" for m in terms])
    planted = dict(texts)
    planted[TOP] = head + "  always_comb begin : reg_read\n" + "\n".join(chain) + "\n  end : reg_read\n" + tail
    return planted


def _word_in_another_group(texts: dict[str, str]) -> dict[str, str]:
    """A copy of the outputs whose read multiplexer ORs one word of the second
    group into the first. Every register still reads right, for the answer ORs
    the groups; only the cut of #1321 is lost."""
    head, rest = texts[TOP].split("\n    rd_group_w[1] = ", 1)
    opening, moved, tail = rest.split("\n", 2)
    planted = dict(texts)
    planted[TOP] = f"{head.removesuffix(';')}\n{moved};\n    rd_group_w[1] = {opening}\n{tail}"
    return planted


#: Windows laid over one another past load()'s own block checks, each of which
#: the read multiplexer's one-hot proof must refuse (#870): (arm, the contract's
#: field, the field whose value it takes).
OVERLAP_ARMS = (
    ("face block laid over the publication block", "face_base", "pub_base"),
    ("bound-talker table laid over the channel registers", "bnd_base", "ch_base"),
    ("channel registers laid over the global registers", "ch_base", "if_base"),
)


#: Registers in a wrong group (#1321): (the register, the group it is put in). In group 4 or -1 its word would be in no
#: OR and read 0. In 0 or 2 it would read right, and its path would be long again.
GROUP_ARMS = (("NOW_MS", 4), ("SID_LO", -1), ("SID_LO", 0), ("NOW_MS", 2))


def _changed(texts: dict[str, str], old: str, new: str) -> dict[str, str]:
    """A copy of the outputs with one line of the skeleton changed; refused unless it stands there once."""
    if texts[TOP].count(old) != 1:
        raise AssertionError(f"self-test fixture: not once in the skeleton: {old!r}")
    return {**texts, TOP: texts[TOP].replace(old, new)}


def text_arms(base: dict[str, str]) -> list[tuple[str, dict[str, str], str]]:
    """(arm, the outputs with the defect, the words of the finding it must meet)."""
    caps = "    rd_hit_w[1] = rd_off_w == AW2_C'(MBX_REG_CAPS_C);   // CAPS\n"
    low, high = (f"32'(32'(pub_sid_{half}_r[rd_pub_if_w][rd_pub_k_w])))\n" for half in ("lo", "hi"))
    not_an_or = "is not the AND-OR of the contract's"
    return [
        ("skeleton read multiplexer a priority chain again", _priority_chain(base), not_an_or),
        ("skeleton read multiplexer missing a select", _changed(base, caps, ""), not_an_or),
        # #1321: each word is its own register's, and in its own group's OR
        ("skeleton read multiplexer with a word in another group", _word_in_another_group(base), "in its own group"),
        ("skeleton read multiplexer with SID_HI's word under SID_LO's select", _changed(base, low, high),
         "each term's own word once"),
    ]


def refusals(contract: Contract, generate: Callable[[Contract], object]) -> int:
    """Each overlap must be refused in words that name both registers, and each wrong group in words that name its
    register; returns how many were not."""
    failures = 0

    def refused(arm: str, given: Contract, words: str) -> None:
        """Count this arm unless the generator refuses it in these words."""
        nonlocal failures
        try:
            generate(given)
            good, said = False, "accepted"
        except ContractError as exc:
            good, said = words in str(exc), f"refused ({exc})"
        print(f"[{'ok' if good else 'FAIL'}] {arm}: {said}")
        failures += not good

    for arm, field, other in OVERLAP_ARMS:
        refused(f"overlap arm {arm}", dataclasses.replace(contract, **{field: getattr(contract, other)}),
                "both select offset")
    terms = mailbox_skeleton.read_terms(contract)
    for label, group in GROUP_ARMS:
        moved = [dataclasses.replace(term, group=group) if term.label == label else term for term in terms]
        if moved == terms:
            raise AssertionError(f"self-test fixture: no read term {label}")
        with patch.object(mailbox_skeleton, "read_terms", lambda _contract, changed=moved: changed):
            refused(f"group arm {label} in group {group}", contract, f"{label} is in group {group} of")
    return failures
