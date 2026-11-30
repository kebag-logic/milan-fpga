#!/usr/bin/env bash
# C1 ("a job ended at any moment, by any means ... FUZZ_WORK stays usable"):
# end the job's first configure with SIGKILL right after CMake saved
# CMakeCache.txt, before the generator wrote the Makefiles, then restart the
# job on the same FUZZ_WORK. Case R removes the Makefile from a complete build
# directory, the state a kill inside the generate step leaves.
# Usage: kill_generate.sh CHECKOUT SCRATCH
set -uo pipefail
checkout=$1 scratch=$2
work=$scratch/kill-gen; rm -rf "$work"; mkdir -p "$work"
b=$work/build-default
cmake -S "$checkout/fuzz" -B "$b" -DCMAKE_C_COMPILER=clang -DLWSRP_MILAN=OFF -DLWSRP_SCALE=OFF -DLWSRP_FUZZ_END_STATION=OFF >/dev/null 2>&1 & c=$!
while [[ ! -f $b/CMakeCache.txt ]] && kill -0 "$c" 2>/dev/null; do :; done
kill -KILL "$c" 2>/dev/null; wait "$c" 2>/dev/null
echo "after SIGKILL: CMakeCache.txt $([[ -f $b/CMakeCache.txt ]] && echo present || echo absent), Makefile $([[ -f $b/Makefile ]] && echo present || echo absent)"
rc=0; FUZZ_WORK=$work "$checkout/fuzz/run_job.sh" mrpdu 31 2 default >"$scratch/K.out" 2>"$scratch/K.err" || rc=$?
echo "restart on that FUZZ_WORK: exit $rc; stderr tail: $(tail -2 "$scratch/K.err" | sed "s#$checkout#CHECKOUT#g;s#$scratch#SCRATCH#g" | tr '\n' ' ')"
# Case R
rm -f "$b/Makefile"
rc=0; FUZZ_WORK=$work "$checkout/fuzz/run_job.sh" mrpdu 32 2 default >"$scratch/R.out" 2>"$scratch/R.err" || rc=$?
echo "R, Makefile removed after a complete build, restart: exit $rc; stderr tail: $(tail -2 "$scratch/R.err" | sed "s#$checkout#CHECKOUT#g;s#$scratch#SCRATCH#g" | tr '\n' ' ')"
rc=0; FUZZ_WORK=$work "$checkout/fuzz/run_job.sh" mrpdu 33 2 default >/dev/null 2>"$scratch/R2.err" || rc=$?
echo "R, second restart: exit $rc"
