# The comment-proof fixture tree, committed into a scratch repository by scripts/move_proof_selftest.sh.

Written by hand. Each comment arm of the self-test commits this tree as the base, edits one file in a copy and
commits that as the head. The gate tops are p, l and t (rtl/), read with rtl/ as their include directory:
p includes defs.svh and holds a check only a build without SYNTHESIS reads, l reads its own line number,
and t holds code under a macro no known build sets. The files under tb/ are read by no gate top, so no known
build reads them. ../comment_cases holds the comment cases reviewers wrote, each a base tree and the patch
of its head.
