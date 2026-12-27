# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The join intervals (#894's contingent ruling of 2026-11-13, item 4; #1121's rulings of 2026-12-24): JoinTime,
Milan v1.2 Table 4.3's 180 to 240 ms, is a timer value at the participant (IEEE 802.1Q-2018 10.7.4.1, 10.7.11), so
each edge is held where the texts put it. Upper: a requested transmit opportunity is on the wire within 240 ms, so
commit to commit, as the harness sees them, an interval is at most MOST_MS at each rate the port runs, 240 ms less that
rate's T_egress (the frame may wait it to leave); the same run is graded once per rate. Lower: the timer is armed at
CTRL_LOOP_JOIN_CS, at least ARMED_LEAST_CS (armed, a static check of ctrl_loop.h), and a participant makes at most
COUNT_MOST transmit opportunities in any 1.5 x JoinTime, COUNT_MS (10.7.11), counted over all its commits; no single
interval has a floor, and an interval on the wire may be under 180 ms. A participant is an interface and an MRP
application, told by its MRPDU's EtherType (MSRP or MVRP). A join interval is the time from one of its MRPDUs' commit
to the next, where that next is a frame the participant's join timer's run-out between them released (lwSRP's
on_join_timer, mrp_mad.c; the frames of the builds after it, mrpdu_grade.released, with no horizon) and neither the
participant's periodic nor its LeaveAll timer ran out between them: the transmit opportunity the join timer armed at
the first commit gave, since lwSRP arms it at a commit alone. Another participant's timers change nothing: each
run-out counts for the owner the testbench recorded at it (mrpdu_grade.recorded_owner). A run-out with nothing to send
releases nothing, and the MRPDU a later request then sends at once (its join timer idle) ends no interval. The harness
reports each group's shortest and longest and its MRP timers' run-outs by outcome (run.py, JOINS); a group with an
interval over MOST_MS at a rate, or more than COUNT_MOST commits of a participant within COUNT_MS, or a run-out whose
build is late or absent or whose owner the testbench did not record at the expiry (mrpdu_grade.FAILING), fails the run
whatever findings it records.
"""
from __future__ import annotations

from bisect import bisect_left
from pathlib import Path

import grade
import mrpdu_grade
import scenario
from tier1_rows import allowance, egress_at

#: ctrl_loop.h, which states the join timer and T_egress at each rate.
LOOP = Path(__file__).resolve().parents[3] / 'sw/firmware/ctrl/loop/ctrl_loop.h'
#: Table 4.3's JoinTime range, in ms (FR_NFR.md 3.4.1).
JOIN_TIME_MS = (180.0, 240.0)
#: T_egress at each rate the port runs, ctrl_loop.h's CTRL_LOOP_T_EGRESS_<rate>_MS, in ms: a commit's frame is on the
#: wire within it at that rate.
EGRESS_MS = egress_at(LOOP.read_text())
#: The most a join interval is held to commit to commit at each rate: JoinTime's 240 ms less that rate's T_egress
#: (#894's egress ruling of 2026-11-13, item 1; #1121's rulings of 2026-12-24).
MOST_MS = {mbps: JOIN_TIME_MS[1] - ms for mbps, ms in EGRESS_MS.items()}
#: The least the join timer may be armed at, in cs: JoinTime's 180 ms.
ARMED_LEAST_CS = int(JOIN_TIME_MS[0]) // 10
#: At most COUNT_MOST of a participant's commits in any COUNT_MS, 1.5 x JoinTime's least (802.1Q-2018 10.7.11).
COUNT_MOST, COUNT_MS = 3, 1.5 * JOIN_TIME_MS[0]
#: The MRP applications by their MRPDUs' EtherType (IEEE 802.1Q-2018 Table 10-2, 35.2.2.1).
APPLICATIONS = {0x22EA: 'MSRP', 0x88F5: 'MVRP'}
#: The lwSRP callbacks a timer's run-out enters (mrp_mad.c): the join timer's, and the two whose MRPDUs are not join's.
JOIN, OTHERS = 'on_join_timer', ('on_pt_timer', 'on_la_timer')


def released(log: grade.Log) -> dict[tuple[int, str], int]:
    """Each MRPDU a join timer's run-out released, late or not, by its commit's bus cycle and its participant, the
    timer's owner: the latest such run-out's (mrpdu_grade.released, which has no horizon). A run-out with no owner
    recorded, which fails the run, counts for every participant its commits carry, so that its intervals still show."""
    at, out = mrpdu_grade.sends(log)[1], {}
    for entry in sorted(c for c, name in log.entries if name == JOIN):
        owner = mrpdu_grade.recorded_owner(log, entry)
        for frame in mrpdu_grade.released(log, entry):
            out |= {(frame[0], who): entry for who in ([owner] if owner else at.get(frame, ()))}
    return out


def other_timers(log: grade.Log, who: str) -> list[int]:
    """The run-outs of a participant's own periodic and LeaveAll timers, by bus cycle, in order."""
    return sorted(c for c, name in log.entries if name in OTHERS and log.owners.get((c, name)) == who)


def commits(log: grade.Log) -> dict[str, list[int]]:
    """Each participant's (`if<n> MSRP`) MRPDU commits, by bus cycle, in order."""
    srp = scenario.CH['srp']
    sent: dict[str, list[int]] = {}
    for cycle, ch, interface, frame in log.tx:
        kind = APPLICATIONS.get(frame[12] << 8 | frame[13]) if ch == srp and len(frame) > 14 else None
        if kind:
            sent.setdefault(f'if{interface} {kind}', []).append(cycle)
    return {who: sorted(cycles) for who, cycles in sent.items()}


def crowded(log: grade.Log) -> list[dict]:
    """Each run of COUNT_MOST + 1 commits of a participant within COUNT_MS: its participant, its span in ms and the
    bus cycle it ended."""
    out = []
    for who, cycles in commits(log).items():
        for a, b in zip(cycles, cycles[COUNT_MOST:]):
            if (b - a) * 1000 / log.sys_hz < COUNT_MS:
                out.append(dict(who=who, ms=round((b - a) * 1000 / log.sys_hz, 3), end_sys=b))
    return out


def armed(text: str) -> list[str]:
    """Where ctrl_loop.h arms the join timer under JoinTime's least (a static check)."""
    cs = allowance(text, 'CTRL_LOOP_JOIN_CS')
    return [] if cs >= ARMED_LEAST_CS else [f'ctrl_loop.h arms the join timer at {cs} cs, under {ARMED_LEAST_CS} cs']


def intervals(log: grade.Log) -> list[tuple[float, str, int]]:
    """Each join interval of the log in ms, with its participant (`if<n> MSRP`) and the bus cycle it ended."""
    by = released(log)
    out = []
    for who, cycles in commits(log).items():
        others = other_timers(log, who)
        for a, b in zip(cycles, cycles[1:]):
            if a < by.get((b, who), a) and bisect_left(others, b) == bisect_left(others, a):
                out.append(((b - a) * 1000 / log.sys_hz, who, b))
    return sorted(out)


def held(log: grade.Log) -> dict:
    """The group's join intervals: how many, the shortest and the longest in ms, and each over MOST_MS at a rate,
    with the rate; each run of more than COUNT_MOST commits of a participant within COUNT_MS (crowded); every MRP
    timer's run-out by its outcome (mrpdu_grade.resolve, no horizon), each late or absent one named with its timer, its
    time, its owner, the owner's transmit opportunity (mrpdu_grade.anchor) and how far the owner's first frame or the
    first build, or the log's end, lies past that, and each unowned one with whether the testbench recorded its owner
    unresolved or recorded none; and every LeaveAll timer's run-out by its owner's LeaveAll (mrpdu_grade.leave_alls),
    each skipped, late, absent or unowned one named."""
    every = intervals(log)
    over = [dict(ms=round(ms, 3), who=who, end_sys=end, mbps=mbps, most=most)
            for mbps, most in MOST_MS.items() for ms, who, end in every if ms > most]
    last = mrpdu_grade.index(log)[3]
    ms = lambda cycle: round(cycle * 1000 / log.sys_hz, 3)
    runs, failing = dict.fromkeys(mrpdu_grade.OUTCOMES, 0), []
    for entry, kind, outcome in mrpdu_grade.outcomes(log):
        runs[outcome] += 1
        if outcome in mrpdu_grade.FAILING:
            # from its owner's first transmit opportunity, to what its late judgement rests on (mrpdu_grade.settle), or
            # the log's end
            start = mrpdu_grade.anchor(log, entry)
            at, by = mrpdu_grade.late_at(log, entry) if outcome == 'late' else (None, 'owner')
            after = at if at is not None else last
            failing.append(dict(kind=kind, outcome=outcome, by=by, who=mrpdu_grade.recorded_owner(log, entry),
                                at_ms=ms(entry), from_ms=ms(start),
                                after_ms=round((after - start) * 1000 / log.sys_hz, 3),
                                **({'recorded': any((entry, n) in log.owners for n in mrpdu_grade.TIMERS)}
                                   if outcome == 'unowned' else {})))
    alls = mrpdu_grade.leave_alls(log)
    leave_all = dict(runs={o: sum(1 for r in alls if r['outcome'] == o) for o in mrpdu_grade.LEAVE_ALL_OUTCOMES},
                     failing=[dict(outcome=r['outcome'], who=r.get('who'), at_ms=ms(r['at']),
                                   recorded=r.get('recorded', True),
                                   **{f'{k}_ms': ms(r[k]) for k in ('opportunity', 'first', 'sent')
                                      if r.get(k) is not None})
                              for r in alls if r['outcome'] in mrpdu_grade.LEAVE_ALL_FAILING])
    return dict(count=len(every), shortest=round(every[0][0], 3) if every else None,
                longest=round(every[-1][0], 3) if every else None, over=over, crowded=crowded(log), runs=runs,
                failing=failing,
                leave_all=leave_all)


def misses(results: list[dict]) -> list[str]:
    """Each interval over its rate's bound, each run of commits too close and a join timer armed too short, as run.py's
    findings name them."""
    joins = [(g['group'], g['passes'].get('joins', {})) for g in results]
    return ([f"{name}: a join interval of {o['ms']:.3f} ms ({o['who']}), over {o['most']} ms at {o['mbps']} Mb/s"
             for name, j in joins for o in j.get('over', [])] +
            [f"{name}: {COUNT_MOST + 1} commits of {o['who']} within {o['ms']:.3f} ms, under {COUNT_MS} ms"
             for name, j in joins for o in j.get('crowded', [])] + armed(LOOP.read_text()))


def bounds_line() -> str:
    """The longest interval held at each rate, as run.py's JOINS lines print it."""
    return ', '.join(f'{most} ms at {mbps} Mb/s' for mbps, most in MOST_MS.items())
