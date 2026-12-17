#!/usr/bin/env python3
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Verify, inside the CI tools image, the tools a job uses. It installs and downloads nothing.

A container job runs this in place of the steps that used to install its tools. The image must hold the
source lock of this checkout byte for byte, so a lock changed without a rebuilt image fails every job.
Each named tool must then report its locked version, and a version the workflow pins for that tool in its
environment must be the locked one.

    python3 ci/image/verify_tools.py TOOL...
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from smoke import release_versions


INSTALLED = Path("/opt/ci-image/sources.lock.json")
LOCK = Path(__file__).with_name("sources.lock.json")
#: The version a workflow pins in its own environment, for each tool that has one.
WORKFLOW_PINS = {"verilator": "VERILATOR_VERSION", "yosys": "YOSYS_VERSION", "tsn-gen": "TSN_GEN_REV"}
#: Files that record which source revision the image built.
REVISIONS = {"yosys": ("abc", Path("/opt/yosys/ABC_REV")), "tsn-gen": ("tsn-gen", Path("/opt/tsn-gen/SOURCE_REV"))}
ORACLE = Path("/opt/tsn-gen/build/traffic-gen/packet_gen")
#: LiteX's own statement of the CPU source revision it generates from.
CPU_PIN = re.compile(r'git_setup\(\s*"VexiiRiscv"[^\n]+"([0-9a-f]{40})"')


def output(argv: list[str]) -> str:
    """A version command's whole output; a nonzero exit is a failure."""
    return subprocess.run(argv, check=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout


def python_version() -> str:
    """The version of the interpreter `python3` runs, which must be this one."""
    return output(["python3", "-c", "import platform; print(platform.python_version())"]).strip()


def canonical(name: str) -> str:
    """Compare package names as pip does: case-folded, with runs of `-`, `_` and `.` equal."""
    return re.sub(r"[-_.]+", "-", name).lower()


def cpu_source_revision() -> str:
    """The VexiiRiscv revision the installed LiteX pins, with that source present where LiteX looks for it."""
    import litex
    from pythondata_cpu_vexiiriscv import data_location

    core = Path(litex.__file__).parent / "soc/cores/cpu/vexiiriscv/core.py"
    pin = CPU_PIN.search(core.read_text())
    if pin is None:
        raise ValueError(f"{core} pins no VexiiRiscv revision")
    tree = Path(data_location) / "ext/VexiiRiscv"
    for name in ("build.sbt", "ext/SpinalHDL/build.sbt"):
        if not (tree / name).is_file():
            raise ValueError(f"{tree / name} is absent")
    return pin[1]


def reported(tool: str, pins: dict) -> tuple[str, str]:
    """One tool's locked version and the version the image reports for it."""
    packages = {row["tool"]: row["version"] for row in pins["packages"]}
    sources = {canonical(row["tool"]): row for row in pins["sources"]}
    if tool == "python":
        return packages["python3.12"].split("-")[0], python_version()
    if tool in packages:
        return packages[tool], output(["dpkg-query", "-W", "-f=${Version}", tool])
    source = sources.get(canonical(tool))
    if source is None:
        raise ValueError(f"{tool} is not in the image's source lock")
    locked = source["version"]
    releases = release_versions(pins)
    if tool in releases:
        argv, expected = releases[tool]
        printed = output(argv)
        return locked, locked if expected in printed else printed.strip()
    if tool == "tsn-gen":
        output([str(ORACLE), "--version"])
        return locked, REVISIONS[tool][1].read_text().strip()
    if tool == "VexiiRiscv":
        return locked, cpu_source_revision()
    # A package built from a pinned Git revision reports its release; the equal source locks bind its revision.
    version = importlib.metadata.version(tool)
    return (locked, version) if source.get("kind") == "python" else (locked, locked)


def check(tool: str, pins: dict, environment: dict[str, str]) -> str:
    """Compare one tool with the lock, its recorded source revision and the workflow's own pin."""
    locked, version = reported(tool, pins)
    if version != locked:
        raise ValueError(f"{tool} is {version!r}, not the locked {locked!r}")
    if tool in REVISIONS:
        parent, path = REVISIONS[tool]
        revision = next(row["version"] for row in pins["sources"] if row["tool"] == parent)
        if path.read_text().strip() != revision:
            raise ValueError(f"{path} does not hold the locked {parent} revision {revision}")
    pin = environment.get(WORKFLOW_PINS.get(tool, ""))
    if pin is not None and pin != locked:
        raise ValueError(f"the workflow pins {tool} {pin}, not the locked {locked}")
    return locked


def main() -> int:
    """Verify the source lock, then every named tool; the first difference fails the job."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tools", nargs="+", metavar="TOOL")
    args = parser.parse_args()
    try:
        if not INSTALLED.is_file():
            raise ValueError("this job does not run in the CI tools image")
        if INSTALLED.read_bytes() != LOCK.read_bytes():
            raise ValueError("the image was built from another source lock: rebuild and publish it (CI_IMAGE.md)")
        pins = json.loads(LOCK.read_text())
        for tool in args.tools:
            print(f"{tool} {check(tool, pins, dict(os.environ))}")
    except (OSError, ValueError, importlib.metadata.PackageNotFoundError, subprocess.CalledProcessError) as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
