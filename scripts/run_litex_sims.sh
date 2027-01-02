#!/usr/bin/env bash
#
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# Run every standalone LiteX simulation under sw/litex/ and summarise (#297).
#
#   scripts/run_litex_sims.sh [outdir]
#   scripts/run_litex_sims.sh [outdir] --only NAME[,NAME...]
#   scripts/run_litex_sims.sh --list
#   scripts/run_litex_sims.sh --selftest
#
# THE POPULATION IS PINNED, NOT DISCOVERED. The INVENTORY array below names
# every supported standalone LiteX simulation; sw/litex/ is then reconciled
# against it in both directions. A name whose file is gone is a FAILURE
# (MISSING), so a deleted or renamed test cannot vanish from the evidence
# silently - the gap #297 was filed about. A test_*.py present in sw/litex/
# but absent from the inventory is a FAILURE too (UNLISTED), because "one
# command runs every supported simulation" stops being true the day a new
# test arrives that only its author knows to run.
#
# WHERE THE INVENTORY CAME FROM. The issue was filed against a tree where
# sw/litex/ carried twelve test_*.py scripts. Ten of them tested the
# bare-metal ring/DMA product that #259 retired; commit ecf18de2 ("Finish
# bare-metal product and fabric gPTP ownership", merged by PR #294) deleted
# them together with the RTL they proved. The two survivors are the
# protocol-processor memory-path checks the bare-metal SoC still owns. This
# aggregate covers the survivors and records that reconciliation instead of
# resurrecting deliberately retired tests. The third member arrived with
# #360: test_gptp_tx_timestamp drives one stimulus through the converted MAC
# transmit chain and through the migen objects it was converted from, and
# requires the two pad traces to agree - the behavioural half of the claim
# that the gPTP egress closed loop contains the product's own MAC. It builds
# what it needs (tb/verilator/gptp_txts, targets `padtrace` and
# `padtrace-mii`) itself, so it
# needs Verilator on PATH as well as the pinned stack.
#
# ONE LEG OF THE AGGREGATE (#737). Run one after another the members took
# 18 to 25 minutes hosted, after the setup and a builder leg in the same job,
# so CI runs them in measured legs on parallel jobs. --only names one leg's
# members and runs exactly those, in inventory order; the reconciliation
# above still covers the whole inventory in every leg, so a deleted or
# unlisted member is red in each. Leg membership and the proof that the legs'
# union is the inventory, each member once, live in scripts/ci_litex_legs.py,
# which reads this inventory through --list and each leg's verdicts through
# the verdicts.tsv this runner writes beside its logs: one
# `name<TAB>verdict<TAB>seconds` row per member it ran. A name outside the
# inventory, a repeated name or an empty list is a usage error.
#
# WHAT IS DELIBERATELY OUTSIDE. sw/builder/test_builder.py is the builder
# gate with its own hosted owners (docs.yml and elaborate.yml).
# sw/trace/test_trace_roundtrip.py is the "C with Python" trace layer
# (docs/guides/VERIFICATION_DEVELOPER.md draws that boundary) and imports no
# migen or litex. sw/litex/milan_sim.py is the Section-3 SoC-level boot
# simulation with its own documented command (docs/testing/TESTING.md).
#
# THE INTERPRETER. Every member imports migen + litex, which never come from
# PyPI in this tree (the pins are sw/litex/litex_pins.txt). The search
# mirrors sw/builder/test_builder.py: $MILAN_LITEX_PYTHON when set, else
# `python3` on PATH, else the venv sweep.sh puts on PATH for every real
# build - READ OUT OF sweep.sh, never restated here. A set
# $MILAN_LITEX_PYTHON that cannot import migen + litex is a REFUSAL (exit
# 91, the run_all_suites REFUSED code - [R1] on PR #330 produced the old
# exit-2 spelling colliding with "2 findings" live), never a silent
# substitution: an explicit pin names the environment the verdict is about. With no usable interpreter at all every member is a
# DECLARED SKIP and the exit says the sweep is incomplete.
#
# Exit status:
#   0        every inventory member ran and passed, nothing skipped
#   1..89    that many findings: failing scripts, MISSING inventory members,
#            UNLISTED extras, and masked verdicts (a script that exited 0
#            while its log lacks `RESULT: PASS` is a FAIL here - an
#            assertion that only logs is the false green Rule 6 exists for)
#   90       nothing failed, but some member was SKIPPED - either no LiteX
#            interpreter, or a member that DECLARED a skip because its host
#            lacks a tool it needs (`RESULT: SKIP <reason>` and exit 0, which
#            is the one exit-0-without-PASS shape that is not a masked
#            verdict) - so a green here is NOT the full aggregate
#   91       REFUSED: a set $MILAN_LITEX_PYTHON that cannot import
#            migen + litex (an explicit pin is never silently substituted)
#   92       some member was KILLED BY THE WALL CLOCK - result UNKNOWN,
#            neither a pass nor a failure; re-run it uncontended
#   2        usage error (bad option, more than one output directory)
#
# Environment:
#   MILAN_LITEX_PYTHON   the interpreter, as an explicit pin (see above)
#   LITEX_SIM_TIMEOUT    per-script wall clock in seconds (default 900)
#
# No sweep lock, deliberately: unlike tb/verilator these simulations build
# into no shared obj_* directory - each keeps its files, if it has any, in a
# folder of its own - so two concurrent runs cannot corrupt each other.
#
# --selftest proves the runner CAN go red: a sandbox tree (this script
# located relative to itself makes the copy's sandbox its root) exercises a
# green control, a planted failure, a masked verdict, a MISSING member, an
# UNLISTED extra, the declared-skip path, the explicit-pin refusal and the
# wall-clock UNKNOWN, and requires the observed exit and message each time.
# Its selection arms require --only to run exactly its members and still
# reconcile the whole inventory, and refuse an unknown or repeated name.
#
# STRICT MODE (Rule 13). Every command whose non-zero status is EXPECTED says
# so on the spot: a member that fails, times out or is killed is the
# measurement, so its status is captured with `|| rc=$?` and read by the case
# below, never allowed to reach errexit. Same for the negative controls in
# the selftest, which exist to observe a red run. `-e` is here to catch the
# statuses nobody is reading, not to end the sweep at the first red member.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SIM_DIR="$ROOT/sw/litex"
LOG_FILTER="$SIM_DIR/litex_log.py"

#: Every supported standalone LiteX simulation, by basename. Growing sw/litex
#: means growing this list - the UNLISTED reconciliation makes forgetting it
#: a red run, and docs/testing/TESTING.md section 2 names the rule. A leg runs
#: its members in this order, and the first that generates a CPU compiles the
#: generator: one whose seconds hold the compile stands before those whose
#: seconds leave it out (scripts/ci_litex_legs.py, GENERATORS).
INVENTORY=(
  test_cpu_memory_port_cdc
  test_ctrl_arm_window
  test_ctrl_crossing
  test_ctrl_ledger
  test_ctrl_memory
  test_ctrl_chi_window
  test_ctrl_region_decode
  test_ctrl_fetch_port
  test_gmii_rx_capture
  test_gptp_tx_timestamp
  test_milan_arm_image
  test_milan_gmii_mii
  test_milan_jtag_bridge
  test_milan_jtag_image
  test_milan_ksz9031_starter
  test_milan_phy_port
  test_milan_rgmii_ksz9031
  test_nvm_split_target
  test_pp_boot_bus_freeze
  test_pp_mem_bridge
  test_retained_cdc_storage
  test_soc_timing_cuts
  test_zynq_image_rx
)

#: The members this run executes: the whole inventory, or one leg's --only
#: selection in inventory order.
SELECTED=("${INVENTORY[@]}")

TMO="${LITEX_SIM_TIMEOUT:-900}"
PROBE='import migen, litex'

probe() { "$1" -c "$PROBE" >/dev/null 2>&1; }

# The venv sweep.sh puts on PATH for every real build, derived from its own
# `export PATH="$HOME/<name>/venv/bin` line - never restated here, because a
# second spelling of the build interpreter is a second thing that has to
# stay true (the same derivation sw/builder/test_builder.py uses).
sweep_venv_python() {
  local name
  # `|| true`: no sweep.sh (a tree without sw/litex, or the selftest sandbox
  # before make_tree writes one) is a NAME NOT FOUND, not an error - sed's
  # status is the pipeline's under pipefail, and the empty name below is
  # already the answer for it.
  name="$(sed -n 's|^export PATH="\$HOME/\([^/"[:space:]:]*\)/venv/bin.*|\1|p' \
          "$SIM_DIR/sweep.sh" 2>/dev/null | head -n1)" || true
  [ -n "$name" ] && echo "$HOME/$name/venv/bin/python3"
}

# stdout: the interpreter. Return 0 found, 1 none (declared skip), 2 refused.
find_interpreter() {
  if [ -n "${MILAN_LITEX_PYTHON:-}" ]; then
    if [ -x "$MILAN_LITEX_PYTHON" ] && probe "$MILAN_LITEX_PYTHON"; then
      echo "$MILAN_LITEX_PYTHON"; return 0
    fi
    return 2
  fi
  local cand
  for cand in "$(command -v python3 || true)" "$(sweep_venv_python)"; do
    [ -n "$cand" ] && [ -x "$cand" ] && probe "$cand" && { echo "$cand"; return 0; }
  done
  return 1
}

# Narrow SELECTED to a comma-separated list of inventory members (#737).
select_members() {
  local t wanted name
  declare -A asked=()
  IFS=, read -r -a wanted <<< "$1"
  [ "${#wanted[@]}" -gt 0 ] || { echo "--only needs at least one member" >&2; return 2; }
  for name in "${wanted[@]}"; do
    [ -n "$name" ] || { echo "--only names an empty member" >&2; return 2; }
    [ -z "${asked[$name]:-}" ] || { echo "--only names $name more than once" >&2; return 2; }
    asked["$name"]=1
  done
  SELECTED=()
  for t in "${INVENTORY[@]}"; do
    [ -n "${asked[$t]:-}" ] || continue
    SELECTED+=("$t"); unset 'asked[$t]'
  done
  for name in "${!asked[@]}"; do
    echo "--only names $name, which is not in the inventory" >&2; return 2
  done
  return 0
}

list_inventory() {
  local t
  for t in "${INVENTORY[@]}"; do echo "sw/litex/$t.py"; done
}

run_aggregate() {
  local out="$1"
  mkdir -p "$out"
  rm -f "$out"/*.log "$out/verdicts.tsv"   # a stale log is not evidence
  : > "$out/verdicts.tsv"

  local pass=0 fail=0 skip=0 tmo=0 failed="" timedout="" t f name
  declare -A pinned=()
  for t in "${INVENTORY[@]}"; do pinned["$t"]=1; done

  # Reconciliation, both directions, before anything runs.
  for t in "${INVENTORY[@]}"; do
    if [ ! -f "$SIM_DIR/$t.py" ]; then
      fail=$((fail + 1)); failed="$failed $t"
      printf 'FAIL     %s   (MISSING: pinned in the inventory, no such file - a deleted\n' "$t"
      printf '         or renamed test may not vanish silently; reconcile the inventory)\n'
    fi
  done
  for f in "$SIM_DIR"/test_*.py; do
    [ -e "$f" ] || continue
    name="$(basename "$f" .py)"
    if [ -z "${pinned[$name]:-}" ]; then
      fail=$((fail + 1)); failed="$failed $name"
      printf 'FAIL     %s   (UNLISTED: present in sw/litex/ but not in the pinned\n' "$name"
      printf '         inventory - "one command runs every supported simulation" just\n'
      printf '         stopped being true; add it to INVENTORY in %s)\n' "scripts/run_litex_sims.sh"
    fi
  done

  local py="" find_rc=0
  py="$(find_interpreter)" || find_rc=$?
  if [ "$find_rc" -eq 2 ]; then
    echo "REFUSED: MILAN_LITEX_PYTHON is set but it" >&2
    echo "cannot import migen + litex. An explicit pin names the environment the" >&2
    echo "verdict is about, so it is never silently substituted. Point it at an" >&2
    echo "interpreter with the sw/litex/litex_pins.txt set, or unset it." >&2
    return 91
  fi

  local verdict start
  for t in "${SELECTED[@]}"; do
    [ -f "$SIM_DIR/$t.py" ] || continue
    if [ "$find_rc" -ne 0 ]; then
      skip=$((skip + 1))
      printf '%s\tSKIP\t0\n' "$t" >> "$out/verdicts.tsv"
      printf 'SKIP     %s   (declared: no interpreter here imports migen + litex;\n' "$t"
      printf '         point MILAN_LITEX_PYTHON at one, or install sw/litex/litex_pins.txt\n'
      printf '         and run scripts/ci_litex_env.py)\n'
      continue
    fi
    # A member that fails or is killed is the measurement, so its status is
    # taken here and read by the case below - errexit must not see it.
    local rc=0
    start=$SECONDS
    local statuses
    (cd "$SIM_DIR" && timeout -k 10 "$TMO" "$py" "$t.py") 2>&1 | "$py" "$LOG_FILTER" > "$out/$t.log" || {
      statuses=("${PIPESTATUS[@]}")
      [ "${statuses[1]}" -eq 0 ] || { echo "REFUSED: could not write the public simulation log" >&2; return 91; }
      rc="${statuses[0]}"
    }
    # Rule 6: a script that PRINTS a failure (or nothing) and exits 0 is a
    # masked verdict. Every member ends with an explicit `RESULT: PASS`.
    #
    # A MEMBER MAY ALSO DECLARE A SKIP, and that is not a masked verdict: a
    # member whose host lacks a tool it needs (test_gptp_tx_timestamp without
    # Verilator, #360) prints `RESULT: SKIP <reason>` and exits 0. It is
    # counted SKIPPED, never passed and never failed - an absent tool is not
    # evidence either way, and a skip reported as a failure buries the real
    # ones. It still makes the sweep INCOMPLETE below, exactly as the
    # interpreter skip does, so no green here claims a run that did not
    # happen. The reason is quoted from the member's own line, because a skip
    # whose reason lives only in a log nobody opens is the silence this
    # aggregate exists to end.
    if [ "$rc" -eq 0 ] && ! grep -q '^RESULT: PASS$' "$out/$t.log"; then
      if grep -q '^RESULT: SKIP' "$out/$t.log"; then rc=94; else rc=93; fi
    fi
    case "$rc" in
      0)   verdict=PASS ;; 94) verdict=SKIP ;; 124|137) verdict=TIMEOUT ;; *) verdict=FAIL ;;
    esac
    printf '%s\t%s\t%s\n' "$t" "$verdict" "$((SECONDS - start))" >> "$out/verdicts.tsv"
    case "$rc" in
      0)   pass=$((pass + 1)); printf 'PASS     %s   (%ss)\n' "$t" "$((SECONDS - start))" ;;
      94)  skip=$((skip + 1))
           printf 'SKIP     %s   (declared by the member: %s)\n' "$t" \
                  "$(sed -n 's/^RESULT: SKIP[[:space:]]*//p' "$out/$t.log" | head -n1)" ;;
      93)  fail=$((fail + 1)); failed="$failed $t"
           printf 'FAIL     %s   (exited 0 without `RESULT: PASS` - a masked verdict)\n' "$t" ;;
      124|137)
           tmo=$((tmo + 1)); timedout="$timedout $t"
           printf 'TIMEOUT  %s   (%ss wall clock - result UNKNOWN, not a failure)\n' \
                  "$t" "$TMO" ;;
      *)   fail=$((fail + 1)); failed="$failed $t"; printf 'FAIL     %s\n' "$t" ;;
    esac
    if [[ "$verdict" == FAIL || "$verdict" == TIMEOUT ]]; then
      tail -n 80 "$out/$t.log"
    fi
  done

  echo "----------------------------------------------------------------"
  echo "simulations: ${#SELECTED[@]}   passed: $pass   failed: $fail" \
       "  skipped: $skip   timed out: $tmo"
  if [ "${#SELECTED[@]}" -ne "${#INVENTORY[@]}" ]; then
    echo "selection: ${#SELECTED[@]} of the ${#INVENTORY[@]}-member inventory; the" \
         "reconciliation covered all of it"
  fi
  [ -n "$failed" ] && echo "failing:$failed"
  if [ -n "$timedout" ]; then
    echo "TIMED OUT (result unknown, NOT a failure):$timedout"
  fi
  if [ "$skip" -gt 0 ] && [ "$fail" -eq 0 ]; then
    echo "INCOMPLETE: $skip declared skip(s) - this green is not the full aggregate."
  fi
  if [ -n "$py" ]; then printf 'logs: %s\n' "$out" | "$py" "$LOG_FILTER"; fi

  [ "$fail" -gt 89 ] && return 89
  [ "$fail" -gt 0 ] && return "$fail"
  [ "$tmo" -gt 0 ] && return 92
  [ "$skip" -gt 0 ] && return 90
  return 0
}

# --- the negative controls ---------------------------------------------------

selftest() {
  local real_py
  real_py="$(command -v python3)" || { echo "selftest needs python3" >&2; return 2; }
  local checks=0 fails=0
  ck() {   # ck <name> <want_rc> <got_rc> <needle> <output>
    checks=$((checks + 1))
    if [ "$3" -eq "$2" ] && printf '%s' "$5" | grep -q "$4"; then
      printf '  [ok]   %s\n' "$1"
    else
      fails=$((fails + 1))
      printf '  [FAIL] %s: wanted exit %s + /%s/, got exit %s\n' "$1" "$2" "$4" "$3"
      printf '%s\n' "$5" | sed 's/^/         | /'
    fi
  }

  local sand
  sand="$(mktemp -d)" || return 2
  # shellcheck disable=SC2064
  trap "rm -rf '$sand'" RETURN

  # A python3 shim that passes the import probe and otherwise runs the real
  # interpreter, so the sandbox needs no LiteX; and one that fails the probe.
  mkdir -p "$sand/bin-ok" "$sand/bin-no"
  printf '#!/bin/sh\nif [ "$1" = "-c" ] && [ "$2" = "%s" ]; then exit 0; fi\nexec %s "$@"\n' \
         "$PROBE" "$real_py" > "$sand/bin-ok/python3"
  printf '#!/bin/sh\nif [ "$1" = "-c" ] && [ "$2" = "%s" ]; then exit 1; fi\nexec %s "$@"\n' \
         "$PROBE" "$real_py" > "$sand/bin-no/python3"
  chmod +x "$sand/bin-ok/python3" "$sand/bin-no/python3"

  make_tree() {   # $1 = tree root; members are trivial passers
    local t
    mkdir -p "$1/scripts" "$1/sw/litex"
    cp "$ROOT/scripts/run_litex_sims.sh" "$1/scripts/"
    cp "$LOG_FILTER" "$1/sw/litex/"
    printf 'export PATH="$HOME/no-such-venv-297/venv/bin:$PATH"\n' > "$1/sw/litex/sweep.sh"
    for t in "${INVENTORY[@]}"; do
      printf 'import sys\nprint("%s: 1 checks: 1 PASS, 0 FAIL")\n' "$t" > "$1/sw/litex/$t.py"
      printf 'print("RESULT: PASS")\nsys.exit(0)\n' >> "$1/sw/litex/$t.py"
    done
  }
  arm() {   # arm <tree> <shim> [VAR=... ...] [-- runner arguments] -> runs the sandbox copy
    local tree="$1" shim="$2" vars=(); shift 2
    while [ "$#" -gt 0 ] && [ "$1" != -- ]; do vars+=("$1"); shift; done
    [ "$#" -eq 0 ] || shift
    env -u MILAN_LITEX_PYTHON "${vars[@]}" PATH="$sand/$shim:$PATH" \
        "$tree/scripts/run_litex_sims.sh" "$tree/logs" "$@" 2>&1
  }

  local out rc
  make_tree "$sand/a"
  rc=0; out="$(arm "$sand/a" bin-ok)" || rc=$?
  # the expected count is the inventory's size, never a literal: a member
  # joining the inventory must not turn the green control red
  ck "green control: a sandbox where everything passes exits 0" 0 "$rc" \
     "passed: ${#INVENTORY[@]}\b" "$out"

  make_tree "$sand/b"
  cat > "$sand/b/sw/litex/test_pp_mem_bridge.py" <<'PYTHON'
import os
import sys
print(f"planted bridge failure: {__file__} {os.environ['HOME']}/cache/bridge HTTP 429", file=sys.stderr)
sys.exit(1)
PYTHON
  rc=0; out="$(HOME="$sand/test-home" arm "$sand/b" bin-ok)" || rc=$?
  ck "a planted failing simulation turns the aggregate red, named" 1 "$rc" \
     "failing: test_pp_mem_bridge" "$out"
  local diagnostic
  for diagnostic in "$out" "$(cat "$sand/b/logs/test_pp_mem_bridge.log")"; do
    ck "the published diagnostic retains the relative paths and dependency failure" 1 "$rc" \
       'planted bridge failure: <checkout>/sw/litex/test_pp_mem_bridge.py <home>/cache/bridge HTTP 429' "$diagnostic"
    checks=$((checks + 1))
    if [[ "$diagnostic" == *"$sand/b"* || "$diagnostic" == *"$sand/test-home"* ]]; then
      fails=$((fails + 1))
      echo "  [FAIL] published diagnostic contains an absolute checkout or home prefix"
    fi
  done

  make_tree "$sand/c"
  printf 'import sys\nprint("RESULT: FAIL")\nsys.exit(0)\n' \
         > "$sand/c/sw/litex/test_pp_boot_bus_freeze.py"
  rc=0; out="$(arm "$sand/c" bin-ok)" || rc=$?
  ck "a script that fails but exits 0 is a FAIL (masked verdict)" 1 "$rc" \
     "masked verdict" "$out"

  make_tree "$sand/d"
  rm "$sand/d/sw/litex/test_pp_mem_bridge.py"
  rc=0; out="$(arm "$sand/d" bin-ok)" || rc=$?
  ck "a deleted inventory member is a FAIL (MISSING), not a silence" 1 "$rc" \
     "MISSING" "$out"

  make_tree "$sand/e"
  printf 'import sys\nprint("RESULT: PASS")\nsys.exit(0)\n' \
         > "$sand/e/sw/litex/test_rogue.py"
  rc=0; out="$(arm "$sand/e" bin-ok)" || rc=$?
  ck "a test_*.py outside the inventory is a FAIL (UNLISTED)" 1 "$rc" \
     "UNLISTED" "$out"

  make_tree "$sand/f"
  rc=0; out="$(HOME="$sand" arm "$sand/f" bin-no)" || rc=$?
  ck "no usable interpreter: every member a declared skip, exit 90" 90 "$rc" \
     "SKIP" "$out"

  make_tree "$sand/g"
  rc=0; out="$(arm "$sand/g" bin-ok MILAN_LITEX_PYTHON="$sand/no-such-python")" || rc=$?
  ck "an explicit MILAN_LITEX_PYTHON that cannot probe is REFUSED" 91 "$rc" \
     "REFUSED" "$out"

  # The member-declared skip, both halves: it must be COUNTED as a skip
  # rather than as the masked verdict arm (c) above, and it must not be
  # counted as a pass. The reason has to reach the summary, so the needle is
  # the member's own text and not just the word SKIP.
  make_tree "$sand/i"
  printf 'import sys\nprint("RESULT: SKIP (no widget on PATH)")\nsys.exit(0)\n' \
         > "$sand/i/sw/litex/test_pp_mem_bridge.py"
  rc=0; out="$(arm "$sand/i" bin-ok)" || rc=$?
  ck "a member-declared skip is SKIPPED with its reason, exit 90" 90 "$rc" \
     "declared by the member: (no widget on PATH)" "$out"
  ck "a member-declared skip is not counted as a pass" 90 "$rc" \
     "passed: $(( ${#INVENTORY[@]} - 1 ))\b" "$out"

  make_tree "$sand/h"
  printf 'import time\ntime.sleep(30)\n' > "$sand/h/sw/litex/test_pp_mem_bridge.py"
  rc=0; out="$(arm "$sand/h" bin-ok LITEX_SIM_TIMEOUT=1)" || rc=$?
  ck "a wall-clock kill is UNKNOWN (exit 92), never a pass or a failure" 92 "$rc" \
     "TIMEOUT" "$out"

  # One leg (#737). Two members named out of order, and a planted failure
  # outside them: exactly the two run, in inventory order, and pass.
  make_tree "$sand/j"
  printf 'import sys\nprint("RESULT: FAIL")\nsys.exit(1)\n' \
         > "$sand/j/sw/litex/test_soc_timing_cuts.py"
  rc=0; out="$(arm "$sand/j" bin-ok -- --only test_pp_mem_bridge,test_ctrl_memory)" || rc=$?
  ck "--only runs exactly its members, a failure outside them unrun" 0 "$rc" \
     "passed: 2\b" "$out"
  rc=0; [ "$(cut -f1,2 "$sand/j/logs/verdicts.tsv")" = \
          "$(printf 'test_ctrl_memory\tPASS\ntest_pp_mem_bridge\tPASS')" ] || rc=1
  ck "--only records one verdict row per member, in inventory order" 0 "$rc" \
     "verdicts" "verdicts.tsv"

  make_tree "$sand/k"
  rm "$sand/k/sw/litex/test_soc_timing_cuts.py"
  rc=0; out="$(arm "$sand/k" bin-ok -- --only test_pp_mem_bridge)" || rc=$?
  ck "--only still reconciles the whole inventory (MISSING outside it)" 1 "$rc" \
     "MISSING" "$out"

  make_tree "$sand/l"
  rc=0; out="$(arm "$sand/l" bin-ok -- --only test_pp_mem_bridge,test_rogue)" || rc=$?
  ck "--only refuses a name outside the inventory" 2 "$rc" "not in the inventory" "$out"
  rc=0; out="$(arm "$sand/l" bin-ok -- --only test_pp_mem_bridge,test_pp_mem_bridge)" || rc=$?
  ck "--only refuses a repeated name" 2 "$rc" "more than once" "$out"
  rc=0; out="$(arm "$sand/l" bin-ok -- --only test_pp_mem_bridge --only test_ctrl_memory)" || rc=$?
  ck "--only given twice is refused" 2 "$rc" "more than once" "$out"

  printf '\nrun_litex_sims selftest: %s checks: %s PASS, %s FAIL\n' \
         "$checks" "$((checks - fails))" "$fails"
  if [ "$fails" -gt 0 ]; then echo "RESULT: FAIL"; return 2; fi
  echo "RESULT: PASS"
  return 0
}

# --- entry -------------------------------------------------------------------

OUT=""
MODE=run
ONLY=""
ONLY_SET=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --list)     MODE=list; shift ;;
    --selftest) MODE=selftest; shift ;;
    --only)
      [ "$#" -ge 2 ] || { echo "--only needs a member list" >&2; exit 2; }
      [ "$ONLY_SET" -eq 0 ] || { echo "--only given more than once" >&2; exit 2; }
      ONLY="$2"; ONLY_SET=1; shift 2 ;;
    -*)         echo "unknown option: $1" >&2; exit 2 ;;
    *)
      [ -z "$OUT" ] || { echo "more than one output directory" >&2; exit 2; }
      OUT="$1"; shift ;;
  esac
done

if [ "$ONLY_SET" -eq 1 ]; then
  [ "$MODE" = run ] || { echo "--only selects members of a run" >&2; exit 2; }
  select_members "$ONLY" || exit 2
fi

case "$MODE" in
  list)     list_inventory ;;
  selftest) selftest ;;
  run)      run_aggregate "${OUT:-$ROOT/.litex-sim-logs}" ;;
esac
