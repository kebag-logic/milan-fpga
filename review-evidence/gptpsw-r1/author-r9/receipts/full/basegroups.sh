#!/bin/bash
# basegroups.sh CLONE OUT POINT GROUPS JOBS: run.py at CLONE (the base, which has no --with-gptp) building its default
# image at POINT and running GROUPS, recording budget and share findings: the base's figures for a leg's failing groups.
set -u
C=$1 O=$2 P=$3 G=$4 J=$5; mkdir -p $O; . <scratch>/tools/env.sh; export MAKEFLAGS="-j16 --no-print-directory"
echo "HEAD $(git -C $C rev-parse HEAD) porcelain $(git -C $C status --porcelain --untracked-files=no | wc -l) point $P start $(date +%T)"
python3 -B $C/tb/verilator/ctrl_service_budget/run.py --point $P --build-dir $O/build --out $O/results --groups $G \
  --record-budget-findings --record-share-findings --jobs $J --fetch-l1 split > $O/run.log 2>&1
echo "RUN rc=$? $(date +%T) :: $(grep -h 'groups graded' $O/run.log | tail -1)"
grep -h '^SHARE\|^REFUSED' $O/run.log
