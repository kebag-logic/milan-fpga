#!/usr/bin/env bash
# Probe issue #922's gate: plant divergences and require the mailbox gate, and the
# workflow contract checks, to fail by name.
#
#   probe_922.sh CHECKOUT RECEIPT_DIR
#
# Input: a disposable checkout at the reviewed head (it is modified and restored)
# and a receipt directory. Output: one log per plant, and summary lines
# "<plant> rc=<N>" on stdout. Exit 0 when the probes ran; the verdicts are the rc
# values: the clean run must give 0 and every plant non-zero, except the last one,
# where only ci_events.py can see the difference (template and workflow agree).
set -euo pipefail
if [ "$#" -ne 2 ]; then
  echo "usage: probe_922.sh CHECKOUT RECEIPT_DIR" >&2
  exit 2
fi
checkout="$1" receipts="$2"
mkdir -p "$receipts"
cd "$checkout"
export PYTHONDONTWRITEBYTECODE=1

# attempt NAME COMMAND...: run the gate on the planted tree, record log and status, restore the tree.
attempt() {
  local name="$1" status=0
  shift
  "$@" > "$receipts/$name.log" 2>&1 || status=$?
  git diff --stat >> "$receipts/$name.log"
  echo "$name rc=$status"
  git checkout -q -- .
}

attempt 922-clean python3 sw/mailbox/gen_mailbox.py --check --crosscheck

# 1. A hand edit of the generated contract page.
sed -i '0,/^| /s//| HAND-EDIT /' docs/reference/MAILBOX_CONTRACT.md
attempt 922-hand-edit-contract python3 sw/mailbox/gen_mailbox.py --check --crosscheck

# 2. A hand edit of a generated row of FR_NFR 3.4.1's response-margin table: the last
#    numeric cell of the first `aecp` row.
python3 -I -c '
import re
from pathlib import Path
page = Path("docs/reference/FR_NFR.md")
lines = page.read_text().splitlines(keepends=True)
index = next(i for i, line in enumerate(lines) if "| `aecp` |" in line)
cells = lines[index].split("|")
target = max(i for i, cell in enumerate(cells) if re.search(r"\d", cell))
before = cells[target]
cells[target] = re.sub(r"(\d+)", lambda m: str(int(m[1]) + 1), cells[target], count=1)
lines[index] = "|".join(cells)
page.write_text("".join(lines))
print("line", index + 1, "cell", target, repr(before), "->", repr(cells[target]))
'
attempt 922-hand-edit-margin-table python3 sw/mailbox/gen_mailbox.py --check --crosscheck

# 3. A source change with no regeneration: bump the first integer value in the YAML.
python3 -I -c '
import re
from pathlib import Path
source = Path("sw/mailbox/mailbox.yaml")
text = source.read_text()
edited, count = re.subn(r"(?m)^(\s+\w+:\s+)(\d+)\s*$", lambda m: m[1] + str(int(m[2]) + 1), text, count=1)
assert count == 1
source.write_text(edited)
'
attempt 922-stale-yaml python3 sw/mailbox/gen_mailbox.py --check --crosscheck

# 4. The step removed from the generated workflow: both contract checks must refuse.
python3 -I -c '
from pathlib import Path
workflow = Path(".github/workflows/docs.yml")
text = workflow.read_text()
start = text.index("      - name: Mailbox contract freshness gate")
end = text.index("      - name: RV32 builder flag gate")
workflow.write_text(text[:start] + text[end:])
'
status=0
python3 scripts/ci_events.py --check > "$receipts/922-step-removed-ci_events.log" 2>&1 || status=$?
echo "922-step-removed-ci_events rc=$status"
attempt 922-step-removed-ci_gate_workflows python3 scripts/ci_gate_workflows.py --check

# 5. The --crosscheck flag dropped from the step, in the template and the workflow alike.
sed -i 's|gen_mailbox.py --check --crosscheck|gen_mailbox.py --check|' .github/workflows/docs.yml .github/ci-templates/docs.yml
status=0
python3 scripts/ci_events.py --check > "$receipts/922-crosscheck-dropped-ci_events.log" 2>&1 || status=$?
echo "922-crosscheck-dropped-ci_events rc=$status"
attempt 922-crosscheck-dropped-ci_gate_workflows python3 scripts/ci_gate_workflows.py --check
echo "tracked changes left: $(git status --short | wc -l)"
