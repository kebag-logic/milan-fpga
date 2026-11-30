#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Reviewer probe: run one fuzz job under timeout(1), which sends SIGTERM as a
# queue's time limit does, and print the job's exit status.
# Usage: probe_timeout_term.sh CHECKOUT FUZZ_WORK
set -u
rc=0
FUZZ_WORK=$2 timeout -s TERM 25 "$1/fuzz/run_job.sh" mrpdu 31 120 default || rc=$?
echo "CASE timeout-term: rc=$rc (124 is timeout's own status for a timed-out command)"
grep -h '^=== ' "$2/logs/default-mrpdu-31.log" | tail -1
tail -3 "$2/logs/default-mrpdu-31.log"
