#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Reviewer build and smoke of the fuzz harnesses at the reviewed head.
# Usage: build_and_smoke.sh CHECKOUT SCRATCH RECEIPTS
#   Builds the three option sets with Clang and -Werror, runs the importer
#   self-test and the local documentation checks, writes each build's
#   generated seeds and compares them, then runs all twelve harness and
#   option-set pairs for 60 s at once from those seeds.
# This is the same command sequence the reviewer ran inline; receipts land in
# RECEIPTS (build-*.log, import-selftest.log, doc-checks.log,
# make_seeds_across_builds.log, smoke/*.log, smoke_summary.log).
set -u
C=$1; S=$2; R=$3
mkdir -p "$S" "$R/smoke"
declare -A OPTS=(
    [default]="-DLWSRP_MILAN=OFF -DLWSRP_SCALE=OFF -DLWSRP_FUZZ_END_STATION=OFF"
    [milan-scale]="-DLWSRP_MILAN=ON -DLWSRP_SCALE=ON -DLWSRP_FUZZ_END_STATION=OFF"
    [end-station]="-DLWSRP_MILAN=OFF -DLWSRP_SCALE=ON -DLWSRP_FUZZ_END_STATION=ON"
)
SETS="default milan-scale end-station"
for v in $SETS; do
    # shellcheck disable=SC2086 # the option list is split on purpose
    ( cmake -S "$C/fuzz" -B "$S/build-$v" -DCMAKE_C_COMPILER=clang ${OPTS[$v]} -DCMAKE_C_FLAGS=-Werror \
        && cmake --build "$S/build-$v" -j5 ) >"$R/build-$v.log" 2>&1 &
done
( cd "$C" && python3 fuzz/import_pcap.py --self-test; echo "rc=$?" ) >"$R/import-selftest.log" 2>&1
( cd "$C" && for c in "doc/tools/check_sentences.py" "doc/tools/check_references.py" \
    "doc/tools/check_references.py --self-test"; do
    # shellcheck disable=SC2086
    python3 $c; echo "rc=$? $c"
done ) >"$R/doc-checks.log" 2>&1
wait

for v in $SETS; do
    rm -rf "$S/seeds-$v"
    "$S/build-$v/make_seeds" "$S/seeds-$v" >/dev/null 2>&1
    (cd "$S/seeds-$v" && find . -type f | sort | xargs sha256sum) >"$S/seeds-$v.sha"
done
for v in milan-scale end-station; do
    cmp -s "$S/seeds-default.sha" "$S/seeds-$v.sha" && echo "$v identical to default" || echo "$v DIFFERS from default"
done | tee "$R/make_seeds_across_builds.log"

for v in $SETS; do
    for h in mrpdu msrp mvrp mmrp; do
        d=$S/smoke/$v-$h
        rm -rf "$d"; mkdir -p "$d/corpus" "$d/art"
        cp "$S/seeds-$v/$h/"* "$d/corpus/"
        ( ASAN_OPTIONS=quarantine_size_mb=64:detect_leaks=1 "$S/build-$v/fuzz_$h" -seed=97 -max_total_time=60 \
            -timeout=25 -rss_limit_mb=2048 -dict="$C/fuzz/mrpdu.dict" -artifact_prefix="$d/art/" "$d/corpus" \
            >"$R/smoke/$v-$h.log" 2>&1
          echo $? >"$R/smoke/$v-$h.rc" ) &
    done
done
wait
for f in "$R"/smoke/*.rc; do
    b=$(basename "$f" .rc)
    echo "$b rc=$(cat "$f") $(grep -a '^Done' "$R/smoke/$b.log") artifacts=$(ls "$S/smoke/$b/art" | wc -l)"
done | tee "$R/smoke_summary.log"
