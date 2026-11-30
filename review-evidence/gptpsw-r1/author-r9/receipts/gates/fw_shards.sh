#!/bin/bash
# fw_shards.sh OUT CLONE0..3: the firmware gate's four shards, each in its own clean clone at the head.
set -u
O=$1; shift; . $VALIDATION_STORAGE/gptpsw-int/tools/env.sh; k=0
for C in "$@"; do ( cd $C && echo "HEAD $(git rev-parse HEAD) porcelain $(git status --porcelain --untracked-files=no | wc -l)" > $O/shard-$k.log && python3 -B sw/firmware/ctrl/test/test_ctrl_firmware.py --require-rv32 --self-test --shard $k/4 --jobs 2 >> $O/shard-$k.log 2>&1; echo "SHARD $k rc=$? $(date +%T)" >> $O/shards.log ) & k=$((k+1)); done; wait
