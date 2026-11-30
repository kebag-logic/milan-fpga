#!/usr/bin/env bash
# Time test_sim_pool.py and each backpressure control in its own process, as run_sim_pool_tests.sh runs them.
#   time_controls.sh <lane> <out>   ->  <out>: one "name seconds rc" line per run, then the host's load average.
set -euo pipefail
lane="$1"; out="$2"; tests="$lane/tb/verilator/milan_dp"
: > "$out"
start=$(date +%s.%N); rc=0; python3 "$tests/test_sim_pool.py" > /dev/null 2>&1 || rc=$?
echo "test_sim_pool.py $(echo "$(date +%s.%N) - $start" | bc) $rc" >> "$out"
for control in $(python3 "$tests/test_sim_pool_backpressure.py" --list); do
  start=$(date +%s.%N); rc=0; python3 "$tests/test_sim_pool_backpressure.py" --control "$control" > /dev/null 2>&1 || rc=$?
  echo "$control $(echo "$(date +%s.%N) - $start" | bc) $rc" >> "$out"
done
echo "load $(cut -d' ' -f1-3 /proc/loadavg) on $(nproc) CPUs" >> "$out"
