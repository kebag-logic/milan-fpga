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

from clock_constraints import (add_jtag_bridge_constraints, add_rgmii_constraints, add_servo_reset_constraints,
                               add_timing_check, check_implementation_log)
from milan_jtag_bridge import JTAGRegisterBridge
from milan_soc import (_CRG, _MAC_DATA_WIDTH, MILAN_CSR_BASE, MILAN_CSR_SIZE, MilanMAC, MilanNIC, add_iob_pack_check,
                       ctrl_split_field)
from milan_zynq_clock import SOURCES
from platforms.zynq7020_test_board import RX_TAP, Platform

SYS_HZ = 100e6
MILAN_HZ = 50e6
#: The split shape has no protocol processor, so nothing fetches from these; the wrapper asks for them all the same.
UNUSED_MEMORY_BASE = 0x4000_0000


class MilanJTAGImage(SoCMini):
    """One RGMII port, the datapath in its split shape, and the bridge as the only bus master."""

    def __init__(self, platform: Platform, entity_dir: str, port: int, clock_source: str) -> None:
        self.crg = _CRG(platform, SYS_HZ, with_eth=True, milan_clk_freq=MILAN_HZ, board="zynq7020_test_board",
                        eth_phy_index=port, clock_source=clock_source)
        SoCMini.__init__(self, platform, SYS_HZ, bus_standard="axi-lite",
                         ident="Milan datapath over JTAG without a processor", ident_version=True)

        # The clock source index a control processor would set (F_CLOCK.SOURCE_INDEX); it moves only between tests.
        clock_index = Signal(16)
        self.bridge = JTAGRegisterBridge([clock_index])
        self.bus.add_master("jtag", self.bridge.bus)

        self.mac = MilanMAC(platform, data_width=_MAC_DATA_WIDTH, milan_cd="milan", phy_index=port, phy_model="rgmii",
                            rgmii=(self.crg.cd_rgmii_tx.clk, self.crg.cd_rgmii_tx_io.clk,
                                   self.crg.starter.running, RX_TAP[port]))
        add_rgmii_constraints(platform, self.crg, port)
        add_servo_reset_constraints(platform, self.crg)
        add_jtag_bridge_constraints(platform, self.crg.eth_bounded_clocks[0])   # `sys`
        add_iob_pack_check(platform)
        add_timing_check(platform, port)

        registers = axi.AXILiteInterface(data_width=32, address_width=32)
        self.bus.add_slave("milan_csr", registers, SoCRegion(origin=MILAN_CSR_BASE, size=MILAN_CSR_SIZE, cached=False))
        servo = dict(i_i_ps_clk=self.crg.audio_ps_clk, o_o_mmcm_drp_addr=self.crg.audio_drp_addr,
                     o_o_mmcm_drp_en=self.crg.audio_drp_en, o_o_mmcm_drp_we=self.crg.audio_drp_we,
                     o_o_mmcm_drp_di=self.crg.audio_drp_di, i_i_mmcm_drp_do=self.crg.audio_drp_do,
                     i_i_mmcm_drp_rdy=self.crg.audio_drp_rdy, o_o_mmcm_rst=self.crg.audio_mmcm_rst,
                     i_i_mmcm_locked=self.crg.audio_mmcm_locked, o_o_mmcm_ps_en=self.crg.audio_ps_en,
                     o_o_mmcm_ps_incdec=self.crg.audio_ps_incdec, i_i_mmcm_ps_done=self.crg.audio_ps_done)
        self.milan = MilanNIC(platform, registers, board_ports={**self.mac.dp_ports, **servo}, milan_cd="milan",
                              desc_base=UNUSED_MEMORY_BASE, resp_base=UNUSED_MEMORY_BASE, milan_clk_hz=int(MILAN_HZ),
                              gptp_plane=True, entity_gen_dir=entity_dir, ctrl_split=True)
        # Bit by bit: an index caught half way names another source, or none, for one cycle.
        self.specials += MultiReg(clock_index, ctrl_split_field(self.milan.ctl, "i_ctl_face", "clk_src_index"), "milan")


def main() -> None:
    """Export or build the image."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", maxsplit=1)[0])
    parser.add_argument("--entity-dir", required=True, help="the end-station builder's output for one configuration")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--port", type=int, choices=(0, 1), default=1, help="0 is LINK1, 1 is LINK2")
    parser.add_argument("--clock-source", choices=SOURCES, default="phy")
    parser.add_argument("--build", action="store_true", help="run Vivado; without it only the sources are written")
    args = parser.parse_args()
    soc = MilanJTAGImage(Platform(), str(Path(args.entity_dir).resolve()), args.port, args.clock_source)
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
