#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Reviewer probe: what fuzz/run_job.sh's one-FUZZ_WORK-per-checkout guard
# refuses and accepts.
#
# Usage: checkout_guard_probe.sh CHECKOUT SCRATCH_DIR
# Makes a second clone of CHECKOUT's HEAD and a symlink to CHECKOUT under
# SCRATCH_DIR (CHECKOUT is never edited), then runs 1-second mrpdu jobs:
#   1. the second clone with a FUZZ_WORK whose default build is CHECKOUT's;
#   2. the second clone with an option set that FUZZ_WORK has not built yet;
#   3. CHECKOUT with a build configured through the symlink, absolute -S;
#   4. CHECKOUT with a build configured by doc/fuzzing.md's commands, run from
#      the repository root entered through the symlink.
# Prints each job's exit status and the CMAKE_HOME_DIRECTORY each build holds.
set -u
checkout=$(cd "$1" && pwd -P)
scratch=$2
other=$scratch/other
link=$scratch/link
rm -rf "$other" "$link" "$scratch"/guard-w*
git clone -q --no-hardlinks "$checkout" "$other"
git -C "$other" checkout -q "$(git -C "$checkout" rev-parse HEAD)"
ln -s "$checkout" "$link"
job() { FUZZ_WORK=$1 "$2/fuzz/run_job.sh" mrpdu "$3" 1 "$4" >/dev/null 2>"$scratch/guard.err"; echo "exit $?: $(tail -n2 "$scratch/guard.err" | tr '\n' ' ')"; }
home() { grep '^CMAKE_HOME_DIRECTORY' "$1/CMakeCache.txt"; }

mkdir -p "$scratch/guard-w1"
job "$scratch/guard-w1" "$checkout" 11 default >/dev/null
echo "1. second clone, default built by the checkout: $(job "$scratch/guard-w1" "$other" 12 default)"
echo "2. second clone, end-station not yet built: $(job "$scratch/guard-w1" "$other" 13 end-station)"
echo "   builds: $(home "$scratch/guard-w1/build-default") ; $(home "$scratch/guard-w1/build-end-station")"
mkdir -p "$scratch/guard-w3"
cmake -S "$link/fuzz" -B "$scratch/guard-w3/build-default" -DCMAKE_C_COMPILER=clang >/dev/null
echo "3. build configured through the symlink, absolute -S ($(home "$scratch/guard-w3/build-default")): $(job "$scratch/guard-w3" "$checkout" 14 default)"
mkdir -p "$scratch/guard-w4"
(cd "$link" && cmake -S fuzz -B "$scratch/guard-w4/build-default" -DCMAKE_C_COMPILER=clang >/dev/null)
echo "4. doc commands from the root entered through the symlink ($(home "$scratch/guard-w4/build-default")): $(job "$scratch/guard-w4" "$checkout" 15 default)"
