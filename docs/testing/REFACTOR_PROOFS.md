# Refactoring proofs

**Level: Developer · Refactoring proof kit · the tools that show a move of RTL changed nothing**

A pull request that only moves RTL claims that the hardware is exactly what it was. An example is moving a block of `hdl/milan/milan_datapath.sv` into a module of its own.
These tools turn that claim into commands that pass or fail.
Each one has a self-test that plants a defect and requires the tool to refuse it, because a check that cannot fail proves nothing.

The kit adds no RTL and changes no gate. The pull requests that move logic use it, one module at a time.

The formal proof that a move left the parent the same circuit is in [MOVE_PROOF.md](MOVE_PROOF.md) (P0a-2). It also proves that a change of comments left a top the same circuit.

## Contents

- **[How it works](#how-it-works)** -- What each tool proves, how it reads the design, and what it refuses.
  - [The name map](#the-name-map) -- One file pairs each moved name with its new path, and two tools read it.
  - [Probes that read internal names](#probes-that-read-internal-names) -- Every internal signal a bench or tool reads by name must still exist.
  - [The output digest](#the-output-digest) -- One hash over every output and every clock edge, to compare two whole runs.
  - [Coverage of the region to move](#coverage-of-the-region-to-move) -- Which lines and branches of a region no bench run reached.
  - [Counts against a fresh parent](#counts-against-a-fresh-parent) -- Synthesis and memory counts, accepted only when equal.
  - [Yosys cells of a move](#yosys-cells-of-a-move) -- Touched modules by count within 0.1 % of the whole, untouched ones equal before mapping.
  - [Size limits](#size-limits) -- How long a file, a block and a banner may be, and how today's breaks shrink.
  - [Readable modules](#readable-modules) -- What a new developer must hold in mind: names, blocks and comments, and the check that a change of comments touched nothing else.
  - [A new name for a signal](#a-new-name-for-a-signal) -- The map of a rename, what the check compares, and what it refuses.
  - [Tools for levels E2 and E3](#tools-for-levels-e2-and-e3) -- The formal tools for memories and rewritten blocks, and their pins.
- **[How to use it on a move](#how-to-use-it-on-a-move)** -- The commands of one move, from the record to the comparison of counts.
- **[How to modify](#how-to-modify)** -- Where each limit, table and pin lives, and when a change takes effect.
- **[Impact and check](#impact-and-check)** -- What can break, the self-tests that guard each tool, and how to undo the kit.

## How it works

### The name map

`scripts/proof_name_map.py` reads and writes the map: one row per moved name, the parent's name and then its path in the candidate, both relative to the parent module.

```text
# KL_ctr_change_arb moved into u_ctr_arb
pp_ctr_rr_r             u_ctr_arb.pp_ctr_rr_r
pp_ctr_event_pick.pick  u_ctr_arb.pp_ctr_event_pick.pick
```

A third column, `only:*-split`, names the shapes of a name that only some of them build; [Move proofs](MOVE_PROOF.md#the-name-map) says how it is checked.
The probe-path check reads it with `--map`. The move proof (`scripts/move_proof.sh`) reads the same file and checks every row, so the file is reviewed once and used twice.

### Probes that read internal names

`scripts/probe_paths.py` finds every place a bench or tool reads an internal signal by name and checks that the name still exists.
It reads Verilator flattened names (`milan_datapath__DOT__pp_ctr_rr_r`) and Verilator configuration lines (`public_flat_rd -module "m" -var "v"`) in every tracked file under `tb/`, `sw/`, `syn/` and `scripts/`.
Its own examples are left out.

Each reference is walked down the hierarchy that Verilator elaborates (`--json-only`, about three seconds for the datapath). Each parameter specialisation is kept apart, and the walk must end on a variable.
The arguments and locals of a function or task are not members of the module and are left out, so `top__DOT__ghost` for a function's local `ghost` is a finding.
A flattened name whose top is no module at all (`toop__DOT__missing`) is a finding too. One under another bench's top is counted apart.
`--config` adds parameter sets, so a name that exists only in one control placement still resolves.
A bench test double compiled in place of a design module is listed in `DOUBLES`. A module that a generator writes when a bench builds, such as the LiteX soft core, is listed in `GENERATED` with its reason, and references to it are counted as outside the design.
`--module` adds a top to check, and a configuration line that names a module no tracked source defines is a finding.

With `--map`, every reference to a moved name under the parent is reported with the name it must become. `--rewrite` changes the flattened names in place.
The map is relative to the parent, so a signal of the same name in another module is left alone.
A C++ read of a vanished name fails to compile, but a configuration line or a Python string silently reads nothing; this check catches those.

On `dev-soft-core`, with `--config CTRL_SPLIT_P=1`, it reads 847 references to 411 internal names with no finding; 144 of them are under other benches' tops or outside the design.

### The output digest

`tb/common/proof_hooks.hpp` holds `milan::tb::OutputDigest`, a 64-bit FNV-1a hash of every output of a bench's top.
`scripts/output_digest.py` reads the PORTS section of `obj_dir/V<top>.h` and writes `fold_outputs()`. That function folds each output and inout in declaration order, then ends the sample.
It fails closed, exit 2:

- an unpacked-array port is refused, because the header declares it with no direction; pack the array, or digest a wrapper that does;
- a top with no output is refused, because a digest of nothing is equal for every design;
- a line of that section the script does not recognise is refused, so a port cannot be left out unnoticed.

The sampling contract: the bench calls `fold_outputs()` after every `eval()` that follows a clock edge, rising and falling, of any clock it drives. So a bench with several clocks samples every domain, and an output that moves only while a clock is low is still seen.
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

### Counts against a fresh parent

`scripts/compare_counts.py` accepts only equality between a candidate and its parent, run fresh in the same session.
A partial or failed run is refused, because two truncated files compare equal.

- `--ledger`: every `POINT` line of `tb/verilator/ctrl_split_boot/plat_ledger.py`. Every line of the log must be one a passing run prints, and the last must be `plat_ledger: PASS (0 finding(s))`. A FINDING, a FAIL summary anywhere, a malformed POINT line or a point missing, repeated or unknown refuses the log. A plan that moves from 65.5 to 66.0 RAMB36 fails here, although its ledger entry allows 66.0.
- `--plans`: the file `--write-plans <build dir>` prints from a `plat_ledger.py` build. It holds each point's memory plan (banks, bytes, tiles) and the tiles and symbols its ledger entry allows. The log names an entry but not its limit, so a widened entry shows only here. The file must hold exactly the points `plat_ledger.py` builds, each in the shape `--write-plans` writes, with no key named twice.
- `--util`: the Used column of every row of a Vivado utilization report. Every section of the report's table of contents must be there, every table with rows must reach its closing border, and every Used cell must be a plain count (`1,234` is refused). The rows `Slice LUTs`, `Slice Registers`, `Block RAM Tile`, `RAMB36/FIFO`, `RAMB18` and `DSPs` are required, and `DSP48E1` must repeat the DSP count. A block RAM or DSP difference is marked VETO.
- `--yosys`: the cell count and the count of every primitive cell type in Yosys `stat -json`. A submodule instance is not a primitive and is left out, since a move adds one. The primitive counts must add up to the total, and an empty report is refused.

### Yosys cells of a move

A verbatim move can change the parent's exact cell count, for two reasons. Yosys shares no logic across a module boundary, so the new one may cost a few cells. And its gate mapping gives one netlist another count when something else stands beside it: when `KL_map_records` left the datapath, 1,547 of the 1,855 new cells were in three modules the move did not touch.

`scripts/compare_cells.py` synthesises both checkouts with `syn/yosys/run.sh` and judges the two kinds of module apart:

- **Untouched modules** must be the same text on both sides just before gates are mapped, and must be used as many times. Only the running numbers and the source places in Yosys's own names are renamed, each in the order it appears. Declared names, ports, cell types, parameters, attributes and strings are compared as written. One parameter is an exception: in a memory cell, the name of a memory that Yosys made. What is renamed is written between two control characters, which no file of Yosys holds, so it can never equal a name that is compared as written. A file that holds one is no evidence, exit 2. Yosys names a function's locals after the call, with its place and number, and those two are renamed; a port with such a name, signed or not, is no evidence, exit 2.
  Yosys can write an equal module in another way, after a change of names in another module: the cells or the inputs of a reduction in another order, or a cell under another of its own names. Then `scripts/netlist_pairing.py` decides. It searches for a pairing of Yosys's own names, one of the base for each one of the head. Then it writes the pairing into the base, and both sides must hold the same statements. Only that check is the answer. A search that ends without a pairing refuses the module, after at most 500 steps, and the refusal says "not decided".
  The inputs of a reduction are compared as a set in which each input counts as often as it stands there. The inputs of every other cell keep their order. Ports, widths, attributes with `init`, parameters, memories and constants must be equal as they are written.
  Only wires, cells and connections mean the same in any order. A module with another kind of statement, such as a `process`, is no evidence, exit 2.
- **Touched modules**, those that `--moved` names, may differ by at most 0.1 % of the parent's whole count after mapping, all instances together.
- **The tools** must be the sv2v and the Yosys that `rtl-fast.yml` pins, on both sides. `run.sh` puts `~/.local/bin` first in `PATH`, so another version is easily used. `compare_cells.py` therefore looks for the two pinned versions in `~/.local/bin` and in `PATH`, and gives both sides a `HOME` in which they come first. Its report begins with their paths. When one is missing it says which versions it found, and stops with exit 2 before the synthesis.
- **The files** must be whole. The design before mapping must hold every module of the statistics; one that does not is no evidence, exit 2.

It also prints what it does not judge: the whole count, the change against the touched modules' own cells, the flip-flops, and each untouched module that was mapped to another count. Whether the design fits is decided by the FPGA build, not here.

### Size limits

`scripts/hdl_size_ratchet.py` holds the simplification's limits for hand-written RTL under `hdl/`:

- 600 lines a file;
- 100 lines a procedural block;
- nesting 4 deep, as `scripts/measure_control_flow.py` counts it;
- 60 ports a module;
- 40 banner lines before `module`;
- a name on every procedural block.

Today's breaks are recorded in `scripts/hdl_size.budget`, each where it is: per file, per named block and per module. So one oversized block can neither grow nor hand its allowance to another.
A number there may only go down, and a number above what is measured is stale and fails too. A file the measurer cannot parse fails, rather than counting lower; so does a module header with an escaped name, or one that names its ports and declares them in the body.
Every tracked `.sv`, `.svh`, `.v` and `.vh` file under `hdl/` is measured.
`--move` carries a verbatim moved block's entry to its new place, the reviewed way to move debt. `--base REV` compares the list with the one at REV. A raised number passes only with a reason after `#` that is not the one at REV, and an added entry only with a reason. A REV that does not resolve is refused, exit 2.
`docs.yml` runs the check with `--base` and the self-test on every pull request and push. It takes the merge base with the target branch, as the em-dash step does. A reviewer judges whether the reason is good; the check sees only that it is there and new.
A generated file is not measured. One of its first twelve lines starts `// GENERATED by` and says `DO NOT EDIT`, there or on the next line. Prose about generated files exempts nothing.
`--write-budget` lowers a stale number and refuses growth; the two are kept apart, so a block called `stale_flag` that grew still fails. An unnamed block is told apart from a named one by the measurer's own label, so a block named `line_count` keeps its name.

### Readable modules

The measure is what a new developer must hold in mind to change a module safely. It is not a count of lines: a shorter file with obscure names is no gain (#1170).

- **Names** say what a signal is, in words a new reader knows. Ports, software registers, probes and names used in constraints keep theirs; the name of an inner signal may change.
- **Blocks** hold one idea each, and the name of the block says which.
- **Comments** say what the code cannot.

Each of the three is its own change, so that each has one proof: a change of comments has the check below, and a renamed signal or a divided block has its own pull request: a rename with [its check](#a-new-name-for-a-signal), a division with the move proof.

**What stays.** A comment stays only if the reader needs it and the code cannot say it: the contract of the module, a reason that is not obvious, a clause of a standard, a unit or a limit, a hazard at a clock crossing or a reset, a tool pragma and why it is there.
An issue number or a requirement ID stays where it backs such a comment, in short form: `(#645)`. No comment exists only to carry a number.
A port text adds the meaning, the unit, the timing or the clause. Where the name says it all, a few words do: the port gate wants a text on every new port.

**What goes.** The story of an old change, workflow labels, old measurements and text that repeats the code.

**A reason that would be lost** goes to a page of `docs/design/` first. It is checked against the code before it moves. The banner then names the page and the section. A reason that protects one line stays at that line, in at most three lines; its derivation and the options that were refused go to the page. A module without a page keeps its reasons in the banner, or gets a page when they do not fit.

**Headings** say what the thing does in words a new reader knows: "Measurement restart", not "Era control". A project word that must stay is explained once, in the module's banner.

`hdl/ieee1722/crf/KL_aaf_clock_meter.sv` is the example.

#### The check of a change of comments

`scripts/comment_change.py --base REV` compares every HDL file under `hdl/` that differs from REV:

- **The code is equal, word by word,** without the free comments.
- **Verilator agrees.** Its preprocessor (`verilator -E -P`) gives the same text for both, so the result does not rest on our own reading of what a comment is.
- **A comment that a tool may read is unchanged and in its place.** That is every comment that holds a word such as `verilator`, `synthesis`, `lint`, `coverage`, `SPDX` or a vendor's word (`synopsys`, `xilinx`), in any case and anywhere in it. No tool looks for "Vivado" or "Yosys", so those two are free. Prose that only mentions one of the other words is refused too, on purpose: leave such a comment as it is, or change it in a commit of its own that a person judges.
- **A `` `define `` over more than one line is unchanged,** because a comment line in it can end it.
- **A file with a byte that tools read in two ways is refused:** a carriage return, a byte that is not UTF-8, or the token `` `" ``, which makes a string of a macro's argument with the comments in it. No HDL file has one today.

Every `//!` line that was changed, added, removed or moved to another line of code is printed with that code. Such a line can be the contract of a port, so the author and the reviewer read the list.

The check does not know who looks for a comment. So a change of comments also runs:

- **The commands of `docs.yml`,** all of them, for a gate can find its place by a comment.
- **`sw/builder/test_builder.py`,** the whole of it. It is one of those commands, and it is long, so it is easily left to CI. It reads the text of the RTL.
- **The module's list of planted defects,** which stops when a line it looks for is gone.

A test must not wait for the words of a comment. Let it read the code that decides, and plant a wrong value that it refuses. A planted defect quotes the code of a line, without the comment at its end.

#### No new workflow label

A lane beside an issue number (`#640, lane M7`), a review round, the ID of a reviewer's finding or of a comment say who did the work, not what the code does (#746).
`scripts/hdl_size_ratchet.py --base REV` refuses a comment line under `hdl/` that holds one and that REV does not have, so CI does too. A line that is reworded loses its label then. `scripts/comment_labels.py` holds the forms: only those that no hardware has, so `byte lane B0 of` and `round 8 bits` pass. A lane counts only with its issue number, also when the line ends between the two. Other forms are for the reviewer to see.

### A new name for a signal

`scripts/signal_rename.py --base REV --map FILE` shows that a change only gave inner signals of one module new names, everywhere they are used.
The map is a small file, committed with the pull request:

```text
module KL_nvm_backend
wc_hit_w    word_cached_w
elsewhere   tb/verilator/other/sim.cpp  wc_hit_w    # that one is another module's
```

Here `if (wc_hit_w)` becomes `if (word_cached_w)`, and a bench that reads `u_nvm__DOT__wc_hit_w` changes in the same pull request.

- **The text decides.** The old text with the new names must equal the new text, word by word, with comments and white space apart. So a line may be aligned again, and nothing else may change.
- **The right side is renamed.** In `.cnt_r (cnt_r)` the left name is the port of the instance and stays.
- **The module declares the old name itself,** as a net, a variable, a local constant, a type or a function. A port, a parameter of the parameter list, a block, an instance, another module, a package, a compiler switch and an attribute are refused. A `parameter` in the body of a module without a parameter list is not refused, so check that by hand.
- **The new name must be free.** It is refused when it is a keyword or a macro, stands in the module's file, or is visible from an include file, a package or a module around it.
- **What text cannot judge is refused:** a module with an `` `include `` inside, and an old name in the arguments or the body of a macro, in `.cnt_r` without parentheses, or beside `.*`. An old name in a string is printed for a person to judge.
- **The users follow.** A tracked file that names the module or its instance may not hold an old name: a bench, a probe file, a constraint, a planted defect, a page. In another HDL file a path into the module counts, also through an index such as `g_own[3]`, and what a `bind` on the module reads. Where the name is another module's, an `elsewhere` row says so.
- **Not every user is seen.** Seen are a whole word, the end of a `__DOT__` path and a register's cell `cnt_r_reg`. Not seen are `__PVT__cnt_r`, a pattern such as `cnt_*`, the other cells Vivado names (`cnt_r_reg_rep`, `cnt_r_reg_0_7_0_5`, `cnt_r_i_1`), a name built from parts, and a file that names neither the module nor its instance. Pages under `docs/history/` are not read, and a macro defined outside `hdl/` is not seen. The author and the reviewer search the tree for those, the constraints first, because Vivado only warns about a line that matches nothing.

The check reads text only. Run lint, the elaboration of both control placements and `compare_cells.py` once for the same change.

### Tools for levels E2 and E3

`Containerfile.dev` installs SymbiYosys and eqy at the tag of the pinned Yosys release (`v0.66`), each checked against its commit, and the `z3` solver.
eqy compares a region with a memory kept as a matched black box (E2); SymbiYosys proves a rewritten block by induction (E3).
Arch's Yosys ships no `yosys-abc`, so use the `smtbmc z3` engine in the image.

The base image is pinned by its manifest digest, and its packages come from one dated snapshot of the Arch package archive (`ARCH_SNAPSHOT`), not from the live mirrors.
The build then checks Yosys, Verilator, z3, python-click and sv2v against recorded versions, each compared as a whole string, and stops on a mismatch.
The sv2v release archive is checked against its SHA-256. Release and digest are the ones CI installs, and `python3 scripts/ci_events.py --check` holds the two equal. It holds the image's install lines as text, and no other line of the image may name sv2v, nor may a name be parted by a continued line. It reads the text and expands no variable or quote.

## How to use it on a move

In the candidate checkout, write its record, then check every probe against it with the reviewed name map and hold the size limits:

```sh
syn/yosys/run.sh --emit milan_datapath > ../candidate.record
python3 scripts/probe_paths.py --record ../candidate.record --config CTRL_SPLIT_P=1 --map ../ctr_arb.map
python3 scripts/hdl_size_ratchet.py --base origin/dev-soft-core
```

For a change of comments, commit nothing else with it and run:

```sh
python3 scripts/comment_change.py --base origin/dev-soft-core
python3 sw/builder/test_builder.py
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

For the cells of a move, name the modules it touches, the new one too:

```sh
python3 scripts/compare_cells.py --base ../parent --head . --moved milan_datapath KL_ctr_change_arb
```

`milan_datapath` does not hold every module. For one of the mailbox, name the top that does; `syn/yosys/run.sh --list` prints them:

```sh
python3 scripts/compare_cells.py --base ../parent --head . --top KL_mbx --moved KL_mbx_rx
```

Commit the reviewed map with the pull request.
Run heavy jobs on the CPUs you were given, for example under `taskset -c 48-95 nice -n 10`.

## How to modify

- **Required utilization rows.** `REQUIRED_ROWS` in `compare_counts.py`, by section. A report from another Vivado format needs its own rows there and a self-test fixture.
- **Limits.** The constants at the head of `hdl_size_ratchet.py`. A raised limit takes effect at once for every file; a raised budget line needs a new reason after `#` and a reviewer.
- **Budget after a move.** `python3 scripts/hdl_size_ratchet.py --write-budget` records lower numbers and refuses to raise one. Add `--move FILE:BLOCK=FILE:BLOCK` for a block that moved verbatim.
- **A block without a name.** Its entry holds its place among the file's unnamed blocks (`always_ff@10`), so it follows the place, not the code: naming, adding, removing or reordering one before it gives the entry to another block. Name a large block to end that, or carry the entry with `--write-budget --move FILE:always_ff@10=FILE:always_ff@9` and write its reason again, which the move replaces.
- **A new reader of internal names.** `probe_paths.py` searches `ROOTS`; add a directory there. A new bench test double goes in `DOUBLES`, a generated module in `GENERATED` with its reason.
- **A comment a tool reads.** `TOOL_WORDS` in `comment_change.py` holds the words. Add a planted case to `CASES` with a new one.
- **A workflow label.** `LABEL` in `comment_labels.py` holds the forms. Add the new form to `label_arms`, and its nearest look-alike in hardware.
- **A new kind of count.** Add a reader to `KINDS` in `compare_counts.py` with its self-test arm.
- **What counts as noise in a name.** `RUNNING` in `compare_cells.py` finds the running numbers and the source places of Yosys's own names, `CALL` those of a function's call. A new form needs a planted case in `CHANGES`, so that it hides no real change. `LITERAL` and `LITERAL_START` say what is never renamed.
- **An equal module that is refused.** Look at the two files first, and find out what Yosys wrote in another way. If the order of a cell's inputs has no function, add its type to `ANY_ORDER` in `netlist_pairing.py`, with a case in `_name_arms` that passes and one that is refused. If the refusal says "not decided", the search gave up: raise `TRIES`. That cannot let a changed module pass. `NAMED_LINES` lists the lines whose names may differ; every other line, and the declared name of an instance, counts as it is written. A wire with a declared name of the form `\f$func$<place>$<number>.x` counts as one of Yosys's, because Yosys names the locals of a function so.
- **Tool pins.** `SBY_COMMIT` and `EQY_COMMIT` in `Containerfile.dev` follow `YOSYS_VERSION`. To move the package snapshot, change `ARCH_SNAPSHOT` and the four versions together, rebuild, and run the self-tests inside the image.

## Impact and check

The kit changes no RTL, no generated file, no source list and no existing gate, so it cannot change a build.
The dev image now takes its packages from a dated snapshot; its default command and contents are otherwise unchanged.
The kit's risk is a tool that passes when it should not. Each self-test plants that case:

```sh
python3 scripts/proof_selftest.py --require-tools
```

That command runs all eight self-tests and fails on any skipped arm. Without `--require-tools`, an arm whose tool (Verilator, make, git) is absent prints SKIP and is not counted as a pass.
The full CI runs the same command with the pinned tools, in [one step of its netlist worker](CI_WORKFLOWS.md#the-proof-kits-self-tests). The documentation job (`docs.yml`) runs one of the eight, that of `hdl_size_ratchet.py`. A pull request that changes the kit still runs the command locally, and its review checks the output.

| Tool | Planted defects it must refuse |
|---|---|
| `probe_paths.py` | a misspelt name; a misspelt top; a function's local variable; a path spliced across two specialisations; a path ending on an instance or a block; a configuration line naming no variable or a misspelt module; a moved name; a rewrite to a missing destination |
| `output_digest.py` | an event one clock edge early; a pulse seen only after a falling edge; the last element of a packed array; the high word of a wide port; an unpacked-array port; input-only and output-only array tops; a port line in an unknown form; a top with no output; a bench that fails after printing; logs that differ, lack a label or have no sample; a self-test whose threads lose the log's lines |
| `region_coverage.py` | an `else` arm never taken, from a real coverage bench beside a reached line; a kind it does not know; a bench that exits 3 after writing; an empty region; a malformed file |
| `compare_counts.py` | 65.5 to 66.0 RAMB36; a widened ledger entry; a missing, repeated, unknown or failed point; a FAIL summary or FINDING line anywhere; a malformed POINT line; empty or malformed plans, a key named twice; one LUT, CARRY4, RAMB18 or DSP; half a block RAM tile; a repeated row, a missing section or required row, a table cut inside its last section, a malformed Used cell; one Yosys cell, an AND swapped for an OR at the same total, an empty report |
| `compare_cells.py` | beside a move: another cell, width, connection, numbered port, string, attribute or parameter hash in a module `--moved` does not name; a port named like a numbered call, also a signed one; a second instance of one; two names tied by a number or a source place that no longer are; a new module left unnamed; a text in a module attribute or a module parameter that looks like one of Yosys's names; an instance with another declared name, and two that exchange theirs, also names like those of a function's locals; one cell over 0.1 %, up and down; the same changes with the cells in another order, and on a real module a wire from another cell, an inverted comparison and another constant; exchanged loads, start values and types of two children; a leftover wire less; two rings of cells that became one, of one kind of cell and of two; a search that ends without a pairing; a change below another top than the usual one; on a real module that Yosys wrote in another way, an input of a reduction lost, repeated or replaced, two wires that changed places, the direction, the width and the place of a port, an initial value, a reset value and a constant; the contents and the size of a memory; the order of another cell's inputs; a process; a declared name that looks like a renamed one; a file with the tool's own mark; a string parameter named like a memory's name; another sv2v; a cut or repeated file, also one cut between two modules; a workflow that pins no sv2v; a run that failed |
| `hdl_size_ratchet.py` | each limit plus one; a block grown at a constant count of breaks; an allowance passed to another block; a stale budget after a shrink; a block named `stale_flag` that grew, through the writer; an invalid `--base`; a block named `line_count`; an unclosed block; a malformed or repeated budget line; a workflow label that is new, that replaces another or that stands in a new file |
| `comment_change.py` | a digit of the code; a line of code put into a comment; two words joined where a comment stood; a string or an escaped name that holds `//`; a comment line put into a `` `define ``, or its backslash lost; a pragma, a waiver or a licence line removed, changed, moved, written with a capital letter or added; a changed file with a name beyond ASCII or the suffix `.vh`; a new or renamed file |
| `signal_rename.py` | a digit changed beside the name; two operators joined; the instance's side of a connection renamed; a port, a parameter, a block, an instance, another module, a package, a compiler switch, an attribute; an `` `include `` inside the module; a name in a macro's arguments or body, in `.name` or beside `.*`; a new name that is a keyword, a macro, or taken in the module, a package or the parent; an old name left in a comment, a bench, a `bind`, a constraint or another module's path; a map that is not one to one |

Reverting the pull request that added the kit removes it completely.
