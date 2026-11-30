#!/usr/bin/env bash
# Probe issue #723's fix and gate: the flag list the runtime builder derives, and
# what sw/firmware/ctrl/test/check_rv32_flags.py reports for planted builders.
#
#   probe_723.sh CHECKOUT BASE_REVISION RECEIPT_DIR
#
# Input: a disposable checkout at the reviewed head (modified and restored after
# each plant), the base revision and a receipt directory. Output: one log per
# plant and summary lines "<plant> rc=<N>" on stdout. Exit 0 when the probes ran.
# No compiler runs: the probes read flag lists and run the source-reading gate.
#
# Plants:
#   base-builder     ctrl_image_runtime.py as at the base (spells its own target flags)
#   derived-drop     a new builder that takes RV32_FLAGS and filters -fno-stack-protector out
#   filter-widened   ctrl_image_runtime.code_generation keeping only -m... flags and -Os
#   other-flags      a new builder adding -mcmodel=, -mno-relax and -O3 to RV32_FLAGS
set -euo pipefail
if [ "$#" -ne 3 ]; then
  echo "usage: probe_723.sh CHECKOUT BASE_REVISION RECEIPT_DIR" >&2
  exit 2
fi
checkout="$1" base="$2" receipts="$3"
mkdir -p "$receipts"
cd "$checkout"
export PYTHONDONTWRITEBYTECODE=1
builders=sw/firmware/ctrl/test
gate="$builders/check_rv32_flags.py"

# attempt NAME: run the gate on the planted tree, record log and status, restore the tree.
attempt() {
  local name="$1" status=0
  python3 "$gate" > "$receipts/$name.log" 2>&1 || status=$?
  git status --short >> "$receipts/$name.log"
  git diff >> "$receipts/$name.log"
  echo "$name rc=$status"
  git checkout -q -- .
  git clean -qfd -- "$builders"
}

# The flag list the fixed builder derives, beside the base builder's literal list.
python3 -I -c '
import ast, sys
sys.path[:0] = ["sw/firmware/ctrl/test", "sw/firmware/gtest"]
import ctrl_image_runtime as runtime
from ctrl_build import RV32_FLAGS
head = [*runtime.code_generation(RV32_FLAGS), *runtime.RUNTIME_FLAGS]
base = ["-march=rv32i", "-mabi=ilp32", "-Os", "-ffreestanding", "-fno-pie", "-fno-common",
        "-ffunction-sections", "-fdata-sections", "-fno-builtin", "-nostdlib", "-MMD"]
print("head flags:", head)
print("added over the base list:", sorted(set(head) - set(base)))
print("lost from the base list:", sorted(set(base) - set(head)))
print("dropped from RV32_FLAGS:", [flag for flag in RV32_FLAGS if flag not in head])
' > "$receipts/723-derived-flags.log" 2>&1
echo "723-derived-flags rc=$?"

git show "$base:$builders/ctrl_image_runtime.py" > "$builders/ctrl_image_runtime.py"
attempt 723-base-builder

cat > "$builders/plant_derived.py" <<'PLANT'
"""A planted builder: it takes RV32_FLAGS and drops the stack-protector flag by filtering."""
import subprocess
from ctrl_build import RV32_FLAGS

FLAGS = [flag for flag in RV32_FLAGS if not flag.startswith("-fno-")]


def build(compiler: str, source: str) -> None:
    """Compile one RV32 object with the filtered flags."""
    subprocess.run([compiler, *FLAGS, "-c", source], check=True)
PLANT
attempt 723-derived-drop

sed -i 's|            if not (flag.startswith(("-W", "-std=", "-D")) or flag in ("-pedantic", "-fstack-usage"))\]|            if flag.startswith("-m") or flag == "-Os"]|' "$builders/ctrl_image_runtime.py"
git diff --quiet -- "$builders/ctrl_image_runtime.py" && { echo "the filter-widened plant did not apply" >&2; exit 2; }
attempt 723-filter-widened

cat > "$builders/plant_other.py" <<'PLANT'
"""A planted builder: RV32_FLAGS plus its own code model, relaxation and optimisation flags."""
import subprocess
from ctrl_build import RV32_FLAGS

FLAGS = [*RV32_FLAGS, "-mcmodel=medany", "-mno-relax", "-O3"]


def build(compiler: str, source: str) -> None:
    """Compile one RV32 object with the extended flags."""
    subprocess.run([compiler, *FLAGS, "-c", source], check=True)
PLANT
attempt 723-other-flags
echo "tracked or untracked changes left: $(git status --short | wc -l)"
