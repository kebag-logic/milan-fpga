#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Oracle-independence probe for the receive-path fuzz harnesses.
#
# Usage: probe_oracles.sh CHECKOUT WORK
#   CHECKOUT  a tsn-c-stack checkout at the reviewed head (read only)
#   WORK      an empty scratch directory for the planted copies and builds
#
# Each plant copies the checkout, changes one core line, rebuilds the fuzz
# project and replays the generated seeds through the harness that owns the
# check. DETECTED means the replay aborted; MISSED means it exited 0, so the
# harness check could not see the planted defect. Prints one line per plant.
set -euo pipefail
checkout=$(realpath "$1")
work=$(realpath -m "$2")
mkdir -p "$work"

# name | file | sed expression | harness
plants=(
	"V1-acmp-ethertype|include/acmp.h|s/^#define ACMP_ETHERTYPE 0x22F0u/#define ACMP_ETHERTYPE 0x22F1u/|acmp"
	"V2-adp-ethertype|include/adp.h|s/^#define ADP_ETHERTYPE 0x22F0u/#define ADP_ETHERTYPE 0x22F1u/|adp"
	"V3-maap-version-0|src/maap.c|s/f\\[16\\] = 0x08u;/f[16] = 0x00u;/|maap"
	"V4-acmp-no-resp-20s|include/acmp.h|s/^#define ACMP_TMR_NO_RESP_MS 200u/#define ACMP_TMR_NO_RESP_MS 20000u/|acmp"
)

run_plant() {
	local name=$1 file=$2 expr=$3 harness=$4
	local tree=$work/$name
	rm -rf "$tree"
	mkdir -p "$tree"
	(cd "$checkout" && git archive HEAD) | tar -x -C "$tree"
	sed -i "$expr" "$tree/$file"
	if cmp -s "$checkout/$file" "$tree/$file"; then
		echo "$name NOT-APPLIED"
		return
	fi
	cmake -S "$tree/fuzz" -B "$tree/build" -DCMAKE_C_COMPILER=clang >/dev/null
	cmake --build "$tree/build" -j2 >/dev/null
	"$tree/build/make_seeds" "$tree/seeds" >/dev/null
	if "$tree/build/fuzz_$harness" -runs=0 "$tree/seeds/$harness" >"$tree/replay.log" 2>&1; then
		echo "$name MISSED (seed replay of fuzz_$harness exited 0)"
	else
		echo "$name DETECTED: $(grep -m1 -E 'fuzz invariant broken|ERROR:' "$tree/replay.log")"
	fi
}

for p in "${plants[@]}"; do
	IFS='|' read -r name file expr harness <<<"$p"
	run_plant "$name" "$file" "$expr" "$harness" &
done
wait
