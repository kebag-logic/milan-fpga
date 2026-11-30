#!/usr/bin/env bash
# R976-2: run the delta's gates at the reviewed head, each beside the others with its own log and rc.
#
# Usage: run_head_gates.sh CHECKOUT OUTDIR
# Input: CHECKOUT, a clean clone at the reviewed head (read, never written; bytecode caching is off).
# Output: OUTDIR/<gate>.log and OUTDIR/<gate>.rc for each gate, then OUTDIR/summary.txt (rc per gate).
# Exit 0 when every gate's rc is 0, 1 otherwise.
set -euo pipefail
if [ "$#" -ne 2 ]; then
  echo "usage: run_head_gates.sh CHECKOUT OUTDIR" >&2
  exit 2
fi
checkout="$(cd "$1" && pwd)"
out="$2"
mkdir -p "$out"
out="$(cd "$out" && pwd)"
export PYTHONDONTWRITEBYTECODE=1

# gate NAME COMMAND...: run COMMAND in the checkout, in the background, logging to NAME.log and NAME.rc.
gate() {
  local name="$1"
  shift
  (
    cd "$checkout"
    rc=0
    "$@" >"$out/$name.log" 2>&1 || rc=$?
    echo "$rc" >"$out/$name.rc"
  ) &
}

gate flags-gate            python3 sw/firmware/ctrl/test/check_rv32_flags.py
gate flags-selftest        python3 sw/firmware/ctrl/test/check_rv32_flags.py --selftest
gate mailbox-check         python3 sw/mailbox/gen_mailbox.py --check --crosscheck
gate mailbox-selftest      python3 sw/mailbox/gen_mailbox.py --selftest
gate pins-list             python3 scripts/ci_command_table_pins.py --list
gate pins-selftest         python3 scripts/ci_command_table_pins.py --selftest
gate ci-events-check       python3 scripts/ci_events.py --check
gate ci-gate-workflows     python3 scripts/ci_gate_workflows.py --check
gate ci-differential-check python3 scripts/ci_differential.py --check
gate litex-legs-selftest   python3 scripts/ci_litex_legs_selftest.py
gate py-idiom              python3 scripts/check_py_idiom.py
gate sh-idiom              python3 scripts/check_sh_idiom.py
gate doc-style             python3 scripts/check_doc_style.py
gate docs-check            python3 scripts/docs_check.py
gate docs-inventory        python3 scripts/docs_inventory.py --check
gate entity-shape          python3 scripts/check_entity_shape.py --self-test
gate sim-pool-tests        scripts/run_sim_pool_tests.sh
wait

failed=0
: >"$out/summary.txt"
for rc_file in "$out"/*.rc; do
  name="$(basename "$rc_file" .rc)"
  rc="$(cat "$rc_file")"
  echo "$name rc=$rc" >>"$out/summary.txt"
  [ "$rc" -eq 0 ] || failed=1
done
cat "$out/summary.txt"
exit "$failed"
