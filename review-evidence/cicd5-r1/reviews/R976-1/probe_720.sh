#!/usr/bin/env bash
# Probe issue #720's gate: plant defects in a disposable checkout and record what
# the milan_dp runner tests and their driver report.
#
#   probe_720.sh CHECKOUT RECEIPT_DIR
#
# Input: a disposable checkout at the reviewed head (modified and restored after
# each plant) and a receipt directory. Output: one log per plant and summary lines
# "<plant> rc=<N> seconds=<S>" on stdout. Exit 0 when the probes ran; the verdicts
# are the rc values and the named lines in each log.
#
# Plants:
#   inventory-drop     one leg removed from the Makefile's ORDINARY_CASES
#   inventory-reorder  two legs of ORDINARY_CASES swapped
#   clock-recipe       the Makefile's CLOCK_RECIPE path fix reverted (the parse stop)
#   clock-recipe-old-wait  as above, with the test's runner-exit wait removed too:
#                      the hang as it was, held to a 20 s bound by the driver
#   bound              both driver bounds set to 1 s
set -euo pipefail
if [ "$#" -ne 2 ]; then
  echo "usage: probe_720.sh CHECKOUT RECEIPT_DIR" >&2
  exit 2
fi
checkout="$1" receipts="$2"
mkdir -p "$receipts"
cd "$checkout"
export PYTHONDONTWRITEBYTECODE=1
makefile=tb/verilator/milan_dp/Makefile
tests=tb/verilator/milan_dp
driver=scripts/run_sim_pool_tests.sh

# attempt NAME COMMAND...: run on the planted tree, record log, status and time, restore the tree.
attempt() {
  local name="$1" status=0 start=$SECONDS
  shift
  "$@" > "$receipts/$name.log" 2>&1 || status=$?
  git diff >> "$receipts/$name.log"
  echo "$name rc=$status seconds=$((SECONDS - start))"
  git checkout -q -- .
}

sed -i 's/^\(ORDINARY_CASES = .*\) maprec4 split bootsa$/\1 maprec4 bootsa/' "$makefile"
attempt 720-inventory-drop "$driver"

sed -i 's/^\(ORDINARY_CASES = base\) notify crflic /\1 crflic notify /' "$makefile"
attempt 720-inventory-reorder timeout 1800 python3 "$tests/test_sim_pool.py"

sed -i 's|^CLOCK_RECIPE = $(CURDIR)/\.\./|CLOCK_RECIPE = ../|' "$makefile"
attempt 720-clock-recipe timeout 300 python3 "$tests/test_sim_pool_backpressure.py" --control make-copy-normal-drain

sed -i 's|^CLOCK_RECIPE = $(CURDIR)/\.\./|CLOCK_RECIPE = ../|' "$makefile"
sed -i '/^        self.wait_for_announcement()$/d' "$tests/test_sim_pool.py"
sed -i 's/^CONTROL_BOUND=300$/CONTROL_BOUND=20/' "$driver"
attempt 720-clock-recipe-old-wait timeout 20 python3 "$tests/test_sim_pool_backpressure.py" --control make-copy-normal-drain

sed -i 's/^ARMS_BOUND=1800$/ARMS_BOUND=1/; s/^CONTROL_BOUND=300$/CONTROL_BOUND=1/' "$driver"
attempt 720-bound "$driver"
echo "tracked changes left: $(git status --short | wc -l)"
