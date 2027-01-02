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
  A7  the standard image's datapath has every parameter of the configuration, and no measuring tool
  A8  the test image's datapath is the same with the three measuring tools
  A9  both images send as many channels as the entity's Stream Output says
  A10 neither image has the receive filter or the other board's gPTP latency corrections
  A11 Vivado is asked for a small design, and not to join equal drivers
  A12 the build and Vivado's log say which of the two images it is, and which corrections it leaves out
  A13 a switch that the image cannot honour stops the build, by its name
  A14 the audio clock runs the TDM bus in both images
  A15 of the configurations in configs/, the image takes and refuses those that COMMITTED says; a new one needs a row
  A16 each switch that the image takes reaches the datapath, and each other switch of the parser either changes nothing
      in the datapath, for a switch that the committed configurations have, or is refused by its name

--self-test plants a defect for each check and expects exactly that check to fail.
Exit 0 when every check holds, 1 when one fails.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple
from unittest.mock import patch

import milan_soc
import milan_zynq_config
from bench_verdicts import bench_main, caught, replaced
from entity_files import CONFIG, eb, entity_files
from litex.soc.cores.cpu.vexiiriscv import VexiiRiscv
from milan_zynq_fabric import UNUSED_MEMORY_BASE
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


#: The parameters of the measuring tools, in an image without them and in one with them; None is not stated.
TOOLS = {"LTAP_P": (0, None), "DPROBES_P": (0, None), "LOOPBACK_P": (None, 1)}
#: What the images decide for themselves: no receive filter, and memory that the split shape does not read.
OWN = {"RXFILT_P": 0, "PP_DESC_BASE_P": UNUSED_MEMORY_BASE, "PP_RESP_BASE_P": UNUSED_MEMORY_BASE}
#: The gPTP latency corrections, which are another board's.
CORRECTIONS = ("GPTP_INGRESS_LAT_NS_P", "GPTP_EGRESS_LAT_NS_P")
#: Vivado's two directives for a small design.
AREA_COMMANDS = ("synth_design -directive AreaOptimized_high ", "opt_design -directive ExploreArea\n")
#: The configuration's switches for its TDM bus, in their order.
TDM_BUS = ("--audio-interface", "tdm8", "--audio-interface-master", "--audio-interface-render", "8")
#: Changes to the configuration's switches, as (taken out, put in), and what the refusal must name.
REFUSALS = (
    ((), ("--pps",), "--pps"),
    ((), ("--no-media-clock-servo",), "--no-media-clock-servo"),
    ((), ("--no-maap",), "--no-maap"),
    ((), ("--experimental-mii-live-switch",), "--experimental-mii-live-switch"),
    (("--fabric-gptp",), (), "--fabric-gptp"),
    (("--ctrl-mailbox",), (), "--ctrl-mailbox"),
    (("--milan-clk-freq", "50e6"), ("--milan-clk-freq", "100e6"), "--milan-clk-freq"),
    (("--audio-interface", "tdm8"), ("--audio-interface", "tdm32"), "--audio-interface"),
    (("--audio-interface-master",), (), "--audio-interface-master"),
    (TDM_BUS, ("--audio-interface-master",), "--audio-interface-master needs"),
    (TDM_BUS, ("--audio-interface-render", "8"), "--audio-interface-render 8 needs"),
    (TDM_BUS, ("--audio-fs-hz", "96000"), "--audio-fs-hz 96000 needs"),
    (TDM_BUS, ("--audio-word-bits", "16"), "--audio-word-bits 16 needs"),
)
#: Switches that give each name of milan_zynq_config.TAKEN, with the configuration's own, a value that is no default.
TAKEN_SWITCHES = ("--num-streams", "4", "--audio-interface-render", "4", "--audio-fs-hz", "96000", "--audio-word-bits",
                  "16", "--talker-wire-chans", "4", "--input-loopback-lane")
#: The datapath's option for each name of TAKEN, and its value then.
TAKEN_OPTIONS = {
    "num_streams": ("num_streams", 4),
    "audio_interface": ("audio_if_slots", 8),
    "audio_interface_master": ("audio_if_master", True),
    "audio_interface_render": ("audio_if_render", 4),
    "audio_fs_hz": ("audio_fs_hz", 96000),
    "audio_word_bits": ("audio_word_bits", 16),
    "talker_wire_chans": ("talker_wire_chans", 4),
    "input_loopback_lane": ("input_loopback_lane", True),
    "no_i2s_playback": ("i2s_playback", False),
    "no_render_lpf": ("render_lpf", False),
}
#: The configurations in configs/, each with what its refusal names; None is taken. configs/host has no gateware.
COMMITTED = {
    "endstation_arty_4x4": milan_zynq_config.SHAPE,
    "endstation_arty_8ch": milan_zynq_config.SHAPE,
    "endstation_arty_current": milan_zynq_config.SHAPE,
    "endstation_ax7101_1x1_tdm8": None,
    "endstation_ax7101_8x8": "--audio-interface tdm32 at 48000 Hz",
}


class Configuration(NamedTuple):
    """What the image reads of a configuration."""

    switches: list[str]     # as the builder writes them
    shape: str              # the entity's


class Image(NamedTuple):
    """What the checks read: the exported files, and the device a processor in the fabric is asked for."""

    verilog: str
    tcl: str
    xdc: str
    log: str
    test_verilog: str       # the last three are the test image's
    test_tcl: str
    test_log: str
    channels: int           # of the entity's Stream Output
    device: str
    committed: dict[str, Configuration]     # those in configs/, by name

    @property
    def switches(self) -> list[str]:
        """Those of the exported configuration."""
        return self.committed[CONFIG.stem].switches


def export_one(work: Path, entity: Path, kind: str) -> list[str]:
    """The files of the standard or the test image, and what its export printed."""
    switch = ["--test-image"] if kind == "test" else []
    done = subprocess.run([sys.executable, "milan_arm_image.py", "--entity-dir", str(entity), "--output-dir",
                           str(work / kind), "--port", str(PORT), *switch],
                          cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    if done.returncode:
        raise RuntimeError(f"the export of the {kind} image failed:\n{done.stdout}")
    files = [(work / f"{kind}/gateware/milan_arm.{suffix}").read_text(encoding="utf-8")
             for suffix in ("v", "tcl", "xdc")]
    return [*files, done.stdout]


def output_channels(entity: Path) -> int:
    """The channels of the entity's AAF Stream Output, from the format it advertises (IEEE 1722-2016 I.2.4.1)."""
    overlay = json.loads((entity / "aem_overlay.json").read_text(encoding="utf-8"))
    formats = [stream["formats"][0] for stream in overlay["stream_outputs"] if stream.get("kind", "aaf") == "aaf"]
    return int(str(formats[0]), 16) >> 22 & 0x3FF


def committed_configurations() -> dict[str, Configuration]:
    """Every configuration in configs/, in the split placement. Nothing is written to the checkout."""
    found = {}
    for path in sorted(CONFIG.parent.glob("*.yaml")):
        config = eb.with_placement(eb.load_config(str(path)), "split")
        found[path.stem] = Configuration(eb.emit_soc_argv(config),
                                         eb.emit_adp_shape_svh(config, eb.emit_aem_overlay(config)))
    return found


def export(work: Path) -> Image:
    """Both images' files, exported as a user does."""
    with entity_files(work) as entity, ThreadPoolExecutor() as pool:
        standard, test = pool.map(lambda kind: export_one(work, entity, kind), ("standard", "test"))
        channels = output_channels(entity)
    return Image(*standard, test[0], test[1], test[3], channels, Platform().device, committed_configurations())


def datapath_parameters(verilog: str) -> dict[str, int]:
    """The numbers among the parameters that the top level gives the datapath."""
    instance = re.findall(r"^milan_datapath #\((.*?)^\) ", verilog, re.MULTILINE | re.DOTALL)
    base = {"d": 10, "h": 16}
    return {name: int(digits, base[radix]) for name, radix, digits in
            re.findall(r"\.(\w+) +\(\d+'([dh])([0-9a-f]+)\)", instance[0])} if len(instance) == 1 else {}


def wanted_parameters(test_image: bool) -> dict[str, int]:
    """What the configuration says by the builder's own account, with what the image decides in its place."""
    stated = eb.datapath_params(eb.load_config(str(CONFIG)))
    tools = {name: values[test_image] for name, values in TOOLS.items()}
    wanted = {**stated, **OWN, **tools, **dict.fromkeys(CORRECTIONS)}
    return {name: value for name, value in wanted.items() if value is not None}


def parameters_right(verilog: str, test_image: bool) -> bool:
    """Whether the datapath has the wanted parameters, less those that A9 and A10 judge."""
    others = {"TALKER_WIRE_CHANS_P", "RXFILT_P", *CORRECTIONS}
    found, wanted = datapath_parameters(verilog), wanted_parameters(test_image)
    return ({name: value for name, value in found.items() if name not in others}
            == {name: value for name, value in wanted.items() if name not in others})


def small_design_asked(tcl: str) -> bool:
    """Whether the build has the two area directives, once each, and no other optimization before placement."""
    return all(tcl.count(f"\n{command}") == 1 for command in AREA_COMMANDS) and tcl.count("\nopt_design ") == 1


def nothing_foreign(verilog: str) -> bool:
    """Whether the datapath has no receive filter and no correction of another board."""
    found = datapath_parameters(verilog)
    return found.get("RXFILT_P") == 0 and not set(found) & set(CORRECTIONS)


def kind_told(log: str, tcl: str, switches: list[str], test_image: bool) -> bool:
    """Whether the export and Vivado's script both say which image it is, and the export what it leaves out."""
    line = "IMAGE: test, " if test_image else "IMAGE: standard, "
    dropped = [f"{name} {switches[switches.index(name) + 1]}" for name in
               ("--gptp-ingress-lat-ns", "--gptp-egress-lat-ns")]
    return (len(re.findall(f"^{line}", log, re.MULTILINE)) == 1
            and len(re.findall(f'^puts "{line}', tcl, re.MULTILINE)) == 1
            and f"not in this image: {', '.join(dropped)}; " in log)


def answer(config: Configuration) -> dict[str, Any] | str:
    """The datapath's options for this configuration, or what the image says when it refuses it."""
    with tempfile.TemporaryDirectory(prefix="config_") as name:
        work = Path(name)
        (work / "soc_params.json").write_text(json.dumps({"argv": config.switches}), encoding="utf-8")
        (work / milan_zynq_config.RTL_SHAPE.name).write_text(config.shape, encoding="utf-8")
        try:
            return milan_zynq_config.image_options(name, test_image=False)
        except (SystemExit, ValueError) as stop:
            return str(stop)


def judged(config: Configuration, named: str | None) -> bool:
    """Whether the image takes the configuration, or refuses it and names `named`."""
    said = answer(config)
    return isinstance(said, dict) if named is None else isinstance(said, str) and named in said


def changed(config: Configuration, out: tuple, put_in: tuple) -> Configuration:
    """The configuration with the switches `out` replaced by `put_in`."""
    switches = config.switches
    at = switches.index(out[0]) if out else len(switches)
    if tuple(switches[at:at + len(out)]) != out:
        raise RuntimeError(f"the configuration does not have {' '.join(out)}")
    return config._replace(switches=[*switches[:at], *put_in, *switches[at + len(out):]])


def refusals_right(config: Configuration) -> bool:
    """Whether the configuration is taken as it is, and with each change of REFUSALS refused."""
    return judged(config, None) and all(judged(changed(config, out, put_in), named) for out, put_in, named in REFUSALS)


def taken_right(config: Configuration) -> bool:
    """Whether each switch of TAKEN changes its option of the datapath to the value it has."""
    options = answer(changed(config, (), TAKEN_SWITCHES))
    if isinstance(options, str) or TAKEN_OPTIONS.keys() != set(milan_zynq_config.TAKEN):
        return False
    usual = milan_soc.datapath_options(milan_soc.argument_parser().parse_args([]))
    found, default = ({**each, **each["optional_blocks"]} for each in (options, usual))
    return all(found[option] == value != default[option] for option, value in TAKEN_OPTIONS.values())


def not_default(action: argparse.Action) -> tuple[str, ...]:
    """The switch with a value that is not its default, if it can have one, as words of a command line."""
    if action.nargs == 0:
        return (action.option_strings[0],)
    values = map(str, action.choices or (64, 96))
    return action.option_strings[0], next((value for value in values if value != str(action.default)), action.default)


def switch_right(config: Configuration, committed: dict[str, Configuration], action: argparse.Action) -> bool:
    """Whether a switch outside TAKEN and REQUIRED is left without an effect, or refused by its name."""
    said = answer(changed(config, (), not_default(action)))
    switch = "--" + action.dest.replace("_", "-")
    if action.dest in {*milan_zynq_config.DECIDED, *milan_zynq_config.UNCALIBRATED}:
        return said == answer(config)
    if action.dest in milan_zynq_config.OTHER_BOARD:
        return said == answer(config) and any(switch in other.switches for other in committed.values())
    return isinstance(said, str) and f"cannot honour {switch}" in said


def switches_right(config: Configuration, committed: dict[str, Configuration]) -> bool:
    """Whether the image takes, leaves or refuses each switch of the parser as A16 says."""
    parser = milan_soc.argument_parser()
    usual = parser.parse_args([])
    elsewhere = {"help", *milan_zynq_config.TAKEN, *milan_zynq_config.REQUIRED}     # taken_right and A13 judge these
    others = [action for action in parser._actions      # pylint: disable=protected-access
              if action.dest not in elsewhere and parser.parse_args(not_default(action)) != usual]
    return taken_right(config) and all(switch_right(config, committed, action) for action in others)


def committed_right(committed: dict[str, Configuration]) -> bool:
    """Whether each configuration in configs/ has the result that COMMITTED says."""
    return committed.keys() == COMMITTED.keys() and all(
        judged(config, COMMITTED[name]) for name, config in committed.items())


def tdm_clocked(verilog: str) -> bool:
    """Whether the datapath has one clock for the TDM bus, and it is the audio clock."""
    return re.findall(r"^\t\.clk_tdm_i +\((\w*)\),$", verilog, re.MULTILINE) == ["audio_clk"]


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
        "A7": parameters_right(image.verilog, False),
        "A8": parameters_right(image.test_verilog, True),
        "A9": all(datapath_parameters(verilog).get("TALKER_WIRE_CHANS_P") == image.channels
                  for verilog in (image.verilog, image.test_verilog)),
        "A10": nothing_foreign(image.verilog) and nothing_foreign(image.test_verilog),
        "A11": all(small_design_asked(tcl) for tcl in (image.tcl, image.test_tcl)),
        "A12": kind_told(image.log, image.tcl, image.switches, False)
               and kind_told(image.test_log, image.test_tcl, image.switches, True),
        "A13": refusals_right(image.committed[CONFIG.stem]),
        "A14": all(tdm_clocked(verilog) for verilog in (image.verilog, image.test_verilog)),
        "A15": committed_right(image.committed),
        "A16": switches_right(image.committed[CONFIG.stem], image.committed),
    }


def parameter_plants(good: Image) -> list[tuple]:
    """Defects of the datapath's parameters, as rows of self_test."""
    def row(name: str, what: str, part: str, parameter: str, planted: str) -> tuple:
        """The parameter's value as `planted`."""
        found = re.search(rf"\.{parameter} +\((\d+'[dh][0-9a-f]+)\)", getattr(good, part))
        old, new = (found[0], found[0].replace(found[1], planted)) if found else ("", "")
        return name, what, part, old, new

    return [
        row("A7", "the latency taps in the standard image", "verilog", "LTAP_P", "1'd1"),
        row("A7", "the datapath probes in the standard image", "verilog", "DPROBES_P", "1'd1"),
        row("A7", "the I2S player that the configuration leaves out", "verilog", "I2SPB_P", "1'd1"),
        row("A7", "another audio front end than the configuration's", "verilog", "AUDIO_IF_SLOTS_P", "1'd0"),
        row("A8", "the test image without the loopback lane", "test_verilog", "LOOPBACK_P", "1'd0"),
        row("A9", "a talker of two channels", "verilog", "TALKER_WIRE_CHANS_P", "2'd2"),
        row("A10", "the receive filter built", "verilog", "RXFILT_P", "1'd1"),
        ("A10", "another board's latency correction", "test_verilog", "\t.GPTP_PLANE_EN_P ",
         "\t.GPTP_INGRESS_LAT_NS_P (10'd656),\n\t.GPTP_PLANE_EN_P "),
    ]


def self_test(work: Path) -> bool:
    """Plant a defect for each check; each must fail its own check and no other."""
    good = export(work)
    interrupt = re.search(r"\.IRQF2P +\((.*?)\)", good.verilog)
    trigger = re.search(r"\.FCLKCLKTRIGN +\(4'd0\)", good.verilog)
    told = re.search(r"^assign \w+told_here = (\w+);$", good.verilog, re.MULTILINE)
    stage = re.search(rf"^    {told[1]} <= (\w+);$", good.verilog, re.MULTILINE) if told else None
    clock = re.search(r"^\t\.clk_tdm_i +\(audio_clk\),\n", good.verilog, re.MULTILINE)
    tdm_clock = clock[0] if clock else ""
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
        *parameter_plants(good),
        ("A11", "Vivado's default synthesis", "tcl", "synth_design -directive AreaOptimized_high",
         "synth_design -directive default"),
        ("A11", "equal drivers joined in the test image", "test_tcl", "\nplace_design ",
         "\nopt_design -merge_equivalent_drivers\nplace_design "),
        ("A12", "a test image that says it is the standard one", "test_log", "IMAGE: test, ", "IMAGE: standard, "),
        ("A12", "Vivado's log does not say which image it is", "tcl", 'puts "IMAGE: standard, ', '# "'),
        ("A12", "a correction left out in silence", "log", "--gptp-egress-lat-ns", ""),
        ("A14", "no clock for the TDM bus", "verilog", tdm_clock, ""),
        ("A14", "the TDM bus on the datapath's clock", "test_verilog", tdm_clock,
         tdm_clock.replace("audio_clk", "milan_clk")),
    )
    results = [caught(what, check(good._replace(**{part: replaced(getattr(good, part), old, new)})), {name})
               for name, what, part, old, new in plants]
    with patch.object(milan_soc, "refuse_fabric_cpu"):
        results.append(caught("the builder does not ask for the chip", check(good), {"A5"}))
    for rule, fails in (("refuse", {"A13", "A16"}), ("refuse_audio", {"A13", "A15"}), ("refuse_tdm_switches", {"A13"}),
                        ("refuse_master_without_tdm", {"A13"}), ("refuse_entity", {"A15"})):
        with patch.object(milan_zynq_config, rule):
            results.append(caught(f"a configuration taken in silence: no {rule}", check(good), fails))
    unseen = good._replace(committed={**good.committed, "endstation_new": good.committed[CONFIG.stem]})
    results.append(caught("a new configuration without a stated result", check(unseen), {"A15"}))
    for what, group, name in (("a taken switch ignored", "UNCALIBRATED", "num_streams"),
                              ("a foreign switch left to the other board", "OTHER_BOARD", "no_milan")):
        with patch.object(milan_zynq_config, group, (*getattr(milan_zynq_config, group), name)):
            results.append(caught(what, check(good), {"A16"}))
    return all(results)


if __name__ == "__main__":
    sys.exit(bench_main(lambda work: check(export(work)), self_test))
