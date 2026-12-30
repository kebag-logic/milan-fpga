#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""A control CPU simulation of tb/verilator as a member of the LiteX aggregate (#1230).

The aggregate (scripts/run_litex_sims.sh) runs sw/litex/test_*.py and reads one RESULT line. member() runs a
simulation's own run.py in a build directory that ends with it, and prints that line. It passes only when run.py exits
0 and prints its verdict: an exit of 0 without the verdict is a failure. After a failure it prints the end of the
newest build logs, which would otherwise go with the directory. Before each run it proves on stand-ins (CONTROLS) that
it can fail.

A member needs what its simulation needs: the LiteX stack, the RV32 SDK, Verilator and, for a CPU of its own, the
Scala generator. Without them it fails."""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

BENCHES = Path(__file__).resolve().parents[2] / 'tb/verilator'
#: How many of the newest build logs a failure prints, and how much of each.
LOGS, LINES = 3, 30
#: The stand-ins for a run.py: its text, and whether it must pass for the verdict `toy: PASS`.
CONTROLS = {
    'a pass': ('print("toy: PASS")', True),
    'a verdict with a red exit': ('print("toy: PASS"); raise SystemExit(1)', False),
    'an exit of 0 without a verdict': ('print("toy: built")', False),
    'the verdict inside another line': ('print("not yet toy: PASS")', False),
}


def print_newest_logs(out: Path) -> None:
    """The end of the build's newest logs: the step that failed wrote last."""
    for log in sorted(out.rglob('*.log'), key=lambda log: log.stat().st_mtime_ns)[-LOGS:]:
        print(f'LOG {log.relative_to(out)}:', *log.read_text(errors='replace').splitlines()[-LINES:], sep='\n')


def passes(script: Path, verdict: str, options: list[str], show: bool = True) -> bool:
    """Whether the script exits 0 and one of its lines is the verdict, a regular expression."""
    seen = False
    with subprocess.Popen([sys.executable, '-B', str(script), *options], stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True) as done:
        for line in done.stdout:
            if show:
                print(line, end='', flush=True)
            seen = seen or re.fullmatch(verdict, line.rstrip('\n')) is not None
    if show and not (seen and done.returncode == 0):
        print(f'{script.parent.name}: exit {done.returncode}, its verdict {verdict!r} {"" if seen else "not "}printed')
    return seen and done.returncode == 0


def wrong_controls(scratch: Path) -> list[str]:
    """The stand-ins this runner judges wrongly."""
    wrong = []
    for name, (text, must_pass) in CONTROLS.items():
        toy = scratch / 'toy.py'
        toy.write_text(text + '\n')
        if passes(toy, 'toy: PASS', [], show=False) != must_pass:
            wrong.append(name)
    return wrong


def member(bench: str, verdict: str, *options: str) -> int:
    """Run tb/verilator/<bench>/run.py with these options, `{out}` standing for the build directory; 0 when it
    passes."""
    with tempfile.TemporaryDirectory(prefix=f'{bench}-') as scratch:
        out = Path(scratch)
        wrong = wrong_controls(out)
        print(f'CONTROLS {len(CONTROLS) - len(wrong)} of {len(CONTROLS)} as required', *wrong, sep='; ')
        passed = not wrong and passes(BENCHES / bench / 'run.py', verdict, [o.format(out=out) for o in options])
        if not passed:
            print_newest_logs(out)
    print('RESULT: PASS' if passed else 'RESULT: FAIL', flush=True)
    return 0 if passed else 1
