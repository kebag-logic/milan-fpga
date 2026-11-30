#!/bin/sh
# Run the engine mutation arm of one exported tree with the pinned Verilator.
# Usage: mutation_arm.sh <tree> <log> <rcfile> <jobs> <shim-dir>
# <shim-dir> holds a `verilator` that execs verilator_j.sh; each mutant then
# builds with one compile job, so <jobs> is the whole parallel width.
tree=$1; log=$2; rc=$3; jobs=$4; shim=$5
here=$(cd "$(dirname "$0")" && pwd)
export CCACHE_DIR=${CCACHE_DIR:-$here/../scratch/ccache}
export R982_VJOBS=1 PATH="$shim:$PATH" TMPDIR="$here/../scratch/tmp"
mkdir -p "$TMPDIR"
cd "$tree/tb/verilator/engine" || exit 9
{ date -u +'start %FT%TZ'; verilator --version; python3 mutants.py --jobs "$jobs"; r=$?; date -u +'end %FT%TZ'; } > "$log" 2>&1
echo "$r" > "$rc"
