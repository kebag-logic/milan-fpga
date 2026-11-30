#!/usr/bin/env bash
# Width of the window in which a stop leaves CMakeCache.txt without a
# Makefile: from the cache's appearance to the Makefile's, and the whole
# configure, over RUNS fresh configures.
# Usage: generate_window.sh CHECKOUT SCRATCH RUNS
set -uo pipefail
checkout=$1 scratch=$2 runs=$3
for i in $(seq 1 "$runs"); do
  b=$scratch/window-$i; rm -rf "$b"
  t0=$(date +%s%N)
  cmake -S "$checkout/fuzz" -B "$b" -DCMAKE_C_COMPILER=clang >/dev/null 2>&1 & c=$!
  while [[ ! -f $b/CMakeCache.txt ]]; do :; done; t1=$(date +%s%N)
  while [[ ! -f $b/Makefile ]]; do :; done; t2=$(date +%s%N)
  wait "$c"; t3=$(date +%s%N)
  echo "run $i: configure total $(( (t3-t0)/1000000 )) ms, cache-to-Makefile $(( (t2-t1)/1000000 )) ms"
done
