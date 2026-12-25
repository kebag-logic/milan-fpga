# Move proofs

**Level: Developer · HDL simplification P0a-2 · the proof that a verbatim move, or a change of comments only, left the hardware the same**

A move takes logic out of a top module and puts it in a new child module.
`scripts/move_proof.sh` proves that the top is still the same circuit.
`scripts/comment_proof.sh` proves that a pull request changed comments and nothing else.

PROVEN comes only from netlists that a standard reader elaborates and Yosys compares.
The reader is sv-elab, a Yosys plugin built on slang, pinned by commit.
No code of ours reads SystemVerilog. One text rule may refuse a change; nothing textual can prove one.

The method replaces the one of #1122, and the text layer of earlier rounds of #1130.

## Contents

- **[How it works](#how-it-works)** -- The stages of one proof, identity, the netlist checks, the map, the shape table, the control and the comment proof.
- **[How to use it on a move](#how-to-use-it-on-a-move)** -- The commands an author runs.
- **[How to modify](#how-to-modify)** -- Where each fixed line, pin, rule and table lives.
- **[Impact](#impact)** -- What PROVEN guarantees and what it does not, the self-test and the cost.

## How it works

### One proof

One proof compares the base commit with the head commit for one shape.
The stage that stops the run decides the exit status: 0 proven, 1 not proven, 2 refused, 3 tool failure.
A refusal is not proven either: the move lies outside what the tool can prove, and a human reviews it.
Every message names its stage.

```mermaid
flowchart LR
  tools["tools"] --> commits["commits"]
  commits --> record["record"]
  record --> lint["images, lint"]
  lint --> elab["elaboration"]
  elab --> ident["identity"]
  ident --> net["netlist"]
  net --> map["map, stubs"]
  map --> pair["pairing, both ways"]
  pair --> solve["solve, verdict"]
  solve --> control["control"]
```

| Stage | What runs | Stops with |
|---|---|---|
| tools | `yosys -V` and `verilator --version` equal the versions `.github/workflows/rtl-fast.yml` installs. The loaded plugin's `slang_version` equals both commits of `scripts/move_proof/sv_elab.pin` | 2; 3 for a missing tool |
| commits | Both checkouts are clean. `git diff --raw` between the two commits: the head adds the child's file, modifies the parent's and may modify the gate; nothing else, and only regular files. The one text rule (below) | 2 |
| record | Each side's `syn/yosys/run.sh --emit TOP`. The defines and include directories are equal; the head's sources are the base's plus the child's file, in the base's order. Only then does a row's header go into the record's one `configs/generated` slot | 2 |
| images, lint | `run.sh --roms DIR [--config NAME]` writes the images and their bindings, as the SoC build binds them. Each bound image is a non-empty regular file, and no two of one top are equal. Verilator 5.050 `--lint-only -Wall` with the row: an `UNDRIVEN` or `UNUSEDSIGNAL` warning the head has and the base lacks refuses | 2 |
| elaboration | `read_slang` with `scripts/move_proof/reader.f`, the record, the row's parameters and the images, then `hierarchy -check`. An elaboration error refuses | 2 |
| identity | Per instance of the top, the netlist of its module and everything below it (below) | 2 |
| netlist | The matched instances become black boxes; `keep` on every other instance and state element; `flatten`; `checks.ys`, then `preconditions.ys` | 2 |
| map, stubs | The checked map rows as `rename` lines, `rename -hide` of the rest of the child, `opt_clean`. The ports of the top and of every black box are byte-identical | 2 |
| pairing | `pair.ys`, twice: the base as gold, then the head as gold. Every named cell pairs, and at least one `$equiv` cell exists | 2 |
| solve, verdict | `solve.ys` on both pairings at once under the row's timeout; a new process reads each residue | 1; 3 if a solver fails |
| control | The author's mutant goes through elaboration to the solver; at least one cell must be left unproven | 2 |

The verdict prints both commits, the Yosys, sv-elab and slang revisions, the plugin's sha256, the sha256 of every image and the claim line.

### The reader

`reader.f` is the one reader line: `--keep-hierarchy --single-unit --allow-use-before-declare --error-limit 0`.
`--single-unit` reads the files as Vivado, Verilator and the gate do: macros carry across files.
`milan_datapath.sv` uses names before it declares them, so the reading is relaxed; #1140 removes that.
sv-elab defines `SYNTHESIS`, as Vivado does. No ignore option is passed, so a delay or a run-time `$fatal` outside `ifndef SYNTHESIS` stops the row.

### Identity: what stays a black box

Yosys lists the module of every instance in the top.
For each, it runs `hierarchy -top` on that module and writes it with everything below.
Source positions are dropped, internal names numbered afresh and dead logic dropped first, because these shift behind a changed parent.
An instance whose written netlist is byte-identical on both sides becomes a black box; any other is flattened and compared.
So a difference two levels down unmatches the instance, whatever its name.
The head may add exactly one instance, the child: any other new instance is refused, even one with no output.

### The netlist checks

`checks.ys` runs right after `flatten`, before any memory pass:

- no `$meminit` or `$meminit_v2`: a memory with contents, from an image or an initial block;
- no `$print`, `$check` or formal cell: the solver skips each one silently.

`preconditions.ys` follows:

- `check -assert`: no second driver, no combinational loop, no undriven wire that is read;
- `memory -norom -nomap`, then `memory_map` of every memory with several ports;
- no `init` attribute on any wire: a power-up value is refused, not proven;
- `clk2fflogic`, so clocks and resets are data;
- no tri-state buffer, no clocked cell and no inout port left, then `opt_clean`.

`-norom` keeps a constant table a `$bmux` cell that the solver reads bit by bit.
Without it, the table becomes a ROM that the solver skips.

### Both directions

`equiv_simple -undef` treats an x of the gold side as a value the gate side may refine.
So each proof runs twice, once with each side as gold, at the same time.
A point is proven only when both runs prove it.

### The name map

The map is the file `scripts/proof_name_map.py` reads: per row, the parent's name, then its path in the head.
A `#` starts a comment.

```text
pp_ctr_rr_r   u_ctr_arb.pp_ctr_rr_r   # a register the move renamed
```

The tool checks each row before it becomes a Yosys line: two names of a fixed character set, the second inside the instance, the first outside, no name twice.
So a row such as `u_c.r;delete` is refused.
A free-name assertion and `rename` follow; for a memory, `MEMID` is set to the new name.

### The shape table

`scripts/move_proof.shapes` holds one row per shape: a name, the header (`-` for the record's own), the solver's timeout in seconds, and the top parameters.
The rows are the gate's own record in both placements, and every `configs/*.yaml` in both placements, with the parameters `endstation_builder.datapath_params()` states.
`scripts/move_proof_shapes.sh` checks every row first, then runs one proof per row and stops at the first that is not proven.
The 8x8 rows are last. The control runs with the first row.
Only `ALL ROWS PROVEN: 12 of 12` over the default table is the verdict of a move.
A refused, timed-out or unelaborated row makes the move not proven.

### The control

The author commits a mutant: a copy of the child with exactly one line changed.
The solver must leave at least one of its cells unproven.
A mutant that does not elaborate, a killed tool or a timeout fails the control (exit 2).

### The text rule

A fixed-string search over the raw bytes of every changed file, the gate's script excepted: `translate_`, `full_case`, `parallel_case` and a backslash.
It knows no comments, strings or lines, and it can only refuse.
Vivado may read those otherwise than sv-elab does.

### Comment-only pull requests

`comment_proof.sh` takes two clean commits.
Every changed path must be a modified `.sv`, `.svh`, `.v` or `.vh` file. The text rule applies.
A changed file that tests a macro other than `SYNTHESIS` is refused: no known build sets it, so neither view would read the code under it.

The known builds are the gate's records, one per top of `run.sh --list`.

- **View 2, simulation:** for every record, `verilator -E -P` with the record's defines, and again with `SYNTHESIS` undefined, the benches' set. Each text and each final macro table (`--dump-defines`) must be byte-identical.
- **View 1, synthesis:** for every top, the sv-elab netlist with the move proof's reader line and the gate's images, source positions dropped, must be byte-identical.

Every changed file must be one the preprocessor read for a known build; a bench's file list is not a known build.
Exit 0 means SAME, 1 DIFFERS, 2 refused, 3 tool failure.

## How to use it on a move

1. Move the lines into `hdl/.../<child>.sv` and add its file to the top's row in `syn/yosys/run.sh`, before the parent's.
2. Write the map by hand, one row per register and memory the move renamed; [p1.map](../../scripts/proof_fixtures/move_p1/p1.map) is an example. Write a one-line mutant of the child.
3. Build the plugin once: `scripts/move_proof/build_sv_elab.sh`, or set `SV_ELAB_PLUGIN`.
4. Commit both sides, then run the verdict:

```sh
nice -n 10 scripts/move_proof_shapes.sh --base ../base --head . \
  --top milan_datapath --child KL_ctr_change_arb --instance u_ctr_arb \
  --map proof/p1.map --mutant proof/p1_mutant.sv --work ../proof-runs
```

Put the work directory on a disk, not on a `/tmp` held in memory.
Each row's directory is kept, with every log, netlist and the unproven cells of each direction (`proof/` forward, `reverse/`).

## How to modify

| What | Where | Takes effect |
|---|---|---|
| A netlist check or fixed line | `scripts/move_proof/checks.ys`, `preconditions.ys`, `pair.ys`, `solve.ys` | next run; add a fixture that fires it and a tool mutant that removes it |
| The reader line | `scripts/move_proof/reader.f`, shared by both proofs | next run |
| The reader's pin | `scripts/move_proof/sv_elab.pin`; `build_sv_elab.sh` builds it against CI's Yosys | next run, after a rebuild |
| Tool pins | `YOSYS_VERSION` and `VERILATOR_VERSION` in `.github/workflows/rtl-fast.yml`, read by `scripts/move_proof/tool_pins.sh` | next run |
| A shape, or its timeout | `scripts/move_proof.shapes`; the self-test fails when the rows and the builder disagree | next verdict |
| Images | `generate_roms` and the bindings in `syn/yosys/run.sh`, which `--roms` writes | both the gate and the proofs |
| The text rule | `VENDOR_STRINGS` in `scripts/move_proof/sides.sh`, read by both proofs | next run |
| The map grammar, the lint codes | `MAP_NAME_RE` and `LINT_CODES_RE` in `scripts/move_proof.sh` | next run |
| A fixture case | `scripts/proof_fixtures/move_cases_*.py`, then `make_move_fixtures.py`, as [the fixture table](../../scripts/proof_fixtures/move/README.md) says | next self-test |

## Impact

### What PROVEN guarantees

The claim line, printed with every verdict:

> netlist semantics as sv-elab reads the sources with the fixed reader line, use before declaration allowed, and SYNTHESIS defined; not Vivado's reading; prints, checks, delays and x in a simulator are never claimed; builds without SYNTHESIS are not covered

For every shape of the table, every top output is the same in every cycle, an x only where the other side has one.
So is every input of every black box, clocks and resets included, and every paired register and kept instance.
That holds from any state in which paired registers start equal.
`equiv_simple` proves each point from the shared points one step back, and assumes nothing about the point it proves.

### What it does not guarantee

- **Other readers.** Vivado's own reading, a simulator's prints, checks and delays, and four-state x are outside the claim.
- **Builds without `SYNTHESIS`.** The benches' define set does not elaborate at this pin (14 procedural `$error` in gPTP files), so it is not covered.
- **Start state.** A power-up value and a memory with contents are refused, not proven.
- **Shapes outside the table.** A generate branch no row turns on is not compared.
- **Unnamed dead logic.** Output-less logic inside the child that has no paired name is not compared; an output-less instance the head adds is refused.
- **Every correct move.** A change in the parent can change the order in which sv-elab writes an untouched instance's internal names, and so their numbers. That instance then fails identity and is flattened: compared by the solver, or refused by a netlist check. It is never kept by name, so this can refuse a correct move but not prove a wrong one.
- **Trusted tools.** sv-elab, Yosys and Verilator at their pins.
- **The comment proof** covers the known builds only. A bench's file list is not one, so a change there is refused.

### The self-test

`TMPDIR=/a/disk scripts/move_proof_selftest.sh` runs 193 arms in about 10 minutes. `--heavy` adds 6 arms of the P1 move on this checkout's datapath, about 25 minutes more, and copies the checkout under `$TMPDIR`.

| Arms | What they show |
|---|---|
| 1 regeneration arm | The committed fixtures are byte for byte, link for link and mode for mode what `make_move_fixtures.py` writes |
| 98 fixtures ([the fixture table](../../scripts/proof_fixtures/move/README.md)) | Every planted difference is refused or not proven, and every correct move is proven. The reviewers' cases are imported byte for byte |
| 13 planted tool faults | No plugin, another sv-elab or slang, another Yosys, no Yosys or Verilator, a workflow with two pins, a killed solver or verdict, a timeout, a solver that ignores TERM, a failed control run, a fresh work directory |
| 24 tool mutants | Each netlist check, solver option, identity rule, record rule, lint rule, text rule and map check, removed from a copy of the tool, lets its counterexample through |
| 15 driver arms | Table rules, `row12` and `cfg_only8` NOT PROVEN in their 8x8 row through the whole table, and the rows equal to the builder's |
| 42 comment arms | SAME and DIFFERS in both views, each refusal, each rule removed letting its case through, and the reviewers' 15 comment cases differing or refused |
| 6 heavy P1 arms | P1 proven with its control; a wrong clock, swapped inputs, a changed untouched instance or an empty map not proven |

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

### Undo

Delete `scripts/move_proof*`, `scripts/comment_proof.sh`, `scripts/proof_fixtures/` and this page, and drop `--roms` and `--config` from `syn/yosys/run.sh`.
No gate calls these tools; the plan's P1+ moves name them as their proof.
