# [A880] CICD improvement, round 5: handoff

**Status (2026-11-30, CET): round 3 answered, REVIEW READY at `663a73cba4` (branch `cicd5-1129`).**
- Both reviews of `afea16b0` were NEGATIVE. Every finding this lane can act on is answered at its cause in four
  commits and the PR text, with failing-first evidence and the reviewers' probes re-run (`REVIEW-READY.md`, round 3 first). That
  includes the BLOCKER: the job's `SIM_JOBS=4` reached the runner tests' make.
- **Still OPEN, not closable from this lane:**
  - R976-2 R2-F3 / R975-2 F5 (R975-1 F8 retained): no plant has run on a branch, and no decision accepts local
    plants;
  - the `-D` limit of the #723 gate wants a public decision on #723.
- Nothing is pushed or posted. **ETA:** none. Nothing of mine is running when this file says REVIEW READY.
- **My own replay was the cause of the BLOCKER slipping through round 2:** it read the docs template and never
  applied the generated `Set CPU-derived job budgets` step's `GITHUB_ENV`. It now replays the generated workflow's
  jobs, each in a fresh clone without submodules, as hosted. That found one more defect of mine before commit: the
  bare-metal gate's `/proc` allowances did not follow the code I moved.
- **Process slip, said plainly.** At 09:41 I ran my flag-gate mutant probe against the lane instead of a scratch
  clone. Its restore, `git checkout -- .`, reverted two uncommitted edits: the bare-metal mask move and a self-test
  tightening.
  - Both were restored exactly: the first from the build commit that had already copied it, the second by
    re-running the same scripted edit.
  - The commit build running at the time could have copied a mutated file, so I stopped it by exact unit name and
    rebuilt from `afea16b0`.
  - Both probes that restore by `git checkout -- .` now refuse a checkout with uncommitted changes.
  - Nothing was lost; the final tree was compared file by file with the intended edits.
- Every removal and move this round went through `logged-rm.sh` and `logged-mv.sh`. The two LATE entries in the
  shared log, a plain `mv` and a plain `rm -f` of my own scratch files, are from round 2.

## Round 3 commits (over `afea16b0`)

| Commit | Answers |
|---|---|
| `cdd7a663` | the walker refuses an `unset` subscript that could run a command; the pins tool's `--declare` (R975-2 F3) |
| `ef06149a` | the runner tests drop the job's `SIM_JOBS`; the harness split out; `timeout -k` (the BLOCKER; S1, S3) |
| `6478e9c2` | flag gate v3: WHERE, SOURCE, REBOUND, FLAGS and SPLIT (R976-2 R2-F2, R975-2 F2; RES-1) |
| `663a73cb` | the cold elaboration figure; long lines rewrapped (R975-2 F4; S5) |

**For the manager:**
- Push, and confirm hosted `docs-gates-4` `Datapath leg runner tests` `success`, then the `rtl-fast`, `rtl-full` and
  `elaborate` verdicts that fail-fast cancelled at `afea16b0`.
- R975-1 F8, retained: push a test branch per plant, or record a decision on #922 and #720.
- Decide on #723 whether the gate's stated `-D` limit is accepted.
- R976-2's section-8 observation, candidate issue: a plain `make -C tb/verilator/milan_dp run` in a CI job's
  environment is refused, because the job's `SIM_JOBS=4` meets the recipe's #517 ceiling. Hosted CI never runs that
  recipe; this lane changed the tests, not the recipe.

# Round 2

**Round 2 status (superseded):**
- Of the 16 items the reviews of `916f68b0` raised (R976-1's seven findings, R975-1's eight and RESIDUE-1),
  15 are answered at their cause in seven commits and the PR text, each with failing-first evidence and the
  reviewers' probes re-run (`REVIEW-READY.md`, finding by finding). An eighth commit fixes what the full sweep
  found: the Python idiom gate.
- One finding stays OPEN because this lane cannot act on it: R975 F8 needs a hosted run on a test branch with
  each plant, or a public decision that local plants suffice.
- Nothing is pushed or posted. **ETA:** none. Nothing of mine is running: every `milan-cicd5-a880-*` unit
  has ended.
- The owner's 05:44 reboot cut the validation sweep, which was re-run from the step it reached. Its results
  are in `REVIEW-READY.md` (Validation).
- Process slips this round, in the shared `disk-cleanup.log`: two LATE entries, a plain `mv` of a summary file
  and a plain `rm -f` of a temporary file, both my own and both logged right after they ran.

## Round 2 commits (over `916f68b0`)

| Commit | Answers |
|---|---|
| `8157a07b` | the `Entity shape gate`: three recorded shape-header forms classified (R976 F1, R975 F1) |
| `8bbaf680` | the command-table gate after the inventory fetch; `ci_tool_inventory.py` a named reader (R975 F2) |
| `320e8e87` | a bounded runner test ends through its cleanup; the driver refuses an argument (R975 F7, R976 F7) |
| `b1a8447a` | `RV32_CODE_FLAGS`; the flag gate holds every RV32 compile to a `ctrl_build` tuple (R976 F2, R975 F3) |
| `a8437be2` | the walker: sensitive `unset` elements, per-line dry run; measured in the image (R976 F3, F4) |
| `f5dcb5dd` | LiteX `LARGEST` keeps every cited maximum; the policy page recomputed (R976 F5, R975 F5, F6) |
| `8bad2b6b` | executing-builtin rows state why they are safe, via `--reason` (R976 F6, R975 F4) |
| `afea16b0` | the round's Python within the idiom gate, which the full sweep found red |

**For the manager:**
- Push and run the hosted docs workflow. `docs-check` must be green with the four new steps `success`; that is
  the hosted half of F1.
- Either push a test branch per plant, or record a decision on #922 and #720 (R975 F8).
- The `docs-gates-0` and `docs-gates-4` figures on the policy page are provisional local maxima until a hosted
  run times them. `docs-gates-4` at 1314 s, if hosted confirms it, is 38 s over #998's budget, open on #1008.

# Round 1

## Head

`$LANES/cicd5`, branch `cicd5-1129` on dev-soft-core `287bf06f`: 14 commits, each with a one-line
subject and no trailer.

| # | Issue | Commit |
|---|---|---|
| 1 | #922 | the docs step runs `gen_mailbox.py --check --crosscheck` and `--selftest` |
| 2 | #720 | `Scenario.next_start` fails by name when the runner exits before a leg starts (was: waits forever) |
| 3 | #720 | the milan_dp Makefile reads `CLOCK_RECIPE` from `$(CURDIR)` |
| 4 | #720 | `LEGACY_LEGS` gains `sidmove`, `sidmove8`, `split` |
| 5 | #720 | the backpressure fixture follows the current recipe (`MAKE=true`); `--list` and `--control` |
| 6 | #720 | `scripts/run_sim_pool_tests.sh` and the docs step on `docs-gates-4` |
| 7 | #723 | `ctrl_image_runtime.py` takes `RV32_FLAGS`; `check_rv32_flags.py` |
| 8 | #723 | the docs step runs it |
| 9 | #723 | `runtime_ssp.py` retired |
| 10 | #838 | `scripts/ci_command_table_pins.py` |
| 11 | #838 | the table refreshed through it: 74 re-pins, 1 drop, 14 declarations |
| 12 | #838 | the docs step runs the digest list |
| 13 | #838 | the walker extended with 13 fixtures measured in the CI image; the table and census brought up to the tree; the docs step runs `ci_tool_inventory.py --check` |
| 14 | #1008 | the elaborate LiteX legs dealt on current times |

`PR-BODY.md` has the reasoning per issue. `receipts/INDEX.md` lists the evidence.

## Results

- **Gates at the head:** 35 of 35 rc 0 in a clean clone of `916f68b03d` (`receipts/gates/summary`). The clone
  sits at another path than the lane, so the gated `ci_tool_inventory.py --check` (228 s there) also proves the
  table holds no location. The sweep includes:
  - `ci_events.py --selftest`: 2441 contract items, 6222 arms;
  - `ci_differential.py --check` and its self-test;
  - the inventory self-tests, `act_ci.py --selftest` and `ci_scope.py --selftest`;
  - every new gate, including the runner tests;
  - the idiom, hygiene and evidence ratchets, and the documentation, TOC and em-dash gates.

- **Each commit** passes `ci_gate_workflows.py --check`, `ci_events.py --check` and `docs_inventory.py --check`.
  Commit 13 also passes the gated `ci_tool_inventory.py --check` at its own tree. Each commit was checked: no
  commit's added lines hold a host path.
- **#838 in the image** (`receipts/838-walker/`):
  - a baseline run at the old walker reproduced the committed receipt's verdicts;
  - the final run meets 236 of 236 fixtures;
  - every earlier fixture keeps its outcome, and its shapes but for the three builtin probes.
- **#1008:** the slowest LiteX leg holds 524 s, down from 804 s measured. `elaborate-gates-4` projects at 1090 s,
  down from 1372 s; see `receipts/1008/litex-redeal-projection.txt`.

## For the manager

- **Volume.** The table grows by about 7,000 lines, mostly `verilator` argument forms, as the closed table's design
  requires. Every new form, row and declaration came from the walker's own refusals and was reviewed by kind; none
  installs anything (`receipts/838-walker/forms.jsonl`, `decisions.jsonl`). The walk added and removed no tool
  request.
- **Cost of the new obligation.** From now on, a pull request that changes a declared script must re-pin it through
  `ci_command_table_pins.py`. One that adds a command form, a Makefile construct or an executing script must add
  its table or census entry, or the docs workflow fails. That is #838's acceptance; lanes will notice it.
- **`ci/image/image.lock.json`** was stale at the base: its `recipe_digest` is `712f7b38…`, against `efbd3b40…`
  computed from the tree. The table, census, inventory and walker are recipe inputs, so the lock moves further.
  No workflow runs `--check-lock`. Refreshing it needs an image build.
- **#1008, still open:**
  - `firmware-verilator`, 1452 s; a Verilator tool job, as `yosys-tool`.
  - `elaborate-gates-1`, 1446 s; a builder leg 1 split, after a per-gate local measurement.
  - The rtl-full shards 3/27 and 24 to 26/27.
  - **Decision needed:** the Verilator shards' netlist owner could take Yosys from rtl-full's `yosys-tool`
    artifact. But `needs:` holds the whole matrix behind it on a miss.
- **Not run here:**
  - the TSN stack boundary gate (`ctrl_boundary.py`), whose `OUTSIDE` table changed: its builder rule was
    cross-checked; the hosted `firmware-boundary` job judges it;
  - any hosted job, and an act replay.

## Said plainly

- **A host-path leak, caught before commit.** The first walker-round commit pinned the lane's and a scratch
  worktree's absolute paths into four `verilator` patterns. The walker did not normalise a checkout path inside
  `-GNAME="<path>"`. A clean-clone sweep at another path caught it. `normalize` is fixed, the patterns are rewritten,
  and the series was replayed so no commit holds such a path.
- **Removals and moves.** Every one is in `disk-cleanup.log`: this lane's earlier log is in `receipts/`, and since
  the resume they are in the shared log. Seven entries are LATE, logged just after the command:
  - before the resume: an `rm -rf` of a path that never existed, a stray `rm -rf /dev/null` that could not
    succeed, and two moves and removals of my own scratch files;
  - since the resume: a `git clean` in my scratch worktree, a stray `rm -f` of a nonexistent path, and one
    deletion of a local backup ref.
- **A pattern kill.** In the first session, one `pkill -f` matched by command line. The pattern held my scratch
  path, so it ended only my own test process and its shell.
- **Scratch diagnosis.** To list every walker refusal in one pass, I patched the walker in a scratch worktree
  (`$VALIDATION_STORAGE/cicd5/wt838`) to record refusals and continue. That code is in no commit. Every entry it found
  was applied to the lane, and the unpatched walker then passed on the lane and on the clean clone.
- **Rebuilt history.** The series was replayed by `git cherry-pick`, with no interactive rebase, to fold fixes into
  their commits. Each replay was checked to differ from its backup by exactly those fixes. The backup refs are
  deleted.
- **Scratch.** `$VALIDATION_STORAGE/cicd5` holds `wt838`, the pinned shfmt, the renderer venv and the gate clone.
  `$VALIDATION_STORAGE` has 19 GB free.

REVIEW READY 663a73cba42771d7718c2cdf9d353bd13e894a99
