#!/bin/bash
# fullleg.sh CLONE OUT POINT JOBS: the CPU budget harness's full leg at POINT with gPTP in the image (every group the
# default arm makes, run.all_groups), built as run.py builds by default (legs_gptp.py), run with JOBS groups at once,
# recording budget and share findings.
set -u
C=$1 O=$2 P=$3 J=$4; mkdir -p $O; . <scratch>/tools/env.sh; export MAKEFLAGS="-j16 --no-print-directory"
H=<scratch>/tools/legs_gptp.py
echo "HEAD $(git -C $C rev-parse HEAD) porcelain $(git -C $C status --porcelain --untracked-files=no | wc -l) point $P start $(date +%T)"
GPTP=1 python3 -B $H build $C $O/$P $P none 1 > $O/$P.build.log 2>&1 || { echo "BUILD FAILED"; exit 3; }
grep BUILT $O/$P.build.log
GPTP=1 python3 -B $H run $C $O/$P $P none 0 $J > $O/$P.run.log 2>&1; echo "RUN rc=$? $(date +%T) :: $(grep -h 'groups graded' $O/$P.run.log | tail -1)"
