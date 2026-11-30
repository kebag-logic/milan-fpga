#!/usr/bin/env bash
# Second probe set for PR #1033 at its head, run concurrently, one log and rc each.
#   scripts/run_probes2.sh H1 H2 H3 OUTDIR SHFMT
# H1 still carries run_probes.sh's planted deletion of tb/verilator/tcam/mutants.py.
# H2 and H3 are restored to the head first. SHFMT is the pinned shfmt binary (absolute).
set -uo pipefail
H1="$1"; H2="$2"; H3="$3"; OUT="$4"; SHFMT="$5"; mkdir -p "$OUT"
probe() { # probe NAME DIR COMMAND...
  local name="$1" dir="$2"; shift 2
  ( cd "$dir" && start=$(date +%s) && { "$@"; } > "$OUT/$name.log" 2>&1; rc=$?
    echo "$rc" > "$OUT/$name.rc"; echo "wall $(( $(date +%s) - start )) s" >> "$OUT/$name.log" ) &
}
git -C "$H2" checkout -q -- . && git -C "$H3" checkout -q -- . && rm -f "$H3/scripts/run_sim_pool_tests_probe.sh"

# #838 acceptance 4: a planted missing declared script, judged by the checker itself.
probe p838-missing-check "$H1" env CI_IMAGE_SHFMT="$SHFMT" python3 scripts/ci_tool_inventory.py --check
# #838 acceptance 4: a planted stale digest.
printf '# planted\n' >> "$H2/scripts/gen_register_reference.py"
probe p838-stale-check "$H2" env CI_IMAGE_SHFMT="$SHFMT" python3 scripts/ci_tool_inventory.py --check
# Hosted ordering: docs-gates-0 runs the command-table gate before its step that fetches
# third_party/tsn-c-stack, and never fetches third_party/lwSRP or external.
git -C "$H3" submodule deinit -q -f third_party/tsn-c-stack third_party/lwSRP
probe p838-check-without-late-submodules "$H3" env CI_IMAGE_SHFMT="$SHFMT" python3 scripts/ci_tool_inventory.py --check

# #723 acceptance 2: a builder that compiles RV32 C with its own flags and spells no target flag.
T="$(dirname "$H1")/p723-tree2"; rm -rf "$T"; cp -a "$H1/sw/firmware/ctrl/test" "$T"
cat > "$T/plant_builder.py" <<'EOF'
"""Planted: compiles RV32 C with the pinned compiler and its own flags, no RV32_FLAGS."""
import subprocess
import fw_rv32


def build(src, obj):
    subprocess.run([fw_rv32.compiler(), "-Os", "-c", str(src), "-o", str(obj)], check=True)
EOF
probe p723-unspelled-builder "$T" python3 check_rv32_flags.py
wait
git -C "$H3" submodule update -q --init third_party/tsn-c-stack third_party/lwSRP
for f in "$OUT"/*.rc; do printf '%s rc=%s\n' "$(basename "$f" .rc)" "$(cat "$f")"; done
