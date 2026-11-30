#!/bin/bash
# plaingroups.sh CLONE OUT POINT GROUPS JOBS: the plain image (no gPTP) at POINT built as run.py builds by default
# (legs_gptp.py), then GROUPS run on it recording budget and share findings: a gPTP leg's failing groups, without gPTP,
# at the same head.
set -u
C=$1 O=$2 P=$3 G=$4 J=$5; mkdir -p $O; . <scratch>/tools/env.sh; export MAKEFLAGS="-j16 --no-print-directory"
H=<scratch>/tools/legs_gptp.py
echo "HEAD $(git -C $C rev-parse HEAD) porcelain $(git -C $C status --porcelain --untracked-files=no | wc -l) point $P start $(date +%T)"
GPTP=0 python3 -B $H build $C $O/$P $P none 1 $G > $O/$P.build.log 2>&1 || { echo "BUILD FAILED"; exit 3; }
GPTP=0 python3 -B $H run $C $O/$P $P none 0 $J > $O/$P.run.log 2>&1; echo "RUN rc=$? $(date +%T) :: $(grep -h 'groups graded' $O/$P.run.log | tail -1)"
grep -h '^SHARE\|^REFUSED' $O/$P.run.log
