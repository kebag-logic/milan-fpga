# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The self-test's checks of what a log must hold before a cost is read off it (log_proof.py, spans.hpp; #1230)."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import grade
import poll_grade
import run
import scenario

Check = tuple[str, bool, str]
HERE = Path(__file__).resolve().parent


def printed(lines: list[str], lost: int = 0) -> str:
    """A log of those lines as the testbench prints it, their number in its summary, and that of its lost calls."""
    return '\n'.join([*lines, f'SUMMARY lines={len(lines)} spans_lost={lost} sys=1 passes=1', 'RESULT: PASS']) + '\n'


def whole_log(h: ModuleType) -> list[str]:
    """A work pass with its polls and an ACMP frame sent, and a run of idle passes."""
    ratio, acmp = h.SYS_HZ // h.CPU_HZ, scenario.CH['acmp']
    span = lambda at, cycles, label: f'SPAN {ratio * at} {at} {cycles} 00002000 {label}'
    return [*h.tx_sequence(acmp, [(0, h.acmp_response(1), ratio * 10_100)]), span(10_000, 50, poll_grade.FIRST),
            span(10_060, 200, poll_grade.ITEMS['acmp'][0]), span(11_000, 40, poll_grade.LAST), 'IDLE 2 500 600',
            f'CALL {ratio * 10_100} 10100 acmp_rx', 'STEP 30000 1 wait quiet']


def refusals(h: ModuleType, *texts: str) -> list[list[str]]:
    """The run's refusals of each log, of a group at 1x1/1if."""
    out = []
    for text in texts:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'g.log'
            log.write_text(text)
            out.append(run.graded([scenario.Group('g')], [log], dict(sys_hz=h.SYS_HZ, cpu_hz=h.CPU_HZ, interfaces=1),
                                  Path(tmp))[1])
    return out


def line_checks(h: ModuleType) -> list[Check]:
    """The number of lines a log holds against the number its testbench printed."""
    lines = whole_log(h)
    text = printed(lines)
    whole, open_, more, bare, none = refusals(
        h, text, printed(lines, 1), text.replace(lines[2], f'{lines[2]}\n{lines[2]}'),
        text.replace(f'lines={len(lines)} spans_lost=0 ', ''),
        printed([line for line in lines if not line.startswith('SPAN')]))
    short = refusals(h, *(text.replace(line + '\n', '', 1) for line in lines))
    said = f'before its summary, the testbench printed {len(lines)}'
    idle = grade.grade(printed([*lines, 'IDLE 2 50 3000']), scenario.Group('g'), h.SYS_HZ, h.CPU_HZ)['passes']
    malformed = h.refusal(lambda: grade.parse(printed(['SPAN 1 1 5 acmp_mbx:on_poll']), h.SYS_HZ, h.CPU_HZ))
    return [('a log that lost any one of its lines, or holds one more than the testbench printed, is refused, and a '
             'whole one taken', whole == [] and all(any(said in r for r in found) for found in [*short, more]),
             str((whole, more, short))),
            ('a log whose testbench lost a traced call is refused',
             open_ == ['g: 1 traced calls were not seen to return, so their cost has no line'], str(open_)),
            ('a log that states no number of lines is refused, for comparison only',
             bare == ['g: its log states no number of lines, so it is for comparison only'], str(bare)),
            ('a group with no pass whose polls returned is refused',
             none == ["g: no pass's polls returned, so no polls base is held"], str(none)),
            ('the last idle passes of a log with its number of lines are whole ones',
             (idle['idle_min'], idle['idle_max']) == (50, 3000), str((idle['idle_min'], idle['idle_max']))),
            ('a span line without its five fields is refused', 'SPAN line of 4 fields' in malformed, malformed)]


def record_checks(h: ModuleType) -> list[Check]:
    """A TX record KL_mbx_tx.sv does not send is no send: its log is refused, whatever it would have been credited."""
    ch = scenario.CH['acmp']
    most, ring = scenario.CONTRACT.channels[ch].max_frame_bytes, scenario.CONTRACT.channels[ch].tx_words

    def said(length: int, kind: int = 2, interface: int = 0, reserved: int = 0, on: int | None = None) -> str:
        """The refusal of a log with one record of those header fields, its head `on` words past its start."""
        base, words = grade.TX_RING[ch]
        size = 2 + (length + 3) // 4
        data = [length | interface << 16 | kind << 28, 1 | reserved << 16, *[0] * (size - 2)][:words]
        writes = ' '.join(f'{100 + n}:{base + n:x}:{v:x}' for n, v in enumerate(data))
        lines = [f'PASS 1 50 50 5000 instr=10 store_mbx=1 W {writes}', f'TXC 4000 {ch} {size if on is None else on}']
        return h.refusal(lambda: grade.grade(printed(lines), scenario.Group('g'), h.SYS_HZ, h.CPU_HZ, 1))
    cases: dict[str, Callable[[], str]] = {
        f'its length is 0, not 14 to {most}': lambda: said(0),
        f'its length is 13, not 14 to {most}': lambda: said(13),
        f'its length is {most + 1}, not 14 to {most}': lambda: said(most + 1),
        'its kind is 1': lambda: said(14, kind=1),
        'its reserved bits are 0x1': lambda: said(14, reserved=1),
        'its head 5 words on': lambda: said(14, on=5),
        f'its head {ring + 1} words on': lambda: said(14, on=ring + 1),
        'names interface 1 of 1': lambda: said(14, interface=1)}
    got = {why: case() for why, case in cases.items()}
    taken = [said(14), said(most)]
    return [('a committed TX record the mailbox refuses, an empty one among them, is no send: its log is refused, by '
             'its fault', all(why in line for why, line in got.items()) and taken == ['', ''], str((got, taken)))]


def spans_header() -> str:
    """spans.hpp, as span_checks compiles it."""
    return (HERE / 'spans.hpp').read_text()


def span_checks() -> list[Check]:
    """spans.hpp's calls of A (0x200) and B (0x20c) off commits, each a pc and ra (spans_test.cpp). A's last jump, at
    0x208, enters B behind it, as ACMP's handler of an ADP frame enters ADP's; then a loop calls B itself."""
    tail = ['100 0', '200 104', '204 104', '208 104', '20c 104', '210 104', '104 104']
    direct = ['108 104', '20c 10c', '210 10c', '10c 10c']
    unreturned = ['20c 104', '20c 104', '200 104']
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / 'spans.hpp').write_text(spans_header())
        source, toy = shutil.copy(HERE / 'spans_test.cpp', tmp), Path(tmp) / 'toy'
        subprocess.run(['c++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-o', str(toy), source], check=True)
        said = [subprocess.run([toy], input='\n'.join(commits), text=True, capture_output=True, check=True).stdout
                for commits in ([*tail, *direct, *tail], unreturned)]
    return [("a handler another one's last jump enters ends at the return address of the call, with that one, and a "
             'called one at its own', said[0] == 'A1-6 B4-6 B8-10 A12-17 B15-17 lost 0\n', said[0]),
            ('a traced call entered again before its return and one still open are lost', said[1] == 'lost 3\n',
             said[1])]


def proof_checks(h: ModuleType) -> list[Check]:
    """Every check of log_proof.py."""
    return [*line_checks(h), *record_checks(h)]
