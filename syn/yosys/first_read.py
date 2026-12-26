#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""first_read.py - each module that has a parameter without a default passes Yosys's first reading.

run.sh reads the whole lowered source at once, and Yosys then builds each
module alone before any instance gives it a value. sv2v has written 0 for each
parameter without a default, so an elaboration guard is first asked about a
module of zeros. A guard that refuses the zeros stops every synthesis of a
design that holds the module, however right its instances are. Verilator never
asks that question, and neither does a deferred reading.

    python3 syn/yosys/first_read.py    # seconds; needs sv2v and yosys
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from lint_instance_only import instance_only  # noqa: E402

#: one guard that refuses the zeros and the same guard asked only of a sized module
GUARDED = ('module child #(parameter int KEYS_C, parameter int KEY_W_C) (input wire clk, output logic q);\n'
           '  if (%sKEY_W_C < 1) begin : gen_guard_width\n    $error("planted width guard");\n  end\n'
           '  always_ff @(posedge clk) q <= ~q;\nendmodule\n')


def first_read(sources: list[Path], work: Path) -> str:
    """What Yosys says against the lowered sources read at once; empty when it accepts them."""
    lowered = subprocess.run(['sv2v', *map(str, sources)], capture_output=True, text=True, check=False)
    if lowered.returncode:
        return 'sv2v: ' + lowered.stderr.strip()
    (work / 'lowered.v').write_text(lowered.stdout)
    # as run.sh does: some sv2v releases lower $error to a display, which would stop nothing
    subprocess.run([sys.executable, str(ROOT / 'syn/yosys/enforce_elaboration.py'), 'lowered.v'], cwd=work, check=True)
    read = subprocess.run(['yosys', '-q', '-p', 'read_verilog -sv lowered.v'], cwd=work,
                          capture_output=True, text=True, check=False)
    said = [line for line in (read.stdout + read.stderr).splitlines() if 'ERROR' in line]
    return ' '.join(said) or f'yosys: exit {read.returncode}' if read.returncode else ''


def tree_modules() -> dict[str, Path]:
    """Each module under hdl/ that has a parameter without a default, and its file."""
    texts = {str(path): path.read_text() for path in sorted((ROOT / 'hdl').rglob('*.sv'))}
    return {name: Path(path) for name, path in instance_only(texts).items()}


def refusals(work: Path) -> list[str]:
    """Each module of the tree the first reading refuses, with the packages beside it in the reading."""
    found = []
    for name, path in tree_modules().items():
        said = first_read([*sorted(path.parent.glob('*_pkg.sv')), path], work)
        print(f"  [{'FAIL' if said else 'PASS'}] {name:<22} {said}".rstrip())
        if said:
            found.append(f'{name}: {said}')
    return found


def planted(work: Path) -> list[str]:
    """What the check fails to tell apart on the two fixture guards."""
    source = work / 'child.sv'
    source.write_text(GUARDED % '')
    refusing = first_read([source], work)
    source.write_text(GUARDED % 'KEYS_C > 0 && ')
    passing = first_read([source], work)
    wrong = []
    if 'planted width guard' not in refusing and '$error' not in refusing:
        wrong.append(f'a guard that refuses the zeros was not what stopped the reading: {refusing or "accepted"}')
    if passing:
        wrong.append(f'a guard that passes the zeros was refused: {passing}')
    return wrong


def main() -> int:
    """Try the check on its fixtures, then on the tree."""
    with tempfile.TemporaryDirectory(prefix='first-read-') as directory:
        work = Path(directory)
        wrong = planted(work) + refusals(work)
    modules = len(tree_modules())
    print(f"first reading: {modules} module(s) without defaults, {len(wrong)} refused")
    for line in wrong:
        print(f'  {line}', file=sys.stderr)
    return 1 if wrong or not modules else 0


if __name__ == '__main__':
    raise SystemExit(main())
