#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""lint_placements.py - the modules `scripts/lint_rtl.py` lints a second time, at parameters other than their defaults.

The sweep elaborates a module at its default parameters. A generate branch that is off there is never checked for a
width, even when a product ships it. The table below names each such module and the parameters that switch the branch
on. A finding that both runs show is counted once.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

#: module -> the parameters of each further run
PLACEMENTS: dict[str, tuple[tuple[str, ...], ...]] = {
    # the control protocols in firmware, over the mailbox (#665); by default the hardware runs them
    "milan_datapath": (("-GCTRL_SPLIT_P=1",),),
}

#: the control's defect: a value one bit too wide, in the split branch alone
DATAPATH = "hdl/milan/milan_datapath.sv"
RIGHT = "    assign pp_aecp_clk_src_index_w = i_ctl_face.clk_src_index;\n"
WRONG = "    assign pp_aecp_clk_src_index_w = {1'b0, i_ctl_face.clk_src_index};\n"


def runs(tops: Iterable[str]) -> list[tuple[str, list[str]]]:
    """Every lint run: each top at its defaults, then once for each row of the table. A row without a top is refused."""
    names = list(tops)
    lost = sorted(set(PLACEMENTS) - set(names))
    if lost:
        raise ValueError(f"lint_placements.py names no swept module: {', '.join(lost)}")
    return ([(name, []) for name in names]
            + [(name, list(params)) for name, rows in PLACEMENTS.items() for params in rows])


def _seen(result: tuple) -> bool:
    """Whether a lint run reports the control's defect, at its line."""
    return any(v.code == "WIDTHTRUNC" and v.source == WRONG.strip() for v in result[1])


def self_test(base: list[str], root: Path, lint: Callable[[str, list[str]], tuple]) -> int:
    """The second run of the datapath refuses a wrong width that the first cannot see. Returns 0 when every arm holds.

    `base` and `lint` are the sweep's own command and call."""
    text = (root / DATAPATH).read_text(encoding="utf-8")
    if text.count(RIGHT) != 1:
        raise AssertionError(f"the control's line does not occur exactly once in {DATAPATH}")
    split = list(PLACEMENTS["milan_datapath"][0])
    with tempfile.TemporaryDirectory() as td:
        planted = Path(td) / Path(DATAPATH).name
        planted.write_text(text.replace(RIGHT, WRONG), encoding="utf-8")
        wrong = [str(planted) if arg == DATAPATH else arg for arg in base]
        commands = [wrong, wrong + split, base + split, base + ["-GNO_SUCH_PLACEMENT_P=1"]]
        with ThreadPoolExecutor(max_workers=2) as pool:
            default, other, tracked, unknown = pool.map(lambda command: lint("milan_datapath", command), commands)

    try:
        said = runs(["another_module"])
    except ValueError:
        said = None
    cases = [
        ("wrong-width-hidden-by-default", not _seen(default) and not default[2]),
        ("wrong-width-refused-in-split", _seen(other)),
        ("tracked-split-elaborates", not _seen(tracked) and not tracked[2]),
        ("unknown-parameter-refused", bool(unknown[2])),
        ("row-without-a-module-refused", said is None),
    ]
    for name, ok in cases:
        print("  [self-test] %-29s %s" % (name, "OK" if ok else "FAILED"))
    return 0 if all(ok for _, ok in cases) else 1
