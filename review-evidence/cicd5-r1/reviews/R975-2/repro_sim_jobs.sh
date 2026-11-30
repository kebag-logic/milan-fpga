#!/usr/bin/env bash
# Reviewer reproduction: the docs-gates-4 job environment sets SIM_JOBS (its "Set CPU-derived job budgets"
# step writes SIM_JOBS=min(nproc,4) to GITHUB_ENV); the milan_dp runner tests inherit it.
# Usage: repro_sim_jobs.sh <checkout> <output-dir>
# Runs test_sim_pool.py and one recipe control with SIM_JOBS=4 (the hosted value) and with it unset.
set -euo pipefail
if [ "$#" -ne 2 ]; then echo "usage: repro_sim_jobs.sh CHECKOUT OUTPUT_DIR" >&2; exit 2; fi
tests="$1/tb/verilator/milan_dp"
out="$2"
mkdir -p "$out"
# run NAME BOUND [SIM_JOBS value or "unset"] ARGS...: one test run, its log and its exit status.
run() {
  local name="$1" bound="$2" jobs="$3"; shift 3
  (
    if [ "$jobs" = unset ]; then unset SIM_JOBS; else export SIM_JOBS="$jobs"; fi
    rc=0; timeout "$bound" python3 "$@" > "$out/$name.log" 2>&1 || rc=$?
    echo "$rc" > "$out/$name.rc"
  ) &
}
run arms_SIM_JOBS4 600 4 "$tests/test_sim_pool.py"
run control_SIM_JOBS4 300 4 "$tests/test_sim_pool_backpressure.py" --control make-copy-normal-drain
run control_unset 300 unset "$tests/test_sim_pool_backpressure.py" --control make-copy-normal-drain
wait
for rc in "$out"/*.rc; do echo "$(basename "$rc" .rc) rc=$(cat "$rc")"; done
