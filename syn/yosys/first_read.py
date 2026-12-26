#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""first_read.py - every module under hdl/ passes Yosys's first reading.

run.sh reads the whole lowered source at once, and Yosys then builds each
module alone before any instance gives it a value. A parameter with a default
has its default there, and sv2v has written 0 for one without. An elaboration
guard is therefore first asked about a module no instance has sized. A guard
that refuses it stops every synthesis of a design that holds the module,
however right its instances are. Verilator never asks that question, and
neither does a deferred reading.

The check reads what run.sh reads: each top's own source list, defines and
include directories (run.sh --emit), lowered and read by the same commands.
The modules no top reaches are lowered and read together in one more reading.
The modules read are then compared with the modules hdl/ declares, so that none
is left out in silence.

    python3 syn/yosys/first_read.py    # under a minute; needs sv2v and yosys
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / 'syn/yosys/run.sh'
sys.path.insert(0, str(ROOT / 'scripts'))
from lint_instance_only import code_only  # noqa: E402

JOBS = min(8, os.cpu_count() or 1)
#: the tools run.sh finds: it puts ~/.local/bin first
ENV = {**os.environ, 'PATH': f"{Path.home() / '.local/bin'}:{os.environ['PATH']}"}
MODULE = re.compile(r'^\s*module\s+(?:automatic\s+)?([A-Za-z_]\w*)', re.M)
#: sv2v folds a module with an interface port into the module that instantiates
#: it, so Yosys reads its text there and never as a module of its own
INTERFACE_PORT = re.compile(r'\baxi_stream_if\s*\.\s*(?:slave|master)\b')
#: modules with an interface port that no list holds: nothing here can read them
NEVER_READ = {'KL_avtp_common_parser': 'no module instantiates it'}

#: a child that refuses to be built unsized, its parameter list behind a macro
CHILD = ('`define FIRST_READ_PARAMS #(parameter int NEED)\n'
         'module first_read_child `FIRST_READ_PARAMS (input wire x, output wire y);\n'
         '  if (NEED %s) begin : gen_guard_need\n    $error("planted guard");\n  end\n'
         '  assign y = x;\nendmodule\n')
CHILD_TOP = 'KL_aaf_capture_i2s'
#: the line of that module the child's instance replaces, and the instance
CHILD_SITE = '  assign i2s_mclk_o = tdiv_r[0];\n'
CHILD_INSTANCE = '  first_read_child #(.NEED(1)) u_child (.x(tdiv_r[0]), .y(i2s_mclk_o));\n'


@dataclass(frozen=True)
class Reading:
    """One lowering and its reading: the tops it keeps, the sv2v options, the sources."""

    name: str
    tops: tuple[str, ...]
    options: tuple[str, ...]
    sources: tuple[str, ...]


def output_of(*command: str) -> str:
    """The standard output of a command that must succeed."""
    return subprocess.run(command, capture_output=True, text=True, check=True, env=ENV).stdout


def production_reading(top: str) -> Reading:
    """The reading run.sh gives `top`, from the record it emits."""
    fields: dict[str, list[str]] = {'define': [], 'incdir': [], 'src': []}
    for line in output_of('bash', str(RUN), '--emit', top).splitlines():
        kind, _, value = line.partition('=')
        fields.setdefault(kind, []).append(value)
    options = [f'-D{define}' for define in fields['define']] + [f'-I{path}' for path in fields['incdir']]
    return Reading(top, (top,), tuple(options), tuple(fields['src']))


def hdl_modules() -> dict[str, Path]:
    """Each module hdl/ declares, and its file."""
    return {name: path for path in sorted((ROOT / 'hdl').rglob('*.sv'))
            for name in MODULE.findall(code_only(path.read_text()))}


def read_first(reading: Reading, work: Path) -> tuple[str, set[str]]:
    """What stops the first reading, empty when nothing does, and the modules it held."""
    lowered = work / f'{reading.name}.v'
    tops = [f'--top={top}' for top in reading.tops]
    convert = subprocess.run(['sv2v', *tops, *reading.options, *reading.sources],
                             capture_output=True, text=True, check=False, env=ENV)
    if convert.returncode:
        return f'sv2v: {convert.stderr.strip()}', set()
    lowered.write_text(convert.stdout)
    output_of(sys.executable, str(ROOT / 'syn/yosys/enforce_elaboration.py'), str(lowered))
    read = subprocess.run(['yosys', '-q', '-p', f'read_verilog {lowered}'], cwd=work,
                          capture_output=True, text=True, check=False, env=ENV)
    modules = set(MODULE.findall(convert.stdout))
    if not read.returncode:
        return '', modules
    said = [line for line in (read.stdout + read.stderr).splitlines() if 'ERROR' in line]
    return ' '.join(said) or f'yosys: exit {read.returncode}', modules


def scan(readings: list[Reading], work: Path) -> tuple[list[str], set[str]]:
    """Every refusal among the readings, and every module they held."""
    longest_first = sorted(readings, key=lambda reading: -len(reading.sources))
    with ThreadPoolExecutor(max_workers=JOBS) as pool:
        results = list(pool.map(lambda reading: read_first(reading, work), longest_first))
    refused = [f'{reading.name}: {said}' for reading, (said, _) in zip(longest_first, results) if said]
    return refused, set().union(*(modules for _, modules in results))


def leftover_reading(readings: list[Reading], declared: dict[str, Path], held: set[str]) -> Reading:
    """One reading of the modules no list's reading held, with every source they may depend on."""
    names = [name for name, path in declared.items()
             if name not in held and not INTERFACE_PORT.search(code_only(path.read_text()))]
    sources = dict.fromkeys([source for reading in readings for source in reading.sources]
                            + [str(path) for path in declared.values()])
    return Reading('left-over', tuple(names), readings[0].options, tuple(sources))


def unread(declared: dict[str, Path], held: set[str], listed: set[str]) -> list[str]:
    """Each declared module no reading held, save one folded into a module of a list that names its file."""
    missing = []
    for name, path in declared.items():
        folded = str(path) in listed and INTERFACE_PORT.search(code_only(path.read_text()))
        if name not in held and not folded and name not in NEVER_READ:
            missing.append(f'{name}: no reading holds it')
        if name in NEVER_READ and (name in held or folded):
            missing.append(f'{name}: now read, so take it out of NEVER_READ')
    return missing


def planted(readings: list[Reading], work: Path) -> list[str]:
    """What the scan fails to tell apart: a guard that refuses an unsized child, and one that does not."""
    top = next(reading for reading in readings if reading.name == CHILD_TOP)
    original = next(source for source in top.sources if source.endswith(f'/{CHILD_TOP}.sv'))
    text = Path(original).read_text()
    if text.count(CHILD_SITE) != 1:
        return [f'the planted child has no place in {CHILD_TOP}: {CHILD_SITE.strip()}']
    copy = work / f'{CHILD_TOP}.sv'
    changed = replace(top, sources=tuple(str(copy) if source == original else source for source in top.sources))
    wrong = []
    for condition, refuses in (('== 0', True), ('> 1', False)):
        copy.write_text(CHILD % condition + text.replace(CHILD_SITE, CHILD_INSTANCE))
        refused, _ = scan([changed], work)
        by_guard = any('planted guard' in said or '$error' in said for said in refused)
        if by_guard != refuses or bool(refused) != refuses:
            wrong.append(f'the planted guard NEED {condition}: {refused or "accepted"}')
    if not unread({'first_read_never_listed': copy}, set(), set()):
        wrong.append('a module no reading holds was not missed')
    return wrong


def check(work: Path) -> tuple[list[str], str]:
    """Everything wrong, and the line that says how much was read."""
    output_of('bash', str(RUN), '--roms', str(work))
    with ThreadPoolExecutor(max_workers=JOBS) as pool:
        readings = list(pool.map(production_reading, output_of('bash', str(RUN), '--list').split()))
    declared = hdl_modules()
    refused, held = scan(readings, work)
    leftover = leftover_reading(readings, declared, held)
    if leftover.tops:
        also_refused, also_held = scan([leftover], work)
        refused, held = refused + also_refused, held | also_held
    listed = {source for reading in readings for source in reading.sources}
    wrong = planted(readings, work) + refused + unread(declared, held, listed)
    alone = len(set(declared) & held)
    return wrong, (f'{len(declared)} modules in hdl/: {alone} read as modules, {len(leftover.tops)} of them reached '
                   f'from no top; {len(NEVER_READ)} never built; the others read inside their parent')


def main() -> int:
    """Read every production list and the modules left over; 1 when anything is refused or left out."""
    with tempfile.TemporaryDirectory(prefix='first-read-') as directory:
        wrong, count = check(Path(directory))
    print(f'first reading: {count}; {len(wrong)} wrong')
    for line in wrong:
        print(f'  {line}', file=sys.stderr)
    return 1 if wrong else 0


if __name__ == '__main__':
    raise SystemExit(main())
