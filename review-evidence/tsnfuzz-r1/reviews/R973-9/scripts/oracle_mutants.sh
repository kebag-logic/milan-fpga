#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Oracle-independence probe for the fuzz harnesses' sent-frame checks.
#
# For each core-constant mutant below, exports the given commit of the
# repository (git archive, never touching the checkout), applies the one-line
# mutation to a core header, builds the fuzz project with Clang, generates the
# seeds and runs each affected harness for at most SECONDS on them. A mutant
# is KILLED when the harness stops with "fuzz invariant broken" or a sanitizer
# report, and SURVIVED when the run ends cleanly. The unmutated "control" row
# must survive. Running the same list at the parent of the reviewed delta and
# at the reviewed head shows which kills the delta added.
#
# Usage: oracle_mutants.sh REPO COMMIT OUTDIR [SECONDS] [PARALLEL] [ONLY]
# ONLY, a regular expression, keeps the mutants whose name matches it.
# Output: OUTDIR/results.tsv (commit, mutant, harness, rc, verdict, first
# failure line) and OUTDIR/logs/MUTANT-HARNESS.log; the build trees go under
# OUTDIR/trees and may be deleted afterwards.
set -euo pipefail
repo=$1 commit=$2 out=$3 seconds=${4:-60} parallel=${5:-8} only=${6:-.}
mkdir -p "$out/trees" "$out/logs"

# name|header|sed expression|harnesses
mutants='control|include/adp.h|s/^//|fuzz_adp fuzz_acmp fuzz_acmp_adp fuzz_maap
adp_subtype|include/adp.h|s/^#define ADP_SUBTYPE 0xFAu/#define ADP_SUBTYPE 0xFBu/|fuzz_adp
adp_cdl|include/adp.h|s/^#define ADP_CONTROL_DATA_LENGTH 56u/#define ADP_CONTROL_DATA_LENGTH 55u/|fuzz_adp
adp_frame_bytes|include/adp.h|s/^#define ADP_FRAME_BYTES 82u/#define ADP_FRAME_BYTES 84u/|fuzz_adp
adp_departing|include/adp.h|s/^#define ADP_MSG_ENTITY_DEPARTING 1u/#define ADP_MSG_ENTITY_DEPARTING 2u/|fuzz_adp
acmp_subtype|include/acmp.h|s/^#define ACMP_SUBTYPE 0xFCu/#define ACMP_SUBTYPE 0xFDu/|fuzz_acmp fuzz_acmp_adp
acmp_cdl|include/acmp.h|s/^#define ACMP_CONTROL_DATA_LENGTH 44u/#define ACMP_CONTROL_DATA_LENGTH 45u/|fuzz_acmp fuzz_acmp_adp
acmp_frame_bytes|include/acmp.h|s/^#define ACMP_FRAME_BYTES 70u/#define ACMP_FRAME_BYTES 72u/|fuzz_acmp fuzz_acmp_adp
acmp_probe_cmd|include/acmp.h|s/^#define ACMP_MSG_PROBE_TX_COMMAND 0u/#define ACMP_MSG_PROBE_TX_COMMAND 14u/|fuzz_acmp fuzz_acmp_adp
maap_frame_bytes|include/maap.h|s/^#define MAAP_FRAME_BYTES 60u/#define MAAP_FRAME_BYTES 64u/|fuzz_maap
maap_defend_announce|include/maap.h|s/MAAP_MSG_DEFEND = 2, MAAP_MSG_ANNOUNCE = 3/MAAP_MSG_DEFEND = 3, MAAP_MSG_ANNOUNCE = 2/|fuzz_maap'

one() {
	local name=$1 header=$2 expr=$3 harnesses=$4
	local tree=$out/trees/$name
	rm -rf "$tree"
	mkdir -p "$tree"
	git -C "$repo" archive "$commit" | tar -x -C "$tree"
	if [[ $name != control ]]; then
		cp "$tree/$header" "$tree/$header.orig"
		sed -i "$expr" "$tree/$header"
		local changed
		changed=$(diff "$tree/$header.orig" "$tree/$header" | grep -c '^>' || true)
		if [[ $changed != 1 ]]; then
			printf '%s\t%s\t-\t-\tNOT_APPLIED\t%s lines changed\n' "$commit" "$name" "$changed" >>"$out/results.tsv"
			return 0
		fi
	fi
	if ! { cmake -S "$tree/fuzz" -B "$tree/build" -DCMAKE_C_COMPILER=clang && cmake --build "$tree/build" -j2; } \
		>"$out/logs/$name-build.log" 2>&1; then
		printf '%s\t%s\t-\t-\tBUILD_FAILED\tsee logs/%s-build.log\n' "$commit" "$name" "$name" >>"$out/results.tsv"
		return 0
	fi
	"$tree/build/make_seeds" "$tree/seeds" >/dev/null
	for h in $harnesses; do
		local short=${h#fuzz_} rc=0
		mkdir -p "$tree/corpus-$short" "$tree/art-$short"
		cp "$tree/seeds/$short"/* "$tree/corpus-$short/" 2>/dev/null || true
		ASAN_OPTIONS=detect_leaks=1 "$tree/build/$h" -seed=1 -max_total_time="$seconds" -timeout=25 \
			-dict="$tree/fuzz/avtp_control.dict" -artifact_prefix="$tree/art-$short/" \
			"$tree/corpus-$short" >"$out/logs/$name-$short.log" 2>&1 || rc=$?
		local first verdict
		first=$(grep -m1 -E 'fuzz invariant broken|ERROR: (Address|Undefined|libFuzzer)|runtime error' \
			"$out/logs/$name-$short.log" || true)
		if ((rc == 0)); then verdict=SURVIVED; else verdict=KILLED; fi
		printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$commit" "$name" "$short" "$rc" "$verdict" "$first" >>"$out/results.tsv"
	done
}
export -f one
export out commit repo seconds

: >"$out/results.tsv"
printf '%s\n' "$mutants" | grep -E "^($only)\\|" | tr '\n' '\0' |
	xargs -0 -P "$parallel" -I{} bash -c 'IFS="|" read -r n h e hs <<<"$1"; one "$n" "$h" "$e" "$hs"' _ {}
sort -o "$out/results.tsv" "$out/results.tsv"
cat "$out/results.tsv"
