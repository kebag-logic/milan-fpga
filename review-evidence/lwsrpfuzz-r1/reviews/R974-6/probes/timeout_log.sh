#!/usr/bin/env bash
# Claim under test (doc/fuzzing.md, Stops, C7): under timeout the command
# exits 124 "and the job log still records the interruption".
# Case A: timeout fires during setup (fresh FUZZ_WORK, build still running).
# Case B: timeout fires while libFuzzer runs (prebuilt FUZZ_WORK).
# Usage: timeout_log.sh CHECKOUT SCRATCH PREBUILT_WORK
set -uo pipefail
checkout=$1 scratch=$2 prebuilt=$3
fresh=$scratch/fresh-timeout; rm -rf "$fresh"
rc=0; FUZZ_WORK=$fresh timeout 4 "$checkout/fuzz/run_job.sh" mrpdu 11 30 default 2>"$scratch/A.err" || rc=$?
sleep 2
echo "A (setup): exit $rc; stderr: $(sed "s#$checkout#CHECKOUT#g" "$scratch/A.err")"
echo "A logs: $(ls "$fresh/logs" 2>/dev/null | tr '\n' ' ')[end]"
for f in "$fresh"/logs/*; do echo "A log $f lines: $(wc -l <"$f")"; done
echo "A processes left: $(pgrep -f "$fresh" | tr '\n' ' ')[end]"
rc=0; FUZZ_WORK=$prebuilt timeout 8 "$checkout/fuzz/run_job.sh" mrpdu 12 30 default 2>"$scratch/B.err" || rc=$?
echo "B (fuzzing): exit $rc; stderr: $(sed -e "s#$checkout#CHECKOUT#g" -e "s#$prebuilt#WORK#g" "$scratch/B.err")"
echo "B log interruption lines: $(grep -c 'interrupted' "$prebuilt/logs/default-mrpdu-12.log")"
