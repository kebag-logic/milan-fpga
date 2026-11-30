#!/usr/bin/env bash
# Reviewer probe: the exit-status guard and stop contract of fuzz/run_job.sh.
#
# Usage: probe_guard.sh CHECKOUT WARM_WORK ROOT
#   CHECKOUT   a clean checkout at the reviewed head (never written to)
#   WARM_WORK  a FUZZ_WORK whose default build already exists
#   ROOT       an empty scratch directory outside the checkout
# Output: one line per case on standard output, "ID what: exit N [detail]".
# Each case states the status that doc/fuzzing.md (Run a job, Stops) gives.
# Exit status: 0 always; the caller reads the lines.
set -uo pipefail
[[ $# -eq 3 ]] || { echo "usage: $0 CHECKOUT WARM_WORK ROOT" >&2; exit 2; }
checkout=$(realpath "$1")
warm=$(realpath "$2")
root=$(realpath "$3")
job=$checkout/fuzz/run_job.sh
[[ -x $job && -x $warm/build-default/fuzz_mrpdu ]] || { echo "$0: missing job script or warm build" >&2; exit 2; }
mkdir -p "$root"

# Processes still running that name a path; polled for up to three seconds.
survivors() {
    local path=$1 left=
    for _ in 1 2 3 4 5 6; do
        left=$(pgrep -f -- "$path" | tr '\n' ' ')
        [[ -z $left ]] && break
        sleep 0.5
    done
    echo "survivors: ${left:-none}"
}

# Run a command, print its exit status after the case label.
report() {
    local label=$1; shift
    local rc=0
    "$@" || rc=$?
    echo "$label: exit $rc"
}

echo "== setup failures must exit 3, never 1"
touch "$root/plainfile"
report "G1 FUZZ_WORK names a regular file (expect 3)" env FUZZ_WORK="$root/plainfile" "$job" mrpdu 1 2 2>/dev/null
mkdir -p "$root/closed"; chmod 555 "$root/closed"
report "G2 FUZZ_WORK cannot be created (expect 3)" env FUZZ_WORK="$root/closed/work" "$job" mrpdu 1 2 2>/dev/null
chmod 755 "$root/closed"
mkdir -p "$warm/logs/default-mrpdu-31.log"
report "G3 job log path is a directory (expect 3)" env FUZZ_WORK="$warm" "$job" mrpdu 31 2 2>/dev/null
rmdir "$warm/logs/default-mrpdu-31.log"

echo "== usage errors"
report "G4a unknown harness (expect 2)" env FUZZ_WORK="$warm" "$job" bogus 1 2>/dev/null
report "G4b FUZZ_WORK unset (expect 2)" env -u FUZZ_WORK "$job" mrpdu 1 2>/dev/null
report "G4c FUZZ_WORK inside the checkout (expect 2)" env FUZZ_WORK="$checkout/fuzz/work" "$job" mrpdu 1 2>/dev/null
ln -sfn "$checkout" "$root/link"
report "G4d FUZZ_WORK inside the checkout through a symlink (expect 2)" env FUZZ_WORK="$root/link/work" "$job" mrpdu 1 2>/dev/null
[[ ! -e $checkout/work && ! -e $checkout/fuzz/work ]] && echo "G4 checkout left untouched: yes"
report "G4e seed zero (expect 2)" env FUZZ_WORK="$warm" "$job" mrpdu 0 2>/dev/null
report "G4f unknown option set (expect 2)" env FUZZ_WORK="$warm" "$job" mrpdu 1 2 bogus 2>/dev/null

echo "== no writable standard error (doc: a usage error or a stop exits 3)"
report "G5 usage error, standard error closed (expect 3)" env FUZZ_WORK="$warm" "$job" bogus 1 2>&-
report "G6 usage error, standard error on a full device (expect 3)" env FUZZ_WORK="$warm" "$job" bogus 1 2>/dev/full
# A pipe whose reader has gone: the write raises SIGPIPE or fails with EPIPE.
broken_pipe() {
    local disposition=$1; shift
    bash -c 'exec 2> >(:); sleep 0.5; exec "$@"' _ env "$disposition" "$@"
}
report "G7a usage error, standard error a broken pipe, SIGPIPE default (doc gives 3)" \
    broken_pipe --default-signal=PIPE env FUZZ_WORK="$warm" "$job" bogus 1
report "G7b usage error, standard error a broken pipe, SIGPIPE ignored (doc gives 3)" \
    broken_pipe --ignore-signal=PIPE env FUZZ_WORK="$warm" "$job" bogus 1

echo "== clean run and stops"
report "G8 clean 3 s run (expect 0)" env FUZZ_WORK="$warm" "$job" mrpdu 32 3 2>/dev/null

# Start a job, send it a signal after a delay, print its status and survivors.
stop_case() {
    local label=$1 work=$2 delay=$3 signal=$4 seed=$5 stderr=$6
    local rc=0
    case $stderr in
        file) env FUZZ_WORK="$work" "$job" mrpdu "$seed" 60 2>"$root/stop-$seed.err" & ;;
        closed) env FUZZ_WORK="$work" "$job" mrpdu "$seed" 60 2>&- & ;;
        pipe) broken_pipe --default-signal=PIPE env FUZZ_WORK="$work" "$job" mrpdu "$seed" 60 & ;;
    esac
    local pid=$!
    sleep "$delay"
    # The job script is the process whose command line names this seed.
    local script_pid
    script_pid=$(pgrep -f -- "run_job.sh mrpdu $seed 60" | head -1)
    kill "-$signal" "${script_pid:-$pid}"
    wait "$pid" || rc=$?
    echo "$label: exit $rc; $(survivors "$work/build-default/fuzz_mrpdu -seed=$seed")"
    [[ $stderr == file ]] && sed "s#$root#ROOT#g; s#$warm#WARM#g; s#$checkout#CHECKOUT#g; s/^/    stderr: /" "$root/stop-$seed.err"
}
stop_case "G9 SIGTERM while libFuzzer runs (expect 5)" "$warm" 3 TERM 33 file
grep -c "run interrupted" "$warm/logs/default-mrpdu-33.log" | sed 's/^/    log lines naming the interruption: /'
stop_case "G10 SIGTERM while libFuzzer runs, standard error closed (expect 3)" "$warm" 3 TERM 34 closed
stop_case "G11 SIGTERM while libFuzzer runs, standard error a broken pipe (doc gives 3)" "$warm" 3 TERM 35 pipe

echo "== stop during a cold setup, then restart in the same FUZZ_WORK"
cold=$root/cold
env FUZZ_WORK="$cold" "$job" mrpdu 36 60 2>"$root/cold.err" &
pid=$!
sleep 1
kill -TERM "$pid"
rc=0; wait "$pid" || rc=$?
echo "G12 SIGTERM during a cold setup (expect 5): exit $rc; $(survivors "$cold")"
sed "s#$root#ROOT#g; s#$checkout#CHECKOUT#g; s/^/    stderr: /" "$root/cold.err"
report "G13 restart after that stop, 3 s (expect 0)" env FUZZ_WORK="$cold" "$job" mrpdu 36 3 2>/dev/null

echo "== timeout(1) and a stop before the handler is set"
rc=0; FUZZ_WORK="$warm" timeout 3 "$job" mrpdu 37 60 2>/dev/null || rc=$?
echo "G14 under timeout 3 (expect 124): exit $rc; $(survivors "$warm/build-default/fuzz_mrpdu -seed=37")"
# A slow realpath stand-in holds the script before it sets its stop handler.
mkdir -p "$root/slowbin"
printf '#!/bin/sh\nsleep 3\nexec /usr/bin/realpath "$@"\n' >"$root/slowbin/realpath"
chmod +x "$root/slowbin/realpath"
env PATH="$root/slowbin:$PATH" FUZZ_WORK="$warm" "$job" mrpdu 38 60 2>/dev/null &
pid=$!
sleep 1
kill -TERM "$pid"
rc=0; wait "$pid" || rc=$?
echo "G15 SIGTERM before the handler is set (expect 143): exit $rc"
pkill -f -- "$root/slowbin/realpath" 2>/dev/null
echo "== done"
