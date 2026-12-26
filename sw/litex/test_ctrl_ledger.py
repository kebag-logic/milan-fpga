#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Every image the split placement's memory ledger names, linked and planned (#1171).

test_ctrl_memory.py holds the ledger's rules on planted images. This runs tb/verilator/ctrl_split_boot/plat_ledger.py
--self-test, which links the real ones: the target platform's image at its four points and the size fixture's at both
8x8 ones. An image past its entry fails here, and so does an entry that no image takes. Each image's ROOM line prints
the bytes it can grow before a region takes another granule.

Needs the pinned RV32 SDK and the LiteX stack; without them it fails."""
import subprocess
import sys
import tempfile
from pathlib import Path

LEDGER = Path(__file__).resolve().parents[2] / 'tb/verilator/ctrl_split_boot/plat_ledger.py'


def main() -> int:
    """The ledger's exit status, its images built in a directory that ends with it, and the runner's verdict line."""
    with tempfile.TemporaryDirectory(prefix='ctrl-ledger-') as out:
        done = subprocess.run([sys.executable, '-B', str(LEDGER), '--build-dir', out, '--self-test'], check=False)
    print('RESULT: FAIL' if done.returncode else 'RESULT: PASS', flush=True)
    return done.returncode


if __name__ == '__main__':
    sys.exit(main())
