#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Probe the fuzz job's stop contract (docs/FUZZING.md, Stops, C1 and C4)
# during setup: stop a job on a fresh FUZZ_WORK, check that no process using
# that FUZZ_WORK outlives it, then restart a short job and record its status.
#
# Usage: probe_setup_stops.sh CHECKOUT ROOT MODE PARALLEL
#   CHECKOUT  a checkout whose fuzz/run_job.sh is probed
#   ROOT      an empty scratch directory for the FUZZ_WORK trees
#   MODE      cache  - SIGTERM the moment the first configure writes CMakeCache.txt
#             delays - SIGTERM after each of a fixed list of delays (seconds)
#   PARALLEL  how many tries run at once
# Output, one line per try: the try, the stopped job's status, the processes
# still holding the FUZZ_WORK path right after it exited, and the restart's
# status. C1 and C4 hold when every restart is 0 and no process survives.
set -uo pipefail
checkout=$1 root=$2 mode=$3 parallel=$4
job=$checkout/fuzz/run_job.sh

one_try() {
	local name=$1 delay=$2 w=$root/$1 pid rc1 rc2 left
	mkdir -p "$w"
	FUZZ_WORK=$w "$job" adp 1 2 >/dev/null 2>"$w.stop.err" &
	pid=$!
	if [[ $delay == cache ]]; then
		while [[ ! -f $w/build/CMakeCache.txt ]] && kill -0 "$pid" 2>/dev/null; do :; done
	else
		sleep "$delay"
	fi
	kill -TERM "$pid" 2>/dev/null
	rc1=0; wait "$pid" || rc1=$?
	left=$(pgrep -f -- "$w/" | wc -l)
	sleep 1
	local late; late=$(pgrep -f -- "$w/" | wc -l)
	rc2=0; FUZZ_WORK=$w "$job" adp 2 2 >/dev/null 2>"$w.restart.err" || rc2=$?
	echo "$name delay=$delay stopped=$rc1 survivors_now=$left survivors_1s=$late configured=$([[ -f $w/build/.configured ]] && echo yes || echo no) restart=$rc2"
}

if [[ $mode == cache ]]; then
	tries=(c1 cache c2 cache c3 cache c4 cache c5 cache c6 cache c7 cache c8 cache)
else
	tries=()
	i=0
	for d in 0.05 0.2 0.5 1 1.5 2 3 4 5 6 7 8 10 12 15 20; do
		i=$((i + 1)); tries+=("d$i" "$d")
	done
fi
running=0
for ((k = 0; k < ${#tries[@]}; k += 2)); do
	one_try "${tries[k]}" "${tries[k+1]}" &
	running=$((running + 1))
	if ((running >= parallel)); then wait -n; running=$((running - 1)); fi
done
wait
