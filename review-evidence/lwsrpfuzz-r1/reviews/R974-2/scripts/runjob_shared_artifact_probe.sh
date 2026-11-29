#!/usr/bin/env bash
# Two run_job.sh jobs, both stopped by SIGTERM with no finding of their own.
# In the probe case a file named like a crash artifact appears in the shared
# FUZZ_WORK/artifacts/BUILD-HARNESS directory while the job runs, as a
# concurrent job of the same option set and harness would write it.
# Expected for a correct classifier: both exit 3. Usage: SCRIPT CHECKOUT FUZZ_WORK
set -uo pipefail
cd "$1"; export FUZZ_WORK=$2; mkdir -p "$FUZZ_WORK"
probe() { h=$1 seed=$2 plant=$3
  fuzz/run_job.sh "$h" "$seed" 120 default >"$FUZZ_WORK/race-$h.out" 2>&1 & jp=$!
  for _ in $(seq 1 600); do grep -q INITED "$FUZZ_WORK/logs/default-$h-$seed.log" 2>/dev/null && break; sleep 0.5; done
  [[ $plant == yes ]] && printf x >"$FUZZ_WORK/artifacts/default-$h/crash-written-by-a-concurrent-job"
  sleep 1; pkill -TERM -f "fuzz_$h -seed=$seed "; wait $jp; rc=$?
  echo "$h plant=$plant run_job rc=$rc; sanitizer or invariant reports in its log: $(grep -c -E 'ERROR: |invariant broken' "$FUZZ_WORK/logs/default-$h-$seed.log")"
  sed "s#$FUZZ_WORK#\$FUZZ_WORK#g" "$FUZZ_WORK/race-$h.out"
  rm -f "$FUZZ_WORK/artifacts/default-$h/crash-written-by-a-concurrent-job"; }
probe mmrp 31 no; probe mvrp 32 yes
