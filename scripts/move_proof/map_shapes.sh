# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# map_shapes.sh - the shapes a row of the name map is for, sourced by scripts/move_proof.sh and
# scripts/move_proof_shapes.sh, so both read the column alike.
#
# A row may end in `only:PATTERN[,PATTERN]...`. A pattern is a row name of the shape table, in which `*` stands
# for any text: `only:*-split`. scripts/proof_name_map.py holds the same rule for the tools in Python.
set -Eeuo pipefail  # as both callers set it

MAP_SHAPES_RE='^only:[A-Za-z0-9_.*-]+(,[A-Za-z0-9_.*-]+)*$'

map_patterns() {  # <column>: its patterns, one per line
  tr ',' '\n' <<< "${1#only:}"
}

row_is_for() {  # <column or ''> <shape>: a row without the column is for every shape
  local pattern
  [ -n "$1" ] || return 0
  while IFS= read -r pattern; do
    # unquoted, so that `*` matches; MAP_SHAPES_RE lets no other wildcard through
    # shellcheck disable=SC2053
    [[ $2 != $pattern ]] || return 0
  done < <(map_patterns "$1")
  return 1
}
