#!/usr/bin/env bash
# Reviewer probe: a SIGHUP sent to fuzz/run_job.sh while libFuzzer runs.
# SIGHUP is not a stop under doc/fuzzing.md (Stops, C3); this records what
# happens, for a suggestion only.
#
# Usage: probe_sighup.sh CHECKOUT WARM_WORK
#   CHECKOUT   a clean checkout at the reviewed head (never written to)
#   WARM_WORK  a FUZZ_WORK whose default build already exists
# Output: the job's exit status and whether its libFuzzer process survives.
# Exit status: 0 always; the caller reads the lines.
set -uo pipefail
[[ $# -eq 2 ]] || { echo "usage: $0 CHECKOUT WARM_WORK" >&2; exit 2; }
checkout=$(realpath "$1")
warm=$(realpath "$2")
seed=41

# The libFuzzer processes of this probe's job, found by name and seed.
fuzzers() {
    local pid
    for pid in $(pgrep -x fuzz_mrpdu); do
        if tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null | grep -q -- "-seed=$seed "; then
            echo "$pid"
        fi
    done
}

FUZZ_WORK=$warm "$checkout/fuzz/run_job.sh" mrpdu "$seed" 20 2>/dev/null &
pid=$!
sleep 3
kill -HUP "$pid"
rc=0
wait "$pid" 2>/dev/null || rc=$?
sleep 1
left=$(fuzzers)
echo "H1 SIGHUP to the job script while libFuzzer runs: exit $rc; libFuzzer still running one second later: ${left:+yes}"
[[ -n $left ]] || echo "H1 libFuzzer still running one second later: no"
for survivor in $left; do
    kill -TERM "$survivor"
done
sleep 1
[[ -z $(fuzzers) ]] && echo "H1 cleanup: no libFuzzer process of this probe remains"
echo "== done"
