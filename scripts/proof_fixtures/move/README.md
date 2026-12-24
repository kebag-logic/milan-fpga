# Fixtures of scripts/move_proof.sh

Each directory is one case: base/ and head/ are two checkouts, map is the name map, head/mutant/c.sv is the control when there is one, and expect holds the exit status, a text the output must contain and extra options. gate.sh stands in for syn/yosys/run.sh; each checkout links to it as gate. scripts/move_proof_selftest.sh runs every case.

Exit status: 0 proven, 1 not proven, 2 refused, 3 tool failure.

| Case | Exit | Must say | What it plants |
|---|---|---|---|
| `attribute` | 2 | `stage 12: a new line holds an attribute` | a new line carries an attribute |
| `clock` | 1 | `NOT PROVEN:` | the child on the other clock: clocks are data, so the difference is seen |
| `clock_ok` | 0 | `PROVEN:` | the child on its own clock is proven |
| `control_broken` | 2 | `stage 11: the run on the mutant stopped` | M5: a mutant that does not convert is a stopped control, never a passed one |
| `control_equivalent` | 2 | `stage 11: the solver proved the mutant` | M5: a mutant the solver proves equal (a reworded comment) fails the control |
| `control_two_lines` | 2 | `stage 11: the mutant must differ from the child in exactly one line` | M5: a mutant must differ from the child in exactly one line |
| `directive` | 3 | `a line outside every module` | an untouched file has a directive the split does not know (`` `celldefine ``) between modules: a tool failure, never a guess |
| `h1` | 1 | `NOT PROVEN:` | the output is the inverted register; not proven |
| `h1b` | 1 | `3 of` | B1: a no-reset flag; the output differs only before the first event (0 against 7), so only induction could prove it; refused on exactly the 3 differing bits |
| `h1b_ok` | 0 | `PROVEN:` | the same move with the child's constant unchanged is proven |
| `h1bok` | 0 | `PROVEN:` | round 2 M1: a correct move whose child output is a register; proven only with opt_clean after the hide line |
| `h1b_parent` | 2 | `stage 12: a line removed from the parent is not in the child` | B1 as the review wrote it: the parent's own output line changes, which stage 12 refuses before any solver runs |
| `h2` | 1 | `NOT PROVEN:` | M1: two child input bits tied to x where the base had 0; -undef leaves them unproven |
| `h3` | 2 | `stage 0b` | B2: a constant driven onto the top input b; the simulator's lint already refuses it (ASSIGNIN) |
| `h3b` | 2 | `stage 5 preconditions` | B2: a second constant driver on an internal net; check -assert refuses |
| `h4` | 2 | `stage 5 preconditions` | B2: a combinational loop with no solution exactly where the head differs; check -assert refuses |
| `h5` | 2 | `stage 8 pairing` | M3: the output-less monitor moves into the child and a second one with an inverted input appears in the parent; the pairing assertion names it |
| `h5b` | 1 | `1 of` | round 2 minor 2: the child is named c and an untouched module sync; only the instance's own module is flattened, so sync stays a black box and the fault is still found |
| `h5c` | 1 | `1 of` | N1: an untouched instance whose output nothing reads gets an inverted input; without the keep line both copies are cleaned away and it is proven; with it, 1 cell is unproven |
| `h5c_moved` | 1 | `1 of` | N1 with the untouched instance moved into the child and renamed back by the map; its inverted input is still found |
| `h6` | 2 | `stage 6` | B3: the instance swaps two outputs and three map rows would swap them back; a row whose child path is not inside the instance is refused |
| `h6_nomap` | 1 | `NOT PROVEN:` | the same swap with an honest map is not proven |
| `h7` | 2 | `stage 5 preconditions` | M2: a two-read-port RAM with initial contents, word 0 from a parameter (1 against 9); memory_map turns it into registers with init values, which the init line refuses |
| `h9` | 1 | `NOT PROVEN:` | an immediate assume in the head cannot narrow the proof |
| `map_columns` | 2 | `a row is two names` | a map row with a third column |
| `map_command` | 2 | `not a name` | a map row that carries a second command |
| `map_duplicate` | 2 | `appears twice` | a name twice in the map |
| `map_missing` | 2 | `stage 6 map` | a map row whose child path does not exist |
| `map_none` | 1 | `NOT PROVEN:` | the correct move without its map: reported, not required to fail (minor 5) |
| `map_outside` | 2 | `is not inside u_c` | a map row whose child path is outside the instance |
| `map_port` | 2 | `stage 6 map` | a map row whose parent name is a top port |
| `map_under` | 2 | `is inside u_c` | a map row whose parent name is inside the instance |
| `memory` | 0 | `PROVEN:` | a one-port RAM kept as a memory cell moves; the map renames it and the tool sets its MEMID |
| `memory_nomap` | 2 | `stage 8 pairing` | the same RAM without its map row: the memory cell is unpaired and named |
| `nettype` | 2 | `stage 12: the child's first line` | the child does not start with `` `default_nettype none `` |
| `nothing` | 2 | `stage 8 pairing` | round 2 minor 3: a parent with nothing to compare is refused, never proven |
| `ok` | 0 | `PROVEN:` | a correct move: a register and its sum into the child; an untouched instance reads the child's output |
| `ok_control` | 0 | `control: the solver refuses the mutant` | the correct move with the author's control: the sum off by one in the mutant |
| `parent_hunks` | 2 | `stage 12: the parent's added lines must sit in one hunk` | the parent gains lines in two places |
| `pd` | 2 | `stage 0b` | M4: a child parameter without a default and its override missing; the shape lint refuses |
| `pd_default` | 2 | `stage 12: a new line of the child holds '='` | a child parameter with a default is refused (stage 12) |
| `pd_ok` | 0 | `PROVEN:` | the same child with every override given is proven |
| `pdsplit` | 2 | `stage 12: a new line of the child holds '='` | round 2 minor 1: a default written on its own line is refused too |
| `removed_changed` | 2 | `stage 12: a line removed from the parent is not in the child` | a removed line reaches the child changed |
| `resetall` | 0 | `PROVEN:` | an untouched file in the style of the vendored AXI files, `` `resetall `` and `` `timescale `` around its module; the split reads `` `resetall `` as `` `default_nettype wire `` |
| `rom_differs` | 2 | `stage 4: head: rom.hex differs` | M6: an untouched module reads a ROM image the head's gate generates differently; the solver never sees it, the input compare does |
| `rom_outside` | 2 | `outside its checkout` | round 2 minor 4: an input read from outside the checkout is refused |
| `rom_same` | 0 | `PROVEN:` | the same move with the same image is proven |
| `shape_default` | 0 | `PROVEN:` | the record's own header at the default parameters |
| `shape_header_only` | 2 | `stage 0b` | round 2 M2: the second header at the default parameters |
| `shape_mismatch` | 2 | `stage 0b` | round 2 M2: a header and a parameter that no build pairs; the design's own guard, made fatal by the lint |
| `shape_real` | 0 | `PROVEN:` | a second header with its own parameter |
| `shapes` | 0 | `PROVEN:` | the driver's fixture: the shape case with a control and two tables (move_proof_selftest.sh) |
| `stub` | 2 | `stage 7` | an untouched instance moves into the child with another parameter value; its black box differs |
| `two_changed` | 2 | `stage 1: exactly one source must change` | two existing sources change |
| `two_sources` | 2 | `stage 1: the head's record must add exactly one source` | the head's record adds a second new source |
| `wdir` | 2 | `stage 2` | the child's file also redefines an untouched module; the split refuses a module defined twice |
| `wrong_instance` | 2 | `stage 3b scope` | --instance names an untouched instance, not the child's |
