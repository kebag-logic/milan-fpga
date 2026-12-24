#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# comment_proof.sh - prove that a pull request changed only comments, in two views, or refuse it.
# How it works and what SAME means: docs/testing/MOVE_PROOF.md, section "Comment-only pull requests".
#
#   scripts/comment_proof.sh --base ROOT --head ROOT [--work DIRECTORY] [--gate PATH]
#
# Both roots are clean checkouts; the changed paths are git's, from the base's commit to the head's.
#   View 1, synthesis:  for every top of the gate, sv2v then Yosys `hierarchy; proc; opt_clean`, and the
#                       two netlists are byte-identical.
#   View 2, simulation: for every changed file, the simulator's own preprocessor (`verilator -E -P`) gives
#                       the same text. A changed file must hold no directive or macro and no file may include
#                       it, so its text cannot depend on the macros defined where it is read.
# Exit status: 0 same, 1 differs, 2 refused (not proven: the pull request takes the normal gates and a human
# review), 3 tool failure.
set -Eeuo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
TOOL_ROOT="$(dirname "$HERE")"
# shellcheck source=move_proof/tool_pins.sh
source "$HERE/move_proof/tool_pins.sh"  # stage_tools: the versions CI installs
# shellcheck source=move_proof/pragmas.sh
source "$HERE/move_proof/pragmas.sh"  # pragma_line: the vendor pragmas move_proof.sh refuses too
# The only directives a changed file may hold, on lines of their own: neither tests nor uses a macro.
PLAIN_DIRECTIVE_RE='^[[:space:]]*`(default_nettype[[:space:]]+[a-z]+|timescale[[:space:]]+[0-9]+[a-z]+[[:space:]]*/[[:space:]]*[0-9]+[a-z]+)[[:space:]]*$'
SENTINEL='__comment_proof_tail__'
BACKTICK='`'  # the first character of every directive and macro

verdict_word() {  # <exit status>
  case "$1" in
    0) echo "SAME:" ;;
    1) echo "DIFFERS:" ;;
    2) echo "REFUSED:" ;;
    *) echo "TOOL FAILURE:" ;;
  esac
}

fail() {  # <exit status> <message>
  local status="$1"
  shift
  echo "$(verdict_word "$status") $*"
  exit "$status"
}

trap 'fail 3 "line $LINENO: an unchecked command failed"' ERR

parse_args() {
  BASE_ROOT="" HEAD_ROOT="" WORK_PARENT="${TMPDIR:-/tmp}" GATE="syn/yosys/run.sh"
  while [ "$#" -gt 0 ]; do
    [ "$#" -ge 2 ] || fail 2 "$1 needs a value"
    case "$1" in
      --base) BASE_ROOT="$2" ;;
      --head) HEAD_ROOT="$2" ;;
      --work) WORK_PARENT="$2" ;;
      --gate) GATE="$2" ;;
      *) fail 2 "unknown option $1 (see the head of $0)" ;;
    esac
    shift 2
  done
  [ -d "$BASE_ROOT" ] && [ -d "$HEAD_ROOT" ] || fail 2 "--base and --head must be checkouts"
  BASE_ROOT="$(cd "$BASE_ROOT" && pwd -P)"
  HEAD_ROOT="$(cd "$HEAD_ROOT" && pwd -P)"
  mkdir -p "$WORK_PARENT"
  WORK="$(mktemp -d "$(cd "$WORK_PARENT" && pwd -P)/comment_proof.XXXXXX")"
  echo "work directory: $WORK"
}

# ---- the changed paths ----------------------------------------------------------------------------

require_clean() {  # <root>: the views read the working tree, so it must be the commit
  [ -z "$(git -C "$1" status --porcelain --ignore-submodules=none)" ] \
    || fail 2 "$1 has changes or untracked files that are not committed"
}

changed_paths() {  # every changed path must be a modified regular HDL file; the list goes to changed.lst
  local base_commit line modes kind path
  require_clean "$BASE_ROOT"
  require_clean "$HEAD_ROOT"
  base_commit="$(git -C "$BASE_ROOT" rev-parse HEAD)"
  git -C "$HEAD_ROOT" diff --raw --no-renames --no-abbrev "$base_commit" HEAD > "$WORK/changes.raw" 2> "$WORK/changes.err" \
    || fail 3 "git cannot compare the base's commit with the head's: $(head -n 1 "$WORK/changes.err")"
  [ -s "$WORK/changes.raw" ] || fail 2 "nothing changed"
  : > "$WORK/changed.lst"
  while IFS= read -r line; do
    modes="${line%% *}"
    modes="${modes#:} ${line#* }"
    modes="${modes%% *}"
    kind="$(printf '%s' "$line" | cut -f1 | awk '{print $5}')"
    path="$(printf '%s' "$line" | cut -f2-)"
    [ "$kind" = M ] || fail 2 "$path: not a modification ($kind): renames, additions and deletions take the normal gates"
    case "$(printf '%s' "$line" | awk '{print $1 " " $2}')" in
      ":100644 100644"|":100755 100755") ;;
      *) fail 2 "$path: not a regular file of an unchanged mode (a submodule, a link or a mode change)" ;;
    esac
    case "$path" in
      *.sv|*.svh|*.v|*.vh) printf '%s\n' "$path" >> "$WORK/changed.lst" ;;
      *) fail 2 "$path: not a SystemVerilog or Verilog file" ;;
    esac
  done < "$WORK/changes.raw"
  echo "changed files: $(wc -l < "$WORK/changed.lst")"
}

# ---- the refusals per changed file ----------------------------------------------------------------

refuse_unreadable_forms() {  # <relative path>: what neither view can be trusted to compare
  local file side hit
  for side in "$BASE_ROOT" "$HEAD_ROOT"; do
    file="$side/$1"
    hit="$(pragma_line "$file")"
    [ -z "$hit" ] || fail 2 "$1: a vendor pragma, which both views drop and a vendor tool may obey: $hit"
    ! grep -qE '\\[[:space:]]*$' "$file" || fail 2 "$1: a line ends in a backslash"
  done
  cmp -s <(grep -F '//!' "$BASE_ROOT/$1" || true) <(grep -F '//!' "$HEAD_ROOT/$1" || true) \
    || fail 2 "$1: a //! line changed"
}

# A directive or a macro makes the text depend on the macros defined where the file is read: by the files
# before it, or by the file that includes it. The tool does not establish that state, so it refuses both.
refuse_macro_state() {  # <relative path>: no backtick but a plain directive line, the same on both sides
  local side hit
  for side in "$BASE_ROOT" "$HEAD_ROOT"; do
    hit="$(grep -n -F -- "$BACKTICK" "$side/$1" | grep -m1 -vE "^[0-9]+:${PLAIN_DIRECTIVE_RE#^}" || true)"
    [ -z "$hit" ] || fail 2 "$1: a directive or a macro, whose text depends on the macros defined where it is read: $hit"
  done
  cmp -s <(grep -F -- "$BACKTICK" "$BASE_ROOT/$1" || true) <(grep -F -- "$BACKTICK" "$HEAD_ROOT/$1" || true) \
    || fail 2 "$1: a \`default_nettype or \`timescale line changed"
}

refuse_included() {  # <relative path>: no file of either checkout includes the changed file
  local side name hit
  name="$(basename "$1" | sed 's/[][\.*^$]/\\&/g')"
  for side in "$BASE_ROOT" "$HEAD_ROOT"; do
    hit="$(git -C "$side" grep -n -E "${BACKTICK}include[[:space:]]*\"([^\"]*/)?$name\"" -- '*.sv' '*.svh' '*.v' '*.vh' \
      | head -n 1 || true)"
    [ -z "$hit" ] || fail 2 "$1 is included ($hit): it is read in the macro state of the file that includes it"
  done
}

# ---- view 2, simulation: the preprocessor per changed file ----------------------------------------

preprocess() {  # <root> <output>: the wrapper, which includes the changed file and then the sentinel
  (cd "$1" && verilator -E -P +incdir+. "$WORK/wrapper.sv") > "$2" 2> "$2.err" \
    || fail 3 "$RELATIVE does not preprocess on its own: $(grep -m1 Error "$2.err" | cut -c1-160)"
  grep -qx "$SENTINEL" "$2" || fail 2 "$RELATIVE: the text after the file is swallowed (an open comment)"
}

simulation_view() {  # <relative path>
  RELATIVE="$1"
  refuse_unreadable_forms "$1"
  refuse_included "$1"
  refuse_macro_state "$1"
  printf '`include "%s"\n%s\n' "$1" "$SENTINEL" > "$WORK/wrapper.sv"
  preprocess "$BASE_ROOT" "$WORK/base.pp"
  preprocess "$HEAD_ROOT" "$WORK/head.pp"
  cmp -s "$WORK/base.pp" "$WORK/head.pp" || fail 1 "view 2: $1 preprocesses differently"
  echo "view 2: $1 preprocesses to the same text"
}

# ---- view 1, synthesis: every gate top ------------------------------------------------------------

side_record() {  # <side dir> <root> <top>: the top's record, relative to the root, as sv2v arguments
  local side="$1" root="$2" top="$3" line value
  (cd "$root" && "./$GATE" --emit "$top") > "$side/$top.record" 2> "$side/$top.record.err" \
    || fail 3 "$GATE --emit $top failed in $root"
  : > "$side/$top.args"
  while IFS= read -r line; do
    value="${line#*=}"
    case "$line" in
      define=*) printf -- '-D%s\n' "$value" >> "$side/$top.args" ;;
      incdir=*|src=*)
        case "$value" in "$root"/*) ;; *) fail 2 "$top: $value is outside the checkout $root" ;; esac
        value="${value#"$root"/}"
        if [ "${line%%=*}" = incdir ]; then printf -- '-I\n' >> "$side/$top.args"; fi
        printf '%s\n' "$value" >> "$side/$top.args"
        ;;
    esac
  done < "$side/$top.record"
}

top_netlist() {  # <side dir> <root> <top>: sv2v, then hierarchy, proc and opt_clean, written as RTLIL
  local side="$1" root="$2" top="$3"
  local -a args
  side_record "$side" "$root" "$top"
  mapfile -t args < "$side/$top.args"
  if ! (cd "$root" && sv2v "--top=$top" "${args[@]}") > "$side/$top.v" 2> "$side/$top.sv2v.err"; then
    fail 3 "view 1: sv2v failed on $top in $root, see $side/$top.sv2v.err"
  fi
  (cd "$side" && yosys -q -l "$top.log" -p "read_verilog $top.v; hierarchy -check -top $top; proc; opt_clean; write_rtlil $top.il") \
    > "$side/$top.out" 2>&1 || fail 3 "view 1: Yosys failed on $top in $root"
}

list_tops() {  # the gate's tops, the same list on both sides
  (cd "$BASE_ROOT" && "./$GATE" --list) > "$WORK/tops.base" || fail 3 "$GATE --list failed in the base"
  (cd "$HEAD_ROOT" && "./$GATE" --list) > "$WORK/tops.head" || fail 3 "$GATE --list failed in the head"
  cmp -s "$WORK/tops.base" "$WORK/tops.head" || fail 2 "the gate's list of tops changed"
}

synthesis_view() {
  local top
  mkdir -p "$WORK/base" "$WORK/head"
  (cd "$BASE_ROOT" && "./$GATE" --roms "$WORK/base") > "$WORK/roms.base" 2>&1 || fail 3 "$GATE --roms failed in the base"
  (cd "$HEAD_ROOT" && "./$GATE" --roms "$WORK/head") > "$WORK/roms.head" 2>&1 || fail 3 "$GATE --roms failed in the head"
  while IFS= read -r top; do
    top_netlist "$WORK/base" "$BASE_ROOT" "$top"
    top_netlist "$WORK/head" "$HEAD_ROOT" "$top"
    cmp -s "$WORK/base/$top.il" "$WORK/head/$top.il" || fail 1 "view 1: the netlist of $top differs"
  done < "$WORK/tops.base"
  echo "view 1: $(wc -l < "$WORK/tops.base") tops, each netlist byte-identical"
}

main() {
  local file
  parse_args "$@"
  stage_tools
  changed_paths
  list_tops
  while IFS= read -r file; do simulation_view "$file"; done < "$WORK/changed.lst"
  synthesis_view
  echo "$(verdict_word 0) only comments changed, in both views"
}

main "$@"
