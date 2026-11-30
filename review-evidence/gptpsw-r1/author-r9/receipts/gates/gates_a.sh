#!/bin/bash
# gates_a.sh CLONE OUT: the merge delta's gates that no hot-list order reaches (host-built or RTL benches), at CLONE's head.
set -u
C=$1 O=$2; mkdir -p $O; . $VALIDATION_STORAGE/gptpsw-int/tools/env.sh; cd $C
echo "HEAD $(git rev-parse HEAD) porcelain $(git status --porcelain --untracked-files=no | wc -l) start $(date +%T)"
g() { n=$1; shift; s=$(date +%s); "$@" > $O/$n.log 2>&1; rc=$?; echo "GATE $n rc=$rc $(( $(date +%s) - s )) s :: $(tail -1 $O/$n.log | cut -c1-140)"; }
g fw_coverage-selftest python3 -B sw/firmware/gtest/fw_coverage.py --selftest
g fw_coverage-check python3 -B sw/firmware/gtest/fw_coverage.py --check --jobs 8
for k in 0 1 2 3 4; do g census-leg$k python3 -B sw/mailbox/census_legs.py run --leg $k --jobs 8 --receipt $O/census-results/census-leg-$k.json; done
g census-union python3 -B sw/mailbox/census_legs.py union --root $O/census-results
g mbx make -C tb/verilator/mbx VBUILD_JOBS=8
g milan_dp-split make -C tb/verilator/milan_dp run-split
g milan_dp-split-sw make -C tb/verilator/milan_dp run-split-sw
g gptp_tsu make -C tb/verilator/gptp_tsu
g gen_mailbox-crosscheck python3 -B sw/mailbox/gen_mailbox.py --crosscheck
g gen_mailbox-selftest python3 -B sw/mailbox/gen_mailbox.py --selftest
echo "END $(date +%T)"
