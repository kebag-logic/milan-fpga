# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""srptx_evidence.py - what an srptx capture must hold before srptx_grade.py's rules mean anything.

The rules grade the events a capture holds, so a capture without them would have no finding. Each check here names
something missing or wrong:

  [BENCH]  the scenario's stimulus: its holds, its fixture, its length, and each peer frame due before the run's end,
           with what it says: its message, stream, event and state; and the transmit opportunities, which hold as many
           MRPDUs as the adapter accepted;
  [RX]     the peer's MRPDUs: lwSRP took each one the bench sent, and no other;
  [TMR]    each participant's timers to the run's end (KINDS): every arm followed by its expiry in its centisecond; the
           periodic and the LeaveAll timer armed again at each expiry, and running as long as Milan v1.2 Table 4.3
           allows; the LeaveAll timer armed again at each received LeaveAll, and while it is pending by nothing else; a
           Join timer armed by each MRPDU the adapter accepted.

They are there to refuse a wrong product and a capture that lost events, not one rewritten by hand.
"""
from __future__ import annotations

from dataclasses import dataclass

from srptx_capture import APPLICATIONS, MSRP_NAMES, Capture, Malformed, leave_alls_taken, receipts, walk

#: lwSRP counts in centiseconds: an arm inside one expires at the end of its last
TICK_MS = 10
#: the ACMP messages the scenarios send (IEEE 1722.1-2021 Table 8-1, Milan v1.2 5.5.2.2)
ACMP = {0: "PROBE_TX", 6: "BIND_RX"}


@dataclass
class Peer:
    """A peer's stimulus: the start of its name in srptx.hpp, what it must say (says), and each ms it is due, none for
    once at any ms."""

    name: str
    says: str
    due: tuple[int, ...] = ()


@dataclass
class Scenario:
    """What srptx.hpp's scenario() applies, as far as the rules need it."""

    peers: tuple[Peer, ...]
    run_ms: int                                         # its length, unless the run was given another
    holds: tuple[tuple[int, int], ...] = ()
    fixture: bool = False


MSRP_LEAVE_ALL = "MSRP LeaveAll of types 1, 2, 3, 4"
SCENARIOS = {
    "wire": Scenario((Peer("ACMP BIND_RX sink 0", "ACMP BIND_RX", (4000,)),
                      Peer("ACMP PROBE_TX source 0", "ACMP PROBE_TX of source 0", (5000,))),
                     run_ms=600000),
    "hold": Scenario((Peer("ACMP PROBE_TX source 0, before the hold", "ACMP PROBE_TX of source 0", (19500,)),
                      Peer("ACMP PROBE_TX source 1, before the hold", "ACMP PROBE_TX of source 1", (19600,)),
                      Peer("MSRP LeaveAll, the peer", MSRP_LEAVE_ALL, tuple(range(20000, 30000, 200))),
                      Peer("MVRP LeaveAll, the peer", "MVRP LeaveAll of types 1", tuple(range(20100, 30000, 200)))),
                     run_ms=40000, holds=((22000, 29000),)),
    "licence": Scenario((Peer("MSRP Listener Ready New", "MSRP Listener {sid} New Ready", (3000,)),
                         Peer("MSRP Listener Ready JoinIn", "MSRP Listener {sid} JoinIn Ready", (3200,)),
                         Peer("MSRP LeaveAll, the peer, no re-declaration", MSRP_LEAVE_ALL),
                         Peer("MSRP Listener Ready Lv", "MSRP Listener {sid} Lv Ready", (18000,))),
                        run_ms=26000, fixture=True),
}


def says(frame: bytes) -> str:
    """What a peer frame says, read from its bytes alone."""
    if frame[12:15] == b"\x22\xf0\xfc" and len(frame) >= 52:
        kind = ACMP.get(frame[15] & 0xF, "message")
        return f"ACMP {kind} of source {int.from_bytes(frame[50:52], 'big')}" if kind == "PROBE_TX" else f"ACMP {kind}"
    proto = next((p for p, a in APPLICATIONS.items() if frame[12:14].hex() == f"{a['ethertype']:04x}"), None)
    if proto is None:
        return "no MRPDU"
    try:
        messages, _ = walk(proto, frame[14:])
    except Malformed as error:
        return f"a malformed MRPDU ({error})"
    vectors = [(m.kind, v) for m in messages for v in m.vectors]
    if all(v.leave_all and not v.events for _, v in vectors):
        return f"{proto} LeaveAll of types {', '.join(str(kind) for kind, _ in vectors)}"
    words = []
    for kind, v in vectors:
        ready = " Ready" if proto == "MSRP" and kind == 3 and v.raw[-1] >> 6 == 2 else ""    # 35.2.2.7.2
        words.append(f"{MSRP_NAMES[kind] if proto == 'MSRP' else 'VID'} {v.first.hex()} {' '.join(v.events)}{ready}")
    return f"{proto} {', '.join(words)}"


def wrong_stimulus(cap: Capture, given_ms: int | None) -> list[str]:
    """Where the capture is not its scenario's: its length, hold or fixture, or a peer frame never applied or not
    saying what the scenario sends."""
    want = SCENARIOS.get(cap.scenario)
    if want is None:
        return [f"[BENCH] no scenario is named {cap.scenario}"]
    run_ms = cap.doc["run_ms"]
    found = []
    if run_ms != (given_ms or want.run_ms):
        found.append(f"[BENCH] a {cap.scenario} run of {run_ms} ms, not {given_ms or want.run_ms}")
    if tuple(tuple(h) for h in cap.doc["holds"]) != want.holds:
        found.append(f"[BENCH] the {cap.scenario} scenario held the MAC in {cap.doc['holds']}, not in "
                     f"{[list(h) for h in want.holds]}")
    if cap.doc["fixture"] != want.fixture:
        found.append(f"[BENCH] the {cap.scenario} scenario ran {'with' if cap.doc['fixture'] else 'without'} the "
                     "licence fixture")
    for peer in want.peers:
        applied = {a["ms"]: bytes.fromhex(a["hex"]) for a in cap.doc["applied"] if a["what"].startswith(peer.name)}
        absent = [ms for ms in peer.due if ms < run_ms and ms not in applied]
        if absent or not (peer.due or applied):
            when = f" due at ms {absent[0]}" if absent else ""
            found.append(f"[BENCH] the {cap.scenario} scenario's {peer.name}{when} was never applied")
        expected = peer.says.format(sid=cap.doc["talker_sid"])
        other = next((ms for ms, frame in applied.items() if says(frame) != expected), None)
        if other is not None:
            found.append(f"[BENCH] the {cap.scenario} scenario's {peer.name} at ms {other} is {says(applied[other])}, "
                         f"not {expected}")
    return found


def missing_receipts(cap: Capture) -> list[str]:
    """Where lwSRP did not take the peer's MRPDUs one for one. Equal MRPDUs cannot be told apart, so a finding names
    the place in the order where the two part, not the MRPDU that was lost."""
    found = []
    for proto in APPLICATIONS:
        sent = receipts(cap, proto)
        took = sum(1 for r in cap.doc["received"] if r["proto"] == proto and r["rc"] == 0)
        at = next((k for k, r in enumerate(sent) if r.taken_us is None), None)
        if at is not None or took != len(sent):
            where = f"; they part at MRPDU {at + 1}, sent at ms {sent[at].ms}" if at is not None else ""
            found.append(f"[RX] {proto}: the peer sent {len(sent)} MRPDUs and lwSRP took {took}{where}")
    return found


def missing_opportunities(cap: Capture) -> list[str]:
    """Where the recorded transmit opportunities do not hold the MRPDUs the adapter accepted."""
    found = []
    for proto in APPLICATIONS:
        held = sum(o[3] for o in cap.doc["opportunities"] if o[1] == proto)
        accepted = sum(1 for entry in cap.doc["lib"] if entry["proto"] == proto and entry["rc"] == 0)
        if held != accepted:
            found.append(f"[BENCH] {proto}: the recorded transmit opportunities hold {held} MRPDUs, and the adapter "
                         f"accepted {accepted}")
    return found


@dataclass
class Kind:
    """How lwSRP runs one of a participant's timers (mrp_mad.c), and how long Milan v1.2 Table 4.3 lets it run
    (docs/reference/FR_NFR.md 3.4.1), None for the Join timer, whose frames srptx_grade.py times."""

    name: str
    range_ms: tuple[int, int] | None = None


KINDS = {"periodic": Kind("periodic", (900, 1500)), "leaveall": Kind("LeaveAll", (9500, 15500)), "join": Kind("Join")}


def broken_chain(kind: Kind, events: list[dict], run_ms: int, replaced_at: list[float]) -> str | None:
    """The first place where one timer's arms and expiries do not follow each other as they must up to the run's end,
    or None. An arm may replace a pending one only at a time in replaced_at. The bench learns the periodic timer after
    its first arm, so that one's expiry has no due time, only the range."""
    armed, due = 0, None                    # the ms of the last arm, and of the expiry it makes due
    unseen = kind.name == "periodic"        # the first arm is not in the capture
    unarmed: int | None = None              # the ms of an expiry that has yet to arm its timer again
    for e in sorted(events, key=lambda t: (t["us"], t["event"] == "arm")) + [{"ms": run_ms + 1, "event": "end"}]:
        if due is not None and e["ms"] >= due + TICK_MS or e["event"] == "end" and due is not None and due <= run_ms:
            return f"was due at ms {due} and never expired"
        if unarmed is not None and e["ms"] != unarmed:
            return f"was not armed after its expiry at ms {unarmed}"
        if (unseen or due is not None) and kind.range_ms and e["ms"] > armed + kind.range_ms[1]:
            return f"had not expired by ms {armed + kind.range_ms[1]}, armed at ms {armed} (Milan v1.2 Table 4.3: at " \
                   f"most {kind.range_ms[1]} ms)"
        if e["event"] == "arm":
            if due is not None and e["us"] not in replaced_at or unseen:
                return f"was armed at ms {e['ms']} before its expiry" + ("" if due is None else f", due at ms {due}")
            armed, due, unarmed = e["ms"], (e["ms"] // TICK_MS + e["cs"]) * TICK_MS, None
        elif e["event"] == "expire":
            if not unseen and (due is None or e["ms"] < due):
                return f"expired at ms {e['ms']}, " + ("with no arm" if due is None else f"due at ms {due}")
            ran = e["ms"] - armed
            if kind.range_ms and ran < kind.range_ms[0]:
                return f"ran {ran} ms to ms {e['ms']} (Milan v1.2 Table 4.3: at least {kind.range_ms[0]} ms)"
            due, unseen, unarmed = None, False, e["ms"] if kind.range_ms else None
    return None


def wrong_arms(proto: str, periodic: list[dict], leave_all: list[dict], taken: list[float]) -> list[str]:
    """Where an arm of one participant is wrong, or missing, though no expiry shows it before the run's end: a periodic
    arm for a time outside its range, and a peer's LeaveAll, taken at one of the times in taken, that did not restart
    the LeaveAll timer."""
    found = []
    low, high = (ms // TICK_MS for ms in KINDS["periodic"].range_ms)
    outside = next((t for t in periodic if t["event"] == "arm" and not low <= t["cs"] <= high), None)
    if outside:
        found.append(f"[TMR] {proto}: the periodic timer was armed at ms {outside['ms']} for {outside['cs']} cs (Milan "
                     f"v1.2 Table 4.3: {low} to {high} cs)")
    armed = {t["us"] for t in leave_all if t["event"] == "arm"}
    unarmed = [us for us in taken if us not in armed]
    if unarmed:
        found.append(f"[TMR] {proto}: {len(unarmed)} of the peer's {len(taken)} LeaveAlls did not restart the LeaveAll "
                     f"timer, the first at ms {unarmed[0] / 1000:.3f} (IEEE 802.1Q-2018 Table 10-5: rLA! does)")
    return found


def missing_timers(cap: Capture) -> list[str]:
    """Where a participant's timers are not all there to the run's end, or run too long or too short."""
    found = []
    for proto in APPLICATIONS:
        of = {kind: [t for t in cap.doc["timers"] if t["proto"] == proto and t["kind"] == kind] for kind in KINDS}
        taken = leave_alls_taken(cap, proto)
        found += wrong_arms(proto, of["periodic"], of["leaveall"], taken)
        for name, kind in KINDS.items():
            broken = broken_chain(kind, of[name], cap.doc["run_ms"], taken if name == "leaveall" else [])
            if broken:
                found.append(f"[TMR] {proto}: the {kind.name} timer {broken}")
        reset = of["leaveall"][:1]
        if not reset or reset[0]["event"] != "arm" or reset[0]["ms"] != 0:
            found.append(f"[TMR] {proto}: the LeaveAll timer was not armed at reset")
        accepted = [entry["ms"] for entry in cap.doc["lib"] if entry["proto"] == proto and entry["rc"] == 0]
        joins = [t["ms"] for t in of["join"] if t["event"] == "arm"]
        if accepted != joins:
            found.append(f"[TMR] {proto}: {len(joins)} Join timer arms for {len(accepted)} MRPDUs the adapter "
                         "accepted, or not each in the millisecond of its MRPDU")
    return found


def missing(cap: Capture, given_ms: int | None = None) -> list[str]:
    """Everything the capture must hold and does not."""
    return wrong_stimulus(cap, given_ms) + missing_opportunities(cap) + missing_receipts(cap) + missing_timers(cap)
