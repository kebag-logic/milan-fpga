#!/usr/bin/env python3
"""static_assert_plant.py - check that a gptp record's stated cost cannot reach THE SHARE without a build error.

Purpose: gptp_mbx.c holds GPTP_MBX_RECORD_US under CTRL_LOOP_SHARE_US by a static assertion. No GoogleTest arm
compiles gptp_mbx.c (the images and the closed loop do), so this compiles that one source the way the closed loop's
Makefile does (C11, -Wall -Wextra -Werror -pedantic, -DCTRL_IMAGE_GPTP), from a copy of the firmware tree with the
cost as shipped (400 us), one under THE SHARE (1999 us) and at THE SHARE (2000 us).

Inputs:  TREE     a checkout (never edited)
         SCRATCH  an empty directory for the copies
Output:  one line per cost: compiled, or the compiler's assertion line.
Run:     python3 static_assert_plant.py TREE SCRATCH
"""
import shutil
import subprocess
import sys
from pathlib import Path

if len(sys.argv) != 3:
    sys.exit(__doc__)
TREE, SCRATCH = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
SHIPPED = '#define GPTP_MBX_RECORD_US 400u'
for cost in ('400u', '1999u', '2000u'):
    copy = SCRATCH / f'cost-{cost}'
    shutil.copytree(TREE / 'sw/firmware/ctrl', copy, ignore=shutil.ignore_patterns('test', '__pycache__'))
    header = copy / 'gptp/gptp_mbx.h'
    text = header.read_text(encoding='utf-8')
    if text.count(SHIPPED) != 1:
        sys.exit('the shipped cost is not defined once')
    header.write_text(text.replace(SHIPPED, f'#define GPTP_MBX_RECORD_US {cost}'), encoding='utf-8')
    include = [f'-I{copy / part}' for part in ('mbx', 'gptp', 'loop', 'host', 'port')]
    include.append(f"-I{TREE / 'third_party/tsn-c-stack/include'}")
    done = subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-pedantic', '-DCTRL_IMAGE_GPTP',
                           *include, '-fsyntax-only', str(copy / 'gptp/gptp_mbx.c')], capture_output=True, text=True,
                          check=False)
    said = next((ln.split('error:')[-1].strip() for ln in done.stderr.splitlines() if 'error:' in ln), '')
    print(f"GPTP_MBX_RECORD_US {cost}: {'compiled' if done.returncode == 0 else 'refused: ' + said}")
