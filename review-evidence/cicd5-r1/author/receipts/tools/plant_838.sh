#!/usr/bin/env bash
# #838 acceptance 4: a planted stale digest and a planted missing file each fail the command-table gate by name.
#   plant_838.sh <lane> <out-dir>      (needs CI_IMAGE_SHFMT)
# Clones the lane head twice into <out-dir>; in one, appends a comment to a declared script a workflow reaches; in
# the other, deletes a declared script. Runs the step's two checks in each and records their output.
set -euo pipefail
lane="$1"; out="$2"
mkdir -p "$out"
plant() {
  local name="$1" change="$2" clone="$out/$1"
  git clone -q --no-hardlinks "$lane" "$clone"
  git -C "$clone" checkout -q --detach "$(git -C "$lane" rev-parse HEAD)"
  git -C "$clone" submodule update -q --init --recursive
  (cd "$clone" && eval "$change")
  {
    echo "== plant: $change"
    echo "== ci_tool_inventory.py --check"
    (cd "$clone" && python3 scripts/ci_tool_inventory.py --check) || echo "rc=$?"
    echo "== ci_command_table_pins.py --list"
    (cd "$clone" && python3 scripts/ci_command_table_pins.py --list | grep -v '^command table') || echo "rc=$?"
  } > "$out/$name.txt" 2>&1
}
plant stale-digest "printf '# planted\n' >> scripts/gen_register_reference.py"
plant missing-file "rm tb/verilator/tcam/mutants.py"
