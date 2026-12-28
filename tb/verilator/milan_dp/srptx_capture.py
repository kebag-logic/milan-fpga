# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""srptx_capture.py - what twin_split.cpp --srptx recorded (srptx.hpp), read and matched for srptx_grade.py's rules.

Each MSRP and MVRP frame of the MAC is walked into its Messages (IEEE 802.1Q-2018 10.8.1.2). Then every event keeps
its identity up to the frame that carries it:

  a frame     is the MRPDU the adapter accepted at the same place in the order, and belongs to the transmit
              opportunity in which lwSRP first offered that MRPDU, however long the adapter or a hold kept it (load);
  a receive   is the call in which lwSRP took the peer's MRPDU at the same place in the order, after any call it
              refused (receipts);
  a request   is a timer's expiry or a peer's LeaveAll, and the first frame of a later transmit opportunity answers it:
              a frame built before the request answers nothing of it (requests, answer).

srptx_evidence.py names what a capture must hold and does not.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "sw/firmware/ctrl/test"))
import srp_wire_compare as swc  # noqa: E402

APPLICATIONS = {
    "MSRP": {"ethertype": 0x22EA, "group": "0180c200000e", "types": {1: 25, 2: 34, 3: 8, 4: 4},
             "list_length": True, "four_packed": {3}},
    "MVRP": {"ethertype": 0x88F5, "group": "0180c2000021", "types": {1: 2}, "list_length": False,
             "four_packed": set()},
}
MSRP_NAMES = {1: "Talker Advertise", 2: "Talker Failed", 3: "Listener", 4: "Domain"}
EVENTS = ("New", "JoinIn", "In", "JoinMt", "Mt", "Lv")
DECLARING = {"New", "JoinIn", "JoinMt"}


class Malformed(ValueError):
    """An MRPDU that 10.8 does not allow, named."""


def need(condition: bool, reason: str) -> None:
    """Refuse the MRPDU with the reason named."""
    if not condition:
        raise Malformed(reason)


@dataclass
class Vector:
    leave_all: bool
    first: bytes
    events: list[str]
    raw: bytes


@dataclass
class Message:
    kind: int
    vectors: list[Vector]


@dataclass
class Mrpdu:
    proto: str
    ms: int
    us: float
    frame: bytes
    messages: list[Message] = field(default_factory=list)
    error: str = ""
    accepted_ms: int | None = None   # when the adapter accepted it from lwSRP, matched in order
    built_us: float = 0.0            # its transmit opportunity: when lwSRP first offered it to the adapter
    after_join: bool = False         # the Join timer's (mark_join)
    length: int = 0                  # the MRPDU's own octets, to its PDU EndMark, 0 where error names why not

    def carries(self, record: dict) -> bool:
        """Whether the frame's MRPDU is the one in this record of the adapter's, whole, with nothing after it but the
        padding of a short frame."""
        pdu, record_pdu = self.frame[14:], bytes.fromhex(record["hex"])
        length = self.length or len(record_pdu)
        return record["proto"] == self.proto and pdu[:length] == record_pdu and not any(pdu[length:])

    def values(self) -> list[tuple[int, str, str]]:
        """Every (AttributeType, value, event) the MRPDU carries, FirstValue + k expanded (10.8.2.8)."""
        found = []
        fields = swc.MSRP if self.proto == "MSRP" else {1: swc.Attribute(2, False, ((0, 2),))}
        for m in self.messages:
            for v in m.vectors:
                for k, e in enumerate(v.events):
                    found.append((m.kind, swc.increment(v.first, k, fields[m.kind].increment_fields).hex(), e))
        return found

    def leave_all_types(self) -> set[int]:
        """The AttributeTypes whose Message carries a LeaveAll vector."""
        return {m.kind for m in self.messages if any(v.leave_all for v in m.vectors)}


def walk(proto: str, pdu: bytes) -> tuple[list[Message], int]:
    """The Messages of one MRPDU and its length to the PDU EndMark (IEEE 802.1Q-2018 10.8.1.2: ProtocolVersion,
    Messages, EndMark; a Message is AttributeType, AttributeLength, the MSRP AttributeListLength, then
    vectors to the AttributeList EndMark; a vector is its header, FirstValue, ThreePackedEvents and, for the
    MSRP Listener, FourPackedEvents). Every rule is checked here, apart from the application's tables."""
    app = APPLICATIONS[proto]
    need(len(pdu) >= 3 and pdu[0] == 0, f"{proto} ProtocolVersion or a truncated MRPDU")
    off, messages = 1, []
    while True:
        need(off + 2 <= len(pdu), f"{proto} missing PDU EndMark")
        if pdu[off:off + 2] == b"\0\0":
            off += 2
            break
        kind, length = pdu[off], pdu[off + 1]
        need(kind in app["types"], f"{proto} unknown AttributeType {kind}")
        need(length == app["types"][kind], f"{proto} AttributeType {kind}'s AttributeLength {length}")
        off += 2
        end = len(pdu)
        if app["list_length"]:
            need(off + 2 <= len(pdu), f"{proto} truncated Message header")
            end = off + 2 + int.from_bytes(pdu[off:off + 2], "big")
            off += 2
            need(end <= len(pdu) - 2, f"{proto} AttributeListLength past the MRPDU")
            need(pdu[end - 2:end] == b"\0\0",
                 f"{proto} AttributeList EndMark missing where its AttributeListLength ends")
        vectors = []
        while True:
            need(off + 2 <= end, f"{proto} missing AttributeList EndMark")
            header = int.from_bytes(pdu[off:off + 2], "big")
            off += 2
            if header == 0:
                need(not app["list_length"] or off == end,
                     f"{proto} AttributeList EndMark before its AttributeListLength")
                break
            flag, count = divmod(header, 8192)
            need(flag in (0, 1), f"{proto} reserved LeaveAllEvent")
            need(flag == 1 or count > 0, f"{proto} empty vector without a LeaveAll")
            three = (count + 2) // 3
            four = (count + 3) // 4 if kind in app["four_packed"] else 0
            stop = off + length + three + four
            need(stop <= end - 2, f"{proto} truncated vector")
            packed = pdu[off + length:off + length + three]
            need(all(p < 216 for p in packed), f"{proto} reserved ThreePackedEvents")
            unpacked = [x for p in packed for x in (p // 36, (p // 6) % 6, p % 6)]
            need(not any(unpacked[count:]), f"{proto} nonzero ThreePacked padding")
            vectors.append(Vector(bool(flag), bytes(pdu[off:off + length]), [EVENTS[e] for e in unpacked[:count]],
                                  bytes(pdu[off - 2:stop])))
            off = stop
        need(vectors, f"{proto} empty AttributeList")
        messages.append(Message(kind, vectors))
    need(messages, f"{proto} empty MRPDU")
    need(not any(pdu[off:]), f"{proto} nonzero bytes after the PDU EndMark")
    return messages, off


def after(spans: list, ms: float, bound: float) -> float:
    """ms, or the end of a span of ms that began before the bound was over."""
    return max([ms] + [end for start, end in spans if start <= ms + bound and ms < end])


@dataclass
class Capture:
    path: Path
    doc: dict
    mrpdus: list[Mrpdu]

    @property
    def scenario(self) -> str:
        """The scenario the capture ran."""
        return self.doc["scenario"]

    def held(self, a: float, b: float) -> bool:
        """Whether the span from a to b ms touches a window the MAC refused every beat in."""
        return any(a < h[1] and b >= h[0] for h in self.doc["holds"])

    def counts_from(self, ms: float, bound: float) -> float:
        """From when a bound on what was asked at ms counts: from then, or from the end of a hold that began before
        the bound was over."""
        return after(self.doc["holds"], ms, bound)

    def builds_from(self, ms: float, bound: float) -> float:
        """From when a bound on building what was asked at ms counts. A hold alone delays no MRPDU: lwSRP waits only
        while the adapter refuses one, for want of room in the transmit ring."""
        return after([(r["ms"], r["last_ms"]) for r in self.doc["lib"] if r["rc"] != 0], ms, bound)

    def queued(self, f: Mrpdu) -> bool:
        """Whether the frame waited behind a hold: from its acceptance to its egress the MAC was held."""
        return self.held(f.ms if f.accepted_ms is None else f.accepted_ms, f.ms)


def offers(lib: list[dict]) -> list[tuple[dict, float]]:
    """Each MRPDU the adapter accepted, with the us lwSRP first offered it. lwSRP keeps the MRPDU the adapter refused
    and offers the same one again, so its first refusal is its transmit opportunity."""
    found = []
    kept: dict[str, dict] = {}
    for entry in lib:
        if entry["rc"] != 0:
            kept.setdefault(entry["proto"], entry)
            continue
        first = kept.pop(entry["proto"], entry)
        found.append((entry, first["us"] if first["hex"] == entry["hex"] else entry["us"]))
    return found


def load(path: Path) -> Capture:
    """Read a capture, each MRPDU walked and matched in order to the MRPDU the adapter accepted."""
    doc = json.loads(path.read_text())
    mrpdus = []
    for m in doc["mac"]:
        frame = bytes.fromhex(m["hex"])
        kind = frame[12:14].hex()
        proto = next((p for p, a in APPLICATIONS.items() if kind == f"{a['ethertype']:04x}"), None)
        if proto is None:
            continue
        mrpdu = Mrpdu(proto, m["ms"], m["us"], frame, built_us=m["us"])
        try:
            mrpdu.messages, mrpdu.length = walk(proto, frame[14:])
        except Malformed as error:
            mrpdu.error = str(error)
        mrpdus.append(mrpdu)
    for f, (accepted, built_us) in zip(mrpdus, offers(doc["lib"])):
        if f.carries(accepted):
            f.accepted_ms, f.built_us = accepted["ms"], built_us
    cap = Capture(path, doc, mrpdus)
    mark_join(cap)
    return cap


@dataclass
class Receipt:
    """One of the peer's MRPDUs, from the port to lwSRP."""

    ms: int                          # when it came to the port
    leave_all: bool
    taken_us: float | None = None    # when lwSRP took it, None if it never did


def receipts(cap: Capture, proto: str) -> list[Receipt]:
    """The peer's MRPDUs of one application, each with the call in which lwSRP took it. The receive ring keeps their
    order, and the adapter hands lwSRP the same MRPDU until it is taken, so the k-th is the k-th call that took one;
    a call with other bytes ends the matching, and the MRPDUs from there on count as never taken."""
    calls = iter([r for r in cap.doc["received"] if r["proto"] == proto and r["rc"] == 0])
    found, in_step = [], True
    for a in cap.doc["applied"]:
        data = bytes.fromhex(a["hex"])
        if data[12:14].hex() != f"{APPLICATIONS[proto]['ethertype']:04x}":
            continue
        try:
            messages, length = walk(proto, data[14:])
        except Malformed:                          # srptx_evidence.py names it
            messages, length = [], len(data) - 14
        receipt = Receipt(a["ms"], any(v.leave_all for m in messages for v in m.vectors))
        call = next(calls, None) if in_step else None
        in_step = call is not None and call["us"] >= a["ms"] * 1000.0 and \
            call["hex"][:2 * length] == data[14:14 + length].hex()
        if in_step:
            receipt.taken_us = call["us"]
        found.append(receipt)
    return found


def leave_alls_taken(cap: Capture, proto: str) -> list[float]:
    """When lwSRP took each of the peer's LeaveAlls of one application, in us."""
    return [r.taken_us for r in receipts(cap, proto) if r.leave_all and r.taken_us is not None]


@dataclass
class Request:
    """What makes lwSRP owe a transmit opportunity."""

    what: str
    us: float                        # when it came: the timer's expiry, or the peer's MRPDU at the port
    taken_us: float | None           # when lwSRP had it, None if it never did
    owes_leave_all: bool = False     # the participant's own LeaveAll timer: the answer carries its LeaveAll
    owes_all: bool = False           # a peer's LeaveAll: the answer carries every value the application declares


def requests(cap: Capture, proto: str) -> list[Request]:
    """The requests of one application the capture dates: each expiry of its periodic and its LeaveAll timer, and
    each peer's LeaveAll (rLA! makes the Applicants send again, IEEE 802.1Q-2018 10.7.6.6). Two more are not dated: a
    declaration or a withdrawal by the firmware (asks_anew), and a peer's Lv, JoinMt or Mt, after which Table 10-3 can
    have an Applicant send. A frame that answers one of those reads as the Join timer's, so a stimulus that sends one
    outside a periodic timer's expiry can be refused with no defect."""
    names = {"periodic": "the periodic timer's expiry", "leaveall": "the LeaveAll timer's expiry"}
    taken = receipts(cap, proto)
    found = [Request("the peer's LeaveAll", r.ms * 1000.0, r.taken_us, owes_all=True) for r in taken if r.leave_all]
    for t in cap.doc["timers"]:
        if t["proto"] == proto and t["event"] == "expire" and t["kind"] in names:
            found.append(Request(names[t["kind"]], t["us"], t["us"], t["kind"] == "leaveall"))
    return sorted(found, key=lambda r: r.us)


def answer(cap: Capture, proto: str, request: Request) -> Mrpdu | None:
    """The first frame of the application whose transmit opportunity came once lwSRP had the request."""
    if request.taken_us is None:
        return None
    return next((f for f in cap.mrpdus if f.proto == proto and f.built_us >= request.taken_us), None)


def mark_join(cap: Capture) -> None:
    """Mark each frame its Join timer sent. The Join timer holds every transmit until it expires, so what was asked
    before leaves at the expiry; a frame with a request after the last expiry before it answers that request."""
    for proto in APPLICATIONS:
        joins = [t["us"] for t in cap.doc["timers"]
                 if t["proto"] == proto and t["kind"] == "join" and t["event"] == "expire"]
        asked = [r.taken_us for r in requests(cap, proto) if r.taken_us is not None]
        before = -1.0
        for f in (f for f in cap.mrpdus if f.proto == proto):
            expiry = max((us for us in joins if before < us <= f.built_us), default=None)
            f.after_join = expiry is not None and not any(expiry < us <= f.built_us for us in asked)
            before = f.built_us


def asks_anew(frames: list[Mrpdu]) -> set[int]:
    """The indices of the frames that declare a value the application did not declare before, or withdraw one: the
    firmware asked for them, at a time the capture does not hold. An In or an Mt declares and withdraws nothing: it
    carries the Registrar's state alone (IEEE 802.1Q-2018 10.7.6.5)."""
    declared: dict[tuple[int, str], bool] = {}
    found = set()
    for k, f in enumerate(frames):
        for kind, value, event in f.values():
            if event in ("In", "Mt"):
                continue
            now = event in DECLARING
            if declared.get((kind, value), False) != now:
                found.add(k)
            declared[(kind, value)] = now
    return found


def declared_before(cap: Capture, proto: str, us: float) -> set[tuple[int, str]]:
    """The values the application's frames built before us declared and did not withdraw since."""
    declares: dict[tuple[int, str], bool] = {}
    for f in cap.mrpdus:
        if f.proto == proto and f.built_us < us:
            declares.update({(kind, value): event in DECLARING for kind, value, event in f.values()
                             if event not in ("In", "Mt")})
    return {value for value, now in declares.items() if now}


def label(proto: str, kind: int, value: str) -> str:
    """An attribute as a finding names it: its application, type and stream_id or value."""
    if proto == "MVRP":
        return f"MVRP VID {value}"
    return f"MSRP {MSRP_NAMES[kind]} {'stream_id ' + value[:16] if kind in (1, 2, 3) else 'value ' + value}"


def applied_ms(cap: Capture, prefix: str) -> int | None:
    """The millisecond the first stimulus frame named with this prefix was applied."""
    return next((a["ms"] for a in cap.doc["applied"] if a["what"].startswith(prefix)), None)
