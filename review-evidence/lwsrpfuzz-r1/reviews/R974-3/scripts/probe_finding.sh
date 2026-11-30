#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Reviewer probe: plant a crash in a disposable copy of the parser harness and
# check that run_job.sh exits 1 with a run-named crash input, while another
# job's older crash input is ignored by a clean run (exit 0).
# Usage: probe_finding.sh CHECKOUT SCRATCH
set -u
copy=$2/copy; work=$2/work
rm -rf "$copy" "$work"; mkdir -p "$copy"
git -C "$1" archive HEAD | tar -x -C "$copy"
# Abort on any input whose second octet is 0x5a.
sed -i 's|^    struct mrp_app \*app = create|    if (size > 1u \&\& data[1] == 0x5au) { abort(); }\n    struct mrp_app *app = create|' "$copy/fuzz/fuzz_mrpdu.c"
grep -c 'data\[1\] == 0x5au' "$copy/fuzz/fuzz_mrpdu.c"
rc=0; FUZZ_WORK=$work "$copy/fuzz/run_job.sh" mrpdu 41 60 default 2>"$2/finding.err" || rc=$?
echo "CASE planted-crash: rc=$rc"
ls "$work/artifacts/default-mrpdu"
grep -h '^=== ' "$work/logs/default-mrpdu-41.log"
# A clean copy with that crash input present from the earlier run exits 0.
git -C "$1" archive HEAD | (rm -rf "$copy" && mkdir -p "$copy" && tar -x -C "$copy")
# tar keeps the commit time, older than the planted build; touch so make rebuilds.
touch "$copy/fuzz/fuzz_mrpdu.c"
rc=0; FUZZ_WORK=$work "$copy/fuzz/run_job.sh" mrpdu 42 5 default 2>>"$2/finding.err" || rc=$?
echo "CASE clean-after-foreign-crash: rc=$rc"
