# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Build and run a Verilator bench, read its verdicts, and judge a planted defect by them.

A harness prints one line for each of its checks, `NAME PASS` or `NAME FAIL`,
and exits with 0 when all pass, else with 1. A harness that ends in any other
way has judged nothing: it must not count as a caught defect.
"""

import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterable
from pathlib import Path


def simulate(work: Path, sources: dict[str, str], checks: Iterable[str]) -> tuple[dict[str, bool], list[str]]:
    """Build the module `bench` from `sources`, {file name: text}, in the folder `work`; run it by `run_harness`."""
    work.mkdir(parents=True, exist_ok=True)
    for name, text in sources.items():
        (work / name).write_text(text, encoding="utf-8")
    build = subprocess.run(["verilator", "--cc", "--exe", "--build", "--no-timing", "-Wno-fatal", "-O3", "-j", "4",
                            "--top-module", "bench", *sources],
                           cwd=work, capture_output=True, text=True, check=False)
    if build.returncode:
        raise RuntimeError(f"verilator refused the bench:\n{build.stdout}{build.stderr}")
    return run_harness(work / "obj_dir/Vbench", checks)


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


def replaced(text: str, old: str, new: str) -> str:
    """`text` with every `old` as `new`; a plant that matches nothing is an error."""
    if old not in text:
        raise RuntimeError(f"nothing to plant: {old!r}")
    return text.replace(old, new)


def bench_main(check: Callable[[Path], dict[str, bool]], self_test: Callable[[Path], bool]) -> int:
    """Run the checks, or with --self-test the planted defects, in a scratch folder: the exit code."""
    with tempfile.TemporaryDirectory(prefix="bench_") as name:
        if "--self-test" in sys.argv[1:]:
            return 0 if self_test(Path(name)) else 1
        verdicts = check(Path(name))
    for title, held in verdicts.items():
        print(f"[{'PASS' if held else 'FAIL'}] {title}")
    passed = all(verdicts.values())
    print(f"RESULT: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 1
