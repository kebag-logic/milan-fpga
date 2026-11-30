#!/usr/bin/env bash
# Configure and build the three fuzz option sets with the same options as
# fuzz/run_job.sh, concurrently, into WORK/build-SET.
# Usage: build_all.sh CHECKOUT WORK RECEIPT_DIR
set -uo pipefail
checkout=$1 work=$2 out=$3
mkdir -p "$work" "$out"
declare -A opts=(
  [default]="-DLWSRP_MILAN=OFF -DLWSRP_SCALE=OFF -DLWSRP_FUZZ_END_STATION=OFF"
  [milan-scale]="-DLWSRP_MILAN=ON -DLWSRP_SCALE=ON -DLWSRP_FUZZ_END_STATION=OFF"
  [end-station]="-DLWSRP_MILAN=OFF -DLWSRP_SCALE=ON -DLWSRP_FUZZ_END_STATION=ON")
for v in default milan-scale end-station; do
  ( cmake -S "$checkout/fuzz" -B "$work/build-$v" -DCMAKE_C_COMPILER=clang ${opts[$v]} >"$out/build-$v.log" 2>&1 &&
    cmake --build "$work/build-$v" -j5 >>"$out/build-$v.log" 2>&1; echo "build-$v rc=$?" >"$out/build-$v.rc" ) &
done
wait
cat "$out"/build-*.rc
