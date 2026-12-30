# Fixtures of scripts/move_proof.sh

Each directory is one case: base/ and head/ are two checkouts, map is the name map of a move (a case without one is a change that keeps the design), head/mutant/c.sv is the control when there is one, late/ holds files the self-test puts into both checkouts after their commits, as files git does not track, outside/ holds a repository beside the two checkouts, and expect holds the exit status, a text the output must contain and extra options. gate.sh stands in for syn/yosys/run.sh: the self-test copies it into both checkouts as gate, except into a head that holds a gate of its own, because its move changes the gate as a move may. No case holds a symbolic link. scripts/move_proof_selftest.sh runs every case.

Every case and this file are written by make_move_fixtures.py, one directory up, from the case modules beside it (move_cases_circuit.py, move_cases_generate.py, move_cases_identity.py, move_cases_shapes.py, move_cases_sources.py and move_cases_reviews.py); gate.sh is written by hand. To change a case, change its module and run `python3 -I scripts/proof_fixtures/make_move_fixtures.py DIRECTORY` into a directory that holds only a copy of gate.sh, then replace this directory with it. The self-test fails when the committed tree is not what the modules write.

Exit status: 0 proven, 1 not proven, 2 refused, 3 tool failure.

| Case | Exit | Must say | What it plants |
|---|---|---|---|
| `attribute` | 0 | `PROVEN:` | a keep attribute on the new instance line, which cannot change what the circuit computes |
| `block_child` | 0 | `parameters none; a move, g_here.u_c of c in the top` | a correct move into a child inside a generate block, named by its path, with its control |
| `block_child_denied` | 2 | `--expect-child no, so the head must keep the instances of p; it adds: c$p.g_here.u_c` | the caller states a shape without the child, and the child is there |
| `block_child_fault` | 1 | `NOT PROVEN:` | the same move with another constant in the child (5 for 3) |
| `block_child_state` | 2 | `state: the head holds 12 bits of registers and memories, the base 8` | the correct move, but the head adds a register nobody reads, hidden from lint |
| `block_default_name` | 0 | `a move, genblk1.u_c of c in the top` | a correct move into a child inside a block without a name, by the default one |
| `block_loop` | 2 | `has a generate index: a child inside a generate loop cannot be proven` | a correct move of each lane of a generate loop: an instance with an index is refused |
| `block_none` | 0 | `parameters S=1; a kept design, no g_here.u_c in this shape, as the caller states` | the shape without the block, stated by the caller: the top keeps its circuit, no child |
| `block_none_control` | 2 | `--mutant needs a shape that holds the child` | a mutant given for a shape stated to have no child, which would never read it |
| `block_none_fault` | 1 | `NOT PROVEN:` | the shape without the child, stated, but the block it builds instead has changed |
| `block_none_monitor` | 2 | `--expect-child no, so the head must keep the instances of p; it adds: box$p.u_spare` | the shape without the child, stated, but the head adds an instance no port shows |
| `block_none_monitor_stateless` | 2 | `--expect-child no, so the head must keep the instances of p; it adds: inv$p.u_spare` | the same with an instance that holds no state, so the state count says nothing of it |
| `block_none_removed` | 2 | `keep the instances of p; it adds: none; it removes: box$p.u_spare` | the shape without the child, stated, but the head drops an instance no port shows |
| `block_none_state` | 2 | `state: the head holds 8 bits of registers and memories, the base 4` | the shape without the child, stated, but the head adds a register nobody reads |
| `block_none_unnamed` | 2 | `the instances the head adds in p must be g_here.u_c of c alone; it adds: none; it removes: none` | the shape without the block, not stated: a missing child is never taken as right |
| `block_second_child` | 2 | `the instances the head adds in p must be g_here.u_c of c alone` | the head builds the child twice, once outside the block |
| `block_second_child_stateless` | 2 | `the instances the head adds in p must be g_here.u_c of c alone; it adds: c$p.g_here.u_c c$p.u_c` | the same with a child that holds no state, so the state count says nothing of the second one |
| `block_shapes` | 0 | `PROVEN:` | the driver's fixture of the two shapes, with a control (move_proof_selftest.sh) |
| `block_statement` | 2 | `is neither yes nor no` | a statement that is neither yes nor no |
| `block_wrong_path` | 2 | `the instances the head adds in p must be g_there.u_c of c alone; it adds: c$p.g_here.u_c` | the path names another block than the one the child is in |
| `box_state` | 2 | `state: the head holds 12 bits of registers and memories, the base 8` | the correct move, but an untouched module in the parent's file gains a register nobody reads, which the clean-up before the identity check would drop |
| `cfg_only8` | 0 | `PROVEN:` | Review B, round 2: the parent adds 1 only when the header's SRC_C is over 4, so only the eight row differs; in the record's own row, header one, it is proven |
| `clock` | 1 | `NOT PROVEN:` | the child and an untouched register trade clocks: clocks are data, so the difference is seen |
| `clock_ok` | 0 | `PROVEN:` | the child on its own clock is proven |
| `control_broken` | 2 | `control: the run on the mutant stopped` | a mutant that does not elaborate is a stopped control, never a passed one |
| `control_equivalent` | 2 | `control: the solver proved the mutant` | a mutant the solver proves equal (a reworded comment) fails the control |
| `control_two_lines` | 2 | `control: the mutant must differ from the child in exactly one line` | a mutant must differ from the child in exactly one line |
| `directive` | 2 | `=A:blackbox` | an untouched module inside celldefine, which sv-elab reads as an empty black box that no identity matched: the black-box count refuses it |
| `h1` | 1 | `NOT PROVEN:` | the output is the inverted register; not proven |
| `h1b` | 1 | `3 of` | a no-reset flag; the output differs only before the first event (0 against 7), so only induction could prove it; refused on exactly the 3 differing bits |
| `h1b_ok` | 0 | `PROVEN:` | the same move with the child's constant unchanged is proven |
| `h1b_parent` | 1 | `3 of` | the parent's own output line changes as well (0 against 7): the solver finds the 3 differing bits |
| `h1bok` | 0 | `PROVEN:` | a correct move whose child output is a register; proven only with opt_clean after the hide line |
| `h2` | 1 | `NOT PROVEN:` | two child input bits tied to x where the base had 0; the solver models x, so they are unproven |
| `h3` | 2 | `lint: head: the shape fails the simulator's lint` | a constant driven onto the top input b; the simulator's lint already refuses it (ASSIGNIN) |
| `h3b` | 2 | `check -assert` | a second constant driver on an internal net; check -assert refuses |
| `h4` | 2 | `check -assert` | a combinational loop with no solution exactly where the head differs; check -assert refuses |
| `h5` | 2 | `identity: head: the instances the head adds` | the output-less monitor moves into the child and a second one with an inverted input appears in the parent, which no port shows: an instance the head adds besides the child is refused |
| `h5_stateless` | 2 | `identity: head: the instances the head adds` | h5 with a monitor that holds no state, so the state count says nothing of it |
| `h5b` | 1 | `1 of` | the child is named c and an untouched module sync; only the instance's own module is flattened, so sync stays a black box and the fault is still found |
| `h5c` | 1 | `1 of` | an untouched instance whose output nothing reads gets an inverted input; without the keep line both copies are cleaned away and it is proven; with it, 1 cell is unproven |
| `h5c_moved` | 1 | `1 of` | the unused untouched instance moved into the child and renamed back by the map; its kept register still finds the inverted input |
| `h6` | 2 | `is not inside u_c` | the instance swaps two outputs and three map rows would swap them back; a row whose child path is not inside the instance is refused |
| `h6_nomap` | 1 | `NOT PROVEN:` | the same swap with an honest map is not proven |
| `h7` | 2 | `t:$meminit` | a two-read-port RAM with initial contents, word 0 from a parameter (1 against 9): a memory with contents is refused right after flattening |
| `h7_reg` | 2 | `a:init` | a register whose declared power-up value comes from a parameter (1 against 9); the init line refuses a register with an init value |
| `h9` | 2 | `t:$check` | an immediate assume in the head's parent, which could narrow the proof: sv-elab makes it a check cell, which the netlist checks refuse |
| `header_spans` | 0 | `PROVEN:` | an ifdef SYNTHESIS opened by one header the parent includes and closed by another, around the moved lines: they differ only without SYNTHESIS |
| `identity_deep` | 2 | `t:$meminit` | the head's gate changes the image of a module two levels below an untouched instance: its netlist with everything below it differs, so it is flattened and refused |
| `ignored_row_header` | 2 | `configs/generated/eight/k.svh, which is not committed` | the same sums, and a stale k.svh that git ignores in the row's header directory, which comes first: the readers take it, so the dependency list names a file that is not committed |
| `images_link` | 2 | `images: the image b.hex of B_HEX is missing, empty or a link` | a bound image that is a symbolic link |
| `images_ok` | 0 | `PROVEN:` | two bound images with different contents are proven |
| `images_twins` | 2 | `two image parameters of p read the same contents` | two bound images with the same contents, so a swap could not be seen |
| `include_order` | 1 | `NOT PROVEN:` | the base adds KA (1) and the child KB (2), from the committed inc/k.svh; a stale rtl/k.svh that git ignores, with KB 1, sits beside the sources. The simulator takes inc/k.svh, and sv-elab, which would take the file beside the including one, reads a copy without it |
| `inout_box` | 1 | `NOT PROVEN: inout ports` | an untouched instance reads its input through an inout port, and the head drives it with another sum: the pairing joins an inout and compares nothing there, so an inout port anywhere below the top is not proven |
| `loop_neighbour` | 2 | `a module name the tool cannot hand Yosys: box$p.g_lane[0].u_box` | a change that keeps the design beside untouched instances in a generate loop: their names hold an index, which the tool does not hand Yosys |
| `map_columns` | 2 | `a row is two names` | a map row with a third column |
| `map_command` | 2 | `not a name` | a map row that carries a second command |
| `map_comment` | 0 | `PROVEN:` | a map row with a trailing comment, as scripts/proof_name_map.py reads one, is proven |
| `map_duplicate` | 2 | `appears twice` | a name twice in the map |
| `map_memory_index` | 0 | `PROVEN:` | two memories whose names differ by an index's brackets: each row sets the MEMID of its own |
| `map_missing` | 2 | `map, head` | a map row whose child path does not exist |
| `map_none` | 1 | `NOT PROVEN:` | the correct move without its map: reported, not required to fail |
| `map_outside` | 2 | `is not inside u_c` | a map row whose child path is outside the instance |
| `map_port` | 2 | `map, head` | a map row whose parent name is a top port |
| `map_under` | 2 | `is inside u_c` | a map row whose parent name is inside the instance |
| `masked` | 2 | `lint: the head's lint says a net lost its driver or its reader` | Review A, round 3: a print behind a block comment that holds //, moved with the logic; the head ties the print's input to 0, so the lint refuses it first, and the print cell without the lint |
| `memory` | 0 | `PROVEN:` | a one-port RAM kept as a memory cell moves; the map renames it and the tool sets its MEMID |
| `memory_init` | 2 | `t:$meminit` | the same RAM with an initial word from a parameter (1 against 9): the memory is shared by name, so only the check right after flattening sees its contents, and refuses them |
| `memory_nomap` | 2 | `pairing, proof` | the same RAM without its map row: the memory cell is unpaired and named |
| `memory_nomap_marked` | 2 | `pairing, proof` | the RAM without its map row, written inverted in the child; the sources set the attribute the pairing marks cells with, and no output shows the difference |
| `memory_read_init` | 2 | `w:* a:init %i` | the one-port RAM with the same power-up value (1) on its read register on both sides: memory_dff would fold it into the memory cell, so the check runs right after flattening and refuses it |
| `memory_read_init_differs` | 2 | `w:* a:init %i` | the same with another power-up value in the head (1 against 9): refused by the same check, not by an assertion inside Yosys |
| `memory_read_order` | 0 | `PROVEN:` | a RAM with two read ports stays in the parent, its read lines in the other order: the sides number its ports differently, so it becomes registers before the pairing, and the move is proven |
| `moved_from_conditional` | 0 | `PROVEN:` | a plain line moves out of an ifdef SYNTHESIS that stays in the parent, so only the head drives s in simulation: outside the claim |
| `moved_macro` | 0 | `PROVEN:` | a moved print under a macro no build defines: not in the netlist, and prints are never claimed |
| `nettype` | 0 | `PROVEN:` | the child does not start with default_nettype none; the reader carries the directive across files as Vivado does, and the netlists are equal |
| `new_generate` | 0 | `PROVEN:` | the moved sum inside a new generate branch that is always on: the same netlist |
| `nothing` | 2 | `less than the minimum number 1` | a parent with no output, no state and no net, so nothing to compare: refused, never proven |
| `ok` | 0 | `PROVEN:` | a correct move: a register and its sum into the child; an untouched instance reads the child's output |
| `ok_control` | 0 | `control: the solver refuses the mutant` | the correct move with the author's control: the sum off by one in the mutant |
| `outside_header` | 2 | `k.svh, which is not a plain path inside the checkout` | a comment change in a source that includes a header outside both checkouts, which another repository tracks |
| `param_twice` | 2 | `--param N_P is given twice` | a parameter given twice: the verdict line must name the shape that was proven |
| `parent_hunks` | 2 | `lint: the head's lint says a net lost its driver or its reader` | the parent gains a wire nothing drives or reads: the lint refuses the new warning |
| `pd` | 2 | `lint: head: the shape fails the simulator's lint` | a child parameter without a default and its override missing; the shape lint refuses |
| `pd_default` | 0 | `PROVEN:` | a child parameter with a default, and the parent passes the same value: the netlists are equal |
| `pd_ok` | 0 | `PROVEN:` | the same child with every override given is proven |
| `pdsplit` | 0 | `PROVEN:` | the default, written on its own line, left to apply: every row elaborates the real shape, so the default is what the solver compares |
| `pragma_across` | 2 | `elaboration: base:` | an untouched file ends in translate_off and a later one starts with translate_on; the reader refuses the unpaired directive |
| `pragma_comment` | 0 | `PROVEN:` | the new instance line ends in a synthesis comment that holds none of the four strings and cannot change what the circuit computes |
| `pragma_moved` | 2 | `holds 'translate_'` | the base hides the sum between a pragma pair; the child moves the pair verbatim and adds a closing and an opening line inside it, so the sum is no longer hidden |
| `pragma_off` | 2 | `holds 'translate_'` | new child lines put the moved register between translate_off and translate_on, so the bitstream flow would build the head without it |
| `pragma_synthesis` | 2 | `holds 'translate_'` | the same with Vivado's own spelling, synthesis translate_off |
| `quoted_module` | 1 | `NOT PROVEN:` | no move: another parameter exchanges the two inputs of an instance whose module and ports have a double quote in their names |
| `r3_kept_check` | 2 | `lint: the head's lint says a net lost its driver or its reader` | Review B, round 3: the counter a kept simulation check reads moves into the child, so the parent's copy has no driver: the lint refuses |
| `record_header` | 2 | `record: the head's record has other include directories` | the head's gate selects another header directory than the base's; a header option must not hide that, because the records are compared before any header is put in |
| `removed_changed` | 0 | `PROVEN:` | a moved line reaches the child with other white space |
| `renumbered` | 0 | `the same after renaming its internal names: box$p.u_box` | a correct move behind which the reader numbers an untouched instance in another order: the same under canonical names, so it stays a black box |
| `renumbered_constant` | 1 | `NOT PROVEN:` | the renumbered instance also gets another constant (9 for 1): it differs under canonical names, is flattened and not proven |
| `renumbered_quote` | 1 | `NOT PROVEN:` | an adder and a subtractor change places in an untouched file, inside an instance whose names hold a double quote: no use of an internal name may be taken for a string |
| `renumbered_rom` | 0 | `the same after renaming its internal names: box$p.u_box` | the same move with a table with contents in that instance: flattened, it would be refused |
| `renumbered_rom_word` | 2 | `t:$meminit` | the renumbered instance also gets another table word (9 for 1): it differs under canonical names, is flattened, and its contents are refused |
| `renumbered_twins` | 2 | `flattened, its internal names cannot be told apart: box$p.u_box` | the correct move behind an instance with two cells nothing tells apart: it is flattened, the report says why, and its assertions are refused |
| `resetall` | 0 | `PROVEN:` | an untouched file in the style of the vendored AXI files, resetall and timescale around its module |
| `rom_differs` | 2 | `t:$meminit` | an untouched module reads a ROM image the head's gate writes differently: the instance's netlist changes, so it is flattened, and the memory with contents is refused |
| `rom_outside` | 0 | `PROVEN:` | an image read from outside the checkout lands in the netlist like any other, where identity compares it |
| `rom_same` | 0 | `PROVEN:` | the same move with the same image is proven |
| `row12` | 0 | `PROVEN:` | Review A, round 2: the parent inverts the child's input only when N_STREAMS is 8 and the control is in the fabric, so only the ax7101_8x8-fabric row differs; in the record's own row it is proven |
| `same_added_file` | 2 | `may only modify files` | a change that keeps the design adds no file |
| `same_code` | 1 | `NOT PROVEN:` | the same without a move, but a code character changed: not proven |
| `same_comment` | 0 | `PROVEN:` | a comment-only change, without a child or a map: the head reads the base's sources and the netlists are compared as for a move |
| `same_hidden_code` | 0 | `the record's defines` | code under a macro the record does not set changes: no build of this row reads it, so the netlists are equal and the proof says so for this row alone; the claim line names the record's defines |
| `same_state` | 2 | `state: the head holds 12 bits of registers and memories, the base 8: a move adds none` | a change that keeps the design adds a register nobody reads, hidden from the lint |
| `same_state_memory` | 2 | `state: the head holds 32 bits of registers and memories, the base 16: a move adds none` | a change that keeps the design doubles a memory's words, the new ones unused |
| `same_unread` | 2 | `inputs: tb/bench.sv changed, but this row does not read it` | a comment in a file the row does not read: the proof would say nothing about it, so it is refused |
| `second_module` | 2 | `elaboration: head:` | the child's file also defines a module the base defines elsewhere: the reader refuses |
| `shape_default` | 0 | `PROVEN:` | the record's own header at the default parameters |
| `shape_header_only` | 2 | `lint: base: the shape fails the simulator's lint` | the second header at the default parameters |
| `shape_mismatch` | 2 | `lint: base: the shape fails the simulator's lint` | a header and a parameter that no build pairs; the design's own guard, an error in the lint |
| `shape_real` | 0 | `PROVEN:` | a second header with its own parameter |
| `shapes` | 0 | `PROVEN:` | the driver's fixture: the shape case with a control and its tables (move_proof_selftest.sh) |
| `shapes_absent` | 2 | `map, head` | the row names a shape that lacks the register |
| `shapes_driver` | 0 | `PROVEN:` | the driver's fixture of the two shapes, with a control (move_proof_selftest.sh) |
| `shapes_empty` | 2 | `a row is two names` | a row that names no shape after only: |
| `shapes_few` | 0 | `PROVEN:` | the same map in a shape the row does not name, which lacks the register: proven |
| `shapes_first` | 0 | `PROVEN:` | the same, with this shape's pattern before the other |
| `shapes_hidden` | 2 | `a map row for other shapes, or a wrong --shape, head` | the row names the wrong shape, and this one has the register: refused, not left unpaired |
| `shapes_hidden_memory` | 2 | `a map row for other shapes, or a wrong --shape, head` | a row that names the wrong shape for a memory, which this shape has |
| `shapes_kept` | 2 | `--shape is about a move's map` | --shape on a change that keeps the design, which has no map |
| `shapes_letter` | 2 | `a row is two names` | a letter outside ASCII, which some locales count among a to z |
| `shapes_list` | 0 | `PROVEN:` | a row that names two patterns, the second of them this shape's |
| `shapes_more` | 0 | `PROVEN:` | a map row for the shapes it names, in one of them: used, so the move is proven |
| `shapes_no_parent` | 2 | `map names, base` | a row for this shape whose parent name the base lacks, though the child has the other name |
| `shapes_question` | 2 | `a row is two names` | a ? in a pattern, which the shell would match too |
| `shapes_record` | 2 | `record: the head's record has other include directories` | the driver's fixture of a changed record: the gate-style row, which uses the record's own header, is refused at the record stage |
| `shapes_unsaid` | 2 | `the row names its shapes, so the run needs --shape` | a map whose rows name shapes, and a run that does not say its own |
| `shapes_wildcard` | 2 | `a row is two names` | a pattern with another wildcard than * |
| `sim_behaviour` | 0 | `PROVEN:` | in the child the moved sum is synthesis-only and another circuit drives it in simulation: outside the claim |
| `sim_commented` | 0 | `PROVEN:` | the moved check kept verbatim inside a new block comment, so it never runs in simulation: it differs only without SYNTHESIS |
| `sim_context` | 2 | `lint: the head's lint says a net lost its driver or its reader` | the parent keeps a conditional's synthesis line, now unconditional, and the child gets the rest, so with SYNTHESIS the child's output t has no driver: the lint refuses |
| `sim_genoff` | 0 | `PROVEN:` | the moved check inside a new generate branch that is never on: it differs only without SYNTHESIS |
| `sim_ifdef` | 0 | `PROVEN:` | the moved check wrapped in a new ifdef SYNTHESIS: it differs only without SYNTHESIS |
| `sim_moved` | 0 | `PROVEN:` | a simulation-only check moved verbatim with the logic: it differs in no build with SYNTHESIS |
| `sim_param` | 0 | `PROVEN:` | the moved check compares with a parent constant, which the head passes changed through a new child parameter: only a simulator runs the check |
| `sim_parent` | 0 | `PROVEN:` | in the parent the instance is synthesis-only and another circuit drives its output in simulation: outside the claim |
| `sim_port` | 0 | `PROVEN:` | the moved check reads a top input, which the head ties to 0 through a new child port: only a simulator runs the check |
| `sim_print` | 2 | `t:$print` | a moved print outside any conditional: a print cell in the netlist, which the checks refuse |
| `stub` | 2 | `state: the head holds 5 bits of registers and memories, the base 4` | an untouched instance moves into the child one bit wider; the port reads the low four bits, which are equal, but a move adds no state |
| `suffix_paired` | 0 | `PROVEN:` | an untouched instance whose name ends in _gate, the suffix Yosys gives a cell it cannot pair |
| `suffix_unpaired` | 2 | `_gate_gate` | the RAM without its map row, under a name that ends in _gate: still seen as unpaired |
| `table` | 0 | `PROVEN:` | a constant table moves: it stays a mux the solver reads bit by bit, so it is proven; a memory pass that made it a ROM would hide it from the solver |
| `top_port_added` | 2 | `Can't match gate port `w_gate' to a gold port` | the head's parent gains an output port: the pairing matches every port of one side to the other's and refuses the new one; a black box's ports are equal by identity |
| `top_port_dropped` | 2 | `stubs: head: the ports of the top or of a black box differ` | the head's parent drops its input a and ties a net of that name to b, so r takes b ^ b: the pairing joins the net to the base's port and compares nothing there, and only the compare of the ports refuses it |
| `twin_header` | 1 | `NOT PROVEN:` | two committed headers of one name, inc/k.svh and rtl/k.svh; the head changes KA in inc/k.svh, the one the simulator takes and the list names, and not in rtl/k.svh, the one sv-elab would take from the checkout |
| `two_changed` | 2 | `record: a move modifies the parent's file, adds the child's` | two existing sources change |
| `two_sources` | 2 | `record: the head's record must add exactly one source` | the head's record adds a second new source |
| `wdir` | 2 | `elaboration: base:` | two untouched files define the same module: the reader refuses |
| `wrong_instance` | 2 | `identity: head: the instances the head adds` | --instance names an untouched instance, not the child's |
| `x_refine` | 1 | `verdict: reverse:` | the base's sum is x in reset and the child's is 0: a refinement synthesis may make, but not the same circuit; the reverse solve refuses it |
| `x_reset` | 1 | `verdict: reverse:` | the base resets its register to x and the child to 0: proven one way, so the reverse solve (the head as the reference) leaves the register unproven |
| `z_constant` | 2 | `t:$tribuf` | the flag's idle output released (4'bzzzz) where the base drives 0: sv-elab makes a tri-state buffer, which the preconditions refuse |
| `z_input` | 1 | `NOT PROVEN:` | the same two bits tied to high impedance, which sv-elab reads as x: unproven like h2 |
| `z_parent` | 2 | `netlist, base: ERROR: Assertion failed: selection is not empty: t:$tribuf` | the base's parent releases its output in reset and the child drives 0: the base is refused as tri-state |
