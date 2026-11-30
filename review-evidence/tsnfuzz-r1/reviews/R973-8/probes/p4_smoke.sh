#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Probe P4: one concurrent short job per harness through fuzz/run_job.sh.
# Usage: p4_smoke.sh CHECKOUT FUZZ_WORK SECONDS
# Prints each job's harness, seed and exit status (all 0 expected), waiting
# in the foreground for all four.
set -u
co=$1 w=$2 t=$3; i=0; pids=()
for h in adp acmp acmp_adp maap; do
	i=$((i + 1))
	(rc=0; FUZZ_WORK=$w "$co/fuzz/run_job.sh" "$h" $((400 + i)) "$t" </dev/null >/dev/null 2>&1 || rc=$?
	 echo "$h seed $((400 + i)) ${t}s: exit $rc; $(grep -ho 'Done [0-9]* runs' "$w/logs/$h-$((400 + i)).log" | tail -1)") &
	pids+=($!)
done
wait "${pids[@]}"
