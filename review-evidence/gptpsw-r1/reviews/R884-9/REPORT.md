[R884] POSITIVE - exact head 83dbf50ffd85ec357645e6d6291b97d26b6ebeb5

# R884-9: external independent delta re-review of PR #966 (issue #884)

- **Head:** `83dbf50ffd85ec357645e6d6291b97d26b6ebeb5`, tree `83d5c429bea872ec96792e2aedeb4a17514757d3`.
- **Delta judged:** `140b5875..83dbf50f`, one commit, 19 files, 110 insertions and 59 deletions. No HDL file, no
  submodule pin and no workflow changes. In the firmware sources every changed line is a comment line.
- **Role:** external reviewer, cleared context. Reconstructed from AGENTS.md, CONTRIBUTING.md, issue #884 with its
  rulings (the three of 2026-11-29 at issuecomment-7270139470), the diff, and the author packet
  `review-evidence/gptpsw-r1/author-r11` at `2563520a` (52 of 52 files match the published manifest).
- **Verdict:** POSITIVE. No BLOCKER, MAJOR or MINOR finding is open in any lens. Four items of wording residue and
  three new optional suggestions are listed for one pass.

Every finding of both round-8 reviews is closed at its cause. This round's own probes reproduce the author's claims:
the two plants that escaped in round 8 are caught, every firmware image is byte-identical to round 8's, the coverage
ratchet is unchanged, and the documentation gates are green.

**One fact stands outside the verdict and blocks completion until the manager settles it.** The hosted run at this
exact head is red. Its first failure is `test_ctrl_memory` in the `elaborate` workflow, a test whose sources this
commit edits. The cause is not public and this review could not reproduce it: the same tree passes that test seven
times here. The next section gives the evidence. A review verdict is not a hosted verdict, and no exact-head
`rtl-fast`, Verilator, Yosys or firmware context completed at this head.

## The hosted run at the exact head is red, and the cause is not established

| What | Evidence |
|---|---|
| The first failure | Workflow `elaborate`, run 46398704347, job `elaborate-gates-4`, step "Standalone LiteX simulation aggregate, leg 2 of 3": `FAIL test_ctrl_memory` after 134 s; `test_soc_timing_cuts` passed. The leg's uploaded receipt names tree `83d5c429`, this head's tree |
| What followed | Fail-fast cancelled 67 jobs, among them `rtl-fast`, the Verilator and Yosys shards and every firmware job. The three other failed jobs (`elaborate`, `docs-check`, one `Union`) fail on the cancellation, at their "require every gate" step |
| The same job at `140b5875` | `PASS test_ctrl_memory (278s)`, on the same runner image and the same Python 3.12.16. In the 14 earlier `elaborate` runs read, this leg never failed in a LiteX simulation |
| What the delta changes in that test's sources | `ctrl_memory.py`: the text of two `Ledgered.owed` strings, a field no code reads. `ctrl_memory_ledger.py`: three docstring lines. `test_ctrl_memory.py`: one blank line removed. No line the test executes changes |
| The same tree here | 7 runs, all `RESULT: PASS`, 279 `[ok]` lines, 0 failures: Python 3.14, Python 3.12, Python 3.12 with four fixed hash seeds, and Python 3.12 from a clone with no generated file in it |
| Why the cause is not known | The runner writes the member's log to its temporary directory and uploads only the verdict row. The failing check is not public |

A run that ends at 134 s in place of 278 s fits an arm that failed unmutated, since the test then grades none of
that arm's mutants. Which arm cannot be read from public evidence.

This is recorded as a hosted gate, not as a review finding: no defect in the head was found, and the evidence does
not show one. It is the manager's to settle before the head can complete (see "Pending manager duties"). If a
second hosted run of `test_ctrl_memory` at this head is red again, the head carries a defect this review did not
find, and the Tests lens is owed again.

Receipts: `receipts/hosted_checks_at_head.txt`, `receipts/test_ctrl_memory.txt`.

## What was checked

| Item of the round | Result | Receipt (this packet) |
|---|---|---|
| Author packet against the published manifest | 52 of 52 files match their `published_sha256`; 16 are redacted copies | `receipts/author_r11_manifest_check.log` |
| R884-8-F1: the two place rules | Port arm 56 of 56 and portable arm 53 of 53 unplanted. All 14 rows of `loop_admission_mutants.py` are caught on their own words, the two new ones among them. This reviewer's round-8 plants `rv-cap-not-given` and `rv-open-after-rotation` are caught by L29c | `receipts/admission_plants.txt` |
| Each new L29c case is live on its own | Four new plants each break one rule in one state only. The held case alone catches the two whose defect acts with a clock bound; the no-clock case alone catches the two whose defect acts with no clock | `receipts/admission_plants.txt` (`rv-cap-given-*-only`, `rv-gate-rotation-*-only`) |
| One new plant escapes | `rv-cap-given-one` gives the stated take a cap of one record in place of its due and passes the arm. It is not equivalent: with the whole due posted, the head's loop takes `CCDD` and the planted loop `CCD` (S1) | `receipts/admission_plants.txt`, `receipts/admission_due_probe.txt` |
| R883-8-F2: the comment on the stated take | True as written. The take's `stop` is never read: with it set to zero or to the drain's clock the arm stays at 56 of 56. Nothing after the take reads the restored cap differently (traced below) | `receipts/admission_plants.txt` (`rv-stop-zero`, `rv-stop-is-drain-clock`) |
| The author's reason for keeping both statements | Confirmed. Removing either changes the 8x8/1if gPTP image and leaves the plain image byte-identical | `receipts/kept_statements_probe.txt` |
| R883-8-F1, R884-8-R1, R884-8-R2: the ruling citations | 13 tracked lines name a ruling of 2026-11-29. Each carries its time and item, and each item says what it is cited for. The five page citations link issuecomment-7270139470. No source comment carries a comment ID | `receipts/ruling_citations.txt` |
| R883-8-F3, R884-8-F2 and the residues | Read at the head: `tx_ring.py:20`, `suite_measure.py:1-2` (mode 100644, no shebang), `test_ctrl_memory.py:110-113`, `TESTING.md:960-970`, `FR_NFR.md:357`, `gptp_mbx.c:34-35`, `ctrl_loop.c:261-262`, `ctrl_loop.h:616-620`, `GPTP_SOFTWARE.md:238`, `window_stimulus.py:18` | read at the head |
| (a) No firmware image changed | All 48 harness images at `83dbf50f` are byte-identical to this reviewer's round-8 list at `140b5875` and to the author's list. The 1x1/1if platform image with gPTP in firmware is `e8e2a49f...5366b749` again. The nine `plat_ledger.py` builds were not rebuilt | `receipts/harness_images_head.txt`, `receipts/platform_image_identity.txt` |
| The firmware delta is comments | In `gptp.c`, `gptp_mbx.c`, `ctrl_loop.c`, `ctrl_loop.h` and `test_gptp.cpp` every added or removed line is a `//` comment line. The hot list's 318 entries are byte-identical; `ctrl_hot.py --check` rc 0 | `receipts/coverage_floor_compare.txt`, `receipts/hot_list_check.txt` |
| (b) The coverage ratchet | `coverage.ratchet` is the same blob at both heads. `fw_coverage.py --check` passes at the head, 42 files, every row equal to round 8's run: `ctrl_loop.c` 246/246 and 268/268, `gptp.c` 667/706 and 346/437. No floor is lowered | `receipts/fw_coverage_check.txt`, `receipts/coverage_floor_compare.txt` |
| (c) RULING-1707's contingency (iii) | Unchanged. `GPTP_SOFTWARE.md:11,203-205,302` and the PR body document two harts only and report the one-hart points. The delta adds the anchor and the item to that citation and changes no figure | read at the head |
| (d) Docs and idiom gates | Inventory, paths, style (25 documents), em-dash (0 over 622 added lines), TOC, anchors (765 links), `docs_check.py`, and the Python, C++, shell and SystemVerilog idiom gates: all rc 0 | `receipts/docs_and_idiom_gates.txt` |
| Gates the touched files feed | The `gptp` arm 64 of 64. `suite_shards.py --selftest` PASS. `test_suite_cancellation.py` PASS when run alone; its first run timed out beside five other campaigns | `receipts/gptp_arm.txt`, `receipts/suite_selftests.txt` |
| The comment rule on the delta's 90 added source lines | No comment ID, reviewer or author session ID, round, lane label or private path | `receipts/comment_rule_scan.txt` |
| The live PR body, edits 1 to 5 | All five are applied and agree with the code. Three leftovers are residue (R1 to R3) | read on 2026-11-30 |
| The review clone after all probes | HEAD, tree, index, 2,038 tracked entries re-hashed, modes and the six gitlinks unchanged; no untracked or ignored file left | `receipts/clone_integrity.txt` |

## Findings

None of severity BLOCKER, MAJOR or MINOR.

## Residue (wording only; no lens left unclean)

| ID | Where | Exact fix |
|---|---|---|
| R884-9-R1 | Live PR body: the section "Round 9: what each finding of R883-8 and R884-8 changed (`83dbf50f`)" | Edit 5 put the section "after the round-8 table". That is before round 8's three subsections, so "THE ADMISSION, as the header now states it", "The planted defects, all caught at `d4a29be5`" and "The Python idiom gate, fixed at the cause" now sit under the Round 9 heading. There "`loop_admission_mutants.py` holds 12" reads as a statement about `83dbf50f`, where it holds 14. Move the Round 9 heading, its table and its "Not done, optional" paragraph to just before "No image changes in round 8", and write "held 12 at `d4a29be5` (14 at `83dbf50f`)". |
| R884-9-R2 | Live PR body, round-8 table, the row "R883-7-F6: the rulings are not on #884" | It still ends "the two design pages' citations take that anchor in the next commit" with the commit cell "(owed)". Write "the two design pages' citations took that anchor in `83dbf50f`", commit cell "`83dbf50f`". |
| R884-9-R3 | Live PR body: the bullet "A waiting record has no aging bound, by the ruling of 17:07", and the row of "What the merge brings in" that reads "the ruling of 12:48: contract 2.5's 176 B" | Each names its ruling's time without its item, unlike the rest of the body. Write "by the ruling of 17:07, item 3" and "the ruling of 12:48, item 5". |
| R884-9-R4 | `sw/firmware/ctrl/test/loop_admission_mutants.py:10-12`, text this commit adds | "Every one changes what the loop takes but admission-cap-not-restored" is not exact. `admission-bound` writes a cost past the table, and L29b catches it by comparing the loop's whole state (`test_port_loop.cpp:2026-2028`), not by what the loop takes. Write "Every one is a defect of behaviour but admission-cap-not-restored, an invariant of the loop's state that L29c reads directly". |

## Suggestions (optional)

| ID / lenses | Suggestion |
|---|---|
| R884-9-S1 / Tests | L29c's two new cases post one record on the stated channel (`test_port_loop.cpp:2180,2187`). So they hold "the stated channel is served", not "it is given its due": `l->rx_cap = 1u` in place of `l->rx_cap = due` passes the arm. Posting `CTRL_LOOP_RX_PER_PASS` stated records in both cases and expecting `due_c + due_d` kills that plant, and the probe shows the head's loop passes that stricter test. It is graded a suggestion, not a finding, for three reasons. Round 8's finding asked for a failing assertion and a plant for each rule, and both exist. The due itself is held where a clock runs, by L29c's first case and by `admission-due-one` and `admission-past-due`. And the regression it would miss only halves the stated take in a pass that holds records to their cap, where round 8's plants dropped the take altogether. |
| R884-9-S2 / Docs | Five scripts this PR added before this round's delta are named in no Markdown page: `sw/firmware/ctrl/test/gptp_arms.py`, `sw/firmware/ctrl/test/gptp_driver_mutants.py`, and in `tb/verilator/ctrl_service_budget/` `refusal.py`, `selftest_opened.py` and `ts_pads.py` (added 2026-11-21 and 2026-11-24). The delta does not touch them and their commits were reviewed before the owner's rule of 2026-11-29, so they keep their earlier verdict. One line each in `sw/firmware/ctrl/README.md` and the harness README would bring them under that rule; the manager may prefer a follow-up issue. |
| R884-9-S3 / RTL, Docs | The restore of `rx_cap` (`ctrl_loop.c:396,403`) stays only because removing it moves the gPTP image's bytes. When those images are next re-measured, for the two-hart image (#872), remove it with its L29c assertion and its table row, or the invariant outlives its reason. |
| Carried, still optional | R884-8-S3 and R883-8-S1 (hold `GPTP_MBX_RECORD_US` under THE SHARE less the first channel's drain), R883-8-S3 (a unit case with the top channel stated), R884-8-S5 (`run.main`'s joined import). The author lists all four as not done; none is a finding. |

## Prior findings at this head

| Finding | Status at `83dbf50f` | Evidence |
|---|---|---|
| R884-8-F1 (two live place rules untested) | CLOSED at its cause | `test_port_loop.cpp:2178-2192`; `loop_admission_mutants.py:70-76`; both round-8 plants and the two table rows caught; the dead store is gone (`:2171-2174`). The firmware gate's control table counts 889, round 8's 887 and the two new rows (the author's shard receipt) |
| R884-8-F2 (`ctrl_memory_bus.py` in no page) | CLOSED | `docs/testing/TESTING.md:960-970` names it and the three older helpers; each description matches its module header; the path and style gates rc 0 |
| R883-8-F1 (misattributed and date-only citations) | CLOSED | THE ADMISSION cites 12:48 item 2, its first lever (`ctrl_loop.h:610`); serve-last and no aging bound cite 17:07 item 3 (`:614-615,624`); the unrelearned order cites 12:48 item 4 and says what that item says (`ctrl_split_hot.txt:24-27`, `SPLIT_CONTROL_MEMORY.md:1202`); the divide cites 12:48 item 2, its third lever (`gptp.c:55`); the ledger entries cite 08:58 item 2 and 12:48 item 5 |
| R883-8-F2 (two statements no behaviour reads) | CLOSED, comment-only; keeping both is sound (judged below) | `ctrl_loop.c:386-394`; `test_port_loop.cpp:2109-2110,2176`; `loop_admission_mutants.py:10-12,86`; `GPTP_SOFTWARE.md:283` |
| R883-8-F3 (leftovers in the new modules) | CLOSED | `tx_ring.py:20` says frame; `suite_measure.py` has no shebang and carries the SPDX lines; `test_ctrl_memory.py` has two blank lines before `check` |
| R883-7-F6 / R884-8-R1 (the pages' anchors) | CLOSED | `GPTP_SOFTWARE.md:203,236`; `SPLIT_CONTROL_MEMORY.md:176` (two citations), `:1202`; the anchor gate reproduces 765 links |
| R884-8-R2 | APPLIED | `ctrl_loop.h:624`: "(the 17:07 ruling, item 3)" |
| R884-8-R3 | APPLIED | `FR_NFR.md:357`: IEEE 802.1AS-2020 B.2.3, the 2011 edition's "shall" noted |
| R884-8-R4, R884-8-R5, R883-8-R1, R883-8-R2 | APPLIED in the live body | "Validation" is at `83dbf50f` and its closed loop ran in a clean clone at the head; "the then head"; the two memory-tile entries with time and item; the R883-7-F4 row |
| R884-8-R6, R883-8-S4 | APPLIED | `gptp_mbx.c:34-35`; `ctrl_loop.c:261-262` |
| R884-8-S1, R883-8-S5 (THE DRAIN's wait) | DONE | `ctrl_loop.h:619-620`; `GPTP_SOFTWARE.md:238`. The figures match `mailbox.yaml:1327` (seven an interface, one every 10 ms) and `ctrl_loop.h:270,279` (a due of two, one in a pass that dispatched a centisecond) |
| R884-8-S2 (the stop) | DONE through R883-8-F2's comment | `ctrl_loop.c:389-390` |
| R884-8-S4 (the shebang), R883-8-S2, R883-8-S6, R883-8-S7 | DONE | `suite_measure.py:1-2`; `test_port_loop.cpp:2171,2196`; `window_stimulus.py:18`; `TESTING.md:960-970` |
| R884-8-S3, R884-8-S5, R883-8-S1, R883-8-S3 | NOT DONE, optional | Carried above |
| The findings of R884-1 to R884-7 and R883-1 to R883-7 | RESOLVED, retained | The delta changes no firmware statement and no HDL; every image is byte-identical |

### R883-8-F2 judged: is keeping the two statements sound?

Yes.

- **The `stop` argument is not dead code.** `service_rx` takes a stop from every caller. In this call `most`
  equals the cap, so `k >= l->rx_cap` never holds and the stop is never read. `l->deadline` is the value that would
  be right if it were: with the cap not given, the take does read it. The comment now says so.
- **The restore is an invariant, and the comment's trace is true.** After the stated take only THE DRAIN's take
  reads `rx_cap`. With a clock it zeroes the cap first (`ctrl_loop.c:414`). With no clock the rotation zeroes the
  cap only after a take reached the cap, and such a take keeps its bit, so tier 1 is not done and THE DRAIN does
  not run. Every pass sets the cap again before its first take (`:175`).
- **Removing either moves the gPTP image.** This round built both removals: the 8x8/1if gPTP image changes and the
  plain image does not. A changed gPTP image would re-open a measurement the ruling of 17:07 closed, with no change
  in behaviour to buy.
- **The reader is told.** The comment, the test's comment, the table's docstring and row, the arms table and the
  page's verification table all call it a state invariant. S3 asks that it go at the next re-measurement.

## Lens results

- `[R884] PASS Conformance - docs/design/GPTP_SOFTWARE.md:203,236, docs/design/SPLIT_CONTROL_MEMORY.md:176,1202, sw/firmware/ctrl/loop/ctrl_loop.h:610-628, sw/firmware/ctrl/gptp/gptp.c:55, sw/firmware/ctrl/plat/ctrl_split_hot.txt:24-27, sw/litex/ctrl_memory.py:322-323,433-434, docs/reference/FR_NFR.md:357 against issuecomment-7270139470 - each of the 13 citations resolves to the item that says what it is cited for; contingency (iii) and every figure unchanged; the EtherType's clause agrees with mailbox.yaml:1315`
- `[R884] PASS RTL - sw/firmware/ctrl/loop/ctrl_loop.c:261-262,386-404 and ctrl_loop.h:610-628, sw/firmware/ctrl/gptp/gptp_mbx.c:34-36, gptp.c:51-58 with receipts/harness_images_head.txt, platform_image_identity.txt and kept_statements_probe.txt - the comments read against the code they describe and found true; every changed firmware line is a comment; 48 harness images and the platform image byte-identical to round 8's; no HDL in the delta`
- `[R884] PASS Robustness - sw/firmware/ctrl/test/test_port_loop.cpp:2178-2192 and ctrl_loop.h:616-621 with receipts/admission_plants.txt - the held and no-clock paths of the stated take behave as the header states and now fail a plant each; THE DRAIN's wait after full-due takes is bounded as the header and the page say, against mailbox.yaml:1327`
- `[R884] PASS Tests - sw/firmware/ctrl/test/test_port_loop.cpp:2105-2205 and loop_admission_mutants.py with receipts/admission_plants.txt, admission_due_probe.txt, fw_coverage_check.txt, gptp_arm.txt, test_ctrl_memory.txt - 14 of 14 table plants caught on their own words; each new case fails for a plant no other case catches; the ratchet unchanged; the suites the touched files feed pass here. The hosted red of test_ctrl_memory is unexplained and stated above`
- `[R884] PASS Docs - docs/testing/TESTING.md:960-970, docs/design/GPTP_SOFTWARE.md:203-238,283, docs/design/SPLIT_CONTROL_MEMORY.md:176,1202, sw/firmware/ctrl/README.md:481, the touched Python files' headers and the live PR body with receipts/docs_and_idiom_gates.txt and comment_rule_scan.txt - the pages and headers say what the code does; every gate rc 0; the body's five edits applied`

## Reviewer-owned ledger

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | CLEAN | The 13 citations of the 2026-11-29 rulings in `GPTP_SOFTWARE.md`, `SPLIT_CONTROL_MEMORY.md`, `ctrl_loop.h`, `gptp.c`, `ctrl_split_hot.txt`, `ctrl_memory.py`, `ctrl_memory_ledger.py`, `test_gptp.cpp`, `test_port_loop.cpp`; `FR_NFR.md:357`; `window_stimulus.py:18`; the rulings comment; `receipts/ruling_citations.txt` | R884-9 | `83dbf50ffd85ec357645e6d6291b97d26b6ebeb5` |
| RTL | CLEAN | `ctrl_loop.c:190-244,261-262,362-417`; `ctrl_loop.h:610-628`; `gptp_mbx.c:34-36`; `gptp.c:51-58`; `receipts/harness_images_head.txt`, `platform_image_identity.txt`, `kept_statements_probe.txt`, `coverage_floor_compare.txt`, `hot_list_check.txt` | R884-9 | `83dbf50ffd85ec357645e6d6291b97d26b6ebeb5` |
| Robustness | CLEAN | `test_port_loop.cpp:2178-2192`; `ctrl_loop.h:616-621`; `mailbox.yaml:1316-1327`; the four state-specific plants of `receipts/admission_plants.txt` | R884-9 | `83dbf50ffd85ec357645e6d6291b97d26b6ebeb5` |
| Tests | CLEAN | `test_port_loop.cpp:2105-2205`; `loop_admission_mutants.py`; `test_gptp.cpp:274-276`; `test_ctrl_memory.py:110-113`; `tx_ring.py`; `suite_measure.py`; `coverage.ratchet`; `receipts/admission_plants.txt`, `admission_due_probe.txt`, `fw_coverage_check.txt`, `gptp_arm.txt`, `suite_selftests.txt`, `test_ctrl_memory.txt`, `hosted_checks_at_head.txt` | R884-9 | `83dbf50ffd85ec357645e6d6291b97d26b6ebeb5` |
| Docs | CLEAN | `TESTING.md:960-970`; `GPTP_SOFTWARE.md:203-238,283`; `SPLIT_CONTROL_MEMORY.md:176,1202`; `FR_NFR.md:357`; `sw/firmware/ctrl/README.md:481`; the headers of `suite_measure.py`, `tx_ring.py`, `loop_admission_mutants.py`, `ctrl_memory_ledger.py`; the live PR body; `receipts/docs_and_idiom_gates.txt`, `comment_rule_scan.txt` | R884-9 | `83dbf50ffd85ec357645e6d6291b97d26b6ebeb5` |

Code the delta does not touch keeps its earlier verdicts: R884-4 at `165476c7` for the PR before the merge, R884-7
at `40ef67f6` for the merge delta and R884-8 at `140b5875` for the fixes after it, whose findings are closed above.

The Tests lens is banked on the suites run here. The hosted failure of `test_ctrl_memory` is not explained; a
second hosted failure at this head un-covers it.

A commit that answers the residue or a suggestion un-covers the lens whose artifacts it touches, and that lens is
covered again at the new head.

## Independent checks run in this round

- The table plants and the reviewer plants ran in copies of the tree, never in the review clone. The image builds
  and the gates read the clean clone. The 13 generated files the probes left there, all ignored by git, were removed
  before the integrity check.
- Tools: the pinned RV32 compiler the firmware gate finds, the host C and C++ compiler, a Python environment with
  the LiteX packages, a second one on Python 3.12 over the same packages, and the pinned Markdown renderer for the
  em-dash, TOC and anchor gates.
- Scripts, each with a header that says what it does and how to run it: `scripts/admission_plants.py`,
  `admission_due_probe.py`, `kept_statements_probe.py`, `harness_images.py`, `platform_image.py` and
  `docs_gates.sh`.
- At most 16 jobs ran at once. No bank, no Vivado, no container, no hardware and no GitHub write.

## Real limits

- **The hosted failure is not diagnosed.** Its member log is not public, and seven local runs of the same tree
  pass. The local Python 3.12 environment imports the local LiteX checkouts, not a fresh install of
  `sw/litex/litex_pins.txt`, and its patch level is 3.12.13 against the runner's 3.12.16.
- **No exact-head hosted context completed** for `rtl-fast`, `verilator-suites`, `yosys-portability`, the firmware
  jobs or the `docs-check` aggregate: all were cancelled. Seven jobs succeeded, `verilator-lint`, `docs-gates-0`
  and `bdd-conformance` among them, and the physical gPTP job was skipped. Physical calibration was not run, and a
  skipped field context is not hardware proof.
- **No manager source bank ran at this head,** and none is claimed. Source-head execution evidence is the author's
  receipts and this packet's.
- **Not re-run here:** the harness self-test, the firmware gate's four shards, the gPTP closed loop and its 15
  plants, the boundary gate, the nine `plat_ledger.py` builds and the static assertion's plant. The delta changes no
  statement any of them compiles, and every image rebuilt here is byte-identical. They rest on the author's
  receipts, which match the published manifest.
- **No standard's text was opened.** The citations of IEEE 802.1AS-2020 B.2.3 and 11.3.5 are judged for agreement
  with the repository's other citations only.
- **The measurement was not re-run.** The full legs, the held rows and the routes at `336ed581` stand for the head
  by image identity.
- **Environment.** `test_suite_cancellation.py` failed once on a 60 s wall-clock wait while five other campaigns
  ran, and passed alone. The doc path gate reports 1 allowlisted path here and 2 in the author's receipt; both
  exit 0.

## Pending manager duties

- **Settle the hosted red before anything else.** Re-run the `elaborate` workflow at this head and read
  `test_ctrl_memory`'s own log. After a green re-run the cancelled contexts can run; a red one goes back to the
  author with the failing check. Either way the exact-head `rtl-fast`, Verilator, Yosys, firmware and docs contexts
  are still owed, with the act replica.
- A candidate issue outside this PR: the LiteX simulation legs upload a verdict row and no member log, so a hosted
  failure cannot be read by a reviewer. The same test also writes builder outputs into the checkout it runs from.
- The residue checklist: R884-9-R1 to R3 are edits of the live PR body. R4 is one docstring sentence in a test
  table; if it is committed, the Tests and Docs lenses are covered again at that head, and the image identity
  needs no new proof.
- S1 and S2 are the author's to take or leave. S2 may suit a follow-up issue, since the five scripts predate the
  round's delta.
- Unchanged and still the manager's: the current-dev merge candidate and its banks, the composition review items
  the PR lists, the 1x1/1if route's margin against #818's floor, and what the pages state as owed before the line
  merges onward (the `gptp.c` coverage gap, the census shape for the software build, the qualification on a
  two-hart image).

R884-9 FINISHED
