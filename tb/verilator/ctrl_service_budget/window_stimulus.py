# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""window_stimulus.py - what a group's script sends inside its composed window, read off the script itself.

selftest.py's load checks hold each composed window's stimulus to its row's defined load (README, Backlog rows), so
the count comes from the steps the testbench runs, never from what the group declares: stimulus() counts the records
of each receive channel (a frame by its EtherType and AVTP subtype, a reply by its channel), the grandmaster changes
and the LINK events between the window's two marks. Input: a scenario.Group; output: the counts by name.
"""
from __future__ import annotations

import scenario


def channel_of(frame: bytes) -> str:
    """The receive channel a stimulus frame is for, from its EtherType and AVTP subtype (gptp's is 0x88F7)."""
    ethertype = int.from_bytes(frame[12:14], 'big')
    if ethertype == 0x88F7:   # IEEE 802.1AS-2020 11.3.5's EtherType, as mailbox.yaml's gptp channel cites it
        return 'gptp'
    if ethertype in (scenario.f.ETH_MSRP, scenario.f.ETH_MVRP):
        return 'srp'
    if ethertype != scenario.f.ETH_AVTP:
        return '-'
    return {0xFA: 'adp', 0xFB: 'aecp', 0xFC: 'acmp', 0xFE: 'maap'}[frame[14]]


def stimulus(group: scenario.Group) -> dict[str, int]:
    """What the group's script sends inside its composed window: records per channel, GM and LINK events."""
    out: dict[str, int] = {}
    inside = False
    names = [ch.name for ch in scenario.CONTRACT.channels]
    for step in group.steps:
        words = step.split()
        inside = {'mark composed': True, 'mark composed_end': False}.get(step, inside)
        if not inside or words[0] not in ('frame', 'reply', 'gm', 'link'):
            continue
        name = (channel_of(bytes.fromhex(words[2])) if words[0] == 'frame' else names[int(words[2])]
                if words[0] == 'reply' else words[0].upper())
        out[name] = out.get(name, 0) + 1
    return out
