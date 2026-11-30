#!/usr/bin/env bash
# Check that fuzz/run_job.sh refuses a FUZZ_WORK inside the checkout however
# the checkout or FUZZ_WORK is reached through a symlink, and writes nothing.
# Usage: probe_guard.sh CHECKOUT WORK
set -uo pipefail
checkout=$1 work=$2
mkdir -p "$work"; ln -sfn "$checkout" "$work/link-checkout"; ln -sfn "$checkout/probe-guard-work" "$work/link-work"
try() { FUZZ_WORK=$2 "$3" adp 1 1 >/dev/null 2>&1; echo "$1: rc=$?"; }
try "direct script, FUZZ_WORK in checkout" "$checkout/probe-guard-work" "$checkout/fuzz/run_job.sh"
try "symlinked script, FUZZ_WORK in checkout" "$checkout/probe-guard-work" "$work/link-checkout/fuzz/run_job.sh"
try "direct script, FUZZ_WORK through symlinked checkout" "$work/link-checkout/probe-guard-work" "$checkout/fuzz/run_job.sh"
try "direct script, FUZZ_WORK a symlink into the checkout" "$work/link-work" "$checkout/fuzz/run_job.sh"
try "direct script, FUZZ_WORK is the checkout" "$checkout" "$checkout/fuzz/run_job.sh"
echo "written in checkout: $([[ -e $checkout/probe-guard-work ]] && echo yes || echo no); status: $(git -C "$checkout" status --porcelain --ignored | wc -l) entries"
