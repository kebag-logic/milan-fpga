#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# move_proof_shapes.sh - the verdict of a verbatim move: scripts/move_proof.sh once for every row of
# the shape table, in the table's order. docs/testing/MOVE_PROOF.md.
#
#   scripts/move_proof_shapes.sh --base ROOT --head ROOT --top MODULE --child MODULE --instance NAME \
#       --map FILE --mutant FILE [--timeout SECONDS] [--work DIRECTORY] [--table FILE] [--gate PATH]
#
# The author's control (--mutant) runs with the first row: what it shows, that the solver refuses a
# one-line fault in this child, does not depend on the shape. The run stops at the first row that is
# not proven, so a 1x1 failure costs no 8x8 run. Only `ALL ROWS PROVEN` with the default table is the
# verdict of a pull request; --table exists for the self-test.
#
# Exit status: 0 when every row is proven, else the status of the first row that is not.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
TABLE="$HERE/move_proof.shapes"

parse_args() {  # every option goes on to move_proof.sh except --table and --mutant
  PASS_ON=()
  MUTANT=""
  while [ "$#" -gt 0 ]; do
    [ "$#" -ge 2 ] || { echo "REFUSED: $1 needs a value"; exit 2; }
    case "$1" in
      --table) TABLE="$2" ;;
      --mutant) MUTANT="$2" ;;
      --param|--header) echo "REFUSED: $1 comes from the shape table, not the command line"; exit 2 ;;
      *) PASS_ON+=("$1" "$2") ;;
    esac
    shift 2
  done
  [ -n "$MUTANT" ] || { echo "REFUSED: a move's verdict needs the author's control, --mutant FILE"; exit 2; }
  [ -f "$TABLE" ] || { echo "REFUSED: no shape table at $TABLE"; exit 2; }
}

run_row() {  # <row number> <name> <header> [parameters...]: one proof; its status in ROW_STATUS
  local number="$1" name="$2" header="$3" args=() param
  shift 3
  for param in "$@"; do args+=(--param "$param"); done
  if [ "$number" = 1 ]; then args+=(--mutant "$MUTANT"); fi
  echo "== row $number, $name"
  ROW_STATUS=0
  "$HERE/move_proof.sh" "${PASS_ON[@]}" --header "$header" "${args[@]}" || ROW_STATUS=$?
}

main() {
  local line number=0 fields=() results=()
  parse_args "$@"
  while IFS= read -r line; do
    read -r -a fields <<< "$line"
    [ "${#fields[@]}" -ge 2 ] || continue
    [[ ${fields[0]} != '#'* ]] || continue
    number=$((number + 1))
    run_row "$number" "${fields[@]}"
    results+=("$(printf '%-24s exit %s' "${fields[0]}" "$ROW_STATUS")")
    [ "$ROW_STATUS" = 0 ] || break
  done < "$TABLE"
  echo "== shapes of $TABLE"
  printf '  %s\n' "${results[@]}"
  [ "$number" -gt 0 ] || { echo "REFUSED: the shape table has no row"; exit 2; }
  if [ "$ROW_STATUS" = 0 ]; then
    echo "ALL ROWS PROVEN: $number of $number"
  fi
  exit "$ROW_STATUS"
}

main "$@"
