#!/usr/bin/env bash
# plain_run.sh <engine-dir> <log> [plusargs...]: build the (patched) harness with the suite's own
# verilator line from `make -n run` and run it once from <engine-dir>, output in <log>.
set -euo pipefail
cd "$1"; log=$2; shift 2
eval "$(make -n run 2>/dev/null | grep '^verilator' | head -1)"
./obj_dir/Vengine_sim "$@" > "$log" 2>&1
