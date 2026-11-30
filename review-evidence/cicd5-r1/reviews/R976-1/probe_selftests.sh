#!/usr/bin/env bash
# Mutate the two new checkers and require their own self-tests to fail, so each
# self-test is shown able to fail for the defect it claims to detect.
#
#   probe_selftests.sh CHECKOUT RECEIPT_DIR
#
# Input: a disposable checkout at the reviewed head (modified and restored after
# each mutation) and a receipt directory. Output: one log per mutation and summary
# lines "<mutation> rc=<N>" on stdout; a killed mutation has a non-zero rc.
# Exit 0 when the probes ran.
#
# Mutations:
#   flags-no-stack-protector  check_rv32_flags.FLAG no longer matches stack-protector flags
#   flags-no-stale            check_rv32_flags.findings no longer reports a stale reason
#   flags-any-position        check_rv32_flags reads a flag anywhere in a literal (prose arm)
#   pins-ignore-missing       ci_command_table_pins.drifted reports no missing row
#   pins-repin-missing        ci_command_table_pins.rewrite no longer refuses a missing script
#   pins-drop-existing        ci_command_table_pins.rewrite no longer refuses to drop a present script
set -euo pipefail
if [ "$#" -ne 2 ]; then
  echo "usage: probe_selftests.sh CHECKOUT RECEIPT_DIR" >&2
  exit 2
fi
checkout="$1" receipts="$2"
mkdir -p "$receipts"
cd "$checkout"
export PYTHONDONTWRITEBYTECODE=1
flags=sw/firmware/ctrl/test/check_rv32_flags.py
pins=scripts/ci_command_table_pins.py

# mutate NAME FILE OLD NEW: replace OLD by NEW in FILE (it must occur), run the file's
# self-test, record log and status, restore the tree.
mutate() {
  local name="$1" file="$2" old="$3" new="$4" status=0
  OLD="$old" NEW="$new" python3 -I -c '
import os, sys
from pathlib import Path
path = Path(sys.argv[1])
text = path.read_text()
assert os.environ["OLD"] in text, "the mutation site is gone"
path.write_text(text.replace(os.environ["OLD"], os.environ["NEW"], 1))
' "$file"
  python3 "$file" --selftest > "$receipts/$name.log" 2>&1 || status=$?
  git diff >> "$receipts/$name.log"
  echo "$name rc=$status"
  git checkout -q -- .
}

mutate selftest-flags-no-stack-protector "$flags" \
  'FLAG = re.compile(r"-(?:march=|mabi=|f(?:no-)?stack-protector)")' \
  'FLAG = re.compile(r"-(?:march=|mabi=)")'
mutate selftest-flags-no-stale "$flags" \
  '    for name, scope in sorted(set(reasons) - seen):' \
  '    for name, scope in sorted(set()):'
mutate selftest-flags-any-position "$flags" \
  'FLAG.match(child.value)' \
  'FLAG.search(child.value)'
mutate selftest-pins-ignore-missing "$pins" \
  '    missing = [name for name in sorted(scripts) if not (root / name).is_file()]' \
  '    missing = []'
mutate selftest-pins-repin-missing "$pins" \
  '        if name not in scripts or not (root / name).is_file():' \
  '        if name not in scripts:'
mutate selftest-pins-drop-existing "$pins" \
  '        if name not in scripts or (root / name).exists():' \
  '        if name not in scripts:'
echo "tracked changes left: $(git status --short | wc -l)"
