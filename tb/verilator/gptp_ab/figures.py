#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The figures of the fabric gPTP plane against modelled peers (#884).

    figures.py check [--short] [--phases N]
                                 one short run of each kind, or only the first, against the limits below, with the
                                 first N of the eight phases; exit 1 if one is broken
    figures.py table [--out D] [--build]
                                 every case with eight stamp phases; prints the Markdown table
    figures.py list              the runs of the table, as commands

One run says little: the phase of the transmit clock against the datapath's moves every stamp by up to a clock
(#1039), and the peer sends Announce and Pdelay_Req once a second, at a time of its own. So each case of the table
runs eight times, the link delays four times, each with another phase, another launch time and another peer. The
table gives the median, the least and the most.

A run's record is its output behind a seal: the hashes of the program, of the microcode that it loads and of the
output itself. The output names the run's arguments and where it ended. `read` is the one place that takes a record: it
refuses one that is not whole, in any part, and a blank in it that no other figure of it explains.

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
        return [self.run, *self.options, *phase_options(phase)]


def phase_options(phase: int) -> tuple[str, ...]:
    """The peer's times, the transmit clock's phase and the launch time that go together; the first are the defaults."""
    return (f"seed={phase + 1}", f"eth_phase_ps={250 + 500 * phase}", f"launch_shift={phase % 5}")


CASES = (
    *(Case(f"slave, grandmaster at {ppm:+d} ppm", "slave", (f"ppm={ppm}",)) for ppm in (40, -25, 100, -100)),
    Case("slave, with the flood", "slave", ("ppm=40", "flood=1")),
    Case("slave at +100 ppm, the peer answers after just over 10 ms", "slave", ("ppm=100", "answer_us=10000")),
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
#: a run's end in seconds, less its options `seconds` and `quiet`: the link's start, 6 s to the event, and its own part
ENDS = {"slave": 6.1, "master": 6.1, "better": 6.1, "silent": 6.1, "nosync": 6.1, "linkdown": 7.1}
SECONDS = QUIET_FOR = 6.0  # the defaults of these options
START, SETTLE = 0.1, 2.0  # the link's start, and from the lock to the first offset that counts
CERTAIN = 2.25  # from the lock to the first instant at which tu counts


def three(name: str, unit: str) -> dict[str, str]:
    """The least, mean and most of one row of numbers."""
    return {f"{name}.{part}": unit for part in ("least", "mean", "most")}


def owed(name: str) -> dict[str, str]:
    """The intervals of a message that is owed by time, and the longest time without one."""
    return {**three(f"{name}.interval", "ms"), f"{name}.gap": "ms"}


#: what `messages.` counts: the implementation owes each of its messages once, whole, and a stamp for each that has one
FAULTS = ("missing", "double", "foreign", "malformed", "unstamped")
#: what the implementation owes on the wire it owes in every run
WIRE = {
    **three("turnaround", "us"), **three("stamp.arrival", "ns"), **three("stamp.ingress", "ns"),
    **three("stamp.egress", "ns"), **three("stamp.request", "ns"), "stamps.lost": "count", "requests.asked": "count",
    "requests.answered": "count", "requests.excused": "count", "requests.bursts": "count",
    "frames.dropped": "count", "frames.dropped_others": "count", **{f"messages.{fault}": "count" for fault in FAULTS}}
STEADY = {
    "lock": "s", "identity": "s", "role": "s", "as_capable": "s", "offset.peak": "ns", "offset.rms": "ns",
    "offset.mean": "ns", **three("pdelay.error", "ns"), "rate.mean": "ppm", "rate.width": "ppm",
    "rate.largest_change": "ppm", "clock.steps": "count", "tu.first": "s", "tu.settled": "s", **owed("request"), **WIRE}
HOLDOVER = (0.25, 0.5, 1.0, 2.0, 5.0)  # seconds after the event
QUIET = {
    "before.lock": "s", "quiet.announces": "count", "tu.on": "s", "tu.timeout": "s", "grandmaster": "s",
    "grandmaster.timeout": "s", **owed("announce"), **owed("sync"), "identity.changes": "count",
    **{f"holdover.peak.{after:.2f}s": "ns" for after in HOLDOVER}, "again.identity": "s", "again.role": "s",
    "again.lock": "s", **WIRE}
#: the figures of each run, with their units: a record has these and no others
FIGURES = {
    "slave": STEADY,
    "master": {**STEADY, **owed("announce"), **owed("sync"), **three("sync.to_follow_up", "us"),
               "sync.rate_error": "ppm"},
    "better": {"before.lock": "s", "new.identity": "s", "new.role": "s", "tu.on": "s", "tu.length": "s",
               "new.lock": "s", **WIRE},
    "silent": QUIET, "nosync": QUIET,
    "linkdown": {"before.lock": "s", "capable.off": "s", "capable.on": "s", "tu.on": "s", "again.identity": "s",
                 "again.role": "s", "again.lock": "s", **WIRE}}
#: What a run waited for and may not have seen: `none` is the finding there. Every other blank needs a reason.
AWAITED = {"lock", "identity", "role", "before.lock", "new.identity", "new.role", "new.lock", "again.identity",
           "again.role", "again.lock", "tu.on", "tu.length", "grandmaster", "capable.off", "capable.on"}
#: What a figure cannot be there without: a recovery without a lock before the event, a timeout without its end, what a
#: grandmaster owes without the role, the length of tu in a change without that change.
NEEDS = {"new.lock": "before.lock", "again.lock": "before.lock", "tu.timeout": "tu.on",
         "grandmaster.timeout": "grandmaster", "tu.length": "new.identity",
         **dict.fromkeys((*owed("announce"), *owed("sync")), "grandmaster")}


def blank(figures: dict[str, "Figure"], name: str) -> bool:
    """Is this figure `none`? One that the run does not have is, too."""
    return name not in figures or math.isnan(figures[name].value)


def explained(figures: dict[str, "Figure"], name: str, end: float, quiet: float) -> bool:
    """Does another figure of the record say why this one is `none`? Those of the steady part are judged in `read`."""
    stem = name.rpartition(".")[0]
    never_led = blank(figures, "grandmaster") and blank(figures, "lock")
    unstamped = figures["messages.unstamped"].value > 0 if "messages.unstamped" in figures else False
    if stem in ("turnaround", "stamp.ingress", "stamp.egress"):
        return figures["requests.answered"].value == 0
    if stem == "stamp.arrival":
        return unstamped
    if stem == "stamp.request":  # or it hardly sent one
        return unstamped or "request.gap" in figures and blank(figures, "request.interval.mean")
    if stem.endswith(".interval"):  # at most one left, so for half of the time at least there was none
        if "grandmaster" in figures:
            owed_for = quiet - figures["grandmaster"].value
        else:
            owed_for = end - START - (0 if stem == "request.interval" else figures["lock"].value)
        gap = figures[stem.replace(".interval", ".gap")].value / 1000
        return gap >= owed_for / 2 - 1e-6 or never_led and stem != "request.interval"
    if name.startswith("holdover.peak."):
        return float(name.removeprefix("holdover.peak.").removesuffix("s")) > quiet
    if name in ("announce.gap", "sync.gap"):
        return never_led
    if name in ("tu.timeout", "grandmaster.timeout"):  # its end did not come, or no pair came before it
        no_pair = all(blank(figures, other) for other in ("before.lock", "tu.timeout", "grandmaster.timeout"))
        return blank(figures, NEEDS[name]) or no_pair
    if name == "sync.rate_error" or stem == "sync.to_follow_up":
        return blank(figures, "lock") or figures["messages.missing"].value > 0
    if name == "tu.first":  # it never fell
        return figures["tu.settled"].value != 0
    if name == "tu.settled":  # or the lock came too late for it
        return blank(figures, "lock") or figures["lock"].value + CERTAIN >= end - START - 1e-6
    return name in ("as_capable", "clock.steps") and blank(figures, "lock")


class Refused(Exception):
    """This is no complete record of the run that it is taken for."""


@dataclass(frozen=True)
class Run:
    """What one record says."""
    figures: dict[str, Figure]
    faults: tuple[str, ...]  # each message that is at fault, with its fault


def end_of(run: str, seconds: float = SECONDS, quiet: float = QUIET_FOR) -> float:
    """When a run ends, in seconds."""
    return ENDS[run] + seconds + (quiet if FIGURES[run] is QUIET else 0)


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
    quiet = float(options.get("quiet", QUIET_FOR))
    end = end_of(arguments[0], float(options.get("seconds", SECONDS)), quiet)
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
                if value != "none" and not math.isfinite(figures[name].value):
                    raise Refused(f"'{line}' is no number")
            case ["FAULT", *fault]:
                faults.append(" ".join(fault))
            case _:
                raise Refused(f"'{line}' has no place in it, or not a second time")
    if wrong := {name: figure.unit for name, figure in figures.items()}.items() ^ FIGURES[arguments[0]].items():
        names = ", ".join(sorted({name for name, _ in wrong}))
        raise Refused(f"these figures are missing, unknown or in another unit: {names}")
    late = "lock" in figures and not figures["lock"].value + SETTLE < end - START - 1e-6
    for name in figures:
        if name.startswith(("offset.", "pdelay.error.", "rate.")):
            # a blank is the finding that the clock did not lock in time, and never a gap in the record
            if blank(figures, name) != late:
                raise Refused(f"its lock is {figures['lock'].value:g} s and its {name} {figures[name].value:g}")
        elif blank(figures, name) and name not in AWAITED and not explained(figures, name, end, quiet):
            raise Refused(f"it has no {name}, and nothing in it says why")
    for name, needed in NEEDS.items():
        if needed in figures and blank(figures, needed) and not blank(figures, name):
            raise Refused(f"it has {name} and no {needed}")
    if "messages.missing" in figures and sum(figures[f"messages.{fault}"].value for fault in FAULTS) != len(faults):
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
    """The range that a figure of a run must stay in, both ends included. A + between two figures judges their sum."""
    run: tuple[str, ...]
    figure: str
    low: float
    high: float
    why: str

    def judged(self, figures: dict[str, Figure]) -> Figure:
        """What it judges in a run."""
        parts = [figures[name] for name in self.figure.split("+")]
        return Figure(sum(part.value for part in parts), parts[0].unit)

    def holds(self, figures: dict[str, Figure]) -> bool:
        """A figure that the run could not take breaks the limit."""
        return self.low <= self.judged(figures).value <= self.high


#: The short runs. `slave` and `master` go on for 3 s after the latest lock that its limit allows: 2 s that settle it
#: and 1 s, 8 Sync, of offsets that count. The runs with an event have 1 s for the new lock to hold, `better` 1.5 s.
SLAVE = ("slave", "seconds=2")
MASTER = ("master", "seconds=3")
FLOOD = ("slave", "flood=1", "seconds=1")
BETTER = ("better", "seconds=4")
LINK = ("linkdown", "seconds=6")
#: The partner that is slow, at the largest rate difference: without the rate ratio of (11-5) the delay is 500 ns wrong.
SLOW = ("slave", "ppm=100", "answer_us=10000", "seconds=6")
#: The partner that sends former messages once more, for the last 8 s: five lost exchanges end asCapable, 3 s follow.
REPEATS = ("slave", "repeats=1", "seconds=8")
#: The silence is as long as the timeout, the longest time without an Announce in the new role, and 0.4 s: 2.5 s.
SILENT = ("silent", "quiet=2.5", "seconds=4.5")
NOSYNC = ("nosync", "quiet=2.5", "seconds=4.5")
RUNS = (SLAVE, SLOW, REPEATS, MASTER, FLOOD, BETTER, LINK, SILENT, NOSYNC)


def obligations(run: tuple[str, ...]) -> tuple[Limit, ...]:
    """What an implementation owes on the wire in every run, in both roles: its messages, their times, their stamps."""
    clause = "IEEE 802.1AS-2011 11.3.8, 11.4.2: whole, with its partner, once, in order, by who has the role"
    late, early = "calculated: the reconstruction's 12.6 ns", "calculated: one clock early"
    drops = "frames.dropped_others" if run == FLOOD else "frames.dropped"
    return (*(Limit(run, f"messages.{what}", 0, 0, clause) for what in FAULTS),
            Limit(run, "turnaround.most", 0, 15_000, "us; Milan v1.2 4.2.6.2.6"),
            Limit(run, drops, 0, 0, "project choice; the flood may cost requests, and nothing else is lost"),
            *(limit for stamp in ("arrival", "ingress")
              for limit in (Limit(run, f"stamp.{stamp}.least", -21, 0, early),
                            Limit(run, f"stamp.{stamp}.most", -20, 1, early))),
            *(Limit(run, f"stamp.{stamp}.{end}", -13, 13, late) for stamp in ("egress", "request")
              for end in ("least", "most")))


def by_time(run: tuple[str, ...], name: str, least: float, most: float) -> tuple[Limit, ...]:
    """A message that is owed by time: not too often, and never missing for too long, up to the run's end."""
    return (Limit(run, f"{name}.interval.least", least, most, "ms; Milan v1.2 Table 4.1"), never_long(run, name, most))


def never_long(run: tuple[str, ...], name: str, most: float) -> Limit:
    """The longest time without such a message, from the first instant at which it is owed."""
    return Limit(run, f"{name}.gap", 0, most, "ms; Milan v1.2 Table 4.1, also for the first and after the last")


def in_its_role(run: tuple[str, ...], when: str, most: float, why: str) -> tuple[Limit, ...]:
    """The right grandmaster and role in time, and up to the end: a clock that is left alone keeps its lock."""
    return tuple(Limit(run, when + what, 0, most, f"{why}; then to the end") for what in ("identity", "role"))


def partner(run: tuple[str, ...], lock: float, why: str) -> tuple[Limit, ...]:
    """The lock and what it gives, with a partner that is less easy than usual."""
    return (Limit(run, "lock", 0, lock, f"project choice; {why}"),
            *in_its_role(run, "", lock, "project choice; no later than the lock"),
            Limit(run, "offset.peak", 0, 40, "project choice; two clocks of 20 ns"),
            Limit(run, "offset.mean", -7.3, 17.3, "calculated from the stamps' errors"),
            Limit(run, "clock.steps", 0, 0, "project choice; a locked clock is steered, not stepped"))


def silence(run: tuple[str, ...]) -> tuple[Limit, ...]:
    """The grandmaster's Sync ends: the plane says so in time, does its work, and follows again when it is back."""
    timeout = "from the last pair of Sync and Follow_Up; Milan v1.2 Table 4.2"
    return (Limit(run, "tu.timeout", 0.3375, 0.5625, timeout),
            Limit(run, "grandmaster.timeout", 0.3375, 0.5625, timeout),
            never_long(run, "announce", 1500), never_long(run, "sync", 187.5),
            *in_its_role(run, "again.", 1.1, "project choice; Announce is back within 1 s and is judged at once"),
            Limit(run, "again.lock", 0, 3.5, "project choice; Announce is back within 1 s, then as `better`"))


#: Each limit says where it is from: a clause, a calculation, or "project choice" where no text sets a number. A project
#: choice asks for quality, and has room on each side of what the eight phases gave. Where a text has a number, that
#: number is the limit, so messages may be as slow as the protocol allows; `sync.to_follow_up`, for which none has one,
#: is only reported. `lock` is stricter than the protocol: Milan v1.2 4.2.6.2.4 allows five exchanges before asCapable.
#: Stamps: the plane takes an arrival at the clock before it, 0 to 20 ns early, and rebuilds a departure to 12.6 ns;
#: the PHC is read in whole ns, up to 1 ns more. The delay has half of the error of an arrival and half of that of a
#: departure, -16.3 to 6.3 ns. The servo drives (Sync arrival - origin - delay) to 0, and Sync arrives 10 ns early on
#: average, so the offset's mean is the delay's error and 10 ns.
LIMITS = (
    *(limit for run in RUNS for limit in obligations(run)),
    *partner(SLAVE, 5, "Announce and Pdelay come once a second, asCapable needs two exchanges"),
    Limit(SLAVE, "rate.width", 0, 0.45, "project choice, ppm; the media clock follows this rate"),
    Limit(SLAVE, "pdelay.error.mean", -15, 7.3, "calculated from the stamps' errors; the least is project choice"),
    Limit(SLAVE, "tu.settled", 0, 0, "calculated: tu lasts at most 2.25 s after the last step"),
    *by_time(SLAVE, "request", 900, 1500),
    *partner(SLOW, 9, "today's plane needs up to 7.2 s in eight phases"),
    *partner(REPEATS, 5, "as with the usual partner"),
    Limit(MASTER, "lock", 0, 6, "project choice; the peer's own servo needs its part"),
    *in_its_role(MASTER, "", 6, "project choice; no later than the lock"),
    Limit(MASTER, "offset.peak", 0, 40, "project choice; two clocks of 20 ns"),
    Limit(MASTER, "tu.settled", 0, 0, "calculated: tu lasts at most 2.25 s after the last step"),
    *by_time(MASTER, "request", 900, 1500),
    *by_time(MASTER, "announce", 900, 1500),
    *by_time(MASTER, "sync", 112.5, 187.5),
    Limit(MASTER, "sync.rate_error", 0, 0.1, "ppm; IEEE 802.1AS-2011 B.2.4"),
    Limit(FLOOD, "requests.bursts", 5, 5, "calculated: the flood came, one burst in each 200 ms of the last second"),
    *in_its_role(FLOOD, "", 5, "project choice; no later than the lock without the flood"),
    Limit(FLOOD, "offset.peak", 0, 100, "project choice; the lock holds in the flood"),
    *in_its_role(BETTER, "new.", 0.1, "project choice; the Announce that brings it is judged at once"),
    Limit(BETTER, "tu.on", 0, 0.1, "project choice; the timestamps are uncertain with the new grandmaster"),
    Limit(BETTER, "tu.length", 0.25, 2.75, "the least is Milan v1.2 Annex B.1.1; the most calculated: 2.25 s after the "
          "last step, and that within 0.5 s, a project choice"),
    Limit(BETTER, "new.lock", 0, 2.5, "project choice; Sync comes eight times a second"),
    Limit(LINK, "capable.off", 0, 0.01, "project choice; asCapable ends with the link, until it is back"),
    Limit(LINK, "capable.on", 0, 5, "project choice; the lock needs it"),
    Limit(LINK, "tu.on", 0, 0.5625, "calculated: the last pair came before the event; Milan v1.2 Table 4.2"),
    *in_its_role(LINK, "again.", 5, "project choice; no later than the lock"),
    Limit(LINK, "again.lock", 0, 5, "project choice; as the first lock"),
    Limit(LINK, "requests.answered+requests.excused", 12, 12, "calculated: one request in each of 12 s with a link"),
    Limit(SILENT, "quiet.announces", 0, 0, "calculated: Announce stopped too"),
    Limit(NOSYNC, "quiet.announces", 2, 3, "calculated: Announce went on, one a second for 2.5 s"),
    *silence(SILENT),
    *silence(NOSYNC),
)


def check(limits: tuple[Limit, ...], jobs: int, phases: int = 1) -> int:
    """Run each run that a limit names once in each phase, and judge its figures: a limit holds in all or is broken."""
    runs = [(run, phase) for run in RUNS for phase in range(phases) if any(limit.run == run for limit in limits)]

    def one(key: tuple[tuple[str, ...], int]) -> Run:
        """The first phase is that of a run without these options."""
        arguments = [*key[0], *(phase_options(key[1]) if key[1] else ())]
        return read(simulate(arguments), arguments)

    with ThreadPoolExecutor(jobs) as pool:
        records = dict(zip(runs, pool.map(one, runs)))
    broken = 0
    for limit in limits:
        taken = [records[limit.run, phase].figures for phase in range(phases)]
        held = all(limit.holds(figures) for figures in taken)
        got = [limit.judged(figures) for figures in taken]
        broken += not held
        print(f"  [{' ok ' if held else 'FAIL'}] {' '.join(limit.run)}: {limit.figure} "
              f"{', '.join(f'{figure.value:g}' for figure in got)} {got[0].unit}, "
              f"limits {limit.low:g} to {limit.high:g} ({limit.why})")
    for (run, phase), record in records.items():
        for fault in record.faults:
            print(f"  {' '.join(run)}, phase {phase + 1}: {fault}")
    # scripts/suite_tally.py counts this line: a check is a limit
    print(f"gptp_ab: {len(limits)} checks, {broken} failures (each a limit, over {phases} phase{'s' * (phases > 1)})")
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
    """The table's lines for one case: first how many of its runs locked at the end. One that did not, or too late for
    an offset, has no figure after the lock; it counts as none there, beside the median of the others."""
    final = next(name for name in ("again.lock", "new.lock", "lock") if name in runs[0])
    locked = sum(not blank(run, final) for run in runs)
    lines = [f"| **{case.title}** | locked in {locked} of {len(runs)} | | | |"]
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
    program, microcode = (made_by[:12] for made_by in seal("").split()[1:3])
    print(f"\nProgram {program}, microcode {microcode}. README.md, 'What it does not show', belongs to this table.")
    print(f"gptp_ab table: {len(commands())} runs complete")
    return 0


def main() -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("what", choices=("check", "table", "list"))
    parser.add_argument("--short", action="store_true", help="check: only the first run")
    parser.add_argument("--phases", type=int, default=1, choices=range(1, 9), help="check: so many of the eight")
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
    return check(tuple(limit for limit in LIMITS if limit.run == SLAVE or not arguments.short), arguments.jobs,
                 arguments.phases)


if __name__ == "__main__":
    sys.exit(main())
