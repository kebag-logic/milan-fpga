#!/usr/bin/env bash
# phase4.sh - rerun evidence.sh's phase 4 only (its run was cut by a park after phase 3), same head check.
set -uo pipefail
T=$VALIDATION_STORAGE/mac2; S=$T/scripts; L=$LANES/962-mac2; E=$T/ev
B=$L/tb/verilator/gptp_sw
HEAD=$(git -C "$L" rev-parse HEAD)
[ -z "$(git -C "$L" status --porcelain)" ] || { echo "phase4: the tree is dirty" >&2; exit 2; }
grep -q "^head $HEAD" "$E/queue.out" || { echo "phase4: head moved since phases 1-3" >&2; exit 2; }
export PATH=$VALIDATION_TOOLS/pinned-verilator-5.050:$PATH
VL=$S/verilator-j1
q() { echo "$* $(date -Iseconds)" >> "$E/queue.out"; }
step() { local name=$1; shift; ( nice -n 10 "$@" > "$E/$name.log" 2>&1; q "$name exit $?" ) & }
q "phase 4 rerun (cut by the 11:1x park) head $HEAD"
cd "$B"
export VERILATOR=$VL
step dp_mutants python3 -B dp_mutants.py --build-dir "$E/dpm" --jobs 4
step gptp_sw_mutants python3 -B gptp_sw_mutants.py --build-dir "$E/swm" --jobs 4
wait
[ "$(git -C "$L" rev-parse HEAD)" = "$HEAD" ] && [ -z "$(git -C "$L" status --porcelain)" ] \
  && q "head unchanged, tree clean" || q "HEAD MOVED OR TREE DIRTY"
q "ALL DONE"
