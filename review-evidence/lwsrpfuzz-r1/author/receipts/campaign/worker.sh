#!/usr/bin/env bash
# Scratch campaign worker (not committed): rerun one run_job.sh slot until
# the deadline, so a finding costs only the rest of that job's time.
# Usage: worker.sh DEADLINE_EPOCH RUN_JOB HARNESS FIRST_SEED [BUILD]
set -euo pipefail
deadline=$1 run_job=$2 harness=$3 seed=$4 variant=${5:-}
while (( $(date +%s) < deadline - 10 )); do
  left=$(( deadline - $(date +%s) ))
  if [[ -n $variant ]]; then "$run_job" "$harness" "$seed" "$left" "$variant" || true
  else "$run_job" "$harness" "$seed" "$left" || true; fi
  seed=$(( seed + 1000 ))
done
