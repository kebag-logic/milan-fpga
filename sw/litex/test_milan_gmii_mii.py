#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Check the AX7101's GMII/MII PHY stages and THE MODE (milan_gmii_mii.py, #1032) in migen's simulator.

  G1  GMII receive is LiteEth's: MilanPHYGMIIMIIRX with `mii` low gives
      LiteEthPHYGMIIRX's valid, data and last on every cycle of the same
      pad and reset stimulus
  G2  GMII transmit is LiteEth's: one octet a clock on the pads, a clock
      after the sink, `ready` a flop at 1
  M1  MII transmit: each octet two clocks, its low nibble first (IEEE 802.3
      22.2.3), TX_EN high through both, `ready` on the high nibble's clock
  M2  MII receive is LiteEth's LiteEthPHYMIIRX on the same pads, one
      capture register later, its `last` included; nibble pairs, low
      first, give every octet
  S1  THE MODE: a link published up at 100 Mb/s starts a change; the Ethernet
      sides are held in reset before the clock switches and through the
      second phase, the sys side through the third, and the datapath sees the
      link only after it
  S2  a word published down keeps the mode; a link published up at 1000 Mb/s
      switches it back; a link up at the mode in force passes at once

Exit 0 when every check holds, 1 when one fails.
"""

from __future__ import annotations

import random
import sys
from collections.abc import Generator

from migen import ClockDomain, Module, Record, Signal
from migen.sim import run_simulation

from liteeth.phy.gmii import LiteEthPHYGMIIRX
from liteeth.phy.mii import LiteEthPHYMIIRX
from milan_gmii_mii import MilanMACMode, MilanPHYGMIIMIIRX, MilanPHYGMIIMIITX

FAILS: list[str] = []


def check(ok: bool, what: str) -> None:
    """Print `what` as a PASS or FAIL line, and keep a failure's name."""
    print(f"[{'PASS' if ok else 'FAIL'}] {what}")
    if not ok:
        FAILS.append(what)


class RxBench(Module):
    """Both receive stages on one pad set and one reset."""

    def __init__(self) -> None:
        self.clock_domains.cd_sys = ClockDomain("sys")
        self.pads = Record([("rx_dv", 1), ("rx_data", 8), ("rx_er", 1)])
        self.reset = Signal()
        self.mii = Signal()
        self.comb += self.cd_sys.rst.eq(self.reset)
        self.submodules.ref = LiteEthPHYGMIIRX(self.pads)
        self.submodules.dut = MilanPHYGMIIMIIRX(self.pads, self.mii)


def g1() -> None:
    """G1: the GMII receive stage matches LiteEth's cycle for cycle under random input and resets."""
    bench = RxBench()
    rng = random.Random(1032)
    mismatches = []

    def stim() -> Generator[object, int, None]:
        """4000 random clocks of pads and reset, both stages' outputs compared each clock."""
        for cycle in range(4000):
            yield bench.pads.rx_dv.eq(rng.random() < 0.8)
            yield bench.pads.rx_data.eq(rng.randrange(256))
            yield bench.reset.eq(rng.random() < 0.03)
            yield
            for name in ("valid", "data", "last"):
                ref = yield getattr(bench.ref.source, name)
                dut = yield getattr(bench.dut.source, name)
                if ref != dut:
                    mismatches.append((cycle, name, ref, dut))
    run_simulation(bench, stim())
    check(not mismatches, f"G1 GMII receive is LiteEth's on 4000 cycles ({mismatches[:3]})")


class TxBench(Module):
    """The transmit stage on its own pad set."""

    def __init__(self) -> None:
        self.clock_domains.cd_sys = ClockDomain("sys")
        self.pads = Record([("tx_en", 1), ("tx_data", 8), ("tx_er", 1)])
        self.mii = Signal()
        self.submodules.dut = MilanPHYGMIIMIITX(self.pads, self.mii)


def transmit(mii: int, octets: list[int]) -> tuple[list[tuple[int, int]], list[int]]:
    """The pads (tx_en, tx_data) a clock, and the clocks an octet was taken on, for one frame: LiteX's stream
    idiom, each octet held until a clock that shows `ready`, a monitor sampling every clock."""
    bench = TxBench()
    pads: list[tuple[int, int]] = []
    taken: list[int] = []
    clock = [0]

    def source() -> Generator[object, int, None]:
        """Offer the frame's octets in LiteX's stream idiom, at the requested mode."""
        yield bench.mii.eq(mii)
        for _ in range(3):
            yield
        sink = bench.dut.sink
        for k, octet in enumerate(octets):
            yield sink.valid.eq(1)
            yield sink.data.eq(octet)
            yield sink.last.eq(k == len(octets) - 1)
            yield
            while not (yield sink.ready):
                yield
            taken.append(clock[0])
        yield sink.valid.eq(0)
        for _ in range(8):
            yield

    def monitor() -> Generator[object, int, None]:
        """Sample the pads every clock and count the clocks."""
        for _ in range(4 * len(octets) + 16):
            yield
            clock[0] += 1
            pads.append(((yield bench.pads.tx_en), (yield bench.pads.tx_data)))
    run_simulation(bench, [source(), monitor()])
    return pads, taken


def g2() -> None:
    """G2: GMII sends one octet a clock, unchanged."""
    octets = [0x55] * 7 + [0xd5, 0x01, 0x80, 0xc2, 0xa7, 0x3c]
    pads, readies = transmit(0, octets)
    sent = [d for en, d in pads if en]
    check(sent == octets, "G2 GMII sends one octet a clock, unchanged")
    check(all(b - a == 1 for a, b in zip(readies, readies[1:])), "G2 GMII takes an octet every clock")


def m1() -> None:
    """M1: MII sends each octet as two nibbles, low first, one octet every second clock."""
    octets = [0x55] * 7 + [0xd5, 0x01, 0x80, 0xc2, 0xa7, 0x3c]
    pads, readies = transmit(1, octets)
    nibbles = [d for en, d in pads if en]
    want = [n for o in octets for n in (o & 0xf, o >> 4)]
    check(nibbles == want, "M1 MII sends each octet as two nibbles, low first (22.2.3)")
    enabled = [en for en, _ in pads]
    first = enabled.index(1)
    check(enabled[first:first + len(want)] == [1] * len(want), "M1 TX_EN high through every nibble of the frame")
    check(all(b - a == 2 for a, b in zip(readies, readies[1:])), "M1 MII takes an octet every second clock")


class MiiRxBench(Module):
    """The MII receive stage beside LiteEth's own LiteEthPHYMIIRX on the raw pads' low nibble."""

    def __init__(self) -> None:
        self.clock_domains.cd_sys = ClockDomain("sys")
        self.pads = Record([("rx_dv", 1), ("rx_data", 8), ("rx_er", 1)])
        self.mii = Signal(reset=1)
        self.submodules.dut = MilanPHYGMIIMIIRX(self.pads, self.mii)
        nibbles = Record([("rx_dv", 1), ("rx_data", 4)])
        self.comb += [nibbles.rx_dv.eq(self.pads.rx_dv), nibbles.rx_data.eq(self.pads.rx_data[0:4])]
        self.submodules.ref = LiteEthPHYMIIRX(nibbles)


def m2() -> None:
    """M2: the MII receive stage matches LiteEth's LiteEthPHYMIIRX, one capture register later."""
    bench = MiiRxBench()
    rng = random.Random(1032)
    dut: list[tuple[int, int, int]] = []
    ref: list[tuple[int, int, int]] = []
    octets: list[int] = []

    def stim() -> Generator[object, int, None]:
        """40 random frames as nibble pairs with noise on RXD[7:4], sampling both stages each clock."""
        yield bench.dut.source.ready.eq(1)
        yield bench.ref.source.ready.eq(1)
        for _ in range(4):
            yield
        for _frame in range(40):
            frame = [0x55] * 7 + [0xd5] + [rng.randrange(256) for _ in range(rng.randrange(1, 12))]
            for o in frame:
                for n in (o & 0xf, o >> 4):
                    yield bench.pads.rx_dv.eq(1)
                    yield bench.pads.rx_data.eq(n | rng.randrange(16) << 4)   # RXD[7:4] are not MII's
                    yield
                    yield from sample()
            for _ in range(rng.randrange(2, 6)):
                yield bench.pads.rx_dv.eq(0)
                yield
                yield from sample()
            octets.extend(frame)

    def sample() -> Generator[object, int, None]:
        """Record both stages' (valid, data, last) this clock."""
        for side, out in ((bench.dut.source, dut), (bench.ref.source, ref)):
            out.append(((yield side.valid), (yield side.data), (yield side.last)))
    run_simulation(bench, stim())
    # the capture register: the stage's octet a clock after LiteEth's on the raw pads
    lag = [d for d in dut[1:]]
    same = all(a == b for a, b in zip(lag, ref[:-1]))
    check(same, "M2 MII receive is LiteEth's LiteEthPHYMIIRX, one capture register later, on 40 frames")
    got = [d for v, d, _ in dut if v]
    check(got == octets, "M2 MII nibble pairs give every octet, low nibble first (22.2.3)")


class ModeBench(Module):
    """THE MODE on its own, at a short phase."""

    def __init__(self, phase: int) -> None:
        self.clock_domains.cd_sys = ClockDomain("sys")
        self.link_up = Signal()
        self.speed = Signal(2, reset=2)
        self.submodules.dut = MilanMACMode(self.link_up, self.speed, phase)


def s1_s2() -> None:
    """S1 and S2: a published speed change runs the three-phase reset window; a word published down keeps the mode."""
    phase = 8
    bench = ModeBench(phase)
    trace: list[tuple[int, int, int, int]] = []

    def sample() -> Generator[object, int, None]:
        """Record (mii, mode_rst, mode_reinit, link_up_o) this clock."""
        d = bench.dut
        trace.append(((yield d.mii), (yield d.mode_rst), (yield d.mode_reinit), (yield d.link_up_o)))

    def run(n: int) -> Generator[object, int, None]:
        """Advance `n` clocks, sampling each."""
        for _ in range(n):
            yield
            yield from sample()

    def stim() -> Generator[object, int, None]:
        """Up at 1000, down, up, 100, down, up at 100, then 1000 again."""
        yield bench.link_up.eq(1)
        yield bench.speed.eq(2)
        yield from run(4)
        gdown = len(trace)
        yield bench.link_up.eq(0)        # published down under GMII: the word's speed field reads 0
        yield bench.speed.eq(0)
        yield from run(3 * phase + 6)
        bench.gdown = (gdown, len(trace))
        yield bench.link_up.eq(1)
        yield bench.speed.eq(2)
        yield from run(4)
        start = len(trace)
        yield bench.speed.eq(1)          # published up at 100 Mb/s
        yield from run(3 * phase + 6)
        yield bench.link_up.eq(0)        # published down
        yield bench.speed.eq(0)
        yield from run(4)
        yield bench.link_up.eq(1)        # up at 100 again: the mode in force
        yield bench.speed.eq(1)
        yield from run(3)
        back = len(trace)
        yield bench.speed.eq(2)          # up at 1000 Mb/s
        yield from run(3 * phase + 6)
        bench.marks = (start, back)
    run_simulation(bench, stim())
    start, back = bench.marks
    t = trace
    g0, g1_ = bench.gdown
    check(all(r[3] == 1 and r[0] == 0 for r in t[:g0]), "S2 a link up at the mode in force passes at once")
    check(all(r[0] == 0 and r[1] == 0 and r[2] == 0 and r[3] == 0 for r in t[g0 + 1:g1_]),
          "S2 a word published down keeps the mode")
    check(all(r[3] == 1 and r[0] == 0 for r in t[g1_ + 1:start]), "S2 a link up at the mode in force passes at once")
    change = t[start:start + 3 * phase + 6]
    flip = next((k for k, r in enumerate(change) if r[0] == 1), None)
    check(flip is not None, "S1 a link published up at 100 Mb/s switches the mode")
    if flip is not None:
        check(all(r[1] == 1 for r in change[1:flip + 1]), "S1 the Ethernet sides are in reset before the switch")
        rst_end = max(k for k, r in enumerate(change) if r[1] == 1)
        check(sum(r[1] for r in change[flip:]) >= phase - 1,
              "S1 the Ethernet sides stay in reset a phase after the switch")
        reinit_end = max(k for k, r in enumerate(change) if r[2] == 1)
        check(reinit_end - rst_end >= phase - 1, "S1 the sys side stays held a phase after the Ethernet sides")
        up = [k for k, r in enumerate(change) if r[3] == 1]
        check(bool(up) and min(up) > reinit_end and all(r[3] == 0 for r in change[:reinit_end + 1]),
              "S1 the datapath sees the link only after the change")
    down = t[start + 3 * phase + 6:back]
    check(all(r[0] == 1 and r[1] == 0 and r[3] == 0 for r in down[:4]), "S2 a word published down keeps the mode")

    check(down[-1][3] == 1 and down[-1][1] == 0, "S2 a link up again at the mode in force passes at once")
    ret = t[back:]
    check(ret[-1][0] == 0 and ret[-1][3] == 1 and any(r[1] for r in ret),
          "S2 a link published up at 1000 Mb/s switches back, through the same reset")


def run_all() -> list[str]:
    """Every check, the failures' names."""
    FAILS.clear()
    g1()
    g2()
    m1()
    m2()
    s1_s2()
    return list(FAILS)


#: THE PLANTS (--self-test): each a defect planted in a copy of milan_gmii_mii.py, (name, the source as it is, the
#: defect, the check that must fail by name).
PLANTS = (
    ("mode-never-switches", "If(count == 2 * phase, self.mii.eq(target)),",
     "If(count == 2 * phase, self.mii.eq(self.mii)),", "S1 a link published up at 100 Mb/s switches the mode"),
    ("mode-reset-dropped", "self.mode_rst.eq(count > phase),", "self.mode_rst.eq(0),",
     "S1 the Ethernet sides are in reset before the switch"),
    ("mode-link-ungated", "self.link_up_o.eq(link_up & (count == 0) & (want == self.mii)),",
     "self.link_up_o.eq(link_up),", "S1 the datapath sees the link only after the change"),
    ("mode-kept-down-lost", "self.comb += want.eq(Mux(link_up, speed != 2, self.mii))",
     "self.comb += want.eq(speed != 2)", "S2 a word published down keeps the mode"),
    ("mii-high-nibble-first", "nibble = Mux(high, sink.data[4:8], sink.data[0:4])",
     "nibble = Mux(high, sink.data[0:4], sink.data[4:8])",
     "M1 MII sends each octet as two nibbles, low first (22.2.3)"),
    ("mii-ready-every-clock", "self.comb += sink.ready.eq(Mux(mii, high, gmii_ready))",
     "self.comb += sink.ready.eq(gmii_ready)", "M1 MII takes an octet every second clock"),
    ("gmii-rx-last-late", "gmii.last.eq(~pads.rx_dv & gmii.valid),", "gmii.last.eq(~rx_dv & gmii.valid),",
     "G1 GMII receive is LiteEth's on 4000 cycles"),
    ("mii-rx-high-nibble", "nibbles.rx_data.eq(rx_data[0:4])", "nibbles.rx_data.eq(rx_data[4:8])",
     "M2 MII nibble pairs give every octet, low nibble first (22.2.3)"),
)


def self_test() -> int:
    """The clean run passes; each plant, run on a planted copy beside this file's, fails its named check."""
    import subprocess
    import tempfile
    from pathlib import Path
    here = Path(__file__).resolve().parent
    source = (here / "milan_gmii_mii.py").read_text(encoding="utf-8")
    clean = run_all()
    if clean:
        print(f"SELF-TEST REFUSED: the clean run fails {clean}")
        return 1
    missed = 0
    for name, old, new, must in PLANTS:
        if source.count(old) != 1:
            print(f"[REFUSED] {name}: its source line is not in milan_gmii_mii.py exactly once")
            missed += 1
            continue
        with tempfile.TemporaryDirectory(prefix="gmii-mii-plant-") as tmp:
            (Path(tmp) / "milan_gmii_mii.py").write_text(source.replace(old, new), encoding="utf-8")
            (Path(tmp) / "test_milan_gmii_mii.py").write_text(Path(__file__).read_text(encoding="utf-8"),
                                                              encoding="utf-8")
            run = subprocess.run([sys.executable, "-B", str(Path(tmp) / "test_milan_gmii_mii.py")],
                                 capture_output=True, text=True, timeout=600)
        caught = run.returncode == 1 and f"[FAIL] {must}" in run.stdout
        print(f"[{'CAUGHT' if caught else 'MISSED'}] {name}: {must!r}")
        missed += not caught
    print(f"test_milan_gmii_mii self-test: {'PASS' if not missed else 'FAIL'} ({missed} missed of {len(PLANTS)})")
    return 1 if missed else 0


def main() -> int:
    """Run every check, or with --self-test every plant; exit 1 on a failure."""
    if "--self-test" in sys.argv[1:]:
        return self_test()
    failed = run_all()
    print(f"test_milan_gmii_mii: {'FAIL' if failed else 'PASS'} ({len(failed)} failed)")
    print(f"RESULT: {'FAIL' if failed else 'PASS'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
