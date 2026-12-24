# The P1 move of scripts/move_proof_selftest.sh --heavy

The change-event arbiter of milan_datapath, moved verbatim into its own module, KL_ctr_change_arb, as
instance u_ctr_arb. Written by hand on this checkout's hdl/milan/milan_datapath.sv:

- datapath.patch is `git diff` of that file after the move, the moved lines replaced by the instance,
  with the three context lines before and after the hunk cut (one is blank, which `git diff --check`
  flags) and the hunk's counts reduced to match; patch finds the place by the removed lines. The
  self-test applies it to a copy of the checkout and adds the child's file to syn/yosys/run.sh.
- KL_ctr_change_arb.sv is the child: the moved lines in their order, under a header of the ports and the
  localparams they read.
- mutant.sv is the author's control: the child with one line changed.
- p1.map names, in the format scripts/proof_name_map.py reads, every register and memory of the moved
  lines in the parent (first column) and under u_ctr_arb (second); move_proof.sh checks every row.

When the datapath changes so the patch no longer applies, the self-test says so; redo the move by hand
on the new datapath and write the four files again.
