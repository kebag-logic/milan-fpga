#!/bin/bash
# plainleg.sh CLONE OUT: the plain image (no gPTP) at 8x8-1if on the groups that carry the held rows (the backlog
# family), built as run.py builds by default (legs_gptp.py), recording budget and share findings; then egress_ledger.py
# at 8x8-1if. The plain counterpart of the gPTP point's held rows at CLONE's head (RULING-1707: within 0.75 ms).
set -u
C=$1 O=$2; mkdir -p $O; . <scratch>/tools/env.sh; export MAKEFLAGS="-j8 --no-print-directory"
H=<scratch>/tools/legs_gptp.py
echo "HEAD $(git -C $C rev-parse HEAD) porcelain $(git -C $C status --porcelain --untracked-files=no | wc -l) start $(date +%T)"
GPTP=0 python3 -B $H build $C $O/plain-8x8-1if 8x8-1if none 1 backlog,backlog-adp,backlog-adp-refill,backlog-owed > $O/build.log 2>&1 || { echo "BUILD FAILED"; exit 3; }
GPTP=0 python3 -B $H run $C $O/plain-8x8-1if 8x8-1if none 0 4 > $O/run.log 2>&1; echo "RUN rc=$? $(date +%T) :: $(grep -h 'groups graded' $O/run.log | tail -1)"
cd $C/tb/verilator/ctrl_service_budget && python3 -I egress_ledger.py --point 8x8-1if $O/plain-8x8-1if/part0 > $O/egress-plain-8x8-1if.txt 2>&1; echo "EGRESS rc=$? :: $(tail -1 $O/egress-plain-8x8-1if.txt | cut -c1-120)"
