#!/usr/bin/env python3
"""admission_due_probe.py - decide whether a cap of one record, in place of the due, is an equivalent mutant.

Purpose: the reviewer plant `rv-cap-given-one` replaces `l->rx_cap = due;` (ctrl_loop.c, the stated channel's take)
with `l->rx_cap = 1u;` and passes the whole port arm. This probe decides whether the plant changes behaviour. It
edits test L29c in two disposable copies of the tree so that the two cases added for the stated take's cap post the
stated channel's whole due, not one record, and runs the port arm on the head's loop and on the planted loop.

  held      the records are held to their cap (rx_held): the edited case posts CTRL_LOOP_RX_PER_PASS stated records
            and expects all of them taken after the rotation's due.
  no-clock  the loop has no clock: the same, in the case that unbinds the clock.

Inputs:  TREE     a checkout at the head under review (never edited: its sw/, third_party/ and scripts/ are copied)
         SCRATCH  an empty directory for the copies and the builds
Output:  stdout, two lines per case: the edited test on the head's loop and on the planted loop, each with the port
         arm's exit code, its [FAIL] lines and GoogleTest's "Which is" values.
Run:     python3 admission_due_probe.py TREE SCRATCH
"""
import shutil
import subprocess
import sys
from pathlib import Path

if len(sys.argv) != 3:
    sys.exit(__doc__)
TREE, SCRATCH = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
if not (TREE / 'sw/firmware/ctrl/loop/ctrl_loop.c').is_file():
    sys.exit(f'{TREE} is not a checkout of the repository')
if SCRATCH.exists() and any(SCRATCH.iterdir()):
    sys.exit(f'{SCRATCH} is not empty')

POST_ONE = '    post(1u, 0u, CTRL_LOOP_RX_PER_PASS + 1u);\n'
POST_DUE = '    post(CTRL_LOOP_RX_PER_PASS, 0u, CTRL_LOOP_RX_PER_PASS + 1u);\n'
#: Each case: the line that follows its post in L29c, and its expectation as committed and as the probe states it.
CASES = {
    'held': ('    loop_.rx_held = true;\n',
             'EXPECT_EQ(probe.took, due_c + "D") << "L29c the stated channel is given its due where',
             'EXPECT_EQ(probe.took, due_c + std::string(CTRL_LOOP_RX_PER_PASS, \'D\')) << "L29c the stated channel is '
             'given its due where'),
    'no-clock': ('    const ctrl_clock_fn clock = loop_.clock;\n',
                 'EXPECT_EQ(probe.took, due_c + "D") << "L29c a record another',
                 'EXPECT_EQ(probe.took, due_c + std::string(CTRL_LOOP_RX_PER_PASS, \'D\')) << "L29c a record '
                 'another'),
}
PLANT = ('\t\tl->rx_cap = due;\n', '\t\tl->rx_cap = 1u;\n')
#: Runs the tree's own port arm on a copy; a separate interpreter, so each copy imports its own drivers.
RUNNER = '''
import sys
from pathlib import Path
tree, out = Path(sys.argv[1]), Path(sys.argv[2])
sys.path[:0] = [str(tree / 'sw/firmware/ctrl/test'), str(tree / 'sw/firmware/gtest')]
import ctrl_arms, fw_gtest
from ctrl_build import CTRL, Tree
o = ctrl_arms.arm_port(Tree(CTRL, out / 'o', out / 'r', fw_gtest.Build(jobs=4)))
keep = [l.strip()[:260] for l in o.log.splitlines() if '[FAIL]' in l or 'Which is' in l or 'PASSED' in l]
print(f'rc={o.rc} {keep[:6]}')
'''


def replace_once(path: Path, old: str, new: str) -> None:
    """One substitution, refused unless its anchor is unique."""
    text = path.read_text(encoding='utf-8')
    if text.count(old) != 1:
        sys.exit(f'{path.name}: the anchor occurs {text.count(old)} times: {old!r}')
    path.write_text(text.replace(old, new), encoding='utf-8')


def copy_of(tag: str) -> Path:
    """A disposable copy of the directories the port arm builds from."""
    copy = SCRATCH / 'copy' / tag
    for part in ('sw', 'third_party', 'scripts'):
        shutil.copytree(TREE / part, copy / part, symlinks=True)
    return copy


def main() -> int:
    """Each case on the head's loop, then on the planted loop."""
    for case, (after_post, committed, stated) in CASES.items():
        for planted in (False, True):
            tag = f"{case}-{'planted-loop' if planted else 'head-loop'}"
            copy = copy_of(tag)
            test = copy / 'sw/firmware/ctrl/test/test_port_loop.cpp'
            replace_once(test, POST_ONE + after_post, POST_DUE + after_post)
            replace_once(test, committed, stated)
            if planted:
                replace_once(copy / 'sw/firmware/ctrl/loop/ctrl_loop.c', *PLANT)
            done = subprocess.run([sys.executable, '-B', '-c', RUNNER, str(copy), str(SCRATCH / 'build' / tag)],
                                  capture_output=True, text=True, check=False)
            print(f'{tag}: {done.stdout.strip() or done.stderr.strip()[-400:]}', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
