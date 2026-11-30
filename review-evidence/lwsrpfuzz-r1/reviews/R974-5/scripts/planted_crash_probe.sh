#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Reviewer probe: fuzz/run_job.sh still exits 1 for a real finding and 0 for
# a clean run beside another run's crash input, after the stop rework.
#
# Usage: planted_crash_probe.sh CHECKOUT SCRATCH_DIR
# Clones CHECKOUT's HEAD under SCRATCH_DIR (CHECKOUT is never edited), plants
# a trap in the clone's parser harness for inputs starting "PLNT", runs a job
# with that input in its corpus, then restores the clone and runs a clean job
# on the same FUZZ_WORK, whose artifact directory now holds the crash inputs.
set -u
checkout=$1
scratch=$2
clone=$scratch/plant
work=$scratch/plant-work
rm -rf "$clone" "$work"
git clone -q --no-hardlinks "$checkout" "$clone"
git -C "$clone" checkout -q "$(git -C "$checkout" rev-parse HEAD)"
python3 -I - "$clone/fuzz/fuzz_mrpdu.c" <<'EOF'
import sys
p = sys.argv[1]
s = open(p).read()
head = "int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)\n{\n"
assert head in s
s = s.replace(head, head + '    if (size >= 4 && memcmp(data, "PLNT", 4) == 0) {\n        __builtin_trap();\n    }\n', 1)
open(p, "w").write(s)
EOF
mkdir -p "$work"
FUZZ_WORK=$work "$clone/fuzz/run_job.sh" mrpdu 1 1 default >/dev/null 2>&1
echo "prebuild run (1 s, planted harness): exit $?"
printf 'PLNT' >"$work/corpus/default-mrpdu/planted"
FUZZ_WORK=$work "$clone/fuzz/run_job.sh" mrpdu 2 20 default >/dev/null 2>&1
echo "planted crash run: exit $?; artifacts: $(ls "$work/artifacts/default-mrpdu" | tr '\n' ' ')"
rm "$work/corpus/default-mrpdu/planted"
git -C "$clone" checkout -q -- fuzz/fuzz_mrpdu.c
FUZZ_WORK=$work "$clone/fuzz/run_job.sh" mrpdu 3 20 default >/dev/null 2>&1
echo "clean run beside the crash inputs: exit $?"
