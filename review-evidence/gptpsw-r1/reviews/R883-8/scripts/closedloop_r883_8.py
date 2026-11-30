#!/usr/bin/env python3
"""closedloop_r883_8.py - reviewer probe: the gPTP closed loop's own campaign at the head, plus the reviewer's plants.

Usage: VERILATOR=/path/to/verilator python3 -I closedloop_r883_8.py TREE SCRATCH [JOBS]
  TREE     a git checkout of the head under review (tb/verilator/gptp_sw is imported and run)
  SCRATCH  a directory for the planted copies and their builds
  JOBS     parallel arms (default 8)
Runs tb/verilator/gptp_sw/gptp_sw_mutants.py's main(): the unplanted loop must pass every run, then every row of its
MUTANTS, with the reviewer's rows below appended, must fail its run on its words. Exit status is the campaign's.
"""
import sys
from pathlib import Path

if len(sys.argv) not in (3, 4):
    sys.exit(__doc__)
TREE, SCRATCH = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
JOBS = sys.argv[3] if len(sys.argv) == 4 else '8'
BENCH = TREE / 'tb/verilator/gptp_sw'
if not (BENCH / 'gptp_sw_mutants.py').is_file():
    sys.exit(f'{TREE} holds no gptp_sw_mutants.py')
sys.path.insert(0, str(BENCH))
import gptp_sw_mutants as campaign  # noqa: E402

LAST = "if (l->rx[ch].fn != NULL && stated(l, ch) && ch + 1u != l->drain_ch && ch + 1u != l->first_ch) {"
campaign.MUTANTS += (
    # the image's stated channel (gptp, the contract's last) never served as tier 1's last
    ("own-stated-top-channel-skipped", "loop/ctrl_loop.c", LAST,
     LAST.replace("stated(l, ch) &&", "stated(l, ch) && ch + 1u < MBX_N_CH &&"), "slave", "SLAVE"),
    # THE ADMISSION's stated channel put back in the rotation of an image with gPTP
    ("own-stated-none", "loop/ctrl_loop.c", "\treturn l->rx[ch].cost_us != 0u;\n", "\treturn false;\n", "slave",
     "SLAVE"),
)
sys.argv = [sys.argv[0], '--build-dir', str(SCRATCH), '--jobs', JOBS]
sys.exit(campaign.main())
