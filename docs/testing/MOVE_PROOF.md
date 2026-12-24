# Move proofs

**Level: Developer · HDL simplification P0a-2 · the proof that a verbatim move, or a change of comments only, left the hardware the same**

A verbatim move takes lines out of a top module and puts them, unchanged, in a new child module.
`scripts/move_proof.sh` proves that the top is still the same circuit.
`scripts/comment_proof.sh` proves that a pull request changed comments and nothing else.

Both use Yosys, sv2v and Verilator only. No code of ours reads SystemVerilog.
Every check is a command of those tools, or `diff`, `cmp` and `grep` on whole lines.
A case the tools cannot prove ends with exit 1 or a named refusal, never PROVEN.

The method is the reviewed design r3 of P0a-2. It replaces #1122.

## Contents

- **[How it works](#how-it-works)** -- The stages of one proof, the name map, the shape table, the control, and the comment check.
- **[How to use it on a move](#how-to-use-it-on-a-move)** -- The commands an author runs, and what to commit.
- **[How to modify](#how-to-modify)** -- Where each fixed line, pin and table lives.
- **[Impact](#impact)** -- What PROVEN guarantees and what it does not, the self-test, and the cost.

## How it works

### One proof

One proof compares the base checkout with the head checkout for one shape.
Each stage is its own process and must write its outputs.
The stage that stops the run decides the exit status: 0 proven, 1 not proven, 2 refused, 3 tool failure.
Any command that fails outside a checked stage is a tool failure.

```mermaid
flowchart LR
  pins["0 tool pins"] --> rec["1 gate records"]
  rec --> src["12 source rules"]
  src --> lint["0b shape lint"]
  lint --> conv["1 sv2v per module"]
  conv --> mods["2 module files"]
  mods --> build["3 build, 3b scope"]
  build --> inputs["4 other inputs"]
  inputs --> pre["5 preconditions"]
  pre --> map["6 name map"]
  map --> stubs["7 stubs"]
  stubs --> pair["8 pairing"]
  pair --> solve["9 solve"]
  solve --> verdict["10 verdict"]
  verdict --> control["11 control on the mutant"]
```

| Stage | What runs | Failure |
|---|---|---|
| 0 | `yosys -V`, `sv2v --version` and `verilator --version` equal the versions `.github/workflows/rtl-fast.yml` installs, so the proof agrees with CI. A workflow that pins two versions of one tool is a tool failure (3) | 2 |
| 1 | Each checkout's `syn/yosys/run.sh --emit TOP` and `--roms DIR`. The head's record must be the base's plus one source, the child's. Exactly one source may change, the parent's. | 2, or 3 if a tool fails |
| 12 | Text rules on the parent and the child, listed below | 2 |
| 0b | `verilator --lint-only -Wno-fatal -Werror-USERERROR` with the row's sources, defines, header and parameters, on each side | 2 |
| 1 | One `sv2v` run per side, from the checkout's root with relative paths. The tool splits its text into one file per module, each starting with the `` `default_nettype `` in effect at its `module` line; sv2v v0.0.12, CI's pin, cannot write per-module files itself | 3 |
| 2 | The module files: no module is defined twice, exactly `TOP.v` differs, only `CHILD.v` is added, none is removed | 2 |
| 3 | `read_verilog -defer DIR/*.v`, `hierarchy -check -top TOP -chparam ...`, `proc -norom`, under `yosys -E deps.d`. With `-defer` a module is elaborated only with the row's parameters | 3 |
| 3b | `keep_hierarchy` on every module but the top and the instance's own module, which must be the child; exactly those are flattened, the rest become black boxes | 2 |
| 4 | Every other file Yosys read (ROM images, `$readmemh` files) has the same name on both sides, lies inside the checkout or the work directory, and is byte-identical | 2 |
| 5 | The fixed lines of `scripts/move_proof/preconditions.ys`, inside the parent, on each side | 2 |
| 6 | The checked map rows as `rename` lines, then `rename -hide w:INSTANCE.*`, then `opt_clean`, on the head side | 2 |
| 7 | `blackbox` every module, the top included; `write_verilog -noattr -blackboxes`; `cmp` | 2 |
| 8 | `scripts/move_proof/pair.ys`: `equiv_make`, the pairing assertion, at least one `$equiv` cell | 2 |
| 9 | `scripts/move_proof/solve.ys`: `equiv_simple -undef -ignore-unknown-cells`, `equiv_remove`, under `--timeout` | 1 on timeout, else 3 |
| 10 | A new process reads the residue: `select -assert-none t:$equiv` | 1 |
| 11 | The mutant goes through stages 1 to 9; `select -assert-min 1 t:$equiv` on what is left | 2 |

The tool never runs `equiv_induct`, `equiv_struct`, `equiv_opt` or `async2sync`.

### The fixed lines

`preconditions.ys` runs on each side, inside the flattened parent:

- `setattr -set keep 1` on every untouched instance, so no clean-up drops one whose outputs are unused;
- `check -assert`: no second driver, no combinational loop, no undriven wire that is read;
- `memory -nomap`, then `memory_map` of every memory with several read or write ports;
- `select -assert-none w:* a:init %i`: no power-up value, checked after `memory_map`;
- `clk2fflogic` on everything but the memories, so clocks and resets are data;
- no clocked cell and no inout port left, then `opt_clean`.

### The source rules (stage 12)

- Every line removed from the parent is in the child, unchanged and in order.
- The parent's added lines sit in one hunk.
- No new line holds `(*`.
- A new line of the child that holds `=` must be a `localparam`: a child parameter has no default.
- The child's first line is `` `default_nettype none ``.

The new lines are printed for the reviewer. These rules decide nothing about the proof; they refuse what it cannot see.

### The name map

The map is the file of `scripts/proof_name_map.py`: per row, the parent's name, then its path in the head.

```text
# KL_ctr_change_arb moved into u_ctr_arb
pp_ctr_rr_r             u_ctr_arb.pp_ctr_rr_r
pp_ctr_event_pick.pick  u_ctr_arb.pp_ctr_event_pick.pick
```

The tool reads it as data and writes the Yosys lines itself. It refuses a row that is not two names, a name outside `^\\?[A-Za-z_][A-Za-z0-9_$.:\[\]]*$`, a child path outside the instance, a parent name inside it, and a name used twice.
Before each `rename`, `select -assert-none` asserts that the parent name is free on the head side, so it cannot be a top port.
`rename` itself refuses an existing name. That covers a `[` in a name, which `select` reads as a character class.
For a renamed memory the tool sets `MEMID` to the new name, and nothing else.

A checked row can only rename a net, cell or memory inside the child. That adds a pair the solver must prove.

### The shape table

A configuration is a header directory and a set of top parameters. `scripts/move_proof.shapes` holds one row per shape.

- The gate's own shape, `run.sh`'s header at the module's defaults, in both placements.
- Every `configs/*.yaml` in both placements. Each row has the integer parameters `endstation_builder.datapath_params()` states. `milan_soc.py` binds the same values.

`scripts/move_proof_shapes.sh` runs one proof per row, in order, and stops at the first that is not proven.
The 8x8 rows are last. The control runs with the first row; what it shows does not depend on the shape.
Only `ALL ROWS PROVEN` over the default table is the verdict of a move.

Stage 0b refuses, by name, a shape that the design's own guards reject: a header with the wrong `N_STREAMS` stops there. CI's sv2v keeps those `$error` guards, so without the lint the build would stop too, as a tool failure; a converter that lowers `$error` to a print, as v0.0.13 does, would let the shape through. The lint is a backstop: no guard covers a parameter such as the slot count, so the table is what makes a shape real.

### The control

The author commits a mutant: a copy of the child with exactly one line changed, inside the head checkout.
The solver must leave at least one cell of it unproven.
A mutant that fails to convert, a killed tool, or a timeout fails the control (exit 2); none of them is a refusal by the solver.

### Comment-only pull requests

`comment_proof.sh` takes two clean checkouts and git's list of changed paths.

- **Refused (exit 2):** any changed path that is not a modified `.sv`, `.svh`, `.v` or `.vh` file of an unchanged mode. That covers renames, additions, deletions, submodules and links. Also refused: a changed `//!` line, and a file that holds `pragma`, `synopsys`, `translate_off`, `translate_on`, `full_case` or `parallel_case`. Also refused: a line ending in a backslash (spaces after it included), a conditional that does not name its macro on the same line, more than 6 tested macros, and a tested macro the preprocessor predefines.
- **View 2, simulation:** each changed file is included by a two-line wrapper with a sentinel line. `verilator -E -P` and `verilator -E --dump-defines` run on base and head under every setting of the macros its conditionals test. Each pair must be byte-identical.
- **View 1, synthesis:** for every top of `run.sh --list`, sv2v and then Yosys `hierarchy -check; proc; opt_clean; write_rtlil`; the two netlists must be byte-identical.

Exit 0 means SAME, 1 DIFFERS, 3 a file that does not preprocess on its own.

## How to use it on a move

1. Move the lines verbatim into `hdl/.../<child>.sv`. Start it with `` `default_nettype none ``, and give its parameters no defaults.
2. Add the child's file to the top's row in `syn/yosys/run.sh`, just before the parent's file.
3. Write the map with `scripts/proof_name_map.py`, and a one-line mutant of the child.
4. Run the verdict on the two checkouts:

```sh
nice -n 10 scripts/move_proof_shapes.sh --base ../base --head . \
  --top milan_datapath --child KL_ctr_change_arb --instance u_ctr_arb \
  --map proof/p1.map --mutant proof/p1_mutant.sv --work ../proof-runs
```

Put the work directory on a disk, not on a `/tmp` held in memory: one P1 row at 1x1 writes about 120 MB.

The work directory of each row is kept, with every log, netlist and the list of unproven cells.
A stage-2 refusal that names an untouched file usually means a file breaks the tree's convention.
Every file must start with `` `default_nettype none `` and end with `` `default_nettype wire ``.
The split puts the directive in effect at a module into that module's file, so a file that does not set it inherits the previous file's last one. `` `resetall `` counts as `` `default_nettype wire ``; any other directive between modules stops the run (exit 3).

## How to modify

| What | Where | Takes effect |
|---|---|---|
| A fixed proof line | `scripts/move_proof/preconditions.ys`, `pair.ys`, `solve.ys` | next run; add a self-test arm that the line refuses |
| Tool pins | `YOSYS_VERSION`, `VERILATOR_VERSION` and every `ver=` of the sv2v steps in `.github/workflows/rtl-fast.yml`, read by `scripts/move_proof/tool_pins.sh` | next run |
| A shape | `scripts/move_proof.shapes`; the self-test fails when a row and the builder disagree | next verdict |
| The solver's time | `--timeout` (default 6,600 s per row) | that run |
| ROM generators | `generate_roms` in `syn/yosys/run.sh`, which `--roms` calls | both the gate and the proof |
| The map grammar, the source rules | `MAP_NAME_RE`, `check_sources` in `scripts/move_proof.sh` | next run |
| The comment refusals | the constants at the head of `scripts/comment_proof.sh` | next run |

## Impact

### What PROVEN guarantees

For the shapes of the table, every top output is equal in every cycle. So is every input of every untouched instance, clocks and resets included, and every paired register.
That holds from any state in which paired registers start equal.
`equiv_simple` proves each point from the shared points one step back, and assumes nothing about the point it proves.
Untouched modules and other inputs are equal because their files are byte-identical.

### What it does not guarantee

- **Start state.** A power-up value is refused, not proven. Reset values are logic and are proven.
- **Shapes outside the table.** A generate branch that no row turns on is not compared.
- **Simulation-only code** in a move is covered by the source rules, which keep it unchanged, and by the benches.
- **Trusted tools.** sv2v and Yosys, as in the synthesis gate. `proc`, `flatten`, `memory_map`, `clk2fflogic` and `opt_clean` run before the solver.
- **The top only.** The parent must be a gate top; a leaf parent is not measured.
- **Comment view 2** cannot see a branch that only a header of the same name, found elsewhere in some build, turns on. Its word list is a list: `synthesis` as in `/* synthesis syn_keep */` is not on it, pending the owner of the bitstream flow.

### The self-test

`scripts/move_proof_selftest.sh` runs 109 arms in about three minutes. `--heavy` adds the P1 move on this checkout's datapath, about 25 minutes.

| Arms | What they show |
|---|---|
| 58 fixtures (`scripts/proof_fixtures/move/README.md`) | Every case of both design reviews: B1 to B4, M1 to M6, round 2 M1 and M2 and the minors. h1b stops on exactly its 3 differing bits; h1bok is proven. |
| 7 planted tool faults | A converter at another version, a workflow that pins two, a killed solver, a killed verdict process, a timeout, a failure in the control run, a fresh work directory each run |
| 12 tool mutants | Each fix line removed from a copy of the tool lets its counterexample through: N1, B1, B2, M1, M2, M3, M6, MEMID, round 2 M1, minor 3. Without the lint, round 2 M2 is a tool failure on CI's sv2v and PROVEN with a converter that lowers `$error` to a print |
| 5 driver arms | The table proven in order, a bad row stops the run, no control or a command-line parameter is refused, the table equals the builder's statement |
| 27 comment arms | The cases of section 5 of the design, and view 1 alone blind to simulation-only code |
| 7 heavy P1 arms | P1 proven at split 1x1 (29,407 cells) with its control, and at all-fabric 1x1. A wrong clock, swapped inputs or an empty name map is not proven. A changed clock or input in an untouched instance is refused by stage 12. |

### Cost

Measured on P1 with CI's tool versions, one core per proof, about 2 GB each: a 1x1 row takes 3 to 5 minutes, of which the solve is about 2. The first row adds the control, about 11 minutes in all.
The design measured 8x8 split at 64 minutes with this recipe; a timeout there costs only that row.

### Undo

Delete `scripts/move_proof*`, `scripts/comment_proof.sh`, `scripts/proof_fixtures/move*`, `scripts/proof_fixtures/comment` and this page, and drop `--roms` from `syn/yosys/run.sh`.
No gate calls these tools; the plan's P1+ moves name them as their proof.
