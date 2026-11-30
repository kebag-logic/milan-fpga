#!/usr/bin/env python3
"""channel_of_equivalence.py - check that window_stimulus.channel_of answers as selftest.channel_of did.

Purpose: the module split rewrote this one function instead of moving it. This compares the function as it stood at
the old revision with the new module's, over every EtherType and AVTP subtype either can tell apart, and over the
whole 16-bit EtherType range with a non-AVTP payload.

Inputs:  TREE  a checkout at the new revision (its harness modules are imported)
         OLD   the old revision, read with `git show` from TREE's repository
Output:  one line: how many frames were compared and how many answers differed.
Run:     python3 channel_of_equivalence.py TREE OLD     (a Python that can import the harness: its LiteX packages)
"""
import ast
import subprocess
import sys
from pathlib import Path

if len(sys.argv) != 3:
    sys.exit(__doc__)
TREE, OLD = Path(sys.argv[1]).resolve(), sys.argv[2]
HARNESS = 'tb/verilator/ctrl_service_budget'
sys.path.insert(0, str(TREE / HARNESS))
import scenario  # noqa: E402
import window_stimulus  # noqa: E402

source = subprocess.run(['git', '-C', str(TREE), 'show', f'{OLD}:{HARNESS}/selftest.py'], capture_output=True,
                        text=True, check=True).stdout
old_def = next(node for node in ast.parse(source).body
               if isinstance(node, ast.FunctionDef) and node.name == 'channel_of')
namespace = {'scenario': scenario}
exec(compile(ast.Module([old_def], []), 'selftest.py at the old revision', 'exec'), namespace)  # noqa: S102
old_channel_of = namespace['channel_of']


def frame(ethertype: int, subtype: int) -> bytes:
    """A frame of that EtherType whose first payload octet is the AVTP subtype."""
    return bytes(12) + ethertype.to_bytes(2, 'big') + bytes([subtype]) + bytes(45)


compared = differed = 0
for ethertype in range(0x10000):
    subtypes = (0xFA, 0xFB, 0xFC, 0xFE) if ethertype == scenario.f.ETH_AVTP else (0x00, 0xFA)
    for subtype in subtypes:
        compared += 1
        differed += old_channel_of(frame(ethertype, subtype)) != window_stimulus.channel_of(frame(ethertype, subtype))
print(f'channel_of: {compared} frames compared, {differed} answers differ; gptp frame -> '
      f'{window_stimulus.channel_of(frame(0x88F7, 0))}, MSRP -> {window_stimulus.channel_of(frame(scenario.f.ETH_MSRP, 0))}')
