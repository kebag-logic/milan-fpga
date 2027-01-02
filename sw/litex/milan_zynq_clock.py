# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The clock input of a design for the Zynq-7020 test board: the KSZ9031's 125 MHz, or the processing system's FCLK0.

The build picks one with `source`:

  "phy"   the 125 MHz output of the port's own PHY, which the clock starter
          switches on. It needs no PS setup, so an image loaded over JTAG runs
          on a board that never booted. It stops while the PHY is in reset.
  "fclk"  FCLK0 at 100 MHz. It never stops, but it runs only after the PS has
          been set up (ps7_init or a boot loader).

With both, the starter checks the PHY's pad skews and sets it up, and the port
must wait for `host.starter.running`. With "phy" the whole design does, because
its clock comes from there. With "fclk" the design runs before that, so it has
to hold the port itself (`port_ready` of MilanMAC's `rgmii`).
"""

from typing import Any

from migen import Instance, Signal

from clock_constraints import add_boot_clock_constraints
from milan_ksz9031_starter import KSZ9031Starter
from milan_zynq_ps import ProcessingSystem
from platforms.zynq7020_test_board import PHY_ADDRESS

SOURCES = ("phy", "fclk")
#: CFGMCLK at its fastest: 65 MHz + 50 % (DS187).
OSCILLATOR_PERIOD_NS = 1e9 / 97.5e6


def add_board_clock(host: Any, platform: Any, port: int, source: str) -> tuple[Signal, float, Signal]:
    """Add the starter, as `host.starter`; the clock, its rate in Hz, and 1 while the clock runs.

    `host.oscillator` is the net that the starter's clock comes from.
    With "fclk" the clock comes from the chip's one processing system, `host.ps`."""
    if source not in SOURCES:
        raise ValueError(f"clock source {source!r} is not one of {', '.join(SOURCES)}")
    raw = Signal()
    oscillator = Signal()
    pad = platform.request("clk125", port)
    clk125 = Signal()
    host.specials += [
        Instance("STARTUPE2", o_CFGMCLK=raw, i_CLK=0, i_GSR=0, i_GTS=0, i_KEYCLEARB=1, i_PACK=0, i_USRCCLKO=0,
                 i_USRCCLKTS=1, i_USRDONEO=1, i_USRDONETS=1),
        Instance("BUFG", i_I=raw, o_O=oscillator),
        Instance("BUFG", i_I=pad, o_O=clk125),
    ]
    platform.add_period_constraint(raw, OSCILLATOR_PERIOD_NS)
    host.oscillator = raw
    host.starter = starter = KSZ9031Starter(platform.request("eth_mdio", port), clk125, oscillator, PHY_ADDRESS[port])
    if source == "phy":
        add_boot_clock_constraints(platform, raw, pad)
        return clk125, 125e6, starter.running
    host.ps = ProcessingSystem()
    fclk0 = Signal()
    host.specials += Instance("BUFG", i_I=host.ps.fclk0_pin, o_O=fclk0)
    platform.add_period_constraint(fclk0, 1e9 / 100e6)
    return fclk0, 100e6, Signal(reset=1)
