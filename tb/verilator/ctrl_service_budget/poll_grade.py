# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The polls by source (#665): a light base every ordinary pass runs, and the heavy work,
each item its own function, which does its work only once its source has posted it, each at a stated cost.

A pass's polls run from the first firmware poll's entry, ADP's, to the last one's return, SRP's delivery (the
composition's order: ADP, ACMP, MAAP, AECP and its delivery, SRP and its delivery; a test fixture's poll comes after
them all). That section less the items inside it is the pass's base, which every ordinary pass is charged. Each item:

  withdraw   SRP's withdrawal of an interface whose link went down (srp_mbx.c, reset_interface), entered in the poll
             that sees the link level change; its source is a link change, one an interface
  rebuild    SRP's new participants for an interface whose link came back (open_interface), one interface a poll; a
             link change, one an interface
  walk       SRP's walk of a registrar whose attributes changed since the last (snapshot: lwSRP's mrp_attr_visit,
             entered only while the interface is stale); its sources are an attribute's state change, which an SRP
             record, a centisecond of lwSRP's timers and a declaration of THE TRANSMIT's make
  reclaim    lwSRP's reclaim of an interface's freed attributes (mrp_reclaim, entered only once a record or a build
             left one to free); its source is an SRP record or a build
  retained   SRP's retry of a record its participant refused for storage (apply_receive, one waits at a time); its
             source is an SRP record
  mrpdu      an MRPDU a build left owed (build_mrpdu, A3 of ctrl_loop.h, one a poll); its source is THE TRANSMIT's build
  acmp       ACMP's owed frame (acmp_mbx.c's poll, which sends one when ACMP owes one: A3); its sources are ACMP's
             responses and commands, from a record, an ADP record or a TMR_NO_RESP. A call that committed no ACMP frame
             sent nothing and is the base's. The item is the send less the offers nested in it (#908): THE KEPT
             COMMAND's redelivery, which runs only after a send (on_poll), offers the kept record and the records
             behind it to acmp_rx, and each offer is an ACMP record's own (below); and less the timer expiries, the next
  acmp_expiry  a timer expiry the same poll serves after the pass's commands (acmp_mbx.h, THE EXPIRY AFTER THE
             COMMANDS; #1045), a frame it sends included. The load and the rows charge it with its event, as
             event.ACMP, so it is held to that cost with a call of the event's handler (poll_items.NOTE): the dearest
             of its pass, a conservative maximum, since the trace does not say which slot a call noted
  acmp_declined  an offer acmp_rx declined (acmp_mbx.c: on_frame keeps the record, redeliver keeps it kept): a
             decline is told by its successor, since a declined record is kept and no later record is taken while it
             is (on_rx_ready, the redelivery's kept-first order), so the next offer is its re-offer, and an accepted
             one leaves none kept. Its bound: each re-offer follows its own send, and a command is first declined
             only once the one kept before it was accepted, after a send, so in any window the declined offers are at
             most two a sent owed frame and one (DECLINES, held over each log)

ACMP's offers that were accepted are its records' handling, one a command: a ring record's in its handler
(on_frame, record.acmp) and the kept record's in the redelivery, held to the same stated record cost (KEPT).
  aecp       AECP's owed response, a completed command's notification or a probe (aecp.c's transmit, which sends only
             what the core owes); its sources are AECP's records, its applies and its registrations' monitors. A call
             that committed no AECP frame sent nothing and is the base's
  aecp_long  an aecp item whose call committed a notice longer than AECP_FAN_BYTES (aecp.h), an unsolicited
             AEM_RESPONSE (IEEE 1722.1-2021 7.5.2) that fan_out sends a recipient at a time, which a command of the
             largest legal control_data_length answers (9.2.2.6; long_notice.py, #894)

An item nested in another (a walk inside a retained record's apply) is that one's, counted once; ACMP's offers and timer
expiries are items of their own inside its poll. Calls outside the polls (a record's own apply, a build's MRPDU, a
round's notices, the LINK event's withdrawal) are their own source's, not the polls'. What the log does not prove is a
finding of its own (MISSING): an expiry with no call of the handler left to have noted it, an expiry outside the polls,
and polls that did not return. Only a script that ends on a time or an event, not on quiet passes, may cut the last
pass's polls (cut_short): their base is not known, and the items that returned in them are held.

A record's own apply, SRP's (apply_receive outside the polls, the record's handler's: RECORD), is the work its retained
retry repeats, so it is held to the same stated cost (#665): an SRP record dearer than its retry's stated cost fails the
gate as the retry would.

Each cost is the most measured over every group at its point plus 5 %, rounded up to 5 us (100 CPU cycles a
microsecond on the split CPU), or where no group stages an item the cost of the measured work that holds it (STATED_US):
a stated cost is an upper bound, and a gate fails when any measured instance exceeds it
(#665). Each item's arrival bound, from its source's protocol timer or
contract rate, is the response-time method's (docs/design/SPLIT_CONTROL_MEMORY.md section 13).
"""
from __future__ import annotations

import functools
import re
from bisect import bisect_left

import grade
import poll_items
import scenario
import shape_costs

#: A pass's first and last firmware poll, and each item's traced function and its sending channel (poll_items).
FIRST, LAST, ITEMS = poll_items.FIRST, poll_items.LAST, poll_items.ITEMS
#: The stated costs in microseconds at each shape ctrl_loop.h lists (THE SHAPES, shape_costs.Shape: MBX_N_IF,
#: CTRL_SRP_SOURCES, CTRL_SRP_SINKS; #894's held-egress ruling, item (b)(iii)), at 1x1/1if and 8x8/2if each
#: the most measured over every group of arm A and the answering-every-port arm at its point plus 5 %, rounded up to
#: 5 us, and the two-interface shapes both 8x8/2if's. No group stages a retained record or an MRPDU
#: its ring refused, so those two have no measured line: a retained record's retry is the apply an SRP record's handler
#: makes, stated at the SRP record's cost (285 and 365 us; 280 at 1x1/1if before AECP's REBOOT, #871), and an owed
#: MRPDU is a part of a build of one, stated at that pass's cost at the image's shape, CTRL_LOOP_BUILD_ONE_PASS_US as
#: THE SHAPES list it (735 us at 1x1/1if and 1,215 at 8x8/2if; #894's shape ruling, item (b)), which stated_us reads
#: where the table holds 0.
#: The SRP record's and AECP's item (a notice to the
#: registered controllers) are measured on the image whose notice is built once and addressed per recipient and whose
#: SRP comparisons are same()'s (#665: the notice and SRP record cuts), over every group of both arms. On the merge
#: of the TSN stack pin move to 715589c (#665), each cost is the larger of its measurement there and this table's:
#: ACMP's item at 1x1/1if takes the adapter's redelivery of the kept command and the records behind it, which a poll
#: that sends an owed frame now runs (acmp_mbx.c). On the merge of dev-soft-core 0fb66211 (#665), each cost, every item
#: the harness holds a pass's polls to, is the larger of its measurement there and this table's: the polls' base 205
#: and 325 us, the walk 35 at 1x1/1if and the rebuild 690 at 8x8/2if. Measured again on the image under THE TIERS
#: (#894), each the larger of that and this table's: ACMP's owed frame 195 and a notice 275 at 8x8/2if. A notice longer
#: than AECP_FAN_BYTES (aecp_long) is measured over the aecp-largest-notice group alone, the one that stages it
#: (long_notice.py, #894): a 550 B notice to 15 controllers, 34,359 CPU cycles at 1x1/1if, and to 31 on the 8x8 shape
#: with the answering-ports arm, 61,935, at the merge of #810's 084cf7a8 (33,815 and 61,578 before it), plus 5 %.
#: ACMP's item is its send less the offers THE KEPT COMMAND's redelivery nests in it, and a declined offer is its own
#: (#908): measured over backlog-owed, the one group that stages owed ACMP frames, on the image that traces acmp_rx at
#: the head ccb47e39, the send at most 4,744 and 6,134 CPU cycles (the whole poll 12,259 and 15,558 there) and a
#: declined offer 1,589 and 1,550, at 1x1/1if and 8x8/2if. Under #894's edit cut ACMP's item at 1x1/1if is 55 us, the
#: larger of this table's and its send of 4,890 CPU cycles in backlog-owed under the one-row edit's cut (4,723 at
#: 7398ec0a), the code after the map edit's moved by the cut, and at 8x8/2if 70 us, its send of 6,193 cycles in
#: backlog-owed (6,239 at 5b264bf2). With SRP's Talker declarations (#895), measured on their merge with that
#: cut, every group of arm A, the answering-every-port and valid-destinations arms and arm B's aecp groups, each
#: cost the larger of that and this table's: the polls' base at 1x1/1if 215 us, 20,282 CPU cycles in acmp-cmd, where
#: #894's own image measures 18,843 (200 us): MAAP's poll and SRP's delivery, which carry the Talker's declarations
#: and each source's stream_id (#905), and the polls around them, 79 instructions more in that pass; on its merge of
#: #894's SET_CONFIGURATION cut, with srp_mbx_gate's repeat call cut (#895), 225 us, 21,094 cycles in save-held
#: (19,793 before the merge), 262 instructions fewer and 49 more instruction refills in that pass than before, not
#: traced, the code's placement (#909); on that image with the 140 ms bound and the slice rule's 900 us (#895), at
#: 8x8/2if the polls' base 345 us, 32,705 cycles in the answering-every-port arm's notice-every-4, and a notice longer
#: than AECP_FAN_BYTES 700 us, 66,481 cycles in the answering-ports arm's aecp-largest-notice (#909, reported).
#: At 1x1/1if on the SRP cut's head, measured over every arm and group, the AECP notice item 150 us (14,084 CPU cycles
#: in the declaring-outputs arm's aecp-fanout; 210 before) and a notice longer than AECP_FAN_BYTES 315 (29,652 in arm
#: A's aecp-largest-notice; 365 before), each restated from its measurement by the rule by ruling item 4 of 2026-11-20,
#: as the owner decided (#665). With #977's change (the drain's charge, THE SETTLE, lwSRP's one-interface options),
#: measured over every group of every arm on its image (3de17804), the walk is 7,289 cycles in the default (none) arm's
#: srp-register-burst, a registrar walk after a record that replaced both inputs' Talkers, 80 us by the rule (7,025 at
#: the base, dd163e41); every other item's measurement is within this table's, the AECP notice item's 14,370 cycles
#: in the answering-every-port arm's notice-every-0 (14,084 at the base) within its 150 us, not restated: with the
#: rule's 5 % it would state 155, which moves the last queued notice's row past AECP_QUEUED_MS, the stated 130 ms
#: (the queued rule's figure; the owner's bound is 140 ms). With #977's sink index change the walk after a registering
#: record is gone (the sink index, a declaration's walk owed only for a source's StreamID): its heaviest in that group
#: 343 cycles, so the walk is stated 35 us again, as before the drain and settlement change, within it every arm's.
#: With #977's completion cut (the tsn-c-stack completion cut and the hot list relearned on it) the AECP notice item is
#: 15,464 CPU cycles in the answering-ports arm, the most over every arm and group, 165 us by the rule, restated by the
#: ruling of 2026-11-26 on #977 (item 1), so the last queued notice's bound is 135 ms (queued_bound.py; the owner's
#: stays 140).
ONE = dict(base=225, withdraw=90, rebuild=290, walk=35, reclaim=25, retained=285, mrpdu=0, acmp=55, aecp=165,
           aecp_long=315, acmp_declined=20)
TWO = dict(base=345, withdraw=245, rebuild=690, walk=60, reclaim=35, retained=365, mrpdu=0, acmp=70, aecp=275,
           aecp_long=700, acmp_declined=20)
#: 8x8/1if's, one interface's 8x8 streams, each the most measured over every group of arm A on its built image, the
#: answering-every-port arm and the answering-ports arm's aecp-largest-notice on the tree that merges #902 (#894's
#: held-egress ruling, item (b)(iii)) plus 5 %, rounded up to 5 us: the base 21,995 CPU cycles,
#: the withdrawal 10,317, the rebuild 55,813, the walk 4,701, the reclaim 2,604, ACMP's owed frame 6,813 and a declined
#: offer 2,542, a notice 13,297 (the answering-every-port arm) and a long one 30,097; a retained record's retry at the
#: SRP record's measured cost there, 32,421 cycles, 345 us. On the image that merges #902's 234bc149 the walk is 4,905
#: (the srp group) and a notice 13,572 (the answering-every-port arm's notice-every-0), 55 and 145 us by the rule. On
#: the image that merges dev-soft-core 70f4056f (#901, SRP's Talker declarations), over every group of arm A, the
#: answering-every-port, valid-destinations and answering-ports arms, the base is 23,756 (save-held and save-starved)
#: and ACMP's owed frame 7,450 (backlog-owed), 250 and 80 us by the rule, as #901 found the base grown at 1x1/1if.
#: With every Talker declared beside a Listener Ready (srp-talker-held, #930): at 8x8/1if the base 26,255, the walk
#: 11,179, the reclaim 3,292 and a retained record's retry, an SRP record's apply, 42,449, 280, 120, 35 and 450 us by
#: the rule, and at 1x1/1if that apply 26,925, 285 us. Once a Listener's change walks no registrar (#930) the apply,
#: the one of these the cut moves, is 32,618 and 23,144 cycles, 345 and 245 us, so its own measurement states it:
#: 345 at 8x8/1if and 280 at 1x1/1if, an SRP record's there, 285 since AECP's REBOOT merged on the tiers (#871),
#: which 1x1/1if's states (ONE). Measured on that image over every group of every arm,
#: 8x8/1if's reclaim is 3,446 cycles in srp-talker-held, 40 us by the rule.
#: On the composed flip train's final head with attempt 2's cuts (#665's ruling of 2026-11-18, item 2): 8x8/1if base
#: 28,417 CPU cycles (the valid-destinations arm, srp-talker-held), 300 us; 8x8/1if retained 35,350 CPU cycles (the
#: valid-destinations arm, srp-talker-held), 375 us, each by the rule.
#: On the post-flip composition train (#956, #957, #950, #954, #948, #584, #969, #973, #972), measured over every
#: arm and group: 8x8/1if a notice longer than AECP_FAN_BYTES 30,948 CPU cycles (the declaring-outputs arm's
#: aecp-largest-notice; arm A's 30,912), 325 us by the rule (record_classes.rule), raised with every owner bound
#: still held (#665's ruling of 2026-11-23 on the #958 sync's STOP: a further statement over is raised by the same
#: rule while every owner bound holds). With #977's change (the drain's charge, THE SETTLE, lwSRP's one-interface
#: options), measured over every group of every arm on its image (f7d07720, the image 3de17804 links unchanged
#: there), the walk is 18,004 cycles in the default (none) arm's srp-register-burst, a registrar walk after a record
#: that replaced every input's Talker, 190 us by the rule (18,694 at the base, dd163e41); every other item is within
#: this table's. With #977's sink index change that walk is gone (its heaviest in the burst 637 cycles), so it is
#: stated 120 us again, as before the drain and settlement change, within it every arm's. With #977's delivery bound
#: (one binding change or loss completion a delivery), measured over every registering group of both arms at e62e1936,
#: the base is 33,137 cycles in srp-register-swap and the walk 14,270 there, restated by the rule at 350 and 150 us
#: (#977's ruling of 2026-11-27 on the alone records, item 2: no finer split of the delivery).
EIGHT_ONE = dict(base=350, withdraw=110, rebuild=590, walk=150, reclaim=40, retained=375, mrpdu=0, acmp=80, aecp=145,
                 aecp_long=325, acmp_declined=30)
STATED_US = {shape_costs.Shape(1, 2, 2): ONE, shape_costs.Shape(1, 9, 9): EIGHT_ONE, shape_costs.Shape(2, 2, 2): TWO,
             shape_costs.Shape(2, 9, 9): TWO}


#: An SRP record's own apply (srp_mbx:apply_receive outside the polls), held to THE DRAIN's charge of it (#977, its
#: ruling of 2026-11-23, item 4): the retained item's stated cost, the unit, and for a frame of the group's own the
#: registration's stated cost (ctrl_loop.h, CTRL_LOOP_SRP_REG_US) for each Talker value it can register, counted here
#: from its bytes as srp_mbx.c's rx_charge counts them (talker_values), so the firmware's count is held, not read.
RECORD = 'record'
#: An aecp item that committed a notice longer than AECP_FAN_BYTES, held to its own stated cost.
LONG = 'aecp_long'
#: ACMP's offers (#908): one acmp_rx declined, held to its own stated cost; the kept record's accepted re-offer, an
#: ACMP record's handling, held to the stated record cost (load_grade.STATED_US' record.acmp); the offers an ACMP item
#: carries, subtracted from it and from the base and held one by one; and the declines over their bound.
DECLINED, KEPT, OFFERS, DECLINES = 'acmp_declined', 'acmp_kept', 'acmp_offers', 'acmp_declines'
#: ACMP's timer expiry, served in its poll and held to its event's stated cost (load_grade.STATED_US' event.ACMP).
EXPIRY = 'acmp_expiry'
#: What the log lacks to hold a cost, which fails the run as a cost passed does (misses).
MISSING = 'missing'
#: Past any CPU cycle of a log.
END = 1 << 62


@functools.cache
def fan_bytes() -> int:
    """AECP_FAN_BYTES (aecp.h): the longest notice the fan port takes; a longer one goes a recipient at a time."""
    text = (scenario.ROOT / 'sw/firmware/ctrl/aecp/aecp.h').read_text()
    return int(re.search(r'^#define AECP_FAN_BYTES (\d+)u', text, re.M)[1])


def long_notices(log: grade.Log) -> list[int]:
    """The bus cycle of each AECP commit of a notice longer than AECP_FAN_BYTES, sorted: an AEM_RESPONSE (message_type
    1) with the u bit set (IEEE 1722.1-2021 7.5.2), its command_type's top bit."""
    ch = scenario.CH['aecp']
    return sorted(cycle for cycle, c, _, frame in log.tx
                  if c == ch and len(frame) > fan_bytes() and frame[15] & 0x0F == 1 and frame[36] & 0x80)


def stated_us(interfaces: int | shape_costs.Shape) -> dict[str, int]:
    """The base's and each item's stated cost in microseconds at a shape, or at that many interfaces at the shipping
    shape's streams (shape_costs.shape); an owed MRPDU's a build of one's at the shape (shape_costs.at), and a timer
    expiry's its event's (EXPIRY). A shape STATED_US does not state is refused."""
    shape = shape_costs.shape(interfaces, scenario.ROOT)
    if shape not in STATED_US:
        raise ValueError(f'poll_grade.py states no polls at the shape {tuple(shape)}')
    out = dict(STATED_US[shape])
    out['mrpdu'] = shape_costs.at(shape, scenario.ROOT)[shape_costs.BUILD_ONE]
    out[EXPIRY] = expiry_us(shape)
    return out


def expiry_us(shape: shape_costs.Shape) -> int:
    """An ACMP timer expiry's stated cost in microseconds, its event's (load_grade.STATED_US' event.ACMP, the column
    the rows read): 1x1/1if's own, and at every other shape 8x8/2if's, as the sums charge it (load_grade.NEAREST)."""
    import load_grade
    return load_grade.STATED_US['1x1/1if' if shape == shape_costs.shape(1, scenario.ROOT) else '8x8/2if']['event.ACMP']


def record_us(interfaces: int | shape_costs.Shape) -> int:
    """An ACMP record's stated cost in microseconds at that many interfaces, the point's at the pin
    (load_grade.STATED_US, the column the rows read), which the kept record's accepted re-offer is held to (KEPT,
    #908)."""
    import load_grade
    return load_grade.STATED_US['1x1/1if' if shape_costs.interfaces(interfaces) == 1 else '8x8/2if']['record.acmp']


def spans(log: grade.Log) -> dict[str, list[tuple[int, int, int]]]:
    """Each traced label's spans, sorted: (CPU cycle it started, CPU cycles, bus cycle it started)."""
    out: dict[str, list[tuple[int, int, int]]] = {}
    for kind, *rest in log.traced:
        if kind == 'SPAN' and len(rest) >= 5:
            out.setdefault(rest[4], []).append((int(rest[1]), int(rest[2]), int(rest[0])))
    for v in out.values():
        v.sort()
    return out


def sections(traced: dict[str, list[tuple[int, int, int]]]) -> list[tuple[int, int, int]]:
    """Each pass's polls: (CPU cycle the first poll entered, the cycle the last returned, the bus cycle it began),
    the last poll the first one after it, before the next pass's first."""
    firsts, lasts = traced.get(FIRST, []), traced.get(LAST, [])
    out = []
    starts = [s for s, _, _ in lasts]
    for k, (start, _, start_sys) in enumerate(firsts):
        nxt = firsts[k + 1][0] if k + 1 < len(firsts) else END
        j = bisect_left(starts, start)
        if j < len(lasts) and lasts[j][0] < nxt:
            out.append((start, lasts[j][0] + lasts[j][1], start_sys))
    return out


def unreturned(traced: dict, whole: list[tuple[int, int, int]]) -> list[tuple[int, int, int]]:
    """The polls that entered and are in no whole section, as sections to END."""
    entered = {start for start, _, _ in whole}
    return [(start, END, start_sys) for start, _, start_sys in traced.get(FIRST, []) if start not in entered]


def cut_short(steps: list[str]) -> bool:
    """Whether the script can end inside a pass: its last wait is for a time or an event. Quiet passes have closed
    when their wait ends (sim_main.cpp)."""
    waits = [step.split()[1] for step in steps if step.startswith('wait ')]
    return bool(waits) and waits[-1] != 'quiet'


def committed(log: grade.Log) -> dict[int, list[int]]:
    """Each channel's commits, the bus cycles sorted: the head writes that sent a frame, as the ring's records decode.
    A head write that moves the head nowhere sends nothing."""
    out: dict[int, set[int]] = {}
    for cycle, ch, _, _ in log.tx:
        out.setdefault(ch, set()).add(cycle)
    return {ch: sorted(cycles) for ch, cycles in out.items()}


def instances(log: grade.Log, traced: dict, commits: dict[int, list[int]], start: int,
              end: int, longs: list[int] = ()) -> list[tuple[str, int]]:
    """The items inside a pass's polls that did their work, outermost first, each (kind, CPU cycles): an aecp item
    that committed a notice of `longs` (long_notices) is LONG's, and an acmp item is its send, the ACMP offers nested
    in it its OFFERS entry beside it (offers) and each timer expiry in it an item of its own (EXPIRY)."""
    found = []
    for kind, (label, channel) in ITEMS.items():
        rows = traced.get(label, [])
        for s, cycles, s_sys in rows[bisect_left(rows, (start, -1, -1)):]:
            if s >= end:
                break
            end_sys = s_sys + cycles * log.sys_hz // log.cpu_hz
            if channel is not None:
                own = expiries(traced, s, s + cycles) if kind == 'acmp' else []
                if not sent(log, commits.get(scenario.CH[channel], []), (s, cycles, s_sys), own):
                    continue
            long = kind == 'aecp' and bisect_left(longs, end_sys) != bisect_left(longs, s_sys)
            found.append((s, s + cycles, LONG if long else kind))
    out = []
    for kind, s, cycles in outermost(found):
        nested = sum(o[1] for o in offers(traced, s, s + cycles)) if kind == 'acmp' else 0
        served = [(EXPIRY, c) for _, c, _ in expiries(traced, s, s + cycles)] if kind == 'acmp' else []
        out += [(kind, cycles - nested - sum(c for _, c in served)), *served] + ([(OFFERS, nested)] if nested else [])
    return out


def inside(rows: list[tuple[int, int, int]], start: int, end: int) -> list[tuple[int, int, int]]:
    """The spans of rows that start in [start, end)."""
    return rows[bisect_left(rows, (start, -1, -1)):bisect_left(rows, (end, -1, -1))]


def expiries(traced: dict, start: int = -1, end: int = END) -> list[tuple[int, int, int]]:
    """ACMP's timer expiries that start in [start, end)."""
    return inside(traced.get(ITEMS[EXPIRY][0], []), start, end)


def sent(log: grade.Log, marks: list[int], call: tuple[int, int, int], own: list[tuple[int, int, int]]) -> bool:
    """Whether a call committed a frame itself: one of the channel's commits (marks) in its span and in none of the
    spans of `own`, whose frames are their own."""
    count = lambda cycles, at: bisect_left(marks, at + cycles * log.sys_hz // log.cpu_hz) - bisect_left(marks, at)
    return count(call[1], call[2]) > sum(count(cycles, at) for _, cycles, at in own)


def noted(traced: dict, start: int, end: int) -> list[int]:
    """The CPU cycles of each call of ACMP's event handler in [start, end), a pass before its polls: each expiry its
    poll serves was noted by one of them, which one the trace does not say."""
    return [cycles for _, cycles, _ in inside(traced.get(poll_items.NOTE, []), start, end)]


def missing(start_sys: int, what: str) -> dict:
    """A finding of what the log does not prove, at a bus cycle."""
    return dict(kind=MISSING, start_sys=start_sys, cycles=0, what=what)


def outermost(found: list[tuple[int, int, str]]) -> list[tuple[str, int, int]]:
    """The items no other contains, each (kind, CPU cycle it started, CPU cycles): one nested in another is that
    one's."""
    outer, reach = [], -1
    for s, e, kind in sorted(found, key=lambda r: (r[0], -r[1])):
        if s >= reach:
            outer.append((kind, s, e - s))
            reach = e
    return outer


def offers(traced: dict, start: int = -1, end: int = END) -> list[tuple[int, int, bool, int]]:
    """ACMP's offers that start in [start, end), in order, each (CPU cycle, its cost, whether it was the kept record's
    re-offer, the bus cycle): a ring record's, its handler's span (poll_items.HANDLER, the offer and its keep where it
    declined), and the redelivery's re-offer of the kept record, an acmp_rx call outside any handler (redeliver)."""
    handlers, calls = traced.get(poll_items.HANDLER, []), traced.get(poll_items.OFFER, [])
    out = [(s, c, False, s_sys) for s, c, s_sys in handlers[bisect_left(handlers, (start, -1, -1)):] if s < end]
    for s, c, s_sys in calls[bisect_left(calls, (start, -1, -1)):]:
        if s >= end:
            break
        k = bisect_left(handlers, (s + 1, -1, -1)) - 1
        if k < 0 or not handlers[k][0] <= s < handlers[k][0] + handlers[k][1]:
            out.append((s, c, True, s_sys))
    return sorted(out)


def offered(traced: dict, sends: int, limits: dict) -> tuple[dict, list[dict]]:
    """Each ACMP offer of the log graded (#908): an offer is declined exactly when the next offer is the kept record's
    re-offer (poll_items.OFFER), held to DECLINED's cost; the kept record's accepted re-offer is an ACMP record's
    handling, held to KEPT's; and the declines, at most two a send and one. The heaviest of each and those over."""
    every = offers(traced)
    heaviest, over = {DECLINED: 0, KEPT: 0}, []
    declines = 0
    for k, (_, cycles, kept, s_sys) in enumerate(every):
        declined = k + 1 < len(every) and every[k + 1][2]
        kind = DECLINED if declined else KEPT if kept else None
        declines += declined
        if kind is None:
            continue
        heaviest[kind] = max(heaviest[kind], cycles)
        if cycles > limits[kind]:
            over.append(dict(kind=kind, start_sys=s_sys, cycles=cycles))
    if declines > 2 * sends + 1:
        over.append(dict(kind=DECLINES, start_sys=0, cycles=declines, sends=sends))
    return heaviest, over


def talker_values(frame: bytes, most: int) -> int:
    """The Talker values an SRP record can register, as srp_mbx.c's rx_charge bounds them (#977): an MSRP record's
    Talker Messages' vectors, at most `most` (V, record_values) a vector, a vector of no values (a LeaveAll's) skipped
    by its FirstValue with the walk going on, only a VectorHeader of 0 ending a Message's vectors (IEEE 802.1Q-2018
    10.8.1.2, 10.8.2.8), every other Message skipped by its AttributeListLength, none past the PDU's EndMark, and past
    eight Messages the rest at `most` for each 28 octets."""
    if len(frame) <= 15 or frame[12:14] != b'\x22\xea':
        return 0
    at, values = 15, 0
    for messages in range(1 << 16):
        if at + 4 > len(frame):
            break
        if messages == 8:
            return values + most * ((len(frame) - at) // 28)
        kind, alen, length = frame[at], frame[at + 1], int.from_bytes(frame[at + 2:at + 4], 'big')
        if kind == 0 and alen == 0:
            break
        at += 4
        end = len(frame) if length > len(frame) - at else at + length
        while kind in (1, 2) and at + 2 <= end:
            header = int.from_bytes(frame[at:at + 2], 'big')
            if header == 0:
                break
            count = header & 0x1FFF
            values += min(count, most)
            at += 2 + alen + (count + 2) // 3
        at = end
    return values


def record_values(shape: shape_costs.Shape) -> int:
    """SRP_RECORD_VALUES at a shape (srp_mbx.h, V; #977, its ruling of 2026-11-27 on the population bound, item 2),
    the bound and the kept together where its chain's #else states it."""
    text = (scenario.ROOT / 'sw/firmware/ctrl/srp/srp_mbx.h').read_text()
    chain = r'#(?:el)?if CTRL_LOOP_SHAPE\((\d+)u, (\d+)u, (\d+)u\)\n#define SRP_RECORD_VALUES (\d+)u'
    for *head, v in re.findall(chain, text):
        if shape_costs.Shape(*map(int, head)) == shape:
            return int(v)
    return 2 * shape.sinks


def registration_us(shape: shape_costs.Shape) -> int:
    """CTRL_LOOP_SRP_REG_US at a shape (ctrl_loop.h, THE DRAIN's registration cost after THE SHAPES), 0 where its
    chain's #else states it."""
    text = (scenario.ROOT / shape_costs.HEADER).read_text()
    chain = text[text.index("// THE DRAIN's registration cost"):]
    chain = chain[:chain.index('#endif')]
    pattern = r'#(?:el)?if CTRL_LOOP_SHAPE\((\d+)u, (\d+)u, (\d+)u\)\n#define CTRL_LOOP_SRP_REG_US (\d+)u'
    for *head, us in re.findall(pattern, chain):
        if shape_costs.Shape(*map(int, head)) == shape:
            return int(us)
    return int(re.search(r'#else\n#define CTRL_LOOP_SRP_REG_US (\d+)u', chain)[1])


def own_frames(steps: list[str]) -> dict[str, bytes]:
    """The group's tagged frames, by tag: a step `frame <interface> <hex> <tag>` (scenario.tagged)."""
    return {words[3]: bytes.fromhex(words[2]) for words in (step.split() for step in steps)
            if len(words) == 4 and words[0] == 'frame'}


def record_limits(log: grade.Log, traced: dict, interfaces: int | shape_costs.Shape, unit: int,
                  steps: list[str]) -> list[tuple[int, int]]:
    """Each SRP record handler's (CPU cycle it started, the record's stated cost in CPU cycles): the k-th handler's
    record is SRP's k-th commit, and a frame of the group's own is charged its Talker values (talker_values)."""
    shape = shape_costs.shape(interfaces, scenario.ROOT)
    reg = registration_us(shape) * log.cpu_hz // 1_000_000
    frames = own_frames(steps)
    tags = [tag for _, ch, _, tag, _ in log.rxc if ch == scenario.CH['srp']]
    most = record_values(shape)
    return [(start, unit + reg * talker_values(frames.get(tags[k], b''), most) if k < len(tags) else unit)
            for k, (start, _, _) in enumerate(traced.get(poll_items.RECEIVE, []))]


def charged(limits: list[tuple[int, int]], start: int, unit: int) -> int:
    """The stated cost of the SRP record whose apply starts at start: its handler's, the last that started before
    it, or the unit."""
    k = bisect_left(limits, (start, -1)) - 1
    return limits[k][1] if k >= 0 else unit


def held(log: grade.Log, interfaces: int | shape_costs.Shape, steps: list[str] = ()) -> dict:
    """Each pass's base and each item against its stated cost in CPU cycles: the passes, the heaviest of each, every
    one over its cost and what the log lacks to hold one (MISSING), and each LONG item."""
    limits = {kind: us * log.cpu_hz // 1_000_000 for kind, us in stated_us(interfaces).items()}
    limits[RECORD] = limits['retained']
    limits[KEPT] = record_us(interfaces) * log.cpu_hz // 1_000_000
    traced, commits, longs = spans(log), committed(log), long_notices(log)
    heaviest = dict.fromkeys(limits, 0)
    over = []
    whole, long, sends, last, served = sections(traced), [], 0, 0, 0
    cut = unreturned(traced, whole)
    final = [polls for polls in cut if polls[0] == traced[FIRST][-1][0]]
    over += [missing(polls[2], "a pass's polls did not return") for polls in cut
             if polls not in final or not cut_short(steps)]
    for start, end, start_sys in [*whole, *final]:
        items = instances(log, traced, commits, start, end, longs)
        notes, due = noted(traced, last, start), [kind for kind, _ in items].count(EXPIRY)
        served += due
        if due > len(notes):
            over.append(missing(start_sys, f'{due} ACMP timer expiries served, {len(notes)} calls of the event handler '
                                           'in their pass to have noted them'))
        base = [('base', end - start - sum(cycles for _, cycles in items))] if end != END else []
        for kind, cycles in [*base, *items]:
            sends += kind == 'acmp'
            if kind == OFFERS:
                continue
            cycles += max(notes, default=0) if kind == EXPIRY else 0
            heaviest[kind] = max(heaviest[kind], cycles)
            long += [(start_sys, cycles)] if kind == LONG else []
            if cycles > limits[kind]:
                over.append(dict(kind=kind, start_sys=start_sys, cycles=cycles))
        last = end
    if len(expiries(traced)) > served:
        over.append(missing(0, f"{len(expiries(traced)) - served} ACMP timer expiries outside every pass's polls"))
    # ACMP's offers, wherever they ran: the declined ones and the kept record's accepted re-offer (#908)
    found, beyond = offered(traced, sends, limits)
    heaviest.update(found)
    over += beyond
    # each SRP record's own apply: an apply_receive call in no pass's polls, held to its charge (#977)
    polls = [(start, end) for start, end, _ in [*whole, *final]]
    of = record_limits(log, traced, interfaces, limits[RECORD], list(steps))
    for s, cycles, s_sys in traced.get(ITEMS['retained'][0], []):
        k = bisect_left(polls, (s + 1, -1)) - 1
        if k >= 0 and polls[k][0] <= s < polls[k][1]:
            continue
        heaviest[RECORD] = max(heaviest[RECORD], cycles)
        limit = charged(of, s, limits[RECORD])
        if cycles > limit:
            over.append(dict(kind=RECORD, start_sys=s_sys, cycles=cycles, limit=limit))
    # each LONG item, (the bus cycle its pass's polls began, CPU cycles): a long notice's polls, reported
    return dict(passes=len(whole), heaviest=heaviest, limits=limits, over=over, long=long, open=bool(final))


def unheld(results: list[dict]) -> list[str]:
    """A refusal of each group with no pass whose polls returned: no base of it is held (run.graded)."""
    return [f"{g['group']}: no pass's polls returned, so no polls base is held" for g in results
            if not g['passes']['polls']['passes']]


def left_open(results: list[dict]) -> list[str]:
    """A line for each group whose log ends inside its last pass's polls, which the run prints."""
    return [f"{g['group']}: last pass open, its base not held" for g in results if g['passes']['polls']['open']]


def misses(results: list[dict]) -> list[str]:
    """Each finding of held(), named by its group (run.stated_misses)."""
    names = {'base': "a pass's polls base", RECORD: "an SRP record's apply", DECLINED: 'a declined ACMP offer',
             KEPT: "a kept ACMP command's accepted offer"}
    out = []
    for group, polls in ((g['group'], g['passes'].get('polls', {})) for g in results):
        for o in polls.get('over', []):
            if o['kind'] == MISSING:
                out.append(f"{group}: {o['what']} (bus cycle {o['start_sys']}), so a cost is not held")
            elif o['kind'] == DECLINES:
                out.append(f"{group}: {o['cycles']} declined ACMP offers, over their bound of two a sent owed frame "
                           f"and one ({o['sends']} sent)")
            else:
                out.append(f"{group}: {names.get(o['kind'], 'a ' + o['kind'] + ' item')} of {o['cycles']:,} CPU "
                           f"cycles, over its stated {o.get('limit', polls['limits'][o['kind']]):,}")
    return out
