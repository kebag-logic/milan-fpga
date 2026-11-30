#!/bin/bash
# plainsrp.sh CLONE BUILD OUT GROUPS: run.py on an existing plain build (--reuse-build) for GROUPS, recording budget and
# share findings, as the full legs run them: the plain image's counterpart of a gPTP leg's groups at the same head.
set -u
C=$1 B=$2 O=$3 G=$4; . <scratch>/tools/env.sh
echo "HEAD $(git -C $C rev-parse HEAD) porcelain $(git -C $C status --porcelain --untracked-files=no | wc -l) groups $G start $(date +%T)"
python3 -B $C/tb/verilator/ctrl_service_budget/run.py --point 8x8-1if --build-dir $B --reuse-build --out $O --groups $G \
  --record-budget-findings --record-share-findings --jobs 4 --fetch-l1 split > $O.run.log 2>&1
echo "RUN rc=$? $(date +%T) :: $(grep -h 'groups graded' $O.run.log | tail -1)"
grep -h '^SHARE\|^REFUSED' $O.run.log
