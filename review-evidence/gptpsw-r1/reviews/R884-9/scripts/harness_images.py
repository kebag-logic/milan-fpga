#!/usr/bin/env python3
"""harness_images.py - hash every firmware image the CPU budget harness links from one source tree.

Purpose: reproduce the claim that a set of commits changed no firmware image. Run it once per tree and compare the
two outputs; an identical line set means the images are byte-identical.

Inputs:  TREE  a checkout of the repository (its own tb/verilator/ctrl_service_budget/build.py does the linking)
         OUT   an empty scratch directory for the builds
         JOBS  how many images to link at once
         POINT/ARM...  optional: only these images, plain and with gPTP each (e.g. 8x8-1if/none)
Output:  one line per image on stdout: point, fixture arm, gptp flag, sha256 of its ctrl_app.elf (or FAILED).
         The build directory never appears in a line, so two trees' outputs compare with diff.
Run:     python3 harness_images.py TREE OUT JOBS [POINT/ARM...]
         (a Python with the pinned LiteX packages and the RV32 compiler)
"""
import hashlib
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if len(sys.argv) < 4:
    sys.exit(__doc__)
tree, out, jobs = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), int(sys.argv[3])
sys.path.insert(0, str(tree / 'tb/verilator/ctrl_service_budget'))
import build as builder  # noqa: E402  (the tree's own builder)
import run  # noqa: E402

if builder.ROOT != tree:
    sys.exit(f'the builder serves {builder.ROOT}, not {tree}')
ONLY = set(sys.argv[4:])
CASES = [(point, variant, gptp) for point in ('1x1', '8x8-1if', '8x8')
         for variant in ('none', *builder.VARIANTS) for gptp in (False, True)
         if not ONLY or f'{point}/{variant}' in ONLY]
if ONLY and len(CASES) != 2 * len(ONLY):
    sys.exit(f'an image named in {sorted(ONLY)} is not one the harness links')


def image(case: tuple[str, str, bool]) -> str:
    """One image's line: built in its own directory, hashed, a refused build reported and never skipped."""
    point, variant, gptp = case
    shape, n_if = run.POINTS[point]
    where = out / f'{point}-{variant}-{"gptp" if gptp else "plain"}'
    try:
        elf = builder.firmware(where, shape, n_if, 'none', variant, builder.ImageArgs(None, gptp))
        return f'{point} {variant} gptp={int(gptp)} {hashlib.sha256(elf.read_bytes()).hexdigest()}'
    except Exception as exc:  # noqa: BLE001  (every failure is a result line)
        return f'{point} {variant} gptp={int(gptp)} FAILED {type(exc).__name__}: {str(exc)[:160]}'


with ThreadPoolExecutor(jobs) as pool:
    for line in pool.map(image, CASES):
        print(line, flush=True)
