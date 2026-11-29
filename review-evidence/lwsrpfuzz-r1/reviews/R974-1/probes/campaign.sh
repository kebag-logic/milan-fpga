#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Reviewer campaign for the receive-path fuzz harnesses (kebag-logic/lwSRP#24).
#
# Usage: probes/campaign.sh SOURCE_CHECKOUT WORK_DIR SECONDS ENDSTATION_BUILD
# Starts the eight lines of fuzz/fuzz-jobs.txt at once through the PR's own
# fuzz/run_job.sh on a fresh FUZZ_WORK (so the first-use build, seeding and
# lock run concurrently), each for SECONDS with seeds 101..108. It also runs
# the four harnesses of ENDSTATION_BUILD (a fuzz build configured with
# LWSRP_SCALE and the five end-station switches) from the same seeds, with the
# job script's libFuzzer flags. Prints one "NAME rc=RC" line per job; the
# libFuzzer logs stay under WORK_DIR.
set -euo pipefail
[[ $# -eq 4 ]] || { echo "usage: $0 SOURCE_CHECKOUT WORK_DIR SECONDS ENDSTATION_BUILD" >&2; exit 2; }
src=$1 work=$2 seconds=$3 es=$4
export FUZZ_WORK=$work/fuzzwork
mkdir -p "$work"
rm -rf "$FUZZ_WORK"

pids=() names=()
seed=101
while read -r script harness _ secs variant; do
  [[ $script == fuzz/run_job.sh ]] || continue
  [[ $secs == 1200 ]] || { echo "unexpected job line" >&2; exit 1; }
  name=$variant-$harness
  { set +e; ( cd "$src" && fuzz/run_job.sh "$harness" "$seed" "$seconds" "$variant" ); echo $? >"$work/$name.rc"; } &
  pids+=($!) names+=("$name")
  seed=$((seed + 1))
done < <(grep -v '^#' "$src/fuzz/fuzz-jobs.txt")

# The end-station build waits for the job script's seeds.
(
  for _ in $(seq 600); do [[ -d $FUZZ_WORK/seeds/mmrp ]] && break; sleep 1; done
  sleep 5
  ep=()
  for h in mrpdu msrp mvrp mmrp; do
    c=$work/endstation/corpus/$h a=$work/endstation/artifacts/$h
    mkdir -p "$c" "$a"
    cp "$FUZZ_WORK/seeds/$h"/* "$c/"
    ( set +e
      ASAN_OPTIONS=quarantine_size_mb=64:detect_leaks=1 "$es/fuzz_$h" -seed=201 -max_total_time="$seconds" \
        -timeout=25 -rss_limit_mb=2048 -dict="$src/fuzz/mrpdu.dict" -artifact_prefix="$a/" "$c" \
        >"$work/endstation-$h.log" 2>&1
      echo $? >"$work/endstation-$h.rc" ) &
    ep+=($!)
  done
  for p in "${ep[@]}"; do wait "$p"; done
) &
pids+=($!)

for p in "${pids[@]}"; do wait "$p" || true; done
for n in "${names[@]}" endstation-mrpdu endstation-msrp endstation-mvrp endstation-mmrp; do
  echo "$n rc=$(cat "$work/$n.rc" 2>/dev/null || echo missing)"
done
