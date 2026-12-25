#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# move_proof_selftest.sh - the arms that show scripts/move_proof.sh, scripts/move_proof_shapes.sh and
# scripts/comment_proof.sh refuse what they must. docs/testing/MOVE_PROOF.md lists what each arm plants.
#
#   TMPDIR=/a/disk scripts/move_proof_selftest.sh            # fixtures, tool faults and mutants, tables, comments
#   TMPDIR=/a/disk scripts/move_proof_selftest.sh --heavy    # and the P1 move on this checkout's datapath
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
COMMENT_TOOL="$HERE/comment_proof.sh"
GIT=(git -c user.name=selftest -c user.email=selftest@example.invalid -c gc.auto=0 -c maintenance.auto=false)
PASSED=0
FAILED=0
VERDICT_RE='^(control: )?(PROVEN|NOT PROVEN|REFUSED|TOOL FAILURE|SAME|DIFFERS)'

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

base_commit() {  # <tree> <destination>: destination/base, the tree committed with the fixture gate as a file
  rm -rf "$2"
  mkdir -p "$2/base"
  cp -r "$1/." "$2/base/"
  rm -f "$2/base/gate"
  cp "$FIXTURES/gate.sh" "$2/base/gate"
  "${GIT[@]}" init -q "$2/base"
  commit_all "$2/base" base
  cp -a "$2/base" "$2/head"
}

move_checkouts() {  # <case dir> <destination>: the case's two trees as base and head; the mutant stays outside
  base_commit "$1/base" "$2"
  (cd "$2/head" && git ls-files -z | grep -zvx gate | xargs -0 -r rm -f)
  (cd "$1/head" && tar --exclude=./mutant --exclude=./gate -cf - .) | tar -C "$2/head" -xf -
  # A head that changes the gate, as a move may, holds its own; every other links to the fixture gate.
  if [ ! -L "$1/head/gate" ]; then cp "$1/head/gate" "$2/head/gate"; fi
  commit_all "$2/head" head
}

expect_field() {  # <case dir> <field>: one field of the case's expect file
  sed -n "s/^$2 //p" "$1/expect"
}

run_fixture() {  # <case dir> [extra tool arguments...]: the tool's output in last.out, its status in LAST_STATUS
  local dir="$1" extra=()
  shift
  read -r -a extra <<< "$(expect_field "$dir" args)"
  if [ -f "$dir/head/mutant/c.sv" ]; then extra+=(--mutant "$dir/head/mutant/c.sv"); fi
  move_checkouts "$dir" "$SCRATCH/co"
  LAST_STATUS=0
  "$TOOL" --base "$SCRATCH/co/base" --head "$SCRATCH/co/head" --top p --child c --instance u_c --map "$dir/map" \
    --gate gate --work "$SCRATCH" "${extra[@]}" "$@" > "$SCRATCH/last.out" 2>&1 || LAST_STATUS=$?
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

small_fixtures() {
  local dir
  echo "== small fixtures (scripts/proof_fixtures/move)"
  fixtures_regenerate
  for dir in "$FIXTURES"/*/; do
    check_fixture "${dir%/}" "$(basename "$dir"): $(sed -n '1s/^# //p' "$dir/expect")"
  done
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
  cp -r "$HERE/move_proof.sh" "$HERE/comment_proof.sh" "$HERE/move_proof" "$1/scripts/"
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

planted_faults() {
  local real_yosys first second
  real_yosys="$(command -v yosys)"
  echo "== planted tool faults"
  pin_faults
  shim yosys "case \"\$*\" in *solve.ys*) kill -9 \$\$ ;; esac; exec $real_yosys \"\$@\""
  with_shims "a solver killed mid-run is a tool failure, never a pass" 3 "solve: proof: the solver failed"
  shim yosys "case \"\$*\" in *'select -assert-none t:\$equiv'*) kill -9 \$\$ ;; esac; exec $real_yosys \"\$@\""
  with_shims "a verdict process killed before it reads the residue is a tool failure" 3 "verdict: proof"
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
  tool_mutant "without the print and check line sim_print is PROVEN" move_proof/checks.ys '/t:\$print/d' sim_print 0
  tool_mutant "without check -assert h3b is PROVEN" move_proof/preconditions.ys '/^check -assert$/d' h3b 0
  tool_mutant "without the init line h7_reg is PROVEN" move_proof/preconditions.ys '/a:init %i$/d' h7_reg 0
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

solver_mutants() {  # the solver's options, the map's clean-up and the reverse direction
  tool_mutant "without -undef h2 is PROVEN" move_proof/solve.ys 's/^equiv_simple -undef /equiv_simple /' h2 0
  tool_mutant "with equiv_induct added h1b is PROVEN" move_proof/solve.ys \
    's/^equiv_simple -undef -ignore-unknown-cells$/&\nequiv_induct/' h1b 0
  tool_mutant "without opt_clean after the hide line h1bok is not proven" move_proof.sh \
    's/w:\$INSTANCE\.\*; opt_clean;/w:$INSTANCE.*;/' h1bok 1
  tool_mutant "without setting MEMID a correct memory move is refused" move_proof.sh \
    's/setparam -set MEMID "\\\\%s" t:\$mem_v2 c:%s %%i/# %s %s/' memory 2
  tool_mutant "without the reverse verdict an x reset turned into 0 is PROVEN" move_proof.sh \
    '/^  verdict reverse "reverse: "$/d' x_reset 0
}

source_mutants() {  # identity, the records, the lint, the text rule and the map
  tool_mutant "identity from the instance's own module only: a difference two levels down is PROVEN" move_proof.sh \
    's#hierarchy -top %s\\nopt_clean\\nwrite_rtlil -sort instance/%s.il#cd %s\\nwrite_rtlil -sort -selected instance/%s.il\\ncd ..#' \
    identity_deep 0
  tool_mutant "without the new-instance rule an added output-less monitor is PROVEN" move_proof.sh \
    '/^  check_new_instances "\$1"$/d' h5 0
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
}

tool_mutants() {
  echo "== tool mutants (each rule removed; its counterexample must then get through)"
  netlist_mutants
  solver_mutants
  source_mutants
}

# ---- the driver and its tables -----------------------------------------------------------------------

run_driver() {  # <case> <table or ''> [options...]: the driver on a fixture; its status in LAST_STATUS
  local dir="$FIXTURES/$1" table=()
  [ -z "$2" ] || table=(--table "$dir/$2")
  shift 2
  move_checkouts "$dir" "$SCRATCH/co"
  LAST_STATUS=0
  "$HERE/move_proof_shapes.sh" --base "$SCRATCH/co/base" --head "$SCRATCH/co/head" --top p --child c --instance u_c \
    --map "$dir/map" --gate gate --work "$SCRATCH" "${table[@]}" --mutant "$dir/head/mutant/c.sv" "$@" \
    > "$SCRATCH/driver.out" 2>&1 || LAST_STATUS=$?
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
  TMPDIR="$SCRATCH/nonexistent" run_driver shapes table.proven
  driver_arm "a failure of the driver itself is a tool failure, never a row's status" 3 "TOOL FAILURE: line"
}

driver_arms() {
  echo "== the driver and its tables"
  table_arms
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

P1="$HERE/proof_fixtures/move_p1"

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

p1_head() {  # <head> [sed expression for the moved datapath]: the base snapshot with P1 applied and committed
  local head="$1" fault="${2:-}"
  rm -rf "$head"
  cp -a "$SCRATCH/p1/base" "$head"
  patch -s --no-backup-if-mismatch -d "$head" -p1 < "$P1/datapath.patch" || return 1
  cp "$P1/KL_ctr_change_arb.sv" "$head/hdl/milan/"
  sed -i 's#\$R/hdl/milan/milan_datapath\.sv"#$R/hdl/milan/KL_ctr_change_arb.sv $R/hdl/milan/milan_datapath.sv"#' \
    "$head/syn/yosys/run.sh"
  [ "$(grep -c 'KL_ctr_change_arb' "$head/syn/yosys/run.sh")" = 1 ] || return 1
  if [ -n "$fault" ]; then
    cp "$head/hdl/milan/milan_datapath.sv" "$SCRATCH/p1_before_fault.sv"
    sed -i "$fault" "$head/hdl/milan/milan_datapath.sv"
    ! cmp -s "$SCRATCH/p1_before_fault.sv" "$head/hdl/milan/milan_datapath.sv" || return 1
  fi
  commit_all "$head" "P1"
}

p1_arm() {  # <arm name> <wanted status> <wanted text> <fault or ''> [move_proof.sh options...]: the gate-fabric row
  local name="$1" want_status="$2" want_text="$3" fault="$4" head="$SCRATCH/p1/head"
  shift 4
  if ! p1_head "$head" "$fault"; then
    arm "$name" 1 "the P1 fixture no longer applies to this checkout; refresh $P1"
    return
  fi
  LAST_STATUS=0
  "$TOOL" --base "$SCRATCH/p1/base" --head "$head" --top milan_datapath --child KL_ctr_change_arb --instance u_ctr_arb \
    --map "$P1/p1.map" --timeout 1200 --work "$SCRATCH" "$@" > "$SCRATCH/p1.out" 2>&1 || LAST_STATUS=$?
  cp "$SCRATCH/p1.out" "$SCRATCH/p1.$(echo "$name" | tr -c 'A-Za-z0-9' '_').out"
  answered "$name" "$want_status" "$want_text" "$SCRATCH/p1.out"
}

heavy_p1() {
  local swap='s/\.ctr_avb_dirty_w(ctr_avb_dirty_w), \.ctr_ckd_dirty_w(ctr_ckd_dirty_w)/'
  swap+='.ctr_avb_dirty_w(ctr_ckd_dirty_w), .ctr_ckd_dirty_w(ctr_avb_dirty_w)/'
  echo "== heavy: P1 on a snapshot of this checkout, gate-fabric (minutes per arm)"
  snapshot "$REPO" "$SCRATCH/p1/base"
  p1_arm "P1 with its control" 0 "control: the solver refuses the mutant" '' --mutant "$P1/mutant.sv"
  p1_arm "P1 with the child on clk_audio_i" 1 "NOT PROVEN:" \
    's/\.axis_clk(axis_clk), \.axis_resetn(axis_resetn),$/.axis_clk(clk_audio_i), .axis_resetn(axis_resetn),/'
  p1_arm "P1 with two child inputs swapped" 1 "NOT PROVEN:" "$swap"
  p1_arm "P1 with a wrong clock into an untouched instance" 1 "NOT PROVEN:" \
    's/^    \.clk_i (clk_audio_i), \.rst_n (axis_resetn), \.adv_i (1'"'"'b1),$/    .clk_i (axis_clk), .rst_n (axis_resetn), .adv_i (1'"'"'b1),/'
  # The inverted input renumbers private names in other instances, which then fail identity and are flattened:
  # a ROM among them is refused by the netlist checks. Either way the fault is not proven.
  p1_arm "P1 with an inverted input of an untouched instance is not proven, or refused" "1|2" "" \
    's/^    \.servo_en_i   (mnco_servo_en_w),$/    .servo_en_i   (~mnco_servo_en_w),/'
  : > "$SCRATCH/empty.map"
  p1_arm "P1 with an empty map is not proven" 1 "NOT PROVEN:" '' --map "$SCRATCH/empty.map"
}

# ---- comment_proof.sh -------------------------------------------------------------------------------

run_comment_proof() {  # <base tree> <edit in the head> [uncommitted]: its output in comment.out, LAST_STATUS
  base_commit "$1" "$SCRATCH/cco"
  (cd "$SCRATCH/cco/head" && eval "$2")
  if [ "${3:-}" != uncommitted ]; then commit_all "$SCRATCH/cco/head" head; fi
  LAST_STATUS=0
  "$COMMENT_TOOL" --base "$SCRATCH/cco/base" --head "$SCRATCH/cco/head" --gate gate --work "$SCRATCH" \
    > "$SCRATCH/comment.out" 2>&1 || LAST_STATUS=$?
}

comment_run() {  # <arm name> <wanted status> <wanted text> <base tree> <edit in the head> [uncommitted]
  run_comment_proof "$4" "$5" "${6:-}"
  answered "$1" "$2" "$3" "$SCRATCH/comment.out"
}

comment_arm() {  # <arm name> <wanted status> <wanted text> <edit in the head> [uncommitted]: on the comment fixture
  local name="$1" want_status="$2" want_text="$3"
  shift 3
  comment_run "$name" "$want_status" "$want_text" "$HERE/proof_fixtures/comment" "$@"
}

comment_mutant() {  # <file under scripts/> <sed expression> <arm name> <wanted status> <wanted text> <edit>
  local copy="$SCRATCH/ctool" file="$1" expression="$2"
  shift 2
  tool_copy "$copy"
  sed -i "$expression" "$copy/scripts/$file"
  if cmp -s "$copy/scripts/$file" "$HERE/$file"; then
    arm "$1" 1 "the mutation '$expression' does not apply to $file"
    return
  fi
  COMMENT_TOOL="$copy/scripts/comment_proof.sh" comment_arm "$@"
}

INVERT_CHECK="sed -i 's/r == 4.d15/r != 4\\x27d15/' rtl/p.sv"
CODE_CHARACTER="sed -i \"s/a + 4'd1/a - 4'd1/\" rtl/p.sv"
MACRO_BODY="sed -i \"s/4'd9/4'd8/\" rtl/defs.svh"
TRACE_CODE="sed -i \"s/a + 4'd1/a + 4'd2/\" rtl/t.sv"
BENCH_CODE="sed -i 's/\"bench\"/\"bench!\"/' tb/bench.sv"
TRANSLATE_OFF="sed -i 's|// the last plain comment|// synopsys translate_off|' rtl/p.sv"
TRANSLATE_PAIR="sed -i 's|// the last plain comment|// synopsys translate_off\\n&\\n// synopsys translate_on|' rtl/p.sv"
# view 2's two comparisons made true, so the views still run and list what they read
VIEW2_COMPARES='s/^    cmp -s "\$WORK\/base\/\$1\/\$set\.[a-z]*" "\$WORK\/head\/\$1\/\$set\.[a-z]*" \\$/    true \\/'

comment_arms() {
  echo "== comment_proof.sh"
  comment_arm "a reworded comment is the same" 0 "SAME:" "sed -i 's/may reword/may well reword/' rtl/p.sv"
  comment_arm "removed comment lines are the same" 0 "SAME:" "sed -i '/a plain comment that/d; /a block comment/d' rtl/p.sv"
  comment_arm "a comment in a header a top includes is the same" 0 "SAME:" "sed -i 's/a bench that/any bench that/' rtl/defs.svh"
  comment_arm "a mode change alone is the same" 0 "SAME:" "chmod +x rtl/p.sv"
  comment_arm "an inverted simulation-only check differs in the benches' set" 1 \
    "view 2: p preprocesses differently with the bench defines" "$INVERT_CHECK"
  comment_arm "a code character differs" 1 "DIFFERS:" "$CODE_CHARACTER"
  comment_arm "a changed macro no top expands leaves other macros defined" 1 "leaves other macros defined" "$MACRO_BODY"
  comment_arm "a comment above a line-number macro moves the number" 1 "DIFFERS:" "sed -i '2i // one more line' rtl/l.sv"
  comment_arm "a simulator pragma removed differs" 1 "view 2" "sed -i '/verilator lint_off WIDTH/d' rtl/p.sv"
  comment_arm "a pragma swallowed by a widened block comment differs" 1 "view 2" \
    "sed -i 's|/\* a block comment \*/|/* a block comment|; s|// a plain comment after the lint line|*/ // a plain comment after the lint line|' rtl/p.sv"
  comment_arm "code under a macro no known build sets is refused" 2 "tests a macro no known build sets" "$TRACE_CODE"
  comment_arm "a comment in a file no known build reads is refused" 2 "no known build reads tb/bench.sv" \
    "sed -i 's/no gate top/not one gate top/' tb/bench.sv"
  comment_arm "a vendor pragma is refused" 2 "holds 'translate_'" "$TRANSLATE_OFF"
  comment_arm "a backslash is refused" 2 "holds '\\'" "sed -i 's|// the last plain comment|// the last plain comment \\\\\\\\|' rtl/p.sv"
  comment_arm "an open block comment at the end of a top is refused" 2 "view 2: p does not preprocess" "printf '/* open\n' >> rtl/p.sv"
  comment_change_arms
  comment_mutants
  comment_cases
}

comment_change_arms() {  # what git says changed must be a modified HDL file of a clean, committed head
  comment_arm "a file that is not HDL is refused" 2 "not a SystemVerilog" "echo more >> README.md"
  comment_arm "a rename is refused" 2 "may only modify files" "git mv tb/bench.sv tb/bench2.sv"
  comment_arm "an added file is refused" 2 "may only modify files" "echo '// new' > tb/new.sv"
  comment_arm "a deleted file is refused" 2 "may only modify files" "git rm -q tb/bench.sv"
  comment_arm "a submodule entry is refused" 2 "may only modify files" \
    "git update-index --add --cacheinfo 160000,$(printf '%040d' 1),sub && mkdir sub"
  comment_arm "an uncommitted change is refused" 2 "not committed" "echo '// late' >> rtl/p.sv" uncommitted
}

comment_mutants() {  # each rule of the comment proof, removed, lets its counterexample through
  comment_mutant comment_proof.sh 's/^  for set in record bench; do$/  for set in record; do/' \
    "without the benches' set the inverted simulation-only check reads SAME" 0 "SAME:" "$INVERT_CHECK"
  comment_mutant comment_proof.sh "$VIEW2_COMPARES" \
    "without view 2's comparisons the inverted simulation-only check reads SAME" 0 "SAME:" "$INVERT_CHECK"
  comment_mutant comment_proof.sh '/cmp -s "\$WORK\/base\/\$1\/\$set.defines"/,+1d' \
    "without the macro table a changed macro no top expands reads SAME" 0 "SAME:" "$MACRO_BODY"
  comment_mutant comment_proof.sh '/^  check_changed_files$/d' \
    "without the macro rule code under an unset macro reads SAME" 0 "SAME:" "$TRACE_CODE"
  comment_mutant comment_proof.sh '/^  refuse_unread_files$/d' \
    "without the known-build rule a bench code change reads SAME" 0 "SAME:" "$BENCH_CODE"
  comment_mutant comment_proof.sh '/^  refuse_vendor_strings$/d' \
    "without the text rule a translate pair around a comment reads SAME" 0 "SAME:" "$TRANSLATE_PAIR"
}

comment_cases() {  # the reviewers' comment cases: each changes code a known build may read, or a bench file
  local dir
  for dir in "$HERE"/proof_fixtures/comment_cases/*/; do
    comment_run "comment case $(basename "$dir") differs or is refused" "1|2" "" "${dir}base" \
      "git apply '${dir}head.patch'"
  done
}

main() {
  local heavy=0
  case "${1:-}" in
    --heavy) heavy=1 ;;
    '') ;;
    *) echo "usage: $0 [--heavy]" >&2; exit 2 ;;
  esac
  SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/move_proof_selftest.XXXXXX")"
  SHIMS="$SCRATCH/shims"
  mkdir -p "$SHIMS"
  trap 'rm -rf "$SCRATCH"' EXIT
  small_fixtures
  planted_faults
  tool_mutants
  driver_arms
  comment_arms
  if [ "$heavy" = 1 ]; then heavy_p1; fi
  echo "move_proof self-test: $PASSED/$((PASSED + FAILED)) arms passed"
  [ "$FAILED" = 0 ]
}

main "$@"
