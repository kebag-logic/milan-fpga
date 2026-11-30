#!/usr/bin/env bash
# Change one seed's content and run a one-second job: the corpus copy of the
# same name must take the new content.  Usage: probe_reseed.sh CHECKOUT WORK
set -uo pipefail
checkout=$1 work=$2
printf 'probe-content' >"$work/seeds/adp/short"
FUZZ_WORK=$work "$checkout/fuzz/run_job.sh" adp 9 1; rc=$?
cmp -s "$work/seeds/adp/short" "$work/corpus/adp/short" && same=yes || same=no
echo "job rc=$rc corpus copy took the changed seed: $same"
"$work/build/make_seeds" "$work/seeds" && FUZZ_WORK=$work "$checkout/fuzz/run_job.sh" adp 9 1
cmp -s "$work/seeds/adp/short" "$work/corpus/adp/short" && echo "restored seed reached the corpus: yes" || echo "restored seed reached the corpus: no"
