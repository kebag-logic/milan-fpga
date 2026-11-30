#!/bin/bash
# census.sh CLONE OUT: the publication census's five legs and their union, at the clone's head.
set -u
C=$1 O=$2; . $VALIDATION_STORAGE/gptpsw-int/tools/env.sh; cd $C
echo "HEAD $(git rev-parse HEAD) porcelain $(git status --porcelain --untracked-files=no | wc -l)" > $O/census.log
for k in 0 1 2 3 4; do python3 -B sw/mailbox/census_legs.py run --leg $k --jobs 4 --receipt $O/results/census-leg-$k.json > $O/leg$k.log 2>&1; echo "LEG $k rc=$? :: $(tail -1 $O/leg$k.log | cut -c1-140)" >> $O/census.log; done
python3 -B sw/mailbox/census_legs.py union --root $O/results > $O/union.log 2>&1; echo "UNION rc=$? :: $(tail -1 $O/union.log | cut -c1-160)" >> $O/census.log
