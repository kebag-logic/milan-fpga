# PR #1033, round 2: each review finding at `916f68b0`, its cause, its fix, and its evidence

- Head: `afea16b000c18b775e2a590bba392de36c05b819`, eight commits over the reviewed `916f68b0`.
- Base: `287bf06f`.
- Nothing is pushed or posted. The reviewers' verdicts and ledgers are theirs to publish.
- Receipts are under `receipts/round2/`, and the tools that made them under `receipts/tools/`.

| Commit | Answers |
|---|---|
| `8157a07b` | R976 F1, R975 F1 |
| `8bbaf680` | R975 F2 |
| `320e8e87` | R975 F7, R976 F7 |
| `b1a8447a` | R976 F2, R975 F3 |
| `a8437be2` | R976 F3, R976 F4 |
| `f5dcb5dd` | R976 F5, R975 F5, R975 F6 |
| `8bad2b6b` | R976 F6, R975 F4 |
| `afea16b0` | the Python idiom gate, which the full sweep found red at `8bad2b6b` (Validation) |
| (PR text) | R975 RESIDUE-1 |
| (open) | R975 F8: needs a hosted run or a public decision (below) |

"Verdict identity" means the reviewer's own probe was re-run at the new head, in a disposable clone, and gave the
same rc. Only the plants the fix was meant to flip changed, and each flipped the required way.

## R976-1 (external)

### F1 BLOCKER: the refreshed command table fails the `Entity shape gate`

- **Cause.** Commit `924bc845` recorded three command forms citing
  `../../../configs/generated/<shape>/gen/adp_shape_defaults.svh`. Those forms are relative to
  `tb/verilator/milan_dp/`. `check_entity_shape.py` resolves a consumer's path from the consumer's own
  directory, `ci/image/`, so it found the path outside the tracked tree with no classification.
- **Fix (`8157a07b`).** `scripts/shape_consumer_inventory.py` classifies the three keys by the inventory's own rule
  (`CLASSIFIED_CONSUMERS`). Each carries the reason "a recorded command form, relative to tb/verilator/milan_dp/;
  arm D holds the per-config copy". The table is a record of forms, and the inventory's arm D already holds the
  generated per-config header.
- **Failing first.**
  - At `916f68b0`: `check_entity_shape.py --self-test` gives rc 1, `[FAIL] I every shape-header consumer resolves`
    naming the three paths (`f1-entity-shape-head-before.log`).
  - After the fix: 239 of 239 checks, rc 0 (`f1-entity-shape-after.log`).
  - A planted `endstation_planted` form is still refused as "outside the tracked tree and is not classified"
    (`f1-unclassified-plant.log`).
- **Gate coverage.** The new sweep runs every `run` step of the docs workflow's jobs, read from the template
  itself, the `Entity shape gate` among them (Validation, below).
- **Hosted part.** "Each new step executes and passes hosted" needs a push, which this lane may not make.

### F2 MAJOR: the #723 gate passes a builder whose flags differ from `RV32_FLAGS`

- **Cause.**
  - The gate read string literals that start a target or stack-protector flag. A derived, filtered or unspelled
    flag list never spells one, so it passed.
  - The runtime's flags came from a filter, `code_generation(RV32_FLAGS)`, that nothing tested.
- **Fix (`b1a8447a`).** At the source of the flags:
  - `ctrl_build.RV32_FLAGS` is now `(*RV32_CODE_FLAGS, <the firmware's own macros, standard, warnings, stack
    report>)`. Its value is unchanged, checked equal to the old tuple.
  - The runtime takes `RV32_CODE_FLAGS` whole, and `code_generation` is gone. Its compile commands have the same
    bytes as before: the derived list is identical, `723-derived-flags.log`.
  - `check_rv32_flags.py` v2 has three rules over every module in the directory:
    - **COMPILE.** A command display holding `-c` stars a `ctrl_build` tuple by bare name, imported from
      `ctrl_build` and never rebound. Otherwise its scope needs a `COMPILES` reason.
    - **FLAGS.** A code-generation literal (`-m…`, `-f…`, `-O…`) needs a `STATED` entry with the exact flags.
      A changed set fails as `DIFFERS`.
    - **SPLIT.** `RV32_FLAGS` adds no code-generation flag outside `RV32_CODE_FLAGS` but `-fstack-usage`.
      This is the self-checking test of what the runtime takes, which F2 asked for.
  - Stale `COMPILES` and `STATED` entries fail. The stated limit is in the docstring: a flag assembled at run time
    from unspelled parts, or a compile inside a stated scope, answers to that scope's reviewed reason.
- **Failing first (`receipts/round2/723/`).**
  - The reviewer's plants at `320e8e87`, before the fix: `derived-drop`, `filter-widened` and `other-flags` each
    rc 0 (`before-summary.txt`).
  - Six more plants of my own, also rc 0 before (`before-plants-summary.txt`): R975's unspelled builder and
    comprehension drop, `RUNTIME_FLAGS` gaining `-O3`, a rebound `RV32_FLAGS`, an `RV32_FLAGS` imported from
    another module, and `ctrl_build` adding `-mno-relax` outside `RV32_CODE_FLAGS`.
  - After the fix, at `b1a8447a`, all ten give rc 1. Each is named by `COMPILE`, `UNSTATED`, `DIFFERS`, `REBOUND`
    or `SPLIT`, with the module, line and scope (`after-summary.txt`, `after-plants-summary.txt`).
- **Self-test.** 15 plants and 2 non-flag controls pass. Each of 8 mutations, one per rule, makes it fail
  (`reviewer-probes/probe_selftests.summary`).
- **Verdict identity.** `probe_723.sh` needed retargeting: the head has no `code_generation` for its
  `filter-widened` sed and its flag-list print. `probe_723-retarget.diff` shows those two changes; every plant is
  the reviewer's. Re-run at `8bad2b6b`: `base-builder` 1 (as at `916f68b0`); `derived-drop`, `filter-widened` and
  `other-flags` 0 → 1.
- **Not run.** The link of the runtime with the pinned SDK is not rebuilt. The commands are byte-identical, so
  the author's earlier link receipt still describes them.

### F3 MAJOR: `unset 'PATH[0]'` skips the sensitive-name rule

- **Cause.** `unset_builtin` tested `operand in SENSITIVE` on the whole operand, so the element form missed it.
  Bash unsets the whole scalar for element 0.
- **Fix (`a8437be2`).** An element whose base name is sensitive is held to the same `exact_use` as the name.
  Three refusing fixtures were added: `bash-unset-path-element`, `bash-unset-ifs-element` and
  `bash-unset-bash-env-element`.
- **Failing first.** The reviewer's `probe_walker.py` at `b1a8447a`: `PATH[0]` gives `mismatch`, and `IFS[0]` and
  `BASH_ENV[0]` give `identical` (accepted). After the fix all three are `refused`
  (`walker/probe-before.jsonl`, `probe-after.jsonl`).
- **Measured in the image** (`sha256:68331c79…`): 240 of 240 fixtures meet their expectation. The three new
  ones are `refused`, "uncensused shell unset", and `ci_differential.py --check` binds them.
- **Verdict identity.** `probe_walker.py` at `8bad2b6b`: `unset PATH` refused, as at `916f68b0`. The three element
  forms are refused (`reviewer-probes/probe_walker.jsonl`).

### F4 MINOR: a `+` line inside a definition, under `make -n`

- **Cause.** The walker decided `runs` once, from the unexpanded recipe line.
- **Fix (`a8437be2`).** The unexpanded line's `$(MAKE)` or `+` still forces every line of its expansion. Each
  expanded line's own `+` now forces that line too, which is how make reads it. Fixture
  `make-dry-run-recipe-lines` is the reviewer's probe.
- **Failing first.** `probe-dry-run-canned-plus` gave `mismatch` at `b1a8447a` and gives `identical` after: the
  walker resolves `zz_probe forced`, the line make ran. In the image the fixture is `identical`.

### F5 MINOR: the policy page was not recomputed for the LiteX re-deal and contradicts its rule

- **Cause.** The re-deal set `LARGEST = dict(SECONDS)`. That lowered six members below figures the page's rule
  ("a smaller value replaces nothing") keeps. The page's figures stayed at the October legs.
- **Fix (`f5dcb5dd`).**
  - **The rule is kept.** `LARGEST` is each member's largest over every cited run, October's and the three #1008
    cites. Only `test_ctrl_memory` rises, 284 to 330.
  - `SECONDS`, which deals the legs, is the three runs' largest. The code says why the two tables differ:
    `test_soc_timing_cuts` took 510 s in October and 474 s in #1008's runs.
  - The page now states #1008's reason for a re-deal of legs that still fitted: the 804 s leg and 1372 s
    `elaborate-gates-4` of run 46156985174.
  - Recomputed figures: legs of 550, 549 and 666 s at `LARGEST`, against `LEG_BUDGET` 926 ("against the 666").
    Cold projections are 1724, 1723 and 1840 (margins 976, 977, 860), and 1293, 1292 and 1409 restored.
    Elaboration's cold workflow figure is 2283 (2411 on the October legs).
  - The old spans are kept and labelled as the October legs'. The new legs have no hosted span yet.
  - The `docs-gates-0` and `docs-gates-4` rows now hold the four new gates, at their largest local figures:
    956 and 1314 s. The page says these are provisional and that no hosted run has timed them. The docs
    workflow's slowest worker is now `docs-gates-4` at 1314 (38 s over #998's 1276, open on #1008). The workflow
    figure is 1584.
- **Check.** `ci_litex_legs.py legs` prints the same partition: 500/506/524, and 550/549/666 at its largest.
  `ci_litex_legs_selftest.py`, `ci_gate_workflows.py --check` and `ci_events.py --check` pass at every commit.

### F6 MINOR: the row licensing `exec` does not say why it is safe

- **Fix (`8bad2b6b`).** `ci_command_table_pins.py --reason PATH TEXT` rewrites a row's reason through the
  table's serializer. It refuses an undeclared script or an empty reason, and has two new self-test arms. Three
  rows now state their execution and why it is safe:
  - `endstation_builder.py`: `exec` of the REBOOT egress statement, checked node by node, with no builtins;
  - `test_suite_cancellation.py`: `__import__` of a literal repository module;
  - `test_builder.py`: `eval` of a C integer expression with no identifier and no builtins.
- These are all the declared rows whose script calls `exec`, `eval`, `compile` or `__import__`, found by an AST scan
  of every declared script (`838-reasons/before.txt`, `after.txt`).
- `test_builder.py` was not named by either review. It had the same generic reason, so it is fixed the same way.
- `CI_IMAGE.md` names the three and the new mode.

### F7 MINOR: the gate driver ignores any argument

- **Fix (`320e8e87`).** Any argument gets `usage: scripts/run_sim_pool_tests.sh   (it takes no argument)`, exit 2.
- **Failing first** (`f7r976-argument.log`). Before, `run_sim_pool_tests.sh x` ran the tests and was still
  running after 5 s. After, it prints the usage line and exits 2 without running a test.

## R975-1 (internal)

### F1 BLOCKER: same defect as R976 F1. Same fix and evidence, above.

### F2 MAJOR: the command-table gate ran before the step that fetches the submodule it walks

- **Cause.** `CI command-table gate` sat before `CI scheduling and evidence controls`. On `docs-gates-0` the
  generator inserts the inventory fetch (`tsn-c-stack`) before that step, and `tb/verilator/mbx/Makefile` names
  `tsn-c-stack`'s sources. Also, `ci_suite_workflows.check_inventory_dependencies` did not list
  `ci_tool_inventory.py` as a reader, so nothing refused the order.
- **Fix (`8bbaf680`).** The step moves after the scheduling controls, behind the fetch, with a comment saying
  why. `ci_tool_inventory.py` is added to the readers. `ci_events.py`'s step lists follow.
- **Failing first** (`f2-generator-refuses-old-order.log`). With the reader listed and the old order restored,
  generation and `ci_gate_workflows.py --check` refuse: `docs-gates-0: inventory reader lacks pinned dependency
  preparation`.
- **After** (`f2-check-worker0-submodules.log`). `ci_tool_inventory.py --check` passes with exactly
  `docs-gates-0`'s submodule state when the step runs: `gptp-processor`, `protocol-processor`, `tsn-c-stack` and
  `verilog-axis` present, `lwSRP` and `external` absent. `ci_command_table_pins.py --list` also passes at every
  commit with the builder submodules present (`per-commit/pins-list-with-builder-submodules.txt`). Its four
  declared scripts in `gptp-processor` and `protocol-processor` are missing only from a clone with no
  submodules.

### F3 MAJOR: the #723 gate detects spelled literals only. Same as R976 F2; both of its plants are in my plant set above.

- Unspelled builder: `COMPILE` and `UNSTATED`, `plant_unspelled.py:7 (build)`.
- Comprehension drop in the runtime: `COMPILE`, `ctrl_image_runtime.py:68 (main)`.

### F4 MINOR: the executing-builtin rows keep the generic reason. Same as R976 F6, above.

### F5 MINOR: two names for one table

- `SECONDS` and `LARGEST` now carry different figures and different meanings. The code states when they diverge:
  a re-deal takes `SECONDS` from its cited runs, while `LARGEST` only rises.
- `ci_litex_legs.py legs` prints "500s, at its largest 550s", now two different numbers. The refusal "add it to
  SECONDS and LARGEST" names two tables that differ. See R976 F5.

### F6 MINOR: the policy page contradicts the new table. Option 1 is taken: the rule is kept and the October maxima retained where larger. See R976 F5.

### F7 MINOR: a run that reaches its bound leaves its process tree running

- **Cause.** `timeout` signals the test's own process group. A recipe control's `make` runs in a session of its
  own, and its legs run in sessions of their own. The test died at SIGTERM without running its cleanups, so
  `Scenario.close()`, which kills the runner and reaps reparented processes as subreaper, never ran.
- **Fix (`320e8e87`).** `test_sim_pool.end_on_sigterm()` turns SIGTERM into `SystemExit`, so it unwinds through
  every scenario's `close()`. Both tests install it first in `main()`. The driver header, `CI_WORKFLOWS.md` and the
  `milan_dp` README say so.
- **Failing first** (`f7r975-hung-leg-before.log`, `-after.log`, `-at-8bad2b6b.log`). The reviewer's 1 s bound
  probe found no survivor on this host: every leg ended within the second (`f7-bound-leftovers-before.log`). So
  `plant_hung_leg.py` plants a leg that never ends (`exec sleep 600`) under an 8 s bound.
  - Before the fix, 3 processes survive: `make`, `sim_pool.py` and the leg.
  - After the fix, 0 survive, and still 0 at `8bad2b6b`.
- The driver passes whole after the fix: 17 of 17 arms and 28 of 28 controls (`f7-driver-pass-after.log`). The
  reviewer's `probe_720.sh` gives the same rc as at `916f68b0` for all five plants
  (`reviewer-probes/probe_720.summary`). Its 1 s bound probe still prints `NO VERDICT` for each run.

### F8 MINOR: no planted failure has been shown failing a CI job. OPEN, and not closable from this lane.

- It needs either a hosted or act run of the docs workflow on a test branch carrying each plant, or a public
  decision on #922 and #720 that local plants suffice.
- This lane may not push or post. `act_ci.py` replays only a pushed PR head (AGENTS.md section 5).
- What exists: each plant fails the step's own command by name, at this head. `probe_922.sh` gives a hand edit
  rc 1, a stale yaml rc 1 and a removed step rc 1 in both contract checkers. `probe_720.sh` gives an inventory
  drop or reorder rc 1, named.
- **Manager action:** push a test branch with each plant and link the red step, or record the decision.

### RESIDUE-1: the PR text cites an unpublished decision

- **Fixed in `PR-BODY.md`.** The text now reads "(required by #838 acceptance 1: `--check` could not pass on
  the tree without it)".
- The "Generated with" footer is removed.

## Validation

**Every `run` step of the docs workflow's jobs, read from the template** (`tools/docs_steps.py`;
`receipts/round2/sweep-head/`, `sweep-base/`). This answers R975 F1's "the sweep did not include this gate": the
list is the workflow's own, not a choice of gates.

- **Scope.** All three jobs: `docs-check`'s 57 steps, `wire-accountability` and `docs-check-no-git`. Each ran as
  the runner runs it, `bash --noprofile --norc -eo pipefail`, in a clean clone with submodules, at `8bad2b6b` and
  at the base `287bf06f`.
- **Skipped**, with reasons, in both: the `uses:` actions; the two sudo installs (apt packages, sv2v into
  `/usr/local/bin`), where the host's pinned sv2v and rsvg are used; and the RV32 SDK install into the shared SDK
  tree, which is used as installed.
- **The 05:44 reboot** cut both sweeps after step 24. Steps 25 onward were re-run from there (`summary.resume`).
  Step 13 (WaveDrom) was re-run after the pinned `wavedrom==2.0.3.post3`, which the skipped apt step's line
  installs, was put in the scratch environment.
- **Result at `8bad2b6b`.** Every step rc 0 but one, the `Python idiom gate` (base: rc 0). Round 2 had added six
  over-long lines and an undocumented helper in `check_rv32_flags.py`, and one long fixture line. With
  `end_on_sigterm`, `test_sim_pool.py` also went to 1008 lines, over the 1000-line limit.
  - `afea16b0` fixes each at its source: wrapped lines, a docstring, and shorter docstrings in `test_sim_pool.py`
    (now 1000 lines).
  - The fixture file is BOUND, so the image run was repeated: 240 of 240 (`per-commit/finalize-afea16b0.log`).
- **Re-run at `afea16b0`**, every step that commit could affect (`sweep-head-afea/`): the Python and shell idiom
  gates, the CI event contract (6222 arms), the entity shape, mailbox, runner, flag and scheduling gates, and the
  command-table gate. All rc 0.
- **Identical at head and base:** the end-station builder gates' one NOT RUN arm (gate 11, a calibration report
  from a local Vivado build tree this host lacks). Steps that exist at both revisions give the same rc.
- **`Entity shape gate`** at the head: `RESULT: PASS` (step 50). **`Register reference freshness gate`** runs
  here, with WaveDrom present, which neither review could run: rc 0 at head and base.

**Self-tests no docs step runs** (`selftests/`, at `8bad2b6b`; rc 0 each):
- `ci_events.py --selftest` (2441 items, 6222 arms) and `ci_differential_selftest.py`;
- `ci_gate_workflows_selftest.py` and `ci_litex_legs_selftest.py`;
- `ci_scope.py --selftest` and `ci_fast_legs_selftest.py`;
- the four inventory self-tests;
- the flag gate's and `gen_mailbox.py`'s self-tests, and the stack pin proof.

**Each round-2 commit at its own tree** (`per-commit/`):
- `ci_gate_workflows.py --check`, `ci_events.py --check`, `docs_inventory.py --check`, `check_rv32_flags.py` and
  `check_doc_style.py`: rc 0 at all eight commits.
- `ci_command_table_pins.py --list`: 0 stale, 0 missing at all eight, with the builder submodules
  `docs-gates-0` fetches.
- The gated `ci_tool_inventory.py --check`: rc 0 at all eight. The first run was cut by the reboot after two
  commits, and the rest come from the resumed run.
- `check_py_idiom.py` (`per-commit/py-idiom.txt`): rc 0 at `8157a07b`, `8bbaf680` and `afea16b0`. It is rc 1 at the
  five commits between them, `320e8e87` (the 1008-line module) to `8bad2b6b`. This was found by the full sweep, and
  the fix is a commit on top, not folded back: folding it would rewrite each later commit's table digests and
  differential receipt.

**Reviewer probes** (`reviewer-probes/` at `8bad2b6b`, `at-afea16b0/` for the flag gate after its rewrap):
- `probe_720.sh`, `probe_838.sh` and `probe_922.sh` give the same rc as R976-1 recorded at `916f68b0`, for every
  plant.
- `probe_723` (retargeted): its three plants 0 → 1. The base builder gives 1, as before.
- `plant_723.sh`: six plants 0 → 1.
- The self-test mutations (retargeted for the flag gate, plus the reviewer's pins mutations and one for
  `--reason`): all 12 killed, at both heads.
- `probe_walker.py`: the four `unset` forms refused, the canned `+` identical.

**Not run:**
- any hosted job, and an act replay (no push from this lane);
- the runtime's link with the pinned SDK (its compile commands are byte-identical to the linked ones).
