#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Probe fuzz/run_job.sh argument checks, seeding order and restart
# (kebag-logic/lwSRP#24).
#
# Usage: probes/runjob_probe.sh SOURCE_CHECKOUT WORK_DIR CAPTURE.pcap
# CAPTURE.pcap holds MSRP and MVRP frames but no MMRP frame. Each case runs
# the PR's job script from the checkout root on its own FUZZ_WORK under
# WORK_DIR and prints its exit status and the observation it is about.
set -uo pipefail
[[ $# -eq 3 ]] || { echo "usage: $0 SOURCE_CHECKOUT WORK_DIR CAPTURE.pcap" >&2; exit 2; }
src=$1 work=$2 cap=$3
mkdir -p "$work"
cd "$src" || exit 1

echo "== argument checks (expected rc=2 each)"
FUZZ_WORK=$work/args fuzz/run_job.sh >/dev/null 2>&1; echo "no arguments rc=$?"
FUZZ_WORK=$work/args fuzz/run_job.sh msrp 0 >/dev/null 2>&1; echo "seed 0 rc=$?"
FUZZ_WORK=$work/args fuzz/run_job.sh msrp 1 1x >/dev/null 2>&1; echo "seconds 1x rc=$?"
FUZZ_WORK=$work/args fuzz/run_job.sh acmp 1 >/dev/null 2>&1; echo "harness acmp rc=$?"
FUZZ_WORK=$work/args fuzz/run_job.sh msrp 1 5 milan >/dev/null 2>&1; echo "build milan rc=$?"
env -u FUZZ_WORK fuzz/run_job.sh msrp 1 5 >/dev/null 2>&1; echo "no FUZZ_WORK rc=$?"
echo "args FUZZ_WORK created: $([[ -e $work/args ]] && echo yes || echo no)"

echo "== A: capture imported before the first job, on a fresh FUZZ_WORK"
wa=$work/import-first; rm -rf "$wa"
python3 -I fuzz/import_pcap.py --out "$wa/seeds" "$cap" | tail -1
FUZZ_WORK=$wa fuzz/run_job.sh mvrp 1 5 >/dev/null 2>"$work/A-mvrp.err"; echo "run_job mvrp rc=$?"
FUZZ_WORK=$wa fuzz/run_job.sh mmrp 1 5 >/dev/null 2>"$work/A-mmrp.err"; echo "run_job mmrp rc=$?"
echo "stderr of mmrp: $(tail -1 "$work/A-mmrp.err")"
echo "seed dirs: $(ls "$wa/seeds" | tr '\n' ' ')"
echo "generated seeds present: $(ls "$wa/seeds/mvrp" | grep -vc capture- || true) (make_seeds writes received-NN and exchange)"

echo "== B: one job, then a capture import, then a second job"
wb=$work/import-after; rm -rf "$wb"
FUZZ_WORK=$wb fuzz/run_job.sh mvrp 2 5 >/dev/null 2>&1; echo "first run_job mvrp rc=$?"
python3 -I fuzz/import_pcap.py --out "$wb/seeds" "$cap" | tail -1
FUZZ_WORK=$wb fuzz/run_job.sh mvrp 3 5 >/dev/null 2>&1; echo "second run_job mvrp rc=$?"
imported=$(ls "$wb/seeds/mvrp" | grep capture- | head -1)
h=$(sha1sum <"$wb/seeds/mvrp/$imported" | cut -c1-40)
if [[ -e $wb/corpus/default-mvrp/$imported || -e $wb/corpus/default-mvrp/$h ]]; then
  echo "imported seed $imported reached the corpus"
else
  echo "imported seed $imported did NOT reach the corpus ($(ls "$wb/corpus/default-mvrp" | wc -l) corpus files)"
fi

echo "== C: a job stopped by SIGTERM, then restarted with the same seed"
FUZZ_WORK=$wb fuzz/run_job.sh mvrp 4 60 >/dev/null 2>&1 &
job=$!
sleep 8
pkill -TERM -P "$job" -f fuzz_mvrp; wait "$job"; echo "stopped job rc=$?"
before=$(ls "$wb/corpus/default-mvrp" | wc -l)
FUZZ_WORK=$wb fuzz/run_job.sh mvrp 4 5 >/dev/null 2>&1; echo "restarted job rc=$?"
echo "corpus files kept across the stop: $before; log lines of seed 4 now: $(wc -l <"$wb/logs/default-mvrp-4.log")"
echo "artifacts after stop and restart: $(ls "$wb/artifacts/default-mvrp" | wc -l)"
