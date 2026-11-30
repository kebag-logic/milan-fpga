[R884] NEGATIVE - exact head 40ef67f61eb3ba5953a274981d2ad09f21dc3e4f

# R884-7: external independent delta re-review of PR #966 (issue #884)

- **Head:** `40ef67f61eb3ba5953a274981d2ad09f21dc3e4f`, tree `d745015075a753b2dd88e327348e3ddc8bd008bb`.
- **Delta reviewed:** `e05f800a6ae3ae20ed616b58e4a36b1ceb6fd31d..40ef67f6`, seven commits: the merge `511018f5` of
  `dev-soft-core-optimisation` `287bf06f`, the relearn `d2df1a3f`, the levers `bfde88dd`, `e9e34621`, `336ed581`,
  the test `4a8b2004` and the document `40ef67f6`.
- **Order of work:** AGENTS.md, CONTRIBUTING.md, docs/README.md, issue #884 and its public rulings, the three
  rulings of 2026-11-29 in the author packet, then the diff and history, then the author-r9 packet. Prior public
  findings were read only after my own pass and findings were written down. No other reviewer's report of this
  round was read.
- **Result:** one BLOCKER and six MINOR are open, so all five lenses are unclean. Five RESIDUE items and four
  SUGGESTION items do not affect the verdict.

The contingency itself is taken honestly. The measurements reproduce from the raw grades, the documents and the PR
text claim no one-hart qualification, the plain images are unchanged, and THE SHARE is not moved. The verdict is
NEGATIVE for other reasons: a required gate is red at this head because of this PR, and the admission's tests,
documentation and two stated claims have gaps listed below.

## What was checked, in the order the round asked

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | Merge `511018f5`: conflicts keep both sides; the base's submodule pins | Holds. 17 conflicted files; each resolution keeps both sides. Five more files differ from the automatic merge: four carry the 28th CI worker, and `GPTP_SOFTWARE.md` carries the memory figures re-measured on the merge. Gitlinks equal `287bf06f`'s at the merge and at the head. | `receipts/merge-tree-automerge.txt`, `receipts/checkout-integrity.txt` |
| 2 | `d2df1a3f`: relearn by the recorded procedure; the 8x8 one-interface size fixture at 59.0 | Holds. Four windows, 325 learned, 7 dropped, 318 listed, 24 of them gPTP's; the header's four trace hashes equal the receipt's. 59.0 follows from 139,312 B on `declaring-outputs`, 48 B past 58.5. | author `relearn/learn.report`, `relearn/apply.txt`, `relearn/traces.sha256`, `memory/fixture-sizes-merge.txt`; `receipts/gates/ctrl_hot_check.log`, `test_ctrl_memory.log` |
| 3 | The levers | The divide is equivalent and its two named helpers are gone, but one runtime shift per Sync pair remains (F4). The admission behaves as stated on the arcs its tests name; four planted defects have no failing test (F3), and one consequence is neither documented nor tested (F2). `336ed581` changes no behaviour. | `receipts/gptp-rv32-shift-helpers.txt`, `receipts/admission-mutants.txt`, `receipts/probe-drain-after-stated.txt`, `receipts/port-arms-head.txt` |
| 4 | Plain images byte-identical to `d2df1a3f`'s; no plain ledger moved | Supported. The author's receipt lists 28 "identical" lines without hashes (S2). Independently: the only sources a plain image compiles that changed since `d2df1a3f` are `ctrl_loop.c` and `ctrl_loop.h`, and both preprocess to the same C tokens without the gPTP macros; the builders use no debug information. No plain ledger entry changes after `d2df1a3f`. | `receipts/plain-preprocess-identity.txt`; author `levers/plain-identity.txt` |
| 5 | The ruled bounds | THE SHARE stays 2,000 us (`ctrl_loop.c:246`). Held rows are at most +0.35484 ms above plain (cap 0.75). At 8x8/1if the gptp record is 9.55517 ms and the turnaround 0.24406 ms. At 8x8/2if the largest graded gptp record is 11.58121 ms, under 12 ms, but 24 of 110 groups are ungraded (F5). | `receipts/regrade-full-legs.txt` |
| 6 | The contingency | Reproduced: 2 of 391,945 work passes over THE SHARE at 8x8/1if (211,116 and 206,165 cycles, the gPTP adapter 75 cycles in each); 16 of 301,286 at 8x8/2if, up to 436,961 cycles, the same 16 in the plain image (367,125) and at `287bf06f` (402,523). No document or PR text claims a one-hart qualification. | `receipts/regrade-full-legs.txt` |
| 7 | Pristine rule and docs gates | The five docs gates pass. The Python idiom gate fails (F1). Readability and documentation findings are F6 and F7. | `receipts/gates/` |

## Findings

### R884-7-F1 | BLOCKER | Tests, Docs | `scripts/check_py_idiom.py` at the head; `sw/firmware/ctrl/test/ctrl_mutants.py:244` and eight modules | The Python idiom gate is red at this head, and this PR made it red

- **Authority:** `docs/development/CODE_QUALITY.md` Rule 12 ("New Python complies immediately"); `scripts/py_idiom.budget`
  (`long module = 10`, `over-long line = 0`, "every number may only go down"); AGENTS.md section 7 (required gates
  pass); the owner's rule of 2026-11-29 on scripts.
- **Evidence:**
  - `python3 scripts/check_py_idiom.py` at the head: rc 1, `long module 18 > ratchet 10` and
    `over-long line 1 > ratchet 0` (`receipts/gates/check_py_idiom.log`).
  - The hosted `docs-gates-0` job at this exact head fails at its step "Python idiom gate" with the same two lines.
    It is the one executed root failure; 66 other jobs were cancelled by fail-fast and the aggregates failed after
    it (`receipts/hosted-check-runs.txt`).
  - The same gate in a scratch clone: rc 0 at `287bf06f` (10 long modules); rc 1 at `511018f5` and `d2df1a3f`
    (17); rc 1 at `e9e34621` and the head (18, and the over-long line)
    (`receipts/gates/check_py_idiom-list-*.log`).
  - Seven modules stood at or under 1,000 lines on both sides and exceed it merged: `scripts/suite_shards.py`
    (1,006), `sw/litex/test_ctrl_memory.py` (1,001), and `tb/verilator/ctrl_service_budget/build.py` (1,012),
    `grade.py` (1,005), `run.py` (1,001), `scenario.py` (1,001), `selftest.py` (1,005). `e9e34621` takes
    `ctrl_mutants.py` from 996 to 1,004 lines and adds its line 244, 121 characters.
  - The author's gate tables list inventory, paths, style, em-dash and `docs_check`; the idiom gate is not among
    them.
- **Impact:** a protected hosted context is red at the merge candidate's source head, so no exhaustive hosted
  evidence exists at this head. The gate's rule is that the debt may only fall.
- **Required outcome:** the gate passes at the PR head with `scripts/py_idiom.budget` unchanged or lower, and the
  hosted docs job is green there.
- **Verification:** `python3 scripts/check_py_idiom.py` and its `--selftest` rc 0 at the new head; `--list` shows
  none of the eight modules; hosted `docs-gates` success on the exact head.

### R884-7-F2 | MINOR | RTL, Robustness, Tests, Docs | `sw/firmware/ctrl/loop/ctrl_loop.c:375-395`, `ctrl_loop.h:610-616` | A pass in which the stated channel takes its full due does not serve THE DRAIN, even when that take emptied the ring

- **Authority:** `ctrl_loop.h` THE TIERS ("tier 2 ... only once tier 1's takes left no record they would take") and
  the field's own definition, `ctrl_loop.h:692` ("ended on a limit, records left"); AGENTS.md section 6, RTL
  (default paths complete; stalls and latency understood).
- **Evidence:** the serve-last block calls `service_rx(l, ch, due, ...)`. A take that ends at `most` leaves the
  channel's `rx_left` bit set. In the rotation a second sweep finds the empty ring and clears it; the stated
  channel has no second look. So `tier1_done` is false at `:395`, and THE DRAIN's channel, the next whole pass's
  build and the round's order all wait a pass.
  - Probe (`scripts/probe_drain_after_stated.cpp.inc`, `receipts/probe-drain-after-stated.txt`): with two records
    of the stated channel and one of THE DRAIN's waiting and the clock still, the first pass takes `DD` and the
    drain record waits for the second pass. The same load with no stated cost takes `DDC` in one pass.
  - In a pass that dispatches a centisecond the due is one record, so any single gptp record defers THE DRAIN.
- **Impact:** SRP's records and the transmit build wait one pass behind every such gptp take. It is bounded, and the
  measured held rows stay under the ruled 0.75 ms. But `GPTP_SOFTWARE.md:241` attributes the rows' rise only to a
  record "that waits for a later pass"; a record that is taken has the same effect. No test asserts either way.
- **Required outcome:** the behaviour is either stated where the admission is defined and held by a test with a
  planted defect, or removed. A comment and a test move no measured byte; a code change re-opens the measurement.
- **Verification:** a loop test that fails when the behaviour is flipped; the header and `GPTP_SOFTWARE.md` say
  what a pass that serves the stated channel's due does to tier 2.

### R884-7-F3 | MINOR | Tests | `sw/firmware/ctrl/loop/ctrl_loop.c:375-389`, `sw/firmware/ctrl/gptp/gptp_mbx.c:207-210`, `tb/verilator/gptp_sw/Makefile:21` | Four planted defects in the admission survive every committed test

- **Authority:** AGENTS.md section 6, Tests ("each new test can fail for the defect it claims to detect"; "real
  integration wiring is tested where practical"); the round's item 3 ("each with a planted defect").
- **Evidence** (`scripts/admission_mutants.py`, `receipts/admission-mutants.txt`): the two committed mutants are
  caught. These are not, with the port arm at 55 of 55:
  - `served-while-first-left-records`: the `open` guard removed, so the stated channel is served although tier 1's
    first channel left records;
  - `served-past-its-due`: `due` replaced by `CTRL_LOOP_DRAIN_RECORDS`, so the take is not held to its due;
  - `cap-not-restored`: `l->rx_cap = cap` removed;
  - `attach-states-no-cost`: `ctrl_loop_set_rx_cost(l, MBX_CH_GPTP, GPTP_MBX_RECORD_US)` removed. No arm builds
    `gptp_mbx.c` with the admission, and no test or mutant names `GPTP_MBX_RECORD_US` or the call.
  - The closed loop builds `ctrl_loop.c` and `gptp_mbx.c` without the gPTP macros, so its 48 scenarios and 14
    plants run the loop without the admission. The handoff says so; the PR body does not (R5).
  - Branch coverage is 268 of 268. That shows the arcs run, not that an assertion depends on them.
- **Impact:** "its due", the first channel's precedence and the only production binding of the admission can
  regress with every gate green. The measurement that would notice is reported, not held.
- **Required outcome:** each of the four defects fails a committed test on its own words, and the gPTP adapter is
  tested as a gPTP image builds it.
- **Verification:** the four plants in `ctrl_mutants.py` or the gPTP arm's table, each caught; the firmware gate's
  self-test green.

### R884-7-F4 | MINOR | Conformance, Docs | `sw/firmware/ctrl/gptp/gptp.c:556`, `docs/design/GPTP_SOFTWARE.md:236`, `sw/firmware/ctrl/plat/ctrl_split_hot.txt:21-22,38-39` | One runtime variable shift per Sync pair remains, and two statements about the runtime shifts are no longer true

- **Authority:** the ruling of 2026-11-29 12:48, lever 3 ("take the 64-bit variable shifts out of the per-record
  path"); `bfde88dd`'s subject and `GPTP_SOFTWARE.md:236` ("no record calls the runtime's variable shifts").
- **Evidence** (`scripts/gptp_rv32_undefined.py`, `receipts/gptp-rv32-shift-helpers.txt`, the pinned RV32 compiler
  and the image's flags): at `d2df1a3f` `gptp.o` calls `__lshrdi3` and `__ashldi3` from `udiv64` and `__ashrdi3`
  from `slave_try_pair`. At the head the first two are gone and `__ashrdi3` remains. Its source is
  `ticks >>= -log_sync` at `gptp.c:556`, run for each Sync and Follow_Up pair.
  - `ctrl_split_hot.txt:38-39` still says of `__lshrdi3` and `__ashldi3` "only the images built with gPTP link
    it". After `bfde88dd` no image does. `:21-22` says "Each list is learned so at the head it ships with"; the
    list was learned on `d2df1a3f`'s tree, before both firmware levers.
- **Impact:** the remaining call is cheap and moves no bound. The statements overstate the lever and leave the
  hot list's record describing an earlier tree.
- **Required outcome:** either the shift at `:556` leaves the runtime too, or the document, the comment at
  `gptp.c:51-55` and the PR body say what remains. The hot list's two `Dropped` reasons and its "learned at the
  head" sentence state what is true at the head, without reordering an entry.
- **Verification:** the probe above on the new head; `ctrl_hot.py --check` with 318 entries in the same order and
  the same four trace hashes; plain ELFs unchanged.

### R884-7-F5 | MINOR | Conformance, Docs | `docs/design/GPTP_SOFTWARE.md:208,217,295` (the refusal at `:256`); author `full/grade-8x8.txt` | The 8x8/2if gptp record figure and its 12 ms check cover 86 of 110 groups

- **Authority:** the ruling of 2026-11-29 17:07 ("at 8x8/2if a gPTP record > 12 ms (starvation check)"); the
  round's item 6 (the contingency reported honestly).
- **Evidence:** the 8x8/2if leg grades 86 groups. The 24 `backlog-adp@verify` groups are refused and carry no
  gptp probe (`results.json` holds none of their `service.gptp.last` rows). At 8x8/1if the leg's largest gptp
  record, 9.55517 ms, is in exactly that family (`backlog-adp@verify-7`). So 11.581 ms is the largest of the
  graded windows, not of the leg (`receipts/regrade-full-legs.txt`).
- **Impact:** the document states the refusal at `:256`, but gives 11.581 ms as the leg's figure at `:208`, `:217`
  and `:295`, and the starvation check is not shown for the family that is worst at one interface.
- **Required outcome:** the figure is stated as the largest over the 86 graded groups wherever it appears, with the
  24 windows named as unmeasured for it, in the document and the PR body; or the windows are measured.
- **Verification:** the three places and the PR table carry the qualifier, or a receipt grades the verify windows
  at 8x8/2if under 12 ms.

### R884-7-F6 | MINOR | RTL | `sw/firmware/ctrl/loop/ctrl_loop.c:222,361-365,378-388` | The admission's code costs a reader more than it needs to

- **Authority:** the owner's rule of 2026-11-29 ("no clever tricks"; "readable over short"; readability is a real
  finding).
- **Evidence:**
  - `:361-365`: an `#ifdef` splits an `if` condition, so the plain and gPTP builds read as two different
    statements, and the committed mutant has to quote three preprocessor lines to find it.
  - `:378-388`: `l->rx_cap` is overwritten with `due` to steer `service_rx`, then restored from `cap`. The callee's
    limit, its clock path and its backlog rule all read that field, so the reader must trace three uses to see
    what the swap does. The restore has no test (F3).
  - `:222`: `now = k >= l->rx_cap ? now : l->clock(...)` reuses the earlier read or reads again; the reason is in
    the test's comment, not here.
- **Impact:** the loop is the firmware's scheduler; its next editor has to rebuild this by hand.
- **Required outcome:** each of the three reads plainly where it stands, with the reason in the source. A change
  that keeps a plain build's token stream and the gPTP image's object code moves no measurement; otherwise the
  measurement is owed again.
- **Verification:** re-read at the new head; the plain preprocess probe IDENTICAL; the loop's mutants caught.

### R884-7-F7 | MINOR | Docs | `sw/firmware/ctrl/README.md:481-482` | The arms table does not say that `port` now tests the loop with the admission and `portable` is the only arm on the plain loop

- **Authority:** AGENTS.md section 6, Docs ("changed contracts are reflected in authoritative docs"); the owner's
  rule of 2026-11-29 on documentation.
- **Evidence:** `ctrl_arms.py:28-38` builds the `port` arm with `-DCTRL_LOOP_ADMISSION` since `e9e34621`. The
  README's `port` row lists every loop rule the arm tests and not THE ADMISSION (L29, L29b). Its `portable` row
  says only that the arm proves the portable fallback. The split is stated in `ctrl_arms.py` and the PR body alone.
- **Impact:** a reader of the authoritative table cannot tell which arm stands for the images that ship, or that
  the admission has tests.
- **Required outcome:** both rows say what each arm builds and tests.
- **Verification:** the two rows at the new head; `check_doc_style.py` and `docs_check.py` green.

## Residue (wording only; no lens left unclean)

| ID | Where | Exact fix |
|---|---|---|
| R884-7-R1 | `sw/litex/ctrl_memory_ledger.py:6` | "lets four images plan past" becomes "lets seven images plan past"; the ledger holds seven and `SPLIT_CONTROL_MEMORY.md:132` says seven. |
| R884-7-R2 | `sw/firmware/ctrl/plat/ctrl_split_hot.txt:8-9` | Drop "issuecomment-7084113326" and keep "#884's ruling of 2026-11-22". The base's file names no comment ID; `d2df1a3f` writes this one back. This narrows R884-3-R1 / R883-3-R1 from three IDs to one. |
| R884-7-R3 | `docs/design/GPTP_SOFTWARE.md:200,216` against `tb/verilator/ctrl_service_budget/README.md:565`, `scenario.py:99`, `sw/firmware/ctrl/test/test_gptp.cpp:1234`, `docs/reference/STRICTER_READINGS.md:109` | The same 10 ms is cited as IEEE 802.1AS-2020 B.2.3 in one document and 802.1AS-2011 B.2.3 in four other places. Name one edition in all, or write "IEEE 802.1AS-2020 B.2.3 (B.2.3 in the 2011 edition too)" at `:200`. At `:200` "a time-aware system's" is the 2011 edition's term. I could not open the standard's text here. |
| R884-7-R4 | PR body, the block that opens "At `631dc544`, with the executable sources and layout of final head `165476c7`" | Add as its first line: "Superseded by Round 5 below: measured before `287bf06f` was merged; at the head the gPTP points are reported, not held." Its "All seven held 8x8/1if rows pass" and "59/64 RAMB36 ... 62 RAMB36" are that earlier head's. |
| R884-7-R5 | PR body, "Validation" and the `bfde88dd` bullet | After "the closed loop 48/48, 14/14 plants" add "(the closed loop builds the loop without the admission)", as the handoff states. |

Retained from earlier rounds, unchanged by this delta: **R883-4-R1** (the unmet 100 % target of `gptp.c` not
stated as owed, PR body and `sw/firmware/gtest/README.md:237-240`), **R883-4-R2**
(`aecp_face_mutants.py:3-9` docstring), **R883-4-R3** (`test_unit_driver.cpp:157`, `valid[21]`).

## Suggestions (optional)

| ID / lenses | Suggestion |
|---|---|
| R884-7-S1 / Tests, Docs | `sw/firmware/gtest/coverage.ratchet` still records `ctrl_loop.c` at 203/203 and 216/216 and `gptp.c` at 665/704, while the author's receipt at `4a8b2004` measures 245/245, 268/268 and 667/706. The gate compares fractions and passes; `fw_coverage.py --write` would make the record, and `gtest/README.md:238-239`, state the head's totals. |
| R884-7-S2 / Tests | `levers/plain-identity.txt` lists 28 "identical" lines. A SHA-256 beside each ELF, at `d2df1a3f` and at the fix head, would let a reader check it without a rebuild. |
| R884-7-S3 / Robustness | `ctrl_loop_set_rx_cost` accepts any cost. A cost at or over THE SHARE would never admit a record, and the kept bit would then hold THE DRAIN back in every pass. A `_Static_assert` beside `GPTP_MBX_RECORD_US` would close it. The ruling of 17:07 rules out an aging bound, so this is only about the constant. |
| R884-7-S4 / Docs | `gptp_mbx.h:51-54` states the cost from one group at 8x8/1if measured at `d2df1a3f`, before the divide got cheaper. Saying it is an upper bound kept from that head would save a reader the question. |

Earlier suggestions (R883-1-S2 to S5, R883-2-S1, R883-4-S1, R883-5-S1 and S2, R883-6-S1) are untouched by the
delta and stay optional.

## Prior findings at this head

| Prior finding | Disposition | Basis |
|---|---|---|
| R884-1-F1 to F5, R884-2-F1, R884-3-F1 | RESOLVED, retained | Their causes are in `KL_mbx_cdc.sv` and `gptp.c`'s protocol paths. The delta changes neither: `git diff e05f800a..40ef67f6` touches `gptp.c` only in `udiv64` (`:48-70`) and no file under `hdl/milan/mailbox`. |
| R883-1-F1 to F3, R883-2-F1, R883-3-F1 and F2, R883-4-F1, R883-5-F1 | RESOLVED, retained | As their last rounds recorded; the delta touches none of their artifacts. The ledger figures R883-3-F1 and R884-3-F1 concerned were re-measured on the merge and agree between `ctrl_memory.py`, `ctrl_memory_ledger.py` and `SPLIT_CONTROL_MEMORY.md:136-144` (`test_ctrl_memory.py` rc 0). |
| R884-3-R1 / R883-3-R1 (comment IDs in the hot list) | NARROWED, retained as R884-7-R2 | Three IDs then, one now. |
| R883-4-R1, R2, R3 | RETAINED | See Residue. |

## Independent checks run in this round

| Check | Result | Receipt |
|---|---|---|
| Automatic re-merge of `e05f800a` and `287bf06f`, compared with `511018f5` | 17 conflicts; resolutions read file by file | `receipts/merge-tree-automerge.txt` |
| Author packet against `MANIFEST.json` | 435 of 435 files match | `receipts/author-r9-manifest-check.txt` |
| Ruled figures recomputed from the raw group grades | all reproduce | `receipts/regrade-full-legs.txt` |
| `port` and `portable` arms at the head | 55 and 53 tests pass | `receipts/port-arms-head.txt` |
| Committed admission mutants and four reviewer plants | 2 caught, 4 survive | `receipts/admission-mutants.txt` |
| THE DRAIN after the stated channel's due | deferred a pass | `receipts/probe-drain-after-stated.txt` |
| Plain build's C tokens, `d2df1a3f` against the head | IDENTICAL; the control with the macro DIFFERENT | `receipts/plain-preprocess-identity.txt` |
| `gptp.o` for RV32, runtime shift helpers | `__ashrdi3` remains | `receipts/gptp-rv32-shift-helpers.txt` |
| `check_doc_style`, `docs_check`, `check_doc_paths`, `docs_inventory --check`, `check_em_dash --base 287bf06f` | rc 0 each | `receipts/gates/` |
| `test_ctrl_memory.py`, `suite_shards.py --selftest`, `ctrl_hot.py --check` and `--self-test`, `check_cpp_idiom`, `check_sh_idiom` | rc 0 each | `receipts/gates/` |
| `check_py_idiom.py` at the head, and at `287bf06f`, `511018f5`, `d2df1a3f`, `e9e34621` | rc 1 at the head; rc 0 only at `287bf06f` | `receipts/gates/check_py_idiom*.log` |
| Hosted check runs at the exact head | 11 success, 15 failure, 66 cancelled, 1 skipped; root failure `docs-gates-0` | `receipts/hosted-check-runs.txt` |
| Clone restored | tracked bytes, modes, index and six gitlinks equal the head's | `receipts/checkout-integrity.txt` |

## Lens results

```text
[R884] BLOCKER Tests, Docs — scripts/check_py_idiom.py; ctrl_mutants.py:244 — R884-7-F1, the Python idiom gate red at the head
[R884] MINOR RTL, Robustness, Tests, Docs — ctrl_loop.c:375-395 — R884-7-F2, THE DRAIN deferred after the stated channel's due
[R884] MINOR Tests — ctrl_loop.c:375-389; gptp_mbx.c:207-210 — R884-7-F3, four planted defects survive
[R884] MINOR Conformance, Docs — gptp.c:556; GPTP_SOFTWARE.md:236; ctrl_split_hot.txt:21-22,38-39 — R884-7-F4, a runtime shift remains and two statements are stale
[R884] MINOR Conformance, Docs — GPTP_SOFTWARE.md:208,217,295 — R884-7-F5, the 8x8/2if record figure covers 86 of 110 groups
[R884] MINOR RTL — ctrl_loop.c:222,361-365,378-388 — R884-7-F6, readability of the admission
[R884] MINOR Docs — sw/firmware/ctrl/README.md:481-482 — R884-7-F7, the arms table
```

## Reviewer-owned ledger

| Lens | CLEAN/UNCLEAN | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | UNCLEAN (F4, F5) | Issue #884 and its rulings; the three rulings of 2026-11-29; `ctrl_loop.c:246` (THE SHARE); `GPTP_SOFTWARE.md:196-300`; `gptp.c:48-70,556`; the raw grades of both full legs, the plain legs and the base's; the PR body's Round 5 | R884-7 | `40ef67f61eb3ba5953a274981d2ad09f21dc3e4f` |
| RTL | UNCLEAN (F2, F6) | `ctrl_loop.c:184-244,296-429`; `ctrl_loop.h:606-710`; `gptp_mbx.c:196-212`; `gptp_mbx.h:51-55`; `gptp.c:48-70`; the merge's `tb_split_top.sv`, `sim_split.cpp`, `milan_soc.py` resolutions; gitlinks at the merge and the head | R884-7 | same |
| Robustness | UNCLEAN (F2) | `ctrl_loop.c:218-227,375-405` under a still clock, a short share, no clock, and the first channel or THE DRAIN's channel stated; `ctrl_loop_set_rx_cost`'s bound; the drain probe | R884-7 | same |
| Tests | UNCLEAN (F1, F2, F3) | `test_port_loop.cpp:1949-2104`; `test_gptp.cpp:274-301`; `ctrl_arms.py:28-38,49-65`; `ctrl_mutants.py:239-246`; `tb/verilator/gptp_sw/Makefile:21-23`; the author's shard, coverage and plant receipts; the idiom gate at five commits; hosted check runs | R884-7 | same |
| Docs | UNCLEAN (F1, F2, F4, F5, F7) | `GPTP_SOFTWARE.md` and `SPLIT_CONTROL_MEMORY.md` deltas; `sw/firmware/ctrl/README.md:155-160,253-256,481-482`; `ctrl_split_hot.txt:1-50`; `CI_WORKFLOWS.md`, `TESTING.md`, `RUNNING_TESTS.md` worker counts; the PR body; the five docs gates; the source-comment rule over 709 added non-document lines | R884-7 | same |

No lens is covered clean by this round, and none is carried from an earlier round: the delta changes artifacts in
every lens's scope.

## Real limits

- **No manager source bank ran at this head**, and none is claimed or inferred. Source-head execution evidence is
  the author's published receipts, which I verified against the manifest and spot-checked.
- **I built no RV32 image.** The 28-ELF identity is supported by the token probe and the unchanged builders, not
  by a rebuild. The claim that no image links `__lshrdi3` or `__ashldi3` is checked on `gptp.o` alone.
- **I ran no CPU-budget leg, closed loop, firmware gate shard, Vivado route or Yosys job.** The full-leg figures are
  recomputed from the author's raw grades, which stand at `336ed581`; the two later commits change one test file
  and one document.
- **Hosted evidence at this head is one executed failure and its cancellations.** No exhaustive Verilator or Yosys
  shard completed here.
- **The routes** (three directives at 8x8/1if, one at 1x1/1if at +0.023 ns, under #818's floor) were read from the
  author's report only. The 1x1/1if route is an open owner or manager decision, stated as such by the author.
- **Physical calibration NOT RUN.** Nothing here is hardware proof. Software gPTP is not qualified on one hart, by
  the document's own statement.
- **Standards text** was not available to me; R884-7-R3 is about consistency between the tree's own citations.
- **8x8/2if** has 111 stated-cost lines in the gPTP leg against 62 in the base's eight-group subset. The runs
  differ in groups, so I draw nothing from the difference.

## Pending manager duties

- Hosted and act acceptance at the next head; `docs-gates` must be green there (F1).
- The current-dev merge candidate's builder and native banks at the merge turn (source base `287bf06f`, live dev
  `c4c59cfd`), with receipts linked on the PR.
- The residue checklist: R884-7-R1 to R5, and R883-4-R1 to R3.
- The 1x1/1if route decision, and the composition review item the ruling of 12:48 flagged (`KL_ctrl_split`
  equivalence, 698 of 1,008 points proven).
- A re-review of the corrected head: this round's findings are not approval of their fixes.

R884-7 FINISHED
