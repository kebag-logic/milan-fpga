[R883] NEGATIVE - exact head 83dbf50ffd85ec357645e6d6291b97d26b6ebeb5

# R883-9: internal independent delta re-review of PR #966 (issue #884)

- **Scope.** The delta `140b5875f0..83dbf50ffd`: one commit, 19 files, +110/-59. Each round-8 finding is judged at its cause.
- **Head.** Tree `83d5c429bea872ec96792e2aedeb4a17514757d3`. Base for the source: `287bf06f`.
- **Verdict.** NEGATIVE, on one MINOR under `Tests` (R883-9-F1).
  - L29c's two new cases can now fail when the stated take is given no cap.
  - They cannot fail when it is given a cap short of its due. Each posts one stated record, so "its due" and "one record" look the same.
  - A test-only fix is proven below: it catches the short cap and passes on the head's code.
- **What is clean.** Every other round-8 finding is closed at its cause. The firmware images are unchanged. The ruling citations resolve. The docs gates are green.
- **Residue and suggestions.** Four RESIDUE items and two SUGGESTIONs, listed below.

## Method and my own evidence

All of this ran at the exact head unless stated. The receipts are listed in `MANIFEST.sha256`.

- **Reconstruction.**
  - Read AGENTS.md, issue #884's three rulings of 2026-11-29 (issuecomment-7270139470: 08:58, 12:48 and 17:07), the full delta, and the live PR body (35,893 B).
  - Read the author's packet `review-evidence/gptpsw-r1/author-r11` at `2563520a` by section: `HANDOFF.md`, `REPORT.md`, `receipts/r9/{identity,gates,closedloop}`, and `shard-1.log`.
  - Read the round-8 reports (R883-8, R884-8) only after my own pass over the diff.
- **Admission plants** (`admission_probe.py`, `receipts/admission-probe.txt`, per-plant logs).
  - Each plant goes into a disposable copy of `sw/firmware/ctrl`, through the harness's own `ctrl_mutants.plant`. The port arm is built as the gPTP images build the loop (`-DCTRL_LOOP_ADMISSION`).
  - Baseline: 56/56 PASS.
  - All 14 table mutants are caught on their own words, including the two new ones:
    - `admission-gated-by-rotation`: "L29c the stated channel is given its due where the rotation zeroed the cap";
    - `admission-cap-not-given`: the same words.
  - Reviewer plants:
    - `rev-gate-both` (gate on the first channel AND the rotation): caught.
    - `rev-stop-unread` (the stated take's `stop` set to `0u`): passes 56/56, an equivalent edit. This confirms the new comment's claim that the take never reads its `stop`.
    - `rev-rx-per-pass-3` (`CTRL_LOOP_RX_PER_PASS` 2→3): 56/56, L29c included. L29c's literals derive from the constant (R883-8-S2).
    - `rev-cap-one` (`l->rx_cap = due;` → `l->rx_cap = 1u;`): **escapes, 56/56** (R883-9-F1).
- **Held-due probe** (`held_due_probe.py`, `receipts/held-due-probe.txt`).
  - In copies, L29c's held and no-clock cases post `CTRL_LOOP_RX_PER_PASS + 1` stated records and expect `CTRL_LOOP_RX_PER_PASS` of them taken.
  - That test passes on the head's code.
  - With `rev-cap-one` planted it fails twice, on both cases' own words.
  - The head's own test passes with the plant (rc 0).
- **Image identity** (`elf_pair.py`, `receipts/elf-140b5875.txt`, `receipts/elf-83dbf50f.txt`).
  - I made shared clones at `140b5875` and `83dbf50f`, each with its pinned submodules, and linked four CPU-budget harness images in each: 1x1, 8x8/1if and 8x8/2if built `--with-gptp`, plus the plain 8x8/1if.
  - All four ELFs are byte-identical across the two heads. Each also equals the author's published hash in `receipts/r9/identity/harness-images-83dbf50f.sha256`:
    - `c5ccb6b9…6a20`
    - `b3a7fdf8…4d07`
    - `de07df22…7543`
    - `bdfa532d…625c`
- **Docs and idiom gates at the head.** `docs_check.py` reports 0 findings across 228 md files. `check_py_idiom.py` rc 0, `check_cpp_idiom.py` rc 0, and `docs_inventory.py --check` OK.
- **Clone restored** (`receipts/clone-restore.txt`).
  - HEAD and tree are exact, and `status --porcelain --ignored` is empty.
  - The index equals the HEAD tree in blob ids and modes (both sha256 `93c72f98…8fab`).
  - All six gitlinks are unchanged, and fsck rc is 0.
  - My bytecode caches were removed. Every probe tree lives under the packet's `scratch/`.

## Round-8 findings at this head

| Finding | Status | Evidence |
|---|---|---|
| R884-8-F1: two live place rules with no test that could fail | **Closed for the two causes named.** Not closed for the rule's quantity: see R883-9-F1 | `admission-gated-by-rotation` and `admission-cap-not-given` are both caught on their words (my re-run, and the author's `shard-1.log`: 889 of 889). `rev-cap-one` escapes |
| R883-8-F1 / R884-8-R2: ruling citations by time and item | **CLOSED** | Each item checked against issuecomment-7270139470 (table below). No date-only citation is left (`git grep "2026-11-29"`; the three line-wrapped ones carry their time on the next line). The comment ID appears in no source comment |
| R883-7-F6 / R884-8-R1: design-page anchors | **CLOSED** | `GPTP_SOFTWARE.md:203` (17:07 item 5), `:236` (17:07 item 3); `SPLIT_CONTROL_MEMORY.md:176` (08:58 item 2; 12:48 item 5), `:1202` (12:48 item 4). All link the rulings comment, which exists and holds all three rulings |
| R883-8-F2: the stop and the cap restore | **CLOSED (comment-only, accepted).** See the judgement below | `ctrl_loop.c:386-404`: the comment is true. `rev-stop-unread` is equivalent. The only later reader of `rx_cap` is tier 2 (`:414`), which zeroes it with a clock; with no clock it runs only when no channel kept its bit, and the rotation zeroes the cap only when one did. Every pass resets the cap (`:175`). The L29c comment, the table docstring, the row comment and the GPTP_SOFTWARE verification table all label it an invariant |
| R883-8-F3: three leftovers | **CLOSED** | `tx_ring.py:20` says frame. `suite_measure.py` has SPDX and no shebang, mode 100644. `test_ctrl_memory.py:111-112` has two blank lines |
| R884-8-F2: `ctrl_memory_bus.py` in no page | **CLOSED** | `TESTING.md:960-970` names it and the three older helpers. Each description matches its module's header |
| R884-8-R3: FR_NFR NFR-SCOUT-03 | **CLOSED** | `FR_NFR.md:357` cites 802.1AS-2020 B.2.3, "(a shall in the 2011 edition's B.2.3)". This matches the 17:07 ruling, item 2 |
| R884-8-R4: closed-loop receipt head | **CLOSED** | PR body "Validation" is at `83dbf50f`. `receipts/r9/closedloop/baseline.log` reads `HEAD 83dbf50f… porcelain 0`, 51 checks, 0 failures; `plants.log` is at the same head |
| R884-8-R5: "the then head" | **CLOSED** | PR body line 58 |
| R884-8-R6, R883-8-S4: two hard sentences | **CLOSED** | `gptp_mbx.c:34-35` and `ctrl_loop.c:261-262` read as proposed |
| R883-8-S5 / R884-8-S1: THE DRAIN's wait after full-due takes | **Taken.** The arithmetic is true | `ctrl_loop.h:619-620`; `GPTP_SOFTWARE.md:238`. `mailbox.yaml:1327` has `burst_per_interface: 7, refill_ms: 10`. `CTRL_LOOP_RX_PER_PASS` is 2 and `CTRL_LOOP_RX_PER_TICK_PASS` is 1 (`ctrl_loop.h:270,279`) |
| R883-8-S2: L29c literals | **Taken** | `due_c` and `due_d` come from `CTRL_LOOP_RX_PER_PASS`. `rev-rx-per-pass-3` passes |
| R883-8-S6: the EtherType's clause | **Taken** | `window_stimulus.py:18` cites 11.3.5, which `mailbox.yaml:1315` cites |
| R883-8-R1, R883-8-R2 (PR body) | **CLOSED** | Line 78 names 08:58 item 2 and 12:48 item 5. The R883-7-F4 row states the restore truly |
| R883-8-S1 / R884-8-S3, R883-8-S3, R884-8-S2, R884-8-S5 | Left optional, as the author states | Suggestions, not findings. R884-8-S2 is now covered by the comment |

**Judgement on R883-8-F2 (the kept statements).** Keeping both statements is acceptable.

- Removing either would change the gPTP images. That would re-open the measurement RULING-1707 closed, at `336ed581`, and would buy no behaviour.
- The comment now says exactly why each statement is inert.
- The equivalent mutant is disclosed as an invariant, not counted as a behavioural kill.

A reader no longer has to trace for a consumer.

**Ruling citations checked against issuecomment-7270139470:**

| Site | Cited | The ruling says | OK |
|---|---|---|---|
| `ctrl_loop.h:610` THE ADMISSION | 12:48 item 2, first lever | the admission lever | yes |
| `ctrl_loop.h:614-615` serve-last | 17:07 item 3 | "The order is serve-last" | yes |
| `ctrl_loop.h:624` no aging bound | 17:07 item 3 | "No aging bound is added" | yes |
| `gptp.c:55`, `test_gptp.cpp:274` udiv64 | 12:48 item 2, third lever | the work: 64-bit variable shifts leave the per-record path | yes |
| `ctrl_split_hot.txt:24-27`, `SPLIT_CONTROL_MEMORY.md:1202` unrelearned order | 12:48 item 4 | fixes apart from the merge and the relearn, none changing a plain image | yes; the text quotes the item and draws the inference itself, as R883-8-F1 allowed |
| `ctrl_memory.py:433`, `ctrl_memory_ledger.py:17`, `SPLIT_CONTROL_MEMORY.md:176` 65.5 | 08:58 item 2 | the platform 8x8/2if entry 65.0 → 65.5 | yes |
| `ctrl_memory.py:322-323`, `ctrl_memory_ledger.py:17-18`, `SPLIT_CONTROL_MEMORY.md:176` 59.0 | 12:48 item 5 | the size fixture 8x8/1if 58.5 → 59.0 | yes |
| `GPTP_SOFTWARE.md:203` two harts | 17:07 item 5, option (iii) | option (iii) applies in full | yes |

**Brief items (a) to (d):**

- **(a) No firmware image changed.** Reproduced for four images, three of them the gPTP images that compile every touched C file: identical across the two heads, and equal to the author's hashes. The C changes are comments only (the C diff was read in full).
- **(b) Coverage.** The delta touches no coverage-floor file: `coverage.ratchet` is unchanged. The author's `fw_coverage-check.log` at `83dbf50f` is PASS, 42 files: `ctrl_loop.c` 246/246 and 268/268, `gptp.c` 667/706 and 346/437, equal to the ratchet. No floor is lowered.
- **(c) RULING-1707 contingency (iii).** Unchanged. `GPTP_SOFTWARE.md:203-204` documents gPTP in firmware for two harts only. The PR body "Software gPTP needs the second hart" section is unchanged in substance, and no lever was tried.
- **(d) The pristine-code rule on every touched file.**
  - SPDX headers are present on every touched Python and C file. The module headers and docstrings agree with the code.
  - No dead code is added: the two inert statements are judged above.
  - No new source comment carries a lane label, a review round, a reviewer ID or a comment ID (checked by grepping the added lines).
  - The new `ctrl_loop.c:386-394` comment is long but each clause is true and needed. See SUGGESTION R883-9-S2 for the one gap in the bound sentence.

## Findings

### R883-9-F1 | MINOR | Tests | `sw/firmware/ctrl/test/test_port_loop.cpp:2177-2192` (L29c's held and no-clock cases); `sw/firmware/ctrl/test/loop_admission_mutants.py:75-76`; `sw/firmware/ctrl/loop/ctrl_loop.c:397`

**L29c's new cases claim "its due" but post one stated record, so a stated take given a cap short of its due passes.**

**Authority.**

- AGENTS.md section 6, `Tests`: "Each new test can fail for the defect it claims to detect".
- R884-8-F1's required outcome: the rule "given its due where the rotation zeroed the cap" gets a test that can fail.
- `ctrl_loop.h:615-617`: the stated channel is served "its due (THE TICK) and no more".

**Evidence.**

- Both new cases `post(1u, 0u, CTRL_LOOP_RX_PER_PASS + 1u)`: one ADP (stated) record. They then assert `due_c + "D"`.
- The assertion words are "the stated channel is given its due where the rotation zeroed the cap" and "…served at its due all the same".
- The plant `rev-cap-one` (`ctrl_loop.c:397` `l->rx_cap = due;` → `l->rx_cap = 1u;`) passes the port arm 56/56 (`receipts/admission-probe-logs/rev-cap-one.log`).
- With rx held, or with no clock, that plant takes one stated record a pass where the rule says two.
- The first L29c case does not catch it either: with a standing clock, the take passes the cap by reading the clock.
- So the test kills "no cap at all" (`admission-cap-not-given`) but not "the wrong cap", and the latter is the quantity its words assert.

**Impact.**

- Under held records (SRP's rebuild after a link change) and in a no-clock build, a regression that halves the gptp channel's take per pass would ship with the arm green.
- The THE DRAIN bound stated this round assumes that take: "taken at a due of two a pass" (`GPTP_SOFTWARE.md:238`).

**Required outcome.**

- L29c's held and no-clock cases post more stated records than the due, and assert that exactly the due is taken.
- The table gains the short-cap plant, caught on those words.

**Verification.**

- Proven feasible in `receipts/held-due-probe.txt`. In each case, `post(CTRL_LOOP_RX_PER_PASS + 1u, 0u, CTRL_LOOP_RX_PER_PASS + 1u)` with `EXPECT_EQ(probe.took, due_c + std::string(CTRL_LOOP_RX_PER_PASS, 'D'))`:
  - the head's code: 56/56 pass;
  - with `l->rx_cap = 1u` planted: both assertions fail on their own words.
- It is a test-only change, so no image moves. The idiom gates and `check_cpp_idiom` stay green.
- The table's count in `GPTP_SOFTWARE.md:283` goes to 15.

## Residue (wording only; no lens left unclean)

### R883-9-R1 | RESIDUE | Docs | live PR #966 body: the "### THE ADMISSION, as the header now states it" and "### The planted defects, all caught at `d4a29be5`" subsections

These sit under the "## Round 9" heading, but they describe the round-8 head. "`loop_admission_mutants.py` holds 12" is true at `d4a29be5`; the table holds 14 at `83dbf50f`.

**Exact fix:** add as the first line of "The planted defects" subsection: "At `83dbf50f` the table holds 14: these 12, `admission-gated-by-rotation` and `admission-cap-not-given` (Round 9 above)." Alternatively, move both subsections under "## Round 8".

### R883-9-R2 | RESIDUE | Docs | live PR #966 body, the Round 8 table, row "R883-7-F6"

The row still reads "the two design pages' citations take that anchor in the next commit | (owed)". This was done in `83dbf50f`.

**Exact fix:** change the commit cell to "`83dbf50f` (Round 9)".

### R883-9-R3 | RESIDUE | Docs | live PR #966 body, "No image changes in round 8", the memory table's `8x8-one-interface` row

"the ruling of 12:48" names no item.

**Exact fix:** "the ruling of 12:48, item 5".

### R883-9-R4 | RESIDUE | Docs | author packet `review-evidence/gptpsw-r1/author-r11/REPORT.md`, first paragraph

It opens with "**Round 8 (head `d4a29be5`)**" and has no round-9 statement. The round-9 identity claim is only in `HANDOFF.md`.

**Exact fix:** add "Round 9 (head `83dbf50f`): no firmware image changed (`receipts/r9/identity/`); the routes stand." Also check "Round 8 (head …)" against the round's last head, `140b5875`.

## Suggestions (optional)

- **R883-9-S1 | Tests.** Add `rev-cap-one`'s edit to `loop_admission_mutants.py` (for example `admission-cap-short`) with the strengthened L29c. Then the table records the kill that R883-9-F1's fix earns.
- **R883-9-S2 | Robustness, Docs.** `ctrl_loop.h:619-620` and `GPTP_SOFTWARE.md:238` bound THE DRAIN's wait for passes that take the stated channel's full due. A stated record refused by the admission (`ctrl_loop.c:224-225`) also ends its take with its bit kept. So `tier1_done` is false and THE DRAIN skips that pass too.
  - That is the "waits, its channel's bit kept" rule, applied to tier 2.
  - One clause would save the next reader the trace: "a stated record that waits on the admission holds THE DRAIN back for that pass as well, while the passes before it are full".
  - This is pre-existing behaviour, not a defect of the delta.

## Reviewer-owned lens ledger

| Lens | Status | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | CLEAN | Every 2026-11-29 citation in the delta against issuecomment-7270139470 (table above); `FR_NFR.md:357` against the 17:07 ruling, item 2; `window_stimulus.py:18` against `mailbox.yaml:1315`; the rate-bucket figures against `mailbox.yaml:1327`; contingency (iii) at `GPTP_SOFTWARE.md:203-204` and the PR body | R883-9 | `83dbf50ffd85ec357645e6d6291b97d26b6ebeb5` |
| RTL | CLEAN | `ctrl_loop.c:258-262,383-404` and `ctrl_loop.h:607-628`: comment-only, the claims traced through `service_rx` (`:190-245`), `rx_cap`'s writers and readers (`:175,383,397,403,414`) and `rev-stop-unread`; `gptp.c:55`, `gptp_mbx.c:34-35` comment-only; four ELFs byte-identical across `140b5875` and `83dbf50f` (`receipts/elf-*.txt`) | R883-9 | `83dbf50ffd85ec357645e6d6291b97d26b6ebeb5` |
| Robustness | CLEAN | The held and no-clock paths of the stated take (`ctrl_loop.c:197-205,395-404`); THE DRAIN's skip after a full-due take and its bucket bound (`ctrl_loop.h:615-620`, `GPTP_SOFTWARE.md:237-238`); the tier-2 cap read with and without a clock (`:414`). The code is correct on every path; the test gap is filed under Tests alone | R883-9 | `83dbf50ffd85ec357645e6d6291b97d26b6ebeb5` |
| Tests | **UNCLEAN** (R883-9-F1) | `test_port_loop.cpp:2105-2205` (L29c); `loop_admission_mutants.py`; 14/14 table mutants and 4 reviewer plants (`receipts/admission-probe.txt`); the strengthened-test proof (`receipts/held-due-probe.txt`); the author's `shard-1.log` (889 of 889) and closed-loop receipts at `83dbf50f` | R883-9 | `83dbf50ffd85ec357645e6d6291b97d26b6ebeb5` |
| Docs | CLEAN (four RESIDUE items) | `GPTP_SOFTWARE.md:203,231-240,283`; `SPLIT_CONTROL_MEMORY.md:176,1202`; `FR_NFR.md:357`; `TESTING.md:960-970`; `ctrl/README.md:481`; module headers of `tx_ring.py`, `suite_measure.py`, `loop_admission_mutants.py`, `ctrl_memory_*.py`; live PR body (35,893 B, updated 2026-11-30T10:21Z); `docs_check.py` 0 findings, `docs_inventory --check` OK (`receipts/docs_*.log`) | R883-9 | `83dbf50ffd85ec357645e6d6291b97d26b6ebeb5` |

Code that the delta does not touch keeps its prior lens verdicts.

## Real limits

- **Images.** I reproduced 4 of the author's 48 harness images. I did not rebuild the 9 `plat_ledger.py` images or the 1x1/1if `--sw-gptp` platform image; for those, the author's receipts stand.
- **Banks.** No full firmware-gate shard, CPU-budget leg, closed-loop campaign, Yosys or builder bank was run. For those, the author's receipts at `83dbf50f` are the evidence. The harness self-test log is an excerpt only: the binary log was not archived.
- **Standards text.** The 2020/2011 "should"/"shall" wording of 802.1AS B.2.3 is taken from the 17:07 ruling and the PR text. The standard text itself was not consulted.
- **Hosted evidence.** No hosted or act result is claimed.
- **Hardware.** Physical calibration was NOT RUN. No hardware or field result is claimed.

## Pending manager duties

- Publish this report.
- Carry R883-9-R1 to R883-9-R4 to the residue checklist.
- Validate the current-dev merge candidate at the merge turn: builder and native banks on `dev` `c4c59cfd` with source base `287bf06f`.
- Own the hosted and act acceptance of the exact head.
- Re-review the commit that answers R883-9-F1. It is test-only, so image identity should be re-proven by hash only.

R883-9 FINISHED
