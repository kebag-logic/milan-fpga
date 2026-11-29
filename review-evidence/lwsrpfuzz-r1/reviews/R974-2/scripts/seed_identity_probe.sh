#!/usr/bin/env bash
# Build make_seeds in the three option sets and compare their outputs, to test
# run_job.sh's claim that every build writes the same seeds.
# Usage: SCRIPT CHECKOUT WORKDIR
set -euo pipefail
src=$1; work=$2; mkdir -p "$work"
declare -A opt=([default]="-DLWSRP_MILAN=OFF -DLWSRP_SCALE=OFF -DLWSRP_FUZZ_END_STATION=OFF"
  [milan-scale]="-DLWSRP_MILAN=ON -DLWSRP_SCALE=ON -DLWSRP_FUZZ_END_STATION=OFF"
  [end-station]="-DLWSRP_MILAN=OFF -DLWSRP_SCALE=ON -DLWSRP_FUZZ_END_STATION=ON")
for v in default milan-scale end-station; do
  [[ -f $work/build-$v/CMakeCache.txt ]] || cmake -S "$src/fuzz" -B "$work/build-$v" -G Ninja -DCMAKE_C_COMPILER=clang ${opt[$v]} >/dev/null
  cmake --build "$work/build-$v" -j8 --target make_seeds >/dev/null
  rm -rf "$work/seeds-$v"; "$work/build-$v/make_seeds" "$work/seeds-$v"
  (cd "$work/seeds-$v" && find . -type f | sort | xargs sha256sum) >"$work/seeds-$v.sha"
  echo "$v: $(wc -l <"$work/seeds-$v.sha") seed files, digest of list $(sha256sum <"$work/seeds-$v.sha" | cut -c1-16)"
done
cmp "$work/seeds-default.sha" "$work/seeds-milan-scale.sha" && cmp "$work/seeds-default.sha" "$work/seeds-end-station.sha" && echo "all three option sets write byte-identical seeds"
