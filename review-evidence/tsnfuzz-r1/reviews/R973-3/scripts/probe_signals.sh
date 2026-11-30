#!/usr/bin/env bash
# Stop fuzz/run_job.sh in the ways a job queue or a terminal does, and record
# the job's exit status and whether its libFuzzer process outlives it.
# Usage: probe_signals.sh CHECKOUT WORK   (WORK already built by probe_smoke.sh)
# Cases: TERM to the script's PID; TERM to the job's process group; INT to
# the process group; TERM to the libFuzzer process alone; GNU timeout(1).
set -uo pipefail
checkout=$1 work=$2
harness=adp
fuzzer_of() { pgrep -f -- "fuzz_$harness -seed=$1 " | head -1; }
start() { # $1 seed; job in its own session so its group can be signalled
	setsid bash -c 'exec "$0" "$@"' "$checkout/fuzz/run_job.sh" "$harness" "$1" 120 &
	job=$!
	for _ in $(seq 100); do f=$(fuzzer_of "$1"); [[ -n $f ]] && break; sleep 0.1; done
	sleep 2
}
finish() { # $1 case name $2 seed
	wait "$job"; rc=$?
	sleep 1
	left=$(fuzzer_of "$2")
	echo "$1: job rc=$rc libFuzzer still running after the job ended: ${left:+yes}${left:-no}"
	[[ -n $left ]] && kill -TERM "$left" 2>/dev/null
	sleep 1
}
export FUZZ_WORK=$work
start 501; kill -TERM "$job"; finish "TERM to script pid" 501
start 502; kill -TERM -- "-$job"; finish "TERM to process group" 502
start 503; kill -INT -- "-$job"; finish "INT to process group" 503
start 504; kill -TERM "$f"; finish "TERM to libFuzzer pid only" 504
timeout 8 "$checkout/fuzz/run_job.sh" "$harness" 505 120; rc=$?
sleep 1; left=$(fuzzer_of 505)
echo "timeout 8 run_job.sh: rc=$rc libFuzzer still running: ${left:+yes}${left:-no}"
[[ -n $left ]] && kill -TERM "$left" 2>/dev/null
echo "libFuzzer flags naming interrupt: $fuzzer_flag"
# Which spelling of an interrupt exit-code flag libFuzzer accepts.
for flag in interrupt_exitcode interrupted_exitcode; do
	"$work/build/fuzz_adp" "-$flag=73" -runs=0 2>&1 | grep -q "unrecognized flag" && v=unrecognized || v=accepted
	echo "libFuzzer -$flag: $v"
done
