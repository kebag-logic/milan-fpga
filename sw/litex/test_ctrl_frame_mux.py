#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""test_ctrl_frame_mux.py - milan_soc.CtrlFrameMux, the two-interface split's frame mux (#962), in migen's simulator.

Receive: random frames arrive on both interfaces with random gaps, and KL_mbx's side takes bytes when it pleases.
Every frame must reach it whole, in its interface's order, tagged with its interface for every byte, with no two
frames interleaved, and nothing under valid may change before the byte is taken. Transmit: random frames, each
for a random interface, must each reach that interface whole, and the other none of it. Three planted copies of
the class (the grant not held back, the grant ended at every byte, transmit's ready from the wrong interface) must
each fail, each a subclass overriding one of the class's three decisions. Exit 0 = PASS.
"""
from __future__ import annotations

import random
from collections.abc import Iterator
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import milan_soc  # noqa: E402
from migen import run_simulation  # noqa: E402

FRAMES = 120


def frames(rng: random.Random, n: int) -> list[list[int]]:
    """n frames of 1 to 40 random bytes."""
    return [[rng.randrange(256) for _ in range(rng.randrange(1, 41))] for _ in range(n)]


def receive(cls: type, seed: int) -> list[str]:
    """Run the receive half; the findings, none for a correct mux."""
    rng = random.Random(seed)
    dut = cls()
    sent = [frames(rng, FRAMES), frames(rng, FRAMES)]
    got: list[tuple[int, list[int]]] = []
    findings: list[str] = []

    def source(i: int) -> Iterator[object]:
        """Interface i's frames, a byte at a time, with random gaps."""
        ep = dut.rx[i]
        for f in sent[i]:
            for k, b in enumerate(f):
                while rng.random() < 0.3:
                    yield ep.valid.eq(0)
                    yield
                yield ep.valid.eq(1)
                yield ep.data.eq(b)
                yield ep.last.eq(k == len(f) - 1)
                yield
                while not (yield ep.ready):
                    yield
            yield ep.valid.eq(0)
        yield ep.valid.eq(0)

    def sink() -> Iterator[object]:
        """KL_mbx's side: takes bytes when it pleases, and checks each frame as it arrives."""
        cur: list[int] = []
        cur_if = None
        held = None
        idle = 0
        while len(got) < 2 * FRAMES and idle < 20_000:
            ready = rng.random() < 0.6
            yield dut.m_ready.eq(ready)
            yield
            valid = yield dut.m_valid
            if not valid:
                idle += 1
                held = None
                continue
            idle = 0
            word = ((yield dut.m_data), (yield dut.m_last), (yield dut.m_if))
            if held is not None and held != word:
                findings.append(f"a byte under valid changed before it was taken: {held} then {word}")
            if not ready:
                held = word
                continue
            held = None
            data, last, iface = word
            if cur_if is not None and iface != cur_if:
                findings.append(f"interface {iface}'s byte inside interface {cur_if}'s frame")
            cur_if = iface
            cur.append(data)
            if last:
                got.append((iface, cur))
                cur, cur_if = [], None

    run_simulation(dut, [source(0), source(1), sink()])
    for i in (0, 1):
        mine = [f for iface, f in got if iface == i]
        if mine != sent[i]:
            findings.append(f"interface {i}: {len(mine)} frames reached KL_mbx, {len(sent[i])} sent, or not whole "
                            "and in order")
    return findings


def transmit(cls: type, seed: int) -> list[str]:
    """Run the transmit half; the findings, none for a correct mux."""
    rng = random.Random(seed + 1)
    dut = cls()
    sent = [(rng.randrange(2), f) for f in frames(rng, FRAMES)]
    got: list[list[list[int]]] = [[], []]
    findings: list[str] = []

    def source() -> Iterator[object]:
        """KL_mbx's transmit side: each frame for its interface."""
        for iface, f in sent:
            yield dut.t_if.eq(iface)
            for k, b in enumerate(f):
                yield dut.t_valid.eq(1)
                yield dut.t_data.eq(b)
                yield dut.t_last.eq(k == len(f) - 1)
                yield
                while not (yield dut.t_ready):
                    yield
            yield dut.t_valid.eq(0)
        yield dut.t_valid.eq(0)

    def sink(i: int) -> Iterator[object]:
        """Interface i's transmit side: takes bytes when it pleases."""
        ep = dut.tx[i]
        cur: list[int] = []
        idle = 0
        while idle < 2_000:
            ready = rng.random() < 0.5
            yield ep.ready.eq(ready)
            yield
            if (yield ep.valid) and ready:
                idle = 0
                cur.append((yield ep.data))
                if (yield ep.last):
                    got[i].append(cur)
                    cur = []
            else:
                idle += 1

    run_simulation(dut, [source(), sink(0), sink(1)])
    for i in (0, 1):
        want = [f for iface, f in sent if iface == i]
        if got[i] != want:
            findings.append(f"interface {i}: {len(got[i])} frames out, {len(want)} sent to it, or not whole")
    return findings


class GrantNotHeld(milan_soc.CtrlFrameMux):
    """Planted: KL_mbx sees a byte before its interface is granted."""

    def _presented(self, locked: object, valid: object) -> object:
        """Every waiting byte at once."""
        return valid


class GrantPerByte(milan_soc.CtrlFrameMux):
    """Planted: the grant ends with every byte taken, not the frame's last."""

    def _released(self) -> object:
        """Any byte taken."""
        return self.m_valid & self.m_ready


class TxReadySwapped(milan_soc.CtrlFrameMux):
    """Planted: transmit's ready is the other interface's."""

    def _tx_ready(self) -> object:
        """The interface `t_if` does not name."""
        return milan_soc.Mux(self.t_if, self.tx[0].ready, self.tx[1].ready)


MUTANTS = (("the grant not held back", GrantNotHeld, receive), ("the grant ended at every byte", GrantPerByte, receive),
           ("transmit's ready from the wrong interface", TxReadySwapped, transmit))


def main() -> int:
    """The mux on three seeds, then each planted copy; exit 1 on any finding of the real one or a survivor."""
    failures = 0
    for seed in (962, 963, 964):
        for half in (receive, transmit):
            found = half(milan_soc.CtrlFrameMux, seed)
            print(f"  [{'ok  ' if not found else 'FAIL'}] {half.__name__}, seed {seed}"
                  + ("" if not found else ": " + "; ".join(found[:3])))
            failures += bool(found)
    for what, cls, half in MUTANTS:
        found = half(cls, 962)
        print(f"  [{'ok  ' if found else 'FAIL'}] planted: {what} "
              + (f"is caught ({found[0]})" if found else "SURVIVED"))
        failures += not found
    print(f"test_ctrl_frame_mux: {failures} failure(s)")
    print(f"RESULT: {'FAIL' if failures else 'PASS'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
