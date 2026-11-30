[R884] NEGATIVE - exact head 140b5875f068f2d218937658536204dd20b0e118

# R884-8: external independent delta re-review of PR #966 (issue #884)

- **Head:** `140b5875f068f2d218937658536204dd20b0e118`, tree `a4c82464f947620d59e882be09bef47993c49421`.
- **Delta judged:** `40ef67f6..140b5875`, five commits (`c741319f`, `2ff5e660`, `35c91be4`, `d4a29be5`, `140b5875`),
  38 files, 773 insertions and 452 deletions. No HDL file and no submodule pin changes.
- **Role:** external reviewer, cleared context. Reconstructed from AGENTS.md, CONTRIBUTING.md, issue #884 with its
  rulings (the three of 2026-11-29 are now public at issuecomment-7270139470), the diff, and the author packet
  `review-evidence/gptpsw-r1/author-r10` at `7ba919a2`.
- **Verdict:** NEGATIVE. Two MINOR findings are open, one under Tests and one under Docs. Conformance, RTL and
  Robustness are clean at this head.

Every round-7 finding is closed at its cause. One remainder is carried as residue: the two design pages' anchors to
the rulings comment. What keeps the verdict negative is new:

1. Two rules of THE ADMISSION's place in tier 1 are live in the shipped gPTP image, and no committed test can fail
   for them (F1). The fix is test-only and moves no image byte.
2. One of the seven new Python modules is named in no documentation page, while the PR text says each is (F2).

## What was checked

| Item of the round | Result | Receipt (this packet) |
|---|---|---|
| Author packet against the published manifest | 57 of 57 files match their `published_sha256`; 13 are redacted copies | `receipts/author_r10_manifest_check.log` |
| R883-7-F1 / R884-7-F1: the Python idiom gate | Green at the head: long module 10 of 10, long function 9 of 9, over-long line 0. Budget and gate unchanged since `40ef67f6`. Self-test 54 of 54 | `receipts/py_idiom_head.log`, `receipts/docs_and_idiom_gates.txt` |
| The eight modules each move one cohesive part, no behaviour change | 25 moved definitions: 21 have identical syntax trees, 4 changed only by a dropped local import or a plain rewrite (`channel_of`); 3 more are edited in place for the new import or the moved rows. `channel_of` old against new: 131,074 frames, 0 differences. No orphaned import | `receipts/moved_code.txt`, `receipts/channel_of_equivalence.txt`, `receipts/unused_imports.txt` |
| Gates the split touches | `suite_shards.py --selftest`, `test_suite_cancellation.py` and `test_ctrl_memory.py` (279 ok lines, 0 failures) pass at the head | `receipts/docs_and_idiom_gates.txt`, `receipts/test_ctrl_memory.txt` |
| R883-7-F2 / R884-7-F4: the runtime shifts | `gptp.o` for RV32 leaves `__ashrdi3` undefined, with one call site, in `slave_try_pair` (the inlined `servo_pair`, `gptp.c:558`, once a Sync and Follow_Up pair). `__lshrdi3` and `__ashldi3` are gone. Of the 48 linked images, the 24 with gPTP define `__ashrdi3` alone and the 24 plain define none | `receipts/runtime_shift_probe.txt` |
| The hot list after its header changed | 318 entries, byte-identical to `40ef67f6`'s, the same trace hashes; `ctrl_hot.py --check` rc 0 | `receipts/hot_list_check.txt` |
| R883-7-F3 / R884-7-F3: plants that escaped | Port arm 56 of 56 and portable arm 53 of 53 unplanted. All 12 rows of `loop_admission_mutants.py` are caught on their own words. The round-7 reviewer plants are those rows (`admission-before-first-done`, `-due-one`, `-past-due`, `-cap-not-restored`) and the closed loop's `attach-states-no-cost` | `receipts/admission_plants.txt`, `receipts/closed_loop_plants.txt` |
| Ten new reviewer plants in the port arm | 6 caught by L29 or L29c, 1 caught by L11, L23 and L23b, 1 equivalent, **2 escape** (F1) | `receipts/admission_plants.txt`, `receipts/admission_place_probe.txt` |
| The closed loop built as a gPTP image builds the loop | Baseline PASS, 51 checks. The repository's whole table at the exact head: 15 of 15 killed. Two reviewer variants of its cost plant are killed too | `receipts/closed_loop_campaign.txt`, `receipts/closed_loop_plants.txt` |
| R883-7-F4(c): the static assertion | The adapter compiles at 400 us and at 1,999 us and is refused at 2,000 us | `receipts/static_assert_plant.txt` |
| (a) No firmware image changed | Reproduced twice. All 48 harness images are byte-identical between `140b5875` and `40ef67f6`, and equal both of the author's lists. The 1x1/1if platform image with gPTP in firmware is `e8e2a49f...5366b749` in both trees, the author's figure. The nine `plat_ledger.py` builds were not rebuilt | `receipts/harness_images_head.txt`, `receipts/harness_images_t40.txt`, `receipts/platform_image_identity.txt` |
| (b) The coverage ratchet | `fw_coverage.py --check` passes at the head, 42 files: `gptp.c` 667/706 and 346/437, `ctrl_loop.c` 246/246 and 268/268. Against `40ef67f6`'s record no fraction falls: `gptp.c` lines go from 0.944602 to 0.944759 and every other file stays at 100 % | `receipts/fw_coverage_check.txt`, `receipts/coverage_floor_compare.txt` |
| (c) RULING-1707's contingency (iii) | Unchanged. `GPTP_SOFTWARE.md:11,203-205,302` and the PR body document two harts only and report the one-hart points. No page, comment or PR sentence claims a one-hart qualification | read at the head |
| (d) Docs gates | Inventory, paths, style (25 documents), em-dash (0 over 610 added lines), TOC, anchors and `docs_check.py`: all rc 0 | `receipts/docs_and_idiom_gates.txt` |
| The comment rule on the delta's 753 added source lines | No comment ID, reviewer ID, round, lane label or private path | scan described under "Independent checks" |
| Hosted contexts at the exact head | 79 success, 1 skipped (the physical gPTP job), 8 not finished when read (four Verilator shards, two Yosys shards, two housekeeping jobs) | `receipts/hosted_checks_at_head.txt` |
| The review clone after all probes | HEAD, tree, index, 2,032 tracked blobs and the six gitlinks unchanged | `receipts/clone_integrity.txt` |

## Findings

### R884-8-F1 | MINOR | Tests | `sw/firmware/ctrl/test/test_port_loop.cpp:2169-2175` (L29c); `sw/firmware/ctrl/loop/ctrl_loop.c:365,391-393`; `sw/firmware/ctrl/loop/ctrl_loop.h:614-617,621`; `sw/firmware/ctrl/test/loop_admission_mutants.py:56-79` | Two rules of the stated channel's place are live at the head, and no committed test can fail for them

`[R884] MINOR Tests - sw/firmware/ctrl/test/test_port_loop.cpp:2169-2175 - two live rules of THE ADMISSION's place survive a planted defect`

- **Authority:** AGENTS.md section 6, Tests ("each new test can fail for the defect it claims to detect"). The
  header states both rules. The stated channel is "served only in a pass whose first channel left no record it would
  take ... its due (THE TICK) and no more" (`ctrl_loop.h:614-616`), and "with no clock ... taken at its due"
  (`:621`). L29c's own comment says "the stated channel is given its own due" (`test_port_loop.cpp:2169-2170`).
- **Evidence, rule 1: the stated take is given its due where the rotation zeroed the cap.**
  - Plant `rv-cap-not-given` removes `l->rx_cap = due;` (`ctrl_loop.c:393`). The port arm stays at 56 of 56, and
    the closed loop's slave run passes.
  - It is not an equivalent mutant. `receipts/admission_place_probe.txt`, case `given-due`: a module holds the
    records to their cap (`rx_held`) in the pass where the rotation has zeroed the cap. The head's loop takes `CCD`;
    the planted loop takes `CC`, so the stated record is lost to that pass.
  - `rx_held` is set in shipped images: SRP's rebuild of an interface after a link change sets it
    (`srp/srp_mbx.c:1722`). The same difference appears with no clock bound.
  - L29c's assertion at `:2174` (`CCCD`) passes with or without the line, because its clock is bound, stands still
    and nothing is held. So the test does not hold what its comment at `:2169-2170` says it holds.
  - The table holds the other half, `admission-cap-not-restored`, which the author discloses as a state assertion
    that changes no behaviour. The half that does change behaviour has no row.
- **Evidence, rule 2: only tier 1's first channel gates the stated channel, not the whole of tier 1.**
  - Plant `rv-open-after-rotation` replaces `if (open)` (`ctrl_loop.c:391`) with `if (l->rx_left == 0u)`, so the
    stated channel is served only when every tier-1 channel left no record. The port arm stays at 56 of 56, and the
    closed loop passes.
  - Case `open` of the same probe: with no clock, the rotation stops at its cap with a record left. The head's loop
    still takes the stated record at its due (`CCD`), as `ctrl_loop.h:621` states. The planted loop takes `CC`.
  - With a clock the same difference appears whenever the rotation runs past the drain's 1,300 us with records
    left. The head serves the gptp channel while the share holds its cost; the planted loop starves it behind any
    tier-1 backlog. That is the reason the channel is served last and by its own admission.
  - The table's `admission-before-first-done` holds the opposite direction only: served while the first channel
    still holds records.
- **Also in L29c:** `rx = probe.rx;` at `:2172` is never read again. It is a dead store in a new test.
- **Impact:** either rule can regress with the port arm, the closed loop and the coverage gate green. Branch
  coverage of 268 of 268 shows the arcs run, not that an assertion depends on them. A regression of rule 1 drops
  gptp records from the passes of an SRP rebuild. A regression of rule 2 queues them behind every ADP, ACMP or MAAP
  backlog. Only the harness's full legs would show either, as a moved figure that is reported, not held.
- **Required outcome:** each rule fails a committed assertion on its own words, with its plant in
  `loop_admission_mutants.py`. The dead store goes. These are test-only changes: no firmware source needs to move,
  so no image byte changes and no measurement is re-opened.
- **Verification:** `scripts/admission_plants.py` shows `rv-cap-not-given` and `rv-open-after-rotation` caught by
  an L29 test. The firmware gate's control table counts the two new rows. The port arm stays green unplanted, and
  the portable arm stays at 53 of 53.

### R884-8-F2 | MINOR | Docs | `sw/litex/ctrl_memory_bus.py` (new in `35c91be4`); `docs/testing/TESTING.md:935-962`; live PR body, "The Python idiom gate, fixed at the cause" | A new module is named in no documentation page, and the PR text says each one is

`[R884] MINOR Docs - sw/litex/ctrl_memory_bus.py against docs/testing/TESTING.md:935-962 - a committed module no documentation page names`

- **Authority:** the owner's rule of 2026-11-29: "every committed script is documented in the repo's docs", and an
  undocumented script is a real finding. The PR body states the same standard: "Each new module starts with a
  header saying what it does and how it is tested, and the repository's docs name it."
- **Evidence:** over every tracked Markdown page, `ctrl_memory_bus` occurs 0 times. Its only mention is the
  docstring of `sw/litex/test_ctrl_memory.py:28`. The other six new modules are named:
  - `suite_measure.py` in `docs/testing/CI_WORKFLOWS.md:658`;
  - `link_map.py`, `aem_image.py`, `tx_ring.py` and `window_stimulus.py` in
    `tb/verilator/ctrl_service_budget/README.md`;
  - `loop_admission_mutants.py` in `sw/firmware/ctrl/README.md:545` and `GPTP_SOFTWARE.md:282`.
- `TESTING.md:935-962` describes `test_ctrl_memory.py` and names the module of its decode arm, so the place for the
  sentence exists.
- **Impact:** a reader of the page that documents the memory test cannot tell that arm 3's Wishbone cycles live in
  another file. The PR's sentence is untrue for one module of seven.
- **Required outcome:** one sentence in the page that documents `test_ctrl_memory.py` names `ctrl_memory_bus.py`
  and what it holds.
- **Verification:** the page at the new head; `check_doc_paths.py`, `check_doc_style.py` and `docs_check.py` green.
- **Context, not part of this finding:** `ctrl_memory_elf.py`, `ctrl_memory_mutant.py` and `ctrl_memory_probe.py`
  are equally unnamed, but they predate this delta.

## Residue (wording only; no lens left unclean)

| ID | Where | Exact fix |
|---|---|---|
| R884-8-R1 (the remainder of R883-7-F6) | `docs/design/GPTP_SOFTWARE.md:203,236`; `docs/design/SPLIT_CONTROL_MEMORY.md:176,1202` | The three rulings are public now, so the cause is closed. These four citations still carry no anchor, unlike the 11-21 and 11-22 ones. Link each to `https://github.com/kebag-logic/milan-fpga/issues/884#issuecomment-7270139470` and name its ruling by time. `GPTP_SOFTWARE.md:203` has "17:07, option (iii)" already. `:236` becomes "the ruling of 2026-11-29, 17:07, item 3". `SPLIT_CONTROL_MEMORY.md:176` becomes "08:58, item 2". `:1202` becomes "12:48, item 4". Source comments keep their form, without a comment ID. |
| R884-8-R2 | `sw/firmware/ctrl/loop/ctrl_loop.h:622` | "by the same ruling" points back to `:610`, "the ruling of 2026-11-29 on the gPTP image's share", which is the 12:48 ruling. "No aging bound" and the serve-last order are item 3 of the 17:07 ruling. Write "by #884's ruling of 2026-11-29, 17:07, item 3". |
| R884-8-R3 (R884-7-R3, narrowed) | `docs/reference/FR_NFR.md:357`, a line this PR adds | The PR's other citations of the 10 ms turnaround now name IEEE 802.1AS-2020 B.2.3. This one still says "IEEE 802.1AS-2011 B.2.3's". Write "IEEE 802.1AS-2020 B.2.3's (a shall in the 2011 edition's B.2.3)", as `tb/verilator/ctrl_service_budget/README.md:569` does. `docs/reference/STRICTER_READINGS.md:109` is the fabric plane's reading and stays. |
| R884-8-R4 | Live PR body, "Validation": "At `d4a29be5`, in clean clones, unless named: ... the closed loop: baseline PASS, 15/15 plants killed". Also the handoff's "Gates at the head" | The receipt `r8/closedloop/closedloop-plants.log` names its own tree: "`40ef67f6` + working edits, 10 files changed". Name that tree in the sentence, or cite a run at the head. This packet's `receipts/closed_loop_campaign.txt` is such a run at `140b5875`: baseline PASS, 15 of 15. |
| R884-8-R5 (the remainder of R883-7-F5) | Live PR body, "Measurements and validation": "with the executable sources and layout of final head `165476c7...`" | The section is marked superseded, but "final head" still reads as today's. Write "of the then head `165476c7...`". |
| R884-8-R6 | `sw/firmware/ctrl/gptp/gptp_mbx.c:34` | "one THE SHARE could never leave free would starve the channel" makes the reader find the noun. Write "a cost THE SHARE could never leave free would starve its channel, so this one is held under it". |

## Suggestions (optional)

| ID / lenses | Suggestion |
|---|---|
| R884-8-S1 / Robustness, Docs | `ctrl_loop.h:616-617` and `GPTP_SOFTWARE.md:237` say THE DRAIN's channel "waits for the next pass". Takes of the full due in consecutive passes defer it again each time. The wait is bounded by the gptp channel's own admission burst (seven records an interface in a 10 ms window, `mailbox.yaml`), since a take under its due finds the ring empty and clears the bit. One clause saying so would stop a reader from inferring a one-pass bound. |
| R884-8-S2 / Tests | The stated take's `stop` argument (`ctrl_loop.c:396`, `l->deadline`) is never read in that call, because `most` equals the cap. The plant `rv-stop-is-drain-clock` survives as an equivalent mutant. A half-line comment would save the next reader the trace, or a row of the table disclosed as equivalent, like `admission-cap-not-restored`. |
| R884-8-S3 / Robustness | The assertion at `gptp_mbx.c:35` holds the cost under THE SHARE, so 1,999 us builds and would be admitted only in a pass's first microsecond. `GPTP_MBX_RECORD_US <= CTRL_LOOP_SHARE_US - CTRL_LOOP_DRAIN_US` would say what the design relies on: a full first-channel drain still leaves the record room. |
| R884-8-S4 / Docs | `scripts/suite_measure.py` opens with a shebang and says it has no command line; its mode is 100644. Drop the shebang, and give it the two SPDX lines the other new modules carry. |
| R884-8-S5 / Tests | `tb/verilator/ctrl_service_budget/run.py:894` joins two imports on one line so that `main` stays at the long-function limit. When `main` is next touched, moving its printing block out would serve better than the joined line. `sw/litex/test_ctrl_memory.py:111-113` is left with three blank lines. |

## Prior findings at this head

| Finding | Status at `140b5875` | Evidence |
|---|---|---|
| R883-7-F1 / R884-7-F1 (idiom gate red) | CLOSED at its cause | Gate rc 0 and budget unchanged; the moves verified as moves (`receipts/moved_code.txt`); the gates each split touches pass |
| R883-7-F2 / R884-7-F4 (the shift claim) | CLOSED | `gptp.c:51-57`, `GPTP_SOFTWARE.md:241`, `ctrl_split_hot.txt:21-25,40-41` and `SPLIT_CONTROL_MEMORY.md:1201-1203` now say what the objects show (`receipts/runtime_shift_probe.txt`); the list's entries are unchanged |
| R883-7-F3 / R884-7-F3 (escaping plants) | CLOSED for every plant reported then. The class recurs as **R884-8-F1**, with two other plants | `receipts/admission_plants.txt`, `receipts/closed_loop_plants.txt` |
| R884-7-F2 (THE DRAIN after a full-due take) | CLOSED: kept, stated, asserted and planted. Keeping it is sound (below) | `ctrl_loop.h:616-617`; `GPTP_SOFTWARE.md:237,246`; the README's arms table; L29c `:2177-2182`. `admission-looks-past-due` and the reviewer's `rv-bit-cleared-at-due` are both caught |
| R883-7-F4 / R884-7-F6 (contract and readability) | CLOSED, with residue R2 and R6 | `ctrl_loop.h:610-626`; `stated()` at `ctrl_loop.c:261-272`; why-comments at `:220-221` and `:388-390`; `gptp_mbx.h:51-56`; the assertion and its plant |
| R884-7-F5 (86 graded groups) | CLOSED | `GPTP_SOFTWARE.md:209,218,302` and the PR table carry the qualifier and name the 24 windows |
| R884-7-F7 (arms table) | CLOSED | `sw/firmware/ctrl/README.md:481-482` |
| R883-7-F5 (live PR body) | CLOSED, with residue R5 | The pre-merge sections carry "Record of its own head"; the two memory-tile entries and the `gptp.c` gap owed before #872 are stated |
| R883-7-F6 (rulings not on #884) | CLOSED at its cause; the anchors are RETAINED as residue R1 | issuecomment-7270139470 carries the three rulings |
| R883-7-R1, R883-7-R2, R884-7-R1, R884-7-R2, R883-4-R1, R883-4-R2, R883-4-R3 | APPLIED | `GPTP_SOFTWARE.md:204,211`; `ctrl_memory_ledger.py:6`; `ctrl_split_hot.txt:8-9`; `gtest/README.md:239-241`; `aecp_face_mutants.py:3-11`; `test_unit_driver.cpp:157` |
| R884-7-R3 (one edition) | NARROWED, retained as R884-8-R3 | Five of this PR's six citations name the 2020 edition |
| R884-7-R4, R884-7-R5 | APPLIED in the live body | The superseded banner; the closed loop now builds the loop with the admission |
| R884-1-F1 to F5, R884-2-F1, R884-3-F1; the findings of R883-1 to R883-5 | RESOLVED, retained | The delta touches `gptp.c` only in a comment and touches no HDL; the images are byte-identical |

### R884-7-F2 judged: is keeping the deferral sound?

Yes, on four grounds.

- **The ruling.** The ruling of 17:07 fixes the order as serve-last, adds no aging bound, and under its option (iii)
  allows no further lever. Changing the take would change the gPTP image's bytes and re-open a measurement the
  ruling closed.
- **THE SHARE.** The deferral only removes work from a pass that took the gptp channel's full due. It can never
  lengthen a pass.
- **The measurement already contains it.** The measured image at `336ed581` is byte-identical to the head's, so its
  held rows include the deferral. They stand at most 0.355 ms above the plain image's, under the ruled 0.75 ms cap.
- **Scope.** No plain image compiles it, and no image built with gPTP is a qualified configuration on one hart.

The wait is bounded by the channel's admission burst, which the pages do not say (S1).

## Lens results

- `[R884] PASS Conformance - sw/firmware/ctrl/gptp/gptp.c:51-57 and docs/design/GPTP_SOFTWARE.md:203-241 against issuecomment-7270139470 and the RV32 objects - the lever's wording, the two-hart contingency, the 86-group qualifier and the kept bounds read true; no figure moved because no image moved`
- `[R884] PASS RTL - sw/firmware/ctrl/loop/ctrl_loop.c:217-227,261-272,364-401, ctrl_loop.h:610-631, sw/firmware/ctrl/gptp/gptp_mbx.c:33-35 - the helper, the comments and the assertion against the header's contract; widths and the signed compare unchanged; 48 harness images and the 1x1/1if platform image byte-identical to 40ef67f6; no HDL in the delta`
- `[R884] PASS Robustness - ctrl_loop.h:621-625 with receipts/admission_place_probe.txt (head-loop lines) and receipts/static_assert_plant.txt - the no-clock and held paths behave as the header states at the head; a cost at THE SHARE does not build; the deferral of THE DRAIN is bounded and inside the measurement`
- Tests: UNCLEAN, R884-8-F1.
- Docs: UNCLEAN, R884-8-F2.

## Reviewer-owned ledger

| Lens | State | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | CLEAN | `gptp.c:51-57`; `GPTP_SOFTWARE.md:11,198-241,302`; `ctrl_split_hot.txt` header and entries; `SPLIT_CONTROL_MEMORY.md:1201-1203`; the rulings comment; `receipts/runtime_shift_probe.txt`, `hot_list_check.txt`, `coverage_floor_compare.txt` | R884-8 | `140b5875f068f2d218937658536204dd20b0e118` |
| RTL | CLEAN | `ctrl_loop.c:217-227,261-272,364-401`; `ctrl_loop.h:610-631`; `gptp_mbx.c:33-35`; `gptp_mbx.h:51-56`; `receipts/harness_images_head.txt`, `harness_images_t40.txt`, `platform_image_identity.txt` | R884-8 | `140b5875f068f2d218937658536204dd20b0e118` |
| Robustness | CLEAN | `ctrl_loop.h:621-625`; `gptp_mbx.c:35`; L29b's no-clock and own-tier rows; `receipts/static_assert_plant.txt`, `admission_place_probe.txt` | R884-8 | `140b5875f068f2d218937658536204dd20b0e118` |
| Tests | UNCLEAN (R884-8-F1) | `test_port_loop.cpp:2105-2186`; `loop_admission_mutants.py`; `tb/verilator/gptp_sw/Makefile`, `sim_main.cpp:594-596`, `gptp_sw_mutants.py`; the eight split modules; `coverage.ratchet`; the receipts above | none | none |
| Docs | UNCLEAN (R884-8-F2) | `GPTP_SOFTWARE.md`; `SPLIT_CONTROL_MEMORY.md:176,1198-1203`; `sw/firmware/ctrl/README.md:481-482,541-546`; `sw/firmware/gtest/README.md:236-241`; `tb/verilator/ctrl_service_budget/README.md`; `docs/testing/CI_WORKFLOWS.md:658`; `docs/testing/TESTING.md:935-962`; the live PR body; the docs gates | none | none |

Code the delta does not touch keeps its earlier verdicts: R884-4 at `165476c7` for the PR before the merge, and
R884-7 at `40ef67f6` for the merge delta, whose findings are closed or carried above.

The three clean lenses are banked at `140b5875` only. A commit that answers F1, F2 or the residue un-covers the lens
whose artifacts it touches, and that lens is covered again at the new head.

## Independent checks run in this round

- All probes ran in scratch copies of the tree at `140b5875` and at `40ef67f6`, never in the review clone.
- Tools: the pinned Verilator 5.050 (identity checked: `Verilator 5.050 2026-07-01 rev v5.050`), the pinned RV32
  compiler the firmware gate finds, the host C and C++ compiler, and a Python environment with the LiteX packages.
- Scripts, each with a header that says what it does and how to run it: `scripts/admission_plants.py`,
  `admission_place_probe.py`, `closed_loop_plants.py`, `static_assert_plant.py`, `harness_images.py`,
  `platform_image.py`, `moved_code.py`, `channel_of_equivalence.py` and `unused_imports.py`.
- The comment-rule scan read the 753 added lines of every non-Markdown file in the delta for comment IDs, reviewer
  and round labels, lane labels and private paths, and found none.
- At most 16 jobs ran at once. No bank, no Vivado, no container, no hardware and no GitHub write.

## Real limits

- **No standard's text was opened.** The "should" of IEEE 802.1AS-2020 B.2.3, the "shall" of the 2011 edition and
  the new citation of Table 11-4 for the EtherType (`window_stimulus.py:18`) are judged for consistency with the
  repository's other citations only.
- **The measurement was not re-run.** The full legs, the held rows and the routes at `336ed581` stand for the head
  by image identity. This round reproduced 49 of the author's 58 identical images. The nine `plat_ledger.py` builds
  rest on the author's receipt.
- **The harness self-test (about 50 minutes) and the firmware gate's four shards were not re-run.** For the split
  they rest on the syntax-tree comparison, the `channel_of` equivalence and the author's receipts. The author's
  harness receipt ran on a lane tree whose harness sources are `35c91be4`'s. The hosted firmware mutant and unit
  jobs succeeded at the exact head.
- **The reviewer plants are graded by this packet's scripts,** not by the repository's table. One is an equivalent
  mutant (S2), and one is caught by L11, L23 and L23b and not by an L29 test.
- **The 24 `backlog-adp@verify` windows at 8x8/2if stay unmeasured for the gptp record,** as the page now says.
- **Environment.** The doc path gate reports 1 allowlisted path here and 2 in the author's receipt; both exit 0.
- **No manager source bank ran at this head,** and none is claimed. Hosted contexts were read, not accepted: when
  read, the `verilator-suites` and `yosys-portability` aggregates were not yet recorded. Physical calibration was
  not run, and a skipped field context is not hardware proof.

## Pending manager duties

- Carry F1 and F2 to the author, and re-review Tests and Docs at the head that answers them. If that head changes
  no firmware source, the image identity needs no new proof; if it does, the identity is owed again.
- The residue checklist: R884-8-R1 to R6. R1's anchors are a commit to two pages. R4 and R5 are edits of the live
  PR body.
- Hosted exhaustive contexts and the local replica at the final head; validation of the current-dev merge
  candidate; the second positive review; the completion ledger.
- The owner or manager decision the author's report raises on the 1x1/1if route (+0.023 ns against the +0.030 ns
  floor), before a bench image is needed. It is not part of this delta.
- Owed before the line merges onward (#872), as the pages state: the `gptp.c` coverage gap, the census shape for
  the software build, and the qualification on a two-hart image.

R884-8 FINISHED
