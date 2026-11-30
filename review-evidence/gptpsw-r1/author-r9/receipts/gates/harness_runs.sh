#!/bin/bash
# harness_runs.sh CLONE OUT: the CPU budget harness at CLONE's head, as run.py builds by default (legs_gptp.py), on
# the groups that carry the held rows (the backlog family) and, with gPTP, the ports' own groups (gptp-slave,
# gptp-master: the responder turnaround probe): gPTP at 8x8-1if and 8x8; plain at 1x1 and 8x8-1if (RULING-0858 1).
# Each run records budget and share findings. Then egress_ledger.py at 8x8-1if on both 8x8-1if results, the 8x8 gPTP
# results graded against the 8x8-1if ledger for comparison, and load_grade.py --check.
set -u
C=$1 O=$2; mkdir -p $O; . $VALIDATION_STORAGE/gptpsw-int/tools/env.sh; export MAKEFLAGS="-j8 --no-print-directory"
H=$VALIDATION_STORAGE/gptpsw-int/tools/legs_gptp.py
BL=backlog,backlog-adp,backlog-adp-refill,backlog-owed
echo "HEAD $(git -C $C rev-parse HEAD) porcelain $(git -C $C status --porcelain --untracked-files=no | wc -l) start $(date +%T)"
leg() { n=$1 p=$2 g=$3 gr=$4
  ( GPTP=$g python3 -B $H build $C $O/$n $p none 1 $gr > $O/$n.build.log 2>&1 && GPTP=$g python3 -B $H run $C $O/$n $p none 0 6 > $O/$n.run.log 2>&1; echo "LEG $n rc=$? $(date +%T) :: $(grep -h 'groups graded' $O/$n.run.log | tail -1)" ) &
}
leg gptp-8x8-1if 8x8-1if 1 $BL,gptp-slave,gptp-master
leg gptp-8x8 8x8 1 $BL,gptp-slave,gptp-master
leg plain-1x1 1x1 0 $BL
leg plain-8x8-1if 8x8-1if 0 $BL
wait
cd $C/tb/verilator/ctrl_service_budget
for n in gptp-8x8-1if plain-8x8-1if gptp-8x8; do python3 -I egress_ledger.py --point 8x8-1if $O/$n/part0 > $O/egress-$n.txt 2>&1; echo "EGRESS $n rc=$? :: $(tail -1 $O/egress-$n.txt | cut -c1-120)"; done
python3 -I load_grade.py --check > $O/load_grade.txt 2>&1; echo "LOAD rc=$? :: $(tail -1 $O/load_grade.txt | cut -c1-140)"
echo "END $(date +%T)"
