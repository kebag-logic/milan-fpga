# The P1 move of scripts/move_proof_selftest.sh --heavy and --docs

P1 moved the change-event arbiter of milan_datapath verbatim into its own module, KL_ctr_change_arb, as
instance u_ctr_arb. The tree holds the move, so the self-test makes the base from the tree: it puts the
child's lines back where the instance is and drops the child's file from the tree and from the record in
syn/yosys/run.sh. The head is the tree itself, and the control is the child with one line changed.

p1.map names, in the format scripts/proof_name_map.py reads, every register and memory of the moved lines
in the parent (first column) and under u_ctr_arb (second); move_proof.sh checks every row. Its names are
the ones sv-elab gives. The map beside the arbiter's bench holds the names of an older reader as well, and
the proof refuses a row whose name it does not find.

When the instance or the child changes so that the move can no longer be undone, the self-test says so.
