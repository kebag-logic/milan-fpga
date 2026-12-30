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

A run's record is its output behind a seal: the hashes of the program, of the microcode that it loads and of the
output itself. The output names the run's arguments and where it ended. `read` is the one place that takes a record: it
refuses one that is not whole, in any part.

`table` keeps the records in D and does not repeat a run that has one, so a stopped table goes on where it was. One
record that is refused stops it, and so does a second table on the same D. With --build it makes the bench first, for a
caller that starts scripts and not make (scripts/night_list.py).
"""

import argparse
import fcntl
import hashlib
import math
import os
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
    Case("slave at +100 ppm, the peer answers after 10 ms", "slave", ("ppm=100", "answer_us=10000")),
    Case("slave, the peer repeats former messages", "slave", ("ppm=40", "repeats=1")),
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
START, SETTLE = 0.1, 2.0  # the link's start, and from the lock to the first offset that counts


def three(name: str, unit: str) -> dict[str, str]:
    """The least, mean and most of one row of numbers."""
    return {f"{name}.{part}": unit for part in ("least", "mean", "most")}


def owed(name: str) -> dict[str, str]:
    """The intervals of a message that is owed by time, and the longest time without one."""
    return {**three(f"{name}.interval", "ms"), f"{name}.gap": "ms"}


#: what `messages.` counts: the implementation owes each of its messages once, whole, and a stamp for each that has one
FAULTS = ("missing", "double", "foreign", "malformed", "unstamped")
STEADY = {
    "lock": "s", "as_capable": "s", "offset.peak": "ns", "offset.rms": "ns", "offset.mean": "ns",
    **three("pdelay.error", "ns"), "rate.mean": "ppm", "rate.width": "ppm", "rate.largest_change": "ppm",
    "clock.steps": "count", "tu.first": "s", "tu.settled": "s", **three("turnaround", "us"), **owed("request"),
    **three("stamp.arrival", "ns"), **three("stamp.ingress", "ns"), **three("stamp.egress", "ns"),
    **three("stamp.request", "ns"), "stamps.lost": "count", "requests.asked": "count", "requests.answered": "count",
    "requests.bursts": "count", "frames.dropped": "count", "frames.dropped_others": "count",
    **{f"messages.{fault}": "count" for fault in FAULTS}}
QUIET = {
    "before.lock": "s", "quiet.announces": "count", "tu.on": "s", "tu.timeout": "s", "grandmaster": "s",
    "grandmaster.timeout": "s", **owed("sync"), "identity.changes": "count", "holdover.peak.0.25s": "ns",
    "holdover.peak.0.50s": "ns", "holdover.peak.1.00s": "ns", "holdover.peak.2.00s": "ns", "holdover.peak.5.00s": "ns",
    "again.identity": "s", "again.lock": "s"}
#: the figures of each run, with their units: a record has these and no others
FIGURES = {
    "slave": STEADY,
    "master": {**STEADY, **owed("announce"), **owed("sync"), **three("sync.to_follow_up", "us"),
               "sync.rate_error": "ppm"},
    "better": {"before.lock": "s", "new.identity": "s", "tu.on": "s", "tu.length": "s", "new.lock": "s"},
    "silent": QUIET, "nosync": QUIET,
    "linkdown": {"before.lock": "s", "capable.off": "s", "capable.on": "s", "tu.on": "s", "again.lock": "s"}}


class Refused(Exception):
    """This is no complete record of the run that it is taken for."""


@dataclass(frozen=True)
class Run:
    """What one record says."""
    figures: dict[str, Figure]
    faults: tuple[str, ...]  # each message that is at fault, with its fault


def seal(output: str, suite: Path = HERE) -> str:
    """The record of a run: its output behind the hashes of what made it and of itself."""
    made_by = (hashlib.sha256((suite / name).read_bytes()).hexdigest()
               for name in (BINARY.relative_to(HERE), "gptp_ucode.hex"))
    return f"SEAL {' '.join(made_by)} {hashlib.sha256(output.encode()).hexdigest()}\n{output}"


def read(record: str, arguments: list[str], suite: Path = HERE) -> Run:
    """The figures of a record, if it is whole and of this run, this program and this microcode."""
    output = record.partition("\n")[2]
    if record != seal(output, suite):
        raise Refused("it is of another program or microcode, or it was changed or cut")
    options = dict(argument.split("=") for argument in arguments[1:])
    end = ENDS[arguments[0]] + float(options.get("seconds", SECONDS))
    lines = output.splitlines()
    # the offset is taken once a millisecond, so there are as many samples
    for place, name, expected in ((0, "begin", f"RUN {' '.join(arguments)}"),
                                  (-1, "end", f"END {end:.6f} {round(end * 1000)}")):
        if len(lines) < 2 or lines[place] != expected:
            raise Refused(f"it does not {name} with '{expected}'")
    figures, faults = {}, []
    for line in lines[1:-1]:
        match line.split():
            case ["FIGURE", name, value, unit] if name not in figures:
                figures[name] = Figure(math.nan if value == "none" else float(value), unit)
            case ["FAULT", *fault]:
                faults.append(" ".join(fault))
            case _:
                raise Refused(f"'{line}' has no place in it, or not a second time")
    if wrong := {name: figure.unit for name, figure in figures.items()}.items() ^ FIGURES[arguments[0]].items():
        names = ", ".join(sorted({name for name, _ in wrong}))
        raise Refused(f"these figures are missing, unknown or in another unit: {names}")
    if "offset.peak" in figures:
        # no offset is the finding that the clock did not lock in time, and never a gap in the record
        late = not figures["lock"].value + SETTLE < end - START - 1e-6
        if math.isnan(figures["offset.peak"].value) != late:
            raise Refused(f"its lock is {figures['lock'].value:g} s and its offset {figures['offset.peak'].value:g} ns")
        if sum(figures[f"messages.{fault}"].value for fault in FAULTS) != len(faults):
            raise Refused("it does not name as many faults as it counts")
    return Run(figures, tuple(faults))


def simulate(arguments: list[str], suite: Path = HERE) -> str:
    """The record of one run, of the bench built in `suite`. A run that breaks raises; its words are the exception's."""
    before = seal("", suite)
    done = subprocess.run([str(suite / BINARY.relative_to(HERE)), *arguments], cwd=suite, capture_output=True,
                          text=True, check=False)
    if done.returncode:
        raise RuntimeError(f"{' '.join(arguments)}: exit {done.returncode}: {done.stderr.strip()}")
    if seal("", suite) != before:
        raise RuntimeError(f"{' '.join(arguments)}: the bench was built anew during the run")
    record = seal(done.stdout, suite)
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


#: A run that judges the lock goes on for 3 s after the latest one that its limit allows: 2 s that settle it and 1 s, 8
#: Sync, of offsets that count. `better` has 1 s, in which the new lock must hold. seconds = limit + 3 - 6, limit + 1.
SLAVE = ("slave", "seconds=2")
MASTER = ("master", "seconds=3")
FLOOD = ("slave", "flood=1", "seconds=1")
BETTER = ("better", "seconds=4")
LINK = ("linkdown", "seconds=6")
#: The partner that is slow, at the largest rate difference: without the rate ratio of (11-5) the delay is 500 ns wrong.
SLOW = ("slave", "ppm=100", "answer_us=10000", "seconds=2")
#: The partner that sends former messages once more, for the last 3 s.
REPEATS = ("slave", "repeats=1", "seconds=8")   # five exchanges lost in a row end asCapable; then 3 s without it
#: these two end 1 s after the event; the table lets the grandmaster come back after 6 s
SILENT = ("silent", "seconds=-5")
NOSYNC = ("nosync", "seconds=-5")


def exchanges(run: tuple[str, ...]) -> tuple[Limit, ...]:
    """Each message of the implementation has its partner and its stamp, once, and is whole."""
    return tuple(Limit(run, f"messages.{what}", 0, 0, "IEEE 802.1AS-2011 11.4.2: whole, with its partner, once")
                 for what in FAULTS)


def by_time(run: tuple[str, ...], name: str, least: float, most: float) -> tuple[Limit, ...]:
    """A message that is owed by time: not too often, and never missing for too long, up to the run's end."""
    return (Limit(run, f"{name}.interval.least", least, most, "ms; Milan v1.2 Table 4.1"),
            Limit(run, f"{name}.gap", 0, most, "ms; Milan v1.2 Table 4.1, also for the first and after the last"))


def partner(run: tuple[str, ...]) -> tuple[Limit, ...]:
    """The lock and what it gives, with a partner that is less easy than usual."""
    return (Limit(run, "lock", 0, 5, "project choice; as with the usual partner"),
            Limit(run, "offset.peak", 0, 40, "project choice; two clocks of 20 ns"),
            Limit(run, "offset.mean", -7.3, 17.3, "calculated from the stamps' errors"),
            Limit(run, "clock.steps", 0, 0, "project choice; a locked clock is steered, not stepped"))


#: Each limit says where it is from: a clause, a calculation, or "project choice" where no text sets a number. A project
#: choice asks for quality, and has room on each side of what these runs gave. Where a text has a number, that number is
#: the limit, so messages may be as slow as the protocol allows; `sync.to_follow_up`, for which none has one, is only
#: reported. `lock` is stricter than the protocol: Milan v1.2 4.2.6.2.4 allows five exchanges before asCapable.
#: Stamps: the plane takes an arrival at the clock before it, 0 to 20 ns early, and rebuilds a departure to 12.6 ns;
#: the PHC is read in whole ns, up to 1 ns more. The delay has half of the error of an arrival and half of that of a
#: departure, -16.3 to 6.3 ns. The servo drives (Sync arrival - origin - delay) to 0, and Sync arrives 10 ns early on
#: average, so the offset's mean is the delay's error and 10 ns.
LIMITS = (
    Limit(SLAVE, "lock", 0, 5, "project choice; Announce and Pdelay come once a second, asCapable needs two exchanges"),
    Limit(SLAVE, "offset.peak", 0, 40, "project choice; two clocks of 20 ns"),
    Limit(SLAVE, "offset.mean", -7.3, 17.3, "calculated from the stamps' errors"),
    Limit(SLAVE, "rate.width", 0, 0.45, "project choice, ppm; the media clock follows this rate"),
    Limit(SLAVE, "clock.steps", 0, 0, "project choice; a locked clock is steered, not stepped"),
    Limit(SLAVE, "stamp.arrival.least", -21, 0, "calculated: one clock early"),
    Limit(SLAVE, "stamp.arrival.most", -20, 1, "calculated: one clock early"),
    Limit(SLAVE, "stamp.ingress.least", -21, 0, "calculated: one clock early"),
    Limit(SLAVE, "stamp.ingress.most", -20, 1, "calculated: one clock early"),
    Limit(SLAVE, "stamp.egress.least", -13, 13, "calculated: the reconstruction's 12.6 ns"),
    Limit(SLAVE, "stamp.egress.most", -13, 13, "calculated: the reconstruction's 12.6 ns"),
    Limit(SLAVE, "stamp.request.least", -13, 13, "calculated: the reconstruction's 12.6 ns"),
    Limit(SLAVE, "stamp.request.most", -13, 13, "calculated: the reconstruction's 12.6 ns"),
    Limit(SLAVE, "pdelay.error.mean", -15, 7.3, "calculated from the stamps' errors; the least is project choice"),
    Limit(SLAVE, "turnaround.most", 0, 15_000, "us; Milan v1.2 4.2.6.2.6"),
    Limit(SLAVE, "tu.settled", 0, 0, "project choice; the time is certain from 2 s after the lock"),
    Limit(SLAVE, "frames.dropped", 0, 0, "project choice; only the flood may cost requests"),
    *by_time(SLAVE, "request", 900, 1500),
    *exchanges(SLAVE),
    *partner(SLOW),
    *partner(REPEATS),
    Limit(MASTER, "lock", 0, 6, "project choice; the peer's own servo needs its part"),
    Limit(MASTER, "offset.peak", 0, 40, "project choice; two clocks of 20 ns"),
    Limit(MASTER, "stamp.egress.least", -13, 13, "calculated: the reconstruction's 12.6 ns"),
    Limit(MASTER, "stamp.egress.most", -13, 13, "calculated: the reconstruction's 12.6 ns"),
    Limit(MASTER, "tu.settled", 0, 0, "project choice; the time is certain from 2 s after the lock"),
    Limit(MASTER, "frames.dropped", 0, 0, "project choice; only the flood may cost requests"),
    *by_time(MASTER, "request", 900, 1500),
    *by_time(MASTER, "announce", 900, 1500),
    *by_time(MASTER, "sync", 112.5, 187.5),
    Limit(MASTER, "sync.rate_error", 0, 0.1, "ppm; IEEE 802.1AS-2011 B.2.4"),
    *exchanges(MASTER),
    Limit(FLOOD, "requests.bursts", 5, 5, "calculated: the flood came, one burst in each 200 ms of the last second"),
    Limit(FLOOD, "offset.peak", 0, 100, "project choice; the lock holds in the flood"),
    Limit(FLOOD, "turnaround.most", 0, 15_000, "us; Milan v1.2 4.2.6.2.6"),
    Limit(FLOOD, "frames.dropped_others", 0, 0, "project choice; the flood costs requests only"),
    *exchanges(FLOOD),
    Limit(BETTER, "new.identity", 0, 0.1, "project choice; the Announce that brings it is judged at once"),
    Limit(BETTER, "tu.on", 0, 0.1, "project choice; the timestamps are uncertain with the new grandmaster"),
    Limit(BETTER, "tu.length", 0.25, 1, "the least is Milan v1.2 Annex B.1.1, the most project choice"),
    Limit(BETTER, "new.lock", 0, 2.5, "project choice; Sync comes eight times a second"),
    Limit(LINK, "capable.off", 0, 0.01, "project choice; asCapable ends with the link, until it is back"),
    Limit(LINK, "capable.on", 0, 5, "project choice; the lock needs it"),
    Limit(LINK, "again.lock", 0, 5, "project choice; as the first lock"),
    Limit(SILENT, "quiet.announces", 0, 0, "calculated: Announce stopped too"),
    Limit(SILENT, "tu.timeout", 0.3375, 0.5625, "from the last pair of Sync and Follow_Up; Milan v1.2 Table 4.2"),
    Limit(SILENT, "grandmaster.timeout", 0.3375, 0.5625, "from the last pair; Milan v1.2 Table 4.2"),
    Limit(SILENT, "sync.gap", 0, 187.5, "ms; Milan v1.2 Table 4.1, from its new role to the end"),
    Limit(NOSYNC, "quiet.announces", 1, 1, "calculated: Announce went on, one in the last second"),
    Limit(NOSYNC, "tu.timeout", 0.3375, 0.5625, "from the last pair; Milan v1.2 Table 4.2"),
)


def check(limits: tuple[Limit, ...], jobs: int) -> int:
    """Run each run that a limit names once, and judge its figures."""
    runs = sorted({limit.run for limit in limits})
    with ThreadPoolExecutor(jobs) as pool:
        records = dict(zip(runs, pool.map(lambda run: read(simulate(list(run)), list(run)), runs)))
    broken = 0
    for limit in limits:
        got = records[limit.run].figures[limit.figure]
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
WRITER = "writer"  # the file that one table at a time holds


def kept(out: Path, arguments: list[str]) -> Run:
    """The run whose record is in `out`; SystemExit if that file is not its record."""
    path = receipt(out, arguments)
    try:
        return read(path.read_text(encoding="utf-8"), arguments)
    except (Refused, ValueError) as why:
        raise SystemExit(f"{path} is refused: {why}") from why


def run_all(out: Path, jobs: int) -> None:
    """Every run of every case, each with its record in `out`."""
    strange = {path.name for path in out.iterdir()} - {receipt(out, run).name for run in commands()} - {WRITER}
    if strange := sorted(name for name in strange if not name.endswith(".part")):
        raise SystemExit(f"{out} has files that are no record of this table: {', '.join(strange)}")

    def one(arguments: list[str]) -> None:
        """One run, unless its record is there. The name comes last, so a crash leaves no half record under it."""
        path = receipt(out, arguments)
        if not path.exists():
            record = simulate(arguments)
            part = path.with_suffix(".part")
            with part.open("w", encoding="utf-8") as file:
                file.write(record)
                file.flush()
                os.fsync(file.fileno())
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
    out.mkdir(parents=True, exist_ok=True)
    with (out / WRITER).open("w", encoding="utf-8") as writer:
        try:
            fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as why:
            raise SystemExit(f"another table is at work in {out}") from why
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
