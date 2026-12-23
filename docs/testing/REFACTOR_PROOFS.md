# Refactoring proofs

**Level: Developer · Refactoring proof kit · the tools that show a move of RTL changed nothing**

A pull request that only moves RTL, for example a block of `hdl/milan/milan_datapath.sv` into a module of its own, claims that the hardware is exactly what it was.
These tools turn that claim into commands with a pass or a fail.
Each one has a self-test that plants a defect and requires the tool to refuse it, because a check that cannot fail proves nothing.

The kit adds no RTL and changes no gate. It is used by the pull requests that move logic, one module at a time.

## Contents

- **[How it works](#how-it-works)** -- What each tool proves, how it reads the design, and what it refuses.
  - [Formal equivalence of the moved logic](#formal-equivalence-of-the-moved-logic) -- Level E1: both parents elaborated by Yosys and compared, then one planted register fault that must be refused.
  - [The name map](#the-name-map) -- The two-column file that pairs each moved name with its new path, reviewed once and used by two tools.
  - [Probes that read internal names](#probes-that-read-internal-names) -- Every flattened name and configuration line in benches and tools, resolved against the elaborated hierarchy.
  - [The output digest](#the-output-digest) -- A hash of every top-level output at every clock edge, which the parent and the candidate must print alike.
  - [Coverage of the region to move](#coverage-of-the-region-to-move) -- The lines, arms and toggles of a line range that no bench reached, from Verilator coverage counters.
  - [Comments-only changes](#comments-only-changes) -- A diff with ordinary comments removed, which must be empty; pragmas and port documentation count as code.
  - [Counts against a fresh parent](#counts-against-a-fresh-parent) -- Ledger plans, utilization rows and Yosys cell counts, compared for exact equality.
  - [Size limits](#size-limits) -- The file, block, nesting, port and banner limits for hand-written RTL, with a budget that only goes down.
  - [Tools for levels E2 and E3](#tools-for-levels-e2-and-e3) -- SymbiYosys, eqy and z3 in the dev image, pinned to the Yosys release.
- **[How to use it on a move](#how-to-use-it-on-a-move)** -- The commands of one move, from the parent's record to the comparison of counts.
- **[How to modify](#how-to-modify)** -- Where each limit, table and pin lives, and when a change takes effect.
- **[Impact and check](#impact-and-check)** -- What can break, the self-tests that guard each tool, and how to undo the kit.

## How it works

### Formal equivalence of the moved logic

`scripts/region_equiv.py` proves that the parent before the move and the parent after it are the same circuit.
It is level E1 of the proof: a verbatim move with no memory in the moved logic.

Each side is described by the record `syn/yosys/run.sh --emit <top>` prints in its own checkout: top, defines, include directories, sources.
sv2v converts each side.
The top is kept as logic, and on the candidate side so is the new child; every other module is read as a black box.
Yosys then elaborates (`proc -norom`, `flatten`, `async2sync`) and compares the two sides with `equiv_make`, `equiv_simple` and `equiv_induct`.

Two details make the result mean something:

- **The name map.** After flattening, a moved register is called `u_child.x`, not `x`, and Yosys cannot pair it with the parent's `x`. The map renames it back. Without the map the same move is not proven; the self-test shows that run.
- **Black boxes become ports.** Every instance of an untouched module is turned into top-level ports (`expose -evert`): its outputs feed both sides alike, and its inputs are compared. So the proof covers the child's port map in the parent and the wiring into every other child, not only the moved text.

After the proof passes, the tool inverts one register output inside the moved logic (Yosys `mutate`) and runs the comparison again. That run must fail. A planted defect that is not refused makes the result VACUOUS, exit 1.

It refuses, before any proof, a variable declared with an initial value (only the Vivado elaborator rejects a split one, see [CONTRIBUTING.md](../../CONTRIBUTING.md)) and a memory in the compared logic, which needs level E2.

Measured on `dev-soft-core`: the whole datapath, its children black-boxed, proves equivalent to itself in 94 s (6,811 equivalence cells). A rehearsal that moved the counter-change arbiter into a child proved in 112 s (36,140 cells), with its planted defect refused.

### The name map

`scripts/proof_name_map.py` reads and writes the map: one row per moved name, the parent's name and then its path in the candidate, both relative to the parent module.

```text
# KL_ctr_change_arb moved into u_ctr_arb
pp_ctr_rr_r             u_ctr_arb.pp_ctr_rr_r
pp_ctr_event_pick.pick  u_ctr_arb.pp_ctr_event_pick.pick
```

`region_equiv.py --write-map` writes it for review. The same file then drives the probe-path check, so it is reviewed once and used twice.
Names sv2v makes up (`_sv2v_0`, `sv2v_autoblock_1`) are renamed automatically and never written to it.

### Probes that read internal names

`scripts/probe_paths.py` finds every place a bench or tool reads an internal signal by name and checks that the name still exists.
It reads Verilator flattened names (`milan_datapath__DOT__pp_ctr_rr_r`) and Verilator configuration lines (`public_flat_rd -module "m" -var "v"`) in every tracked file under `tb/`, `sw/`, `syn/` and `scripts/`.

Each reference is walked down the hierarchy Verilator elaborates (`--json-only`, about three seconds for the datapath).
`--config` adds parameter sets, so a name that exists only in one control placement still resolves.
Bench test doubles compiled in place of a design module are listed in its `DOUBLES` table.

With `--map`, every reference to a moved name is reported with the name it must become, and `--rewrite` changes the flattened names in place.
A C++ read of a vanished name fails to compile, but a configuration line or a Python string reads nothing silently; this is the check for those.

On `dev-soft-core` it resolves 727 references to 325 internal names with no finding.

### The output digest

`tb/common/proof_hooks.hpp` holds `milan::tb::OutputDigest`, a 64-bit FNV-1a hash of every output of a bench's top, folded at every clock edge.
`scripts/output_digest.py` reads `obj_dir/V<top>.h` and writes `fold_outputs()`, which folds each output port in declaration order and ends the sample.

A bench that opts in prints one line, `output digest <label>: 0x... over <n> samples`. The parent and the candidate must print the same line.
This proves the parent's wiring on every bench and shape, including outputs no check reads.
The hooks live beside `verilator_harness.hpp` rather than in it, because that header has byte-identical copies in the two processor submodules.

### Coverage of the region to move

`scripts/region_coverage.py` lists the lines, branch arms and toggles of one file's line range that no bench run reached.
A bench built with `make VERILATOR="verilator --coverage-line --coverage-toggle"` writes its counters with `milan::tb::write_coverage()`, to `$MILAN_TB_COVERAGE`.
Counts from several runs are summed. An arm nobody reaches gets a characterisation check before its region moves.

### Comments-only changes

`scripts/comment_only_diff.py --base <rev>` removes ordinary comments from every changed `.sv`, `.svh` and `.v` file on both sides and requires the rest to be identical.
Pragmas (`verilator`, `synthesis`, `lint_off` and the rest) and `//!` port documentation count as code, because tools read them.

### Counts against a fresh parent

`scripts/compare_counts.py` accepts only equality between a candidate and its parent, run fresh in the same session:

- `--ledger`: every `POINT` line of `tb/verilator/ctrl_split_boot/plat_ledger.py`. A plan that moves from 65.5 to 66.0 RAMB36 fails here, although its ledger entry allows 66.0.
- `--util`: the Used column of every row of a Vivado utilization report. A block RAM or DSP difference is marked VETO.
- `--yosys`: the cell count and the count of every cell type in Yosys `stat -json`.

### Size limits

`scripts/hdl_size_ratchet.py` holds the limits of the simplification for hand-written RTL under `hdl/`: 600 lines a file, 100 lines a procedural block, nesting 4 deep as `scripts/measure_control_flow.py` counts it, 60 ports a module, 40 banner lines before `module`, and a name on every procedural block.
Today's breaks are recorded per file in `scripts/hdl_size.budget`. A number there may only go down; a file not listed is held to the limits.

### Tools for levels E2 and E3

`Containerfile.dev` installs SymbiYosys and eqy at the tag of the pinned Yosys release (`v0.66`), each checked against its commit, and the `z3` solver.
eqy compares a region with a memory kept as a matched black box (E2); SymbiYosys proves a rewritten block by induction (E3).
Arch's Yosys ships no `yosys-abc`, so use the `smtbmc z3` engine in the image.

## How to use it on a move

In the parent checkout and in the candidate checkout, write each record:

```sh
syn/yosys/run.sh --emit milan_datapath > ../parent.record
```

Then, from the candidate:

```sh
python3 scripts/region_equiv.py --gold ../parent.record --gate ../candidate.record \
    --child KL_ctr_change_arb --instance u_ctr_arb --write-map ../ctr_arb.map
python3 scripts/region_equiv.py --gold ../parent.record --gate ../candidate.record \
    --child KL_ctr_change_arb --instance u_ctr_arb --map ../ctr_arb.map --chparam CTRL_SPLIT_P=1
python3 scripts/probe_paths.py --record ../candidate.record --config CTRL_SPLIT_P=1 --map ../ctr_arb.map
python3 scripts/hdl_size_ratchet.py
python3 scripts/compare_counts.py --ledger ../parent/ledger.log ../candidate/ledger.log \
    --util ../parent/util_8x8.rpt ../candidate/util_8x8.rpt
```

Review the written map, commit it with the pull request, and run every geometry the moved logic depends on with `--chparam`.
Run heavy jobs on the CPUs the lane is given, for example under `taskset -c 48-95 nice -n 10`.

## How to modify

- **Equivalence depth.** `SEQ_DEPTH` in `region_equiv.py` (2) is how many cycles `equiv_simple` and `equiv_induct` look back. A verbatim move pairs every register by name and needs no more. Raising it slows every run.
- **Limits.** The constants at the head of `hdl_size_ratchet.py`. A raised limit takes effect at once for every file; a raised budget line needs a reason after `#` and a reviewer.
- **Budget after a move.** `python3 scripts/hdl_size_ratchet.py --write-budget` records lower numbers and refuses to raise one.
- **A new reader of internal names.** `probe_paths.py` searches `ROOTS`; add a directory there. A new bench test double goes in `DOUBLES`.
- **A new kind of count.** Add a reader to `KINDS` in `compare_counts.py` with its self-test arm.
- **Tool pins.** `SBY_COMMIT` and `EQY_COMMIT` in `Containerfile.dev`, with the tag in the clone line. Move them together with the Yosys version.

## Impact and check

The kit changes no RTL, no generated file, no source list and no existing gate, so it cannot change a build.
Its risk is a tool that passes when it should not. Each self-test plants that case:

```sh
python3 scripts/proof_selftest.py --require-tools
```

That command runs all seven self-tests and fails on any skipped arm. Without `--require-tools`, an arm whose tool (sv2v, Yosys, Verilator, git) is absent prints SKIP and is not counted as a pass.

| Tool | Planted defects it must refuse |
|---|---|
| `region_equiv.py` | no name map; a round-robin step off by one; two inputs swapped in the parent's port map; a black box's reset tied to the clock; an initialised variable; a memory |
| `probe_paths.py` | a misspelt name; a configuration line naming no variable; a moved name |
| `output_digest.py` | an event one clock edge early; a top with no output |
| `region_coverage.py` | an `else` arm never taken, from a real coverage bench; an empty region; a malformed file |
| `comment_only_diff.py` | a code change beside a comment edit; a removed pragma; an edited `//!` line; text after `//` inside a string; an added file |
| `compare_counts.py` | 65.5 to 66.0 RAMB36; one LUT, CARRY4, RAMB18 or DSP; half a block RAM tile; one Yosys cell |
| `hdl_size_ratchet.py` | each limit plus one; a budget number exceeded; a malformed budget |

Reverting the pull request that added the kit removes it completely.
