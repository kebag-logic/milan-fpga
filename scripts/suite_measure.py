# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Measure hosted Verilator worker logs for scripts/suite_shards.py's duration tables.

`python3 scripts/suite_shards.py --measure worker.log...` reads each `gh run view --log` worker log and prints
SUITE_SECONDS and WORKER_OVERHEAD_SECONDS from them: a suite's window runs from the previous result line (the
worker's shard line for its first suite) to its own PASS line, rounded up to a second, and a worker's overhead is
what its job spent outside those windows. A suite that did not pass, a log with no shard line, or a summary whose
count disagrees is refused. The selector's own `--selftest` runs measure_selftest(), which proves the windows,
the overhead and each refusal on a known log. This module has no command line of its own.
"""

import re
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple


class LogTimes(NamedTuple):
    """One hosted worker log, measured."""
    index: int
    total: int
    seconds: dict[str, int]
    overhead: int | None


LOG_LINE_RE = re.compile(r"^[^\t]*\t[^\t]*\t\ufeff?"
                         r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?Z (.*)$")
SHARD_LINE_RE = re.compile(r"shard: (\d+)/(\d+) +selected suites: (\d+)")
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
    cut off before its summary measures its suites but has no overhead."""
    first = last = shard = summary = None
    results = []
    for line in text.splitlines():
        match = LOG_LINE_RE.match(line)
        if not match:
            continue
        ticks = log_ticks(match.group(1), match.group(2))
        message = match.group(3)
        first = ticks if first is None else first
        last = ticks
        if shard is None:
            found = SHARD_LINE_RE.fullmatch(message)
            if found:
                shard = (ticks, *(int(part) for part in found.groups()))
            continue
        if summary is not None:
            continue
        result = RESULT_LINE_RE.fullmatch(message)
        if result:
            if result.group(1) != "PASS":
                raise ValueError(f"{result.group(2)} reports {result.group(1)}, "
                                 "so its window is not a completion time")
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
    return LogTimes(index, total, windows, overhead)


def measure_main(paths: Sequence[Path]) -> int:
    """Print SUITE_SECONDS and WORKER_OVERHEAD_SECONDS from worker logs; a
    suite or worker present in more than one log keeps its largest figure."""
    seconds: dict[str, int] = {}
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
            seconds[suite] = max(value, seconds.get(suite, 0))
        if times.overhead is not None:
            overhead[times.index] = max(times.overhead,
                                        overhead.get(times.index, 0))
    if len(totals) != 1:
        print(f"suite_shards: the logs come from {len(totals)} worker counts",
              file=sys.stderr)
        return 2
    total = totals.pop()
    print("SUITE_SECONDS = {")
    for suite in sorted(seconds):
        print(f'    "{suite}": {seconds[suite]},')
    print("}")
    if sorted(overhead) == list(range(total)):
        print("WORKER_OVERHEAD_SECONDS = ("
              + ", ".join(str(overhead[worker]) for worker in range(total)) + ")")
    else:
        print(f"# no WORKER_OVERHEAD_SECONDS: complete logs for workers "
              f"{sorted(overhead)} of 0..{total - 1}")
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
    ok = times == LogTimes(1, 2, {"alpha": 11, "beta": 120}, 62)
    cut = measure_log(log(*head)) == LogTimes(1, 2, {"alpha": 11}, None)
    refused = []
    for bad_text in (log(*head[:2], ("2026-01-01T00:01:10.6000000",
                                     "TIMEOUT  alpha   (1800s wall clock)")),
                     log(*head[:1], *tail),
                     log(*head, ("2026-01-01T00:03:10.6", "suites: 1   passed")),):
        try:
            measure_log(bad_text)
            refused.append(False)
        except ValueError:
            refused.append(True)
    ok = ok and cut and all(refused)
    print(f"  {'ok  ' if ok else 'FAIL'} log windows {times.seconds}, overhead "
          f"{times.overhead} s, truncated log without overhead={cut}, "
          f"refused timeout/no shard line/short count={refused}")
    return 0 if ok else 1
