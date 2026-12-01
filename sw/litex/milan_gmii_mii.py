# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The AX7101's RTL8211E at 1000 and 100 Mb/s on its one GMII bus (#1032).

Strapped GMII, the RTL8211E runs its MAC interface as GMII at 1000 Mb/s and as
MII at 100 Mb/s. At 1000 Mb/s the MAC launches TXD[7:0] on GTX_CLK and samples
RXD[7:0] on RX_CLK, both 125 MHz (IEEE 802.3 35.2.2). At 100 Mb/s the PHY drives
TX_CLK and RX_CLK at 25 MHz, and TXD[3:0] and RXD[3:0] carry one nibble a
clock, the low nibble of each octet first (22.2.3, 22.2.2.1, 22.2.2.2).

GMII is LiteEth's `LiteEthPHYGMII` exactly: the same capture and launch
registers, the same GTX_CLK forward off the RX_CLK domain, so a 1000 Mb/s link
keeps every latency it has (the gPTP constants were measured on it). MII adds
a nibble path beside each. `mii` selects the mode, a level the MAC raises while
the last link published up ran at 100 Mb/s. The transmit domain's clock is
RX_CLK under GMII (LiteEth's forward) and TX_CLK under MII, through one
BUFGCTRL whose switch does not wait for either clock (IGNORE0/1): the MAC holds
both Ethernet domains in reset across a mode change (MilanMAC), so a glitch at
the switch reaches no state that outlives it.

Tested by test_milan_gmii_mii.py in migen's simulator: the stages against
LiteEth's (G1, G2, M1, M2) and THE MODE's reset window and hold (S1, S2), with
eight planted defects under --self-test; scripts/run_litex_sims.sh runs it.
docs/design/GMII_MII_MODE.md states the mode switch, its reset order and its
constraints.
"""

from migen import Cat, ClockDomain, ClockDomainsRenamer, ClockSignal, If, Instance, Mux, Record, ResetSignal, Signal
from migen.genlib.cdc import MultiReg
from migen.genlib.resetsync import AsyncResetSynchronizer

from litex.gen import LiteXModule
from litex.build.io import DDROutput
from litex.soc.interconnect import stream
from litex.soc.interconnect.csr import CSRStorage

from liteeth.common import eth_phy_description
from liteeth.phy.common import LiteEthPHYHWReset, LiteEthPHYMDIO
from liteeth.phy.mii import LiteEthPHYMIIRX


class MilanPHYGMIIMIICRG(LiteXModule):
    """LiteEthPHYGMIICRG with the transmit clock selected by `mii`: RX_CLK under GMII, TX_CLK under MII."""

    def __init__(self, clock_pads, pads, mii, tx_clk_invert=False, ext_reset=None):
        self._reset = CSRStorage(description="PHY reset.")
        self.cd_eth_rx = ClockDomain()
        self.cd_eth_tx = ClockDomain()
        self.specials += Instance("BUFG", i_I=clock_pads.rx, o_O=ClockSignal("eth_rx"))
        # GTX_CLK: LiteEthPHYGMIICRG's forward exactly (tx_clk_invert puts its rising edge mid-bit). Under MII it
        # forwards TX_CLK's copy, which the RTL8211E does not sample (it clocks MII transmit data on its own TX_CLK)
        self.specials += DDROutput(0 if tx_clk_invert else 1, 1 if tx_clk_invert else 0,
                                   clock_pads.gtx, ClockSignal("eth_tx"))
        self.specials += Instance("BUFGCTRL", name="eth_tx_bufgctrl",
                                  p_INIT_OUT=0, p_PRESELECT_I0="TRUE", p_PRESELECT_I1="FALSE",
                                  i_I0=clock_pads.rx, i_I1=clock_pads.tx,
                                  i_S0=~mii, i_S1=mii, i_CE0=1, i_CE1=1, i_IGNORE0=1, i_IGNORE1=1,
                                  o_O=ClockSignal("eth_tx"))
        self.reset = reset = Signal()
        # LiteEthPHYGMIICRG's with_hw_init_reset=True, the only form the AX7101 builds
        self.hw_reset = LiteEthPHYHWReset()
        self.comb += reset.eq(self._reset.storage | self.hw_reset.reset)
        if hasattr(pads, "rst_n"):
            self.comb += pads.rst_n.eq(~reset)
        eth_reset = reset
        if ext_reset is not None:
            eth_reset = Signal()
            self.comb += eth_reset.eq(reset | ext_reset)
        self.specials += [
            AsyncResetSynchronizer(self.cd_eth_tx, eth_reset),
            AsyncResetSynchronizer(self.cd_eth_rx, eth_reset),
        ]


class MilanPHYGMIIMIITX(LiteXModule):
    """GMII: LiteEthPHYGMIITX (one octet a clock, `ready` a flop at 1). MII: each octet two clocks, its low nibble
    first, `ready` on the clock that registers its high nibble, as LiteEthPHYMIITX holds it (the gPTP observer counts
    an octet on valid and ready, #829)."""

    def __init__(self, pads, mii):
        self.sink = sink = stream.Endpoint(eth_phy_description(8))
        high = Signal()   # MII: the octet's high nibble is the one registered next
        gmii_ready = Signal()
        if hasattr(pads, "tx_er"):
            pads.tx_er.reset_less = True
            self.sync += pads.tx_er.eq(0)
        pads.tx_en.reset_less = True
        pads.tx_data.reset_less = True
        nibble = Mux(high, sink.data[4:8], sink.data[0:4])
        self.sync += [
            pads.tx_en.eq(sink.valid),
            pads.tx_data.eq(Mux(mii, Cat(nibble, 0), sink.data)),
            gmii_ready.eq(1),
            If(mii & sink.valid, high.eq(~high)).Else(high.eq(0)),
        ]
        self.comb += sink.ready.eq(Mux(mii, high, gmii_ready))


class MilanPHYGMIIMIIRX(LiteXModule):
    """GMII: LiteEthPHYGMIIRX, its capture registers and its look-ahead `last` unchanged. MII: LiteEthPHYMIIRX on
    those capture registers' low nibble."""

    def __init__(self, pads, mii):
        self.source = source = stream.Endpoint(eth_phy_description(8))
        rx_dv = Signal(reset_less=True)
        rx_data = Signal(8, reset_less=True)
        rx_reset = Signal(reset=1, reset_less=True)
        self.sync += [
            rx_dv.eq(pads.rx_dv),
            rx_data.eq(pads.rx_data),
            rx_reset.eq(ResetSignal()),
        ]
        gmii = stream.Endpoint(eth_phy_description(8))
        self.comb += [
            gmii.valid.eq(rx_dv & ~rx_reset),
            gmii.data.eq(Mux(rx_reset, 0, rx_data)),
            gmii.last.eq(~pads.rx_dv & gmii.valid),
        ]
        nibbles = Record([("rx_dv", 1), ("rx_data", 4)])
        self.comb += [nibbles.rx_dv.eq(rx_dv & mii & ~rx_reset), nibbles.rx_data.eq(rx_data[0:4])]
        self.mii_rx = LiteEthPHYMIIRX(nibbles)
        self.comb += If(mii,
                        self.mii_rx.source.connect(source),
                     ).Else(
                        gmii.connect(source),
                        self.mii_rx.source.ready.eq(1),
                     )


class MilanPHYGMIIMII(LiteXModule):
    """The RTL8211E's GMII at 1000 Mb/s and MII at 100 Mb/s, by `mii` (a level, any domain: it is synchronised into
    each Ethernet domain here, and the CRG's clock select takes it as it is)."""

    dw = 8
    tx_clk_freq = 125e6
    rx_clk_freq = 125e6

    def __init__(self, clock_pads, pads, mii, tx_clk_invert=False, ext_reset=None):
        self.crg = MilanPHYGMIIMIICRG(clock_pads, pads, mii, tx_clk_invert, ext_reset)
        mii_tx = Signal()
        mii_rx = Signal()
        self.specials += [MultiReg(mii, mii_tx, "eth_tx"), MultiReg(mii, mii_rx, "eth_rx")]
        self.tx = ClockDomainsRenamer("eth_tx")(MilanPHYGMIIMIITX(pads, mii_tx))
        self.rx = ClockDomainsRenamer("eth_rx")(MilanPHYGMIIMIIRX(pads, mii_rx))
        self.sink, self.source = self.tx.sink, self.rx.source
        if hasattr(pads, "mdc"):
            self.mdio = LiteEthPHYMDIO(pads)


class MilanMACMode(LiteXModule):
    """THE MODE (MilanMAC, #1032), in the sys domain: the GMII/MII mode in force follows the speed of the link the
    firmware publishes up (MAC_STATUS: `link_up`, `speed` 2 = 1000 Mb/s), and a change is three phases of `phase`
    sys cycles each. In the first, both Ethernet domains are held in reset (`mode_rst`) on the old clock; at the
    second's start `mii` takes the target, switching the transmit clock inside that reset; in the third the
    Ethernet side is released and the sys side still held (`mode_reinit`), eth first then sys as the link guard
    releases them; then both are released. A word published down keeps the mode. `link_up_o` is the published link
    while the mode in force is its speed's and no change is under way, so the datapath sees no link, and sends
    nothing, until the MAC runs at the published rate."""

    def __init__(self, link_up, speed, phase=4096):
        self.mii = Signal()
        self.mode_rst = Signal()
        self.mode_reinit = Signal()
        self.link_up_o = Signal()
        want = Signal()
        target = Signal()
        count = Signal(max=3 * phase + 1)
        # Any code but 2 published up wants MII, and a word published down keeps the mode; the gPTP plane's shape
        # (milan_datapath.sv, gptp_mii_hold) takes MII on code 1 alone, GMII on code 2, whatever the link bit, and
        # holds on 0 and 3. The AX7101's firmware publishes up codes 2 and 1 alone, and down 0 (THE FULL DUPLEX
        # RULE; host test P42), while the two reads that class its PHY, BMSR's extended status and register 15's
        # 1000BASE-T full duplex, return the RTL8211E's own value. So the two agree on every word it publishes
        # then. One acknowledged read without its bit classes the PHY 10/100 until the next published loss, and its
        # own resolution, 10 Mb/s included, is published up: a follow-up issue owns that fix
        # (docs/design/GMII_MII_MODE.md, "The fault case").
        self.comb += want.eq(Mux(link_up, speed != 2, self.mii))
        self.sync += If(count == 0,
                        If(want != self.mii, target.eq(want), count.eq(3 * phase)),
                     ).Else(
                        count.eq(count - 1),
                        If(count == 2 * phase, self.mii.eq(target)),
                     )
        self.comb += [
            self.mode_rst.eq(count > phase),
            self.mode_reinit.eq(count != 0),
            self.link_up_o.eq(link_up & (count == 0) & (want == self.mii)),
        ]
