#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# move_proof.sh - prove, for one shape, that a change kept the same circuit at the top, or say why not:
# a move of logic out of a parent module into a new child module, or a change that must keep the design as it
# is, a comment-only change for one. How it works and what PROVEN means: docs/testing/MOVE_PROOF.md.
# scripts/move_proof_shapes.sh runs it once for every row of the shape table.
#
#   scripts/move_proof.sh --base ROOT --head ROOT --top MODULE [--child MODULE --instance NAME --map FILE
#       [--mutant FILE] [--expect-child yes|no] [--shape NAME]] [--header DIRECTORY] [--param NAME=VALUE]...
#       [--timeout SECONDS] [--work DIRECTORY] [--gate PATH]
#
#   --base, --head  two clean git checkouts; the head's repository holds the base's commit
#   --child, --instance, --map
#                   a move: the head adds the child's file and an instance of it in the top; the map's rows,
#                   "<name in the parent> <path under the instance>", name what the move renamed. Without
#                   them the head must read the base's sources, and only modify files the row reads. An
#                   instance inside named generate blocks is given by its path, g_block.u_child
#   --mutant        the child's file with one line changed: the solver must refuse it (the control)
#   --expect-child  no: the caller states that this shape's generate condition leaves the child out. The row then
#                   proves that the top kept its circuit without it. The tool never decides this: a child that is
#                   missing from a row, or present in one stated to have none, is refused (default yes)
#   --shape         the shape's row name in scripts/move_proof.shapes. A map whose rows name shapes needs it: a row
#                   for this shape is used, and the child name of any other row must not exist here
#   --header        the shape's directory under configs/generated, put in the record's one header slot;
#                   the images are then that configuration's own
#   --param         a top parameter of the shape
#   --timeout       seconds the solver may take before the row counts as not proven (default 6600)
#   --work          where the fresh work directory is made (default: $TMPDIR or /tmp); it is kept
#   --gate          the gate script of each checkout, relative to its root (default syn/yosys/run.sh);
#                   it must answer `--emit TOP` with a record and `--roms DIR [--config NAME]` with images
#
# Exit status, decided by the stage that stopped the run:
#   0 proven, 1 not proven (an unproven cell, an inout port or a timeout), 2 refused (not proven either:
#   the change is outside what the tool can prove, and a human reviews it), 3 tool failure.
set -Eeuo pipefail
export LC_ALL=C  # so that [A-Za-z] in the patterns below is ASCII, as scripts/proof_name_map.py reads a name

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
TOOL_ROOT="$(dirname "$HERE")"
FIXED_SCRIPTS="$HERE/move_proof"
# shellcheck source=move_proof/tool_pins.sh
source "$FIXED_SCRIPTS/tool_pins.sh"  # stage_tools
# shellcheck source=move_proof/sides.sh
source "$FIXED_SCRIPTS/sides.sh"  # commits, record, images and elaboration of one side
# shellcheck source=move_proof/map_shapes.sh
source "$FIXED_SCRIPTS/map_shapes.sh"  # the map's column of shapes

# A name in the map, exactly as scripts/proof_name_map.py reads one: identifiers joined by dots, each with
# optional generate indexes such as g_lane[2].
MAP_NAME_RE='^[A-Za-z_][A-Za-z0-9_$]*(\[[0-9]+\])*(\.[A-Za-z_][A-Za-z0-9_$]*(\[[0-9]+\])*)*$'
# A module sv-elab names for one instance, TYPE$top.path, that Yosys commands read literally: no space,
# no slash and no wildcard character.
NETLIST_MODULE_RE='^[A-Za-z_][A-Za-z0-9_$.]*$'
# The child's instance: its name in the top, or the path to it through generate blocks. Without an index:
# Yosys reads `[` in a selection as a set of characters.
INSTANCE_RE='^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$'
PARAM_RE='^[A-Za-z_][A-Za-z0-9_]*=-?[0-9]+$'
HEADER_RE='^[A-Za-z0-9_]+$'
# The lint codes that say a net lost its driver or its reader: a kept check that reads a dead net.
LINT_CODES_RE='^%Warning-(UNDRIVEN|UNUSEDSIGNAL): '
# Seconds a solver that ignores the timeout's TERM is given before it is killed.
KILL_AFTER=10
CLAIM="netlist semantics as sv-elab reads the sources with the fixed reader line, use before declaration \
allowed, the record's defines and SYNTHESIS defined; not Vivado's reading; prints, checks, delays and x in a \
simulator are never claimed; builds with other defines, without SYNTHESIS among them, are not covered"

verdict_word() {  # <exit status>: the word a stop with that status is printed under
  case "$1" in
    0) echo "PROVEN:" ;;
    1) echo "NOT PROVEN:" ;;
    2) echo "REFUSED:" ;;
    *) echo "TOOL FAILURE:" ;;
  esac
}

fail() {  # <exit status> <message>: stop the run with the status of the stage that failed
  local status="$1"
  shift
  echo "${CONTROL_PREFIX:-}$(verdict_word "$status") $*"
  exit "$status"
}

# Any command that fails without its stage naming the status is a tool failure, never a pass.
trap 'fail 3 "line $LINENO: an unchecked command failed"' ERR

# ---- arguments ------------------------------------------------------------------------------------

usage() {  # the head of this file, its comment
  sed -n '3,/^set -Eeuo/{/^set -Eeuo/d; s/^# \{0,1\}//; p}' "$0"
  exit 0
}

parse_args() {
  BASE_ROOT="" HEAD_ROOT="" TOP="" CHILD="" INSTANCE="" MAP="" MUTANT="" HEADER="" EXPECT_CHILD="" SHAPE=""
  TIMEOUT=6600 WORK_PARENT="${TMPDIR:-/tmp}" GATE="syn/yosys/run.sh"
  PARAMS=()
  case "${1:-}" in --help|-h) usage ;; esac
  while [ "$#" -gt 0 ]; do
    [ "$#" -ge 2 ] || fail 2 "$1 needs a value"
    case "$1" in
      --base) BASE_ROOT="$2" ;;
      --head) HEAD_ROOT="$2" ;;
      --top) TOP="$2" ;;
      --child) CHILD="$2" ;;
      --instance) INSTANCE="$2" ;;
      --map) MAP="$2" ;;
      --mutant) MUTANT="$2" ;;
      --expect-child) EXPECT_CHILD="$2" ;;
      --shape) SHAPE="$2" ;;
      --header) HEADER="$2" ;;
      --param) PARAMS+=("$2") ;;
      --timeout) TIMEOUT="$2" ;;
      --work) WORK_PARENT="$2" ;;
      --gate) GATE="$2" ;;
      *) fail 2 "unknown option $1 (see the head of $0)" ;;
    esac
    shift 2
  done
  check_args
}

check_args() {
  local name param
  declare -A given=()
  check_mode
  for name in TOP CHILD; do
    [ "$name" = TOP ] || [ "$MOVE" = 1 ] || continue
    [[ ${!name} =~ $MODULE_NAME_RE ]] || fail 2 "--${name,,} '${!name}' is not a plain identifier"
  done
  [ "$MOVE" = 0 ] || check_instance
  for param in "${PARAMS[@]}"; do
    [[ $param =~ $PARAM_RE ]] || fail 2 "--param '$param' is not NAME=INTEGER"
    [ -z "${given[${param%%=*}]:-}" ] || fail 2 "--param ${param%%=*} is given twice"
    given["${param%%=*}"]=1
  done
  [ -z "$HEADER" ] || [[ $HEADER =~ $HEADER_RE ]] || fail 2 "--header '$HEADER' is not one directory name"
  [[ $TIMEOUT =~ ^[1-9][0-9]*$ ]] || fail 2 "--timeout '$TIMEOUT' is not a number of seconds"
  [[ $GATE =~ $INPUT_NAME_RE ]] || fail 2 "--gate '$GATE' is not a plain relative path"
  [ -d "$BASE_ROOT" ] && [ -d "$HEAD_ROOT" ] || fail 2 "--base and --head must be checkouts"
  [ "$MOVE" = 0 ] || [ -f "$MAP" ] || fail 2 "--map '$MAP' is not a file"
  [ -z "$MUTANT" ] || [ -f "$MUTANT" ] || fail 2 "--mutant '$MUTANT' is not a file"
  BASE_ROOT="$(cd "$BASE_ROOT" && pwd -P)"
  HEAD_ROOT="$(cd "$HEAD_ROOT" && pwd -P)"
  [ "$MOVE" = 0 ] || MAP="$(realpath "$MAP")"
  [ -z "$MUTANT" ] || MUTANT="$(realpath "$MUTANT")"
}

check_instance() {
  [[ $INSTANCE != *[][]* ]] \
    || fail 2 "--instance '$INSTANCE' has a generate index: a child inside a generate loop cannot be proven"
  [[ $INSTANCE =~ $INSTANCE_RE ]] || fail 2 "--instance '$INSTANCE' is not a name, or names joined by dots"
}

# MOVE: 1 for a move, 0 for a change that must keep the design. CHANGES: the kinds of change git may
# report, A(dded) and M(odified) for a move, M alone otherwise. HAS_CHILD: 1 when the head's top must hold the
# child in this shape, 0 when it must not.
check_mode() {
  if [ -n "$CHILD$INSTANCE$MAP" ]; then
    [ -n "$CHILD" ] && [ -n "$INSTANCE" ] && [ -n "$MAP" ] \
      || fail 2 "a move needs --child, --instance and --map; a change that keeps the design takes none of them"
    MOVE=1 CHANGES=AM HAS_CHILD=1
    check_expect_child
  else
    [ -z "$MUTANT" ] || fail 2 "--mutant is the control of a move: it needs --child, --instance and --map"
    [ -z "$EXPECT_CHILD" ] || fail 2 "--expect-child is about a move: it needs --child, --instance and --map"
    [ -z "$SHAPE" ] || fail 2 "--shape is about a move's map: it needs --child, --instance and --map"
    MOVE=0 CHANGES=M HAS_CHILD=0
  fi
}

check_expect_child() {
  case "${EXPECT_CHILD:-yes}" in
    yes) ;;
    no) HAS_CHILD=0 ;;
    *) fail 2 "--expect-child '$EXPECT_CHILD' is neither yes nor no" ;;
  esac
  [ "$HAS_CHILD" = 1 ] || [ -z "$MUTANT" ] \
    || fail 2 "--mutant needs a shape that holds the child: without it the mutant is never read"
}

make_work() {
  mkdir -p "$WORK_PARENT"
  WORK="$(mktemp -d "$(cd "$WORK_PARENT" && pwd -P)/move_proof.XXXXXX")"
  cp "$FIXED_SCRIPTS"/*.ys "$WORK/"
  echo "work directory: $WORK"
}

# ---- record: the head reads the base's sources, plus the child's file for a move -------------------

compare_records() {  # CHILD_FILE and PARENT_FILE for a move; only the change changed, and the record shows it
  local base="$WORK/base" head="$WORK/head"
  cmp -s "$base/defines.lst" "$head/defines.lst" || fail 2 "record: the head's record has other defines"
  cmp -s "$base/incdirs.lst" "$head/incdirs.lst" || fail 2 "record: the head's record has other include directories"
  if [ "$MOVE" = 1 ]; then
    compare_move_sources
  else
    cmp -s "$base/sources.lst" "$head/sources.lst" \
      || fail 2 "record: a change that keeps the design must read the base's sources, in the base's order"
  fi
}

compare_move_sources() {  # the head reads the base's sources plus the child's file, and changed the parent's
  local base="$WORK/base" head="$WORK/head" added others
  added="$(grep -vxF -f "$base/sources.lst" "$head/sources.lst" || true)"
  [ -n "$added" ] && [ "$(printf '%s\n' "$added" | wc -l)" = 1 ] \
    || fail 2 "record: the head's record must add exactly one source, the child's; it adds: ${added:-none}"
  grep -vxF -- "$added" "$head/sources.lst" | cmp -s - "$base/sources.lst" \
    || fail 2 "record: the head's record must keep the base's sources, in the base's order"
  CHILD_FILE="$added"
  grep -qxF "A $CHILD_FILE" "$WORK/changed.lst" || fail 2 "record: the child's file $CHILD_FILE is not new in the head"
  others="$(grep -v -e "^A $CHILD_FILE\$" -e "^M $GATE\$" "$WORK/changed.lst" || true)"
  [[ -n $others && $others != *$'\n'* && $others == "M "* ]] \
    || fail 2 "record: a move modifies the parent's file, adds the child's and may modify the gate; \
here: $(tr '\n' ' ' < "$WORK/changed.lst")"
  PARENT_FILE="${others#M }"
  grep -qxF "$PARENT_FILE" "$base/sources.lst" || fail 2 "record: the changed file $PARENT_FILE is not in the record"
  echo "parent file: $PARENT_FILE; child file: $CHILD_FILE"
}

# Only after compare_records: the records are compared as the gate wrote them, so a header option
# cannot make two different records look the same.
apply_header() {  # <side>: put the row's header directory in the record's one configs/generated slot
  local slots
  [ -n "$HEADER" ] || return 0
  slots="$(grep -c '^configs/generated/' "$WORK/$1/incdirs.lst" || true)"
  [ "$slots" = 1 ] || fail 2 "record: the record has $slots include directories under configs/generated, not one"
  sed -i "s#^configs/generated/.*#configs/generated/$HEADER#" "$WORK/$1/incdirs.lst"
}

record_mutant() {  # the mutant side: the head's record with the mutant in place of the child's file
  local side="$WORK/mutant"
  mkdir -p "$side"
  cp "$WORK/head/root" "$WORK/head/defines.lst" "$WORK/head/incdirs.lst" "$side/"
  awk -v child="$CHILD_FILE" -v mutant="$MUTANT" '$0 == child { $0 = mutant } { print }' \
    "$WORK/head/sources.lst" > "$side/sources.lst"
  diff "$HEAD_ROOT/$CHILD_FILE" "$MUTANT" > "$side/mutant.diff" || true
  [ "$(wc -l < "$side/mutant.diff")" = 4 ] && head -n 1 "$side/mutant.diff" | grep -qE '^[0-9]+c[0-9]+$' \
    || fail 2 "control: the mutant must differ from the child in exactly one line ($side/mutant.diff)"
}

record_sides() {  # the record stage on both sides, then the mutant's
  record_top "$WORK/base" "$BASE_ROOT" "$TOP"
  record_top "$WORK/head" "$HEAD_ROOT" "$TOP"
  compare_records
  apply_header base
  apply_header head
  [ -z "$MUTANT" ] || record_mutant
}

# ---- lint: the simulator's lint, with the row's parameters and images ---------------------------------

# The lint also writes the preprocessor's dependency list, every file it read, into lint.d (see list_inputs).
lint_side() {  # <side>: the lint must pass, and lint.codes keeps the warnings that count, without positions
  local side="$WORK/$1" item
  local args=(--lint-only -Wall -Wno-fatal -Werror-USERERROR --top-module "$TOP" --MMD --Mdir "$side/lint.d")
  while IFS= read -r item; do args+=("-D$item"); done < "$side/defines.lst"
  while IFS= read -r item; do args+=("+incdir+$(source_path "$side" "$item")"); done < "$side/incdirs.lst"
  for item in "${PARAMS[@]}"; do args+=("-G$item"); done
  while IFS= read -r item; do args+=("$item"); done < "$side/images.lint"
  while IFS= read -r item; do args+=("$(source_path "$side" "$item")"); done < "$side/sources.lst"
  verilator "${args[@]}" > "$side/lint.log" 2>&1 \
    || fail 2 "lint: $1: the shape fails the simulator's lint: $(first_error "$side/lint.log")"
  sed -nE "/$LINT_CODES_RE/{s/: [^ ]+:[0-9]+:[0-9]+: /: /;p}" "$side/lint.log" | sort -u > "$side/lint.codes"
}

refuse_new_lint() {  # a warning of LINT_CODES_RE the head has and the base does not
  local new
  new="$(comm -13 "$WORK/base/lint.codes" "$WORK/head/lint.codes" | head -n 3 | tr '\n' ' ')"
  [ -z "$new" ] || fail 2 "lint: the head's lint says a net lost its driver or its reader: $new"
}

# ---- inputs: what the readers take from each checkout -----------------------------------------------

# inputs.lst: "<sha256>  <path>" for every file of the dependency list, less Verilator's own: its binary and
# the files of its include directory. Each must be a committed file of the side's checkout: an ignored, new
# or outside file never feeds a proof.
list_inputs() {  # <side>
  local side="$WORK/$1" root own_include own_binary file real files=()
  read -r root < "$side/root"
  own_include="$(realpath -e "$(verilator --getenv VERILATOR_ROOT)/include")"
  own_binary="$(realpath -e "$(dirname "$(command -v verilator)")/verilator_bin")"
  # One make rule, "<targets> : <dependencies>", which a long list continues with a backslash.
  read -r -a files <<< "$(sed 's/\\$//' "$side"/lint.d/*__ver.d | tr '\n' ' ' | sed 's/^.* : //')"
  : > "$side/inputs.lst"
  for file in "${files[@]}"; do
    real="$(realpath -e "$file")"
    [[ $real != "$own_include"/* && $real != "$own_binary" ]] || continue
    [[ $real == "$root"/* && ${real#"$root"/} =~ $INPUT_NAME_RE ]] \
      || fail 2 "inputs: $1: the readers read $file, which is not a plain path inside the checkout"
    git -C "$(dirname "$real")" ls-files --error-unmatch -- "$(basename "$real")" > /dev/null 2>&1 \
      || fail 2 "inputs: $1: the readers read ${real#"$root"/}, which is not committed (new, or ignored by git)"
    printf '%s  %s\n' "$(sha256sum < "$real" | cut -d' ' -f1)" "${real#"$root"/}" >> "$side/inputs.lst"
    install -D -m 444 "$real" "$side/tree/${real#"$root"/}"
  done
  echo "inputs: $1: $(grep -c . "$side/inputs.lst") files read, list sha256 $(sha256sum < "$side/inputs.lst" | cut -d' ' -f1)"
}

refuse_unread_changes() {  # every changed file but the gate is one the head reads in this row
  local kind path
  while read -r kind path; do
    [ "$path" != "$GATE" ] || continue
    awk -v path="$path" '$2 == path { found = 1 } END { exit !found }' "$WORK/head/inputs.lst" \
      || fail 2 "inputs: $path changed, but this row does not read it, so the proof would say nothing of it"
  done < "$WORK/changed.lst"
}

check_inputs() {
  local side
  for side in base head; do list_inputs "$side"; done
  refuse_unread_changes
  # From here sv-elab reads the copy that holds the listed files alone: it cannot take a file the list lacks.
  for side in base head; do echo "$WORK/$side/tree" > "$WORK/$side/root"; done
  [ -z "$MUTANT" ] || echo "$WORK/head/tree" > "$WORK/mutant/root"
}

# ---- identity: which untouched instances keep their netlist -----------------------------------------

# <dir>/<n>.il: what Yosys writes for the n-th module of the list with everything below it, `hierarchy -top`
# on that module, after the passes that drop source positions (of wires and cells, then of modules) and
# [commands]. opt_clean drops dead logic and rebuilds the connection list, which write_rtlil -sort leaves in
# the reader's order: that order can change behind a changed parent, the netlist being the same.
write_netlists() {  # <side> <list of modules> <dir> <stage> [commands]
  local side="$WORK/$1" list="$2" dir="$3" stage="$4" module number=0
  mkdir -p "$side/$dir"
  printf '%s\n' "read_rtlil netlist.il" "attrmap -remove src" "attrmap -modattr -remove src" ${5:+"$5"} \
    "design -save clean" > "$side/$dir.ys"
  while IFS= read -r module; do
    [[ $module =~ $NETLIST_MODULE_RE ]] || fail 2 "identity: $1: a module name the tool cannot hand Yosys: $module"
    number=$((number + 1))
    printf 'design -load clean\nhierarchy -top %s\nopt_clean\nwrite_rtlil -sort %s/%s.il\n' "$module" "$dir" "$number" \
      >> "$side/$dir.ys"
  done < "$list"
  yosys_in "$side" 3 "$stage" -s "$dir.ys"
}

# instances.lst: the module of every instance in the top, as Yosys lists them. instance/<n>.il: the n-th of
# them, its internal names numbered in the reader's order. The line `autoidx N` is the process's name counter,
# not netlist, and is left out.
write_instances() {  # <side>
  local side="$WORK/$1"
  yosys_in "$side" 3 "identity list" -p "read_rtlil netlist.il; tee -q -o instances.lst select -list-mod $TOP/c:* %M"
  write_netlists "$1" "$side/instances.lst" instance "identity write" "rename -enumerate"
  if [ -s "$side/instances.lst" ]; then sed -i '/^autoidx [0-9]*$/d' "$side"/instance/*.il; fi
}

instance_file() {  # <side> <module>: the file write_instances wrote for it, or nothing; another status when grep fails
  local number status=0
  number="$(grep -nxF -- "$2" "$WORK/$1/instances.lst")" || status=$?
  if [ "$status" -gt 1 ]; then return "$status"; fi  # 1: there is no such line
  [ -z "$number" ] || echo "$WORK/$1/instance/${number%%:*}.il"
}

canonical_file() {  # <n>.il, one netlist: <n>.canonical beside it, or no such file when two names cannot be told apart
  local status=0
  python3 -I "$FIXED_SCRIPTS/canonical_names.py" "$1" "${1%.il}.canonical" > "${1%.il}.log" 2>&1 || status=$?
  case "$status" in
    0) ;;
    4) rm -f "${1%.il}.canonical" ;;  # _TIED in canonical_names.py
    *) fail 3 "identity: canonical names of $1: $(tail -n 1 "${1%.il}.log")" ;;
  esac
}

# A changed parent can move the order in which the reader numbers an untouched instance's internal names. So a
# module of differ.lst, on both sides with other bytes, is written again with the names the reader gave, and
# canonical_names.py names each internal wire and cell after what it is. That is one-to-one on each side, and
# the comparison stays byte for byte: only equal netlists come out equal. With names it cannot tell apart, the
# instance is flattened like a changed one.
match_renamed() {  # <side>: of differ.lst, renamed.lst, the same netlist under those names, and tied.lst, not compared
  local side="$WORK/$1" copies="canonical_$1" module number=0 base_pid  # a side's own copies of the base's netlists
  : > "$side/renamed.lst"
  : > "$side/tied.lst"
  [ -s "$side/differ.lst" ] || return 0
  write_netlists base "$side/differ.lst" "$copies" "identity $copies"
  write_netlists "$1" "$side/differ.lst" canonical "identity canonical"
  while IFS= read -r module; do
    number=$((number + 1))
    canonical_file "$WORK/base/$copies/$number.il" &
    base_pid=$!
    canonical_file "$side/canonical/$number.il"
    wait "$base_pid" || exit "$?"
    if [ ! -e "$WORK/base/$copies/$number.canonical" ] || [ ! -e "$side/canonical/$number.canonical" ]; then
      echo "$module" >> "$side/tied.lst"
      continue
    fi
    if cmp -s "$WORK/base/$copies/$number.canonical" "$side/canonical/$number.canonical"; then
      echo "$module" >> "$side/renamed.lst"
    fi
  done < "$side/differ.lst"
}

compare_instances() {  # <side>: the base's instances here: same.lst, byte for byte; differ.lst, other bytes; gone.lst, none
  local side="$WORK/$1" module ours theirs
  : > "$side/gone.lst"
  : > "$side/same.lst"
  : > "$side/differ.lst"
  while IFS= read -r module; do
    ours="$(instance_file base "$module")" && theirs="$(instance_file "$1" "$module")" \
      || fail 2 "identity: $1: the instances of $TOP could not be compared with the base's"
    if [ -z "$theirs" ]; then
      echo "$module" >> "$side/gone.lst"
    elif cmp -s "$ours" "$theirs"; then
      echo "$module" >> "$side/same.lst"
    else
      echo "$module" >> "$side/differ.lst"
    fi
  done < "$WORK/base/instances.lst"
}

how_compared() {  # <side> <module>: what the report says of one of the base's instances
  local side="$WORK/$1"
  listed() { grep -qxF -- "$2" "$side/$1.lst"; }
  if listed same "$2"; then echo "byte for byte"
  elif listed renamed "$2"; then echo "the same after renaming its internal names"
  elif listed tied "$2"; then echo "flattened, its internal names cannot be told apart"
  elif listed gone "$2"; then echo "no longer in the top"
  else echo "flattened, its netlist changed"
  fi
}

# matched.lst: the base's instances whose netlist this side has unchanged. identity.lst says for each of the
# base's instances how it compared; the ones that did not match byte for byte are printed too.
match_instances() {  # <side>
  local side="$WORK/$1" module kept total=0 how
  compare_instances "$1"
  match_renamed "$1"
  : > "$side/matched.lst"
  : > "$side/identity.lst"
  while IFS= read -r module; do
    total=$((total + 1))
    how="$(how_compared "$1" "$module")"
    echo "$how: $module" >> "$side/identity.lst"
    # In the base's order: the two sides' lists, and a control's, are compared as files.
    case "$how" in "byte for byte" | "the same after"*) echo "$module" >> "$side/matched.lst" ;; esac
    [ "$how" = "byte for byte" ] || echo "identity: $1: $how: $module"
  done < "$WORK/base/instances.lst"
  kept="$(grep -c . "$side/matched.lst" || true)"
  echo "identity: $1: $kept of $total untouched instances keep their netlist and stay black boxes:" \
    "$(grep -c . "$side/same.lst" || true) byte for byte, $(grep -c . "$side/renamed.lst" || true) after renaming" \
    "internal names ($side/identity.lst)"
}

# A move takes instances out of the top and adds one, the child's. A change that keeps the design adds none,
# and neither does a move in a shape stated to have no child. Any other new instance is refused, even one with
# no output, which no port would show. The module's name holds the whole path, so one instance alone can match.
check_new_instances() {  # <side>: the instances in the top that the base lacks, and those it alone has
  local module="$CHILD\$$TOP.$INSTANCE" added removed changes
  added="$(only_in "$WORK/$1/instances.lst" "$WORK/base/instances.lst")" \
    && removed="$(only_in "$WORK/base/instances.lst" "$WORK/$1/instances.lst")" \
    || fail 2 "identity: $1: the instances of $TOP could not be compared with the base's"
  changes="it adds: $(on_one_line "$added"); it removes: $(on_one_line "$removed")"
  if [ "$HAS_CHILD" = 1 ]; then
    [ "$added" = "$module" ] || fail 2 "identity: $1: the instances the head adds in $TOP must be $INSTANCE of \
$CHILD alone; $changes"
  elif [ "$MOVE" = 1 ]; then
    same_instances "$1" \
      || fail 2 "identity: $1: --expect-child no, so the head must keep the instances of $TOP; $changes"
  else
    same_instances "$1" || fail 2 "identity: $1: a change that keeps the design keeps the instances of $TOP; $changes"
  fi
}

only_in() {  # <list> <other list>: the lines of the first that the second lacks; another status when grep fails
  local status=0
  grep -vxF -f "$2" "$1" || status=$?
  if [ "$status" -gt 1 ]; then return "$status"; fi  # 1: there is no such line
}

on_one_line() {  # <lines>: the same names with a space between them, or none
  local names="${1//$'\n'/ }"
  echo "${names:-none}"
}

same_instances() {  # <side>: the top holds the base's instances, no more and no fewer
  sort "$WORK/base/instances.lst" | cmp -s - <(sort "$WORK/$1/instances.lst")
}

# state.bits: the bits of registers, latches and memories in the whole design, as the reader wrote it. Identity and
# netlist both clean it, and a register nobody reads is gone after that, one inside a later black box too.
count_state() {  # <side>
  yosys_in "$WORK/$1" 3 "state" -p "read_rtlil netlist.il; hierarchy -top $TOP; tee -q -o state.json stat -json \
-width -top $TOP"
  python3 -I "$FIXED_SCRIPTS/state_bits.py" "$WORK/$1/state.json" > "$WORK/$1/state.bits" 2> "$WORK/$1/state.err" \
    || fail 3 "state: $1: $(tail -n 1 "$WORK/$1/state.err")"
}

# A register nobody reads pairs with nothing and drives nothing, so the solver has no point on it, and a lint_off
# comment hides it from the lint. A move takes state along and makes none.
compare_state() {  # the head holds no more state than the base; less is said, for a clean-up may drop a dead register
  local before after
  count_state base
  count_state head
  read -r before < "$WORK/base/state.bits"
  read -r after < "$WORK/head/state.bits"
  [ "$after" -le "$before" ] \
    || fail 2 "state: the head holds $after bits of registers and memories, the base $before: a move adds none"
  echo "state: $after bits of registers and memories in the head, $before in the base"
}

# The pairing joins the two sides' nets on an inout port of a black box and compares nothing there, and
# the solver models no inout: one anywhere below the top, black boxes included, is not proven.
refuse_inout() {  # <side>
  yosys_in "$WORK/$1" 1 "inout ports" -p 'read_rtlil netlist.il; select -assert-none =*/i:* =*/o:* %i;
    tee -q -o inout.stat stat'
  need_file "$WORK/$1/inout.stat" "inout ports ($1)"
}

elaborate_head_side() {  # <head or mutant>: elaboration and identity on the side the change made
  write_reader_args "$WORK/$1" "${PARAMS[@]}"
  elaborate "$WORK/$1" "$WORK/head/images" "$TOP"
  [ "$1" = mutant ] || refuse_inout "$1"
  write_instances "$1"
  check_new_instances "$1"
  match_instances "$1"
}

# ---- netlist: the flattened parent and child, checked -------------------------------------------------

side_netlist() {  # <side>: side.il, the top with the matched instances as black boxes and all else flattened
  local side="$WORK/$1" boxes count
  boxes="$(tr '\n' ' ' < "$side/matched.lst")"
  count="$(grep -c . "$side/matched.lst" || true)"
  # keep, before flattening, on every instance and every state element: a black box or a register whose
  # outputs reach no port stays, with the logic that feeds it, a point the solver compares on both sides
  # (an unused instance, a monitor, an instance moved into the child) instead of being cleaned away.
  yosys_in "$side" 2 "netlist" -p "read_rtlil netlist.il; hierarchy -top $TOP; \
${boxes:+blackbox $boxes; hierarchy -top $TOP;} setattr -set keep 1 t:* t:\$* %d; \
setattr -set keep 1 t:\$*ff* t:\$*latch* t:\$sr t:\$mem*; flatten; hierarchy -top $TOP; \
select -assert-mod-count $count =A:blackbox; select -assert-mod-count $((count + 1)) =*; \
cd $TOP; script ../checks.ys; script ../preconditions.ys; cd ..; write_rtlil side.il"
  need_file "$side/side.il" "netlist ($1)"
}

# ---- map: the names the move changed ----------------------------------------------------------------

# Rows are in scripts/proof_name_map.py's order, "<parent name> <path under the instance>", the reverse of
# the design's prototype; the rename runs from the second column to the first. No map, no row: not a move. A
# shape without the child has none of the names, so its rows are checked and none is written. A row that names
# other shapes gives no rename here: other_shapes.ys asserts that its child path is absent, so the column cannot
# hide a name. base_names.ys asks the base for each parent name in use.
write_map_script() {  # check every row of the map and write the three scripts' lines; anything else is refused
  local line fields parent child shapes where number=0 at_parent at_child
  declare -A seen=()
  : > "$WORK/map.ys"
  : > "$WORK/base_names.ys"
  : > "$WORK/other_shapes.ys"
  [ "$MOVE" = 1 ] || return 0
  while IFS= read -r line || [ -n "$line" ]; do
    number=$((number + 1))
    where="map: $MAP:$number"
    read -r -a fields <<< "${line%%#*}"  # a comment runs from # to the end of its row, as proof_name_map.py reads it
    [ "${#fields[@]}" -gt 0 ] || continue
    [ "${#fields[@]}" = 2 ] || [[ ${#fields[@]} = 3 && ${fields[2]} =~ $MAP_SHAPES_RE ]] \
      || fail 2 "$where: a row is two names, parent then child path, and at most only:SHAPES"
    [[ ${fields[0]} =~ $MAP_NAME_RE && ${fields[1]} =~ $MAP_NAME_RE ]] || fail 2 "$where: not a name: $line"
    parent="${fields[0]}"
    child="${fields[1]}"
    shapes="${fields[2]:-}"
    [ -z "$shapes" ] || [ -n "$SHAPE" ] || fail 2 "$where: the row names its shapes, so the run needs --shape"
    [[ $child == "$INSTANCE."* ]] || fail 2 "$where: $child is not inside $INSTANCE"
    [[ $parent != "$INSTANCE."* ]] || fail 2 "$where: the parent name $parent is inside $INSTANCE"
    [ -z "${seen[$parent]:-}" ] && [ -z "${seen[$child]:-}" ] || fail 2 "$where: a name appears twice in the map"
    seen["$parent"]=1
    seen["$child"]=1
    # A selection reads `[0]` as a set of characters, so g_a[0].q would select g_a0.q too; `rename` and MEMID do not.
    at_parent="${parent//\[/\\[}"
    at_child="${child//\[/\\[}"
    if ! row_is_for "$shapes" "$SHAPE"; then
      printf 'select -assert-none w:%s c:%s %%u\n' "$at_child" "$at_child" >> "$WORK/other_shapes.ys"
      continue
    fi
    printf 'select -assert-none w:%s c:%s %%u\nrename %s %s\nsetparam -set MEMID "\\%s" t:$mem_v2 c:%s %%i\n' \
      "$at_parent" "$at_parent" "$child" "$parent" "$parent" "$at_parent" >> "$WORK/map.ys"
    printf 'select -assert-any w:%s c:%s %%u\n' "$at_parent" "$at_parent" >> "$WORK/base_names.ys"
  done < "$MAP"
  if [ "$HAS_CHILD" = 0 ]; then : > "$WORK/map.ys"; : > "$WORK/base_names.ys"; : > "$WORK/other_shapes.ys"; fi
}

assert_names() {  # <side> <stage> <script>: selections that must hold in the side's netlist before the map
  yosys_in "$WORK/$1" 2 "$2" -p "read_rtlil side.il; cd $TOP; script ../$3; tee -q -o names.stat stat"
  need_file "$WORK/$1/names.stat" "$2 ($1)"
}

map_side() {  # <side>: the map on a head side; the hide line and the clean-up rebuild the aliases
  local hide=""
  [ "$HAS_CHILD" = 0 ] || hide="rename -hide w:$INSTANCE.*; "
  assert_names "$1" "a map row for other shapes, or a wrong --shape" other_shapes.ys
  yosys_in "$WORK/$1" 2 "map" -p "read_rtlil side.il; cd $TOP; script ../map.ys; ${hide}opt_clean; cd ..; \
write_rtlil mapped.il"
  need_file "$WORK/$1/mapped.il" "map ($1)"
}

# ---- stubs, pairing, solve and verdict ------------------------------------------------------------

# The pairing joins a port of one side to a net of that name on the other, port or not, and compares
# nothing there: a top input the head drops and ties inside would pair with the base's port.
write_stub() {  # <side> <netlist>: every module, the top included, as a port-only stub
  yosys_in "$WORK/$1" 2 "stubs" -p "read_rtlil $2; blackbox; write_verilog -noattr -blackboxes stub.v"
  need_file "$WORK/$1/stub.v" "stubs ($1)"
}

compare_stubs() {  # <side>: after the map, the ports of the top and of every black box are the base's
  write_stub base side.il
  write_stub "$1" mapped.il
  cmp -s "$WORK/base/stub.v" "$WORK/$1/stub.v" \
    || fail 2 "stubs: $1: the ports of the top or of a black box differ from the base ($WORK/$1/stub.v)"
}

pair_sides() {  # <proof dir> <gold netlist> <gate netlist>: the two parents paired by Yosys
  mkdir -p "$WORK/$1"
  yosys_in "$WORK/$1" 2 "pairing" -p "read_rtlil ../$2; rename $TOP gold; design -stash gold; \
read_rtlil ../$3; rename $TOP gate; design -stash gate; design -load gold; \
design -copy-from gate -as gate gate; script ../pair.ys"
  need_file "$WORK/$1/paired.il" "pairing ($1)"
}

solve() {  # <proof dir>: the solver, under the timeout; what is left unproven is written to left.il
  local dir="$WORK/$1" status=0 started="$SECONDS" ran
  (cd "$dir" && timeout --kill-after="$KILL_AFTER" "$TIMEOUT" yosys -q -l solve.log -s ../solve.ys) \
    > "$dir/solve.out" 2>&1 || status=$?
  ran=$((SECONDS - started))
  echo "solve: $1: the solver ran $ran s of the $TIMEOUT s it may take"
  [ "$status" != 124 ] || fail 1 "solve: $1: the solver did not finish in $TIMEOUT s"
  # 137 is a KILL: the timeout's, after a solver ignored its TERM for KILL_AFTER s, or a crash before the limit.
  if [ "$status" = 137 ] && [ "$ran" -ge "$TIMEOUT" ]; then
    fail 1 "solve: $1: the solver did not finish in $TIMEOUT s and was killed $KILL_AFTER s later"
  fi
  [ "$status" = 0 ] || fail 3 "solve: $1: the solver failed: $(first_error "$dir/solve.log")"
  need_file "$dir/left.il" "solve ($1)"
}

# The solver treats an x of the gold side as a value it may refine, so one direction would prove a head
# that turns an x of the base into 0. Each direction runs with the other side as gold, at the same time;
# a point is proven only when it is proven both ways.
solve_both() {  # forward (the base as gold) and in reverse (the head as gold); the worse status stops the run
  local forward=0 reverse=0 forward_pid reverse_pid
  solve proof &
  forward_pid=$!
  solve reverse &
  reverse_pid=$!
  wait "$forward_pid" || forward=$?
  wait "$reverse_pid" || reverse=$?
  if [ "$forward" = 3 ] || [ "$reverse" = 3 ]; then exit 3; fi
  if [ "$forward" != 0 ]; then exit "$forward"; fi
  if [ "$reverse" != 0 ]; then exit "$reverse"; fi
}

count_of() {  # <file written by tee select -count>: the number in it
  grep -oE '^[0-9]+' "$1" | head -n 1
}

# The list of unproven cells must exist and be empty: a Yosys that ended at once with status 0 leaves none.
verdict() {  # <proof dir> <label>: a new process reads the residue; any cell left is not proven
  local dir="$WORK/$1"
  if (cd "$dir" && yosys -q -l verdict.log \
        -p 'read_rtlil left.il; tee -q -o unproven.lst select -list t:$equiv; select -assert-none t:$equiv') \
        > "$dir/verdict.out" 2>&1 && [ -f "$dir/unproven.lst" ] && [ ! -s "$dir/unproven.lst" ]; then
    return 0
  fi
  [ -f "$dir/unproven.lst" ] || fail 3 "verdict: $1: the residue could not be read: $(first_error "$dir/verdict.log")"
  fail 1 "verdict: $2$(grep -c . "$dir/unproven.lst") of $(count_of "$dir/equiv.count") cells unproven \
($dir/unproven.lst)"
}

# ---- control: the author's mutant --------------------------------------------------------------------

run_control() {  # the mutant goes from elaboration to the solver with the head's images; it must not be proven
  local status=0
  if [ -z "$MUTANT" ]; then
    echo "control: none in this run (no --mutant)"
    return 0
  fi
  (
    CONTROL_PREFIX="control: "
    cp "$WORK/head/images.f" "$WORK/mutant/"
    elaborate_head_side mutant
    cmp -s "$WORK/head/matched.lst" "$WORK/mutant/matched.lst" || fail 2 "the mutant changes an untouched instance"
    side_netlist mutant
    map_side mutant
    pair_sides control base/side.il mutant/mapped.il
    solve control
  ) || status=$?
  [ "$status" = 0 ] || fail 2 "control: the run on the mutant stopped with status $status before the solver judged it"
  (cd "$WORK/control" && yosys -q -l control.log \
      -p 'read_rtlil left.il; tee -q -o unproven.lst select -list t:$equiv') \
    > "$WORK/control/control.out" 2>&1 && [ -f "$WORK/control/unproven.lst" ] \
    || fail 3 "control: the residue could not be read: $(first_error "$WORK/control/control.log")"
  [ -s "$WORK/control/unproven.lst" ] \
    || fail 2 "control: the solver proved the mutant, so this proof cannot tell the child from a faulty copy"
  echo "control: the solver refuses the mutant ($(sha256sum "$MUTANT" | cut -d' ' -f1))"
}

# ---- main -----------------------------------------------------------------------------------------

image_and_lint_sides() {  # the images of the row's configuration, bound on both sides, then the lint
  local side root
  for side in base head; do
    read -r root < "$WORK/$side/root"
    make_images "$WORK/$side/images" "$root" "$HEADER"
    bind_images "$WORK/$side" "$WORK/$side/images" "$TOP"
    lint_side "$side"
  done
  refuse_new_lint
}

prove_sides() {  # elaboration, inout ports, identity, netlist, map and pairing, then the solver both ways
  write_reader_args "$WORK/base" "${PARAMS[@]}"
  elaborate "$WORK/base" "$WORK/base/images" "$TOP"
  refuse_inout base
  write_instances base
  elaborate_head_side head
  cp "$WORK/head/matched.lst" "$WORK/base/matched.lst"
  side_netlist base
  side_netlist head
  compare_state
  map_side head
  assert_names base "map names" base_names.ys
  pair_sides proof base/side.il head/mapped.il
  pair_sides reverse head/mapped.il base/side.il
  compare_stubs head
  solve_both
  verdict proof ""
  verdict reverse "reverse: "
}

proof_kind() {  # which proof this row is: the end of the PROVEN line, which move_proof_shapes.sh reads
  if [ "$HAS_CHILD" = 1 ]; then echo "a move, $INSTANCE of $CHILD in the top"
  elif [ "$MOVE" = 1 ]; then echo "a kept design, no $INSTANCE in this shape, as the caller states"
  else echo "a kept design, no move"
  fi
}

print_claim() {
  echo "tools: $(yosys -V | cut -d' ' -f1-2), sv-elab $(pinned sv-elab) with slang $(pinned slang)," \
    "plugin sha256 $(sha256sum "$SV_ELAB" | cut -d' ' -f1), $(verilator --version | cut -d' ' -f1-2)"
  echo "claim: $CLAIM"
}

main() {
  parse_args "$@"
  make_work
  stage_tools
  read_commits
  list_changes "$CHANGES"
  refuse_vendor_strings "$GATE"
  record_sides
  write_map_script
  image_and_lint_sides
  check_inputs
  prove_sides
  run_control
  print_claim
  echo "$(verdict_word 0) $(count_of "$WORK/proof/equiv.count") cells in both directions, top $TOP," \
    "header ${HEADER:-of the record}, parameters ${PARAMS[*]:-none}; $(proof_kind)"
}

main "$@"
