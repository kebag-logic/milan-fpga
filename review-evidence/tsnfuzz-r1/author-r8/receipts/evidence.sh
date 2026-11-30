#!/usr/bin/env bash
# RULING-0920 manager evidence for one repository at its new head.
# Usage: evidence.sh tsn|lw SCRATCH_ROOT OUT_FILE
# Runs only on a fresh clone at SCRATCH_ROOT/checkout; never in the author tree.
set -uo pipefail
kind=$1 root=$2 out=$3
M=${MGMT:?set MGMT to the management directory}
P=$M/tsnfuzz-a879/ruling-0920-probes
R3=${R3:?set R3 to the R973-7 packet scripts directory}
co=$root/checkout
if [[ $kind == tsn ]]; then h=adp hs="adp acmp acmp_adp maap" v=; else h=mrpdu hs="mrpdu msrp mvrp mmrp" v=default; fi
exec >"$out" 2>&1
echo "== repository $(basename "$(git -C "$co" rev-parse --show-toplevel)") at $(git -C "$co" rev-parse HEAD)"
echo "== A. status probe (RULING-0920): E1-E7 3, S1-S7 1 1 1 4 1 1 1, S8 S9 3, S10 5, S11 0, K0 0, K2 2, K5 K5s 5"
mkdir -p "$root/A"; bash "$P/probe_status.sh" "$co" "$root/A" $h $v | sed "s#$root#SCRATCH#g"
if [[ $kind == tsn ]]; then
  echo "== B. R973-7 probe_exit_status.sh (E1-E3 3, S1 5, S2 0)"
  mkdir -p "$root/B"; bash "$R3/probe_exit_status.sh" "$co" "$root/A/warm" "$root/B" | sed "s#$root#SCRATCH#g"
  echo "== C. R973-7 probe_setup_stops.sh cache 4 (every restart 0)"
  mkdir -p "$root/C"; bash "$R3/probe_setup_stops.sh" "$co" "$root/C" cache 4 | sed "s#$root#SCRATCH#g"
fi
echo "== D. smoke: 12 concurrent 30 s jobs on one FUZZ_WORK (all 0)"
w=$root/D; pids=(); i=0
for s in 1 2 3; do for hh in $hs; do i=$((i+1)); (rc=0; FUZZ_WORK=$w "$co/fuzz/run_job.sh" $hh $((200+i)) 30 $v >/dev/null 2>&1 || rc=$?; echo "$hh seed $((200+i)): $rc") & pids+=($!); done; done
wait "${pids[@]}"
if [[ $kind == tsn ]]; then
  echo "== E. importer self-test"
  rc=0; python3 "$co/fuzz/import_pcap.py" --self-test >"$root/st.out" 2>&1 || rc=$?; echo "self-test: exit $rc; $(tail -1 "$root/st.out")"
else
  echo "== E. doc tools"
  cd "$co"
  for c in "check_sentences.py" "check_references.py" "check_references.py --self-test" "check_links.py"; do rc=0; python3 doc/tools/$c >/dev/null 2>"$root/doc.err" || rc=$?; echo "$c: rc $rc $( ((rc)) && tail -2 "$root/doc.err" | tr '\n' ' ')"; done
fi
echo "== done"
