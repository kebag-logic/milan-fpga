#!/bin/sh
# Build one probe copy of the engine harness.
# Usage: probe_build.sh <exported-tree> <probe-copy> <log>
# Copies the tree, applies r982_probe_patch.py to its sim_main.cpp, and builds
# it with the suite's own Verilator line (taken from `make -n run`), the pinned
# Verilator 5.050 and --public-flat-rw. Nothing outside <probe-copy> is written.
set -eu
src=$1; dst=$2
log=$(cd "$(dirname "$3")" && pwd)/$(basename "$3")
here=$(cd "$(dirname "$0")" && pwd)
export CCACHE_DIR=${CCACHE_DIR:-$here/../scratch/ccache}
rm -rf "$dst"; cp -a "$src" "$dst"
rm -rf "$dst/tb/verilator/engine/obj_dir" "$dst/tb/verilator/engine/seedrun" \
       "$dst/tb/verilator/engine/syncseedrun" "$dst/tb/verilator/engine/p1run"
python3 "$here/r982_probe_patch.py" "$dst/tb/verilator/engine/sim_main.cpp" > "$log" 2>&1
cd "$dst/tb/verilator/engine"
line=$(make -n run VERILATOR="$here/verilator_j.sh" 2>/dev/null | grep 'verilator_j.sh' | head -1)
echo "$line" >> "$log"
R982_VEXTRA=--public-flat-rw R982_VJOBS=8 sh -c "$line" >> "$log" 2>&1
