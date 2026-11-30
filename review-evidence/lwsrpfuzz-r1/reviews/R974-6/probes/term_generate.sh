#!/usr/bin/env bash
# C1 with the documented stop (C4, SIGTERM to the job script): send it the
# moment the job's first configure has saved CMakeCache.txt, then restart the
# job on the same FUZZ_WORK. Up to TRIES fresh attempts.
# Usage: term_generate.sh CHECKOUT SCRATCH TRIES
set -uo pipefail
checkout=$1 scratch=$2 tries=$3
for i in $(seq 1 "$tries"); do
  work=$scratch/term-gen-$i; rm -rf "$work"; mkdir -p "$work"
  b=$work/build-default
  FUZZ_WORK=$work "$checkout/fuzz/run_job.sh" mrpdu 41 2 default >/dev/null 2>"$work.err1" & job=$!
  while [[ ! -f $b/CMakeCache.txt ]] && kill -0 "$job" 2>/dev/null; do :; done
  kill -TERM "$job"; rc1=0; wait "$job" || rc1=$?
  mk=$([[ -f $b/Makefile ]] && echo present || echo absent)
  rc2=0; FUZZ_WORK=$work "$checkout/fuzz/run_job.sh" mrpdu 42 2 default >/dev/null 2>"$work.err2" || rc2=$?
  echo "try $i: stopped job exit $rc1, Makefile $mk, restart exit $rc2$( ((rc2==3)) && echo "; restart stderr: $(tail -2 "$work.err2" | sed "s#$checkout#CHECKOUT#g" | tr '\n' ' ')")"
  ((rc2 == 3)) && break
done
