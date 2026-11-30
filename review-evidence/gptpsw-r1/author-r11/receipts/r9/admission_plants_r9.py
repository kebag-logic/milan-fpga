#!/usr/bin/env python3
"""admission_plants_r9.py SCRATCH: the port and portable arms unplanted, then every mutant of loop_admission_mutants
planted by ctrl_mutants.plant and graded by ctrl_mutants.caught. Run from sw/firmware/ctrl/test."""
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path[:0] = ['.', '../../gtest']
import fw_gtest, ctrl_arms, ctrl_mutants, loop_admission_mutants
from ctrl_build import Tree, CTRL
from ctrl_mutant import Mutant
S = Path(sys.argv[1])
only = set(sys.argv[2:])
def tree(src, tag):
    return Tree(src, S / f'gt/{tag}', S / f'gt/{tag}-r', fw_gtest.Build(jobs=2))
def summary(o):
    return [l for l in o.log.splitlines() if 'PASSED' in l or 'FAILED  ]' in l][:2]
if not only:
    for arm in (ctrl_arms.arm_port, ctrl_arms.arm_portable):
        o = arm(tree(CTRL, arm.__name__))
        print('unplanted', arm.__name__, o.rc, summary(o), [l for l in o.log.splitlines() if '[FAIL]' in l][:6], flush=True)
def one(m):
    copy, _ = ctrl_mutants.plant(m, S / f'plant/{m.name}')
    o = ctrl_arms.arm_port(tree(copy, 'p-' + m.name))
    ok = ctrl_mutants.caught(m.test, m.needle, o)
    fails = [l.strip() for l in o.log.splitlines() if '[FAIL]' in l][:3]
    return f"{m.name} {'CAUGHT' if ok else 'ESCAPED'} rc={o.rc} {fails}"
ms = [m for m in loop_admission_mutants.mutants(Mutant) if not only or m.name in only]
with ThreadPoolExecutor(4) as ex:
    for line in ex.map(one, ms):
        print(line, flush=True)
