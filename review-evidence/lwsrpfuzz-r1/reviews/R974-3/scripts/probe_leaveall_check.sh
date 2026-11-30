#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Reviewer mutation probe: make the parser deliver every LeaveAll with
# attribute type 0, which no application knows, and check that the parser
# harness's new LeaveAll check stops on the generated seeds.
# Usage: probe_leaveall_check.sh CHECKOUT SCRATCH
set -u
copy=$2/copy; rm -rf "$2"; mkdir -p "$copy"
git -C "$1" archive HEAD | tar -x -C "$copy"
sed -i 's|on_leaveall(ctx, type);|on_leaveall(ctx, 0u);|' "$copy/src/core/mrp_pdu.c"
grep -c 'on_leaveall(ctx, 0u);' "$copy/src/core/mrp_pdu.c"
cmake -S "$copy/fuzz" -B "$2/build" -DCMAKE_C_COMPILER=clang >/dev/null && cmake --build "$2/build" -j8 >/dev/null || exit 3
"$2/build/make_seeds" "$2/seeds" >/dev/null
rc=0; "$2/build/fuzz_mrpdu" -artifact_prefix="$2/" -runs=0 "$2/seeds/mrpdu" >"$2/run.log" 2>&1 || rc=$?
echo "CASE leaveall-type-0: rc=$rc"
grep -a 'LeaveAll\|FUZZ\|broken\|fails' "$2/run.log" | head -3
