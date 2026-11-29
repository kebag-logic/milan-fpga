#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Reviewer spot-check campaign through the shipped job script.
#
# Usage: run_campaign.sh CHECKOUT WORK SECONDS
# Starts two jobs per harness at once, seeds 1 and 2, from a cold FUZZ_WORK,
# so the eight jobs race on the shared build lock and corpus. Then replays
# each harness's generated seeds with -runs=0. Prints each job's exit status,
# its libFuzzer "Done" line and the seed-replay status per harness.
set -uo pipefail
checkout=$(realpath "$1")
work=$(realpath -m "$2")
seconds=$3
rm -rf "$work"
mkdir -p "$work"
export FUZZ_WORK=$work

pids=()
names=()
for harness in adp acmp acmp_adp maap; do
	for seed in 1 2; do
		"$checkout/fuzz/run_job.sh" "$harness" "$seed" "$seconds" >"$work/$harness-$seed.out" 2>&1 &
		pids+=("$!")
		names+=("$harness-$seed")
	done
done
for i in "${!pids[@]}"; do
	rc=0
	wait "${pids[$i]}" || rc=$?
	done_line=$(grep -m1 '^Done ' "$work/logs/${names[$i]}.log" || echo 'no Done line')
	echo "job ${names[$i]} exit $rc: $done_line"
done
echo "artifacts: $(find "$work/artifacts" -type f | wc -l)"
for harness in adp acmp acmp_adp maap; do
	rc=0
	"$work/build/fuzz_$harness" -runs=0 "$work/seeds/$harness" >"$work/replay-$harness.log" 2>&1 || rc=$?
	echo "seed replay $harness exit $rc: $(grep -cE '^Running|INITED' "$work/replay-$harness.log") lines, $(ls "$work/seeds/$harness" | wc -l) seeds"
done
