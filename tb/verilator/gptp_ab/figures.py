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

A run's record is its output behind a seal: the hashes of the program and of the microcode that it loads, and the
run's arguments. Its last line says where the run ended. A record with another seal, without that line or with a
figure too few is refused.

`table` keeps the records in D and does not repeat a run that has one, so a stopped table goes on where it was. One
record that is refused stops it. With --build it makes the bench first, for a caller that
starts scripts and not make (scripts/night_list.py).
"""

import argparse
import hashlib
import math
import statistics
import subprocess
import sys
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


# ---- the record of a run ---------------------------------------------------------------------------------------------
#: a run's end in seconds, less its option `seconds`: the link's start, 6 s to the event, and the event's own part
ENDS = {"slave": 6.1, "master": 6.1, "better": 6.1, "silent": 12.1, "nosync": 12.1, "linkdown": 7.1}
SECONDS = 6.0  # that option's default


class Refused(Exception):
    """This is no complete record of the run that it is taken for."""


@dataclass(frozen=True)
class Run:
    """What one record says."""
    figures: dict[str, Figure]
    faults: tuple[str, ...]  # messages of the plane that are missing, double or foreign


def seal(arguments: list[str], suite: Path = HERE) -> str:
    """The first line of a record: what ran."""
    program, microcode = (hashlib.sha256((suite / name).read_bytes()).hexdigest()
                          for name in (BINARY.relative_to(HERE), "gptp_ucode.hex"))
    return f"RUN {program} {microcode} {' '.join(arguments)}"


def read(record: str, arguments: list[str], suite: Path = HERE) -> Run:
    """The figures of a record, if it is complete and of this run, this program and this microcode."""
    first, *lines = record.splitlines() or [""]
    if first != seal(arguments, suite):
        raise Refused("it is of another program, microcode or run")
    figures = {}
    for line in lines:
        if line.startswith("FIGURE "):
            _, name, value, unit = line.split()
            figures[name] = Figure(math.nan if value == "none" else float(value), unit)
    options = dict(argument.split("=") for argument in arguments[1:])
    end = ENDS[arguments[0]] + float(options.get("seconds", SECONDS))
    # the offset is taken once a millisecond, so there are as many samples
    if not lines or lines[-1] != f"END {end:.6f} {round(end * 1000)} {len(figures)}":
        raise Refused(f"it does not end at {end:g} s with all its samples and figures")
    return Run(figures, tuple(line.removeprefix("FAULT ") for line in lines if line.startswith("FAULT ")))


def simulate(arguments: list[str], suite: Path = HERE) -> str:
    """The record of one run, of the bench built in `suite`. A run that breaks raises; its words are the exception's."""
    first = seal(arguments, suite)  # before the run, so a bench that is built anew meanwhile is seen
    done = subprocess.run([str(suite / BINARY.relative_to(HERE)), *arguments], cwd=suite, capture_output=True,
                          text=True, check=False)
    if done.returncode:
        raise RuntimeError(f"{' '.join(arguments)}: exit {done.returncode}: {done.stderr.strip()}")
    record = f"{first}\n{done.stdout}"
    read(record, arguments, suite)
    return record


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
#: these two end 1 s after the event; the table lets the grandmaster come back after 6 s
SILENT = ("silent", "seconds=-5")
NOSYNC = ("nosync", "seconds=-5")


def exchanges(run: tuple[str, ...]) -> tuple[Limit, ...]:
    """No message of the plane is missing, double or foreign."""
    return tuple(Limit(run, f"messages.{what}", 0, 0, "IEEE 802.1AS-2011 11.4.2.6: each has its partner, once")
                 for what in ("missing", "double", "foreign"))


#: Each limit says where it is from: a clause, a calculation, or "ours" where no text sets a number. Ours have room on
#: each side of what these runs gave.
#: Stamps: the plane takes an arrival at the clock before it, 0 to 20 ns early, and rebuilds a departure to 12.6 ns;
#: the PHC is read in whole ns, up to 1 ns more. The delay has half of the error of an arrival and half of that of a
#: departure, -16.3 to 6.3 ns. The servo drives (Sync arrival - origin - delay) to 0, and Sync arrives 10 ns early on
#: average, so the offset's mean is the delay's error and 10 ns.
#: The stamp of the plane's own Pdelay_Req is worked out from its delay: 1 ns for the delay's halved whole ns, and 1 ns
#: for the part of a ns in the peer's two times, which the plane does not read.
LIMITS = (
    Limit(SLAVE, "lock", 0, 5, "ours; Announce and Pdelay come once a second, and asCapable needs two exchanges"),
    Limit(SLAVE, "offset.peak", 0, 40, "ours; two clocks of 20 ns"),
    Limit(SLAVE, "offset.mean", -7.3, 17.3, "calculated from the stamps' errors"),
    Limit(SLAVE, "rate.width", 0, 0.45, "ours, ppm; the media clock follows this rate. 0.31 is the table's most"),
    Limit(SLAVE, "clock.steps", 0, 0, "ours; a locked clock is steered, not stepped"),
    Limit(SLAVE, "stamp.arrival.least", -21, 0, "calculated: one clock early"),
    Limit(SLAVE, "stamp.arrival.most", -20, 1, "calculated: one clock early"),
    Limit(SLAVE, "stamp.ingress.least", -21, 0, "calculated: one clock early"),
    Limit(SLAVE, "stamp.ingress.most", -20, 1, "calculated: one clock early"),
    Limit(SLAVE, "stamp.egress.least", -13, 13, "calculated: the reconstruction's 12.6 ns"),
    Limit(SLAVE, "stamp.egress.most", -13, 13, "calculated: the reconstruction's 12.6 ns"),
    Limit(SLAVE, "stamp.request.least", -14.6, 14.6, "calculated: the reconstruction's 12.6 ns, and 2 ns"),
    Limit(SLAVE, "stamp.request.most", -14.6, 14.6, "calculated: the reconstruction's 12.6 ns, and 2 ns"),
    Limit(SLAVE, "pdelay.error.mean", -15, 7.3, "the most is calculated from the stamps' errors, the least is ours"),
    Limit(SLAVE, "turnaround.most", 0, 10_000, "us; IEEE 802.1AS-2011 B.2.3"),
    *exchanges(SLAVE),
    Limit(MASTER, "lock", 0, 6, "ours; the peer's own servo needs its part"),
    Limit(MASTER, "offset.peak", 0, 40, "ours; two clocks of 20 ns"),
    Limit(MASTER, "stamp.egress.least", -13, 13, "calculated: the reconstruction's 12.6 ns"),
    Limit(MASTER, "stamp.egress.most", -13, 13, "calculated: the reconstruction's 12.6 ns"),
    Limit(MASTER, "sync.interval.least", 124, 126, "ours, ms; Milan v1.2 Table 4.1 allows 112.5"),
    Limit(MASTER, "sync.interval.most", 124, 126, "ours, ms; Milan v1.2 Table 4.1 allows 187.5"),
    Limit(MASTER, "sync.to_follow_up.most", 0, 10_000, "ours, us; well before the next Sync"),
    Limit(MASTER, "sync.rate_error", 0, 0.1, "ppm; IEEE 802.1AS-2011 B.2.4"),
    *exchanges(MASTER),
    Limit(FLOOD, "offset.peak", 0, 100, "ours; the lock holds in the flood"),
    Limit(FLOOD, "turnaround.most", 0, 10_000, "us; IEEE 802.1AS-2011 B.2.3"),
    Limit(FLOOD, "frames.dropped_others", 0, 0, "ours; the flood costs requests only"),
    *exchanges(FLOOD),
    Limit(BETTER, "new.identity", 0, 0.1, "ours; the Announce that brings it is judged at once"),
    Limit(BETTER, "tu.on", 0, 0.1, "ours; the timestamps are uncertain with the new grandmaster"),
    Limit(BETTER, "tu.length", 0.25, 1, "the least is Milan v1.2 Annex B.1.1, the most is ours"),
    Limit(BETTER, "new.lock", 0, 2.5, "ours; Sync comes eight times a second"),
    Limit(LINK, "capable.off", 0, 0.01, "ours; asCapable ends with the link, until it is back"),
    # Milan v1.2 Table 4.2: 337.5 to 562.5 ms from the last Sync, which came up to 125 ms before the event
    Limit(SILENT, "tu.on", 0.2125, 0.5625, "Milan v1.2 Table 4.2, syncReceiptTimeout"),
    Limit(SILENT, "grandmaster", 0.2125, 0.5625, "Milan v1.2 Table 4.2, syncReceiptTimeout"),
    Limit(NOSYNC, "tu.on", 0.2125, 0.5625, "Milan v1.2 Table 4.2, syncReceiptTimeout"),
)


def check(limits: tuple[Limit, ...], jobs: int) -> int:
    """Run each run that a limit names once, and judge its figures."""
    runs = sorted({limit.run for limit in limits})
    with ThreadPoolExecutor(jobs) as pool:
        records = dict(zip(runs, pool.map(lambda run: read(simulate(list(run)), list(run)), runs)))
    broken = 0
    for limit in limits:
        got = records[limit.run].figures.get(limit.figure, Figure(math.nan, "missing"))
        held = limit.holds(got)
        broken += not held
        print(f"  [{' ok ' if held else 'FAIL'}] {' '.join(limit.run)}: {limit.figure} {got.value:g} {got.unit}, "
              f"limits {limit.low:g} to {limit.high:g} ({limit.why})")
    for run, record in records.items():
        for fault in record.faults:
            print(f"  {' '.join(run)}: {fault}")
    print(f"gptp_ab: {len(limits) - broken} of {len(limits)} limits held")
    return 1 if broken else 0


# ---- table ---------------------------------------------------------------------------------------------------------
def kept(out: Path, arguments: list[str]) -> Run:
    """The run whose record is in `out`; SystemExit if that file is not its record."""
    path = receipt(out, arguments)
    try:
        return read(path.read_text(), arguments)
    except Refused as why:
        raise SystemExit(f"{path} is refused: {why}") from why


def run_all(out: Path, jobs: int) -> None:
    """Every run of every case, each with its record in `out`."""
    out.mkdir(parents=True, exist_ok=True)

    def one(arguments: list[str]) -> None:
        """One run, unless its record is there."""
        path = receipt(out, arguments)
        if not path.exists():
            part = path.with_suffix(".part")
            part.write_text(simulate(arguments))
            part.replace(path)

    for arguments in commands():  # before hours are spent
        if receipt(out, arguments).exists():
            kept(out, arguments)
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


def rows(case: Case, runs: list[dict[str, Figure]]) -> list[str]:
    """The table's lines for one case. A run that never locked has no figure after the lock: it counts as none there."""
    if any(run.keys() != runs[0].keys() for run in runs):
        raise SystemExit(f"the runs of '{case.title}' have different figures")
    lines = [f"| **{case.title}** | | | | |"]
    for name, figure in runs[0].items():
        values = [run[name].value for run in runs if not math.isnan(run[name].value)]
        missing = f", none in {len(runs) - len(values)}" if len(values) < len(runs) else ""
        if values:
            spread = [f"{v:.6g}" for v in (statistics.median(values), min(values), max(values))]
        else:
            spread = ["none"] * 3
        lines.append(f"| {name} | {' | '.join(spread)} | {figure.unit}{missing} |")
    return lines


def table(out: Path, jobs: int) -> int:
    """Run what is missing and print the table."""
    run_all(out, jobs)
    lines = [line for case in CASES
             for line in rows(case, [kept(out, case.command(phase)).figures for phase in range(case.phases)])]
    print("| Figure | Median | Least | Most | Unit |\n|---|---|---|---|---|")
    print("\n".join(lines))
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
