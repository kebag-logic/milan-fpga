#!/usr/bin/env bash
# Probe issue #838's gate: a planted stale digest and a planted missing file must
# each fail the command-table checker and the digest list by name.
#
#   probe_838.sh CHECKOUT SHFMT RECEIPT_DIR
#
# Input: a disposable checkout at the reviewed head (modified and restored after
# each plant), the path of the pinned shfmt that ci/image/prepare_parser.py
# fetched, and a receipt directory. Output: one log per command and summary lines
# "<plant> rc=<N> seconds=<S>" on stdout. Exit 0 when the probes ran.
#
# Plants:
#   stale    one comment line appended to the declared sw/builder/endstation_builder.py
#   missing  the declared tb/verilator/render_queue/mutants.py deleted
#   hand-pin a digest in the table edited by hand to another well-formed value
set -euo pipefail
if [ "$#" -ne 3 ]; then
  echo "usage: probe_838.sh CHECKOUT SHFMT RECEIPT_DIR" >&2
  exit 2
fi
checkout="$1" shfmt="$2" receipts="$3"
mkdir -p "$receipts"
cd "$checkout"
export PYTHONDONTWRITEBYTECODE=1 CI_IMAGE_SHFMT="$shfmt"

# measure NAME COMMAND...: run on the planted tree and record log, status and time.
measure() {
  local name="$1" status=0 start=$SECONDS
  shift
  "$@" > "$receipts/$name.log" 2>&1 || status=$?
  echo "$name rc=$status seconds=$((SECONDS - start))"
}

# restore: put the tree back at the reviewed head.
restore() {
  git status --short > "$receipts/$1.planted"
  git checkout -q -- .
}

echo "# a planted comment" >> sw/builder/endstation_builder.py
measure 838-stale-list python3 scripts/ci_command_table_pins.py --list
measure 838-stale-check python3 scripts/ci_tool_inventory.py --check
restore 838-stale

git rm -q --cached tb/verilator/render_queue/mutants.py
rm tb/verilator/render_queue/mutants.py
measure 838-missing-list python3 scripts/ci_command_table_pins.py --list
measure 838-missing-check python3 scripts/ci_tool_inventory.py --check
git reset -q -- tb/verilator/render_queue/mutants.py
restore 838-missing

python3 -I -c '
import json
from pathlib import Path
table = Path("ci/image/command-table.json")
text = table.read_text()
digest = json.loads(text)["scripts"]["sw/builder/endstation_builder.py"]["sha256"]
assert text.count(digest) == 1
table.write_text(text.replace(digest, "0" * 64))
'
measure 838-hand-pin-list python3 scripts/ci_command_table_pins.py --list
measure 838-hand-pin-check python3 scripts/ci_tool_inventory.py --check
restore 838-hand-pin
echo "tracked or untracked changes left: $(git status --short | wc -l)"
