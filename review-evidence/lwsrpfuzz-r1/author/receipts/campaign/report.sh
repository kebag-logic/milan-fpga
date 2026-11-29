#!/usr/bin/env bash
# Scratch (not committed): replay each final campaign corpus through the
# coverage build and report line and branch coverage of the core sources.
# Usage: report.sh OUTPUT_DIR
set -euo pipefail
S=$VALIDATION_STORAGE/tsnfuzz out=$1
mkdir -p "$out"
replay() { # name binary corpus sources...
  local name=$1 bin=$2 corpus=$3; shift 3
  LLVM_PROFILE_FILE="$S/cov/$name.profraw" "$bin" -runs=0 "$corpus" > "$S/cov/$name.replay.log" 2>&1
  llvm-profdata merge -o "$S/cov/$name.profdata" "$S/cov/$name.profraw"
  llvm-cov report "$bin" -instr-profile="$S/cov/$name.profdata" "$@" > "$out/coverage-$name.txt"
}
T=$LANES/tsnfuzz/tsn-c-stack/src L=$LANES/tsnfuzz/lwSRP/src
replay tsn-adp $S/cov/tsn/fuzz_adp $S/tsn/corpus/adp $T/adp.c
replay tsn-acmp $S/cov/tsn/fuzz_acmp $S/tsn/corpus/acmp $T/acmp.c
replay tsn-acmp_adp $S/cov/tsn/fuzz_acmp_adp $S/tsn/corpus/acmp_adp $T/acmp.c
replay tsn-maap $S/cov/tsn/fuzz_maap $S/tsn/corpus/maap $T/maap.c
for h in mrpdu msrp mvrp mmrp; do
  replay lwsrp-default-$h $S/cov/lwsrp/fuzz_$h $S/lwsrp/corpus/default-$h $L/core/mrp_pdu.c $L/core/mrp_mad.c $L/modules/msrp.c $L/modules/mvrp.c $L/modules/mmrp.c
done
for h in msrp mvrp; do
  replay lwsrp-milan-scale-$h $S/cov/lwsrp-ms/fuzz_$h $S/lwsrp/corpus/milan-scale-$h $L/core/mrp_pdu.c $L/core/mrp_mad.c $L/modules/msrp.c $L/modules/mvrp.c $L/ports/timer.c
done
