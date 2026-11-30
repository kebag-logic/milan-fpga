#!/usr/bin/env python3
"""moved_defs_r883_8.py - reviewer probe: is each top-level definition the idiom fix moved byte-identical to its
source at the reviewed base?

Usage: python3 -I moved_defs_r883_8.py REPO BASE HEAD
  REPO  a git repository holding both commits
  BASE  the commit the definitions moved from (40ef67f6)
  HEAD  the commit they moved to (140b5875)
For each (old module, new module, name) in MOVES, prints IDENTICAL or DIFFERENT with a unified diff of the two
source segments; exits 1 if any differs or is missing.
"""
import ast
import difflib
import subprocess
import sys

if len(sys.argv) != 4:
    sys.exit(__doc__)
REPO, BASE, HEAD = sys.argv[1:]
B = 'tb/verilator/ctrl_service_budget/'
MOVES = (
    ('scripts/suite_shards.py', 'scripts/suite_measure.py',
     ('LogTimes', 'LOG_LINE_RE', 'SHARD_LINE_RE', 'RESULT_LINE_RE', 'TICKS_PER_SECOND', 'log_ticks', 'measure_log',
      'measure_main', 'measure_selftest')),
    ('sw/litex/test_ctrl_memory.py', 'sw/litex/ctrl_memory_bus.py',
     ('Stim', 'request', 'response', 'release', 'access', 'back_to_back', 'sweep')),
    (B + 'build.py', B + 'link_map.py', ('symbols', 'code_modules')),
    (B + 'grade.py', B + 'tx_ring.py', ('TX_RING', 'tx_records')),
    (B + 'run.py', B + 'join_grade.py', ('print_joins',)),
    (B + 'scenario.py', B + 'aem_image.py', ('descriptor_value', 'map_edit')),
    (B + 'selftest.py', B + 'window_stimulus.py', ('channel_of', 'stimulus')),
)


def source(rev: str, path: str) -> str:
    return subprocess.run(['git', '-C', REPO, 'show', f'{rev}:{path}'], check=True, capture_output=True,
                          text=True).stdout


def segment(text: str, name: str) -> str | None:
    for node in ast.parse(text).body:
        names = [node.name] if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else \
            [t.id for t in getattr(node, 'targets', [getattr(node, 'target', None)]) if isinstance(t, ast.Name)]
        if name in names:
            return ast.get_source_segment(text, node)
    return None


bad = 0
for old, new, names in MOVES:
    before, after = source(BASE, old), source(HEAD, new)
    for name in names:
        a, b = segment(before, name), segment(after, name)
        if a is None or b is None:
            print(f'MISSING {name}: {old} {"has" if a else "lacks"} it, {new} {"has" if b else "lacks"} it')
            bad += 1
        elif a == b:
            print(f'IDENTICAL {old} -> {new} {name}')
        else:
            bad += 1
            print(f'DIFFERENT {old} -> {new} {name}')
            print(''.join(difflib.unified_diff(a.splitlines(True), b.splitlines(True), old, new)))
sys.exit(1 if bad else 0)
