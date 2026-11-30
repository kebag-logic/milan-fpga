#!/usr/bin/env bash
# sweep_run.sh <patched-engine-dir> <order...>: build the patched harness with the suite's own
# verilator line (taken from `make -n run`) and run it once per order (asc, desc), one log each.
set -euo pipefail
cd "$1"; shift
make -s gptp_ucode.hex
git diff --quiet -- gptp_ucode.hex
eval "$(make -n run 2>/dev/null | grep '^verilator' | head -1)"
for order in "$@"; do
  ./obj_dir/Vengine_sim +sweep="$order" > "sweep-$order.log" 2>&1
done
