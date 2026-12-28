# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Start a KSZ9031RNX whose 125 MHz output is the design's only clock.

The Zynq-7020 test board straps that output off, so after every PHY reset it stands
still until bit 1 of MMD register 2.0 is written. Nothing clocked by it can do
that. This block runs on the configuration oscillator (CFGMCLK, 65 MHz +-50 %),
which needs neither the PHY nor the processor.

It waits, checks that the PHY answers, moves the transmit clock pad's skew
(`TX_SKEW`), writes `SETTINGS`, and raises `running` once the clock has been
seen to toggle for a while. `running` is meant to hold the design's PLL, or at
least the Ethernet port, in reset while it is 0. When the clock stops, a PHY
reset for instance, `running` falls and the block starts again from the wait.

PAD SKEWS. The PHY delays each pin of the port by a setting of its own, and the
pin constraints (`kl_rgmii_constraints`) hold for one set of them. A load does
not reset the PHY, so an earlier image can have left others. The block reads
all four registers first (`PAD_SKEWS`). It changes the transmit clock's field
only, and reads it back: the register also has bits that are not documented.
If any field holds another value than it should, or the word read back is
another one, the block writes no setting and starts again from the wait:
`running` stays 0. A reset of the PHY then puts its own values back.

It owns the management bus for good: no other master may drive these pins.
"""

from typing import Any

from migen import Case, Cat, ClockDomain, ClockDomainsRenamer, Constant, If, Mux, Signal
from migen.fhdl.specials import Tristate
from migen.genlib.cdc import MultiReg
from migen.genlib.fsm import FSM, NextState, NextValue

from litex.gen import LiteXModule

#: Register 2, PHY identifier 1, of every KSZ9031.
PHY_ID1 = 0x0022


def _mmd_at(device: int, register: int) -> list[tuple[int, int]]:
    """The three writes after which register 14 is that MMD register."""
    return [(13, device), (14, register), (13, 0x4000 | device)]


def _mmd(device: int, register: int, value: int) -> list[tuple[int, int]]:
    """The four writes that set one MMD register through registers 13 and 14."""
    return [*_mmd_at(device, register), (14, value)]


#: The pad skews that the pin constraints count on, all at their values after reset: (MMD register of device 2, the
#: documented bits, their value). 7 is no shift for a data or control pin, 15 for a clock.
PAD_SKEWS = (
    (0x04, 0x00FF, 0x0077),   # RX_CTL, TX_CTL
    (0x05, 0xFFFF, 0x7777),   # RXD3 to RXD0
    (0x06, 0xFFFF, 0x7777),   # TXD3 to TXD0
    (0x08, 0x001F, 0x000F),   # RX_CLK; the transmit clock's field follows
)
#: The transmit clock pad's skew, bits 9:5 of MMD register 2.8, in steps of 0.06 ns: 15 is no shift and the value after
#: reset, 12 is three steps early. A new image finds 12 when an earlier one has run since the PHY's last reset.
TX_SKEW_AT_RESET = 15
TX_SKEW = 12
#: (register, value), in order. 2.0 is its value after reset, 0x0009, with the 125 MHz output on.
SETTINGS = [
    *_mmd(2, 0x00, 0x000B),   # CLK125_NDO on
    *_mmd(7, 0x3C, 0x0000),   # no Energy-Efficient Ethernet: its wake time would spoil the gPTP timestamps
    (4, 0x0001),              # advertise neither 10 nor 100 Mb/s: the RGMII port runs at 1000 Mb/s only
    (9, 0x0200),              # advertise 1000 Mb/s full duplex
    (0, 0x1200),              # negotiate again with these
]


class _ManagementFrames(LiteXModule):
    """IEEE 802.3 clause 22 frames in the `boot` domain: `go` for one cycle sends one, `busy` until it is over.

    The user drives `register`, `value` and `read`. A read leaves the PHY's 16
    bits in `answer`; all ones when nobody answers, because the line is pulled
    up.
    """

    BITS = 64                              # 32 ones, start, operation, two addresses, turnaround, data

    def __init__(self, pads: Any, phy_address: int, mdc_half: int, sample: int) -> None:
        self.register = register = Signal(5)
        self.value = value = Signal(16)
        self.read = read = Signal()
        self.go = Signal()
        self.busy = Signal()
        self.answer = Signal(16)
        self.mdio_oe = Signal()
        self.mdio_o = Signal()
        line = Signal()
        line_boot = Signal()
        frame = Signal(self.BITS)
        drive = Signal(self.BITS)          # 1 while this side drives the bit
        left = Signal(max=self.BITS + 1)
        phase = Signal(max=2 * mdc_half)
        self.comb += [
            self.busy.eq(left != 0), pads.mdc.eq(phase >= mdc_half),
            self.mdio_o.eq(frame[-1]), self.mdio_oe.eq(drive[-1] & self.busy),
        ]
        self.specials += [Tristate(pads.mdio, self.mdio_o, self.mdio_oe, line), MultiReg(line, line_boot, "boot")]
        everything = 2**self.BITS - 1
        command = Signal(32)
        self.comb += command.eq(Cat(value, Constant(0b10, 2), register, Constant(phy_address, 5),
                                    ~read, read, Constant(0b01, 2)))
        # This side changes the line at the falling edge of MDC, the end of `phase`. The PHY changes it at the
        # rising edge (tMD3 from 0 ns), so its bit is taken in the last cycle before that edge.
        self.sync.boot += [
            If(self.busy,
                phase.eq(phase + 1),
                If(phase == sample, self.answer.eq(Cat(line_boot, self.answer))),
                If(phase == 2 * mdc_half - 1,
                    phase.eq(0), left.eq(left - 1),
                    frame.eq(frame << 1), drive.eq(drive << 1))
            ).Elif(self.go,
                left.eq(self.BITS), frame.eq(Cat(command, Constant(2**32 - 1, 32))),
                drive.eq(Mux(read, everything ^ (2**18 - 1), everything)))
        ]


class KSZ9031Starter(LiteXModule):
    """`running` is 1 while `clk125` toggles. `starts` counts the passes of the sequence, up to 15.

    `boot_clk` clocks the block; the constants below count its cycles.
    """

    #: `boot_clk` cycles per half period of MDC: 1.5 MHz at the oscillator's fastest, 98 MHz; the PHY takes 10 MHz.
    MDC_HALF = 32
    #: The cycle of MDC's period in which the PHY's bit is taken: the last one before the rising edge.
    SAMPLE = MDC_HALF - 1
    #: `boot_clk` cycles without an edge of clk125 / 16 that mean the clock stands still: 0.25 to 0.74 us. While it
    #: runs, an edge comes every 2 to 7 cycles.
    STILL = 24
    #: 2^WAIT_BITS cycles pause before each start: 43 to 129 ms.
    WAIT_BITS = 22
    #: 2^SEEN_BITS cycles the clock must toggle before it counts.
    SEEN_BITS = 12

    def __init__(self, pads: Any, clk125: Signal, boot_clk: Signal, phy_address: int) -> None:
        self.running = Signal()
        self.starts = Signal(4)
        self.cd_boot = ClockDomain(reset_less=True)
        self.cd_seen = ClockDomain(reset_less=True)
        self.comb += [self.cd_boot.clk.eq(boot_clk), self.cd_seen.clk.eq(clk125)]

        # Does the clock toggle? Its sixteenth, sampled by the oscillator.
        divided = Signal(4)
        level = Signal()
        level_before = Signal()
        still = Signal(max=self.STILL + 1, reset=self.STILL)
        toggles = Signal()
        self.sync.seen += divided.eq(divided + 1)
        self.specials += MultiReg(divided[3], level, "boot")
        self.sync.boot += [
            level_before.eq(level),
            If(level != level_before, still.eq(0)).Elif(still != self.STILL, still.eq(still + 1)),
        ]
        self.comb += toggles.eq(still != self.STILL)

        # The sequence: (register, value) to write, or (register, None) to read.
        skew = Signal(16)
        steps = [(2, None)]
        for register, _, _ in PAD_SKEWS:
            steps += [*_mmd_at(2, register), (14, None)]
        steps += [(14, skew), (14, None), *SETTINGS]   # still at the last of them, 2.8
        identify, *pad_skews, skew_after = (n for n, (_, value) in enumerate(steps) if value is None)
        skew_before = pad_skews[-1]
        step = Signal(max=len(steps))
        self.frames = frames = _ManagementFrames(pads, phy_address, self.MDC_HALF, self.SAMPLE)
        self.comb += Case(step, {
            n: [frames.register.eq(register), frames.read.eq(1) if value is None else frames.value.eq(value)]
            for n, (register, value) in enumerate(steps)})
        # A read whose answer is not `expected` starts the sequence again. A PHY that is silent reads as all ones.
        field = frames.answer[5:10]
        expected = Signal()
        checks = {
            n: expected.eq((frames.answer & bits) == value) for n, (_, bits, value) in zip(pad_skews, PAD_SKEWS)}
        checks[skew_before] = expected.eq(((frames.answer & PAD_SKEWS[-1][1]) == PAD_SKEWS[-1][2])
                                          & ((field == TX_SKEW_AT_RESET) | (field == TX_SKEW)))
        self.comb += Case(step, {
            **checks,
            identify: expected.eq(frames.answer == PHY_ID1),
            skew_after: expected.eq(frames.answer == skew),
            "default": expected.eq(1),
        })
        timer = Signal(self.WAIT_BITS)
        seen = Signal(self.SEEN_BITS)
        self.fsm = fsm = ClockDomainsRenamer("boot")(FSM(reset_state="WAIT"))
        fsm.act("WAIT",
            NextValue(timer, timer + 1),
            If(timer == 2**self.WAIT_BITS - 1, NextValue(step, 0), NextState("SEND")))
        fsm.act("SEND",
            frames.go.eq(1),
            NextState("SENT"))
        fsm.act("SENT",
            NextValue(timer, 0),
            NextValue(seen, 0),
            If(~frames.busy,
                If(step == skew_before,
                    NextValue(skew, Cat(frames.answer[:5], Constant(TX_SKEW, 5), frames.answer[10:]))),
                If(~expected,
                    NextState("WAIT")
                ).Elif(step == len(steps) - 1,
                    If(self.starts != 15, NextValue(self.starts, self.starts + 1)),
                    NextState("CHECK")
                ).Else(NextValue(step, step + 1), NextState("SEND"))))
        fsm.act("CHECK",
            NextValue(timer, timer + 1),
            If(toggles, NextValue(seen, seen + 1)).Else(NextValue(seen, 0)),
            If(seen == 2**self.SEEN_BITS - 1, NextState("RUN")
            ).Elif(timer == 2**self.WAIT_BITS - 1, NextValue(timer, 0), NextState("WAIT")))
        fsm.act("RUN",
            NextValue(timer, 0),
            If(~toggles, NextState("WAIT")))
        # A flip-flop, because it goes to asynchronous resets.
        self.sync.boot += self.running.eq(fsm.ongoing("RUN") & toggles)
