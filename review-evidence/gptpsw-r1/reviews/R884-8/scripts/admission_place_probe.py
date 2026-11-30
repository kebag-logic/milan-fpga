#!/usr/bin/env python3
"""admission_place_probe.py - show that two rules of THE ADMISSION's place in tier 1 are live but not tested.

Purpose: two reviewer plants pass the whole port arm. This probe decides, for each, whether it is an equivalent
mutant or an untested rule, by editing test L29c in a COPY of the tree and running it on the head's loop and on the
planted loop.

  given-due   the plant removes `l->rx_cap = due;` (ctrl_loop.c): the stated take then runs on the cap the rotation
              left. The edited test holds the records to their cap (rx_held, as SRP's rebuild after a link change
              does) in the pass where the rotation has zeroed the cap, and expects the stated record still taken
              ("CCD").
  open        the plant serves the stated channel only when every tier-1 channel left no record, not only tier 1's
              first. The edited test unbinds the clock for that pass, so the rotation stops at its cap with a record
              left, and expects the stated record still taken at its due ("CCD"), as ctrl_loop.h states for no clock.

Inputs:  COPY_A, COPY_B  two disposable copies of the tree's sw/, third_party/ and scripts/ (both are edited)
         SCRATCH         an empty directory for the builds
         CASE            given-due | open
Output:  two lines: the edited test on the head's loop (COPY_A) and on the planted loop (COPY_B).
Run:     python3 admission_place_probe.py COPY_A COPY_B SCRATCH CASE     (once per case, on fresh copies)
"""
import subprocess
import sys
from pathlib import Path

if len(sys.argv) != 5 or sys.argv[4] not in ('given-due', 'open'):
    sys.exit(__doc__)
COPIES, SCRATCH, CASE = [Path(a).resolve() for a in sys.argv[1:3]], Path(sys.argv[3]).resolve(), sys.argv[4]
SERVICE = '    static_cast<void>(ctrl_loop_service(&loop_));\n'
OLD = ('    post(1u, 0u, CTRL_LOOP_RX_PER_PASS + 1u);\n    rx = probe.rx;\n' + SERVICE +
       '    EXPECT_EQ(probe.took, std::string("CCCD"))')
HOLD = {'given-due': ('    loop_.rx_held = true;\n', '    loop_.rx_held = false;\n'),
        'open': ('    const ctrl_clock_fn kept = loop_.clock;\n    loop_.clock = nullptr;\n',
                 '    loop_.clock = kept;\n')}[CASE]
NEW = ('    post(1u, 0u, CTRL_LOOP_RX_PER_PASS + 1u);\n    rx = probe.rx;\n' + HOLD[0] + SERVICE + HOLD[1] +
       '    EXPECT_EQ(probe.took, std::string("CCD"))')
#: The line after the cap's assertion: with no clock the rotation leaves its cap, so that assertion is dropped.
CAP_LINE = '    EXPECT_EQ(loop_.rx_cap, 0u) << "L29c the rotation\'s cap is put back once the stated channel has taken its due";\n'
PLANT = {'given-due': ('\t\tl->rx_cap = due;\n', ''),
         'open': ('\tif (open) {\n\t\tconst uint32_t cap = l->rx_cap;',
                  '\t(void)open;\n\tif (l->rx_left == 0u) {\n\t\tconst uint32_t cap = l->rx_cap;')}[CASE]


def replace_once(path: Path, old: str, new: str) -> None:
    """One substitution, refused unless its anchor is unique."""
    text = path.read_text(encoding='utf-8')
    if text.count(old) != 1:
        sys.exit(f'{path.name}: the anchor occurs {text.count(old)} times')
    path.write_text(text.replace(old, new), encoding='utf-8')


RUNNER = '''
import sys
from pathlib import Path
tree, out = Path(sys.argv[1]), Path(sys.argv[2])
sys.path[:0] = [str(tree / 'sw/firmware/ctrl/test'), str(tree / 'sw/firmware/gtest')]
import ctrl_arms, fw_gtest
from ctrl_build import CTRL, Tree
o = ctrl_arms.arm_port(Tree(CTRL, out / 'o', out / 'r', fw_gtest.Build(jobs=4)))
keep = [l.strip()[:300] for l in o.log.splitlines() if '[FAIL]' in l or 'Which is' in l or 'PASSED' in l]
print(f'rc={o.rc} {keep[:5]}')
'''

for copy, planted in zip(COPIES, (False, True)):
    test = copy / 'sw/firmware/ctrl/test/test_port_loop.cpp'
    replace_once(test, OLD, NEW)
    if CASE == 'open':
        replace_once(test, CAP_LINE, '')
    if planted:
        replace_once(copy / 'sw/firmware/ctrl/loop/ctrl_loop.c', *PLANT)
    tag = f"{CASE}-{'planted-loop' if planted else 'head-loop'}"
    done = subprocess.run([sys.executable, '-B', '-c', RUNNER, str(copy), str(SCRATCH / tag)], capture_output=True,
                          text=True, check=False)
    print(f'{tag}: {done.stdout.strip() or done.stderr.strip()[-400:]}', flush=True)
