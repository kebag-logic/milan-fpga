#!/usr/bin/env bash
# zerogap_run.sh <patched-engine-dir>: rebuild the patched harness with the suite's verilator line, run +zerogap.
set -euo pipefail
cd "$1"
eval "$(make -n run 2>/dev/null | grep '^verilator' | head -1)"
./obj_dir/Vengine_sim +zerogap > zerogap.log 2>&1
