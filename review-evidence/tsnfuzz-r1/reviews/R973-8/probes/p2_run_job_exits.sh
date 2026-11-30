#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Probe P2: run fuzz/run_job.sh end to end and record each exit status.
#
# Usage: p2_run_job_exits.sh REPO SCRATCH
#   REPO     a git checkout holding the commits named below (read only: only
#            `git archive` reads it)
#   SCRATCH  an empty disposable directory; trees, builds and FUZZ_WORKs go here
# Trees: head = e9900c6 exactly; mut = head with fuzz_adp.c aborting on an
# input whose first payload octet is 0xEE (a planted finding); prev = head
# with run_job.sh from 1cb1ca4 (the previously reviewed head), to show what
# the delta's EXIT guard changes. Prints "case expected got".
set -uo pipefail
repo=$1 s=$2
HEAD=e9900c6627ff99066c243fbc3fd6c3d9b976f1e9 PREV=1cb1ca473c91cf56d73d7d411432c2b478c4d7a9
mkdir -p "$s"/{head,mut,prev}
git -C "$repo" archive "$HEAD" | tar -x -C "$s/head"
git -C "$repo" archive "$HEAD" | tar -x -C "$s/mut"
git -C "$repo" archive "$HEAD" | tar -x -C "$s/prev"
git -C "$repo" show "$PREV:fuzz/run_job.sh" >"$s/prev/fuzz/run_job.sh"
# Planted finding: abort on a record whose payload starts with 0xEE.
sed -i 's/^\tstruct adp a;$/\tif (size >= 3 \&\& data[2] == 0xEE)\n\t\t__builtin_trap();\n&/' "$s/mut/fuzz/fuzz_adp.c"
grep -c __builtin_trap "$s/mut/fuzz/fuzz_adp.c" | sed 's/^/planted traps: /'
r() { # label expected got
	printf '%-58s %-4s %s\n' "$1" "$2" "$3"; }
job() { # tree work args... ; stdin from /dev/null
	local t=$1 w=$2; shift 2
	FUZZ_WORK=$w "$s/$t/fuzz/run_job.sh" "$@" </dev/null
}
echo "case                                                       exp  got"
# Build once per tree (a clean 3 s run), which also proves exit 0.
for t in head mut prev; do
	job "$t" "$s/w-$t" adp 1 3 >/dev/null 2>"$s/build-$t.err"; r "$t: 3 s clean run (build+seed)" 0 $?
done
job head "$s/w-head" bogus 1 2>/dev/null; r "head: usage error, stderr writable" 2 $?
job head "$s/w-head" bogus 1 2>&-; r "head: usage error, stderr closed" 3 $?
job head "$s/w-head" bogus 1 2>/dev/full; r "head: usage error, stderr /dev/full" 3 $?
job head "$s/head/inside" adp 1 2 2>/dev/null; r "head: FUZZ_WORK inside checkout" 2 $?
job head "$s/head/inside" adp 1 2 2>&-; r "head: FUZZ_WORK inside checkout, stderr closed" 3 $?
# Top-level set -e failure with status 1: logs is a file, so mkdir -p fails.
for t in head prev; do
	cp -a "$s/w-$t" "$s/w-$t-badlogs"; rm -rf "$s/w-$t-badlogs/logs"; : >"$s/w-$t-badlogs/logs"
	job "$t" "$s/w-$t-badlogs" adp 1 2 2>/dev/null; rc=$?; exp=1; [[ $t == head ]] && exp=3; r "$t: mkdir -p of logs fails (top-level status 1)" "$exp" "$rc"
done
# Setup failure inside the setup step: make_seeds removed, cmake --build relinks it? use a broken build dir.
cp -a "$s/w-head" "$s/w-head-badbuild"; : >"$s/w-head-badbuild/build/Makefile"
job head "$s/w-head-badbuild" adp 1 2 2>"$s/badbuild.err"; r "head: broken build directory (setup step fails)" 3 $?
# Stop during libFuzzer, stderr writable and /dev/full.
for e in file /dev/full; do
	errf=$s/stop-lf.err; [[ $e == /dev/full ]] && errf=/dev/full
	FUZZ_WORK=$s/w-head "$s/head/fuzz/run_job.sh" adp 11 60 </dev/null 2>"$errf" & p=$!
	sleep 4; kill -TERM "$p"; wait "$p"; rc=$?; exp=5; [[ $e == /dev/full ]] && exp=3
	r "head: SIGTERM while libFuzzer runs, stderr $e" "$exp" "$rc"
	sleep 0.5; pgrep -f "$s/w-head/build/fuzz_adp" >/dev/null && r "  leftover libFuzzer after stop" none FOUND
done
# Stop during setup: hold the build lock so setup waits, then stop the job.
for e in file /dev/full; do
	errf=$s/stop-setup.err; [[ $e == /dev/full ]] && errf=/dev/full
	flock "$s/w-head/build.lock" sleep 30 & holder=$!
	sleep 0.5
	FUZZ_WORK=$s/w-head "$s/head/fuzz/run_job.sh" adp 12 60 </dev/null 2>"$errf" & p=$!
	sleep 1.5; kill -TERM "$p"; wait "$p"; rc=$?; exp=5; [[ $e == /dev/full ]] && exp=3
	r "head: SIGTERM during setup (lock wait), stderr $e" "$exp" "$rc"
	sleep 0.5; pgrep -fx "flock 9" >/dev/null && r "  leftover setup step after stop" none FOUND
	kill "$holder" 2>/dev/null; wait "$holder" 2>/dev/null
done
# Planted finding: seed with 0xEE first payload octet.
printf '\x00\x01\xee' >"$s/w-mut/seeds/adp/zz-planted"
job mut "$s/w-mut" adp 21 30 2>/dev/null; r "mut: planted crash input" 1 $?
ls "$s/w-mut/artifacts/adp/" | sed 's/^/  artifact: /'
printf '\x00\x01\xee' >"$s/w-mut/seeds/adp/zz-planted"
job mut "$s/w-mut" adp 22 30 2>&-; r "mut: planted crash input, stderr closed" 1 $?
echo "stderr of the setup-step failure:"; sed 's/^/  /' "$s/badbuild.err" | tail -3
echo "stderr of the libFuzzer stop:"; sed 's/^/  /' "$s/stop-lf.err"
echo "stderr of the setup stop:"; sed 's/^/  /' "$s/stop-setup.err"
