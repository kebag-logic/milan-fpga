#!/usr/bin/env bash
#
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# Run the milan_dp leg runner's tests, each under its own time bound (#720).
#
#   scripts/run_sim_pool_tests.sh
#
# WHAT IT RUNS. tb/verilator/milan_dp/test_sim_pool.py once: its arms hold
# sim_pool.py on real processes and hold the Makefile's run recipe to the
# leg inventory the test writes out, so a recipe that gains, loses or
# reorders a leg fails its Makefile arm by name. Then each control of
# test_sim_pool_backpressure.py in a process of its own: cancellation and
# draining while the stdout consumer stays blocked, directly and through
# the actual Makefile.
#
# WHY A BOUND. A control that never ends would hold the job to its limit
# and name nothing; before #720 the recipe controls did exactly that. The
# bound is a guard on a hang, never a verdict: the tests decide from
# process events and their own records, not from host time, and a run that
# reaches the bound fails as NO VERDICT, naming what it was running. Each
# bound is several times the slowest run measured on a host loaded past its
# CPU count; docs/testing/CI_WORKFLOWS.md records the figures.
#
# A run that reaches its bound gets SIGTERM, which each test turns into its
# own cleanup: the runner it started, and every leg in a session of its own,
# is ended and reaped before the test exits (sim_pool_fixture.end_on_sigterm).
# A run still alive GRACE seconds later is killed, so the bound does not rest
# on that cleanup. Each test starts its runners and makes without the caller's
# SIM_JOBS: a CI job sets it for its own pools, and the recipe refuses it.
#
# Input: no argument; any argument is refused with a usage line, exit 2. It
# runs from the repository it sits in. Output: the tests' own [PASS]/[FAIL]
# lines, then one verdict line. Exit 0 when every arm and control passed,
# 1 otherwise.

set -euo pipefail

if [ "$#" -ne 0 ]; then
  echo "usage: scripts/run_sim_pool_tests.sh   (it takes no argument)" >&2
  exit 2
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TESTS="$ROOT/tb/verilator/milan_dp"
ARMS_BOUND=1800
CONTROL_BOUND=300
GRACE=30

failed=0

# record NAME STATUS BOUND: count a failed run, and name one that reached its
# BOUND (timeout's status 124, or 137 when the GRACE kill ended it). The tests
# print their own [FAIL] lines.
record() {
  local name="$1" status="$2" bound="$3"
  if [ "$status" -eq 124 ] || [ "$status" -eq 137 ]; then
    echo "[FAIL] $name: NO VERDICT (status $status, time bound $bound s)"
  fi
  failed=$((failed + 1))
}

timeout -k "$GRACE" "$ARMS_BOUND" python3 "$TESTS/test_sim_pool.py" ||
  record test_sim_pool.py "$?" "$ARMS_BOUND"
if ! listing="$(timeout -k "$GRACE" "$CONTROL_BOUND" python3 "$TESTS/test_sim_pool_backpressure.py" --list)"; then
  echo "[FAIL] backpressure control listing failed"
  exit 1
fi
mapfile -t controls <<< "$listing"
if [ "${#controls[@]}" -ne 28 ]; then
  echo "[FAIL] expected 28 backpressure controls, got ${#controls[@]}"
  exit 1
fi
seen=()
for control in "${controls[@]}"; do
  [ -n "$control" ] || { echo "[FAIL] empty backpressure control name"; exit 1; }
  for previous in "${seen[@]}"; do
    [ "$control" != "$previous" ] || { echo "[FAIL] duplicate backpressure control: $control"; exit 1; }
  done
  seen+=("$control")
done
for control in "${controls[@]}"; do
  timeout -k "$GRACE" "$CONTROL_BOUND" python3 "$TESTS/test_sim_pool_backpressure.py" --control "$control" ||
    record "$control" "$?" "$CONTROL_BOUND"
done

if [ "$failed" -ne 0 ]; then
  echo "sim_pool runner tests: $failed of $((${#controls[@]} + 1)) runs FAILED"
  exit 1
fi
echo "sim_pool runner tests: PASS (test_sim_pool.py and ${#controls[@]} backpressure controls)"
