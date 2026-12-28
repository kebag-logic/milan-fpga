#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Export the Zynq-7020 test board's image (milan_jtag_image.py) and check what no bench of a single part shows.

No Vivado: the checks read the files it would get, once for each clock source.

  E1  the RGMII port stays in reset until the clock starter has checked the PHY's pad skews
  E2  Vivado gets each constraint call once, the pin packing check between placement and routing, and the timing
      check between routing and the bitstream
  E3  the registers of the five transmit data and control pins are asked into their pads
  E4  the pin delays are what the PHY's datasheet asks for, with the transmit skew that the starter sets
  E5  the identifier ends with the date and time of the build

--self-test plants a defect for each check and expects exactly that check to fail.
Exit 0 when every check holds, 1 when one fails.
"""

from __future__ import annotations

import contextlib
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

from bench_verdicts import bench_main, caught, replaced
from milan_ksz9031_starter import TX_SKEW, TX_SKEW_AT_RESET
from milan_rgmii_ksz9031 import TX_IO_HZ
from milan_zynq_clock import SOURCES

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "builder"))
import endstation_builder as eb  # noqa: E402

#: Any configuration with one stream each way will do; it names another board, which this image does not read.
CONFIG = HERE.parents[1] / "configs/endstation_ax7101_1x1_tdm8.yaml"
PORT = 1

#: The Tcl commands of E2, in order. The first is for the clock source "phy" only.
COMMANDS = ("kl_boot_clock_constraints", "milan_eth_constraints", "kl_rgmii_constraints",
            "kl_servo_reset_sync_constraints", "kl_jtag_bridge_constraints", "kl_management_pin_constraints",
            "place_design", "kl_iob_pack_check", "route_design", "kl_check_timing", "write_bitstream")

#: In ns, the KSZ9031RNX datasheet's RGMII timing. A bit lasts half a period of the 125 MHz clock.
BIT = 4.0
#: The PHY's clock comes so long after its data: typically 1.2, with a spread of 0.5 taken to each side.
RECEIVE_DELAY = (0.7, 1.7)
#: At the PHY's pins the clock must come so long after the data.
TRANSMIT_DELAY = (1.0, 2.6)
#: One step of a pad skew.
SKEW_STEP = 0.06


class Image(NamedTuple):
    """The exported files the checks read."""

    verilog: str
    tcl: str
    xdc: str
    constraints: str       # the file with the constraint procedures that `tcl` sources
    identifier: str


def export(work: Path) -> dict[str, Image]:
    """Export the image for each clock source, as a user does: {clock source: its files}.

    The image finds the builder's files only in the checkout, by the configuration's name. So each run has a copy with
    a name of its own there, and removes what the builder wrote.
    """
    config = work / f"{CONFIG.stem}_{work.name}.yaml"
    shutil.copy(CONFIG, config)
    entity = HERE.parent / "builder/out" / config.stem
    try:
        with contextlib.redirect_stdout(None):
            eb.build(str(config), placement="split")
        return {source: read_image(work / source / "gateware") for source in run_exports(work, entity)}
    finally:
        shutil.rmtree(entity, ignore_errors=True)


def run_exports(work: Path, entity: Path) -> list[str]:
    """Run the image script once for each clock source, side by side: the clock sources."""
    runs = {source: subprocess.Popen(
        [sys.executable, "milan_jtag_image.py", "--entity-dir", str(entity), "--output-dir", str(work / source),
         "--port", str(PORT), "--clock-source", source],
        cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for source in SOURCES}
    outputs = {source: run.communicate()[0] for source, run in runs.items()}
    for source, run in runs.items():
        if run.returncode:
            raise RuntimeError(f"the export with clock source {source} failed:\n{outputs[source]}")
    return list(runs)


def read_image(gateware: Path) -> Image:
    """The files of one export."""
    verilog, tcl, xdc = ((gateware / f"milan_jtag.{kind}").read_text(encoding="utf-8") for kind in ("v", "tcl", "xdc"))
    sourced = re.findall(r"^source \{(.*/clock_constraints\.tcl)\}$", tcl, re.MULTILINE)
    return Image(verilog, tcl, xdc, Path(sourced[0]).read_text(encoding="utf-8"),
                 bytes.fromhex((gateware / "milan_jtag_mem.init").read_text()).decode("ascii"))


def port_waits(verilog: str) -> bool:
    """Whether the port's reset is an OR with "the starter is not `running`" in it."""
    resets = re.findall(r"^assign \w*_crg_held = ([\w ()|~]+);$", verilog, re.MULTILINE)
    return len(resets) == 1 and re.search(r"\| \(~\w*running\)", resets[0]) is not None


def pin_delays(constraints: str) -> bool:
    """Whether `kl_rgmii_constraints` has the delays that follow from the datasheet, at both edges of each clock."""
    early = (TX_SKEW_AT_RESET - TX_SKEW) * SKEW_STEP
    want = {("input", "max"): BIT - RECEIVE_DELAY[0], ("input", "min"): BIT - RECEIVE_DELAY[1],
            ("output", "max"): TRANSMIT_DELAY[0] + early, ("output", "min"): TRANSMIT_DELAY[1] + early - BIT}
    port = re.findall(r"^proc kl_rgmii_constraints .*?^}$", constraints, re.MULTILINE | re.DOTALL)[0]
    found = re.findall(r"^    set_(input|output)_delay -clock \$\w+ -(max|min) (\S+) (-clock_fall -add_delay )?\$\w+$",
                       port, re.MULTILINE)
    edges = sorted((side, kind, f"{value:.3f}", fall) for (side, kind), value in want.items()
                   for fall in ("", "-clock_fall -add_delay "))
    shift = f"-edge_shift {{{' '.join([f'{0.5e9 / TX_IO_HZ:.1f}'] * 3)}}}"
    return sorted(found) == edges and port.count(shift) == 1


def check(image: Image, source: str) -> dict[str, bool]:
    """The verdict of each check on one exported image."""
    called = [line.split()[0] for line in image.tcl.splitlines() if line.split()]
    commands = COMMANDS if source == "phy" else COMMANDS[1:]
    packed = re.findall(r"^set_property IOB TRUE \[get_ports \{?([\w\[\]*]+)\}?\]$", image.xdc, re.MULTILINE)
    return {
        "E1": port_waits(image.verilog),
        "E2": [name for name in called if name in COMMANDS] == list(commands)
              and f"\nkl_rgmii_constraints {PORT}\n" in image.tcl,
        "E3": sorted(packed) == [f"eth{PORT}_tx_ctl", f"eth{PORT}_tx_data[*]"],
        "E4": pin_delays(image.constraints),
        "E5": re.search(r" \d{4}-\d\d-\d\d \d\d:\d\d:\d\d\0*$", image.identifier) is not None,
    }


def check_both(work: Path) -> dict[str, bool]:
    """Every check, held by the image of each clock source."""
    verdicts = [check(image, source) for source, image in export(work).items()]
    return {name: all(verdict[name] for verdict in verdicts) for name in verdicts[0]}


def self_test(work: Path) -> bool:
    """Plant at least one defect per check; each must fail its own check and no other."""
    good = export(work)["phy"]
    plants = (
        ("E1", "the port does not wait for the starter", "verilog", " | (~running)", ""),
        ("E2", "no timing check before the bitstream", "tcl", "\nkl_check_timing\n", "\n"),
        ("E2", "no pin packing check", "tcl", "\nkl_iob_pack_check ", "\n# "),
        ("E2", "the constraints of the other port", "tcl", "kl_rgmii_constraints 1", "kl_rgmii_constraints 0"),
        ("E3", "the control pin's register left in the fabric", "xdc",
         "set_property IOB TRUE [get_ports eth1_tx_ctl]", ""),
        ("E4", "a wrong transmit setup time", "constraints", "-max 1.180 $out", "-max 0.180 $out"),
        ("E4", "the clock pin's edge at the data's", "constraints", "-edge_shift {2.0 2.0 2.0}", ""),
        ("E5", "the same identifier in every image", "identifier", ":", ""),
    )
    ok = True
    for name, what, part, old, new in plants:
        ok &= caught(what, check(good._replace(**{part: replaced(getattr(good, part), old, new)}), "phy"), {name})
    return ok


if __name__ == "__main__":
    sys.exit(bench_main(check_both, self_test))
