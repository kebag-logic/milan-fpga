#!/usr/bin/env bash
# seeds.sh <tag> <consumer-clone> <seed>...: for each seed, write <scratch>/seeds/<tag>-<seed>.meta (the
# seed, the clone's HEAD and gptp-processor commit, the sha256 of the DUT and of gptp_ucode.hex it will
# load), then start run1.sh <tag>-<seed> <seed> <clone> as its own unit. The meta file binds each log,
# which does not print its seed, to the seed and the binary that produced it; run1.sh is unchanged.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
S=$VALIDATION_STORAGE/gptp116-a881-scratch
tag=$1 clone=$2; shift 2
dut=$clone/tb/verilator/tsn_fuzz/obj_ptp/Vptp_cosim
hex=$clone/tb/verilator/tsn_fuzz/gptp_ucode.hex
mkdir -p "$S/seeds"
for seed in "$@"; do
  {
    echo "seed $seed"
    echo "clone $clone HEAD $(git -C "$clone" rev-parse HEAD)"
    echo "gptp-processor $(git -C "$clone/gptp-processor" rev-parse HEAD)"
    echo "dut sha256 $(sha256sum "$dut" | cut -d' ' -f1)"
    echo "gptp_ucode.hex sha256 $(sha256sum "$hex" | cut -d' ' -f1)"
    echo "command $here/run1.sh $tag-$seed $seed $clone"
  } > "$S/seeds/$tag-$seed.meta"
  (cd "$S" && "$here/unit.sh" "$tag-$seed" "$S/logs/$tag-$seed.log" "$here/run1.sh" "$tag-$seed" "$seed" "$clone" >/dev/null)
done
