# The comment-proof fixture tree, committed into a scratch repository by scripts/move_proof_selftest.sh.

Written by hand. Each comment arm of the self-test commits this tree as the base, edits one file in a
clone and commits that as the head. The gate tops are p and l (rtl/): p holds only plain directives, l
reads a macro. The files under tb/ are read by no gate top, so only view 2 compares them: bench.sv is
plain, pick.sv includes a header whose conditional is split over two lines, and each caller_*.sv
includes a part_*.svh that passes macro state out to it or reads the state it passes in.
