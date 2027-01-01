#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Run the mailbox checks once and require their named execution records."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
INVENTORY = HERE / "ci_cases.json"


def records(lines: list[str], expected: Counter) -> Counter:
    """Keep exact record prefixes; unrelated compiler output is not evidence."""
    found = Counter()
    for line in lines:
        line = line.strip()
        for prefix in expected:
            exact = prefix.startswith("[CASE]")
            matches = line == prefix or (not exact and line.startswith(
                prefix if prefix.endswith(" ") else prefix + " "))
            if matches:
                found[prefix] += 1
                break
    return found


def missing_records(lines: list[str], expected: Counter) -> list[str]:
    """A missing or repeated case fails independently of the subprocess status."""
    found = records(lines, expected)
    return [f"{name}: expected {count}, observed {found[name]}"
            for name, count in expected.items() if found[name] != count]


def selftest(expected: Counter) -> None:
    """Every required record is removed once; duplicates must also be refused."""
    examples = {name: name if name.startswith("[CASE]") else name + " detail" for name in expected}
    complete = [examples[name] for name, count in expected.items() for _ in range(count)]
    if not expected or missing_records(complete, expected):
        raise ValueError("the complete control failed")
    for name in expected:
        absent = complete.copy()
        absent.remove(examples[name])
        if not missing_records(absent, expected):
            raise ValueError(f"missing record escaped: {name}")
        if not missing_records([*complete, examples[name]], expected):
            raise ValueError(f"repeated record escaped: {name}")
        if name.startswith("[CASE]") and not missing_records([*absent, name + " renamed"], expected):
            raise ValueError(f"renamed case escaped: {name}")
    print(f"mailbox execution inventory: {len(expected)} missing and repeated controls refused")


def run(expected: Counter) -> int:
    """Make owns dependency deduplication; one child runs every selected target."""
    lines = []
    with subprocess.Popen(["make", "--no-print-directory", "run-all"], cwd=HERE,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as child:
        assert child.stdout is not None
        for line in child.stdout:
            print(line, end="", flush=True)
            if line.lstrip().startswith(("[CASE]", "[PASS]", "[ok]", "== mbx ")):
                lines.append(line)
        code = child.wait()
    faults = missing_records(lines, expected)
    for fault in faults:
        print(f"mailbox execution inventory: {fault}", file=sys.stderr)
    if code or faults:
        return 1
    print(f"mailbox execution inventory: all {sum(expected.values())} named records present")
    return 0


def main() -> int:
    """Try both checkers on planted faults, then run the bench unless only --selftest was asked for."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()
    expected = Counter(json.loads(INVENTORY.read_text(encoding="utf-8")))
    if not expected or any(not isinstance(n, int) or n < 1 for n in expected.values()):
        raise ValueError("empty or invalid execution inventory")
    subprocess.run([sys.executable, str(HERE / "ci_ownership.py"), "--selftest"], check=True)
    selftest(expected)
    return 0 if args.selftest else run(expected)


if __name__ == "__main__":
    sys.exit(main())
