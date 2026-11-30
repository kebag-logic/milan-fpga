# [A880] CICD improvement, round 5: handoff

**Status (2026-11-30, CET): REVIEW READY at `916f68b03d` (branch `cicd5-1129`).**
- #922, #720, #723 and #838 are done.
- #1008 has its first speed-up (the elaborate LiteX legs), and the rest is measured.

Nothing pushed, nothing posted. **ETA:** none. Nothing of mine is running: every `milan-cicd5-a880-*` helper unit
has ended.

This round was resumed after a cut. The manager decided #838 at 22:30 (`MANAGER-NOTES.md`): extend the walker with
fixtures, run the inventory check hosted, and continue #1008. The cut left the tree clean at `8f66f777`; nothing was
lost.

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

REVIEW READY 916f68b03d6b61778763fdd88b1faaf11b50f226
