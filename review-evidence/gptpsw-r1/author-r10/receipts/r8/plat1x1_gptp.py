#!/usr/bin/env python3
"""plat1x1_gptp.py TREE OUT: the platform image of a 1x1/1if SoC built --sw-gptp (ctrl_plat_image.py --with-gptp),
linked by TREE's own plat_ledger.py steps (its maps, runtime and link); prints the ELF's sha256 and the link's rc."""
import hashlib
import sys
from pathlib import Path

tree, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path[:0] = [str(tree / 'tb/verilator/ctrl_split_boot')]
import plat_ledger as pl  # noqa: E402
import run as boot  # noqa: E402
assert pl.ROOT == tree, (pl.ROOT, tree)
out.mkdir(parents=True, exist_ok=True)
point = pl.Point('endstation_ax7101_1x1_tdm8', 1, None, 'PLAT_1X1_1', gptp=True)
csr, fmap = pl.maps(out, point.shape)
rc = pl.link(out, point, csr, fmap, boot.runtime(out))
elf = out / pl.name(point) / 'ctrl_app.elf'
print(f'1x1-if1-gptp link rc={rc} sha256={hashlib.sha256(elf.read_bytes()).hexdigest() if elf.exists() else "none"}')
