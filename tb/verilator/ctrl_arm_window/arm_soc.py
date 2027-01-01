# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Write one of the two designs that run.py simulates, from the product's own builder.

  window   milan_soc.ArmWindow alone, at --mhz: the converter and KL_chi_top. Its AXI3 slave, the CSR block's far
           side and the interrupt are ports, so the testbench answers for the registers.
  image    milan_arm_image.MilanARMImage as it is exported for Vivado, all of it, with shorter waits of the PHY's
           clock starter (SHORT). run.py shortens the link guard's.

The output directory gets the design as `dut.v` and the rest of its sources, in order, in `sources.f`. --plant builds
a defect of the builder (PLANTS); run.py plants those of the Verilog text itself.
"""

import argparse
import contextlib
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "sw/litex"))
# pylint: disable=wrong-import-position
import milan_arm_image  # noqa: E402
import milan_soc  # noqa: E402
import milan_zynq_fabric  # noqa: E402
from litex.gen import LiteXModule  # noqa: E402
from litex.soc.interconnect import axi  # noqa: E402
from migen import ClockDomain, Signal  # noqa: E402
from milan_ksz9031_starter import KSZ9031Starter  # noqa: E402
from milan_zynq_ps import ProcessingSystem  # noqa: E402
from platforms.zynq7020_test_board import Platform  # noqa: E402

#: The PHY starter's waits in the simulated image, in cycles of the configuration oscillator: MDC at 4 MHz, 31 us
#: before a start, 64 cycles in which the PHY's clock must toggle, and 8 us between two looks at the link.
SHORT = {"MDC_HALF": 8, "SAMPLE": 7, "WAIT_BITS": 11, "SEEN_BITS": 6, "POLL_BITS": 9}

#: The fields of each bus channel that become ports: those of the ARM's port, and AXI4-Lite's.
_ADDRESS = ("addr", "burst", "cache", "id", "len", "lock", "prot", "qos", "size")
ARM_FIELDS = {"aw": _ADDRESS, "ar": _ADDRESS, "w": ("data", "id", "last", "strb"), "b": ("id", "resp"),
              "r": ("data", "id", "last", "resp")}
LITE_FIELDS = {"aw": ("addr", "prot"), "ar": ("addr", "prot"), "w": ("data", "strb"), "b": ("resp",),
               "r": ("data", "resp")}


class Window(LiteXModule):
    """The window alone, every side of it a port of the design."""

    def __init__(self, platform: Platform, mhz: int) -> None:
        self.cd_sys = ClockDomain()
        registers = axi.AXILiteInterface(data_width=32, address_width=32)
        self.csr = milan_soc.CtrlChiCsr(registers)
        self.window = window = milan_soc.ArmWindow(mhz * 1_000_000, milan_soc.ctrl_mailbox_contract(), self.csr)
        for source in milan_soc._CTRL_ARM_SOURCES:
            platform.add_source(str(ROOT / source))
        self.pins = {self.cd_sys.clk, self.cd_sys.rst}
        self._pin(window.irq, "irq")
        for prefix, bus, fields in (("s", window.bus, ARM_FIELDS), ("m", registers, LITE_FIELDS)):
            for channel, names in fields.items():
                for name in ("valid", "ready", *names):
                    self._pin(getattr(getattr(bus, channel), name), f"{prefix}_{channel}{name}")

    def _pin(self, signal: Signal, name: str) -> None:
        """Make `signal` a port called `name`."""
        signal.name_override = name
        self.pins.add(signal)


def _millisecond_for(hz: int) -> contextlib.AbstractContextManager:
    """ArmWindow with the millisecond counted for a clock of `hz`; the reported rate stays right."""
    base = milan_soc.ArmWindow

    class Planted(base):  # type: ignore[misc]
        """The planted window."""

        def __init__(self, sys_clk_freq: int, *args: object, **kwargs: object) -> None:
            form = milan_soc.arm_chi_form
            with mock.patch.object(milan_soc, "arm_chi_form", lambda _, *rest: form(sys_clk_freq, *rest)):
                super().__init__(hz, *args, **kwargs)
    return mock.patch.object(milan_soc, "ArmWindow", Planted)


@contextlib.contextmanager
def _form(**values: int) -> Iterator[None]:
    """The ARM's form of KL_chi_top with these parameters instead."""
    form = milan_soc.arm_chi_form
    with mock.patch.object(milan_soc, "arm_chi_form", lambda *args: {**form(*args), **values}):
        yield


@contextlib.contextmanager
def _clocks_from_phy() -> Iterator[None]:
    """Every clock of the image from the PHY's 125 MHz, the ARM's bus still on the processing system."""
    def planted(host: LiteXModule, platform: Platform, port: int, clock_source: str) -> None:
        """add_clocks with another source than `clock_source`."""
        del clock_source
        milan_zynq_fabric.add_clocks(host, platform, port, clock_source="phy")
        host.crg.ps = ProcessingSystem()

    with mock.patch.object(milan_arm_image, "add_clocks", planted):
        yield


#: Each defect of the builder, by name.
PLANTS = {
    "rate-fixed": lambda: _form(CTRL_MHZ_P=100),
    "soft-core-code": lambda: _form(CPU_P=0),
    "ms-fixed": lambda: _millisecond_for(100_000_000),
    "ms-one-percent-short": lambda: _millisecond_for(99_000_000),
    "clocks-from-phy": _clocks_from_phy,
}


def main() -> None:
    """Write the design that was asked for."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", maxsplit=1)[0])
    parser.add_argument("design", choices=("window", "image"))
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--mhz", type=int, default=100, help="the window's clock (window only)")
    parser.add_argument("--entity-dir", help="the end-station builder's output for one configuration (image only)")
    parser.add_argument("--test-image", action="store_true", help="with the measuring tools (image only)")
    parser.add_argument("--plant", choices=sorted(PLANTS))
    args = parser.parse_args()
    out = args.output_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    platform = Platform()
    with PLANTS[args.plant]() if args.plant else contextlib.nullcontext():
        if args.design == "window":
            design = Window(platform, args.mhz)
            pins = design.pins
        else:
            with mock.patch.multiple(KSZ9031Starter, **SHORT):
                design = milan_arm_image.MilanARMImage(platform, str(Path(args.entity_dir).resolve()), port=1,
                                                      test_image=args.test_image)
            pins = set()
            # what image_bench.sv and run.py look at, by names that no change of the builder moves
            design.crg.starter.running.name_override = "starter_running"
            design.crg.starter.speed.name_override = "starter_speed"
            design.crg.starter.full_duplex.name_override = "starter_full_duplex"
            design.mac.phy_mode.taken.name_override = "phy_mode"
            design.mac.reinit.name_override = "mac_held"
        os.chdir(out)        # the builder writes the memories' contents beside the design
        verilog = platform.get_verilog(design, ios=pins | platform.constraint_manager.get_io_signals(), name="dut")
    verilog.write("dut.v")
    lines = [f"+incdir+{path}" for path in platform.verilog_include_paths]
    lines += [str(path) for path, *_ in platform.sources]
    Path("sources.f").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
