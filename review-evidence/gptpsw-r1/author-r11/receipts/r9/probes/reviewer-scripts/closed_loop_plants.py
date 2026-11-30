#!/usr/bin/env python3
"""closed_loop_plants.py - the gPTP closed loop unplanted, then a few chosen plants, graded by the bench's own rule.

Purpose: check that the closed loop, built as an image with gPTP in firmware builds the loop, passes at the head and
sees the adapter's stated cost removed or put on another channel; and report (not grade) whether it sees the two
reviewer plants of THE ADMISSION's place that the port arm does not.

Inputs:  TREE     a checkout; its tb/verilator/gptp_sw/gptp_sw_mutants.py plants into copies and builds with make
         SCRATCH  an empty directory for the copies and builds
         VERILATOR (environment) the Verilator to build with
Output:  one line per arm: PASS/FAIL for the baseline, the bench's verdict line for a plant.
Run:     VERILATOR=/path/to/verilator python3 closed_loop_plants.py TREE SCRATCH
"""
import sys
from pathlib import Path

if len(sys.argv) != 3:
    sys.exit(__doc__)
TREE, SCRATCH = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path.insert(0, str(TREE / 'tb/verilator/gptp_sw'))
import gptp_sw_mutants as bench  # noqa: E402

STATES = '\tctrl_loop_set_rx_cost(l, MBX_CH_GPTP, GPTP_MBX_RECORD_US);\n'
COST_CHECK = "the adapter states a gptp record's cost to the loop"
PLANTS = (
    next(m for m in bench.MUTANTS if m[0] == 'attach-states-no-cost'),
    ('rv-cost-on-another-channel', 'gptp/gptp_mbx.c', STATES, STATES.replace('MBX_CH_GPTP', 'MBX_CH_ADP'), 'slave',
     COST_CHECK),
    ('rv-cost-not-the-constant', 'gptp/gptp_mbx.c', STATES, STATES.replace('GPTP_MBX_RECORD_US', '1u'), 'slave',
     COST_CHECK),
    ('rv-cap-not-given', 'loop/ctrl_loop.c', '\t\tl->rx_cap = due;\n', '', 'slave', 'SLAVE'),
    ('rv-open-after-rotation', 'loop/ctrl_loop.c', '\tif (open) {\n\t\tconst uint32_t cap = l->rx_cap;',
     '\t(void)open;\n\tif (l->rx_left == 0u) {\n\t\tconst uint32_t cap = l->rx_cap;', 'slave', 'SLAVE'),
)

name, ok, log = bench.one(SCRATCH, bench.BASELINE)
tail = [line for line in log.splitlines() if 'RESULT' in line or 'checks:' in line]
print(f"baseline (every run): {'PASS' if ok else 'FAIL'} {tail[-4:]}", flush=True)
for plant in PLANTS:
    name, ok, log = bench.one(SCRATCH, plant)
    print(f"{name}: {'caught' if ok else 'not caught'}: {log.splitlines()[0][:260] if log else ''}", flush=True)
