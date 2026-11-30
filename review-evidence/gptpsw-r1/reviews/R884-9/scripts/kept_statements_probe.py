#!/usr/bin/env python3
"""kept_statements_probe.py - would removing the stated take's two kept statements change a firmware image?

Purpose: ctrl_loop.c keeps two statements no behaviour depends on today: the stated take's `stop` argument
(`l->deadline`, never read because the take's `most` is its cap) and the save and restore of `rx_cap` around the
take. The author keeps them because removing them would change the images built with gPTP. This probe checks that
claim: it copies the tree, removes one statement in the copy, links one point's plain and gPTP images with the copy's
own builder, and prints their hashes beside the head's.

  stop-zero        the take's `stop` argument becomes 0u
  restore-removed  the save of `rx_cap` and its restore are removed

Inputs:  TREE     a checkout at the head under review (never edited: it is copied whole, with its .git, because
                  the image builder refuses a tree whose submodules are not gitlinks)
         SCRATCH  an empty directory for the copies and the builds
         POINT    the harness point and arm to link, as harness_images.py names it (e.g. 8x8-1if/none)
Output:  stdout: for the head and for each removal, one line per image: point, arm, gptp flag, sha256.
Run:     python3 kept_statements_probe.py TREE SCRATCH POINT
         (a Python with the pinned LiteX packages and the RV32 compiler; harness_images.py beside this script)
"""
import shutil
import subprocess
import sys
from pathlib import Path

if len(sys.argv) != 4:
    sys.exit(__doc__)
TREE, SCRATCH, POINT = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3]
IMAGES = Path(__file__).resolve().with_name('harness_images.py')
LOOP_C = 'sw/firmware/ctrl/loop/ctrl_loop.c'
if not (TREE / LOOP_C).is_file():
    sys.exit(f'{TREE} is not a checkout of the repository')
if SCRATCH.exists() and any(SCRATCH.iterdir()):
    sys.exit(f'{SCRATCH} is not empty')

TAKE = 'work += service_rx(l, ch, due, l->deadline, false);'
#: Each removal: the substitutions it makes in ctrl_loop.c, each anchor required to occur once.
REMOVALS = {
    'stop-zero': ((TAKE, TAKE.replace('l->deadline', '0u')),),
    'restore-removed': (('\t\tconst uint32_t cap = l->rx_cap;\n\t\tl->rx_cap = due;\n', '\t\tl->rx_cap = due;\n'),
                        ('\t\tl->rx_cap = cap;\n\t}\n#endif\n', '\t}\n#endif\n')),
}


def images(tree: Path, tag: str) -> str:
    """The point's two images, linked by `tree`'s own builder: the lines harness_images.py prints for them."""
    done = subprocess.run([sys.executable, '-B', str(IMAGES), str(tree), str(SCRATCH / 'build' / tag), '2', POINT],
                          capture_output=True, text=True, check=False)
    lines = [line for line in done.stdout.splitlines() if ' gptp=' in line]
    if not lines:
        return f'{tag}: no image (rc {done.returncode}) {done.stderr[-300:]}'
    return '\n'.join(f'{tag}: {line}' for line in lines)


def main() -> int:
    """The head's images, then each removal's."""
    print(images(TREE, 'head'), flush=True)
    for name, edits in REMOVALS.items():
        copy = SCRATCH / 'copy' / name
        shutil.copytree(TREE, copy, symlinks=True, ignore=shutil.ignore_patterns('__pycache__'))
        source = copy / LOOP_C
        text = source.read_text(encoding='utf-8')
        for old, new in edits:
            if text.count(old) != 1:
                sys.exit(f'{name}: the anchor occurs {text.count(old)} times: {old!r}')
            text = text.replace(old, new)
        source.write_text(text, encoding='utf-8')
        print(images(copy, name), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
