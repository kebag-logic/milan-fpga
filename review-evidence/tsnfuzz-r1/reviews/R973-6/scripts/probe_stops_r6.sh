#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Falsification probes of the fuzz job's stop contract (docs/FUZZING.md, Stops)
# at one source tree.
#
# Usage: probe_stops_r6.sh SRC WORKROOT
#   SRC       a copy of the reviewed tree (holds fuzz/run_job.sh)
#   WORKROOT  an empty scratch directory outside SRC; each case gets its own
#             FUZZ_WORK below it
# Prints one line per case: the case, the job's exit status, what the job log
# holds about the stop, and how many processes of the job were alive at the
# moment the job exited and 1 s later.
#
# Cases:
#   T1  C7: `timeout 3` while a cold FUZZ_WORK is still building
#   T2  C7: `timeout 8` while libFuzzer runs on a warm FUZZ_WORK
#   S1  C4: SIGTERM to the script while a cold FUZZ_WORK is building
#   S2  C4: SIGTERM to the script's process group while libFuzzer runs
set -uo pipefail
src=$1
root=$2
job=$src/fuzz/run_job.sh

# Count live processes whose command line names this case's FUZZ_WORK, or a
# compiler or make, in the session the job ran in.
alive() {
	local sid=$1 work=$2
	ps -eo pid=,sid=,args= | awk -v s="$sid" -v w="$work" '$2 == s && ($0 ~ w || $0 ~ /clang|make|cmake|flock/) && $0 !~ /awk|ps -eo/' | wc -l
}

# Log lines that record an interruption, or "no log" when the run wrote none.
log_note() {
	local log=$1
	[[ -f $log ]] || { echo "no log"; return; }
	grep -c -E 'interrupted|INTERRUPT|libFuzzer: run interrupted' "$log" | sed 's/$/ interruption line(s)/'
}

warm=$root/warm
FUZZ_WORK=$warm "$job" adp 1 1 >/dev/null 2>&1
echo "warm: status $?"

# T1: timeout during the cold build.
w=$root/t1
setsid bash -c 'FUZZ_WORK=$1 timeout 3 "$2" adp 2 60 2>"$1.stderr"; echo $? >"$1.rc"' _ "$w" "$job" &
pid=$!
wait $pid
sleep 0.05
echo "T1 timeout-during-build: status $(cat "$w.rc"), log: $(log_note "$w/logs/adp-2.log"), stderr: $(tr '\n' ' ' <"$w.stderr")"
sleep 1
echo "T1 processes naming the work dir 1 s later: $(ps -eo args= | grep -F "$w/" | grep -vc grep)"

# T2: timeout while libFuzzer runs.
setsid bash -c 'FUZZ_WORK=$1 timeout 8 "$2" adp 3 60 2>"$1/t2.stderr"; echo $? >"$1/t2.rc"' _ "$warm" "$job"
echo "T2 timeout-during-fuzzing: status $(cat "$warm/t2.rc"), log: $(log_note "$warm/logs/adp-3.log")"

# S1: SIGTERM to the script during the cold build; count survivors at exit.
w=$root/s1
mkdir -p "$w"
setsid bash -c 'FUZZ_WORK=$1 exec "$2" adp 4 60' _ "$w" "$job" 2>"$w.stderr" &
spid=$!
for _ in $(seq 100); do
	[[ -d $w/build/CMakeFiles ]] && pgrep -s "$spid" clang >/dev/null && break
	sleep 0.1
done
sleep 1
kill -TERM "$spid"
wait "$spid"
rc=$?
at_exit=$(alive "$spid" "$w")
sleep 1
later=$(alive "$spid" "$w")
echo "S1 TERM-script-during-build: status $rc, alive at exit $at_exit, 1 s later $later, stderr: $(tr '\n' ' ' <"$w.stderr")"

# S2: SIGTERM to the job's process group while libFuzzer runs.
setsid bash -c 'FUZZ_WORK=$1 exec "$2" adp 5 60' _ "$warm" "$job" 2>"$warm/s2.stderr" &
spid=$!
for _ in $(seq 100); do
	pgrep -s "$spid" -f fuzz_adp >/dev/null && break
	sleep 0.1
done
sleep 2
kill -TERM -- "-$spid"
wait "$spid"
rc=$?
echo "S2 TERM-group-during-fuzzing: status $rc, alive at exit $(alive "$spid" "$warm"), log: $(log_note "$warm/logs/adp-5.log")"
