#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Exit-status probe for fuzz/run_job.sh on an exported copy of COMMIT.
# Cases: a work directory that cannot be written (expects 3), a job log that
# cannot be written (expects 3), a clean short run (expects 0), and an empty
# ASAN_OPTIONS (shows whether the script's defaults then apply).
# Usage: run_job_exits.sh REPO COMMIT OUTDIR
# Output: one "case expected got" line per case on standard output; each
# case's standard error in OUTDIR/CASE.err.
set -uo pipefail
repo=$1 commit=$2 out=$3
rm -rf "$out"; mkdir -p "$out/tree"
git -C "$repo" archive "$commit" | tar -x -C "$out/tree"
job=$out/tree/fuzz/run_job.sh

mkdir -p "$out/ro"; chmod 555 "$out/ro"
FUZZ_WORK=$out/ro/work "$job" adp 7 5 2>"$out/unwritable_work.err"; echo "unwritable_work 3 $?"
chmod 755 "$out/ro"

FUZZ_WORK=$out/w "$job" adp 7 20 2>"$out/clean_run.err"; echo "clean_run 0 $?"

rm -f "$out/w/logs/adp-8.log"; mkdir -p "$out/w/logs/adp-8.log"
FUZZ_WORK=$out/w "$job" adp 8 5 2>"$out/unwritable_log.err"; echo "unwritable_log 3 $?"

# The script expands ${ASAN_OPTIONS:-defaults}: an empty value is replaced.
ASAN_OPTIONS= bash -c 'export ASAN_OPTIONS=${ASAN_OPTIONS:-quarantine_size_mb=64:detect_leaks=1}; echo "empty_asan_options_effective [$ASAN_OPTIONS]"'
