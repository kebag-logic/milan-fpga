#!/usr/bin/env bash
# Reviewer probe P1: build the fuzz project at the reviewed head with the
# commands of docs/FUZZING.md, write the generated seeds, replay every seed
# through its harness, and run the capture importer's self-test.
#
# Usage: p1_build_replay.sh CHECKOUT WORK RECEIPTS
#   CHECKOUT  the tsn-c-stack checkout under review (read only)
#   WORK      a scratch directory outside the checkout (FUZZ_WORK)
#   RECEIPTS  directory that receives p1-*.log and p1-status.txt
# Exit status: 0 if every step exited 0, 1 otherwise.
set -uo pipefail
checkout=$1
work=$2
receipts=$3
mkdir -p "$work" "$receipts"
status=$receipts/p1-status.txt
: >"$status"
fail=0

step() { # NAME COMMAND...
	local name=$1
	shift
	"$@" >"$receipts/p1-$name.log" 2>&1
	local rc=$?
	echo "$name rc=$rc" >>"$status"
	((rc == 0)) || fail=1
}

step configure cmake -S "$checkout/fuzz" -B "$work/build" -DCMAKE_C_COMPILER=clang
step build cmake --build "$work/build" -j16
step make_seeds "$work/build/make_seeds" "$work/seeds"
(cd "$work/seeds" && find . -type f | LC_ALL=C sort | xargs sha256sum) >"$receipts/p1-seed-hashes.txt"
for harness in adp acmp acmp_adp maap; do
	step "replay-$harness" "$work/build/fuzz_$harness" -runs=0 "$work/seeds/$harness"
done
step import-selftest python3 -I "$checkout/fuzz/import_pcap.py" --self-test
cat "$status"
exit "$fail"
