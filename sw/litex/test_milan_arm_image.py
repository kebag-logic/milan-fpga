#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Export the Zynq-7020 test board's image for the chip's own ARM (milan_arm_image.py) and check its files.

No Vivado: the checks read the files it would get. What the image does is simulated by tb/verilator/ctrl_arm_window.

  A1  the RGMII port stays in reset until the clock starter has checked the PHY's pad skews
  A2  Vivado gets each constraint call once, and its own checks at their places, as for the image on the JTAG cable
  A3  the registers of the five transmit data and control pins are asked into their pads
  A4  there is one processing system: FCLK0 clocks the design, port 1 has the window with every pin of the bus that
      the window looks at, and the first interrupt is its
  A5  a design for a chip with an ARM takes no processor in the fabric, and a design for another chip does
  A6  the flip of the link's mode passes two registers of the clock that takes the mode, and the mode's three
      registers are enabled only behind them (held_word_crossing.py); no simulation shows a register too few

--self-test plants a defect for each check and expects exactly that check to fail.
Exit 0 when every check holds, 1 when one fails.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple
from unittest.mock import patch

import milan_soc
from bench_verdicts import bench_main, caught, replaced
from entity_files import entity_files
from litex.soc.cores.cpu.vexiiriscv import VexiiRiscv
from platforms.zynq7020_test_board import Platform
from test_milan_jtag_image import COMMANDS, PORT, pads_packed, port_waits

HERE = Path(__file__).resolve().parent
#: The JTAG image's calls on FCLK0, less the one for the bridge between the cable and the registers.
ARM_COMMANDS = tuple(name for name in COMMANDS if name not in ("kl_boot_clock_constraints",
                                                               "kl_jtag_bridge_constraints"))
#: The pins of the bus on general purpose port 1, by channel, that the window needs.
BUS_PINS = {"AR": "VALID READY ADDR ID LEN SIZE BURST", "AW": "VALID READY ADDR ID LEN SIZE BURST",
            "W": "VALID READY DATA STRB LAST", "R": "VALID READY DATA ID LAST RESP", "B": "VALID READY ID RESP"}
#: The pins of the processing system and what the design has on them, as patterns.
PS7_PINS = (r"\.FCLKCLK +\(\w+\)", r"\.FCLKCLKTRIGN +\(4'd0\)", r"\.MAXIGP1ACLK +\(sys_clk\)",
            r"\.IRQF2P +\(\{19'd0, \w*armwindow_irq\}\)",
            *(rf"\.MAXIGP1{channel}{pin} +\(\w+\)" for channel, pins in BUS_PINS.items() for pin in pins.split()))


class Image(NamedTuple):
    """What the checks read: the exported files, and the device a processor in the fabric is asked for."""

    verilog: str
    tcl: str
    xdc: str
    device: str


def export(work: Path) -> Image:
    """The image's files, exported as a user does."""
    with entity_files(work) as entity:
        done = subprocess.run([sys.executable, "milan_arm_image.py", "--entity-dir", str(entity), "--output-dir",
                               str(work / "arm"), "--port", str(PORT)],
                              cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    if done.returncode:
        raise RuntimeError(f"the export failed:\n{done.stdout}")
    return Image(*((work / f"arm/gateware/milan_arm.{kind}").read_text(encoding="utf-8")
                   for kind in ("v", "tcl", "xdc")), Platform().device)


def one_processing_system(verilog: str) -> bool:
    """Whether there is one PS7 cell, with the clock, the window and its interrupt on it."""
    cells = re.findall(r"^PS7 \w+\s*\((.*?)^\);$", verilog, re.MULTILINE | re.DOTALL)
    return len(cells) == 1 and all(len(re.findall(pin, cells[0])) == 1 for pin in PS7_PINS)


def flip_synchronized(verilog: str) -> bool:
    """Whether the one held word is taken only at a flip that has passed two registers of the taking clock."""
    words = re.findall(r'^\(\*[^\n]*kl_held_word = "true"[^\n]*\*\)\nreg +\[2:0\] (\w+) = ', verilog, re.MULTILINE)
    if len(words) != 1 or verilog.count(f" {words[0]} <= ") != 1:
        return False
    blocks = re.findall(r"^always @\(posedge \w+\) begin\n(.*?)^end$", verilog, re.MULTILINE | re.DOTALL)
    taking = next(block for block in blocks if f" {words[0]} <= " in block)
    enable = re.search(rf"^    if \(\((\w+) != (\w+)\)\) begin\n        {words[0]} <= [^;]+;\n    end$",
                       taking, re.MULTILINE)
    if not enable:
        return False
    here, before = enable.groups()
    wires = dict(re.findall(r"^assign (\w+) = (\w+);$", verilog, re.MULTILINE))
    registers = dict(re.findall(r"^    (\w+) <= (\w+);$", taking, re.MULTILINE))
    first = registers.get(wires.get(here, here))
    flip = registers.get(first)
    return registers.get(before) == here and flip is not None and f" {flip} <= " not in taking


class ProcessorSetUp(Exception):
    """The builder has come to the processor's own options, so it did not refuse it."""


def fabric_cpu_refused(device: str) -> bool:
    """Whether the SoC's builder refuses a processor in the fabric of this device, and says why."""
    with patch.object(VexiiRiscv, "args_read", side_effect=ProcessorSetUp):
        try:
            milan_soc.MilanSoC(SimpleNamespace(device=device), 50_000_000, with_milan=False, cpu="vexiiriscv", xlen=32)
        except ProcessorSetUp:
            return False
        except ValueError as refusal:
            return f"{device} has an ARM" in str(refusal)
    return False


def check(image: Image) -> dict[str, bool]:
    """The verdict of each check."""
    called = [line.split()[0] for line in image.tcl.splitlines() if line.split()]
    return {
        "A1": port_waits(image.verilog),
        "A2": [name for name in called if name in COMMANDS] == list(ARM_COMMANDS),
        "A3": pads_packed(image.xdc),
        "A4": one_processing_system(image.verilog),
        "A5": fabric_cpu_refused(image.device) and not fabric_cpu_refused("xc7a100tfgg484-2"),
        "A6": flip_synchronized(image.verilog),
    }


def self_test(work: Path) -> bool:
    """Plant a defect for each check; each must fail its own check and no other."""
    good = export(work)
    interrupt = re.search(r"\.IRQF2P +\((.*?)\)", good.verilog)
    trigger = re.search(r"\.FCLKCLKTRIGN +\(4'd0\)", good.verilog)
    told = re.search(r"^assign \w+told_here = (\w+);$", good.verilog, re.MULTILINE)
    stage = re.search(rf"^    {told[1]} <= (\w+);$", good.verilog, re.MULTILINE) if told else None
    plants = (
        ("A1", "the port does not wait for the starter", "verilog", " | (~main_crg_running)", ""),
        ("A2", "no timing check before the bitstream", "tcl", "\nkl_check_timing\n", "\n"),
        ("A3", "the control pin's register left in the fabric", "xdc",
         "set_property IOB TRUE [get_ports eth1_tx_ctl]", ""),
        ("A4", "the interrupt on no input", "verilog", interrupt[1] if interrupt else "", "20'd0"),
        ("A4", "the clocks' trigger inputs left open", "verilog", trigger[0] if trigger else "", ".FCLKCLKTRIGN ()"),
        ("A4", "the length of a read burst not connected", "verilog", "(main_armwindow_bus_ar_payload_len)", "()"),
        ("A4", "a second processing system", "verilog", "\nPS7 PS7(", "\nPS7 second(\n);\nPS7 PS7("),
        ("A5", "a chip without an ARM", "device", "xc7z", "xc7a"),
        ("A6", "the flip taken from the synchronizer's first register", "verilog",
         told[0] if told else "", told[0].replace(told[1], stage[1]) if told and stage else ""),
        ("A6", "the mode taken without a flip", "verilog", "told_here != main_milanmac_told_before", "1'd1"),
    )
    results = [caught(what, check(good._replace(**{part: replaced(getattr(good, part), old, new)})), {name})
               for name, what, part, old, new in plants]
    with patch.object(milan_soc, "refuse_fabric_cpu"):
        results.append(caught("the builder does not ask for the chip", check(good), {"A5"}))
    return all(results)


if __name__ == "__main__":
    sys.exit(bench_main(lambda work: check(export(work)), self_test))
