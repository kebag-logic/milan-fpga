# HANDOFF: PR #966 (#884), round 10: R883-9-F1 closed, the 1x1/1if route best of three at the head

**Status: REVIEW READY at `80893b97` (2026-11-30 13:30 CET).** R883-9's one finding is closed at its cause, its probes
re-run at the head, and the 1x1/1if route meets #818's floor on the best of three directives (ExtraTimingOpt, +0.078 ns).
ETA: none; nothing of this lane is running. No push, no post.

**Head `80893b97` on `884-gptp-firmware`**, one local commit on the pushed `83dbf50f`, tree clean, not pushed. It is test
only: `test_port_loop.cpp`, `loop_admission_mutants.py`, and the count in `GPTP_SOFTWARE.md`'s verification table.
**No firmware image changed** (`receipts/r10/identity/`): the 48 harness images, the 9 `plat_ledger.py` images and the
1x1/1if `--sw-gptp` platform image (`e8e2a49f...5366b749`) are byte-identical to round 9's. RULING-1707 stands; no
lever was tried.

## R883-9

| Finding | Severity | Disposition | Evidence (`receipts/r10/`) |
|---|---|---|---|
| R883-9-F1: L29c's held and no-clock cases post one stated record, so a cap short of the due passes (Tests) | MINOR | **Fixed, test only.** Each case posts `CTRL_LOOP_RX_PER_PASS + 1` stated records and expects exactly the due taken (`due_c + due_d`). The short cap is planted as `admission-cap-short` (R883-9-S1), caught on "L29c the stated channel is given its due where the rotation zeroed the cap"; the no-clock case fails on its own words with it too. `GPTP_SOFTWARE.md` counts 15 | `plants/admission_plants-pre.log` (port 56/56, portable 53/53, 15/15 caught); `probes/admission-probe.txt`; `probes/held-due-probe.txt`; `gates/shard-1.log` (890 of 890) |
| R883-9-R1 to R883-9-R3 (live PR body) | RESIDUE | Exact edits in `PR-BODY-delta.md`, "For the live PR body, round 10", items 1 to 3 | |
| R883-9-R4 (author packet `REPORT.md`) | RESIDUE | `REPORT.md` opens with a statement per round: round 8 over `d4a29be5` to `140b5875` (`140b5875` touches only the coverage ratchet and its README), round 9 at `83dbf50f`, round 10 at `80893b97` | |
| R883-9-S2 | SUGGESTION | Not taken (optional; pre-existing behaviour, unchanged) | |

## The 1x1/1if route, best of three at `80893b97` (`receipts/r10/route/`, `REPORT.md`)

Serial, one slot (`vivado-slot.sh`, `VIVADO_MIN_GB=35`, slot 0), clean clone at the head, the gating recipe, the prep's
image `e8e2a49f...` (the round-8 route's). 12:06 to 13:20.

| Directive | LUT | FF | BRAM tiles | DSP | WNS / WHS, worst corner | #818's floor |
|---|---:|---:|---:|---:|---|---|
| AltSpreadLogic_high | 27,187 | 37,748 | 82 | 7 | +0.023 / +0.036 ns | not met (as at `336ed581`) |
| **ExtraTimingOpt** | 27,186 | 37,748 | 82 | 7 | **+0.078 / +0.036 ns** | **met at every corner, 0 failing endpoints; the best of three** |
| ExtraPostPlacementOpt | 27,213 | 37,748 | 82 | 7 | +0.001 / +0.036 ns | not met |

The worst setup path is the same datapath reset fanout at every directive (`FDPE_3` into `aaf_packetizer`, no logic
level), with no gPTP or mailbox cell on it. The kept bitstream for the 1x1/1if B image is ExtraTimingOpt's,
`66f52b79...cbba6814` (scratch `rt10/out/keep/`). The 8x8/1if routes at `336ed581` stand (image unchanged).

## Gates at `80893b97` (clean clones `r10/h10`, `c/s0`..`c/s3`, `rt10/clone`)

| Gate | Result | Receipt (`receipts/r10/`) |
|---|---|---|
| Image identity: 48 harness, 9 `plat_ledger`, the 1x1/1if `--sw-gptp` platform image | all identical to round 9 | `identity/` (`harness-diff-vs-83dbf50f.txt` empty), `route/prep-*.log` |
| Admission plants (lane tree, the commit's content) | port 56/56, portable 53/53, 15/15 caught by name | `plants/admission_plants-pre.log` |
| R883-9's `admission_probe.py` (unedited) | 20/20 as expected: baseline, 15 table, `rev-cap-one` caught, `rev-gate-both` caught, `rev-stop-unread` passes (equivalent), `rev-rx-per-pass-3` L29c unaffected | `probes/admission-probe.txt`, `probes/admission-probe-logs/` |
| R883-9's `held_due_probe.py`, its head runs (`held_due_head.py` calls the probe's own `one()`; its strengthened runs patch the fixture the head now holds) | head test: clean 0 failures; cap of one 2 failures, each case's own words | `probes/held-due-probe.txt`, `held_due_head.py` |
| Firmware gate, four shards | 4/4 rc 0; shard 1's table 890 of 890 caught | `gates/shards.log`, `gates/shard-*.log` |
| `fw_coverage` self-test 29/29, `--check` PASS (42 files; `ctrl_loop.c` 246/246, 268/268; `gptp.c` 667/706, 346/437) | PASS | `gates/coverage/`, `gates/gates_head.txt` |
| `load_grade --check`, `egress_ledger --selftest` (18), `plat_ledger --self-test` (0 findings) | PASS | `gates/gates_head.txt`, `identity/plat_ledger-selftest-80893b97.log` |
| Docs (inventory, paths, style, em-dash 0 over 622 lines, TOC, anchors, docs_check), `check_gptp_docs`, py idiom (and 54/54 self-test), cpp, sh idiom | rc 0 | `gates/docs-idiom-80893b97.txt` |
| Clone and lane integrity | every clone at `80893b97`, 0 modified; lane clean, fsck clean, pins unchanged | `gates/clone-integrity.txt` |

Carried from `83dbf50f` (nothing in their scope changed): the closed loop, the harness self-test, the boundary gate,
`check_sv_idiom`, `suite_shards`, `ci_gate_workflows`, `test_suite_cancellation`, `test_ctrl_memory`, `ctrl_hot`.

## For the manager

- Apply the live PR body edits (`PR-BODY-delta.md`, "For the live PR body, round 10", items 1 to 5), push `80893b97`,
  and queue R883's re-review of it. The changed lens is Tests (L29c, the table), and Docs by one count; image
  identity is proved by hash.
- The 1x1/1if route no longer needs a decision: ExtraTimingOpt meets the floor. `REPORT.md` and `RUNBOOK-bench.md`
  carry it.
- Unchanged and still yours: the hosted exhaustive contexts and the act replica at the head; the current-dev merge
  candidate; the composition review items; owed before the line merges onward (#872): the `gptp.c` coverage gap, the
  census shape for the software build, the qualification on a two-hart image.

## Scratch

`$VALIDATION_STORAGE/gptpsw-int` at 6.1 GB. Round 10 removed its probe, identity and plant build trees through
`logged-rm.sh`. The three routes left no checkpoint or run directory to remove; their bitstreams and reports are also
copied to `rt10/out/keep/`. Clones at the head: `r10/h10`, `rt10/clone`, `c/s0`..`c/s3`.

# Round 9 (history): both NEGATIVE reviews of `140b5875` answered

**Status: REVIEW READY at `83dbf50f` (2026-11-30 11:20 CET). Every finding of R883-8 and R884-8 is answered at its cause; every gate the delta touches passes.**
ETA: none; nothing of this lane is running. No push, no post.

**Head `83dbf50f` on `884-gptp-firmware`**, one new local commit on the reviewed `140b5875`, tree clean, not pushed.
No post was made. The manager publishes: the live PR body edits are in `PR-BODY-delta.md`, "For the live PR body".

**No firmware image changed in round 9.** In a clean clone at `83dbf50f`, every image is byte-identical to round 8's
(`receipts/r9/identity/`): the 48 the harness links (eight arms, three points, plain and gPTP), the 9
`plat_ledger.py` builds, and the 1x1/1if `--sw-gptp` platform image (`e8e2a49f...5366b749`, the routed bitstream's
firmware). The C changes are comments only. So the measurement at `336ed581` (the full legs, the held rows, the plain
identity, the routes) still stands for the head, and RULING-1707's contingency (iii) is unchanged. No lever was tried.

## Every finding of R883-8 and R884-8

| Finding | Severity | Disposition | Evidence (`receipts/r9/`) |
|---|---|---|---|
| R884-8-F1: two live place rules untested (Tests) | MINOR | **Fixed, test only.** L29c gains two cases: records held to their cap (`rx_held`), so the rotation zeroes the cap and the stated take must still be given its due; and no clock, so the rotation stops at its cap with a record left and the stated channel must still be served (only tier 1's first channel gates it). Two plants in the table, `admission-cap-not-given` and `admission-gated-by-rotation`, each caught on its own words. The dead store `rx = probe.rx` is gone | `plants/admission_plants.log` (port 56/56, portable 53/53, 14/14 caught); `probes/r884_admission_plants.log`: `rv-cap-not-given` and `rv-open-after-rotation` CAUGHT |
| R884-8-F2: `ctrl_memory_bus.py` in no page (Docs) | MINOR | `TESTING.md` names it, and the three older helpers (R883-8-S7) | docs gates |
| R883-8-F1: misattributed and date-only rulings (Conformance, Docs) | MINOR | Every 2026-11-29 citation in the tree names its ruling by time and item (list in `PR-BODY-delta.md`); the hot list's licence to run unrelearned is 12:48 item 4, and the text says what that item says | `git grep "2026-11-29"` at the head |
| R883-8-F2: the restore and the stop no behaviour reads (RTL, Tests, Docs) | MINOR | **Comment-only**, as the finding allows: the comment states that the take's `most` is its cap so `stop` is never read, and that the restore keeps `rx_cap`'s meaning though nothing after reads it differently today. L29c's assertion and `admission-cap-not-restored` are labelled an invariant, not a behaviour (test comment, table docstring and row comment, `GPTP_SOFTWARE.md` verification table). Removing the statements would change the gPTP images and re-open the measurement | `identity/` (all images identical) |
| R883-8-F3: leftovers in the new modules (Tests, Docs) | MINOR | `tx_ring.py` docstring says frame; `suite_measure.py` shebang gone, SPDX lines added (R884-8-S4); two blank lines in `test_ctrl_memory.py` | `gates/head-gates.txt` |
| R883-7-F6 / R884-8-R1: the pages' anchors | MINOR / RESIDUE | Both pages link `issuecomment-7270139470`, each citation with its time and item (five citations) | docs gates |
| R884-8-R2 | RESIDUE | Header: "(the 17:07 ruling, item 3)" for no aging bound, and serve-last cited to 17:07 item 3 | |
| R884-8-R3 | RESIDUE | `FR_NFR.md` NFR-SCOUT-03: 802.1AS-2020 B.2.3, the 2011 shall noted | |
| R884-8-R6, R883-8-S4 | RESIDUE / SUGGESTION | The two sentences reworded | |
| R883-8-R1, R883-8-R2, R884-8-R4, R884-8-R5 | RESIDUE | Live PR body: exact edits in `PR-BODY-delta.md` items 1 to 4 (the closed loop now ran at the head, in a clean clone) | `closedloop/` |
| Suggestions done | | R883-8-S2 (L29c's literals derived), S5 and R884-8-S1 (THE DRAIN's wait bounded by the gptp bucket, header and page), S6 (EtherType clause), S7 | |
| Suggestions not done | | R883-8-S1 / R884-8-S3 (tighter static assertion), R883-8-S3 (top-channel unit case; the closed loop kills that plant), R884-8-S2 (covered by F2's comment), R884-8-S5 (`run.main`'s joined import) | |

Reviewer plants that still pass the `port` arm, each known and stated: `rv-stop-is-drain-clock` and
`own-take-stop-zero` (the stop is never read: equivalent, now said in the comment); `own-last-skips-top-channel`
(the image's top channel; killed by the closed loop, see below); `rv-admits-unstated` fails L11, L23 and L23b, not an
L29 assertion, as R884-8 found.

## Gates at `83dbf50f` (clean clone `c/h9`, unless named)

| Gate | Result | Receipt (`receipts/r9/`) |
|---|---|---|
| Image identity: 48 harness + 9 `plat_ledger` + the 1x1/1if `--sw-gptp` platform image, against round 8 | all identical | `identity/` |
| Admission plants (lane tree, the commit's content) | port 56/56, portable 53/53, 14/14 caught by name | `plants/admission_plants.log` |
| R884-8's plant probe; R883-8's plant probe (port, portable, gptp 64/64 unplanted) | as stated above | `probes/r884_admission_plants.log`, `probes/r883_admission_plants.log` |
| Static assertion plant | 400u and 1999u build, 2000u refused | `probes/static_assert_plant.txt` |
| Docs: inventory, paths, style, em-dash (0 over 622 added lines), TOC, anchors, docs_check | rc 0 | `gates/docs-idiom-83dbf50f.txt` |
| `check_py_idiom` (over-long 0, long module 10/10) and `--selftest` 54/54; cpp, sh, sv idiom | rc 0 | same, `gates/head-gates.txt` |
| `suite_shards --selftest`, `ci_gate_workflows --check`, `test_suite_cancellation`, `test_ctrl_memory`, `ctrl_hot --check` (318 entries) and `--self-test` | PASS | `gates/head-gates.txt` |
| `plat_ledger --self-test` | PASS, 0 findings | `identity/plat_ledger-selftest-83dbf50f.log` |
| `fw_coverage` self-test 29/29, `--check` PASS (42 files; `ctrl_loop.c` 246/246, 268/268; `gptp.c` 667/706, 346/437, unchanged) | PASS | `gates/coverage/` |
| `load_grade --check`, `egress_ledger --selftest` (18 mutants) | PASS | `gates/gates_head.txt` |
| gPTP closed loop at the head: baseline (51 checks), `make mutants` | PASS; 15/15 killed | `closedloop/` |
| Firmware boundary gate (`--selftest`, without and only Verilator) | PASS, both legs | `gates/boundary/` |
| CPU budget harness `run.py --self-test` | 0 failures, rc 0 (about 72 min at host load 60 to 110) | `gates/harness-selftest.txt`, `.log.zst` |
| Firmware gate, four shards (`--self-test --shard k/4`) | 4/4 rc 0, no escape; shard 1's control table 889 of 889 caught (887 + the 2 new) | `gates/shards.log`, `gates/shard-*.log` |
| R883-8's closed-loop campaign | 15/15 table plants and `own-stated-top-channel-skipped` killed; its `own-stated-none` does not compile (the plant leaves `stated()`'s parameters unused), as R883-8 reported | `probes/r883_closedloop.log` |
| R884-8's closed-loop plants | baseline PASS; the adapter's three cost plants killed; `rv-cap-not-given` and `rv-open-after-rotation` pass the closed loop, as R884-8 reported (reported, not graded); the `port` arm now catches both | `probes/r884_closed_loop_plants.log` |
| Clone and lane integrity after every gate | every clone at `83dbf50f`, 0 modified; lane tree clean, fsck clean | `gates/clone-integrity.txt` |

## For the manager

- Apply the live PR body edits (`PR-BODY-delta.md`, "For the live PR body", items 1 to 5), then queue both reviews of
  `83dbf50f`. The changed lenses: Tests (L29c, the table), Docs (pages, comments, headers), Conformance (citations);
  RTL by comment only (`ctrl_loop.c`, `ctrl_loop.h`, `gptp.c`, `gptp_mbx.c`), with every image byte-identical.
- Unchanged from round 8 and still yours: the hosted exhaustive contexts and the act replica at the head; the
  current-dev merge candidate; the composition review items (the merge delta, the 28th CI worker, the two ledger
  moves, `KL_ctrl_split`'s partial equivalence); the 1x1/1if route at +0.023 ns against #818's +0.030 ns floor, an
  owner or manager decision (`REPORT.md`). `REPORT.md` and `RUNBOOK-bench.md` are unchanged: no image moved.
- Owed before the line merges onward (#872), as the pages state: the `gptp.c` coverage gap, the census shape for the
  software build, the qualification on a two-hart image.

## Scratch

`$VALIDATION_STORAGE/gptpsw-int` under 10 GB. Round 9 removed, each logged first through `logged-rm.sh`: the round-8 clones
at `d4a29be5` (`c/head-d4a`, `c/s0`..`c/s3`), and the 336ed581 full legs' 235 raw sim logs after archiving them in
`full/rawlogs-336ed581.tar.zst` (603 MB, verified, 235 members; the grades are in `receipts/full/`). New clones at the
head: `c/h9` (gates) and `c/s0`..`c/s3` (shards).

# Round 8 (history): both NEGATIVE reviews of `40ef67f6` answered

**Status then: REVIEW READY at `140b5875` (2026-11-30 04:45 CET). Every finding of both round-7 reviews is answered; every gate the delta touches passes.**
ETA: none; nothing of this lane is running. No push, no post: the manager publishes (`PR-BODY-delta.md`) and posts
the three rulings on #884 (`RULINGS-884-public.md`).

**Head `140b5875f0` on `884-gptp-firmware`**, five new local commits on the reviewed `40ef67f6`, tree clean:
- `c741319f`: THE ADMISSION's order, due and drain deferral stated in `ctrl_loop.h`; the loop's code made plain
  (`stated()` for the split `#ifdef`, why-comments); `GPTP_MBX_RECORD_US` worded as measured and held under THE SHARE
  by a static assertion; `gptp.c`'s comment names the shift that stays; test L29c; the admission's 12 planted defects
  in `loop_admission_mutants.py` (moved out of `ctrl_mutants.py`); the arms table;
- `2ff5e660`: the gPTP closed loop built as a gPTP image builds the loop (`CTRL_IMAGE_GPTP`), with a check that the
  adapter states its record's cost, and the plant that removes it;
- `35c91be4`: the Python idiom gate fixed at the cause, eight modules each moving one cohesive part out;
- `d4a29be5`: `GPTP_SOFTWARE.md`, `SPLIT_CONTROL_MEMORY.md`, the hot list's header and the source comments true at
  the head, the 8x8/2if figure over its graded groups, and the residue;
- `140b5875`: the coverage ratchet re-recorded at the head's measurement, and the gPTP port's gap stated as owed.

**No firmware image changed in round 8.** At `d4a29be5` (clean clone), every image is byte-identical to
`40ef67f6`'s (`receipts/r8/identity/`):
- the 48 the harness links, eight arms at three points, plain and gPTP;
- the 9 `plat_ledger.py` builds;
- the 1x1/1if `--sw-gptp` platform image.
The routed bitstreams' firmware (`3ecc599b…`, `e8e2a49f…`) is the head's. So the measurement at `336ed581` (the full
legs, the held rows, the plain identity, the routes) stands for the head, and RULING-1707's contingency is unchanged:
software gPTP documented two harts only, its one-hart points reported. No lever was tried (RULING-1707: none).

## Every finding of R883-7 and R884-7

| Finding | Severity | Disposition | Evidence |
|---|---|---|---|
| R883-7-F1, R884-7-F1: Python idiom gate red | MAJOR, BLOCKER | **Fixed at the cause.** The merge summed both sides' additions in seven modules held at 1,000 each; each now moves one cohesive part out (table in `PR-BODY-delta.md`), and `ctrl_mutants.py` moves the admission's mutants (its 121-column line among them) to their own table. `py_idiom.budget` unchanged. Two follow-on fixes found by the gates: the self-test read `grade.TX_RING` (now `tx_ring.TX_RING`), and `run.main` would have grown to 101 lines (the import joined an existing line) | `gates/head-gates.txt`: `check_py_idiom` rc 0, long module 10/10, over-long 0/0, long function 9/9; self-test 54/54; R883's attribution probe: the base's ten (`probes/py_idiom_attribution.txt`) |
| R883-7-F2, R884-7-F4: the shift claim | MINOR | Worded true, no code change: `__lshrdi3`/`__ashldi3` gone, `__ashrdi3` stays once per Sync pair (`gptp.c:51-57`, `GPTP_SOFTWARE.md`); the hot list's drop lines and learned-at sentence, `SPLIT_CONTROL_MEMORY.md` | `probes/runtime_shift_probe.txt`, `probes/gptp_rv32_undefined.txt`; `ctrl_hot --check` 318 entries, entries byte-identical |
| R883-7-F3, R884-7-F3: escaping plants | MINOR | L29c (port arm); closed-loop check. All 12 table mutants caught; both reviewers' plants caught (R883's 4; R884's 5 in the port arm, the sixth, `attach-states-no-cost`, by the closed loop) | `plants/admission_plants-mutants*.log`, `probes/admission_plants-r883.txt`, `probes/admission_mutants-r884.txt`, `closedloop/closedloop-plants.log` |
| R884-7-F2: THE DRAIN after a full-due take | MINOR | **Kept and stated** (header, `GPTP_SOFTWARE.md` admission and held-row text, arms table), asserted by L29c, planted (`admission-looks-past-due`). A code change would re-open the measurement the ruling closed | as above |
| R883-7-F4, R884-7-F6: contract, readability | MINOR | (a)-(c) in the header; (c) a static assertion, its plant refused at build (`plants/static_assert_plant.txt`); (d) `stated()`; (e) why-comments; (f) the measured wording | identity receipts; R883's preprocess probe now DIFFERENT (the helper's tokens), which F4's verification allows when the ELF identity is re-proven, as it is |
| R884-7-F5: 8x8/2if record over 86 of 110 | MINOR | Qualified in `GPTP_SOFTWARE.md` (three places and the table) and the PR text | `d4a29be5` |
| R884-7-F7: arms table | MINOR | Both rows say what they build and test | `c741319f` |
| R883-7-F5: the live PR body | MINOR | **Owed by the manager**: exact edits in `PR-BODY-delta.md`, "For the live PR body" | (packet) |
| R883-7-F6: rulings not on #884 | MINOR | **Owed by the manager**: post `RULINGS-884-public.md`, then anchor the two pages' citations (one line each) | (packet) |
| Residue R883-7-R1, R2; R884-7-R1, R2 (= R883-3-R1); R883-4-R1, R2, R3 | RESIDUE | Applied (R883-4-R1 in `sw/firmware/gtest/README.md`; its PR-body half in the manager's edits) | `d4a29be5`, `140b5875` |
| R884-7-R3: one edition | RESIDUE | This PR's three citations name 802.1AS-2020 B.2.3, which I checked against both editions locally: 2020 "should", 2011 "shall". `docs/reference/STRICTER_READINGS.md:109` is the fabric plane's reading, not this PR's file, so I left it | `d4a29be5` |
| R884-7-R4, R5 | RESIDUE | PR text (manager's edits 1 and 4) | (packet) |
| Suggestions | optional | Done: R883-7-S1 (L29b's plants tabled), S3 and R884-7-S1 (ratchet re-recorded), S4 (closed loop with the admission), S5 (two harts in the opening), R884-7-S2 (hashes beside every ELF), S3 (static assertion), S4 (the cost's wording). Not done: S2 (the 10 ms edition elsewhere, as above); the divide's short-loop plant in `gptp_mutants.py` | |

**One disclosure (Tests).** `admission-cap-not-restored` is caught by a state assertion, not by behaviour. The
restore changes nothing the loop takes in any configuration today:
- every ordinary pass sets `rx_cap` before its first take;
- with a clock, THE DRAIN zeroes it;
- with no clock, the rotation zeroes it only when a channel kept its bit, and then THE DRAIN does not run.
L29c asserts the state the comment states, so a reviewer may judge the plant equivalent in behaviour. The code is
kept because removing it changes the gPTP image's bytes, which would re-open the measurement.

## Gates at the head

| Gate | Result | Receipt (`receipts/r8/`) |
|---|---|---|
| Image identity, 48 + 9 + 1 ELFs, `d4a29be5` vs `40ef67f6` | all identical | `identity/` |
| `check_py_idiom` (+ self-test), cpp/sh/sv idiom | rc 0 | `gates/head-gates.txt` |
| Docs: inventory, paths, style, em-dash (0 over 610 added lines), TOC, anchors, docs_check | rc 0 at `140b5875` | `gates/docs-idiom-140b5875.txt` |
| `suite_shards --selftest`, `ci_gate_workflows --check`, `test_suite_cancellation` | PASS at `d4a29be5` | `gates/` |
| `test_ctrl_memory`, `ctrl_hot --check`/`--self-test`, `plat_ledger --self-test` (0 findings) | PASS at `d4a29be5` | `gates/`, `identity/` |
| `load_grade --check`, `egress_ledger --selftest` (18 mutants) | PASS at `d4a29be5` | `gates/` |
| Harness `run.py --self-test` | 0 failures, rc 0 (3,006 s), on the harness sources of `35c91be4`; `d4a29be5` changes one comment in them | `gates/harness-selftest.txt` |
| `fw_coverage --check` | PASS at `140b5875` (42 files; `ctrl_loop.c` 246/246, 268/268); self-test 29/29 | `gates/fw_coverage-*` |
| Closed loop, built as the gPTP image | baseline PASS, 15/15 plants | `closedloop/` |
| `port` 56/56, `portable` 53/53, `gptp` 64/64 | PASS | `probes/` |
| Firmware boundary gate (`--selftest`, without and only Verilator) | PASS, both legs, at `d4a29be5` | `gates/boundary.log` |
| Firmware gate, four shards (`--self-test --shard k/4`) at `d4a29be5` | 4/4 rc 0, no escape; shard 1's control table 887 caught (877 + the 10 new admission mutants, all 12 by name) | `gates/shards.log` |

`140b5875` changes only `coverage.ratchet` and `sw/firmware/gtest/README.md` after `d4a29be5`. Of all these gates,
only `fw_coverage` reads either file, and it ran at `140b5875`.

Not run in round 8, because the images are byte-identical: the full legs, the held-row measurement, the routes (no
Vivado slot was taken). The census and the RTL benches: no HDL file changed since `40ef67f6`.

## Pending manager duties

- Push `140b5875`; hosted `docs-gates` and the exhaustive contexts at that head, then the act replica.
- The live PR body's edits, and posting the rulings on #884 (then the two anchors).
- The composition review: the merge delta, the 28th CI worker, the two ledger moves, `KL_ctrl_split`'s partial
  equivalence, and the 1x1/1if route at +0.023 ns (OWNER/MANAGER DECIDES, `REPORT.md`).

## Scratch and units

Scratch `$VALIDATION_STORAGE/gptpsw-int` is about 7.9 GB, under the 10 GB cap. Every removal went through
`logged-rm.sh`, with two exceptions, both no-ops: an `rm -rf` of `r8/sa` ran raw before that path existed, and a `mv -n` of
`receipts/r8/gates/boundary.log` onto itself ran raw. Neither removed or moved anything. No unit or helper of this lane is left running.

## Round 7 (`40ef67f6`), kept for the record

### (round 7 handoff follows)
# integrating dev-soft-core-optimisation 287bf06f into PR #966 (#884)

**Status: REVIEW READY at `40ef67f6` (2026-11-30 01:45 CET), under RULING-1707's own contingency.**
The 8x8/1if full leg missed THE SHARE. RULING-1707 rules that case in advance: "option (iii) in full (PR merges with
gPTP points reported, documented two-hart only), and the lane ends with no further lever". That is done. Software
gPTP is documented for two harts only, and its one-hart points are reported, not held. No further lever was tried.

**What tripped (the STOP condition the contingency answers):**
- **8x8/1if:** 2 of 391,945 work passes are over 2.000 ms: 2.111 ms in `srp-register-both` and 2.062 ms in
  `srp-register-both-owed`. Both are SRP passes; the gPTP adapter runs 75 cycles in each.
  - The plain image's same passes at the same head take 1.921 and 1.845 ms.
  - The gPTP image's layout makes SRP's own code (`mrp_mad`, `msrp`, `ctrl_mem`) about 19,000 cycles dearer.
  - The admission cannot bound that. The lever matrix missed it because it ran only the backlog family and the gPTP
    groups.
- **8x8/1if, otherwise within:** the gPTP record is 9.555 ms (bound 10), the turnaround 0.244 ms, and the held rows
  at most +0.355 ms above plain (cap 0.75).
- **8x8/2if:** the gPTP record is 11.581 ms (over 10, under the 12 ms starvation check). Sixteen passes are over
  THE SHARE, up to 4.370 ms. They are the base's: this lane's plain image has the same sixteen at the same head (up
  to 3.671 ms), and so does `287bf06f` itself (up to 4.025 ms), on the same groups.

**Found and fixed in this round:** `fw_coverage --check` refused `336ed581`. `ctrl_loop.c` had 263/268 branches:
five arcs of the admission were untested.
- `4a8b2004` adds test L29b (test only, no firmware byte), and `fw_coverage` passes there with 268/268.
- Each of five planted defects, one per arc, fails L29b at the assertion naming it.

**New and reported, not fixed** (each is in `GPTP_SOFTWARE.md` and the PR body):
- **The harness refuses parts of the gPTP image's full legs:**
  - GET_AS_PATH at both points: `answers.aecp_statuses` states ENTITY_MISBEHAVING, and the gPTP image answers
    SUCCESS from its snapshot, as designed.
  - At 8x8/2if, the 24 `backlog-adp@verify` windows are refused, each opened outside its save's verify phase. The
    plain image grades the three run on it.
  - `aecp.register_burst` at 8x8/2if fails in both images and at the base. It is the base's.
- **The 1x1/1if route** on the 8x8 winner (AltSpreadLogic_high) is +0.023 ns, 7 ps under #818's floor. Its worst
  path is a reset fanout into the AAF packetizer with no gPTP cell on it. **OWNER/MANAGER DECIDES** before any bench
  window (`REPORT.md`).
- **The bench runbook** now records that no one-hart B image is a qualified configuration (`RUNBOOK-bench.md`).

**Not done, as ruled:** the held-row ledger for a gPTP point. Option (iii) reports the gPTP points; it does not
hold them. I drafted the point in `egress_ledger.py` and then reverted it, so the tool and its README are unchanged.
The plain point passes at this head.

Commits, all local, no push; branch `884-gptp-firmware`, tree clean:
- `511018f5`: the merge;
- `d2df1a3f`: the relearn and its ledger;
- `bfde88dd`: the gPTP port's 64-bit divide by one-bit shifts;
- `e9e34621`: the admission, the stated channel served last of tier 1;
- `336ed581`: the admission's check after THE DRAIN's charge (the measured firmware);
- `4a8b2004`: L29b, the admission's untested arcs (test only);
- `40ef67f6`: `GPTP_SOFTWARE.md` for option (iii) (document only).

The pristine-rule pass: I re-read the fix commits' firmware as a reviewer would. I left it unchanged: the ruling
fixes the firmware at `336ed581`, and every changed function's comment states what it does and why.

## The measurement at `336ed581` (`receipts/full/`)

| Full leg, built `--with-gptp` | 8x8/1if (125 groups) | 8x8/2if (110 groups) | RULING-1707 bound |
|---|---:|---:|---|
| Groups graded / refused instances | 125 / 1 | 86 / 29 | |
| Passes over THE SHARE | **2** of 391,945 | **16** of 301,286 (plain: 16; base: 16) | none |
| Worst pass | **2.111 ms** | **4.370 ms** (plain 3.671; base 4.025) | 1.96 ms at 1if; 2.000 ms |
| gPTP record, last released | 9.555 ms | **11.581 ms** | 10 ms at 1if; 12 ms at 2if |
| Pdelay turnaround | 0.244 ms | 0.398 ms | 10 ms (802.1AS-2020 B.2.3, "should") |
| Held rows above plain, most | +0.355 ms | | 0.75 ms |

- **Plain at the same head** (`receipts/full/plain/`): the backlog family at 8x8/1if is identical to `d2df1a3f`'s.
  `egress_ledger --point 8x8-1if` passes on it.
  - `srp-register-both` and `-owed` at 8x8/1if: 0 passes over, worst 1.921 / 1.845 ms.
  - The failing 2if groups: the same 16 over and the same 3 `register_burst` refusals.
- **Base `287bf06f`** at 8x8/2if (`receipts/full/base287-*`): the same 16 over and the same 3 refusals.

## Gates at the head

| Gate | Result | Receipt |
|---|---|---|
| fw_coverage | self-test 29/29; `--check` FAIL at `336ed581` (5 admission arcs), **PASS at `4a8b2004`** | `gates/336ed581-fw_coverage-*`, `gates/4a8b2004-fw_coverage-check.log` |
| L29b plants | 5 of 5 caught, each by its named assertion | `levers/4a8b2004-l29b-plants.log` |
| Firmware gate, four shards | PASS at `4a8b2004`: 4/4 rc 0, 877 of 877 mutants caught | `gates/4a8b2004-fw-shard-*` |
| load_grade --check; egress_ledger --selftest | PASS; PASS (18 mutants) | `gates/336ed581-*` |
| Docs gates at `40ef67f6` | inventory, paths, style, em-dash (0 findings, 591 added lines), docs_check (0 findings) | `gates/40ef67f6-docs.txt` |
| Plain identity, plat_ledger, closed loop, unit arms | unchanged since `336ed581` (table under "Gates at the fix head") | `levers/` |
| Routes (4) | done; `REPORT.md` | `route/*-336ed581-*` |

## Scratch and units

Scratch `$VALIDATION_STORAGE/gptpsw-int` is at about 8.0 GB, under the 10 GB cap. Every removal is logged in
`disk-cleanup.log`. No unit of this lane is left running.

## Superseded: the 15:45 STOP (ruled by RULING-1707)

**Status then: STOP (2026-11-29 15:45 CET), under RULING-1248.**
- **The share is met:** lever 1 (the admission) brings the gPTP image's passes under THE SHARE.
- **The held-row STOP:** in every configuration that meets the share, a gPTP held row stands **more than 0.35 ms
  above its plain counterpart** (+0.41 to +0.68 ms).
- **The 10 ms STOP:** the variant that serves the admitted channel last puts **the last admitted gPTP record over
  10 ms** at 8x8/2if (10.93 ms).
- **The configurations that keep the held rows near the limit** leave one pass over 2.000 ms at 8x8/1if.

No configuration measured meets all the conditions, so this goes back for a ruling (below).
**ETA after a ruling:** about 6 h if the ruling picks a configuration (both full legs, the held-row ledger, the
four routes); longer if more firmware work is ruled.

Commits, all local, no push; branch `884-gptp-firmware`, tree clean:
- `511018f5`: the merge;
- `d2df1a3f`: the relearn and its ledger;
- `bfde88dd`: the gPTP port's 64-bit divide by one-bit shifts (lever 3);
- `e9e34621`: the admission, the stated channel served last of tier 1 (lever 1);
- `336ed581`: the admission's check moved below THE DRAIN's charge, so the loop's planted defects find the lines
  they quote. `e9e34621`'s shard 1 refused one of them; behaviour is unchanged.

Both fix commits are separate from the merge and relearn, so either can be reverted alone. Plain images are
byte-identical to `d2df1a3f`'s at the fix head: 24 size-fixture images (eight arms, three points) and 4 platform
images (`receipts/levers/plain-identity.txt`).

**Scratch:** `$VALIDATION_STORAGE/gptpsw-int` reached 11 GB during the last shard run, over its 10 GB cap, (/data has 34 GB free). The Bash
tool denied my logged bulk removal of finished outputs, and I have not worked around it. For the manager to clear,
all finished, their results in `receipts/`:
- the measurement outputs `l1-out`, `l3-out`, `l3o-out`;
- the clones under `c/`, except `c/fwc*` (the running shards) and `rt/clone`;
- `plant`, `gid`, `pid`, `gt`, `rl/maps`, `bm`.

## What each lever did (`receipts/levers/matrix.md`)

All rows were measured on the same gPTP legs at 8x8/1if and 8x8/2if: the backlog family, which holds the held rows,
plus gptp-slave and gptp-master.

| Configuration | passes over 2 ms (1if / 2if) | worst pass, ms (1if / 2if) | held rows above plain, max | gPTP record service, max (1if / 2if) | turnaround, max |
|---|---|---|---:|---|---:|
| none (`d2df1a3f`) | 1 / 0 | 2.067 / 1.991 | +0.342 | 7.81 / 9.21 ms | 0.313 ms |
| 1: admission, cost 400 us, in the rotation | 0 / 0 | 1.947 / 1.900 | **+0.683** | 6.70 / 9.30 | 0.385 |
| 3: divide by one-bit shifts | **1** / 0 | 2.112 / 1.944 | **+0.461** | 6.47 / 7.89 | 0.202 |
| 1 + 3 | **1** / 0 | 2.061 / 1.920 | +0.347 | 7.86 / 8.08 | 0.324 |
| 1': admission, the stated channel tier 1's last | 0 / 0 | 1.850 / 1.910 | **+0.413** | 7.99 / **10.93** | 0.304 |
| 1' + 3 (`336ed581`) | 0 / 0 | 1.838 / 1.903 | **+0.489** | 7.73 / **10.57** | 0.243 |

How to read it:
- **Lever 1** (the admission) is new. The loop did not admit records against the share: a channel's records up to its
  cap were taken unconditionally. It is compiled only into the gPTP images (`CTRL_LOOP_ADMISSION`), with
  `GPTP_MBX_RECORD_US` = 400 us. That is the heaviest pass's gPTP work where the port runs alone at its defined load
  (39,859 cycles), rounded up.
- In the rotation, the admission is read before the other tier-1 channels' unconditional dues. The trace of the
  `d2df1a3f` worst pass (`receipts/levers/worst-pass-trace-d2df1a3f.txt`) shows two gptp records at 1.24 and 1.38 ms,
  with ADP, ACMP and MAAP records after them. So I made the stated channel tier 1's last (1'). Its admission then
  reads what the pass has really left. That variant protects the share, but in the heavy 2if windows gPTP is
  starved past its 10 ms budget.
- **Lever 2** is moot. After lever 3 no image links `__lshrdi3` or `__ashldi3`, and the plain ELFs are untouched
  without it.
- **Lever 3:** the variable 64-bit shifts are out of the per-record path. The divide is about 4,700 cycles cheaper,
  and the closed loop is equivalent: 48/48, 14/14 plants, the lock table byte-identical to `511018f5`'s.
  - Lever 3's second half, one copy fewer per gptp record, is **not** done. The record's one large copy (ring to the
    loop's buffer, about 2,000 cycles) is the shared driver's. Removing it for gptp records only would need gPTP-only
    driver code.
  - With the held rows moving ±0.15 ms from layout alone, a saving that size cannot be shown to move them under
    0.35 ms.
- **Phase sensitivity:** the held rows and the worst pass move with code layout as much as with cost. Lever 3 alone
  makes every record cheaper, yet raised the held rows from +0.34 to +0.46 and the worst pass from 2.067 to 2.112 ms.
  Round 4 found the same ("the cause was phase, moved by placement").

**OWNER/MANAGER DECIDES.** These are options, not choices I have made:
- (i) Accept `336ed581`'s configuration (1'+3) with its held rows +0.49 ms above plain and the 2if gPTP record at
  10.6 ms. That means relaxing the 0.35 ms and 10 ms conditions for the gPTP point.
- (ii) Accept 1+3 in the rotation (`bfde88dd` plus the admission without the last-of-tier-1 order). Its held rows are
  within, but one pass at 2.061 ms is over THE SHARE, which the ruling says does not move.
- (iii) Rule this the "pass over 2.000 ms after all three levers" outcome, which sends software gPTP at 8x8/1if to the
  second hart. Strictly, lever 3's copy removal is not done.
- (iv) Rule a further lever: an aging bound for the last-served channel, or the gPTP-only zero-copy record.

**Not run:** the full legs (all 125 / 110 groups), the held-row ledger for the gPTP point and the four routes. Each
waits for the configuration to be ruled.

## Gates at the fix head `336ed581`

| Gate | Result | Receipt |
|---|---|---|
| Plain identity (28 ELFs) | identical to `d2df1a3f` | `levers/plain-identity.txt` |
| plat_ledger --self-test | PASS, 0 findings, 9/9; the gPTP platform image's `ctrl_plat` re-pinned to its measured 20,480 B (the admission's fields), 64.5 tiles unchanged | `levers/plat_ledger-fix.log` |
| gPTP fixture images, every arm | within their entries (62.0 at 8x8/1if, 66.5 at 8x8/2if) | `levers/gptp-fixture-arms-fit.txt` |
| test_ctrl_memory, ctrl_hot --check | PASS | |
| port / portable / gptp / gptp_ubsan arms | PASS: 54 / 53 / 64 / 64; the three plants caught | `levers/unit-tests.md` |
| Closed loop (1+3 tree; the closed loop compiles the loop without the admission) | 48/48, 14/14 plants, lock table identical | `levers/closedloop-*` |
| Docs gates (inventory, paths, style, em-dash) | PASS | |
| Firmware gate, four shards | PASS at `336ed581`: 4/4 rc 0, 877 of 877 mutants caught (the two admission mutants among them). At `e9e34621` shard 1 refused one mutant whose needle my insertion split; fixed in `336ed581` | `gates/336ed581-fw-shard-*.verdicts`, `gates/e9e34621-fw-shard-1-refusal.txt` |

## Superseded: the 11:40 STOP (ruled by RULING-1248)

### The 11:40 STOP: measured (`receipts/harness/`)

The CPU budget harness at `d2df1a3f`, as run.py builds by default, on the groups round 4 measured:
- the backlog family, which carries the held rows;
- with gPTP, `gptp-slave` and `gptp-master` (the Pdelay turnaround probe).

| Row at 8x8/1if (`egress_ledger.py --point 8x8-1if`) | gPTP image, ms | plain image, ms | Ledger, ms | gPTP within |
|---|---:|---:|---:|---|
| `backlog.owed.if0` | 64.39860 | 64.07340 | 64.31 | no, +0.08860 |
| `backlog.owed_behind0.if0` | 64.63743 | 64.29531 | 64.51 | no, +0.12743 |
| `backlog.owed_behind1.if0` | 64.86936 | 64.55101 | 64.71 | no, +0.15936 |
| `backlog.owed_behind2.if0` | 65.10120 | 64.78121 | 64.91 | no, +0.19120 |
| `backlog.owed_behind3.if0` | 65.33335 | 65.00950 | 65.11 | no, +0.22335 |
| `backlog-owed.service.acmp.last.if0` | 63.22726 | 62.92797 | 63.29 | yes |
| `backlog-owed.service.aecp.last.if0` | 63.26786 | 62.96283 | 63.23 | no, +0.03786 |

- The gPTP image adds 0.30 to 0.33 ms to every row. The plain image keeps 0.10 to 0.36 ms of margin under figures
  that `egress_ledger.py` derives as the 60 ms hold plus the measured service plus 5 %.
- At round 4's base the figures were larger (the AECP row's was 62.16 ms on another derivation), and the gPTP image
  passed then.
- **THE SHARE:** `backlog-owed` with gPTP, 1 pass of 988 over 2 ms, at 206,711 cycles. Without gPTP the worst is
  179,079 and none is over. The leg's other groups have none: 1 of 5,140 passes in all at 8x8/1if, and 0 of 5,190 at 8x8/2if.

**Phase analysis of that pass** (`receipts/harness/worst-pass-gptp-vs-plain-8x8-1if.txt`): 27,632 cycles more
than the plain image's worst, which is 6,711 past the share.

| Module | Cycles in the pass |
|---|---:|
| `gptp` | 11,227 |
| `__lshrdi3` | 4,003 |
| `gptp_mbx` | 3,277 |
| `mbx`, `ctrl_mem`, `aecp`, `ctrl_loop` together (the gptp channel's records and their copies) | about 10,000 more |

`__lshrdi3` (and `__ashldi3`) are the compiler runtime's 64-bit shifts, which the gPTP ports call. The relearn's
ruled filter dropped them because only the gPTP images link them. They are runtime members, not gPTP objects, so
`ctrl_hot.py`'s gPTP scope does not cover them. So in the gPTP image they run outside the hot list: 4,003 cycles
in this one pass.

**OWNER/MANAGER DECIDES.** These are facts for a ruling, not a choice I have made:
- (a) give the gPTP image's held rows their own derived ledger figures (the same rule on the gPTP image's
  measurements). Round 4's ruling was "the ledger figure does not move";
- (b) extend the hot list's gPTP scope to the runtime members only the gPTP images link (`__lshrdi3`,
  `__ashldi3`). That is a rule change to #665's 2026-11-18 ruling. It would recover at most about 4,000 of the
  6,711 cycles in the worst pass, so not the share by itself;
- (c) reduce the gPTP work in a backlog pass (the 64-bit shifts, or the gptp channel's per-record copies), which is
  firmware work outside this integration's scope;
- (d) the second hart (#872's plan) takes gPTP off this hart.

Within bounds (not STOP):
- the Pdelay turnaround: 0.231 and 0.230 ms at 8x8/1if, 0.269 and 0.313 ms at 8x8/2if, bound 10 ms;
- the static load model: 0.533 at 1x1/1if (ceiling 0.70) and 0.782 at 8x8/1if (0.79). It counts no gPTP work, as
  the design page says;
- the plain 1x1/1if run: 0 of 1,236 passes over the share; its 7 budget misses are the known held rows.

## Gates at the final head `d2df1a3f` (or carried from `511018f5` by source equivalence)

| Gate | Result | Receipt |
|---|---|---|
| Identity, control build (ruling 1) | Not identical. The residue is 5 objects, each traced to the reviewed PR; none untraced | `identity/control-build.txt` |
| Identity after the relearn | 31/43 objects identical. The 12 that differ are inside `mbx_contract.h`'s closure, but the closure is 15 (three objects include it and are unchanged). CSR map unchanged | `identity/after-relearn.txt` |
| Plain gateware | Every module agrees but `milan_datapath` (logic cells identical, contract 2.5's ports added) and `KL_ctrl_split` (the trailer, gated off; equivalence 698/1,008 points proven, the rest inconclusive). Flagged | `identity/gateware-plain.txt` |
| plat_ledger --self-test | PASS, 0 findings, 9/9 controls | `memory/plat_ledger-d2df1a3f-selftest.log` |
| test_ctrl_memory | PASS (19 planted ledgers) | `memory/test_ctrl_memory-relearn.log` |
| ctrl_hot --check / --self-test | PASS: 318 entries; 0 failures | `memory/ctrl_hot-*.log` |
| Sharder self-test (28 workers), ci_* self-tests, gate workflow check | PASS | handoff log 09:25 |
| CPU budget: gPTP 8x8/1if | **FAIL: the STOP** | `harness/` |
| CPU budget: gPTP 8x8/2if | 0 passes over the share; turnaround within. No 2if ledger exists | `harness/` |
| CPU budget: plain 1x1/1if, plain 8x8/1if | PASS; ledger at 8x8/1if PASS; loads 0.533 and 0.782 | `harness/` |
| Closed loop (`511018f5`) | 48/48; flood 490 stamped, 0 unstamped, 0 lost; 14/14 plants | `gates/511018f5-closedloop-*` |
| fw_coverage (`511018f5`) | PASS, 42 files; 29/29 planted | `gates/511018f5-fw_coverage-*` |
| mbx, milan_dp split/split-sw, gptp_tsu, gen_mailbox (`511018f5`) | PASS (verdicts in receipts) | `gates/511018f5-*` |
| Docs gates (docs_check, em-dash, paths, style, inventory, register reference) | PASS at `d2df1a3f` | |
| Firmware gate, four shards | PASS: 4/4 rc 0, shard 1's mutants 875/875 caught | `gates/d2df1a3f-fw-shard-*.verdicts` |
| Firmware boundary gate with self-test, both legs | PASS: without Verilator and Verilator only. Its figure controls confirm the README's resolved counts (206 pin controls) | `gates/d2df1a3f-boundary-*.txt` |
| Census, five legs and union | PASS: 5/5 legs; union "0 of 57 rule(s) no arm proves" | `gates/d2df1a3f-census.log` |
| Harness self-test | PASS: 0 failures, rc 0 | `gates/d2df1a3f-harness-selftest.txt` |
| Routes | 1 of 8: 8x8/1if `--sw-gptp` ExtraPostPlacementOpt, WNS +0.139 ns, WHS +0.018 ns, meeting #818's floor; the other seven not run (stopped) | `route/` |
| Runbook | written (desk); no A/B images beyond the one above | `RUNBOOK-bench.md` |

Memory ledger moves at the merge, for the composition review:
- `platform-8x8-two-interfaces` 65.0 -> 65.5 (ruling item 2);
- `8x8-one-interface` 58.5 -> 59.0 (the same rule, contract 2.5's +176 B on its `declaring-outputs` arm). The
  ruling did not name this one: flagged;
- the gPTP entries 62.0 / 66.5 / 64.5, deltas +3.0 / +4.0 / +3.5. The 2if delta was 3.5 before the merge.

## Resume log (after RULING-0858)
- 09:00 Control build (ruling item 1): a clean 287bf06f clone with the contract-2.5 set swapped in. Its ELFs are
  not identical to the merge's. The residue is five objects, each traced to the reviewed PR
  (`receipts/identity/control-build.txt`); none is untraced.
- 09:20 Ledger measured at the merge; plat_ledger reports 0 findings (`receipts/memory/plat_ledger-merge-511018f5-tree.log`).
  - `platform-8x8-two-interfaces` moved to 65.5 (ruling item 2).
  - gPTP entries: 61.5, 66.5 and 64.5. The size fixture's 2if delta is +4.0, against 3.5 at the old base.
- 09:25 The sharder failed at 27 workers once gptp_sw, gptp_tsu and split-sw were merged (7 workers over 1,276 s).
  I added a 28th worker, as the base's `12382bc8` did, and the sharder self-test passes.
- 09:27 Merge committed: `511018f5`.
- 09:35 Ledger finding 3: the size fixture's 8x8/1if `declaring-outputs` arm plans 59.0 against 58.5
  (139,312 B of `rom`, +176 B from contract 2.5 over 287bf06f's 139,136 B). Its gPTP build plans 62.0 against 61.5.
  This is the same class as ruling item 2; I settle it by measurement after the relearn and flag it.
- 09:40 Slip: two `rm -rf` of my own failed scratch build directories were logged in the same command, after the
  rm rather than before it (disk-cleanup.log entries at 09:3x).
- 09:44 Two harness self-tests ran at once, because I wrongly took the first for dead. I stopped both by PID and
  restarted one with its own log.

- 09:58 The relearn's untraced run finished; anchors are in scratch `rl/anchors.txt`. The windows are traced as the
  list header records them (300,000 bus cycles before the anchor, 900,000 PCs). I anchor the backlog windows as
  #977's `hot_cut4` does, on the first record committed after the `composed` mark. aecp and swap are done
  (900,000 PCs each); backlog and backlog-adp are running.
- 10:08 Closed loop at `511018f5`: 48/48 checks; the flood with 490 stamped, 0 unstamped, 0 lost; 14/14 plants caught.
- 10:10 fw_coverage at `511018f5`: PASS (42 files); its self-test reads 29 of 29 planted cases.
- 10:10 Plain gateware (`receipts/identity/gateware-plain.txt`): the elaborated plain datapath agrees module for module
  except `milan_datapath` and `KL_ctrl_split`.
  - `milan_datapath` has the same cell multiset; it gains contract 2.5's five ports to `KL_mbx` and two constant-0 nets.
  - `KL_ctrl_split` carries the contract-2.5 ingress-trailer logic, gated by `GPTP_P = 0`. Its sequential
    equivalence proof is running.
- 10:11 docs_check, em-dash, doc paths and style, docs inventory, register reference: PASS at `511018f5`.
- 10:20 At `511018f5`, all passing:
  - the mailbox suite: every bench 0 failures; its mutants 13/13, the record mover's 25/25, the crossing's 5/5;
  - milan_dp split 148/148 and split-sw 155/155;
  - gptp_tsu 36/36;
  - gen_mailbox's crosscheck and self-test.

  None of these suites names a file the relearn commit changes, so the results carry to `d2df1a3f`.
- 10:23 Relearn, by the four windows:
  - 325 functions learned; the filter over 144 link maps drops 7: the base's 5, and `__lshrdi3` and `__ashldi3`,
    which only the gPTP images link;
  - 318 entries listed, 24 of them gPTP's; ORDER and LINKED clean on all 144 maps;
  - `ctrl_hot.py --check` and `--self-test` pass.
- 10:35 Re-measured every arm after the relearn. The size fixture's 8x8/1if entry moves 58.5 -> 59.0 and its gPTP
  entry 61.5 -> 62.0, by the owner's 11-15 rule as ruling item 2 applies it. **Flagged for the composition review:**
  the ruling named only the platform entry. Its cause is contract 2.5's +176 B on the `declaring-outputs` arm,
  48 B past 58.5. plat_ledger --self-test: PASS, 0 findings, 9/9 controls. test_ctrl_memory: PASS.
- 10:40 Committed `d2df1a3f`.
- 10:42 Post-relearn identity (`receipts/identity/after-relearn.txt`):
  - the `-MD` relink is byte-identical, and 31 of 43 objects are identical;
  - all 12 differing objects lie in `mbx_contract.h`'s closure. The closure is 15, not 12: three objects include
    the header and compile byte-identically;
  - every object is byte-identical across the relearn;
  - the CSR maps are identical.
- 10:46 The route prep needed `--ledgered-point` for the 8x8 images (#584); fixed. I restarted the campaign in the
  required order (8x8/1if first), because background commands here stop at 2 h. The long jobs now run as units.
- 10:48 **Incident.** To move my jobs into units I ran a kill loop whose second pattern also matched other lanes'
  commands, and whose record of what it signalled went into a pipe. I stopped it within about 2 minutes.
  - Checked afterwards: every other lane's process I had seen just before is alive, and none was in the list.
  - The user journal shows no unit killed in that window; the one failing unit had been failing every 10 s
    beforehand.
  - What died was my own jobs: the census, the shards, the harness legs and the self-test. They were relaunched in
    fresh clones.
  - The manager may want to confirm no other lane lost a process at 10:48-10:50.
  - The Bash tool then denied an `rm -rf` of my own partial outputs. I did not retry it; new output directories
    are used instead (`hr-out2`, `fw-out2`, `census3`).
- 11:03 All four harness legs ended with rc -15, an external SIGTERM, at 11:02:58. At the same moment the
  `aecpfix` lane's harness runs ended, and it relaunched them as units at 11:04. That fits a host-level event, not
  a result. Relaunched as unit `milan-gptpsw-a872-harness2` into `hr-out3`.
- 11:16 `KL_ctrl_split` equivalence, plain base vs merge with `GPTP_P = 0` and both new inputs tied to 0: 698 of
  1,008 points proven. The 310 unproven ones are all in the RX FIFO's data path and what it feeds (the serializer
  state and the rx outputs); there the FIFO memory has no reset and the merged `tuser` memory is a bit wider.
  Inconclusive, with no counterexample produced. So "the plain HDL diff is limited to KL_mbx*" holds for
  `milan_csr` and every other module but `milan_datapath` and `KL_ctrl_split`:
  - `milan_datapath`: logic cells identical; contract 2.5's ports added;
  - `KL_ctrl_split`: contract 2.5's ingress trailer, constant-gated, its equivalence partly proven.

  **Flagged for the composition review.**

## Superseded: the first session's STOP (ruled by RULING-0858)

## The STOP: the identity condition, and why it fails

The condition I was given says that with `--sw-gptp` off, a 1x1/1if or 8x8/1if image must be byte-identical to
287bf06f's, firmware ELFs and generated outputs both, with proof.

**Measured.** I ran the same tool, `tb/verilator/ctrl_split_boot/plat_ledger.py`, in a clean clone of 287bf06f
and in the merge tree, in the same session with the same toolchain. The receipt is
`receipts/identity/elf-identity.txt`.

| Image (`--sw-gptp` off) | 287bf06f | merge |
|---|---|---|
| 1x1/1if `ctrl_app.elf` | `2e3b1fe8…`, text 132,442 B | `a5ae0d32…`, text 132,614 B (+172) |
| 8x8/1if `ctrl_app.elf` | `f36a050a…`, text 147,190 B | `c4433d8a…`, text 147,362 B (+172) |

**What differs.** After `objcopy --strip-debug -R .comment`, 31 of the 43 objects are byte-identical at both
points, so the two different checkout paths explain none of the difference. The 12 objects that differ are
exactly the ones that include the mailbox contract: `mbx`, `ctrl_loop`, `ctrl_app`, `ctrl_plat`, the `*_mbx`
adapters, `aecp_face`, `ctrl_app_aecp`, `ctrl_app_srp` and `ctrl_plat_members`.

- `ctrl_loop.c` is source-identical to 287bf06f. Its code still differs, because every `struct mbx` offset moves
  by 12 B (`lw s3,1768(a0)` becomes `lw s3,1780(a0)`).
- `mbx.o` grows by 144 B of text and 18 B of bss: one more channel's tables.

**The cause** is `receipts/identity/contract-witness.txt`. Contract 2.5 raises `MBX_VERSION_MINOR` from 4 to 5
and `MBX_N_CH` from 5 to 6 (the `gptp` channel), in two places:
- `KL_mbx_pkg.sv`, which every mailbox build compiles. `KL_mbx.sv:1144` returns that minor in the ID register.
- `mbx_contract.h`, which every split firmware includes.

The builder passes `--ctrl-mailbox` to every split SoC. So the gateware differs too, at the HDL sources: KL_mbx,
KL_mbx_cdc, KL_mbx_evt and KL_mbx_pkg differ from 287bf06f. The LiteX `csr.csv` differs only in its timestamp
and the order of its ISA string, so the CSR map is unchanged.

**This is the PR's reviewed state, not something the merge introduced.** Three places already say so:
- At e05f800a, `docs/design/SPLIT_CONTROL_MEMORY.md:166` states that "Contract 2.5 ... adds 64 B to `ctrl_plat`
  at every point but 8x8 with two interfaces ... and 200 B of `rom` at 8x8 with one interface".
- `docs/design/GPTP_SOFTWARE.md:153-155` states that the shared hot-list relearn changes the layout of plain
  images.
- Round 1's report said: "Every other lane's image changes when it merges contract 2.5."

So the STOP condition and the PR's published state, which both reviews passed, contradict each other. Under
AGENTS.md section 2 I am publishing that conflict instead of choosing a reading myself.

**OWNER/MANAGER DECIDES.** Any of these would make the condition one this PR can meet:
- (a) Restate it as "plain images differ from 287bf06f only by contract 2.5 and the relearned order". The proof
  would be this object-level receipt, plus the same comparison after the relearn.
- (b) Restate it as "byte-identical to the PR's own plain build before the merge, rebuilt on 287bf06f". That
  compares like with like.
- (c) Require contract 2.5 to be absent from builds without `--sw-gptp`. That is a contract and design change:
  one YAML that generates two versions, with the publication offsets made conditional. It reopens both reviews,
  and it would need its own Issue.

## A second finding the ruling should cover: the plain 8x8/2if image passes its memory entry

`receipts/memory/plat_ledger-merge-worktree.log` records the plain image (no gPTP) at the merge:
`platform-8x8-two-interfaces` plans **65.5 RAMB36 against the 65.0 the base ledgers**. Its `ctrl_plat` is
22,080 B against 22,016 B, and its `rom` is 147,512 B against 147,312 B.

At the PR's old base, contract 2.5 fitted in this point's padding. On 287bf06f's larger `ctrl_plat` it no
longer does. The other plain points stay within their entries but need their sizes re-pinned:
- 1x1/1if: `ctrl_plat` unchanged at 18,240 B; tiles 46.5 at both trees.
- 1x1/2if: `ctrl_plat` 20,032 B against 19,968 B. This is a KEY finding only; the tiles are unchanged.
- 8x8/1if: 147,888 B of `rom` against 147,712 B; still 61.0 RAMB36.

The gPTP platform image at 8x8/1if measures 160,536 B of `rom`, 101,392 B of `sram` and 64.5 RAMB36, with
`ctrl_plat` at 20,416 B. That is 3.5 RAMB36 over the plain 61.0, the same delta ruling item 4 accepted at the
old base.

Moving `platform-8x8-two-interfaces` from 65.0 to 65.5 would follow the line's precedent: "by the same rule:
ROM debt ... owed to S14", which is how the PR moved the product entry from 58.0 to 58.5. But it moves an
approved bound, so I have not applied it. The pinned `ctrl_plat` sizes and the gPTP tiles in the worktree still
hold placeholders, listed below.

## Conflicts and their resolution (first session; committed in 511018f5 with the measured ledger)

Seventeen files conflicted. The brief expected conflicts in `sw/mailbox/*`, `ctrl_loop.c/.h` and
`docs/guides/gptp`; none happened, because the PR never touched `ctrl_loop` or the guides and its census files
do not overlap the base's. The census and ctrl_loop gates owed in step 3 would still check the semantic
interplay between them.

| File | Resolution | Reason |
|---|---|---|
| `tb/verilator/ctrl_service_budget/build.py` | The base's `LEDGERED_POINTS` (8x8/1if ledgered since #584), plus the PR's `GPTP_LEDGERED_POINTS` | Union; the two do not depend on each other |
| `…/scenario.py` | Imports and groups from both; `gptp_group` placed last | A plain build keeps the base's order exactly; a gPTP build keeps the PR's gPTP windows after every base window |
| `…/selftest.py` | The base's ledgered-points check, plus the PR's `gptp_point_check` | Union. The PR's plant (`GPTP_LEDGERED_POINTS` = `LEDGERED_POINTS`) is still caught: the plain names carry no `-gptp` |
| `…/README.md` | The base's row, plus the PR's three gPTP rows | Union |
| `tb/verilator/milan_dp/sim_split.cpp` | `check_identity` (base), then `check_gptp` under `SPLIT_GPTP_SW` | Union |
| `…/tb_split_top.sv` | Both parameters (`N_STREAMS_P` from #948, `GPTP_SW_P` from #884), both passed to `milan_datapath` | Union |
| `sw/firmware/ctrl/test/ctrl_configs.py` | Both Verilator builders (input_loopback_dp, gptp_sw), so "the last five need Verilator" | Each side counted four |
| `sw/firmware/ctrl/README.md` | Five builders named; pin controls 206 = 185 + 14 (PR) + 7 (base) | **Unverified**: `ctrl_boundary` self-test refuses a wrong count (step 3, not run) |
| `scripts/suite_shards.py` | The base's text and figures, plus `gptp_sw` 860 s and `gptp_tsu` 120 s, both provisional. The PR's +22 s for split-sw goes on the base's milan_dp **leg 2 of 8** (145 → 167); the serial figure stays 2,819 s | split-sw is inventory index 26 of 27 in both trees, and the driver deals cases round-robin (`ci_case_receipts.partition`, `names[i::n]`): 26 mod 8 = 2, as it was 26 mod 4 = 2 |
| `docs/diagrams/regmap/rtl_fingerprint.txt`, `docs/reference/REGISTER_MAP.md` | Regenerated by `gen_register_reference.py --write` (wavedrom 2.0.3.post3 in a scratch venv) | Generated; the PR's `--sw-gptp` field prose carried onto the base's RTL |
| `sw/firmware/ctrl/plat/ctrl_split_hot.txt`, `ctrl_split.ld` | **287bf06f's**, for now | The learned order cannot be merged. The base's procedure now traces a **fourth window** (srp-register-swap, #977's ruling of 2026-11-27, item 3). Step 2 owes the relearn with `--with-gptp` and four windows. I kept the base's order so the identity check got the most favourable resolution available; the plain images differ even so |
| `sw/litex/ctrl_memory.py`, `ctrl_memory_ledger.py`, `test_ctrl_memory.py` | The base's plain entries and cases; the PR's three gPTP entries re-keyed to the base's stage, `nvm_stage` 14,250 B | **Placeholders, to re-measure:** `PLAT_1X1_2` (20,032 measured), `PLAT_8X8_2` (22,080, and 65.5 tiles: needs a ruling), `PLAT_8X8_1_GPTP` (20,416 measured), the gPTP tiles (61.5 / 66.0 / 64.5 set as base + the PR's delta), `IMG_GPTP_1/2` (size fixture not yet built), the `GPTP*_TILES` tokens in `test_ctrl_memory.py`'s two messages, and the gPTP REFUSED and planted cases at lines 134-145 and 234-240 |
| `docs/design/SPLIT_CONTROL_MEMORY.md` (4 hunks) | **Unresolved** | Carries measured figures; waits for the ledger above |
| `docs/DOCUMENTATION_AUDIT.md` (4 hunks) | **Unresolved** | Generated; `docs_inventory.py --write` once the docs are final |

Submodule pins: the PR moves none. The merge takes 287bf06f's three moved pins (gptp-processor `3ce71b76`,
lwSRP `e27b34c9`, tsn-c-stack `5a07d9b7`) unchanged. The lane's submodule checkouts were updated to those pins,
which changes no pin.

The resolution is recorded as two diffs, `receipts/merge/resolution-vs-287bf06f.diff` and
`resolution-vs-e05f800a.diff`. The full tree of resolved files is kept in scratch because it is over 200 KB:
`resolved-files.tar`, 2,682,880 B, sha256 `a8da62f305a09a35…`.

## Gates of the first session

| Gate | Result |
|---|---|
| `plat_ledger.py` at 287bf06f | PASS, 4 points, 0 findings (`receipts/memory/plat_ledger-287bf06f.log`) |
| `plat_ledger.py` at the merge worktree | FAIL, 11 findings: stale pins and placeholders as above, and the 8x8/2if tile finding (`receipts/memory/plat_ledger-merge-worktree.log`) |
| Identity, 1x1/1if and 8x8/1if, `--sw-gptp` off | **FAIL: the STOP** (`receipts/identity/`) |
| Steps 2-5: relearn, fw_coverage, four firmware shards, closed loop, CPU budget at 8x8/1if and 8x8/2if, touched-file gates, routes, runbook validation | NOT RUN: stopped. `RUNBOOK-bench.md` is written as a desk document and needs no image |

Resources: no Vivado slot was taken. The host had no free CPU block (92 of 96 booked), so both builds ran inside
this session's unit. /data has 36 GB free; scratch is 201 MB. Nothing was removed or moved, so there are no
entries in `disk-cleanup.log`. Nothing was pushed or posted, and no bench, submodule pin, donor repository,
`dev` or `dev-soft-core` was touched.



(The superseded 15:45 round ended: STOP, no configuration of the ruled levers met every condition.)

(round 7 ended: REVIEW READY 40ef67f61eb3ba5953a274981d2ad09f21dc3e4f, superseded)

REVIEW READY 140b5875f068f2d218937658536204dd20b0e118
