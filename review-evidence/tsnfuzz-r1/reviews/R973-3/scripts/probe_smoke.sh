#!/usr/bin/env bash
# Build the fuzz project of an exact-head checkout, write its seeds, run the
# importer self-test and one short job per harness through fuzz/run_job.sh,
# all four jobs at once.
# Usage: probe_smoke.sh CHECKOUT WORK SECONDS
# Prints one line per step with its exit status. Writes only under WORK.
set -uo pipefail
checkout=$1 work=$2 seconds=$3
mkdir -p "$work"
cmake -S "$checkout/fuzz" -B "$work/build" -DCMAKE_C_COMPILER=clang >"$work/cmake.log" 2>&1; echo "configure rc=$?"
cmake --build "$work/build" -j16 >>"$work/cmake.log" 2>&1; echo "build rc=$?"
grep -c 'warning:' "$work/cmake.log" | sed 's/^/build warnings: /'
python3 -I "$checkout/fuzz/import_pcap.py" --self-test; echo "import self-test rc=$?"
for h in adp acmp acmp_adp maap; do
	( FUZZ_WORK="$work" "$checkout/fuzz/run_job.sh" "$h" 11 "$seconds"; echo "$?" >"$work/rc-$h" ) &
done
wait
for h in adp acmp acmp_adp maap; do
	execs=$(grep -Eo 'Done [0-9]+ runs' "$work/logs/$h-11.log" | tail -1)
	echo "run_job $h rc=$(cat "$work/rc-$h") $execs artifacts=$(ls "$work/artifacts/$h" | wc -l)"
done
