#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# move_proof.sh - prove that a verbatim move of RTL out of a top module into a new child module left
# the top the same circuit, for one shape: a header directory and a set of top parameters.
# How it works, how to change it and what PROVEN means: docs/testing/MOVE_PROOF.md.
#
#   scripts/move_proof.sh --base ROOT --head ROOT --top MODULE --child MODULE --instance NAME \
#       --map FILE [--mutant FILE] [--header DIR] [--param NAME=VALUE]... [--timeout SECONDS] \
#       [--work DIRECTORY] [--gate PATH]
#
#   --base, --head  the two checkouts; each is converted from its own root with relative paths
#   --top           the parent: the gate top the logic moved out of
#   --child         the new module, declared in the one source file the head's gate record adds
#   --instance      the child's instance name in the parent
#   --map           the two-column name map of scripts/proof_name_map.py (parent name, then child path)
#   --mutant        the author's control: a copy of the child file with one line changed, inside the head
#                   checkout; the solver must refuse it (stage 11). Without it no control runs.
#   --header        the shape's directory under configs/generated, put in the record's one header slot
#   --param         a top parameter of the shape, given to the lint as -G and to Yosys as -chparam
#   --timeout       seconds the solver may take before the row counts as not proven (default 6600)
#   --work          where the fresh work directory is made (default: $TMPDIR or /tmp); it is kept
#   --gate          the gate script of each checkout, relative to its root (default syn/yosys/run.sh);
#                   it must answer `--emit TOP` with a record and `--roms DIR` with the ROM images
#
# Exit status, decided by the stage that stopped the run:
#   0 proven, 1 not proven (an unproven cell or a timeout), 2 refused, 3 tool failure.
set -Eeuo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
TOOL_ROOT="$(dirname "$HERE")"
FIXED_SCRIPTS="$HERE/move_proof"
# shellcheck source=move_proof/tool_pins.sh
source "$FIXED_SCRIPTS/tool_pins.sh"  # stage 0: stage_tools

# Names the tool puts into Yosys commands. No wildcard character can occur in one.
MODULE_NAME_RE='^[A-Za-z_][A-Za-z0-9_]*$'
# A name in the map: a hierarchical path, as scripts/proof_name_map.py writes one. A `[` in it is a
# character class to `select`, so the free-name check can miss a clash; `rename` itself refuses an
# existing name, which closes that.
MAP_NAME_RE='^\\?[A-Za-z_][]A-Za-z0-9_$.:[]*$'
PARAM_RE='^[A-Za-z_][A-Za-z0-9_]*=-?[0-9]+$'
HEADER_RE='^[A-Za-z0-9_]+$'

# ---- verdicts -------------------------------------------------------------------------------------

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

need_file() {  # <path> <stage>: a stage must create its outputs
  [ -s "$1" ] || fail 3 "$2 did not write $1"
}

first_error() {  # <log>: the first error line of a tool's log and what a failed select names, for the message only
  { grep -m1 -E 'ERROR|Error|Assertion failed' "$1"; sed -n '/^Selection contains/,+4p' "$1" | tail -n +2; } \
    2>/dev/null | tr '\n' ' ' | cut -c1-320 || true
}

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

# ---- stage 1: the gate's records ------------------------------------------------------------------

under_root() {  # <root> <path>: true when the path lies inside the root
  case "$2" in
    "$1"/*) return 0 ;;
    *) return 1 ;;
  esac
}

relative_to() {  # <root> <path> <stage>: print the path relative to the root; refused when it lies outside
  under_root "$1" "$2" || fail 2 "$3: $2 is outside the checkout $1"
  printf '%s\n' "${2#"$1"/}"
}

record_side() {  # <side> <root>: the gate's record of the top, as lists relative to the root
  local side="$WORK/$1" root="$2" line key
  mkdir -p "$side"
  echo "$root" > "$side/root"
  (cd "$root" && "./$GATE" --emit "$TOP") > "$side/record.txt" 2> "$side/record.err" \
    || fail 3 "stage 1: $1: $GATE --emit $TOP failed: $(head -n 1 "$side/record.err")"
  : > "$side/defines.lst"
  : > "$side/incdirs.lst"
  : > "$side/sources.lst"
  while IFS= read -r line; do
    key="${line%%=*}"
    case "$key" in
      define) printf '%s\n' "${line#*=}" >> "$side/defines.lst" ;;
      incdir) relative_to "$root" "${line#*=}" "stage 1" >> "$side/incdirs.lst" ;;
      src) relative_to "$root" "${line#*=}" "stage 1" >> "$side/sources.lst" ;;
    esac
  done < "$side/record.txt"
  [ -s "$side/sources.lst" ] || fail 3 "stage 1: $1: the record of $TOP names no source"
}

# Only after compare_records: the records are compared as the gate wrote them, so a header option
# cannot make two different records look the same.
apply_header() {  # <side dir>: put the row's header directory in the record's one configs/generated slot
  local slots
  [ -n "$HEADER" ] || return 0
  slots="$(grep -c '^configs/generated/' "$1/incdirs.lst" || true)"
  [ "$slots" = 1 ] || fail 2 "stage 1: the record has $slots include directories under configs/generated, not one"
  sed -i "s#^configs/generated/.*#configs/generated/$HEADER#" "$1/incdirs.lst"
}

compare_records() {  # the head's record is the base's plus the child's file, and one source changed
  local base="$WORK/base" head="$WORK/head" added changed=() file
  cmp -s "$base/defines.lst" "$head/defines.lst" || fail 2 "stage 1: the head's record has other defines"
  cmp -s "$base/incdirs.lst" "$head/incdirs.lst" || fail 2 "stage 1: the head's record has other include directories"
  added="$(grep -vxF -f "$base/sources.lst" "$head/sources.lst" || true)"
  [ -n "$added" ] && [ "$(printf '%s\n' "$added" | wc -l)" = 1 ] \
    || fail 2 "stage 1: the head's record must add exactly one source, the child's; it adds: ${added:-none}"
  grep -vxF -- "$added" "$head/sources.lst" | cmp -s - "$base/sources.lst" \
    || fail 2 "stage 1: the head's record must keep the base's sources, in the base's order"
  CHILD_FILE="$added"
  while IFS= read -r file; do
    cmp -s "$BASE_ROOT/$file" "$HEAD_ROOT/$file" || changed+=("$file")
  done < "$base/sources.lst"
  [ "${#changed[@]}" = 1 ] || fail 2 "stage 1: exactly one source must change, the parent's; ${#changed[@]} do"
  PARENT_FILE="${changed[0]}"
  echo "parent file: $PARENT_FILE; child file: $CHILD_FILE"
}

record_mutant() {  # the mutant side: the head's record with the mutant in place of the child's file
  local side="$WORK/mutant" relative="${MUTANT#"$HEAD_ROOT"/}"
  under_root "$HEAD_ROOT" "$MUTANT" || fail 2 "stage 11: the mutant must lie inside the head checkout"
  mkdir -p "$side"
  echo "$HEAD_ROOT" > "$side/root"
  cp "$WORK/head/defines.lst" "$WORK/head/incdirs.lst" "$side/"
  awk -v child="$CHILD_FILE" -v mutant="$relative" '$0 == child { $0 = mutant } { print }' \
    "$WORK/head/sources.lst" > "$side/sources.lst"
}

# ---- stage 0b: the shape is one the design accepts ------------------------------------------------

lint_shape() {  # <side>: the simulator's lint with the row's sources, defines, include path and parameters
  local side="$WORK/$1" root args=(--lint-only -Wno-fatal -Werror-USERERROR --top-module "$TOP") item
  local -a sources
  root="$(cat "$side/root")"
  while IFS= read -r item; do args+=("-D$item"); done < "$side/defines.lst"
  while IFS= read -r item; do args+=("+incdir+$item"); done < "$side/incdirs.lst"
  for item in "${PARAMS[@]}"; do args+=("-G$item"); done
  mapfile -t sources < "$side/sources.lst"
  (cd "$root" && verilator "${args[@]}" "${sources[@]}") > "$side/lint.log" 2>&1 \
    || fail 2 "stage 0b: $1: the shape fails the simulator's lint: $(first_error "$side/lint.log")"
}

# ---- stage 12: the source rules (text only: they refuse, they never prove) --------------------------
#
# The solver reads the synthesis view only. These rules keep the simulation view the same as well: every
# line removed from the parent is in the child, in order and in the same comment and conditional context
# (line_context.awk), and no new line can switch a moved line off or add behaviour of its own. A new line
# may declare, connect, assign and instantiate; anything else is refused.

# Words a new line may not hold: each opens procedural, generate or verification code.
NEW_LINE_WORDS='if|else|case|casez|casex|endcase|for|foreach|while|do|repeat|forever|begin|end|generate|endgenerate'
NEW_LINE_WORDS+='|genvar|initial|final|always|always_comb|always_ff|always_latch|assert|assume|cover|restrict|expect'
NEW_LINE_WORDS+='|property|endproperty|sequence|endsequence|function|endfunction|task|endtask|fork|join|join_any'
NEW_LINE_WORDS+='|join_none|wait|disable|force|release|deassign|defparam|bind|program|endprogram|interface'
NEW_LINE_WORDS+='|endinterface|package|endpackage|class|endclass|checker|endchecker|config|endconfig|specify'
NEW_LINE_WORDS+='|endspecify|primitive|endprimitive|table|endtable|clocking|endclocking'
# System functions a new line may call: each is a constant of its arguments, the same in both views.
PURE_FUNCTIONS='clog2|bits|size|signed|unsigned|high|low|left|right|increment|dimensions'
BACKTICK='`'  # the first character of every directive and macro
# The only directives a moved line may hold: a conditional on SYNTHESIS, which the record defines and the
# simulator does not. Any other macro's state at the child's place in the source order is not checked.
MOVED_DIRECTIVE_RE='^[[:space:]]*`((ifdef|ifndef|elsif)[[:space:]]+SYNTHESIS|else|endif)[[:space:]]*(//[^`]*)?$'

lines_only() {  # <old|new> <file a> <file b>: the lines diff reports as removed from a, or added in b
  local old='' new=''
  if [ "$1" = old ]; then old='%L'; else new='%L'; fi
  diff --old-line-format="$old" --new-line-format="$new" --unchanged-line-format='' "$2" "$3" || true
}

annotate() {  # <file> <output>: each line after the context it starts in
  awk -f "$FIXED_SCRIPTS/line_context.awk" "$1" > "$2" 2> "$2.err" || fail 2 "stage 12: $(head -n 1 "$2.err")"
}

code_of() {  # <annotated file>: the text of each line with its strings emptied and its // comment cut
  cut -f2- "$1" | sed -E 's/"([^"\\]|\\.)*"/""/g; s#//.*$##'
}

refuse_match() {  # <who> <code file> <extended regex> <what it is>: refused when a line of the file matches
  local hit
  hit="$(grep -m1 -E -- "$3" "$2" || true)"
  [ -z "$hit" ] || fail 2 "stage 12: a new line of the $1 holds $4: $(printf '%s' "$hit" | sed 's/^[[:space:]]*//')"
}

check_new_lines() {  # <child|parent> <annotated new lines>: nothing that can switch code off or act by itself
  local who="$1" code="$WORK/sources/$1_new.code" outside called
  outside="$(grep -m1 -v $'^-\t' "$2" || true)"
  [ -z "$outside" ] || fail 2 "stage 12: a new line of the $who is inside a conditional or a comment: ${outside#*$'\t'}"
  code_of "$2" > "$code"
  refuse_match "$who" "$code" "$BACKTICK" 'a directive'
  refuse_match "$who" "$code" '/\*|\*/' 'a block comment'
  refuse_match "$who" "$code" '\(\*' 'an attribute'
  refuse_match "$who" "$code" "(^|[^A-Za-z0-9_\$])($NEW_LINE_WORDS)([^A-Za-z0-9_\$]|\$)" 'a procedural or generate word'
  [ "$who" = child ] || refuse_match "$who" "$code" '(^|[^A-Za-z0-9_$])(module|endmodule)([^A-Za-z0-9_$]|$)' 'a module'
  called="$(grep -oE '(^|[^A-Za-z0-9_$])\$[A-Za-z_][A-Za-z0-9_$]*' "$code" | sed 's/^[^$]*\$//' \
    | grep -m1 -vxE "$PURE_FUNCTIONS" || true)"
  [ -z "$called" ] || fail 2 "stage 12: a new line of the $who holds a system task or function: \$$called"
  sed -E "s/(^|[^A-Za-z0-9_\$])$CHILD[[:space:]]*#[[:space:]]*\(/\1$CHILD (/g" "$code" > "$code.nodelay"
  refuse_match "$who" "$code.nodelay" '[#]' 'a delay'
  refuse_match "$who" "$code" '@' 'an event control (@)'
  refuse_match "$who" "$code" '===|!==|==\?|!=\?' 'a case equality'
  refuse_match "$who" "$code" '->' 'an event trigger or implication (->)'
}

check_moved_lines() {  # every removed line is in the child body, unchanged, in order and in the same context
  local dir="$WORK/sources" stray
  diff "$dir/removed.ctx" "$dir/child_body.ctx" > "$dir/removed_in_child.diff" || true
  if grep -vqE '^[0-9]+(,[0-9]+)?a[0-9]+(,[0-9]+)?$|^> ' "$dir/removed_in_child.diff"; then
    fail 2 "stage 12: a line removed from the parent is not in the child unchanged, in order and in the same" \
      "comment and conditional context ($dir/removed_in_child.diff)"
  fi
  stray="$(cut -f2- "$dir/removed.ctx" | grep -F -- "$BACKTICK" | grep -m1 -vE "$MOVED_DIRECTIVE_RE" || true)"
  [ -z "$stray" ] || fail 2 "stage 12: a moved line holds a directive other than \`ifdef, \`ifndef or" \
    "\`elsif SYNTHESIS, \`else and \`endif: $stray"
}

child_body() {  # <annotated child>: the child without its first line and its closing `default_nettype wire
  local last
  last="$(tail -n 1 "$1")"
  if [ "$last" = $'-\t`default_nettype wire' ]; then sed '1d;$d' "$1"; else sed '1d' "$1"; fi
}

check_child_file() {  # the child's file: `default_nettype none first, then one module
  local child="$HEAD_ROOT/$CHILD_FILE" count word
  [ "$(head -n 1 "$child")" = '`default_nettype none' ] || fail 2 "stage 12: the child's first line must be \`default_nettype none"
  for word in module endmodule; do
    count="$(code_of "$WORK/sources/child.ctx" | grep -cw -- "$word" || true)"
    [ "$count" = 1 ] || fail 2 "stage 12: the child's file must declare one module; it holds $count lines with '$word'"
  done
}

check_sources() {
  local dir="$WORK/sources" hunks
  mkdir -p "$dir"
  annotate "$BASE_ROOT/$PARENT_FILE" "$dir/base_parent.ctx"
  annotate "$HEAD_ROOT/$PARENT_FILE" "$dir/head_parent.ctx"
  annotate "$HEAD_ROOT/$CHILD_FILE" "$dir/child.ctx"
  check_child_file
  child_body "$dir/child.ctx" > "$dir/child_body.ctx"
  lines_only old "$dir/base_parent.ctx" "$dir/head_parent.ctx" > "$dir/removed.ctx"
  lines_only new "$dir/base_parent.ctx" "$dir/head_parent.ctx" > "$dir/parent_new.ctx"
  check_moved_lines
  hunks="$(diff "$dir/base_parent.ctx" "$dir/head_parent.ctx" | grep -cE '^[0-9]+(,[0-9]+)?[ac][0-9]+(,[0-9]+)?$' || true)"
  [ "$hunks" = 1 ] || fail 2 "stage 12: the parent's added lines must sit in one hunk; they sit in $hunks"
  lines_only new "$dir/removed.ctx" "$dir/child_body.ctx" > "$dir/child_new.ctx"
  check_new_lines child "$dir/child_new.ctx"
  check_new_lines parent "$dir/parent_new.ctx"
  ! grep -vE '^[[:space:]]*localparam([^A-Za-z0-9_$]|$)' "$dir/child_new.code" | grep -qF '=' \
    || fail 2 "stage 12: a new line of the child holds '=' and is not a localparam: a parameter default?"
  ! grep -wF parameter "$dir/parent_new.code" | grep -qF '=' \
    || fail 2 "stage 12: a new parameter line of the parent holds '='"
  echo "new lines for the reviewer ($(wc -l < "$dir/child_new.ctx") in the child, $(wc -l < "$dir/parent_new.ctx") in the parent):"
  cut -f2- "$dir/child_new.ctx" | sed 's/^/  child  | /'
  cut -f2- "$dir/parent_new.ctx" | sed 's/^/  parent | /'
}

check_mutant_shape() {  # the mutant differs from the child in exactly one line
  local child="$HEAD_ROOT/$CHILD_FILE" changes="$WORK/sources/mutant.diff"
  diff "$child" "$MUTANT" > "$changes" || true
  [ "$(wc -l < "$changes")" = 4 ] && head -n 1 "$changes" | grep -qE '^[0-9]+c[0-9]+$' \
    || fail 2 "stage 11: the mutant must differ from the child in exactly one line ($changes)"
}

# ---- stages 1 to 5, per side ----------------------------------------------------------------------

yosys_in() {  # <dir> <status on failure> <stage> <yosys arguments...>: one stage, one Yosys process
  local dir="$1" status="$2" stage="$3" side reason
  shift 3
  if ! (cd "$dir" && yosys -q -l "$stage.log" "$@") > "$dir/$stage.out" 2>&1; then
    side="${dir##*/}"
    reason="$(first_error "$dir/$stage.log")"
    fail "$status" "$stage, $side: $reason"
  fi
}

convert_side() {  # <side>: stage 1, the gate's ROM images and one sv2v run that writes one file per module
  local side="$WORK/$1" root args=() item
  local -a sources
  root="$(cat "$side/root")"
  mkdir "$side/modules"
  (cd "$root" && "./$GATE" --roms "$side") > "$side/roms.log" 2>&1 \
    || fail 3 "stage 1: $1: $GATE --roms failed: $(first_error "$side/roms.log")"
  args=("--top=$TOP")
  while IFS= read -r item; do args+=("-D$item"); done < "$side/defines.lst"
  while IFS= read -r item; do args+=(-I "$item"); done < "$side/incdirs.lst"
  mapfile -t sources < "$side/sources.lst"
  (cd "$root" && sv2v "${args[@]}" "${sources[@]}") > "$side/converted.v" 2> "$side/sv2v.log" \
    || fail 3 "stage 1: $1: sv2v failed: $(head -n 1 "$side/sv2v.log")"
  split_modules "$1"
  need_file "$side/modules/$TOP.v" "stage 1 ($1)"
}

# sv2v v0.0.12, the version CI pins, cannot write one file per module (`-w DIR` stops at the first
# `default_nettype`), so the tool splits the converted text itself, as v0.0.13 does: each module's file
# starts with the directive in effect at its `module` line, written as `wire` when there is none
# (`resetall sets it back to wire). Any other line between modules is a tool failure.
split_modules() {  # <side>: modules/NAME.v for every module of converted.v; a name defined twice is refused
  local side="$WORK/$1" status=0
  awk -v dir="$side/modules" '
    function stop(code, message) { print message > "/dev/stderr"; stopped = 1; exit code }
    !inside && /^`default_nettype [a-z]+$/ { nettype = $0; next }
    !inside && $0 == "`resetall" { nettype = "`default_nettype wire"; next }
    !inside && /^[[:space:]]*$/ { next }
    !inside && /^(\(\*[^*]*\*\) )*(module|primitive) / {
      head = $0; sub(/^(\(\*[^*]*\*\) )*/, "", head); split(head, word, " ")
      kind = word[1]; name = word[2]; sub(/[(;].*$/, "", name)
      if (name !~ /^[A-Za-z_][A-Za-z0-9_$]*$/) stop(3, "a module name the split cannot use: " $0)
      if (name in seen) stop(2, "module " name " is defined twice")
      seen[name] = 1; inside = 1; file = dir "/" name ".v"
      print (nettype != "" ? nettype : "`default_nettype wire") > file
    }
    !inside { stop(3, "a line outside every module: " $0) }
    { print > file }
    $0 == "end" kind { close(file); inside = 0 }
    END { if (!stopped && inside) stop(3, "the text ends inside module " name) }
  ' "$side/converted.v" 2> "$side/split.err" || status=$?
  [ "$status" != 2 ] || fail 2 "stage 2: $1: $(head -n 1 "$side/split.err")"
  [ "$status" = 0 ] || fail 3 "stage 1: $1: splitting the converted text: $(head -n 1 "$side/split.err")"
}

compare_modules() {  # <side>: stage 2, exactly the parent differs, the child is only in the head, nothing only in the base
  local side="$WORK/$1" base="$WORK/base" only_base only_head file changed=()
  (cd "$base/modules" && ls) > "$base/modules.lst"
  (cd "$side/modules" && ls) > "$side/modules.lst"
  only_base="$(comm -23 "$base/modules.lst" "$side/modules.lst")"
  only_head="$(comm -13 "$base/modules.lst" "$side/modules.lst")"
  [ -z "$only_base" ] || fail 2 "stage 2: $1: modules gone from the head: $only_base"
  [ "$only_head" = "$CHILD.v" ] || fail 2 "stage 2: $1: the head must add exactly $CHILD.v; it adds: ${only_head:-nothing}"
  while IFS= read -r file; do
    cmp -s "$base/modules/$file" "$side/modules/$file" || changed+=("$file")
  done < "$base/modules.lst"
  [ "${changed[*]:-}" = "$TOP.v" ] || fail 2 "stage 2: $1: exactly $TOP.v must differ; these do: ${changed[*]:-none}"
}

# -defer: a module is elaborated only by hierarchy, with the row's parameters. CI's sv2v keeps an
# elaboration $error, which would otherwise fire at the defaults of a row that overrides them.
build_side() {  # <side>: stage 3, elaborate the shape under yosys -E so every file read is listed
  local side="$WORK/$1" chparams="" param
  for param in "${PARAMS[@]}"; do chparams+=" -chparam ${param%%=*} ${param#*=}"; done
  printf 'read_verilog -defer modules/*.v\nhierarchy -check -top %s%s\nproc -norom\nwrite_rtlil built.il\n' \
    "$TOP" "$chparams" > "$side/build.ys"
  yosys_in "$side" 3 "stage 3 build" -E deps.d -s build.ys
  need_file "$side/built.il" "stage 3 ($1)"
}

scope_side() {  # <side>: stage 3b, flatten the parent and the child only; every other module stays a black box
  local side="$WORK/$1" unset="$TOP" count=1 identity=""
  if [ "$1" != base ]; then
    unset="$TOP $TOP/c:$INSTANCE %M"
    count=2
    identity="select -assert-mod-count 1 $TOP/c:$INSTANCE %M $CHILD A:hdlname=$CHILD %u %i"
  fi
  printf '%s\n' "read_rtlil built.il" "setattr -mod -set keep_hierarchy 1 *" \
    "setattr -mod -unset keep_hierarchy $unset" "select -assert-mod-count $count A:keep_hierarchy %n" \
    "$identity" "flatten" "blackbox A:keep_hierarchy" "write_rtlil scoped.il" > "$side/scope.ys"
  yosys_in "$side" 2 "stage 3b scope" -s scope.ys
  need_file "$side/scoped.il" "stage 3b ($1)"
}

read_names() {  # <side>: the files its Yosys read outside its module files, as work:NAME or root:NAME
  local side="$WORK/$1" root file resolved
  root="$(cat "$side/root")"
  sed -e 's/^[^:]*://' -e 's/\\$//' "$side/deps.d" | tr ' ' '\n' > "$side/deps.lst"
  : > "$side/inputs.lst"
  while IFS= read -r file; do
    [ -n "$file" ] || continue
    # Yosys runs in the side directory. Every path is resolved before it is placed, so a name such as
    # modules/../rom.hex is the image it reads, not a module file.
    resolved="$file"
    [[ $file == /* ]] || resolved="$side/$file"
    resolved="$(realpath -m -- "$resolved")"
    if [ "$(dirname "$resolved")" = "$side/modules" ] && grep -qxF -- "${resolved##*/}" "$side/modules.lst"; then
      continue  # a module file, compared at stage 2
    fi
    if under_root "$side" "$resolved"; then
      echo "work:${resolved#"$side"/}" >> "$side/inputs.lst"
    elif under_root "$root" "$resolved"; then
      echo "root:${resolved#"$root"/}" >> "$side/inputs.lst"
    else
      fail 2 "stage 4: $1 read $file, outside its checkout and work directory"
    fi
  done < "$side/deps.lst"
  sort -u -o "$side/inputs.lst" "$side/inputs.lst"
}

input_path() {  # <side> <work:NAME|root:NAME>: where that side keeps the file
  case "$2" in
    work:*) echo "$WORK/$1/${2#work:}" ;;
    root:*) echo "$(cat "$WORK/$1/root")/${2#root:}" ;;
  esac
}

compare_inputs() {  # <side>: stage 4, the same other inputs (ROM images, headers) on both sides, byte for byte
  local name
  read_names base
  read_names "$1"
  cmp -s "$WORK/base/inputs.lst" "$WORK/$1/inputs.lst" \
    || fail 2 "stage 4: $1 read other files than the base: $(diff "$WORK/base/inputs.lst" "$WORK/$1/inputs.lst" | grep '^[<>]' | head -n 3 | tr '\n' ' ')"
  while IFS= read -r name; do
    cmp -s "$(input_path base "$name")" "$(input_path "$1" "$name")" || fail 2 "stage 4: $1: ${name#*:} differs from the base's"
  done < "$WORK/base/inputs.lst"
}

check_preconditions() {  # <side>: stage 5, the fixed script of preconditions.ys inside the parent
  yosys_in "$WORK/$1" 2 "stage 5 preconditions" \
    -p "read_rtlil scoped.il; cd $TOP; script ../preconditions.ys; cd ..; write_rtlil side.il"
  need_file "$WORK/$1/side.il" "stage 5 ($1)"
  refuse_high_impedance "$1"
}

# The solver reads z as x, so a change between 0 and z would be lost; tri-state logic is refused instead.
refuse_high_impedance() {  # <side>: no constant of the flattened parent holds a z bit (preconditions.ys refuses tribufs)
  local hit
  hit="$(awk -v top="$TOP" '$0 == "module \\" top { inside = 1 } inside { print } inside && $0 == "end" { exit }' \
    "$WORK/$1/side.il" | sed -E 's/"([^"\\]|\\.)*"//g' | grep -m1 -E "(^|[[:space:]{])[0-9]+'[01xzm-]*z[01xzm-]*([[:space:]}]|\$)" || true)"
  [ -z "$hit" ] || fail 2 "stage 5: $1: a constant holds high impedance, which the solver would read as x: ${hit#"${hit%%[! ]*}"}"
}

stage_side() {  # <side>: stages 1 to 5 for one side
  convert_side "$1"
  [ "$1" = base ] || compare_modules "$1"
  build_side "$1"
  scope_side "$1"
  [ "$1" = base ] || compare_inputs "$1"
  check_preconditions "$1"
}

# ---- stage 6: the name map ------------------------------------------------------------------------

plain_name() {  # <map name>: the name without its optional leading backslash
  printf '%s' "${1#\\}"
}

write_map_script() {  # check every row of the map and write the rename lines; anything else is refused
  # Rows are in scripts/proof_name_map.py's order, "<parent name> <path under the instance>",
  # the reverse of the design's prototype; the rename runs from the second column to the first.
  local line fields parent child where number=0
  declare -A seen=()
  : > "$WORK/map.ys"
  while IFS= read -r line || [ -n "$line" ]; do
    number=$((number + 1))
    where="stage 6: $MAP:$number"
    read -r -a fields <<< "${line%%#*}"  # a comment runs from # to the end of its row, as proof_name_map.py reads it
    [ "${#fields[@]}" -gt 0 ] || continue
    [ "${#fields[@]}" = 2 ] || fail 2 "$where: a row is two names, parent then child path"
    [[ ${fields[0]} =~ $MAP_NAME_RE && ${fields[1]} =~ $MAP_NAME_RE ]] || fail 2 "$where: not a name: $line"
    parent="$(plain_name "${fields[0]}")"
    child="$(plain_name "${fields[1]}")"
    [[ $child == "$INSTANCE."* ]] || fail 2 "$where: $child is not inside $INSTANCE"
    [[ $parent != "$INSTANCE."* ]] || fail 2 "$where: the parent name $parent is inside $INSTANCE"
    [ -z "${seen[$parent]:-}" ] && [ -z "${seen[$child]:-}" ] || fail 2 "$where: a name appears twice in the map"
    seen["$parent"]=1
    seen["$child"]=1
    printf 'select -assert-none w:%s c:%s %%u\nrename %s %s\nsetparam -set MEMID "\\%s" t:$mem_v2 c:%s %%i\n' \
      "$parent" "$parent" "$child" "$parent" "$parent" "$parent" >> "$WORK/map.ys"
  done < "$MAP"
}

map_side() {  # <side>: stage 6 on a head side; the hide line and the clean-up rebuild the aliases
  yosys_in "$WORK/$1" 2 "stage 6 map" \
    -p "read_rtlil side.il; cd $TOP; script ../map.ys; rename -hide w:$INSTANCE.*; opt_clean; cd ..; write_rtlil mapped.il"
  need_file "$WORK/$1/mapped.il" "stage 6 ($1)"
}

# ---- stages 7 to 10: stubs, pairing, solve, verdict -----------------------------------------------

write_stub() {  # <side> <netlist>: every module, the top included, as a port-only stub
  yosys_in "$WORK/$1" 2 "stage 7 stub" -p "read_rtlil $2; blackbox; write_verilog -noattr -blackboxes stub.v"
  need_file "$WORK/$1/stub.v" "stage 7 ($1)"
}

compare_stubs() {  # <side>: stage 7, after the map, the ports of the top and of every black box are the same
  [ -s "$WORK/base/stub.v" ] || write_stub base side.il
  write_stub "$1" mapped.il
  cmp -s "$WORK/base/stub.v" "$WORK/$1/stub.v" \
    || fail 2 "stage 7: $1: the ports of the top or of a black box differ from the base ($WORK/$1/stub.v)"
}

pair_sides() {  # <proof dir> <gold netlist> <gate netlist>: stage 8, the two parents paired by Yosys
  mkdir -p "$WORK/$1"
  yosys_in "$WORK/$1" 2 "stage 8 pairing" -p "read_rtlil ../$2; rename $TOP gold; design -stash gold; \
read_rtlil ../$3; rename $TOP gate; design -stash gate; design -load gold; \
design -copy-from gate -as gate gate; script ../pair.ys"
  need_file "$WORK/$1/paired.il" "stage 8 ($1)"
}

solve() {  # <proof dir>: stage 9, under the timeout; what is left unproven is written to left.il
  local dir="$WORK/$1" status=0 started="$SECONDS"
  (cd "$dir" && timeout "$TIMEOUT" yosys -q -l solve.log -s ../solve.ys) > "$dir/solve.out" 2>&1 || status=$?
  echo "stage 9: $1: the solver ran $((SECONDS - started)) s of the $TIMEOUT s it may take"
  [ "$status" != 124 ] || fail 1 "stage 9: $1: the solver did not finish in $TIMEOUT s"
  [ "$status" = 0 ] || fail 3 "stage 9: $1: the solver failed: $(first_error "$dir/solve.log")"
  need_file "$dir/left.il" "stage 9 ($1)"
}

# The solver treats an x of the gold side as a value it may refine, so one direction would prove a head
# that turns an x of the base into 0. Each direction runs with the other side as gold, at the same time;
# a point is proven only when it is proven both ways.
solve_both() {  # stage 9 forward (the base as gold) and in reverse (the head as gold); the worse status stops the run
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

verdict() {  # <proof dir> <label>: stage 10, a new process reads the residue; any cell left is not proven
  local dir="$WORK/$1"
  if (cd "$dir" && yosys -q -l verdict.log \
        -p 'read_rtlil left.il; tee -q -o unproven.lst select -list t:$equiv; select -assert-none t:$equiv') \
        > "$dir/verdict.out" 2>&1; then
    return 0
  fi
  [ -f "$dir/unproven.lst" ] || fail 3 "stage 10: $1: the residue could not be read: $(first_error "$dir/verdict.log")"
  fail 1 "stage 10: $2$(grep -c . "$dir/unproven.lst") of $(count_of "$dir/equiv.count") cells unproven ($dir/unproven.lst)"
}

# ---- stage 11: the control ------------------------------------------------------------------------

run_control() {  # the mutant goes through stages 1 to 9; the solver must leave at least one cell unproven
  local status=0
  if [ -z "$MUTANT" ]; then
    echo "control: none in this run (no --mutant)"
    return 0
  fi
  (
    CONTROL_PREFIX="control: "
    stage_side mutant
    map_side mutant
    compare_stubs mutant
    pair_sides control base/side.il mutant/mapped.il
    solve control
  ) || status=$?
  [ "$status" = 0 ] || fail 2 "stage 11: the run on the mutant stopped with status $status before the solver judged it"
  (cd "$WORK/control" && yosys -q -l control.log -p 'read_rtlil left.il; select -assert-min 1 t:$equiv') \
    > "$WORK/control/control.out" 2>&1 \
    || fail 2 "stage 11: the solver proved the mutant, so this proof cannot tell the child from a faulty copy"
  echo "control: the solver refuses the mutant"
}

# ---- main -----------------------------------------------------------------------------------------

main() {
  parse_args "$@"
  make_work
  stage_tools
  record_side base "$BASE_ROOT"
  record_side head "$HEAD_ROOT"
  compare_records
  apply_header "$WORK/base"
  apply_header "$WORK/head"
  check_sources
  if [ -n "$MUTANT" ]; then
    check_mutant_shape
    record_mutant
  fi
  write_map_script
  lint_shape base
  lint_shape head
  stage_side base
  stage_side head
  map_side head
  compare_stubs head
  pair_sides proof base/side.il head/mapped.il
  pair_sides reverse head/mapped.il base/side.il
  solve_both
  verdict proof ""
  verdict reverse "reverse: "
  run_control
  echo "$(verdict_word 0) $(count_of "$WORK/proof/equiv.count") cells in both directions, top $TOP, header ${HEADER:-of the record}, parameters ${PARAMS[*]:-none}"
}

main "$@"
