# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""LiteX platform for the Zynq-7020 test board: a module with an XC7Z020-1CLG400I on a carrier.

The fabric's side of the board only. The PS pins (DDR3, QSPI, eMMC, SD, USB,
console) are fixed by the device and need no constraint here.

ETHERNET. The carrier has two KSZ9031RNX PHYs on RGMII, LINK1 and LINK2, on
bank 34 at 1.8 V, each with a management bus of its own. LINK1 is port 0 and
LINK2 port 1, as `eth_clocks`, `eth` and `eth_mdio`. The balls are those of
the vendor's Ethernet example for this board.

RESET. The fabric cannot reset the PHYs: their reset is PS pin MIO7, which
also resets the USB PHY. So `eth` has no `rst_n`.

CLOCK. The module has no oscillator for the fabric. `clk125` is the reference
each KSZ9031 can put out from its own 25 MHz crystal. The board straps it off:
it stands still until MMD register 2.0 bit 1 is set (milan_ksz9031_starter.py).
The PS clocks FCLK0 to FCLK3 are the other source, once the PS is set up.
"""

from typing import Any

from litex.build.generic_platform import IOStandard, Misc, Pins, Subsignal
from litex.build.openfpgaloader import OpenFPGALoader
from litex.build.xilinx import Xilinx7SeriesPlatform

from clock_constraints import BoundedEthVivadoToolchain

PART = "xc7z020clg400-1"


def _rgmii(port: int, clocks: tuple[str, str], ctl: tuple[str, str], data: tuple[str, str],
           management: tuple[str, str]) -> list[tuple]:
    """One RGMII port. Each pair is (receive, transmit); `management` is (MDC, MDIO)."""
    return [
        ("eth_clocks", port,
         Subsignal("rx", Pins(clocks[0])),
         Subsignal("tx", Pins(clocks[1]), Misc("SLEW=FAST")),
         IOStandard("LVCMOS18")),
        ("eth", port,
         Subsignal("rx_ctl", Pins(ctl[0])),
         Subsignal("rx_data", Pins(data[0])),
         Subsignal("tx_ctl", Pins(ctl[1]), Misc("SLEW=FAST")),
         Subsignal("tx_data", Pins(data[1]), Misc("SLEW=FAST")),
         IOStandard("LVCMOS18")),
        ("eth_mdio", port,
         Subsignal("mdc", Pins(management[0])),
         Subsignal("mdio", Pins(management[1]), Misc("PULLUP=TRUE")),
         IOStandard("LVCMOS18")),
    ]


#: Each port's PHY address on its own management bus. Both also answer at 0, the broadcast address.
PHY_ADDRESS = (0, 2)
#: Each port's input delay step, 78 ps each, for the I/O clock buffer of milan_rgmii_ksz9031.py: near the middle by
#: static timing, 0.56 ns of setup and 0.48 ns of hold left over the corners. Measured on LINK2 of one board, 1000 Mb/s,
#: 890 frames per step: no bad frame from step -9 (reached with the PHY's clock skew) to 16, none good from 18. So the
#: upper edge is known; the lower one was not reached. LINK1 was not swept: its step rests on static timing alone.
RX_TAP = (4, 4)


_io = [
    *_rgmii(0, ("N20", "P15"), ("P18", "P16"), ("N17 R18 T17 W19", "Y16 Y17 Y18 Y19"), ("T20", "U20")),
    *_rgmii(1, ("U14", "U12"), ("T15", "T12"), ("T14 R14 P14 W15", "V13 U13 W13 V12"), ("T11", "T10")),
    ("clk125", 0, Pins("N18"), IOStandard("LVCMOS18")),
    ("clk125", 1, Pins("U18"), IOStandard("LVCMOS18")),
]


class Platform(Xilinx7SeriesPlatform):
    """The Zynq-7020 test board for Vivado, loaded over JTAG into the fabric's RAM."""

    def __init__(self) -> None:
        super().__init__(PART, _io, toolchain="vivado")
        # LiteX has no selector for the toolchain class; the bounded Ethernet constraints need this one (#607).
        self.toolchain = BoundedEthVivadoToolchain()
        self.add_platform_command("set_property CFGBVS VCCO [current_design]")
        self.add_platform_command("set_property CONFIG_VOLTAGE 3.3 [current_design]")

    def create_programmer(self) -> OpenFPGALoader:
        """The JTAG header takes an FT232H cable of the HS2 kind."""
        return OpenFPGALoader(cable="digilent_hs2")

    def do_finalize(self, fragment: Any) -> None:
        """Constrain the PHY reference clocks a design asked for."""
        super().do_finalize(fragment)
        for port in (0, 1):
            self.add_period_constraint(self.lookup_request("clk125", port, loose=True), 1e9 / 125e6)
