#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# move_proof.sh - prove that moving logic out of a parent module into a new child module kept, at the top,
# the same circuit, for one shape: or say why not. How it works and what PROVEN means:
# docs/testing/MOVE_PROOF.md. scripts/move_proof_shapes.sh runs it once for every row of the shape table.
#
#   scripts/move_proof.sh --base ROOT --head ROOT --top MODULE --child MODULE --instance NAME --map FILE \
#       [--mutant FILE] [--header DIRECTORY] [--param NAME=VALUE]... [--timeout SECONDS] [--work DIRECTORY] \
#       [--gate PATH]
#
#   --base, --head  two clean git checkouts; the head's repository holds the base's commit
#   --map           rows "<name in the parent> <path under the instance>" for what the move renamed
#   --mutant        the child's file with one line changed: the solver must refuse it (the control)
#   --header        the shape's directory under configs/generated, put in the record's one header slot;
#                   the images are then that configuration's own
#   --param         a top parameter of the shape
#   --timeout       seconds the solver may take before the row counts as not proven (default 6600)
#   --work          where the fresh work directory is made (default: $TMPDIR or /tmp); it is kept
#   --gate          the gate script of each checkout, relative to its root (default syn/yosys/run.sh);
#                   it must answer `--emit TOP` with a record and `--roms DIR [--config NAME]` with images
#
# Exit status, decided by the stage that stopped the run:
#   0 proven, 1 not proven (an unproven cell or a timeout), 2 refused (not proven either: the move is
#   outside what the tool can prove, and a human reviews it), 3 tool failure.
set -Eeuo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
TOOL_ROOT="$(dirname "$HERE")"
FIXED_SCRIPTS="$HERE/move_proof"
# shellcheck source=move_proof/tool_pins.sh
source "$FIXED_SCRIPTS/tool_pins.sh"  # stage_tools
# shellcheck source=move_proof/sides.sh
source "$FIXED_SCRIPTS/sides.sh"  # commits, record, images and elaboration of one side

# A name in the map, exactly as scripts/proof_name_map.py reads one: identifiers joined by dots, each with
# optional generate indexes such as g_lane[2]. `rename` refuses an existing name, which closes a clash a
# `[` hides from the free-name check.
MAP_NAME_RE='^[A-Za-z_][A-Za-z0-9_$]*(\[[0-9]+\])*(\.[A-Za-z_][A-Za-z0-9_$]*(\[[0-9]+\])*)*$'
# A module sv-elab names for one instance, TYPE$top.path, that Yosys commands read literally: no space,
# no slash and no wildcard character.
NETLIST_MODULE_RE='^[A-Za-z_][A-Za-z0-9_$.]*$'
PARAM_RE='^[A-Za-z_][A-Za-z0-9_]*=-?[0-9]+$'
HEADER_RE='^[A-Za-z0-9_]+$'
# The lint codes that say a net lost its driver or its reader: a kept check that reads a dead net.
LINT_CODES_RE='^%Warning-(UNDRIVEN|UNUSEDSIGNAL): '
# Seconds a solver that ignores the timeout's TERM is given before it is killed.
KILL_AFTER=10
CLAIM="netlist semantics as sv-elab reads the sources with the fixed reader line, use before declaration \
allowed, and SYNTHESIS defined; not Vivado's reading; prints, checks, delays and x in a simulator are never \
claimed; builds without SYNTHESIS are not covered"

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

parse_args() {
  BASE_ROOT="" HEAD_ROOT="" TOP="" CHILD="" INSTANCE="" MAP="" MUTANT="" HEADER=""
  TIMEOUT=6600 WORK_PARENT="${TMPDIR:-/tmp}" GATE="syn/yosys/run.sh"
  PARAMS=()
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
  for name in TOP CHILD INSTANCE; do
    [[ ${!name} =~ $MODULE_NAME_RE ]] || fail 2 "--${name,,} '${!name}' is not a plain identifier"
  done
  for param in "${PARAMS[@]}"; do
    [[ $param =~ $PARAM_RE ]] || fail 2 "--param '$param' is not NAME=INTEGER"
    [ -z "${given[${param%%=*}]:-}" ] || fail 2 "--param ${param%%=*} is given twice"
    given["${param%%=*}"]=1
  done
  [ -z "$HEADER" ] || [[ $HEADER =~ $HEADER_RE ]] || fail 2 "--header '$HEADER' is not one directory name"
  [[ $TIMEOUT =~ ^[1-9][0-9]*$ ]] || fail 2 "--timeout '$TIMEOUT' is not a number of seconds"
  [[ $GATE =~ $INPUT_NAME_RE ]] || fail 2 "--gate '$GATE' is not a plain relative path"
  [ -d "$BASE_ROOT" ] && [ -d "$HEAD_ROOT" ] || fail 2 "--base and --head must be checkouts"
  [ -f "$MAP" ] || fail 2 "--map '$MAP' is not a file"
  [ -z "$MUTANT" ] || [ -f "$MUTANT" ] || fail 2 "--mutant '$MUTANT' is not a file"
  BASE_ROOT="$(cd "$BASE_ROOT" && pwd -P)"
  HEAD_ROOT="$(cd "$HEAD_ROOT" && pwd -P)"
  MAP="$(realpath "$MAP")"
  [ -z "$MUTANT" ] || MUTANT="$(realpath "$MUTANT")"
}

make_work() {
  mkdir -p "$WORK_PARENT"
  WORK="$(mktemp -d "$(cd "$WORK_PARENT" && pwd -P)/move_proof.XXXXXX")"
  cp "$FIXED_SCRIPTS"/*.ys "$WORK/"
  echo "work directory: $WORK"
}

# ---- record: the head reads the base's sources plus the child's file --------------------------------

compare_records() {  # CHILD_FILE and PARENT_FILE; only the move changed, and the record shows it
  local base="$WORK/base" head="$WORK/head" added others
  cmp -s "$base/defines.lst" "$head/defines.lst" || fail 2 "record: the head's record has other defines"
  cmp -s "$base/incdirs.lst" "$head/incdirs.lst" || fail 2 "record: the head's record has other include directories"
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

refuse_ignored_headers() {  # <side>: no file git ignores may sit where the reader looks for headers
  local root dir hit
  root="$(cat "$WORK/$1/root")"
  while IFS= read -r dir; do
    hit="$(git -C "$root" status --porcelain --ignored=matching --untracked-files=all -- "$dir" | head -n 1)"
    [ -z "$hit" ] || fail 2 "record: $1: an ignored file in the include directory $dir: $hit"
  done < "$WORK/$1/incdirs.lst"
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
  refuse_ignored_headers base
  refuse_ignored_headers head
  apply_header base
  apply_header head
  [ -z "$MUTANT" ] || record_mutant
}

# ---- lint: the simulator's lint, with the row's parameters and images ---------------------------------

lint_side() {  # <side>: the lint must pass, and lint.codes keeps the warnings that count, without positions
  local side="$WORK/$1" args=(--lint-only -Wall -Wno-fatal -Werror-USERERROR --top-module "$TOP") item
  while IFS= read -r item; do args+=("-D$item"); done < "$side/defines.lst"
  while IFS= read -r item; do args+=("+incdir+$(source_path "$side" "$item")"); done < "$side/incdirs.lst"
  for item in "${PARAMS[@]}"; do args+=("-G$item"); done
  while IFS= read -r item; do args+=("$item"); done < "$side/images.lint"
  while IFS= read -r item; do args+=("$(source_path "$side" "$item")"); done < "$side/sources.lst"
  verilator "${args[@]}" > "$side/lint.log" 2>&1 \
    || fail 2 "lint: $1: the shape fails the simulator's lint: $(first_error "$side/lint.log")"
  { grep -E "$LINT_CODES_RE" "$side/lint.log" || true; } | sed -E 's/: [^ ]+:[0-9]+:[0-9]+: /: /' | sort -u \
    > "$side/lint.codes"
}

refuse_new_lint() {  # a warning of LINT_CODES_RE the head has and the base does not
  local new
  new="$(comm -13 "$WORK/base/lint.codes" "$WORK/head/lint.codes" | head -n 3 | tr '\n' ' ')"
  [ -z "$new" ] || fail 2 "lint: the head's lint says a net lost its driver or its reader: $new"
}

# ---- identity: which untouched instances keep their netlist -----------------------------------------

# instances.lst: the module of every instance in the top, as Yosys lists them. instance/<n>.il: what
# Yosys writes for the n-th of them with everything below it, `hierarchy -top` on that module, after the
# passes that drop source positions (of wires and cells, then of modules) and number internal names.
# opt_clean drops dead logic and rebuilds the connection list, which write_rtlil -sort leaves in the
# reader's order: that order can change behind a changed parent, the netlist being the same.
write_instances() {  # <side>
  local side="$WORK/$1" module number=0
  yosys_in "$side" 3 "identity list" -p "read_rtlil netlist.il; tee -q -o instances.lst select -list-mod $TOP/c:* %M"
  mkdir -p "$side/instance"
  printf '%s\n' "read_rtlil netlist.il" "attrmap -remove src" "attrmap -modattr -remove src" "rename -enumerate" \
    "design -save clean" > "$side/instances.ys"
  while IFS= read -r module; do
    [[ $module =~ $NETLIST_MODULE_RE ]] || fail 2 "identity: $1: a module name the tool cannot hand Yosys: $module"
    number=$((number + 1))
    printf 'design -load clean\nhierarchy -top %s\nopt_clean\nwrite_rtlil -sort instance/%s.il\n' "$module" "$number" \
      >> "$side/instances.ys"
  done < "$side/instances.lst"
  yosys_in "$side" 3 "identity write" -s instances.ys
}

instance_file() {  # <side> <module>: the file write_instances wrote for it, or nothing
  local number
  number="$(grep -nxF -- "$2" "$WORK/$1/instances.lst" | cut -d: -f1 || true)"
  [ -z "$number" ] || echo "$WORK/$1/instance/$number.il"
}

match_instances() {  # <side>: matched.lst, the base's instances whose netlist this side has unchanged
  local module theirs kept=0 total=0
  : > "$WORK/$1/matched.lst"
  while IFS= read -r module; do
    total=$((total + 1))
    theirs="$(instance_file "$1" "$module")"
    if [ -n "$theirs" ] && cmp -s "$(instance_file base "$module")" "$theirs"; then
      echo "$module" >> "$WORK/$1/matched.lst"
      kept=$((kept + 1))
    else
      echo "identity: $1: flattened, its netlist changed: $module"
    fi
  done < "$WORK/base/instances.lst"
  echo "identity: $1: $kept of $total untouched instances keep their netlist and stay black boxes"
}

# A move takes instances out of the top and adds one, the child's: any other new instance is refused,
# even one with no output, which no port would show.
check_new_instances() {  # <side>: the instances in the top that the base lacks are exactly the child's
  local module="$CHILD\$$TOP.$INSTANCE" added
  added="$(grep -vxF -f "$WORK/base/instances.lst" "$WORK/$1/instances.lst" || true)"
  [ "$added" = "$module" ] || fail 2 "identity: $1: the instances the head adds in $TOP must be $INSTANCE of \
$CHILD alone; it adds: $(tr '\n' ' ' <<< "${added:-none}")"
}

elaborate_child_side() {  # <head or mutant>: elaboration and identity on a side that holds the child
  write_reader_args "$WORK/$1" "${PARAMS[@]}"
  elaborate "$WORK/$1" "$WORK/head/images" "$TOP"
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

write_map_script() {  # check every row of the map and write the rename lines; anything else is refused
  # Rows are in scripts/proof_name_map.py's order, "<parent name> <path under the instance>",
  # the reverse of the design's prototype; the rename runs from the second column to the first.
  local line fields parent child where number=0
  declare -A seen=()
  : > "$WORK/map.ys"
  while IFS= read -r line || [ -n "$line" ]; do
    number=$((number + 1))
    where="map: $MAP:$number"
    read -r -a fields <<< "${line%%#*}"  # a comment runs from # to the end of its row, as proof_name_map.py reads it
    [ "${#fields[@]}" -gt 0 ] || continue
    [ "${#fields[@]}" = 2 ] || fail 2 "$where: a row is two names, parent then child path"
    [[ ${fields[0]} =~ $MAP_NAME_RE && ${fields[1]} =~ $MAP_NAME_RE ]] || fail 2 "$where: not a name: $line"
    parent="${fields[0]}"
    child="${fields[1]}"
    [[ $child == "$INSTANCE."* ]] || fail 2 "$where: $child is not inside $INSTANCE"
    [[ $parent != "$INSTANCE."* ]] || fail 2 "$where: the parent name $parent is inside $INSTANCE"
    [ -z "${seen[$parent]:-}" ] && [ -z "${seen[$child]:-}" ] || fail 2 "$where: a name appears twice in the map"
    seen["$parent"]=1
    seen["$child"]=1
    printf 'select -assert-none w:%s c:%s %%u\nrename %s %s\nsetparam -set MEMID "\\%s" t:$mem_v2 c:%s %%i\n' \
      "$parent" "$parent" "$child" "$parent" "$parent" "$parent" >> "$WORK/map.ys"
  done < "$MAP"
}

map_side() {  # <side>: the map on a head side; the hide line and the clean-up rebuild the aliases
  yosys_in "$WORK/$1" 2 "map" -p "read_rtlil side.il; cd $TOP; script ../map.ys; \
rename -hide w:$INSTANCE.*; opt_clean; cd ..; write_rtlil mapped.il"
  need_file "$WORK/$1/mapped.il" "map ($1)"
}

# ---- stubs, pairing, solve and verdict ------------------------------------------------------------

write_stub() {  # <side> <netlist>: every module, the top included, as a port-only stub
  yosys_in "$WORK/$1" 2 "stubs" -p "read_rtlil $2; blackbox; write_verilog -noattr -blackboxes stub.v"
  need_file "$WORK/$1/stub.v" "stubs ($1)"
}

compare_stubs() {  # <side>: after the map, the ports of the top and of every black box are the same
  [ -s "$WORK/base/stub.v" ] || write_stub base side.il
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

verdict() {  # <proof dir> <label>: a new process reads the residue; any cell left is not proven
  local dir="$WORK/$1"
  if (cd "$dir" && yosys -q -l verdict.log \
        -p 'read_rtlil left.il; tee -q -o unproven.lst select -list t:$equiv; select -assert-none t:$equiv') \
        > "$dir/verdict.out" 2>&1; then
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
    elaborate_child_side mutant
    cmp -s "$WORK/head/matched.lst" "$WORK/mutant/matched.lst" || fail 2 "the mutant changes an untouched instance"
    side_netlist mutant
    map_side mutant
    compare_stubs mutant
    pair_sides control base/side.il mutant/mapped.il
    solve control
  ) || status=$?
  [ "$status" = 0 ] || fail 2 "control: the run on the mutant stopped with status $status before the solver judged it"
  (cd "$WORK/control" && yosys -q -l control.log -p 'read_rtlil left.il; select -assert-min 1 t:$equiv') \
    > "$WORK/control/control.out" 2>&1 \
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

prove_sides() {  # elaboration, identity, netlist, map, stubs and pairing, then the solver both ways
  write_reader_args "$WORK/base" "${PARAMS[@]}"
  elaborate "$WORK/base" "$WORK/base/images" "$TOP"
  write_instances base
  elaborate_child_side head
  cp "$WORK/head/matched.lst" "$WORK/base/matched.lst"
  side_netlist base
  side_netlist head
  map_side head
  compare_stubs head
  pair_sides proof base/side.il head/mapped.il
  pair_sides reverse head/mapped.il base/side.il
  solve_both
  verdict proof ""
  verdict reverse "reverse: "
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
  list_changes AM
  refuse_vendor_strings "$GATE"
  record_sides
  write_map_script
  image_and_lint_sides
  prove_sides
  run_control
  print_claim
  echo "$(verdict_word 0) $(count_of "$WORK/proof/equiv.count") cells in both directions, top $TOP," \
    "header ${HEADER:-of the record}, parameters ${PARAMS[*]:-none}"
}

main "$@"
