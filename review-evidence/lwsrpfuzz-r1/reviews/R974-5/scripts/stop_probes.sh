#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Reviewer probe: how fuzz/run_job.sh classifies stops sent at different
# points and to different targets.
#
# Usage: stop_probes.sh CHECKOUT FUZZ_WORK
#   CHECKOUT   the checkout whose fuzz/run_job.sh is probed
#   FUZZ_WORK  a FUZZ_WORK already built for the default option set
# Each case starts one job in a session of its own (setsid), so the job's
# process group is the script's, sends one signal and prints the job's exit
# status and any process of the job still alive afterwards. A background job
# of this non-interactive probe would inherit SIGINT ignored, so each job is
# started through env with SIGINT explicitly set to default, or explicitly
# ignored for the ignore-int cases.
# Setup-phase cases hold FUZZ_WORK/build.lock, so the setup step waits in
# flock until the probe sends the stop.
set -u
checkout=$1
work=$2
script=$checkout/fuzz/run_job.sh

# Start a job; $1 is a prefix command ('' or an ignore-SIGINT wrapper).
# Sets job (script pid). Its process group is its pid (setsid).
start_job() {
    local wrapper=$1 seed=$2
    if [[ $wrapper == ignore-int ]]; then
        env --ignore-signal=INT setsid "$script" mrpdu "$seed" 60 default \
            >"$work/probe-$seed.out" 2>&1 </dev/null &
    else
        env --default-signal=INT setsid "$script" mrpdu "$seed" 60 default >"$work/probe-$seed.out" 2>&1 </dev/null &
    fi
    job=$!
}

# Pids of every process in the session of $1 other than $1 itself.
session_rest() {
    ps -eo pid=,sid= | awk -v s="$1" '$2 == s && $1 != s {print $1}' | tr '\n' ' '
}

finish() {
    local what=$1 rc
    wait "$job"
    rc=$?
    sleep 0.5
    echo "$what: exit $rc; left alive: [$(session_rest "$job")]; stderr: $(tail -n1 "$work/probe-$2.out")"
}

export FUZZ_WORK=$work

# 1. SIGTERM to the script while libFuzzer runs.
start_job '' 101; sleep 3; kill -TERM "$job"; finish "fuzz, TERM to script" 101
# 2. SIGINT to the script alone while libFuzzer runs.
start_job '' 102; sleep 3; kill -INT "$job"; finish "fuzz, INT to script" 102
# 3. SIGINT to the process group while libFuzzer runs.
start_job '' 103; sleep 3; kill -INT -- "-$job"; finish "fuzz, INT to group" 103
# 4. Job started with SIGINT ignored: SIGINT to the group while libFuzzer runs.
start_job ignore-int 104; sleep 3; kill -INT -- "-$job"; finish "fuzz, SIGINT-ignored job, INT to group" 104
# 5. SIGTERM to libFuzzer alone.
start_job '' 105; sleep 3; kill -TERM "$(pgrep -f -- 'fuzz_mrpdu -seed=105 ')"; finish "fuzz, TERM to libFuzzer" 105

# Setup-phase cases: hold the build lock so setup waits in flock.
hold_lock() {
    # A session of its own, so one group kill ends flock and its sleep.
    setsid flock "$work/build.lock" sleep 30 &
    holder=$!
    sleep 0.5
}
release_lock() {
    kill -- "-$holder" 2>/dev/null
    wait "$holder" 2>/dev/null
}
# Pid of the setup step's process group leader: the job's child in a group of its own.
setup_leader() {
    ps -eo pid=,ppid=,pgid= | awk -v p="$1" '$2 == p && $1 == $3 {print $1}' | head -n1
}

# 6. SIGTERM to the script during setup.
hold_lock; start_job '' 106; sleep 2; kill -TERM "$job"; finish "setup, TERM to script" 106; release_lock
# 7. SIGINT to the script's group during setup.
hold_lock; start_job '' 107; sleep 2; kill -INT -- "-$job"; finish "setup, INT to group" 107; release_lock
# 8. SIGTERM to the setup step's process group (the running step) during setup.
hold_lock; start_job '' 108; sleep 2; leader=$(setup_leader "$job")
echo "case 8: setup step leader $leader, group members: $(ps -eo pid=,pgid= | awk -v g="$leader" '$2 == g {print $1}' | tr '\n' ' ')"
kill -TERM -- "-$leader"; finish "setup, TERM to the setup step's group" 108; release_lock
# 8b. SIGINT to the setup step's process group during setup.
hold_lock; start_job '' 110; sleep 2; leader=$(setup_leader "$job")
kill -INT -- "-$leader"; finish "setup, INT to the setup step's group" 110; release_lock
# 9. SIGINT-ignored job: SIGINT to the group during setup, then the lock is released.
hold_lock; start_job ignore-int 109; sleep 2; kill -INT -- "-$job"; sleep 1; release_lock; sleep 4
if kill -0 "$job" 2>/dev/null && pgrep -f -- 'fuzz_mrpdu -seed=109 ' >/dev/null; then
    echo "setup, SIGINT-ignored job, INT to group: the stop was lost; libFuzzer started after the lock was released"
fi
kill -TERM "$job"; finish "  (then TERM to script)" 109
