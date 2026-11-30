#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Repeated stops: start TRIALS jobs one after another and, once each has run
# for a second, send SIGTERM to the job script every 2 ms until it exits.
# Prints the count of each exit status; the documented status is 5.
#
# Usage: probe_repeat_stop.sh CHECKOUT FUZZ_WORK TRIALS
set -u
checkout=$1
work=$2
trials=$3
declare -A count
for ((i = 0; i < trials; i++)); do
	FUZZ_WORK=$work env --default-signal=INT bash "$checkout/fuzz/run_job.sh" adp 51 60 2>/dev/null &
	pid=$!
	sleep 1
	while kill -TERM "$pid" 2>/dev/null; do sleep 0.002; done
	wait "$pid"
	s=$?
	count[$s]=$((${count[$s]:-0} + 1))
done
for s in "${!count[@]}"; do echo "exit $s: ${count[$s]} of $trials"; done
echo "artifacts written: $(find "$work/artifacts" -name '51-*' -type f | wc -l)"
