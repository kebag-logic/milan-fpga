#!/usr/bin/env bash
# Reviewer probe P2: the exit-status and stop contract of fuzz/run_job.sh
# (docs/FUZZING.md, Run and Stops), observed from outside the script.
#
# Usage: p2_job_contract.sh CHECKOUT MUTANT_TREE SCRATCH RECEIPTS
#   CHECKOUT     the tsn-c-stack checkout under review (read only)
#   MUTANT_TREE  a copy of the head whose core breaks a harness invariant on
#                the generated seeds (probe P3's adp-subtype tree), for the
#                finding case
#   SCRATCH      directory for the disposable FUZZ_WORK trees
#   RECEIPTS     directory that receives p2-summary.txt and p2-*.log
# Output: p2-summary.txt, one line per case: CASE want=W got=G PASS|FAIL.
# Exit status: 0 if every case passed, 1 otherwise.
set -uo pipefail
checkout=$(cd "$1" && pwd -P)
mutant=$(cd "$2" && pwd -P)
scratch=$3
receipts=$4
mkdir -p "$scratch" "$receipts"
scratch=$(cd "$scratch" && pwd -P)
receipts=$(cd "$receipts" && pwd -P)
job=$checkout/fuzz/run_job.sh
summary=$receipts/p2-summary.txt
: >"$summary"
fail=0

record() { # CASE WANT GOT [NOTE]
	local verdict=PASS
	[[ $2 == "$3" ]] || { verdict=FAIL; fail=1; }
	echo "$1 want=$2 got=$3 $verdict ${4:-}" | tee -a "$summary"
}

# Names of the libFuzzer and build processes still alive for a FUZZ_WORK.
leftovers() { pgrep -af -- "$1" | grep -v pgrep | grep -c . || true; }

rm -rf "$scratch/p2"
mkdir -p "$scratch/p2"
cd "$checkout" || exit 1

# ---- usage errors: status 2 ------------------------------------------------
work=$scratch/p2/usage
FUZZ_WORK=$work "$job" >"$receipts/p2-usage.log" 2>&1; record usage-no-arguments 2 $?
FUZZ_WORK=$work "$job" aecp 1 5 >>"$receipts/p2-usage.log" 2>&1; record usage-unknown-harness 2 $?
FUZZ_WORK=$work "$job" adp 0 5 >>"$receipts/p2-usage.log" 2>&1; record usage-seed-zero 2 $?
FUZZ_WORK=$work "$job" adp 1 0x5 >>"$receipts/p2-usage.log" 2>&1; record usage-seconds-not-decimal 2 $?
env -u FUZZ_WORK "$job" adp 1 5 >>"$receipts/p2-usage.log" 2>&1; record usage-fuzz-work-unset 2 $?
FUZZ_WORK=$checkout/fuzz-work "$job" adp 1 5 >>"$receipts/p2-usage.log" 2>&1; record usage-work-inside-checkout 2 $?
ln -s "$checkout" "$scratch/p2/link-to-checkout"
FUZZ_WORK=$scratch/p2/link-to-checkout/fuzz-work "$job" adp 1 5 >>"$receipts/p2-usage.log" 2>&1
record usage-work-inside-checkout-by-symlink 2 $?
# docs/FUZZING.md C6: without a writable standard error a usage error exits 3.
FUZZ_WORK=$work "$job" aecp 1 5 2>&- >/dev/null; record usage-without-standard-error 3 $?
[[ ! -e $work && ! -e $checkout/fuzz-work ]]; record usage-errors-create-nothing 0 $?

# ---- setup failures: status 3, never 1 -------------------------------------
: >"$scratch/p2/a-file"
FUZZ_WORK=$scratch/p2/a-file/work "$job" adp 1 5 >"$receipts/p2-setup.log" 2>&1
record setup-work-directory-not-creatable 3 $?

# ---- four concurrent first jobs on one fresh FUZZ_WORK: status 0 ------------
work=$scratch/p2/work
pids=()
for harness in adp acmp acmp_adp maap; do
	FUZZ_WORK=$work "$job" "$harness" 7 15 >"$receipts/p2-run-$harness.log" 2>&1 &
	pids+=("$!")
done
i=0
for harness in adp acmp acmp_adp maap; do
	wait "${pids[$i]}"; record "run-$harness-15s" 0 $?
	i=$((i + 1))
done
grep -h '^===' "$work"/logs/*.log >"$receipts/p2-run-headers.log"
record run-artifacts-written 0 "$(find "$work/artifacts" -type f | wc -l)"
record run-log-headers 4 "$(wc -l <"$receipts/p2-run-headers.log")"

# The job log is a directory: the header line cannot be appended.
mkdir -p "$work/logs/adp-8.log"
FUZZ_WORK=$work "$job" adp 8 5 >>"$receipts/p2-setup.log" 2>&1; record setup-log-not-writable 3 $?
rmdir "$work/logs/adp-8.log"

# ---- stops: status 5, no process left, FUZZ_WORK reusable -------------------
FUZZ_WORK=$work "$job" maap 9 120 >"$receipts/p2-stop-run.log" 2>&1 &
pid=$!
sleep 6
kill -TERM "$pid"
wait "$pid"; record stop-sigterm-while-fuzzing 5 $?
sleep 1
record stop-leaves-no-fuzzer 0 "$(leftovers "$work/build/fuzz_maap")"
tail -n 3 "$work/logs/maap-9.log" >"$receipts/p2-stop-run-logtail.log"

timeout 6 env FUZZ_WORK="$work" "$job" adp 10 120 >"$receipts/p2-stop-timeout.log" 2>&1
record stop-under-timeout 124 $?
sleep 1
record stop-under-timeout-leaves-no-fuzzer 0 "$(leftovers "$work/build/fuzz_adp")"

# A stop during the first build of a fresh FUZZ_WORK, then a restart on it.
fresh=$scratch/p2/fresh
FUZZ_WORK=$fresh "$job" acmp 11 10 >"$receipts/p2-stop-setup.log" 2>&1 &
pid=$!
sleep 1.5
kill -TERM "$pid"
wait "$pid"; record stop-sigterm-during-setup 5 $?
sleep 1
record stop-during-setup-leaves-no-build 0 "$(leftovers "$fresh/build")"
FUZZ_WORK=$fresh "$job" acmp 11 10 >"$receipts/p2-restart.log" 2>&1
record restart-after-stopped-setup 0 $?

# ---- a finding: status 1 from this run's artifacts alone --------------------
found=$scratch/p2/finding
FUZZ_WORK=$found "$mutant/fuzz/run_job.sh" adp 12 20 >"$receipts/p2-finding.log" 2>&1
record finding-broken-invariant 1 $?
ls "$found/artifacts/adp" >"$receipts/p2-finding-artifacts.log" 2>&1
record finding-artifact-named-after-run 1 "$(grep -cE '^12-[0-9]+-[0-9]+-crash-[0-9a-f]+$' "$receipts/p2-finding-artifacts.log")"
grep -h 'fuzz invariant broken\|^===' "$found/logs/adp-12.log" >"$receipts/p2-finding-logline.log"
# Another job's finding in the shared artifact directory must not change a clean run.
cp "$found"/artifacts/adp/* "$work/artifacts/adp/"
FUZZ_WORK=$work "$job" adp 13 8 >"$receipts/p2-other-finding.log" 2>&1
record clean-run-beside-another-jobs-finding 0 $?

git -C "$checkout" status --porcelain --ignored >"$receipts/p2-checkout-status.log"
record checkout-untouched 0 "$(wc -l <"$receipts/p2-checkout-status.log")"
exit "$fail"
