#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Reviewer probe of fuzz/run_job.sh behaviour at the reviewed head.
# Usage: probe_run_job.sh CHECKOUT SCRATCH
#   CHECKOUT  the exact-head checkout (read only; nothing is written in it)
#   SCRATCH   an empty disposable directory outside the checkout
# Each case prints "CASE name: rc=N" and a short observation. Cases:
#   symlink-work      FUZZ_WORK reached through a symlink into the checkout
#   symlink-checkout  script run through a symlinked checkout path, FUZZ_WORK in the real checkout
#   term-fuzzer       SIGTERM to the libFuzzer process only
#   term-group        SIGTERM to the job's whole process group, as a queue or timeout(1) sends
#   int-group         SIGINT to the job's whole process group, as a terminal Ctrl-C sends
#   foreign-crash     another run's crash input present, this run interrupted
#   reseed            a corpus copy of a generated seed with other content is replaced
set -uo pipefail
checkout=$(cd "$1" && pwd -P)
scratch=$(mkdir -p "$2" && cd "$2" && pwd -P)
job=$checkout/fuzz/run_job.sh
work=$scratch/work

# Start a job in its own session (so it has its own process group, led by
# the job's PID) and wait until libFuzzer runs; sets job_pid.
start_job() {
    local seed=$1
    setsid "$job" mrpdu "$seed" 120 default >"$scratch/job-$seed.out" 2>&1 < /dev/null &
    job_pid=$!
    for _ in $(seq 1 600); do
        if pgrep -f -- "fuzz_mrpdu -seed=$seed " >/dev/null; then
            sleep 3
            echo "  job $job_pid pgid $(ps -o pgid= -p "$job_pid" | tr -d ' ')"
            return 0
        fi
        sleep 1
    done
}

# Wait for the job in this shell; sets job_rc.
wait_rc() {
    job_rc=0
    wait "$job_pid" || job_rc=$?
}

ln -sfn "$checkout" "$scratch/checkout-link"
rc=0; FUZZ_WORK=$scratch/checkout-link/inside "$job" mrpdu 1 1 >/dev/null 2>&1 || rc=$?
echo "CASE symlink-work: rc=$rc; inside exists: $([[ -e $checkout/inside ]] && echo yes || echo no)"
rc=0; FUZZ_WORK=$checkout/inside2 "$scratch/checkout-link/fuzz/run_job.sh" mrpdu 1 1 >/dev/null 2>&1 || rc=$?
echo "CASE symlink-checkout: rc=$rc; inside2 exists: $([[ -e $checkout/inside2 ]] && echo yes || echo no)"

export FUZZ_WORK=$work
# A first short run builds and seeds the default set.
rc=0; "$job" mrpdu 11 5 default >"$scratch/warm.out" 2>&1 || rc=$?
echo "CASE warm: rc=$rc"

start_job 21
pkill -TERM -f -- "fuzz_mrpdu -seed=21 "
wait_rc
echo "CASE term-fuzzer: rc=$job_rc; stderr: $(tail -1 "$scratch/job-21.out")"

start_job 22
kill -TERM -- "-$job_pid"
wait_rc
echo "CASE term-group: rc=$job_rc; stderr: $(tail -1 "$scratch/job-22.out")"
sleep 2
echo "  libFuzzer seed 22 still running: $(pgrep -f -- 'fuzz_mrpdu -seed=22 ' >/dev/null && echo yes || echo no)"

start_job 23
kill -INT -- "-$job_pid"
wait_rc
echo "CASE int-group: rc=$job_rc; stderr: $(tail -1 "$scratch/job-23.out")"

touch "$work/artifacts/default-mrpdu/999-1-1-crash-0000" "$work/artifacts/default-mrpdu/crash-0000"
start_job 24
pkill -TERM -f -- "fuzz_mrpdu -seed=24 "
wait_rc
echo "CASE foreign-crash: rc=$job_rc; stderr: $(tail -1 "$scratch/job-24.out")"
rm -f "$work/artifacts/default-mrpdu/999-1-1-crash-0000" "$work/artifacts/default-mrpdu/crash-0000"

victim=$(cd "$work/seeds/mrpdu" && ls | head -1)
printf 'stale' >"$work/corpus/default-mrpdu/$victim"
rc=0; "$job" mrpdu 12 2 default >/dev/null 2>&1 || rc=$?
same=$(cmp -s "$work/seeds/mrpdu/$victim" "$work/corpus/default-mrpdu/$victim" && echo yes || echo no)
echo "CASE reseed: rc=$rc; corpus copy of $victim restored: $same"
grep -h '^=== ' "$work/logs/"default-mrpdu-*.log | tail -3
ls "$work/artifacts/default-mrpdu" | head
