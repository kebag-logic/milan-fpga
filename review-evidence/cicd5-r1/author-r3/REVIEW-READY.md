# PR #1033, round 3: each finding of the reviews at `afea16b0`, its cause, its fix, and its evidence

- Head: `663a73cba42771d7718c2cdf9d353bd13e894a99`, four commits over the reviewed `afea16b0`.
- Base: `287bf06f`.
- Nothing is pushed or posted. Receipts are under `receipts/round3/`, and tools under `receipts/tools/`.
- Rounds 1 and 2 are below, unchanged.

| Commit | Answers |
|---|---|
| `cdd7a663` | R975-2 F3 (the `unset` subscript); the pins tool's `--declare`, which `ef06149a` uses |
| `ef06149a` | R976-2 R2-F1 and R975-2 F1 (the BLOCKER); S1 of both reviews, S3 of R976-2 |
| `6478e9c2` | R976-2 R2-F2, R975-2 F2; RES-1 of R976-2 (the template comment) |
| `663a73cb` | R975-2 F4 (the cold projection); S5 of R976-2 |
| (PR text) | RES-2 of R976-2 and RES-1 of R975-2 (the hosted state) |
| (open) | R976-2 R2-F3 and R975-2 F5, which are R975-1 F8 retained (below) |

## R2-F1 (R976-2) and F1 (R975-2), BLOCKER: the runner tests fail in their hosted job

- **Cause.** Every docs worker begins with the generated step `Set CPU-derived job budgets`, which writes
  `SIM_JOBS=min(cpus, 4)` to `GITHUB_ENV` for the job's own pools.
  - `clean_env()` gave each runner and make this process's environment, `SIM_JOBS` included.
  - The milan_dp Makefile reads `SIM_JOBS ?= 2` and hands it to `sim_pool.py`, which refuses anything but 1 or 2
    (#517).
- **Why my round-2 replay passed it.** The replay read the template, not the generated workflow. It never ran the
  budget step and never applied `GITHUB_ENV`. That replay is replaced (Validation, below).
- **Decision, stated publicly in the PR text.** The recipe is not meant to run under the CI's `SIM_JOBS`:
  - hosted CI runs milan_dp's cases through `scripts/ci_make_cases.py --jobs min(2, cpus)` (`ci_suite_pieces.driver`),
    never through `make run` or `sim_pool.py`;
  - the recipe's name means #517's two-leg ceiling, and its loud refusal of 4 is #517's designed behaviour.

  So the fix is in the tests, which must control their own environment. R976-2's section-8 observation, that a
  plain `make -C tb/verilator/milan_dp run` in a CI job's environment would be refused, holds: a candidate issue
  for the manager, not this lane's change.
- **Fix (`ef06149a`).**
  - `sim_pool_fixture.INHERITED` names what no runner or make started by the tests may inherit: the frame-dump
    selection, make's state, and now `SIM_JOBS`. An arm that wants a worker count passes it on the make command line.
  - The committed control is a new arm, `arm_an_inherited_sim_jobs_reaches_no_runner`. It plants `SIM_JOBS=4` in
    the test's own environment and requires `make -n run` to hand the runner `--jobs=2` through `clean_env()`. It
    also requires `--jobs=4` through the raw environment, so the plant is shown to reach make.
  - `test_sim_pool.py` was at the 1000-line limit (R976-2 S3). The shared harness, the fake leg, `Scenario`,
    `scenario()`, `clean_env()` and `end_on_sigterm()`, moved to `tb/verilator/milan_dp/sim_pool_fixture.py`, its
    explanations kept whole. `test_sim_pool.py` is now 692 lines.
  - The new module is declared in the command table through the pins tool's new `--declare` (`cdd7a663`).
  - `scripts/check_baremetal_only.py` allows the tests' exact `/proc` spellings by file. Its masks and their
    literal self-test lines for the moved code now name `sim_pool_fixture.py`, unchanged otherwise (867 arms, as
    before). The replay of the generated workflow found this gap; the round-2 template sweep could not
    (Validation).
- **Failing first** (`round3/f1-*`):
  - at `afea16b0`, `SIM_JOBS=4 scripts/run_sim_pool_tests.sh` gives `15 of 29 runs FAILED`, rc 1, the same 15 as
    hosted;
  - after: `PASS (test_sim_pool.py and 28 backpressure controls)`, rc 0, with 18 of 18 arms;
  - R975-2's `repro_sim_jobs.sh`: rc 1, 1, 0 at `afea16b0`; rc 0, 0, 0 after;
  - with `SIM_JOBS` taken out of `INHERITED`, the new arm fails by name: "an inherited SIM_JOBS reached the recipe"
    (`f1-control-can-fail.log`).
- **S1 of both reviews.**
  - The driver runs each test under `timeout -k 30`, so a cleanup that hangs cannot hold the job past the bound.
    A run the grace kill ends (status 137) is reported as `NO VERDICT` too.
  - `scenario()` blocks SIGTERM while a Scenario tears down, so a bound that lands mid-teardown waits for it.
    `end_on_sigterm()` then ends the test.
  - R976-2's bound probe at the new head: no survivor; its counter-probe, with the cleanup call removed, leaves `make`, `sim_pool.py` and the hung leg, as R976-2 recorded (`round3/checks/r976-2-bound-cleanup.txt`).
- **Hosted part.** `docs-gates-4` step `Datapath leg runner tests` `success` at the next head needs a push.

## R2-F2 (R976-2) and F2 (R975-2): the flag gate still passes some differing compiles

- **Cause.** The gate enumerated spellings (`FLAG` started with a lower-case letter, only `Name` and `arg`
  rebindings counted, and any starred extra passed) instead of holding where a compile's flags come from.
- **Fix (`6478e9c2`).** `check_rv32_flags.py` v3 reads every module of the directory, `ctrl_build.py` included, and
  holds five rules:
  - **WHERE.** A `-c` or `-S` literal is a command display's element. Appended, or held in a named constant, it is
    a finding.
  - **SOURCE.** A held command stars a `ctrl_build` tuple imported from `ctrl_build`. Every other starred part is code
    the gate reads: a call to a function of this directory or of `OUTSIDE` (`fw_rv32.includes`, whose body the gate
    also reads), or a name the module binds from nothing outside the directory. An imported tuple (`ctrl_build`'s
    other names included), a caller's parameter, a method's or builtin's result and a subscript are findings.
  - **REBOUND.** Any binding of a `FLAG_SOURCES` name outside `ctrl_build.py` is a finding: assignment, a second
    import, `import ... as`, a `def` or class, an attribute store.
  - **FLAGS.** `FLAG` now holds `-m…` and `-f…` of any case (`-fPIC`, `-fPIE`), `-O…` of any letters (`-Ofast`),
    `-U…`, `-specs=` and `--param`. A literal made only of flags (`"-O3 -mno-relax".split()`, `"-O3 ".strip()`) is
    read word by word. Docstrings and prose are not read.
  - **SPLIT,** as before.
- **Stated limits, in the gate's header and the policy page:**
  - `-D` macros select a source's configuration and are not held;
  - a flag assembled at run time from parts no literal spells;
  - code outside the directory beyond `OUTSIDE`;
  - compiles inside a `COMPILES` scope;
  - a command run through a shell, which `check_py_idiom.py` refuses as a shell invocation (ratchet 0). It refuses
    R976-2's shell-string plant: `round3/f2-shell-string-idiom.txt`.

  **Manager action:** `-D` is the one form R976-2 listed that the gate states rather than holds. A public decision on
  #723 that accepts it would discharge that line of R2-F2.
- **Failing first** (`round3/f2-*`):
  - R976-2's probe at `afea16b0`: 17 of its 19 plants PASSED;
  - after: 18 CAUGHT and 1 PASSED, the shell-string compile above;
  - R975-2's probe: four PASSES THE GATE before, all four REFUSED after.

  Both probes were retargeted only for the gate's changed `checkout()`/`findings()` signatures
  (`probe_*-retarget.diff`, four lines each).
- **Self-test:** 35 plants and 4 controls (prose, an f-string part, a docstring made only of flags, an in-module
  include helper). Every plant above is one of them. The first mutant run left two mutants alive: the docstring
  skip, whose control was prose that is never read as flags anyway, and the import check, whose plants were also
  caught under another message. The control is now a docstring made only of flags, and those plants require the
  message that names the import. `probe_flag_gate_mutants.sh` disables each rule in turn: all 16 are killed (`round3/checks/flag-gate-mutants.summary`).
- **Readability.** `split_findings` now spells the empty case (`if not elts or ...`). The table entries the wider
  rules needed, with their reasons, are listed below.
  - `COMPILES` gained `git -c` (four pin scopes) and `readelf -S`/`nm -S` (three).
  - `STATED` gained `ctrl_build.py`'s four tuples as the source, and three host debug builds' `-UNDEBUG`.

## F3 (R975-2), MAJOR: an `unset` subscript runs a command the walker does not see

- **Cause.** `unset_builtin` treated the subscript as data. Bash expands an associative key once, so command and
  arithmetic substitution run there. It evaluates an indexed key arithmetically, where a name's value is evaluated
  again.
- **Fix (`cdd7a663`).**
  - The walker records which names a `declare -A` (or `-gA`) made associative.
  - `unset_element` refuses an associative key holding `$(`, a backtick or `$[`, and an indexed key that is not
    digits: "uncensused unset subscript".
  - The tree's own form, `unset 'asked[$t]'` on an associative array (`scripts/run_litex_sims.sh:179`), stays
    resolved.
  - Each operand is parsed once (R975-2's readability note).
- **Fixtures, measured in the image:** `bash-unset-indexed-substitution`, `-indexed-parameter` and
  `-associative-substitution` refuse; `bash-unset-associative-parameter` stays `identical`. 244 of 244 fixtures meet their expectation (`round3/finalize-838.log`).
- **Failing first.** R975-2's `probe_walker.py`, before at `afea16b0`: the two cmdsub forms `mismatch`. After: every
  subscript-expansion form `refused`, and the tree form `identical` (`round3/f3-r975-walker-*.jsonl`).

## F4 (R975-2), MINOR: the cold elaboration figure is below the warm one

- **Fix (`663a73cb`).** Cold, the slowest worker is still builder worker zero at 1869 s, since LiteX worker 4 projects
  at 1840 s. The cold figure is therefore 2312 s, the warm one, and the sentence says which worker sets it. On the
  October legs LiteX worker 4 was slower cold (1968 s), so the figure was 2411 s.
- **S5 of R976-2.** The three over-long lines this lane added are rewrapped.

## RES-1 (R976-2): the template comment above the flag gate

Replaced with the reviewer's exact text (`6478e9c2`). Comments do not reach the generated workflow;
`ci_gate_workflows.py --check` rc 0.

## RES-2 (R976-2) and RES-1 (R975-2): the PR text says nothing was pushed

The PR text now states the hosted outcome at `afea16b0`, run 46367457288:
- `docs-gates-0` passed, with the mailbox, flag and command-table steps executed;
- `docs-gates-4` failed at `Datapath leg runner tests` (R2-F1);
- the other workflows were cancelled by fail-fast.

## R2-F3 (R976-2) and F5 (R975-2): R975-1 F8 retained. OPEN.

What evidence exists, plainly:
- every plant fails its step's own command by name, locally, at the head: the reviewers' and mine;
- the step bodies were run as the generated workflow's jobs run them, unplanted (Validation);
- hosted run 46367457288 at `afea16b0` ran the mailbox, flag and command-table steps unplanted, and they passed;
- **no plant has been run on a branch, hosted or replicated, and no public decision accepts local plants.**

This lane cannot push or post. **Manager action:** push a test branch per plant and link the red step, or record a
decision on #922 and #720.

## Suggestions not taken

- **S2 (R976-2)**, a `--selftest` for the driver. Its bound, argument and empty-list paths stay shown by receipts.
- **S4 (R976-2)**, a `ci_gate_workflows_selftest` arm placing `ci_tool_inventory.py` before the fetch. The
  generator's refusal of that order is shown by `round2/f2-generator-refuses-old-order.log`, not by a self-test arm.

## Validation

**The generated docs workflow's jobs, replayed as hosted** (`tools/docs_jobs.py`; `round3/jobs/`). This replaces
round 2's template sweep, which missed R2-F1.
- **Scope:** all seven gate jobs: `docs-gates-0` to `-4`, `wire-accountability` and `docs-check-no-git`.
- **How each ran:**
  - a fresh clone at `663a73cb`, without submodules, as `actions/checkout` leaves it; the steps fetch what they
    need;
  - every `run` step in order, under `bash --noprofile --norc -eo pipefail`, with the job's environment;
  - what each step writes to `GITHUB_ENV` and `GITHUB_PATH` applied to the later steps. Each summary records the
    budget step setting `SIM_JOBS=4`, with `MAKEFLAGS=-j1 --no-print-directory` and the rest;
  - the event is a push from `287bf06f`.
- **Skipped:** the `uses:` actions; the `if:` evidence recorders, which read `toJSON(steps)`; the sudo and
  shared-SDK installs, whose host-installed pinned tools are used instead; the apt resolution that feeds them.
- **One environmental change:** `PIP_CONSTRAINT` is dropped. `ci/constraints-ci.txt` pins the runner's CPython
  3.12 wheels, which this host's 3.14 cannot take, so with it every pip step failed in the first replay. The scratch
  environment already holds the pinned packages, so each pip install is a no-op.
- **Result:**
  - 75 of 75 run steps across the seven jobs give rc 0;
  - `Datapath leg runner tests` passes on `docs-gates-4` with the job's `SIM_JOBS=4` in force;
  - the em-dash, bare-metal, idiom, entity-shape, mailbox, flag and command-table gates pass on `docs-gates-0`;
  - end-station builder leg 0 passes on `docs-gates-1` (1303 s), and leg 1 on `docs-gates-2` (720 s; its one NOT RUN arm, a calibration report from a local Vivado build tree, is the one round 2 saw at the base too);
  - the wire-accountability gate and the no-git docs gate pass.
- **The replay caught one defect of mine before commit.** The first replay, at an earlier build of these commits,
  found the bare-metal gate red: its `/proc` allowances name files, and the moved code was in a new file. The fix is
  in `ef06149a` (`round3/jobs-c93508fd/docs-gates-0/26.log`).

**Self-tests no docs step runs** (`round3/selftests/`), at `663a73cb`, rc 0 each:
- `ci_events.py --selftest` (2441 items, 6222 arms) and `ci_differential_selftest.py`;
- `ci_gate_workflows_selftest.py` and `ci_litex_legs_selftest.py`;
- `ci_scope.py --selftest` and `ci_fast_legs_selftest.py`;
- the four inventory self-tests;
- the flag gate's and `gen_mailbox.py`'s self-tests, and the stack pin proof.

**Each round-3 commit at its own tree** (`round3/checks/per-commit.txt`; clone with every submodule). All of these
give rc 0 at all four commits:
- `ci_gate_workflows.py --check`, `ci_events.py --check` and `docs_inventory.py --check`;
- `ci_command_table_pins.py --list`;
- the flag gate, `check_doc_style.py`, `check_py_idiom.py` and `check_baremetal_only.py --check`;
- the gated `ci_tool_inventory.py --check`.

**In the CI image:** 244 of 244 fixtures, run at the `cdd7a663` tree (`round3/finalize-838.log`). The later
commits change no walker, fixture or census file, so `ci_differential.py --check` binds the same receipt at each,
as the walk shows.

**Reviewer probes at `663a73cb`** (`round3/checks/`):
- R976-2 `probe_720_bound_cleanup.sh`: as R976-2 recorded.
- R976-2 `probe_723_flag_gate.py`, retargeted: 18 CAUGHT; 1 PASSED, the shell-string compile, a stated limit
  that `check_py_idiom.py` refuses.
- R975-2 `probe_rv32_flags.py`, retargeted: 5 of 5 REFUSED.
- R975-2 `probe_walker.py`: every subscript-expansion form `refused`, the tree form `identical`.
- R975-2 `repro_sim_jobs.sh`: rc 0, 0, 0.
- `probe_flag_gate_mutants.sh`: 16 of 16 killed.
- R976-1's `probe_720.sh`, `probe_838.sh` and `probe_922.sh` give R976-1's recorded rc for every plant, and
  `plant_723.sh` gives rc 1 for all six. One exception was one line: `probe_720.sh`'s `clock-recipe-old-wait`
  removes the runner-exit wait from `test_sim_pool.py`, which moved to `sim_pool_fixture.py`. Its `sed` matched
  nothing and the run failed by name at once (rc 1). Retargeted to the new file (`probe_720-retarget.diff`, one
  line), it hangs to its 20 s bound, rc 124, as recorded (`round3/probe_720-retargeted.summary`).

**Not run:**
- any hosted job at this head, and any plant on a branch (R2-F3);
- an act replay;
- the runtime's link with the pinned SDK (its compile commands are unchanged since round 2).

# Round 2: each review finding at `916f68b0`, its cause, its fix, and its evidence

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
