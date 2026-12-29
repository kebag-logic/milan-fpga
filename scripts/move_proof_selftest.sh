#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# move_proof_selftest.sh - the arms that show scripts/move_proof.sh and scripts/move_proof_shapes.sh refuse
# what they must. docs/testing/MOVE_PROOF.md lists what each arm plants.
#
#   scripts/move_proof_selftest.sh            # fixtures, planted netlists, tool faults and mutants, tables
#   scripts/move_proof_selftest.sh --heavy    # and the P1 move on this checkout's datapath
#   scripts/move_proof_selftest.sh --docs     # and every command block of the page, as written, on P1 (hours)
#
# The scratch directory is made under $TMPDIR (default /tmp); --heavy snapshots the checkout there, about
# 300 MB, so point TMPDIR at a disk when /tmp is memory. Every fixture becomes two commits of one scratch
# repository, as the proofs require. One line per arm, then `move_proof self-test: N/M arms passed`.
# Exit 0 when every arm passed.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
REPO="$(dirname "$HERE")"
FIXTURES="$HERE/proof_fixtures/move"
TOOL="$HERE/move_proof.sh"
PLANTED="$HERE/proof_fixtures/planted"
CIRCUIT="$HERE/proof_fixtures/canonical/circuit.il"
GIT=(git -c user.name=selftest -c user.email=selftest@example.invalid -c gc.auto=0 -c maintenance.auto=false)
PASSED=0
FAILED=0
VERDICT_RE='^(control: )?(PROVEN|NOT PROVEN|REFUSED|TOOL FAILURE)'

arm() {  # <name> <0 when it passed> [detail]
  if [ "$2" = 0 ]; then
    PASSED=$((PASSED + 1))
    echo "  [ ok ] $1"
  else
    FAILED=$((FAILED + 1))
    echo "  [FAIL] $1${3:+: $3}"
  fi
}

answered() {  # <arm name> <wanted status, or several as 1|2> <wanted text> <output file>
  if [[ $LAST_STATUS =~ ^($2)$ ]] && grep -qF -- "$3" "$4"; then
    arm "$1" 0
  else
    arm "$1" 1 "exit $LAST_STATUS, wanted $2 and '$3'; got: $(grep -E "$VERDICT_RE" "$4" | tail -n 1 | cut -c1-200)"
  fi
}

# ---- checkouts: a base commit and a head commit of one scratch repository ----------------------------

commit_all() {  # <work tree> <message>
  "${GIT[@]}" -C "$1" add -A
  "${GIT[@]}" -C "$1" commit -q --allow-empty -m "$2"
}

base_commit() {  # <tree> <destination>: destination/base, the tree committed with a copy of the fixture gate
  rm -rf "$2"
  mkdir -p "$2/base"
  cp -r "$1/." "$2/base/"
  cp "$FIXTURES/gate.sh" "$2/base/gate"
  "${GIT[@]}" init -q "$2/base"
  commit_all "$2/base" base
  cp -a "$2/base" "$2/head"
}

# The case's two trees as base and head; the mutant stays outside. Files under the case's late/ go into
# both checkouts after their commits, as files git does not track; outside/ becomes a repository beside them.
move_checkouts() {  # <case dir> <destination>
  base_commit "$1/base" "$2"
  (cd "$2/head" && git ls-files -z | grep -zvx gate | xargs -0 -r rm -f)
  (cd "$1/head" && tar --exclude=./mutant --exclude=./gate -cf - .) | tar -C "$2/head" -xf -
  # A head that changes the gate, as a move may, holds its own; every other keeps the base's copy.
  if [ -f "$1/head/gate" ]; then cp "$1/head/gate" "$2/head/gate"; fi
  commit_all "$2/head" head
  if [ -d "$1/late" ]; then cp -r "$1/late/." "$2/base/"; cp -r "$1/late/." "$2/head/"; fi
  if [ -d "$1/outside" ]; then
    cp -r "$1/outside" "$2/"
    "${GIT[@]}" init -q "$2/outside"
    commit_all "$2/outside" outside
  fi
}

move_args() {  # <case dir>: a case with a map is a move of u_c into c; one without keeps the design
  if [ -f "$1/map" ]; then printf '%s\n' --child c --instance u_c --map "$1/map"; fi
}

expect_field() {  # <case dir> <field>: one field of the case's expect file
  sed -n "s/^$2 //p" "$1/expect"
}

run_fixture() {  # <case dir> [extra tool arguments...]: the tool's output in last.out, its status in LAST_STATUS
  local dir="$1" extra=() move=()
  shift
  read -r -a extra <<< "$(expect_field "$dir" args)"
  mapfile -t move < <(move_args "$dir")
  if [ -f "$dir/head/mutant/c.sv" ]; then extra+=(--mutant "$dir/head/mutant/c.sv"); fi
  move_checkouts "$dir" "$SCRATCH/co"
  LAST_STATUS=0
  "$TOOL" --base "$SCRATCH/co/base" --head "$SCRATCH/co/head" --top p "${move[@]}" --gate gate --work "$SCRATCH" \
    "${extra[@]}" "$@" > "$SCRATCH/last.out" 2>&1 || LAST_STATUS=$?
}

check_fixture() {  # <case dir> <arm name>: status and text as its expect file says
  run_fixture "$1"
  answered "$2" "$(expect_field "$1" status)" "$(expect_field "$1" says)" "$SCRATCH/last.out"
}

tree_listing() {  # <dir>: every path under it with its type and whether it is executable, gate.sh left out
  (cd "$1" && find . -path ./gate.sh -prune -o \( -printf '%p %y ' -a \( -perm -u+x -printf 'x\n' -o -printf '-\n' \) \) \
    | sort)
}

fixtures_regenerate() {  # the committed cases are exactly what make_move_fixtures.py writes from its modules
  local fresh="$SCRATCH/fixtures" name="the committed fixtures are what scripts/proof_fixtures/make_move_fixtures.py writes"
  mkdir -p "$fresh"
  cp "$FIXTURES/gate.sh" "$fresh/"
  if ! python3 -I "$HERE/proof_fixtures/make_move_fixtures.py" "$fresh" > "$SCRATCH/regenerate.out" 2>&1; then
    arm "$name" 1 "the generator failed: $(tail -n 1 "$SCRATCH/regenerate.out")"
  elif ! diff -r --no-dereference "$FIXTURES" "$fresh" > "$SCRATCH/regenerate.diff" 2>&1; then
    arm "$name" 1 "$(head -n 2 "$SCRATCH/regenerate.diff" | tr '\n' ' ')"
  elif ! diff <(tree_listing "$FIXTURES") <(tree_listing "$fresh") > "$SCRATCH/regenerate.diff"; then
    arm "$name" 1 "types or modes differ: $(head -n 2 "$SCRATCH/regenerate.diff" | tr '\n' ' ')"
  else
    arm "$name" 0
  fi
}

# The page quotes the claim line on a line of its own, after "> ": a PROVEN prints that line, word for word.
claim_arm() {
  local claim name="the verdict prints the claim line the page quotes"
  claim="$(sed -n 's/^> \(netlist semantics .*\)$/\1/p' "$REPO/docs/testing/MOVE_PROOF.md")"
  run_fixture "$FIXTURES/ok"
  if [ -n "$claim" ] && [ "$LAST_STATUS" = 0 ] && grep -qxF -- "claim: $claim" "$SCRATCH/last.out"; then
    arm "$name" 0
  else
    arm "$name" 1 "exit $LAST_STATUS; the page's claim: '${claim:-none}'"
  fi
}

small_fixtures() {
  local dir
  echo "== small fixtures (scripts/proof_fixtures/move)"
  fixtures_regenerate
  for dir in "$FIXTURES"/*/; do
    check_fixture "${dir%/}" "$(basename "$dir"): $(sed -n '1s/^# //p' "$dir/expect")"
  done
  claim_arm
}

# ---- planted netlists: every assertion line of the netlist scripts fires on one ----------------------

run_planted() {  # <netlist> <script>: 0 when the script passes on the netlist's top p
  (cd "$SCRATCH" && yosys -q -p "read_rtlil $1; cd p; script $2") > "$SCRATCH/planted.out" 2>&1
}

# Each planted netlist names the line it fires. The script with that line fails on it, and the script
# without the line passes it: the line, and only the line, refuses what the netlist plants.
planted_netlists() {
  local planted line script name scripts=("$HERE/move_proof/checks.ys" "$HERE/move_proof/preconditions.ys")
  local named="$SCRATCH/planted.named" missing
  echo "== planted netlists (scripts/proof_fixtures/planted)"
  : > "$named"
  for planted in "$PLANTED"/*.il; do
    line="$(sed -n 's/^# fires: //p' "$planted")"
    name="$(basename "$planted"): $(sed -n 's/^# plants: //p' "$planted"), fires '$line'"
    printf '%s\n' "$line" >> "$named"
    script="$(grep -lxF -- "$line" "${scripts[@]}" || true)"
    if [ -z "$script" ] || [[ $script == *$'\n'* ]]; then
      arm "$name" 1 "the line is in ${script:-no netlist script}"
    elif run_planted "$planted" "$script"; then
      arm "$name" 1 "$(basename "$script") passes the planted netlist"
    elif ! { grep -vxF -- "$line" "$script" > "$SCRATCH/without.ys" && run_planted "$planted" "$SCRATCH/without.ys"; }; then
      arm "$name" 1 "without the line, $(basename "$script") still refuses it: $(grep -m1 ERROR "$SCRATCH/planted.out")"
    else
      arm "$name" 0
    fi
  done
  missing="$(grep -hE '^(select|check) -assert' "${scripts[@]}" | grep -vxF -f "$named" | tr '\n' ';' || true)"
  arm "every assertion line of checks.ys and preconditions.ys has a planted netlist" "$([ -z "$missing" ]; echo $?)" \
    "none for: $missing"
}

# ---- canonical names: one netlist, renumbered and changed ---------------------------------------------

# Every number the reader gave gets another digit, so each internal name changes and some sort in another order.
RENUMBER='s/\$([0-9]+)/$\19/g'

compared() {  # <canonical_names.py> <one.il> <other.il>: same, differs or tied, as match_renamed decides it
  local file status
  for file in "$2" "$3"; do
    status=0
    python3 -I "$1" "$file" "$file.canonical" > "$SCRATCH/canonical.out" 2>&1 || status=$?
    case "$status" in
      0) ;;
      4) echo tied; return ;;
      *) echo "exit $status: $(tail -n 1 "$SCRATCH/canonical.out")"; return ;;
    esac
  done
  if cmp -s "$2.canonical" "$3.canonical"; then echo same; else echo differs; fi
}

# The circuit against a renumbered copy with one change more. With a mutation, canonical_names.py has it.
canonical_arm() {  # <arm name> <same, differs or tied, as a pattern> <change> [change of both] [mutation of canonical_names.py]
  local script="$HERE/move_proof/canonical_names.py" one="$SCRATCH/one.il" other="$SCRATCH/other.il" got
  sed -E "${4:-}" "$CIRCUIT" > "$one"
  sed -E "$RENUMBER" "$one" > "$SCRATCH/renumbered.il"
  sed -E "$3" "$SCRATCH/renumbered.il" > "$other"
  if [ -n "$3" ] && cmp -s "$SCRATCH/renumbered.il" "$other"; then
    arm "$1" 1 "the change '$3' does not apply"
    return
  fi
  if [ -n "${5:-}" ]; then
    sed -E "$5" "$script" > "$SCRATCH/canonical_mutant.py"
    if cmp -s "$script" "$SCRATCH/canonical_mutant.py"; then arm "$1" 1 "the mutation '$5' does not apply"; return; fi
    script="$SCRATCH/canonical_mutant.py"
  fi
  got="$(compared "$script" "$one" "$other")"
  arm "$1" "$([[ $got =~ ^($2)$ ]]; echo $?)" "wanted $2, got $got"
}

canonical_arms() {
  # RAM_READ and ROM_READ, the memories' read data, are two internal wires of one width; so are the leaves' inputs.
  local swap_wires='s/(DATA) \$149$/\1 RAM_READ/; s/(DATA) \$119$/\1 $149/; s/RAM_READ/$119/'
  local merge_wires='/^  wire width 4 \$149$/d; s/\$149$/$119/'
  local swap_leaves='s/^(    connect \\i) \$119$/\1 LEAF/; s/^(    connect \\i) \$109y$/\1 $119/; s/LEAF/$109y/'
  local twins='s/^  connect \\y \\m$/&\n  wire $1009\n  wire $1019\n  cell $not $1029\n    connect \\Y $1009\n    connect \\A \\we\n  end\n  cell $not $1039\n    connect \\Y $1019\n    connect \\A \\we\n  end/'
  # A declared name with a double quote, which starts a string only as the first character of a word.
  local quotes='s/ \\m( |$)/ \\m"\1/; s/ \\we( |$)/ \\we"\1/; s/ \\n( |$)/ \\n"\1/'
  local inner_port='s/^  wire \$5$/  wire input 7 $1009/'
  # One instance quotes the name of the internal wire $5; one cell reads two wires only their places tell apart.
  local quoting='s/^  attribute \\hdlname "u_n"$/  attribute \\hdlname "u_n $5"/'
  local by_place="$twins"'; s/^  wire \$5$/&\n  wire $1059\n  cell $sub $1049\n    connect \\Y $1059\n    connect \\B $1019\n    connect \\A $1009\n  end/'
  # Memories with names of the reader's own, of 4 and 8 words; then the sizes exchanged.
  local own_memories='/^  attribute \\hdlname "r[ao]m"$/d; s/^  memory width 4 size 4 \\rom$/  memory width 4 size 8 $rom/; s/^(  memory .*) \\ram$/\1 $ram/; s/"\\\\(ram|rom)"/"$\1"/'
  local swap_sizes='s/^  memory width 4 size 4 /  memory width 4 size EIGHT /; s/^  memory width 4 size 8 /  memory width 4 size 4 /; s/EIGHT/8/'
  echo "== canonical names (scripts/move_proof/canonical_names.py on scripts/proof_fixtures/canonical)"
  canonical_arm "a renumbered netlist is the same under canonical names" same ''
  canonical_arm "two internal wires of one width exchanged: differs" differs "$swap_wires"
  canonical_arm "two internal wires merged into one: differs" differs "$merge_wires"
  canonical_arm "a changed constant: differs" differs "s/4'0101$/4'0111/"
  canonical_arm "a changed ROM word: differs" differs "s/4'1001$/4'1000/"
  canonical_arm "two instances with their connections exchanged: differs" differs "$swap_leaves"
  canonical_arm "the bits of one port in another order: differs" differs 's/\{ \\d \[3\] (.*) \\d \[0\] \}$/{ \\d [0] \1 \\d [3] }/'
  canonical_arm "a declared wire under another name: differs" differs 's/ \\n$/ \\n2/'
  canonical_arm "a changed parameter: differs" differs 's/CLK_POLARITY 1$/CLK_POLARITY 0/'
  canonical_arm "a changed attribute: differs" differs 's/^  attribute \\hdlname "u_n"$/  attribute \\hdlname "u_o"/'
  canonical_arm "two memories with internal names, their sizes exchanged: differs" differs "$swap_sizes" "$own_memories"
  canonical_arm "two cells nothing tells apart: tied, so the instance counts as changed" tied '' "$twins"
  canonical_arm "a renumbered netlist with double quotes in its names is the same" same '' "$quotes"
  canonical_arm "the same with two internal wires exchanged: differs" differs "$swap_wires" "$quotes"
  canonical_arm "a port with an internal name, which another module may use, is an error" \
    "exit 1: ValueError: a port with an internal name, .*" '' "$inner_port"
  canonical_arm "a cell's port with an internal name, which its module may rename, is an error" \
    "exit 1: ValueError: a cell's port with an internal name, .*" 's/^    connect \\i \$119$/    connect $1009 $119/'
  canonical_arm "a name with the canonical prefix, on a memory no cell uses, is an error" \
    "exit 1: ValueError: the netlist already uses .*" 's/^  connect \\y \\m$/&\n  memory width 4 size 4 $canonical$0/'
  canonical_arm "a wire renumbered but not the string that quotes it: differs" differs 's/"u_n \$59"/"u_n $5"/' "$quoting"
  canonical_arm "two wires only their places in one cell tell apart: the same" same '' "$by_place"
  canonical_arm "another value of the writer's name counter: the same" same 's/^autoidx 7$/autoidx 8/' '1s/^/autoidx 7\n/'
  canonical_arm "a string that does not end is an error" "exit 1: ValueError: not words and spaces: .*" \
    's/^  attribute \\hdlname "u_n"$/  attribute \\hdlname "u_n/'
  canonical_arm "a tab, which would hide the use of a name behind it, is an error" "exit 1: ValueError: not words and spaces: .*" \
    's/^(    connect \\i) \$119$/\1\t$119/'
  canonical_arm "a parameter with an internal name is an error" \
    "exit 1: ValueError: an attribute or a parameter with an internal name: .*" 's/^(    parameter) \\CLK_POLARITY 1$/\1 $1009 1/'
  canonical_arm "an unsized parameter with an internal name is an error" \
    "exit 1: ValueError: an attribute or a parameter with an internal name: .*" 's/^(    parameter) \\CLK_POLARITY 1$/\1 unsized $1009 1/'
  canonical_arm "two spaces before a parameter's internal name, which would hide it from the rule, are an error" \
    "exit 1: ValueError: not words and spaces: .*" 's/^(    parameter) \\CLK_POLARITY 1$/\1  $1009 1/'
  canonical_arm "two spaces before a cell port's internal name are an error" "exit 1: ValueError: not words and spaces: .*" \
    's/^(    connect) \\i (\$119)$/\1  $1009 \2/'
  canonical_arm "an attribute with an internal name is an error" \
    "exit 1: ValueError: an attribute or a parameter with an internal name: .*" 's/^(  attribute) \\hdlname "u_n"$/\1 $1009 "u_n"/'
  canonical_arm "a line the script does not know is an error, never skipped" "exit 1: ValueError: not a line of a module: .*" \
    's/^  connect \\y \\m$/&\n  latch \\n/'
  canonical_arm "without the tie rule two cells nothing tells apart get names by chance" 'same|differs' '' "$twins" \
    's/^    if len\(set\(label.values\(\)\)\) < len\(names\):$/    if False:/'
  canonical_arm "with every name replaced by one and no check, two exchanged wires are the same" same "$swap_wires" '' \
    's/\{_CANONICAL\}\{number\}/{_CANONICAL}/; /^    _check_renaming\(/d'
  canonical_arm "with a quoted name replaced too, the wire renumbered but not the string is the same" same \
    's/"u_n \$59"/"u_n $5"/' "$quoting" 's/return names - quoted$/return names/'
  canonical_arm "a module that needs more rounds than the bound ends as a tie" tied '' '' 's/^_MAX_ROUNDS = .*$/_MAX_ROUNDS = 0/'
  canonical_arm "the check refuses every name replaced by one" "exit 1: ValueError: two internal names have one .*" '' '' \
    's/\{_CANONICAL\}\{number\}/{_CANONICAL}/'
  canonical_arm "the check refuses a use that was not replaced" "exit 1: ValueError: a use of .* was not replaced" '' '' \
    's/^(    texts = \[item.with_names\()canonical.__getitem__/\1lambda name: name if canonical[name][-2:] == "$0" else canonical[name]/'
  canonical_arm "the check refuses an item left out" "exit 1: ValueError: the output is not the input under other names" '' '' \
    's/^(    texts = .*) for item in items\]$/\1 for item in items[1:]]/'
  canonical_arm "with internal memory names replaced too, two exchanged sizes are the same" same "$swap_sizes" "$own_memories" \
    's/startswith\(\("  wire ", "  cell "\)\)/startswith(("  wire ", "  cell ", "  memory "))/; s/return names - quoted$/return names/'
}

# ---- planted tool faults: a stand-in on PATH in front of the real tool -------------------------------

shim() {  # <name> <script body>: a stand-in command in the shim directory
  printf '#!/usr/bin/env bash\n%s\n' "$2" > "$SHIMS/$1"
  chmod +x "$SHIMS/$1"
}

with_shims() {  # <arm name> <wanted status> <wanted text> [extra tool arguments...]: ok_control, the shims first
  local name="$1" want_status="$2" want_text="$3"
  shift 3
  PATH="$SHIMS:$PATH" run_fixture "$FIXTURES/ok_control" "$@"
  answered "$name" "$want_status" "$want_text" "$SCRATCH/last.out"
  rm -f "$SHIMS"/*
}

path_without() {  # <tool>: print a PATH on which the tool is missing and every other command is found
  local dir entry mirror="$SCRATCH/without_$1" path="" dirs=()
  rm -rf "$mirror"
  mkdir -p "$mirror"
  IFS=: read -r -a dirs <<< "$PATH"
  for dir in "${dirs[@]}"; do
    if [ -e "$dir/$1" ]; then
      for entry in "$dir"/*; do
        [ "${entry##*/}" = "$1" ] || [ -e "$mirror/${entry##*/}" ] || ln -s "$entry" "$mirror/"
      done
    else
      path+="$dir:"
    fi
  done
  printf '%s\n' "$mirror:${path%:}"
}

missing_tool() {  # <tool>: the tool absent from PATH is a tool failure that names it
  local without
  without="$(path_without "$1")"
  PATH="$without" run_fixture "$FIXTURES/ok"
  answered "no $1 on PATH is a tool failure that says so" 3 "tools: no $1 on PATH" "$SCRATCH/last.out"
}

tool_copy() {  # <copy root>: the tool's scripts and the workflow its pins come from, to be changed
  rm -rf "$1"
  mkdir -p "$1/scripts" "$1/.github/workflows"
  cp "$REPO/.github/workflows/rtl-fast.yml" "$1/.github/workflows/"
  cp -r "$HERE/move_proof.sh" "$HERE/move_proof" "$1/scripts/"
}

plugin_shim() {  # <sv-elab revision> <slang revision>: a yosys whose loaded plugin reports these revisions
  local real_yosys
  real_yosys="$(command -v yosys)"
  shim yosys "case \"\$*\" in *slang_version*) printf 'sv-elab revision %s\nslang revision %s\n' '$1' '$2'; exit 0 ;;
esac
exec '$real_yosys' \"\$@\""
}

pin_faults() {  # the reader and the tools must be exactly the pinned builds
  local real_yosys copy="$SCRATCH/pins"
  real_yosys="$(command -v yosys)"
  SV_ELAB_PLUGIN="$SCRATCH/no-plugin.so" run_fixture "$FIXTURES/ok"
  answered "no sv-elab plugin is a tool failure that says so" 3 "tools: no sv-elab plugin" "$SCRATCH/last.out"
  plugin_shim "$(printf '%040d' 0)" 12.1.0+42710c788
  with_shims "a plugin built from another sv-elab commit is refused" 2 "tools: the plugin is not sv-elab"
  plugin_shim "$(sed -n 's/^sv-elab //p' "$HERE/move_proof/sv_elab.pin")" 12.1.0+0123456
  with_shims "a plugin built with another slang is refused" 2 "tools: the plugin's slang is not"
  shim yosys "case \"\$1\" in -V) echo 'Yosys 0.0 (stand-in)'; exit 0 ;; esac; exec $real_yosys \"\$@\""
  with_shims "a Yosys at another version is refused" 2 "tools: yosys is '0.0'"
  missing_tool yosys
  missing_tool verilator
  tool_copy "$copy"
  sed -i '0,/^  YOSYS_VERSION: v/s/^  YOSYS_VERSION: v.*/  YOSYS_VERSION: v0.1\n  YOSYS_VERSION: v0.2/' \
    "$copy/.github/workflows/rtl-fast.yml"
  TOOL="$copy/scripts/move_proof.sh" run_fixture "$FIXTURES/ok"
  answered "a workflow that pins two Yosys versions is a tool failure" 3 "does not pin one yosys version" "$SCRATCH/last.out"
}

idle_shim() {  # <pattern of "directory arguments">: a yosys that does nothing there, and says it went well
  shim yosys "case \"\$PWD \$*\" in $1) exit 0 ;; esac; exec $(command -v yosys) \"\$@\""
}

idle_yosys() {  # the stages that only assert: status 0 alone would read as a pass
  idle_shim "*'=*/i:* =*/o:* %i'*"
  with_shims "a Yosys that does nothing in the inout stage is a tool failure" 3 "inout ports"
  idle_shim "*base_names.ys*"
  with_shims "a Yosys that does nothing for the map's names is a tool failure" 3 "map names"
  idle_shim "*other_shapes.ys*"
  with_shims "a Yosys that does nothing for the rows of other shapes is a tool failure" 3 "a map row for other shapes"
  idle_shim "*/proof*unproven.lst*"
  with_shims "a Yosys that does nothing in the verdict is a tool failure" 3 \
    "verdict: proof: the residue could not be read"
  idle_shim "*/control*unproven.lst*"
  with_shims "a Yosys that does nothing on the control's residue is a tool failure" 3 \
    "control: the residue could not be read"
}

grep_fault() {  # <arm name> <case> <list> <other list>: grep prints its first line there, then fails
  shim grep "case \"\$*\" in '-vxF -f '*'/$4/instances.lst '*'/$3/instances.lst') \
  $(command -v grep) \"\$@\" | head -n 1; exit 2 ;; esac; exec $(command -v grep) \"\$@\""
  PATH="$SHIMS:$PATH" run_fixture "$FIXTURES/$2"
  answered "$1" 2 "the instances of p could not be compared with the base's" "$SCRATCH/last.out"
  rm -f "$SHIMS"/*
}

cut_reads() {  # a file read in part, or a report written in part, says less than there is
  grep_fault "an error while the added instances are listed is refused" block_second_child_stateless head base
  grep_fault "an error while the removed instances are listed is refused" block_none_removed base head
  shim grep "case \"\$*\" in '-nxF -- '*/head/instances.lst) exit 2 ;; esac; exec $(command -v grep) \"\$@\""
  PATH="$SHIMS:$PATH" run_fixture "$FIXTURES/ok"
  answered "an error while an instance of the base is looked up is refused" 2 \
    "the instances of p could not be compared with the base's" "$SCRATCH/last.out"
  rm -f "$SHIMS"/*
  shim sed "case \"\$*\" in */head/lint.log) exit 2 ;; esac; exec $(command -v sed) \"\$@\""
  with_shims "an error while the head's lint is read is a tool failure" 3 "an unchecked command failed"
  shim yosys "$(command -v yosys) \"\$@\" || exit; case \"\$PWD \$*\" in
  */head*state.json*) head -n 4 state.json > cut; mv cut state.json ;; esac"
  with_shims "a state report cut after its first lines is a tool failure" 3 "state: head: not a whole report"
}

planted_faults() {
  local real_yosys first second
  real_yosys="$(command -v yosys)"
  echo "== planted tool faults"
  pin_faults
  shim yosys "case \"\$*\" in *solve.ys*) kill -9 \$\$ ;; esac; exec $real_yosys \"\$@\""
  with_shims "a solver killed mid-run is a tool failure, never a pass" 3 "solve: proof: the solver failed"
  shim yosys "case \"\$*\" in *'select -assert-none t:\$equiv'*) kill -9 \$\$ ;; esac; exec $real_yosys \"\$@\""
  with_shims "a verdict process killed before it reads the residue is a tool failure" 3 "verdict: proof"
  idle_yosys
  cut_reads
  shim yosys "case \"\$*\" in *solve.ys*) sleep 5 ;; esac; exec $real_yosys \"\$@\""
  with_shims "a solver past its timeout is not proven" 1 "did not finish" --timeout 1
  shim yosys "case \"\$*\" in *solve.ys*) trap '' TERM; exec sleep 60 ;; esac; exec $real_yosys \"\$@\""
  with_shims "a solver that ignores the timeout's TERM is killed, and not proven" 1 "and was killed" --timeout 1
  shim yosys "case \"\$PWD \$*\" in */control*solve.ys*) kill -9 \$\$ ;; esac; exec $real_yosys \"\$@\""
  with_shims "a tool failure in the control run is not a refusal by the solver" 2 "control: the run on the mutant stopped"
  run_fixture "$FIXTURES/ok"
  first="$(sed -n 's/^work directory: //p' "$SCRATCH/last.out")"
  run_fixture "$FIXTURES/ok"
  second="$(sed -n 's/^work directory: //p' "$SCRATCH/last.out")"
  if [ -n "$first" ] && [ "$first" != "$second" ] && [ -d "$first" ] && [ -d "$second" ]; then
    arm "every run makes a fresh work directory" 0
  else
    arm "every run makes a fresh work directory" 1 "$first then $second"
  fi
}

# ---- tool mutants: each rule, removed from a copy of the tool, lets its counterexample through --------

tool_mutant() {  # <arm name> <file under scripts/> <sed expression> <case> <status without the rule> [its text]
  local name="$1" file="$2" expression="$3" case_dir="$FIXTURES/$4" want="$5" text="${6:-}" copy="$SCRATCH/tool"
  tool_copy "$copy"
  sed -i "$expression" "$copy/scripts/$file"
  if cmp -s "$copy/scripts/$file" "$HERE/$file"; then
    arm "$name" 1 "the mutation '$expression' does not apply to $file"
    return
  fi
  TOOL="$copy/scripts/move_proof.sh" run_fixture "$case_dir"
  answered "$name" "$want" "$text" "$SCRATCH/last.out"
}

netlist_mutants() {  # every netlist check, removed, lets the fixture that fires it through
  # Behind this check only an internal assertion of Yosys's pairing stands: two memories of one name.
  tool_mutant "without the memory-contents check memory_init falls to an assertion inside Yosys" \
    move_proof/checks.ys '/t:\$meminit/d' memory_init 2 "memids_pool"
  tool_mutant "without the memory-contents check h7 is PROVEN" move_proof/checks.ys '/t:\$meminit/d' h7 0
  tool_mutant "without the print and check line sim_print is PROVEN" move_proof/checks.ys '/t:\$print/d' sim_print 0
  tool_mutant "without check -assert h3b is PROVEN" move_proof/preconditions.ys '/^check -assert$/d' h3b 0
  tool_mutant "without the init line h7_reg is PROVEN" move_proof/checks.ys '/a:init %i$/d' h7_reg 0
  tool_mutant "without the init line a power-up value on a memory's read register is PROVEN" move_proof/checks.ys \
    '/a:init %i$/d' memory_read_init 0
  tool_mutant "without the inout check an untouched instance's inout port, driven otherwise, is PROVEN" move_proof.sh \
    '/^  refuse_inout base$/d; s/^  \[ "\$1" = mutant \] || refuse_inout "\$1"$/  :/' inout_box 0
  tool_mutant "without the read-port line a RAM whose read ports the sides number apart is not proven" \
    move_proof/preconditions.ys '/^memory_map t:\$mem_v2 r:RD_PORTS>1 %i$/d' memory_read_order 1
  tool_mutant "without the tri-state line z_parent reaches the solver" move_proof/preconditions.ys '/t:\$tribuf/d' z_parent 1
  tool_mutant "without clk2fflogic the clocked-cell check refuses the correct move" move_proof/preconditions.ys \
    '/^clk2fflogic/d' ok 2
  tool_mutant "without -norom a moved constant table is not proven" move_proof/preconditions.ys \
    's/^memory -norom -nomap$/memory -nomap/' table 1
  tool_mutant "without the pairing assertion memory_nomap reaches the solver" move_proof/pair.ys '/c:\*_gold/d' memory_nomap 1
  tool_mutant "without the minimum-count line an empty compare is PROVEN" move_proof/pair.ys '/^select -assert-min 1/d' nothing 0
  tool_mutant "without the black-box count an unread celldefine module is PROVEN" move_proof.sh \
    's/select -assert-mod-count \$count =A:blackbox; select -assert-mod-count \$((count + 1)) =\*; //' directive 0
  tool_mutant "without the keep line on instances h5c is PROVEN" move_proof.sh 's/ setattr -set keep 1 t:\* t:\\\$\* %d;//' h5c 0
  tool_mutant "without the keep line on state h5c_moved is PROVEN" move_proof.sh \
    's/setattr -set keep 1 t:\\\$\*ff\* t:\\\$\*latch\* t:\\\$sr t:\\\$mem\*; //' h5c_moved 0
}

suffix_mutants() {  # names that end as Yosys marks an unpaired cell
  tool_mutant "without the attribute on its own suffix a paired cell is refused" move_proof/pair.ys \
    '/^setattr -set own_suffix/d' suffix_paired 2 "u_box_gate"
  tool_mutant "with the attribute of the sources kept, an unpaired memory that differs is PROVEN" \
    move_proof/pair.ys '/^setattr -unset own_suffix/d' memory_nomap_marked 0
  tool_mutant "without the line on two suffixes an unpaired cell reaches the solver" move_proof/pair.ys \
    '/c:\*_gate_gate/d' suffix_unpaired 1
}

solver_mutants() {  # the solver's options, the map's clean-up and the reverse direction
  tool_mutant "without -undef h2 is PROVEN" move_proof/solve.ys 's/^equiv_simple -undef /equiv_simple /' h2 0
  tool_mutant "with equiv_induct added h1b is PROVEN" move_proof/solve.ys \
    's/^equiv_simple -undef -ignore-unknown-cells$/&\nequiv_induct/' h1b 0
  tool_mutant "without opt_clean after the hide line h1bok is not proven" move_proof.sh \
    's/\${hide}opt_clean; //' h1bok 1
  tool_mutant "without setting MEMID a correct memory move is refused" move_proof.sh \
    's/setparam -set MEMID "\\\\%s" t:\$mem_v2 c:%s %%i/# %s %s/' memory 2
  tool_mutant "without the reverse verdict an x reset turned into 0 is PROVEN" move_proof.sh \
    '/^  verdict reverse "reverse: "$/d' x_reset 0
}

source_mutants() {  # identity, the records, the lint, the text rule and the map
  tool_mutant "identity from the instance's own module only: a difference two levels down is PROVEN" move_proof.sh \
    's#hierarchy -top %s\\nopt_clean\\nwrite_rtlil -sort %s/%s.il#cd %s\\nwrite_rtlil -sort -selected %s/%s.il\\ncd ..#' \
    identity_deep 0
  tool_mutant "without the new-instance rule an added output-less monitor is PROVEN" \
    move_proof.sh '/^  check_new_instances "\$1"$/d' h5_stateless 0
  tool_mutant "with the header put in before the records are compared, a changed record is PROVEN" move_proof.sh \
    's#^compare_records() {.*#&\n  apply_header base; apply_header head#' record_header 0
  tool_mutant "without the lint comparison r3_kept_check is still not proven: its kept counter pairs" move_proof.sh \
    '/^  refuse_new_lint$/d' r3_kept_check 1
  tool_mutant "without the lint comparison the masked print is refused by its print cell" move_proof.sh \
    '/^  refuse_new_lint$/d' masked 2 't:$print'
  tool_mutant "without the text rule a synthesis translate pair in the child reaches the reader" move_proof.sh \
    '/^  refuse_vendor_strings "\$GATE"$/d' pragma_synthesis 1
  tool_mutant "without the map's name check a row with a second command reaches Yosys" move_proof.sh \
    '/=~ \$MAP_NAME_RE && /d' map_command 2 "map, head: ERROR"
  tool_mutant "without the absence line a name whose row names the wrong shape is left unpaired" move_proof.sh \
    '/^      printf .select -assert-none w:%s c:%s %%u.n/d' shapes_hidden 1
  tool_mutant "with an index read as a set of characters, a right row finds another register and is refused" \
    move_proof.sh 's/^    at_child=.*/    at_child="$child"/' shapes_few 2 "a map row for other shapes"
  tool_mutant "with an index read so in the free-name check, a right row is refused" \
    move_proof.sh 's/^    at_parent=.*/    at_parent="$parent"/' map_memory_index 2 "map, head"
  tool_mutant "with an index read so for MEMID alone, two memories get one name, which Yosys refuses" \
    move_proof.sh 's/^      "\$at_parent" "\$at_parent" "\$child" "\$parent" "\$parent" "\$at_parent"/      "$at_parent" "$at_parent" "$child" "$parent" "$parent" "$parent"/' \
    map_memory_index 2 "memids_pool"
  tool_mutant "without the question to the base a row about a name it lacks is PROVEN" move_proof.sh \
    '/^  assert_names base "map names" base_names.ys$/d' shapes_no_parent 0
  tool_mutant "without the port compare a top input the head drops and ties inside is PROVEN" move_proof.sh \
    '/^  compare_stubs head$/d' top_port_dropped 0
  tool_mutant "without the comparison under canonical names a renumbered instance is flattened, and its table refused" \
    move_proof.sh 's/^    if cmp -s "\$WORK\/base\/\$copies.*$/    if false; then/' renumbered_rom 2 't:$meminit'
  tool_mutant "without the state count a register nobody reads, hidden from the lint, is PROVEN" move_proof.sh \
    '/^  compare_state$/d' same_state 0
  tool_mutant "without the state count such a register in an untouched module is PROVEN" move_proof.sh \
    '/^  compare_state$/d' box_state 0
  tool_mutant "with every renumbered instance kept unread, another constant in it is PROVEN" move_proof.sh \
    's/^    if cmp -s "\$WORK\/base\/\$copies.*$/    if true; then/' renumbered_constant 0
  tool_mutant "with canonical_names.py failing, the run is a tool failure, never a kept instance" \
    move_proof/canonical_names.py 's/^    written: list\[str\] = \[\]$/    raise ValueError("planted")/' renumbered 3 "planted"
  child_mutants
  input_mutants
}

child_mutants() {  # which rows hold the child: the caller's statement, checked both ways
  tool_mutant "with a missing child taken as right the unstated shape is PROVEN" move_proof.sh \
    's/^    \[ "\$added" = "\$module" \] ||/    [ -z "$added" ] || &/; s/^  if \[ "\$HAS_CHILD" = 0 \]; then \(: > .*\); fi$/  \1/' \
    block_none_unnamed 0
  tool_mutant "with the stated shape's instances unchecked an added output-less one is PROVEN" \
    move_proof.sh 's/^    same_instances "\$1" \\$/    true \\/' block_none_monitor_stateless 0
  tool_mutant "with the path's end alone compared, another block's child is taken for the named one" move_proof.sh \
    's/^    \[ "\$added" = "\$module" \] ||/    [ "${added##*.}" = "${module##*.}" ] ||/' block_wrong_path 2 "map, head: "
}

input_mutants() {  # what the readers take from the checkouts
  tool_mutant "without the committed-file check a stale row header makes a changed sum PROVEN" move_proof.sh \
    '/ls-files --error-unmatch/,+1d' ignored_row_header 0
  tool_mutant "with sv-elab reading the checkout, a changed header only the lint reads is PROVEN" move_proof.sh \
    '/tree" > "\$WORK\/\$side\/root"/d' twin_header 0
  tool_mutant "without the outside-file rule only the listed copy, which lacks the file, stops an outside header" \
    move_proof.sh '/^    \[\[ \$real == "\$root"/,+1d' outside_header 2 "elaboration: "
  tool_mutant "without the unread-change rule a change in a file no row reads is PROVEN" move_proof.sh \
    '/^  refuse_unread_changes$/d' same_unread 0
}

tool_mutants() {
  echo "== tool mutants (each rule removed; its counterexample must then get through)"
  netlist_mutants
  suffix_mutants
  solver_mutants
  source_mutants
}

# ---- the driver and its tables -----------------------------------------------------------------------

run_driver() {  # <case> <table or ''> [options...]: the driver on a fixture; its status in LAST_STATUS
  local dir="$FIXTURES/$1" table=() move=() control=()
  [ -z "$2" ] || table=(--table "$dir/$2")
  shift 2
  mapfile -t move < <(move_args "$dir")
  if [ -f "$dir/map" ]; then control=(--mutant "$dir/head/mutant/c.sv"); fi
  move_checkouts "$dir" "$SCRATCH/co"
  LAST_STATUS=0
  "$HERE/move_proof_shapes.sh" --base "$SCRATCH/co/base" --head "$SCRATCH/co/head" --top p "${move[@]}" --gate gate \
    --work "$SCRATCH" "${table[@]}" "${control[@]}" "$@" > "$SCRATCH/driver.out" 2>&1 || LAST_STATUS=$?
}

driver_arm() {  # <arm name> <wanted status> <text that must appear> [text that must not appear]
  if [ "$LAST_STATUS" = "$2" ] && grep -qF -- "$3" "$SCRATCH/driver.out" \
      && { [ -z "${4:-}" ] || ! grep -qF -- "$4" "$SCRATCH/driver.out"; }; then
    arm "$1" 0
  else
    arm "$1" 1 "exit $LAST_STATUS, wanted $2 with '$3'$( [ -z "${4:-}" ] || echo " and without '$4'"): $(tail -n 1 "$SCRATCH/driver.out")"
  fi
}

# The rows as the driver itself reads them (--list-rows), so a row the driver would drop cannot agree here.
table_matches_builder() {  # every configs/*.yaml in both placements, with the builder's own parameters
  "$HERE/move_proof_shapes.sh" --list-rows > "$SCRATCH/rows.lst" || return 1
  python3 -B - "$REPO" "$SCRATCH/rows.lst" <<'PY'
import sys
from pathlib import Path
repo, listing = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(repo / "sw/builder"))
import endstation_builder as eb
rows = [line.split() for line in listing.read_text().splitlines()]
have = {row[0]: (row[1], sorted(row[3:])) for row in rows}
want = {}
for path in sorted((repo / "configs").glob("*.yaml")):
    for placement, tag in (("split", "split"), ("all-fabric", "fabric")):
        cfg = eb.with_placement(eb.load_config(str(path)), placement)
        params = sorted(f"{k}={v}" for k, v in eb.datapath_params(cfg).items())
        want[f"{cfg['name'].removeprefix('endstation_')}-{tag}"] = (cfg["name"], params)
want["gate-fabric"] = ("-", [])
want["gate-split"] = ("-", ["CTRL_SPLIT_P=1"])
problems = [f"{name}: table {have.get(name)} builder {want.get(name)}" for name in sorted(set(have) | set(want))
            if have.get(name) != want.get(name)]
if len(rows) != len(want):
    problems.append(f"the driver reads {len(rows)} rows; the builder states {len(want)} shapes")
names = [row[0] for row in rows]
if any("8x8" not in name for name in names[names.index(next(n for n in names if "8x8" in n)):]):
    problems.append("a row follows an 8x8 row")
print("\n".join(problems) or "table agrees with the builder")
sys.exit(1 if problems else 0)
PY
}

table_arms() {  # the driver's own rules on its tables
  run_driver shapes table.proven
  driver_arm "every row proven, the control with the first" 0 "ALL ROWS PROVEN: 2 of 2"
  run_driver shapes table.mismatch
  driver_arm "a row no build makes stops the run, and later rows do not run" 2 "shape-bad" "== row 3"
  run_driver shapes table.nolf
  driver_arm "a last row without a newline still runs" 0 "ALL ROWS PROVEN: 2 of 2"
  run_driver shapes table.duplicate
  driver_arm "a row name twice refuses the table before any row runs" 2 "appears twice" "== row 1"
  run_driver shapes table.malformed
  driver_arm "a row without its timeout refuses the table" 2 "a row is a name, a header and a timeout"
  run_driver shapes table.record
  driver_arm "a row with the record's own header is proven" 0 "ALL ROWS PROVEN: 1 of 1"
  run_driver shapes_record table.record
  driver_arm "a changed record is refused on the record's own header" 2 "record: the head's record has other include directories"
  run_driver shapes_record table.proven
  driver_arm "a changed record is refused whatever header the row puts in" 2 "record: the head's record has other include directories"
  run_driver shapes table.proven --mutant ""
  driver_arm "no control, no verdict" 2 "needs the author's control"
  run_driver shapes table.proven --param N_P=8
  driver_arm "parameters come from the table only" 2 "comes from the shape table"
  run_driver shapes table.proven --timeout 9
  driver_arm "timeouts come from the table only" 2 "comes from the shape table"
  run_driver shapes table.proven --shape shape-one
  driver_arm "the shape's name comes from the table only" 2 "comes from the shape table"
  TMPDIR="$SCRATCH/nonexistent" run_driver shapes table.proven
  driver_arm "a failure of the driver itself is a tool failure, never a row's status" 3 "TOOL FAILURE: line"
  run_driver same_comment '' --table "$FIXTURES/shapes/table.record"
  driver_arm "a change that keeps the design needs no control: every row proven" 0 "ALL ROWS PROVEN: 1 of 1"
}

block_arms() {  # a table of which one row has no child, named by the caller, then not named or wrongly
  local there=(--instance g_here.u_c --no-child-in shape-there)
  run_driver block_shapes table.blocks "${there[@]}"
  driver_arm "a row named without the child, then one with it: both proven" 0 \
    "ALL ROWS PROVEN: 2 of 2, 1 of them without the child, as named"
  driver_arm "the named row's result says it is a kept design" 0 "s)  a kept design, no g_here.u_c in this shape"
  driver_arm "the other row's result says it is a move" 0 "s)  a move, g_here.u_c of c in the top"
  driver_arm "the control waits for the row that has the child" 0 "control: the solver refuses the mutant"
  run_driver block_shapes table.blocks --instance g_here.u_c
  driver_arm "the same table with no row named stops at the row without the child" 2 "it adds: none" "== row 2"
  run_driver block_shapes table.blocks "${there[@]}" --no-child-in shape-here
  driver_arm "every row named refuses the run: no row would prove the child" 2 "names every row" "== row 1"
  run_driver block_shapes table.blocks --instance g_here.u_c --no-child-in shape-here
  driver_arm "the wrong row named stops at the row without the child" 2 "it adds: none" "== row 2"
  run_driver block_shapes table.reversed --instance g_here.u_c --no-child-in shape-here
  driver_arm "a named row that has the child is refused" 2 "it adds: c\$p.g_here.u_c" "== row 2"
  run_driver block_shapes table.blocks "${there[@]}" --no-child-in shape-ther
  driver_arm "a named row the table lacks refuses the run" 2 "the table has no such row" "== row 1"
  run_driver block_shapes table.blocks "${there[@]}" --no-child-in "shape-there shape-here"
  driver_arm "two rows named in one word refuse the run" 2 "the table has no such row" "== row 1"
  run_driver block_shapes table.blocks "${there[@]}" --expect-child no
  driver_arm "the statement for every row at once is refused" 2 "name the rows without the child with --no-child-in" "== row 1"
}

shape_arms() {  # a map with a row for one of the table's two shapes, then rows that name none or the wrong one
  local dir="$FIXTURES/shapes_driver"
  run_driver shapes_driver table.shapes
  driver_arm "one map serves both shapes, a row of it for one of them" 0 "ALL ROWS PROVEN: 2 of 2"
  run_driver shapes_driver table.shapes --map "$dir/map.index_last"
  driver_arm "and so it does with the row of the indexed name after its neighbour's" 0 "ALL ROWS PROVEN: 2 of 2"
  run_driver shapes_driver table.shapes --map "$dir/map.unused"
  driver_arm "a map row that names a shape the table lacks refuses the run" 2 "is named shape-mroe" "== row 1"
  run_driver shapes_driver table.shapes --map "$dir/map.unused_first"
  driver_arm "and so does one that comes first in its list" 2 "is named shape-mroe" "== row 1"
  run_driver shapes_driver table.shapes --map "$dir/map.cut_short"
  driver_arm "the start of a shape's name is not its name" 2 "is named shape-mo" "== row 1"
  run_driver shapes_driver table.shapes --no-child-in shape-more
  driver_arm "a map row only for shapes without the child refuses the run" 2 "is named *-more" "== row 1"
  run_driver shapes_driver table.shapes --map "$dir/map.swapped"
  driver_arm "a map row that names the other shape stops the run" 2 "map, head" "ALL ROWS PROVEN"
}

driver_arms() {
  echo "== the driver and its tables"
  table_arms
  block_arms
  shape_arms
  # Every case runs every row: these two differ only in a later row, and a one-row run proves them.
  run_driver cfg_only8 table.proven
  driver_arm "cfg_only8 through its table: NOT PROVEN in the eight row" 1 "== row 2, shape-eight" "ALL ROWS PROVEN"
  run_driver row12 ''
  driver_arm "row12 through the shape table: NOT PROVEN in the ax7101_8x8-fabric row" 1 \
    "== row 12, ax7101_8x8-fabric" "ALL ROWS PROVEN"
  if table_matches_builder > "$SCRATCH/table.out" 2>&1; then
    arm "the shape table is the builder's statement of every configuration, 8x8 last" 0
  else
    arm "the shape table is the builder's statement of every configuration, 8x8 last" 1 "$(head -n 3 "$SCRATCH/table.out" | tr '\n' ' ')"
  fi
}

# ---- heavy: the P1 move on a snapshot of this checkout ----------------------------------------------

P1_CHILD="hdl/milan/query/KL_ctr_change_arb.sv"
P1_MAP="$HERE/proof_fixtures/move_p1/p1.map"
P1_STALE="P1 can no longer be undone or faulted in this checkout; refresh the P1 lines of $0"

snapshot() {  # <checkout> <destination>: its tracked and new files, each initialised submodule nested, committed
  local source="$1" destination="$2" module
  mkdir -p "$destination"
  (cd "$source" && git ls-files -s | awk '$1 == 160000 { print $4 }') > "$destination.links"
  (cd "$source" && git ls-files -z --cached --others --exclude-standard | grep -zvxF -f "$destination.links" \
    | while IFS= read -r -d '' path; do if [ -e "$path" ] || [ -L "$path" ]; then printf '%s\0' "$path"; fi; done \
    | tar --null -T - -cf -) | tar -C "$destination" -xf -
  while IFS= read -r module; do
    if [ -e "$source/$module/.git" ]; then snapshot "$source/$module" "$destination/$module"; fi
  done < "$destination.links"
  rm -f "$destination.links"
  "${GIT[@]}" init -q "$destination"
  "${GIT[@]}" -C "$destination" -c advice.addEmbeddedRepo=false add -A
  "${GIT[@]}" -C "$destination" commit -q -m snapshot
}

# The tree holds P1 already, so the base is the tree with the move undone: the child's lines, which are the
# moved lines as they were, stand again where the instance is, and the child's file and its record entry go.
p1_base() {  # <destination>: a snapshot of this checkout, and on top of it a commit that undoes P1
  local parent="$1/hdl/milan/milan_datapath.sv" gate="$1/syn/yosys/run.sh"
  snapshot "$REPO" "$1"
  sed -n '/^  localparam int unsigned PP_CTR_EVT_N_C /,/^endmodule$/{/^endmodule$/!p}' "$1/$P1_CHILD" > "$1.lines"
  sed -i -e "/^  KL_ctr_change_arb #($/,/^    );$/{/^    );$/r $1.lines" -e 'd}' "$parent"
  sed -i "s# \$R/$P1_CHILD##" "$gate"
  rm -f "$1/$P1_CHILD"
  # The parent's comments may name the child, so only its instance and the gate's file entry count as left over.
  if grep -qE '^ *KL_ctr_change_arb( |$)' "$parent" || grep -qF "$P1_CHILD" "$gate"; then return 1; fi
  if ! grep -q '^  end : pp_ctr_event_queue$' "$parent"; then return 1; fi
  commit_all "$1" "P1 undone"
}

p1_head() {  # <base> <head> [sed expression for the moved datapath]: the base with the tree's P1 files back
  local parent="$2/hdl/milan/milan_datapath.sv"
  rm -rf "$2"
  cp -a "$1" "$2"
  "${GIT[@]}" -C "$2" checkout -q HEAD~1 -- hdl/milan syn/yosys/run.sh
  if [ -n "${3:-}" ]; then
    sed -i "$3" "$parent"
    if git -C "$2" diff --quiet -- hdl/milan; then return 1; fi
  fi
  commit_all "$2" "P1"
}

p1_mutant() {  # <file>: the control, the child with the pointer moved two past a served input
  sed "s/<= PP_CTR_RR_W_C'(32'(pp_ctr_evt_index_w) + 1);/<= PP_CTR_RR_W_C'(32'(pp_ctr_evt_index_w) + 2);/" \
    "$REPO/$P1_CHILD" > "$1"
}

p1_arm() {  # <arm name> <wanted status> <wanted text> <fault or ''> [move_proof.sh options...]: the gate-fabric row
  local name="$1" want_status="$2" want_text="$3" fault="$4" head="$SCRATCH/p1/head"
  shift 4
  if ! p1_head "$SCRATCH/p1/base" "$head" "$fault"; then
    arm "$name" 1 "$P1_STALE"
    return
  fi
  LAST_STATUS=0
  "$TOOL" --base "$SCRATCH/p1/base" --head "$head" --top milan_datapath --child KL_ctr_change_arb --instance u_ctr_arb \
    --map "$P1_MAP" --timeout 1200 --work "$SCRATCH" "$@" > "$SCRATCH/p1.out" 2>&1 || LAST_STATUS=$?
  cp "$SCRATCH/p1.out" "$SCRATCH/p1.$(echo "$name" | tr -c 'A-Za-z0-9' '_').out"
  answered "$name" "$want_status" "$want_text" "$SCRATCH/p1.out"
}

heavy_p1() {
  local instance='/^    ) u_ctr_arb ($/,/^    );$/'
  echo "== heavy: P1 on a snapshot of this checkout, gate-fabric (minutes per arm)"
  if ! p1_base "$SCRATCH/p1/base"; then
    arm "the P1 base" 1 "$P1_STALE"
    return
  fi
  p1_mutant "$SCRATCH/p1/mutant.sv"
  p1_arm "P1 with its control" 0 "control: the solver refuses the mutant" '' --mutant "$SCRATCH/p1/mutant.sv"
  p1_arm "P1 with the child on clk_audio_i" 1 "NOT PROVEN:" \
    "$instance"'s/(axis_clk),$/(clk_audio_i),/'
  p1_arm "P1 with two child inputs swapped" 1 "NOT PROVEN:" \
    "$instance"'{s/(ctr_avb_dirty_w)/(swapped)/;s/(ctr_ckd_dirty_w)/(ctr_avb_dirty_w)/;s/(swapped)/(ctr_ckd_dirty_w)/}'
  p1_arm "P1 with a wrong clock into an untouched instance" 1 "NOT PROVEN:" \
    's/^    \.clk_i (clk_audio_i), \.rst_n (axis_resetn), \.adv_i (1'"'"'b1),$/    .clk_i (axis_clk), .rst_n (axis_resetn), .adv_i (1'"'"'b1),/'
  # The inverted input also moves the internal numbers of two other instances. Under canonical names they are
  # the same, so they stay black boxes, one of them with its ROM, and the solver finds the inverted input.
  p1_arm "P1 with an inverted input of an untouched instance: not proven, its renumbered neighbours kept" 1 "NOT PROVEN:" \
    's/^    \.servo_en_i   (mnco_servo_en_w),$/    .servo_en_i   (~mnco_servo_en_w),/'
  : > "$SCRATCH/empty.map"
  p1_arm "P1 with an empty map is not proven" 1 "NOT PROVEN:" '' --map "$SCRATCH/empty.map"
}

# ---- the reviewers' comment cases, through the same proof ------------------------------------------

# Each case changes one file under tb/, which no record reads. A change that keeps the design must only
# change files the row reads, so each is refused, and for that reason.
comment_cases() {
  local dir top path
  echo "== the reviewers' comment cases (scripts/proof_fixtures/comment_cases)"
  for dir in "$HERE"/proof_fixtures/comment_cases/*/; do
    base_commit "${dir}base" "$SCRATCH/cco"
    (cd "$SCRATCH/cco/head" && git apply "${dir}head.patch")
    commit_all "$SCRATCH/cco/head" head
    read -r top _ < "${dir}base/tops"
    path="$(sed -n 's#^+++ b/##p' "${dir}head.patch")"
    LAST_STATUS=0
    "$TOOL" --base "$SCRATCH/cco/base" --head "$SCRATCH/cco/head" --top "$top" --gate gate --work "$SCRATCH" \
      > "$SCRATCH/comment.out" 2>&1 || LAST_STATUS=$?
    answered "comment case $(basename "$dir"): $path, which no row reads, is refused" 2 \
      "inputs: $path changed, but this row does not read it" "$SCRATCH/comment.out"
  done
}

# ---- docs: every command block of the page, as written, on P1 ---------------------------------------

# The blocks run from a head checkout with ../base, ../proof and ../proof-runs beside it, as the page says.
# A block that names --child runs on the P1 move, with the map and the mutant in ../proof; another that
# runs a proof, on a comment changed in the base; any other on the P1 head. No plugin is set: the build
# block puts one where the tools stage looks, in a fresh cache.
docs_layout() {  # <dir>: move/ and comment/, each base, head and proof
  p1_base "$1/move/base" && p1_head "$1/move/base" "$1/move/head" || return 1
  mkdir -p "$1/move/proof" "$1/comment"
  cp "$P1_MAP" "$1/move/proof/p1.map"
  p1_mutant "$1/move/proof/p1_mutant.sv"
  ln -s ../move/base "$1/comment/base"
  cp -a "$1/move/base" "$1/comment/head"
  sed -i '0,/^\/\/ /s//\/\/ (a comment the docs test rewords) /' "$1/comment/head/hdl/milan/milan_datapath.sv"
  commit_all "$1/comment/head" "a comment"
}

page_blocks() {  # <dir>: block.1, block.2, ... the page's sh blocks in order
  awk -v dir="$1" '/^```sh$/ { n++; inside = 1; next } /^```$/ { inside = 0 } inside { print > (dir "/block." n) }' \
    "$REPO/docs/testing/MOVE_PROOF.md"
}

docs_blocks() {
  local dir="$SCRATCH/docs" block where name
  echo "== docs: the page's command blocks, as written (hours: the verdict block runs every row)"
  mkdir -p "$dir"
  if ! docs_layout "$dir"; then
    arm "the P1 layout of the page" 1 "$P1_STALE"
    return
  fi
  page_blocks "$dir"
  for block in "$dir"/block.*; do
    where="$dir/move/head"
    if ! grep -q -- '--child' "$block" && grep -qE 'move_proof(_shapes)?\.sh' "$block"; then where="$dir/comment/head"; fi
    name="page block ${block##*.}, $(head -n 1 "$block" | cut -c1-70), runs as written in ${where#"$dir"/}"
    LAST_STATUS=0
    (cd "$where" && env -u SV_ELAB_PLUGIN XDG_CACHE_HOME="$dir/cache" bash -eo pipefail "$block") \
      > "$block.out" 2>&1 || LAST_STATUS=$?
    answered "$name" 0 "" "$block.out"
  done
}

main() {
  local mode="${1:-light}"
  case "$mode" in
    light|--heavy|--docs) ;;
    *) echo "usage: $0 [--heavy | --docs]" >&2; exit 2 ;;
  esac
  SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/move_proof_selftest.XXXXXX")"
  SHIMS="$SCRATCH/shims"
  mkdir -p "$SHIMS"
  trap 'rm -rf "$SCRATCH"' EXIT
  if [ "$mode" = --docs ]; then
    docs_blocks
  else
    small_fixtures
    planted_netlists
    canonical_arms
    planted_faults
    tool_mutants
    driver_arms
    comment_cases
  fi
  if [ "$mode" = --heavy ]; then heavy_p1; fi
  echo "move_proof self-test: $PASSED/$((PASSED + FAILED)) arms passed"
  [ "$FAILED" = 0 ]
}

main "$@"
