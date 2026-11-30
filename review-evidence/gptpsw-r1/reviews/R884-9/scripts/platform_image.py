#!/usr/bin/env python3
"""platform_image.py - link the 1x1/1if platform image built with gPTP in firmware, from one tree, and hash it.

Purpose: reproduce the claim that a set of commits left the 1x1/1if software-gPTP platform image byte-identical.
Run it once per tree and compare the printed hashes.

Inputs:  TREE  a checkout; its own tb/verilator/ctrl_split_boot/plat_ledger.py makes the maps, the runtime and the link
         OUT   an empty scratch directory
Output:  one line: the link's exit code and the sha256 of ctrl_app.elf.
Run:     python3 platform_image.py TREE OUT      (a Python with the pinned LiteX packages and the RV32 compiler)
"""
import hashlib
import sys
from pathlib import Path

if len(sys.argv) != 3:
    sys.exit(__doc__)
tree, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path[:0] = [str(tree / 'tb/verilator/ctrl_split_boot')]
import plat_ledger  # noqa: E402  (the tree's own)
import run as boot  # noqa: E402

if plat_ledger.ROOT != tree:
    sys.exit(f'the ledger serves {plat_ledger.ROOT}, not {tree}')
out.mkdir(parents=True, exist_ok=True)
point = plat_ledger.Point('endstation_ax7101_1x1_tdm8', 1, None, 'PLAT_1X1_1', gptp=True)
csr, flash_map = plat_ledger.maps(out, point.shape)
rc = plat_ledger.link(out, point, csr, flash_map, boot.runtime(out))
elf = out / plat_ledger.name(point) / 'ctrl_app.elf'
digest = hashlib.sha256(elf.read_bytes()).hexdigest() if elf.exists() else 'none'
print(f'1x1/1if platform image with gPTP in firmware: link rc={rc} sha256={digest}')
