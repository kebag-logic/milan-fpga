#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Probe P5: the prior round's F1 cases on a built FUZZ_WORK.
# Usage: p5_prior_f1_cases.sh HEAD_TREE PREV_TREE WARM_FUZZ_WORK SCRATCH
#   HEAD_TREE / PREV_TREE  extracted trees whose fuzz/run_job.sh is the
#   exact head's and the previous head's; WARM_FUZZ_WORK a built FUZZ_WORK
#   for HEAD_TREE (copied, never changed). Prints "tree case exit inputs".
set -u
ht=$1 pt=$2 warm=$3 s=$4; mkdir -p "$s"
for t in head prev; do
	tree=$ht; [[ $t == prev ]] && tree=$pt
	: >"$s/$t-plainfile"
	rc=0; FUZZ_WORK=$s/$t-plainfile "$tree/fuzz/run_job.sh" adp 3 2 </dev/null 2>/dev/null || rc=$?
	echo "$t E1 FUZZ_WORK names a regular file: exit $rc"
	rm -rf "$s/$t-e3"; cp -a "$warm" "$s/$t-e3"; : >"$s/$t-e3/logs/adp-9.log"; chmod 444 "$s/$t-e3/logs/adp-9.log"
	rc=0; FUZZ_WORK=$s/$t-e3 "$tree/fuzz/run_job.sh" adp 9 2 </dev/null 2>"$s/$t-e3.err" || rc=$?
	echo "$t E3 job log not writable after setup: exit $rc; inputs $(ls "$s/$t-e3/artifacts/adp" | grep -c '^9-'); $(grep -o 'line [0-9]*: [^:]*: Permission denied' "$s/$t-e3.err" | sed 's#/.*/##')"
done
