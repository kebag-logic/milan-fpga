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
#   View 2, simulation: for every changed file, the simulator's own preprocessor (`verilator -E -P` and
#                       `--dump-defines`) gives the same text under every setting of the macros it tests.
# Exit status: 0 same, 1 differs, 2 refused (the pull request takes the normal gates), 3 tool failure.
set -Eeuo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
TOOL_ROOT="$(dirname "$HERE")"
# shellcheck source=move_proof/tool_pins.sh
source "$HERE/move_proof/tool_pins.sh"  # stage_tools: the versions CI installs
MAX_MACROS=6
PRAGMA_WORDS='pragma|synopsys|translate_off|translate_on|full_case|parallel_case'
DIRECTIVE='`(ifdef|ifndef|elsif)'
MACRO_NAME='[[:space:]]+[A-Za-z_][A-Za-z0-9_$]*'
SENTINEL='__comment_proof_tail__'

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
  local file side
  for side in "$BASE_ROOT" "$HEAD_ROOT"; do
    file="$side/$1"
    [ "$(grep -oE "$DIRECTIVE" "$file" | wc -l)" = "$(grep -oE "$DIRECTIVE$MACRO_NAME" "$file" | wc -l)" ] \
      || fail 2 "$1: a conditional directive does not name its macro on the same line"
    ! grep -qwE "$PRAGMA_WORDS" "$file" || fail 2 "$1: a vendor pragma word, which both views drop and a vendor tool may obey"
    ! grep -qE '\\[[:space:]]*$' "$file" || fail 2 "$1: a line ends in a backslash"
  done
  cmp -s <(grep -F '//!' "$BASE_ROOT/$1" || true) <(grep -F '//!' "$HEAD_ROOT/$1" || true) \
    || fail 2 "$1: a //! line changed"
}

include_names() {  # <file> <list>: the name of every `include in the file; any other form of include is refused
  local line
  : > "$2"
  grep -F '`include' "$1" > "$2.lines" || true
  while IFS= read -r line; do
    [[ $line =~ ^[[:space:]]*\`include[[:space:]]+\"([^\"]+)\"[[:space:]]*(//.*)?$ ]] \
      || fail 2 "$RELATIVE: an include that is not \`include \"NAME\" on a line of its own: $line"
    printf '%s\n' "${BASH_REMATCH[1]}" >> "$2"
  done < "$2.lines"
}

included_files() {  # <root>: INCLUDED, the changed file and every file it includes, transitively, from the root
  local root="$1" file name dir found next queue=("$RELATIVE") incdirs=()
  declare -A visited=()
  INCLUDED=()
  mapfile -t incdirs < "$WORK/incdirs.lst"
  while [ "${#queue[@]}" -gt 0 ]; do
    file="${queue[0]}"
    queue=("${queue[@]:1}")
    [ -z "${visited[$file]:-}" ] || continue
    visited["$file"]=1
    INCLUDED+=("$file")
    include_names "$root/$file" "$WORK/includes.lst"
    while IFS= read -r name; do
      found=0
      # Every directory the preprocessor may search; a name found in several is followed in each.
      for dir in "$(dirname "$file")" . "$(dirname "$RELATIVE")" "${incdirs[@]}"; do
        [ -f "$root/$dir/$name" ] || continue
        found=1
        next="$(realpath -m --relative-to="$root" "$root/$dir/$name")"
        case "$next" in ../*) fail 2 "$RELATIVE: $file includes $name, outside the checkout" ;; esac
        queue+=("$next")
      done
      [ "$found" = 1 ] || fail 2 "$RELATIVE: $file includes $name, which is in no include directory"
    done < "$WORK/includes.lst"
  done
}

# A header the changed file includes may test a macro the changed file never names, or the changed file
# may set one before the include: the settings cover the conditionals of every included file too.
tested_macros() {  # macros.lst: the macros the conditionals of the changed file and all it includes test
  local root file
  : > "$WORK/conditionals.lst"
  for root in "$BASE_ROOT" "$HEAD_ROOT"; do
    included_files "$root"
    for file in "${INCLUDED[@]}"; do
      grep -ohE "$DIRECTIVE$MACRO_NAME" "$root/$file" >> "$WORK/conditionals.lst" || true
    done
  done
  awk '{print $2}' "$WORK/conditionals.lst" | sort -u > "$WORK/macros.lst"
}

predefined_macros() {  # the macros the preprocessor defines by itself
  : > "$WORK/empty.sv"
  verilator -E --dump-defines "$WORK/empty.sv" 2> "$WORK/predefined.err" | awk '{print $2}' | sort -u > "$WORK/predefined.lst" \
    || fail 3 "the preprocessor cannot list its own macros"
  [ -s "$WORK/predefined.lst" ] || fail 3 "the preprocessor lists no macro of its own"
}

# ---- view 2, simulation: the preprocessor per changed file ----------------------------------------

preprocess() {  # <root> <wrapper> <mode> <output> [defines...]
  local root="$1" wrapper="$2" mode="$3" output="$4" dir
  shift 4
  local includes=(+incdir+. "+incdir+$(dirname "$RELATIVE")")
  while IFS= read -r dir; do includes+=("+incdir+$dir"); done < "$WORK/incdirs.lst"
  (cd "$root" && verilator -E "$mode" "$@" "${includes[@]}" "$wrapper") > "$output" 2> "$output.err" \
    || fail 3 "$RELATIVE does not preprocess on its own: $(grep -m1 Error "$output.err" | cut -c1-160)"
}

compare_setting() {  # <setting number> <macros...>: one setting of the tested macros, both modes, both sides
  local setting="$1" defines=() bit=0 macro mode
  shift
  for macro in "$@"; do
    if (( (setting >> bit) & 1 )); then defines+=("-D$macro"); fi
    bit=$((bit + 1))
  done
  for mode in -P --dump-defines; do
    preprocess "$BASE_ROOT" "$WORK/wrapper.sv" "$mode" "$WORK/base.pp" "${defines[@]}"
    preprocess "$HEAD_ROOT" "$WORK/wrapper.sv" "$mode" "$WORK/head.pp" "${defines[@]}"
    if [ "$mode" = -P ]; then
      grep -qx "$SENTINEL" "$WORK/base.pp" && grep -qx "$SENTINEL" "$WORK/head.pp" \
        || fail 2 "$RELATIVE: the text after the file is swallowed (an open comment or macro)"
    fi
    cmp -s "$WORK/base.pp" "$WORK/head.pp" \
      || fail 1 "view 2: $RELATIVE preprocesses differently with ${defines[*]:-no define} ($mode)"
  done
}

simulation_view() {  # <relative path>
  local macros=() count setting
  RELATIVE="$1"
  refuse_unreadable_forms "$1"
  tested_macros
  mapfile -t macros < "$WORK/macros.lst"
  count="${#macros[@]}"
  [ "$count" -le "$MAX_MACROS" ] || fail 2 "$1 tests $count macros, more than $MAX_MACROS"
  if [ "$count" -gt 0 ] && printf '%s\n' "${macros[@]}" | grep -qxFf "$WORK/predefined.lst"; then
    fail 2 "$1 tests a macro the preprocessor defines by itself"
  fi
  printf '`include "%s"\n%s\n' "$1" "$SENTINEL" > "$WORK/wrapper.sv"
  for ((setting = 0; setting < (1 << count); setting++)); do
    compare_setting "$setting" "${macros[@]}"
  done
  echo "view 2: $1 is the same under $((1 << count)) settings of ${count} macros"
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
        if [ "${line%%=*}" = incdir ]; then
          printf -- '-I\n%s\n' "$value" >> "$side/$top.args"
          printf '%s\n' "$value" >> "$WORK/incdirs.all"
        else
          printf '%s\n' "$value" >> "$side/$top.args"
        fi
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

collect_incdirs() {  # every include directory of every top's record, for view 2
  local top
  : > "$WORK/incdirs.all"
  mkdir -p "$WORK/records"
  while IFS= read -r top; do side_record "$WORK/records" "$BASE_ROOT" "$top"; done < "$WORK/tops.base"
  sort -u "$WORK/incdirs.all" > "$WORK/incdirs.lst"
}

main() {
  local file
  parse_args "$@"
  stage_tools
  changed_paths
  list_tops
  collect_incdirs
  predefined_macros
  while IFS= read -r file; do simulation_view "$file"; done < "$WORK/changed.lst"
  synthesis_view
  echo "$(verdict_word 0) only comments changed, in both views"
}

main "$@"
