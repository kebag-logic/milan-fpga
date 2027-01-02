#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The Milan datapath and its MAC on the Zynq-7020 test board, with no processor: a bring-up image for JTAG.

The gPTP engine runs from its own program and needs no register write. A host
reads and writes the registers through the JTAG register bridge
(milan_jtag_bridge.py). The datapath is the split shape, so nothing answers
ATDECC here: that is the control processor's work, and there is none.

The entity files come from the end-station builder, `--placement split`.
"""

import argparse
from pathlib import Path

from migen import Signal
from migen.genlib.cdc import MultiReg

from litex.soc.integration.builder import Builder
from litex.soc.integration.soc import SoCRegion
from litex.soc.integration.soc_core import SoCMini
from litex.soc.interconnect import axi

from clock_constraints import add_jtag_bridge_constraints, check_implementation_log
from milan_jtag_bridge import JTAGRegisterBridge
from milan_soc import MILAN_CSR_BASE, MILAN_CSR_SIZE, ctrl_split_field
from milan_zynq_clock import SOURCES
from milan_zynq_config import add_test_image_switch
from milan_zynq_fabric import SYS_HZ, add_clocks, add_datapath, add_implementation_checks, add_port
from platforms.zynq7020_test_board import Platform


class MilanJTAGImage(SoCMini):
    """One RGMII port, the datapath in its split shape, and the bridge as the only bus master."""

    def __init__(self, platform: Platform, entity_dir: str, port: int, clock_source: str,
                 test_image: bool = False) -> None:
        add_clocks(self, platform, port, clock_source)
        SoCMini.__init__(self, platform, SYS_HZ, bus_standard="axi-lite",
                         ident="Milan datapath over JTAG without a processor", ident_version=True)

        # The clock source index a control processor would set (F_CLOCK.SOURCE_INDEX); it moves only between tests.
        clock_index = Signal(16)
        self.bridge = JTAGRegisterBridge([clock_index])
        self.bus.add_master("jtag", self.bridge.bus)

        add_port(self, platform, port)
        add_jtag_bridge_constraints(platform, self.crg.eth_bounded_clocks[0])   # `sys`
        add_implementation_checks(platform, port)

        registers = axi.AXILiteInterface(data_width=32, address_width=32)
        self.bus.add_slave("milan_csr", registers, SoCRegion(origin=MILAN_CSR_BASE, size=MILAN_CSR_SIZE, cached=False))
        add_datapath(self, platform, registers, entity_dir, test_image)
        # Bit by bit: an index caught half way names another source, or none, for one cycle.
        self.specials += MultiReg(clock_index, ctrl_split_field(self.milan.ctl, "i_ctl_face", "clk_src_index"), "milan")


def main() -> None:
    """Export or build the image."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", maxsplit=1)[0])
    parser.add_argument("--entity-dir", required=True, help="the end-station builder's output for one configuration")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--port", type=int, choices=(0, 1), default=1, help="0 is LINK1, 1 is LINK2")
    parser.add_argument("--clock-source", choices=SOURCES, default="phy")
    add_test_image_switch(parser)
    parser.add_argument("--build", action="store_true", help="run Vivado; without it only the sources are written")
    args = parser.parse_args()
    soc = MilanJTAGImage(Platform(), str(Path(args.entity_dir).resolve()), args.port, args.clock_source,
                         args.test_image)
    builder = Builder(soc, output_dir=args.output_dir, compile_software=False,
                      csr_csv=str(Path(args.output_dir) / "csr.csv"))
    gateware = Path(args.output_dir) / "gateware"
    if args.build:      # a build that fails must not leave the bitstream of the one before
        (gateware / "milan_jtag.bit").unlink(missing_ok=True)
    builder.build(build_name="milan_jtag", run=args.build)
    if args.build:
        check_implementation_log(gateware / "vivado.log", coverage=True)


if __name__ == "__main__":
    main()
