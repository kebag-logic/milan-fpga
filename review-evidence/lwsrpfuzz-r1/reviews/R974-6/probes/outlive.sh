#!/usr/bin/env bash
# C4 ("send SIGTERM to the job script ... no build, seeding or libFuzzer
# process outlives the job"): stop a job with SIGTERM while its setup step
# is compiling, and list the setup step's process group at the instant the
# script has exited, then 1 s later. Runs on an extracted copy of the head.
# Usage: outlive.sh COPY SCRATCH TRIES
set -uo pipefail
copy=$1 scratch=$2 tries=$3
work=$scratch/outlive; rm -rf "$work"; mkdir -p "$work"
FUZZ_WORK=$work "$copy/fuzz/run_job.sh" mrpdu 51 1 default >/dev/null 2>&1   # first build
for i in $(seq 1 "$tries"); do
  touch "$copy/src/core/mrp_mad.c" "$copy/src/core/mrp_pdu.c" "$copy/src/modules/msrp.c"
  FUZZ_WORK=$work "$copy/fuzz/run_job.sh" mrpdu 52 1 default >/dev/null 2>"$scratch/O.err" & job=$!
  until pgrep -x -f '.*clang.*-c .*' >/dev/null 2>&1 || ! kill -0 "$job" 2>/dev/null; do :; done
  pg=$(pgrep -P "$job" | head -1)
  kill -TERM "$job"; rc=0; wait "$job" || rc=$?
  now=$(pgrep -g "${pg:-0}" 2>/dev/null | wc -l)
  sleep 1
  later=$(pgrep -g "${pg:-0}" 2>/dev/null | wc -l)
  echo "try $i: job exit $rc; setup group $pg members at script exit: $now; 1 s later: $later"
done
