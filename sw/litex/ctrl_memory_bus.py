# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""ctrl_memory_bus.py - the Wishbone cycles test_ctrl_memory.py's bank simulation (its arm 3) presents to
milan_soc.CtrlMemory: one request held until its answer, the cycle ended with an idle clock, a read presented on the
cycle the previous answer is seen, and a sweep of addresses. Each returns what the bus answered, ack, err, both or
none within eight clocks, and the data read. It has no test of its own: arm 3 runs every cycle here against the real
banks, with the bank edges and the hole past them as its oracle.
"""
from __future__ import annotations

from collections.abc import Generator
from typing import Any

from litex.soc.interconnect import wishbone

#: What a migen stimulus process is: it yields reads and writes and is sent
#: back whatever a read resolved to.
Stim = Generator[Any, Any, Any]


def request(bus: wishbone.Interface, adr: int, we: int = 0, dat: int = 0, sel: int = 0xF) -> Stim:
    """Present one Wishbone request and hold it."""
    yield bus.adr.eq(adr)
    yield bus.we.eq(we)
    yield bus.dat_w.eq(dat)
    yield bus.sel.eq(sel)
    yield bus.cyc.eq(1)
    yield bus.stb.eq(1)


def response(bus: wishbone.Interface) -> Stim:
    """('ack' | 'err' | 'both' | 'none', dat_r) within eight clocks of the request."""
    for _ in range(8):
        yield
        ack, err = (yield bus.ack), (yield bus.err)
        if ack or err:
            return {(1, 0): "ack", (0, 1): "err"}.get((ack, err), "both"), (yield bus.dat_r)
    return "none", None


def release(bus: wishbone.Interface) -> Stim:
    """End the cycle, with one idle clock."""
    yield bus.cyc.eq(0)
    yield bus.stb.eq(0)
    yield


def access(bus: wishbone.Interface, adr: int, we: int = 0, dat: int = 0, sel: int = 0xF) -> Stim:
    """One Wishbone cycle and its answer."""
    yield from request(bus, adr, we, dat, sel)
    answer = yield from response(bus)
    yield from release(bus)
    return answer


def back_to_back(bus: wishbone.Interface, hole: int, good: int) -> Stim:
    """A read of `hole`, then a read of `good` presented on the cycle the first answer is seen."""
    yield from request(bus, hole)
    first = yield from response(bus)
    yield bus.adr.eq(good)
    second = yield from response(bus)
    yield from release(bus)
    return first, second


def sweep(bus: wishbone.Interface, addresses: list[int], we: int = 0, dat: int = 0) -> Stim:
    """One access to each address, in order; their answers."""
    out = []
    for a in addresses:
        out.append((yield from access(bus, a, we, dat)))
    return out
