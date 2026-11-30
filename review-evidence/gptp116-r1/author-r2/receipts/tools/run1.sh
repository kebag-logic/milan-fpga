#!/usr/bin/env bash
# run1.sh <tag> <seed> <repo-dir>: one fuzz_ptp seed exactly as filler-job-tsnfuzz.sh runs it.
# A copy of the triage's job replica, $VALIDATION_STORAGE/ptptriage2/run1.sh. Two changes only: the
# scratch root S is this lane's own, so nothing is written under the triage's directory, and the repo
# argument is required. The copy, the cmp, the environment and the fuzz_ptp command line are unchanged.
set -euo pipefail
TAG=$1 SEED=$2 REPO=$3
PREP=$VALIDATION_STORAGE/filler/prep
S=$VALIDATION_STORAGE/gptp116-a881-scratch/seeds/$TAG
WORK=$S/tree/tb/verilator/tsn_fuzz
mkdir -p "$WORK"
cp "$REPO"/tb/verilator/tsn_fuzz/*.py "$WORK"/
cp "$REPO"/tb/verilator/tsn_fuzz/gptp_ucode.hex "$WORK"/
cmp "$REPO"/tb/verilator/tsn_fuzz/gptp_ucode.hex "$WORK"/gptp_ucode.hex
cd "$WORK"
export TSN_GEN_ROOT=$PREP/tsn-gen TMPDIR=$S
rc=0
nice -n 19 python3 -B fuzz_ptp.py --seed "$SEED" --dut "$REPO/tb/verilator/tsn_fuzz/obj_ptp/Vptp_cosim" > "$S/log" 2>&1 || rc=$?
echo "$rc" > "$S/rc"
find "$S/tree/hdl" -name TEST_RESULTS.md -exec cp {} "$S/TEST_RESULTS.md" \;
