# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""srptx_evidence.py - what an srptx capture must hold before srptx_grade.py's rules mean anything.

The rules grade the events a capture holds, so a capture without them would have no finding. Each check here names
something missing:

  [BENCH]  the scenario's stimulus: its holds, its fixture, its length and each peer frame due before the run's end;
  [RX]     the peer's MRPDUs: lwSRP took each one the bench sent, and no other;
  [TMR]    each participant's timers to the run's end: the periodic timer armed at each of its expiries, for 900 to
           1,500 ms (Milan v1.2 Table 4.3); the LeaveAll timer armed from reset; a Join timer armed by each MRPDU the
           adapter accepted; and every arm followed by its expiry when it is due, or for the LeaveAll timer by a new
           arm.
"""
from __future__ import annotations

from dataclasses import dataclass

from srptx_capture import APPLICATIONS, Capture, receipts

#: lwSRP counts in centiseconds: an arm inside one expires at the end of its last, so an expiry is due to one of them
TICK_MS = 10
#: the periodic timer Milan v1.2 Table 4.3 allows (docs/reference/FR_NFR.md 3.4.1)
PERIODIC_RANGE_MS = (900, 1500)


@dataclass
class Scenario:
    """What srptx.hpp's scenario() applies: the peer's frames that the rules need, by the start of their name."""

    stimulus: tuple[tuple[str, tuple[int, ...]], ...]   # (the name's start, each ms it is due; none: once, at any ms)
    run_ms: int | None = None                           # its only length, None where a shorter run is graded too
    holds: tuple[tuple[int, int], ...] = ()
    fixture: bool = False


SCENARIOS = {
    "wire": Scenario((("ACMP BIND_RX sink 0", (4000,)), ("ACMP PROBE_TX source 0", (5000,)))),
    "hold": Scenario((("ACMP PROBE_TX source 0, before the hold", (19500,)),
                      ("ACMP PROBE_TX source 1, before the hold", (19600,)),
                      ("MSRP LeaveAll, the peer", tuple(range(20000, 30000, 200))),
                      ("MVRP LeaveAll, the peer", tuple(range(20100, 30000, 200)))),
                     run_ms=40000, holds=((22000, 29000),)),
    "licence": Scenario((("MSRP Listener Ready New", (3000,)), ("MSRP Listener Ready JoinIn", (3200,)),
                         ("MSRP LeaveAll, the peer, no re-declaration", ()), ("MSRP Listener Ready Lv", (18000,))),
                        run_ms=26000, fixture=True),
}


def missing_stimulus(cap: Capture) -> list[str]:
    """Where the capture is not its scenario's: its length, hold or fixture, or a peer frame never applied."""
    want = SCENARIOS.get(cap.scenario)
    if want is None:
        return [f"[BENCH] no scenario is named {cap.scenario}"]
    run_ms = cap.doc["run_ms"]
    found = []
    if want.run_ms is not None and run_ms != want.run_ms:
        found.append(f"[BENCH] a {cap.scenario} run of {run_ms} ms, not {want.run_ms}")
    if tuple(tuple(h) for h in cap.doc["holds"]) != want.holds:
        found.append(f"[BENCH] the {cap.scenario} scenario held the MAC in {cap.doc['holds']}, not in "
                     f"{[list(h) for h in want.holds]}")
    if cap.doc["fixture"] != want.fixture:
        found.append(f"[BENCH] the {cap.scenario} scenario ran {'with' if cap.doc['fixture'] else 'without'} the "
                     "licence fixture")
    for name, due in want.stimulus:
        applied = {a["ms"] for a in cap.doc["applied"] if a["what"].startswith(name)}
        absent = [ms for ms in due if ms < run_ms and ms not in applied]
        if absent or not (due or applied):
            when = f" due at ms {absent[0]}" if absent else ""
            found.append(f"[BENCH] the {cap.scenario} scenario's {name}{when} was never applied")
    return found


def missing_receipts(cap: Capture) -> list[str]:
    """Where lwSRP did not take the peer's MRPDUs one for one."""
    found = []
    for proto in APPLICATIONS:
        sent = receipts(cap, proto)
        took = sum(1 for r in cap.doc["received"] if r["proto"] == proto and r["rc"] == 0)
        lost = next((r for r in sent if r.taken_us is None), None)
        if lost or took != len(sent):
            first = f"; the first it did not take in its turn came at ms {lost.ms}" if lost else ""
            found.append(f"[RX] {proto}: the peer sent {len(sent)} MRPDUs and lwSRP took {took}{first}")
    return found


@dataclass
class Kind:
    """How lwSRP runs one of a participant's timers (mrp_mad.c)."""

    name: str
    restarts: bool     # each expiry arms it again, at once
    replaced: bool     # an arm may replace one still pending: a received LeaveAll restarts the LeaveAll timer


KINDS = {"periodic": Kind("periodic", restarts=True, replaced=False),
         "leaveall": Kind("LeaveAll", restarts=True, replaced=True),
         "join": Kind("Join", restarts=False, replaced=False)}


def broken_chain(kind: Kind, events: list[dict], due: int | None, run_ms: int) -> str | None:
    """The first place where one timer's arms and expiries do not follow each other up to the run's end, or None. due
    is the ms of a first expiry whose arm the capture does not hold."""
    unarmed: int | None = None    # the ms of an expiry that has yet to arm its timer again
    for e in sorted(events, key=lambda t: (t["us"], t["event"] == "arm")):
        if due is not None and e["ms"] > due + TICK_MS:
            return f"was due at ms {due} and never expired"
        if unarmed is not None and e["ms"] != unarmed:
            break
        if e["event"] == "expire":
            if due is None or e["ms"] < due - TICK_MS:
                return f"expired at ms {e['ms']}, " + ("with no arm" if due is None else f"due at ms {due}")
            due, unarmed = None, e["ms"] if kind.restarts else None
        else:
            if due is not None and not kind.replaced:
                return f"was armed at ms {e['ms']} before its expiry, due at ms {due}"
            due, unarmed = (e["ms"] // TICK_MS + e["cs"]) * TICK_MS, None
    if unarmed is not None:
        return f"was not armed after its expiry at ms {unarmed}"
    if due is not None and due <= run_ms - TICK_MS:
        return f"was due at ms {due} and never expired"
    return None


def missing_timers(cap: Capture) -> list[str]:
    """Where a participant's timers are not all there to the run's end."""
    found = []
    for proto in APPLICATIONS:
        of = {kind: [t for t in cap.doc["timers"] if t["proto"] == proto and t["kind"] == kind] for kind in KINDS}
        # the bench learns the periodic timer from the LeaveAll timer's first arm, after the periodic timer's own
        first = {"periodic": cap.doc["timers_cs"]["periodic"] * TICK_MS}
        for name, kind in KINDS.items():
            broken = broken_chain(kind, of[name], first.get(name), cap.doc["run_ms"])
            if broken:
                found.append(f"[TMR] {proto}: the {kind.name} timer {broken}")
        reset = of["leaveall"][:1]
        if not reset or reset[0]["event"] != "arm" or reset[0]["ms"] != 0:
            found.append(f"[TMR] {proto}: the LeaveAll timer was not armed at reset")
        low, high = PERIODIC_RANGE_MS
        wrong = next((t for t in of["periodic"] if t["event"] == "arm" and not low <= t["cs"] * TICK_MS <= high), None)
        if wrong:
            found.append(f"[TMR] {proto}: the periodic timer was armed at ms {wrong['ms']} for "
                         f"{wrong['cs'] * TICK_MS} ms, outside {low} to {high} ms (Milan v1.2 Table 4.3)")
        accepted = [entry["ms"] for entry in cap.doc["lib"] if entry["proto"] == proto and entry["rc"] == 0]
        joins = [t["ms"] for t in of["join"] if t["event"] == "arm"]
        if accepted != joins:
            found.append(f"[TMR] {proto}: {len(joins)} Join timer arms for {len(accepted)} MRPDUs the adapter "
                         "accepted, or not each in the millisecond of its MRPDU")
    return found


def missing(cap: Capture) -> list[str]:
    """Everything the capture must hold and does not."""
    return missing_stimulus(cap) + missing_receipts(cap) + missing_timers(cap)
