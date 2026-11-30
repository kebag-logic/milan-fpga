#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Repeated-stop probe for fuzz/run_job.sh.
#
# Usage: repeat_stop_probe.sh CHECKOUT WORK TRIALS
#   CHECKOUT  repository checkout holding fuzz/run_job.sh
#   WORK      scratch FUZZ_WORK, already built and seeded
#   TRIALS    number of jobs to stop
#
# Each trial starts one adp job, waits until its libFuzzer runs, then sends
# SIGTERM to the job script every 2 ms until the script exits, as repeated
# stops (a queue that resends its stop, or two Ctrl-Cs) would. It prints the
# count of each exit status. docs/FUZZING.md documents 5 for a stop; 1 means
# "a finding". A trial whose libFuzzer leaves an artifact would also give 1,
# so the probe counts this run's artifacts as well.
set -uo pipefail
set -m

checkout=$1
work=$2
trials=$3
declare -A counts=()
artifacts_written=0
for trial in $(seq "$trials"); do
	seed=$((2000 + trial))
	FUZZ_WORK=$work "$checkout/fuzz/run_job.sh" adp "$seed" 60 2>/dev/null &
	pid=$!
	for _ in $(seq 200); do pgrep -f -- "fuzz_adp -seed=$seed " >/dev/null && break; sleep 0.1; done
	sleep 0.3
	while kill -TERM "$pid" 2>/dev/null; do sleep 0.002; done
	wait "$pid"
	rc=$?
	counts[$rc]=$((${counts[$rc]:-0} + 1))
	n=$(find "$work/artifacts/adp" -name "$seed-*" | wc -l)
	artifacts_written=$((artifacts_written + n))
	pkill -KILL -f -- "fuzz_adp -seed=$seed " 2>/dev/null
done
for rc in "${!counts[@]}"; do echo "exit $rc: ${counts[$rc]} of $trials"; done
echo "artifacts written by these runs: $artifacts_written"
