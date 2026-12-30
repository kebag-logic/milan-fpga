#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Run an image script unchanged, every entry of the memory ledger (ctrl_memory.LEDGERED) raised by some tiles.

Only for the images of link_layouts.py: their space in the hot code is in no product, and an 8x8 image has no room
for it within its entry. The first argument is the tiles; the rest are the script and its own arguments.
"""
import dataclasses
import runpy
import sys
from pathlib import Path
from unittest.mock import patch


def raised(ledger: dict, tiles: float) -> dict:
    """The ledger with `tiles` RAMB36 more at every entry."""
    return {name: dataclasses.replace(entry, tiles=entry.tiles + tiles) for name, entry in ledger.items()}


def lifted(ledger: dict, tiles: float) -> patch.dict:
    """A context in which every entry of `ledger` is `tiles` RAMB36 higher."""
    return patch.dict(ledger, raised(ledger, tiles))


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'sw/litex'))
    import ctrl_memory
    ctrl_memory.LEDGERED.update(raised(ctrl_memory.LEDGERED, float(sys.argv[1])))
    sys.argv = sys.argv[2:]
    sys.path[0:0] = [str(Path(sys.argv[0]).resolve().parent)]
    runpy.run_path(sys.argv[0], run_name='__main__')
