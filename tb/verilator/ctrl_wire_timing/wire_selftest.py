# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The wire-timing grader's controls (#665, #868), on synthetic logs, with no build, and its plants on real logs.

Each clean log (wire_synth.py) must pass. Each control then changes one thing
and must be graded by its own words: refused, or a finding. shifted-clock is
#868 item 4's grader with a shifted clock: the clean log graded at another
clock, which the clock check refuses before any figure is converted;
egress-past-reserve is its egress delay planted past the 11 ms reserve. The
record controls grade a stand-in run's directory through run.py, with the
log, the build, the stimulus or the record changed after the run, and the
regrade controls run run.py --regrade itself on a stand-in build whose model
writes the clean log. We removed 104 selected checks one at a time. Each
removal made the self-test fail or stop.

plants() is the same pair on a real run's log, which run.py grades after
every run: the first timer-driven PROBE moved one millisecond past the reserve
at the MAC, and the log graded at a shifted clock.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import ModuleType
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import wire_grade as g  # noqa: E402
import wire_log as logged  # noqa: E402
import wire_phy  # noqa: E402
import wire_scenario as s  # noqa: E402
import wire_synth as y  # noqa: E402
from wire_synth import (  # noqa: E402  the synthetic logs and their edits
    ADP_DELAYS, ADP_FIRST, AVAILABLE, ENTITY, ENTITY_MAC, LINK_ARM_MS, LOADED, LOAD_FRAME, MDIO_STEP, MS, PLAN, POINT,
    STREAMS, STREAM_BEGIN, STREAM_FRAME, STREAM_STEP, SYS_HZ, UNLOADED, ZERO_DELAY, announced, answered, at_the_bench,
    begun, bound, cancelled, clean, cut, cut_sent, dropped, ended, every, extra_egress, f, inserted, is_response,
    late_command, late_commit, loaded, long_first, moved, nth_maap, of_poll, one_poll, paced, patched, polled_as,
    published, received, repolled, sent_again, shorted, slot_arm, slowed, stamp, started_late, steady, stream_lines,
    streaming, tagged, two_interfaces, unsent, without, worded)

#: Each control: its name, the log, the clock, the interfaces and ANNOUNCEs it is graded at, and the words its
#: refusal or finding must carry.
CONTROLS = (
    ('shifted-clock', lambda: clean().text(), 125_000_000, 1, 1, 'the clock is shifted'),
    ('drifted-milliseconds', lambda: [ln.replace(f'MS {7 * MS} 7', f'MS {7 * MS + 1} 7') for ln in clean().text()],
     SYS_HZ, 1, 1, 'the clock is shifted'),
    ('missing-response', lambda: unsent(clean().text(), is_response(0x4100)), SYS_HZ, 1, 1, 'has no BIND_RX_RESPONSE'),
    ('late-response', lambda: clean(response_cycles=200 * MS + 50).text(), SYS_HZ, 1, 1,
     'acmp.bind_rx: 200.0 ms is not under 200.0 ms'),
    # the handling's arm gone: the PROBE_TX's own timeout arm, after the answer, must not stand in for it
    ('unhandled-answer', lambda: without(clean().text(), slot_arm(1, 10_100)), SYS_HZ, 1, 1, 'was never handled'),
    ('handled-on-another-slot', lambda: [ln.replace(' 40000101 10100', ' 40000107 10100') for ln in clean().text()],
     SYS_HZ, 1, 1, 'was never handled'),
    # each bind's own PROBE_TX (#868): the first bind causes none, so the next draw's must not stand in for it
    ('bind-without-its-probe-tx', lambda: clean(probing=(1,)).text(), SYS_HZ, 1, 1,
     'the BIND_RX acmp-bind-0 caused no PROBE_TX after its response and before the next bind'),
    ('probe-tx-transactions-not-the-draws', lambda: clean(probing=(1,)).text(), SYS_HZ, 1, 1,
     'ACMP: 1 PROBE_TX transactions graded (1 sent), the run asked for 2 draws'),
    ('bind-refused', lambda: clean(bind_status=1).text(), SYS_HZ, 1, 1,
     'the BIND_RX_RESPONSE to acmp-bind-0 (sequence_id 0x4100) carries status 1, not SUCCESS'),
    ('frame-before-commit', lambda: [late_commit(ln) for ln in clean().text()], SYS_HZ, 1, 1, 'before its commit'),
    ('incomplete-model', lambda: without(clean().text(), lambda ln: ln.startswith('==')), SYS_HZ, 1, 1,
     'did not complete'),
    ('no-mailbox-egress', lambda: without(clean().text(), lambda ln: ln.startswith('MTX')), SYS_HZ, 1, 1,
     'no KL_mbx egress'),
    ('egress-without-commit', lambda: extra_egress(clean().text()), SYS_HZ, 1, 1, 'frames left KL_mbx after'),
    # a frame cut short on the interface that has no datapath, at the bench's boundary, and one that says so
    ('frame-cut-on-interface-1', lambda: at_the_bench(cut(AVAILABLE, 30)), SYS_HZ, 2, 1,
     f'interface 1 at cycle {300 * MS} (type 0) is 30 octets long, its control_data_length gives it 82'),
    ('answer-that-says-it-is-short-on-interface-1', lambda: at_the_bench(cut(bound(0x4100), 66, True)), SYS_HZ, 2, 1,
     f'interface 1 at cycle {300 * MS} (type 7) holds 66 octets, a whole one 70'),
    ('answer-of-16-octets', lambda: at_the_bench(cut(answered(s.aecp_command(POINT, 0, 0x6100)[1], 354), 16)), SYS_HZ,
     2, 1, f'interface 1 at cycle {300 * MS} (type 1) is 16 octets long, so it ends before its control_data_length'),
    ('bench-frames-counted-as-interface-0', lambda: two_interfaces(clean().text(), interface=0), SYS_HZ, 2, 1,
     'never reached the MAC'),
    # the entity's own stream (#879): sent before its Talker Advertise, or to an address that one does not name; and
    # a tagged frame of a control subtype, which no channel sends
    ('stream-never-advertised', lambda: streaming(advertise=''), SYS_HZ, 1, 1, 'no Talker Advertise sent before it'),
    ('stream-to-another-address', lambda: streaming(header='91e0f0004761' + STREAM_FRAME[12:60]), SYS_HZ, 1, 1,
     'no Talker Advertise sent before it names its stream'),
    ('tagged-control-frame', lambda: inserted(clean().text(), f'TXW {1700 * MS} {1700 * MS + paced(90)} 90 '
                                              f'{STREAM_FRAME[:36]}fc{STREAM_FRAME[38:]}'), SYS_HZ, 1, 1,
     'a frame of protocol 0x8100 left the MAC'),
    # AECP (#868 item 3)
    ('missing-aecp-response', lambda: unsent(clean().text(), is_response(0x6100, 'aecp')), SYS_HZ, 1, 1,
     'has no final response'),
    ('late-aecp-response', lambda: clean(aecp_cycles=240 * MS + 60).text(), SYS_HZ, 1, 1,
     'aecp.response: 240.0 ms is not under 240.0 ms'),
    ('aecp-in-progress', lambda: clean(interim=True).text(), SYS_HZ, 1, 1, 'IN_PROGRESS answers'),
    # a refused AEM and a refused MVU command (#868): NO_SUCH_DESCRIPTOR and NOT_IMPLEMENTED, where SUCCESS is stated
    ('aem-refused', lambda: clean(aecp_status=2).text(), SYS_HZ, 1, 1,
     'aecp-read_descriptor_entity-0 (sequence_id 0x6100) carries status 2, not the 0 its scenario states'),
    ('mvu-refused', lambda: clean(aecp_status=1, commands=(5, 1)).text(), SYS_HZ, 1, 1,
     'aecp-mvu_get_milan_info-0 (sequence_id 0x6100) carries status 1, not the 0 its scenario states'),
    # a command 300 ms before the log ends, unanswered; and one 49 ms before it, whose bound the log does not reach
    ('unanswered-before-the-end', lambda: late_command(clean().text(), 1499), SYS_HZ, 1, 1,
     'aecp-get_configuration-1 (sequence_id 0x6101) has no final response'),
    ('log-ends-inside-a-bound', lambda: late_command(clean().text(), 1750), SYS_HZ, 1, 1,
     'LOG: it ends 49.000 ms after aecp-get_configuration-1, inside its 240 ms bound'),
    # MAAP (#868 items 2 and 4)
    ('egress-past-reserve', lambda: moved(clean().text(), nth_maap(g.MAAP_PROBE, 3), 11 * MS + 1), SYS_HZ, 1, 1,
     'maap.egress: 11.'),
    # the next deadline armed 11 ms after its PROBE left: every frame's egress and every draw in range, the
    # interval at the wire 11 ms past its draw
    ('interval-error-past-reserve', lambda: clean(late_arm_ms=11).text(), SYS_HZ, 1, 1, 'maap.interval_error: 11.'),
    ('probe-draw-outside-reserve', lambda: clean(probe_draws=(558, 519, 590)).text(), SYS_HZ, 1, 1,
     'MAAP: an interval drawn at 590 ms, outside the reserved 511 to 589 ms'),
    ('probe-interval-outside-clause', lambda: moved(clean().text(), nth_maap(g.MAAP_PROBE, 2), 42 * MS), SYS_HZ, 1,
     1, 'is not strictly inside 500 to 600 ms'),
    ('maap-frame-on-no-expiry', lambda: without(clean().text(), slot_arm(2, 598)), SYS_HZ, 1, 1,
     'left on no expired timer'),
    ('maap-expiry-cancelled', lambda: cancelled(clean().text()), SYS_HZ, 1, 1, 'left on no expired timer'),
    ('announce-interval-outside-clause', lambda: moved(announced().text(), nth_maap(g.MAAP_ANNOUNCE, 2), 1001 * MS),
     SYS_HZ, 1, 2, 'maap.announce_interval: 32'),
    ('no-announce-interval', lambda: without(announced().text(), nth_maap(g.MAAP_ANNOUNCE, 2)), SYS_HZ, 1, 2,
     'ANNOUNCEs left the MAC, the run asked for 2'),
    # ADP (#868 item 3)
    ('advertise-timer-not-5s', lambda: announced(advertise_ms=4999).text(), SYS_HZ, 1, 2, 'not 5000 ms'),
    ('adp-delay-outside-table', lambda: announced(delays=(4001, *ADP_DELAYS[1:3])).text(), SYS_HZ, 1, 2,
     'ADP: a delay drawn at 4001 ms, outside 0 to 4000 ms'),
    ('later-delay-armed-over', lambda: y.armed_before(
        announced().text(), (ADP_FIRST + g.ADP_ADVERTISE_MS) * MS + 200, 4001), SYS_HZ, 1, 2,
     f'ADP: the timer armed at cycle {(ADP_FIRST + g.ADP_ADVERTISE_MS) * MS + 200} for 4001 ms was written again'),
    ('adp-egress-past-ceiling', lambda: announced(late_cycles=400 * MS).text(), SYS_HZ, 1, 2, 'adp.egress: 400.'),
    # the one fault only the period at the wire sees: the same expiry's ENTITY_AVAILABLE sent twice
    ('available-sent-twice', lambda: announced(twice=True).text(), SYS_HZ, 1, 2, 'adp.advertise_period: 1.000 ms'),
    # an entity that never advertises again after its first, and one that stops (#868)
    ('no-advertise-period', lambda: announced(delays=()).text(), SYS_HZ, 1, 2,
     'adp.advertise_period: no sample in a run to its second ANNOUNCE'),
    ('stopped-advertising', lambda: announced(delays=ADP_DELAYS[:2]).text(), SYS_HZ, 1, 2,
     'the entity stopped advertising'),
)


UNICAST, OTHER = 0x0A0B0C0D0E02, f.be(0x0A0B0C0D0E0F00FF, 8).hex()
#: The false logs of #879's two reviews, and their like, on the run without load: what answers a command, how the log
#: ends, and how many samples it holds. Each: its name, the log, and the words of its finding.
FALSE_LOGS = (
    # an AECP response is its command's only with the same command_type, controller, target and no unsolicited bit
    ('aecp-answer-of-another-type', lambda: patched(clean().text(), is_response(0x6100, 'aecp'), 36, '0007'),
     'answers no open command'),
    ('aecp-answer-unsolicited', lambda: patched(clean().text(), is_response(0x6100, 'aecp'), 36, '80'),
     'answers no open command'),
    ('aecp-answer-to-another-controller', lambda: patched(clean().text(), is_response(0x6100, 'aecp'), 26, OTHER),
     'aecp-read_descriptor_entity-0 (sequence_id 0x6100) has no final response'),
    ('aecp-answer-to-another-station', lambda: patched(clean().text(), is_response(0x6100, 'aecp'), 0,
                                                       f.be(UNICAST, 6).hex()), 'answers no open command'),
    ('aecp-answer-of-another-entity', lambda: patched(clean().text(), is_response(0x6100, 'aecp'), 18, OTHER),
     'aecp-read_descriptor_entity-0 (sequence_id 0x6100) has no final response'),
    ('aecp-answered-twice', lambda: sent_again(clean().text(), is_response(0x6100, 'aecp')),
     'AECP: the response at cycle'),
    # an ACMP response is its command's only with the same parties
    ('bind-answer-to-another-controller', lambda: patched(clean().text(), every(logged.BIND_RX_RESPONSE), 26, OTHER),
     'the BIND_RX acmp-bind-0 (sequence_id 0x4100) has no BIND_RX_RESPONSE'),
    ('bind-answer-of-another-listener', lambda: patched(clean().text(), every(logged.BIND_RX_RESPONSE), 42, OTHER),
     'the BIND_RX acmp-bind-0 (sequence_id 0x4100) has no BIND_RX_RESPONSE'),
    ('bind-answered-twice', lambda: sent_again(clean().text(), every(logged.BIND_RX_RESPONSE)),
     '(type 7) answers no open command'),
    ('answer-to-no-command', lambda: dropped(clean().text(), tagged('acmp-unbind-0')),
     '(type 9) answers no open command'),
    ('no-unbind-answer', lambda: unsent(clean().text(), every(logged.UNBIND_RX_RESPONSE)),
     'the UNBIND_RX acmp-unbind-0 (sequence_id 0x4101) has no UNBIND_RX_RESPONSE'),
    ('unbind-refused', lambda: clean(unbind_status=1).text(),
     'the UNBIND_RX_RESPONSE to acmp-unbind-0 (sequence_id 0x4101) carries status 1, not SUCCESS'),
    ('unbind-that-names-a-talker', lambda: patched(clean().text(), every(logged.UNBIND_RX_RESPONSE), 34, OTHER),
     'not zeros (Milan v1.2 Table 5.36)'),
    # a refused probe, and one answered SUCCESS but followed by the 4 s retry's arm, not TMR_NO_TK's 10 s
    ('probe-refused', lambda: clean(talker_status=1, handling_ms=4000).text(), 'refuses it (status 1)'),
    ('probe-handled-as-a-refusal', lambda: clean(handling_ms=4000).text(), 'not TMR_NO_TK (10000 ms)'),
    ('probe-to-another-talker', lambda: patched(clean().text(), every(g.PROBE_TX), 34, OTHER), 'names other parties'),
    # fewer samples than the run asked for
    ('a-draw-short', lambda: dropped(clean().text(), tagged('aecp-get_configuration-1')),
     'AECP: the log carries 1 of these commands, the run asked for 2'),
    ('a-probe-short', lambda: unsent(clean().text(), nth_maap(g.MAAP_PROBE, 4)),
     'MAAP: 3 PROBEs before the first ANNOUNCE'),
    ('no-advertise-timer', lambda: without(clean().text(), slot_arm(0, ADP_FIRST + g.ADP_ADVERTISE_MS)),
     'ADP: no advertise timer armed after the ENTITY_AVAILABLE'),
    # frames that never got to the wire, and logs that stop early
    ('commit-that-never-left', lambda: dropped(clean().text(), lambda ln: ln.startswith(('MTX', 'TXW')) and stamp(
        ln)[0] in (260 * MS + 40_020, 260 * MS + 40_036)), 'never left KL_mbx'),
    ('egress-that-never-reached-the-mac', lambda: dropped(clean().text(), lambda ln: ln.startswith(
        f'TXW {260 * MS + 40_036} ')), 'never reached the MAC'),
    # each command's own bytes and order, whatever its tag says; and an answer cut short, whatever it says of itself
    ('command-under-another-tag', lambda: clean(commands=(0, 0), tags=(0, 1)).text(),
     'DRAWS: draw 1 sends aecp-get_configuration-1, a command of type 0 and bytes 00040000000000000000'),
    ('command-of-another-draw', lambda: clean(commands=(0, 0), tags=(0, 1)).text(),
     "frame 5 received of the draws is aecp-get_configuration-1, the run's stimulus sends aecp-get_configuration-1 "
     'there, of other bytes'),
    ('tag-of-another-command', lambda: clean(tags=(0, 3)).text(), 'DRAWS: draw 1 sends aecp-get_avb_info-1'),
    ('command-without-a-sample', lambda: clean(tags=(0, 3)).text(),
     'aecp.response.get_configuration: no samples, the run must have 1'),
    ('command-no-scenario-states', lambda: [ln.replace('aecp-get_configuration-1', 'aecp-get_nothing-1')
                                            for ln in clean().text()], 'aecp-get_nothing-1 has no status stated'),
    ('answer-cut-short', lambda: cut_sent(clean().text(), is_response(0x6100, 'aecp'), 60),
     '(type 1) is 60 octets long, its control_data_length gives it 354'),
    ('answer-that-says-it-is-short', lambda: cut_sent(clean().text(), is_response(0x6100, 'aecp'), 60, declared=True),
     '(type 1) holds 60 octets, a whole one 354 or more'),
    ('answer-that-ends-before-its-command', lambda: cut_sent(clean().text(), is_response(0x6100, 'aecp'), 36, True),
     '(type 1) holds 36 octets, a whole one 38 or more'),
    ('avb-info-without-its-mapping', lambda: cut_sent(
        clean(commands=(0, 3)).text(), is_response(0x6101, 'aecp'), 58, True),
     '(type 1) holds 58 octets, its msrp_mappings_count of 1 gives it 62'),
    ('bind-answer-that-says-it-is-short', lambda: cut_sent(clean().text(), every(logged.BIND_RX_RESPONSE), 66, True),
     '(type 7) holds 66 octets, a whole one 70'),
    ('unbind-answer-that-says-it-is-short', lambda: cut_sent(
        clean().text(), every(logged.UNBIND_RX_RESPONSE), 64, True), '(type 9) holds 64 octets, a whole one 70'),
    ('probe-that-says-it-is-short', lambda: cut_sent(clean().text(), every(g.PROBE_TX), 66, True),
     '(type 0) holds 66 octets, a whole one 70'),
    ('maap-probe-that-says-it-is-short', lambda: cut_sent(clean().text(), every(g.MAAP_PROBE, 'maap'), 38, True),
     '(type 1) holds 38 octets, a whole one 42'),
    ('available-that-says-it-is-short', lambda: cut_sent(clean().text(), every(logged.ADP_AVAILABLE, 'adp'), 78, True),
     '(type 0) holds 78 octets, a whole one 82'),
    # an ENTITY_AVAILABLE that never comes, one on no timer, and the first one's delay and egress by each rule: a link
    # up after ADP's start (Milan v1.2 5.6.3.5.3), and before it (5.6.3.5.2)
    ('no-first-advertisement', lambda: unsent(clean().text(), every(logged.ADP_AVAILABLE, 'adp')),
     'adp.egress: no samples, the run must have 1'),
    ('available-on-no-expiry', lambda: without(clean().text(), slot_arm(0, ADP_FIRST)),
     'ADP: the ENTITY_AVAILABLE at cycle'),
    ('link-up-available-past-its-ceiling', lambda: moved(clean().text(), every(logged.ADP_AVAILABLE, 'adp'), 400 * MS),
     'is not under 400.0 ms (FR_NFR.md 3.4.1)'),
    ('startup-available-past-its-ceiling', lambda: started_late(
        moved(clean().text(), every(logged.ADP_AVAILABLE, 'adp'), 200 * MS)),
     'is not under 200.0 ms (FR_NFR.md 3.4.1)'),
    ('link-up-delay-outside-its-range', lambda: long_first(4001),
     'ADP: a delay drawn at 4001 ms, outside 0 to 4000 ms (Milan v1.2 5.6.3.5.3)'),
    ('startup-delay-outside-its-range', lambda: started_late(long_first(2001)),
     'ADP: a delay drawn at 2001 ms, outside 0 to 2000 ms (Milan v1.2 5.6.3.5.2)'),
    ('delay-armed-with-the-link-down', lambda: worded(clean().text(), slot_arm(0, ADP_FIRST), 1, str(5 * MS)),
     f'ADP: a timer armed at cycle {5 * MS}, before the link was published up at cycle '),
    ('delay-armed-just-before-the-link', lambda: worded(clean().text(), slot_arm(0, ADP_FIRST), 1, str(
        y.LINK_AT - 1)), f'ADP: a timer armed at cycle {y.LINK_AT - 1}, before the link was published up at cycle '),
    ('first-delay-long-after-the-link', lambda: long_first(3900, 600), 'ms after the link was published up, not under '
     '4400 ms (Milan v1.2 5.6.3.5.3, FR_NFR.md 3.4.1)'),
    ('startup-delay-long-after-the-link', lambda: started_late(long_first(1900, 600)), 'ms after the link was '
     'published up, not under 2200 ms (Milan v1.2 5.6.3.5.2, FR_NFR.md 3.4.1)'),
    # a second arm over the first one, drawn outside its range or inside it, and one after a first that expired and
    # sent nothing: the first arm is the first delay (Milan v1.2 Table 5.51)
    ('illegal-first-delay-armed-over', lambda: y.armed_before(clean().text(), LINK_ARM_MS * MS - 1000, 4001),
     'ADP: a delay drawn at 4001 ms, outside 0 to 4000 ms (Milan v1.2 5.6.3.5.3)'),
    ('legal-first-delay-armed-over', lambda: y.armed_before(clean().text(), LINK_ARM_MS * MS - 1000, 3000),
     f'ADP: the timer armed at cycle {LINK_ARM_MS * MS - 1000} for 3000 ms was written again at cycle '
     f'{LINK_ARM_MS * MS}, before it expired'),
    ('available-on-a-second-delay', lambda: y.armed_before(clean().text(), LINK_ARM_MS * MS - 1000, 1),
     f'ADP: the first ENTITY_AVAILABLE left on the timer armed at cycle {LINK_ARM_MS * MS}, not on the first one'),
    # the talker's answer gone, and one that no PROBE_TX asked for
    ('probe-unanswered', lambda: dropped(clean().text(), lambda ln: ln.startswith('RXW') and ' talker ' in ln),
     'ACMP: the PROBE_TX (sequence_id 0x0010) has no PROBE_TX_RESPONSE'),
    ('probe-answer-to-no-probe', lambda: inserted(clean().text(), received(300 * MS, 'talker', y.acmp_frame(
        logged.PROBE_TX_RESPONSE, 0x99, s.budget.TALKER_A_MAC))), '(sequence_id 0x0099) answers no PROBE_TX'),
    ('egress-lost-between-two', lambda: without(clean().text(), every(logged.UNBIND_RX_RESPONSE)),
     'frame left KL_mbx on interface 0 at cycle'),
    ('mac-frame-without-its-exit', lambda: inserted(clean().text(), y.log_line('TXW', 1700 * MS, y.acmp_frame(
        logged.PROBE_TX, 0x99, ENTITY_MAC))), 'left the MAC after 6 left KL_mbx on interface 0'),
    ('last-byte-before-its-exit', lambda: worded(clean().text(), lambda ln: ln.startswith('MTX') and ln.endswith(' 1'),
                                                 1, str(100 * MS + 50_100)), 'before it left KL_mbx at'),
    # a log whose own lines do not agree
    ('frame-of-another-length', lambda: worded(clean().text(), every(logged.BIND_RX_RESPONSE), 3, '71'),
     'a frame logged as 71 octets carries 70'),
    ('stream-with-no-header', lambda: without(streaming(), lambda ln: ln.startswith('STREAM ')),
     'with no STREAM line before it'),
    ('no-count-of-refused-beats', lambda: [ln.replace(' rx_stalls=0', '') for ln in clean().text()],
     'the SUMMARY line has no rx_stalls'),
    ('one-millisecond', lambda: without(clean().text(), lambda ln: ln.startswith('MS ') and ln.split()[2] != '1'),
     'fewer than two milliseconds'),
    ('never-ready', lambda: without(clean().text(), lambda ln: ln.startswith('READY')), 'never reached its ready line'),
    ('cut-log', lambda: ended(clean().text(), 1650), 'the model ran to 1799: it is cut'),
    ('empty-log', list, 'the model did not complete: no tally'),
    ('frame-missing-from-the-log', lambda: without(clean().text(), nth_maap(g.MAAP_ANNOUNCE, 1)), 'the model counts'),
    # the line: each beat at 10 bus cycles, 640 Mb/s (#879's first model); a frame before the last one's gap; and a
    # datapath that made the line wait
    ('slow-line', lambda: slowed(clean().text()), 'frames off 1 Gb/s'),
    ('frame-inside-the-gap', lambda: inserted(clean().text(), received(100 * MS + paced(70) + 4, '-', LOAD_FRAME)),
     'frames closer than the gap'),
    ('refused-beats', lambda: [ln.replace('rx_stalls=0', 'rx_stalls=125000') for ln in clean().text()],
     'the datapath refused 125000 received beats'),
    ('streams-without-load', streaming, 'STREAMS: a run without load carries 1 streams'),
    # a loaded run's log graded as one without load; LOADED_LOGS has the reverse
    ('load-never-asked-for', lambda: loaded().text(), "is not in the run's stimulus"),
)
#: The PHY's poll (#1268), its start-up at 35 ms and a poll every 125 ms from 160 ms on: each log, its waits, and the
#: words it must be graded by ('': it must pass).
STEADY, POLL = y.STEADY, 160 * MS + 20
UNBIND = 'acmp-unbind-0'
PHY_LOGS = (
    ('image-without-the-phy-poll', lambda: without(clean().text(), lambda ln: ln.startswith('PHY')), (),
     'REFUSED: 0 MDIO frames and 0 publications of the link: the image does not poll its PHY'),
    ('poll-that-publishes-nothing', lambda: without(clean().text(), lambda ln: ln.startswith('PHYP')), (),
     'and 0 publications of the link: the image does not poll its PHY'),
    ('mdio-frame-over-its-time', lambda: worded(clean().text(), lambda ln: ln.startswith(f'PHYF {POLL} '), 2,
                                                str(POLL + 15_501)), (),
     'PHY: an MDIO frame of 155.01 us, its stated cost is 155 us'),
    ('publication-inside-a-frame', lambda: worded(clean().text(), lambda ln: ln.startswith(f'PHYP {POLL + 60_000} '), 1,
                                                  str(POLL + 50_000)), (),
     'PHY: 1 MDIO frames begin before the frame or the publication before them ends, the first at cycle '
     f'{POLL + 45_000}'),
    # the polls' times: one left out, one too many, polls that stop, one that never ends
    ('poll-left-out', lambda: repolled(clean().text(), 285), (),
     'PHY: 1 polls off their period, the first 250.000 ms after the one before it'),
    ('first-steady-poll-too-soon', lambda: repolled(clean().text(), 160, one_poll(POLL - 60 * MS, STEADY)), (),
     'polls off their period, the first 65.000 ms'),
    ('poll-2-us-too-soon', lambda: repolled(clean().text(), 410, one_poll(POLL + 250 * MS - MS // 500, STEADY)), (),
     'polls off their period, the first 124.998 ms'),
    ('poll-too-soon', lambda: inserted(clean().text(), *one_poll(POLL + 65 * MS, STEADY)), (),
     'polls off their period, the first 65.000 ms'),
    ('second-poll-40-ms-later', lambda: inserted(clean().text(), *one_poll(POLL + 40 * MS, STEADY)), (),
     'polls off their period, the first 40.000 ms'),
    ('polls-that-stop', lambda: without(clean().text(), lambda ln: of_poll(ln, 1500, 1800, 'PHY')), (),
     "PHY: no poll started in the log's last"),
    ('poll-that-never-ends', lambda: without(clean().text(), lambda ln: of_poll(ln, 1661, 1800, 'PHY') or of_poll(
        ln, 1660, 1662, 'PHYP')), (), 'PHY: 1 polls not published a period after their start'),
    # the start-up without its last read
    ('start-up-without-its-last-read', lambda: without(clean().text(), lambda ln: ln.startswith(
        f'PHYF {y.LINK_AT - MDIO_STEP} ')), (), 'PHY: 1 polls hold other frames than the firmware sends, the first, at '
     f'cycle {35 * MS + 20}: 1.2 1.1 '),
    # what they read: each cut to its first frame, another address, a write, and no publication after the start-up's
    ('polls-of-one-frame', lambda: polled_as((STEADY[0][:1], STEADY[1])), (),
     f'PHY: 14 polls hold other frames than the firmware sends, the first, at cycle {POLL}: 1.1, not 1.1 1.17 1.0 '
     '1.15'),
    ('polls-of-another-address', lambda: polled_as((y.mdio('2.1 2.17 2.0 2.15'), STEADY[1])), (),
     'not 1.1 1.17 1.0 1.15'),
    ('poll-that-writes', lambda: repolled(clean().text(), 285, one_poll(POLL + 125 * MS, (
        (*STEADY[0][:3], (1, 15, True)), STEADY[1]))), (), 'PHY: 1 polls hold other frames than the firmware sends'),
    ('no-publication-after-the-start-up', lambda: without(clean().text(), lambda ln: ln.startswith('PHYP') and steady(
        ln)), (), 'PHY: 1 polls hold other frames than the firmware sends'),
    # the word, from boot on: up at the arm, up where no PHY answered, and down and 100 Mb/s between two of the link's
    ('link-up-at-the-arm', lambda: published(MS, 13), (),
     f'PHY: 1 publications of another link than the PHY has, the first at cycle {MS}: the word 13, not 0'),
    ('link-up-with-no-phy-found', lambda: published(34 * MS + MDIO_STEP, 13), (), 'the word 13, not 0'),
    ('link-down-between-two-polls-up', lambda: published(POLL + 4 * MDIO_STEP, 0), (),
     f'PHY: 1 publications of another link than the PHY has, the first at cycle {POLL + 4 * MDIO_STEP}: the word 0, '
     'not 13'),
    ('link-at-100-mbps-between-two-polls', lambda: published(POLL + 4 * MDIO_STEP, 11), (), 'the word 11, not 13'),
    ('link-that-falls', lambda: inserted(clean().text(), f'PHYP {1700 * MS} 0'), (),
     f'the first at cycle {1700 * MS}: the word 0, not 13'),
    ('link-not-up-before-the-draws', lambda: without(clean().text(), lambda ln: of_poll(ln, 30, 100, 'PHY')), (),
     'PHY: the link was not published up, at 1000 Mb/s full duplex, before the first draw'),
    # valid polls: one whose frames a burst drew 50 ms apart, and one the log ends inside
    ('stretched-poll', lambda: repolled(clean().text(), 410, one_poll(POLL + 250 * MS, STEADY, 50 * MS)), (), ''),
    ('log-that-ends-inside-a-poll', lambda: without(clean().text(), lambda ln: of_poll(
        ln, 1785, 1800, 'PHY') and int(ln.split()[1]) > POLL + 1625 * MS + 2 * MDIO_STEP), (), ''),
    # a command that waited for a poll: at its place after the start; one off it, before every poll, and in a poll's
    # second half, where a wait ended by a silence puts it
    ('command-at-its-place-in-the-poll', lambda: clean().text(), (('acmp-bind-1', 40 * MS - 1000),), ''),
    ('command-off-its-poll', lambda: clean().text(), (('acmp-bind-1', 39 * MS),),
     f'PHY: acmp-bind-1 waited for a poll and {39 * MS} cycles more, and was received {40 * MS - 20} cycles after'),
    ('command-before-any-poll', lambda: clean().text(), (('acmp-bind-0', 66 * MS),), 'was received before any poll'),
    ('command-inside-a-stretched-poll', lambda: repolled(clean().text(), 160, one_poll(POLL, STEADY, 39 * MS)),
     (('acmp-bind-1', 0),), 'PHY: acmp-bind-1 waited for a poll and 0 cycles more'),
)
#: The same on the loaded run, graded against its plan.
LOADED_LOGS = (
    ('load-asked-for-and-absent', lambda: clean().text(), 'LOAD: 0 offers of load acmp, its stimulus has 2'),
    ('load-queued-and-never-received', lambda: dropped(loaded().text(), tagged('load-')),
     'offer 0 of load acmp: 0 of its 3 frames were received'),
    # a model that offers less than its stimulus defines and counts it so: nothing, one interface's half
    ('load-of-no-frames', lambda: shorted(loaded().text(), 'maap', 0),
     'offer 0 of load maap: it queued 0 frames and skipped [1, 0] echoes, its stimulus gives 2 and [1, 0]'),
    ('load-of-one-interface', lambda: shorted(loaded().text(), 'acmp', 1, interface=1),
     'offer 1 of load acmp: it queued 2 frames and skipped [1, 0] echoes, its stimulus gives 3 and [1, 0]'),
    ('load-of-other-bytes', lambda: [ln.replace(LOAD_FRAME, LOAD_FRAME[:-2] + '01') if ' load-acmp-0 ' in ln else ln
                                     for ln in loaded().text()],
     'offer 0 of load acmp: a frame received on interface 0 is not the one its stimulus gives'),
    ('load-line-without-its-skips', lambda: worded(loaded().text(), lambda ln: ln.startswith('LOAD'), 7, ''),
     'a LOAD line without its queue cycle'),
    # a burst outside its window's early side: with its LOAD line, its frames alone, and a step's
    ('deadline-burst-early', lambda: begun(loaded().text(), 'maap', 0, -100 * MS),
     'LOAD: the burst of load maap queued at cycle'),
    ('burst-before-it-begins', lambda: moved(loaded().text(), lambda ln: y.is_load(ln, 'load-maap-0'), -100 * MS),
     'offer 0 of load maap: a frame was received before cycle'),
    ('step-burst-early', lambda: begun(loaded().text(), 'acmp', 1, -2 * MS),
     "offer 1 of load acmp: it began more than 1 ms before its draw's command"),
    ('deadline-load-that-met-no-expiry', lambda: loaded(adp_late=40_000).text(),
     'LOAD: no expiry of timer slot 0 met a burst of load adp'),
    ('burst-of-another-arm', lambda: worded(loaded().text(), lambda ln: ln.startswith('LOAD') and ' maap ' in ln, 5,
                                            str(41 * MS)),
     '5 offers of load maap for 5 arms of timer slot 2, not one at each'),
    ('step-burst-in-part', lambda: loaded(in_part=True).text(),
     'offer 0 of load acmp: 2 of its 3 frames were received'),
    ('step-burst-after-its-command', lambda: moved(loaded().text(), tagged('load-aecp-1'), 40_000),
     "offer 1 of load aecp: it was not in before its draw's command ended"),
    ('deadline-burst-late', lambda: loaded(adp_late=40_000).text(), 'LOAD: the burst of load adp for the expiry'),
    ('arm-without-its-burst', lambda: dropped(loaded().text(), lambda ln: ln.startswith('LOAD') and ln.split()[2] ==
                                              'maap' and stamp(ln)[0] < 100 * MS), '4 offers of load maap for 5 arms'),
    # an echo lost after unrelated frames filled a history, and a received frame no tag accounts for
    ('echo-skipped-after-the-announce', lambda: loaded(skip_after_announce=True).text(),
     f'LOAD: 1 echoes of load maap skipped on interface 0 at cycle {1680 * MS + 1000}, after its first ANNOUNCE left'),
    ('received-frame-unaccounted', lambda: loaded(untagged=True).text(),
     'LOAD: 22 delivered load frames and 4 a draw (2 draws) are not the 31 frames the model received'),
    # an offer whose tag more frames reached than it queued: a frame counted twice, or another offer's
    ('load-offer-over-delivered', lambda: loaded(over_delivered=True).text(),
     'LOAD: 4 frames of offer 0 of load acmp were received, 3 were queued'),
    # the streams the shape sends: how many, their frames' length and cadence, none missing, all of the run
    ('no-stream', lambda: loaded(stream=[]).text(), 'STREAMS: 0 streams on the wire, interface 0 declares 1'),
    ('stream-at-half-its-cadence', lambda: loaded(stream=stream_lines(step=2 * STREAM_STEP)).text(),
     'a frame every 250.000 us, class A sends one every 125 us'),
    ('stream-of-short-frames', lambda: loaded(stream=stream_lines(octets=66)).text(),
     'frames of [66] octets, the shape sends 90'),
    ('stream-with-a-frame-missing', lambda: dropped(loaded().text(), lambda ln: ln.startswith(
        f'TXS {STREAM_BEGIN + 4000 * STREAM_STEP} ')), 'frames are missing'),
    ('stream-after-the-draws-began', lambda: loaded(stream=stream_lines(STREAM_BEGIN + 60 * MS)).text(),
     'after the first draw began'),
    ('stream-that-stops', lambda: loaded(stream=stream_lines(end=1700 * MS)).text(), 'before the log ends'),
)
#: The clean logs, each graded at its interfaces and ANNOUNCEs, which must pass: each with its plan, the load it must
#: report (None: not compared). The zero ADP delay is a legal draw, 2 ms over the graded lower limit (#919).
CLEAN = (('clean', lambda: clean().text(), 1, 1, UNLOADED, None),
         ('clean-announce-interval', lambda: announced().text(), 1, 2, UNLOADED, None),
         ('zero-adp-delay', lambda: announced(ZERO_DELAY).text(), 1, 2, UNLOADED, None),
         ('clean-two-interfaces', lambda: at_the_bench(AVAILABLE), 2, 1, UNLOADED, None),
         # an echo found after UNRELATED frames sent since the ANNOUNCE; the deadline past the end queued, not met; a
         # cancelled arm's burst delivered, not met (LOADED)
         ('clean-loaded', lambda: loaded().text(), 1, 1, PLAN, LOADED),
         # a first draw of 0 ms: its burst cannot be in, and the run says so
         ('first-delay-of-zero-under-load', lambda: loaded(first=LINK_ARM_MS).text(), 1, 1, PLAN,
          {**LOADED, 'adp': dict(LOADED['adp'], expiries_met=0, short_arms=1)}),
         # the first delay's range from the log: LINK_UP's upper end, past the startup's; and a link up before ADP's
         # start, at the startup's upper end
         ('link-up-delay-at-its-end', lambda: long_first(4000), 1, 1, UNLOADED, None),
         # the same with ADP started inside the PHY's start-up, a millisecond before the link
         ('link-up-just-after-the-start', lambda: y.ready_at(long_first(4000), y.LINK_AT - MS), 1, 1, UNLOADED, None),
         ('startup-delay-at-its-end', lambda: started_late(long_first(2000)), 1, 1, UNLOADED, None))


def outcome(lines: list[str], sys_hz: int, interfaces: int, announces: int, plan: g.Plan = UNLOADED,
            draws: int = 2) -> list[str]:
    """The grade's words: its refusal, or its findings."""
    try:
        return g.grade('\n'.join(lines) + '\n', sys_hz, draws, interfaces, announces, plan)[1]
    except g.Refused as why:
        return [f'REFUSED: {why}']


def delayed_maap(text: str, sys_hz: int) -> str | None:
    """A real log with the first timer-driven MAAP PROBE's egress delayed past the reserve: its stamps at the MAC
    one millisecond more than the 11 ms reserve later (#868 item 4's planted egress delay); None for a log with no
    such PROBE."""
    shift = int((g.MAAP_RESERVE_MS + 1) * sys_hz // 1000)
    lines = text.splitlines()
    pick = nth_maap(g.MAAP_PROBE, 2)
    for n, line in enumerate(lines):
        if pick(line):
            w = line.split()
            lines[n] = ' '.join([w[0], str(int(w[1]) + shift), str(int(w[2]) + shift), *w[3:]])
            return '\n'.join(lines) + '\n'
    return None


def plants(text: str, sys_hz: int, draws: int, interfaces: int, announces: int, plan: g.Plan) -> int:
    """Each plant on a real log, graded, with the words it must be graded by; the number that escaped."""
    escaped = 0
    for name, log, hz, wanted in (
            ('egress-past-reserve', delayed_maap(text, sys_hz), sys_hz, 'is not under 11.0 ms'),
            ('shifted-clock', text, sys_hz * 5 // 4, 'the clock is shifted')):
        if log is None:
            print(f'plant {name}: ESCAPED: the log has no timer-driven MAAP PROBE to plant it on')
            escaped += 1
            continue
        try:
            words = g.grade(log, hz, draws, interfaces, announces, plan)[1]
        except g.Refused as why:
            words = [f'REFUSED: {why}']
        hit = [w for w in words if wanted in w and (name != 'egress-past-reserve' or w.startswith('maap.egress'))]
        print(f'plant {name}: {"caught" if hit else "ESCAPED"}: {hit[0] if hit else words[:1] or "no finding"}')
        escaped += not hit
    return escaped


def planted_deadline_load(text: str) -> str:
    """A loaded script whose ADP deadline load also carries one of ACMP's GET_RX_STATEs, a draw channel's record."""
    get = s.budget.acmp_cmd(POINT, 'GET_RX_STATE', 0, 0x7200).hex()
    lines = [f'{line} 0/{get}' if line.startswith('defload adp ') else line for line in text.splitlines()]
    return '\n'.join(lines) + '\n'


def emptied(text: str, name: str) -> str:
    """A loaded script whose load of that name is defined with no record."""
    return '\n'.join(f'defload {name}' if line.startswith(f'defload {name} ') else line for line in text.splitlines())


def without_wait(text: str) -> str:
    """A script whose end does not wait for the first ENTITY_AVAILABLE."""
    return '\n'.join(line for line in text.splitlines() if not line.startswith('wait sentby ')) + '\n'


ENDS_EARLY = 'the run can end before its first ENTITY_AVAILABLE is due'
#: The stimulus's own controls: no deadline load may reach a draw's channel, each load holds every other channel's
#: whole burst, and a run waits for its first ENTITY_AVAILABLE (wire_scenario.load_faults), which run.py enforces on
#: every script it writes.
SCRIPT_CONTROLS = (
    ('clean-loaded-script', lambda: s.script(POINT, 2, 3, True), ''),
    ('deadline-load-on-a-draw-channel', lambda: planted_deadline_load(s.script(POINT, 2, 3, True)),
     'the deadline load adp reaches the acmp channel'),
    ('load-defined-empty', lambda: emptied(s.script(POINT, 2, 3, True), 'maap'),
     "the load maap holds the records {}, the composed load {'adp': 8, 'srp': 32}"),
    ('loaded-script-without-its-loads', lambda: s.script(POINT, 2, 3), 'the load acmp holds the records {}'),
    ('run-that-ends-before-the-advertisement', lambda: without_wait(s.script(POINT, 2, 3, True)), ENDS_EARLY),
    ('run-that-gives-the-advertisement-too-little', lambda: s.script(POINT, 2, 3, True).replace(
        f'sentby {s.FIRST_ADP_BY_MS} ', 'sentby 4499 '), ENDS_EARLY),
    ('run-that-ends-before-its-wait', lambda: s.script(POINT, 2, 3, True).replace(
        'wait sentby ', 'wait ms 250\nmark end\nend\nwait sentby '), ENDS_EARLY),
    ('run-that-ends-in-its-draws', lambda: s.script(POINT, 2, 3, True).replace('mark draws\n', 'mark draws\nend\n'),
     ENDS_EARLY),
    ('wait-that-the-model-reads-as-4-ms', lambda: s.script(POINT, 2, 3, True).replace(
        f'sentby {s.FIRST_ADP_BY_MS} ', 'sentby 4_500 '), ENDS_EARLY),
    ('run-that-waits-for-another-frame', lambda: s.script(POINT, 2, 3, True).replace(' 14:fa 15:00', ' 14:fa 15:01'),
     ENDS_EARLY),
)


def refusal(step: Callable[[], object]) -> list[str]:
    """The words of the refusal a step raises; none when it does not."""
    try:
        step()
    except (ValueError, g.Refused) as why:
        return [str(why)]
    return []


def without_poll_time() -> object:
    """The poll's time read from a header that states none."""
    with mock.patch.object(Path, 'read_text', lambda _: '#define CTRL_PLAT_PHY_OTHER 1u\n'):
        return wire_phy.phy_constants()


def unknown_step() -> object:
    """The composed load of a CPU budget harness that has learnt a step this one cannot offer."""
    with mock.patch.object(s.budget, 'composed_load', lambda group, *_, **__: group.steps.append('mark here')):
        return s.load_items(POINT, 'acmp', 1)


def refused_stimulus() -> object:
    """run.py's stimulus for a loaded run when the scenario writes a load empty."""
    spec, run = dict(streams=STREAMS), dict(draws=2, seed=3, load='composed', announces=1)
    script = emptied(s.script(POINT, 2, 3, True), 'maap')
    with mock.patch.object(s, 'identity', lambda _: POINT), mock.patch.object(s, 'script', lambda *_: script):
        return runner().stimulus(spec, run)


def another_point() -> object:
    """run.py asked for a point on a reused build of another one."""
    import wire_build
    with mock.patch.object(wire_build, 'reused', lambda _: dict(point='1x1')):
        return runner().built(HERE, '8x8', True)


def waits_missed(load: bool) -> list[str]:
    """Which AEM commands no draw of the first twelve sends behind a wait for a poll, and any whose two waits of 24
    draws fall at one place in it."""
    waits = [w for w in g.plan_of(s.script(POINT, 24, 1, load), STREAMS).waits if w[0].startswith(logged.AECP_TAG)]
    places: dict[str, set[int]] = {}
    for tag, place in waits:
        places.setdefault(tag.split('-')[1], set()).add(place)
    first = {tag.split('-')[1] for tag, _ in waits if int(tag.split('-')[2]) < 12}
    return [f'{name}: behind a wait in the first 12 draws {name in first}, places {places.get(name)}'
            for name, *_ in s.AECP_COMMANDS if name not in first or len(places[name]) < 2]


#: The stimulus's waits for a poll, without and with the load.
WAITS = (('waits-meet-every-command', lambda: waits_missed(False)),
         ('waits-meet-every-command-under-load', lambda: waits_missed(True)))
#: What is refused before any log is graded: each step, and the words of its refusal.
REFUSALS = (
    ('plan-of-an-empty-load', lambda: g.plan_of(emptied(y.LOADED_SCRIPT, 'maap'), STREAMS),
     'the stimulus offers load maap, whose definition holds no record'),
    ('plan-of-another-echo', lambda: g.plan_of(y.LOADED_SCRIPT.replace('15:03', '15:01'), STREAMS),
     "a load echoes the frames ['12:22,13:f0,14:fe,15:01'], not an ANNOUNCE"),
    ('composed-load-of-an-unknown-step', unknown_step, 'a composed load step this harness cannot offer: mark here'),
    ('no-stated-poll-time', without_poll_time, "states its poll's period or its frame's time otherwise"),
    ('stimulus-of-an-empty-load', refused_stimulus, 'the stimulus is refused: the load maap holds the records {}'),
    ('build-of-another-point', another_point, 'is of point 1x1, not 8x8'),
    ('build-of-no-point', lambda: runner().built(HERE, None, False), '--point is required to build'),
)


def recorded_build(out: Path) -> dict:
    """A stand-in build directory with its record, made by wire_build.inputs itself, for point 1x1; its model writes
    the clean log."""
    import wire_build
    log = '\n'.join(clean().text())
    for rel, text in {
            'image/ctrl_app.elf': 'an image\n', 'image/adp_entity_gen.h': entity_header(),
            'soc/gateware/rom.init': 'a ROM\n', 'wire_config.hpp': 'a header\n',
            f'split/{wire_build.SPLIT_ARCHIVE}': 'an archive\n',
            'native/Vsim': f"#!/bin/sh\ncat <<'EOF'\n{log}\nEOF\n"}.items():
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).write_text(text)
    (out / 'native/Vsim').chmod(0o755)
    spec = dict(point='1x1', shape=POINT.shape, interfaces=1, elf=str(out / 'image/ctrl_app.elf'), streams=STREAMS,
                sys_hz=SYS_HZ, sources=[str(wire_build.ROOT / 'hdl/milan/mailbox/KL_mbx_wb.sv')])
    return record_inputs(out, spec)


def record_inputs(out: Path, spec: dict) -> dict:
    """A stand-in build's record made and written again, as a rebuild of its inputs as they are now writes it."""
    import wire_build
    spec['inputs'] = wire_build.inputs(out, spec)
    spec['executable_sha256'] = wire_build.digest(out / 'native/Vsim')
    (out / 'build.json').write_text(json.dumps(spec))
    return spec


def entity_header() -> str:
    """The stand-in image's generated entity header, which the stimulus reads."""
    return ''.join(f'.{key} = {value:#x}u\n' for key, value in (
        ('entity_id', ENTITY), ('mac', ENTITY_MAC), ('talker_stream_sources', 2), ('listener_stream_sinks', 2)))


def reuse_words(edited: str | None) -> list[str]:
    """wire_build.reused()'s words on a stand-in build directory, after `edited`'s recorded digest is made another, as
    an edit of that source after the build leaves it (None: the record as made)."""
    import wire_build
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        spec = recorded_build(out)
        if edited is not None:
            if edited not in spec['inputs']:
                return [f'{edited} is not recorded']
            spec['inputs'][edited] = '0' * 64
        (out / 'build.json').write_text(json.dumps(spec))
        try:
            wire_build.reused(out)
        except RuntimeError as why:
            return [str(why)]
    return []


#: The reuse guard's controls (#868): a build is refused once any source it was built from changed, the split
#: top's, the datapath's, KL_mbx's, the split recipe's and the firmware's among them (wire_build.inputs).
REUSE_CONTROLS = (('clean-reuse', None, ''),
                  *((f'reuse-after-an-edit-of-{key.rsplit("/", 1)[-1]}', key, f"'{key}'") for key in (
                      'tb/verilator/milan_dp/tb_split_top.sv', 'hdl/milan/milan_datapath.sv',
                      'hdl/milan/mailbox/KL_mbx.sv', 'tb/verilator/milan_dp/Makefile', 'build:image/adp_entity_gen.h',
                      'tree:firmware')))


def runner() -> ModuleType:
    """This bench's run.py by its path: another harness on sys.path has a module of that name."""
    spec = importlib.util.spec_from_file_location('wire_run', HERE / 'run.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


#: The stand-in build's ROM file, as the build's record names it.
ROM = 'build:soc/gateware/rom.init'


def stand_in(tmp: Path, run: ModuleType) -> tuple[Path, dict, Path]:
    """A build of point 1x1 whose model only writes a line, one run made on it through run.py, and that run's
    directory, with the results an older run left in it."""
    build, out = tmp / 'build', tmp / 'run'
    for folder in (build / 'native', build / 'soc/gateware', build / 'image', out):
        folder.mkdir(parents=True)
    model = build / 'native/Vsim'
    model.write_text('#!/bin/sh\necho a stand-in log\n')
    model.chmod(0o755)
    (build / 'image/adp_entity_gen.h').write_text(entity_header())
    for name in run.RESULTS:
        (out / name).write_text('an older run\n')
    spec = dict(point='1x1', shape='endstation_ax7101_1x1_tdm8', interfaces=1, elf=str(build / 'image/ctrl_app.elf'),
                streams=STREAMS, sys_hz=SYS_HZ, inputs={ROM: 'a ROM'}, executable_sha256=run.digest(model))
    run.finish_model(run.start_model(build, spec, out, dict(point='1x1', draws=2, seed=0, load='composed',
                                                            announces=1)), out)
    return build, spec, out


def rewritten(path: Path, **changes: object) -> None:
    """A run's record with some of its fields made others."""
    path.write_text(json.dumps(dict(json.loads(path.read_text()), **changes)))


#: The run record's controls (#879): a run's directory changed after the run, by one edit of (its spec, its directory).
RECORD_CONTROLS = (
    ('clean-record', lambda spec, out: None, ''),
    ('older-results-left', lambda spec, out: (out / 'results.json').write_text('an older run\n'),
     'results.json is there'),
    ('log-of-another-run', lambda spec, out: (out / 'wire.log').write_text('another log\n'), 'the log is not the one'),
    ('build-of-another-day', lambda spec, out: spec.update(executable_sha256='0' * 64), 'the build is not the one'),
    ('build-of-another-image', lambda spec, out: spec.update(inputs={ROM: 'another ROM'}),
     'the build record is not the one'),
    ('run-of-another-point', lambda spec, out: spec.update(point='8x8'), 'the point is not the one'),
    ('stimulus-edited', lambda spec, out: (out / 'wire.txt').write_text('quit\n'), 'the stimulus is not the one'),
    ('record-of-another-load', lambda spec, out: rewritten(out / 'run.json', load='none'),
     "is not the one its record's draws, seed, load and ANNOUNCEs give"),
    ('model-that-failed', lambda spec, out: rewritten(out / 'run.json', status=134), 'the native model exited 134'),
    ('model-that-never-ended', lambda spec, out: rewritten(out / 'run.json', status=None), 'the native model exited'),
)


def record_words(edit: Callable[[dict, Path], object]) -> list[str]:
    """run.recorded()'s words on a stand-in run after one edit; results an older run left count as words too."""
    run = runner()
    with tempfile.TemporaryDirectory() as tmp:
        _, spec, out = stand_in(Path(tmp), run)
        edit(spec, out)
        words = [f'{name} is there before any grade' for name in run.RESULTS if (out / name).exists()]
        try:
            run.recorded(spec, out)
        except ValueError as why:
            words.append(str(why))
        return words


def regrade_words(rom: str | None, rebuilt: bool) -> list[str]:
    """What run.py --regrade says of a run it made and graded itself on a stand-in build, once the build's ROM file is
    `rom` (None: untouched) and the build's record made again (`rebuilt`) or left: its refusal, or its exit when not
    0; and only that an older table is left, when the refusal leaves one. The stand-in's log is the clean one, whose
    commands wait for no poll, so its script asks for none."""
    run = runner()
    with tempfile.TemporaryDirectory() as tmp, mock.patch.object(s, 'POLL_AECP', ()):
        build, out = Path(tmp) / 'build', Path(tmp) / 'run'
        spec = recorded_build(build)
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            made = run.run_one(build, spec, out, dict(point='1x1', draws=2, seed=0, load='none', announces=1))
        if made or not all((out / name).exists() for name in run.RESULTS):
            return [f'the run itself exited {made}', said.getvalue()]
        if rom is not None:
            (build / 'soc/gateware/rom.init').write_text(rom)
        if rebuilt:
            record_inputs(build, spec)
        said = io.StringIO()
        argv = ['run.py', '--regrade', '--build-dir', str(build), '--out', str(out)]
        with contextlib.redirect_stdout(said), mock.patch.object(sys, 'argv', argv):
            code = run.main()
        if code and any((out / name).exists() for name in run.RESULTS):
            return ['an older table is left']
        return [] if code == 0 else [f'exit {code}', *said.getvalue().splitlines()]


#: A regrade's controls: the build's ROM file, whether the build was made again on it, and the refusal. The native
#: model is the same file in all of them.
REGRADES = (
    ('clean-regrade', None, False, ''),
    ('regrade-on-a-rebuilt-rom', 'another ROM\n', True, 'REFUSED: the build record is not the one'),
    ('regrade-on-a-stale-build', 'another ROM\n', False, f"REFUSED: the reused build is stale: ['{ROM}']"),
)


def shown(name: str, words: list[str], wanted: str) -> int:
    """One control's line: 1 when it failed, that is, words where none are wanted or none that are."""
    hit = next((w for w in words if wanted and wanted in w), None)
    if not wanted:
        print(f'control {name}: {"FAIL " + repr(words) if words else "PASS"}')
        return bool(words)
    print(f'control {name}: {"caught: " + hit if hit else "ESCAPED: " + repr(words[:3])}')
    return hit is None


def main() -> int:
    """Every control; exit 1 when a clean log fails or any control escapes."""
    results = [shown(name, s.load_faults(script(), True), wanted) for name, script, wanted in SCRIPT_CONTROLS]
    results += [shown(name, refusal(step), wanted) for name, step, wanted in REFUSALS]
    results += [shown(name, reuse_words(edited), wanted) for name, edited, wanted in REUSE_CONTROLS]
    results += [shown(name, record_words(edit), wanted) for name, edit, wanted in RECORD_CONTROLS]
    results += [shown(name, regrade_words(rom, rebuilt), wanted) for name, rom, rebuilt, wanted in REGRADES]
    for name, log, interfaces, announces, plan, load in CLEAN:
        result, words = g.grade('\n'.join(log()) + '\n', SYS_HZ, 2, interfaces, announces, plan)
        met = {r['path']: r['in_a_poll'] for r in result['rows'] if r.get('in_a_poll')}
        if met != {'acmp.unbind_rx': 1}:
            words.append(f'samples in a poll {met}, not the first unbind alone')
        if result['adp_first'] != ('startup' if name.startswith('startup') else 'LINK_UP'):
            words.append(f"the first ADP delay graded by the rule {result['adp_first']}")
        if load is not None and result['load'] != load:
            words.append(f"load {result['load']}, not {load}")
        results.append(shown(name, words, ''))
    results += [shown(name, outcome(log(), sys_hz, interfaces, announces), wanted)
                for name, log, sys_hz, interfaces, announces, wanted in CONTROLS]
    results += [shown(name, outcome(log(), SYS_HZ, 1, 1), wanted) for name, log, wanted in FALSE_LOGS]
    results += [shown(name, outcome(log(), SYS_HZ, 1, 1, replace(UNLOADED, waits=waits)), wanted)
                for name, log, waits, wanted in PHY_LOGS]
    results += [shown(name, outcome(log(), SYS_HZ, 1, 1, PLAN), wanted) for name, log, wanted in LOADED_LOGS]
    results += [shown(name, words(), '') for name, words in WAITS]
    results += [shown('fractional-millisecond', outcome(clean().text(), SYS_HZ + 1, 1, 1),
                      'has no whole number of cycles'),
                shown('run-of-no-draw', outcome(clean().text(), SYS_HZ, 1, 1, draws=0), 'a run of 0 draws')]
    print(f'ctrl_wire_timing self-test: {len(results)} controls, {sum(results)} failed')
    return 1 if any(results) else 0


if __name__ == '__main__':
    raise SystemExit(main())
