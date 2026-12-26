#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Every image the split placement's memory ledger names, linked and planned (#1171).

test_ctrl_memory.py holds the ledger's rules on planted images. This runs tb/verilator/ctrl_split_boot/plat_ledger.py
--self-test, which links the real ones: the target platform's image at its four points and the size fixture's at both
8x8 ones. An image past its entry fails here, and so does an entry that no image takes. Each image's ROOM line prints
the bytes it can grow before a region takes another granule, and the tiles left of its entry.

Needs the pinned RV32 SDK, the LiteX stack, the packages of platform_image_pins.txt and the lwSRP and tsn-c-stack
checkouts; without them it fails."""
import subprocess
import sys
import tempfile
from pathlib import Path

LEDGER = Path(__file__).resolve().parents[2] / 'tb/verilator/ctrl_split_boot/plat_ledger.py'


def last_logs(out: Path) -> None:
    """The end of the newest build logs: a refused step's own and those of the steps it ran."""
    for log in sorted(out.rglob('*.log'), key=lambda log: log.stat().st_mtime_ns)[-3:]:
        print(f'LOG {log.relative_to(out)}:', *log.read_text(errors='replace').splitlines()[-30:], sep='\n')


def main() -> int:
    """The ledger's exit status, its images built in a directory that ends with it, and the runner's verdict line."""
    with tempfile.TemporaryDirectory(prefix='ctrl-ledger-') as out:
        done = subprocess.run([sys.executable, '-B', str(LEDGER), '--build-dir', out, '--self-test'], check=False)
        if done.returncode == 2:
            last_logs(Path(out))
    print('RESULT: FAIL' if done.returncode else 'RESULT: PASS', flush=True)
    return done.returncode


if __name__ == '__main__':
    sys.exit(main())
