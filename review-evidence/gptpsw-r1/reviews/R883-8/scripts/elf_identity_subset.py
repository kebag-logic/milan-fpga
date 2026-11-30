#!/usr/bin/env python3
"""elf_identity_subset.py - reviewer probe: sha256 of a subset of firmware images built from one source tree.

Usage: python3 -I elf_identity_subset.py TREE OUT harness|platform
  TREE      a source tree (an extracted commit with its submodules' content)
  OUT       a scratch directory for the builds
  harness   the CPU budget harness's ctrl_app.elf, arm `none`: 1x1/1if and 8x8/1if built --with-gptp, 8x8/2if
            plain and --with-gptp
  platform  the 1x1/1if --sw-gptp platform image, linked by TREE's own plat_ledger.py steps
Prints one line per image with its sha256. Run once per tree and diff the outputs; a build that fails prints
FAILED, never a skip. The two modes run as separate processes because both benches name a module `run`.
"""
import hashlib
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if len(sys.argv) != 4 or sys.argv[3] not in ('harness', 'platform'):
    sys.exit(__doc__)
TREE, OUT, MODE = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3]
if not (TREE / 'tb/verilator/ctrl_service_budget/build.py').is_file():
    sys.exit(f'{TREE} is not a source tree')
OUT.mkdir(parents=True, exist_ok=True)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def harness_images() -> None:
    sys.path[:0] = [str(TREE / 'tb/verilator/ctrl_service_budget')]
    import build as builder
    import run
    assert builder.ROOT == TREE, (builder.ROOT, TREE)

    def one(case: tuple[str, bool]) -> str:
        point, gptp = case
        shape, n_if = run.POINTS[point]
        try:
            elf = builder.firmware(OUT / f'{point}-{"gptp" if gptp else "plain"}', shape, n_if, 'none', 'none',
                                   builder.ImageArgs(None, gptp))
            return f'harness {point} none gptp={int(gptp)} {sha(elf)}'
        except Exception as exc:  # noqa: BLE001 - a refused build is reported, not skipped
            return f'harness {point} none gptp={int(gptp)} FAILED {type(exc).__name__}: {str(exc)[:160]}'

    with ThreadPoolExecutor(4) as pool:
        for line in pool.map(one, [('1x1', True), ('8x8-1if', True), ('8x8', False), ('8x8', True)]):
            print(line, flush=True)


def platform_image() -> None:
    sys.path[:0] = [str(TREE / 'tb/verilator/ctrl_split_boot')]
    import plat_ledger as pl
    import run as boot
    assert pl.ROOT == TREE, (pl.ROOT, TREE)
    point = pl.Point('endstation_ax7101_1x1_tdm8', 1, None, 'PLAT_1X1_1', gptp=True)
    csr, fmap = pl.maps(OUT, point.shape)
    rc = pl.link(OUT, point, csr, fmap, boot.runtime(OUT))
    elf = OUT / pl.name(point) / 'ctrl_app.elf'
    print(f'platform 1x1-if1 sw-gptp rc={rc} {sha(elf) if elf.exists() else "none"}', flush=True)


harness_images() if MODE == 'harness' else platform_image()
