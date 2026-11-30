#!/usr/bin/env bash
# Disposable fault probes for PR #1033 at its head, run concurrently, one log and rc each.
#   scripts/run_probes.sh H1 H2 H3 OUTDIR SHFMT
# H1, H2, H3 are disposable full copies of the clone at the reviewed head (submodules
# populated); each probe mutates only its own copy. SHFMT is the pinned shfmt binary.
set -uo pipefail
H1="$1"; H2="$2"; H3="$3"; OUT="$4"; SHFMT="$5"; mkdir -p "$OUT"
probe() { # probe NAME DIR COMMAND...  (runs COMMAND in DIR)
  local name="$1" dir="$2"; shift 2
  ( cd "$dir" && start=$(date +%s) && { "$@"; } > "$OUT/$name.log" 2>&1; rc=$?
    echo "$rc" > "$OUT/$name.rc"; echo "wall $(( $(date +%s) - start )) s" >> "$OUT/$name.log" ) &
}

# P5/P6 (#838 acceptance 4) in H1: a planted missing declared script, then the checker and --list.
rm "$H1/tb/verilator/tcam/mutants.py"
probe p838-missing-check "$H1" env CI_IMAGE_SHFMT="$SHFMT" python3 scripts/ci_tool_inventory.py --check
probe p838-missing-list "$H1" python3 scripts/ci_command_table_pins.py --list

# P1 (#723 acceptance 2) in a copy of sw/firmware/ctrl/test: drop -fno-stack-protector through
# the runtime builder's own RV32_FLAGS filter, and separately through a list comprehension.
T="$(dirname "$H1")/p723-tree"; rm -rf "$T"; mkdir -p "$T"; cp -a "$H2/sw/firmware/ctrl/test" "$T/filter"; cp -a "$H2/sw/firmware/ctrl/test" "$T/comp"
python3 - "$T/filter/ctrl_image_runtime.py" "$T/comp/ctrl_image_runtime.py" <<'EOF'
import sys
from pathlib import Path
a = Path(sys.argv[1]); t = a.read_text()
old = 'or flag in ("-pedantic", "-fstack-usage"))]'
assert old in t; a.write_text(t.replace(old, 'or flag in ("-pedantic", "-fstack-usage", "-fno-stack-protector"))]'))
b = Path(sys.argv[2]); t = b.read_text()
old = "flags = [*code_generation(RV32_FLAGS),"
assert old in t; b.write_text(t.replace(old, 'flags = [*(f for f in code_generation(RV32_FLAGS) if "stack" not in f),'))
EOF
probe p723-filter-drops-ssp "$T/filter" python3 check_rv32_flags.py
probe p723-comprehension-drops-ssp "$T/comp" python3 check_rv32_flags.py

# P3 (#720 acceptance 3) in H2: drop the split leg from the recipe's ORDINARY_CASES.
python3 - "$H2/tb/verilator/milan_dp/Makefile" <<'EOF'
import re, sys
from pathlib import Path
p = Path(sys.argv[1]); t = p.read_text()
m = re.search(r"^ORDINARY_CASES\s*[:+]?=.*$", t, re.M)
assert m, "ORDINARY_CASES not found"
line = m.group(0)
assert " split" in line, line
p.write_text(t.replace(line, line.replace(" split", "", 1), 1))
EOF
probe p720-inventory-drop-split "$H2" scripts/run_sim_pool_tests.sh

# P4 (#720 acceptance 2) in H3: revert the CURDIR fix (the original hang cause) and shrink the
# bounds to 20 s; each make control must now fail by name or as NO VERDICT, never hang.
sed -i 's|^CLOCK_RECIPE = $(CURDIR)/../nvm_capture_cpu/recipe.py|CLOCK_RECIPE = ../nvm_capture_cpu/recipe.py|' "$H3/tb/verilator/milan_dp/Makefile"
grep -q '^CLOCK_RECIPE = ../nvm_capture_cpu/recipe.py' "$H3/tb/verilator/milan_dp/Makefile" || echo "P4 plant failed" > "$OUT/p720-curdir-revert.plant-error"
sed -e 's/^ARMS_BOUND=1800/ARMS_BOUND=20/' -e 's/^CONTROL_BOUND=300/CONTROL_BOUND=20/' "$H3/scripts/run_sim_pool_tests.sh" > "$H3/scripts/run_sim_pool_tests_probe.sh"
chmod +x "$H3/scripts/run_sim_pool_tests_probe.sh"
probe p720-curdir-revert "$H3" bash -c 'scripts/run_sim_pool_tests_probe.sh; rc=$?; sleep 2; echo "leftover processes under this copy:"; pgrep -af "$PWD/tb/verilator/milan_dp|sim-pool-backpressure" | grep -v pgrep || echo none; exit $rc'

# P7 (#922): hand edits of the generated contract and of a held FR_NFR 3.4.1 row, in H1 (docs only).
wait
cp "$H1/docs/reference/MAILBOX_CONTRACT.md" "$(dirname "$H1")/contract.orig"
python3 - "$H1/docs/reference/MAILBOX_CONTRACT.md" <<'EOF'
import sys
from pathlib import Path
p = Path(sys.argv[1]); lines = p.read_text().splitlines(keepends=True)
i = next(i for i, l in enumerate(lines) if l.startswith("|") and any(c.isdigit() for c in l) and "---" not in l)
lines[i] = lines[i].replace("|", "| x", 1); p.write_text("".join(lines))
EOF
probe p922-contract-hand-edit "$H1" python3 sw/mailbox/gen_mailbox.py --check --crosscheck
wait
cp "$(dirname "$H1")/contract.orig" "$H1/docs/reference/MAILBOX_CONTRACT.md"
for f in "$OUT"/*.rc; do printf '%s rc=%s\n' "$(basename "$f" .rc)" "$(cat "$f")"; done
