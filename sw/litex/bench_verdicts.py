# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Read the verdicts of a Verilator bench, and judge a planted defect by them.

A harness prints one line for each of its checks, `NAME PASS` or `NAME FAIL`,
and exits with 0 when all pass, else with 1. A harness that ends in any other
way has judged nothing: it must not count as a caught defect.
"""

import subprocess
from collections.abc import Iterable
from pathlib import Path


def run_harness(program: Path, checks: Iterable[str]) -> tuple[dict[str, bool], list[str]]:
    """Run `program`: whether each of `checks` passed, and every line it printed.

    An incomplete or contradictory run is an error.
    """
    run = subprocess.run([str(program)], capture_output=True, text=True, check=False)
    lines = run.stdout.splitlines()
    printed = [line.split() for line in lines if line.endswith((" PASS", " FAIL"))]
    verdicts = {name: verdict == "PASS" for name, verdict in printed}
    complete = sorted(name for name, _ in printed) == sorted(checks)
    if not complete or run.returncode != (0 if all(verdicts.values()) else 1):
        raise RuntimeError(
            f"{program.name} judged nothing: exit code {run.returncode}, output:\n{run.stdout}{run.stderr}")
    return verdicts, lines


def caught(what: str, verdicts: dict[str, bool], expected: set[str]) -> bool:
    """Whether a planted defect failed the checks it must fail, and no other one."""
    failed = {name for name, passed in verdicts.items() if not passed}
    ok = bool(expected) and failed == expected
    print(f"[{'PASS' if ok else 'FAIL'}] planted: {what}: failed {sorted(failed)}, expected {sorted(expected)}")
    return ok
