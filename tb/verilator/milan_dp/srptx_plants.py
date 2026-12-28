#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""srptx_plants.py - planted copies of an srptx capture, each refused by srptx_grade.py's words (#867, #665).

Each plant changes a copy of one scenario's capture as the defect it names would have changed it, and
srptx_grade.py --plant must find WORDS[name] in a finding of the planted copy. The unplanted captures have
no finding (make srptx). Each WITHIN control moves a transmit opportunity to 1 ms inside a bound #867 item 3
allows, beside the plant 1 ms past it, and its copy must grade with no finding. Each OFF_GRID capture, make
srptx's licence scenario with the peer's LeaveAll off lwSRP's periodic grid, must grade clean and hold the case
it controls. srptx_mutants.py plants the defects in the code itself.

  srptx_grade.py CAPTURE --make-plant NAME --out PLANTED
  srptx_grade.py PLANTED --plant NAME
  srptx_plants.py DIR      every plant and control against DIR/{wire,hold,licence}.json (make srptx-plants)
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import srptx_capture as capture
import srptx_grade as g

#: #867 item 3's approved service allowance, T_svc 20 ms, held here apart from the grade's SVC_MS: each plant on
#: a bound sits 1 ms past what item 3 allows and its control 1 ms inside, so a grade bound off item 3's is refused
ITEM3_SVC_MS = 20
FOLLOW_MS = g.JOIN_MS + ITEM3_SVC_MS
JOIN_BOUNDS_MS = (g.JOIN_RANGE_MS[0] - ITEM3_SVC_MS, g.JOIN_RANGE_MS[1] + ITEM3_SVC_MS)
LEAVE_ALL_BOUNDS_MS = (g.LEAVE_ALL_MS - g.JOIN_MS - ITEM3_SVC_MS,
                       3 * g.LEAVE_ALL_MS // 2 + g.JOIN_MS + ITEM3_SVC_MS)
JOIN_WORDS = f"ms after the one before, outside JoinTime's range widened by T_svc ({JOIN_BOUNDS_MS[0]} to " \
             f"{JOIN_BOUNDS_MS[1]} ms"

#: name -> (the scenario it plants, what it changes, the words it must be refused by)
PLANTS = {
    # [WIRE], #867 item 1
    "malformed-endmark": ("wire", "the first MSRP frame's first AttributeList EndMark 0x0001",
                          "MSRP AttributeList EndMark missing where its AttributeListLength ends"),
    "doubled-declaration": ("wire", "the first MSRP frame's Domain vector twice in its Message",
                            "MSRP Domain value 06030002 declared 2 times in one MRPDU"),
    "doubled-message": ("wire", "the first MSRP frame's Domain Message twice",
                        "2 Messages of AttributeType 4, not one per AttributeType"),
    "leave-all-wrong-type": ("wire", "the first MSRP LeaveAll frame's LeaveAll on the Domain alone",
                             "a LeaveAll on AttributeTypes [4], not on every MSRP AttributeType [1, 2, 3, 4]"),
    "oversized": ("wire", "the first MSRP frame's Domain Message grown past 1,500 octets with distinct values",
                  "past 1500 octets and the 1500-byte frame"),
    # [SA], item 2
    "zero-source": ("wire", "the first MRPDU after reset from 00-00-00-00-00-00 (#839)",
                    "[SA] MSRP frame at ms 1 from 000000000000, not the port's MAC"),
    # [TIME], item 3
    "join-late": ("wire", "the second MSRP frame 50 ms later, the Domain's second New",
                  f"followed at ms 230, past JoinTime + T_svc ({FOLLOW_MS} ms"),
    "join-late-past-t-svc": ("wire", "the second and third MSRP frames and the adapter's records of them later, "
                             f"the second {FOLLOW_MS + 1} ms after the first: 1 ms past JoinTime + T_svc",
                             f"followed at ms 222, past JoinTime + T_svc ({FOLLOW_MS} ms"),
    "join-early-past-t-svc": ("wire", "a short Join timer: the second and third MSRP frames, their records and the "
                              f"Join timer that sent each, earlier, the second {JOIN_BOUNDS_MS[0] - 1} ms after the "
                              "first: 1 ms short of JoinTime's range less T_svc",
                              f"a Join timer's transmit opportunity at ms 160, {JOIN_BOUNDS_MS[0] - 1:.3f} "
                              + JOIN_WORDS),
    "join-interval-late": ("wire", "a long Join timer: the Join timer frame after an MSRP LeaveAll, its record and its "
                           f"timer, {JOIN_BOUNDS_MS[1] + 1} ms after that LeaveAll: 1 ms past JoinTime's range plus "
                           "T_svc, where no New is followed",
                           f"a Join timer's transmit opportunity at ms 41121, {JOIN_BOUNDS_MS[1] + 1:.3f} "
                           + JOIN_WORDS),
    "acknowledgement-late": ("licence", "a long Join timer: the MSRP frame after the split's LeaveAll, which adds the "
                             f"Registrar's In alone, its record and its timer, {JOIN_BOUNDS_MS[1] + 1} ms after that "
                             "LeaveAll",
                             f"a Join timer's transmit opportunity at ms {14180 + JOIN_BOUNDS_MS[1] + 1}, "
                             f"{JOIN_BOUNDS_MS[1] + 1:.3f} " + JOIN_WORDS),
    "requested-late": ("wire", f"the MSRP frame that answers the periodic timer at ms 1000, its record and the Join "
                       f"timer it armed, {FOLLOW_MS + 1} ms after that expiry: 1 ms past JoinTime + T_svc",
                       f"MSRP: the periodic timer's expiry at ms 1000.001 was followed at ms 1221, {FOLLOW_MS + 1:.3f} "
                       f"ms later, past JoinTime + T_svc ({FOLLOW_MS} ms"),
    "requested-late-mvrp": ("wire", "requested-late's move of the MVRP frame, while the MSRP frame that answers its "
                            "own periodic timer leaves in time",
                            f"MVRP: the periodic timer's expiry at ms 1000.001 was followed at ms 1221, "
                            f"{FOLLOW_MS + 1:.3f} ms later, past JoinTime + T_svc ({FOLLOW_MS} ms"),
    "silent-before-hold": ("hold", "every MSRP MRPDU between ms 20600 and the hold gone, at the MAC and at the adapter",
                           "MSRP: the peer's LeaveAll at ms 20600.000 was followed at ms"),
    "silent-in-hold": ("hold", "every MSRP MRPDU lwSRP built between ms 22200 and 23400, in the hold, gone, at the "
                       "adapter and at the MAC, where the hold hides the silence",
                       "MSRP: the peer's LeaveAll at ms 22200.000 was answered by an MRPDU lwSRP built at ms"),
    "request-unanswered": ("hold", "the peer's first MSRP LeaveAll never taken by lwSRP, nor a later MSRP MRPDU",
                           "MSRP: the peer's LeaveAll at ms 20000.000 was never followed, past JoinTime + T_svc"),
    "peer-answered-late": ("licence", "the MSRP frame that answers the peer's LeaveAll at ms 16000, its record and the "
                           f"Join timer it armed, {FOLLOW_MS + 1} ms after that LeaveAll: the frame that the periodic "
                           "timer sent in the same millisecond, before lwSRP took the LeaveAll, answers nothing of it",
                           f"MSRP: the peer's LeaveAll at ms 16000.000 was followed at ms {16000 + FOLLOW_MS + 1}, "
                           f"{FOLLOW_MS + 1:.3f} ms later, past JoinTime + T_svc ({FOLLOW_MS} ms"),
    "peer-answered-late-mvrp": ("hold", "peer-answered-late's move of the MVRP frame that answers the peer's MVRP "
                                "LeaveAll at ms 20100, before the hold",
                                "MVRP: the peer's LeaveAll at ms 20100.000 was followed at ms "
                                f"{20100 + FOLLOW_MS + 1}, {FOLLOW_MS + 1:.3f} ms later, past JoinTime + T_svc "
                                f"({FOLLOW_MS} ms"),
    "peer-answered-in-part": ("licence", "the MSRP frame that answers the peer's LeaveAll at ms 16000, and its record, "
                              "without the Talker Advertise",
                              "MSRP: the peer's LeaveAll at ms 16000.000 was answered by an MRPDU that does not "
                              "declare MSRP Talker Advertise stream_id 024b4c4b4c010000"),
    "peer-answered-undeclared": ("licence", "the MSRP frame that answers the peer's LeaveAll at ms 16000, and its "
                                 "record, with the Talker Advertise as Mt",
                                 "MSRP: the peer's LeaveAll at ms 16000.000 was answered by an MRPDU that does not "
                                 "declare MSRP Talker Advertise stream_id 024b4c4b4c010000"),
    "queue-late": ("hold", f"every frame from the hold's end on leaves {FOLLOW_MS} ms later, those the hold kept too",
                   "MSRP: the peer's LeaveAll at ms 27600.000 was followed at ms"),
    "held-answered-late": ("hold", "the first MSRP frame lwSRP built after the hold, its record and the Join timer it "
                           f"armed, {FOLLOW_MS + 1} ms after the hold: the MRPDU that lwSRP first offered in the hold, "
                           "and those queued before it, leave after the periodic timer's expiry at the hold's end and "
                           "answer nothing of it",
                           f"MSRP: the periodic timer's expiry at ms 29000.001 was followed at ms "
                           f"{29000 + FOLLOW_MS + 1}, {FOLLOW_MS + 0.999:.3f} ms later, past JoinTime + T_svc "
                           f"({FOLLOW_MS} ms"),
    "leave-all-hidden": ("hold", "the MSRP LeaveAll frame of ms 14180 and its record without the LeaveAll, before the "
                         "peer's LeaveAlls start",
                         "MSRP: the LeaveAll timer's expiry at ms 14030.001 was followed at ms 14180 by an MRPDU "
                         "without its LeaveAll"),
    "leave-all-late": ("wire", "the first MSRP LeaveAll in the next MSRP frame, at ms 15000, and that one's MRPDU in "
                       "its place, with the adapter's records of both",
                       "MSRP: the LeaveAll timer's expiry at ms 14030.001 was followed at ms 14180 by an MRPDU without "
                       "its LeaveAll"),
    # what a capture must hold
    "leave-all-owed": ("licence", "a first LeaveAll timer of 1,700 cs: no LeaveAll of the split's, in frame, record or "
                       "timer, before the peer's at ms 16000",
                       "[TIME] MSRP: the peer's LeaveAll at ms 16001.043 16001.043 ms after the last LeaveAll (reset)"),
    "receive-lost": ("hold", "lwSRP's take of one of the peer's MSRP LeaveAlls, the one at ms 29000",
                     "[RX] MSRP: the peer sent 50 MRPDUs and lwSRP took 49"),
    "receive-mistaken": ("licence", "lwSRP's take of the peer's LeaveAll gone, and an MSRP MRPDU the peer did not send "
                         "taken 40 ms after it",
                         "[RX] MSRP: the peer sent 5 MRPDUs and lwSRP took 5; they part at MRPDU 4, sent at ms 16000"),
    "receive-lost-mvrp": ("hold", "lwSRP's take of the peer's last MVRP LeaveAll",
                          "[RX] MVRP: the peer sent 50 MRPDUs and lwSRP took 49"),
    "receive-doubled": ("hold", "the peer's last MSRP LeaveAll taken by lwSRP twice",
                        "[RX] MSRP: the peer sent 50 MRPDUs and lwSRP took 51"),
    "receive-early": ("licence", "lwSRP's take of the peer's LeaveAll 10 ms before it came",
                      "[RX] MSRP: the peer sent 5 MRPDUs and lwSRP took 5; they part at MRPDU 4, sent at ms 16000"),
    "expiries-unseen": ("wire", "no expiry of any timer recorded",
                        "[TMR] MSRP: the periodic timer was armed at ms 1000 before its expiry"),
    "timers-unseen": ("wire", "no timer recorded", "[TMR] MSRP: the LeaveAll timer was not armed at reset"),
    "timers-unseen-mvrp": ("wire", "no MVRP timer recorded", "[TMR] MVRP: the LeaveAll timer was not armed at reset"),
    "join-stopped": ("wire", "the MSRP Join timer's third expiry gone, which no arm follows at once",
                     "[TMR] MSRP: the Join timer was due at ms 540 and never expired"),
    "leave-all-stopped": ("wire", "the MSRP LeaveAll timer's arms and expiries gone after its first expiry",
                          "[TMR] MSRP: the LeaveAll timer was not armed after its expiry at ms 14030"),
    "expiry-late": ("wire", "the MSRP periodic timer's second expiry, and the arm it makes, 10 ms late",
                    "[TMR] MSRP: the periodic timer was due at ms 2000 and never expired"),
    "expiry-early": ("wire", "the MSRP periodic timer's second expiry, and the arm it makes, 10 ms early",
                     "[TMR] MSRP: the periodic timer expired at ms 1990, due at ms 2000"),
    "periodic-stopped": ("wire", "the MSRP periodic timer's arms and expiries gone after its second",
                         "[TMR] MSRP: the periodic timer was due at ms 3000 and never expired"),
    "periodic-once": ("wire", "an MSRP periodic timer that expires at ms 1000 and is never armed again",
                      "[TMR] MSRP: the periodic timer was not armed after its expiry at ms 1000"),
    "periodic-slow": ("wire", "an MSRP periodic timer of 3 s: two of three expiries gone, and each arm for 300 cs",
                      "[TMR] MSRP: the periodic timer had not expired by ms 2500, armed at ms 1000"),
    "periodic-fast": ("wire", "an MSRP periodic timer that expires once at ms 1800 too, 800 ms after its arm for 80 cs",
                      "[TMR] MSRP: the periodic timer ran 800 ms to ms 1800"),
    "last-millisecond-lost": ("wire", "the last millisecond's frames, records and timers gone",
                              "[TMR] MSRP: the periodic timer was due at ms 600000 and never expired"),
    "leave-all-rearmed": ("wire", "the MSRP LeaveAll timer armed again at ms 3000, with no LeaveAll received",
                          "[TMR] MSRP: the LeaveAll timer was armed at ms 3000 before its expiry, due at ms 14030"),
    "join-unseen": ("wire", "no MSRP Join timer recorded",
                    "[TMR] MSRP: 0 Join timer arms for 654 MRPDUs the adapter accepted"),
    "too-short": ("wire", "the first 900 ms alone, in which no timer that asks for a frame expires",
                  "[TIME] MSRP: no request to grade in 900 ms"),
    "wire-cut": ("wire", "the first 3 s alone", "[BENCH] a wire run of 3000 ms, not 600000"),
    "fixture-unseen": ("licence", "the licence fixture reported off",
                       "[BENCH] the licence scenario ran without the licence fixture"),
    "peer-leave-all-unseen": ("licence", "the peer's LeaveAll, which has no one time, never applied",
                              "[BENCH] the licence scenario's MSRP LeaveAll, the peer, no re-declaration was never "
                              "applied"),
    "one-peer-unseen": ("hold", "one of the peer's fifty MSRP LeaveAlls never applied",
                        "[BENCH] the hold scenario's MSRP LeaveAll, the peer due at ms 25000 was never applied"),
    "hold-unseen": ("hold", "the hold gone, as in a run that never held the MAC",
                    "[BENCH] the hold scenario held the MAC in [], not in [[22000, 29000]]"),
    "relabelled": ("wire", "the wire capture named hold", "[BENCH] a hold run of 600000 ms, not 40000"),
    "peer-unseen": ("hold", "no peer frame applied",
                    "[BENCH] the hold scenario's MSRP LeaveAll, the peer due at ms 20000 was never applied"),
    "peer-empty": ("hold", "the peer's MRPDUs without their bytes, and none taken by lwSRP",
                   "[BENCH] the hold scenario's MSRP LeaveAll, the peer at ms 20000 is no MRPDU, not MSRP LeaveAll"),
    "withdrawal-elsewhere": ("licence", "the peer's withdrawal, sent and taken, for another stream",
                             "[BENCH] the licence scenario's MSRP Listener Ready Lv at ms 18000 is MSRP Listener "
                             "024b4c4b4c010001 Lv Ready, not MSRP Listener 024b4c4b4c010000 Lv Ready"),
    "opportunities-unseen": ("wire", "no transmit opportunity recorded",
                             "[BENCH] MSRP: the recorded transmit opportunities hold 0 MRPDUs, and the adapter "
                             "accepted 654"),
    "stimulus-unseen": ("licence", "the peer's withdrawal never applied",
                        "[BENCH] the licence scenario's MSRP Listener Ready Lv due at ms 18000 was never applied"),
    "rate": ("wire", "the first MSRP frame sent again 1 and 2 ms after itself",
             "four transmit opportunities in"),
    "leave-all-missing": ("wire", "the first MSRP LeaveAll frame sent without its LeaveAll",
                          f"after the last LeaveAll (reset), outside {LEAVE_ALL_BOUNDS_MS[0]} to "
                          f"{LEAVE_ALL_BOUNDS_MS[1]} ms"),
    "bench-overrun": ("wire", "a modeled millisecond of 1,200 us of RTL time",
                      "[BENCH] a modeled millisecond took 1200.000 us of RTL time"),
    "timer-layout": ("wire", "the bench's report of a Join timer arm outside its participant's state",
                     "[BENCH] a Join timer arm outside its participant's state"),
    # [TX], item 4
    "records-empty": ("hold", "the adapter's records without their bytes",
                      "[TX] the MSRP MRPDU the adapter accepted at ms 1 never left the MAC"),
    "records-cut": ("hold", "the adapter's records without the PDU EndMark",
                    "[TX] the MSRP MRPDU the adapter accepted at ms 1 never left the MAC"),
    "dropped-under-backpressure": ("hold", "the first MRPDU the hold kept, dropped at the MAC",
                                   "never left the MAC"),
    "reordered": ("hold", "the first two MRPDUs the hold kept, swapped", "out of the order accepted"),
    "backpressure-unseen": ("hold", "the adapter's refusals gone", "never saw the SRP transmit ring full"),
    "refused-with-room": ("hold", "the refusal with 100 words in use", "the ring had room"),
    "retention-lost": ("hold", "the refused MSRP MRPDU one byte off what was sent next",
                       "was not the next MSRP MRPDU the adapter sent"),
    # [608], item 5
    "late-stop": ("licence", "the stop at the withdrawal's LeaveTime, as if it restarted the timer",
                  "[608] the talker stopped at ms 23000.001, not at the LeaveTime deadline"),
    "never-stopped": ("licence", "the licence never cleared", "[608] the talker never stopped"),
    "stream-after-stop": ("licence", "a stream frame 10 ms after the gate closed",
                          "stream frame(s) after the stream gate closed"),
    # [LIC], item 6
    "gate-not-licence": ("licence", "the stream gate closed for a millisecond while the licence holds",
                         "the policer reads active 0x1, admitted 0x1, gate 0x0, and the firmware's LICENCE is 0x1"),
    "aaf-without-licence": ("licence", "the AAF gate open at the first sample", "AAF talker's gate is open without"),
    "stream-without-licence": ("licence", "a stream frame at ms 100", "while no source holds its licence"),
    # [SID], #905
    "stream-id-unwritten": ("licence", "every stream frame's stream_id 0, as with no SRC_SID written",
                            "which no Talker Advertise the split declared carries"),
}
WORDS = {name: words for name, (_, _, words) in PLANTS.items()}
#: name -> (the scenario it plants, what it changes): 1 ms inside the bound its plant passes, graded clean
WITHIN = {
    "join-late-within-t-svc": ("wire", f"join-late-past-t-svc's move, the second frame {FOLLOW_MS - 1} ms after the "
                               "first"),
    "join-early-within-t-svc": ("wire", f"join-early-past-t-svc's move, the second frame {JOIN_BOUNDS_MS[0] + 1} ms "
                                "after the first"),
    "join-interval-late-within": ("wire", f"join-interval-late's move, the frame {JOIN_BOUNDS_MS[1] - 1} ms after that "
                                  "LeaveAll"),
    "requested-within": ("wire", f"requested-late's move, the frame {FOLLOW_MS - 1} ms after the expiry"),
    "peer-answered-within": ("licence", f"peer-answered-late's move, the frame {FOLLOW_MS - 1} ms after the LeaveAll"),
    "held-answered-within": ("hold", f"held-answered-late's move, the frame {FOLLOW_MS - 1} ms after the hold"),
}
#: name -> (the application; its request, the first periodic expiry or the peer's LeaveAll of that ms; the ms the
#: bound counts from, None for the expiry's; the ms its plant or control puts the answering frame after that)
REQUESTED = {
    "requested-late": ("MSRP", "periodic", None, FOLLOW_MS + 1),
    "requested-within": ("MSRP", "periodic", None, FOLLOW_MS - 1),
    "requested-late-mvrp": ("MVRP", "periodic", None, FOLLOW_MS + 1),
    "peer-answered-late": ("MSRP", "peer", 16000, FOLLOW_MS + 1),
    "peer-answered-within": ("MSRP", "peer", 16000, FOLLOW_MS - 1),
    "peer-answered-late-mvrp": ("MVRP", "peer", 20100, FOLLOW_MS + 1),
    "held-answered-late": ("MSRP", "peer", 29000, FOLLOW_MS + 1),
    "held-answered-within": ("MSRP", "peer", 29000, FOLLOW_MS - 1),
}
#: name -> the ms from which and to which the adapter gets no MSRP MRPDU
SILENT = {"silent-before-hold": (20600, 22000), "silent-in-hold": (22200, 23400)}
#: the plants on the answers to several requests, or on what one carries (plant_answer)
ANSWERS = (*SILENT, "peer-answered-in-part", "peer-answered-undeclared", "queue-late")
#: make srptx's off-grid controls (#867): the licence scenario with the peer's MSRP LeaveAll at these ms, off the grid
#: of lwSRP's periodic timer, which expires each 1,000 ms. lwSRP answers it after a Join expiry that found nothing to
#: send, at once: a requested transmit opportunity, graded clean, which a time window would take for the Join timer's
OFF_GRID = (16280, 16240)
#: each timing plant and control: (the MSRP frame its move is measured from: the first, or the first LeaveAll frame
#: that a Join timer's frame follows; how many frames after it move; the ms the first of them then leaves after it;
#: whether the Join timer that sent each moves with it, as a timer of another length, or its egress alone, as a late
#: one)
TIMING = {
    "join-late-past-t-svc": ("first", 2, FOLLOW_MS + 1, False),
    "join-late-within-t-svc": ("first", 2, FOLLOW_MS - 1, False),
    "join-early-past-t-svc": ("first", 2, JOIN_BOUNDS_MS[0] - 1, True),
    "join-early-within-t-svc": ("first", 2, JOIN_BOUNDS_MS[0] + 1, True),
    "join-interval-late": ("leave-all", 1, JOIN_BOUNDS_MS[1] + 1, True),
    "join-interval-late-within": ("leave-all", 1, JOIN_BOUNDS_MS[1] - 1, True),
    "acknowledgement-late": ("leave-all", 1, JOIN_BOUNDS_MS[1] + 1, True),
}


def frames(doc: dict, proto: str) -> list[dict]:
    """The MAC frames of one application, in the order sent."""
    kind = f"{capture.APPLICATIONS[proto]['ethertype']:04x}"
    return [m for m in doc["mac"] if m["hex"][24:28] == kind]


def accepted(doc: dict, proto: str) -> list[dict]:
    """The adapter's records of the MRPDUs of one application it accepted: one for each of frames(doc, proto)."""
    return [r for r in doc["lib"] if r["rc"] == 0 and r["proto"] == proto]


def parse(entry: dict) -> tuple[bytes, list[capture.Message]]:
    """A MAC frame's Ethernet header and Messages."""
    frame = bytes.fromhex(entry["hex"])
    proto = "MSRP" if frame[12:14] == b"\x22\xea" else "MVRP"
    messages, length = capture.walk(proto, frame[14:])
    return frame[:14], messages


def encode(header: bytes, messages: list[tuple[int, list[bytes]]], proto: str = "MSRP") -> str:
    """An MRPDU from raw vectors (10.8.1.2), the MSRP AttributeListLength computed (35.2.2.x)."""
    pdu = bytearray(b"\0")
    for kind, vectors in messages:
        body = b"".join(vectors) + b"\0\0"
        pdu += bytes((kind, capture.APPLICATIONS[proto]["types"][kind]))
        if capture.APPLICATIONS[proto]["list_length"]:
            pdu += len(body).to_bytes(2, "big")
        pdu += body
    return (header + bytes(pdu) + b"\0\0").hex()


def raw(messages: list[capture.Message]) -> list[tuple[int, list[bytes]]]:
    """Each Message as its AttributeType and its vectors' bytes."""
    return [(m.kind, [v.raw for v in m.vectors]) for m in messages]


def leave_all(entry: dict) -> bool:
    """Whether a MAC frame's MRPDU carries a LeaveAll."""
    return any(v.leave_all for m in parse(entry)[1] for v in m.vectors)


def move(doc: dict, entries: list[dict], shift: float, expiry: str = "", proto: str = "MSRP") -> None:
    """Move frames of one application by shift us, each with the adapter's record of it and the Join timer's arm it
    made, and with expiry "before" the expiry of the Join timer that sent it, with "after" the one of the arm it made.
    Each arm then holds the centiseconds to its expiry, as a Join timer of that length."""
    sent, records = frames(doc, proto), accepted(doc, proto)
    joins = sorted((t for t in doc["timers"] if t["proto"] == proto and t["kind"] == "join"), key=lambda t: t["us"])
    arms = [k for k, t in enumerate(joins) if t["event"] == "arm"]
    moved = []
    for entry in entries:
        k = next(k for k, m in enumerate(sent) if m is entry)
        moved += [entry, records[k], joins[arms[k]]]
        if expiry:
            moved.append(joins[arms[k] + (1 if expiry == "after" else -1)])
    for item in moved:
        was = item["ms"]
        item["us"] += shift
        item["ms"] = int(item["us"] // 1000)
        if "last_ms" in item:
            item["last_ms"] += item["ms"] - was
    for arm, end in zip(joins, joins[1:]):
        if arm["event"] == "arm":
            arm["cs"] = end["ms"] // 10 - arm["ms"] // 10


def plant_timing(name: str, msrp: list[dict], doc: dict) -> None:
    """A TIMING plant or control: frames after an MSRP frame moved so the first leaves the ms named after it."""
    start, count, ms, timer = TIMING[name]
    k = 0 if start == "first" else next(j for j, m in enumerate(msrp) if leave_all(m)
                                        and msrp[j + 1]["us"] - m["us"] < JOIN_BOUNDS_MS[1] * 1000.0)
    move(doc, msrp[k + 1:k + 1 + count], msrp[k]["us"] + ms * 1000.0 - msrp[k + 1]["us"],
         "before" if timer else "")


def plant_requested(name: str, doc: dict) -> None:
    """A REQUESTED plant or control: the first frame lwSRP built once it had the request, its record and the Join
    timer it armed, moved to the ms named after it, as an adapter that serves it late would; each frame that Join timer
    then sent, one after the other, moves with it."""
    proto, kind, start_ms, ms = REQUESTED[name]
    if kind == "periodic":
        asked = next(t["us"] for t in doc["timers"]
                     if t["proto"] == proto and t["kind"] == "periodic" and t["event"] == "expire")
        start = asked
    else:
        start = start_ms * 1000.0
        asked = next(r["us"] for r in doc["received"] if r["proto"] == proto and r["us"] >= start)
    sent = frames(doc, proto)
    first = last = next(k for k, r in enumerate(accepted(doc, proto)) if r["us"] >= asked)
    expiries = {t["ms"] for t in doc["timers"]
                if (t["proto"], t["kind"], t["event"]) == (proto, "join", "expire")}
    while sent[last + 1]["ms"] in expiries and sent[last + 1]["us"] - sent[last]["us"] < JOIN_BOUNDS_MS[1] * 1000.0:
        last += 1
    move(doc, sent[first:last + 1], start + ms * 1000.0 - sent[first]["us"], "after", proto)


def plant_answer(name: str, doc: dict) -> None:
    """An ANSWERS plant."""
    msrp, records = frames(doc, "MSRP"), accepted(doc, "MSRP")
    if name in SILENT:
        start, end = SILENT[name]
        gone = {id(entry) for m, r in zip(msrp, records) if start <= r["ms"] < end for entry in (m, r)}
        for kind in ("mac", "lib"):
            doc[kind] = [entry for entry in doc[kind] if id(entry) not in gone]
    elif name.startswith("peer-answered-"):
        taken = next(r["us"] for r in doc["received"] if r["proto"] == "MSRP" and r["us"] >= 16000 * 1000.0)
        k = next(k for k, r in enumerate(records) if r["us"] >= taken)
        header, messages = parse(msrp[k])
        if name == "peer-answered-in-part":
            msrp[k]["hex"] = encode(header, raw([m for m in messages if m.kind != 1]))
        else:
            mt = bytes((36 * capture.EVENTS.index("Mt"),))
            msrp[k]["hex"] = encode(header, [(kind, [v[:-1] + mt for v in vectors] if kind == 1 else vectors)
                                             for kind, vectors in raw(messages)])
        records[k]["hex"] = msrp[k]["hex"][28:]
    else:
        for m in doc["mac"]:
            if m["ms"] >= doc["holds"][0][1]:
                m["ms"], m["us"] = m["ms"] + FOLLOW_MS, m["us"] + FOLLOW_MS * 1000.0


#: the plants on the split's first MSRP LeaveAll
LEAVE_ALL = ("leave-all-wrong-type", "leave-all-missing", "leave-all-hidden", "leave-all-late", "leave-all-owed")


def plant_leave_all(name: str, msrp: list[dict], doc: dict) -> None:
    """A LEAVE_ALL plant."""
    k = next(k for k, m in enumerate(msrp) if leave_all(m))
    records = accepted(doc, "MSRP")
    if name == "leave-all-late":
        for pair in (msrp[k:k + 2], records[k:k + 2]):
            pair[0]["hex"], pair[1]["hex"] = pair[1]["hex"], pair[0]["hex"]
        return
    header, messages = parse(msrp[k])
    keep = (4,) if name == "leave-all-wrong-type" else ()
    msgs = [(m.kind, [v.raw for v in m.vectors if not v.leave_all or m.kind in keep]) for m in messages]
    msrp[k]["hex"] = encode(header, [m for m in msgs if m[1]])
    if name == "leave-all-owed":
        timer = [t for t in doc["timers"] if (t["proto"], t["kind"]) == ("MSRP", "leaveall")]
        timer[0]["cs"] = 1700
        doc["timers"] = [t for t in doc["timers"] if t not in timer[1:] or t["ms"] >= 16000]
    if name in ("leave-all-hidden", "leave-all-owed"):
        records[k]["hex"] = msrp[k]["hex"][28:]


def is_timer(t: dict, proto: str, kind: str) -> bool:
    """Whether an entry of doc["timers"] is one of that participant's timers."""
    return (t["proto"], t["kind"]) == (proto, kind)


#: the plants that only take entries away from what a capture must hold (srptx_evidence.py): name -> (the lists they
#: are in, which of them go)
GONE = {
    "expiries-unseen": (("timers",), lambda t: t["event"] == "expire"),
    "timers-unseen": (("timers",), lambda t: True),
    "timers-unseen-mvrp": (("timers",), lambda t: t["proto"] == "MVRP"),
    "join-unseen": (("timers",), lambda t: is_timer(t, "MSRP", "join")),
    "join-stopped": (("timers",), lambda t: is_timer(t, "MSRP", "join")
                     and (t["event"], t["ms"]) == ("expire", 540)),
    "leave-all-stopped": (("timers",), lambda t: is_timer(t, "MSRP", "leaveall") and t["ms"] > 0
                          and (t["event"], t["ms"]) != ("expire", 14030)),
    "periodic-stopped": (("timers",), lambda t: is_timer(t, "MSRP", "periodic") and t["ms"] > 2000),
    "periodic-once": (("timers",), lambda t: is_timer(t, "MSRP", "periodic")
                      and (t["event"], t["ms"]) != ("expire", 1000)),
    "last-millisecond-lost": (("mac", "lib", "timers"), lambda entry: entry["ms"] == 600000),
    "opportunities-unseen": (("opportunities",), lambda o: True),
    "peer-unseen": (("applied",), lambda a: True),
    "one-peer-unseen": (("applied",), lambda a: a["ms"] == 25000 and a["what"].startswith("MSRP LeaveAll")),
    "peer-leave-all-unseen": (("applied",), lambda a: a["what"].startswith("MSRP LeaveAll")),
    "stimulus-unseen": (("applied",), lambda a: a["what"].startswith("MSRP Listener Ready Lv")),
    "backpressure-unseen": (("lib",), lambda entry: entry["rc"] != 0),
}
#: the plants that cut a run short: name -> its length in ms
CUT = {"too-short": 900, "wire-cut": 3000}
#: the other plants on what a capture must hold
EVIDENCE = ("receive-lost", "receive-lost-mvrp", "receive-doubled", "receive-early", "receive-mistaken",
            "periodic-slow", "periodic-fast", "expiry-late", "expiry-early", "leave-all-rearmed", "hold-unseen",
            "relabelled", "fixture-unseen", "peer-empty", "withdrawal-elsewhere", "records-empty", "records-cut")


def plant_gone(name: str, doc: dict) -> None:
    """A GONE or a CUT plant."""
    if name in CUT:
        doc["run_ms"] = CUT[name]
        lists, goes = ("applied", "mac", "lib", "timers"), lambda entry: entry["ms"] >= CUT[name]
    else:
        lists, goes = GONE[name]
    for kind in lists:
        doc[kind] = [entry for entry in doc[kind] if not goes(entry)]


def plant_received(name: str, doc: dict) -> None:
    """An EVIDENCE plant on what lwSRP took."""
    received = doc["received"]
    proto = "MVRP" if name == "receive-lost-mvrp" else "MSRP"
    taken = [k for k, r in enumerate(received) if r["proto"] == proto and r["rc"] == 0]
    if name == "receive-lost":
        sent = [a["ms"] for a in doc["applied"] if a["hex"][24:28] == "22ea"]
        del received[taken[sent.index(29000)]]
    elif name == "receive-lost-mvrp":
        del received[taken[-1]]
    elif name == "receive-doubled":
        received.append(dict(received[taken[-1]], us=received[taken[-1]]["us"] + 1000.0))
    else:
        k = next(k for k in taken if received[k]["us"] >= 16000 * 1000.0)
        received[k] = dict(received[k], us=15990 * 1000.0) if name == "receive-early" else \
            dict(received[k - 1], us=16040 * 1000.0, proto="MSRP")


def plant_periodic(name: str, doc: dict) -> None:
    """An EVIDENCE plant on the MSRP periodic timer's times."""
    of = [t for t in doc["timers"] if is_timer(t, "MSRP", "periodic")]
    if name == "periodic-slow":
        doc["timers"] = [t for t in doc["timers"] if t not in of or t["ms"] % 3000 == 1000]
        for t in of:
            t["cs"] *= 3
    elif name == "periodic-fast":
        arm, expiry = (next(t for t in of if (t["event"], t["ms"]) == (event, 1000)) for event in ("arm", "expire"))
        arm["cs"] = 80
        doc["timers"] += [dict(expiry, ms=1800, us=1800000.81), dict(arm, ms=1800, us=1800000.81, cs=20)]
    else:
        shift = 10 if name == "expiry-late" else -10
        for t in of:
            if t["ms"] == 2000:
                t["ms"], t["us"] = t["ms"] + shift, t["us"] + shift * 1000.0


def plant_evidence(name: str, doc: dict) -> None:
    """An EVIDENCE plant."""
    if name.startswith("receive-"):
        plant_received(name, doc)
    elif name.startswith(("periodic-", "expiry-")):
        plant_periodic(name, doc)
    elif name == "leave-all-rearmed":
        first = next(t for t in doc["timers"] if is_timer(t, "MSRP", "leaveall"))
        doc["timers"].append(dict(first, ms=3000, us=3000001.0))
    elif name == "hold-unseen":
        doc["holds"] = []
    elif name == "relabelled":
        doc["scenario"] = "hold"
    elif name == "fixture-unseen":
        doc["fixture"] = False
    elif name == "peer-empty":
        doc["received"] = []
        for entry in doc["applied"]:
            entry["hex"] = "" if entry["hex"][24:28] in ("22ea", "88f5") else entry["hex"]
    elif name == "withdrawal-elsewhere":
        for entry in (next(a for a in doc["applied"] if a["what"].startswith("MSRP Listener Ready Lv")),
                      doc["received"][-1]):
            entry["hex"] = entry["hex"].replace(doc["talker_sid"], f"{int(doc['talker_sid'], 16) ^ 1:016x}")
    else:
        for entry in doc["lib"]:
            entry["hex"] = "" if name == "records-empty" else entry["hex"][:-4]


def off_grid(cap: capture.Capture, ms: int) -> tuple[capture.Mrpdu, float, float] | None:
    """The off-grid control's case: the first MSRP frame after the peer's LeaveAll at ms, whose Join timer expired
    with nothing to send between the frame before and that LeaveAll: a requested transmit opportunity, not the Join
    timer's. With its interval in ms from the frame before, and that idle Join expiry's ms; None if the capture does
    not hold it."""
    frames = [f for f in cap.mrpdus if f.proto == "MSRP" and not f.error and not cap.queued(f)]
    joins = [t["us"] for t in cap.doc["timers"] if t["proto"] == "MSRP" and t["kind"] == "join"
             and t["event"] == "expire"]
    k = next((k for k, f in enumerate(frames) if f.us >= ms * 1000.0), 0)
    if k == 0:
        return None
    before, answer = frames[k - 1], frames[k]
    idle = [u for u in joins if before.us < u < ms * 1000.0]
    if answer.after_join or answer.leave_all_types() or not idle:
        return None
    return answer, (answer.us - before.us) / 1000, idle[-1] / 1000


def first_queued(doc: dict) -> int:
    """The index in doc["mac"] of the first MRPDU that left at or after the hold's end."""
    end = doc["holds"][0][1]
    return next(k for k, m in enumerate(doc["mac"]) if m["ms"] >= end and m["hex"][24:28] in ("22ea", "88f5"))


def plant(name: str, doc: dict) -> None:
    """Change the capture as the defect named would have, in place."""
    scenario = (PLANTS.get(name) or WITHIN.get(name) or ("",))[0]
    if doc["scenario"] != scenario:
        raise SystemExit(f"srptx_plants: {name} plants the {scenario} capture, not the {doc['scenario']} one")
    msrp = frames(doc, "MSRP")
    first = msrp[0]
    header, messages = parse(first)
    if name in TIMING:
        plant_timing(name, msrp, doc)
    elif name in REQUESTED:
        plant_requested(name, doc)
    elif name == "request-unanswered":
        doc["received"] = [r for r in doc["received"] if r["proto"] != "MSRP"]
    elif name in GONE or name in CUT:
        plant_gone(name, doc)
    elif name in EVIDENCE:
        plant_evidence(name, doc)
    elif name in ANSWERS:
        plant_answer(name, doc)
    elif name == "malformed-endmark":
        data = bytearray(bytes.fromhex(first["hex"]))
        end = 14 + 5 + int.from_bytes(data[17:19], "big")
        data[end - 1] = 1
        first["hex"] = data.hex()
    elif name in ("doubled-declaration", "doubled-message", "oversized"):
        msgs = raw(messages)
        domain = next(m for m in msgs if m[0] == 4)
        if name == "doubled-declaration":
            domain[1].append(domain[1][0])
        elif name == "doubled-message":
            msgs.append((4, list(domain[1])))
        else:
            value = 0x06030010
            while len(encode(header, msgs)) // 2 - 14 <= g.MRPDU_MAX:
                domain[1].append(b"\x00\x01" + value.to_bytes(4, "big") + bytes((3 * 36,)))
                value += 2
        first["hex"] = encode(header, msgs)
    elif name in LEAVE_ALL:
        plant_leave_all(name, msrp, doc)
    elif name == "zero-source":
        first["hex"] = first["hex"][:12] + "0" * 12 + first["hex"][24:]
    elif name == "join-late":
        msrp[1]["ms"] += 50
        msrp[1]["us"] += 50 * 1000.0
    elif name == "bench-overrun":
        doc["intra_ms_max_us"] = 1200.0
    elif name == "timer-layout":
        doc["layout_error"] = "a Join timer arm outside its participant's state: lwSRP's port layout changed"
    elif name == "rate":
        at = doc["mac"].index(first)
        doc["mac"][at + 1:at + 1] = [dict(first, ms=first["ms"] + k, us=first["us"] + 1000.0 * k) for k in (1, 2)]
    elif name == "dropped-under-backpressure":
        del doc["mac"][first_queued(doc)]
    elif name == "reordered":
        k = first_queued(doc)
        later = next(j for j in range(k + 1, len(doc["mac"])) if doc["mac"][j]["hex"][24:28] in ("22ea", "88f5"))
        doc["mac"][k]["hex"], doc["mac"][later]["hex"] = doc["mac"][later]["hex"], doc["mac"][k]["hex"]
    elif name == "refused-with-room":
        next(entry for entry in doc["lib"] if entry["rc"] != 0)["ring_used"] = 100
    elif name == "retention-lost":
        refused = next(entry for entry in doc["lib"] if entry["rc"] != 0)
        refused["hex"] = refused["hex"][:-6] + f"{int(refused['hex'][-6:-4], 16) ^ 1:02x}" + refused["hex"][-4:]
    elif name in ("late-stop", "never-stopped"):
        withdraw = capture.applied_ms(capture.Capture(None, doc, []), "MSRP Listener Ready Lv")
        cleared = next(w for w in doc["licence_writes"] if not w[1] & 1 and w[0] > withdraw * 1000)
        closed = next(p for p in doc["policer"] if p["ms"] > withdraw and not p["gate"] & 1)
        if name == "never-stopped":
            doc["licence_writes"].remove(cleared)
            doc["policer"] = [p for p in doc["policer"] if p["ms"] < closed["ms"]]
        else:
            shift = (withdraw + g.LEAVE_MS) - closed["ms"]
            cleared[0] += shift * 1000.0
            for p in doc["policer"]:
                if p["ms"] >= closed["ms"]:
                    p["ms"] += shift
    elif name == "stream-after-stop":
        closed = max(p["ms"] for p in doc["policer"] if not p["gate"] & 1)
        doc["stream"].append([closed + 10, doc["stream"][0][1], 1])
    elif name == "gate-not-licence":
        on = next(k for k, p in enumerate(doc["policer"]) if p["gate"] & 1 and p["aaf"])
        doc["policer"].insert(on + 1, dict(doc["policer"][on], ms=doc["policer"][on]["ms"] + 1, gate=0, aaf=0))
        doc["policer"].insert(on + 2, dict(doc["policer"][on], ms=doc["policer"][on]["ms"] + 2))
    elif name == "aaf-without-licence":
        doc["policer"][0]["aaf"] = 1
    elif name == "stream-without-licence":
        doc["stream"].insert(0, [100, doc["stream"][0][1], 1])
    elif name == "stream-id-unwritten":
        for entry in doc["stream"]:
            entry[1] = "0" * 16
    else:
        raise SystemExit(f"srptx_plants: no plant named {name}")


def planted_findings(out: Path, docs: dict, name: str, scenario: str) -> list[str]:
    """The grade's findings on a copy of scenario's capture with name planted, written beside it."""
    doc = copy.deepcopy(docs[scenario])
    plant(name, doc)
    planted = out / f"{scenario}-{name}.json"
    planted.write_text(json.dumps(doc) + "\n")
    return g.grade(capture.load(planted))[0]


def main() -> int:
    """Every plant against the unplanted captures in one directory: each must be refused by its words, which no
    finding of its unplanted capture holds; every control must grade clean; and each off-grid control must grade
    clean and hold its case."""
    if len(sys.argv) != 2:
        print("usage: srptx_plants.py DIR", file=sys.stderr)
        return 2
    out = Path(sys.argv[1])
    docs = {name: json.loads((out / f"{name}.json").read_text()) for name in ("wire", "hold", "licence")}
    clean = {name: g.grade(capture.load(out / f"{name}.json"))[0] for name in docs}
    escaped = 0
    for name, (scenario, what, words) in PLANTS.items():
        caught = [f for f in planted_findings(out, docs, name, scenario) if words in f]
        if caught and not any(words in f for f in clean[scenario]):
            print(f"ok   {name} ({what}): {caught[0]}")
        else:
            print(f"FAIL {name} ({what}): escaped; wanted {words!r}")
            escaped += 1
    refused = 0
    for name, (scenario, what) in WITHIN.items():
        found = planted_findings(out, docs, name, scenario)
        if found:
            print(f"FAIL {name} ({what}): inside the bound and refused: {found[0]}")
            refused += 1
        else:
            print(f"ok   {name} ({what}): no finding")
    hollow = 0
    for ms in OFF_GRID:
        cap = capture.load(out / f"licence-{ms}.json")
        found, case = g.grade(cap)[0], off_grid(cap, ms)
        if found or case is None or capture.applied_ms(cap, "MSRP LeaveAll, the peer, no re-declaration") != ms:
            print(f"FAIL licence-{ms}: the peer's LeaveAll at ms {ms}, wanted clean with a requested transmit "
                  f"opportunity after an idle Join expiry: {found[:1] or 'none held'}")
            hollow += 1
        else:
            f, gap, idle = case
            print(f"ok   licence-{ms} (the peer's LeaveAll at ms {ms}): no finding; lwSRP's requested transmit "
                  f"opportunity at ms {f.us / 1000:.3f}, {gap:.3f} ms after the frame before, followed its Join "
                  f"expiry at ms {idle:.3f}, which found nothing to send")
    print(f"srptx plants: {len(PLANTS) - escaped} of {len(PLANTS)} refused; {len(WITHIN) - refused} of {len(WITHIN)} "
          f"controls inside their bound clean; {len(OFF_GRID) - hollow} of {len(OFF_GRID)} off-grid controls clean "
          "with their requested transmit opportunity")
    return 1 if escaped or refused or hollow else 0


if __name__ == "__main__":
    sys.exit(main())
