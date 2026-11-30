#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Start one job per harness at once on a cold FUZZ_WORK (each job's setup
# waits on the shared lock), run each for SECONDS, and print each status and
# the run header and final stats line of each log.
#
# Usage: smoke_concurrent.sh CHECKOUT FUZZ_WORK SECONDS
set -u
checkout=$1
work=$2
seconds=$3
declare -A pid
for h in adp acmp acmp_adp maap; do
	FUZZ_WORK=$work bash "$checkout/fuzz/run_job.sh" "$h" 41 "$seconds" 2>"$work/$h.stderr" &
	pid[$h]=$!
done
for h in adp acmp acmp_adp maap; do
	wait "${pid[$h]}"
	echo "$h status $? stderr: $(cat "$work/$h.stderr")"
	grep -E '^=== |Done [0-9]+ runs' "$work/logs/$h-41.log" | sed "s|$work|WORK|g"
done
echo "artifacts: $(find "$work/artifacts" -type f | wc -l)"
