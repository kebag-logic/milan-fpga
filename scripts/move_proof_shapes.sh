#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# move_proof_shapes.sh - the verdict of a verbatim move, or of a change that must keep the design (a
# comment-only change, for one): scripts/move_proof.sh once for every row of the shape table, in the
# table's order. docs/testing/MOVE_PROOF.md.
#
#   scripts/move_proof_shapes.sh --base ROOT --head ROOT --top MODULE [--child MODULE --instance NAME \
#       --map FILE --mutant FILE [--no-child-in ROW]...] [--work DIRECTORY] [--table FILE] [--gate PATH]
#   scripts/move_proof_shapes.sh --list-rows [--table FILE]
#
# --no-child-in names a row whose generate condition leaves the child out; name each one. Such a row proves
# that the top kept its circuit without the child, and it is refused when the child is there. In every other
# row the child must be there. The result says for each row which of the two proofs it was.
# A move's control (--mutant) runs with the first row that has the child: what it shows, that the solver
# refuses a one-line fault in this child, does not depend on the shape. The run stops at the first row that is
# not proven, so a 1x1 failure costs no 8x8 run. Only `ALL ROWS PROVEN` with the default table is the
# verdict of a pull request; --table exists for the self-test. --list-rows prints the rows as the run
# reads them, one per line, and runs nothing.
#
# A row of the map may name the shapes it is for, by the row names of the table (move_proof/map_shapes.sh). Each
# of its patterns must match a row that has the child, so no row of the map is left unread.
#
# Exit status: 0 when every row is proven, else the status of the first row that is not; 2 when the
# table itself is refused; 3 when the driver itself fails.
set -Eeuo pipefail
# Any command of the driver that fails unchecked is a tool failure, never a status a row could have.
trap 'echo "TOOL FAILURE: line $LINENO of the driver: an unchecked command failed"; exit 3' ERR
export LC_ALL=C  # so that [A-Za-z] in a pattern is ASCII, as in move_proof.sh

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
TABLE="$HERE/move_proof.shapes"
# shellcheck source=move_proof/map_shapes.sh
source "$HERE/move_proof/map_shapes.sh"  # the map's column of shapes
ROW_NAME_RE='^[A-Za-z0-9_.-]+$'
HEADER_RE='^([A-Za-z0-9_]+|-)$'
TIMEOUT_RE='^[1-9][0-9]*$'

refuse() {  # <message>
  echo "REFUSED: $*"
  exit 2
}

parse_args() {  # every option goes on to move_proof.sh except --table, --mutant, --no-child-in and --list-rows
  PASS_ON=()
  MUTANT=""
  MAP=""
  declare -gA CHILDLESS=()
  LIST_ONLY=0
  while [ "$#" -gt 0 ]; do
    if [ "$1" = --list-rows ]; then LIST_ONLY=1; shift; continue; fi
    [ "$#" -ge 2 ] || refuse "$1 needs a value"
    case "$1" in
      --table) TABLE="$2" ;;
      --mutant) MUTANT="$2" ;;
      --map) MAP="$2"; PASS_ON+=("$1" "$2") ;;
      --no-child-in) CHILDLESS["$2"]=1 ;;
      --expect-child) refuse "name the rows without the child with --no-child-in" ;;
      --param|--header|--timeout|--shape) refuse "$1 comes from the shape table, not the command line" ;;
      *) PASS_ON+=("$1" "$2") ;;
    esac
    shift 2
  done
  [ -f "$TABLE" ] || refuse "no shape table at $TABLE"
  if [ "$LIST_ONLY" = 0 ] && [[ " ${PASS_ON[*]} " == *" --child "* ]] && [ -z "$MUTANT" ]; then
    refuse "a move's verdict needs the author's control, --mutant FILE"
  fi
}

# Every row named by --no-child-in is one of the table, and at least one row has the child: a run in which
# none has it would prove nothing of the child.
check_childless() {
  local row
  for row in "${!CHILDLESS[@]}"; do
    [ -n "${ROW_NAMES[$row]:-}" ] || refuse "--no-child-in $row: the table has no such row"
  done
  [ "${#CHILDLESS[@]}" -lt "${#ROWS[@]}" ] || refuse "--no-child-in names every row, so no row would prove the child"
}

# Every shape pattern in the map matches a row that has the child: a row no shape uses would never be checked. What
# else a row must be is move_proof.sh's to say.
check_map_shapes() {
  local line number=0 fields=() pattern row used
  [ -f "$MAP" ] || return 0
  while IFS= read -r line || [ -n "$line" ]; do
    number=$((number + 1))
    read -r -a fields <<< "${line%%#*}"
    [[ ${fields[2]:-} =~ $MAP_SHAPES_RE ]] || continue
    while IFS= read -r pattern; do
      used=0
      for row in "${!ROW_NAMES[@]}"; do
        [ -n "${CHILDLESS[$row]:-}" ] || ! row_is_for "only:$pattern" "$row" || used=1
      done
      [ "$used" = 1 ] || refuse "$MAP:$number: no shape that has the child is named $pattern"
    done < <(map_patterns "${fields[2]}")
  done < "$MAP"
}

# ROWS: every row of the table, each checked; a last line without a newline is a row too. ROW_NAMES: their names.
read_table() {
  local line number=0 fields=()
  declare -gA ROW_NAMES=()
  ROWS=()
  while IFS= read -r line || [ -n "$line" ]; do
    number=$((number + 1))
    read -r -a fields <<< "${line%%#*}"
    [ "${#fields[@]}" -gt 0 ] || continue
    [ "${#fields[@]}" -ge 3 ] || refuse "$TABLE:$number: a row is a name, a header and a timeout, then parameters"
    [[ ${fields[0]} =~ $ROW_NAME_RE ]] || refuse "$TABLE:$number: '${fields[0]}' is not a row name"
    [[ ${fields[1]} =~ $HEADER_RE ]] || refuse "$TABLE:$number: '${fields[1]}' is not a header directory or -"
    [[ ${fields[2]} =~ $TIMEOUT_RE ]] || refuse "$TABLE:$number: '${fields[2]}' is not a timeout in seconds"
    [ -z "${ROW_NAMES[${fields[0]}]:-}" ] || refuse "$TABLE:$number: the row ${fields[0]} appears twice"
    ROW_NAMES["${fields[0]}"]=1
    ROWS+=("${fields[*]}")
  done < "$TABLE"
  [ "${#ROWS[@]}" -gt 0 ] || refuse "the shape table has no row"
}

# One proof; its status goes to ROW_STATUS. CONTROL holds the mutant until a row with the child has taken it.
run_row() {  # <row number> <name> <header or -> <timeout> [parameters...]
  local number="$1" name="$2" header="$3" timeout="$4" args=() param
  shift 4
  for param in "$@"; do args+=(--param "$param"); done
  # "-": the record's own header, as the gate builds it; the record is never rewritten.
  if [ "$header" != - ]; then args+=(--header "$header"); fi
  if [ -n "$MAP" ]; then args+=(--shape "$name"); fi
  if [ -n "${CHILDLESS[$name]:-}" ]; then
    args+=(--expect-child no)
  elif [ -n "$CONTROL" ]; then
    args+=(--mutant "$CONTROL")
    CONTROL=""
  fi
  echo "== row $number, $name"
  ROW_STATUS=0
  "$HERE/move_proof.sh" "${PASS_ON[@]}" --timeout "$timeout" "${args[@]}" | tee "$ROW_LOG" || ROW_STATUS=$?
}

solve_seconds() {  # the seconds each direction's solver ran in the last row, as move_proof.sh prints them
  sed -n 's/^solve: \([a-z]*\): the solver ran \([0-9]*\) s .*/\1 \2 s/p' "$ROW_LOG" | tr '\n' ' '
}

row_kind() {  # the kind of proof the last row was: the end of move_proof.sh's PROVEN line
  sed -n 's/^PROVEN: .*; //p' "$ROW_LOG"
}

main() {
  local row number=0 childless=0 kind note="" fields=() results=()
  parse_args "$@"
  read_table
  check_childless
  check_map_shapes
  if [ "$LIST_ONLY" = 1 ]; then
    printf '%s\n' "${ROWS[@]}"
    exit 0
  fi
  CONTROL="$MUTANT"
  ROW_LOG="$(mktemp)"
  trap 'rm -f "$ROW_LOG"' EXIT
  for row in "${ROWS[@]}"; do
    read -r -a fields <<< "$row"
    number=$((number + 1))
    run_row "$number" "${fields[@]}"
    kind="$(row_kind)"
    [[ $kind != *", as the caller states" ]] || childless=$((childless + 1))
    results+=("$(printf '%-24s exit %s  solve %s(limit %s s)  %s' "${fields[0]}" "$ROW_STATUS" "$(solve_seconds)" \
      "${fields[2]}" "$kind")")
    [ "$ROW_STATUS" = 0 ] || break
  done
  echo "== shapes of $TABLE"
  printf '  %s\n' "${results[@]}"
  if [ "$ROW_STATUS" = 0 ]; then
    [ "$childless" = 0 ] || note=", $childless of them without the child, as named"
    echo "ALL ROWS PROVEN: $number of ${#ROWS[@]}$note"
  fi
  exit "$ROW_STATUS"
}

main "$@"
