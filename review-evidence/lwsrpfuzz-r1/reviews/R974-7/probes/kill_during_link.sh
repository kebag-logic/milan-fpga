#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Probe of doc/fuzzing.md, Stops, C6 for lwSRP PR 23: "A SIGKILL that
# reaches the build's own processes ... can leave an unfinished program in
# the build directory. Later jobs then exit 3."
#
# Usage: kill_during_link.sh CHECKOUT WORK_ROOT TRIES
# Each try starts a job on a fresh FUZZ_WORK in a session of its own, waits
# until the linker has created FUZZ_WORK/build-default/fuzz_mrpdu, sends
# SIGKILL to every process of that session (script, make, linker), then
# records the left file's size and runs one 2 s restart, printing its exit
# status, the size of fuzz_mrpdu after it, and the libFuzzer lines that the
# restart's log holds (zero means no fuzzing ran). It then deletes
# FUZZ_WORK/build-default, as C6 instructs, and prints the next job's exit.
set -uo pipefail
co=$1 root=$2 tries=$3
job=$co/fuzz/run_job.sh

one() {
    local w=$root/L$1 pid sid size rc lines after
    mkdir -p "$w"
    FUZZ_WORK=$w setsid "$job" mrpdu 21 2 default >/dev/null 2>&1 &
    pid=$!
    while [[ ! -e $w/build-default/fuzz_mrpdu ]] && kill -0 "$pid" 2>/dev/null; do :; done
    sid=$(ps -o sid= -p "$pid" | tr -d ' ')
    [[ -n $sid ]] && pkill -KILL -s "$sid"
    wait "$pid" 2>/dev/null
    size=$(stat -c %s "$w/build-default/fuzz_mrpdu" 2>/dev/null || echo missing)
    rc=0; FUZZ_WORK=$w "$job" mrpdu 22 2 default >/dev/null 2>"$w.err" || rc=$?
    after=$(stat -c %s "$w/build-default/fuzz_mrpdu" 2>/dev/null || echo missing)
    lines=$(grep -c '^#' "$w/logs/default-mrpdu-22.log" 2>/dev/null)
    local mode
    mode=$(stat -c %A "$w/build-default/fuzz_mrpdu" 2>/dev/null)
    rm -rf "$w/build-default"
    local rc3=0
    FUZZ_WORK=$w "$job" mrpdu 23 2 default >/dev/null 2>&1 || rc3=$?
    echo "try $1: fuzz_mrpdu left at $size octets, mode $mode; restart exit $rc; fuzz_mrpdu then $after octets; libFuzzer status lines in its log ${lines:-0}; after deleting build-default exit $rc3"
}

pids=()
for i in $(seq 1 "$tries"); do one "$i" & pids+=($!); done
wait "${pids[@]}"
echo done
