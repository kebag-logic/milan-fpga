#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Stop-forwarding probe for fuzz/run_job.sh.
#
# Usage: stop_probe.sh CHECKOUT WORK
#   CHECKOUT  repository checkout holding fuzz/run_job.sh
#   WORK      scratch FUZZ_WORK directory outside the checkout (built once
#             before the probe, so setup takes well under a second)
#
# Each case starts one job in its own process group (job control on), sends
# one stop to one target after the job's libFuzzer has started, waits for the
# job, and prints the job's exit status and whether any libFuzzer process of
# that job's seed is still running. A setup case stops a job whose build tree
# is missing, so the stop lands while cmake runs under the build lock.
set -uo pipefail
set -m

checkout=$1
work=$2
job=$checkout/fuzz/run_job.sh

# Wait up to 20 s for the libFuzzer process of a seed; print its PID.
fuzzer_pid() {
	local seed=$1 pid
	for _ in $(seq 200); do
		pid=$(pgrep -f -- "fuzz_adp -seed=$seed " | head -1)
		[[ -n $pid ]] && { echo "$pid"; return 0; }
		sleep 0.1
	done
	return 1
}

# case NAME SEED SIGNAL TARGET; TARGET is script, group or fuzzer.
run_case() {
	local name=$1 seed=$2 sig=$3 target=$4 pid fpid rc left
	FUZZ_WORK=$work "$job" adp "$seed" 60 &
	pid=$!
	fpid=$(fuzzer_pid "$seed") || { echo "$name: libFuzzer never started"; kill -KILL -- -"$pid"; return; }
	sleep 1
	case $target in
	script) kill -s "$sig" "$pid" ;;
	group) kill -s "$sig" -- -"$pid" ;;
	fuzzer) kill -s "$sig" "$fpid" ;;
	esac
	wait "$pid"
	rc=$?
	sleep 0.5
	left=$(pgrep -f -- "fuzz_adp -seed=$seed " | wc -l)
	echo "$name: signal $sig to $target -> exit $rc, libFuzzer left running: $left"
	pkill -KILL -f -- "fuzz_adp -seed=$seed " 2>/dev/null
}

run_case term-script 101 TERM script
run_case int-script 102 INT script
run_case term-group 103 TERM group
run_case int-group 104 INT group
run_case term-fuzzer 105 TERM fuzzer
run_case int-fuzzer 106 INT fuzzer

# timeout(1) sends SIGTERM to the job and to its own process group.
timeout 4 env FUZZ_WORK="$work" "$job" adp 107 60
rc=$?
sleep 0.5
echo "timeout-4s: exit $rc, libFuzzer left running: $(pgrep -f -- 'fuzz_adp -seed=107 ' | wc -l)"

# A normal short run.
FUZZ_WORK=$work "$job" adp 108 3
echo "normal-3s: exit $?"

# A stop during setup: a fresh FUZZ_WORK makes the job configure and build.
setup_work=$work-setup
rm -rf "$setup_work"
for target in script group; do
	rm -rf "$setup_work"
	FUZZ_WORK=$setup_work "$job" adp 109 60 &
	pid=$!
	for _ in $(seq 100); do pgrep -f -- "cmake.*$setup_work" >/dev/null && break; sleep 0.05; done
	if [[ $target == script ]]; then kill -TERM "$pid"; else kill -TERM -- -"$pid"; fi
	wait "$pid"
	rc=$?
	sleep 3
	echo "setup-term-$target: exit $rc, setup processes left: $(pgrep -f -- "$setup_work" | wc -l), libFuzzer left: $(pgrep -f -- 'fuzz_adp -seed=109 ' | wc -l)"
	pkill -KILL -f -- "$setup_work" 2>/dev/null
	pkill -KILL -f -- 'fuzz_adp -seed=109 ' 2>/dev/null
	sleep 0.5
done
