#!/usr/bin/env bash
#
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# Run the default Verilator sweep, or the separate scheduled physical suite.
#
#   scripts/run_all_suites.sh [outdir] [--wait] [--shard INDEX/TOTAL] [--physical-gptp]
#   scripts/run_all_suites.sh [--shard INDEX/TOTAL] --list
#   scripts/run_all_suites.sh [outdir] [--wait] --preflight-only
#   scripts/run_all_suites.sh [outdir] [--wait] --ci-pieces --no-preflight --shard INDEX/TOTAL
#
# --preflight-only runs the preflight self-tests below, under the same lock,
# log preparation and signal handling, and no suite: exit 0 when every one
# holds, 2 when one fails. --no-preflight skips them, and is accepted only
# with --ci-pieces: the hosted workers' run has a preflight job that runs them
# once for the head, and the verilator-suites aggregate requires that job's
# success for the same SHA (docs/testing/CI_WORKFLOWS.md, "Exhaustive
# validation"). The serial sweep, --physical-gptp and every local run keep
# their preflight. Issue #998; REQ-VER-01 and REQ-VER-04.
#
# Each suite is a directory with its own Makefile; the default target builds
# and runs every shape that suite owns (several own more than one - milan_dp
# runs legacy + N=4 + N=8, csr runs three windows). Per-suite output is written
# to <outdir>/<suite>.log so a failure can be read after the fact; the summary
# is the only thing on stdout.
#
# Exit status:
#   0        every suite passed AND every check count was readable
#   1..89    that many suites FAILED (unchanged - CI can still gate on it). A
#            suite whose make exited 0 while its log reports a failure - a
#            [FAIL] line or a tally counting one - is a FAILED suite here too
#            (scripts/suite_tally.py --verdict), because an assertion that
#            only logs is exactly the false green Rule 6 exists to stop.
#   90       every suite passed, but the CHECK ACCOUNTING is incomplete: some
#            suite's count could not be read, so the printed total is a partial
#            sum and must not be quoted. See scripts/suite_tally.py.
#   91       REFUSED: another sweep is already running in this tree.
#   92       some suite was KILLED BY THE WALL CLOCK. Its result is UNKNOWN -
#            it is not a failure and it is not a pass. Re-run it uncontended.
#   130/143  cancelled by INT/TERM; partial logs, no completed summary.
#   other    the launched process was stopped without cleanup: KILL, or HUP
#            or another fatal signal it does not handle, to it or its group.
#            The caller sees that signal. The sweep shell dies with it: no
#            later suite, no summary, no cleanup. A suite already running may
#            finish and holds the lock until then.
#
# Environment:
#   SUITE_TIMEOUT        explicit wall clock override for every selected suite.
#                        Defaults: 1800 s; capture_coherence gets 2400 s,
#                        milan_dp_mclk 3600 s, milan_dp 4800 s, the
#                        scheduled milan_dp_gptp 10800 s, media_phase
#                        1400 s, clock_hold 900 s, stream_query 720 s, gptp_ab 600 s,
#                        map_query and map_records 360 s,
#                        reboot_ctrl, input_loopback and input_loopback_dp
#                        300 s, and chi, ctr_change_arb, counter_query and
#                        gptp_tsu 240 s (suite_timeout below).
#                        See docs/testing/TESTING.md for the physical timer floor.
#   SUITE_SWEEP_LOCK     lock file path. Defaults to one per repo root, which
#                        is the obj_* collision domain. Point every worktree at
#                        ONE path to serialise sweeps machine-wide instead.
#
# ---------------------------------------------------------------------------
# Three things this script used to get wrong, all of which made it print a
# confident number that was not a measurement:
#
# 1. UNDER-COUNTING.  The total came from `grep -o 'checks: *[0-9]*'`, and the
#    tree emits FIVE different summary shapes: measured on 2026-07-28, that
#    grep saw zero from 29 of the 57 suite logs and only part of two more, a
#    shortfall of 37 784 checks against a figure this project quotes as its
#    evidence that a change is safe. Proven by adding 66 assertions to a suite
#    and watching the printed total not move at all. The tallying now lives in
#    scripts/suite_tally.py, which knows every shape AND FAILS LOUDLY on a
#    count it cannot read, because an unknown must never look like agreement.
#
# 2. CONCURRENT SWEEPS CORRUPTED EACH OTHER.  Every suite builds into a fixed
#    obj_* directory inside its own tb/verilator/<suite>/ (obj_dir, obj_nx,
#    obj_ctx, ...). Two sweeps in the same tree therefore compile and link into
#    the same objects at the same time, and the totals both of them print are
#    contaminated - silently. A whole-sweep lock now makes the second sweep
#    REFUSE instead. Per-invocation build directories would isolate rather than
#    serialise, but the obj_* names are hardcoded in all 57 suite Makefiles, so
#    that is a change to how every suite builds; refusing is the change that
#    only touches the accounting. NOTE the lock covers SWEEPS, not a hand-run
#    `make -C tb/verilator/<suite>` - that still races a sweep in the same tree.
#
# 3. THE WALL CLOCK MANUFACTURED RED RUNS.  Each suite runs under `timeout`,
#    and any non-zero status was recorded as a FAILING SUITE. Under CPU
#    contention from parallel lanes a perfectly healthy suite exceeds the wall
#    clock and got reported as a test failure -
#    costing someone a hunt for a defect that does not exist. `timeout` exits
#    124 when it is the one that killed the job, so that case is now its own
#    TIMEOUT verdict: not a pass, not a failure, an UNKNOWN, and the sweep says
#    so. Mode 1 makes a green run untrustworthy; mode 3 invented red ones.
#    (The lock cannot prevent mode 3: the contention comes from OTHER
#    worktrees, which have their own roots and so their own locks. What is
#    fixable is the accounting - a suite killed for an unrelated reason must
#    not present itself as a measurement in either direction.)
# ---------------------------------------------------------------------------
#
# NOTE: a run is NOT read-only on the tree. Some suites regenerate their
# `doc/TEST_RESULTS.md` evidence file, which carries a timestamp, so `git
# status` will show those as modified afterwards even when every count is
# unchanged. Commit them when the counts move; revert them when only the
# timestamp did.
# STRICT MODE, DECLINED, AND WHY (Rule 13, docs/development/CODE_QUALITY.md).
# This driver keeps `set -u` and takes neither `-e` nor `pipefail`. Errexit
# would END THE SWEEP AT THE FIRST RED SUITE, and continuing past a failing
# step is not an oversight here - it is the product. The loop below runs every
# selected suite, takes `timeout`'s status for each one, and turns the results
# into an exit code that is a COUNT: 1..89 failures, 90 incomplete accounting,
# 92 a wall-clock UNKNOWN. Under `-e` the first suite that exits non-zero -
# or the first one the wall clock kills, which defect 3 above says is not a
# failure at all - aborts the run at that line, and every number in the
# summary is then MISSING rather than wrong, which is the one outcome this
# script exists to prevent. The statuses that matter are already taken on the
# spot (`rc=$?` after each suite, `tally_rc=$?` after the count), and every
# prerequisite is tested with `if ! out=$(...)`, so this script already fails
# when the things it runs fail - which is what Rule 13 is asking for, and
# errexit is not how it gets there. `pipefail` is left out with the rest of
# the trio rather than added for a half-effect: on its own it does not clear
# the finding, and it would change the status of the `printf | sed` that
# indents a masked verdict.
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# A separate owner adopts and reaps the entire command subtree, even children
# that detach or ignore TERM. The launched PID becomes that owner, and it runs
# this shell in its own session; a parent-death signal kills this shell if the
# owner dies without cleanup, so a hard stop never leaves the loop detached.
# Install the shell's terminal traps before any selection, lock wait or
# preflight can start. The private argument is consumed only on re-entry from
# that owner; it is not a supported sweep option.
if [ "${1:-}" != "--owned-sweep" ]; then
  exec python3 "$ROOT/scripts/owned_process.py" -- bash "$0" --owned-sweep "$@"
fi
shift

# Every build and every mutant rebuild compiles the same Verilator runtime
# (verilated.cpp alone is most of a small model's compile) and, for a mutant,
# the same testbench. verilated.mk prefixes each compile with $(OBJCACHE), so
# where ccache is installed the sweep uses it: crf_rx's 23 mutants take 47 %
# less CPU on a cold cache, with byte-identical results. A caller's OBJCACHE,
# empty included, is kept; with no ccache nothing changes.
if [ -z "${OBJCACHE+set}" ] && command -v ccache > /dev/null 2>&1; then
  export OBJCACHE=ccache
fi
LOGS_READY=0
cancelled() {
  echo "CANCELLED: $1; no completed sweep result" >&2
  if [ "$LOGS_READY" = 1 ]; then
    echo "partial logs: $OUT" >&2
  else
    echo "logs were not prepared for this invocation" >&2
  fi
  exit "$2"
}
trap 'cancelled INT 130' INT
trap 'cancelled TERM 143' TERM

WAIT=0
OUT=""
SHARD="0/1"
LIST=0
PHYSICAL_GPTP=0
CI_PIECES=0
PREFLIGHT_ONLY=0
NO_PREFLIGHT=0
SHARD_GIVEN=0

#! the command line: [outdir] [--wait] [--shard INDEX/TOTAL] [--list]
parse_args() {
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --wait) WAIT=1; shift ;;
      --list) LIST=1; shift ;;
      --physical-gptp) PHYSICAL_GPTP=1; shift ;;
      --ci-pieces) CI_PIECES=1; shift ;;
      --preflight-only) PREFLIGHT_ONLY=1; shift ;;
      --no-preflight) NO_PREFLIGHT=1; shift ;;
      --shard)
        [ "$#" -ge 2 ] || { echo "--shard needs INDEX/TOTAL" >&2; exit 2; }
        SHARD="$2"; SHARD_GIVEN=1; shift 2 ;;
      --shard=*) SHARD="${1#--shard=}"; SHARD_GIVEN=1; shift ;;
      -*)        echo "unknown option: $1" >&2; exit 2 ;;
      *)
        [ -z "$OUT" ] || { echo "more than one output directory" >&2; exit 2; }
        OUT="$1"; shift ;;
    esac
  done
  if [ "$PREFLIGHT_ONLY" = 1 ] && \
     [ "$LIST$PHYSICAL_GPTP$CI_PIECES$NO_PREFLIGHT$SHARD_GIVEN" != 00000 ]; then
    echo "--preflight-only selects no suite: it takes only [outdir] and --wait" >&2
    exit 2
  fi
  if [ "$NO_PREFLIGHT" = 1 ] && [ "$CI_PIECES" != 1 ]; then
    echo "--no-preflight is only for --ci-pieces workers, whose run's preflight job" >&2
    echo "runs the self-tests once for the head; every other sweep keeps them" >&2
    exit 2
  fi
  OUT="${OUT:-$ROOT/.suite-logs}"
  # Prerequisites may change directory. Keep every log in the caller's OUT.
  case "$OUT" in
    /*) ;;
    *) OUT="$PWD/$OUT" ;;
  esac
}

#! the suites this invocation owns, into `suites` (or --list and out)
select_suites() {
  # Selection is delegated to a self-tested helper. Its default 0/1 result is
  # the default inventory in lexical order. The physical leg has its own
  # explicit selection. --list is read-only and takes no sweep lock.
  selector=(python3 "$ROOT/scripts/suite_shards.py"
    --suite-root "$ROOT/tb/verilator" --shard "$SHARD")
  [ "$PHYSICAL_GPTP" = 1 ] && selector+=(--physical-gptp)
  [ "$CI_PIECES" = 1 ] && selector+=(--ci-pieces)
  if [ "$LIST" = 1 ]; then
    exec "${selector[@]}"
  fi

  if ! selected_out=$("${selector[@]}" 2>&1); then
    echo "$selected_out" >&2
    exit 2
  fi
  mapfile -t suites < <(printf '%s' "$selected_out")
  if [ "${#suites[@]}" -eq 0 ]; then
    echo "shard $SHARD owns no suites; choose fewer workers" >&2
    exit 2
  fi
}

# --- concurrency guard -------------------------------------------------------
# Scope is the repo root, which is exactly the collision domain: the obj_* dirs
# live under this root's tb/verilator/. Separate worktrees have separate roots
# and so do not block each other.
refuse() {
  echo "REFUSING TO RUN: another sweep is already running in this tree." >&2
  echo "  tree: $ROOT" >&2
  if [ -r "$LOCK_OWNER" ]; then
    echo "  holder:" >&2
    sed 's/^/    /' "$LOCK_OWNER" >&2
  fi
  echo "  Concurrent sweeps share the per-suite obj_* build directories and" >&2
  echo "  corrupt each other's results, so the totals would be meaningless." >&2
  echo "  Wait for it, or re-run with --wait to queue behind it." >&2
  exit 91
}

#! serialise sweeps in this tree, and record who holds it
acquire_lock() {
  LOCK="${SUITE_SWEEP_LOCK:-$ROOT/.run_all_suites.lock}"
  LOCK_OWNER="$LOCK.owner"

  if command -v flock >/dev/null 2>&1; then
    exec 9>>"$LOCK" || { echo "cannot open $LOCK" >&2; exit 2; }
    if [ "$WAIT" = 1 ]; then
      flock 9 || { echo "cannot lock $LOCK" >&2; exit 2; }
    else
      flock -n 9 || refuse
    fi
    cleanup() { rm -f "$LOCK_OWNER"; }
  else
    # Portable fallback: mkdir is atomic. Staleness is checked against the
    # recorded pid so a crashed sweep cannot wedge the tree forever.
    LOCKDIR="$LOCK.d"
    while ! mkdir "$LOCKDIR" 2>/dev/null; do
      stale_pid=$(sed -n 's/^pid \([0-9]*\).*/\1/p' "$LOCK_OWNER" 2>/dev/null)
      if [ -n "$stale_pid" ] && ! kill -0 "$stale_pid" 2>/dev/null; then
        rm -rf "$LOCKDIR" "$LOCK_OWNER"; continue
      fi
      [ "$WAIT" = 1 ] || refuse
      sleep 20
    done
    cleanup() { rm -rf "$LOCKDIR" "$LOCK_OWNER"; }
  fi
  trap cleanup EXIT
  printf 'pid %s  host %s  started %s\n  outdir %s\n' \
         "$$" "$(uname -n)" "$(date -Is 2>/dev/null || date)" "$OUT" > "$LOCK_OWNER"
}

#! Declared per-suite defaults; an explicit caller override retains its meaning.
#! The CI runner contract pins every budget and each named suite.
#! #673, decision 6015726285: capture_coherence passed in 1642.280 s,
#! milan_dp in 3509.562 s; milan_dp_mclk timed out at 1800.008 s.
#! The new limits leave >=10% in each hosted shard's measured job envelope.
#! CI_WORKFLOWS.md records the samples and per-shard arithmetic.
#! #781: media_phase timed out at 900 s on hosted. 1400 s leaves more than
#! 10% over its projected hosted window (at most about 1240 s). Its own
#! hosted run then passed it in 582 s, and 1400 s is kept for that variance.
#! #1385: of two hosted nights of milan_dp_gptp one passed in 5597 s and one
#! was cut at 6900 s; its whole suite would have taken about 8900 s.
suite_timeout() {
  case "$1" in
    capture_coherence) printf '%s\n' "${SUITE_TIMEOUT:-2400}" ;;
    chi)               printf '%s\n' "${SUITE_TIMEOUT:-240}" ;;
    clock_hold)        printf '%s\n' "${SUITE_TIMEOUT:-900}" ;;
    counter_query)     printf '%s\n' "${SUITE_TIMEOUT:-240}" ;;
    csr_page)          printf '%s\n' "${SUITE_TIMEOUT:-720}" ;;
    ctr_change_arb)    printf '%s\n' "${SUITE_TIMEOUT:-240}" ;;
    gptp_ab)           printf '%s\n' "${SUITE_TIMEOUT:-600}" ;;
    gptp_tsu)          printf '%s\n' "${SUITE_TIMEOUT:-240}" ;;
    input_loopback)    printf '%s\n' "${SUITE_TIMEOUT:-300}" ;;
    input_loopback_dp) printf '%s\n' "${SUITE_TIMEOUT:-300}" ;;
    map_query)         printf '%s\n' "${SUITE_TIMEOUT:-360}" ;;
    map_records)       printf '%s\n' "${SUITE_TIMEOUT:-360}" ;;
    milan_dp)          printf '%s\n' "${SUITE_TIMEOUT:-4800}" ;;
    milan_dp_gptp)     printf '%s\n' "${SUITE_TIMEOUT:-10800}" ;;
    milan_dp_mclk)     printf '%s\n' "${SUITE_TIMEOUT:-3600}" ;;
    media_phase)       printf '%s\n' "${SUITE_TIMEOUT:-1400}" ;;
    reboot_ctrl)       printf '%s\n' "${SUITE_TIMEOUT:-300}" ;;
    stream_query)      printf '%s\n' "${SUITE_TIMEOUT:-720}" ;;
    *)                 printf '%s\n' "${SUITE_TIMEOUT:-1800}" ;;
  esac
}

#! Keep partial prerequisite output even if command substitution is interrupted.
preflight() {
  local name="$1"
  shift
  "$@" > "$OUT/preflight/$name.log" 2>&1
  local status=$?
  cat "$OUT/preflight/$name.log"
  return "$status"
}

#! Clear stale evidence only after acquiring the sweep's existing lock.
prepare_logs() {
  mkdir -p "$OUT/preflight" || exit 2
  rm -f "$OUT"/*.log "$OUT/preflight"/*.log || exit 2
  LOGS_READY=1
}

#! every self-test that has to hold before a 40-minute sweep is worth
#! starting. Each aborts with exit 2 and says which tool it distrusts; the
#! containment self-test's exit 3, a leftover temporary tree, is reported only.
run_preflight_gates() {
  if ! selftest_out=$(preflight test_suite_cancellation python3 "$ROOT/scripts/test_suite_cancellation.py" 2>&1); then
    echo "$selftest_out" >&2
    echo "ABORTING: sweep cancellation controls failed." >&2
    exit 2
  fi
  # The tallying tool gets its own gate, run BEFORE the 40-minute sweep rather
  # than after: if the thing that turns logs into the headline number is broken,
  # the number it would print is worthless and there is no point measuring.
  if ! selftest_out=$(preflight suite_tally python3 "$ROOT/scripts/suite_tally.py" --selftest 2>&1); then
    echo "$selftest_out" >&2
    echo "ABORTING: scripts/suite_tally.py fails its own self-test, so any check" >&2
    echo "total this sweep printed would be unreliable." >&2
    exit 2
  fi

  if ! selftest_out=$(preflight suite_shards python3 "$ROOT/scripts/suite_shards.py" --selftest 2>&1); then
    echo "$selftest_out" >&2
    echo "ABORTING: scripts/suite_shards.py fails its own self-test, so the" >&2
    echo "selected workers cannot be trusted to cover every suite once." >&2
    exit 2
  fi

  # Same argument, different gate: check_merge_containment.py decides whether a
  # merge left work behind, and a review pointed out it was wired into nothing at
  # all -- its only caller was a sentence in CONTRIBUTING.md telling a human to
  # run it. The CHECK itself is a post-merge act nobody can schedule from here,
  # but its self-test can be gated exactly like the tally's, so the tool cannot
  # rot into a green that means nothing between merges.
  #
  # Exit 3 is not a failing self-test (#438): every arm passed and only a
  # temporary tree it built could not be removed. Nothing the arms measured is
  # in doubt, so the sweep prints the leftover and goes on; aborting there once
  # stranded a required context on a change that never touched the checker.
  # Every other non-zero status still aborts.
  selftest_out=$(cd "$ROOT" && \
          preflight check_merge_containment python3 "$ROOT/scripts/check_merge_containment.py" --selftest 2>&1)
  selftest_rc=$?
  case "$selftest_rc" in
    0) ;;
    3) echo "$selftest_out" >&2
       echo "CLEANUP: scripts/check_merge_containment.py passed every self-test arm" >&2
       echo "but left a temporary tree behind; its verdicts stand, the sweep goes on." >&2 ;;
    *) echo "$selftest_out" >&2
       echo "ABORTING: scripts/check_merge_containment.py fails its own self-test," >&2
       echo "so its 'contained' verdicts cannot be trusted either." >&2
       exit 2 ;;
  esac

  # Third gate of the same family: check_results_fresh.py decides whether a
  # committed TEST_RESULTS.md still says what its campaign produces. It runs
  # inside the tsn_fuzz suite, where tsn-gen is, but its self-test belongs here
  # with the others - twelve of its seventeen arms assert a REFUSAL rather than a
  # pass (a stale copy, a leftover file, a silent log, a skipped campaign, a
  # sections table that does not add up, a stamp stripped off the wrong line), and
  # every one of them is a place a careless version would return a green it did
  # not earn. A gate that lost those arms would go on passing without saying
  # anything.
  #
  # Both numbers are derived, not typed: seventeen is the tally the tool prints on
  # every run, and twelve is how many of its arms expect a verdict other than OK.
  # A reader who doubts this line can settle it in nine seconds:
  #   python3 scripts/check_results_fresh.py --self-test
  if ! selftest_out=$(cd "$ROOT" && \
          preflight check_results_fresh python3 "$ROOT/scripts/check_results_fresh.py" --self-test 2>&1); then
    echo "$selftest_out" >&2
    echo "ABORTING: scripts/check_results_fresh.py fails its own self-test, so" >&2
    echo "its 'fresh' verdicts on generated evidence cannot be trusted." >&2
    exit 2
  fi

  # Fourth of the family: syn/yosys/check_list_hermetic.sh proves `run.sh --list`
  # needs only itself and scripts/yosys_shards.py - not a submodule, not
  # pp_srcs.py - which is the property the yosys-portability aggregate depends on
  # and the one #190 broke. It builds a submodule-free tree and its own negative
  # control, needs no yosys or sv2v, and is the durable check #191 deferred (#192).
  if ! selftest_out=$(cd "$ROOT" && preflight check_list_hermetic bash "$ROOT/syn/yosys/check_list_hermetic.sh" 2>&1); then
    echo "$selftest_out" >&2
    echo "ABORTING: syn/yosys/check_list_hermetic.sh fails: run.sh --list no" >&2
    echo "longer stands alone, so the portability aggregate could redden on a" >&2
    echo "submodule-free checkout again (#190)." >&2
    exit 2
  fi

  # Fifth of the family: xvlog_gate.py is a Vivado front-end parse gate whose
  # LIVE detection needs xvlog and so only runs on a bench box, but its parser,
  # its dedup and its ratchet diff are pure Python and rot the same way the tally
  # does. --selftest exercises those arms and skips the xvlog one cleanly, so the
  # gate cannot rot into a green between the bench runs that use it (#132).
  if ! selftest_out=$(cd "$ROOT" && \
          preflight xvlog_gate python3 "$ROOT/scripts/xvlog_gate.py" --selftest 2>&1); then
    echo "$selftest_out" >&2
    echo "ABORTING: scripts/xvlog_gate.py fails its own self-test, so its" >&2
    echo "front-end findings cannot be trusted either." >&2
    exit 2
  fi

  # Sixth of the family: check_merge_review_integrity.py reports a PR that merged
  # against a NEGATIVE review or left its linked Issue open. The scan itself is a
  # post-merge act over the GitHub window and cannot run from here, but its
  # --selftest drives the pure assess_pr core over fixtures - including the
  # negative control and a vacuity arm - so the detector cannot rot into a green
  # that means nothing (#180), exactly as the containment self-test above.
  if ! selftest_out=$(cd "$ROOT" && \
          preflight check_merge_review_integrity python3 "$ROOT/scripts/check_merge_review_integrity.py" --selftest 2>&1); then
    echo "$selftest_out" >&2
    echo "ABORTING: scripts/check_merge_review_integrity.py fails its own" >&2
    echo "self-test, so its review-integrity findings cannot be trusted." >&2
    exit 2
  fi
}

#! the sweep itself: one verdict line per suite, counters for the rest
run_suites() {
  pass=0; fail=0; tmo=0; failed=""; timedout=""
  echo "shard: $SHARD   selected suites: ${#suites[@]}"
  for suite in "${suites[@]}"; do
    d="$ROOT/tb/verilator/$suite"
    TMO=$(suite_timeout "$suite")
    if [ "$CI_PIECES" = 1 ] && [[ "$suite" == *__* ]]; then
      # Every piece inherits its parent budget; no case timeout is raised.
      TMO=$(suite_timeout "${suite%__*}")
      timeout "$TMO" python3 "$ROOT/scripts/ci_suite_pieces.py" run "$suite" \
        --receipts "$OUT/cases" > "$OUT/$suite.log" 2>&1
      rc=$?
      # The log is closed only now, so its digest goes into the leg's receipt here (#1322); a failed seal is a FAIL.
      if [ "$rc" -eq 0 ]; then
        python3 "$ROOT/scripts/ci_suite_pieces.py" seal "$suite" --receipts "$OUT/cases" --log "$OUT/$suite.log"
        rc=$?
      fi
    else
      timeout "$TMO" make -C "$d" > "$OUT/$suite.log" 2>&1
      rc=$?
    fi
    # Rule 6: a suite that PRINTS a failure and exits 0 is a masked verdict, and
    # make cannot read. The log is asked, with the same recognisers the tally
    # uses, whether it reports a failure - a [FAIL] line, or a tally counting
    # one - and a green that its own log contradicts is a FAIL here.
    masked_verdict=""
    if [ "$rc" -eq 0 ] && \
       ! masked_verdict=$(python3 "$ROOT/scripts/suite_tally.py" --verdict "$OUT/$suite.log" 2>&1); then
      rc=93
    fi
    case "$rc" in
      0)   pass=$((pass + 1)); printf 'PASS     %s\n' "$suite" ;;
      93)  fail=$((fail + 1)); failed="$failed $suite"
           printf 'FAIL     %s   (exited 0, but its log reports a failure - a masked verdict)\n' \
                  "$suite"
           printf '%s\n' "$masked_verdict" | sed 's/^/         /' ;;
      # 124: timeout(1) killed it. 137: SIGKILL, i.e. timeout's -k follow-up or
      # the OOM killer - either way the suite did not get to render a verdict.
      124|137)
           tmo=$((tmo + 1)); timedout="$timedout $suite"
           printf 'TIMEOUT  %s   (%ss wall clock - result UNKNOWN, not a failure)\n' \
                  "$suite" "$TMO" ;;
      *)   fail=$((fail + 1)); failed="$failed $suite"; printf 'FAIL     %s\n' "$suite" ;;
    esac
  done
}

#! the totals, the two lists, and the exit status CI reads
summarise() {
  echo "----------------------------------------------------------------"
  echo "suites: $((pass + fail + tmo))   passed: $pass   failed: $fail   timed out: $tmo"

  # The check total and the in-suite failure total both come from here, so the
  # two halves of the headline can never be derived by different rules.
  python3 "$ROOT/scripts/suite_tally.py" "$OUT" --quiet
  tally_rc=$?

  [ -n "$failed" ] && echo "failing suites:$failed"
  if [ -n "$timedout" ]; then
    echo "TIMED OUT (result unknown, NOT a failure):$timedout"
    echo "  A suite killed by the wall clock proves nothing either way. This is"
    echo "  usually CPU contention from a parallel sweep in another worktree -"
    echo "  re-run those suites uncontended, or raise SUITE_TIMEOUT."
  fi
  echo "logs: $OUT"

  [ "$fail" -gt 0 ] && exit "$fail"
  [ "$tmo"  -gt 0 ] && exit 92
  [ "$tally_rc" -ne 0 ] && exit 90
  exit 0
}

main() {
  parse_args "$@"
  if [ "$PREFLIGHT_ONLY" = 1 ]; then
    acquire_lock
    prepare_logs
    run_preflight_gates
    echo "preflight: every self-test passed; no suite was selected"
    echo "logs: $OUT/preflight"
    exit 0
  fi
  select_suites
  acquire_lock
  prepare_logs
  if [ "$NO_PREFLIGHT" = 1 ]; then
    echo "preflight: not run here; this run's preflight job runs it once for the head"
  else
    run_preflight_gates
  fi
  run_suites
  summarise
}

main "$@"
