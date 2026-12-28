# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""A 1000 Mb/s RGMII port to a KSZ9031RNX on a 7-series device.

The receive data cells are LiteEth's (`LiteEthPHYRGMIIRX`). The transmit side
and the clocks are not.

TRANSMIT. LiteEth makes the transmit clock from the receive clock. The PHY
stops or slows its receive clock when the link goes, and a PLL fed by it then
needs a reset of its own. Here the transmit clocks come from the system PLL
and go on when the link goes. They do stop with the PLL's own reference: by
default that is the PHY's 125 MHz, which stands still while the PHY is in
reset (milan_zynq_clock.py). The KSZ9031 adds no delay on its transmit clock input: at its
pins the edge must come 1.0 to 2.6 ns after the data. Two PLL outputs, one for
the data and one for the clock pin, differ so much between a slow and a fast
device that no phase meets both ends (#1237). So one 250 MHz clock,
`eth_tx_io`, drives all six pads (`MilanRGMIITX`): the data changes at its
rising edge, the clock pin at its falling edge, 2 ns later. The clock starter
sets the PHY to take its clock 0.18 ns earlier, which is the middle of the window.

RECEIVE. The KSZ9031 already puts out RX_CLK typically 1.2 ns after its data. The
fabric moves the data by `rx_tap` input delay steps of 78 ps (200 MHz
reference). The value belongs to the board (`RX_TAP` in its platform file).
The input cells have an I/O clock buffer of their own, `eth_rx_io`,
and the fabric behind them a regional one, `eth_rx`: over a global buffer the
clock comes 5 ns after its pin and spreads so much between a slow and a fast
device that no input delay meets both.

The port runs at 1000 Mb/s only. At 100 and 10 Mb/s RGMII sends each nibble on
its own clock, which these cells do not do.
"""

from typing import Any

from migen import ClockDomain, ClockDomainsRenamer, ClockSignal, Instance, Mux, Signal
from migen.genlib.resetsync import AsyncResetSynchronizer

from litex.gen import LiteXModule
from litex.soc.interconnect import stream
from litex.soc.interconnect.csr import CSRStorage

from liteeth.common import eth_phy_description
from liteeth.phy.s7rgmii import LiteEthPHYRGMIIRX

IDELAY_REFERENCE_HZ = 200e6
#: One input delay step at the 200 MHz reference (DS187, 1 / (32 x 2 x F_REF)).
IDELAY_TAP_S = 1 / (2 * 32 * IDELAY_REFERENCE_HZ)
IDELAY_TAPS = 32
#: The clock of the transmit pads. Half its period, 2 ns, is the time from the data to the clock pin's edge.
TX_IO_HZ = 250e6


class MilanRGMIIClocks(LiteXModule):
    """`eth_rx_io` and `eth_rx` from the PHY, `eth_tx` and `eth_tx_io` from the design, the resets of both data domains.

    The surrounding design provides the clocks of `eth_tx` and `eth_tx_io` as
    `tx_clk`, 125 MHz, and `tx_clk_io`, `TX_IO_HZ`, from one PLL and in phase.

    `_reset` is the register LiteEth's PHYs have, which an AECP REBOOT sets. It
    holds the port's fabric side only: on this board no fabric pin resets the PHY.
    """

    def __init__(self, clock_pads: Any, tx_clk: Signal, tx_clk_io: Signal, reset: Signal) -> None:
        self.cd_eth_rx = ClockDomain()
        self.cd_eth_rx_io = ClockDomain(reset_less=True)
        self.cd_eth_tx = ClockDomain()
        self.cd_eth_tx_io = ClockDomain(reset_less=True)
        self._reset = CSRStorage()
        held = Signal()
        rx_clk = Signal()
        self.comb += [
            self.cd_eth_tx.clk.eq(tx_clk), self.cd_eth_tx_io.clk.eq(tx_clk_io),
            held.eq(reset | self._reset.storage),
        ]
        self.specials += [
            Instance("IBUF", i_I=clock_pads.rx, o_O=rx_clk),
            Instance("BUFIO", i_I=rx_clk, o_O=self.cd_eth_rx_io.clk),
            Instance("BUFR", p_BUFR_DIVIDE="BYPASS", i_I=rx_clk, i_CE=1, i_CLR=0, o_O=self.cd_eth_rx.clk),
            AsyncResetSynchronizer(self.cd_eth_tx, held),
            AsyncResetSynchronizer(self.cd_eth_rx, held),
        ]


class MilanRGMIITX(LiteXModule):
    """The six transmit pads, all clocked by `eth_tx_io`: `sink` takes an octet at each `eth_tx` edge.

    The data pins have plain flip-flops and only the clock pin a double-rate cell. With double-rate cells on the data
    the timing analysis would see data change at the falling edge too, where the clock pin moves. The design packs the
    flip-flops into the pads: MilanMAC sets `IOB TRUE` on these ports.
    """

    def __init__(self, clock_pad: Signal, pads: Any) -> None:
        self.sink = sink = stream.Endpoint(eth_phy_description(8))
        self.comb += sink.ready.eq(1)

        octet = Signal(8, reset_less=True)
        valid = Signal(reset_less=True)
        # `beat` changes with each octet. It differs from its copy only before the first of an octet's two pad edges.
        beat = Signal(reset_less=True)
        beat_seen = Signal(reset_less=True)
        self.sync.eth_tx += [octet.eq(sink.data), valid.eq(sink.valid), beat.eq(~beat)]

        # One register between the clock crossing and the pads: a pad flip-flop needs most of a nanosecond of setup.
        first = Signal(reset_less=True)
        control = Signal(reset_less=True)
        nibble = Signal(4, reset_less=True)
        self.sync.eth_tx_io += [
            beat_seen.eq(beat),
            first.eq(beat != beat_seen),
            control.eq(valid),
            nibble.eq(Mux(beat != beat_seen, octet[:4], octet[4:])),
        ]

        pins = [(pads.tx_ctl, control)] + [(pads.tx_data[bit], nibble[bit]) for bit in range(4)]
        for pad, value in pins:
            held = Signal()
            self.specials += [Instance("FDRE", i_C=ClockSignal("eth_tx_io"), i_CE=1, i_R=0, i_D=value, o_Q=held),
                              Instance("OBUF", i_I=held, o_O=pad)]

        # The first half of each pad cycle is D1, the second D2: low, high for the low nibble, high, low for the high.
        clock_out = Signal()
        self.specials += [
            Instance("ODDR", p_DDR_CLK_EDGE="SAME_EDGE", i_C=ClockSignal("eth_tx_io"), i_CE=1, i_S=0, i_R=0,
                     i_D1=~first, i_D2=first, o_Q=clock_out),
            Instance("OBUF", i_I=clock_out, o_O=clock_pad),
        ]


class MilanPHYRGMII(LiteXModule):
    """The port as LiteEth's MAC core takes it: `sink` and `source`. The management bus is not part of it.

    `tx_clocks` are the 125 MHz transmit clock and the pads' clock at `TX_IO_HZ`, in phase.
    """

    dw = 8
    tx_clk_freq = 125e6
    rx_clk_freq = 125e6

    def __init__(self, clock_pads: Any, pads: Any, tx_clocks: tuple[Signal, Signal], reset: Signal,
                 rx_tap: int) -> None:
        if not 0 <= rx_tap < IDELAY_TAPS:
            raise ValueError(f"rx_tap {rx_tap} is not one of the {IDELAY_TAPS} input delay steps")
        self.crg = MilanRGMIIClocks(clock_pads, *tx_clocks, reset)
        self.tx = MilanRGMIITX(clock_pads.tx, pads)
        # LiteEth names the input cells' clock `eth_rx` itself; its registers are in the default domain
        self.rx = ClockDomainsRenamer({"eth_rx": "eth_rx_io", "sys": "eth_rx"})(LiteEthPHYRGMIIRX(
            pads, rx_delay=rx_tap * IDELAY_TAP_S, iodelay_clk_freq=IDELAY_REFERENCE_HZ))
        self.sink, self.source = self.tx.sink, self.rx.source
