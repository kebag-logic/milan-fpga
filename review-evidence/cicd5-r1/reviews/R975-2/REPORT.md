[R975] NEGATIVE - exact head afea16b000c18b775e2a590bba392de36c05b819

# R975-2: internal independent review of PR #1033 (issue #922, with #720, #723, #838; refs #1008)

- Head `afea16b000c18b775e2a590bba392de36c05b819`, tree `7d42a03f7186e05182fcfb115abd432b7deb3f22`.
- Source base `287bf06fd940cfafd5199f67ca925ea182d9aa63`. Previously reviewed head `916f68b03d6b61778763fdd88b1faaf11b50f226` (R975-1, R976-1).
- Delta judged: `916f68b0..afea16b0`, 8 commits, 24 files, +633/-231. Code the delta does not touch keeps its R975-1 lens verdict unless the delta changes what it depends on.

## 1. Verdict basis

The four lane gates pass locally, at the head. In hosted CI one of them does not.

- The `Mailbox contract freshness gate` (#922) is green in hosted CI at this head, run 46367457288, `docs-gates-0` step 54.
  A planted hand edit fails it by name.
- The `Datapath leg runner tests` step (#720) is **red** in hosted CI at this exact head: 15 of 29 runs fail.
  The job's own environment sets `SIM_JOBS=4`, and the tests inherit it (F1, BLOCKER).
  Its failure turns `docs-check` red. The cross-workflow fail-fast then cancels `rtl-fast`, `rtl-full` and `elaborate` at this head.
- Two prior MAJOR causes are only partly fixed:
  - The #723 flag gate still passes four builders whose RV32 flags differ from `ctrl_build`'s with no stated reason (F2).
  - The walker's newly censused `unset 'name[key]'` shape lets bash run a command the walker never sees (F3).
- One recomputed policy figure is wrong (F4). R975-1 F8 (no plant shown failing a CI job) is retained (F5).

## 2. Scope reconstructed

- **#922** (issue body; the issue has no comments). Add `gen_mailbox.py --check` and `--crosscheck` to the hosted docs or rtl-fast workflow.
  Show a planted divergence caught on a test branch, and record the gate in the CI workflow policy page.
  The issue names `docs/development/CI_WORKFLOWS.md`. That file does not exist (`docs/development/` holds only `CODE_QUALITY.md`).
  AGENTS.md section 5 names `docs/testing/CI_WORKFLOWS.md` as the policy page, and the gate is recorded there (`:212`, `:265-272`).
- **The co-closed issues' frozen acceptance:**
  - #720: the runner tests run in CI, no control hangs, and a planted inventory break fails a named check in CI.
  - #723 acceptance 2: "A check fails by name when a builder in `sw/firmware/ctrl/test/` compiles RV32 code with flags that differ from `RV32_FLAGS` without a stated reason."
  - #838: the command table is current, and a hosted job runs its checker.
- **#1008** is "Relates" only: the LiteX re-deal and the projections.

## 3. Findings

### F1 - BLOCKER - Conformance, RTL, Robustness, Tests, Docs - `tb/verilator/milan_dp/test_sim_pool.py:458-463` (`clean_env`), `:922-925`; `tb/verilator/milan_dp/Makefile:55,799`; `.github/workflows/docs.yml` job `docs-gates-4` step 1 (`Set CPU-derived job budgets`) - the #720 gate is red in its own hosted job

**Authority**
- AGENTS.md section 7: required tests pass, and the PR head has a successful `rtl-fast` verdict.
- AGENTS.md section 6, `Tests`: "Real integration wiring is tested where practical."
- AGENTS.md section 6, `Robustness`: "feature-disabled and configuration-dependent behavior".
- #720: the runner tests run in CI and pass.
- PR body, Validation: "Every `run` step of the docs workflow's three jobs ... run as the runner runs it ... Every step passes at the head."

**Evidence**
- Hosted: run 46367457288, job `docs-gates-4` (141676347922), step 17 `Datapath leg runner tests`: **failure**.
  - The log shows `SIM_JOBS: 4` in the step environment.
  - `test_sim_pool.py` reports 16 PASS and 1 FAIL. The failing arm is `arm_the_makefile_hands_the_runner_the_recipes_ordinary_legs`: the recipe line holds `--jobs=4`.
  - All 14 `make-*` backpressure controls fail: `sim_pool: --jobs must be 1 or 2 (the #517 ceiling), not '4'`.
  - Verdict line: `sim_pool runner tests: 15 of 29 runs FAILED`.
  - Receipts: `receipts/hosted_docs-gates-4_datapath_step.log`, `receipts/hosted_jobs_afea16b0_steps.txt`.
- Hosted: `docs-check` (141685360275) fails at `Require every gate exactly once`, with "docs-gates-4: dependent job failed, cancelled or skipped" (`receipts/hosted_docs-check_failed_step.log`).
  The `elaborate`, `verilator-suites`, `yosys-portability` and `Union *` failures at this head are fail-fast consequences. Their legs were cancelled (`receipts/hosted_check_runs_afea16b0.tsv`).
- Cause:
  - The docs workflow's `Set CPU-derived job budgets` step writes `SIM_JOBS=min(nproc,4)` to `GITHUB_ENV` in every docs worker, `docs-gates-4` included.
  - The milan_dp Makefile reads `SIM_JOBS ?= 2` and passes `--jobs="$(SIM_JOBS)"` to `sim_pool.py`, which refuses any value but 1 or 2.
  - `clean_env()` strips `MAKEFLAGS`, `MFLAGS`, `MAKELEVEL` and `MILAN_COUNTER_FRAME_OUT`, but not `SIM_JOBS`. The arm's `([], "2")` variant assumes the Makefile default.
- Local reproduction (`repro_sim_jobs.sh`, `receipts/sim_jobs_repro_script/`, and `receipts/sim_jobs_repro/`):

  | Run | `SIM_JOBS` | Result |
  |---|---|---|
  | `test_sim_pool.py` | 4 | rc 1, the same arm fails |
  | `make-copy-normal-drain` | 4 | rc 1, the same refusal |
  | `make-copy-normal-drain` | unset | rc 0 |

- The author's head sweep shows step 53 green (`review-evidence/cicd5-r1/author-r2/receipts/round2/sweep-head-afea/summary.resume`). It ran without the job's budget step, so it was not "as the runner runs it".
- The PR body also says "this round pushes nothing" and "Not run: any hosted job". This head was pushed and its hosted runs completed.
- This is new at this head. At `916f68b0` the step was cancelled before it ran (`receipts/hosted_docs_check_runs_916f68b0.tsv`).

**Impact**
- The new #720 gate fails on every pull request, so `docs-check`, a required context, is red.
- Through fail-fast, this head has no hosted `rtl-fast`, `rtl-full` or `elaborate` verdict. The #1008 re-dealt LiteX legs have no hosted span.
- The verdict of the Makefile arm depends on ambient environment the test does not control.

**Required outcome**
- The runner tests' verdict does not depend on an inherited `SIM_JOBS`. Either the tests pin or strip it, or the recipe's contract with the CI's `SIM_JOBS` convention is made explicit and documented.
- The author decides publicly whether the recipe itself is meant to run under the CI's `SIM_JOBS=4`. The variable name is shared by two contracts with different ceilings, 4 and 2.
- The `Datapath leg runner tests` step is green hosted, with `success` and not `skipped`.
- The PR's validation states the job environment the local sweep used.

**Verification**
- `SIM_JOBS=4 scripts/run_sim_pool_tests.sh` passes locally.
- Hosted `docs-gates-4` step `Datapath leg runner tests` succeeds at the new head.
- A self-test arm, or a control, plants an inherited `SIM_JOBS` and requires the stated behaviour.

### F2 - MAJOR - Conformance, Robustness, Tests, Docs - `sw/firmware/ctrl/test/check_rv32_flags.py:54` (`FLAG`), `:148-152` (`imported_sources`), `:166-177` (COMPILE and REBOUND), docstring `:11-22`; `docs/testing/CI_WORKFLOWS.md:221-222`; `sw/firmware/ctrl/srp/README.md:590-591` - the #723 gate still passes builders whose flags differ from `ctrl_build`'s

**Authority**
- #723 acceptance 2, quoted in section 2.
- The gate's own docstring:
  - "-O..." is a code-generation flag.
  - "A FLAG_SOURCES name bound anywhere but ctrl_build.py is a finding."
  - "a list from another module ... is a finding".
- `CI_WORKFLOWS.md:221`: "spell no code-generation flag of its own".
- The stated limit covers only a flag "assembled at run time from parts no literal spells", or a compile inside a stated scope.

**Evidence.** `probe_rv32_flags.py`, `receipts/probe_rv32_flags.txt`. Each plant is a new module in the gate's input set, held in memory. The checkout itself is clean, and the gate and its `--selftest` both give rc 0 (`receipts/check_rv32_flags_head.txt`).

| Plant | Result |
|---|---|
| `[cc, *RV32_CODE_FLAGS, "-Ofast", "-c", src]` | **passes**: `FLAG` matches `-O[0-9sgz]?` only, so GCC's `-Ofast` is not a flag to it |
| control: the same with `"-O3"` | refused, `UNSTATED` |
| `from ctrl_build import RV32_CODE_FLAGS`, then `from plant_flags import RV32_CODE_FLAGS`, then starring it | **passes**: an import is a binding, but REBOUND inspects only `Name` stores and `arg`s |
| `from fw_rv32 import EXTRA`, then `[cc, *RV32_CODE_FLAGS, *EXTRA, "-c", src]` | **passes**: one starred `ctrl_build` tuple satisfies COMPILE; extra content from another module is not examined. A later `-fstack-protector` in `EXTRA` would restore #723's exact failure. |
| `ctrl_build.RV32_CODE_FLAGS = ...[:3]` in another module | **passes**: an attribute store is not seen. Weaker, since a module that had already imported the tuple keeps the original. |

The earlier plants (unspelled, filtered, comprehension, widened) now fail by name. So R975-1 F3 and R976-1 F2 are fixed for the instances named, but not at their cause. The gate enumerates spellings instead of holding the compile's flags to the tuples.

**Impact.** A builder can change RV32 code generation, including re-enabling the stack protector, with the gate green. The docstring and the policy page state a stronger guarantee than the gate gives.

**Required outcome**
- Each of the four plants fails by name, or is placed inside a stated, documented limit by a public decision on #723:
  - `-O<anything>` is a flag.
  - An import or an attribute store of a `FLAG_SOURCES` name outside `ctrl_build.py` is REBOUND.
  - A compile list holds no starred name other than a `ctrl_build` tuple and the directory's own stated tuples.
- The docstring, `CI_WORKFLOWS.md:221-222` and the srp README state exactly what the gate holds.
- Readability (pristine rule), in the same file: `split_findings`' `head = elts[:1] and ast.unparse(elts[0])` (`:186`) mixes a list's truth value with a string. Spell the empty case explicitly.

**Verification.** The self-test plants all four and requires each by name, and the checkout stays clean.

### F3 - MAJOR - Conformance, Robustness, Tests - `scripts/ci_shell_builtins.py:20` (`ELEMENT`), `:34-49` (`unset_builtin`); census shape `bash:unset.element` (`ci/image/syntax-census.json`), fixture `bash-unset-element` - an `unset` subscript runs a command the walker does not resolve

**Authority**
- `scripts/ci_differential.py` docstring: a census shape is accepted only through a focus fixture, and `refused` means the walker refused by name where the tool ran the hidden command.
- `docs/testing/CI_IMAGE.md`: the census is closed.
- #838: every command a workflow reaches is classified.

**Evidence.** `probe_walker.py`, `receipts/probe_walker.jsonl`. The probe uses the harness's own `build`, `walk` and `run`, on host bash 5.3.

- `ELEMENT` accepts any key `[^]]*`, and `unset_builtin` treats the key as data.
- Bash evaluates an indexed array's `unset` subscript arithmetically, and expands an associative one, so a command substitution in the key runs.

| Fixture | Walker | Bash ran | Outcome |
|---|---|---|---|
| `declare -a a=(1 2)`; `unset 'a[$(zz_probe hidden-indexed >&2; echo 0)]'` | resolved only `zz_probe after` | `zz_probe hidden-indexed`, then `after` | **mismatch** |
| `declare -A m=()`; `m["x"]=1`; `unset 'm[$(zz_probe hidden-assoc2)]'` | resolved only `zz_probe after` | `zz_probe hidden-assoc2`, then `after` | **mismatch** |
| control: the tree's own form, `unset 'asked[$t]'` (`scripts/run_litex_sims.sh:179`) | `identical` | `identical` | `identical` |
| control: `unset 'PATH[@]'` | refused (the delta's fix holds) | refused | `refused` |

The shape is new in this PR: the base has `bash:unset` only. The delta fixed the sensitive-name element (R976-1 F3), but not the subscript expansion.

**Impact**
- A workflow or script can run an unclassified command with no table or census change, which the gate exists to prevent.
- The census accepts `bash:unset.element` on a fixture with a literal key only.

**Required outcome**
- A key that holds an expansion the walker cannot prove inert (command or arithmetic substitution, or a parameter whose value is not static) is refused by name, or resolved.
- A refusing fixture is measured in the image.
- Readability (pristine rule): the sensitive-element test, `any(... (element := ELEMENT.fullmatch(operand)) ...)` at `:38-39`, then parses each operand again in the loop below. Parse each operand once, with a named helper.

**Verification.** Both mismatch fixtures end `refused`, or `identical`, in the image. `ci_differential.py --check` binds the new receipt.

### F4 - MINOR - Docs, Conformance - `docs/testing/CI_WORKFLOWS.md:3555-3560` - the cold elaboration workflow projection is below the warm one

**Evidence**
- The page gives builder worker zero at 1869 s. Its components (`:3384-3388`) are setup 739 s and builder leg 0 at 1130 s, with no cold-Verilator term.
- LiteX worker 4 now projects at 1840 s cold.
- The page then states "the workflow projects at 2312 seconds ... and at 2283, about 38.1 minutes, cold: 512 and 483 seconds above thirty minutes".
- The workflow waits on its slowest worker. Cold, that is still the builder worker at 1869 s, so the cold projection is 1869 + 443 = 2312 s, not 2283 s (1840 + 443).
- Before the re-deal, the LiteX worker was the slowest when cold (1968 s), which is why the two figures used to differ.
- The other recomputed figures hold, checked by hand and from `ci_litex_legs.partition`:
  - legs of 500, 506 and 524 s dealt, and 550, 549 and 666 s at `LARGEST`;
  - cold workers 1724, 1723 and 1840 s, and 1293, 1292 and 1409 s restored;
  - `docs-gates-0` 956 s and `docs-gates-4` 1314 s;
  - the docs workflow 1584 s, 216 s inside thirty minutes;
  - `LARGEST` equals the base `LARGEST` raised by `SECONDS`, with only `test_ctrl_memory` rising, 284 to 330.

**Impact.** The page understates the cold elaboration workflow by 29 s, and the margin it reports against thirty minutes (483 s) is wrong.

**Required outcome.** The cold workflow figure is the maximum over workers plus the allowance, and its sentence says which worker sets it.

**Verification.** Recompute from `:3384-3388` and the table rows `elaborate-gates-0` to `-4`. Rerun `ci_events.py --check`.

### F5 - MINOR - Conformance, Tests - #922 scope ("a planted divergence caught on a test branch"), #720 acceptance 3 - retained R975-1 F8: no plant has been shown failing a CI job

**Evidence**
- The steps now execute hosted. The mailbox gate is `success` at this head, which shows the step runs unplanted.
- The plants are still local only.
  - Here: `receipts/mailbox_plant_handedit.log` gives rc 1, `[FAIL] docs/reference/MAILBOX_CONTRACT.md: differs from what mailbox.yaml generates`.
  - The same result comes when the step body, read from `.github/workflows/docs.yml`, runs under `bash --noprofile --norc -eo pipefail -c` (`receipts/mailbox_plant_step.log`, `receipts/mailbox_step_body.txt`).
- The PR body still lists "no plant has yet been shown failing a hosted step". There is no public decision on #922 or #720 (the #922 issue has no comments).

**Required outcome.** Either a hosted or act run on a test branch carrying each plant, with the named step red, or a public decision that the local plants suffice.

**Verification.** Linked run receipts, or the decision.

### Suggestions

- **S1 - Robustness - `tb/verilator/milan_dp/test_sim_pool.py:407-410`, `scripts/run_sim_pool_tests.sh:49-59`.**
  - `end_on_sigterm` turns SIGTERM into `SystemExit` anywhere, including inside `Scenario.close()`. A bound that lands during teardown aborts the teardown part way.
  - Since the test now handles SIGTERM, `timeout` without `-k` no longer guarantees the run ends: before this change, default SIGTERM did.
  - Consider blocking SIGTERM while `close()` runs, and a `timeout -k` grace in the driver.
  - Spot-check at this head: bounds of 0.4 s, 4 s and 12 s each gave rc 124 with no surviving runner, leg or fixture directory (`receipts/sigterm_probe/summary.txt`). So R975-1 F7 is resolved as claimed.

### RESIDUE

- **RES-1 - PR #1033 body, "Validation" and "Not run"**: "this round pushes nothing" and "Not run: any hosted job" are stale. The head was pushed, and its run 46367457288 completed.
  Exact fix: replace them with the hosted outcome at the head (under F1 this changes with the fix): which docs steps ran, and which failed.
- **Comment rule**: I scanned every added line of the delta, and every added source line of the PR, for lane labels, review rounds, reviewer identities and issue-comment IDs. None found.

## 4. Prior public findings, resolved or retained at this head

| Prior finding | Status at `afea16b0` | Evidence |
|---|---|---|
| R975-1 F1 and R976-1 F1, the Entity shape gate | **Resolved** for the gate | `shape_consumer_inventory.py` classifies the three forms; local rc 0 (`receipts/head/shape_inventory.*`); hosted `docs-gates-0` success, all steps. R976-1 F1's "each new step passes hosted" is **not met**: see F1. |
| R975-1 F2, the command-table gate ordered before the inventory fetch | **Resolved** | Step after `Fetch inventory dependencies` and the scheduling controls; `ci_suite_workflows.py` lists `ci_tool_inventory.py` as a reader; hosted step 58 success; local `ci_tool_inventory.py --check` rc 0 |
| R975-1 F3 and R976-1 F2, the #723 gate narrower than acceptance 2 | **Partly resolved; retained as F2** | The earlier plants are now in the self-test and refused; four new plants pass |
| R975-1 F4 and R976-1 F6, the executing-builtin reasons | **Resolved** | The three rows state the execution. Checked against `sw/builder/endstation_builder.py:5321`, `scripts/test_suite_cancellation.py:967` and `sw/builder/test_builder.py:3845-3857`. Written by `--reason` (pins self-test rc 0). |
| R975-1 F5, two names for one table | **Resolved** | `SECONDS` and `LARGEST` are distinct, and the comment states why |
| R975-1 F6 and R976-1 F5, the policy figures and rule | **Resolved, except F4** | Figures recomputed (section 3, F4 evidence); the rule now states that a re-deal sets `SECONDS` and leaves `LARGEST` to the raise-only rule |
| R975-1 F7, a bounded run leaves its tree | **Resolved** | `receipts/sigterm_probe/summary.txt`; see S1 |
| R975-1 F8, no plant failing a CI job | **Retained as F5** | No hosted or act plant, and no decision |
| R975-1 RESIDUE-1, the "22:30 decision" | **Resolved** | The PR body now cites #838 acceptance 1 |
| R976-1 F3, `unset 'PATH[0]'` | **Resolved for sensitive names; the same shape retains F3** | Three refusing fixtures, measured; the probe of `PATH[@]` is refused |
| R976-1 F4, a `+` line under `make -n` | **Resolved** | Per-line decision at `scripts/ci_make_walk.py:919-923`; fixture `make-dry-run-recipe-lines`; my probes give `identical` both ways |
| R976-1 F7, the driver ignores arguments | **Resolved** | `scripts/run_sim_pool_tests.sh extra` gives usage and rc 2 (`receipts/head/sim_pool_driver_arg.*`) |

## 5. What I ran (head `afea16b0`; receipts under `receipts/`)

- Run concurrently at the head, each rc 0 (`receipts/head/*.log`, `*.rc`):
  - `gen_mailbox.py --check --crosscheck` and `--selftest`;
  - `ci_command_table_pins.py --list` (0 stale, 0 missing) and `--selftest`;
  - `ci_differential.py --check` (240 fixtures, 196 shapes, image `sha256:68331c79…`);
  - `ci_gate_workflows.py --check`;
  - `ci_events.py --check` (2441 items);
  - `ci_litex_legs_selftest.py`;
  - `shape_consumer_inventory.py --check`;
  - `ci_tool_inventory.py --check`, with submodules and the pinned parser fetched by `ci/image/prepare_parser.py`, SHA-256 verified;
  - `test_sim_pool.py` (17 of 17, with `SIM_JOBS` unset);
  - `check_py_idiom.py`.
- `check_rv32_flags.py` and its `--selftest`: rc 0 (`receipts/check_rv32_flags_head.txt`).
- The #922 plant in a disposable archive copy: rc 1 by name, both direct and as the workflow step body.
- The probes behind F1 to F3 and S1, as cited.
- Hosted evidence was read, not acted on: check runs at the head and at `916f68b0`, and the step logs of `docs-gates-4` and `docs-check`.

## 6. Reviewer-owned ledger

| Lens | Status | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | UNCLEAN (F1, F2, F3, F4, F5) | #922 body; #720, #723 and #838 acceptance; `.github/ci-templates/docs.yml:495-503` and generated `docs.yml` step `gate_52`; hosted run 46367457288 steps; `check_rv32_flags.py`; `ci_shell_builtins.py`; `CI_WORKFLOWS.md:212-222,1851-1880,3388-3560` | R975-2 | `afea16b000c18b775e2a590bba392de36c05b819` |
| RTL | UNCLEAN (F1) | The delta has no HDL (`git diff --stat 916f68b0..afea16b0`). The interface contract between the CI's `SIM_JOBS` job budget and `tb/verilator/milan_dp/Makefile:55,799` with `sim_pool.py`'s #517 ceiling of 2 | R975-2 | `afea16b000c18b775e2a590bba392de36c05b819` |
| Robustness | UNCLEAN (F1, F2, F3) | `test_sim_pool.py:381-422,458-463`; `run_sim_pool_tests.sh`; `ci_shell_builtins.py:20-49`; `ci_make_walk.py:916-925`; `check_rv32_flags.py`; probes as cited | R975-2 | `afea16b000c18b775e2a590bba392de36c05b819` |
| Tests | UNCLEAN (F1, F2, F3, F5) | `check_rv32_flags.py` self-test plants `:241-305`; `ci_differential_fixtures.py:60-68,275-280`; `ci_command_table_pins.py` self-test; test_sim_pool arms under the hosted environment | R975-2 | `afea16b000c18b775e2a590bba392de36c05b819` |
| Docs | UNCLEAN (F1, F2, F4) | `docs/testing/CI_WORKFLOWS.md` (delta hunks), `docs/testing/CI_IMAGE.md:206-240,347`, `sw/firmware/ctrl/srp/README.md:582-591`, `tb/verilator/milan_dp/README.md:65-71`, `tb/verilator/ctrl_service_budget/README.md:1016`, script and module headers in the delta, PR body | R975-2 | `afea16b000c18b775e2a590bba392de36c05b819` |

Clean within the delta, recorded so the next round need not repeat it:
- The `RV32_FLAGS` value and the runtime's compile flags are byte-identical to the base.
- The `LARGEST` and `SECONDS` figures and the leg sums are correct.
- The pins tool's `--reason` mode works, and its refusals hold.
- The `make -n` per-line decision is correct.
- The sensitive-element `unset` refusals hold.
- The driver refuses an argument.
- The SIGTERM teardown holds.
- The mailbox gate is wired, runs hosted, and catches a hand edit.
- Script headers are present on every new or changed script in the delta.

## 7. Limits

- The walker probes used host bash 5.3 and host make, not the CI image's bash 5.2.21 and Make 4.3. No image run was made, since Docker is not allowed in this review. F3's mismatches need the image measurement the required outcome names.
- Not run: the #723 RV32 link with the pinned SDK; `ci_events.py --selftest`; `ci_differential.py --run`; `run_sim_pool_tests.sh` in full (its parts ran separately); any act replay; `ctrl_boundary.py`.
- Hosted: read only. The manager owns hosted and act acceptance. No manager source bank ran at this head, and none is inferred.
- Physical calibration NOT RUN. Field skips are not hardware proof.
- After the probes, HEAD, tree, worktree and index match the head. Every tracked blob and mode is unchanged, the six gitlinks equal the head tree, and there are no untracked or ignored files: the Python caches the runs created were removed. All five checked-out submodules are clean (`receipts/clone-integrity-after.txt`).

## 8. Pending manager duties

- After F1's fix, a hosted `docs-check` at the new head with `Datapath leg runner tests` `success`, then the `rtl-fast`, `rtl-full` and `elaborate` verdicts that fail-fast cancelled here. The #1008 re-dealt legs still need their first hosted span.
- The decision or test-branch run for F5.
- Current-dev merge-candidate validation (source base `287bf06f`, live dev `c4c59cfd`), with builder and native banks, at the merge turn.
- RES-1 goes on the residue checklist.

R975-2 FINISHED
