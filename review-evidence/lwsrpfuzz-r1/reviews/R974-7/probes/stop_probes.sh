#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Independent probes of the fuzz job's configure stamp and stop contract
# (doc/fuzzing.md, Stops, C1, C6 and C7) for lwSRP PR 23.
#
# Usage: stop_probes.sh CHECKOUT WORK_ROOT LABEL
#   CHECKOUT   a disposable lwSRP checkout whose fuzz/run_job.sh is probed
#   WORK_ROOT  an empty scratch directory outside CHECKOUT, one per run
#   LABEL      a name printed in each result line
# Probes, each on a FUZZ_WORK of its own, run concurrently:
#   A1..A4  SIGTERM to the job script the moment its first configure has
#           written CMakeCache.txt, then one restart (C1: the restart must
#           exit 0, not 3).
#   M       a build directory configured by hand, as the Build and seed
#           section does, with no .configured stamp: the job must exit 0.
#   K       make_seeds cut to its first 4096 octets, an unfinished program
#           newer than its sources (C6: later jobs exit 3), then the build
#           directory deleted (C6: the next job rebuilds it and exits 0).
#   T1, T2  timeout during setup (124, a setup message on standard error,
#           no log file) and while libFuzzer runs (124, log names the
#           interruption) (C7).
# Prints one line per result; exits 0 once every probe has finished.
set -uo pipefail
co=$1 root=$2 label=$3
job=$co/fuzz/run_job.sh
mkdir -p "$root"

stop_at_cache() {
    local w=$root/$1 rc rc2 pid
    mkdir -p "$w"
    FUZZ_WORK=$w "$job" mrpdu 11 2 default >/dev/null 2>"$w.err" &
    pid=$!
    while [[ ! -f $w/build-default/CMakeCache.txt ]] && kill -0 "$pid" 2>/dev/null; do :; done
    kill -TERM "$pid"
    rc=0; wait "$pid" || rc=$?
    local mk=absent st=absent
    [[ -f $w/build-default/Makefile ]] && mk=present
    [[ -f $w/build-default/.configured ]] && st=present
    rc2=0; FUZZ_WORK=$w "$job" mrpdu 12 2 default >/dev/null 2>"$w.err2" || rc2=$?
    echo "$label $1: stopped exit $rc, Makefile $mk, .configured $st; restart exit $rc2"
}

manual_build() {
    local w=$root/M rc
    mkdir -p "$w"
    cmake -S "$co/fuzz" -B "$w/build-default" -DCMAKE_C_COMPILER=clang >/dev/null 2>&1
    cmake --build "$w/build-default" >/dev/null 2>&1
    rc=0; FUZZ_WORK=$w "$job" mrpdu 13 2 default >/dev/null 2>"$w.err" || rc=$?
    local st=absent
    [[ -f $w/build-default/.configured ]] && st=present
    echo "$label M: hand-configured build, job exit $rc, .configured $st"
}

hard_kill_recovery() {
    local w=$root/K rc1 rc2 rc3
    mkdir -p "$w"
    rc1=0; FUZZ_WORK=$w "$job" mrpdu 14 2 default >/dev/null 2>&1 || rc1=$?
    truncate -s 4096 "$w/build-default/make_seeds"
    touch -d '+1 hour' "$w/build-default/make_seeds"
    rm -f "$w/seeds/.generated"
    rc2=0; FUZZ_WORK=$w "$job" mrpdu 15 2 default >/dev/null 2>"$w.err" || rc2=$?
    rm -rf "$w/build-default"
    rc3=0; FUZZ_WORK=$w "$job" mrpdu 16 2 default >/dev/null 2>&1 || rc3=$?
    echo "$label K: first job exit $rc1; make_seeds cut to 4096 octets, exit $rc2; after deleting build-default exit $rc3"
}

timeouts() {
    local w=$root/T rc logs
    mkdir -p "$w"
    rc=0; FUZZ_WORK=$w timeout 3 "$job" mrpdu 17 60 default 2>"$w.err1" || rc=$?
    logs=$(find "$w/logs" -type f 2>/dev/null | wc -l)
    echo "$label T1: setup timeout exit $rc, stderr '$(sed "s#$co#CHECKOUT#g" "$w.err1" | tr '\n' ' ')', log files $logs"
    FUZZ_WORK=$w "$job" mrpdu 18 2 default >/dev/null 2>&1
    rc=0; FUZZ_WORK=$w timeout 4 "$job" mrpdu 19 60 default 2>"$w.err2" || rc=$?
    echo "$label T2: libFuzzer timeout exit $rc, log lines naming the interruption $(grep -c 'run interrupted' "$w/logs/default-mrpdu-19.log")"
}

pids=()
for t in A1 A2 A3 A4; do stop_at_cache "$t" & pids+=($!); done
manual_build & pids+=($!)
hard_kill_recovery & pids+=($!)
timeouts & pids+=($!)
wait "${pids[@]}"
echo "$label done"
