#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""srptx_grade.py - the split build's SRP transmit path, graded at the wire (#867, #665).

Reads what twin_split.cpp --srptx records (srptx.hpp) and grades it. srptx_capture.py matches each event to the
frame that carries it; the rules on it stand here:

  [BENCH] [RX] [TMR]  the capture holds its scenario's stimulus, the peer's MRPDUs as lwSRP took them, and every
          participant's timers to the run's end (srptx_evidence.py): without them the rules below have nothing to
          grade.
  [WIRE]  every MSRP and MVRP frame the MAC sent is a well-formed MRPDU (IEEE 802.1Q-2018 10.8.1, 10.8.2):
          ProtocolVersion, AttributeType and AttributeLength, AttributeListLength (MSRP, 35.2.2.x), each
          vector, each AttributeList EndMark and the PDU EndMark, at most 1,500 octets and the frame at most
          1,500 bytes (#665, the decoded SRP comparison's rule); one Message per AttributeType (lwSRP PR #18;
          10.8.1.2); no attribute value twice in one MRPDU; a LeaveAll on every AttributeType of its
          application (10.7.9: one LeaveAll state machine a participant; 10.8.2.6: a LeaveAllEvent applies
          to its Message's AttributeType); the group address and EtherType of its application (MSRP
          35.2.2.1/.2, MVRP 11.2.3.1.3 and Table 10-1).
  [SA]    every MRPDU's source address is the port's MAC from the first frame after reset (#839; IEEE
          802.1AC-2016 11.1).
  [TIME]  each participant's transmit opportunities at egress (IEEE 802.1Q-2018 10.7.4, 10.7.11, Table 10-7,
          Milan v1.2 Table 4.3's values), each bound widened by the approved service allowance T_svc = 20 ms
          (#867 item 3; #665, the owner's ruling of 2026-11-06): no four in 1.5 x JoinTime less T_svc; each
          transmit opportunity a Join timer sends within JoinTime's range (180 to 240 ms) of the one before,
          widened by T_svc on each side (160 to 260 ms; 10.7.4.1, 10.7.11), a Join timer's being the one with
          no request between that timer's expiry and it (mark_join); each request answered within JoinTime
          (10.7.11, a point-to-point participant; Milan v1.2 4.2.7.1.1 and docs/reference/FR_NFR.md 3.4.1 for its
          value) by a frame lwSRP built after it, a request being an expiry of lwSRP's periodic or LeaveAll timer,
          or the arrival of a peer's LeaveAll (requests; it names those the capture does not date), counted from
          the end of a hold that began within the bound, and built within JoinTime also in the hold, as long as the
          adapter refuses nothing; the answer to the LeaveAll timer carrying the LeaveAll, and the one to a peer's
          LeaveAll every value the application declares (Table 10-3, rLA!);
          after a New, or a declaration's first message, the attribute's next message within JoinTime; each
          LeaveAll within LeaveAllTime to 1.5 x LeaveAllTime (10.7.4.3) of the last, or of a received one
          (rLA!, Table 10-5), the transmit opportunity's wait (JoinTime) added, and none missing at the
          run's end.
  [TX]    every MRPDU the adapter accepted from lwSRP left the MAC, byte for byte, in the order accepted,
          and nothing else did; with the MAC held, the adapter saw the SRP transmit ring full, and the MRPDU it
          refused was the next one it sent.
  [608]   the licence scenario: a peer's withdrawal after its LeaveAll stops the talker at the LeaveTime
          deadline that LeaveAll started, not one the withdrawal restarted (#608; Table 10-4: LV/rLv! is no
          transition; Milan v1.2 4.2.7.2.2 changes only IN/rLv!), and the stream frames stop with it.
  [LIC]   the licence scenario: at every millisecond the policer's stream gate holds exactly the LICENCE
          the firmware last wrote, the AAF talker's gate opens only under source 0's, and no stream frame
          leaves while no source holds one (#867 item 6).
  [SID]   the licence scenario: a stream leaves, and every stream frame's AVTPDU stream_id is one a Talker
          Advertise the split declared carries: the datapath stamps SRC_SID_HI:SRC_SID_LO, which the firmware
          writes before the source's DA_GATE bit opens (#905; KL_mbx_pkg.sv SRC_SID_LO).

The licence scenario runs the srptx.hpp fixture (source 0 allocated at SRP creation), and every finding of
that scenario names it.

Measurements: the egress interval error per MRP timer (JoinTime, periodic, LeaveAll; and LeaveTime in the
licence scenario), in us, min/mean/max over N: each egress interval less the interval its timer was armed
with, and each frame's egress after its timer's expiry; and the frames per transmit opportunity.

  srptx_grade.py CAPTURE [--ms N] [--report OUT.json]  grade; exit 1 on any finding, and on a run that is not as long
                                                       as its scenario, or as N ms
  srptx_grade.py CAPTURE --make-plant NAME --out OUT   write a planted copy (srptx_plants.py)
  srptx_grade.py CAPTURE --plant NAME                  the planted capture must be refused by NAME's words,
                                                       or for a control (srptx_plants.WITHIN) graded clean
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "sw/firmware/ctrl/test"))
import srp_wire_compare as swc  # noqa: E402
from srptx_capture import (  # noqa: E402
    APPLICATIONS, DECLARING, Capture, Mrpdu, answer, applied_ms, asks_anew, declared_before, label, leave_alls_taken,
    load, requests, walk)
from srptx_evidence import missing  # noqa: E402

#: the approved service allowance, T_svc = 20 ms, which widens every [TIME] bound and the [608] window (#867
#: item 3; #665: the owner's ruling of 2026-11-06 sets the SRP/MRP bound to T_svc, no longer min(T_svc, 10 % of the
#: shortest JoinTime) = 18 ms)
SVC_MS = 20
#: IEEE 802.1Q-2018 Table 10-7 as Milan v1.2 Table 4.3 sets it, and the adapter configures it (srp_mbx.c)
JOIN_MS = 200
LEAVE_MS = 5000
LEAVE_ALL_MS = 10000
PERIODIC_MS = 1000
#: the JoinTime Milan v1.2 Table 4.3 allows, 180 to 240 ms (docs/reference/FR_NFR.md 3.4.1)
JOIN_RANGE_MS = (180, 240)
#: lwSRP's timer resolution, one centisecond (docs/reference/FR_NFR.md 3.4.1)
RESOLUTION_MS = 10
RATE_WINDOW_MS = 3 * JOIN_MS // 2 - SVC_MS
JOIN_FOLLOW_MS = JOIN_MS + SVC_MS
#: a Join timer's transmit opportunity after the one before it (IEEE 802.1Q-2018 10.7.4.1, 10.7.11): JoinTime's
#: range widened by T_svc on each side, as LeaveAll's is
JOIN_BOUNDS_MS = (JOIN_RANGE_MS[0] - SVC_MS, JOIN_RANGE_MS[1] + SVC_MS)
LEAVE_ALL_BOUNDS_MS = (LEAVE_ALL_MS - JOIN_MS - SVC_MS, 3 * LEAVE_ALL_MS // 2 + JOIN_MS + SVC_MS)
#: a modeled millisecond's RTL time, which the time base assumes is under one millisecond (srptx.hpp)
MS_US = 1000.0
MRPDU_MAX = 1500
FRAME_MAX = 1500
#: how long after a periodic or LeaveAll timer's expiry its frame may leave and still be that timer's, which
#: serves the measurement only
ATTRIBUTE_MS = 100
FIXTURE = " (the licence scenario's fixture: source 0 allocated at SRP creation)"


# ---- [WIRE] and [SA] --------------------------------------------------------------

def grade_wire(cap: Capture) -> list[str]:
    """Each MRPDU's 10.8.1/10.8.2 form, its size, its group address, one Message per AttributeType, no value
    twice and its LeaveAll on every AttributeType of its application."""
    found = []
    for f in cap.mrpdus:
        where = f"[WIRE] {f.proto} frame at ms {f.ms}"
        if f.error:
            found.append(f"{where}: {f.error}")
            continue
        app = APPLICATIONS[f.proto]
        _, length = walk(f.proto, f.frame[14:])
        if length > MRPDU_MAX or 14 + length > FRAME_MAX:
            found.append(f"{where}: an MRPDU of {length} octets in a frame of {14 + length} bytes, past "
                         f"{MRPDU_MAX} octets and the {FRAME_MAX}-byte frame")
        if f.frame[:6].hex() != app["group"]:
            found.append(f"{where}: sent to {f.frame[:6].hex()}, not the {f.proto} group address {app['group']}")
        if f.proto == "MSRP":
            try:
                swc.decode_frame(f.frame[:14 + length])
            except swc.Malformed as error:
                found.append(f"{where}: the clause 10.8 decoder refuses it: {error}")
        kinds = [m.kind for m in f.messages]
        for kind in sorted({k for k in kinds if kinds.count(k) > 1}):
            found.append(f"{where}: {kinds.count(kind)} Messages of AttributeType {kind}, not one per "
                         "AttributeType (lwSRP PR #18; IEEE 802.1Q-2018 10.8.1.2)")
        seen: dict[tuple[int, str], int] = {}
        for kind, value, _ in f.values():
            seen[(kind, value)] = seen.get((kind, value), 0) + 1
        for (kind, value), n in sorted(seen.items()):
            if n > 1:
                found.append(f"{where}: {label(f.proto, kind, value)} declared {n} times in one MRPDU")
        la = f.leave_all_types()
        if la and la != set(app["types"]):
            found.append(f"{where}: a LeaveAll on AttributeTypes {sorted(la)}, not on every {f.proto} "
                         f"AttributeType {sorted(app['types'])} (IEEE 802.1Q-2018 10.7.9, 10.8.2.6)")
    return found


def grade_source(cap: Capture) -> tuple[list[str], dict]:
    """Every MRPDU from the port's MAC, from the first after reset (#839)."""
    mac = cap.doc["port_mac"]
    found = [f"[SA] {f.proto} frame at ms {f.ms} from {f.frame[6:12].hex()}, not the port's MAC {mac} (#839; "
             "IEEE 802.1AC-2016 11.1)" for f in cap.mrpdus if f.frame[6:12].hex() != mac]
    if not cap.mrpdus:
        found.append("[SA] no MRPDU left the MAC")
    first = cap.mrpdus[0].ms if cap.mrpdus else None
    return found, {"first_mrpdu_ms": first, "mrpdus": len(cap.mrpdus)}


# ---- [TIME] ------------------------------------------------------------------------

def grade_time(cap: Capture) -> tuple[list[str], dict]:
    """Each participant's transmit opportunities at egress against 10.7.4 and Table 10-7, each bound widened
    by T_svc, and what grade_requests measured. A frame queued behind a hold is graded only as a request's answer."""
    found, requested = [], {}
    join_low, join_high = JOIN_BOUNDS_MS
    for proto in APPLICATIONS:
        frames = [f for f in cap.mrpdus if f.proto == proto and not f.error and not cap.queued(f)]
        for a, b in zip(frames, frames[3:]):
            if (b.us - a.us) / 1000 < RATE_WINDOW_MS and not cap.held(a.ms, b.ms):
                found.append(f"[TIME] {proto}: four transmit opportunities in {(b.us - a.us) / 1000:.3f} ms from ms "
                             f"{a.ms}, inside 1.5 x JoinTime less T_svc ({RATE_WINDOW_MS} ms; IEEE 802.1Q-2018 "
                             "10.7.4.1)")
        # each transmit opportunity a Join timer sent, against the one before it (10.7.4.1: jointimer spaces
        # transmit opportunities)
        anew = asks_anew(frames)
        for k, gap in join_intervals(cap, frames):
            f = frames[k]
            if gap / 1000 < join_low or (gap / 1000 > join_high and k not in anew):
                found.append(f"[TIME] {proto}: a Join timer's transmit opportunity at ms {f.ms}, {gap / 1000:.3f} ms "
                             f"after the one before, outside JoinTime's range widened by T_svc ({join_low} to "
                             f"{join_high} ms; IEEE 802.1Q-2018 10.7.4.1, 10.7.11, Table 10-7; Milan v1.2 Table 4.3)")
        late, requested[proto] = grade_requests(cap, proto)
        found += late
        # after a New, or a declaration's first message, the next message of the attribute (Table 10-3:
        # VN, AN, AA and VP each send again at the next transmit opportunity)
        history: dict[tuple[int, str], list[tuple[Mrpdu, str]]] = {}
        for f in frames:
            for kind, value, event in f.values():
                history.setdefault((kind, value), []).append((f, event))
        for (kind, value), msgs in sorted(history.items()):
            for k, (f, event) in enumerate(msgs):
                first = event in DECLARING and (k == 0 or msgs[k - 1][1] in ("Lv", "Mt"))
                if event != "New" and not first:
                    continue
                later = msgs[k + 1][0] if k + 1 < len(msgs) else None
                until = later.us / 1000 if later else cap.doc["run_ms"]
                if until - cap.counts_from(f.us / 1000, JOIN_FOLLOW_MS) > JOIN_FOLLOW_MS:
                    nxt = f"at ms {later.ms}" if later else "never"
                    found.append(f"[TIME] {label(proto, kind, value)}: its {event} at ms {f.ms} followed {nxt}, past "
                                 f"JoinTime + T_svc ({JOIN_FOLLOW_MS} ms; IEEE 802.1Q-2018 10.7.4.1, Table 10-3)")
        found += grade_leave_alls(cap, proto, [f for f in frames if f.leave_all_types()])
    return found, requested


def grade_leave_alls(cap: Capture, proto: str, sent: list[Mrpdu]) -> list[str]:
    """Each LeaveAll within LeaveAllTime's bounds of the last one, sent or received (Table 10-5 restarts the timer at
    either), or of reset. A peer's LeaveAll, or the run's end, that comes past the upper bound shows a LeaveAll the
    participant owed before it."""
    found = []
    low, high = LEAVE_ALL_BOUNDS_MS
    events = [(f.us, "sent", f"its LeaveAll at ms {f.ms}") for f in sent]
    events += [(us, "received", f"the peer's LeaveAll at ms {us / 1000:.3f}") for us in leave_alls_taken(cap, proto)]
    events.append((cap.doc["run_ms"] * 1000.0, "end", f"the run's end at ms {cap.doc['run_ms']}"))
    last, why = 0.0, "reset"
    for us, kind, what in sorted(events):
        gap = us / 1000 - last
        if us / 1000 - cap.counts_from(last, high) > high or (kind == "sent" and gap < low):
            found.append(f"[TIME] {proto}: {what} {gap:.3f} ms after the last LeaveAll ({why}), outside {low} to "
                         f"{high} ms (IEEE 802.1Q-2018 10.7.4.3, Table 10-7, plus JoinTime and T_svc)")
        last, why = us / 1000, kind
    return found


def grade_requests(cap: Capture, proto: str) -> tuple[list[str], dict]:
    """Each request answered by a transmit opportunity within JoinTime: at the MAC, from the end of a hold that began
    within it, and in lwSRP, which a hold does not stop (builds_from). The answer to a LeaveAll timer's expiry carries
    the LeaveAll, unless a peer's came first and took it back (rLA!, Table 10-5); the answer to a peer's LeaveAll
    declares every value the application then declares, or withdraws it: an In or an Mt does neither, as it reports the
    Registrar's state alone (10.7.6.5). With how many were graded, how many of those from a hold's end, how many the
    run's end cut off, and the longest answer no hold delayed."""
    found = []
    graded = held = cut_off = 0
    longest = 0.0
    peers = leave_alls_taken(cap, proto)
    for r in requests(cap, proto):
        f = answer(cap, proto, r)
        until = f.us / 1000 if f else cap.doc["run_ms"]
        came = r.us / 1000
        start = cap.counts_from(came, JOIN_FOLLOW_MS)
        if f is None and until - start <= JOIN_FOLLOW_MS:
            cut_off += 1
            continue
        graded += 1
        if start > came and until >= start:
            held += 1
        else:
            longest = max(longest, until - came)
        if until - start > JOIN_FOLLOW_MS:
            then = f"followed at ms {f.ms}, {until - came:.3f} ms later" if f else "never followed"
            found.append(f"[TIME] {proto}: {r.what} at ms {came:.3f} was {then}, past JoinTime + T_svc "
                         f"({JOIN_FOLLOW_MS} ms; IEEE 802.1Q-2018 10.7.11: a point-to-point participant's requested "
                         "transmit opportunity occurs within JoinTime; Milan v1.2 4.2.7.1.1, Table 4.3)")
        elif f and f.built_us / 1000 - cap.builds_from(came, JOIN_FOLLOW_MS) > JOIN_FOLLOW_MS:
            found.append(f"[TIME] {proto}: {r.what} at ms {came:.3f} was answered by an MRPDU lwSRP built at ms "
                         f"{f.built_us / 1000:.3f}, past JoinTime + T_svc ({JOIN_FOLLOW_MS} ms) with room in the "
                         "transmit ring (IEEE 802.1Q-2018 10.7.11)")
        if r.owes_leave_all and f and not f.leave_all_types() and not any(r.us <= us <= f.built_us for us in peers):
            found.append(f"[TIME] {proto}: {r.what} at ms {came:.3f} was followed at ms {f.ms} by an MRPDU without "
                         "its LeaveAll (IEEE 802.1Q-2018 Table 10-5: tx! in Active sends one)")
        if r.owes_all and f and not f.error:
            said = {(kind, value) for kind, value, event in f.values() if event in DECLARING or event == "Lv"}
            left_out = declared_before(cap, proto, f.built_us) - said
            if left_out:
                found.append(f"[TIME] {proto}: {r.what} at ms {came:.3f} was answered by an MRPDU that does not "
                             f"declare {', '.join(label(proto, *v) for v in sorted(left_out))}, which the application "
                             "declares (IEEE 802.1Q-2018 Table 10-3: rLA! has each such Applicant send again)")
    if not graded:
        found.append(f"[TIME] {proto}: no request to grade in {cap.doc['run_ms']} ms")
    return found, {"graded": graded, "from_a_hold_s_end": held, "cut_off_at_the_end": cut_off,
                   "longest_ms": round(longest, 3)}


def stats(values: list[float]) -> dict:
    """min, mean and max of a list of us, and its size."""
    if not values:
        return {"n": 0}
    return {"n": len(values), "min_us": round(min(values), 3), "mean_us": round(statistics.fmean(values), 3),
            "max_us": round(max(values), 3)}


def causes(cap: Capture, proto: str, frames: list[Mrpdu]) -> list[tuple[str, dict] | None]:
    """Each frame's timer and its expiry, or None. A LeaveAll frame's is its LeaveAll expiry within ATTRIBUTE_MS
    before it. Any other frame the Join timer sent (mark_join) has the latest Join expiry before it. Any other
    frame's is its latest periodic expiry within ATTRIBUTE_MS before it."""
    expiries = [t for t in cap.doc["timers"] if t["proto"] == proto and t["event"] == "expire"
                and t["kind"] in ("join", "periodic", "leaveall")]
    cause: list[tuple[str, dict] | None] = []
    for f in frames:
        kind = "leaveall" if f.leave_all_types() else "join" if f.after_join else "periodic"
        before = [t for t in expiries if t["kind"] == kind and t["us"] <= f.us
                  and (kind == "join" or f.us - t["us"] < ATTRIBUTE_MS * 1000)]
        cause.append((kind, max(before, key=lambda t: t["us"])) if before else None)
    return cause


def join_intervals(cap: Capture, frames: list[Mrpdu]) -> list[tuple[int, float]]:
    """The index of each frame the Join timer sent, a LeaveAll frame too, with its egress interval in us from the
    frame before it, where no hold lies between."""
    return [(k, frames[k].us - frames[k - 1].us) for k in range(1, len(frames))
            if frames[k].after_join and not cap.held(frames[k - 1].ms, frames[k].ms)]


def measure_time(cap: Capture) -> dict:
    """The egress interval error per MRP timer, and each frame's egress after its timer's expiry."""
    out: dict = {}
    timers = cap.doc["timers"]
    for proto in APPLICATIONS:
        frames = [f for f in cap.mrpdus if f.proto == proto and not f.error and not cap.queued(f)]
        armed = {(t["id"], round(t["us"], 3)): t["cs"] for t in timers if t["event"] == "arm"}
        cause = causes(cap, proto, frames)
        after: dict[str, list[float]] = {"join": [], "periodic": [], "leaveall": []}
        interval: dict[str, list[float]] = {"join": [], "periodic": [], "leaveall": []}
        for f, c in zip(frames, cause):
            if c and not cap.held(c[1]["ms"], f.ms):
                after[c[0]].append(f.us - c[1]["ms"] * 1000.0)
        interval["join"] = [gap - cap.doc["timers_cs"]["join"] * 10000 for _, gap in join_intervals(cap, frames)]
        for k in range(1, len(frames)):
            c, p = cause[k], cause[k - 1]
            if c is None or cap.held(frames[k - 1].ms, frames[k].ms):
                continue
            if c[0] == "periodic" and p and p[0] == "periodic":
                interval["periodic"].append(frames[k].us - frames[k - 1].us - PERIODIC_MS * 1000)
        la = [(f, c) for f, c in zip(frames, cause) if c and c[0] == "leaveall"]
        for (fa, ca), (fb, cb) in zip(la, la[1:]):
            draw = armed.get((ca[1]["id"], round(ca[1]["us"], 3)))
            # the draw armed at the earlier expiry, unless a received LeaveAll restarted the timer between
            restarted = any(t["proto"] == proto and t["kind"] == "leaveall" and t["event"] == "arm"
                            and ca[1]["us"] < t["us"] < cb[1]["us"] for t in timers)
            if draw and not restarted and not cap.held(fa.ms, fb.ms):
                interval["leaveall"].append((fb.us - fa.us) - draw * 10000)
        out[proto] = {"interval_error": {k: stats(v) for k, v in interval.items()},
                      "egress_after_tick": {k: stats(v) for k, v in after.items()}}
        per = [o[3] for o in cap.doc["opportunities"] if o[1] == proto]
        out[proto]["frames_per_opportunity"] = (
            {"n": len(per), "min": min(per), "mean": round(statistics.fmean(per), 3), "max": max(per)}
            if per else {"n": 0})
    return out


# ---- [TX] --------------------------------------------------------------------------

def grade_tx(cap: Capture) -> tuple[list[str], dict]:
    """The MRPDUs the adapter accepted against the MAC's, aligned by position: equal, a swapped pair, one
    accepted and lost, or one sent and never accepted. Periodic MRPDUs repeat byte for byte, so the
    alignment never searches ahead, and a frame is an accepted MRPDU's only if it left in the millisecond
    of its acceptance or the next, or behind a hold. Identical MRPDUs queued behind one hold cannot be told
    apart; a loss among them is still one, named at the first position no frame can fill."""
    found = []
    accepted = [entry for entry in cap.doc["lib"] if entry["rc"] == 0]
    sent = cap.mrpdus

    def same(a: dict | None, f: Mrpdu | None) -> bool:
        """Whether the MAC frame is the accepted MRPDU: its application, its bytes and a time it could leave at."""
        return a is not None and f is not None and f.carries(a) and a["ms"] <= f.ms and \
            (f.ms - a["ms"] <= 1 or cap.held(a["ms"], f.ms))

    def at(seq: list, k: int) -> object:
        """The k-th entry, or None past the end."""
        return seq[k] if k < len(seq) else None

    i = j = 0
    while i < len(accepted) or j < len(sent):
        a, f = at(accepted, i), at(sent, j)
        if same(a, f):
            i, j = i + 1, j + 1
        elif same(at(accepted, i + 1), f) and same(a, at(sent, j + 1)) and (
                same(at(accepted, i + 2), at(sent, j + 2)) or (i + 2 >= len(accepted) and j + 2 >= len(sent))):
            found.append(f"[TX] the {a['proto']} MRPDU the adapter accepted at ms {a['ms']} left after the one it "
                         f"accepted next, at ms {at(sent, j + 1).ms}: out of the order accepted")
            i, j = i + 2, j + 2
        elif a and (f is None or same(at(accepted, i + 1), f)):
            found.append(f"[TX] the {a['proto']} MRPDU the adapter accepted at ms {a['ms']} never left the MAC")
            i += 1
        elif f and (a is None or same(a, at(sent, j + 1))):
            found.append(f"[TX] the {f.proto} frame at ms {f.ms} is no MRPDU the adapter accepted")
            j += 1
        else:
            found.append(f"[TX] the {a['proto']} MRPDU the adapter accepted at ms {a['ms']} never left the MAC, and "
                         f"the {f.proto} frame at ms {f.ms} in its place is no MRPDU the adapter accepted")
            i, j = i + 1, j + 1
    refused = [entry for entry in cap.doc["lib"] if entry["rc"] != 0]
    words = cap.doc["ring_words"]
    for r in refused:
        if r["ring_used"] + r["record"] <= words:
            found.append(f"[TX] the adapter refused the {r['proto']} MRPDU at ms {r['ms']} with {r['ring_used']} of "
                         f"{words} words in use and {r['record']} wanted: the ring had room")
        nxt = next((entry for entry in accepted if entry["proto"] == r["proto"] and entry["ms"] >= r["last_ms"]), None)
        if nxt is None or nxt["hex"] != r["hex"]:
            found.append(f"[TX] the {r['proto']} MRPDU refused from ms {r['ms']} to {r['last_ms']} was not the next "
                         f"{r['proto']} MRPDU the adapter sent")
    for a, b in cap.doc["holds"]:
        if not any(a <= r["ms"] < b for r in refused):
            found.append(f"[TX] the MAC refused every beat from ms {a} to {b}, and the adapter never saw the SRP "
                         "transmit ring full")
    measured = {"accepted": len(accepted), "sent": len(sent),
                "refusals": [{"proto": r["proto"], "from_ms": r["ms"], "to_ms": r["last_ms"], "retries": r["retries"],
                              "ring_used_min": r["ring_used"], "record_words": r["record"]} for r in refused]}
    return found, measured


# ---- [608] and [LIC] ---------------------------------------------------------------

def gate_at(policer: list[dict], ms: int) -> int:
    """The stream gate as sampled at the end of millisecond ms."""
    value = 0
    for p in policer:
        if p["ms"] > ms:
            break
        value = p["gate"]
    return value


def grade_stream_id(cap: Capture) -> list[str]:
    """[SID] (#905): a stream leaves, and every stream frame's AVTPDU stream_id (IEEE 1722-2016 4.4.4.8) is one a
    Talker Advertise the split declared on the wire carries, the ID its Listener's binding matches. The datapath
    stamps SRC_SID_HI:SRC_SID_LO, which the firmware writes before the source's DA_GATE bit opens (KL_mbx_pkg.sv
    SRC_SID_LO; Milan v1.2 5.3.7.5)."""
    declared = {value[:16] for f in cap.mrpdus if f.proto == "MSRP" and not f.error
                for kind, value, event in f.values() if kind == 1 and event in DECLARING}
    stream = cap.doc["stream"]
    if not stream:
        return ["[SID] no stream frame left the MAC, so none carried a declared stream_id" + FIXTURE]
    wrong = [(ms, sid, n) for ms, sid, n in stream if sid not in declared]
    if not wrong:
        return []
    ids = sorted({sid for _, sid, _ in wrong})
    return [f"[SID] {sum(n for _, _, n in wrong)} stream frame(s), ms {wrong[0][0]} to {wrong[-1][0]}, carry stream_id "
            f"{', '.join(ids)}, which no Talker Advertise the split declared carries "
            f"({', '.join(sorted(declared)) or 'none declared'})" + FIXTURE]


def grade_licence(cap: Capture) -> tuple[list[str], dict]:
    """The licence scenario: the #608 stop at the LeaveAll's LeaveTime deadline, and the policer holding the
    licence written at every millisecond."""
    leave_all = applied_ms(cap, "MSRP LeaveAll, the peer, no re-declaration")
    withdraw = applied_ms(cap, "MSRP Listener Ready Lv")
    if cap.scenario != "licence" or leave_all is None or withdraw is None:   # srptx_evidence.py names what is missing
        return [], {}
    found: list[str] = []
    policer, writes = cap.doc["policer"], cap.doc["licence_writes"]
    on = next((p["ms"] for p in policer if p["gate"] & 1), None)
    if on is None or on > leave_all:
        found.append(f"[608] source 0 never held its licence before the peer's LeaveAll at ms {leave_all}" + FIXTURE)
        return found, {}
    off = next((p for p in policer if p["ms"] > leave_all and not p["gate"] & 1), None)
    cleared = next((w for w in writes if w[0] > leave_all * 1000 and not w[1] & 1), None)
    deadline = leave_all + LEAVE_MS
    if off is None:
        found.append(f"[608] the talker never stopped after the peer's LeaveAll at ms {leave_all} and its withdrawal "
                     f"at ms {withdraw}" + FIXTURE)
    else:
        stop = cleared[0] / 1000 if cleared else off["ms"]
        if stop > deadline + SVC_MS or stop < deadline - RESOLUTION_MS:
            found.append(f"[608] the talker stopped at ms {stop:.3f}, not at the LeaveTime deadline the peer's "
                         f"LeaveAll at ms {leave_all} started ({deadline} ms, T_svc {SVC_MS} ms; "
                         f"the withdrawal at ms {withdraw} in LV restarts nothing, IEEE 802.1Q-2018 Table 10-4, "
                         "Milan v1.2 4.2.7.2.2)" + FIXTURE)
        late = [s for s in cap.doc["stream"] if s[0] > off["ms"]]
        if late:
            found.append(f"[608] {sum(s[2] for s in late)} stream frame(s) after the stream gate closed at ms "
                         f"{off['ms']}, the last at ms {late[-1][0]}" + FIXTURE)
    # [LIC]: the gate is the licence written, at every sample; the AAF gate and the stream follow it
    for p in policer:
        written = [w for w in writes if w[0] <= p["ms"] * 1000 + 999.999]
        licence = written[-1][1] if written else 0
        mask = (1 << max(1, licence.bit_length(), p["gate"].bit_length())) - 1
        if p["gate"] & mask != licence & mask or p["active"] != p["admitted"] or p["active"] != p["gate"]:
            found.append(f"[LIC] at ms {p['ms']} the policer reads active {p['active']:#x}, admitted "
                         f"{p['admitted']:#x}, gate {p['gate']:#x}, and the firmware's LICENCE is {licence:#x}"
                         + FIXTURE)
        if p["aaf"] and not p["gate"] & 1:
            found.append(f"[LIC] at ms {p['ms']} the AAF talker's gate is open without source 0's licence" + FIXTURE)
        if p["crf_active"] != bool(p["gate"] & 2):
            found.append(f"[LIC] at ms {p['ms']} the CRF source's licence term reads {int(p['crf_active'])}, its "
                         f"stream gate bit {int(bool(p['gate'] & 2))}" + FIXTURE)
    for ms, sid, n in cap.doc["stream"]:
        if not gate_at(policer, ms) and not gate_at(policer, ms - 1):
            found.append(f"[LIC] {n} stream frame(s) with stream_id {sid} at ms {ms} while no source holds its licence"
                         + FIXTURE)
    found += grade_stream_id(cap)
    leave = [t for t in cap.doc["timers"] if t["kind"] == "leave" and t["proto"] == "MSRP"]
    stream = cap.doc["stream"]
    return found, {"licence_from_ms": on, "peer_leave_all_ms": leave_all, "withdrawal_ms": withdraw,
                   "deadline_ms": deadline, "gate_closed_ms": off["ms"] if off else None,
                   "licence_cleared_us": cleared[0] if cleared else None,
                   "leave_timer_after_leave_all": [[t["ms"], t["event"], t["cs"]] for t in leave
                                                   if t["ms"] >= leave_all],
                   "stream_frames": sum(s[2] for s in stream), "first_stream_ms": stream[0][0] if stream else None,
                   "last_stream_ms": stream[-1][0] if stream else None,
                   "stream_ids": sorted({s[1] for s in stream})}


# ---- the run -----------------------------------------------------------------------

def grade(cap: Capture, run_ms: int | None = None) -> tuple[list[str], dict]:
    """Every grade of one capture, and what it measured. run_ms is the length the run was given, None for its
    scenario's own."""
    found: list[str] = []
    measured: dict = {"scenario": cap.scenario, "run_ms": cap.doc["run_ms"], "fixture": cap.doc["fixture"],
                      "intra_ms_max_us": cap.doc["intra_ms_max_us"]}
    found += missing(cap, run_ms)
    if cap.doc["layout_error"]:
        found.append(f"[BENCH] {cap.doc['layout_error']}")
    if cap.doc["intra_ms_max_us"] >= MS_US:
        found.append(f"[BENCH] a modeled millisecond took {cap.doc['intra_ms_max_us']:.3f} us of RTL time, past the "
                     "1 ms the time base assumes")
    found += grade_wire(cap)
    f, m = grade_source(cap)
    found += f
    measured.update(m)
    f, m = grade_tx(cap)
    found += f
    measured["tx"] = m
    f, measured["requests"] = grade_time(cap)
    found += f
    measured["timers"] = measure_time(cap)
    f, m = grade_licence(cap)
    found += f
    if m:
        measured["licence"] = m
    return found, measured


def main() -> int:
    """Grade a capture, plant one, or check a planted one's words; the exit status is the verdict."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--ms", type=int, help="the length the run was given, when it is not its scenario's own")
    parser.add_argument("--make-plant")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--plant")
    args = parser.parse_args()
    if args.make_plant:
        import srptx_plants
        doc = json.loads(args.capture.read_text())
        srptx_plants.plant(args.make_plant, doc)
        args.out.write_text(json.dumps(doc) + "\n")
        print(f"srptx_grade: planted {args.make_plant} into {args.out.name}")
        return 0
    cap = load(args.capture)
    found, measured = grade(cap, args.ms)
    if args.report:
        args.report.write_text(json.dumps({"findings": found, "measured": measured}, indent=1) + "\n")
    if args.plant:
        import srptx_plants
        if args.plant in srptx_plants.WITHIN:
            print(f"control {args.plant}: {'REFUSED: ' + found[0] if found else 'clean'}")
            return 1 if found else 0
        words = srptx_plants.WORDS[args.plant]
        caught = [x for x in found if words in x]
        print(f"plant {args.plant}: {'refused' if caught else 'ESCAPED'}: {caught[0] if caught else words}")
        return 0 if caught else 1
    for x in found:
        print(x)
    print(f"srptx {cap.scenario}: {len(found)} finding(s), {len(cap.mrpdus)} MRPDUs, run {cap.doc['run_ms']} ms")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
