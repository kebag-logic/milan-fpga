#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The figures of the fabric gPTP plane against modelled peers (#884).

    figures.py check [--short]   one short run of each kind, or only the first, against the limits below; exit 1 if
                                 one is broken
    figures.py table [--out D] [--build]
                                 every case with eight stamp phases; prints the Markdown table
    figures.py list              the runs of the table, as commands

One run says little: the phase of the transmit clock against the datapath's moves every stamp by up to a clock
(#1039), and the peer sends Announce and Pdelay_Req once a second, at a time of its own. So each case of the table
runs eight times, the link delays four times, each with another phase, another launch time and another peer. The
table gives the median, the least and the most.

`table` keeps each run's output in D and does not repeat a run that is complete there, so a stopped table goes on
where it was. It refuses a D that belongs to another binary. With --build it makes the bench first, for a caller that
starts scripts and not make (scripts/night_list.py).
"""

import argparse
import hashlib
import math
import statistics
import subprocess
import sys
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
BINARY = HERE / "obj_dir" / "Vtb_gptp_ab_sim"


@dataclass(frozen=True)
class Case:
    """One row group of the table: a run, its options and its title."""
    title: str
    run: str
    options: tuple[str, ...] = ()
    phases: int = 8

    def command(self, phase: int) -> list[str]:
        """The arguments of the run with stamp phase `phase`."""
        return [self.run, *self.options, f"seed={phase + 1}", f"eth_phase_ps={250 + 500 * phase}",
                f"launch_shift={phase % 5}"]


CASES = (
    *(Case(f"slave, grandmaster at {ppm:+d} ppm", "slave", (f"ppm={ppm}",)) for ppm in (40, -25, 100, -100)),
    Case("slave, with the flood", "slave", ("ppm=40", "flood=1")),
    *(Case(f"grandmaster, slave at {ppm:+d} ppm", "master", (f"ppm={ppm}",)) for ppm in (40, -100)),
    Case("grandmaster, with the flood", "master", ("ppm=40", "flood=1")),
    Case("a better grandmaster appears", "better"),
    Case("the grandmaster falls silent for 6 s", "silent"),
    Case("only its Sync stops for 6 s", "nosync"),
    Case("the link is down for 1 s", "linkdown"),
    *(Case(f"slave, link delay {delay} ns", "slave", (f"delay_ns={delay}",), 4)
      for delay in (-150, -140, -100, 0, 790)),
)


@dataclass(frozen=True)
class Figure:
    """One figure of a run; `value` is nan when the run could not take it."""
    value: float
    unit: str


def parse(text: str) -> dict[str, Figure]:
    """The figures in a run's output."""
    figures = {}
    for line in text.splitlines():
        if line.startswith("FIGURE "):
            _, name, value, unit = line.split()
            figures[name] = Figure(math.nan if value == "none" else float(value), unit)
    return figures


def simulate(arguments: list[str], suite: Path = HERE) -> str:
    """One run's output, of the bench built in `suite`. A run that breaks raises; its words are the exception's."""
    done = subprocess.run([str(suite / BINARY.relative_to(HERE)), *arguments], cwd=suite, capture_output=True,
                          text=True, check=False)
    if done.returncode or not done.stdout.endswith("\n"):
        raise RuntimeError(f"{' '.join(arguments)}: exit {done.returncode}: {done.stderr.strip()}")
    return done.stdout


# ---- check ---------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Limit:
    """The range that a figure of a run must stay in, both ends included."""
    run: tuple[str, ...]
    figure: str
    low: float
    high: float
    why: str

    def holds(self, got: Figure) -> bool:
        """A figure that the run could not take breaks the limit."""
        return self.low <= got.value <= self.high


#: the one run of the default target: about 0.9 s are left behind the lock and the 2 s that settle it
SLAVE = ("slave", "seconds=0")
MASTER = ("master", "seconds=1")
FLOOD = ("slave", "flood=1", "seconds=1")
BETTER = ("better", "seconds=3")
LINK = ("linkdown", "seconds=1")
#: what the product must keep, or, where no text sets a number, what these runs gave with room on each side
LIMITS = (
    Limit(SLAVE, "lock", 0, 5, "Announce and Pdelay come once a second, and asCapable needs two exchanges"),
    Limit(SLAVE, "offset.peak", 0, 40, "two clocks of 20 ns"),
    Limit(SLAVE, "rate.width", 0, 0.45, "ppm; the media clock follows this rate. 0.31 is the table's most"),
    Limit(SLAVE, "clock.steps", 0, 0, "a locked clock is steered, not stepped"),
    Limit(SLAVE, "stamp.ingress.least", -21, 0, "one clock early"),
    Limit(SLAVE, "stamp.ingress.most", -20, 1, "one clock early"),
    Limit(SLAVE, "stamp.egress.least", -13, 13, "the reconstruction's 12.6 ns"),
    Limit(SLAVE, "stamp.egress.most", -13, 13, "the reconstruction's 12.6 ns"),
    Limit(SLAVE, "pdelay.error.mean", -15, 15, "the mean of the stamps' errors"),
    Limit(SLAVE, "turnaround.most", 0, 10_000, "us; IEEE 802.1AS-2011 B.2.3"),
    Limit(MASTER, "lock", 0, 6, "the peer's own servo needs its part"),
    Limit(MASTER, "offset.peak", 0, 40, "two clocks of 20 ns"),
    Limit(MASTER, "sync.interval.least", 124, 126, "ms; the plane's own 125, Milan v1.2 Table 4.1 allows 112.5"),
    Limit(MASTER, "sync.interval.most", 124, 126, "ms; the plane's own 125, Milan v1.2 Table 4.1 allows 187.5"),
    Limit(MASTER, "sync.to_follow_up.most", 0, 10_000, "us; well before the next Sync"),
    Limit(FLOOD, "offset.peak", 0, 100, "the lock holds in the flood"),
    Limit(FLOOD, "turnaround.most", 0, 10_000, "us; IEEE 802.1AS-2011 B.2.3"),
    Limit(FLOOD, "frames.dropped_others", 0, 100, "every request is answered or counted as dropped"),
    Limit(BETTER, "new.identity", 0, 0.1, "the Announce that brings it is judged at once"),
    Limit(BETTER, "tu.on", 0, 0.1, "the timestamps are uncertain with the new grandmaster"),
    Limit(BETTER, "tu.off", 0.25, 1, "for a quarter of a second at least, Milan v1.2 Annex B.1.1"),
    Limit(BETTER, "new.lock", 0, 2.5, "Sync comes eight times a second"),
    Limit(LINK, "capable.off", 0, 0.01, "asCapable ends with the link"),
    Limit(LINK, "capable.while_down", 0, 0, "asCapable ends with the link"),
)


def check(limits: tuple[Limit, ...], jobs: int) -> int:
    """Run each run that a limit names once, and judge its figures."""
    runs = sorted({limit.run for limit in limits})
    with ThreadPoolExecutor(jobs) as pool:
        figures = dict(zip(runs, (parse(text) for text in pool.map(lambda run: simulate(list(run)), runs))))
    broken = 0
    for limit in limits:
        got = figures[limit.run].get(limit.figure, Figure(math.nan, "missing"))
        held = limit.holds(got)
        broken += not held
        print(f"  [{' ok ' if held else 'FAIL'}] {' '.join(limit.run)}: {limit.figure} {got.value:g} {got.unit}, "
              f"limits {limit.low:g} to {limit.high:g} ({limit.why})")
    print(f"gptp_ab: {len(limits) - broken} of {len(limits)} limits held")
    return 1 if broken else 0


# ---- table ---------------------------------------------------------------------------------------------------------
def run_all(out: Path, jobs: int) -> None:
    """Every run of every case, each into its own file of `out`."""
    out.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(BINARY.read_bytes()).hexdigest()
    owner = out / "binary.sha256"
    if owner.exists() and owner.read_text().strip() != digest:
        raise SystemExit(f"{out} holds the runs of another binary")
    owner.write_text(digest + "\n")

    def one(arguments: list[str]) -> None:
        """One run, unless its file is there."""
        path = receipt(out, arguments)
        if not path.exists():
            part = path.with_suffix(".part")
            part.write_text(simulate(arguments))
            part.replace(path)

    with ThreadPoolExecutor(jobs) as pool:
        for _ in pool.map(one, commands()):
            pass


def commands() -> list[list[str]]:
    """The arguments of every run: each case's first phase, then each case's second one, and so on."""
    longest = max(case.phases for case in CASES)
    return [case.command(phase) for phase in range(longest) for case in CASES if phase < case.phases]


def receipt(out: Path, arguments: list[str]) -> Path:
    """The file of one run."""
    return out / ("_".join(arguments).replace("=", "") + ".txt")


def rows(case: Case, outputs: Iterable[str]) -> list[str]:
    """The table's lines for one case. A run that never locked has no figure after the lock: it counts as none there."""
    runs = [parse(text) for text in outputs]
    lines = [f"| **{case.title}** | | | | |"]
    for name, figure in max(runs, key=len).items():
        values = [run[name].value for run in runs if name in run and not math.isnan(run[name].value)]
        missing = f", none in {len(runs) - len(values)}" if len(values) < len(runs) else ""
        if values:
            spread = [f"{v:g}" for v in (statistics.median(values), min(values), max(values))]
        else:
            spread = ["none"] * 3
        lines.append(f"| {name} | {' | '.join(spread)} | {figure.unit}{missing} |")
    return lines


def table(out: Path, jobs: int) -> int:
    """Run what is missing and print the table."""
    run_all(out, jobs)
    print("| Figure | Median | Least | Most | Unit |\n|---|---|---|---|---|")
    for case in CASES:
        outputs = [receipt(out, case.command(phase)).read_text() for phase in range(case.phases)]
        print("\n".join(rows(case, outputs)))
    print(f"\ngptp_ab table: {len(commands())} runs complete")
    return 0


def main() -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("what", choices=("check", "table", "list"))
    parser.add_argument("--short", action="store_true", help="check: only the first run")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--build", action="store_true", help="table: make the bench first")
    parser.add_argument("--out", type=Path, default=HERE / "obj_dir" / "figures")
    arguments = parser.parse_args()
    if arguments.what == "list":
        for arguments_of_run in commands():
            print(BINARY.name, *arguments_of_run)
        return 0
    if arguments.what == "table":
        if arguments.build:
            subprocess.run(["make", str(BINARY.relative_to(HERE))], cwd=HERE, check=True, stdout=sys.stderr)
        return table(arguments.out, arguments.jobs)
    return check(tuple(limit for limit in LIMITS if limit.run == SLAVE or not arguments.short), arguments.jobs)


if __name__ == "__main__":
    sys.exit(main())
