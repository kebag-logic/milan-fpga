#!/usr/bin/env bash
# R976-2 probe: does a bounded milan_dp runner control leave its runner or legs running (#720)?
#
# Usage: probe_720_bound_cleanup.sh CHECKOUT
#
# It plants a hung leg in the recipe control make-copy-normal-drain: the third leg becomes
# `sleep 600`, which no hold of the test releases, so it outlives a test that dies at once.
# It then runs that control exactly as scripts/run_sim_pool_tests.sh does, but under a 20 s
# bound, and lists every process still running from the control's fixture directory.
# It runs twice: with the head's end_on_sigterm() call, and with that call removed from the
# control's main. The second run is the counter-probe: it must show survivors, or the probe
# proves nothing. The checkout's bytes are restored on exit.
#
# Output: one block per variant: timeout's status, then the survivors (none expected at the head).
set -euo pipefail
if [ "$#" -ne 1 ]; then
  echo "usage: probe_720_bound_cleanup.sh CHECKOUT" >&2
  exit 2
fi
checkout="$(cd "$1" && pwd)"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
test_file="tb/verilator/milan_dp/test_sim_pool_backpressure.py"
restore() { git -C "$checkout" checkout -q -- "$test_file"; }
trap restore EXIT
export PYTHONDONTWRITEBYTECODE=1

# survivors: every process whose working directory is a backpressure fixture directory.
survivors() {
  local pid cwd
  for pid in /proc/[0-9]*; do
    cwd="$(readlink "$pid/cwd" 2>/dev/null || true)"
    case "$cwd" in
      *sim-pool-backpressure-*)
        echo "  SURVIVOR pid ${pid#/proc/} cmd $(tr '\0' ' ' <"$pid/cmdline" | cut -c1-100)"
        ;;
    esac
  done
}

run_variant() {
  local label="$1" status=0 left
  echo "== $label"
  timeout 20 python3 "$checkout/$test_file" --control make-copy-normal-drain || status=$?
  echo "timeout status: $status (124 = the bound was reached)"
  left="$(survivors)"
  if [ -n "$left" ]; then
    echo "$left"
    # End what the variant left, so the next variant starts clean.
    echo "$left" | awk '{print $3}' | xargs -r kill -KILL 2>/dev/null || true
  else
    echo "  no survivor"
  fi
}

python3 -I "$here/probe_720_plant.py" "$checkout/$test_file" hung-leg
run_variant "head, with the planted hung leg (end_on_sigterm in place)"

python3 -I "$here/probe_720_plant.py" "$checkout/$test_file" no-sigterm-cleanup
run_variant "counter-probe: the same hung leg with end_on_sigterm() removed from main"
