# Fixtures of scripts/move_proof.sh

Each directory is one case: base/ and head/ are two checkouts, map is the name map, head/mutant/c.sv is the control when there is one, and expect holds the exit status, a text the output must contain and extra options. gate.sh stands in for syn/yosys/run.sh; each checkout links to it as gate. scripts/move_proof_selftest.sh runs every case.

Every case and this file are written by make_move_fixtures.py, one directory up, from the case modules beside it (move_cases_circuit.py and move_cases_sources.py); gate.sh is written by hand. To change a case, change its module and run `python3 -I scripts/proof_fixtures/make_move_fixtures.py DIRECTORY` into a directory that holds only a copy of gate.sh, then replace this directory with it. The self-test fails when the committed tree is not what the modules write.

Exit status: 0 proven, 1 not proven, 2 refused, 3 tool failure.

| Case | Exit | Must say | What it plants |
|---|---|---|---|
| `attribute` | 2 | `stage 12: a new line of the parent holds an attribute` | a new line carries an attribute |
| `clock` | 1 | `NOT PROVEN:` | the child on the other clock: clocks are data, so the difference is seen |
| `clock_ok` | 0 | `PROVEN:` | the child on its own clock is proven |
| `control_broken` | 2 | `stage 11: the run on the mutant stopped` | a mutant that does not convert is a stopped control, never a passed one |
| `control_equivalent` | 2 | `stage 11: the solver proved the mutant` | a mutant the solver proves equal (a reworded comment) fails the control |
| `control_two_lines` | 2 | `stage 11: the mutant must differ from the child in exactly one line` | a mutant must differ from the child in exactly one line |
| `directive` | 3 | `a line outside every module` | an untouched file has a directive the split does not know (celldefine) between modules: a tool failure, never a guess |
| `h1` | 1 | `NOT PROVEN:` | the output is the inverted register; not proven |
| `h1b` | 1 | `3 of` | a no-reset flag; the output differs only before the first event (0 against 7), so only induction could prove it; refused on exactly the 3 differing bits |
| `h1b_ok` | 0 | `PROVEN:` | the same move with the child's constant unchanged is proven |
| `h1b_parent` | 2 | `stage 12: a line removed from the parent is not in the child` | the parent's own output line changes as well, which the source rules refuse before any solver runs |
| `h1bok` | 0 | `PROVEN:` | a correct move whose child output is a register; proven only with opt_clean after the hide line |
| `h2` | 1 | `NOT PROVEN:` | two child input bits tied to x where the base had 0; the solver models x, so they are unproven |
| `h3` | 2 | `stage 0b` | a constant driven onto the top input b; the simulator's lint already refuses it (ASSIGNIN) |
| `h3b` | 2 | `stage 5 preconditions` | a second constant driver on an internal net; check -assert refuses |
| `h4` | 2 | `stage 5 preconditions` | a combinational loop with no solution exactly where the head differs; check -assert refuses |
| `h5` | 2 | `stage 8 pairing` | the output-less monitor moves into the child and a second one with an inverted input appears in the parent; the pairing assertion names it |
| `h5b` | 1 | `1 of` | the child is named c and an untouched module sync; only the instance's own module is flattened, so sync stays a black box and the fault is still found |
| `h5c` | 1 | `1 of` | an untouched instance whose output nothing reads gets an inverted input; without the keep line both copies are cleaned away and it is proven; with it, 1 cell is unproven |
| `h5c_moved` | 1 | `1 of` | the unused untouched instance moved into the child and renamed back by the map; its inverted input is still found |
| `h6` | 2 | `stage 6` | the instance swaps two outputs and three map rows would swap them back; a row whose child path is not inside the instance is refused |
| `h6_nomap` | 1 | `NOT PROVEN:` | the same swap with an honest map is not proven |
| `h7` | 2 | `stage 12: a moved line holds code only a simulator runs` | a two-read-port RAM with initial contents, word 0 from a parameter (1 against 9); the moved initial block is code the source rules refuse |
| `h7_reg` | 2 | `stage 5 preconditions` | a register whose declared power-up value comes from a parameter (1 against 9); the init line refuses a register with an init value |
| `h9` | 2 | `stage 12: a new line of the parent holds` | an immediate assume in the head's new lines is refused by the source rules; without them the solver still does not let it narrow the proof |
| `header_spans` | 2 | `which the parent includes, must close all it opens` | a conditional opened by one header the parent includes and closed by another, around the moved lines |
| `map_columns` | 2 | `a row is two names` | a map row with a third column |
| `map_command` | 2 | `not a name` | a map row that carries a second command |
| `map_comment` | 0 | `PROVEN:` | a map row with a trailing comment, as scripts/proof_name_map.py reads one, is proven |
| `map_duplicate` | 2 | `appears twice` | a name twice in the map |
| `map_missing` | 2 | `stage 6 map` | a map row whose child path does not exist |
| `map_none` | 1 | `NOT PROVEN:` | the correct move without its map: reported, not required to fail |
| `map_outside` | 2 | `is not inside u_c` | a map row whose child path is outside the instance |
| `map_port` | 2 | `stage 6 map` | a map row whose parent name is a top port |
| `map_under` | 2 | `is inside u_c` | a map row whose parent name is inside the instance |
| `memory` | 0 | `PROVEN:` | a one-port RAM kept as a memory cell moves; the map renames it and the tool sets its MEMID |
| `memory_nomap` | 2 | `stage 8 pairing` | the same RAM without its map row: the memory cell is unpaired and named |
| `moved_from_conditional` | 2 | `stage 12: a line removed from the parent is not in the child` | a plain line moves out of an ifdef SYNTHESIS that stays in the parent, so only the head drives s in simulation |
| `moved_macro` | 2 | `stage 12: a moved line sits inside a conditional` | a moved conditional tests a macro other than SYNTHESIS, whose state at the child's place in the source order no text rule can check |
| `nettype` | 2 | `stage 12: the child's first line` | the child does not start with default_nettype none |
| `new_generate` | 2 | `stage 12: a new line of the child holds a procedural or generate word` | the moved sum inside a new generate branch that is always on: a new line may declare, connect and instantiate, never open a block |
| `nothing` | 2 | `stage 8 pairing` | a parent with nothing to compare is refused, never proven |
| `ok` | 0 | `PROVEN:` | a correct move: a register and its sum into the child; an untouched instance reads the child's output |
| `ok_control` | 0 | `control: the solver refuses the mutant` | the correct move with the author's control: the sum off by one in the mutant |
| `param_twice` | 2 | `--param N_P is given twice` | a parameter given twice: the verdict line must name the shape that was proven |
| `parent_hunks` | 2 | `stage 12: the parent's added lines must sit in one hunk` | the parent gains lines in two places |
| `pd` | 2 | `stage 0b` | a child parameter without a default and its override missing; the shape lint refuses |
| `pd_default` | 2 | `stage 12: a new line of the child holds '='` | a child parameter with a default is refused (stage 12) |
| `pd_ok` | 0 | `PROVEN:` | the same child with every override given is proven |
| `pdsplit` | 2 | `stage 12: a new line of the child holds '='` | a parameter default written on its own line is refused too |
| `pragma_across` | 2 | `holds a translate pragma` | an untouched file ends in translate_off and a later one starts with translate_on; in the head the child's file sorts between them |
| `pragma_comment` | 2 | `holds a vendor pragma` | the new instance line ends in a synthesis pragma comment |
| `pragma_moved` | 2 | `holds a translate pragma` | the base hides the sum between a pragma pair; the child moves the pair verbatim and adds a closing and an opening line inside it, so the sum is no longer hidden |
| `pragma_off` | 2 | `holds a translate pragma` | new child lines put the moved register between translate_off and translate_on, so the bitstream flow would build the head without it |
| `pragma_synthesis` | 2 | `holds a translate pragma` | the same with Vivado's own spelling, synthesis translate_off |
| `record_header` | 2 | `stage 1: the head's record has other include directories` | the head's record selects another header directory than the base's; a header option must not hide that, because the records are compared before any header is put in |
| `removed_changed` | 2 | `stage 12: a line removed from the parent is not in the child` | a removed line reaches the child changed |
| `resetall` | 0 | `PROVEN:` | an untouched file in the style of the vendored AXI files, resetall and timescale around its module; the split reads resetall as default_nettype wire |
| `rom_alias` | 2 | `stage 4: head: rom.hex differs` | the same changed image read through a path that starts in the module directory, modules/../rom.hex: every path is resolved before it is compared |
| `rom_differs` | 2 | `stage 4: head: rom.hex differs` | an untouched module reads a ROM image the head's gate generates differently; the solver never sees it, the input compare does |
| `rom_links` | 2 | `stage 4: base read a.hex through a symbolic link` | an untouched module reads two images through links that the head swaps |
| `rom_outside` | 2 | `outside its checkout` | an input read from outside the checkout is refused |
| `rom_same` | 0 | `PROVEN:` | the same move with the same image is proven |
| `rom_space` | 2 | `stage 4: base: Yosys lists a file name with an escaped character` | an untouched module reads a changed image whose name holds a space; two zero images named like its halves sit beside it on both sides |
| `second_module` | 2 | `stage 12: the child's file must declare one module` | the child's file also defines a second module; the source rules refuse it |
| `shape_default` | 0 | `PROVEN:` | the record's own header at the default parameters |
| `shape_header_only` | 2 | `stage 0b` | the second header at the default parameters |
| `shape_mismatch` | 2 | `stage 0b` | a header and a parameter that no build pairs; the design's own guard, made fatal by the lint |
| `shape_real` | 0 | `PROVEN:` | a second header with its own parameter |
| `shapes` | 0 | `PROVEN:` | the driver's fixture: the shape case with a control and its tables (move_proof_selftest.sh) |
| `shapes_record` | 2 | `stage 1: the head's record has other include directories` | the driver's fixture of a changed record: the gate-style row, which uses the record's own header, is refused at stage 1 |
| `sim_behaviour` | 2 | `stage 12:` | in the child the moved sum is synthesis-only and another circuit drives it in simulation |
| `sim_commented` | 2 | `stage 12:` | the moved check kept verbatim inside a new block comment, so it never runs in simulation |
| `sim_context` | 2 | `stage 12: a line removed from the parent is not in the child` | the parent keeps a conditional's synthesis line, now unconditional, and the child gets the rest; both drive t in simulation |
| `sim_genoff` | 2 | `stage 12: a moved line sits inside a conditional` | the moved check inside a new generate branch that is never on |
| `sim_ifdef` | 2 | `stage 12:` | the moved check wrapped in a new ifdef SYNTHESIS, so it never runs in simulation |
| `sim_moved` | 2 | `stage 12: a moved line sits inside a conditional` | a simulation-only check moved verbatim with the logic: the solver cannot see it, so it is refused |
| `sim_param` | 2 | `stage 12: a moved line sits inside a conditional` | the moved check compares with a parent constant, which the head passes changed through a new child parameter |
| `sim_parent` | 2 | `stage 12: a new line of the parent sits inside a conditional` | in the parent the instance is synthesis-only and another circuit drives its output in simulation |
| `sim_port` | 2 | `stage 12: a moved line sits inside a conditional` | the moved check reads a top input, which the head ties to 0 through a new child port |
| `sim_print` | 2 | `stage 12: a moved line holds a system task or function: $display` | a moved print outside any conditional: a system task only a simulator runs |
| `stub` | 2 | `stage 7` | an untouched instance moves into the child with another parameter value; its black box differs |
| `two_changed` | 2 | `stage 1: exactly one source must change` | two existing sources change |
| `two_sources` | 2 | `stage 1: the head's record must add exactly one source` | the head's record adds a second new source |
| `wdir` | 2 | `stage 2: base: module box is defined twice` | two untouched files define the same module; the split refuses a module defined twice |
| `wrong_instance` | 2 | `stage 3b scope` | --instance names an untouched instance, not the child's |
| `x_refine` | 1 | `stage 10: reverse:` | the base's sum is x in reset and the child's is 0: a refinement synthesis may make, but not the same circuit; the reverse solve refuses it |
| `x_reset` | 1 | `stage 10: reverse:` | the base resets its register to x and the child to 0: proven one way, so the reverse solve (the head as the reference) leaves the register unproven |
| `z_constant` | 2 | `stage 5: head: a constant holds high impedance` | the flag's idle output released (4'bzzzz) where the base drives 0: refused as tri-state |
| `z_input` | 2 | `stage 5: head: a constant holds high impedance` | the same two bits tied to high impedance: tri-state logic is refused before the solver, which would read z as x |
| `z_parent` | 2 | `stage 5: base: a constant holds high impedance` | the base's parent releases its output in reset and the child drives 0: the base is refused as tri-state |
