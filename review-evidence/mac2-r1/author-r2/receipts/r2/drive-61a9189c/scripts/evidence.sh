#!/usr/bin/env bash
# evidence.sh - every round-2 measurement at the lane's frozen head (scratch tooling, not in the repository), at most
# 8 jobs at once, the unit at CPUWeight 20:
#   phase 1 (2 jobs): the identity proof (ident3.sh), alone, since its builder rewrites the tree's generated
#                     files (same bytes, but not atomically) that every other step reads;
#   phase 2 (5 jobs): the 2if SoC export (soc2if.sh), the static gates (gates.sh), and three bench builds: the
#                     unit bench (make build) and the product bench at one and two interfaces (make dp);
#   phase 3 (7 jobs): the unit bench's three runs in one process, and slave, master, flood on each product build;
#   phase 4 (8 jobs): the product bench's defect campaign (dp_mutants.py, 4) and the suite's (gptp_sw_mutants.py, 4).
# Outputs under $T/ev/; each step's exit in $T/ev/queue.out. Refuses a dirty tree or a moved head.
set -uo pipefail
T=$VALIDATION_STORAGE/mac2; S=$T/scripts; L=$LANES/962-mac2; E=$T/ev
B=$L/tb/verilator/gptp_sw
HEAD=$(git -C "$L" rev-parse HEAD)
[ -z "$(git -C "$L" status --porcelain)" ] || { echo "evidence: the tree is dirty" >&2; exit 2; }
[ ! -e "$E" ] || { echo "evidence: $E exists; refusing" >&2; exit 2; }
mkdir -p "$E"
export PATH=$VALIDATION_TOOLS/pinned-verilator-5.050:$PATH
VL=$S/verilator-j1
q() { echo "$* $(date -Iseconds)" >> "$E/queue.out"; }
step() {   # name, then the command; its output in $E/<name>.log
  local name=$1; shift
  ( nice -n 10 "$@" > "$E/$name.log" 2>&1; q "$name exit $?" ) &
}
q "head $HEAD"
# ---- phase 1
step ident3 bash "$S/ident3.sh"
wait
q "phase 1 done"
# ---- phase 2
step soc2if bash "$S/soc2if.sh" "$E/soc2if"
step gates bash "$S/gates.sh" "$E/gates" 83dbf50ffd85ec357645e6d6291b97d26b6ebeb5
cd "$B"
step build_unit make -s VERILATOR="$VL" MDIR="$E/unit" build
step build_dp1 make -s VERILATOR="$VL" DP_IF=1 MDIR="$E/dp1/fw_obj" DPMDIR="$E/dp1" dp
step build_dp2 make -s VERILATOR="$VL" DP_IF=2 MDIR="$E/dp2/fw_obj" DPMDIR="$E/dp2" dp
wait
q "phase 2 done"
# ---- phase 3
step run_unit "$E/unit/Vtb_gptp_sw"
for b in dp1 dp2; do for r in slave master flood; do
  step "run_${b}_$r" /usr/bin/time -v "$E/$b/Vtb_gptp_sw" "$r"
done; done
wait
q "phase 3 done"
# ---- phase 4
export VERILATOR=$VL
step dp_mutants python3 -B dp_mutants.py --build-dir "$E/dpm" --jobs 4
step gptp_sw_mutants python3 -B gptp_sw_mutants.py --build-dir "$E/swm" --jobs 4
wait
[ "$(git -C "$L" rev-parse HEAD)" = "$HEAD" ] && [ -z "$(git -C "$L" status --porcelain)" ] \
  && q "head unchanged, tree clean" || q "HEAD MOVED OR TREE DIRTY"
q "ALL DONE"
