# The comment-proof fixture tree, committed into a scratch repository by scripts/move_proof_selftest.sh.

Written by hand. Each comment arm of the self-test commits this tree as the base, edits one file in a
clone and commits that as the head. The gate tops are p and l (rtl/); the files under tb/ are read by no
gate top, so only view 2 compares them. tb/deps.svh tests a macro that tb/pick.sv and tb/undef.sv never
name, which view 2 must still set both ways.
