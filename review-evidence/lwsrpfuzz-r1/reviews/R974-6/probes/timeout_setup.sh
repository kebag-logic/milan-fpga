#!/usr/bin/env bash
# C7 during setup: hold FUZZ_WORK's build lock from outside, so the job is
# still in its setup step (the lock wait) when timeout sends SIGTERM.
# Usage: timeout_setup.sh CHECKOUT PREBUILT_WORK SCRATCH
set -uo pipefail
checkout=$1 work=$2 scratch=$3
log=$work/logs/default-mrpdu-21.log; rm -f "$log"
flock "$work/build.lock" sleep 8 & holder=$!
sleep 0.5
rc=0; FUZZ_WORK=$work timeout 3 "$checkout/fuzz/run_job.sh" mrpdu 21 30 default 2>"$scratch/S.err" || rc=$?
echo "setup-time timeout: exit $rc; stderr: $(sed -e "s#$checkout#CHECKOUT#g" "$scratch/S.err")"
if [[ -f $log ]]; then echo "job log exists, interruption lines: $(grep -c interrupted "$log")"; else echo "job log default-mrpdu-21.log: absent (no record of the interruption)"; fi
wait "$holder"
