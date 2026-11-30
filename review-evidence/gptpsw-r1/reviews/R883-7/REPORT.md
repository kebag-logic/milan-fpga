[R883] NEGATIVE - exact head 40ef67f61eb3ba5953a274981d2ad09f21dc3e4f

# R883-7: internal delta re-review of PR #966 (issue #884), the merge of 287bf06f and THE ADMISSION

- **Head:** `40ef67f61eb3ba5953a274981d2ad09f21dc3e4f`, tree `d745015075a753b2dd88e327348e3ddc8bd008bb`.
- **Delta:** the last reviewed head is `e05f800a` (R883-6 POSITIVE). The delta is seven commits:
  - `511018f5`: merge of `dev-soft-core-optimisation` `287bf06f`;
  - `d2df1a3f`: the relearn and the ledger;
  - `bfde88dd`, `e9e34621`, `336ed581`: the fixes;
  - `4a8b2004`: test only;
  - `40ef67f6`: documentation only.
- **The PR's own change on the merge:** `git diff 511018f5 40ef67f6` changes 16 files.
- **Bases:** the source base is `287bf06fd940cfafd5199f67ca925ea182d9aa63`; live dev is `c4c59cfd`.

## Summary

The levers do what the rulings asked, and the ruled measurements reproduce exactly from the published per-pass data:

- 2 passes over THE SHARE at 8x8/1if (2.111 and 2.062 ms);
- 16 passes over THE SHARE at 8x8/2if, the same 16 in the plain image and at `287bf06f`;
- the gPTP record at 9.555 ms (8x8/1if) and 11.581 ms (8x8/2if);
- the Pdelay turnaround at 0.244 and 0.398 ms;
- the held rows at most +0.355 ms above plain.

The contingency of the 2026-11-29 17:07 ruling is taken honestly in `GPTP_SOFTWARE.md`. That page documents software gPTP for two harts only, reports its one-hart points without holding them, and moves no plain ledger. The merge keeps both sides' behaviour in every conflicted file, and the submodule pins equal the base's. The plain loop is token-identical to the pre-admission loop.

The verdict is nevertheless **NEGATIVE**, for one MAJOR and five MINOR findings:

- **F1 (MAJOR).** The repository's Python idiom gate fails at this exact head.
  - The merge pushed seven modules past the gate's 1,000-line rule, and the delta's `ctrl_mutants.py` adds an eighth and a 121-column line.
  - The hosted `docs-gates-0` failed on that step, and fail-fast then cancelled every exhaustive context. So no hosted `verilator-suites`, `yosys-portability`, firmware or elaboration job executed at this head.
- **F2.** The claim that no record calls the runtime's variable shifts is false. The slave's servo still calls `__ashrdi3` once for every Sync/Follow_Up pair. Two linking statements are also stale after `bfde88dd`.
- **F3.** Two behaviours of THE ADMISSION that the contract states have no assertion. Two of my planted defects survive every test.
- **F4.** THE ADMISSION's interface contract is incomplete or untrue in three places, and the code has readability gaps under the owner's pristine rule.
- **F5.** The top half of the live PR body still states superseded figures as current, including a pass count of zero over the share and held rows within the ledger.
- **F6.** The three rulings of 2026-11-29 are cited as "#884's ruling", but none of them is on #884.

## Method and context

**Context, read in order:**

1. `AGENTS.md`, `CONTRIBUTING.md` (by section), `docs/README.md`.
2. Issue #884: its body and all 11 comments, including the rulings of 11-21, 11-22 (two) and 11-23.
3. The author packet `review-evidence/gptpsw-r1/author-r9` at `058f4b23`: `HANDOFF.md`, `PR-BODY-delta.md`, `REPORT.md`, `RULING-0858.md`, `RULING-1248.md`, `RULING-1707.md` and `receipts/INDEX.md`.
4. The linked interfaces: `ctrl_loop.h`, `gptp_mbx.h`, `GPTP_SOFTWARE.md`, `SPLIT_CONTROL_MEMORY.md`.
5. The delta and its history.

I read prior public findings only after this pass.

**Packet integrity:**

- All 435 `author-r9` files match the `published_sha256` of the packet's `MANIFEST.json`. No file is unlisted and no entry is missing.
- 14 rows of `receipts/INDEX.md` do not match the published bytes. Each of the 14 matches its `original_sha256` instead: these are the redacted copies the archive commit names (`receipts/author_r9_manifest_verify.txt`).
- The packet carries no cryptographic signature. This check proves commit-addressed integrity only.

**My own probes:**

- An independent recomputation of the full legs from `passes.share.over_passes`, not from the author's summary script.
- The gPTP objects compiled with the split hart's flags and the pinned RV32 compiler (GCC 14.3.0), at `d2df1a3f` and at the head.
- The plain loop preprocessed at `d2df1a3f` and at the head.
- The gate's own port, portable and gptp arms at the head, and four planted defects of my own.
- The docs and idiom gates, including the `docs-gates-0` steps the hosted failure skipped.
- An attribution of the idiom failure, commit by commit.

## The checks the brief names

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | Merge `511018f5`: conflicts keep both sides; base pins unchanged | **Holds for behaviour; fails the idiom gate (F1).** 17 files conflicted. I compared each resolution against a recomputed `git merge-tree` of `e05f800a` and `287bf06f`. `build.py`, `scenario.py`, `selftest.py`, `sim_split.cpp`, `tb_split_top.sv`, `ctrl_configs.py`, `suite_shards.py` and `sw/firmware/ctrl/README.md` are unions that keep both sides. The hot list and linker script were taken from the base, then relearned. The ledger was re-measured. The merge commit also edits `rtl.yml`, `CI_WORKFLOWS.md`, `RUNNING_TESTS.md` and `TESTING.md` for a 28th worker, which the PR body states. All six gitlinks at the head equal `287bf06f`'s. **But** seven modules that each side held at 1,000 lines or fewer exceed 1,000 lines merged. | `git merge-tree` against the merge; `receipts/py_idiom_attribution.txt`; `git ls-tree` of the pins |
| 2 | `d2df1a3f`: relearn by the recorded procedure; 8x8/1if fixture at 59.0 | **Holds**, apart from the stale statements in F2. The four trace hashes in the list's header equal the receipt's `traces.sha256`. The learn report shows 325 learned and 7 dropped, 318 listed with 24 of them gPTP's, and `ctrl_hot --check` and `--self-test` pass. The fixture's `declaring-outputs` arm plans 139,312 B, 48 B past the 139,264 B that 58.5 holds. RULING-1248 approves 59.0 as S14 debt. `ctrl_memory.py`, `ctrl_memory_ledger.py`, `test_ctrl_memory.py` and both design pages agree. | `relearn/*`, `memory/fixture-sizes-merge.txt`, `memory/plat_ledger-*.log` |
| 3 | The levers | **The code is correct; the claims are not all true (F2, F3, F4).** `udiv64` (`gptp.c:56-71`) is the same restoring division, MSB first. The new test holds it to the host divide over 2,010 dividends and 44 addend cases. My one-short-loop plant fails 4 tests. The admission is correct as coded. `336ed581` only reorders two break-only checks, so no shipped configuration changes behaviour. L29b's five plants are caught (author receipt). My `boundary` plant is caught, but `open-ignored` and `due-one` survive (F3). The slave path still calls `__ashrdi3` (F2). | `receipts/runtime_shift_probe.txt`, `receipts/admission_plants.txt`, `receipts/arms_at_head.txt` |
| 4 | Plain images unchanged since `d2df1a3f` (28 ELFs); no plain ledger moved | **Holds.** The plain `ctrl_loop.c` preprocesses to the same token stream at `d2df1a3f` and at the head. Its sha256 with whitespace removed is `2a02902a…` at both. Every other changed firmware line is gPTP-only or under `CTRL_LOOP_ADMISSION`. The author's 28-ELF identity receipt agrees. No plain entry moves after `d2df1a3f`. | `receipts/plain_preprocess_identity.txt`; author `levers/plain-identity.txt` |
| 5 | Ruled bounds (RULING-1707) | **Holds as reported.** `ctrl_loop.c:246` still asserts THE SHARE at 2000 us. The held rows are at most +0.35484 ms above plain, against the 0.75 ms cap. At 8x8/1if the record is 9.55517 ms and the turnaround 0.24406 ms, both within 10 ms. At 8x8/2if the record is 11.58121 ms, under the 12 ms starvation check. | `receipts/recompute_full_legs.txt` |
| 6 | Contingency taken honestly; no one-hart qualification claimed | **The design page holds. The PR body's top half does not (F5).** The recomputation reproduces all of these: the two SRP passes over the share at 8x8/1if, with 75 adapter cycles each and 0 port cycles; the plain 1.921 / 1.845 ms; the 2if 16 against 16 against 16; the 170-cycle maximum; and the held-row table. `GPTP_SOFTWARE.md:202-210` and `:295`, `:300` state "two harts only", reported and not qualified. | `receipts/recompute_full_legs.txt`, `receipts/gptp_work_in_worst_pass.txt` |
| 7 | Pristine rule; docs gates | **Docs gates pass. The idiom gate fails (F1) and pristine gaps remain (F4).** These pass at the head: `check_doc_style.py`, `docs_check.py`, `check_doc_paths.py`, `docs_inventory.py --check`, `check_archive.py`, the memory map, `ci_gate_workflows.py --check`, `check_sweep_shape.py --self-test`, `suite_shards.py --selftest`, and the C/C++, shell and SV idiom gates. `check_py_idiom.py` fails (rc 1), while its `--selftest` passes 54 of 54. | `receipts/docgate-*.log`, `receipts/idiom_*_head.log`, `receipts/py_idiom_head*.log`, `receipts/skipped_gate_*.log` |

## Findings

### R883-7-F1 | MAJOR | Tests | `scripts/check_py_idiom.py:148`, `scripts/py_idiom.budget:8,15`; `sw/firmware/ctrl/test/ctrl_mutants.py:244`; merge `511018f5` | The Python idiom gate fails at the exact head, and its hosted failure cancelled every exhaustive context

**Requirement and evidence.**

- The gate counts each module over `LONG_MODULE_LINES = 1000` and each line over 120 columns. Their ratchets are 10 and 0. The gate's own rule is "New Python complies immediately" (CODE_QUALITY Rule 12).
- At the head it reports 18 long modules and 1 over-long line, rc 1. Its self-test passes 54 of 54.
- `e05f800a`, `287bf06f` and live dev `c4c59cfd` are each at 10 and 0. Hosted `docs-gates-0` passed at `e05f800a` and at `c4c59cfd`.
- At `511018f5` the count is 17. The merge sums both sides' additions in seven files:

  | File | `e05f800a` | `287bf06f` | Head |
  |---|---:|---:|---:|
  | `scripts/suite_shards.py` | 1000 | 1000 | 1006 |
  | `sw/litex/test_ctrl_memory.py` | 1000 | 1000 | 1001 |
  | `tb/verilator/ctrl_service_budget/build.py` | 988 | 989 | 1012 |
  | `tb/verilator/ctrl_service_budget/grade.py` | 1000 | 1000 | 1005 |
  | `tb/verilator/ctrl_service_budget/run.py` | 998 | 1000 | 1001 |
  | `tb/verilator/ctrl_service_budget/scenario.py` | 1000 | 1000 | 1001 |
  | `tb/verilator/ctrl_service_budget/selftest.py` | 999 | 1000 | 1005 |

- `e9e34621` adds the eighth: `ctrl_mutants.py` is 1,004 lines, and its line 244, the `admission-not-last` mutant, is 121 columns.
- Hosted run `46331273088`, job `docs-gates-0`, failed at the step "Python idiom gate" with the same two lines. Steps 44 to 55 were skipped.
- Fail-fast then cancelled 62 contexts. Among them are every Verilator and Yosys shard, `docs-gates-1` to `-4`, `elaborate-gates-0` to `-4` and every firmware job. The aggregators `verilator-suites`, `yosys-portability`, `elaborate` and `docs-check` failed on "dependent job failed, cancelled or skipped".
- The author's gate tables list the docs gates (inventory, paths, style, em-dash, docs_check) but not the idiom gates.

**Impact.**

- A required gate is red at the merge candidate's source head.
- Because of the cancellations there is no hosted exhaustive evidence at all at this head: AGENTS.md section 7 requires `rtl-fast`, and exact-head `verilator-suites` and `yosys-portability`.
- The eight modules are also the cognitive-load defect the owner's pristine rule names.

**Required outcome.**

- `python3 scripts/check_py_idiom.py` returns rc 0 at the next head: long modules at 10 or fewer, over-long lines at 0.
- Get there by splitting or tightening the eight modules and wrapping `ctrl_mutants.py:244`, or by a recorded owner or manager ruling that moves the ratchet, which the gate's rule does not allow by default.
- No test, assertion or mutant may be weakened to get there.

**Verification.**

- `check_py_idiom.py` and `--selftest` rc 0.
- Hosted `docs-gates-0` green at the new head, and the exhaustive contexts executed rather than cancelled.
- For any split of the harness modules, the harness self-test, `load_grade --check` and `egress_ledger --selftest` still pass.
- For any split of `suite_shards.py`, `suite_shards.py --selftest` and `ci_gate_workflows.py --check` still pass.

### R883-7-F2 | MINOR | Conformance, Docs | `docs/design/GPTP_SOFTWARE.md:236`; commit `bfde88dd`; `sw/firmware/ctrl/gptp/gptp.c:556`, `:635`; `sw/firmware/ctrl/plat/ctrl_split_hot.txt:38-39`; `docs/design/SPLIT_CONTROL_MEMORY.md:1201` | "No record calls the runtime's variable shifts" is false, and the linking statements are stale after `bfde88dd`

**Requirement and evidence.**

- Check 3 of the brief and `GPTP_SOFTWARE.md:236` say: "shifts by one bit at a time, so no record calls the runtime's variable shifts (`__lshrdi3`, `__ashldi3`)". The commit subject says the same.
- I compiled `gptp.c` and `gptp_mbx.c` with `ctrl_build.SPLIT_RV32_FLAGS` plus the split layout's section flags and `-DCTRL_IMAGE_GPTP`, using the pinned RV32 compiler:

  | Commit | `udiv64` calls | `slave_try_pair` calls | `gptp_mbx.o` calls |
  |---|---|---|---|
  | `d2df1a3f` | `__lshrdi3`, `__ashldi3` | `__ashrdi3` | nothing |
  | Head | nothing | `__ashrdi3` | nothing |

- The remaining call is `servo_pair`'s `ticks >>= -log_sync;` (`gptp.c:556`): a signed 64-bit shift by a variable count. `servo_pair` is inlined into `slave_try_pair`, which runs once per consumed Sync/Follow_Up pair (`gptp.c:635`).
- The PR body's own wording ("no record calls the runtime's `__lshrdi3` or `__ashldi3`") is accurate. The design page's generalisation is not.
- After `bfde88dd`, no image links `__lshrdi3` or `__ashldi3`. The author's handoff states this ("Lever 2 is moot"), and the probe agrees. Yet two places still describe them as linked:
  - `ctrl_split_hot.txt:38-39` says of both "only the images built with gPTP link it";
  - `SPLIT_CONTROL_MEMORY.md:1201` says "which only the gPTP images link".
- `SPLIT_CONTROL_MEMORY.md:1201` also says the list "is learned again at the head it ships with". It was learned at `d2df1a3f`. `gptp.c`, and the gPTP images' `ctrl_loop.c`, changed after that. RULING-1248 forbids any plain-image change from the fixes, so no relearn followed. The page does not say so.

**Impact.**

- None on the measurements: the full legs at `336ed581` include the call. It is one runtime call per servo update, placed outside the hot list, since no traced window ran the slave path.
- The claims about generated code and the hot list's provenance are untrue at the head. A reader would trust that the gPTP images link no runtime shifts, and that the list was learned on the firmware it serves.

**Required outcome.**

- Word `GPTP_SOFTWARE.md:236` to name the two calls the divide no longer makes, and state the one the servo still makes. Or remove the variable shift in `servo_pair` with a measured equivalence, as `bfde88dd` did for the divide.
- Make the two drop lines and `SPLIT_CONTROL_MEMORY.md:1201` true at the head:
  - the two runtime members were dropped at the learn on `d2df1a3f`, and no image links them since `bfde88dd`;
  - the list was learned at `d2df1a3f`, and the fix commits run on that layout without a relearn, by RULING-1248's plain-identity condition.

**Verification.** Rerun `scripts/runtime_shift_probe.py` from this packet. The page must agree with its output. `ctrl_hot.py --check` must still pass, with the 318 entries and trace hashes unchanged.

### R883-7-F3 | MINOR | Tests | `sw/firmware/ctrl/test/test_port_loop.cpp:1954-2018` (L29), `:2024-2103` (L29b); `sw/firmware/ctrl/loop/ctrl_loop.c:351-352`, `:378-388` | Two stated behaviours of THE ADMISSION have no assertion, and planted defects in them survive

**Requirement and evidence.**

- `ctrl_loop.h:610-616` and `GPTP_SOFTWARE.md:232` state two rules:
  - the stated channel is served "once every other tier-1 channel's take is done", which the code gates on `open`, tier 1's first channel having left no record (`ctrl_loop.c:351`, `:378`);
  - it is served "its due (THE TICK)" (`ctrl_loop.c:352`, `:384`).
- AGENTS.md section 6 (Tests) requires that each new test can fail for the defect it claims to detect.
- Unplanted, at the head, the gate's own arms pass: port 55 of 55, portable 53 of 53, gptp 64 of 64 (`receipts/arms_at_head.txt`).
- I planted defects in copies of the tree (`receipts/admission_plants.txt`):

  | Plant | What it changes | Result |
  |---|---|---|
  | `open-ignored` | `if (open)` becomes `if (open \|\| true)`: the stated channel is served while tier 1's first channel still holds records | **survives**, port arm rc 0, 55 of 55 |
  | `due-one` | `service_rx(l, ch, due, …)` becomes `service_rx(l, ch, 1u, …)`: one record a pass in place of the due | **survives**, rc 0, 55 of 55 |
  | `boundary` | `< 0` becomes `<= 0` | caught, by L29's "a record whose cost the remaining share holds starts" |
  | `udiv-short` | the divide runs one iteration short | caught, by 4 gptp tests |

- L29 uses one record per channel and never gives tier 1's first channel a backlog, so neither surviving rule can fail there.

**Impact.**

- A regression that lets gPTP records cut ahead of AECP's backlog passes every unit test. The ordering is part of why the first channel's 1,300 us drain is bounded.
- So does a regression that throttles gPTP to one record a pass. The Pdelay and Sync records would then queue across passes.
- Only the CPU budget harness's full legs would show either, and only as moved figures.

**Required outcome.** One assertion for each rule, each with a planted defect in `ctrl_mutants.py` that fails it by name:

- a pass whose first channel leaves records takes no stated-channel record;
- a pass with room takes the stated channel's due, and no more.

**Verification.** The two plants above fail the new assertions by name. The firmware gate's shard self-test counts the two new mutants as caught. The port arm stays green unplanted.

### R883-7-F4 | MINOR | RTL, Robustness, Docs | `sw/firmware/ctrl/loop/ctrl_loop.h:610-616`; `ctrl_loop.c:35-42`, `:218-227`, `:361-365`, `:375-389`; `sw/firmware/ctrl/gptp/gptp_mbx.h:51-55` | THE ADMISSION's contract is incomplete, and its code carries unexplained mechanics (owner's pristine rule)

**Requirement and evidence.** AGENTS.md section 6 (RTL: existing interface contracts remain valid; Robustness: invalid configuration and timeout paths) and the owner's pristine rule (no cognitive load, full why-comments) apply. Six gaps:

- **(a) The contract is untrue for two channels.** The header says a channel with a stated cost "is then tier 1's last channel, out of the rotation". That is false when the stated channel is tier 1's first channel or THE DRAIN's.
  - Such a channel is served by its own tier, with the admission applied inside `service_rx` (`ctrl_loop.c:218-227`).
  - It is excluded from tier 1's last (`:382-383`).
  - Only L29b's comment (`test_port_loop.cpp:2019-2022`) says so.
- **(b) The wait has no bound.** A record waits "for a later pass", with no aging. RULING-1707 says "No aging bound". Under sustained load the wait is bounded only by what was measured: 11.581 ms at 8x8/2if. Neither `ctrl_loop.h`, `gptp_mbx.h` nor `GPTP_SOFTWARE.md:229-236` says so.
- **(c) An impossible cost is accepted silently.** `ctrl_loop_set_rx_cost` accepts any cost. While a clock is bound, a cost the pass can never leave free, for instance THE SHARE or more, is never admitted, so the channel starves. There is no refusal, no static assertion and no sentence about it.
- **(d) A conditional splits a boolean expression.** The `#ifdef` inside the rotation's condition (`ctrl_loop.c:361-365`) leaves a dangling `) {` line.
- **(e) Two mechanics have no why-comment:**
  - the save and restore of `l->rx_cap` around tier 1's last (`:379-387`), which exists so that `service_rx` takes the due after the rotation zeroed the cap;
  - the clock reuse at `:222` (`now = k >= l->rx_cap ? now : l->clock(...)`).
- **(f) A measurement is called a bound.** `gptp_mbx.h:51-55` calls 400 us "an upper bound of one record's service ... the most any one record can take". It is one measurement at `d2df1a3f`, the heaviest pass's gPTP work, rounded up. At the head the gPTP work in any group's worst pass is at most 20,587 cycles (`receipts/gptp_work_in_worst_pass.txt`), so it holds as measured, not as proven.

**Impact.** A maintainer reading the header would mis-predict the behaviour of a stated first or drain channel. They would not know the wait is unbounded by construction. They could configure a cost that silently disables a channel. The three mechanics need the test file to understand.

**Required outcome.**

- The header states (a) to (c), with the ruling for (b).
- A cost that can never be admitted is refused or asserted against, or the contract says why it is accepted.
- The condition reads without a split conditional, for instance through a helper that is constant false in plain builds.
- (e) carries why-comments.
- `GPTP_MBX_RECORD_US` is worded as the measured figure it is.

**Verification.**

- The header reads true against L29 and L29b.
- The port and portable arms stay green.
- `plain_preprocess_identity.py` still shows the plain loop token-identical, or the 28-ELF identity is re-proven.
- If (c) is guarded, a plant that removes the guard is caught.

### R883-7-F5 | MINOR | Docs, Conformance | live PR #966 body, the sections above "Round 5", "Behavior and integration" to "Owed before onward integration or qualification" | The PR body states superseded figures as current, including one-hart share compliance

**Requirement and evidence.**

- Check 6 says no PR text may claim a one-hart qualification. AGENTS.md section 6 (Docs) requires enough evidence for a cold reviewer.
- The body's first half is unchanged from the pre-merge head and still says, among others:
  - "At `631dc544`, with the executable sources and layout of final head `165476c7`";
  - "Work passes over the share | 0/5,139 | 0/5,217";
  - "All seven held 8x8/1if rows pass their unchanged ledger";
  - "the gPTP fixtures use 59/64 RAMB36 and the platform 8x8/1if image 62 RAMB36, 152,072 B ROM ... `ctrl_plat` 20,160 B";
  - "No CPU bound or allocated memory-tile limit changed";
  - "Its 286 sections include 15 gPTP sections", relearned "using the optimisation line's three recorded windows";
  - the routed image at `a6323318` presented as "The routed 8x8/1if software-gPTP image".
- At the head:
  - two passes are over the share at 8x8/1if;
  - five gPTP held rows are past the plain ledger;
  - the entries are 62.0 and 66.5 and the platform image 64.5 (160,544 B, `ctrl_plat` 20,480 B);
  - `8x8-one-interface` moved 58.5 to 59.0 and `platform-8x8-two-interfaces` 65.0 to 65.5;
  - the list holds 318 entries, 24 of them gPTP's, learned by four windows;
  - the routes are at `336ed581`.
- The appended "Round 5" section is correct, but nothing marks the first half as superseded.

**Impact.** The PR body becomes the merge's description. Its first table and sentences tell a reader that the one-hart gPTP image keeps THE SHARE and its held rows, and that no limit moved. Option (iii) exists to say the opposite.

**Required outcome.**

- Either mark every pre-merge section as the record of its own head, superseded by "Round 5", or rewrite the top half to the head's state.
- Remove or correct "final head `165476c7`" and "No CPU bound or allocated memory-tile limit changed".

**Verification.** Read the body against `GPTP_SOFTWARE.md:196-257` and `SPLIT_CONTROL_MEMORY.md:135-177`. No figure may be presented as current unless it is the head's.

### R883-7-F6 | MINOR | Docs, Conformance | `docs/design/GPTP_SOFTWARE.md:202`; `docs/design/SPLIT_CONTROL_MEMORY.md:176`; `sw/litex/ctrl_memory.py:322`, `:433`; `sw/litex/ctrl_memory_ledger.py:17`; `ctrl_loop.h:610`; `gptp.c:55`; `test_gptp.cpp:274`; `test_port_loop.cpp:1950` | The rulings of 2026-11-29 are cited as #884's, but #884 does not carry them

**Requirement and evidence.**

- AGENTS.md section 2: "A future cold reviewer must be able to reconstruct the task from GitHub and the repository alone."
- Issue #884 has 11 comments, the last at 2026-11-23T05:14:56Z.
- The rulings of 2026-11-29 (08:58, 12:48, 17:07) exist only as `RULING-0858.md`, `RULING-1248.md` and `RULING-1707.md` in the evidence tree at `058f4b23`.
- Those rulings set the authority for this PR's acceptance:
  - the restated identity condition;
  - the 65.5 and 59.0 moves;
  - THE ADMISSION and its order;
  - the 0.75 ms cap;
  - the 12 ms check;
  - the option (iii) contingency.
- The design pages link "#884's ruling of 2026-11-29" to the issue with no comment anchor. The earlier rulings' citations carry anchors.

**Impact.** A reader who follows the citation finds no ruling. The acceptance basis of the delta cannot be reconstructed from the issue.

**Required outcome.**

- The three rulings are published on #884 in public-safe wording.
- The two design pages anchor their citations to those comments, as the 11-21 and 11-22 citations do.
- Source comments keep the form "#884's ruling of 2026-11-29, item N", with no comment identifiers, per the owner's comment rule.

**Verification.** Each cited ruling and item resolves to a comment on #884 that carries it. `check_doc_paths.py` and `docs_check.py` stay at 0 findings.

## Residue (wording only; carried to the manager's residue checklist)

### R883-7-R1 | RESIDUE | Docs | `docs/design/GPTP_SOFTWARE.md:203`

- At 8x8/2if, the passes over the share are the base's, as `:210` says. The reason that point needs two harts is the record past 10 ms.
- **Exact fix:** replace "misses THE SHARE at both points measured, so" with "misses THE SHARE at 8x8/1if and, at 8x8/2if, serves its last gptp record past 10 ms, so".

### R883-7-R2 | RESIDUE | Docs | `docs/design/GPTP_SOFTWARE.md:210`

- The count and the groups are the base's. The gPTP image's passes are longer.
- **Exact fix:** replace ": they are the base's." with ": their number and groups are the base's, and the gPTP image's are up to 0.70 ms longer (4.370 against 3.671 ms)."

## Suggestions (optional)

- **R883-7-S1 | Tests.** Hold the five L29b plants and the divide's short-loop plant in the gate's tables (`ctrl_mutants.py`, `gptp_mutants.py`), not only in a one-off receipt. Today `GPTP_SOFTWARE.md:273` counts 41 gptp mutants, and the divide's test has no tabled kill.
- **R883-7-S2 | Docs, Conformance.** The delta cites the 10 ms turnaround as IEEE 802.1AS-2020 B.2.3 ("should"). `tb/verilator/ctrl_service_budget/README.md:565`, `scenario.py:99` and `test_gptp.cpp:1234` still cite 802.1AS-2011 B.2.3. Cite one edition, or state that both carry it. I could not check the standard's text here.
- **R883-7-S3 | Tests, Docs.** `gptp.c` now measures 667/706 lines (author receipt `4a8b2004-fw_coverage-check.log:23`). `coverage.ratchet:19` and `sw/firmware/gtest/README.md:239` still record 665/704 as the "measured floor". Re-recording the floor keeps the ratchet tight.
- **R883-7-S4 | Tests.** The closed loop (`tb/verilator/gptp_sw/Makefile:21-27`) compiles the loop without `CTRL_LOOP_ADMISSION`, unlike every gPTP image. It binds no clock, so the admission would be inert there. Building it with the define, or saying so under "Verification", would remove the doubt.
- **R883-7-S5 | Docs.** `GPTP_SOFTWARE.md:6-10` could state "two harts only" in its opening paragraph, beside "the product line keeps the fabric plane".

## Prior public findings at this head

I read these after my own pass.

| Finding | Status at `40ef67f6` | Evidence |
|---|---|---|
| R883-5-F1 (MAJOR), R883-4-F1, R883-3-F1/F2, R884-3-F1, R884-1-F1..F5, R884-2-F1/F2, R883-1-F1..F4, R883-2-F1/F2 | RESOLVED, retained | Their artifacts are unchanged by the delta, apart from the merge's base content and `gptp.c`'s divide. `gptp.c` changed only at `:51-71`; the fixes at the old `:314`, `:523`, `:627` and `:728` move by 7 lines and are otherwise byte-identical. The face test's assertions are at `test_aecp.cpp:5046` and `:5048` after the base's 367 added lines, and unchanged. |
| R883-3-R1 / R884-3-R1, RESIDUE, Docs (issue-comment IDs in the hot list) | **Partly resolved; retained for `:9`** | The IDs at the old `:16` and `:21` are gone: the merge took the base's header, and the relearn rewrote it. `ctrl_split_hot.txt:9` still carries `issuecomment-7084113326`. `d2df1a3f` restored it with the same text as at `e05f800a`, so it is existing, not new. **Exact fix:** delete `issuecomment-7084113326: `. |
| R883-4-R1, RESIDUE, Docs | RETAINED | The PR body's "Coverage and local workflow repair" and `sw/firmware/gtest/README.md:236-240` still do not say that `gptp.c`'s gap to the 100 % target is owed (#872). |
| R883-4-R2, R883-4-R3, RESIDUE, Docs | RETAINED | `aecp_face_mutants.py:3-9` and `test_unit_driver.cpp:157` are unchanged. |
| R883-6-S1, R883-5-S1/S2, R883-4-S1, R883-1-S1..S5, R883-2-S1..S4 | RETAINED (optional) | Their artifacts are unchanged by the PR's own delta. R883-6-S1's lines are now `test_aecp.cpp:5046`, `:5048`. |

**Source-comment rule.** The new comments in the delta cite issues and rulings by number and date only. They name no bench lane label, lane name, review round, reviewer ID or issue-comment ID. The single identifier at `ctrl_split_hot.txt:9` existed at `e05f800a` and is tracked above. This round adds no new RESIDUE of that class.

## Lens results (artifact evidence)

```text
[R883] UNCLEAN Conformance - GPTP_SOFTWARE.md:196-257,295,300; receipts/recompute_full_legs.txt; receipts/runtime_shift_probe.txt; live PR body; issue #884 comments - ruled bounds reproduce exactly (2/391,945 and 16/301,286 passes over; 9.555/11.581 ms record; 0.244/0.398 ms turnaround; +0.355 ms rows); contingency documented; open: F2 (shift claim), F5 (PR body), F6 (rulings not on #884)
[R883] UNCLEAN RTL - ctrl_loop.c:184-244,296-430; ctrl_loop.h:607-711; gptp.c:51-71,545-635; gptp_mbx.c:201-213; merge-tree comparison of tb_split_top.sv/sim_split.cpp - admission arithmetic wrap-safe, struct layout consistent per build (flag global to each image's TUs), 336ed581 behaviour-neutral, plain loop token-identical, udiv64 equivalent, pins equal base; open: F4 (contract and readability)
[R883] UNCLEAN Robustness - ctrl_loop.c:35-42,218-227,375-389; receipts/admission_plants.txt; receipts/gptp_work_in_worst_pass.txt - no-clock, out-of-table and first/drain paths behave as L29b states; open: F4(b)(c), the unbounded wait and the silently starved impossible cost, undocumented
[R883] UNCLEAN Tests - receipts/arms_at_head.txt; receipts/admission_plants.txt; receipts/py_idiom_*.txt; hosted run 46331273088 - arms green, boundary and divide plants caught; open: F1 (idiom gate red, exhaustive contexts cancelled), F3 (two surviving plants)
[R883] UNCLEAN Docs - GPTP_SOFTWARE.md, SPLIT_CONTROL_MEMORY.md:135-177,765-775,1201; ctrl_split_hot.txt:1-45; receipts/docgate-*.log - docs gates pass, ledger tables match plat_ledger receipts; open: F2, F4, F5, F6; residue R1, R2
```

## Reviewer-owned ledger

| Lens | CLEAN/UNCLEAN | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | UNCLEAN (F2, F5, F6) | RULING-0858, -1248 and -1707 against `GPTP_SOFTWARE.md:196-257`, `:292-300`, `SPLIT_CONTROL_MEMORY.md:135-177`, `ctrl_memory.py`, `ctrl_memory_ledger.py`; the full-leg grades recomputed (`receipts/recompute_full_legs.txt`); the live PR body; issue #884's comments | R883-7 | `40ef67f61eb3ba5953a274981d2ad09f21dc3e4f` |
| RTL | UNCLEAN (F4) | `ctrl_loop.c`, `ctrl_loop.h`, `gptp.c`, `gptp_mbx.c` and `gptp_mbx.h` at the head; build-flag plumbing (`ctrl_plat_image.py:168-171`, `ctrl_srp_image.py:237-241`, `ctrl_arms.py:28-38`); merge resolutions against a recomputed `git merge-tree`; gitlinks; `receipts/plain_preprocess_identity.txt`. No `hdl/` path changes after `511018f5`. | R883-7 | `40ef67f61eb3ba5953a274981d2ad09f21dc3e4f` |
| Robustness | UNCLEAN (F4) | The admission's no-clock, out-of-table, first and drain, cap and deadline paths (`ctrl_loop.c`, L29 and L29b); the planted defects; the gPTP work per worst pass | R883-7 | `40ef67f61eb3ba5953a274981d2ad09f21dc3e4f` |
| Tests | UNCLEAN (F1, F3) | The gate's port, portable and gptp arms at the head; four reviewer plants; L29b's plant receipt; the Python, C/C++, shell and SV idiom gates; the hosted check runs at the head (`receipts/hosted_snapshot.txt`, `hosted_docs_gates_0_failed_step.log`) | R883-7 | `40ef67f61eb3ba5953a274981d2ad09f21dc3e4f` |
| Docs | UNCLEAN (F2, F4, F5, F6) | `GPTP_SOFTWARE.md`; `SPLIT_CONTROL_MEMORY.md`; the hot-list header; the docs gates (`receipts/docgate-*.log`, `skipped_gate_*.log`); the PR body; the source-comment rule over the delta's added lines | R883-7 | `40ef67f61eb3ba5953a274981d2ad09f21dc3e4f` |

## Real limits

- **Not run by me:**
  - the full legs, which I recomputed from the author's published per-pass grades;
  - the plain-and-base groups, the 28-ELF builds and `plat_ledger` rebuilds. For these I rely on the author's receipts and on the token identity of the plain loop;
  - the four routes and the Vivado reports;
  - the closed loop, the firmware gate's four shards, `fw_coverage`, the census and the harness self-test;
  - the relearn's traces. The learn tool is not in the repository; I checked the header's hashes and counts against the receipts.
- **Not runnable here:**
  - `check_em_dash.py`, `gen_toc.py --check` and `--verify-anchors`: the pinned Markdown renderer is not installed;
  - `gen_register_reference.py --check`: wavedrom is missing.

  These are environment refusals (rc 2), not tree results. No added line of the delta carries U+2014.
- **`check_doc_paths.py`:** my run reports 2 allowlisted paths, the author's 1. Both pass.
- **The standard's text:** IEEE 802.1AS-2020 B.2.3's wording ("should be less than or equal to 10 ms") could not be checked against the standard here.
- **`KL_ctrl_split` equivalence:** 698 of 1,008 points are proven, the rest inconclusive in the RX FIFO's data path. I did not re-run it. RULING-1248 flags it for the composition review.
- **Hosted evidence:** I observed it and did not accept it. At my snapshot:
  - 7 contexts succeeded;
  - 14 failed. All 14 trace to the idiom gate step and the cancellations it caused;
  - 62 were cancelled. Cancelled contexts did not execute;
  - the physical gPTP context was skipped. A skip is not hardware proof.
- **Not claimed:** no manager source bank exists at this head, and none is claimed or inferred. Physical calibration is NOT RUN. No Docker, act, host runner, hardware, GitHub write, source fix or commit was made.
- **Restore check:** the clone is at the exact head (`receipts/restore_check.txt`):
  - HEAD, index and worktree agree;
  - all 2,025 tracked blobs re-hash to HEAD;
  - the index entries (mode, sha, path) equal the HEAD tree's;
  - the five initialized gitlinks match and are clean, and `external` is uninitialized as pinned;
  - `status --porcelain --ignored` is empty. I removed the Python bytecode caches and `sw/builder/out/` that my gate runs created.

## Pending manager duties

- **F1:** a head with the idiom gate green, then hosted and act acceptance on it. At this head no exhaustive context executed.
- **F6:** publish the three rulings of 2026-11-29 on #884 in public-safe wording.
- **For the composition review:**
  - the decision the author's `REPORT.md` marks OWNER/MANAGER DECIDES: the 1x1/1if route at +0.023 ns, under #818's +0.030 ns floor;
  - the `KL_ctrl_split` partial equivalence;
  - the merge's 28th CI worker;
  - the two ledger moves (65.5 and 59.0).
- **The bench runbook:** the handoff cites `RUNBOOK-bench.md` as the record that no one-hart image is qualified, but it is published neither in the tree nor in the packet. The author's `REPORT.md` still calls the 8x8/1if route "the bench B candidate". Confirm that any bench A/B use of a one-hart image is not described as qualification (`GPTP_SOFTWARE.md:300`).
- **Lane operations:** the author's handoff asks the manager to confirm no other lane lost a process on 2026-11-29 between 10:48 and 10:50.
- **The residue checklist:** carry R883-7-R1, R883-7-R2, R883-4-R1 to R3 and R883-3-R1 (`:9`). The S items are optional.
- **At the merge turn:** run the current-dev merge-candidate builder and native banks (source base `287bf06f`, live dev `c4c59cfd`) and link their receipts.
- **Still owed:** the external positive review, and the rest of the AGENTS.md section 7 bar.

## Receipts

`MANIFEST.sha256` lists every publishable file. It holds these scripts:

- `scripts/recompute_full_legs.py`
- `scripts/runtime_shift_probe.py`
- `scripts/admission_plants.py`
- `scripts/plain_preprocess_identity.py`
- `scripts/py_idiom_attribution.py`

The raw logs are under `receipts/`. Local paths are shown as `<clone>`, `<packet>` and `~`.

R883-7 FINISHED
