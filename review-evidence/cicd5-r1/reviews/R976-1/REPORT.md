[R976] NEGATIVE - exact head 916f68b03d6b61778763fdd88b1faaf11b50f226

# R976-1: external independent review of PR #1033 (issue #922, with #720, #723, #838 and #1008)

- Head `916f68b03d6b61778763fdd88b1faaf11b50f226`, tree `fc1aa489349e53c2b0dd86f9b2003d347fc3bbe6`.
- Source base `287bf06fd940cfafd5199f67ca925ea182d9aa63` (an ancestor of the head; 14 commits, 34 files).
- Round R976-1, cleared context, reconstructed from public state only.
- Verdict: **NEGATIVE**. One BLOCKER, two MAJOR and four MINOR findings are open.

## 1. What decided the verdict

A gate that already existed fails at this head, on the hosted run and in my clone, because of this change.
`python3 scripts/check_entity_shape.py --self-test` exits 1 at the head and 0 at the base.
It is the docs workflow's `Entity shape gate`, so the required `docs-check` context is red at the exact head.
The four steps this pull request adds come after it on the same worker, or on a worker the failure cancelled.
None of them has executed on a hosted runner.

The rest of the change does what it says where I could run it.
Every planted defect for #922, #720 and #838 fails by name, and the new self-tests can fail.
Three further defects are in the delta: F2 (the #723 gate), F3 and F4 (the extended walker).

## 2. Scope reconstructed from the issues

No issue carries a maintainer or manager comment that changes scope; #1008 carries three, none about the LiteX legs.

| Issue | Frozen acceptance | State at this head |
|---|---|---|
| #922 | `gen_mailbox.py --check` and `--crosscheck` in a hosted docs or rtl-fast job; a planted divergence caught on a test branch; recorded in the CI workflow page | Step present and correct; plants fail by name locally; **not executed hosted** (F1) |
| #720 | 1 both runner tests in a required job within budget; 2 hang cause found, each control bounded with a named failure; 3 a planted Makefile change fails a named check in CI | 2 met; 1 and 3 met locally, **not executed hosted** (F1) |
| #723 | 1 runtime flags from `ctrl_build.RV32_FLAGS`; 2 a check fails by name when a builder there compiles RV32 code with differing flags without a stated reason | 1 met by reading and by the author's link receipt; **2 met in part** (F2) |
| #838 | 1 `--check` rc 0, pins through the tool; 2 `exec` removed or censused with the reason it is safe; 3 a per-PR workflow runs the checker; 4 planted stale digest and missing file fail by name | 1 and 4 met locally; **2 in part** (F6); 3 present but **not executed hosted** (F1) |
| #1008 | referenced, not closed: the LiteX legs re-dealt | Figures match the hosted leg receipts; the policy page was not recomputed (F5) |

Two points are published here and not graded:

- **#922 names `docs/development/CI_WORKFLOWS.md`.** That file does not exist.
  The change records the gate in `docs/testing/CI_WORKFLOWS.md:212` and `:270`, the page the documentation index names.
- **#922 asks for the plant "on a test branch".** The evidence at this head is a local plant, the author's and mine.
  Whether that discharges the wording is a maintainer decision; the manager owns hosted acceptance.

## 3. Findings

### F1 - BLOCKER - Conformance, Tests

**`ci/image/command-table.json:2660-2661`, `:7829`, `:7834`, `:7839` - the refreshed command table fails the existing `Entity shape gate`, so `docs-check` is red at the head and no new step ran hosted.**

- Authority: AGENTS.md section 7 (required tests pass; the hosted required contexts), section 6 `Tests` (existing regressions remain green); CONTRIBUTING.md 2.1 (the seven required contexts).
- Evidence, hosted: run 46341735379, job `docs-gates-0` (141594748496), step 52 `Entity shape gate`: failure.
  `[FAIL] I every shape-header consumer resolves`, naming `ci/image/command-table.json` three times
  (`receipts/hosted-docs-gates-0-141594748496.log:3407`, `receipts/hosted-state-at-head.txt`).
  The job checked out the merge of the head into `287bf06f`, whose tree is the head's.
- Evidence, local: the same command exits 1 at the head, 1 failure of 239 checks
  (`receipts/local-check_entity_shape-head.log`), and 0 at the base, 239 of 239 (`receipts/gates/base-check_entity_shape.log`).
- Cause: commit `924bc845c1` added command forms that cite
  `../../../configs/generated/<shape>/gen/adp_shape_defaults.svh`. The base table holds no such string.
  The gate resolves the path from `ci/image/`, finds it outside the tracked tree, and finds no classification.
- The author's sweep, "35 of 35 gates", does not include this gate (`author/receipts/gates/summary`).
- Impact:
  - `docs-check`, a required context, is failure at the exact head.
  - Steps 53 to 58 of `docs-gates-0` were skipped: `CI command-table gate`, `Mailbox contract freshness gate`,
    `RV32 builder flag gate` and the scheduling controls. `Datapath leg runner tests` on `docs-gates-4` was skipped too.
  - The fail-fast watchers cancelled `rtl-fast`, `rtl-full` and `elaborate`, so this head has no hosted verdict from them.
- Required outcome: `scripts/check_entity_shape.py --self-test` exits 0 at the head, with the table's shape-header
  forms resolved or classified by the consumer inventory's own rule; and each new step executes and passes hosted.
- Verification: the gate's rc 0 locally; `docs-gates-0` and `docs-gates-4` green with the four steps `success`, not `skipped`.

### F2 - MAJOR - Conformance, Tests

**`sw/firmware/ctrl/test/check_rv32_flags.py:38`, `:68`; `sw/firmware/ctrl/test/ctrl_image_runtime.py:31-37` - the flag gate passes a builder that drops `-fno-stack-protector` from `RV32_FLAGS`, and nothing tests the new filter.**

- Authority: #723 acceptance 2, "a builder ... compiles RV32 code with flags that differ from `RV32_FLAGS` without a stated reason".
- The gate reads string literals that *start* with `-march=`, `-mabi=` or a stack-protector flag. It sees no derived list.
- Evidence (`receipts/probes/723-summary.txt`, `probe_723.sh`); each plant leaves the gate at rc 0:
  - `723-derived-drop`: a new builder takes `RV32_FLAGS` and filters `-fno-...` out. This is #723's own defect.
  - `723-filter-widened`: `code_generation()` changed to keep only `-m...` flags and `-Os`.
  - `723-other-flags`: a new builder adds `-mcmodel=medany`, `-mno-relax` and `-O3`.
- Control: the base `ctrl_image_runtime.py` is caught by name, rc 1 (`723-base-builder.log`).
- `code_generation()` is new behaviour with no self-checking test, and no hosted job builds the runtime
  (`tb/verilator/ctrl_service_budget/README.md:472`). The link is proven once, by the author's receipt.
- Impact: #723 can return through the fixed builder's own filter, or through a new builder, with every gate green.
- Required outcome: the check fails by name for a builder whose RV32 compile flags differ from `RV32_FLAGS`
  without a stated reason, the derived-drop case included; and a self-checking test holds what
  `code_generation(RV32_FLAGS)` keeps. Or the narrower reading is recorded as a public decision on #723.
- Verification: the three plants above each fail by name; the gate's self-test plants them.

### F3 - MAJOR - Robustness, Tests

**`scripts/ci_shell_builtins.py:34-49` - the new `unset 'NAME[key]'` shape skips the sensitive-name rule, and bash unsets the whole variable.**

- Authority: `docs/testing/CI_IMAGE.md` (the census is closed, and a sensitive name needs an exact, reviewed use);
  AGENTS.md section 6 `Robustness`.
- `unset_builtin` tests `operand in SENSITIVE` on the whole operand, so `PATH[0]` is not `PATH`.
  In bash, element 0 of a scalar is the scalar: `unset 'PATH[0]'` leaves `PATH` unset.
- Evidence (`receipts/probes/walker-probe.jsonl`, `probe_walker.py`, the harness's own `walk` and `run` on host bash 5.3):
  - `unset PATH`: refused, `uncensused shell unset`.
  - `unset 'PATH[0]'`: no refusal. The walker resolves the next command as the table's command.
    Real bash ran the working directory's file of that name instead. Harness outcome: `mismatch`.
  - `unset 'IFS[0]'` and `unset 'BASH_ENV[0]'`: accepted with no exact-use requirement.
- No fixture plants a sensitive element; `bash-unset-element` uses an ordinary associative array.
- Impact: a script can change command resolution with no table or census change, which the gate exists to force.
- Required outcome: an element of a sensitive name is refused, or held to the same exact use as the name; a refusing
  fixture, measured in the image, proves it.
- Verification: the probe's three element fixtures end `refused`; `ci_differential.py --check` binds the new fixture.

### F4 - MINOR - Robustness, Tests

**`scripts/ci_make_walk.py:920-921` - under `make -n`, a `+` line inside a definition used as a recipe runs, and the walker reads it as printed only.**

- The walker decides `runs` from the unexpanded recipe line. Make reads each expanded line's own prefix.
- Evidence: `probe-dry-run-canned-plus` in `receipts/probes/walker-probe.jsonl`. The walker inspected both lines and
  resolved none. Make ran `zz_probe forced`. Harness outcome: `mismatch` (host GNU Make 4.4.1).
- Both shapes are newly censused here (`make:recipe-lines`, `make:recipe.dry-run`); no fixture combines them.
- Impact is limited: the inventory classifies inspected commands too, so no tool request is lost.
  The differential's claim, that the walker resolves exactly what the tool runs, does not hold for this combination.
- Required outcome: the walker decides per expanded line, or refuses the combination; a fixture measures it in the image.
- Verification: the probe fixture ends `identical` or `refused`.

### F5 - MINOR - Docs, Conformance

**`docs/testing/CI_WORKFLOWS.md:3392-3398`, `:3408`, `:3426-3438`, `:3475`, `:3479`, `:3482-3484`, `:3540`; `scripts/ci_litex_legs.py:44-48` - the policy section was not recomputed for the re-deal, and the change contradicts the rule that section states.**

- Lines 3392-3398 still say `LARGEST` holds runs 41583428850, 41678609075 and 41705989293, with legs of 477, 448 and 794 s.
  At the head `LARGEST` holds runs 46138388613, 46139268537 and 46156985174, with legs of 500, 506 and 524 s.
- Line 3408 still measures `LEG_BUDGET` "against the 794 the fullest leg holds".
- Rows `elaborate-gates-2/3/4 (cold)` still read 1651, 1622 and 1968. The head's constants give 1674, 1680 and 1698.
  Line 3540 builds the workflow figure on 1968.
- Rows `docs-gates-0` (738) and `docs-gates-4` (879) hold none of the four new steps.
  The pull request's own estimate is about 820 and 1042.
- The stated rule (lines 3426-3438): the cited runs are frozen, "a smaller value replaces nothing", and the legs are
  re-derived "only when one no longer fits `LEG_BUDGET`". The change lowers six members
  (`test_soc_timing_cuts` 510 to 474, `test_gptp_tx_timestamp` 477 to 463, and four more) and re-deals legs that fitted.
  `ci_litex_legs.py:46-47` still says this page "states the rule a later hosted measurement follows".
- I checked the new figures against the leg receipts: each `SECONDS` entry is the member's largest of the three runs,
  and the deal gives 500, 506 and 524 (`author/receipts/1008/litex-member-seconds.txt`, `litex-artifacts/`).
- Impact: the authoritative page now misstates the code, and a reader cannot tell which rule governs the next re-key.
- Required outcome: the section, its table and the rule agree with the head; if the rule changes, the page says so with #1008.
- Verification: each cited line recomputed from `ci_litex_legs.py`; `ci_events.py --check` still passes.

### F6 - MINOR - Conformance, Docs

**`ci/image/command-table.json:20317-20321` (and `:20312-20316`) - the row that licenses `exec` does not say why it is safe.**

- Authority: #838 acceptance 2, "added to the census with the reason it is safe, by the census's own rule".
  `docs/testing/CI_IMAGE.md:204` states the rule: a script calling `exec` is refused "unless the table declares it, with its reason".
- The row for `sw/builder/endstation_builder.py` is unchanged but for its digest. Its reason reads
  "Validation and source inspection: invokes existing tools or local fixtures; installs nothing."
  The builder is not validation, and the row does not mention `exec`.
  `scripts/test_suite_cancellation.py`, declared for `__import__`, carries the same sentence.
- The real reason exists, and I confirmed it at `sw/builder/endstation_builder.py:5275-5321`: the statement is checked
  node by node and run with no builtins. It is written only in `CI_IMAGE.md:205-208`, which no gate binds to the row.
- Required outcome: each row licensing an executing builtin states that reason, written through the table's tool.
- Verification: the two rows read as the page does; `ci_tool_inventory.py --check` rc 0.

### F7 - MINOR - Robustness

**`scripts/run_sim_pool_tests.sh:30-37` - the gate driver ignores any argument.**

- Authority: owner rule of 2026-11-29 (pristine code and scripts): "Scripts check their arguments and fail loudly".
- The header says "Input: none". `scripts/run_sim_pool_tests.sh --help`, or a mistyped option, runs all 29 runs.
- Required outcome: an unexpected argument fails with a usage line and a non-zero status.
- Verification: `scripts/run_sim_pool_tests.sh x; echo $?` prints usage and a non-zero status without running a test.

### RESIDUE

None. I scanned the 911 added non-JSON lines for lane labels, review rounds, reviewer identities and issue-comment
identifiers, and the added JSON lines for host paths. I found none in source comments.
The one `/tmp/tmp.*` string in `differential-receipt.json` is a fixture's `mktemp` result inside the image, as at the base.

### Prior public findings

None exist on this pull request. It carries two review-start notices and no review. Nothing to resolve or retain.

## 4. What I ran, and what it showed

All runs were in disposable copies of the clone, never in the clone itself. Scripts are in the packet root.

| Check at the head | Result | Receipt |
|---|---|---|
| `check_entity_shape.py --self-test` | **rc 1** (rc 0 at the base) | `receipts/local-check_entity_shape-head.log`, `receipts/gates/base-check_entity_shape.log` |
| `gen_mailbox.py --check --crosscheck`, `--selftest` | rc 0, rc 0 | `receipts/gates/gen_mailbox_*.log` |
| `check_rv32_flags.py`, `--selftest` | rc 0, rc 0 | `receipts/gates/check_rv32_flags*.log` |
| `ci_command_table_pins.py --list`, `--selftest` | rc 0, rc 0 | `receipts/gates/ci_command_table_pins_*.log` |
| `ci_tool_inventory.py --check`, with the pinned shfmt | rc 0, 208 s | `receipts/gates/ci_tool_inventory_check.log` |
| `ci_differential.py --check` | rc 0, 236 fixtures, 196 shapes | `receipts/gates/ci_differential_check.log` |
| `ci_events.py --check`, `--selftest` | rc 0; rc 0, 6222 arms | `receipts/gates/ci_events_*.log` |
| `ci_gate_workflows.py --check`, its self-test | rc 0, rc 0 | `receipts/gates/ci_gate_workflows_*.log` |
| `scripts/run_sim_pool_tests.sh` | rc 0, 36 s, 17 arms and 28 controls | `receipts/gates/run_sim_pool_tests.log` |
| `memory_map.gen.py --check` | rc 0 | `receipts/gates/memory_map_check.log` |
| `gen_register_reference.py --check` | **NOT RUN**: the `wavedrom` package is absent here | `receipts/gates/gen_register_reference_check.log` |

Planted defects (`probe_922.sh`, `probe_720.sh`, `probe_723.sh`, `probe_838.sh`, `probe_selftests.sh`):

| Plant | Result |
|---|---|
| #922 hand edit of `MAILBOX_CONTRACT.md` | fails by name, rc 1 |
| #922 hand edit of a generated FR_NFR 3.4.1 margin cell | fails by name, rc 1 |
| #922 `mailbox.yaml` changed, nothing regenerated | fails by name, rc 1 |
| #922 step removed from the generated workflow | `ci_events.py --check` and `ci_gate_workflows.py --check` rc 1 |
| #922 `--crosscheck` dropped from template and workflow | `ci_events.py --check` rc 1, naming the step |
| #720 one leg dropped from `ORDINARY_CASES` | the Makefile arm fails by name; the driver rc 1 |
| #720 two legs swapped | the Makefile arm fails by name |
| #720 `CLOCK_RECIPE` fix reverted | `make-copy-normal-drain` fails by name at once, with the runner's stderr |
| #720 that, with the runner-exit wait removed too | hangs; through the driver, 14 controls `NO VERDICT within 5 s`, rc 1 |
| #720 both bounds set to 1 s | `test_sim_pool.py: NO VERDICT within 1 s`, rc 1 |
| #723 the base builder | `UNSTATED: ctrl_image_runtime.py:36`, rc 1 |
| #838 stale digest, hand-edited digest | `--list` names it, rc 1; `--check` `REFUSED: changed declared script`, rc 2 |
| #838 declared script deleted | `--list` `MISSING`, rc 1; `--check` `REFUSED: unresolved script`, rc 2 |
| Six mutations of the two new self-tests | each killed, rc 1 |

Other checks:

- The committed table equals its serializer's output byte for byte. 75 rows differ from the base in digest only;
  40 rows are new and one is dropped. `tool-inventory.json` keeps its 46 tool rows, none added or removed.
- The runtime's flag list at the head is the base's list plus `-fno-stack-protector`, nothing lost
  (`receipts/probes/723-derived-flags.log`).
- `AX_GPTP_HZ` is 50000000 with either `CLOCK_RECIPE` spelling (`receipts/probes/720-ax-gptp-hz-base-vs-head.txt`).
- Hosted steps 13 to 51 of `docs-gates-0` passed before the failure: wording, em-dash, style, idiom, hygiene,
  inventory, contents and the ratchets. I did not repeat them.

## 5. Lens ledger (reviewer-owned)

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | UNCLEAN (F1, F2, F5, F6) | the five issues; `.github/ci-templates/docs.yml:504-542`; `.github/workflows/docs.yml:436-454`, `:1073-1075`; `ci/image/command-table.json`; `scripts/ci_litex_legs.py:29-48`; hosted run 46341735379 | R976-1 | `916f68b03d6b61778763fdd88b1faaf11b50f226` |
| RTL | CLEAN | no file under `hdl/` and no gitlink in the diff; `tb/verilator/milan_dp/Makefile:631` (clock value unchanged, receipt above); `sw/firmware/ctrl/test/ctrl_image_runtime.py:23-37`, `:58` (code generation equals the base's plus one flag) | R976-1 | `916f68b03d6b61778763fdd88b1faaf11b50f226` |
| Robustness | UNCLEAN (F3, F4, F7) | `scripts/ci_shell_builtins.py`; `scripts/ci_make_walk.py:222-245`, `:523-545`, `:725-735`, `:915-928`; `scripts/ci_syntax.py:122-127`; `scripts/ci_command_table.py:71-74`, `:488-501`; `scripts/run_sim_pool_tests.sh`; `tb/verilator/milan_dp/test_sim_pool.py:294-328` | R976-1 | `916f68b03d6b61778763fdd88b1faaf11b50f226` |
| Tests | UNCLEAN (F1, F2, F3, F4) | `tb/verilator/milan_dp/test_sim_pool.py`, `test_sim_pool_backpressure.py`; `sw/firmware/ctrl/test/check_rv32_flags.py`; `scripts/ci_command_table_pins.py`; `scripts/ci_differential_fixtures.py:57-62`, `:216-224`, `:251-276`; `scripts/ci_events.py:1189-1211`; every plant above | R976-1 | `916f68b03d6b61778763fdd88b1faaf11b50f226` |
| Docs | UNCLEAN (F5, F6) | `docs/testing/CI_WORKFLOWS.md:196-220`, `:270`, `:1851-1876`, `:3370-3545`; `docs/testing/CI_IMAGE.md:201-237`, `:258-262`; `docs/DOCUMENTATION_AUDIT.md:336`, `:447`; `tb/verilator/milan_dp/README.md:58-82`; `tb/verilator/ctrl_service_budget/README.md:474`, `:1015`; `sw/firmware/ctrl/srp/README.md:585-591`; each new script's header | R976-1 | `916f68b03d6b61778763fdd88b1faaf11b50f226` |

No lens is covered clean except RTL. The verdict is NEGATIVE.

## 6. Limits

- **No hosted job proves the change.** At this head `docs-check`, `elaborate`, `verilator-suites` and
  `yosys-portability` are failure, and `rtl-fast` is cancelled. `full-ci-gate`, `wire-accountability`,
  `docs-check-no-git` and `bdd-conformance` executed and passed. Every other job was cancelled before a verdict.
- **No manager source bank ran at this head**, and I claim none. Source-head execution is the author's receipts and mine.
- **I did not build the runtime or link an image.** The picolibc and compiler-rt packages are absent here.
  #723 acceptance 1 rests on reading the flag list and on the author's link and object-identity receipts.
- **The walker probes ran on host tools** (bash 5.3, GNU Make 4.4.1), not in the CI image (bash 5.2.21, Make 4.3).
  They are reviewer probes, not image measurements. The author's image run is the only image evidence, and I did not repeat it.
- **I sampled the table's growth.** I read all 40 new script rows and their reasons. I did not review each of the
  219 new command forms; `ci_tool_inventory.py --check` passing at the head is my evidence for them.
- **The firmware boundary gate has no verdict at this head.** `ctrl_boundary.py` judges the `OUTSIDE` table, which
  this change edits. It runs in `rtl-fast`, which was cancelled, and I did not run it: it builds every firmware leg.
  I checked only that all 64 `OUTSIDE` entries name files that exist, that `check_rv32_flags.py` is listed and that
  no entry names the retired `runtime_ssp.py` (`receipts/probes/723-outside-table-files.txt`).
- **Not run:** the full parent, processor, gPTP, Yosys and builder banks; `act`; any hardware.
  Physical calibration NOT RUN; field skips are not hardware proof.
- **Housekeeping, stated plainly.** My first two runs wrote bytecode caches into the review clone; they were ignored
  files, and I removed them. My timed-out probe controls left 18 temporary directories under `/tmp`; I removed them by
  name prefix, owner and creation time. `receipts/verify-restore.txt` shows the clone at the exact head afterwards:
  commit, tree, index, 2000 tracked files by bytes and mode, and five initialised gitlinks.

## 7. Observations outside this change

- `ci/image/image.lock.json` records recipe digest `712f7b38...`. The base tree computes `efbd3b40...` and the head
  `b03efd32...`. The lock was stale before this change, which moves it further; no workflow runs `--check-lock`.
  The author's handoff says the same. This wants its own issue.
- `tb/verilator/milan_dp/README.md:480` still says the default "retains its fifteen legs"; the recipe holds nineteen.
  The line predates this change.

## 8. Pending manager duties

- Hosted and `act` acceptance at the corrected head, with each new step executed, not skipped.
- The #922 plant "on a test branch", if the maintainer reads the wording as a hosted run.
- The current-dev merge candidate and its builder and native banks at the merge turn.
- **The issues will not close by keyword.** The pull request targets `dev-soft-core`, and GitHub reports no closing
  reference for it. #922, #720, #723 and #838 need closing by hand, after the flip the issue and the body both require.
- The pull request closes four issues in one lane; AGENTS.md section 5 names one issue per pull request.
- A re-review of the corrected head by a round that did not find these defects.
- Residue checklist: nothing from this round.

R976-1 FINISHED
