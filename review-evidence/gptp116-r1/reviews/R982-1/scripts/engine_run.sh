#!/bin/sh
# Build the engine suite of one exported tree and run its four passes.
# Usage: engine_run.sh <tree> <log> <rcfile>   (make -j4: one job per pass)
# The compiler cache is private to the review scratch area (CCACHE_DIR).
tree=$1; log=$2; rc=$3
here=$(cd "$(dirname "$0")" && pwd)
export CCACHE_DIR=${CCACHE_DIR:-$here/../scratch/ccache}
make -C "$tree/tb/verilator/engine" -j4 run VERILATOR="$here/verilator_j.sh" > "$log" 2>&1
echo $? > "$rc"
