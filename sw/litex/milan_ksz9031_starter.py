# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Start a KSZ9031RNX whose 125 MHz output is the design's only clock, and report its link.

The Zynq-7020 test board straps that output off, so after every PHY reset it stands
still until bit 1 of MMD register 2.0 is written. Nothing clocked by it can do
that. This block runs on the configuration oscillator (CFGMCLK, 65 MHz +-50 %),
which needs neither the PHY nor the processor.

It works in three steps:

  1. LOOK. It checks that the PHY answers, that its pad skews are the wanted
     ones, and that it holds every setting of `KEPT`.
  2. SET UP, only when a setting is lost: it moves the transmit clock pad's skew
     (`TX_SKEW`), writes `SETTINGS`, and looks again: a reset of the PHY in the
     middle must not leave a part of them.
  3. RUN. `running` rises once the clock has been seen to toggle for a while. It
     is meant to hold the design's PLL, or at least the Ethernet port, in reset
     while it is 0. The block now reads the link, see LINK.

When the clock stops, `running` falls and the block looks again at once. A PHY
that kept its settings gets no write and keeps its link (#1328): neither a short
stop of the clock nor a new load of the FPGA makes it negotiate. A PHY that lost
one has been in reset, or is still in it. Then the block waits, looks once more
and sets it up. To read an MMD register it writes the two address registers, 13
and 14, which changes nothing in the PHY.

READS. An answer counts only if the PHY drove the turnaround bit, if the bits it
cannot change are right (`FIXED`) and if the next answer is the same. Anything
else starts the look again after the pause and never leads to a write: only two
equal answers show a lost setting.

PAD SKEWS. The PHY delays each pin of the port by a setting of its own, and the
pin constraints (`kl_rgmii_constraints`) hold for one set of them. A load does
not reset the PHY, so an earlier image can have left others. The block changes
the transmit clock's field only, and reads it back: the register also has bits
that are not documented. If any field holds another value than it should, or the
word read back is another one, the block writes no setting and starts again from
the wait: `running` stays 0. A reset of the PHY then puts its own values back.

LINK. While `running` is 1 the block reads register 1 every 0.3 to 1 ms and, when
that says "up" twice, register 31, and publishes `link`, `speed` and
`full_duplex`. `link` is 1 only for a negotiated link at 1000 Mb/s full duplex,
the one mode this port has. It falls with `running`, at the first answer of
register 1 that says "down", and at the second poll in a row without an answer
that counts. Register 1 keeps a loss until it is read, so a short one shows in
the first of its two answers alone. It is missed only if that answer does not
count.

`speed` and `full_duplex` change only while `link` has been 0 for at least one
poll, and `link` rises one poll later at the earliest. They are held from one
poll to the next, and `told` flips in the cycle in which a poll sets them:
another clock takes both as one word when it sees the flip
(held_word_crossing.py).

It owns the management bus for good: no other master may drive these pins.
"""

from functools import reduce
from operator import or_
from typing import Any, NamedTuple

from migen import Case, Cat, ClockDomain, ClockDomainsRenamer, Constant, If, Mux, Signal, log2_int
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

#: What a PHY that kept its settings answers: (how to come to the register, the register, the bits looked at, their
#: value). The transmit clock's skew is the first of them, see `PAD_SKEWS`.
KEPT = (
    (_mmd_at(2, 0x00), 14, 0x0002, 0x0002),   # CLK125_NDO on
    (_mmd_at(7, 0x3C), 14, 0x0006, 0x0000),   # no Energy-Efficient Ethernet at 1000 and 100 Mb/s
    ([], 4, 0xAFFF, 0x0001),                  # all but the reserved bits
    ([], 9, 0xFF00, 0x0200),
    ([], 0, 0x5C00, 0x1000),                  # it negotiates; no loopback, power-down or isolation
)


#: The bits that a PHY cannot change, by register: (bits, value). Register 2 has its own check, `PHY_ID1`. The low half
#: of register 9 is reserved as well, but the datasheet gives no value to read there.
FIXED = {0: (0x003F, 0x0000), 1: (0xFFC9, 0x7949), 4: (0x5200, 0x0000)}
#: Negotiation complete, and link up; the PHY holds a 0 in the second until it is read.
STATUS_UP = 0x0024
#: Register 31, PHY control: one of the bits 6, 5 and 4 is the speed, 1000, 100 or 10 Mb/s. Bit 3 is full duplex.
SPEEDS = {0b100: 2, 0b010: 1, 0b001: 0}


class _ManagementFrames(LiteXModule):
    """IEEE 802.3 clause 22 frames in the `boot` domain: `go` for one cycle sends one, `busy` until it is over.

    The user drives `register`, `value` and `read`. A read leaves the PHY's 16
    bits in `answer`, and `driven` says whether it drove the turnaround bit: a
    line that nobody drives is pulled up.
    """

    BITS = 64                              # 32 ones, start, operation, two addresses, turnaround, data
    TURNAROUND = 17                        # `left` at the turnaround's second bit, which the PHY drives to 0

    def __init__(self, pads: Any, phy_address: int, mdc_half: int, sample: int) -> None:
        self.register = register = Signal(5)
        self.value = value = Signal(16)
        self.read = read = Signal()
        self.go = Signal()
        self.busy = Signal()
        self.answer = Signal(16)
        self.driven = Signal()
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
                If(phase == sample,
                    self.answer.eq(Cat(line_boot, self.answer)),
                    If(left == self.TURNAROUND, self.driven.eq(~line_boot))),
                If(phase == 2 * mdc_half - 1,
                    phase.eq(0), left.eq(left - 1),
                    frame.eq(frame << 1), drive.eq(drive << 1))
            ).Elif(self.go,
                left.eq(self.BITS), frame.eq(Cat(command, Constant(2**32 - 1, 32))),
                drive.eq(Mux(read, everything ^ (2**18 - 1), everything)))
        ]


class _Sequence(NamedTuple):
    """What the starter does with the PHY's registers, step by step. The last two steps read the link."""

    steps: list[tuple[int, Any]]            # (register, value) to write, or (register, None) to read
    answers: dict[int, tuple[int, int]]     # what a read must give: (bits, value)
    skew_before: int                        # reads the transmit clock pad's skew before it is written
    settings: tuple[int, ...]               # read what the PHY keeps only while it has its power
    looked: int                             # the last step of a look
    skew_after: int                         # reads the skew back
    set_up: int                             # the last step of the set-up


def _sequence(skew: Signal) -> _Sequence:
    """The steps, with `skew` as the word written for the transmit clock pad."""
    steps = [(2, None)]
    answers = {0: (0xFFFF, PHY_ID1)}
    for register, bits, value in PAD_SKEWS:
        steps += [*_mmd_at(2, register), (14, None)]
        answers[len(steps) - 1] = (bits, value)
    skew_before = len(steps) - 1
    settings = []
    for way, register, bits, value in KEPT:
        steps += [*way, (register, None)]
        answers[len(steps) - 1] = (bits, value)
        settings.append(len(steps) - 1)
    looked = len(steps) - 1
    steps += [*_mmd_at(2, PAD_SKEWS[-1][0]), (14, skew), (14, None)]
    skew_after = len(steps) - 1
    steps += SETTINGS
    set_up = len(steps) - 1
    steps += [(1, None), (31, None)]
    return _Sequence(steps, answers, skew_before, tuple(settings), looked, skew_after, set_up)


class KSZ9031Starter(LiteXModule):
    """`running` is 1 while `clk125` toggles; `link`, `speed` (0, 1, 2: 10, 100, 1000 Mb/s) and `full_duplex` with it.

    `told` flips when a poll sets `speed` and `full_duplex`.

    `boot_clk` clocks the block and its outputs; the constants below count its cycles.
    """

    #: `boot_clk` cycles per half period of MDC: 1.5234375 MHz at the oscillator's fastest, 97.5 MHz; the PHY takes 10 MHz.
    MDC_HALF = 32
    #: The cycle of MDC's period in which the PHY's bit is taken: the last one before the rising edge.
    SAMPLE = MDC_HALF - 1
    #: `boot_clk` cycles without an edge of clk125 / 16 that mean the clock stands still, until the block has measured
    #: how many cycles an edge takes: 0.25 to 0.74 us. While the clock runs, an edge comes every 2 to 7 cycles.
    STILL = 24
    #: The same as a number of edges that do not come, once it is measured: 0.26 us at any rate of the oscillator.
    STILL_EDGES = 4
    #: The edges over which the block measures.
    MEASURED_EDGES = 16
    #: 2^WAIT_BITS cycles pause before the first look, and after one that found no PHY or a lost setting: 43 to 129 ms.
    WAIT_BITS = 22
    #: 2^SEEN_BITS cycles the clock must toggle before it counts.
    SEEN_BITS = 12
    #: 2^POLL_BITS cycles between two looks at the link: 0.34 to 1.0 ms, and up to 0.5 ms more for the frames.
    POLL_BITS = 15

    def __init__(self, pads: Any, clk125: Signal, boot_clk: Signal, phy_address: int) -> None:
        self.running = Signal()
        self.link = Signal()
        self.speed = Signal(2, reset=2)
        self.full_duplex = Signal(reset=1)
        self.told = Signal()
        self.cd_boot = ClockDomain(reset_less=True)
        self.cd_seen = ClockDomain(reset_less=True)
        self.comb += [self.cd_boot.clk.eq(boot_clk), self.cd_seen.clk.eq(clk125)]

        toggles, edge, still_limit = self._watch_clock()
        skew = Signal(16)
        plan = _sequence(skew)
        read_status, read_mode = len(plan.steps) - 2, len(plan.steps) - 1
        step = Signal(max=len(plan.steps))
        self.frames = frames = _ManagementFrames(pads, phy_address, self.MDC_HALF, self.SAMPLE)
        self.comb += Case(step, {
            n: [frames.register.eq(register), frames.read.eq(1) if value is None else frames.value.eq(value)]
            for n, (register, value) in enumerate(plan.steps)})
        expected, lost_here = self._judge(step, plan, skew)
        again = Signal()                   # this read asks for the answer a second time
        first_answer = Signal(16)
        refused = Signal()                 # the answer does not count
        self.comb += refused.eq(~frames.driven | ~self._possible()
                                | (again & (step != read_status) & (frames.answer != first_answer)))
        missed = Signal()                  # the last poll had an answer that did not count
        lost = Signal()                    # this look has found a lost setting
        paused = Signal()                  # the PHY had its pause before this look
        timer = Signal(max(self.WAIT_BITS, self.POLL_BITS))
        seen = Signal(self.SEEN_BITS)
        self.fsm = fsm = ClockDomainsRenamer("boot")(FSM(reset_state="WAIT"))
        look = [NextValue(step, 0), NextValue(lost, 0), NextValue(again, 0), NextValue(missed, 0),
                NextState("SEND")]
        fsm.act("WAIT",
            NextValue(timer, timer + 1),
            NextValue(paused, 1),
            If(timer == 2**self.WAIT_BITS - 1, *look))
        fsm.act("SEND",
            frames.go.eq(1),
            NextState("SENT"))
        fsm.act("SENT",
            NextValue(timer, 0),
            NextValue(seen, 0),
            If(~frames.busy,
                NextValue(first_answer, frames.answer),
                NextValue(again, 0),
                If(frames.read & refused,
                    NextState("WAIT")
                ).Elif(frames.read & ~again,
                    NextValue(again, 1), NextState("SEND")
                ).Else(
                    If(step == plan.skew_before,
                        NextValue(skew, Cat(frames.answer[:5], Constant(TX_SKEW, 5), frames.answer[10:]))),
                    If(~expected & ~lost_here,
                        NextState("WAIT")
                    ).Elif((step == plan.looked) & ~(lost | lost_here),
                        NextState("CHECK")
                    ).Elif((step == plan.looked) & ~paused,
                        NextState("WAIT")
                    ).Elif(step == plan.set_up,
                        *look
                    ).Else(NextValue(lost, lost | lost_here), NextValue(step, step + 1), NextState("SEND")))))
        fsm.act("CHECK",
            NextValue(timer, timer + 1),
            If(toggles, NextValue(seen, seen + 1)).Else(NextValue(seen, 0)),
            If(seen == 2**self.SEEN_BITS - 1, NextValue(timer, 0), NextState("RUN")
            ).Elif(timer == 2**self.WAIT_BITS - 1, NextValue(timer, 0), NextState("WAIT")))
        # From here on `running` is 1. A stop of the clock during a frame is acted on at once, and the frame ends first.
        watching = Signal()
        kept_on = Signal(reset=1)          # the clock has not stood still since the check
        stands = Signal()
        self.comb += [watching.eq(fsm.ongoing("RUN") | fsm.ongoing("ASK") | fsm.ongoing("ASKED")),
                      stands.eq(~(toggles & kept_on))]
        self.sync.boot += kept_on.eq(~watching | ~stands)
        fsm.act("RUN",
            NextValue(timer, timer + 1),
            NextValue(paused, 0),
            NextValue(step, read_status),
            NextValue(again, 0),
            If(stands, *look
            ).Elif(timer == 2**self.POLL_BITS - 1, NextState("ASK")))
        fsm.act("ASK",
            frames.go.eq(1),
            NextState("ASKED"))
        up = Signal()
        judged = Signal()
        self.comb += [
            judged.eq(fsm.ongoing("ASKED") & ~frames.busy & ~stands),
            up.eq((frames.answer & STATUS_UP) == STATUS_UP),
        ]
        fsm.act("ASKED",
            NextValue(timer, 0),
            If(~frames.busy,
                NextValue(first_answer, frames.answer),
                NextValue(again, 0),
                NextState("RUN"),
                If(stands, *look
                ).Elif(refused, NextValue(missed, 1)
                ).Elif((step == read_status) & ~up, NextValue(missed, 0)
                ).Elif(~again, NextValue(again, 1), NextState("ASK")
                ).Elif(step == read_status, NextValue(step, read_mode), NextState("ASK")
                ).Else(NextValue(missed, 0))))
        self._publish(judged & ~refused & again & (step == read_mode),
                      judged & Mux(refused, missed, (step == read_status) & ~up), frames.answer)
        # A flip-flop, because it goes to asynchronous resets.
        self.sync.boot += [self.running.eq(watching & ~stands), If(~watching | stands, self.link.eq(0))]
        self._measure(fsm.ongoing("CHECK"), watching, edge, still_limit)

    def _watch_clock(self) -> tuple[Signal, Signal, Signal]:
        """Whether the clock toggles, by its sixteenth sampled by the oscillator; an edge of that; the limit for it."""
        divided = Signal(4)
        level = Signal()
        level_before = Signal()
        edge = Signal()
        still = Signal(max=self.STILL + 1, reset=self.STILL)
        still_limit = Signal(max=self.STILL + 1, reset=self.STILL)
        toggles = Signal()
        self.sync.seen += divided.eq(divided + 1)
        self.specials += MultiReg(divided[3], level, "boot")
        self.sync.boot += [
            level_before.eq(level),
            If(edge, still.eq(0)).Elif(still != self.STILL, still.eq(still + 1)),
        ]
        self.comb += [edge.eq(level != level_before), toggles.eq(still < still_limit)]
        return toggles, edge, still_limit

    def _possible(self) -> Signal:
        """Whether the PHY can give this answer: its fixed bits are right, and register 31 names one speed."""
        answer = self.frames.answer
        possible = Signal()
        self.comb += Case(self.frames.register, {
            **{register: possible.eq((answer & bits) == value) for register, (bits, value) in FIXED.items()},
            31: possible.eq(reduce(or_, [answer[4:7] == bits for bits in SPEEDS])),
            "default": possible.eq(1),
        })
        return possible

    def _judge(self, step: Signal, plan: _Sequence, skew: Signal) -> tuple[Signal, Signal]:
        """Whether the answer is the one that `step` expects, and whether it shows a setting that the PHY has lost."""
        answer = self.frames.answer
        field = answer[5:10]
        expected = Signal()
        checks = {n: expected.eq((answer & bits) == value) for n, (bits, value) in plan.answers.items()}
        checks[plan.skew_before] = expected.eq(((answer & PAD_SKEWS[-1][1]) == PAD_SKEWS[-1][2])
                                               & ((field == TX_SKEW_AT_RESET) | (field == TX_SKEW)))
        self.comb += Case(step, {
            **checks,
            plan.skew_after: expected.eq(answer == skew),
            "default": expected.eq(1),
        })
        lost_here = Signal()               # this answer shows a setting that the PHY has lost
        self.comb += Case(step, {
            plan.skew_before: lost_here.eq(expected & (field != TX_SKEW)),
            **{n: lost_here.eq(~expected) for n in plan.settings},
            "default": lost_here.eq(0),
        })
        return expected, lost_here

    def _publish(self, mode: Any, down: Any, answer: Signal) -> None:
        """Take over what a poll has found.

        `mode` when `answer` is a good one of register 31, `down` when this reading takes the link down.
        """
        speed = Signal(2)
        self.comb += Case(answer[4:7], {bits: speed.eq(value) for bits, value in SPEEDS.items()})
        same = (speed == self.speed) & (answer[3] == self.full_duplex)
        self.sync.boot += [
            If(mode,
                self.told.eq(~self.told),
                self.link.eq(same & (speed == 2) & answer[3]),
                If(~self.link, self.speed.eq(speed), self.full_duplex.eq(answer[3]))),
            If(down, self.link.eq(0)),
        ]

    def _measure(self, measuring: Signal, keep: Signal, edge: Signal, still_limit: Signal) -> None:
        """Set `still_limit` to the cycles that STILL_EDGES edges take, from the quickest MEASURED_EDGES of the check.

        The quickest, so that a pause of the clock in the middle does not count as its rate. Before the first
        measurement of a check the limit is STILL, and it is never more.
        """
        counting = Signal()                # since an edge
        edges = Signal(max=self.MEASURED_EDGES)
        cycles = Signal(10)
        limit = Signal(len(cycles))
        self.comb += limit.eq(cycles[log2_int(self.MEASURED_EDGES // self.STILL_EDGES):] + 1)
        self.sync.boot += [
            If(cycles != 2**len(cycles) - 1, cycles.eq(cycles + 1)),
            If(edge,
                counting.eq(1), edges.eq(edges + 1),
                If(~counting | (edges == self.MEASURED_EDGES - 1), edges.eq(0), cycles.eq(1)),
                If(counting & (edges == self.MEASURED_EDGES - 1) & (limit < still_limit), still_limit.eq(limit))),
            If(~measuring, counting.eq(0), If(~keep, still_limit.eq(self.STILL))),
        ]
