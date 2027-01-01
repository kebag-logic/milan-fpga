# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""What every image for the Zynq-7020 test board has in its fabric: one RGMII port and the datapath in its split shape.

The images differ in who reads and writes the registers: a host on the JTAG
cable (milan_jtag_image.py) or the ARM (milan_arm_image.py).
"""

from typing import Any

from litex.soc.interconnect import axi

from clock_constraints import (add_held_word_constraints, add_rgmii_constraints, add_servo_reset_constraints,
                               add_timing_check)
from milan_soc import _CRG, _MAC_DATA_WIDTH, MilanMAC, MilanNIC, add_iob_pack_check
from platforms.zynq7020_test_board import RX_TAP, Platform

SYS_HZ = 100e6
MILAN_HZ = 50e6
#: The split shape has no protocol processor, so nothing fetches from these; the wrapper asks for them all the same.
UNUSED_MEMORY_BASE = 0x4000_0000


def add_clocks(host: Any, platform: Platform, port: int, clock_source: str) -> None:
    """Add the clocks, as `host.crg`, with the PHY's clock starter."""
    host.crg = _CRG(platform, SYS_HZ, with_eth=True, milan_clk_freq=MILAN_HZ, board="zynq7020_test_board",
                    eth_phy_index=port, clock_source=clock_source)


def add_port(host: Any, platform: Platform, port: int) -> None:
    """Add the RGMII port, as `host.mac`, held in reset until the starter has the PHY as it should be.

    The starter also reports the port's link.
    """
    starter = host.crg.starter
    host.mac = MilanMAC(platform, data_width=_MAC_DATA_WIDTH, milan_cd="milan", phy_index=port, phy_model="rgmii",
                        rgmii=(host.crg.cd_rgmii_tx.clk, host.crg.cd_rgmii_tx_io.clk,
                               starter.running, RX_TAP[port]),
                        phy_link=(starter.link, starter.speed, starter.full_duplex, starter.told))
    add_rgmii_constraints(platform, host.crg, port)
    add_held_word_constraints(platform, host.crg.oscillator, len(host.mac.phy_mode.taken))
    add_servo_reset_constraints(platform, host.crg)


def add_implementation_checks(platform: Platform, port: int) -> None:
    """Have Vivado check the pads' packing and the port's timing before it writes a bitstream."""
    add_iob_pack_check(platform)
    add_timing_check(platform, port)


def add_datapath(host: Any, platform: Platform, registers: axi.AXILiteInterface, entity_dir: str) -> None:
    """Add the datapath, as `host.milan`, its register bus on `registers`, which is in `sys`."""
    crg = host.crg
    servo = dict(i_i_ps_clk=crg.audio_ps_clk, o_o_mmcm_drp_addr=crg.audio_drp_addr,
                 o_o_mmcm_drp_en=crg.audio_drp_en, o_o_mmcm_drp_we=crg.audio_drp_we,
                 o_o_mmcm_drp_di=crg.audio_drp_di, i_i_mmcm_drp_do=crg.audio_drp_do,
                 i_i_mmcm_drp_rdy=crg.audio_drp_rdy, o_o_mmcm_rst=crg.audio_mmcm_rst,
                 i_i_mmcm_locked=crg.audio_mmcm_locked, o_o_mmcm_ps_en=crg.audio_ps_en,
                 o_o_mmcm_ps_incdec=crg.audio_ps_incdec, i_i_mmcm_ps_done=crg.audio_ps_done)
    host.milan = MilanNIC(platform, registers, board_ports={**host.mac.dp_ports, **servo}, milan_cd="milan",
                          desc_base=UNUSED_MEMORY_BASE, resp_base=UNUSED_MEMORY_BASE, milan_clk_hz=int(MILAN_HZ),
                          gptp_plane=True, entity_gen_dir=entity_dir, ctrl_split=True)
