#!/usr/bin/env bash
# Run every gate this lane's changes fall under, in a clean clone of the lane head, one log each.
#   gates.sh <lane> <out-dir> <base-rev>
# Writes <out-dir>/summary (head, then one line per gate: name, rc, seconds, last line) and <out-dir>/<gate>.log.
# Needs CI_IMAGE_SHFMT (the pinned parser) and MD_PYTHON (an interpreter with the pinned Markdown renderer).
set -euo pipefail
lane="$1"; out="$2"; base="$3"
clone="$out/clone"
mkdir -p "$out"
git clone -q --no-hardlinks "$lane" "$clone"
git -C "$clone" checkout -q --detach "$(git -C "$lane" rev-parse HEAD)"
git -C "$clone" submodule update -q --init --recursive
cd "$clone"
echo "head $(git rev-parse HEAD)" > "$out/summary"

gate() {
  local name="$1" start rc=0
  shift
  start=$(date +%s)
  "$@" > "$out/$name.log" 2>&1 || rc=$?
  echo "$name rc=$rc $(( $(date +%s) - start ))s :: $(tail -n 1 "$out/$name.log" | cut -c1-160)" >> "$out/summary"
}

gate ci_gate_workflows_check python3 scripts/ci_gate_workflows.py --check
gate ci_events_check python3 scripts/ci_events.py --check
gate ci_tool_inventory_check python3 scripts/ci_tool_inventory.py --check
gate ci_command_table_pins_list python3 scripts/ci_command_table_pins.py --list
gate ci_command_table_pins_selftest python3 scripts/ci_command_table_pins.py --selftest
gate ci_differential_check python3 scripts/ci_differential.py --check
gate ci_differential_selftest python3 scripts/ci_differential_selftest.py
gate gen_mailbox_check python3 sw/mailbox/gen_mailbox.py --check --crosscheck
gate gen_mailbox_selftest python3 sw/mailbox/gen_mailbox.py --selftest
gate check_rv32_flags python3 sw/firmware/ctrl/test/check_rv32_flags.py
gate check_rv32_flags_selftest python3 sw/firmware/ctrl/test/check_rv32_flags.py --selftest
gate run_sim_pool_tests scripts/run_sim_pool_tests.sh
gate ci_scope_selftest python3 scripts/ci_scope.py --selftest
gate ci_fast_legs_selftest python3 scripts/ci_fast_legs_selftest.py
gate ci_tool_inventory_selftest python3 scripts/ci_tool_inventory_selftest.py
gate ci_inventory_patterns_selftest python3 scripts/ci_inventory_patterns_selftest.py
gate ci_inventory_nodes_selftest python3 scripts/ci_inventory_nodes_selftest.py
gate ci_inventory_exact_selftest python3 scripts/ci_inventory_exact_selftest.py
gate check_py_idiom python3 scripts/check_py_idiom.py
gate check_sh_idiom python3 scripts/check_sh_idiom.py
gate check_hygiene python3 scripts/check_hygiene.py --check
gate measure_test_evidence python3 scripts/measure_test_evidence.py --check
gate measure_fail_fast python3 scripts/measure_fail_fast.py --check
gate measure_naming python3 scripts/measure_naming.py --check
gate check_todo_ownership python3 scripts/check_todo_ownership.py
gate check_doc_paths python3 scripts/check_doc_paths.py
gate check_doc_style python3 scripts/check_doc_style.py
gate docs_check python3 scripts/docs_check.py
gate docs_inventory python3 scripts/docs_inventory.py --check
gate check_archive python3 scripts/check_archive.py
gate gen_toc_check "$MD_PYTHON" scripts/gen_toc.py --check
gate check_em_dash "$MD_PYTHON" scripts/check_em_dash.py --base "$base"
gate ci_gate_workflows_selftest python3 scripts/ci_gate_workflows_selftest.py
gate act_ci_selftest python3 scripts/act_ci.py --selftest
gate ci_events_selftest python3 scripts/ci_events.py --selftest
echo done >> "$out/summary"
