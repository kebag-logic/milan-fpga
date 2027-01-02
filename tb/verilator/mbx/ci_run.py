#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Run the mailbox checks once and require their named execution records.

Without an option this is the whole bench, one `make run-all`. CI deals the same bench to several workers:
--list names its cases, and --shard INDEX/TOTAL runs those of one worker, each by its own make targets, and records
each in a receipt (scripts/ci_suite_pieces.py). ci_cases.json holds the records that each case must show.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys

from ci_ownership import OBLIGATIONS

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
INVENTORY = HERE / "ci_cases.json"
#: The cases and what make is asked for in each. A worker takes every TOTAL-th case in this order, so each of three has
#: one part of the register decode, by far the longest check. The planted defects stand with the builds that are
#: their positive controls.
CASES = {
    "decode-0": ("run-decode", "DECODE_PART=0/3"),
    "decode-1": ("run-decode", "DECODE_PART=1/3"),
    "decode-2": ("run-decode", "DECODE_PART=2/3"),
    "buses": ("run-wb", "run-axil", "mutants-quick"),
    "entries": ("run-entries",),
    "if2": ("run-if2",),
    "cosim": ("run-cosim",),
    "wrapper": ("run-wrap",),
    "mover": ("dma-mutants",),
}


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


def whole(inventory: dict[str, dict[str, int]]) -> Counter:
    """The records of the whole bench: those of all its cases."""
    return sum(map(Counter, inventory.values()), Counter())


def of_case(inventory: dict[str, dict[str, int]], case: str) -> Counter:
    """The records of one case, and none of any other case's."""
    return Counter({name: inventory[case].get(name, 0) for name in whole(inventory)})


def undealt(cases: dict[str, tuple[str, ...]], inventory: dict[str, dict[str, int]]) -> list[str]:
    """What keeps the cases from being the whole bench: their targets, their records or the decode's parts."""
    found = []
    if list(cases) != list(inventory):
        found.append("the cases and the inventory's are not the same")
    parts = [words[1:] for words in cases.values() if words[0] == "run-decode"]
    if parts != [(f"DECODE_PART={part}/{len(parts)}",) for part in range(len(parts))]:
        found.append("the parts of the decode are not each one once")
    others = [word for words in cases.values() if words[0] != "run-decode" for word in words]
    if sorted([*others, *(["run-decode"] if parts else [])]) != sorted(OBLIGATIONS):
        found.append("the cases do not run each of the bench's targets once")
    if any(not isinstance(count, int) or count < 1 for named in inventory.values() for count in named.values()):
        found.append("a record without a count")
    return found + [f"{case} has no record" for case, named in inventory.items() if not named]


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


def selftest_cases(inventory: dict[str, dict[str, int]]) -> None:
    """The cases are the whole bench, and a bench that lost or repeated a part of itself is refused."""
    if fault := undealt(CASES, inventory):
        raise ValueError("; ".join(fault))
    for case in CASES:
        fewer = {name: words for name, words in CASES.items() if name != case}
        rest = {name: named for name, named in inventory.items() if name != case}
        twice = {**CASES, "again": CASES[case]}
        if (not undealt(fewer, rest) or not undealt(CASES, rest) or not undealt(CASES, {**inventory, case: {}})
                or not undealt(twice, {**inventory, "again": inventory[case]})):
            raise ValueError(f"a bench without {case}, or with it twice, escaped")
        stranger = next(name for name in whole(inventory) if name not in inventory[case])
        shown = [name if name.startswith("[CASE]") else name + " detail"
                 for name, count in inventory[case].items() for _ in range(count)]
        if missing_records(shown, of_case(inventory, case)):
            raise ValueError(f"the complete record of {case} was refused")
        if not missing_records([*shown, stranger + ("" if stranger.startswith("[CASE]") else " detail")],
                               of_case(inventory, case)):
            raise ValueError(f"another case's record escaped in {case}")
    print(f"mailbox cases: {len(CASES)} cases are the whole bench; without one, with one twice, and with another's "
          "record each refused")


def make(words: tuple[str, ...], expected: Counter) -> tuple[int, str]:
    """One make for all the words, which so builds a shared prerequisite once: its status and its output. A run
    whose records are not the expected ones has failed."""
    lines = []
    with subprocess.Popen(["make", "--no-print-directory", *words], cwd=HERE,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as child:
        assert child.stdout is not None
        for line in child.stdout:
            print(line, end="", flush=True)
            lines.append(line)
        code = child.wait()
    faults = missing_records([line for line in lines
                              if line.lstrip().startswith(("[CASE]", "[PASS]", "[ok]", "== mbx "))], expected)
    for fault in faults:
        print(f"mailbox execution inventory: {fault}", file=sys.stderr)
    if not code and not faults:
        print(f"mailbox execution inventory: all {sum(expected.values())} named records present", flush=True)
    return code or int(bool(faults)), "".join(lines)


def run_cases(inventory: dict[str, dict[str, int]], shard: str | None, path: Path | None) -> int:
    """The cases of one worker, each with its records and its entry in the receipt."""
    sys.path.insert(0, str(ROOT / "scripts"))
    from ci_case_receipts import Receipt, partition     # only a CI leg needs it
    names = list(CASES)
    selected = partition(names, shard)
    receipt = Receipt(ROOT, "mbx", names, shard, path)
    failed = False
    for case in selected:
        print(f"======== mbx/{case} ========", flush=True)
        code, output = make(CASES[case], of_case(inventory, case))
        receipt.record(case, "failed" if code else "pass", code, output)
        failed |= code != 0
    receipt.finish()
    return int(failed)


def main() -> int:
    """Try the checkers on planted faults, then run the bench or one worker's cases, unless only asked to try."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument("--selftest", action="store_true", help="the planted faults only")
    parser.add_argument("--list", action="store_true", help="print the names of the cases, and run nothing")
    parser.add_argument("--shard", help="INDEX/TOTAL: the cases of one CI worker")
    parser.add_argument("--receipt", type=Path, help="where the executed cases are recorded")
    args = parser.parse_args()
    if args.receipt and not args.shard:
        parser.error("--receipt needs --shard")
    if args.list:
        print(json.dumps(list(CASES)))
        return 0
    inventory = json.loads(INVENTORY.read_text(encoding="utf-8"))
    subprocess.run([sys.executable, str(HERE / "ci_ownership.py"), "--selftest"], check=True)
    selftest_cases(inventory)
    selftest(whole(inventory))
    if args.selftest:
        return 0
    if args.shard:
        return run_cases(inventory, args.shard, args.receipt)
    return make(("run-all",), whole(inventory))[0]


if __name__ == "__main__":
    sys.exit(main())
