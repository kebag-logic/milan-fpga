# Refactoring proofs

**Level: Developer · Refactoring proof kit · the tools that show a move of RTL changed nothing**

A pull request that only moves RTL claims that the hardware is exactly what it was. An example is moving a block of `hdl/milan/milan_datapath.sv` into a module of its own.
These tools turn that claim into commands that pass or fail.
Each one has a self-test that plants a defect and requires the tool to refuse it, because a check that cannot fail proves nothing.

The kit adds no RTL and changes no gate. The pull requests that move logic use it, one module at a time.

## Contents

- **[How it works](#how-it-works)** -- What each tool proves, how it reads the design, and what it refuses.
  - [Formal equivalence of the moved logic](#formal-equivalence-of-the-moved-logic) -- Level E1: both parents elaborated by Yosys as the synthesis gate does, the structure checked, the logic compared, then one planted fault that must be refused.
  - [What the comparison takes for granted](#what-the-comparison-takes-for-granted) -- Clocks, black boxes and top ports, checked apart because the comparison cannot see them.
  - [The name map](#the-name-map) -- The two-column file that pairs each moved name with its new path, reviewed once and used by two tools.
  - [Probes that read internal names](#probes-that-read-internal-names) -- Every flattened name and configuration line in benches and tools, resolved against the elaborated hierarchy.
  - [The output digest](#the-output-digest) -- A hash of every top-level output after every clock edge, which the parent and the candidate must print alike.
  - [Coverage of the region to move](#coverage-of-the-region-to-move) -- The lines, arms and toggles of a line range that no bench reached, from Verilator coverage counters.
  - [Comments-only changes](#comments-only-changes) -- The token sequence of each changed source with ordinary comments removed, which must not change; pragmas, port documentation and licence lines count as code.
  - [Counts against a fresh parent](#counts-against-a-fresh-parent) -- Ledger points, memory plans, utilization rows and Yosys cell counts, compared for exact equality.
  - [Size limits](#size-limits) -- The file, block, nesting, port and banner limits for hand-written RTL, with a budget that only goes down.
  - [Tools for levels E2 and E3](#tools-for-levels-e2-and-e3) -- SymbiYosys, eqy and z3 in the dev image, with every proof tool held to a recorded version.
- **[How to use it on a move](#how-to-use-it-on-a-move)** -- The commands of one move, from the two records to the comparison of counts.
- **[How to modify](#how-to-modify)** -- Where each limit, table and pin lives, and when a change takes effect.
- **[Impact and check](#impact-and-check)** -- What can break, the self-tests that guard each tool, and how to undo the kit.

## How it works

### Formal equivalence of the moved logic

`scripts/region_equiv.py` proves that the parent before the move and the parent after it are the same circuit.
It is level E1 of the proof: a verbatim move with no memory in the moved logic.

Each side is described by the record that `syn/yosys/run.sh --emit <top>` prints in its own checkout: top, defines, include directories and sources.
sv2v converts each side for that top. The elaboration errors sv2v lowers to messages are then restored with `syn/yosys/enforce_elaboration.py`, as the synthesis gate does.
Each side is elaborated in full once with `hierarchy -check`. A geometry the RTL refuses, through an elaboration guard or a `--chparam` override, is therefore refused before any comparison.

For the comparison itself, only the top is kept as logic, plus the new child on the candidate side. Every other module is read as a black box, so a 10,000-line parent is compared in minutes.
The child must be instantiated under the name given with `--instance` and must be of the module given with `--child`.
Yosys then runs `proc -norom`, `flatten` and `async2sync` and compares the two sides with `equiv_make`, `equiv_simple` and `equiv_status -assert`.

`equiv_induct` is not used. It assumes that every paired signal already agreed for some cycles, a weaker claim than this proof makes. `equiv_simple` proves each paired signal from its own inputs, and every register is paired.

Three details make the result mean something:

- **The name map.** After flattening, a moved register is called `u_child.x`, not `x`, and Yosys cannot pair it with the parent's `x`. The map renames it back. Without the map the same move is not proven; the self-test shows that run.
- **Black boxes become ports.** Every instance of an untouched module is turned into top-level ports (`expose -evert`). Its outputs feed both sides alike, and its inputs are compared. So the proof covers the child's port map in the parent and the wiring into every other child, not only the moved text.
- **A planted fault.** After the proof passes, the tool inverts one output inside the moved logic (Yosys `mutate`) and runs the comparison again. It picks a register's output, or a cell's output when the moved logic has no register. That run must be "not proven", over the same cells. A planted fault that is not refused makes the result VACUOUS, exit 1.

It refuses, before any proof:

- a variable declared with an initial value. Only the Vivado elaborator rejects a split one, see [CONTRIBUTING.md](../../CONTRIBUTING.md);
- a memory in the compared logic, which needs level E2;
- a name map that drops a derived row, renames a port, or sends two names to one place;
- a kept module missing from the sv2v output, or an instance of another type.

A status that is neither proven nor clearly not proven is refused too, exit 2, rather than read either way.

Measured on `dev-soft-core`, with a rehearsal that moved the counter-change arbiter into a child: all 36,140 equivalence cells proven in 2 min 23 s, and the planted fault refused. With `CTRL_SPLIT_P=1`, 34,445 cells are proven in 1 min 28 s.
The same arbiter with two of its inputs swapped in the parent's port map is not proven, and the two swapped signals are named.

### What the comparison takes for granted

`scripts/region_structure.py` checks what the comparison cannot see.
It reads the netlists Yosys writes as JSON after flattening, and the sv2v text. A difference makes the result NOT PROVEN, exit 1.

- **Clocks.** Yosys's flip-flop model advances every register once a step, whatever its clock, so a register moved onto the wrong edge or the wrong clock would still prove. So every register is paired one to one with its partner, by the renamed names. Each pair must have the same cell type, clock polarity and clock source. A clock source is described by the logic that drives it, up to `CLOCK_DEPTH` cells deep.
- **Black boxes.** Their sv2v text must be identical on both sides, apart from the source location sv2v writes into a lowered message. A difference in a black box's body is refused, exit 2, because that module is outside this proof. Every instance must keep its type and its parameters.
- **The top's ports.** Both tops must declare the same ports, with the same directions and widths. Otherwise an output demoted to an internal wire would still pair by name.
- **Storage the flow does not model.** Latches and flip-flops on the global clock are refused.

The proof's contract follows from the pairing: every register of one side has exactly one partner in the other.
From any start in which each register equals its partner, both sides produce the same outputs, and the same inputs to every untouched child, for ever.

### The name map

`scripts/proof_name_map.py` reads and writes the map: one row per moved name, the parent's name and then its path in the candidate, both relative to the parent module.

```text
# KL_ctr_change_arb moved into u_ctr_arb
pp_ctr_rr_r             u_ctr_arb.pp_ctr_rr_r
pp_ctr_event_pick.pick  u_ctr_arb.pp_ctr_event_pick.pick
```

`region_equiv.py --write-map` writes it for review. `--map` then checks the reviewed file against the one it derives, refusing a dropped row, a renamed port, a name not in the parent or the candidate, and a destination outside the instance.
The same file drives the probe-path check, so it is reviewed once and used twice.
Names sv2v makes up (`_sv2v_0`, `sv2v_autoblock_1`) are renamed automatically and never written to it.

### Probes that read internal names

`scripts/probe_paths.py` finds every place a bench or tool reads an internal signal by name and checks that the name still exists.
It reads Verilator flattened names (`milan_datapath__DOT__pp_ctr_rr_r`) and Verilator configuration lines (`public_flat_rd -module "m" -var "v"`) in every tracked file under `tb/`, `sw/`, `syn/` and `scripts/`.
Its own examples are left out.

Each reference is walked down the hierarchy that Verilator elaborates (`--json-only`, about three seconds for the datapath). Each parameter specialisation is kept apart, and the walk must end on a variable.
`--config` adds parameter sets, so a name that exists only in one control placement still resolves.
A bench test double compiled in place of a design module is listed in `DOUBLES`. A module that a generator writes when a bench builds, such as the LiteX soft core, is listed in `GENERATED` with its reason, and references to it are counted as outside the design.
`--module` adds a top to check, and a configuration line that names a module no tracked source defines is a finding.

With `--map`, every reference to a moved name under the parent is reported with the name it must become. `--rewrite` changes the flattened names in place.
The map is relative to the parent, so a signal of the same name in another module is left alone.
A C++ read of a vanished name fails to compile, but a configuration line or a Python string silently reads nothing; this check catches those.

On `dev-soft-core`, with `--config CTRL_SPLIT_P=1`, it resolves 761 references to 362 internal names with no finding; 61 more are outside the design.

### The output digest

`tb/common/proof_hooks.hpp` holds `milan::tb::OutputDigest`, a 64-bit FNV-1a hash of every output of a bench's top.
`scripts/output_digest.py` reads the PORTS section of `obj_dir/V<top>.h` and writes `fold_outputs()`. That function folds each output, inout and unpacked-array port in declaration order, then ends the sample.
A line of that section the script does not recognise is refused, so a port cannot be left out unnoticed.

The sampling contract: the bench calls `fold_outputs()` after every `eval()` that follows a clock edge, of any clock it drives, so a bench with several clocks samples every domain.
A bench that opts in prints one line, `output digest <label>: 0x... over <n> samples`, and must exit 0.
`output_digest.py --compare PARENT_LOG CANDIDATE_LOG` passes only when both logs hold the same labels, every label has a sample, and every digest is equal.
This covers the parent's wiring on every bench and shape, including outputs no check reads.

Measured on the `milan_dp` bench `ax1x1gptp`, a top with several clocks, with the fold added to its clock routine for the trial (no bench opts in yet).
That routine runs `eval()` at every quarter period of `i_ps_clk` and steps `axis_clk`, `gtx_clk` and the audio clocks inside it, so the fold samples every domain.
After one simulated second (400,000,000 samples, about 14 minutes a run):

- the parent printed the same digest twice;
- the rehearsal move printed the parent's digest;
- the parent with `o_mac_tx_en` registered one `axis_clk` cycle late printed a different one, and `--compare` refused it.

The hooks live beside `verilator_harness.hpp` rather than in it, because that header has byte-identical copies in the two processor submodules.

### Coverage of the region to move

`scripts/region_coverage.py` lists the points of one file's line range that no bench run reached: lines, branch arms, toggles, and any other kind Verilator writes.
Every kind is graded unless `--types` narrows the list.
Most bench Makefiles take their Verilator from `$(VERILATOR)`, so `make VERILATOR="verilator --coverage-line --coverage-toggle"` builds one with coverage.
Five call `verilator` directly (`i2spb`, `ifg`, `nvm_cosim`, `pcmlpf` and `tcam_csr`); add the two options to their command line instead.
The bench writes its counters with `milan::tb::write_coverage()`, to `$MILAN_TB_COVERAGE`.

Counts from several runs are summed. Verilator files an `else` arm under the line of its `if`, and a toggle under the line that declares the signal, so give the range from the region's declarations to its last line.
An arm nobody reaches gets a characterisation check before its region moves.

### Comments-only changes

`scripts/comment_only_diff.py --base <rev>` reads every changed `.sv`, `.svh` and `.v` file on both sides and splits it into the tokens a tool reads.
Ordinary comments are dropped but still separate tokens, so `a&/*x*/&b` never becomes `&&`.
String literals, pragmas (`verilator`, `synthesis`, `lint_off` and the rest), `//!` port documentation and SPDX licence lines are kept byte for byte, because tools read them.
The two token sequences must be equal, and the first differing token is reported with its line.

### Counts against a fresh parent

`scripts/compare_counts.py` accepts only equality between a candidate and its parent, run fresh in the same session.
A partial or failed run is refused, because two truncated files compare equal.

- `--ledger`: every `POINT` line of `tb/verilator/ctrl_split_boot/plat_ledger.py`. Each run must hold every point once, each PASS, and the closing PASS line. A plan that moves from 65.5 to 66.0 RAMB36 fails here, although its ledger entry allows 66.0.
- `--plans`: the file `--write-plans <build dir>` prints from a `plat_ledger.py` build. It holds each point's memory plan (banks, bytes, tiles) and the tiles and symbols its ledger entry allows. The log names an entry but not its limit, so a widened entry shows only here.
- `--util`: the Used column of every row of a Vivado utilization report. A row named twice or a missing section is refused. A block RAM or DSP difference is marked VETO.
- `--yosys`: the cell count and the count of every primitive cell type in Yosys `stat -json`. A submodule instance is not a primitive and is left out, since a move adds one. The primitive counts must add up to the total.

### Size limits

`scripts/hdl_size_ratchet.py` holds the simplification's limits for hand-written RTL under `hdl/`:

- 600 lines a file;
- 100 lines a procedural block;
- nesting 4 deep, as `scripts/measure_control_flow.py` counts it;
- 60 ports a module;
- 40 banner lines before `module`;
- a name on every procedural block.

Today's breaks are recorded in `scripts/hdl_size.budget`, each where it is: per file, per named block and per module. So one oversized block can neither grow nor hand its allowance to another.
A number there may only go down, and a number above what is measured is stale and fails too. A file the measurer cannot parse fails, rather than counting lower.
`--move` carries a verbatim moved block's entry to its new place, the reviewed way to move debt. `--base REV` refuses a raised number, or an entry added without a reason, since REV.

### Tools for levels E2 and E3

`Containerfile.dev` installs SymbiYosys and eqy at the tag of the pinned Yosys release (`v0.66`), each checked against its commit, and the `z3` solver.
eqy compares a region with a memory kept as a matched black box (E2); SymbiYosys proves a rewritten block by induction (E3).
Arch's Yosys ships no `yosys-abc`, so use the `smtbmc z3` engine in the image.

The base image `archlinux:latest` rolls, so its packages come from one dated snapshot of the Arch package archive (`ARCH_SNAPSHOT`), not from the live mirrors.
The build then checks Yosys, Verilator, z3 and python-click against recorded versions and stops on a mismatch.
The sv2v release archive is checked against its SHA-256.

## How to use it on a move

In the parent checkout and in the candidate checkout, write each record:

```sh
syn/yosys/run.sh --emit milan_datapath > ../parent.record      # in the parent checkout
syn/yosys/run.sh --emit milan_datapath > ../candidate.record   # in the candidate checkout
```

Then, from the candidate, write the map, review it, and prove every geometry the moved logic depends on:

```sh
python3 scripts/region_equiv.py --gold ../parent.record --gate ../candidate.record \
    --child KL_ctr_change_arb --instance u_ctr_arb --write-map ../ctr_arb.map
python3 scripts/region_equiv.py --gold ../parent.record --gate ../candidate.record \
    --child KL_ctr_change_arb --instance u_ctr_arb --map ../ctr_arb.map --chparam CTRL_SPLIT_P=1
python3 scripts/probe_paths.py --record ../candidate.record --config CTRL_SPLIT_P=1 --map ../ctr_arb.map
python3 scripts/hdl_size_ratchet.py --base origin/dev-soft-core
```

For the counts, run each producer in both checkouts, then compare:

```sh
python3 tb/verilator/ctrl_split_boot/plat_ledger.py --build-dir ../parent/ledger > ../parent/ledger.log
python3 scripts/compare_counts.py --write-plans ../parent/ledger > ../parent/plans.json
syn/yosys/run.sh --top milan_datapath --cache ../parent/ystat     # a new, empty directory
python3 scripts/compare_counts.py --ledger ../parent/ledger.log ../candidate/ledger.log \
    --plans ../parent/plans.json ../candidate/plans.json \
    --yosys ../parent/ystat/*/stat.json ../candidate/ystat/*/stat.json \
    --util ../parent/util_8x8.rpt ../candidate/util_8x8.rpt
```

`syn/yosys/run.sh` deletes its working directory when it ends. With `--cache` it first stores each passing top's `stat.json`, and a new, empty directory has nothing to hit, so the result is fresh.

Commit the reviewed map with the pull request.
Run heavy jobs on the CPUs you were given, for example under `taskset -c 48-95 nice -n 10`.

## How to modify

- **Equivalence depth.** `SEQ_DEPTH` in `region_equiv.py` (2) is how many cycles `equiv_simple` looks back through registers. A verbatim move pairs every register and needs one; raising it slows every run.
- **Clock description depth.** `CLOCK_DEPTH` in `region_structure.py` (24) is how many cells of a clock's driving logic are compared. Raise it if two different clocks share a longer common tail.
- **Limits.** The constants at the head of `hdl_size_ratchet.py`. A raised limit takes effect at once for every file; a raised budget line needs a reason after `#` and a reviewer.
- **Budget after a move.** `python3 scripts/hdl_size_ratchet.py --write-budget` records lower numbers and refuses to raise one. Add `--move FILE:BLOCK=FILE:BLOCK` for a block that moved verbatim.
- **A new reader of internal names.** `probe_paths.py` searches `ROOTS`; add a directory there. A new bench test double goes in `DOUBLES`, a generated module in `GENERATED` with its reason.
- **A new kind of count.** Add a reader to `KINDS` in `compare_counts.py` with its self-test arm.
- **Tool pins.** `SBY_COMMIT` and `EQY_COMMIT` in `Containerfile.dev` follow `YOSYS_VERSION`. To move the package snapshot, change `ARCH_SNAPSHOT` and the four versions together, rebuild, and run the self-tests inside the image.

## Impact and check

The kit changes no RTL, no generated file, no source list and no existing gate, so it cannot change a build.
The dev image now takes its packages from a dated snapshot; its default command and contents are otherwise unchanged.
The kit's risk is a tool that passes when it should not. Each self-test plants that case:

```sh
python3 scripts/proof_selftest.py --require-tools
```

That command runs all seven self-tests and fails on any skipped arm. Without `--require-tools`, an arm whose tool (sv2v, Yosys, Verilator, git) is absent prints SKIP and is not counted as a pass.
No CI job runs it yet; until one does, a pull request that uses the kit runs it locally, and its review checks the output.

| Tool | Planted defects it must refuse |
|---|---|
| `region_equiv.py` | no name map; a step off by one; two inputs swapped in the parent's port map; a black box's input miswired; a falling edge; a register clocked by a data input; an asynchronous reset made synchronous; a black box's body or parameter changed; an output demoted to a wire; an empty, partial or port-renaming map; an initialised variable; a memory; a geometry the RTL's guard rejects; a child of the wrong type; an unclear status |
| `probe_paths.py` | a misspelt name; a path spliced across two specialisations; a path ending on an instance or a block; a configuration line naming no variable or a misspelt module; a moved name; a rewrite to a missing destination |
| `output_digest.py` | an event one clock edge early; the last element of an unpacked port; the high word of a wide port; a port line in an unknown form; a top with no output; a bench that fails after printing; logs that differ, lack a label or have no sample |
| `region_coverage.py` | an `else` arm never taken, from a real coverage bench beside a reached line; a kind it does not know; a bench that fails after writing; an empty region; a malformed file |
| `comment_only_diff.py` | a code change beside a comment edit; two tokens joined by removing a comment; a removed pragma or licence line; an edited `//!` line; text after `//` inside a string; a change in a macro body; an added file |
| `compare_counts.py` | 65.5 to 66.0 RAMB36; a widened ledger entry; a missing, repeated or failed point; one LUT, CARRY4, RAMB18 or DSP; half a block RAM tile; a repeated row or missing section; one Yosys cell, or an AND swapped for an OR at the same total |
| `hdl_size_ratchet.py` | each limit plus one; a block grown at a constant count of breaks; an allowance passed to another block; a stale budget after a shrink; an unclosed block; a malformed or repeated budget line |

Reverting the pull request that added the kit removes it completely.
