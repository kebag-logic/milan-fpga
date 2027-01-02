#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""What the Zynq-7020 image receives without the receive filter, and what its measuring-tool registers read.

The datapath is built with the parameters that the exported image gives it, three times: as the standard image, as the
standard image with the receive filter put back, and as the test image. Each gets the boot values of the control
firmware and the same frames: to the station, flooded, broadcast and multicast, good and with a wrong FCS.

  F1  with the filter at its boot value every frame arrives, whole, in order and with its error mark
  F2  the standard image, without the filter, receives exactly the same
  F3  so does the test image
  T1  every register of the latency taps and the datapath probes reads 0 in the standard image
  T2  in the test image the taps do not all read 0, and neither do the probes, so a host can tell the two images apart

--self-test plants a defect for each check. Exit 0 when every check holds, 1 when one fails, 2 when nothing was judged.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "sw/litex"))
# pylint: disable=wrong-import-position
from bench_verdicts import caught, replaced  # noqa: E402
from boot_policy import fabric_constants  # noqa: E402
from entity_files import entity_files  # noqa: E402

EXPORT = ROOT / "tb/verilator/ctrl_arm_window/arm_soc.py"
DATAPATH = ROOT / "hdl/milan/milan_datapath.sv"
#: The boot values that the bench writes, in the order of its arguments.
BOOT = ("MILAN_STATION_MAC_LO", "MILAN_STATION_MAC_HI", "MILAN_TCAM_CTRL_BOOT", "MILAN_MAC_CTRL_SET")
LIMIT_S = 900
#: The measuring tools' registers, in the order of their addresses: 0x874 to 0x8B0, then 0x8B4 to 0x8C4.
TAPS, PROBES = 16, 5


class Build(NamedTuple):
    """One build of the datapath: which image, the parameters changed, and the edit of its source."""

    test_image: bool = False
    change: dict[str, int] = {}
    edit: tuple[str, str] | None = None


class Plant(NamedTuple):
    """One defect: the checks that must fail, the build whose place it takes, and what it is run from."""

    fails: set[str]
    place: str
    build: str                      # a name of BUILDS
    boot: dict[str, int] = {}       # boot values that are the defect


BUILDS = {
    "standard": Build(),
    "filtered": Build(change={"RXFILT_P": 1}),
    "test": Build(test_image=True),
}
PLANTED_BUILDS = {
    "probes-only": Build(change={"DPROBES_P": 1}),
    "taps-only": Build(test_image=True, change={"DPROBES_P": 0}),
    "no-multicast": Build(edit=(
        "assign rx_axis_fabric.tvalid       = rx_axis_from_mac.tvalid;",
        "assign rx_axis_fabric.tvalid       = rx_axis_from_mac.tvalid & ~rx_axis_from_mac.tdata[0];")),
    "no-error-mark": Build(test_image=True, edit=(
        "assign rx_axis_fabric.tuser        = rx_axis_from_mac.tuser;",
        "assign rx_axis_fabric.tuser        = 1'b0;")),
}
PLANTS = {
    "the filter at a boot value that rejects": Plant(
        {"F1", "F2", "F3"}, "filtered", "filtered", {"MILAN_TCAM_CTRL_BOOT": 0}),
    "multicast lost where the filter was": Plant({"F2"}, "standard", "no-multicast"),
    "the error mark lost where the filter was": Plant({"F3"}, "test", "no-error-mark"),
    "the datapath probes in the standard image": Plant({"T1"}, "standard", "probes-only"),
    "the latency taps in the standard image": Plant({"T1"}, "standard", "taps-only"),
    "no datapath probe in the test image": Plant({"T2"}, "test", "taps-only"),
    "no latency tap in the test image": Plant({"T2"}, "test", "probes-only"),
}


def step(argv: list[str], log: Path, cwd: Path) -> str:
    """Run one step with its output in `log`; a step that fails has judged nothing."""
    with log.open("w", encoding="utf-8") as sink:
        done = subprocess.run(argv, cwd=cwd, stdout=sink, stderr=subprocess.STDOUT, timeout=LIMIT_S, check=False)
    text = log.read_text(encoding="utf-8", errors="replace")
    if done.returncode:
        raise RuntimeError(f"{Path(argv[0]).name} ended with {done.returncode}, see {log}:\n{text[-2000:]}")
    return text


def export(out: Path, entity: Path, test_image: bool) -> None:
    """The image's top level, dut.v, and its list of sources."""
    out.mkdir(parents=True)
    kind = ["--test-image"] if test_image else []
    step([sys.executable, str(EXPORT), "image", "--entity-dir", str(entity), "--output-dir", str(out), *kind],
         out / "export.log", ROOT)


def parameters(top: str, change: dict[str, int]) -> list[str]:
    """Verilator's options for the datapath's parameters in the image's top level, with `change` made."""
    instance = re.findall(r"^milan_datapath #\((.*?)^\) ", top, re.MULTILINE | re.DOTALL)
    if len(instance) != 1:
        raise RuntimeError("the image has no single datapath")
    found = dict(re.findall(r"\.(\w+) +\((\d+'[dh][0-9a-f]+|\"[^\"]*\")\)", instance[0]))
    return [f"-G{name}={value}" for name, value in {**found, **change}.items()]


def verilate(out: Path, image: Path, build: Build, cpus: int) -> None:
    """Build the bench in `out`, with the datapath as the image in `image` has it."""
    out.mkdir()
    sources = (image / "sources.f").read_text(encoding="utf-8")
    if build.edit:
        (out / DATAPATH.name).write_text(replaced(DATAPATH.read_text(encoding="utf-8"), *build.edit), encoding="utf-8")
        sources = replaced(sources, str(DATAPATH), str(out / DATAPATH.name))
    (out / "sources.f").write_text(sources, encoding="utf-8")
    top = (image / "dut.v").read_text(encoding="utf-8")
    # the design's own lint is another gate's work (scripts/lint_rtl.py); an $error still ends the build. The run is
    # short and the compiler slow, so the compiler does not optimize.
    step(["verilator", "--cc", "--exe", "--build", "-j", str(cpus), "--top-module", "milan_datapath", "-Wno-fatal",
          "-Wno-lint", "-Wno-style", "-Werror-USERERROR", "--Mdir", "obj", "-CFLAGS", "-std=c++17",
          "-MAKEFLAGS", "OPT_FAST=-O0 OPT_SLOW=-O0 OPT_GLOBAL=-O0", *parameters(top, build.change),
          str(HERE / "probes.vlt"), "-f", "sources.f", str(HERE / "sim_main.cpp")], out / "build.log", out)


def simulate(out: Path, label: str, boot: dict[str, int]) -> str:
    """Run the bench built in `out` with these boot values: what it printed."""
    log = out / f"{label}.log"
    printed = step([str(out / "obj/Vmilan_datapath"), *(hex(boot[name]) for name in BOOT)], log, out)
    if not printed.endswith("END\n"):
        raise RuntimeError(f"the bench did not come to its end, see {log}")
    return printed


def arrived(printed: str) -> list[str]:
    """The frames that arrived, in order."""
    return re.findall(r"^FRAME (.*)$", printed, re.MULTILINE)


def all_arrived(printed: str, station: bytes) -> bool:
    """Whether as many frames arrived as were sent, with every kind of address and the error marks among them."""
    frames = arrived(printed)
    sent = int(re.findall(r"^SENT (\d+)$", printed, re.MULTILINE)[0])
    marks = {frame.split()[0] for frame in frames}
    kinds = {frame.split()[1][:12] for frame in frames}
    return (len(frames) == sent > 0 and marks == {"good", "bad"}
            and {station.hex(), "ffffffffffff", "0180c200000e", "021122334455"} <= kinds)


def tool_words(printed: str) -> list[int]:
    """What the registers of the measuring tools read."""
    return [int(word, 16) for word in re.findall(r"^TOOL \w+ (\w+)$", printed, re.MULTILINE)]


def check(printed: dict[str, str], station: bytes) -> dict[str, bool]:
    """The verdict of each check."""
    filtered = arrived(printed["filtered"])
    standard, test = tool_words(printed["standard"]), tool_words(printed["test"])
    return {
        "F1": all_arrived(printed["filtered"], station),
        "F2": arrived(printed["standard"]) == filtered,
        "F3": arrived(printed["test"]) == filtered,
        "T1": len(standard) == TAPS + PROBES and not any(standard),
        "T2": len(test) == TAPS + PROBES and any(test[:TAPS]) and any(test[TAPS:]),
    }


def boot_values(entity: Path) -> dict[str, int]:
    """The control firmware's boot values for the configuration."""
    overlay, lwsrp = (json.loads((entity / name).read_text(encoding="utf-8"))
                      for name in ("aem_overlay.json", "lwsrp_table.json"))
    return fabric_constants(overlay, lwsrp)


def judge(work: Path, entity: Path, self_test: bool, jobs: int) -> bool:
    """Build and run what is asked for and print the verdicts: whether all is as it must be."""
    boot = boot_values(entity)
    station = b"".join(boot[name].to_bytes(4, "little") for name in BOOT[:2])[:6]
    builds = {**BUILDS, **(PLANTED_BUILDS if self_test else {})}
    cpus = max(1, len(os.sched_getaffinity(0)) // jobs)
    with ThreadPoolExecutor(jobs) as pool:
        list(pool.map(lambda test: export(work / f"image-{test}", entity, test), (False, True)))
        list(pool.map(lambda row: verilate(work / row[0], work / f"image-{row[1].test_image}", row[1], cpus),
                      builds.items()))
    printed = {name: simulate(work / name, "run", boot) for name in BUILDS}
    verdicts = check(printed, station)
    for name, held in verdicts.items():
        print(f"[{'PASS' if held else 'FAIL'}] {name}")
    good = all(verdicts.values())
    for name, plant in PLANTS.items() if self_test else ():
        planted = simulate(work / plant.build, "planted", {**boot, **plant.boot})
        good &= caught(name, check({**printed, plant.place: planted}, station), plant.fails)
    return good


def main() -> int:
    """Run the three builds, and with --self-test the planted defects."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", maxsplit=1)[0])
    parser.add_argument("--build-dir", required=True, type=Path)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--jobs", type=int, default=3, help="simulations at once")
    args = parser.parse_args()
    args.build_dir.mkdir(parents=True, exist_ok=True)
    try:
        with (tempfile.TemporaryDirectory(prefix="zynq_rx_", dir=args.build_dir.resolve()) as scratch,
              entity_files(Path(scratch)) as entity):
            good = judge(Path(scratch), entity, args.self_test, args.jobs)
    except (RuntimeError, subprocess.TimeoutExpired) as problem:
        print(f"zynq_image_rx: nothing judged: {problem}", file=sys.stderr)
        return 2
    print(f"zynq_image_rx{' self-test' if args.self_test else ''}: {'PASS' if good else 'FAIL'}")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
