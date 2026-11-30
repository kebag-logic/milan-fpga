#!/usr/bin/env bash
# RULING-1015 manager evidence for tsn-c-stack at its new head, on a fresh clone only.
# Usage: evidence.sh HEAD SCRATCH_ROOT OUT_DIR
#   A. R979-8's plant_probe.py, all plants, 60 s: K01-K14 CAUGHT; J1, J4, J3 give 1, 4, 3.
#   B. RULING-1015's plant_probe_tree.py, plants M, L, U: M1-M4 and L1-L3 CAUGHT (7), U1-U4 SURVIVED (4).
#   C. grep play_sink_event fuzz/: nothing.
#   D. 12 concurrent 30 s jobs on one FUZZ_WORK: all 0.
#   E. the importer's self-test: 0.
set -uo pipefail
head=$1 root=$2 out=$3
M=$MANAGEMENT/2026-09-23
co=$root/checkout tree=$root/tree
git clone -q $LANES/tsnfuzz/tsn-c-stack "$co" && git -C "$co" checkout -q --detach "$head"
mkdir -p "$tree" && git -C "$co" archive HEAD | tar -x -C "$tree"
echo "head $(git -C "$co" rev-parse HEAD)" > "$out/head.txt"
mkdir -p "$root/A" "$root/B"
python3 -I "$M/tsnfuzz-r979-8/scripts/plant_probe.py" "$co" "$root/A" 60 > "$out/A-plant-probe.txt" 2>&1
python3 -I "$M/tsnfuzz-a879/ruling-1015-probes/plant_probe_tree.py" "$M/tsnfuzz-r979-8/scripts" "$tree" "$root/B" 60 M L U > "$out/B-plant-probe-tree.txt" 2>&1
{ echo "== C. grep -rn play_sink_event fuzz/"; grep -rn play_sink_event "$co/fuzz/" || echo "(nothing)"; } > "$out/C-rename.txt"
{ echo "== D. 12 concurrent 30 s jobs on one FUZZ_WORK (all 0)"
  w=$root/D; pids=(); i=0
  for s in 1 2 3; do for h in adp acmp acmp_adp maap; do i=$((i+1)); (rc=0; FUZZ_WORK=$w "$co/fuzz/run_job.sh" $h $((300+i)) 30 >/dev/null 2>&1 || rc=$?; echo "$h seed $((300+i)): $rc") & pids+=($!); done; done
  wait "${pids[@]}"; } > "$out/D-smoke.txt" 2>&1
{ rc=0; python3 "$co/fuzz/import_pcap.py" --self-test > "$root/st.out" 2>&1 || rc=$?; echo "== E. importer self-test: exit $rc; $(tail -1 "$root/st.out")"; } > "$out/E-importer.txt"
sed -i "s#$root#SCRATCH#g" "$out"/*.txt
echo done > "$out/DONE"
