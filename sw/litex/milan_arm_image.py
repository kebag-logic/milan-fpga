#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The Milan datapath and its MAC on the Zynq-7020 test board, with the chip's own ARM as the control host.

The ARM reads and writes the fabric through one window, the control host
interface (docs/reference/CHI_CONTRACT.md), at MILAN_CSR_BASE on its general
purpose port 1. docs/design/ZYNQ_ARM_HOST.md says how, and why FCLK0
supplies the clocks of the bus, the datapath and the transmit side. The
receive side has the PHY's receive clock. There is no processor in the fabric
and no other bus.

The window does not answer before the ARM's software has set FCLK0 up. The
PHY's clock starter needs no FCLK0: it runs on the configuration oscillator.

The entity files come from the end-station builder, `--placement split`. The
image takes the configuration's streams, audio and blocks too, and refuses one
that it cannot honour. The measuring tools are in a test image only, built with
--test-image (milan_zynq_config.py).
"""

import argparse
from pathlib import Path

from litex.gen import LiteXModule
from litex.soc.interconnect import axi

from clock_constraints import check_implementation_log
from milan_soc import (_CTRL_ARM_SOURCES, _CTRL_SPLIT_MAILBOX_SOURCES, AREA_DIRECTIVES, REPO_ROOT, ArmWindow,
                       CtrlChiCsr, ctrl_chi_window, ctrl_mailbox_contract)
from milan_zynq_config import add_test_image_switch
from milan_zynq_fabric import SYS_HZ, add_clocks, add_datapath, add_implementation_checks, add_port
from platforms.zynq7020_test_board import Platform


class MilanARMImage(LiteXModule):
    """One RGMII port, the datapath in its split shape, and the window between it and the ARM."""

    def __init__(self, platform: Platform, entity_dir: str, port: int, test_image: bool = False) -> None:
        add_clocks(self, platform, port, clock_source="fclk")
        add_port(self, platform, port)
        add_implementation_checks(platform, port)
        registers = axi.AXILiteInterface(data_width=32, address_width=32)
        add_datapath(self, platform, registers, entity_dir, test_image)

        for source in _CTRL_ARM_SOURCES + _CTRL_SPLIT_MAILBOX_SOURCES:
            platform.add_source(str(REPO_ROOT / source))
        contract = ctrl_mailbox_contract()
        ctrl_chi_window(contract)      # refuses a contract whose blocks lie elsewhere than the builder's bases
        self.csr = CtrlChiCsr(registers)
        self.window = ArmWindow(SYS_HZ, contract, self.csr, dp=self.milan)
        self.crg.ps.add_window(self.window.bus, self.window.irq)


def main() -> None:
    """Export or build the image."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", maxsplit=1)[0])
    parser.add_argument("--entity-dir", required=True, help="the end-station builder's output for one configuration")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--port", type=int, choices=(0, 1), default=1, help="0 is LINK1, 1 is LINK2")
    add_test_image_switch(parser)
    parser.add_argument("--build", action="store_true", help="run Vivado; without it only the sources are written")
    args = parser.parse_args()
    platform = Platform()
    image = MilanARMImage(platform, str(Path(args.entity_dir).resolve()), args.port, args.test_image)
    gateware = Path(args.output_dir) / "gateware"
    if args.build:      # a build that fails must not leave the bitstream of the one before
        (gateware / "milan_arm.bit").unlink(missing_ok=True)
    # --area-flow of milan_soc.py also joins equal drivers; the 100 MHz part of this image needs the copies
    platform.build(image, build_dir=str(gateware), build_name="milan_arm", run=args.build, **AREA_DIRECTIVES)
    if args.build:
        check_implementation_log(gateware / "vivado.log", coverage=True)


if __name__ == "__main__":
    main()
