# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Write one of the two designs that run.py simulates (#1409), from the product's own code.

  memory   milan_soc.CtrlMemory alone with a read-only image: its bus and its fetch port are ports of the design.
  cpu      the split CPU, as the CPU budget harness configures it (tb/verilator/ctrl_service_budget/split_soc.py),
           with milan_soc.add_ctrl_memory's memory and no other slave. rom's bus and a reset of the processor alone
           are ports of the design.

The output directory gets the design as `dut.v`, the files it needs beside it, and `design.json`.

    python3 fetch_soc.py memory <out>
    python3 fetch_soc.py cpu <out> <elf>
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tb/verilator/ctrl_service_budget"))
# pylint: disable=wrong-import-position
import split_soc  # noqa: E402  the CPU budget harness's SoC, read only
from litex.build.generic_platform import Pins, Subsignal  # noqa: E402
from litex.build.sim.config import SimConfig  # noqa: E402
from litex import get_data_mod  # noqa: E402
from litex.gen import LiteXModule  # noqa: E402
from litex.gen.fhdl import verilog  # noqa: E402
from litex.soc.cores.cpu.vexiiriscv import VexiiRiscv  # noqa: E402
from litex.soc.integration.builder import Builder  # noqa: E402
from migen import ClockDomain  # noqa: E402

milan_soc = split_soc.milan_soc
ctrl_memory = milan_soc.ctrl_memory

#: The configuration whose clocks and processor arguments the SoC takes.
SHAPE = "endstation_ax7101_1x1_tdm8"
#: The image of the memory alone: three banks, of 64, 8 and 4 KiB.
MEMORY_BYTES = 0x1_0000 + 0x2000 + 0x1000
#: rom's bus, as the processor bench sees it.
ROM_BUS = (("cyc", 1), ("stb", 1), ("ack", 1), ("err", 1), ("adr", 32), ("dat_r", 32))


def image_word(index: int) -> int:
    """The word of the memory-only image at `index`; memory_bench.sv computes it again."""
    return (index * 0x9E37_79B1 + 0x0102_0304) & 0xFFFF_FFFF


class MemoryAlone(LiteXModule):
    """The program memory, every side of it a port of the design."""

    def __init__(self) -> None:
        self.cd_sys = ClockDomain()
        words = [image_word(index) for index in range(MEMORY_BYTES // 4)]
        banks = ctrl_memory.banks(MEMORY_BYTES)
        self.memory = memory = milan_soc.CtrlMemory(ctrl_memory.ROM, banks, words, fetch_port=True)
        bus = memory.bus
        named = {f"bus_{name}": getattr(bus, name) for name in
                 ("cyc", "stb", "we", "sel", "adr", "dat_w", "dat_r", "ack", "err", "cti", "bte")}
        named |= {name: getattr(memory, name) for name in ("fetch_address", "fetch_data", "fetch_error")}
        for name, signal in named.items():
            signal.name_override = name
        self.pins = {self.cd_sys.clk, self.cd_sys.rst, *named.values()}


def write_memory(out: Path) -> dict:
    """The memory alone, as Verilog."""
    design = MemoryAlone()
    os.chdir(out)        # the memories' contents are written beside the design
    verilog.convert(design, ios=design.pins, name="dut").write("dut.v")
    return {"sources": [], "words": MEMORY_BYTES // 4, "address_bits": len(design.memory.fetch_address)}


def generator_command() -> dict:
    """The generator's folder and the arguments that LiteX hands it for this processor, without the netlist's place."""
    args = [*VexiiRiscv.vexii_args.split(), *VexiiRiscv._get_soc_args()]
    args += [f"--memory-region={origin},{size},{mode},{bus}" for origin, size, mode, bus in VexiiRiscv.memory_regions]
    args += [f"--device-region:{name}={address}" for name, address in VexiiRiscv.internal_mem_map.items()]
    return {"folder": str(Path(get_data_mod("cpu", "vexiiriscv").data_location) / "ext/VexiiRiscv"), "args": args}


def write_cpu(out: Path, elf: Path) -> dict:
    """The split CPU with its two memories, as Verilog."""
    cfg = split_soc.capture_soc.eb.load_config(str(ROOT / "configs" / f"{SHAPE}.yaml"))
    clocks, params = cfg["constraints"], cfg["soc"]
    platform = split_soc.platform_for(milan_soc.ctrl_mailbox_contract(), 1)
    platform.add_extension([("cpu_reset", 0, Pins(1)),
                            ("rom_bus", 0, *[Subsignal(name, Pins(width)) for name, width in ROM_BUS])])
    processor = milan_soc.ctrl_cpu_args(split_soc.fetch_l1_geometry("split"))
    with split_soc.CpuPatches("cover").applied():
        soc = milan_soc.MilanSoC(
            platform, clocks["sys_clk_hz"], xlen=params["xlen"], cpu_count=params["cpu_count"], cpu=params["cpu"],
            board="ax7101", with_milan=False, with_mac=False, with_dram=False, with_spiflash=False,
            flashboot=clocks["flashboot"], milan_clk_freq=clocks["milan_clk_hz"], ctrl_cpu_cd=milan_soc.CTRL_CPU_CD,
            l2_bytes=clocks["l2_bytes"], extra_scala_args=[*params["scala_args"], processor], uart_name="sim",
            uart_baudrate=clocks["uart_baudrate"], integrated_rom_size=0, integrated_sram_size=0,
            integrated_main_ram_size=0, with_timer=False)
        milan_soc.add_ctrl_memory(soc, elf)
        soc.cpu.cpu_params["i_litex_reset"] |= platform.request("cpu_reset")
        pads = platform.request("rom_bus")
        soc.comb += [getattr(pads, name).eq(getattr(soc.rom.bus, name)) for name, _ in ROM_BUS]
        builder = Builder(soc, output_dir=str(out), compile_software=False, compile_gateware=False)
        sim_config = SimConfig()
        sim_config.add_clocker("sys_clk", freq_hz=clocks["sys_clk_hz"])
        sim_config.add_clocker("milan_clk", freq_hz=clocks["milan_clk_hz"])
        builder.build(run=False, sim_config=sim_config)
    return {"sources": [str(Path(path).resolve()) for path, *_ in platform.sources],
            "netlist": VexiiRiscv.netlist_name, "generator": generator_command(),
            "rom_bytes": sum(soc.ctrl_plan.rom_banks), "rom_banks": soc.ctrl_plan.rom_banks}


def main() -> None:
    """Write the design that was asked for."""
    design, out, *elf = sys.argv[1:]
    folder = Path(out).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    facts = write_memory(folder) if design == "memory" else write_cpu(folder, Path(elf[0]).resolve())
    (folder / "design.json").write_text(json.dumps(facts, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
