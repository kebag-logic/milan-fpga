# Move proofs

**Level: Developer · HDL simplification P0a-2 · the proof that a verbatim move, or a change of comments only, left the hardware the same**

A verbatim move takes lines out of a top module and puts them, unchanged, in a new child module.
`scripts/move_proof.sh` proves that the top is still the same circuit.
`scripts/comment_proof.sh` proves that a pull request changed comments and nothing else.

Both use Yosys, sv2v and Verilator only. No code of ours reads SystemVerilog as a language.
Every check is a command of those tools, or `diff`, `cmp`, `grep` and `awk` on whole lines.
Both are narrow on purpose. They prove a move of plain logic, and a change of comments in a file that holds no macro.
Anything else ends with exit 1 or a named refusal, never PROVEN, and needs a human review ([what they refuse](#what-they-refuse)).

The method replaces the one of #1122.

## Contents

- **[How it works](#how-it-works)** -- The stages of one proof, the source rules, the name map, the shape table, the control, and the comment check.
- **[How to use it on a move](#how-to-use-it-on-a-move)** -- The commands an author runs, and what to commit.
- **[How to modify](#how-to-modify)** -- Where each fixed line, pin, rule and table lives.
- **[Impact](#impact)** -- What PROVEN guarantees and what it does not, the self-test, and the cost.

## How it works

### One proof

One proof compares the base checkout with the head checkout for one shape.
Each stage is its own process and must write its outputs.
The stage that stops the run decides the exit status: 0 proven, 1 not proven, 2 refused, 3 tool failure.
A refusal is not proven either: the move lies outside what the tool can prove.
Any command that fails outside a checked stage is a tool failure.

The stages run in the order of the first column. The second is the stage number every message of the tool prints.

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
  stubs --> pair["8 pairing, both ways"]
  pair --> solve["9 solve, both ways"]
  solve --> verdict["10 verdict, both ways"]
  verdict --> control["11 control on the mutant"]
```

| Order | Stage | What runs | Failure |
|---|---|---|---|
| 1 | 0 | `yosys -V`, `sv2v --version` and `verilator --version` equal the versions `.github/workflows/rtl-fast.yml` installs, so the proof agrees with CI. A tool missing from `PATH`, or a workflow that pins two versions of one tool, is a tool failure | 2, or 3 |
| 2 | 1 | Each checkout's `syn/yosys/run.sh --emit TOP`. The records are compared as the gate wrote them: the head's must be the base's plus one source, the child's, and exactly one source may change, the parent's. Only then does a row's header go into the one `configs/generated` slot of both | 2, or 3 if a tool fails |
| 3 | 12 | Text rules on the region and on the files it is read with, listed below | 2 |
| 4 | 0b | `verilator --lint-only -Wno-fatal -Werror-USERERROR` with the row's sources, defines, header and parameters, on each side | 2 |
| 5 | 1 | `run.sh --roms DIR`, then one `sv2v` run per side, from the checkout's root with relative paths. The tool splits its text into one file per module, each starting with the `` `default_nettype `` in effect at its `module` line; sv2v v0.0.12, CI's pin, cannot write per-module files itself | 3 |
| 6 | 2 | The module files: no module is defined twice, exactly `TOP.v` differs, only `CHILD.v` is added, none is removed | 2 |
| 7 | 3 | `read_verilog -defer DIR/*.v`, `hierarchy -check -top TOP -chparam ...`, `proc -norom`, under `yosys -E deps.d`. With `-defer` a module is elaborated only with the row's parameters | 3 |
| 8 | 3b | `keep_hierarchy` on every module but the top and the instance's own module, which must be the child; exactly those are flattened, the rest become black boxes | 2 |
| 9 | 4 | Every other file Yosys read (ROM images, `$readmemh` files) has a plain name: one Yosys lists with an escape, such as a space, is refused, not split. A path through a symbolic link is refused. Each name, its path resolved first, is the same on both sides, lies inside the checkout or the work directory, and is byte-identical. Only the module files compared at stage 2 are left out | 2 |
| 10 | 5 | The fixed lines of `scripts/move_proof/preconditions.ys`, inside the parent, on each side; then no constant of the flattened parent may hold a `z` bit | 2 |
| 11 | 6 | The checked map rows as `rename` lines, then `rename -hide w:INSTANCE.*`, then `opt_clean`, on the head side | 2 |
| 12 | 7 | `blackbox` every module, the top included; `write_verilog -noattr -blackboxes`; `cmp` | 2 |
| 13 | 8 | `scripts/move_proof/pair.ys`, twice: the base as gold and the head as gate, then the reverse. `equiv_make`, the pairing assertion, at least one `$equiv` cell | 2 |
| 14 | 9 | `scripts/move_proof/solve.ys` on both pairings at the same time: `equiv_simple -undef -ignore-unknown-cells`, `equiv_remove`, each under the row's timeout. A solver that ignores the timeout's TERM is killed 10 s later. The seconds each solver ran are printed | 1 on timeout, else 3 |
| 15 | 10 | A new process reads each residue: `select -assert-none t:$equiv` | 1 |
| 16 | 11 | The mutant goes through stages 1 to 9, forward; `select -assert-min 1 t:$equiv` on what is left | 2 |

The tool never runs `equiv_induct`, `equiv_struct`, `equiv_opt` or `async2sync`.

### Both directions

`equiv_simple -undef` treats an x of the gold side as a value the gate side may refine.
One direction alone would prove a head that resets a register to 0 where the base resets it to x.
So each proof runs twice, once with each side as gold, and a point is proven only when both runs prove it.
The two solves run in parallel; a row takes the time of the slower one and twice the memory.

### The fixed lines

`preconditions.ys` runs on each side, inside the flattened parent:

- `setattr -set keep 1` on every untouched instance, so no clean-up drops one whose outputs are unused;
- `check -assert`: no second driver, no combinational loop, no undriven wire that is read;
- `memory -nomap`, then `memory_map` of every memory with several read or write ports;
- `select -assert-none w:* a:init %i`: no power-up value on a wire, checked after `memory_map`;
- `clk2fflogic` on everything but the memories, so clocks and resets are data;
- no tri-state buffer, no clocked cell and no inout port left, then `opt_clean`.

After it, `move_proof.sh` refuses any constant of the parent that holds a `z` bit.
The solver would read a `z` as an x, so a change between 0 and `z` could pass as a refinement; tri-state logic is refused instead.

### The source rules (stage 12): plain logic only

The solver reads one view of the design, the one sv2v and Yosys build.
Other readers of the same sources can see what it cannot.
A simulator runs code that synthesis drops.
Vivado reads the SystemVerilog itself (`syn/ooc/milan_datapath_ooc.tcl`) and obeys pragmas in comments, which sv2v deletes.
So the tool proves only a move of plain logic, read the same way by every reader, and refuses the rest.

The region is the lines removed from the parent, the child's file and the parent's new lines.
`scripts/move_proof/line_context.awk` marks each line with its context: whether it starts inside a block comment, and the conditional directives around it.
It refuses a file that ends inside a conditional or a comment, or holds a conditional it cannot follow, such as one that names its macro on the next line.

| Rule | Why |
|---|---|
| Every removed line is in the child, unchanged, in order and in the same context. | The move is verbatim. |
| No moved or new line sits inside a conditional or a block comment. | The macros a conditional tests may be set otherwise where the child is read, and a simulator reads the other branch of `SYNTHESIS`. |
| No moved or new line holds a directive or a macro: no backtick. The child's only directives are its first line, `` `default_nettype none ``, and an optional last `` `default_nettype wire ``. | Its meaning depends on the macros defined where it is read, which the tool does not establish. |
| No moved or new line holds code only a simulator runs: a word of `SIMULATION_WORDS` (`initial`, `final`, assertions, `force`, `wait`, `fork` and the rest), a system task or function other than a constant one such as `$clog2` or `$bits`, a delay, or `->`. | The solver cannot see it. So a moved check, a print, `$readmemh` and the initial contents of a memory are refused. |
| A new line also holds no block comment, attribute, event control (`@`) or case equality, and no word of `NEW_LINE_WORDS`, which opens procedural or generate code. The parent's new lines declare no module; a new line of the child that holds `=` is a `localparam`, so a child parameter has no default. | A new line may declare, connect, assign and instantiate, and nothing else. What it does is synthesis logic, which the solver compares; a new instance is unpaired and refused at stage 8. |
| The parent's added lines sit in one hunk. The child starts with `` `default_nettype none `` and declares one module. | The shape of a move. |
| The parent, on either side, and the child hold no vendor pragma: `pragma`, `synopsys`, `translate_off`, `translate_on`, `full_case` or `parallel_case` as a word in any case, or a comment whose first word is `synthesis`. The list is `scripts/move_proof/pragmas.sh`, shared with the comment proof. | Vivado obeys them, and the solver never sees one. |
| No file that either record reads holds `translate_off` or `translate_on`. `verilator -E` on the record lists the files, headers included (`scripts/move_proof/included_files.awk`). | The switch lasts until the next pragma, which may sit in another file, so it can hide the child's file. |
| The files the parent includes, at any depth, are the same files with the same bytes on both sides, and each closes every conditional and comment it opens. | One header can open a conditional that a later one closes around the moved lines; both tools accept that. |

A plain line moved into the child is then read as the same text on both sides, whatever the macros where it sits.
The new lines are printed for the reviewer.

### The name map

The map is the file `scripts/proof_name_map.py` reads: per row, the parent's name, then its path in the head.
A `#` starts a comment, on a line of its own or after a row.

```text
# KL_ctr_change_arb moved into u_ctr_arb
pp_ctr_rr_r             u_ctr_arb.pp_ctr_rr_r
pp_ctr_event_pick.pick  u_ctr_arb.pp_ctr_event_pick.pick   # a register inside a named block
```

The tool reads it as data and writes the Yosys lines itself. A name is what `proof_name_map.py` reads: identifiers joined by dots, each with optional generate indexes such as `g_lane[2]`. The tool refuses a row that is not two such names, a child path outside the instance, a parent name inside it, and a name used twice.
Before each `rename`, `select -assert-none` asserts that the parent name is free on the head side, so it cannot be a top port.
`rename` itself refuses an existing name. That covers a `[` in a name, which `select` reads as a character class.
For a renamed memory the tool sets `MEMID` to the new name, and nothing else.

A checked row can only rename a net, cell or memory inside the child. That adds a pair the solver must prove.

### The shape table

A configuration is a header directory and a set of top parameters. `scripts/move_proof.shapes` holds one row per shape: a name, the header (`-` for the record's own), the solver's timeout in seconds, and the parameters.

- The gate's own shape, `run.sh`'s record as written at the module's defaults, in both placements.
- Every `configs/*.yaml` in both placements. Each row has the integer parameters `endstation_builder.datapath_params()` states. `milan_soc.py` binds the same values.

`scripts/move_proof_shapes.sh` reads every row first, the last one included when it has no newline, and refuses a row with fewer than three fields, a bad name, header or timeout, or a name used twice.
Then it runs one proof per row, in order, and stops at the first that is not proven.
`--list-rows` prints the rows as it read them; the self-test compares that list with the builder's.
The 8x8 rows are last. The control runs with the first row; what it shows does not depend on the shape.
Only `ALL ROWS PROVEN: 12 of 12` over the default table is the verdict of a move.

Stage 0b refuses, by name, a shape that the design's own guards reject: a header with the wrong `N_STREAMS` stops there. CI's sv2v keeps those `$error` guards, so without the lint the build would stop too, as a tool failure; a converter that lowers `$error` to a print, as v0.0.13 does, would let the shape through. The lint is a backstop: no guard covers a parameter such as the slot count, so the table is what makes a shape real.

### The control

The author commits a mutant: a copy of the child with exactly one line changed, inside the head checkout.
The solver must leave at least one cell of it unproven.
A mutant that fails to convert, a killed tool, or a timeout fails the control (exit 2); none of them is a refusal by the solver.

### Comment-only pull requests

`comment_proof.sh` takes two clean checkouts and git's list of changed paths.

- **Refused (exit 2):** any changed path that is not a modified `.sv`, `.svh`, `.v` or `.vh` file of an unchanged mode. That covers renames, additions, deletions, submodules and links.
- **Refused for macro state:** a changed file that any `` `include `` of either checkout names, and a changed file that holds a backtick anywhere, even in a comment, except a `` `default_nettype `` or `` `timescale `` line of its own, which must stay the same. A directive or a macro makes the text depend on the macros defined where the file is read, by the files before it in a build or by the file that includes it, and the tool does not establish that state.
- **Refused for other readers:** a vendor pragma (the list of `scripts/move_proof/pragmas.sh`), a changed `//!` line, and a line ending in a backslash, spaces after it included.
- **View 2, simulation:** each changed file is included by a two-line wrapper with a sentinel line. `verilator -E -P` runs on base and head, and the two texts must be byte-identical. The sentinel must survive, so a comment left open is refused.
- **View 1, synthesis:** for every top of `run.sh --list`, sv2v and then Yosys `hierarchy -check; proc; opt_clean; write_rtlil`; the two netlists must be byte-identical.

Exit 0 means SAME, 1 DIFFERS, 3 a file that does not preprocess on its own.

## How to use it on a move

1. Move the lines verbatim into `hdl/.../<child>.sv`. Start it with `` `default_nettype none ``, and give its parameters no defaults.
2. Add the child's file to the top's row in `syn/yosys/run.sh`, just before the parent's file.
3. Write the map by hand, one row per register and memory of the moved lines; [p1.map](../../scripts/proof_fixtures/move_p1/p1.map) is a full example. Write a one-line mutant of the child.
4. Run the verdict on the two checkouts:

```sh
nice -n 10 scripts/move_proof_shapes.sh --base ../base --head . \
  --top milan_datapath --child KL_ctr_change_arb --instance u_ctr_arb \
  --map proof/p1.map --mutant proof/p1_mutant.sv --work ../proof-runs
```

One proof runs on any fixture, which shows the output of every stage in seconds:

```sh
f=scripts/proof_fixtures/move/ok_control
scripts/move_proof.sh --base $f/base --head $f/head --top p --child c --instance u_c \
  --map $f/map --mutant $f/head/mutant/c.sv --gate gate --work ../proof-runs
```

Put the work directory on a disk, not on a `/tmp` held in memory: one P1 row at 1x1 writes about 120 MB.

The work directory of each row is kept, with every log, netlist and the list of unproven cells of each direction (`proof/` forward, `reverse/` with the head as gold).
A stage-2 refusal that names an untouched file usually means a file breaks the tree's convention.
Every file must start with `` `default_nettype none `` and end with `` `default_nettype wire ``.
The split puts the directive in effect at a module into that module's file, so a file that does not set it inherits the previous file's last one. `` `resetall `` counts as `` `default_nettype wire ``; any other directive between modules stops the run (exit 3).

## How to modify

| What | Where | Takes effect |
|---|---|---|
| A fixed proof line | `scripts/move_proof/preconditions.ys`, `pair.ys`, `solve.ys` | next run; add a self-test arm that the line refuses |
| Tool pins | `YOSYS_VERSION`, `VERILATOR_VERSION` and every `ver=` of the sv2v steps in `.github/workflows/rtl-fast.yml`, read by `scripts/move_proof/tool_pins.sh` | next run |
| A shape, or its timeout | `scripts/move_proof.shapes`; the self-test fails when a row and the builder disagree | next verdict |
| The timeout of one proof | `move_proof.sh --timeout` (default 6,600 s); the driver takes it from the table only. `KILL_AFTER` is the grace before a solver that ignores TERM is killed | that run |
| ROM generators | `generate_roms` in `syn/yosys/run.sh`, which `--roms` calls | both the gate and the proof |
| The map grammar, the source rules | `MAP_NAME_RE`, `SIMULATION_WORDS`, `NEW_LINE_WORDS`, `PURE_FUNCTIONS`, `DELAY_KEYWORDS` and `check_sources` in `scripts/move_proof.sh`; `scripts/move_proof/line_context.awk` and `included_files.awk` | next run |
| The input names of stage 4 | `INPUT_NAME_RE` and `read_names` in `scripts/move_proof.sh` | next run |
| The pragma list | `scripts/move_proof/pragmas.sh`, read by both tools | next run |
| The comment refusals | `PLAIN_DIRECTIVE_RE` and the `refuse_` functions of `scripts/comment_proof.sh` | next run |
| A fixture case | `scripts/proof_fixtures/move_cases_circuit.py` or `move_cases_sources.py`, then `make_move_fixtures.py`, as [the fixture table](../../scripts/proof_fixtures/move/README.md) says | next self-test, which fails until the tree is written again |

## Impact

### What they refuse

Each refusal names its rule; the move or the comment change then needs a human review, as before these tools.

- **Vendor pragmas**, in the parent, the child or a changed file, and a translate pragma in any file a record reads: Vivado obeys them and the solver never sees them.
- **Conditionals, directives, macros and includes** in the region or in a changed file, a header that does not close what it opens, and a changed file that another file includes: their text depends on macro state the tools do not establish.
- **Code only a simulator runs**, in the region: checks, prints, assertions, delays, `initial` blocks, `$readmemh` and the initial contents of memories.
- **Inputs it cannot compare by name:** a file name Yosys escapes, a path through a symbolic link, a file outside the checkout and the work directory.
- **Tri-state logic and power-up values** of registers (stage 5), and every shape, map and record rule of the stages above.

A refusal is the safe answer: a narrower tool proves fewer moves, and never a wrong one.

### What PROVEN guarantees

For the shapes of the table, in the synthesis view, every top output is the same in every cycle, bit for bit, an x only where the other side has an x.
So is every input of every untouched instance, clocks and resets included, and every paired register.
That holds from any state in which paired registers start equal.
`equiv_simple` proves each point from the shared points one step back, in both directions, and assumes nothing about the point it proves.
Untouched modules and other inputs are equal because their files are byte-identical.
Beyond the synthesis view, the source rules make the region plain logic, read as the same text on both sides, with no pragma, conditional or code that only a simulator runs. No simulator and no vendor tool is run.

### What it does not guarantee

- **Start state.** A power-up value of a register is refused, not proven. A memory kept as a memory cell may have initial contents only outside the region: they are its `INIT` parameter, which pairing compares, so equal contents are proven and different ones refused. Reset values are logic and are proven.
- **x as the solver models it.** `-undef` follows synthesis: a mux with an x select gives x. A four-state simulator merges the two inputs instead, so a design that depends on x in simulation can still differ there.
- **Shapes outside the table.** A generate branch that no row turns on is not compared.
- **Text rules.** The source rules read text, so they refuse more than they must. They trust Verilator's preprocessor to list the headers, as they trust sv2v and Yosys to build the netlist.
- **Trusted tools.** sv2v and Yosys, as in the synthesis gate. `proc`, `flatten`, `memory_map`, `clk2fflogic` and `opt_clean` run before the solver.
- **The top only.** The parent must be a gate top; a leaf parent is not measured.
- **Comment proof.** It covers only files with no macro state; a comment change anywhere else is refused.

### The self-test

`TMPDIR=/a/disk scripts/move_proof_selftest.sh` runs 169 arms in 2 to 10 minutes, depending on the load of the host. `--heavy` adds the P1 move on this checkout's datapath, about 10 minutes more, and copies the whole checkout under `$TMPDIR`.

| Arms | What they show |
|---|---|
| 1 regeneration arm | The committed fixtures are byte for byte, link for link and mode for mode what `make_move_fixtures.py` writes |
| 91 fixtures ([the fixture table](../../scripts/proof_fixtures/move/README.md)) | Every planted difference is refused or not proven, and every correct move is proven: the solver's cases, x and z in both directions, the map, memories, records, source rules, simulation-only code, vendor pragmas, headers, ROM names and paths, and shapes. h1b stops on exactly its 3 differing bits; h1bok is proven |
| 10 planted tool faults | A converter at another version, no Yosys or no sv2v on `PATH`, a workflow that pins two versions, a killed solver, a killed verdict process, a timeout, a solver that ignores the timeout's TERM, a failure in the control run, a fresh work directory each run |
| 24 tool mutants | Each fix line removed from a copy of the tool lets its counterexample through, such as the keep line, `check -assert`, the init line, `-undef`, the pairing assertion, the input compare, path resolution, the z check, the reverse verdict, the record compare before the header, the line contexts, the moved-line and new-line rules, the translate and pragma rules, the header rule and the input-name rules |
| 13 driver arms | The table proven in order, the last row read without a newline, a bad, duplicate or short row refused, the record's own header, a changed record refused under any header, no control or a command-line parameter or timeout refused, a failure of the driver itself as a tool failure, and the driver's own rows equal to the builder's statement |
| 30 comment arms | The comment cases of the design; a file with a macro, a conditional split over two lines in a header, and headers that pass macro state out to their caller or read it in, all refused; view 1 alone blind to simulation-only code, and the macro-state rules removed letting a changed header through |
| 7 heavy P1 arms | P1 proven at split 1x1 (29,407 cells) with its control, and at all-fabric 1x1. A wrong clock, swapped inputs or an empty name map is not proven. A changed clock or input in an untouched instance is refused by stage 12 |

### Cost

Measured on P1 with CI's tool versions, twice: the first run solved forward only, the second both directions at once.
The whole table took 2 hours 36 minutes in the second run, on two cores, and one solver peaked at 4.7 GB.
A 1x1 row takes 3 to 6 minutes, of which the solve is about 2; the first row adds the control.
Each row's timeout in the table is twice the longest solve of that row below, rounded up to a minute, and at least 600 s.

| Row | First run, forward (s) | Second run, forward (s) | Second run, reverse (s) | Timeout (s) |
|---|---|---|---|---|
| gate-fabric | 276 | 133 | 132 | 600 |
| gate-split | 131 | 150 | 156 | 600 |
| arty_current-split | 113 | 76 | 82 | 600 |
| arty_current-fabric | 147 | 95 | 89 | 600 |
| ax7101_1x1_tdm8-split | 148 | 94 | 100 | 600 |
| ax7101_1x1_tdm8-fabric | 208 | 143 | 138 | 600 |
| arty_4x4-split | 921 | 299 | 313 | 1,860 |
| arty_4x4-fabric | 784 | 420 | 428 | 1,620 |
| arty_8ch-split | 966 | 410 | 408 | 1,980 |
| arty_8ch-fabric | 1,093 | 480 | 452 | 2,220 |
| ax7101_8x8-split | 3,261 | 1,758 | 1,710 | 6,540 |
| ax7101_8x8-fabric | 4,832 | 3,898 | 4,013 | 9,720 |

### Undo

Delete `scripts/move_proof*`, `scripts/comment_proof.sh`, `scripts/proof_fixtures/` and this page, and drop `--roms` from `syn/yosys/run.sh`.
No gate calls these tools; the plan's P1+ moves name them as their proof.
