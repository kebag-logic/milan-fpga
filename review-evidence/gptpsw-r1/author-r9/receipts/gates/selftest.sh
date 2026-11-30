#!/bin/bash
# selftest.sh CLONE LOG: the CPU budget harness's self-test at the clone's head.
set -u
. $VALIDATION_STORAGE/gptpsw-int/tools/env.sh; cd $1
{ echo "HEAD $(git rev-parse HEAD) porcelain $(git status --porcelain --untracked-files=no | wc -l)"; python3 -B tb/verilator/ctrl_service_budget/run.py --self-test; echo "rc=$?"; } > $2 2>&1
