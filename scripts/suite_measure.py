#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Measure the hosted Verilator workers' logs, and print and check the rows of suite_durations.py.

scripts/suite_shards.py runs both, as --measure and in its self-test.
"""

import ast
import math
import re
import statistics
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple


#: A row of the duration table, and the sources a figure may have (suite_durations.py's docstring).
TABLE_ROW_RE = re.compile(r'    "(\w+)": (\d+),(?:  # (.*))?')
SOURCE_RE = re.compile(r"median of [1-9]\d* runs?, \d{4}-\d\d-\d\d(?: to \d{4}-\d\d-\d\d)?"
                       r"|(?:one hosted run|serial, before its legs|local|provisional)(?:: .+)?")


def source_problems(table: str) -> list[str]:
    """Rows of suite_durations.py whose figure does not name its source: each entry of its dictionaries, by syntax, must
    stand alone on a line in the form of a row, so one written another way is named and not passed over."""
    lines, problems = table.splitlines(), []
    entries = [(key or node, getattr(key, "value", None)) for node in ast.walk(ast.parse(table))
               if isinstance(node, ast.Dict) for key in node.keys]
    for where, name in entries:
        row = TABLE_ROW_RE.fullmatch(lines[where.lineno - 1])
        if row is None or row[1] != name or not SOURCE_RE.fullmatch(row[3] or ""):
            problems.append(f"line {where.lineno}, {name or 'a row'}: its figure names no source")
    return problems


class LogTimes(NamedTuple):
    """One hosted worker log, measured."""
    day: str
    index: int
    total: int
    seconds: dict[str, int]
    overhead: int | None


LOG_LINE_RE = re.compile(r"^[^\t]*\t[^\t]*\t\ufeff?"
                         r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?Z (.*)$")
SHARD_LINE_RE = re.compile(r"shard: (\d+)/(\d+) +selected suites: (\d+)")
#: run_all_suites.sh prints this and then, with nothing between, the shard line and the first suite's start.
NO_PREFLIGHT_NOTE = "preflight: not run here; "
RESULT_LINE_RE = re.compile(r"(PASS|FAIL|TIMEOUT) +(\S+).*")
TICKS_PER_SECOND = 10_000_000


def log_ticks(stamp: str, fraction: str | None) -> int:
    """A log timestamp in exact 100 ns ticks, so no window rounds twice."""
    whole = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S")
    seconds = int(whole.replace(tzinfo=timezone.utc).timestamp())
    return seconds * TICKS_PER_SECOND + int((fraction or "").ljust(7, "0")[:7])


def measure_log(text: str) -> LogTimes:
    """Measure one `gh run view --log` worker log by the module's rule. A
    suite that did not pass has no completion time, so it is refused; a log
    cut off before its summary measures its suites but has no overhead.
    The hosted service can hold a line back until the next one: four of 321
    logs stamp the shard line with the first suite's end, up to 869 s late.
    So the first window starts at the driver's preflight note, where it is."""
    first = last = shard = summary = note = None
    day, results = "", []
    for line in text.splitlines():
        match = LOG_LINE_RE.match(line)
        if not match:
            continue
        ticks = log_ticks(match.group(1), match.group(2))
        message = match.group(3)
        first = ticks if first is None else first
        day = day or match.group(1)[:10]
        last = ticks
        if shard is None:
            found = SHARD_LINE_RE.fullmatch(message)
            if found:
                shard = (note or ticks, *(int(part) for part in found.groups()))
            elif message.startswith(NO_PREFLIGHT_NOTE):
                note = ticks
            continue
        if summary is not None:
            continue
        result = RESULT_LINE_RE.fullmatch(message)
        if result:
            if result.group(1) != "PASS":
                raise ValueError(f"{result.group(2)} reports {result.group(1)}, "
                                 "so its window is not a completion time")
            if any(suite == result.group(2) for _, suite in results):
                raise ValueError(f"{result.group(2)} has two result lines, so its window is not known")
            results.append((ticks, result.group(2)))
        elif message.startswith("suites: "):
            summary = ticks
    if shard is None:
        raise ValueError("no `shard: I/N   selected suites: K` line")
    start, index, total, selected = shard
    windows, previous = {}, start
    for ticks, suite in results:
        windows[suite] = -(-(ticks - previous) // TICKS_PER_SECOND)
        previous = ticks
    overhead = None
    if summary is not None:
        if len(results) != selected:
            raise ValueError(f"{len(results)} result lines for {selected} "
                             "selected suites")
        outside = (start - first) + (last - previous)
        overhead = -(-outside // TICKS_PER_SECOND)
    return LogTimes(day, index, total, windows, overhead)


def median_row(suite: str, windows: Sequence[tuple[str, int]]) -> str:
    """One row of the duration table: the median of these (day, seconds) windows, rounded up, and its source."""
    days = sorted(day for day, _ in windows)
    span = days[0] if days[0] == days[-1] else f"{days[0]} to {days[-1]}"
    figure = math.ceil(statistics.median(seconds for _, seconds in windows))
    return f'    "{suite}": {figure},  # median of {len(windows)} run{"s" * (len(windows) > 1)}, {span}'


def measure_main(paths: Sequence[Path]) -> int:
    """Print each suite's median window over the given hosted worker logs, one log a worker and run, as rows of the
    duration table; and each worker's largest overhead, when all logs come from one worker count."""
    windows: dict[str, list[tuple[str, int]]] = {}
    overhead: dict[int, int] = {}
    totals = set()
    for path in paths:
        try:
            times = measure_log(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"suite_shards: cannot measure {path}: {exc}", file=sys.stderr)
            return 2
        totals.add(times.total)
        for suite, value in times.seconds.items():
            windows.setdefault(suite, []).append((times.day, value))
        if times.overhead is not None:
            overhead[times.index] = max(times.overhead, overhead.get(times.index, 0))
    print("SUITE_SECONDS = {")
    for suite in sorted(windows):
        print(median_row(suite, windows[suite]))
    print("}")
    if len(totals) == 1 and sorted(overhead) == list(range(*totals)):
        print("WORKER_OVERHEAD_SECONDS = (" + ", ".join(str(overhead[worker]) for worker in sorted(overhead)) + ")")
    else:
        print(f"# no WORKER_OVERHEAD_SECONDS: complete logs for workers {sorted(overhead)}, "
              f"worker counts {sorted(totals)}")
    return 0


def measure_selftest() -> int:
    """Prove the log reader's windows, overhead and refusals on a known log."""
    def log(*rows: tuple[str, str]) -> str:
        """These rows as one worker's lines in `gh run view --log` form."""
        return "".join(f"Verilator shard 1/2\tUNKNOWN STEP\t{stamp}Z {message}\n"
                       for stamp, message in rows)
    head = (("\ufeff2026-01-01T00:00:00.5000000", "Current runner version"),
            ("2026-01-01T00:01:00.5000000", "shard: 1/2   selected suites: 2"),
            ("2026-01-01T00:01:10.6000000", "PASS     alpha"))
    tail = (("2026-01-01T00:03:10.6000000", "PASS     beta"),
            ("2026-01-01T00:03:10.6000001", "suites: 2   passed: 2   failed: 0"),
            ("2026-01-01T00:03:12.6000000", "Cleaning up orphan processes"))
    times = measure_log(log(*head, *tail))
    # alpha starts at the shard line, not at the job: 10.1 s rounds up to 11.
    # The overhead is 60 s of setup and 2 s after the last result.
    ok = times == LogTimes("2026-01-01", 1, 2, {"alpha": 11, "beta": 120}, 62)
    cut = measure_log(log(*head)) == LogTimes("2026-01-01", 1, 2, {"alpha": 11}, None)
    # A shard line held back until alpha's result: alpha starts at the driver's note before it.
    note = ("2026-01-01T00:01:00.4000000", "preflight: not run here; the preflight job runs it")
    late = measure_log(log(head[0], note, (head[2][0], head[1][1]), head[2]))
    ok = ok and late == LogTimes("2026-01-01", 1, 2, {"alpha": 11}, None)
    # Three runs of one suite: the median, neither the largest nor the mean, with count and days. Two: rounded up.
    rows = [median_row("alpha", (("2026-01-03", 90), ("2026-01-01", 10), ("2026-01-02", 11))),
            median_row("alpha", (("2026-01-01", 10), ("2026-01-01", 11)))]
    ok = ok and rows == ['    "alpha": 11,  # median of 3 runs, 2026-01-01 to 2026-01-03',
                         '    "alpha": 11,  # median of 2 runs, 2026-01-01']
    refused = []
    for bad_text in (log(*head[:2], ("2026-01-01T00:01:10.6000000",
                                     "TIMEOUT  alpha   (1800s wall clock)")),
                     log(*head[:1], *tail),
                     log(*head, ("2026-01-01T00:03:10.6", "suites: 1   passed")),
                     log(*head, ("2026-01-01T00:03:10.6", "PASS     alpha"), tail[1])):
        try:
            measure_log(bad_text)
            refused.append(False)
        except ValueError:
            refused.append(True)
    ok = ok and cut and all(refused)
    print(f"  {'ok  ' if ok else 'FAIL'} log windows {times.seconds}, overhead "
          f"{times.overhead} s, truncated log without overhead={cut}, "
          f"refused timeout/no shard line/short count/suite twice={refused}")
    return 0 if ok else 1
