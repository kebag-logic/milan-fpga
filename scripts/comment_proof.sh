#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# comment_proof.sh - prove that a pull request changed only comments, in two views, or refuse it.
# How it works and what SAME means: docs/testing/MOVE_PROOF.md, section "Comment-only pull requests".
#
#   scripts/comment_proof.sh --base ROOT --head ROOT [--work DIRECTORY] [--gate PATH]
#
# Both roots are clean git checkouts and the head's repository holds the base's commit. The known builds
# are the gate's records, one per top, each read with the record's defines and with SYNTHESIS undefined
# (the benches' set).
#   View 1, synthesis:  for every top, the netlist sv-elab elaborates with the move proof's reader line and
#                       the gate's images is byte-identical once source positions are dropped.
#   View 2, simulation: for every known build, the simulator's preprocessor (`verilator -E -P`) writes the
#                       same text and leaves the same macros defined.
# Every changed file must be read by a known build. A changed file that tests a macro other than SYNTHESIS
# is refused: no known build sets it, so no view would read the code under it.
# Exit status: 0 same, 1 differs, 2 refused (not proven: the pull request takes the normal gates and a human
# review), 3 tool failure.
set -Eeuo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
TOOL_ROOT="$(dirname "$HERE")"
# shellcheck source=move_proof/tool_pins.sh
source "$HERE/move_proof/tool_pins.sh"  # stage_tools
# shellcheck source=move_proof/sides.sh
source "$HERE/move_proof/sides.sh"  # commits, record, images and elaboration of one side
HDL_FILE_RE='\.(sv|svh|v|vh)$'
MACRO_TEST_RE='`(ifdef|ifndef|elsif)[[:space:]]+[A-Za-z_][A-Za-z0-9_$]*'
# Source positions are all a comment may change in a netlist; internal names are numbered afresh.
NORMALISE='attrmap -remove src; attrmap -modattr -remove src; rename -enumerate'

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
  [[ $GATE =~ $INPUT_NAME_RE ]] || fail 2 "--gate '$GATE' is not a plain relative path"
  [ -d "$BASE_ROOT" ] && [ -d "$HEAD_ROOT" ] || fail 2 "--base and --head must be checkouts"
  BASE_ROOT="$(cd "$BASE_ROOT" && pwd -P)"
  HEAD_ROOT="$(cd "$HEAD_ROOT" && pwd -P)"
  mkdir -p "$WORK_PARENT"
  WORK="$(mktemp -d "$(cd "$WORK_PARENT" && pwd -P)/comment_proof.XXXXXX")"
  echo "work directory: $WORK"
}

# ---- commits: only HDL files were modified, and none in a way the views cannot see --------------------

check_changed_files() {
  local kind path root hit
  while read -r kind path; do
    [[ $path =~ $HDL_FILE_RE ]] || fail 2 "commits: $path is not a SystemVerilog or Verilog file"
    for root in "$BASE_ROOT" "$HEAD_ROOT"; do
      hit="$(grep -m1 -noE -- "$MACRO_TEST_RE" "$root/$path" | grep -vE '[[:space:]]SYNTHESIS$' | head -n 1 || true)"
      [ -z "$hit" ] \
        || fail 2 "commits: $path tests a macro no known build sets, so no view reads the code under it: $hit"
    done
  done < "$WORK/changed.lst"
  echo "commits: $(wc -l < "$WORK/changed.lst") changed files"
}

# ---- the known builds ------------------------------------------------------------------------------

list_tops() {  # tops.lst: the gate's tops, the same list on both sides
  (cd "$BASE_ROOT" && "./$GATE" --list) > "$WORK/tops.base" || fail 3 "record: $GATE --list failed in the base"
  (cd "$HEAD_ROOT" && "./$GATE" --list) > "$WORK/tops.head" || fail 3 "record: $GATE --list failed in the head"
  cmp -s "$WORK/tops.base" "$WORK/tops.head" || fail 2 "record: the gate's list of tops changed"
  ! grep -qvxE "$MODULE_NAME_RE" "$WORK/tops.base" || fail 2 "record: the gate lists a top that is not a plain name"
  cp "$WORK/tops.base" "$WORK/tops.lst"
}

record_both() {  # <top>: the top's record on both sides; a comment cannot change what a build reads
  local list
  record_top "$WORK/base/$1" "$BASE_ROOT" "$1"
  record_top "$WORK/head/$1" "$HEAD_ROOT" "$1"
  for list in defines incdirs sources; do
    cmp -s "$WORK/base/$1/$list.lst" "$WORK/head/$1/$list.lst" || fail 2 "record: the $list of $1 changed"
  done
}

# ---- view 2: the simulator's preprocessor over each known build -------------------------------------

preprocess() {  # <side> <top> <set: record or bench>: <set>.pp, <set>.defines and the files read, <set>.d
  local dir="$WORK/$1/$2" args=(-E -P) item
  while IFS= read -r item; do
    [ "$3" = record ] || [ "$item" != SYNTHESIS ] || continue
    args+=("-D$item")
  done < "$dir/defines.lst"
  while IFS= read -r item; do args+=("+incdir+$item"); done < "$dir/incdirs.lst"
  mapfile -t -O "${#args[@]}" args < "$dir/sources.lst"
  # Relative paths from the root, so that neither text holds the checkout's own path.
  (cd "$(cat "$dir/root")" && verilator "${args[@]}" --MMD --Mdir "$dir/$3.mdir") > "$dir/$3.pp" 2> "$dir/$3.err" \
    || fail 2 "view 2: $2 does not preprocess in the $1 with the $3 defines: $(first_error "$dir/$3.err")"
  (cd "$(cat "$dir/root")" && verilator "${args[@]}" --dump-defines) > "$dir/$3.defines" 2>> "$dir/$3.err" \
    || fail 3 "view 2: $2: the macro table could not be written in the $1"
  cat "$dir/$3.mdir/"*.d > "$dir/$3.d"
}

simulation_view() {  # <top>
  local set
  for set in record bench; do
    preprocess base "$1" "$set"
    preprocess head "$1" "$set"
    cmp -s "$WORK/base/$1/$set.pp" "$WORK/head/$1/$set.pp" \
      || fail 1 "view 2: $1 preprocesses differently with the $set defines"
    cmp -s "$WORK/base/$1/$set.defines" "$WORK/head/$1/$set.defines" \
      || fail 1 "view 2: $1 leaves other macros defined with the $set defines"
    tr ' ' '\n' < "$WORK/head/$1/$set.d" >> "$WORK/read.lst"
  done
}

refuse_unread_files() {  # every changed file is read by a known build, as the preprocessor lists them
  local kind path
  while read -r kind path; do
    grep -qxF -- "$path" "$WORK/read.lst" \
      || fail 2 "view 2: no known build reads $path (a bench's file list is not a known build)"
  done < "$WORK/changed.lst"
}

# ---- view 1: the netlist sv-elab elaborates for each top --------------------------------------------

synthesis_view() {  # <top>
  local side
  for side in base head; do
    bind_images "$WORK/$side/$1" "$WORK/$side/images" "$1"
    write_reader_args "$WORK/$side/$1"
    elaborate "$WORK/$side/$1" "$WORK/$side/images" "$1" "$NORMALISE"
  done
  cmp -s "$WORK/base/$1/netlist.il" "$WORK/head/$1/netlist.il" || fail 1 "view 1: the netlist of $1 differs"
}

main() {
  local top
  parse_args "$@"
  stage_tools
  read_commits
  list_changes M
  refuse_vendor_strings
  check_changed_files
  list_tops
  make_images "$WORK/base/images" "$BASE_ROOT"
  make_images "$WORK/head/images" "$HEAD_ROOT"
  : > "$WORK/read.lst"
  while IFS= read -r top; do
    record_both "$top"
    simulation_view "$top"
  done < "$WORK/tops.lst"
  refuse_unread_files
  echo "view 2: $(wc -l < "$WORK/tops.lst") records, each the same text and macros with both define sets"
  while IFS= read -r top; do synthesis_view "$top"; done < "$WORK/tops.lst"
  echo "view 1: $(wc -l < "$WORK/tops.lst") tops, each netlist byte-identical"
  echo "readers: sv-elab $(pinned sv-elab) with slang $(pinned slang), $(verilator --version | cut -d' ' -f1-2)"
  echo "$(verdict_word 0) only comments changed, in both views of every known build"
}

main "$@"
