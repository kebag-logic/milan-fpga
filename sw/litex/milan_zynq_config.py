# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""What an image for the Zynq-7020 test board takes from the end-station configuration.

The builder writes the configuration as switches of milan_soc.py (soc_params.json). This file reads them with that
script's own parser, so a switch means the same on every board. There is no configuration of this board's own yet, so
each switch falls in one of these groups:

  taken      the datapath's shape and blocks: TAKEN
  left       the processor, the memory and the pins of the configuration's own board: OTHER_BOARD
  decided    what this board's images decide for themselves: the measuring tools, by --test-image, and the receive
             filter, which no image has
  dropped    the gPTP latency corrections: they are measured on the other board's PHY

Any other switch stops the build, by its name. So does a configuration whose entity is not the one that the RTL has.
"""

import argparse
import json
from pathlib import Path
from typing import Any

from milan_soc import (AUDIO_IF_SLOTS, REPO_ROOT, argument_parser, audio_tdm_clock_hz, datapath_options,
                       refuse_master_without_tdm, refuse_tdm_switches)

TAKEN = ("num_streams", "audio_interface", "audio_interface_master", "audio_interface_render", "audio_fs_hz",
         "audio_word_bits", "talker_wire_chans", "input_loopback_lane", "no_i2s_playback", "no_render_lpf")
OTHER_BOARD = ("board", "sys_clk_freq", "gtx_tx_invert", "floorplan", "eth_port", "cpu", "software_profile", "xlen",
               "full", "with_spiflash", "flashboot", "timing_opt", "l2_bytes", "uart_baudrate", "cpu_count",
               "ctrl_firmware")
DECIDED = ("no_latency_taps", "no_datapath_probes", "loopback_lane", "no_rx_mac_filter")
UNCALIBRATED = ("gptp_ingress_lat_ns", "gptp_egress_lat_ns")
#: The switches with one value that these images can build.
REQUIRED = {"milan_clk_freq": 50e6, "fabric_gptp": True, "ctrl_mailbox": True}
#: The entity's shape: how many streams, maps and names it has. The RTL includes this file.
SHAPE = "gen/adp_shape_defaults.svh"
RTL_SHAPE = REPO_ROOT / "hdl/common" / SHAPE


def add_test_image_switch(parser: argparse.ArgumentParser) -> None:
    """Add --test-image, the one switch for the measuring tools."""
    parser.add_argument("--test-image", action="store_true",
                        help="build the measuring tools too: latency taps, datapath probes and the loopback lane")


def read_switches(entity_dir: str) -> dict[str, Any]:
    """The switches the builder wrote for the configuration, less those at their default."""
    parser = argument_parser()
    args = parser.parse_args(json.loads((Path(entity_dir) / "soc_params.json").read_text(encoding="utf-8"))["argv"])
    return {name: value for name, value in vars(args).items() if value != parser.get_default(name)}


def spelled(name: str, value: Any) -> str:
    """A switch as it is written on the command line."""
    switch = "--" + name.replace("_", "-")
    return switch if value is True else f"{switch} {value}"


def refuse(switches: dict[str, Any]) -> None:
    """Stop the build, by name, at a switch that these images cannot honour."""
    for name, value in REQUIRED.items():
        if switches.get(name) != value:
            raise SystemExit(f"the Zynq-7020 image cannot honour a configuration without {spelled(name, value)}")
    known = {*TAKEN, *OTHER_BOARD, *DECIDED, *UNCALIBRATED, *REQUIRED}
    unknown = [spelled(name, value) for name, value in switches.items() if name not in known]
    if unknown:
        raise SystemExit(f"the Zynq-7020 image cannot honour {', '.join(unknown)}")


def refuse_audio(args: argparse.Namespace) -> None:
    """Stop the build at a TDM bus that this board's clocks cannot run, and at a switch that needs a TDM bus."""
    slots = AUDIO_IF_SLOTS[args.audio_interface]
    refuse_tdm_switches(args)
    refuse_master_without_tdm(args.audio_interface_master, slots)
    if not slots:
        return
    if not args.audio_interface_master:
        raise SystemExit("the Zynq-7020 image cannot honour --audio-interface without --audio-interface-master: "
                         "no pin brings it a bus clock")
    clock = audio_tdm_clock_hz(True, slots, args.audio_word_bits, args.audio_fs_hz)
    if clock is not None:
        raise SystemExit(f"the Zynq-7020 image cannot honour --audio-interface {args.audio_interface} at "
                         f"{args.audio_fs_hz} Hz: that bus needs a clock of {clock} Hz of its own")


def shape_statements(header: Path) -> list[str]:
    """The lines of a shape file, less the comments, which name the configuration."""
    return [line for line in header.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("//")]


def refuse_entity(entity_dir: str) -> None:
    """Stop the build when the RTL would get the entity shape of another configuration.

    For a configuration outside configs/ the builder's output has the file to include. For one in configs/ it has
    not, and the RTL includes the one in hdl/.
    """
    output = Path(entity_dir)
    included = output / SHAPE if (output / SHAPE).exists() else RTL_SHAPE
    if shape_statements(included) != shape_statements(output / included.name):
        raise SystemExit(f"the Zynq-7020 image cannot honour the entity of {output.name}: {included} is another "
                         "configuration's. A configuration outside configs/ brings its own")


def image_options(entity_dir: str, test_image: bool) -> dict[str, Any]:
    """The datapath's options, as MilanNIC takes them, for the standard or the test image."""
    switches = read_switches(entity_dir)
    refuse(switches)
    decided = {"no_latency_taps": not test_image, "no_datapath_probes": not test_image, "loopback_lane": test_image,
               "no_rx_mac_filter": True}
    defaults = vars(argument_parser().parse_args([]))
    dropped = {name: defaults[name] for name in UNCALIBRATED}
    args = argparse.Namespace(**{**defaults, **switches, **decided, **dropped})
    refuse_audio(args)
    refuse_entity(entity_dir)
    return datapath_options(args)


def image_kind(test_image: bool) -> str:
    """The line by which a build's log says which image it is."""
    return ("IMAGE: test, with latency taps, datapath probes and the loopback lane" if test_image
            else "IMAGE: standard, without measuring tools")


def dropped_corrections(entity_dir: str) -> str:
    """The line by which a build says which gPTP corrections of the configuration it leaves out."""
    switches = read_switches(entity_dir)
    found = [spelled(name, switches[name]) for name in UNCALIBRATED if name in switches]
    return f"not in this image: {', '.join(found) or 'no correction'}; its gPTP latencies are not calibrated"
