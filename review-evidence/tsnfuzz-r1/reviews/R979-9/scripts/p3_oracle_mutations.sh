#!/usr/bin/env bash
# Reviewer probe P3: does a wrong core constant fail the harness check that
# names its value (docs/FUZZING.md, "a wrong core constant cannot pass its own
# check")?
#
# Each mutant is a disposable copy of the reviewed head (git archive) with one
# core constant changed by sed. The fuzz project is built from the copy, the
# generated seeds are replayed, and each named harness then fuzzes for SECONDS.
# The checkout under review is never edited.
#
# Usage: p3_oracle_mutations.sh CHECKOUT SCRATCH RECEIPTS [SECONDS] [PARALLEL]
#   CHECKOUT  the tsn-c-stack checkout under review (read only)
#   SCRATCH   directory for the disposable mutant trees and builds
#   RECEIPTS  directory that receives p3-NAME.log and p3-summary.txt
#   SECONDS   fuzz time per harness after the seed replay, default 30
#   PARALLEL  mutants run at once, default 8
# Output: p3-summary.txt, one line per mutant and harness:
#   NAME HARNESS replay_rc=R fuzz_rc=F verdict=CAUGHT|ESCAPED|BUILD-FAILED invariant="..."
# Exit status: 0 when every mutant ran; the verdicts are in the summary.
set -uo pipefail
checkout=$(cd "$1" && pwd -P)
scratch=$2
receipts=$3
seconds=${4:-30}
parallel=${5:-8}
mkdir -p "$scratch" "$receipts"
scratch=$(cd "$scratch" && pwd -P)
receipts=$(cd "$receipts" && pwd -P)

# NAME | FILE | sed expression | harnesses that exercise the constant
mutants=$(cat <<'EOF'
adp-subtype|include/adp.h|s/^#define ADP_SUBTYPE 0xFAu/#define ADP_SUBTYPE 0xFBu/|adp
adp-cdl|include/adp.h|s/^#define ADP_CONTROL_DATA_LENGTH 56u/#define ADP_CONTROL_DATA_LENGTH 57u/|adp
adp-available-3|include/adp.h|s/^#define ADP_MSG_ENTITY_AVAILABLE 0u/#define ADP_MSG_ENTITY_AVAILABLE 3u/|adp
adp-departing-4|include/adp.h|s/^#define ADP_MSG_ENTITY_DEPARTING 1u/#define ADP_MSG_ENTITY_DEPARTING 4u/|adp
adp-swap-available-departing|include/adp.h|s/^#define ADP_MSG_ENTITY_AVAILABLE 0u/#define ADP_MSG_ENTITY_AVAILABLE 1u/;s/^#define ADP_MSG_ENTITY_DEPARTING 1u/#define ADP_MSG_ENTITY_DEPARTING 0u/|adp
adp-multicast|include/adp.h|s/^#define ADP_MULTICAST_MAC 0x91E0F0010000ull/#define ADP_MULTICAST_MAC 0x91E0F0010001ull/|adp
acmp-subtype|include/acmp.h|s/^#define ACMP_SUBTYPE 0xFCu/#define ACMP_SUBTYPE 0xFDu/|acmp acmp_adp
acmp-cdl|include/acmp.h|s/^#define ACMP_CONTROL_DATA_LENGTH 44u/#define ACMP_CONTROL_DATA_LENGTH 45u/|acmp acmp_adp
acmp-probe-14|include/acmp.h|s/^#define ACMP_MSG_PROBE_TX_COMMAND 0u/#define ACMP_MSG_PROBE_TX_COMMAND 14u/|acmp acmp_adp
acmp-probe-15|include/acmp.h|s/^#define ACMP_MSG_PROBE_TX_COMMAND 0u/#define ACMP_MSG_PROBE_TX_COMMAND 15u/|acmp acmp_adp
acmp-bind-response-15|include/acmp.h|s/^#define ACMP_MSG_BIND_RX_RESPONSE 7u/#define ACMP_MSG_BIND_RX_RESPONSE 15u/|acmp acmp_adp
acmp-ethertype|include/acmp.h|s/^#define ACMP_ETHERTYPE 0x22F0u/#define ACMP_ETHERTYPE 0x22F1u/|acmp acmp_adp
maap-swap-probe-announce|include/maap.h|s/MAAP_MSG_PROBE = 1, MAAP_MSG_DEFEND = 2, MAAP_MSG_ANNOUNCE = 3/MAAP_MSG_ANNOUNCE = 1, MAAP_MSG_DEFEND = 2, MAAP_MSG_PROBE = 3/|maap
maap-swap-defend-announce|include/maap.h|s/MAAP_MSG_PROBE = 1, MAAP_MSG_DEFEND = 2, MAAP_MSG_ANNOUNCE = 3/MAAP_MSG_PROBE = 1, MAAP_MSG_ANNOUNCE = 2, MAAP_MSG_DEFEND = 3/|maap
maap-multicast|include/maap.h|s/^#define MAAP_MULTICAST UINT64_C(0x91e0f000ff00)/#define MAAP_MULTICAST UINT64_C(0x91e0f000ff01)/|maap
maap-probe-base-550|include/maap.h|s/^#define MAAP_PROBE_BASE_MS 500u/#define MAAP_PROBE_BASE_MS 550u/|maap
EOF
)

run_mutant() { # NAME FILE SED HARNESSES
	local name=$1 file=$2 expr=$3 harnesses=$4
	local tree=$scratch/$name/tree work=$scratch/$name/work log=$receipts/p3-$name.log
	rm -rf "$scratch/$name"
	mkdir -p "$tree" "$work"
	git -C "$checkout" archive HEAD | tar -x -C "$tree"
	{
		echo "== mutant $name: sed -i '$expr' $file"
		sed -i "$expr" "$tree/$file"
		(cd "$tree" && diff -u <(git -C "$checkout" show "HEAD:$file") "$file")
	} >"$log" 2>&1
	if cmp -s <(git -C "$checkout" show "HEAD:$file") "$tree/$file"; then
		echo "$name - verdict=NOT-APPLIED" >"$scratch/$name/summary"
		return
	fi
	if ! { cmake -S "$tree/fuzz" -B "$work/build" -DCMAKE_C_COMPILER=clang &&
		cmake --build "$work/build" -j2 && "$work/build/make_seeds" "$work/seeds"; } >>"$log" 2>&1; then
		echo "$name - verdict=BUILD-FAILED" >"$scratch/$name/summary"
		return
	fi
	: >"$scratch/$name/summary"
	local harness
	for harness in $harnesses; do
		mkdir -p "$work/corpus-$harness" "$work/artifacts-$harness"
		echo "== $harness: replay generated seeds" >>"$log"
		"$work/build/fuzz_$harness" -runs=0 -artifact_prefix="$work/artifacts-$harness/replay-" \
			"$work/seeds/$harness" >"$work/replay-$harness.log" 2>&1
		local replay_rc=$? fuzz_rc=-
		cat "$work/replay-$harness.log" >>"$log"
		if ((replay_rc == 0)); then
			echo "== $harness: fuzz $seconds s, seed 1" >>"$log"
			cp "$work/seeds/$harness"/* "$work/corpus-$harness/"
			"$work/build/fuzz_$harness" -seed=1 -max_total_time="$seconds" -timeout=25 \
				-dict="$tree/fuzz/avtp_control.dict" -artifact_prefix="$work/artifacts-$harness/fuzz-" \
				"$work/corpus-$harness" >"$work/fuzz-$harness.log" 2>&1
			fuzz_rc=$?
			# Keep the receipt small: the head and the tail of the libFuzzer log.
			{ head -n 5 "$work/fuzz-$harness.log"; echo "[...]"; tail -n 40 "$work/fuzz-$harness.log"; } >>"$log"
		fi
		local invariant verdict=ESCAPED
		invariant=$(grep -h -m1 'fuzz invariant broken\|ERROR: AddressSanitizer\|runtime error\|Assertion' \
			"$work/replay-$harness.log" "$work/fuzz-$harness.log" 2>/dev/null | head -n 1)
		if ((replay_rc != 0)) || [[ $fuzz_rc != 0 ]]; then verdict=CAUGHT; fi
		echo "$name $harness replay_rc=$replay_rc fuzz_rc=$fuzz_rc verdict=$verdict invariant=\"$invariant\"" \
			>>"$scratch/$name/summary"
	done
}

running=0
while IFS='|' read -r name file expr harnesses; do
	[[ -n $name ]] || continue
	run_mutant "$name" "$file" "$expr" "$harnesses" &
	((++running % parallel == 0)) && wait
done <<<"$mutants"
wait

: >"$receipts/p3-summary.txt"
while IFS='|' read -r name _; do
	[[ -n $name ]] || continue
	cat "$scratch/$name/summary" >>"$receipts/p3-summary.txt"
done <<<"$mutants"
cat "$receipts/p3-summary.txt"
