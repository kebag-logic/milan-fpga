# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Planted defects of THE ADMISSION (#884, ctrl_loop.h): a record with a stated cost started only while the pass's
remaining share holds it; the stated channel served last of tier 1, only once tier 1's first channel left no record,
whatever the others left, its due and no more, given where the rotation zeroed the cap, the rotation's cap put back
after it; and a stated channel that is tier 1's first or THE DRAIN's served by its own tier alone, a cost outside the
table changing nothing, no clock no wait.

ctrl_mutants.py plants them with the rest of the control table. Each is caught by the port arm, which builds the loop
with THE ADMISSION (ctrl_arms.ADMISSION), at the L29, L29b or L29c assertion its words quote. Every one changes what
the loop takes but admission-cap-not-restored, an invariant of the loop's state that L29c reads directly: nothing
after the stated take reads the cap differently today (ctrl_loop.c).
"""
from __future__ import annotations

from typing import Callable, TypeVar

T = TypeVar("T")

LOOP_C = "loop/ctrl_loop.c"
L29 = "Loop.L29ARecordWithAStatedCostStartsOnlyWhileTheShareHoldsIt"
L29B = "Loop.L29bAStatedChannelIsServedByItsOwnTier"
L29C = "Loop.L29cAStatedChannelIsTierOnesLastAndTakesItsDue"
#: The rotation's test of a channel it serves, and tier 1's last's test of a stated one.
ROTATION = "if (l->rx[ch].fn != NULL && ch + 1u != l->drain_ch && ch + 1u != l->first_ch && !stated(l, ch)) {"
LAST = "if (l->rx[ch].fn != NULL && stated(l, ch) && ch + 1u != l->drain_ch && ch + 1u != l->first_ch) {"
#: The stated channel's take, its due.
TAKE = "work += service_rx(l, ch, due, l->deadline, false);"


def mutants(kind: Callable[..., T]) -> tuple[T, ...]:
    """THE ADMISSION's defects, each as kind(name, path, old, new, arm, test, words)."""
    return (*admission_mutants(kind), *order_mutants(kind), *tier_mutants(kind))


def admission_mutants(kind: Callable[..., T]) -> tuple[T, ...]:
    """The admission itself: read against the share, at the take's own clock, and with no clock no wait."""
    return (
        # a record with a stated cost started whatever the pass's remaining share holds
        kind("admission-ignored", LOOP_C,
             "\t\t\tif ((int32_t)(l->deadline - now - l->rx[ch].cost_us) < 0) {\n\t\t\t\tbreak;\n\t\t\t}\n", "",
             "port", L29, "L29 a record whose cost"),
        # with no clock bound, a stated channel's record waits as if the share were spent
        kind("admission-no-clock-waits", LOOP_C, "\t\tif (l->rx[ch].cost_us != 0u && l->clock != NULL) {\n",
             "\t\tif (l->rx[ch].cost_us != 0u && l->clock == NULL) {\n\t\t\tbreak;\n\t\t}\n"
             "\t\tif (l->rx[ch].cost_us != 0u && l->clock != NULL) {\n",
             "port", L29B, "L29b with no clock bound a stated channel's record is taken at its due"),
        # past the cap the admission read at no clock at all, not at the read the take has just made
        kind("admission-stale-clock", LOOP_C, "now = k >= l->rx_cap ? now : l->clock(l->clock_ctx);",
             "now = k >= l->rx_cap ? 0u : l->clock(l->clock_ctx);",
             "port", L29B, "L29b the record past the cap waits on the take's own clock"),
        # a cost stated for a channel outside the table written past it
        kind("admission-bound", LOOP_C, "\tif (ch < MBX_N_CH) {\n\t\tl->rx[ch].cost_us = cost_us;",
             "\tif (ch <= MBX_N_CH) {\n\t\tl->rx[ch].cost_us = cost_us;",
             "port", L29B, "L29b a channel outside the table changes nothing"),
    )


def order_mutants(kind: Callable[..., T]) -> tuple[T, ...]:
    """The stated channel's place: tier 1's last, gated by its first channel's records alone, its due, the cap put
    back."""
    return (
        # the stated channel back in tier 1's rotation, so its admission is read before the others' takes
        kind("admission-not-last", LOOP_C, ROTATION, ROTATION.replace(" && !stated(l, ch)", ""),
             "port", L29, "L29 the other channels' records first"),
        # the stated channel served while tier 1's first channel still holds records
        kind("admission-before-first-done", LOOP_C, "\tif (open) {\n\t\tconst uint32_t cap = l->rx_cap;",
             "\tif (open || true) {\n\t\tconst uint32_t cap = l->rx_cap;",
             "port", L29C, "L29c a pass whose first channel leaves records takes no stated-channel record"),
        # served only once every tier-1 channel, not only the first, left no record it would take
        kind("admission-gated-by-rotation", LOOP_C, "\tif (open) {\n\t\tconst uint32_t cap = l->rx_cap;",
             "\t(void)open;\n\tif (l->rx_left == 0u) {\n\t\tconst uint32_t cap = l->rx_cap;",
             "port", L29C, "L29c a record another tier-1 channel left does not hold the stated one back"),
        # the stated take left on the cap the rotation zeroed, so it takes nothing while records are held to it
        kind("admission-cap-not-given", LOOP_C, "\t\tl->rx_cap = due;\n", "",
             "port", L29C, "L29c the stated channel is given its due where the rotation zeroed the cap"),
        # the stated take given a cap short of its due, so records held to it are taken one a pass
        kind("admission-cap-short", LOOP_C, "\t\tl->rx_cap = due;\n", "\t\tl->rx_cap = 1u;\n",
             "port", L29C, "L29c the stated channel is given its due where the rotation zeroed the cap"),
        # one record a pass in place of its due
        kind("admission-due-one", LOOP_C, TAKE, TAKE.replace("ch, due,", "ch, 1u,"),
             "port", L29C, "L29c a pass with room takes the stated channel's due"),
        # the take not held to its due, but to THE DRAIN's records
        kind("admission-past-due", LOOP_C, TAKE, TAKE.replace("ch, due,", "ch, CTRL_LOOP_DRAIN_RECORDS,"),
             "port", L29C, "L29c a pass with room takes the stated channel's due"),
        # the take looks once past its due, so a take that emptied the ring clears its bit and THE DRAIN runs
        kind("admission-looks-past-due", LOOP_C, TAKE, TAKE.replace("ch, due,", "ch, due + 1u,"),
             "port", L29C, "L29c THE DRAIN's channel waits a pass behind a stated take of its due"),
        # the stated channel's due left in rx_cap: a state invariant, caught by L29c's read of the field
        kind("admission-cap-not-restored", LOOP_C, "\t\tl->rx_cap = cap;\n\t}\n#endif\n",
             "\t\t(void)cap;\n\t}\n#endif\n",
             "port", L29C, "L29c the rotation's cap is put back"),
    )


def tier_mutants(kind: Callable[..., T]) -> tuple[T, ...]:
    """A stated channel that is tier 1's first or THE DRAIN's: served by its own tier, not again as tier 1's last."""
    return (
        kind("admission-drain-again", LOOP_C, LAST, LAST.replace(" && ch + 1u != l->drain_ch", ""),
             "port", L29B, "L29b THE DRAIN's channel is taken by its own tier alone"),
        kind("admission-first-again", LOOP_C, LAST, LAST.replace(" && ch + 1u != l->first_ch", ""),
             "port", L29B, "L29b the first channel is taken by its own tier alone"),
    )
