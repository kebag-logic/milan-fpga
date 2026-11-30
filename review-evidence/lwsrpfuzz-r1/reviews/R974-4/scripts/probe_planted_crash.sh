#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Reviewer probe: fuzz/run_job.sh still classifies a finding as exit 1 now
# that libFuzzer runs in the background, a clean run beside another run's
# crash input still exits 0, and a FUZZ_WORK first built from one checkout
# keeps building that checkout's source when another checkout's script uses it.
#
# Usage: probe_planted_crash.sh CHECKOUT SCRATCH CLEAN_WORK
#   CHECKOUT    the lwSRP checkout at the reviewed head (only read)
#   SCRATCH     a disposable directory; the plant copy and its FUZZ_WORK go here
#   CLEAN_WORK  a FUZZ_WORK already built from CHECKOUT
set -uo pipefail
checkout=$1
scratch=$2
clean_work=$3
plant=$scratch/plant
plant_work=$scratch/plantwork
rm -rf "$plant" "$plant_work"
mkdir -p "$plant"
git -C "$checkout" archive HEAD | tar -x -C "$plant"

# The plant: trap on any input whose octets 1 and 2 are 0x7e.
python3 -I - "$plant/fuzz/fuzz_mrpdu.c" <<'EOF'
import sys
path = sys.argv[1]
source = open(path).read()
entry = "int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)\n{\n"
assert source.count(entry) == 1
plant = "    if (size >= 3 && data[1] == 0x7e && data[2] == 0x7e) { __builtin_trap(); } /* reviewer plant */\n"
open(path, "w").write(source.replace(entry, entry + plant))
EOF

echo "# planted crash run through the plant copy's run_job.sh, FUZZ_WORK=plantwork"
FUZZ_WORK=$plant_work "$plant/fuzz/run_job.sh" mrpdu 71 120 default >/dev/null 2>&1
echo "rc=$?; artifacts: $(ls "$plant_work/artifacts/default-mrpdu")"

echo "# the head's run_job.sh with FUZZ_WORK=plantwork"
FUZZ_WORK=$plant_work "$checkout/fuzz/run_job.sh" mrpdu 72 5 default >/dev/null 2>&1
echo "rc=$?; CMake source: $(sed -n 's#^CMAKE_HOME_DIRECTORY:INTERNAL=##p' "$plant_work/build-default/CMakeCache.txt" | sed "s#$scratch#SCRATCH#")"

echo "# a clean head run in CLEAN_WORK beside the planted crash input copied into its artifact directory"
cp "$plant_work/artifacts/default-mrpdu/"71-*-crash-* "$clean_work/artifacts/default-mrpdu/"
FUZZ_WORK=$clean_work "$checkout/fuzz/run_job.sh" mrpdu 73 5 default >/dev/null 2>&1
echo "rc=$?"
