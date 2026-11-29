#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Behaviour probes for fuzz/run_job.sh, each on a disposable copy of the
# checkout so that the reviewed clone is never written.
#
# Usage: probe_runjob.sh CHECKOUT WORK
#   A  regenerated seeds: after make_seeds changes a seed's content under the
#      same name, does the shared corpus receive the new content?
#   B  exit-status attribution: a job interrupted without an artifact of its
#      own, while another job's crash- file appears in the shared artifact
#      directory, against the same interruption with no such file.
#   C  checkout guard: FUZZ_WORK inside the checkout, with the script reached
#      through a symlinked path to the checkout, against the direct path.
# Prints one result line per case.
set -euo pipefail
checkout=$(realpath "$1")
work=$(realpath -m "$2")
rm -rf "$work"
mkdir -p "$work"

copy_tree() {
	mkdir -p "$1"
	(cd "$checkout" && git archive HEAD) | tar -x -C "$1"
}

# ---- A -----------------------------------------------------------------
tree=$work/A/tree
fw=$work/A/fw
copy_tree "$tree"
FUZZ_WORK=$fw "$tree/fuzz/run_job.sh" adp 1 2 >/dev/null 2>&1 || echo "A first run exited $?"
sed -i 's/seed_frame("adp", "short", ADP_OP_RX, frame, ADP_FRAME_BYTES - 1u);/seed_frame("adp", "short", ADP_OP_RX, frame, ADP_FRAME_BYTES - 2u);/' \
	"$tree/fuzz/make_seeds.c"
FUZZ_WORK=$fw "$tree/fuzz/run_job.sh" adp 2 2 >/dev/null 2>&1 || echo "A second run exited $?"
seed_size=$(stat -c %s "$fw/seeds/adp/short")
corpus_size=$(stat -c %s "$fw/corpus/adp/short")
if cmp -s "$fw/seeds/adp/short" "$fw/corpus/adp/short"; then
	echo "A corpus took the regenerated seed (seeds/adp/short $seed_size octets, corpus $corpus_size)"
else
	echo "A STALE: regenerated seeds/adp/short is $seed_size octets, corpus/adp/short keeps the old $corpus_size"
fi

# ---- B -----------------------------------------------------------------
interrupt_job() { # seed plant_other_artifact
	local seed=$1 plant=$2 pid fuzzer
	FUZZ_WORK=$fw "$tree/fuzz/run_job.sh" adp "$seed" 120 >/dev/null 2>&1 &
	pid=$!
	for _ in $(seq 1 600); do
		fuzzer=$(pgrep -f "fuzz_adp -seed=$seed " || true)
		[[ -n $fuzzer ]] && grep -q 'INITED' "$fw/logs/adp-$seed.log" 2>/dev/null && break
		sleep 0.1
	done
	if [[ $plant == yes ]]; then
		printf 'stand-in for a concurrent job finding\n' >"$fw/artifacts/adp/crash-from-another-job-$seed"
	fi
	kill -INT "$fuzzer"
	local rc=0
	wait "$pid" || rc=$?
	echo "$rc"
}
rc_alone=$(interrupt_job 21 no)
rc_other=$(interrupt_job 22 yes)
echo "B interrupted job, no artifact anywhere: exit $rc_alone; same, while another job's crash- file appeared: exit $rc_other"
rm -f "$fw"/artifacts/adp/crash-from-another-job-*

# ---- C -----------------------------------------------------------------
real=$work/C/real
copy_tree "$real"
ln -s "$real" "$work/C/alias"
rc_direct=0
FUZZ_WORK=$real/inside "$real/fuzz/run_job.sh" adp 1 1 >/dev/null 2>"$work/C/direct.err" || rc_direct=$?
rc_alias=0
FUZZ_WORK=$real/inside "$work/C/alias/fuzz/run_job.sh" adp 1 1 >/dev/null 2>"$work/C/alias.err" || rc_alias=$?
written=$(find "$real/inside" -type f 2>/dev/null | wc -l)
echo "C FUZZ_WORK inside checkout: direct path exit $rc_direct; symlinked path exit $rc_alias, $written files written inside the checkout copy"
