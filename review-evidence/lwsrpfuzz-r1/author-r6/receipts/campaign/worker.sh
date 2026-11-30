#!/usr/bin/env bash
# Scratch campaign worker (not committed): rerun one run_job.sh slot until
# the deadline and record every job's exit status.
# Usage: worker.sh DEADLINE_EPOCH RUN_JOB STATUS_FILE HARNESS FIRST_SEED [BUILD]
set -uo pipefail
deadline=$1 run_job=$2 status=$3 harness=$4 seed=$5 variant=${6:-}
while (( $(date +%s) < deadline - 10 )); do
  left=$(( deadline - $(date +%s) ))
  "$run_job" "$harness" "$seed" "$left" ${variant:+"$variant"}
  echo "$(date -Iseconds) ${variant:+$variant-}$harness seed $seed rc=$?" >> "$status"
  seed=$(( seed + 1000 ))
done
