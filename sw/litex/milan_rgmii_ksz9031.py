# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""A 1000 Mb/s RGMII port to a KSZ9031RNX on a 7-series device.

The data cells are LiteEth's (`LiteEthPHYRGMIITX`, `LiteEthPHYRGMIIRX`). The
clocks are not, for two reasons.

TRANSMIT. LiteEth makes the transmit clock from the receive clock. The PHY
stops or slows its receive clock when the link goes, and a PLL fed by it then
needs a reset of its own. Here both transmit clocks come from the system PLL
and never stop: `eth_tx` launches the data, `eth_tx90`, about a quarter period later,
makes the clock pin's edge. The KSZ9031 adds no delay on its transmit clock
input, so that delay is the RGMII setup time (`TX_CLOCK_PHASE`).

RECEIVE. The KSZ9031 already puts out RX_CLK about 1.2 ns after its data. The
fabric moves the data by `rx_tap` input delay steps of 78 ps (200 MHz
reference). The value belongs to the board: it is the middle of the measured
window. The input cells have an I/O clock buffer of their own, `eth_rx_io`,
and the fabric behind them a regional one, `eth_rx`: over a global buffer the
clock comes 5 ns after its pin and spreads so much between a slow and a fast
device that no input delay meets both.

The port runs at 1000 Mb/s only. At 100 and 10 Mb/s RGMII sends each nibble on
its own clock, which these cells do not do.
"""

from typing import Any

from migen import ClockDomain, ClockDomainsRenamer, ClockSignal, Instance, Signal
from migen.genlib.resetsync import AsyncResetSynchronizer

from litex.gen import LiteXModule
from litex.soc.interconnect.csr import CSRStorage

from liteeth.phy.s7rgmii import LiteEthPHYRGMIIRX, LiteEthPHYRGMIITX

IDELAY_REFERENCE_HZ = 200e6
#: One input delay step at the 200 MHz reference (DS187, 1 / (32 x 2 x F_REF)).
IDELAY_TAP_S = 1 / (2 * 32 * IDELAY_REFERENCE_HZ)
IDELAY_TAPS = 32
#: Degrees from the transmit data's clock to the clock pin's, 1.75 ns: of the steps a 1 GHz VCO has, 5.625 degrees,
#: the one nearest the middle of the PHY's 1.0 to 2.6 ns. Over a -1 device's corners the spread fills that window.
TX_CLOCK_PHASE = 78.75


class MilanRGMIIClocks(LiteXModule):
    """`eth_rx_io` and `eth_rx` from the PHY, the transmit clock pin from `eth_tx90`, the resets of both data domains.

    The surrounding design provides the clocks of `eth_tx` and `eth_tx90` as
    `tx_clk` and `tx_clk90`, 125 MHz from one PLL, the second `TX_CLOCK_PHASE` late.

    `_reset` is the register LiteEth's PHYs have, which an AECP REBOOT sets. It
    holds the port's fabric side only: on this board no fabric pin resets the PHY.
    """

    def __init__(self, clock_pads: Any, tx_clk: Signal, tx_clk90: Signal, reset: Signal) -> None:
        self.cd_eth_rx = ClockDomain()
        self.cd_eth_rx_io = ClockDomain(reset_less=True)
        self.cd_eth_tx = ClockDomain()
        self.cd_eth_tx90 = ClockDomain(reset_less=True)
        self._reset = CSRStorage()
        held = Signal()
        rx_clk = Signal()
        tx_pin = Signal()
        self.comb += [
            self.cd_eth_tx.clk.eq(tx_clk), self.cd_eth_tx90.clk.eq(tx_clk90),
            held.eq(reset | self._reset.storage),
        ]
        self.specials += [
            Instance("IBUF", i_I=clock_pads.rx, o_O=rx_clk),
            Instance("BUFIO", i_I=rx_clk, o_O=self.cd_eth_rx_io.clk),
            Instance("BUFR", p_BUFR_DIVIDE="BYPASS", i_I=rx_clk, i_CE=1, i_CLR=0, o_O=self.cd_eth_rx.clk),
            Instance("ODDR", p_DDR_CLK_EDGE="SAME_EDGE", i_C=ClockSignal("eth_tx90"), i_CE=1, i_S=0, i_R=0,
                     i_D1=1, i_D2=0, o_Q=tx_pin),
            Instance("OBUF", i_I=tx_pin, o_O=clock_pads.tx),
            AsyncResetSynchronizer(self.cd_eth_tx, held),
            AsyncResetSynchronizer(self.cd_eth_rx, held),
        ]


class MilanPHYRGMII(LiteXModule):
    """The port as LiteEth's MAC core takes it: `sink` and `source`. The management bus is not part of it.

    `tx_clocks` are the 125 MHz transmit clock and its copy for the pin.
    """

    dw = 8
    tx_clk_freq = 125e6
    rx_clk_freq = 125e6

    def __init__(self, clock_pads: Any, pads: Any, tx_clocks: tuple[Signal, Signal], reset: Signal,
                 rx_tap: int) -> None:
        if not 0 <= rx_tap < IDELAY_TAPS:
            raise ValueError(f"rx_tap {rx_tap} is not one of the {IDELAY_TAPS} input delay steps")
        self.crg = MilanRGMIIClocks(clock_pads, *tx_clocks, reset)
        self.tx = ClockDomainsRenamer("eth_tx")(LiteEthPHYRGMIITX(pads))
        # LiteEth names the input cells' clock `eth_rx` itself; its registers are in the default domain
        self.rx = ClockDomainsRenamer({"eth_rx": "eth_rx_io", "sys": "eth_rx"})(LiteEthPHYRGMIIRX(
            pads, rx_delay=rx_tap * IDELAY_TAP_S, iodelay_clk_freq=IDELAY_REFERENCE_HZ))
        self.sink, self.source = self.tx.sink, self.rx.source
