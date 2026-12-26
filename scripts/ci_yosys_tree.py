#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Refuse an incomplete or foreign pinned Yosys tree before it is published and before it is used.

A cache hit skips the build, so nothing else shows that the restored tree is whole. Every program is called by its
path under the tree, never through PATH, where a runner may hold another Yosys of the same version. The generator
puts this check after each build and each restore (ci_gate_workflows.require_one_tool_key).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

TREE = Path("/opt/yosys")
PROGRAMS = ("yosys", "yosys-abc")
SHARED = ("simcells.v", "simlib.v", "techmap.v")


def answer(command: list[str]) -> tuple[str, str | None]:
    """A program's output and, when it cannot run or fails, why."""
    try:
        ran = subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "", str(exc)
    return ran.stdout, None if ran.returncode == 0 else f"exit status {ran.returncode}: {ran.stderr.strip()[-200:]}"


def problems(tree: Path, version: str, commit: str) -> list[str]:
    """Everything that keeps `tree` from being the pinned build, empty when it is."""
    found = []
    for name in PROGRAMS:
        program = tree / "bin" / name
        if not program.is_file() or not program.stat().st_size or not os.access(program, os.X_OK):
            found.append(f"{program} is missing, empty or not executable")
    found += [f"{path} is missing or empty" for path in (tree / "share/yosys" / name for name in SHARED)
              if not path.is_file() or not path.stat().st_size]
    revision = tree / "ABC_REV"
    if not revision.is_file() or not re.fullmatch(r"[0-9a-f]{40}\n?", revision.read_text(errors="replace")):
        found.append(f"{revision} does not record one commit")
    if found:
        return found
    yosys, abc = (str(tree / "bin" / name) for name in PROGRAMS)
    text, failure = answer([yosys, "-V"])
    match = re.match(r"Yosys (\S+) \(git sha1 ([0-9a-f]{7,40}),", text)
    if failure or not match or match[1] != version.removeprefix("v") or not commit.startswith(match[2]):
        found.append(f"{yosys} is not {version} at {commit}: {failure or text.strip() or 'no version'}")
    text, failure = answer([abc, "-c", "version"])
    if failure or "ABC" not in text.replace("ABC command line", ""):
        found.append(f"{abc} does not answer: {failure or text.strip() or 'no version'}")
    # Yosys finds its share data beside its own binary, so this reads the tree's copy.
    _, failure = answer([yosys, "-q", "-p", "read_verilog -lib +/simcells.v"])
    if failure:
        found.append(f"{yosys} cannot read its share data: {failure}")
    return found


def main() -> int:
    """Check one tree against the workflow's pin."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--tree", type=Path, default=TREE)
    args = parser.parse_args()
    if not re.fullmatch(r"v[0-9.]+", args.version) or not re.fullmatch(r"[0-9a-f]{40}", args.commit):
        parser.error("the pin is a release tag and a full commit")
    found = problems(args.tree, args.version, args.commit)
    for problem in found:
        print("pinned Yosys: " + problem, file=sys.stderr)
    if not found:
        print(f"pinned Yosys: {args.tree} is {args.version} at {args.commit}, whole")
    return int(bool(found))


if __name__ == "__main__":
    raise SystemExit(main())
