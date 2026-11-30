#!/usr/bin/env bash
# Bring the CI image tables to the tree after a walker, fixture, table or census change (#838), in order:
#   finalize_838.sh <lane> <out-dir>        (needs CI_IMAGE_SHFMT; runs the harness in the local CI image)
# 1. re-pin every stale table row through ci_command_table_pins.py;
# 2. regenerate the census shapes from the tree (ci_differential.py --write-census);
# 3. measure every fixture in the CI image (ci_differential.py --run) and install the receipt;
# 4. check the receipt, regenerate the tool inventory, and run the gated walk (ci_tool_inventory.py --check).
# Each step's output goes to <out-dir>/finalize.log; the first failing step stops the script.
set -euo pipefail
lane="$1"; out="$2"
image=sha256:68331c7908fcf2c1c6226c621bcd48287916ff20bac23f1f2b7279dffab94e08
reference=ghcr.io/kebag-logic/milan-ci-tools:recipe-712f7b38
cd "$lane"
mkdir -p "$out"
exec >> "$out/finalize.log" 2>&1
echo "== $(date -Is) at $(git rev-parse --short HEAD) (working tree)"
stale="$( { python3 scripts/ci_command_table_pins.py --list || true; } | sed -n 's/^STALE: //p')"
if [ -n "$stale" ]; then
  # shellcheck disable=SC2086
  python3 scripts/ci_command_table_pins.py --repin $stale
fi
python3 scripts/ci_differential.py --write-census
docker run --rm --network none --user 0:0 --cpus 4 --cpu-shares 205 \
  --mount "type=bind,src=$lane,dst=/work,readonly" --mount "type=bind,src=$out,dst=/out" \
  --mount "type=bind,src=$CI_IMAGE_SHFMT,dst=/shfmt,readonly" -e CI_IMAGE_SHFMT=/shfmt --workdir /work \
  "$reference" python3 scripts/ci_differential.py --run --image "$image" --receipt /out/receipt.json | tail -1
cp "$out/receipt.json" ci/image/differential-receipt.json
python3 scripts/ci_differential.py --check
python3 scripts/ci_tool_inventory.py --write
python3 scripts/ci_tool_inventory.py --check
python3 scripts/ci_command_table_pins.py --list
echo "== done"
