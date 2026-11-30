[R976] NEGATIVE - exact head afea16b000c18b775e2a590bba392de36c05b819

# R976-2: external independent review of PR #1033 (issue #922, with #720, #723, #838 and #1008)

- Head `afea16b000c18b775e2a590bba392de36c05b819`, tree `7d42a03f7186e05182fcfb115abd432b7deb3f22`.
- Source base `287bf06fd940cfafd5199f67ca925ea182d9aa63` (22 commits, 37 files).
- Previously reviewed head `916f68b03d6b61778763fdd88b1faaf11b50f226`; the delta is 8 commits and 24 files.
- Round R976-2, cleared context, reconstructed from public state only.
- Verdict: **NEGATIVE**. One BLOCKER and two MINOR findings are open. Two RESIDUE items and five suggestions follow them.

## 1. What decided the verdict

The docs workflow is red at this exact head, on a step this pull request adds.
Hosted run 46367457288, job `docs-gates-4`, step `Datapath leg runner tests`: 15 of 29 runs failed in 17 s.
The job exports `SIM_JOBS=4`, the milan_dp Makefile takes it, and `sim_pool.py` accepts only 1 or 2.
I reproduced the same 15 failures in my clone with `SIM_JOBS=4` and nothing else changed.
With the variable unset, all 29 runs pass, which is what every local receipt shows.

Everything else the previous round found is fixed at its cause, and I say so finding by finding in section 4.
The three other new steps ran hosted at this head and passed: the mailbox gate, the flag gate and the command-table gate.

## 2. Scope reconstructed from the issues

No issue carries a maintainer or manager comment that changes its acceptance. #922 has no comment at all.

| Issue | Frozen acceptance | State at this head |
|---|---|---|
| #922 | `gen_mailbox.py --check` and `--crosscheck` in a hosted docs or rtl-fast job; a planted divergence caught on a test branch; recorded in the CI workflow page | Step executed hosted and passed (job 141676348002, step 54). Plants fail by name locally. No plant shown on a branch (R2-F3) |
| #720 | 1 both runner tests in a required job within budget; 2 hang cause found, each control bounded with a named failure; 3 a planted Makefile change fails a named check in CI | 2 met. **1 not met: the step is red hosted (R2-F1).** 3 shown locally only (R2-F3) |
| #723 | 1 runtime flags from `ctrl_build.RV32_FLAGS`, one source; 2 a check fails by name when a builder there compiles RV32 code with differing flags without a stated reason | 1 met: `RV32_CODE_FLAGS` taken whole, no filter left. 2 met for every round-1 plant; three spellings still pass (R2-F2) |
| #838 | 1 `--check` rc 0, pins through the tool; 2 `exec` removed or censused with the reason it is safe; 3 a per-PR workflow runs the checker within the time limit; 4 planted stale digest and missing file fail by name | 1, 2 and 4 met. 3 met with hosted proof: step 58 `success` in 135 s, `docs-gates-0` 624 s in all |
| #1008 | referenced, not closed: the LiteX legs re-dealt | Figures match the leg receipts; the policy page is recomputed and its arithmetic holds |

One point is published and not graded, as in round 1.
#922 names `docs/development/CI_WORKFLOWS.md`, which does not exist; the gate is recorded in `docs/testing/CI_WORKFLOWS.md:212-213`.

## 3. Findings

### R2-F1 - BLOCKER - Conformance, Robustness, Tests

**`tb/verilator/milan_dp/test_sim_pool.py:458-463` (`clean_env`), `:910` (the Makefile arm); `tb/verilator/milan_dp/test_sim_pool_backpressure.py:125`; `scripts/run_sim_pool_tests.sh:59-68` - the new runner-test gate fails in the job that runs it, because the job's `SIM_JOBS` reaches the fixture's make.**

- Authority: #720 acceptance 1 (both runner tests run in a required CI job); AGENTS.md section 7 (required tests pass);
  section 6 `Robustness` (configuration-dependent behaviour) and `Tests` (existing regressions remain green).
- Evidence, hosted: run 46367457288 at this head, job `docs-gates-4` (141676347922), step 17: `failure`.
  `sim_pool runner tests: 15 of 29 runs FAILED`: the Makefile arm of `test_sim_pool.py` and all 14 `make-*` controls
  (`receipts/hosted/docs-gates-4-job-141676347922-failed-step.log`, `receipts/hosted/docs-run-46367457288-jobs-and-steps.tsv`).
  Each control reports `sim_pool: --jobs must be 1 or 2 (the #517 ceiling), not '4'`.
- Cause, read from the tree:
  - every job starts with `Set CPU-derived job budgets` (`scripts/ci_runtime_workflows.py:28-45`), which writes
    `SIM_JOBS=<min(cpus, 4)>` to `GITHUB_ENV`;
  - `tb/verilator/milan_dp/Makefile:55` is `SIM_JOBS ?= 2`, so the environment's value wins, and `:799` hands it to the runner;
  - `clean_env()` removes `MAKEFLAGS`, `MFLAGS`, `MAKELEVEL` and the frame-dump variable, and passes `SIM_JOBS` through.
- Evidence, local: `SIM_JOBS=4 scripts/run_sim_pool_tests.sh` gives the same 15 failures, rc 1
  (`receipts/probe_720_sim_jobs_4.log`). Without the variable: 29 of 29, rc 0 (`receipts/head-gates/sim-pool-tests.log`).
- The pull request says every `run` step was replayed "as the runner runs it" and passed.
  That replay did not apply what an earlier step exports through `GITHUB_ENV`, so it could not see this.
- Impact:
  - `docs-check`, a required context, is `failure` at the exact head.
  - The fail-fast watchers then cancelled `docs-gates-1` to `-3`, `rtl-fast`, `rtl-full` and `elaborate`.
    This head has no hosted verdict from them.
  - Merged as it is, the step fails every pull request on a runner with four or more CPUs.
- Required outcome:
  - the runner tests reach the same verdict whatever `SIM_JOBS` the caller's environment holds;
  - a committed control shows it, with a non-default `SIM_JOBS` in the environment;
  - the hosted step is `success` at the next head;
  - the author's step replay applies the variables earlier steps export.
- Verification: `SIM_JOBS=4 scripts/run_sim_pool_tests.sh` rc 0, 29 of 29; `docs-gates-4` green with step 17 `success`.

### R2-F2 - MINOR - Conformance, Robustness, Tests, Docs

**`sw/firmware/ctrl/test/check_rv32_flags.py:54` (`FLAG`), `:171-177` (the `REBOUND` rule), `:11-21` (the rules as the header states them) - the rewritten flag gate still passes RV32 compiles whose flags differ from `ctrl_build`'s, in spellings its own header says it holds.**

- Authority: #723 acceptance 2. The gate's header: "A string literal that is a code-generation flag (-m..., -f..., -O...)
  may appear ... only in a scope STATED names", and "A FLAG_SOURCES name bound anywhere but ctrl_build.py is a finding".
  `docs/testing/CI_WORKFLOWS.md:221`: a compile must "spell no code-generation flag of its own".
- Evidence: `probes/probe_723_flag_gate.py` hands in-memory builders to the gate's own `findings()`
  (`receipts/probe_723_flag_gate.log`). The control, `"-O3"` beside `*RV32_FLAGS`, is caught. These pass with no finding:
  - **Case and `-Ofast`.** `[cc, *RV32_FLAGS, "-fPIC", "-c", src]`, and the same with `"-fPIE"` or `"-Ofast"`.
    `FLAG` requires a lower-case letter or digit after `-f` and `-m`, and one optional character after `-O`.
  - **A name bound by something other than assignment.** `from ctrl_build import RV32_FLAGS` followed by
    `from nvm_rv32 import RV32_FLAGS`, `import x as RV32_FLAGS` or `def RV32_FLAGS()`. The rule reads `Name` and `arg`
    nodes only. A same-named tuple exists: `sw/firmware/ctrl_nvm/test/nvm_rv32.py:25`.
  - **Several flags in one literal.** `EXTRA = "-O3 -mcmodel=medany -mno-relax -fstack-protector-strong".split()`, then
    `[cc, *RV32_FLAGS, *EXTRA, "-c", src]`. This is round 1's "other flags" plant, spelled as one string.
    `sw/firmware/ctrl/test/ctrl_plants.py:401-405` plants exactly `"...".split()` and `shlex.split` for the neighbouring gate.
- Not stated as a limit, and passing too: a compile whose `-c` is not in a list or tuple display (`cmd.append("-c")`,
  a named constant, a shell string), `-S`, and `-specs=`, `--param` and `-U` beside the tuple.
  The header's stated limit covers only "a flag assembled at run time from parts no literal spells".
- The self-test plants none of these; its two not-a-flag arms (`:298-300`) fix the single-flag reading.
- Impact: a builder can add position-independent code, another optimisation level or a stack protector to an RV32
  compile, or star a tuple that is not `ctrl_build`'s, with the gate green. Round 1's plants no longer pass, so this is
  narrower than the round-1 MAJOR.
- Required outcome: each of the three groups fails by name and the self-test plants it; or, for a form the gate will not
  hold, the header and the policy page state it as a limit, and a public decision on #723 accepts it.
- Verification: the probe prints `CAUGHT` for the three groups, or the stated limit names what still prints `PASSED`.

### R2-F3 - MINOR - Conformance, Tests (R975-1 F8, retained)

**#922 scope and #720 acceptance 3 - no planted failure has been shown failing a CI job, and no public decision accepts the local plants.**

- Authority: #922, "with a planted divergence caught on a test branch"; #720 acceptance 3, "fails a named check in CI".
  AGENTS.md section 4: acceptance criteria are frozen for an active lane.
- At this head the plants are local runs, the author's and the reviewers' (`author-r2/receipts/round2/reviewer-probes/`).
  The pull request says so: "that needs a push, or a decision that the local plants suffice".
- Neither issue nor the pull request carries such a decision. The hosted run above is not a plant.
- Required outcome: a hosted or replicated run of the docs workflow on a branch carrying each plant, with the named
  step red; or a public decision on #922 and #720 that the local plants discharge the wording.
- Verification: the linked run, or the decision.

### RESIDUE

- **RES-1, `.github/ci-templates/docs.yml:514-517`.** The comment above `RV32 builder flag gate` still describes the
  round-1 gate ("take their target and stack-protector flags from ctrl_build.RV32_FLAGS. A builder spelling its own ...").
  The comment does not reach the generated workflow. Exact fix:
  ```
  # RV32 builder flag gate (#723): every RV32 compile in sw/firmware/ctrl/test
  # takes one of ctrl_build's flag tuples whole, by name, and spells no
  # code-generation flag of its own. A compile or flag that differs without a
  # stated reason fails by name; the self-test plants each finding.
  ```
- **RES-2, pull request body, "Not run".** "any hosted job: this round pushes nothing" is no longer true of this head.
  Exact fix: "Hosted at `afea16b0`, docs run 46367457288: `docs-gates-0` passed with the mailbox, flag and command-table
  steps executed; `docs-gates-4` failed at `Datapath leg runner tests`; the other workflows were cancelled by fail-fast."

I scanned every added line of the delta for lane labels, review rounds, reviewer identities, issue-comment identifiers,
host paths and U+2014. None is present. All eight commit subjects are one line with no trailer.

### Suggestions

- **S1, `scripts/run_sim_pool_tests.sh:59,67`.** The bound now ends a hang through the test's own handler.
  A test stuck inside that cleanup would hold the job; `timeout -k` would keep the bound independent of the test.
- **S2, the same driver.** Its bound path, `NO VERDICT` line, empty-list refusal and argument refusal are shown by one-off
  receipts only. The repository's gates carry a `--selftest`; this one has none.
- **S3, `tb/verilator/milan_dp/test_sim_pool.py`.** It is exactly 1000 lines, the module limit, and the last commit met the
  limit by shortening two docstrings. The next added line fails the idiom gate; a split would keep the explanations.
- **S4, `scripts/ci_gate_workflows_selftest.py:32-51`.** The self-test removes a job's whole preparation step. It has no
  arm that puts `ci_tool_inventory.py` before the fetch, which is what the new reader entry exists to refuse.
- **S5, `docs/testing/CI_WORKFLOWS.md:1861`, `:3405`, `:3435`.** The recomputed paragraphs carry single source lines
  of 130 to 156 characters inside text wrapped near 110. Rendering is unaffected.

## 4. Prior public findings, each resolved or retained at this head

| Finding | Round-1 severity | State | Evidence at this head |
|---|---|---|---|
| R976-1 F1, R975-1 F1: entity shape gate red | BLOCKER | **Resolved** | `check_entity_shape.py --self-test` rc 0 (`receipts/head-gates/entity-shape.log`); hosted step 52 `success`. The three forms are classified in `scripts/shape_consumer_inventory.py:87-100`; the author's unclassified plant still fails |
| R976-1 F1, second clause: each new step executes and passes hosted | BLOCKER | **Three of four met; the fourth is R2-F1** | Hosted steps 54, 55 and 58 `success`; step 17 of `docs-gates-4` `failure` |
| R975-1 F2: command-table gate before its submodule fetch | BLOCKER | **Resolved** | The step now follows `Fetch inventory dependencies` (hosted steps 56 and 58). `scripts/ci_suite_workflows.py:24-26` names the checker a reader, and the author's old-order plant is refused |
| R976-1 F2, R975-1 F3: flag gate narrower than acceptance 2 | MAJOR | **Resolved for every named plant; narrower remainder is R2-F2** | All five round-1 plants and six further ones fail by name (`author-r2/receipts/round2/at-afea16b0/`); the filter is gone; the self-test plants each, 15 arms pass |
| R976-1 F3: `unset 'PATH[0]'` skips the sensitive-name rule | MAJOR | **Resolved** | `scripts/ci_shell_builtins.py:38-40`; three refusing fixtures in the image receipt, each `refused`; `ci_differential.py --check` rc 0 |
| R976-1 F4: `+` line of a definition under `make -n` | MINOR | **Resolved** | `scripts/ci_make_walk.py:919-923`; fixture `make-dry-run-recipe-lines` is `identical` in the image receipt |
| R976-1 F5, R975-1 F6: policy page not recomputed, rule contradicted | MINOR | **Resolved** | `LARGEST` again holds every cited run and only `test_ctrl_memory` rises (284 to 330). I recomputed the legs (550, 549, 666), the projections, the table rows, the margins and both workflow figures; all agree |
| R975-1 F5: two names for one table | MINOR | **Resolved** | `SECONDS` and `LARGEST` now differ, and `scripts/ci_litex_legs.py:46-50` says why |
| R976-1 F6, R975-1 F4: the `exec` row gives no reason | MINOR | **Resolved** | Three rows state the execution and why it is safe. I checked each against its code: `endstation_builder.py:5313-5321`, `test_builder.py:3849-3857`, `test_suite_cancellation.py:967` |
| R976-1 F7: the driver ignores an argument | MINOR | **Resolved** | `scripts/run_sim_pool_tests.sh x` prints the usage line, rc 2 |
| R975-1 F7: a bounded run leaves its process tree | MINOR | **Resolved** | My probe with a hung leg: no survivor at the head; three survivors when the cleanup call is removed (`receipts/probe_720_bound_cleanup.log`) |
| R975-1 F8: no plant shown failing a CI job | MINOR | **Retained as R2-F3** | No hosted or replicated plant run, and no public decision |
| R975-1 RESIDUE-1: an unrecorded decision cited in the body | RESIDUE | **Resolved** | The body now cites #838 acceptance 1 |

## 5. What I ran, and what it showed

All at the exact head, in my clone, with submodules as the gitlinks pin them.

| Run | Result | Receipt |
|---|---|---|
| Round-2 author packet against its manifest | 267 of 267 files match their published digest | `receipts/author-packet-manifest-check.txt` |
| 17 gates and self-tests of the delta, beside each other | all rc 0 | `receipts/head-gates/summary.txt`, one log each; `probes/run_head_gates.sh` |
| `scripts/run_sim_pool_tests.sh` with `SIM_JOBS=4` | 15 of 29 FAILED, rc 1 | `receipts/probe_720_sim_jobs_4.log` |
| Hung-leg probe of the bound, with its counter-probe | 0 survivors at the head, 3 without the cleanup call | `receipts/probe_720_bound_cleanup.log`; `probes/probe_720_bound_cleanup.sh`, `probes/probe_720_plant.py` |
| Flag-gate plants through the gate's own `findings()` | control caught; three groups pass | `receipts/probe_723_flag_gate.log`; `probes/probe_723_flag_gate.py` |
| Hosted state at the head | docs run 46367457288: `docs-gates-0` success, `docs-gates-4` failure | `receipts/hosted/` |
| Clone restored | head, tree, index, modes, blobs and six gitlinks identical | `receipts/restore-integrity.txt` |

Checked by reading, with no run of my own:

- `RV32_CODE_FLAGS` is the five flags the removed filter kept, in the same order, and `RV32_FLAGS` keeps its value.
- The dry-run rule matches GNU make: the unexpanded line decides for `$(MAKE)` and a leading `+`, and each expanded line's own `+` counts.
- The LiteX figures: each `SECONDS` entry is the member's largest in the three cited runs (`author/receipts/1008/litex-member-seconds.txt`).

Hosted measurements this head adds, for #1008: `docs-gates-0` 624 s with the three new steps, against a projection of 956;
`elaborate-gates-4` 778 s on the re-dealt legs, against 1372 before and a projection of 1090.

## 6. Lens ledger (reviewer-owned)

```text
[R976] PASS RTL - the 37-file name list of 287bf06f..afea16b0, and tb/verilator/milan_dp/Makefile's one changed line - no file under hdl/, no SystemVerilog, constraint or build-script source, six gitlinks identical to the base; the Makefile change is a parse-time path and alters no model parameter
```

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | UNCLEAN (R2-F1, R2-F2, R2-F3) | The five issues' acceptance against the head; hosted run 46367457288 step by step; `.github/ci-templates/docs.yml:505-560`; `scripts/ci_events.py:1186-1230`; `scripts/ci_litex_legs.py:26-62` against the leg receipts | none yet | `afea16b0` |
| RTL | CLEAN | The name list of the full diff; `tb/verilator/milan_dp/Makefile` (`CLOCK_RECIPE`); the gitlinks at base and head | R976-2 | `afea16b0` |
| Robustness | UNCLEAN (R2-F1, R2-F2) | `scripts/run_sim_pool_tests.sh` whole; `test_sim_pool.py:381-417`, `:458-463`; `test_sim_pool_backpressure.py:76-129`, `:236-323`; `scripts/ci_shell_builtins.py` whole; `scripts/ci_make_walk.py:913-927`; `scripts/ci_command_table_pins.py` `rewrite` | none yet | `afea16b0` |
| Tests | UNCLEAN (R2-F1, R2-F2, R2-F3) | `check_rv32_flags.py` whole and its self-test; the image receipt's four new fixtures; `ci_command_table_pins.py` self-test; my three probes; the author's round-2 receipts | none yet | `afea16b0` |
| Docs | UNCLEAN (R2-F2) | `docs/testing/CI_WORKFLOWS.md:196-222`, `:1853-1880`, `:3396-3560`; `docs/testing/CI_IMAGE.md:204-240`, `:341-345`; `sw/firmware/ctrl/srp/README.md:582-592`; `tb/verilator/milan_dp/README.md:65-71`; each delta script's header; the three table reasons | none yet | `afea16b0` |

Code the delta does not touch keeps its round-1 lens result; every round-1 finding against it is resolved in section 4.

## 7. Limits

- No manager source bank ran at this head, and I claim none. Source-head execution evidence is the author's receipts and my own runs.
- The author packet is bound by a digest manifest. I verified the digests; the commit that carries it has no cryptographic signature.
- Hosted: only `docs-gates-0`, `docs-gates-4`, `elaborate-gates-0` and `-4`, `verilator-lint` and a few small jobs completed.
  `docs-gates-1` to `-3`, `rtl-fast`, `rtl-full` and the rest of `elaborate` were cancelled, not passed.
- I did not run `ci_tool_inventory.py --check` (it needs the pinned parser fetched) or `ci_differential.py --run` (it needs the image).
  For the first I rely on hosted step 58 at this head; for the second on the committed receipt, which `--check` binds.
- I did not build the RV32 runtime or link an image. The link proof is the author's round-1 receipt; the delta changes no flag byte.
- Static probes show what the flag gate passes, not that anyone has written such a builder.
- No hardware. Physical calibration NOT RUN, and field skips are not hardware proof.

## 8. Observation outside this change

Every hosted job exports `SIM_JOBS=4` on a four-CPU runner, and `sim_pool.py` accepts 1 or 2.
A plain `make -C tb/verilator/milan_dp run` in that environment would be refused the same way as R2-F1's fixture.
I did not trace how the suite shards set the value. If none does, that is an issue of its own, not part of this lane.

## 9. Pending manager duties

- Carry RES-1 and RES-2 to the residue checklist.
- R2-F3 needs a plant run on a branch, or a public decision on #922 and #720; neither is the author's alone to give.
- Hosted and replicated acceptance at the next head, with `docs-gates-4` step 17 `success` and no cancelled required context.
- Build and validate the current-dev merge candidate (builder and native banks) at the merge turn, and link its receipts.
- #1008 stays open; this pull request relates to it and records which jobs remain over the bound.
- The closing keywords act only on the default branch; #922, #720, #723 and #838 need closing by hand after the merge.
- No merge without explicit maintainer authorization.

R976-2 FINISHED
