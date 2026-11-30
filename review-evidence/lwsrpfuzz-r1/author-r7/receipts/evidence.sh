#!/usr/bin/env bash
# RULING-0845 manager evidence for one repository at its new head.
# Usage: evidence.sh tsn|lw SCRATCH_ROOT OUT_FILE
# Works only on a fresh clone under SCRATCH_ROOT; never in the author tree.
set -uo pipefail
kind=$1 root=$2 out=$3
M=$MANAGEMENT/2026-09-23
P=$M/tsnfuzz-a879/ruling-0845-probes
R4=$REVIEWS/lwsrpfuzz-r974-6-packet/probes
R3=$REVIEWS/tsnfuzz-r973-6-packet/scripts
if [[ $kind == tsn ]]; then
  repo=tsn-c-stack h=adp hs="adp acmp acmp_adp maap" bd=build v= cmopts=
else
  repo=lwSRP h=mrpdu hs="mrpdu msrp mvrp mmrp" bd=build-default v=default cmopts="-DLWSRP_MILAN=OFF -DLWSRP_SCALE=OFF -DLWSRP_FUZZ_END_STATION=OFF"
fi
co=$root/checkout
exec >"$out" 2>&1
echo "== repository $repo at $(git -C "$co" rev-parse HEAD)"

echo "== A. SIGTERM the moment the first configure saved CMakeCache.txt, then restart (8 tries)"
bash "$P/term_gen.sh" "$co" "$root/A" 8 $h $bd $v

echo "== B. SIGKILL the configure right after CMakeCache.txt, then restart; case R (Makefile removed by hand)"
w=$root/B; mkdir -p "$w"; b=$w/$bd
cmake -S "$co/fuzz" -B "$b" -DCMAKE_C_COMPILER=clang $cmopts >/dev/null 2>&1 & c=$!
while [[ ! -f $b/CMakeCache.txt ]] && kill -0 "$c" 2>/dev/null; do :; done
kill -KILL "$c" 2>/dev/null; wait "$c" 2>/dev/null
echo "after SIGKILL: CMakeCache.txt $([[ -f $b/CMakeCache.txt ]] && echo present || echo absent), Makefile $([[ -f $b/Makefile ]] && echo present || echo absent), .configured $([[ -f $b/.configured ]] && echo present || echo absent)"
rc=0; FUZZ_WORK=$w "$co/fuzz/run_job.sh" $h 31 2 $v >/dev/null 2>"$w.K.err" || rc=$?; echo "restart: exit $rc"
rm -f "$b/Makefile"
rc=0; FUZZ_WORK=$w "$co/fuzz/run_job.sh" $h 32 2 $v >/dev/null 2>"$w.R.err" || rc=$?; echo "case R (not a job end, not a finding): restart exit $rc"

echo "== C. timeout during setup: T1 (fresh FUZZ_WORK, during the build) and the lock-wait case"
w=$root/C1; mkdir -p "$w"
rc=0; FUZZ_WORK=$w timeout 3 "$co/fuzz/run_job.sh" $h 2 60 $v 2>"$w.err" || rc=$?
echo "T1: exit $rc; stderr: $(sed "s#$root#SCRATCH#g" "$w.err" | tr '\n' ' '); log files: $(ls "$w/logs" 2>/dev/null | wc -l)"
w=$root/C2; mkdir -p "$w"; FUZZ_WORK=$w "$co/fuzz/run_job.sh" $h 20 2 $v >/dev/null 2>&1
flock "$w/build.lock" sleep 8 & holder=$!; sleep 0.5
rc=0; FUZZ_WORK=$w timeout 3 "$co/fuzz/run_job.sh" $h 21 30 $v 2>"$w.err" || rc=$?
echo "lock wait: exit $rc; stderr: $(sed "s#$root#SCRATCH#g" "$w.err" | tr '\n' ' ')"
wait "$holder"
rc=0; FUZZ_WORK=$w timeout 3 "$co/fuzz/run_job.sh" $h 22 30 $v 2>"$w.err2" || rc=$?
log=$(ls -t "$w/logs/"*22.log 2>/dev/null | head -1)
echo "while libFuzzer runs: exit $rc; log interruption lines: $(grep -ci interrupt "$log" 2>/dev/null)"

echo "== D. classification with a stand-in libFuzzer: crash -> 1, timeout -> 4"
w=$root/C2; f=$w/$bd/fuzz_$h; cp -p "$f" "$f.real"
for kindf in crash timeout; do
  printf '#!/usr/bin/env bash\nfor a; do case $a in -artifact_prefix=*) p=${a#-artifact_prefix=};; esac; done\necho x >"${p}%s-standin"\nexit 77\n' "$kindf" >"$f"
  chmod +x "$f"; touch -d '+1 hour' "$f"
  rc=0; FUZZ_WORK=$w "$co/fuzz/run_job.sh" $h $((40+${#kindf})) 2 $v >/dev/null 2>&1 || rc=$?
  echo "stand-in $kindf: exit $rc"
done
mv -f "$f.real" "$f"; touch "$f"

echo "== E. smoke: 12 concurrent 30 s jobs on one FUZZ_WORK"
w=$root/C2; pids=(); i=0
for s in 1 2 3; do for hh in $hs; do i=$((i+1)); (rc=0; FUZZ_WORK=$w "$co/fuzz/run_job.sh" $hh $((100+i)) 30 $v >/dev/null 2>&1 || rc=$?; echo "$hh seed $((100+i)): $rc") & pids+=($!); done; done
wait "${pids[@]}"

if [[ $kind == tsn ]]; then
  echo "== F. importer self-test and the count probe"
  rc=0; python3 -I "$co/fuzz/import_pcap.py" --self-test >"$root/st.out" 2>&1 || rc=$?; echo "self-test: exit $rc; $(tail -1 "$root/st.out")"
  python3 -I "$R3/probe_importer_count_r6.py" "$co/fuzz/import_pcap.py" "$root/F" | sed "s#$root#SCRATCH#g"
else
  echo "== F. doc tools"
  cd "$co"
  for c in "check_sentences.py" "check_references.py" "check_references.py --self-test" "check_links.py"; do rc=0; python3 -I doc/tools/$c >/dev/null 2>"$root/doc.err" || rc=$?; echo "$c: rc $rc $( ((rc)) && tail -2 "$root/doc.err" | tr '\n' ' ')"; done
fi
echo "== done"
