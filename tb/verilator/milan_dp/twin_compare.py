#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""twin_compare.py - the two-placement simulation's comparison (#665).

It reads the capture each half wrote (twin_fabric.cpp, twin_split.cpp, decoded by twin_decode.py)
and compares them by #665's two-placement comparison contract:

  * ADP, ACMP and MAAP: each protocol's frames as an ordered sequence, raw bytes equal. Times are
    never compared between the halves.
  * AECP: the solicited responses as one ordered sequence, raw bytes equal; the unsolicited notices
    as ordered sub-sequences per (command_type, descriptor_type, descriptor_index), sequence_id out
    of the byte compare; the commands the entity sends (CONTROLLER_AVAILABLE) per controller, also
    with sequence_id out of the byte compare (IEEE 1722.1-2021 9.2.2.9 leaves its counter's scope
    open). Equal apart from the F5 difference ledger (LEDGER, sw/firmware/ctrl/aecp/README.md), each
    row asserting its exact fabric and split values, a row that does not hold a finding.
  * MSRP: only the declaration state, each attribute declared or not and its value, at each half's
    LeaveAll boundaries (twin_mrp.py), in order, a run of equal states one state. The event counts
    follow the transmit opportunities and the LeaveAll timer's random draw (IEEE 802.1Q-2018 10.7.4.3),
    so they are graded in each half, not compared.
  * Apart from the ledger, the owed-difference list (OWED, and OWED_GRADES for a defect one half's grade
    finds): differences a later step owes the fix of. Each row names the difference, its cause and the
    owing step and asserts its exact values, so any other difference still fails; a row whose
    difference has gone is a finding too, so the lane that fixes it deletes the row.
  * Each half on its own: what a standard leaves random or bounded against that bound (ADP's and
    MAAP's intervals, the 240 ms AEM response), the notices' sequence_id per registered controller
    (Milan v1.2 5.4.5.1), the entity's own commands' sequence_id per controller, the MRP timers (IEEE
    802.1Q-2018 10.7.4), each MSRP and MVRP attribute's events as an Applicant's (Table 10-3), and
    MVRP's VID 2 (Milan v1.2 4.3.2, 4.4.1), which is not compared across the halves.

An ADP or MAAP frame that one half sent past the other's last is not a difference when the other half's
next one was not yet due at the run's end (its bound, TAIL_MS). Nor is a CONTROLLER_AVAILABLE command to
one controller past the other half's last, under the same bound, when it is that command again (every byte
but the sequence_id) and its own half's history allows it: from that half's previous command to the
controller, at least the monitor's smallest draw after the controller's response to it, whatever its status,
or, when none came, the timeout after it as its one retry, which carries its sequence_id.

  twin_compare.py FABRIC.json SPLIT.json [--report OUT.json] [--report-only]
      every finding as "[DIFF] ...", "[SEQ] ...", "[MRP] ...", "[MVRP] ..." or "[TIME] ...", exit 1 on any
      (0 with --report-only, which only writes the plants' baseline)
  twin_compare.py FABRIC.json SPLIT.json --plant NAME --baseline BASE.json
      one half's capture was planted (the split's, or the fabric's for a FABRIC_PLANTS plant): exit 0 only
      when the comparison refuses it with the plant's words (PLANT_WORDS), in a finding the unplanted
      comparison (BASE.json, a --report) does not make
  twin_compare.py SPLIT.json PLANTED.json --plant NAME --self
      the control: a capture against its planted copy, every finding about the planted protocol (the
      comparison's, and each grade finding the plant adds to the planted half or takes from it)
  twin_compare.py FABRIC.json SPLIT.json --make-plant NAME --out PLANTED.json
      write a capture plant (CAPTURE_PLANTS): the planted half's capture with its planted difference
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import twin_decode as td
from twin_decode import Capture, Sent, aecp, describe, recipient, role
import twin_grades
import twin_mrp
from twin_plants import CAPTURE_PLANTS

CTRL_LOOP_H = Path(__file__).resolve().parents[3] / "sw/firmware/ctrl/loop/ctrl_loop.h"

#: a periodic frame's latest next departure, for the tail rule: ADP's advertise period and largest
#: delay (Milan v1.2 Table 5.50), MAAP's announce interval and its variation (IEEE 1722-2016 Table B.8),
#: and the next CONTROLLER_AVAILABLE to a controller: the monitor's largest draw (Milan v1.2 5.4.5.3,
#: 30 to 60 s) from the last one's response, which comes within its 250 ms timeout and one retry. A later
#: command from that controller draws again, so the next one only comes later (#1115: a frame's timing
#: moves the free-running draw, and the second controller's next one fell past the run's end)
TAIL_MS = {"ADP": 5000 + 4000, "MAAP": 30000 + 2000, "CONTROLLER_AVAILABLE": 60000 + 2 * 250}
#: the monitor's smallest draw after a response, and the response timeout (Milan v1.2 5.4.5.3)
CONTROLLER_AVAILABLE_DRAW_MIN_MS = 30000
CONTROLLER_AVAILABLE_TIMEOUT_MS = 250
#: a tail rule: (its name in a note, whether it excuses an unpaired run at the end, given the run, its own
#: half's whole sequence, the other half's and the name of the half that sent the run)
TailRule = tuple[str, Callable[[list[Sent], list[Sent], list[Sent], str], bool]]

#: the firmware's JoinTime in ms: the split's second MSRP message leaves at it, its second MVRP message one
#: timer tick (1 cs) later
JOIN_MS = 10 * int(re.search(r"^#define CTRL_LOOP_JOIN_CS (\d+)u", CTRL_LOOP_H.read_text(), re.M).group(1))

#: each plant's words, which its refusal against the all-fabric capture must carry
PLANT_WORDS = {
    "byte-flip": "ADP frame 1 differs at byte 34",
    "srp-plus-k": "MSRP Talker Advertise stream_id 024b4c4b4c010001",
    "missing-notification": "the fabric sent and the split did not: AECP notice STOP_STREAMING 0x0005/0 "
                            "to the second controller",
    "uncovered-field": "AECP notice GET_STREAM_INFO 0x0005/0 frame 0 differs at byte 65",
    "output-dest-mac-zero": "AECP notice GET_STREAM_INFO 0x0006/0 frame 0 differs at byte 66",
    "output-notice-dropped": "the fabric sent and the split did not: AECP notice GET_STREAM_INFO 0x0006/0 to the first "
                             "controller",
    "command-byte": "AECP command 0 differs at byte 33",
    "command-sequence": "the CONTROLLER_AVAILABLE commands to the second controller go from sequence_id 0 to 0",
    "response-sequence": "the first controller's CONTROLLER_AVAILABLE response at ms 52806 carries sequence_id 2, its "
                         "command's 1",
    "controller-available-repeats": "[DIFF] the split sent and the fabric did not: AECP command "
                                    "CONTROLLER_AVAILABLE to the second controller",
    "controller-available-refused-repeats": "[DIFF] the split sent and the fabric did not: AECP command "
                                            "CONTROLLER_AVAILABLE to the second controller",
    "controller-available-fresh-retry": "[DIFF] the split sent and the fabric did not: AECP command "
                                        "CONTROLLER_AVAILABLE to the second controller",
    "controller-available-destination": "AECP command CONTROLLER_AVAILABLE to the second controller",
    "controller-available-type": "[DIFF] the split sent and the fabric did not: AECP command command 0x0002 to "
                                 "the second controller",
    "table-10-3": f"[MRP] split MSRP Domain value 06030002: JoinMt at ms {JOIN_MS} is not an Applicant's message: "
                  "from AN, Table 10-3's tx! sends New",
    "received-join": "[MRP] split MSRP Domain value 06030002: JoinMt at ms 31000 is not an Applicant's message: "
                     "from AA with the Registrar IN, QA with the Registrar IN, Table 10-3's tx! sends JoinIn or "
                     "nothing",
    "leave-all-declaration": "MSRP declarations at the LeaveAll boundaries differ: the fabric's [{Talker Advertise "
                             "stream_id 024b4c4b4c010000; Domain value 06030002} x1, {Domain value 06030002} x5], the "
                             "split's [{Talker Advertise stream_id 024b4c4b4c010000; Domain value 06030002} x1, "
                             "{Domain value 06030002} x1, {none} x3]",
    "leave-all-omission": "[MRP] split MSRP Domain value 06030002: nothing at ms 27512 (a LeaveAll) is not an "
                          "Applicant's message: from AA, QA, Table 10-3's txLA! sends JoinMt",
    "talker-failed-back": "MSRP declarations at the LeaveAll boundaries differ: the fabric's [{Talker Advertise "
                          "stream_id 024b4c4b4c010000; Domain value 06030002} x1, {Domain value 06030002} x5], the "
                          "split's [{Talker Failed stream_id 024b4c4b4c010000; Domain value 06030002} x1",
    "mvrp-join-in": f"[MRP] split MVRP VID 0002: JoinIn at ms {JOIN_MS + 10} is not an Applicant's message: from AA, "
                    "Table 10-3's tx! sends JoinMt",
    "mvrp-received-join": "[MRP] split MVRP VID 0002: JoinMt at ms 31010 is not an Applicant's message: from AA with "
                          "the Registrar IN, QA with the Registrar IN, Table 10-3's tx! sends JoinIn or nothing",
}
#: the words of the control against the unplanted capture, where they differ
SELF_WORDS = {
    "leave-all-declaration": "MSRP declarations at the LeaveAll boundaries differ",
    "talker-failed-back": "MSRP declarations at the LeaveAll boundaries differ",
}
PLANTED_PROTOCOL = {"byte-flip": "ADP", "srp-plus-k": "MSRP", "missing-notification": "AECP",
                    "uncovered-field": "AECP", "output-dest-mac-zero": "AECP", "output-notice-dropped": "AECP",
                    "command-byte": "AECP",
                    "command-sequence": "AECP", "response-sequence": "AECP",
                    "controller-available-repeats": "AECP", "controller-available-destination": "AECP",
                    "controller-available-type": "AECP", "controller-available-refused-repeats": "AECP",
                    "controller-available-fresh-retry": "AECP",
                    "table-10-3": "MSRP",
                    "received-join": "MSRP", "leave-all-declaration": "MSRP", "leave-all-omission": "MSRP",
                    "talker-failed-back": "MSRP", "mvrp-join-in": "MVRP", "mvrp-received-join": "MVRP"}


# ---- the ordered raw-byte comparison ---------------------------------------

def first_byte(a: bytes, b: bytes) -> int:
    """The first byte two frames differ at (the shorter one's length when one is a prefix)."""
    return next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))


def tail_allowed(proto: str, extra: list[Sent], other: list[Sent], run_ms: int) -> bool:
    """Unpaired trailing frames of a periodic protocol, the other half's next not yet due at the run's end."""
    if proto not in TAIL_MS or not other:
        return False
    return run_ms - other[-1].ms < TAIL_MS[proto] and extra[0].ms > other[-1].ms


@dataclass(frozen=True)
class Ordering:
    """How one sequence is compared: its name in a finding, what pairs two frames, what is compared."""

    label: str
    key: Callable[[Sent], tuple]
    body: Callable[[Sent], bytes]


def raw_ordering(proto: str) -> Ordering:
    """A protocol compared frame by frame on its message_type, raw bytes."""
    return Ordering(f"{proto} frame", lambda s: (s.data[s.at + 1] & 0x0F,), lambda s: s.data)


def compare_ordered(proto: str, fab: list[Sent], spl: list[Sent], run_ms: int,
                    order: Ordering, tail: TailRule | None = None) -> tuple[list[str], list[str]]:
    """Pair the two sequences in order by key, then compare each pair's bytes; findings and notes. An
    unpaired run at the end is judged by the tail rule, the protocol's own TAIL_MS one by default."""
    name, excused = tail or (proto, lambda run, _own, other, _half: tail_allowed(proto, run, other, run_ms))
    findings: list[str] = []
    notes: list[str] = []
    matcher = difflib.SequenceMatcher(None, [order.key(x) for x in fab], [order.key(x) for x in spl],
                                      autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            for i, j in zip(range(i1, i2), range(j1, j2)):
                a, b = order.body(fab[i]), order.body(spl[j])
                if a != b:
                    at = first_byte(a, b)
                    findings.append(f"[DIFF] {order.label} {i} differs at byte {at} (fabric {a[at:at + 8].hex()}, "
                                    f"split {b[at:at + 8].hex()}): {describe(proto, fab[i])}")
            continue
        last = i2 == len(fab) and j2 == len(spl)
        if last and j1 == j2 and excused(fab[i1:i2], fab, spl, "fabric"):
            notes.append(f"[TAIL] {name}: the fabric's last {i2 - i1} frame(s), the split's next not yet due")
        elif last and i1 == i2 and excused(spl[j1:j2], spl, fab, "split"):
            notes.append(f"[TAIL] {name}: the split's last {j2 - j1} frame(s), the fabric's next not yet due")
        else:
            findings += [f"[DIFF] the fabric sent and the split did not: {describe(proto, x)}" for x in fab[i1:i2]]
            findings += [f"[DIFF] the split sent and the fabric did not: {describe(proto, x)}" for x in spl[j1:j2]]
    return findings, notes


# ---- AECP --------------------------------------------------------------------

def response_key(s: Sent) -> tuple:
    """What pairs two solicited responses: the controller, the message type, the sequence_id, the command."""
    f = aecp(s)
    return (f.controller, f.message_type, f.seq, f.command, f.descriptor)


RESPONSES = Ordering("AECP response", response_key, lambda s: s.data)
#: the commands the entity sends, paired per controller by their command, compared without their sequence_id:
#: IEEE 1722.1-2021 9.2.2.9 says only that it "is incremented on each command sent", not whether per entity or
#: per controller, so each half's is graded on its own (twin_grades.grade_commands)
COMMANDS = Ordering("AECP command", lambda s: (aecp(s).message_type, aecp(s).command), td.without_seq)


def notice_ordering(key: tuple) -> Ordering:
    """One notice sub-sequence: its frames paired by recipient, compared without their sequence_id."""
    command, pair = key
    name = td.AEM_COMMANDS.get(command, f"command {command:#06x}")
    return Ordering(f"AECP notice {name} {pair[0]:#06x}/{pair[1]} frame", lambda s: (recipient(s),), td.without_seq)


def controller_available_tail(run_ms: int, answers: dict[str, dict[int, list[tuple[int, int]]]]) -> TailRule:
    """The entity's commands' tail rule: each unpaired command is a CONTROLLER_AVAILABLE, the other half's
    last command to that controller again but for its sequence_id, past the other half's last within
    TAIL_MS. Its own half's previous command to the controller was answered, whatever the status, at least
    the monitor's smallest draw before it (aecp.c's probe_reply re-arms the monitor on any matching
    response, as twin_grades.answers counts it); or it was not, and this command is its one retry, with its
    sequence_id, the timeout after it."""
    def excused(run: list[Sent], own: list[Sent], other: list[Sent], half: str) -> bool:
        """Whether every command of the run is one this rule excuses."""
        if not tail_allowed("CONTROLLER_AVAILABLE", run, other, run_ms):
            return False
        for s in run:
            f = aecp(s)
            at = own.index(s)
            if f.command != twin_grades.CONTROLLER_AVAILABLE or td.without_seq(s) != td.without_seq(other[-1]):
                return False
            if at == 0:
                return False
            before = own[at - 1]
            response = [t for t, q in answers[half].get(f.target, []) if q == aecp(before).seq and t >= before.ms]
            retry = f.seq == aecp(before).seq and not (at >= 2 and aecp(own[at - 2]).seq == f.seq)
            if not response and not retry:
                return False
            earliest = (response[0] + CONTROLLER_AVAILABLE_DRAW_MIN_MS if response
                        else before.ms + CONTROLLER_AVAILABLE_TIMEOUT_MS)
            if s.ms < earliest:
                return False
        return True
    return "CONTROLLER_AVAILABLE", excused


def compare_aecp(fab: list[Sent], spl: list[Sent], run_ms: int,
                 answers: dict[str, dict[int, list[tuple[int, int]]]]) -> tuple[list[str], list[str]]:
    """The responses in order; the notices per (command_type, descriptor) in order, sequence_id
    excluded; the entity's own commands per controller, each half's controller answers by its name."""
    findings, notes = compare_ordered("AECP", [x for x in fab if role(x) == "response"],
                                      [x for x in spl if role(x) == "response"], run_ms, RESPONSES)
    keys = sorted({td.notice_key(x) for x in fab + spl if role(x) == "notice"})
    for key in keys:
        d, n = compare_ordered("AECP", [x for x in fab if role(x) == "notice" and td.notice_key(x) == key],
                               [x for x in spl if role(x) == "notice" and td.notice_key(x) == key], run_ms,
                               notice_ordering(key))
        findings += d
        notes += n
    for entity in sorted({recipient(x) for x in fab + spl if role(x) == "command"}):
        d, n = compare_ordered("AECP", [x for x in fab if role(x) == "command" and recipient(x) == entity],
                               [x for x in spl if role(x) == "command" and recipient(x) == entity], run_ms,
                               COMMANDS, controller_available_tail(run_ms, answers))
        findings += d
        notes += n
    return findings, notes


# ---- MSRP: the declarations at the LeaveAll boundaries -------------------------

Attributes = dict[tuple[int, str], list[str]]


def msrp_attributes(frames: list[Sent]) -> Attributes:
    """Each MSRP attribute's ordered events (its ThreePacked event, and its FourPacked one where it has
    one), whatever MRPDU and Message carried them; LeaveAll is not part of the event. The owed rows read
    them."""
    found: Attributes = {}
    for s in frames:
        for e in td.msrp_events(s)[0]:
            found.setdefault((e.kind, e.value), []).append(e.event if e.four is None else f"{e.event}/{e.four}")
    return found


def runs(states: list[str]) -> list[tuple[str, int]]:
    """A sequence of declaration states as runs, a state and how many boundaries in a row show it."""
    found: list[tuple[str, int]] = []
    for state in states:
        if found and found[-1][0] == state:
            found[-1] = (state, found[-1][1] + 1)
        else:
            found.append((state, 1))
    return found


def compare_declarations(fab: twin_mrp.Grade, spl: twin_mrp.Grade, left_out: set) -> list[str]:
    """The declaration state at each half's LeaveAll boundaries (#665), the
    attributes an owed row covers left out: the halves' sequences of states equal, a run of equal states
    one state. The boundaries are paired by the states they show, in order, never by their times or their
    count, which the LeaveAll timer's random draw sets (IEEE 802.1Q-2018 10.7.4.3)."""
    rf = runs(twin_mrp.declarations(fab, left_out))
    rs = runs(twin_mrp.declarations(spl, left_out))
    if [state for state, _ in rf] == [state for state, _ in rs]:
        return []
    return [f"[DIFF] MSRP declarations at the LeaveAll boundaries differ: the fabric's [{shown_runs(rf)}], "
            f"the split's [{shown_runs(rs)}]"]


def shown_runs(found: list[tuple[str, int]]) -> str:
    """Declaration-state runs as a finding prints them: "{Domain value 06030002} x6"."""
    return ", ".join(f"{state} x{n}" for state, n in found)


def msrp_headers(frames: list[Sent]) -> set[str]:
    """The Ethernet headers a half's MSRP frames carry."""
    return {s.data[:14].hex() for s in frames}


# ---- the F5 difference ledger and the owed-difference list -------------------

@dataclass(frozen=True)
class Half:
    """What a row reads in one half: its AECP frames, its MSRP attributes and its stimulus."""

    aecp: list[Sent]
    msrp: Attributes
    capture: Capture


@dataclass(frozen=True)
class Row:
    """One row: what it covers in a half, its clause, the exact value each half must show and how a
    finding prints what a half showed. Owed rows also name their cause and owing step."""

    name: str
    clause: str
    select: Callable[[Half], list]
    fabric: Callable[[Half, list], bool]
    split: Callable[[Half, list], bool]
    fabric_says: str
    split_says: str
    shown: Callable[[list], str]
    cause: str = ""
    owed_to: str = ""


def responses(h: Half, seq: int) -> list[Sent]:
    """The solicited responses to the first controller's command with that sequence_id."""
    return [s for s in h.aecp if role(s) == "response" and aecp(s).seq == seq
            and aecp(s).controller == 0x1111222233334444]


def notices(h: Half, command: int, pair: tuple[int, int]) -> list[Sent]:
    """The notices of one (command_type, descriptor) sub-sequence."""
    return [s for s in h.aecp if role(s) == "notice" and td.notice_key(s) == (command, pair)]


def stimulus(h: Half, seq: int) -> bytes:
    """The first controller's command with that sequence_id, as applied: its bytes after the sequence_id,
    to its control_data_length."""
    d = next(a.data for a in h.capture.applied if a.data[14] == 0xFB and a.data[15] & 1 == 0
             and int.from_bytes(a.data[26:34], "big") == 0x1111222233334444
             and int.from_bytes(a.data[34:36], "big") == seq)
    return d[36:26 + ((d[16] & 0x07) << 8 | d[17])]


def body(s: Sent) -> bytes:
    """A PDU's bytes after its sequence_id, to its control_data_length."""
    return s.data[s.at + 22:s.at + 12 + td.control_length(s)]


def shown_aecp(frames: list) -> str:
    """AECP frames as a finding prints them."""
    return "[" + "; ".join(f"{td.command_name(aecp(s))} to {td.who(recipient(s))} status {aecp(s).status} "
                           f"{body(s).hex()}" for s in frames) + "]"


FIRST, SECOND = 0x1111222233334444, 0x2222333344445555
MVU = td.MVU_PROTOCOL
SYSTEM_UNIQUE_ID = bytes.fromhex("0102030405060708")


def configuration(s: Sent) -> int:
    """A READ_DESCRIPTOR PDU's configuration_index (IEEE 1722.1-2021 7.4.5.1)."""
    return int.from_bytes(s.data[s.at + 24:s.at + 26], "big")


def statuses(frames: list[Sent]) -> list[tuple[int, int]]:
    """Each frame's message_type and status."""
    return [(aecp(s).message_type, aecp(s).status) for s in frames]


def current_fields(h: Half, before_ms: int) -> bytes | None:
    """STREAM_INPUT 0's current stream info: its last GET_STREAM_INFO notice's fields before `before_ms`."""
    found = [s for s in notices(h, 0x000F, (5, 0)) if s.ms <= before_ms]
    return td.stream_info(found[-1]) if found else None


def holds_current(h: Half, sel: list[Sent]) -> bool:
    """One NOT_SUPPORTED response whose fields are STREAM_INPUT 0's current stream info (its last notice's,
    over the notice's shorter length), then zero."""
    current = current_fields(h, sel[0].ms) if len(sel) == 1 else None
    fields = td.stream_info(sel[0]) if sel else b""
    return statuses(sel) == [(1, 11)] and current is not None and fields[:len(current)] == current \
        and not any(fields[len(current):])


#: The F5 difference ledger (sw/firmware/ctrl/aecp/README.md, Observed difference rows 1 to 4, the
#: Non-AEM contract's reserved type and HDCP_APM): the stimulus reaches every row (twin.hpp), and each
#: asserts its exact values (#665): a row no stimulus reaches is unproven. Rows 5 (the started state's
#: GET_STREAM_INFO notice) and 6 (the release notice's UNLOCK flag) are not rows: at this processor pin
#: the fabric sends both as the split does, and the ledger records only real differences, so the
#: notice comparison holds them equal.
LEDGER = (
    Row("root-configuration-index", "IEEE 1722.1-2021 7.4.5.1/2; aecp/README.md, Observed difference row 1",
        lambda h: responses(h, 11),
        lambda h, sel: [(aecp(s).status, configuration(s), aecp(s).descriptor) for s in sel] == [(7, 1, (0, 0))],
        lambda h, sel: [(aecp(s).status, configuration(s), aecp(s).descriptor) for s in sel] == [(0, 0, (0, 0))],
        "one response, BAD_ARGUMENTS, the received configuration_index 1",
        "one response, SUCCESS, the ENTITY descriptor at configuration_index 0", shown_aecp),
    Row("set-stream-info-current-fields", "IEEE 1722.1-2021 7.4.15.1; aecp/README.md, Observed difference row 2",
        lambda h: responses(h, 12),
        lambda h, sel: statuses(sel) == [(1, 11)] and td.stream_info(sel[0]) == bytes(80),
        holds_current,
        "one response, NOT_SUPPORTED, the command's fields echoed (all zero)",
        "one response, NOT_SUPPORTED, STREAM_INPUT 0's current fields (its last GET_STREAM_INFO notice's)",
        shown_aecp),
    Row("system-unique-id", "Milan v1.2 5.4.4.2/3; aecp/README.md, Observed difference row 3",
        lambda h: responses(h, 18) + responses(h, 19),
        lambda h, sel: statuses(sel) == [(7, 1), (7, 1)]
        and [body(s) for s in sel] == [stimulus(h, 18), stimulus(h, 19)],
        lambda h, sel: statuses(sel) == [(7, 0), (7, 0)]
        and [body(s) for s in sel] == [MVU + bytes.fromhex(f"000{c}0000") + SYSTEM_UNIQUE_ID for c in (1, 2)],
        "SET and GET_SYSTEM_UNIQUE_ID each refused NOT_IMPLEMENTED, the command echoed",
        "SET_SYSTEM_UNIQUE_ID SUCCESS and GET_SYSTEM_UNIQUE_ID SUCCESS, each with system_unique_id "
        "0102030405060708", shown_aecp),
    Row("default-format-override-notice", "Milan v1.2 5.4.5.2; aecp/README.md, Observed difference row 4",
        lambda h: notices(h, 0x0008, (5, 0)),
        lambda h, sel: sel == [],
        lambda h, sel: [(recipient(s), aecp(s).status, s.data[s.at + 28:s.at + 36]) for s in sel]
        == [(SECOND, 0, bytes.fromhex("0205022002006000"))],
        "no SET_STREAM_FORMAT notice for the default-valued SET",
        "one SET_STREAM_FORMAT notice of STREAM_INPUT 0's format to the second controller", shown_aecp),
    Row("reserved-message-type", "IEEE 1722.1-2021 Table 9-1, 9.2.2.4; aecp/README.md, Non-AEM contract",
        lambda h: responses(h, 14),
        lambda h, sel: statuses(sel) == [(11, 1)],
        lambda h, sel: sel == [],
        "one frame, message_type 11, status 1", "nothing", shown_aecp),
    Row("hdcp-apm-data", "IEEE 1722.1-2021 9.7.4; aecp/README.md, Non-AEM contract",
        lambda h: responses(h, 22),
        lambda h, sel: statuses(sel) == [(9, 1)] and [body(s) for s in sel] == [stimulus(h, 22)],
        lambda h, sel: statuses(sel) == [(9, 1)] and [body(s) for s in sel] == [bytes(6)],
        "HDCP_APM_RESPONSE NOT_IMPLEMENTED echoing the HDCP data and its length",
        "HDCP_APM_RESPONSE NOT_IMPLEMENTED with no HDCP data, its flags and fragment offset kept", shown_aecp),
)

#: The owed-difference list, apart from the ledger (#665): each row names the
#: difference, its cause and the step that owes the fix, and asserts its exact values in both halves. None is owed at
#: this head: its row stream-output-0-dest-mac, the split's declared STREAM_OUTPUT 0 notices with stream_dest_mac 0,
#: went with #943, whose firmware answers the Talker's MAAP address, so both halves send the same notices.
OWED: tuple[Row, ...] = ()


@dataclass(frozen=True)
class GradeRow:
    """An owed defect one half's grade finds: the half, the grade findings the row covers, the exact behaviour
    it asserts, its cause and the step that owes the fix. A row whose findings have gone is a finding, so the
    lane that fixes the defect deletes the row."""

    name: str
    clause: str
    placement: str
    covers: Callable[[str], bool]
    shown: Callable[[Capture], str]
    says: str
    cause: str
    owed_to: str


#: The owed defects a half's grade finds, apart from the differences OWED holds: each covers its grade
#: findings while the half shows exactly the behaviour it asserts. None is owed at this head: the three rows
#: it held, the all-fabric half's #857 and #860 defects, went with processor 801ef228 (#893), which fixed them.
OWED_GRADES: tuple[GradeRow, ...] = ()


def apply_grade_rows(cap: Capture, findings: list[str]) -> tuple[list[str], list[str]]:
    """Each owed grade row of one half: while it holds, the findings it covers are taken out. The half's
    remaining grade findings, with any the rows make, and the notes."""
    rest, notes = list(findings), []
    for row in (r for r in OWED_GRADES if r.placement == cap.placement):
        covered = [f for f in findings if row.covers(f)]
        if not covered:
            rest.append(f"[DIFF] owed row {row.name}: the defect has gone, the {cap.placement} half's grade finds "
                        f"none of it; the lane that fixed it ({row.owed_to}) deletes the row")
        elif row.shown(cap) == row.says:
            rest = [f for f in rest if f not in covered]
            notes.append(f"[OWED] {row.name}: the {cap.placement} half sends {row.says} ({row.clause}; "
                         f"cause: {row.cause}; owed to {row.owed_to})")
        else:
            rest.append(f"[DIFF] owed row {row.name} does not hold: the {cap.placement} half sent {row.shown(cap)} "
                        f"(the row: {row.says})")
    return rest, notes


def apply_rows(rows: tuple[Row, ...], fab: Half, spl: Half, owed: bool) -> tuple[list, list, list[str], list[str]]:
    """Check each row in both halves and take what it covers out of them; the remaining AECP frames,
    the remaining MSRP attributes, the notes and the findings."""
    notes: list[str] = []
    findings: list[str] = []
    covered_f: list = []
    covered_s: list = []
    kind = "owed row" if owed else "AECP ledger row"
    for row in rows:
        f, s = row.select(fab), row.select(spl)
        covered_f += f
        covered_s += s
        if owed and normalized(f) == normalized(s):
            findings.append(f"[DIFF] {kind} {row.name}: the difference has gone, both halves send "
                            f"{row.shown(f)}; the lane that fixed it ({row.owed_to}) deletes the row")
        elif row.fabric(fab, f) and row.split(spl, s):
            tail = f"; cause: {row.cause}; owed to {row.owed_to}" if owed else ""
            notes.append(f"[{'OWED' if owed else 'LEDGER'}] {row.name}: the fabric sends {row.fabric_says}, "
                         f"the split {row.split_says} ({row.clause}{tail})")
        else:
            findings.append(f"[DIFF] {kind} {row.name} does not hold: the fabric sent {row.shown(f)} (the row: "
                            f"{row.fabric_says}), the split {row.shown(s)} (the row: {row.split_says})")
    rest_f = [x for x in fab.aecp if not any(x is y for y in covered_f)]
    rest_s = [x for x in spl.aecp if not any(x is y for y in covered_s)]
    return rest_f, rest_s, notes, findings


def normalized(items: list) -> list:
    """A row's selection as two halves could share it: notices without their sequence_id."""
    return [td.without_seq(x) if isinstance(x, Sent) else x for x in items]


# ---- the verdict --------------------------------------------------------------

def compare_rows(hf: Half, hs: Half) -> tuple[list[Sent], list[Sent], set, list[str], list[str]]:
    """The ledger and the owed rows between the placements: the AECP frames no row covers, the MSRP attributes
    an owed row covers, the notes and the findings."""
    aecp_f, aecp_s, notes, findings = apply_rows(LEDGER, hf, hs, owed=False)
    aecp_f, aecp_s, n, d = apply_rows(OWED, Half(aecp_f, hf.msrp, hf.capture), Half(aecp_s, hs.msrp, hs.capture),
                                      owed=True)
    owed_msrp = {x[0] for row in OWED for x in row.select(hf) + row.select(hs) if not isinstance(x, Sent)}
    return aecp_f, aecp_s, owed_msrp, notes + n, findings + d


def compare(fab: Capture, spl: Capture, between_placements: bool = True) -> dict:
    """Every finding and note of the two captures. The ledger, the owed lists and each half's grades are the
    two placements' comparison's. The plants' control compares a half with its own planted copy, and adds each
    grade finding the plant gives the planted half or takes from it."""
    findings: list[str] = []
    notes: list[str] = []
    run_ms = min(fab.run_ms, spl.run_ms)
    for proto in ("ADP", "ACMP", "MAAP"):
        d, n = compare_ordered(proto, fab.frames.get(proto, []), spl.frames.get(proto, []), run_ms,
                               raw_ordering(proto))
        findings += d
        notes += n
    hf = Half(fab.frames.get("AECP", []), msrp_attributes(fab.frames.get("MSRP", [])), fab)
    hs = Half(spl.frames.get("AECP", []), msrp_attributes(spl.frames.get("MSRP", [])), spl)
    aecp_f, aecp_s, owed_msrp = hf.aecp, hs.aecp, set()
    if between_placements:
        aecp_f, aecp_s, owed_msrp, n, d = compare_rows(hf, hs)
        notes += n
        findings += d
    d, n = compare_aecp(aecp_f, aecp_s, run_ms, {"fabric": twin_grades.answers(fab), "split": twin_grades.answers(spl)})
    findings += d
    notes += n
    findings += compare_declarations(twin_mrp.grade(fab), twin_mrp.grade(spl), owed_msrp)
    if msrp_headers(fab.frames.get("MSRP", [])) != msrp_headers(spl.frames.get("MSRP", [])):
        findings.append("[DIFF] MSRP: the halves' frames carry different Ethernet headers")
    (gf, mf), (gs, ms) = twin_grades.grade(fab), twin_grades.grade(spl)
    measured = {}
    if between_placements:
        for cap, graded, m in ((fab, gf, mf), (spl, gs, ms)):
            rest, n = apply_grade_rows(cap, graded)
            findings += rest
            notes += n
            measured[cap.placement] = m
    else:
        findings += [f for f in gs if f not in gf]
        findings += [f"[GRADE] the planted half no longer makes: {f}" for f in gf if f not in gs]
    return {"findings": findings, "notes": notes, "measured": measured,
            "counts": {c.placement: {p: len(v) for p, v in sorted(c.frames.items())} for c in (fab, spl)}}


def plant_verdict(report: dict, name: str, baseline: list[str] | None) -> int:
    """0 when the plant is refused by its words, in a finding the baseline does not make (or, for --self, with
    every finding about the planted protocol)."""
    words = PLANT_WORDS[name] if baseline is not None else SELF_WORDS.get(name, PLANT_WORDS[name])
    hits = [f for f in report["findings"] if words in f]
    if baseline is None:
        ok = bool(hits) and all(PLANTED_PROTOCOL[name] in f for f in report["findings"])
    else:
        ok = any(h not in baseline for h in hits)
    print(f"plant {name}: {'REFUSED' if ok else 'ESCAPED'} by \"{words}\"")
    return 0 if ok else 1


def main() -> int:
    """Compare two captures, grade a plant, or write a capture plant."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("fabric", type=Path)
    parser.add_argument("split", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--plant", choices=sorted(PLANT_WORDS))
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--self", dest="self_control", action="store_true")
    parser.add_argument("--make-plant", choices=sorted(CAPTURE_PLANTS))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--report-only", action="store_true",
                        help="write the report and exit 0: the plants' baseline, whose verdict is make twin's")
    args = parser.parse_args()
    if args.make_plant:
        planted = CAPTURE_PLANTS[args.make_plant](json.loads(args.fabric.read_text()),
                                                 json.loads(args.split.read_text()))
        args.out.write_text(json.dumps(planted) + "\n")
        print(f"plant {args.make_plant}: written to {args.out.name}")
        return 0
    fab, spl = td.load(args.fabric), td.load(args.split)
    report = compare(fab, spl, between_placements=not args.self_control)
    for line in report["notes"] + report["findings"]:
        print(line)
    if args.report:
        args.report.write_text(json.dumps(report, indent=1) + "\n")
    if args.plant:
        base = None if args.self_control else json.loads(args.baseline.read_text())["findings"]
        return plant_verdict(report, args.plant, base)
    print(f"twin: {len(report['findings'])} finding(s); counts {report['counts']}")
    return 1 if report["findings"] and not args.report_only else 0


if __name__ == "__main__":
    sys.exit(main())
