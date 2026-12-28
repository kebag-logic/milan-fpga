# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Planted defects of the kept-Talker figure (srp_mbx.h SRP_KEPT_TALKERS; #969): a platform states how many Talkers of
StreamIDs no binding holds an interface keeps, and the pool funds them past the 12 its fixed blocks fund.

srp_mutants.py plants each at the kept-figure arm (srp_arms.kept_figure_arms: 1x1, two interfaces, the figure 64),
where the figure, not #977's one-interface bound, decides; the named test must fail on its own words. Every name
starts with PREFIX, which only the two-interface campaign plants (test_ctrl_firmware.run_srp_mutants).
"""
from __future__ import annotations

from typing import Callable, TypeVar

import srp_arms

T = TypeVar("T")

PREFIX = "kept-figure-"

BOUNDED = "SrpEarlyTalker.RegistrationsKeptBeforeABindingAreBoundedByThePlatformsFigure"
FIGURE = "#ifndef SRP_KEPT_TALKERS\n#define SRP_KEPT_TALKERS CTRL_SRP_SINKS\n#endif\n"
MEDIUM = "((SRP_POOL_FIXED_BLOCKS + SRP_POOL_KEPT_BLOCKS + 3u * CTRL_SRP_SOURCES"


def defects(kind: Callable[..., T]) -> tuple[T, ...]:
    """Every defect of the figure, built with srp_mutants.Defect."""
    at = {"path": "srp/srp_mbx.h", "kept": srp_arms.KEPT_FIGURE}
    return (
        # the platform's figure overridden by the shape's own: the arm's 64 is kept as the inputs' count
        kind(PREFIX + "overridden", BOUNDED, FIGURE,
             "#undef SRP_KEPT_TALKERS\n#define SRP_KEPT_TALKERS CTRL_SRP_SINKS\n",
             "one block for each registration kept", **at),
        # the figure's own blocks left out of the pool: past the fixed blocks' 12, the kept are refused blocks
        kind(PREFIX + "unfunded", BOUNDED, MEDIUM, "((SRP_POOL_FIXED_BLOCKS + 3u * CTRL_SRP_SOURCES",
             "the pool funds every registration the figure keeps", **at),
    )
