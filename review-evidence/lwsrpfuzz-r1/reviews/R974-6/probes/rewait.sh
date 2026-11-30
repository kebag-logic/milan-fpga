#!/usr/bin/env bash
# What a second `wait PID` returns for an already-reaped background child,
# in a non-interactive bash, with and without set -m: the case where
# run_job.sh's wait_for_child loops again because a trapped signal landed
# just after the first wait returned.
set -euo pipefail
for m in off on; do
  [[ $m == on ]] && set -m
  sh -c 'exit 0' & c=$!
  rc=0; wait "$c" || rc=$?
  rc2=0; wait "$c" 2>/dev/null || rc2=$?
  echo "job control $m: first wait $rc, second wait $rc2"
  set +m
done
sh -c 'exit 7' & c=$!; rc=0; wait "$c" || rc=$?; rc2=0; wait "$c" 2>/dev/null || rc2=$?
echo "status 7 child: first wait $rc, second wait $rc2"
