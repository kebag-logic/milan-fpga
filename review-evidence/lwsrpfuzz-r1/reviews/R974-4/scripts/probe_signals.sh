#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Reviewer probe: how fuzz/run_job.sh exits for each way of stopping it, and
# whether any libFuzzer outlives it.
#
# Usage: probe_signals.sh CHECKOUT FUZZ_WORK
#   CHECKOUT   an lwSRP checkout at the reviewed head
#   FUZZ_WORK  a scratch directory outside the checkout, already warmed by a
#              short run_job.sh run so that the build is current
# Each case starts run_job.sh in its own session (launch, below), waits until
# libFuzzer is running (or, for the two setup cases, holds the build lock so
# that the job waits in its setup step), sends the stop, then prints the
# script's exit status and whether a libFuzzer of that seed is still alive.
# The probe's own lock descriptor (8) is closed for each job, so a job never
# inherits the lock.
set -uo pipefail
# A background job of this non-interactive shell would start with SIGINT
# ignored, and bash cannot trap a signal ignored at entry; this launcher
# restores the default dispositions and starts a new session, as a terminal
# or a service manager would. It execs, so $! is the job script itself.
launch() {
    exec python3 -I -c 'import os, signal, sys
signal.signal(signal.SIGINT, signal.SIG_DFL)
signal.signal(signal.SIGQUIT, signal.SIG_DFL)
os.setsid()
os.execvp(sys.argv[1], sys.argv[1:])' "$@"
}
checkout=$1
work=$2
job=$checkout/fuzz/run_job.sh

fuzzer_alive() { pgrep -f -- "fuzz_mrpdu -seed=$1 " >/dev/null && echo yes || echo no; }

wait_fuzzer() {
    for _ in $(seq 100); do
        pgrep -f -- "fuzz_mrpdu -seed=$1 " >/dev/null && return 0
        sleep 0.1
    done
    return 1
}

# case NAME SEED TARGET SIGNAL: TARGET is script, group or fuzzer.
run_case() {
    local name=$1 seed=$2 target=$3 sig=$4
    FUZZ_WORK=$work launch "$job" mrpdu "$seed" 60 default 8>&- 2>"$work/$name.err" &
    local pid=$!
    wait_fuzzer "$seed" || { echo "CASE $name: libFuzzer did not start"; return; }
    sleep 1
    case $target in
        script) kill "-$sig" "$pid" ;;
        group) kill "-$sig" -- "-$pid" ;;
        fuzzer) pkill "-$sig" -f -- "fuzz_mrpdu -seed=$seed " ;;
    esac
    wait "$pid"
    local rc=$?
    sleep 0.5
    echo "CASE $name ($sig to $target): rc=$rc; libFuzzer alive after: $(fuzzer_alive "$seed"); stderr: $(tr '\n' ' ' <"$work/$name.err" | sed "s#$work#FUZZ_WORK#g; s#$checkout#CHECKOUT#g")"
}

run_case term-script 41 script TERM
run_case int-script 42 script INT
run_case term-group 43 group TERM
run_case int-group 44 group INT
run_case term-fuzzer 45 fuzzer TERM
run_case int-fuzzer 46 fuzzer INT

# A stop during setup, before libFuzzer starts: hold the build lock from here,
# start the job, and signal it while it waits on flock.
exec 8>"$work/build.lock"
flock 8
FUZZ_WORK=$work launch "$job" mrpdu 47 60 default 8>&- 2>"$work/setup.err" &
pid=$!
sleep 1
kill -TERM "$pid"
wait "$pid"
rc=$?
sleep 0.5
waiters=$(pgrep -cx flock)
flock -u 8
exec 8>&-
echo "CASE term-setup (TERM to script while it waits for the build lock): rc=$rc; flock waiters left behind: $waiters; libFuzzer alive after: $(fuzzer_alive 47); stderr: $(tr '\n' ' ' <"$work/setup.err")"

# The same stop sent to the whole group while it waits for the lock.
exec 8>"$work/build.lock"
flock 8
FUZZ_WORK=$work launch "$job" mrpdu 48 60 default 8>&- 2>"$work/setup2.err" &
pid=$!
sleep 1
kill -INT -- "-$pid"
wait "$pid"
rc=$?
flock -u 8
exec 8>&-
echo "CASE int-group-setup (INT to group while it waits for the build lock): rc=$rc; stderr: $(tr '\n' ' ' <"$work/setup2.err")"
