#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Mutation probes for the receive-path fuzz harnesses (kebag-logic/lwSRP#24).
#
# Usage: probes/mutants.sh SOURCE_CHECKOUT WORK_DIR SECONDS
# Exports the checkout's HEAD into WORK_DIR/mut-NAME once per planted defect,
# applies one sed edit to a library source, builds the default fuzz project,
# and runs the harness that should catch it, from the PR's own seeds, for at
# most SECONDS. Each mutant writes WORK_DIR/mut-NAME.log and a summary line
# "NAME rc=RC detected=yes|no first-report=..." to stdout. A mutant counts as
# detected when libFuzzer exits non-zero with a sanitizer report or a harness
# invariant message. The checkout itself is never modified.
set -euo pipefail
[[ $# -eq 3 ]] || { echo "usage: $0 SOURCE_CHECKOUT WORK_DIR SECONDS" >&2; exit 2; }
src=$1 work=$2 seconds=$3
mkdir -p "$work"

# NAME@FILE@SED EXPRESSION@HARNESS@EXPECTED REPORT
mutants=(
  "oob-read@src/core/mrp_pdu.c@s/if (need > end - off) {/if (need > end - off + 1u) {/@mrpdu@heap-buffer-overflow"
  "deliver-on-reject@src/core/mrp_pdu.c@s/int r = parse_pass(pdu, len, ops, NULL, NULL, NULL);/int r = parse_pass(pdu, len, ops, on_attr, on_leaveall, ctx);/@mrpdu@a rejected MRPDU delivers nothing"
  "rx-while-retained@src/core/mrp_mad.c@/^int mrp_rx(/,/return -SHLAN_ERROR_INVALID/s/ || priv_of(app)->ports\[port_id\].prepared_pdu)) {/)) {/@msrp@a port holding a refused PDU refuses receive"
  "destroy-leak@src/core/mrp_mad.c@/^void mrp_app_destroy/,/^}/{/shlan_timer_remove(&a->leave_timer);/{n;s/shlan_free(a);/(void)a;/}}@mvrp@destroy frees every allocation"
  "send-overlong@src/core/mrp_mad.c@s/int r = send(ctx, port_id, ps->prepared_pdu, ps->prepared_len);/int r = send(ctx, port_id, ps->prepared_pdu, ps->prepared_len + 1u);/@mmrp@sent MRPDU"
)

seeds=$work/seeds
run_one() {
  local name file expr harness expect
  IFS='@' read -r name file expr harness expect <<<"$1"
  local tree=$work/mut-$name log=$work/mut-$name.log
  rm -rf "$tree"; mkdir -p "$tree"
  git -C "$src" archive HEAD | tar -x -C "$tree"
  local before; before=$(sha256sum "$tree/$file" | cut -d' ' -f1)
  sed -i "$expr" "$tree/$file"
  local after; after=$(sha256sum "$tree/$file" | cut -d' ' -f1)
  if [[ $before == "$after" ]]; then
    echo "$name rc=NA detected=PLANT-FAILED (sed matched nothing)"; return
  fi
  cmake -S "$tree/fuzz" -B "$tree/build" -DCMAKE_C_COMPILER=clang >"$log" 2>&1
  cmake --build "$tree/build" -j4 >>"$log" 2>&1
  local corpus=$tree/corpus; mkdir -p "$corpus" "$tree/artifacts"
  cp "$seeds/$harness"/* "$corpus/"
  set +e
  ASAN_OPTIONS=quarantine_size_mb=64:detect_leaks=1 \
    "$tree/build/fuzz_$harness" -seed=1 -max_total_time="$seconds" -timeout=25 -rss_limit_mb=1024 \
    -dict="$tree/fuzz/mrpdu.dict" -artifact_prefix="$tree/artifacts/" "$corpus" >>"$log" 2>&1
  local rc=$?
  set -e
  local first; first=$(grep -m1 -E "ERROR: AddressSanitizer|runtime error|fuzz invariant broken|ERROR: LeakSanitizer" "$log" || true)
  local det=no
  if [[ $rc -ne 0 ]] && grep -q -- "$expect" "$log"; then det=yes; fi
  echo "$name rc=$rc detected=$det expected='$expect' first-report='${first}'"
}

# The seeds come from an unmutated default build of the same head.
if [[ ! -d $seeds ]]; then
  base=$work/base; rm -rf "$base"; mkdir -p "$base"
  git -C "$src" archive HEAD | tar -x -C "$base"
  cmake -S "$base/fuzz" -B "$base/build" -DCMAKE_C_COMPILER=clang >/dev/null
  cmake --build "$base/build" -j4 >/dev/null
  "$base/build/make_seeds" "$seeds"
fi

pids=()
for m in "${mutants[@]}"; do
  run_one "$m" >"$work/$(cut -d'@' -f1 <<<"$m").summary" &
  pids+=($!)
done
for p in "${pids[@]}"; do wait "$p"; done
cat "$work"/*.summary
