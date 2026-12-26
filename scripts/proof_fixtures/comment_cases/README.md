# Comment cases reviewers wrote, for the comment-only form of scripts/move_proof.sh

Each directory is one case from the reviews of #1130, written for the comment proof the kit no longer has:
`base/` is the tree as the reviewer committed it, less its copy of the fixture's README, which no case reads
or changes, and `head.patch` is the reviewer's head commit, one changed file. scripts/move_proof_selftest.sh
commits the base with the fixture gate (../move/gate.sh) as `gate`, applies the patch, commits the head and
runs scripts/move_proof.sh without a child, on the first top of `tops`. Every case changes a file under `tb/`,
which no gate record reads, so every one must be refused, because the row does not read the changed file.

| Case | Review | The change |
|---|---|---|
| `by_macro` | A, round 3 | a comment in a header a bench includes by a macro name |
| `ccomment` | A, round 2 | a bench line under a conditional whose macro a header sets after a comment |
| `csplit` | A, round 2 | the same with the header's conditional split over two lines |
| `cundef` | A, round 2 | an `undef made a comment |
| `cvalue` | A, round 2 | a macro use replaced by its value |
| `fixturepick` | A, round 2 | a bench line under a conditional only its header sets |
| `fixtureundef` | A, round 2 | an `undef before the header that tests the macro, made a comment |
| `include` | A, round 2 | a bench line under a conditional set by an included header |
| `incoming` | A, round 2 | a header line that reads its caller's macro, the macro removed |
| `outgoing` | A, round 2 | a header's `undef of its caller's macro, made a comment |
| `partin` | A, round 3 | `incoming` in the layout of the comment fixture |
| `partout` | A, round 3 | `outgoing` in the layout of the comment fixture |
| `pick` | A, round 3 | `fixturepick` in the layout of the comment fixture |
| `pickinline` | A, round 3 | the same with the header's conditional on one line |
| `undef` | A, round 2 | an `undef at the top of a bench made a comment |
