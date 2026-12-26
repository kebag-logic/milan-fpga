#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Print the bits of state a design holds, from the report of Yosys's `stat -json -width -top <top>`.

scripts/move_proof.sh counts both sides with it before anything is cleaned: a register nobody reads is gone after
the first clean-up. The report's `design` part counts every instance below the top. JSON that ends early does not
parse, so a cut report is an error and never a design without state.

Usage: state_bits.py <report>; exit 1 when the report is cut, is another one, or holds state it cannot count.
"""

import json
import re
import sys

#: A register or a latch of `stat -width`, with its width: $dff_4, $aldffe_8, $dlatchsr_1, $sr_2.
STATE = re.compile(r"\$[a-z]*(?:ff|latch|sr)[a-z]*_(\d+)")
#: A memory already joined into one cell, whose width the report does not give; sv-elab makes none.
JOINED_MEMORY = re.compile(r"\$mem(?:_v2)?(?:_\d+)?")


def state_bits(report: str) -> int:
    """The bits of registers, latches and memories, every instance counted."""
    design = json.loads(report)["design"]
    cells = design["num_cells_by_type"]
    if joined := [kind for kind in cells if JOINED_MEMORY.fullmatch(kind)]:
        raise ValueError(f"memories of unknown size: {', '.join(joined)}")
    registers = sum(count * int(match[1]) for kind, count in cells.items() if (match := STATE.fullmatch(kind)))
    return registers + design["num_memory_bits"]


if __name__ == "__main__":
    try:
        with open(sys.argv[1], encoding="utf-8") as source:
            print(state_bits(source.read()))
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"not a whole report of a design: {error!r}")
