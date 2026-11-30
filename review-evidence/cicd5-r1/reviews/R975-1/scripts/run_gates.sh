#!/usr/bin/env bash
# Run the focused head gates of PR #1033 concurrently, one log and rc file each.
#   scripts/run_gates.sh CLONE OUTDIR
# CLONE is a checkout at the reviewed head; OUTDIR receives <gate>.log and <gate>.rc.
# shfmt is fetched by the tree's own prepare_parser.py into OUTDIR/../scratch.
set -uo pipefail
CLONE="$1"; OUT="$2"; mkdir -p "$OUT"
TOOLS="$(cd "$OUT/../.." && pwd)/scratch/tools"; mkdir -p "$TOOLS"  # OUT is PACKET/receipts/<name>
cd "$CLONE"
gate() { # gate NAME COMMAND...
  local name="$1"; shift
  ( start=$(date +%s); "$@" > "$OUT/$name.log" 2>&1; rc=$?
    echo "$rc" > "$OUT/$name.rc"; echo "wall $(( $(date +%s) - start )) s" >> "$OUT/$name.log" ) &
}
gate rv32-flags python3 sw/firmware/ctrl/test/check_rv32_flags.py
gate rv32-flags-selftest python3 sw/firmware/ctrl/test/check_rv32_flags.py --selftest
gate mailbox-check python3 sw/mailbox/gen_mailbox.py --check --crosscheck
gate mailbox-selftest python3 sw/mailbox/gen_mailbox.py --selftest
gate sim-pool-tests scripts/run_sim_pool_tests.sh
gate pins-list python3 scripts/ci_command_table_pins.py --list
gate pins-selftest python3 scripts/ci_command_table_pins.py --selftest
gate differential-check python3 scripts/ci_differential.py --check
gate gate-workflows-check python3 scripts/ci_gate_workflows.py --check
gate events-check python3 scripts/ci_events.py --check
gate litex-legs python3 scripts/ci_litex_legs.py legs
gate tool-inventory bash -c "python3 ci/image/prepare_parser.py --output '$TOOLS/shfmt' && CI_IMAGE_SHFMT='$TOOLS/shfmt' python3 scripts/ci_tool_inventory.py --check"
wait
for f in "$OUT"/*.rc; do printf '%s rc=%s\n' "$(basename "$f" .rc)" "$(cat "$f")"; done
