#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Probe fuzz/run_job.sh's stop handling: send SIGTERM or SIGINT to the job
# script, its process group, the setup step or libFuzzer, during the lock
# wait or while libFuzzer runs, and record the job's exit status and any
# process of the job left behind.
#
# Usage: probe_stops.sh CHECKOUT FUZZ_WORK [CASE ...]
#   CHECKOUT   the reviewed checkout (its fuzz/run_job.sh is run)
#   FUZZ_WORK  a scratch FUZZ_WORK whose build is already configured from
#              CHECKOUT/fuzz, so setup takes well under a second
#   CASE       case names to run (default: all)
# A "default" job starts with SIGINT at its default disposition (env
# --default-signal), as from an interactive shell; an "ignore" job starts with
# SIGINT ignored, as a non-interactive shell starts a background job. Each
# job runs in a session of its own (setsid), so it leads its own process
# group; setsid -w waits for it and returns its exit status. The lock wait
# is made by holding FUZZ_WORK/build.lock in another process. An "ignored"
# case that has not ended 2 s after its signal is then ended with SIGTERM, so
# its status column shows that later stop. Each line: case, signal, target, phase, start mode, the documented
# status, the status seen, whether the job had ended 2 s after the signal,
# and how many processes under FUZZ_WORK were left.
set -u
checkout=$1
work=$2
shift 2
job=$checkout/fuzz/run_job.sh

start_job() {
	if [[ $1 == ignore ]]; then
		FUZZ_WORK=$work setsid -f -w bash -c 'trap "" INT; exec bash "$0" adp 11 60' "$job" \
			2>>"$work/probe-stderr.log" &
	else
		FUZZ_WORK=$work env --default-signal=INT setsid -f -w bash "$job" adp 11 60 \
			2>>"$work/probe-stderr.log" &
	fi
	waiter=$!
	sleep 0.5
	# The job script is the waiting setsid's child; its setup step, a
	# subshell, shows the same command line, so it is not looked up by name.
	jobpid=$(pgrep -P "$waiter")
}

job_alive() { kill -0 "$jobpid" 2>/dev/null; }

# Wait up to $1 seconds for the job to end.
wait_end() {
	local i
	for ((i = 0; i < $1 * 10; i++)); do
		job_alive || return 0
		sleep 0.1
	done
	return 1
}

leftovers() {
	ps -eo pid,args | grep -F -- "$work/" | grep -v -e grep -e 'sleep 600' -e 'probe_stops' | wc -l
}

setup_pid() { pgrep -P "$jobpid" bash | head -n1; }
fuzzer_pid() { pgrep -P "$jobpid" fuzz_adp | head -n1; }

run_case() {
	local name=$1 mode=$2 phase=$3 sig=$4 target=$5 expect=$6 pid holder=
	if ((${#selected[@]} > 0)) && [[ " ${selected[*]} " != *" $name "* ]]; then
		return
	fi
	if [[ $phase == setup ]]; then
		# flock runs its command as a child, which holds the lock too; both
		# are ended after the case.
		flock "$work/build.lock" bash -c 'exec sleep 600' &
		holder=$!
		sleep 0.3
	fi
	start_job "$mode"
	sleep 1.5
	case $target in
	script) pid=$jobpid ;;
	group) pid=-$jobpid ;;
	step) pid=$(setup_pid) ;;
	stepgroup) pid=-$(setup_pid) ;;
	fuzzer) pid=$(fuzzer_pid) ;;
	esac
	kill -s "$sig" -- "$pid"
	local ended=yes
	wait_end 2 || ended=no
	if [[ $ended == no ]]; then
		[[ -n $holder ]] && { pkill -P "$holder" 2>/dev/null; kill "$holder" 2>/dev/null; }
		sleep 1
		kill -TERM "$jobpid" 2>/dev/null
		wait_end 10 || { kill -KILL "$jobpid"; echo "$name: job did not end on SIGTERM" >&2; }
	fi
	[[ -n $holder ]] && { pkill -P "$holder" 2>/dev/null; kill "$holder" 2>/dev/null; wait "$holder" 2>/dev/null; }
	wait "$waiter"
	local status=$?
	sleep 0.5
	printf '%-4s %-4s %-9s %-6s %-8s documented=%-8s status=%-4s ended-on-signal=%-3s leftovers=%s\n' \
		"$name" "$sig" "$target" "$phase" "$mode" "$expect" "$status" \
		"$ended" "$(leftovers)"
}

selected=("$@")

run_case A1 default setup TERM script 5
run_case A2 default setup INT script 5
run_case A3 default setup TERM group 5
run_case A4 default setup INT group 5
run_case A5 default setup TERM step 5
run_case A6 default setup TERM stepgroup 5
run_case A7 default setup INT step 5
run_case A8 ignore setup INT script ignored
run_case A9 ignore setup INT group ignored?
run_case A10 ignore setup TERM script 5
run_case B1 default fuzz TERM script 5
run_case B2 default fuzz INT script 5
run_case B3 default fuzz TERM group 5
run_case B4 default fuzz INT group 5
run_case B5 default fuzz TERM fuzzer 5
run_case B6 default fuzz INT fuzzer 5
run_case B7 ignore fuzz INT script ignored
run_case B8 ignore fuzz INT group 5
run_case B9 ignore fuzz TERM script 5
