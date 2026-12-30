# Move proofs

**Level: Developer · HDL simplification P0a-2 · the proof that a verbatim move, or a change that must keep the design (a comment-only change, for one), left the hardware the same**

A move takes logic out of a top module and puts it in a new child module.
`scripts/move_proof.sh` proves that the top is still the same circuit.
Without a child it proves the same of a change that must keep the design, such as a change of comments.

PROVEN comes only from netlists that a standard reader elaborates and Yosys compares.
The reader is sv-elab, a Yosys plugin built on slang, pinned by commit.
No code of ours reads SystemVerilog. One text rule may refuse a change; nothing textual can prove one.

The method replaces the one of #1122, and the text layer and the comment proof of earlier rounds of #1130.

## Contents

- **[How it works](#how-it-works)** -- The stages of one proof, the inputs, identity, the netlist checks, the map, the shape table and the control.
  - [One proof](#one-proof) -- The stages of one run, what each checks, and which exit status it stops with.
  - [The reader](#the-reader) -- The one sv-elab option line every netlist comes from, and why each option is there.
  - [The inputs](#the-inputs) -- Which files a proof reads, and which ones it refuses.
  - [Identity: what stays a black box](#identity-what-stays-a-black-box) -- How an untouched instance is shown to be unchanged, and what happens when it is not.
  - [A child inside a generate block](#a-child-inside-a-generate-block) -- The path that names it, and the rows the caller must name because their shape builds no child.
  - [The netlist checks](#the-netlist-checks) -- The cells the solver would skip or misread, and the lines that refuse them.
  - [Both directions](#both-directions) -- Why every proof runs twice, with the sides swapped.
  - [The name map](#the-name-map) -- The file that pairs each moved register with its old name, and how a row is checked and names its shapes.
  - [The shape table](#the-shape-table) -- The 12 configurations a verdict covers, and the rule that all of them must pass.
  - [The control](#the-control) -- The faulty copy of the child that the solver must refuse.
  - [The text rule](#the-text-rule) -- The four strings that refuse a change because Vivado may read them otherwise.
- **[How to use it](#how-to-use-it)** -- The commands an author runs, for a move and for a change that keeps the design.
- **[How to modify](#how-to-modify)** -- Where each fixed line, pin, rule and table lives.
- **[Impact](#impact)** -- What PROVEN guarantees and what it does not, the self-test and the cost.
  - [What PROVEN guarantees](#what-proven-guarantees) -- The claim line, and what it says about outputs, registers and inputs.
  - [What it does not guarantee](#what-it-does-not-guarantee) -- The readers, builds, shapes and dead logic that a proof leaves out.
  - [The self-test](#the-self-test) -- The arms, what each group shows, and how long they take.
  - [Cost](#cost) -- The solver's time and the timeout of each row.
  - [Undo](#undo) -- What to delete to take the kit out.

## How it works

### One proof

One proof compares the base commit with the head commit for one shape.
The stage that stops the run decides the exit status: 0 proven, 1 not proven, 2 refused, 3 tool failure.
A refusal is not proven either: the change lies outside what the tool can prove, and a human reviews it.
Every message names its stage.

```mermaid
flowchart LR
  tools["tools"] --> commits["commits"]
  commits --> record["record"]
  record --> lint["images, lint"]
  lint --> inputs["inputs"]
  inputs --> elab["elaboration, inout"]
  elab --> ident["identity"]
  ident --> net["netlist"]
  net --> map["map"]
  map --> pair["pairing, both ways"]
  pair --> solve["solve, verdict"]
  solve --> control["control"]
```

| Stage | What runs | Stops with |
|---|---|---|
| tools | `yosys -V` and `verilator --version` equal the versions `.github/workflows/rtl-fast.yml` installs. The loaded plugin's `slang_version` equals both commits of `scripts/move_proof/sv_elab.pin` | 2; 3 for a missing tool |
| commits | Both checkouts are clean. `git diff --raw` between the two commits: a move adds the child's file, modifies the parent's and may modify the gate; a change that keeps the design only modifies files. Only regular files. The one text rule (below) | 2 |
| record | Each side's `syn/yosys/run.sh --emit TOP`. The defines and include directories are equal. A move's head reads the base's sources plus the child's file, in the base's order; any other head reads the base's sources. Only then does a row's header go into the record's one `configs/generated` slot | 2 |
| images, lint | `run.sh --roms DIR [--config NAME]` writes the images and their bindings, as the SoC build binds them. Each bound image is a non-empty regular file, and no two of one top are equal. Verilator 5.050 `--lint-only -Wall --MMD` with the row: an `UNDRIVEN` or `UNUSEDSIGNAL` warning the head has and the base lacks refuses | 2 |
| inputs | The lint's dependency list, the files its preprocessor read, is each side's input list, and sv-elab reads a copy of those files alone (below) | 2 |
| elaboration, inout | `read_slang` with `scripts/move_proof/reader.f`, the record, the row's parameters and the images, then `hierarchy -check`. An elaboration error refuses. An inout port anywhere below the top, black boxes included, is not proven | 2; 1 for an inout |
| state | The bits of registers, latches and memories of each side's whole design, before anything is cleaned. The head may hold no more than the base | 2; 3 if the report is cut |
| identity | Per instance of the top, the netlist of its module and everything below it, byte for byte or under canonical internal names (below). The instances the head adds and removes are listed; a list that cannot be read is refused | 2; 3 if the renaming fails |
| netlist | The matched instances become black boxes; `keep` on every other instance and state element; `flatten`; `checks.ys`, then `preconditions.ys` | 2 |
| map | A move's checked map rows as `rename` lines, `rename -hide` of the rest of the child, `opt_clean` | 2 |
| pairing | `pair.ys`, twice: the base as gold, then the head as gold. Every named cell pairs, also one whose own name ends in `_gold` or `_gate`, the suffixes Yosys gives an unpaired cell; a name that ends in two of them, such as `u_box_gate_gate`, is refused. At least one `$equiv` cell exists. The ports of the top and of every black box are then compared with the base's, by name, direction and width | 2 |
| solve, verdict | `solve.ys` on both pairings at once under the row's timeout; a new process reads each residue, and the list of unproven cells must exist and be empty | 1; 3 if a solver fails or the list is missing |
| control | A move's mutant goes through elaboration to the solver; at least one cell must be left unproven | 2 |

The verdict prints both commits, each side's input count and the sha256 of its input list, the Yosys, sv-elab and slang revisions, the plugin's sha256, the sha256 of every image and the claim line.

### The reader

`reader.f` is the one reader line: `--keep-hierarchy --single-unit --allow-use-before-declare --error-limit 0`.
`--single-unit` reads the files as Vivado, Verilator and the gate do: macros carry across files.
`milan_datapath.sv` uses names before it declares them, so the reading is relaxed; #1140 removes that.
sv-elab defines `SYNTHESIS`, as Vivado does. No ignore option is passed, so a delay or a run-time `$fatal` outside `ifndef SYNTHESIS` stops the row.

### The inputs

Each side's input list is the lint's dependency list, less Verilator's own files: every source and header the preprocessor read.
Each must be a committed file inside the checkout, reached by a plain path, through no link that leaves it.
A file that git ignores, a new file and a file outside are refused.

sv-elab reads a copy that holds the listed files alone.

Every changed file but the gate must be on the head's list: a change the row does not read would be proven without being looked at.

### Identity: what stays a black box

Yosys lists the module of every instance in the top.
For each, it runs `hierarchy -top` on that module and writes it with everything below. So a difference two levels down unmatches the instance, whatever its name.
Source positions are dropped, internal names numbered afresh and dead logic dropped first, because these shift behind a changed parent; the line `autoidx`, a counter of the writing process, is left out.
An instance whose written netlist is byte-identical on both sides becomes a black box.

The numbers can still move while the netlist stays the same.
The reader numbers its internal names with one counter that runs through the instances, so a parent with a few muxes less, or a child that stands elsewhere, moves the numbers of the instances behind it.
Names sort as text, `$procmux$10` before `$procmux$8`, so the order moves too.
Yosys therefore writes an instance that differs in bytes once more, on both sides, with the names the reader gave, and `scripts/move_proof/canonical_names.py` replaces them:

- Each internal wire and cell gets a label from the text of every item that uses it, and the labels of its neighbours refine it until each label is its own. The names are numbered in label order and the items sorted.
- The replacement is one for one on each side, and the two results are compared byte for byte. So only equal netlists match, whatever the labels are, as long as every use of a name is replaced and a name means nothing outside its module.
- The script checks both. One tokenizer finds the names and replaces them. Before it writes, it puts every name back, cutting the words by itself: this must give the lines it read, and no replaced name may be left. An internal name on a port, of a module or of a cell, or in the place of a parameter's or an attribute's own name is an error, and so is a line that is not words and spaces, a tab for one. An error ends the run with exit 3, never with a kept instance.
- Two names that end with one label cannot be told apart, and neither can the names of a module that needs more than 500 rounds of refinement (the 8x8 datapath's need up to 56). Nothing is written then, and the instance is flattened.
- Declared names, ports, module names, cell types, memory names, parameters, attributes, contents and the order of the bits in a port are compared as written. The netlist format marks an internal name with a dollar sign. A source name that itself starts with one, `\$5 `, is kept as written, because the reader quotes it in the wire's `hdlname` attribute; on a port it is an error.

An instance that matches neither way is flattened and compared.
The report names each instance that did not match byte for byte: `the same after renaming its internal names`, `flattened, its netlist changed`, `flattened, its internal names cannot be told apart` (not compared), or `no longer in the top` (one that moved into the child). `identity.lst` in each side's directory has a line for every one.
A move may add exactly one instance to the top, the child; a change that keeps the design adds none. Any other new instance in the top is refused, even one with no output.
An instance inside a generate loop of the top has an index in its name, which the tool does not hand Yosys, and is refused.

### A child inside a generate block

A move may take logic out of a generate block and leave the child there.
`--instance` is then the path of names to it, such as `g_block.u_child`, and the map's second column starts with that path.
The path must name the one instance the head adds; a path with an index is refused.
Give the block a name of its own. A block without one has the language's default name, such as `genblk1`, and a path through it works. But that name moves when a block is added before it, and the row is then refused.

A shape whose generate condition leaves that block out builds no child.
The tool never decides that this is right: the caller names each such row, with `--no-child-in ROW` for the shape table or `--expect-child no` for one row.

| Row | The child is there | The child is missing |
|---|---|---|
| not named | proven as a move | refused |
| named | refused | proven as a kept design |

A kept design has no child, so the map has nothing to rename and no mutant can be judged.
What the top builds instead of the child must still be the base's circuit, and the same instances.
The control runs with the first row that has the child, and at least one row must have it.
The `PROVEN` line of each row ends with the proof it was: `a move, ... in the top` or `a kept design, no ... in this shape, as the caller states`.
The driver's last line counts the rows proven without the child from those lines.

### The netlist checks

`checks.ys` runs right after `flatten`, before any memory pass:

- no `$meminit` or `$meminit_v2`: a memory with contents, from an image or an initial block;
- no `init` attribute on any wire: a power-up value is refused, before `memory_dff` can fold the one of a memory's read register into the memory cell;
- no `$print`, `$check` or formal cell: the solver skips each one silently.

`preconditions.ys` follows:

- `check -assert`: no second driver, no combinational loop, no undriven wire that is read;
- `memory -norom -nomap`, then `memory_map` of every memory with several read ports, which the two sides may number in another order;
- `clk2fflogic`, so clocks and resets are data;
- no tri-state buffer, no clocked cell and no gate-level cell left, then `opt_clean`.

`-norom` keeps a constant table a `$bmux` cell that the solver reads bit by bit.
Without it, the table becomes a ROM that the solver skips.
A memory left as a memory cell is shared by name in the pairing, with a `$equiv` on each of its inputs.
Every assertion line of both scripts has a planted netlist in `scripts/proof_fixtures/planted` that fires it, because sv-elab at its pin cannot make several of those cells.

The tool also counts the state of each side: the bits of the registers, latches and memories of the whole design, every instance included.
It counts right after the elaboration. The clean-up before the identity check drops a register nobody reads, so an untouched module that gained one would look unchanged after it.
A register nobody reads drives nothing, so the solver has no point on it, and a `lint_off` comment hides it from the lint.
A move takes state along and makes none, so a head with more bits than the base is refused.

### Both directions

`equiv_simple -undef` treats an x of the gold side as a value the gate side may refine.
So each proof runs twice, once with each side as gold, at the same time.
A point is proven only when both runs prove it.

### The name map

The map of a move is the file `scripts/proof_name_map.py` reads: per row, the parent's name, then its path in the head.
A `#` starts a comment.

```text
pp_ctr_rr_r   u_ctr_arb.pp_ctr_rr_r   # a register the move renamed
```

The tool checks each row before it becomes a Yosys line: two names of a fixed character set, the second inside the instance, the first outside, no name twice.
So a row such as `u_c.r;delete` is refused.
A free-name assertion and `rename` follow; for a memory, `MEMID` is set to the new name.
An index such as `g_lane[0]` means that one name, though a Yosys selection would read its brackets as a set of characters: `g_lane0.q` is another name.
After the map, every parent name in use must exist in the base, so a row about nothing refuses the run.

Some names exist only in some shapes, as a register in a generate block does.
The row of such a name has a third column, the shapes it is for:

```text
g_split.beat_r   u_maps.g_split.beat_r   only:*-split
```

A shape is a row name of the shape table, `*` stands for any text, and commas separate several.
In a shape the row is for, the row is used: the parent name must exist in the base and the child's name in the head, or the run is refused.
In every other shape the child's name must be absent; if it is there, the run is refused with `a map row for other shapes, or a wrong --shape`.
A name has one row: two rows with the same child's name or the same parent's name are refused, also when their shapes never meet.
`scripts/move_proof_shapes.sh` refuses a pattern that matches no row with the child, so over the whole table no row goes unread.
A run of one row has no table to ask, so it does not refuse a pattern that is misspelt.

### The shape table

`scripts/move_proof.shapes` holds one row per shape: a name, the header (`-` for the record's own), the solver's timeout in seconds, and the top parameters.
The rows are the gate's own record in both placements, and every `configs/*.yaml` in both placements, with the parameters `endstation_builder.datapath_params()` states.
`scripts/move_proof_shapes.sh` checks every row first, then runs one proof per row and stops at the first that is not proven.
The 8x8 rows are last. A move's control runs with the first row that has the child.
Only `ALL ROWS PROVEN: 12 of 12` over the default table is the verdict of a change.
A refused, timed-out or unelaborated row makes the change not proven.

### The control

The author of a move writes a mutant: a copy of the child with exactly one line changed.
The solver must leave at least one of its cells unproven.
A mutant that does not elaborate, a killed tool or a timeout fails the control (exit 2).
A change that keeps the design has no child, so it has no control.

### The text rule

A fixed-string search over the raw bytes of every changed file, the gate's script excepted: `translate_`, `full_case`, `parallel_case` and a backslash.
It knows no comments, strings or lines, and it can only refuse.
Vivado may read those otherwise than sv-elab does.

## How to use it

Run the tool from the head's checkout, with the base's checkout at `../base`.
The proved head holds the change alone: for a move, the child's new file, the parent's file and the gate's file list.
The map and the mutant are not part of either commit, so they sit outside both, in `../proof`.

1. Move the lines into `hdl/.../<child>.sv` and add its file to the top's row in `syn/yosys/run.sh`, before the parent's. Commit.
2. Write the map by hand, one row per register and memory the move renamed; [p1.map](../../scripts/proof_fixtures/move_p1/p1.map) is an example. Name the shapes in the row of a name that only some of them build. Write a one-line mutant of the child.
3. Build the plugin once, from the pinned commit (it fetches the source); a build takes a few minutes:

```sh
scripts/move_proof/build_sv_elab.sh
```

4. Check one row first, the gate's own record, in a few minutes:

```sh
nice -n 10 scripts/move_proof.sh --base ../base --head . --top milan_datapath \
  --child KL_ctr_change_arb --instance u_ctr_arb --map ../proof/p1.map --mutant ../proof/p1_mutant.sv \
  --work ../proof-runs
```

   When the map names shapes, add `--shape` with the row's name, here `--shape gate-fabric`.
   This run does not compare that name with the shape table; a wrong one is refused only when a row of the map gives it away.

5. Run the verdict, every row of the shape table, in about three hours:

```sh
nice -n 10 scripts/move_proof_shapes.sh --base ../base --head . --top milan_datapath \
  --child KL_ctr_change_arb --instance u_ctr_arb --map ../proof/p1.map --mutant ../proof/p1_mutant.sv \
  --work ../proof-runs
```

For a child inside a generate block, give its path and name every row whose shape leaves the block out:

```text
  --instance g_block.u_child ... --no-child-in gate-split --no-child-in arty_current-split
```

For a change that keeps the design, leave out the child, the instance, the map and the mutant.
One row of a comment change in `milan_datapath`:

```sh
nice -n 10 scripts/move_proof.sh --base ../base --head . --top milan_datapath --work ../proof-runs
```

Its verdict is `scripts/move_proof_shapes.sh` with the same options. Run it for every top that reads a changed file.

The verdict binds to the two commits it prints.
A pull request whose last commits add more, such as generated files, cites the proved commit; its review checks that no later commit changes a file on the head's input list.
Put the work directory on a disk, not on a `/tmp` held in memory.
Each row's directory is kept, with every log, netlist, input list and the unproven cells of each direction (`proof/` forward, `reverse/`).

The self-test needs no setup beyond CI's tools on `PATH` and the plugin:

```sh
scripts/move_proof_selftest.sh
```

## How to modify

| What | Where | Takes effect |
|---|---|---|
| A netlist check or fixed line | `scripts/move_proof/checks.ys`, `preconditions.ys`, `pair.ys`, `solve.ys`; the `keep` lines and the black-box count in `side_netlist`, the hide line in `map_side` and the map's lines in `write_map_script`, all in `scripts/move_proof.sh` | next run; add a fixture that fires it, or a planted netlist for an assertion line, and a tool mutant that removes it |
| What counts as state | `scripts/move_proof/state_bits.py` | next run |
| The reader line | `scripts/move_proof/reader.f` | next run |
| The reader's pin | `scripts/move_proof/sv_elab.pin`; `build_sv_elab.sh` builds it against CI's Yosys | next run, after a rebuild |
| Tool pins | `YOSYS_VERSION` and `VERILATOR_VERSION` in `.github/workflows/rtl-fast.yml`, read by `scripts/move_proof/tool_pins.sh` | next run |
| The input rules | `list_inputs`, `refuse_unread_changes` and `check_inputs` in `scripts/move_proof.sh` | next run |
| A shape, or its timeout | `scripts/move_proof.shapes`; the self-test fails when the rows and the builder disagree | next verdict |
| Images | `generate_roms` and the bindings in `syn/yosys/run.sh`, which `--roms` writes | both the gate and the proof |
| The text rule | `VENDOR_STRINGS` in `scripts/move_proof/sides.sh` | next run |
| How internal names are labelled, and what is never renamed | `scripts/move_proof/canonical_names.py`; `canonical_arms` in the self-test holds each rule | next run |
| Which rows hold the child, and the path's grammar | `check_expect_child`, `check_new_instances` and `INSTANCE_RE` in `scripts/move_proof.sh`; `check_childless` in `scripts/move_proof_shapes.sh` | next run |
| The map grammar, the lint codes | `MAP_NAME_RE` and `LINT_CODES_RE` in `scripts/move_proof.sh` | next run |
| The map's column of shapes | `scripts/move_proof/map_shapes.sh`, and `_SHAPES` in `scripts/proof_name_map.py`; `check_map_shapes` in `scripts/move_proof_shapes.sh` | next run |
| A fixture case | `scripts/proof_fixtures/move_cases_*.py`, then `make_move_fixtures.py`, as [the fixture table](../../scripts/proof_fixtures/move/README.md) says | next self-test |
| This page's commands | the `sh` blocks above; `scripts/move_proof_selftest.sh --docs` runs each as written | next docs run |

## Impact

### What PROVEN guarantees

The claim line, printed with every verdict:

> netlist semantics as sv-elab reads the sources with the fixed reader line, use before declaration allowed, the record's defines and SYNTHESIS defined; not Vivado's reading; prints, checks, delays and x in a simulator are never claimed; builds with other defines, without SYNTHESIS among them, are not covered

For every shape of the table, every top output is the same in every cycle, an x only where the other side has one.
So is every input of every black box, clocks and resets included, and every paired register and kept instance.
That holds from any state in which paired registers start equal.
`equiv_simple` proves each point from the shared points one step back, and assumes nothing about the point it proves.
The inputs are the committed files on each side's input list, the only ones sv-elab can read, and the images whose sha256 the verdict prints.

### What it does not guarantee

- **Other readers.** Vivado's own reading, a simulator's prints, checks and delays, and four-state x are outside the claim.
- **Other defines.** Code under a macro the record does not set is read by no row, so a change there is proven for these builds and says nothing of others. The benches' define set, without `SYNTHESIS`, does not elaborate at this pin (14 procedural `$error` in gPTP files), so it is not covered.
- **Start state.** A power-up value and a memory with contents in the compared part are refused, not proven. Inside a black box both sides are the same netlist, contents included.
- **Shapes outside the table.** A generate branch no row turns on is not compared.
- **Other tops.** A proof is of one top. A changed file another top reads is proven for that top only when it is run for it.
- **Unnamed dead logic.** Output-less logic inside the child, or below a changed instance, that has no paired name is not compared; an output-less instance the head adds to the top is refused, and so is a head with more bits of state. The count is a total: a dead register that replaces another one of its size is not seen.
- **Every correct move.** An untouched instance is kept when only the reader's numbering of it moved. It is still flattened when two of its internal names cannot be told apart, or when a changed parent makes the reader write it otherwise, with another cell for one. The same holds when the number of a name that is compared as written moves: an internal memory's, or one a string quotes, as an `hdlname` in the event router does. Then the solver compares it, or a netlist check refuses it. So the tool can refuse a correct move, but not prove a wrong one.
- **Trusted tools.** sv-elab, Yosys and Verilator at their pins, and `canonical_names.py`, which must replace names one for one.

### The self-test

`scripts/move_proof_selftest.sh` runs 331 arms in about 13 minutes, in a scratch directory under `$TMPDIR`; point that at a disk when `/tmp` is memory.
`--heavy` adds 6 arms of the P1 move, undone in this checkout for the base and as it stands for the head, about 25 minutes more.
`--docs` runs only the `sh` blocks of this page, as written, on P1: it builds the plugin, runs every row and the self-test, about three hours.

| Arms | What they show |
|---|---|
| 1 regeneration arm | The committed fixtures are byte for byte, type for type and mode for mode what `make_move_fixtures.py` writes. None holds a symbolic link: the self-test copies the fixture gate into each checkout |
| 163 fixtures ([the fixture table](../../scripts/proof_fixtures/move/README.md)) | Every planted difference is refused or not proven, and every correct move and comment change is proven, two of them with an untouched instance the reader numbers in another order. One correct move is refused, for two equal assertions no name tells apart. The reviewers' cases are imported byte for byte, but for a parameter the shape table gained later |
| 1 claim arm | The verdict prints the claim line this page quotes |
| 8 planted-netlist arms | Each assertion line of `checks.ys` and `preconditions.ys` refuses its planted netlist, and passes it once removed; every assertion line has one |
| 36 canonical-name arms | One netlist of the reader's against a renumbered copy. Alone, it is the same. With two internal wires exchanged or merged, two instances' connections exchanged, a constant, a ROM word, a parameter, an attribute, a declared name, the bits of a port or two memories' sizes changed as well, it differs. Double quotes in declared names change none of this. Two cells nothing tells apart are tied; an unknown line, a string that does not end, a tab, two spaces before a word, an internal name on a port, a parameter or an attribute, and a name with the script's own prefix are errors. With the tie rule, the memory rule, the rule on quoted names, or the one-for-one rule and its check removed, each counterexample gets through. The check alone stops one name for all, a use left as it was, and an item left out |
| 23 planted tool faults | No plugin, another sv-elab or slang, another Yosys, no Yosys or Verilator, a workflow with two pins, a killed solver or verdict, a Yosys that does nothing and reports success in each stage that only asserts, a `grep` that fails on either list of instances or on the lookup of one, a lint log that cannot be read, a state report that is cut, a timeout, a solver that ignores TERM, a failed control run, a fresh work directory |
| 49 tool mutants | Each netlist check, solver option, identity rule, the state count, pairing rule, record rule, lint rule, input rule, text rule and map check, removed from a copy of the tool, changes its fixture's answer: most let their counterexample through. Without the memory-contents line, an assertion inside Yosys still refuses one of its two fixtures; without the outside-file rule, sv-elab does not find the file |
| 35 driver arms | Table rules, one map for two shapes with its rows in two orders, a map row for a shape the table lacks, first or last in its list, or for the start of a shape's name, for shapes without the child only and for the wrong shape, a table with a row without the child named, not named, wrongly named, every row named, a row the table lacks and two rows in one word, `row12` and `cfg_only8` NOT PROVEN in their 8x8 row through the whole table, a change that keeps the design without a control, and the rows equal to the builder's |
| 15 comment cases | The reviewers' comment cases, each a change in a file under `tb/` that no row reads, each refused for that reason |
| 6 heavy P1 arms | P1 proven with its control; a wrong clock, swapped inputs or an empty map not proven; an inverted input of an untouched instance not proven, while its two neighbours, which only renumber, stay black boxes |

### Cost

Measured on P1 with CI's tool versions, the two directions solved at once, on two cores.
A 1x1 row takes 3 to 5 minutes, of which the solve is 1 to 2; the first row adds the control.
Each row's timeout is twice the longest solve measured with the earlier kit, which was slower, rounded up to a minute and at least 600 s.

| Row | Earlier kit, forward (s) | Earlier kit, reverse (s) | sv-elab, forward (s) | sv-elab, reverse (s) | Timeout (s) |
|---|---|---|---|---|---|
| gate-fabric | 133 | 132 | 75 | 78 | 600 |
| gate-split | 150 | 156 | 60 | 60 | 600 |
| arty_current-split | 76 | 82 | 62 | 63 | 600 |
| arty_current-fabric | 95 | 89 | 85 | 86 | 600 |
| ax7101_1x1_tdm8-split | 94 | 100 | 74 | 71 | 600 |
| ax7101_1x1_tdm8-fabric | 143 | 138 | 95 | 90 | 600 |
| arty_4x4-split | 299 | 313 | 236 | 245 | 1,860 |
| arty_4x4-fabric | 420 | 428 | 266 | 268 | 1,620 |
| arty_8ch-split | 410 | 408 | 305 | 309 | 1,980 |
| arty_8ch-fabric | 480 | 452 | 375 | 360 | 2,220 |
| ax7101_8x8-split | 1,758 | 1,710 | 1,314 | 1,380 | 6,540 |
| ax7101_8x8-fabric | 3,898 | 4,013 | 2,561 | 2,586 | 9,720 |

An instance the reader renumbered adds the time of its canonical names on each side, the two sides at once: under a second for a small one, 7 to 13 s for `KL_pp_shadow`, which holds the processor, and about 25 s for it at 8x8, on one core and 200 MB.

### Undo

Delete `scripts/move_proof*`, `scripts/proof_fixtures/` and this page, and drop `--roms` and `--config` from `syn/yosys/run.sh`.
No gate calls these tools; the plan's P1+ moves name them as their proof.
