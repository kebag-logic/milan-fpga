#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Reviewer probe: does the libFuzzer that fuzz/run_job.sh starts in the
# background ignore SIGINT, as the script's trap comment says?
#
# Usage: probe_fuzzer_sigint.sh CHECKOUT FUZZ_WORK
# Starts one 10-second mrpdu job with default signal dispositions, reads the
# libFuzzer process's SigIgn and SigCgt masks from /proc, then sends SIGINT
# to libFuzzer alone and prints the job's exit status.
set -uo pipefail
checkout=$1
work=$2

FUZZ_WORK=$work python3 -I -c 'import os, signal, sys
signal.signal(signal.SIGINT, signal.SIG_DFL)
os.setsid()
os.execvp(sys.argv[1], sys.argv[1:])' "$checkout/fuzz/run_job.sh" mrpdu 68 10 default 2>/dev/null &
job=$!

fuzzer=
for _ in $(seq 200); do
    for candidate in $(pgrep -f -- "fuzz_mrpdu -seed=68 "); do
        [[ $(readlink "/proc/$candidate/exe") == */fuzz_mrpdu ]] && fuzzer=$candidate
    done
    [[ -n $fuzzer ]] && break
    sleep 0.1
done
[[ -n $fuzzer ]] || { echo "libFuzzer did not start"; exit 1; }
sleep 1

# Bit n-1 of each mask is signal n: SIGINT is bit 1, SIGTERM bit 14.
while read -r key value; do
    case $key in SigIgn: | SigCgt:)
        mask=$((16#$value))
        echo "$key SIGINT $(((mask >> 1) & 1)) SIGTERM $(((mask >> 14) & 1))" ;;
    esac
done <"/proc/$fuzzer/status"
kill -INT "$fuzzer"
wait "$job"
echo "job rc=$? after SIGINT to libFuzzer alone"
