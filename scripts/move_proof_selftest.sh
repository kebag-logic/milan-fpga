#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# move_proof_selftest.sh - the arms that show scripts/move_proof.sh, scripts/move_proof_shapes.sh and
# scripts/comment_proof.sh refuse what they must. docs/testing/MOVE_PROOF.md lists what each arm plants.
#
#   TMPDIR=/a/disk scripts/move_proof_selftest.sh            # the small fixtures, tool faults, shape table
#   TMPDIR=/a/disk scripts/move_proof_selftest.sh --heavy    # and the P1 move on the real datapath
#
# The scratch directory is made under $TMPDIR (default /tmp); --heavy copies the whole checkout there,
# several gigabytes, so point TMPDIR at a disk when /tmp is memory. One line per arm, then
# `move_proof self-test: N/M arms passed`. Exit 0 when every arm passed.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
REPO="$(dirname "$HERE")"
FIXTURES="$HERE/proof_fixtures/move"
TOOL="$HERE/move_proof.sh"
PASSED=0
FAILED=0

arm() {  # <name> <0 when it passed> [detail]
  if [ "$2" = 0 ]; then
    PASSED=$((PASSED + 1))
    echo "  [ ok ] $1"
  else
    FAILED=$((FAILED + 1))
    echo "  [FAIL] $1${3:+: $3}"
  fi
}

expect_field() {  # <case dir> <field>: one field of the case's expect file
  sed -n "s/^$2 //p" "$1/expect"
}

run_fixture() {  # <case dir> [extra tool arguments...]: the tool's output; its status in LAST_STATUS
  local dir="$1" extra=()
  shift
  read -r -a extra <<< "$(expect_field "$dir" args)"
  if [ -f "$dir/head/mutant/c.sv" ]; then extra+=(--mutant "$dir/head/mutant/c.sv"); fi
  LAST_STATUS=0
  "$TOOL" --base "$dir/base" --head "$dir/head" --top p --child c --instance u_c --map "$dir/map" \
    --gate gate --work "$SCRATCH" "${extra[@]}" "$@" > "$SCRATCH/last.out" 2>&1 || LAST_STATUS=$?
}

check_fixture() {  # <case dir> <arm name> [extra tool arguments...]: status and text as its expect file says
  local dir="$1" name="$2" want_status want_text
  shift 2
  want_status="$(expect_field "$dir" status)"
  want_text="$(expect_field "$dir" says)"
  run_fixture "$dir" "$@"
  if [ "$LAST_STATUS" = "$want_status" ] && grep -qF -- "$want_text" "$SCRATCH/last.out"; then
    arm "$name" 0
  else
    arm "$name" 1 "exit $LAST_STATUS, wanted $want_status and '$want_text'; got: $(grep -E 'PROVEN|REFUSED|FAILURE' "$SCRATCH/last.out" | tail -n 1)"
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

tree_listing() {  # <dir>: every path under it with its type and whether it is executable, gate.sh left out
  (cd "$1" && find . -path ./gate.sh -prune -o \( -printf '%p %y ' -a \( -perm -u+x -printf 'x\n' -o -printf '-\n' \) \) \
    | sort)
}

fixtures_regenerate() {  # the committed cases are exactly what make_move_fixtures.py writes from its modules
  local fresh="$SCRATCH/fixtures"
  local name="the committed fixtures are what scripts/proof_fixtures/make_move_fixtures.py writes"
  rm -rf "$fresh"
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

# ---- planted tool faults: a stand-in on PATH in front of the real tool -------------------------------

shim() {  # <name> <script body>: a stand-in command in the shim directory
  printf '#!/usr/bin/env bash\n%s\n' "$2" > "$SHIMS/$1"
  chmod +x "$SHIMS/$1"
}

with_shims() {  # <arm name> <wanted status> <wanted text> [extra tool arguments...]: run ok with the shims first
  local name="$1" want_status="$2" want_text="$3"
  shift 3
  PATH="$SHIMS:$PATH" run_fixture "$FIXTURES/ok_control" "$@"
  if [ "$LAST_STATUS" = "$want_status" ] && grep -qF -- "$want_text" "$SCRATCH/last.out"; then
    arm "$name" 0
  else
    arm "$name" 1 "exit $LAST_STATUS, wanted $want_status and '$want_text': $(tail -n 1 "$SCRATCH/last.out")"
  fi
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
  if [ "$LAST_STATUS" = 3 ] && grep -qF "stage 0: no $1 on PATH" "$SCRATCH/last.out"; then
    arm "no $1 on PATH is a tool failure that says so (stage 0)" 0
  else
    arm "no $1 on PATH is a tool failure that says so (stage 0)" 1 "exit $LAST_STATUS: $(tail -n 1 "$SCRATCH/last.out")"
  fi
}

two_sv2v_pins() {  # a copy of the tool beside a workflow whose sv2v steps disagree
  local copy="$SCRATCH/pins"
  rm -rf "$copy"
  mkdir -p "$copy/scripts"
  copy_ci_pins "$copy"
  cp -r "$HERE/move_proof.sh" "$HERE/move_proof" "$copy/scripts/"
  sed -i '0,/^ *ver=v/s/ver=v[0-9.]*/ver=v0.0.1/' "$copy/.github/workflows/rtl-fast.yml"
  TOOL="$copy/scripts/move_proof.sh" run_fixture "$FIXTURES/ok"
  if [ "$LAST_STATUS" = 3 ] && grep -qF 'does not pin one sv2v version' "$SCRATCH/last.out"; then
    arm "a workflow that pins two converter versions is a tool failure (stage 0)" 0
  else
    arm "a workflow that pins two converter versions is a tool failure (stage 0)" 1 "exit $LAST_STATUS: $(tail -n 1 "$SCRATCH/last.out")"
  fi
}

planted_faults() {
  local real_yosys first second
  real_yosys="$(command -v yosys)"
  echo "== planted tool faults"
  shim sv2v 'echo "sv2v v0.0.0"'
  with_shims "a converter at another version is refused (stage 0)" 2 "stage 0: sv2v"
  missing_tool yosys
  missing_tool sv2v
  two_sv2v_pins
  shim yosys "case \"\$*\" in *solve.ys*) kill -9 \$\$ ;; esac; exec $real_yosys \"\$@\""
  with_shims "a solver killed mid-run is a tool failure, never a pass" 3 "stage 9"
  shim yosys "case \"\$*\" in *'select -assert-none t:\$equiv'*) kill -9 \$\$ ;; esac; exec $real_yosys \"\$@\""
  with_shims "a verdict process killed before it reads the residue is a tool failure" 3 "stage 10"
  shim yosys "case \"\$*\" in *solve.ys*) sleep 5 ;; esac; exec $real_yosys \"\$@\""
  with_shims "a solver past its timeout is not proven" 1 "did not finish" --timeout 1
  shim yosys "case \"\$*\" in *solve.ys*) trap '' TERM; exec sleep 60 ;; esac; exec $real_yosys \"\$@\""
  with_shims "a solver that ignores the timeout's TERM is killed, and not proven" 1 "and was killed" --timeout 1
  shim yosys "case \"\$PWD \$*\" in */control*solve.ys*) kill -9 \$\$ ;; esac; exec $real_yosys \"\$@\""
  with_shims "a tool failure in the control run is not a refusal by the solver" 2 "stage 11"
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

# ---- tool mutants: each fix line, removed from a copy of the tool, lets its counterexample through --------

copy_ci_pins() {  # <copy root>: the workflow stage 0 reads its tool versions from
  mkdir -p "$1/.github/workflows"
  cp "$REPO/.github/workflows/rtl-fast.yml" "$1/.github/workflows/"
}

tool_mutant() {  # <arm name> <file under scripts/> <sed expression> <case> <status without the line>
  local name="$1" file="$2" expression="$3" case_dir="$FIXTURES/$4" want="$5" copy="$SCRATCH/tool"
  rm -rf "$copy"
  mkdir -p "$copy/scripts"
  copy_ci_pins "$copy"
  cp -r "$HERE/move_proof.sh" "$HERE/move_proof" "$copy/scripts/"
  sed -i "$expression" "$copy/scripts/$file"
  if cmp -s "$copy/scripts/$file" "$HERE/$file"; then
    arm "$name" 1 "the mutation '$expression' does not apply to $file"
    return
  fi
  TOOL="$copy/scripts/move_proof.sh" run_fixture "$case_dir"
  if [ "$LAST_STATUS" = "$want" ]; then
    arm "$name" 0
  else
    arm "$name" 1 "exit $LAST_STATUS without the line, wanted $want: $(tail -n 1 "$SCRATCH/last.out")"
  fi
}

tool_mutants() {
  echo "== tool mutants (each line removed; its counterexample must then get through)"
  tool_mutant "without the keep line h5c is PROVEN" move_proof/preconditions.ys '/^setattr -set keep 1/d' h5c 0
  tool_mutant "without check -assert h3b is PROVEN" move_proof/preconditions.ys '/^check -assert$/d' h3b 0
  tool_mutant "without the init line h7_reg is PROVEN" move_proof/preconditions.ys '/a:init %i$/d' h7_reg 0
  tool_mutant "without -undef h2 is PROVEN" move_proof/solve.ys 's/^equiv_simple -undef /equiv_simple /' h2 0
  tool_mutant "with equiv_induct added h1b is PROVEN" move_proof/solve.ys \
    's/^equiv_simple -undef -ignore-unknown-cells$/&\nequiv_induct/' h1b 0
  tool_mutant "without the pairing assertion h5 is PROVEN" move_proof/pair.ys '/c:\*_gold/d' h5 0
  tool_mutant "without the minimum-count line an empty compare is PROVEN" move_proof/pair.ys \
    '/^select -assert-min 1/d' nothing 0
  tool_mutant "without opt_clean after the hide line h1bok is not proven" move_proof.sh \
    's/w:\$INSTANCE\.\*; opt_clean;/w:$INSTANCE.*;/' h1bok 1
  tool_mutant "MEMID: without setting it a correct memory move is refused" move_proof.sh \
    's/setparam -set MEMID "\\\\%s" t:\$mem_v2 c:%s %%i/# %s %s/' memory 2
  tool_mutant "without the input compare a changed ROM image is PROVEN" move_proof.sh \
    's/^  \[ "\$1" = base \] || compare_inputs "\$1"$/  :/' rom_differs 0
  tool_mutant "without resolving each path, an image read as modules/../rom.hex is PROVEN" move_proof.sh \
    's#^    \[ -n "\$file" \] || continue$#&; case "$file" in modules/*) continue ;; esac#' rom_alias 0
  tool_mutant "without the high-impedance check, a parent releasing its output in reset is PROVEN" move_proof.sh \
    '/^  refuse_high_impedance "\$1"$/d' z_parent 0
  tool_mutant "without the reverse verdict, an x reset turned into 0 is PROVEN" move_proof.sh \
    '/^  verdict reverse "reverse: "$/d' x_reset 0
  tool_mutant "with the header put in before the records are compared, a changed record is PROVEN" move_proof.sh \
    's#^compare_records() {.*#&\n  apply_header "$WORK/base"; apply_header "$WORK/head"#' record_header 0
  tool_mutant "without the line contexts, a line moved out of a conditional is PROVEN" move_proof.sh \
    's#awk -f "\$FIXED_SCRIPTS/line_context.awk" "\$1"#sed "s/^/-\\t/" "$1"#' moved_from_conditional 0
  tool_mutant "without the new-line word rule, new generate code around a moved line is PROVEN" \
    move_proof.sh '/NEW_LINE_WORDS)(.*procedural or generate word/d' new_generate 0
  tool_mutant "without the rules on the parent's new lines, the solver still does not let an assume narrow the proof" \
    move_proof.sh '/^  check_new_lines parent /d' h9 1
  tool_mutant "without the moved-line rules, a moved simulation-only check is PROVEN" move_proof.sh \
    "/^  refuse_outside 'a moved line' /d; /^  check_plain_code 'a moved line' /d" sim_moved 0
  region_input_mutants
  lint_mutants
}

region_input_mutants() {  # the rules on the files the region is read with and on the inputs a build reads
  tool_mutant "without the translate rule, a pragma pair split across untouched files around the child is PROVEN" \
    move_proof.sh '/^    refuse_translate "\$side"$/d' pragma_across 0
  tool_mutant "without the pragma rule, a synthesis comment on the new instance line is PROVEN" move_proof.sh \
    '/^  refuse_pragmas$/d' pragma_comment 0
  tool_mutant "without the header rule, a conditional opened and closed by two headers around the moved lines is PROVEN" \
    move_proof.sh '/^  check_headers$/d' header_spans 0
  tool_mutant "without the name rules, a changed ROM image whose name holds a space is PROVEN" move_proof.sh \
    '/^  \[ -z "\$escaped" \] || fail 2/d; /INPUT_NAME_RE ]] || fail 2/d' rom_space 0
}

lint_mutants() {  # the lint is the refusal whether or not the converter keeps the shape guard
  local real_sv2v
  real_sv2v="$(command -v sv2v)"
  tool_mutant "without the lint, CI's sv2v keeps the guard's \$error and the build stops (never PROVEN)" \
    move_proof.sh '/^  lint_shape /d' shape_mismatch 3
  shim sv2v "set -o pipefail; $real_sv2v \"\$@\" | sed 's/\\\$error(/initial \\\$display(/'"
  PATH="$SHIMS:$PATH" tool_mutant "without the lint, a converter that lowers \$error to a print proves it" \
    move_proof.sh '/^  lint_shape /d' shape_mismatch 0
  rm -f "$SHIMS"/*
}

# ---- the driver and its table ------------------------------------------------------------------------

run_driver() {  # <case> <table> [options...]: the driver on a shapes fixture; its status in LAST_STATUS
  local dir="$FIXTURES/$1" table="$2"
  shift 2
  LAST_STATUS=0
  "$HERE/move_proof_shapes.sh" --base "$dir/base" --head "$dir/head" --top p --child c --instance u_c \
    --map "$dir/map" --gate gate --work "$SCRATCH" --table "$dir/$table" --mutant "$dir/head/mutant/c.sv" "$@" \
    > "$SCRATCH/driver.out" 2>&1 \
    || LAST_STATUS=$?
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

driver_arms() {
  echo "== the driver and its table"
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
  driver_arm "a changed record is refused on the record's own header" 2 "stage 1: the head's record has other include directories"
  run_driver shapes_record table.proven
  driver_arm "a changed record is refused whatever header the row puts in" 2 "stage 1: the head's record has other include directories"
  run_driver shapes table.proven --mutant ""
  driver_arm "no control, no verdict" 2 "needs the author's control"
  run_driver shapes table.proven --param N_P=8
  driver_arm "parameters come from the table only" 2 "comes from the shape table"
  run_driver shapes table.proven --timeout 9
  driver_arm "timeouts come from the table only" 2 "comes from the shape table"
  TMPDIR="$SCRATCH/nonexistent" run_driver shapes table.proven
  driver_arm "a failure of the driver itself is a tool failure, never a row's status" 3 "TOOL FAILURE: line"
  if table_matches_builder > "$SCRATCH/table.out" 2>&1; then
    arm "the shape table is the builder's statement of every configuration, 8x8 last" 0
  else
    arm "the shape table is the builder's statement of every configuration, 8x8 last" 1 "$(head -n 3 "$SCRATCH/table.out" | tr '\n' ' ')"
  fi
}

# ---- heavy: the P1 move on this checkout's datapath --------------------------------------------------

P1="$HERE/proof_fixtures/move_p1"

repair_git_links() {  # <copy>: every checkout in the copy gets a git directory whose work tree is the copy
  local link dir gitdir
  # A worktree or a submodule names its git directory in a .git file, often by a relative path that a copy
  # breaks, and a submodule's git directory names its work tree. A plain clone's copy needs neither repair.
  while IFS= read -r link; do
    dir="$(dirname "$link")"
    [ "$(git -C "$dir" rev-parse --show-toplevel 2> /dev/null)" != "$dir" ] || continue
    gitdir="$(git -C "$REPO${dir#"$1"}" rev-parse --absolute-git-dir)"
    if git config --file "$gitdir/config" core.worktree > /dev/null; then
      rm "$link"
      cp -a "$gitdir" "$link"
      git config --file "$link/config" --unset core.worktree
    else
      printf 'gitdir: %s\n' "$gitdir" > "$link"
    fi
  done < <(find "$1" -name .git -type f)
}

make_p1_head() {  # <dir> [sed expression for the moved datapath]: a copy of this checkout with P1 applied
  local dir="$1" fault="${2:-}"
  # A whole copy, git metadata included: the gate derives the processor's sources with git ls-files.
  cp -a "$REPO/." "$dir/"
  repair_git_links "$dir"
  patch -s -d "$dir" -p1 < "$P1/datapath.patch"
  cp "$P1/KL_ctr_change_arb.sv" "$dir/hdl/milan/"
  cp "$P1/mutant.sv" "$dir/p1_mutant.sv"
  sed -i 's#\$R/hdl/milan/milan_datapath\.sv"#$R/hdl/milan/KL_ctr_change_arb.sv $R/hdl/milan/milan_datapath.sv"#' \
    "$dir/syn/yosys/run.sh"
  [ "$(grep -c 'KL_ctr_change_arb' "$dir/syn/yosys/run.sh")" = 1 ] || return 1
  if [ -n "$fault" ]; then
    cp "$dir/hdl/milan/milan_datapath.sv" "$dir/p1_before_fault.sv"
    sed -i "$fault" "$dir/hdl/milan/milan_datapath.sv"
    ! cmp -s "$dir/p1_before_fault.sv" "$dir/hdl/milan/milan_datapath.sv" || return 1
  fi
}

p1_arm() {  # <arm name> <wanted status> <wanted text> <header> <fault or ''> [move_proof.sh options...]
  local name="$1" want_status="$2" want_text="$3" header="$4" fault="$5" head="$SCRATCH/p1_head"
  shift 5
  rm -rf "$head"
  if ! make_p1_head "$head" "$fault"; then
    arm "$name" 1 "the P1 fixture no longer applies to this checkout; refresh $P1"
    return
  fi
  LAST_STATUS=0
  "$TOOL" --base "$REPO" --head "$head" --top milan_datapath --child KL_ctr_change_arb --instance u_ctr_arb \
    --map "$P1/p1.map" --header "$header" --work "$SCRATCH" "$@" > "$SCRATCH/p1.out" 2>&1 || LAST_STATUS=$?
  cp "$SCRATCH/p1.out" "$SCRATCH/p1.$(echo "$name" | tr -c 'A-Za-z0-9' '_').out"
  if [ "$LAST_STATUS" = "$want_status" ] && grep -qF -- "$want_text" "$SCRATCH/p1.out"; then
    arm "$name: $(grep -E '^(PROVEN|NOT PROVEN|REFUSED)' "$SCRATCH/p1.out" | tail -n 1 | cut -c1-90)" 0
  else
    arm "$name" 1 "exit $LAST_STATUS, wanted $want_status and '$want_text': $(tail -n 1 "$SCRATCH/p1.out")"
  fi
}

heavy_p1() {
  local swap='s/\.ctr_avb_dirty_w(ctr_avb_dirty_w), \.ctr_ckd_dirty_w(ctr_ckd_dirty_w)/.ctr_avb_dirty_w(ctr_ckd_dirty_w), .ctr_ckd_dirty_w(ctr_avb_dirty_w)/'
  echo "== heavy: P1 on this checkout's datapath (minutes per arm)"
  p1_arm "P1 split 1x1, with its control" 0 "control: the solver refuses the mutant" endstation_arty_current '' \
    --param CTRL_SPLIT_P=1 --mutant "$SCRATCH/p1_head/p1_mutant.sv"
  p1_arm "P1 all-fabric 1x1" 0 "PROVEN:" endstation_arty_current ''
  p1_arm "P1 with the child on clk_audio_i" 1 "NOT PROVEN:" endstation_arty_current \
    's/\.axis_clk(axis_clk), \.axis_resetn(axis_resetn),$/.axis_clk(clk_audio_i), .axis_resetn(axis_resetn),/' \
    --param CTRL_SPLIT_P=1
  p1_arm "P1 with two child inputs swapped" 1 "NOT PROVEN:" endstation_arty_current "$swap" --param CTRL_SPLIT_P=1
  p1_arm "P1 with a wrong clock into an untouched instance" 2 "stage 12" endstation_arty_current \
    's/^    \.clk_i (clk_audio_i), \.rst_n (axis_resetn), \.adv_i (1'"'"'b1),$/    .clk_i (axis_clk), .rst_n (axis_resetn), .adv_i (1'"'"'b1),/' \
    --param CTRL_SPLIT_P=1
  p1_arm "P1 with an inverted input of an untouched instance" 2 "stage 12" endstation_arty_current \
    's/^    \.servo_en_i   (mnco_servo_en_w),$/    .servo_en_i   (~mnco_servo_en_w),/' --param CTRL_SPLIT_P=1
  : > "$SCRATCH/empty.map"
  p1_arm "P1 without its map (reported, not required)" 1 "NOT PROVEN:" endstation_arty_current '' \
    --param CTRL_SPLIT_P=1 --map "$SCRATCH/empty.map"
}

# ---- comment_proof.sh -------------------------------------------------------------------------------

COMMENT_TOOL="$HERE/comment_proof.sh"

commit_all() {  # <repository> <message>
  git -C "$1" add -A
  git -C "$1" -c user.name=selftest -c user.email=selftest@example.invalid commit -q --allow-empty -m "$2"
}

comment_repos() {  # the fixture tree committed as the base, after BASE_EDIT when set, and a clone of it as the head
  rm -rf "$SCRATCH/cbase" "$SCRATCH/chead"
  mkdir -p "$SCRATCH/cbase"
  cp -r "$HERE/proof_fixtures/comment/." "$SCRATCH/cbase/"
  cp "$FIXTURES/gate.sh" "$SCRATCH/cbase/gate"
  if [ -n "${BASE_EDIT:-}" ]; then (cd "$SCRATCH/cbase" && eval "$BASE_EDIT"); fi
  git -C "$SCRATCH/cbase" init -q
  commit_all "$SCRATCH/cbase" base
  git clone -q "$SCRATCH/cbase" "$SCRATCH/chead"
}

comment_arm() {  # <arm name> <wanted status> <wanted text> <edit in the head> [uncommitted]
  local name="$1" want_status="$2" want_text="$3" edit="$4"
  comment_repos
  (cd "$SCRATCH/chead" && eval "$edit")
  if [ "${5:-}" != uncommitted ]; then commit_all "$SCRATCH/chead" head; fi
  LAST_STATUS=0
  "${COMMENT_TOOL}" --base "$SCRATCH/cbase" --head "$SCRATCH/chead" --gate gate --work "$SCRATCH" \
    > "$SCRATCH/comment.out" 2>&1 || LAST_STATUS=$?
  if [ "$LAST_STATUS" = "$want_status" ] && grep -qF -- "$want_text" "$SCRATCH/comment.out"; then
    arm "$name" 0
  else
    arm "$name" 1 "exit $LAST_STATUS, wanted $want_status and '$want_text': $(tail -n 1 "$SCRATCH/comment.out")"
  fi
}

comment_mutant() {  # <sed expression> <arm name> <wanted status> <wanted text> <edit>: on a copy without that line
  local copy="$SCRATCH/ctool" expression="$1"
  shift
  rm -rf "$copy"
  mkdir -p "$copy/scripts"
  copy_ci_pins "$copy"
  cp -r "$HERE/move_proof" "$copy/scripts/"
  sed "$expression" "$COMMENT_TOOL" > "$copy/scripts/comment_proof.sh"
  chmod +x "$copy/scripts/comment_proof.sh"
  if cmp -s "$copy/scripts/comment_proof.sh" "$COMMENT_TOOL"; then
    arm "$1" 1 "the mutation '$expression' does not apply to comment_proof.sh"
    return
  fi
  COMMENT_TOOL="$copy/scripts/comment_proof.sh" comment_arm "$@"
}

INVERT_CHECK="sed -i 's/r == /r != /' tb/bench.sv"
CODE_CHARACTER="sed -i \"s/a + 4'd1/a - 4'd1/\" rtl/p.sv"
SPLIT_PICK="sed -i 's/\"a\"/\"b\"/' tb/pick.sv"
READ_OFFSET="sed -i 's/5 \`OFFSET);/5 );/' tb/part_in.svh"
ONE_LINE_DEPS="printf '// One line.\n\`ifndef /* choice */ EXTERNAL\n\`undef PICK\n\`else\n\`define PICK\n\`endif\n' > tb/deps.svh"

comment_arms() {
  echo "== comment_proof.sh"
  comment_arm "a reworded comment is the same" 0 "SAME:" "sed -i 's/may reword/may well reword/' rtl/p.sv"
  comment_arm "removed comment lines are the same" 0 "SAME:" "sed -i '/a plain comment that/d; /a block comment/d' rtl/p.sv"
  comment_arm "a comment in a file no top reads is compared too" 0 "SAME:" "sed -i 's/no gate top/not one gate top/' tb/bench.sv"
  comment_arm "an inverted simulation-only check differs" 1 "view 2: tb/bench.sv" "$INVERT_CHECK"
  comment_arm "a code character differs" 1 "DIFFERS:" "$CODE_CHARACTER"
  comment_arm "a simulator pragma removed differs" 1 "view 2" "sed -i '/verilator lint_off WIDTH/d' rtl/p.sv"
  comment_arm "a pragma swallowed by a widened block comment differs" 1 "view 2" \
    "sed -i 's|/\* a block comment \*/|/* a block comment|; s|// a plain comment after the lint line|*/ // a plain comment after the lint line|' rtl/p.sv"
  comment_arm "a //! line changed is refused" 2 "a //! line changed" "sed -i 's/documented for/documented in/' rtl/p.sv"
  comment_arm "a vendor pragma word is refused" 2 "a vendor pragma" \
    "sed -i 's|// the last plain comment|// synopsys translate_off|' rtl/p.sv"
  comment_arm "a comment that starts with synthesis is refused as a vendor pragma" 2 "a vendor pragma" \
    "sed -i 's|// the last plain comment|// synthesis syn_keep|' rtl/p.sv"
  comment_arm "a line ending in a backslash is refused" 2 "ends in a backslash" \
    "sed -i 's|// the last plain comment|// the last plain comment \\\\\\\\|' rtl/p.sv"
  comment_arm "a backslash followed by spaces is refused" 2 "ends in a backslash" \
    "sed -i 's|// the last plain comment|// the last plain comment \\\\\\\\   |' rtl/p.sv"
  comment_arm "a file that is not HDL is refused" 2 "not a SystemVerilog" "echo more >> README.md"
  comment_arm "a rename is refused" 2 "not a modification" "git mv tb/bench.sv tb/bench2.sv"
  comment_arm "an added file is refused" 2 "not a modification" "echo '// new' > tb/new.sv"
  comment_arm "a deleted file is refused" 2 "not a modification" "git rm -q tb/bench.sv"
  comment_arm "a mode change is refused" 2 "mode change" "chmod +x rtl/p.sv"
  comment_arm "a submodule entry is refused" 2 "REFUSED:" \
    "git update-index --add --cacheinfo 160000,$(printf '%040d' 1),sub && mkdir sub"
  comment_arm "an uncommitted change is refused" 2 "not committed" "echo '// late' >> tb/bench.sv" uncommitted
  comment_arm "a file ending in an open block comment is not compared" 3 "does not preprocess" \
    "printf '/* open\n' >> tb/bench.sv"
  comment_macro_arms
  comment_mutant '/simulation_view "\$file"; done/d' "without view 2 the inverted simulation-only check reads SAME" \
    0 "SAME:" "$INVERT_CHECK"
  comment_mutant '/simulation_view "\$file"; done/d' "without view 2 a code character still differs in view 1" \
    1 "view 1: the netlist of p differs" "$CODE_CHARACTER"
  comment_mutant '/^  refuse_included "\$1"$/d; /^  refuse_macro_state "\$1"$/d' \
    "without the macro-state rules, a header line that reads its caller's macro reads SAME" 0 "SAME:" "$READ_OFFSET"
}

# Macro state: a changed file whose text the macros defined where it is read can change is refused.
comment_macro_arms() {
  comment_arm "a comment in a file that reads a macro (__LINE__) is refused" 2 "a directive or a macro" \
    "sed -i 's/A top that reads/A gate top that reads/' rtl/l.sv"
  comment_arm "an added conditional is refused" 2 "a directive or a macro" "printf '\`ifdef M_A\n\`endif\n' >> tb/bench.sv"
  comment_arm "an include by macro is refused" 2 "a directive or a macro" "printf '\`include \`HDR\n' >> tb/bench.sv"
  comment_arm "a bench line under a header's conditional split over two lines is refused" 2 "a directive or a macro" \
    "$SPLIT_PICK"
  BASE_EDIT="$ONE_LINE_DEPS" comment_arm "the same under a conditional with a comment before its macro is refused" 2 \
    "a directive or a macro" "$SPLIT_PICK"
  comment_arm "a header's undef of its caller's macro, made a comment, is refused" 2 "is included" \
    "sed -i 's|^\`undef ENABLE$|// removed undef|' tb/part_out.svh"
  comment_arm "a header line that reads its caller's macro, with the macro removed, is refused" 2 "is included" \
    "$READ_OFFSET"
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
