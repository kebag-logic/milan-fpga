# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Planted defects of the snapshot and the reclaim (#665): the snapshot walks the registrar only after a change it
copies, and poll reclaims only after a change that can leave a freeable attribute.

srp_mutants.py plants each into a copy of sw/firmware/ctrl with the rest of its table, right after its own table and
in this order, and the named srp_mbx.cpp test must fail on its own words.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

import srp_lane_mutants

T = TypeVar("T")


def defects(kind: Callable[..., T]) -> tuple[T, ...]:
    """Every defect of the snapshot and the reclaim, built with srp_mutants.Defect."""
    return (
        kind('binding-change-not-copied','HeldRegistrationsAreWhatAWalkCopiesAfterEveryStep',
             '    *s = replacement;\n'
             '    i->stale = true; // snapshot matches registrations against the bindings (#665)\n',
             '    *s = replacement;\n',
             'holds what a walk copies'),
        kind('snapshot-walks-once','HeldRegistrationsAreWhatAWalkCopiesAfterEveryStep',
             '    if (!i->stale) {\n', '    if (i->owner->walks != 0u) {\n',
             'holds what a walk copies'),
        kind('unchanged-record-walks','ARecordThatChangesNoRegistrationCostsNoWalk',
             '    if (!i->stale) {\n', '    if (!i->stale && !i->link) {\n',
             'a record that changes nothing walks no registrar'),
        kind('own-listener-declaration-not-copied','OwnDeclarationsThatRewriteARegisteredValueAreCopied',
             srp_lane_mutants.DECLARATION, '', 'the own Listener Ready declaration rewrote the registered Listener'),
        kind('own-talker-declaration-not-copied','OwnDeclarationsThatRewriteARegisteredValueAreCopied',
             '    bool done = true;\n'
             '    // A join rewrites the value of the attribute a registration shares (#665).\n'
             '    i->stale = true;\n', '    bool done = true;\n',
             "the adopted Domain's Talker declaration rewrote the registered Talker"),
        kind('reclaim-forgotten-while-owed','ReclaimWaitsWhileItsParticipantHoldsTheOwedFrame',
             '        i->reclaim = i->owner->owed_len != 0u;\n', '        i->reclaim = false;\n',
             'a reclaim lwSRP refused for the held frame is owed after it'),
    )
