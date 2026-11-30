#!/usr/bin/env python3
"""elf_identity_r8.py TREE OUT: every image the CPU budget harness links (build.firmware, the RV32 stand-in flash port),
at 1x1, 8x8-1if and 8x8, each fixture arm (build.VARIANTS and 'none'), plain and --with-gptp, from TREE's sources;
prints one line per image: its point, arm, gptp flag and the sha256 of its ctrl_app.elf (or FAILED). Run once per
tree and diff the two outputs."""
import hashlib
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

tree, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path.insert(0, str(tree / 'tb/verilator/ctrl_service_budget'))
import build as builder  # noqa: E402
import run  # noqa: E402
assert builder.ROOT == tree, (builder.ROOT, tree)
head = subprocess.run(['git', '-C', str(tree), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
dirty = subprocess.run(['git', '-C', str(tree), 'status', '--porcelain', '--untracked-files=no'], capture_output=True,
                       text=True).stdout.count('\n')
print(f'# {tree} head {head}, {dirty} tracked file(s) modified', flush=True)
cases = [(p, v, g) for p in ('1x1', '8x8-1if', '8x8') for v in ('none', *builder.VARIANTS) for g in (False, True)]


def one(case):
    point, variant, gptp = case
    shape, n_if = run.POINTS[point]
    where = out / f'{point}-{variant}-{"gptp" if gptp else "plain"}'
    try:
        elf = builder.firmware(where, shape, n_if, 'none', variant, builder.ImageArgs(None, gptp))
        return f'{point} {variant} gptp={int(gptp)} {hashlib.sha256(elf.read_bytes()).hexdigest()}'
    except Exception as exc:  # a refused build is a line of its own, never a silent skip
        return f'{point} {variant} gptp={int(gptp)} FAILED {type(exc).__name__}: {str(exc)[:120]}'


with ThreadPoolExecutor(6) as pool:
    for line in pool.map(one, cases):
        print(line, flush=True)
