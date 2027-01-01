# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""A word that its source holds still, taken whole into another clock."""

from typing import Any

from litex.gen import LiteXModule
from migen import If, Signal
from migen.genlib.cdc import MultiReg

#: The registers that take the word have this attribute; `kl_held_word_constraints` finds them by it.
MARK = ("kl_held_word", "true")


class HeldWordCrossing(LiteXModule):
    """`word` in the clock `odomain`, as `taken`.

    The source flips `told` in the same cycle in which it sets `word`, and then
    holds `word` for more than four cycles of `odomain`. The flip passes two
    registers before `word` is taken, so each of its bits has at least one
    cycle of `odomain` to arrive: no mixed word is ever taken.

    No register here has a reset: one in `odomain` must not count as a flip.
    """

    def __init__(self, word: Any, told: Signal, odomain: str, reset: int) -> None:
        self.taken = taken = Signal(len(word), reset=reset, reset_less=True)
        taken.attr.update({MARK, "keep"})
        told_here = Signal()
        told_before = Signal(reset_less=True)
        self.specials += MultiReg(told, told_here, odomain=odomain)
        sync = getattr(self.sync, odomain)
        sync += [told_before.eq(told_here), If(told_here != told_before, taken.eq(word))]
