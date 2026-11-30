#!/usr/bin/env bash
# Run all twelve fuzz-jobs.txt configurations at once for SECONDS each through
# fuzz/run_job.sh on one shared FUZZ_WORK, plus the importer self-test, and
# record each exit status and execution count.
# Usage: smoke12.sh CHECKOUT WORK OUT SECONDS
set -uo pipefail
checkout=$1 work=$2 out=$3 seconds=$4
mkdir -p "$out"; seed=200
for v in default milan-scale end-station; do for h in mrpdu msrp mvrp mmrp; do
  seed=$((seed+1))
  ( rc=0; FUZZ_WORK=$work "$checkout/fuzz/run_job.sh" "$h" "$seed" "$seconds" "$v" 2>"$out/$v-$h.err" || rc=$?
    execs=$(grep -o 'Done [0-9]* runs' "$work/logs/$v-$h-$seed.log" | tail -1)
    echo "$v-$h seed $seed rc=$rc ${execs:-no Done line}" >"$out/$v-$h.rc" ) &
done; done
( rc=0; python3 -I "$checkout/fuzz/import_pcap.py" --self-test >"$out/selftest.out" 2>&1 || rc=$?; echo "import_pcap --self-test rc=$rc: $(cat "$out/selftest.out")" >"$out/selftest.rc" ) &
wait
cat "$out"/*.rc
echo "artifacts of these runs: $(for s in $(seq 201 212); do ls "$work"/artifacts/*/"$s"-* 2>/dev/null; done | wc -l)"
