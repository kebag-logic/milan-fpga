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
import re
import subprocess
import sys
import tempfile
from pathlib import Path

LEDGER = Path(__file__).resolve().parents[2] / 'tb/verilator/ctrl_split_boot/plat_ledger.py'
#: What a whole run prints: a passing POINT line for each image, a CONTROL line as required for each planted ledger.
POINTS, CONTROLS = 6, 10


def failed_logs(out: Path) -> None:
    """The end of each failed link's log, or where none failed of the newest logs: a refused step's own and those of
    the steps it ran."""
    links = [rc.with_suffix('.log') for rc in sorted(out.glob('*.rc')) if rc.read_text().strip() != '0']
    for log in links or sorted(out.rglob('*.log'), key=lambda log: log.stat().st_mtime_ns)[-3:]:
        print(f'LOG {log.relative_to(out)}:', *log.read_text(errors='replace').splitlines()[-30:], sep='\n')


def main() -> int:
    """The ledger's exit status, its images built in a directory that ends with it, and the runner's verdict line. An
    exit of 0 without every point and every control in the output is a failure."""
    points, controls = set(), set()
    with tempfile.TemporaryDirectory(prefix='ctrl-ledger-') as out:
        with subprocess.Popen([sys.executable, '-B', str(LEDGER), '--build-dir', out, '--self-test'],
                              stdout=subprocess.PIPE, text=True) as done:
            for line in done.stdout:
                print(line, end='', flush=True)
                points.update(re.findall(r'^POINT (\S+): .*: PASS$', line))
                controls.update(re.findall(r'^CONTROL (\S+): as required ', line))
        status = done.returncode
        if status:
            failed_logs(Path(out))
    if not status and (len(points), len(controls)) != (POINTS, CONTROLS):
        print(f'{len(points)} of {POINTS} points passed and {len(controls)} of {CONTROLS} controls ran as required')
        status = 1
    print('RESULT: FAIL' if status else 'RESULT: PASS', flush=True)
    return status


if __name__ == '__main__':
    sys.exit(main())
