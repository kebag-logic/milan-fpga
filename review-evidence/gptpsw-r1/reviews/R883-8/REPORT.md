[R883] NEGATIVE - exact head 140b5875f068f2d218937658536204dd20b0e118

# R883-8: internal independent review of PR #966 (issue #884), delta 40ef67f6..140b5875

Tree `a4c82464f947620d59e882be09bef47993c49421`. This is a delta round over five commits: `c741319f`, `2ff5e660`, `35c91be4`, `d4a29be5` and `140b5875`. Code the delta does not touch keeps its prior lens verdict.

I reconstructed the round from public state, in this order:

- AGENTS.md;
- the owner's pristine-code rule of 2026-11-29;
- issue #884's body and the three rulings of 2026-11-29 (issuecomment-7270139470);
- the diff and its history;
- the author's packet at `7ba919a2` (`review-evidence/gptpsw-r1/author-r10`).

I read the round-7 findings only after my own pass over the diff.

**Verdict in one line.** Every round-7 finding I was asked to check is closed at its cause except R883-7-F6, whose page anchors are still owed. The delta adds three MINOR findings:

- a misattributed ruling in THE ADMISSION's new contract;
- two dead statements in the stated take, whose why-comments claim a purpose they do not have;
- leftovers from the pristine-code rule in the modules the idiom fix created.

No firmware image changed. I reproduced that on five images.

## Method and my own evidence (all at the exact head unless stated)

| Probe | Result | Receipt |
|---|---|---|
| Image identity, `40ef67f6` vs `140b5875`, clean clones: the harness images 1x1/1if gPTP, 8x8/1if gPTP, 8x8/2if plain and gPTP, plus the 1x1/1if `--sw-gptp` platform image | 5 of 5 byte-identical, each equal to the author's published sha256 (platform `e8e2a49f…5366b749`) | `receipts/identity/` |
| Port, portable and gptp arms, unplanted | 56/56, 53/53, 64/64 | `receipts/plants/admission_plants.log` |
| The 12 mutants of `loop_admission_mutants.py`, graded by `ctrl_mutants.caught` | 12 of 12 caught by name | same |
| Six reviewer plants (port or gptp arm) | caught: `own-admission-boundary`, `own-udiv-short`, `own-stated-none`. Caught by a state check only: `own-cap-restored-to-due`. Survives: `own-take-stop-zero`. Survives the port arm: `own-last-skips-top-channel` | same, and `admission_plants-own-stated-none.log` |
| gPTP closed loop at the exact head (`CTRL_IMAGE_GPTP`), the bench's 15 plants and two of mine | baseline PASS; 15 of 15 killed, `attach-states-no-cost` among them; my `own-stated-top-channel-skipped` killed. My `own-stated-none` did not build (my plant's fault: unused parameters); its port-arm twin is caught | `receipts/closedloop/closedloop.log` |
| Runtime shifts in the head's gPTP images (pinned RV32 nm and objdump) | only `__ashrdi3` links, with one call site in `slave_try_pair` (`servo_pair` inlined, `gptp.c:558`); the plain 8x8/2if image links none | recorded in this table |
| Moved definitions (`35c91be4`), base against head, by AST source segment | 26 identical. Four differ only by a hoisted `import re`, a local `LEAST_MS`/`MOST_MS`, or `channel_of`'s equivalent `if` split | `receipts/probes/moved_defs.txt` (its rc 1 is the probe's diff signal) |
| `GPTP_MBX_RECORD_US` static assertion | 400u and 1999u compile; 2000u is refused at `gptp_mbx.c:35` | `receipts/probes/static_assert_probe.txt` |
| Gates | rc 0: `check_py_idiom` (long module 10 <= 10, over-long line 0), its self-test 54/54, cpp/sh idiom, `check_doc_style`, `check_doc_paths`, `docs_inventory`, `check_em_dash` (0 over 610 lines), `gen_toc` and its anchors, `docs_check`, `suite_shards --selftest`, `ctrl_hot --check` (318 entries in order) and `--self-test`, `test_ctrl_memory` | `receipts/gates/` |
| `test_suite_cancellation` | first run: one 60 s timeout in the hard-HUP case at host load average about 96, every other case passing. Re-run alone: PASS | `receipts/gates/test_suite_cancellation*.log` |
| `fw_coverage --check` (with lwSRP) | PASS, 42 files; `gptp.c` 667/706, 346/437; `ctrl_loop.c` 246/246, 268/268 | `receipts/coverage/fw_coverage-check.log` |
| Ratchet floors `40ef67f6` -> `140b5875` under `fw_coverage.compare`'s fraction rule | 0 lowered | `receipts/probes/ratchet_floors.txt` |
| Comment rule over the delta's 665 added non-Markdown lines (positive-controlled) | no lane label, round, reviewer ID or comment ID | (inline) |
| Clone integrity after the probes | HEAD, tree, index (`write-tree` = `a4c82464`), 0 porcelain, all six gitlinks at their pins | `receipts/probes/clone_integrity.txt` |
| Hosted checks at the head (read-only snapshot) | 65 success, 1 skipped (Physical gPTP, nightly), 20 queued or in progress; the manager owns acceptance | `receipts/probes/hosted_checks_snapshot.txt` |

## Round-7 findings, resolved or retained at this head

| Finding | Status | Evidence at `140b5875` |
|---|---|---|
| R883-7-F1 / R884-7-F1: the Python idiom gate red after `511018f5` | **CLOSED at cause** | Gate rc 0 and its self-test 54/54. `scripts/py_idiom.budget` and `check_py_idiom.py` are untouched by the delta, so the budget is unchanged. Each of the eight modules (1,001 to 1,012 lines at `40ef67f6`) is now 868 to 998 lines, each by moving one part out (`suite_measure.py`, `ctrl_memory_bus.py`, `link_map.py`, `tx_ring.py`, `join_grade.print_joins`, `aem_image.py`, `window_stimulus.py`, `loop_admission_mutants.py`). No behaviour change: `moved_defs.txt`, `suite_shards --selftest`, `test_ctrl_memory`, `test_suite_cancellation`. The harness `run.py --self-test` was not re-run (author receipt). |
| R883-7-F2 / R884-7-F4: the runtime-shift claim | **CLOSED** | `__lshrdi3` and `__ashldi3` are gone from every head image I built. `__ashrdi3` is called once, in `slave_try_pair`, which pairs each Sync with its Follow_Up. That is now stated in `gptp.c:55-57`, `GPTP_SOFTWARE.md:241`, `ctrl_split_hot.txt:40-41` and `SPLIT_CONTROL_MEMORY.md:1203`. |
| R883-7-F3 / R884-7-F3: escaping plants | **CLOSED** for escapes | My round-7 plants each have a caught equivalent: `open-ignored` is the table's `admission-before-first-done`; `due-one` is `admission-due-one`; `boundary` is `own-admission-boundary`; `udiv-short` is `own-udiv-short`. R884's plants: `served-past-its-due` is caught; `cap-not-restored` is caught by a state assertion only (see R883-8-F2). `attach-states-no-cost` is killed by the closed loop at the exact head. The author's closed-loop receipt was taken on a pre-commit working tree (`TREE 40ef67f6 + working edits`); my run at the head confirms it. |
| R884-7-F2: THE DRAIN deferred after a full-due take | **CLOSED; keeping it is sound** | Stated at `ctrl_loop.h:617-618`, `GPTP_SOFTWARE.md:237,246` and the arms table. Asserted by L29c (`test_port_loop.cpp:2176-2182`); the `admission-looks-past-due` plant is caught. Soundness: see "Judgements requested" below. |
| R883-7-F4 / R884-7-F6: the contract and readability | **CLOSED** except the restore's why (moved to R883-8-F2) | (a) `ctrl_loop.h:619-620`; (b) `:622-623`; (c) the static assertion, probed; (d) `stated()` at `ctrl_loop.c:261-271`; (f) `gptp_mbx.h:51-55`. (e): the clock-reuse comment at `ctrl_loop.c:219-221` is true. The restore's comment is not (R883-8-F2). ELF identity is re-proven in place of the preprocess probe, which F4's verification allows. |
| R884-7-F5: the 8x8/2if record figure | **CLOSED** | Qualified as "over the 86 graded groups" at `GPTP_SOFTWARE.md:209`, `:218` and `:302`, and in the PR table and bullet. 110 - 24 = 86. |
| R884-7-F7: the arms table | **CLOSED** | `sw/firmware/ctrl/README.md:481-482`. |
| R883-7-F5: the live PR body | **CLOSED** | The pre-merge sections carry a record-of-its-own-head marker (body lines 9, 32, 56, 114). Both memory-tile entries are there (lines 78, 320-321). The `gptp.c` gap is owed before #872 (line 119). No text claims a one-hart qualification. Line 78's citation is RESIDUE R883-8-R1. |
| R883-7-F6: the rulings of 2026-11-29 not on #884 | **RETAINED, MINOR, open** | The three rulings are posted (issuecomment-7270139470, identical to the packet's `RULINGS-884-public.md` but for "lane" -> "PR"). The two pages' citations are still unanchored: `GPTP_SOFTWARE.md:203,236` and `SPLIT_CONTROL_MEMORY.md:1202`. The PR body itself says "(owed)". |
| R883-7-R1, R883-7-R2 | applied | `GPTP_SOFTWARE.md:204`, `:211`. |
| R884-7-R1 | applied | `ctrl_memory_ledger.py:6` says "seven", and `ctrl_memory.LEDGERED` holds 7. |
| R884-7-R3 | resolved by the residue's own alternative | 2020 B.2.3 is cited with "a shall in the 2011 edition", at `GPTP_SOFTWARE.md:201`, the harness README:565, `scenario.py:100` and `test_gptp.cpp:1234`. `STRICTER_READINGS.md:109` is the fabric plane's reading, outside this delta; I accept leaving it. I could not open the standard's text. |
| R884-7-R4 | applied | PR body line 56. |

## New findings

### R883-8-F1 | MINOR | Conformance, Docs | `sw/firmware/ctrl/loop/ctrl_loop.h:610,622`; `sw/firmware/ctrl/plat/ctrl_split_hot.txt:24`; `docs/design/SPLIT_CONTROL_MEMORY.md:1202`; `docs/design/GPTP_SOFTWARE.md:236` | THE ADMISSION's contract attributes the no-aging-bound rule to the wrong ruling, and three citations name a date that three rulings share

**Authority and evidence.**

- `ctrl_loop.h:610` opens THE ADMISSION with "(#884's ruling of 2026-11-29 on the gPTP image's share)", which is the 12:48 ruling. `:622` then says "A waiting record has no aging bound, by the same ruling".
- The 12:48 ruling does not say that. Its admission lever says a record "otherwise waits for the next pass (the Pdelay turnaround … affords one pass of delay)".
- "No aging bound is added" is the 17:07 ruling, item 3, together with serve-last.
- So the new contract, added in `c741319f`, cites as authority for an unbounded wait the ruling that described a one-pass wait.
- `GPTP_SOFTWARE.md:236` cites the same rule as "the ruling of 2026-11-29", with no time.
- `ctrl_split_hot.txt:24` ("the images with gPTP run on this order without a relearn (#884's ruling of 2026-11-29)") and `SPLIT_CONTROL_MEMORY.md:1202` cite only the date. Three rulings carry that date. The nearest authority is 12:48 item 4: the fixes stay apart from the merge and the relearn, and none may change a plain image.
- R883-7-F6 required the form "#884's ruling of 2026-11-29, item N" in source comments.

**Impact.** A reader who checks the header's authority finds a ruling that says the opposite: one pass, not unbounded. The hot list's licence to skip a relearn cannot be traced to an item.

**Required outcome.**

- Each citation names its ruling by time and item. Source comments carry no comment ID.
- The no-aging-bound rule cites 17:07 item 3, as does serve-last if the header attributes it.
- The unrelearned order cites the item that permits it. If no item does, the text says what does.

**Verification.** Each citation, read against issuecomment-7270139470, resolves to an item that says what it is cited for. The docs gates stay at 0.

### R883-8-F2 | MINOR | RTL, Tests, Docs | `sw/firmware/ctrl/loop/ctrl_loop.c:387-399`; `sw/firmware/ctrl/test/test_port_loop.cpp:2175`; `sw/firmware/ctrl/test/loop_admission_mutants.py` (`admission-cap-not-restored`) | The stated take carries two statements no behaviour depends on, and its why-comment claims purposes for them

**Authority.** The owner's rule of 2026-11-29: no dead code, and comments say why, truly. AGENTS.md section 6, Tests: tests do not merely reproduce implementation assumptions.

**Evidence.**

- **The restore.** `l->rx_cap = cap;` (`:399`) is commented "the rotation's cap is put back for what follows" (`:389`).
  - Nothing that follows reads it differently. The only later reader is tier 2 at `:410`. With a clock, tier 2 zeroes the cap. With no clock, the rotation zeroes the cap only when a channel kept its bit, and then tier 2 does not run. Every pass resets the cap at `:175`.
  - The author's handoff says so ("One disclosure (Tests)").
  - My plant `own-cap-restored-to-due` and the table's `admission-cap-not-restored` are caught only by `EXPECT_EQ(loop_.rx_cap, 0u)`, a peek at internal state.
- **The stop.** `service_rx(l, ch, due, l->deadline, false)` (`:396`) passes `most == rx_cap == due`. `k >= l->rx_cap` therefore never holds, and `stop` is never read.
  - My plant `own-take-stop-zero` (stop set to `0u`) survives the port arm, 56/56.
  - The comment at `:387` ("not by the drain's clock") reads as if `l->deadline` bounded the take. The admission reads `l->deadline` directly at `:224`.

**Impact.**

- A maintainer looks for a consumer of the restored cap and of the stop, and finds none: the cognitive load the rule forbids.
- The mutation table counts a behaviour-equivalent mutant among its 12 "defects caught". That overstates what the tests prove about behaviour.

**Required outcome.**

- The comments state what is true: the restore keeps the field's meaning, though nothing later in the pass reads it today; the stop is unused because the take is held to its cap. Alternatively, the two statements go.
- Removing them changes the gPTP image and re-opens the measurement, which the author wants to avoid. A comment-only fix moves no byte.
- L29c's state assertion and `admission-cap-not-restored` are labelled as an invariant check, not a behavioural kill. They may be dropped if the restore goes.

**Verification.**

- Re-read `ctrl_loop.c:385-399` at the new head.
- If comment-only, the gPTP and plain ELFs stay byte-identical (`scripts/elf_identity_subset.py`).
- The table still catches its behavioural mutants.

### R883-8-F3 | MINOR | Tests, Docs | `tb/verilator/ctrl_service_budget/tx_ring.py:7,20`; `scripts/suite_measure.py:1,9`; `sw/litex/test_ctrl_memory.py:110-114` | Leftovers from the pristine-code rule in the modules the idiom fix created or cut

**Authority.** The owner's rule of 2026-11-29: clear headers, no dead code, re-read the diff as a human reviewer.

**Evidence.**

- `tx_ring.py`'s new module header says the output is "(cycle, channel, interface, frame) per record". Its only function's docstring, 13 lines below, says "cycle, channel, interface and length". The function returns the frame's bytes.
- `suite_measure.py` begins with `#!/usr/bin/env python3`, is mode 100644, and its docstring says "This module has no command line of its own". The shebang is dead and contradicts the header.
- `test_ctrl_memory.py:111-113`: three blank lines remain where `Stim` was cut (pycodestyle E303).

**Impact.** Small, but each one is the kind of contradiction a human reviewer has to stop and resolve, in files this round created to make the code easier to read.

**Required outcome.** The docstring says frame. The shebang goes, or the module gets the command line it denies. Two blank lines.

**Verification.** Read the three spots at the new head. `check_py_idiom.py`, `suite_shards.py --selftest` and the harness self-test stay green.

## Residue (wording only; no lens left unclean)

### R883-8-R1 | RESIDUE | Docs, Conformance | live PR #966 body, line 78 (the "Measurements and validation" section)

- "Two memory-tile entries moved, by #884's ruling of 2026-11-29" covers two different rulings.
- **Exact fix:** "Two memory-tile entries moved: `platform-8x8-two-interfaces` 65.0 to 65.5 by #884's ruling of 2026-11-29, 08:58, item 2, and the size fixture's `8x8-one-interface` 58.5 to 59.0 by the ruling of 12:48, item 5, both recorded as debt."

### R883-8-R2 | RESIDUE | Docs | live PR #966 body, the R883-7-F4 row of "Round 8: what each finding … changed"

- "why-comments on the cap's save and restore" describes a restore with no reader (R883-8-F2).
- **Exact fix:** once F2 is answered, say what the restore's comment now states.

## Suggestions (optional)

- **R883-8-S1 | Robustness.** `_Static_assert(GPTP_MBX_RECORD_US < CTRL_LOOP_SHARE_US)` admits 1999u, which would in practice almost never be admitted. Holding the constant under THE SHARE less the first channel's drain slice (`CTRL_LOOP_DRAIN_US`) would make the guard match the contract's intent.
- **R883-8-S2 | Tests.** L29c builds its posts from `CTRL_LOOP_RX_PER_PASS` but expects the literals `"CCCD"`, `"DD"` and `"DDC"` (`test_port_loop.cpp:2174,2180,2182`). Derive them from the same constant.
- **R883-8-S3 | Tests.** The port arm tests THE ADMISSION only with ADP as the stated channel. The image's stated channel is the contract's last, `MBX_CH_GPTP` = `MBX_N_CH - 1`. My `own-last-skips-top-channel` survives the port arm and is killed only by the closed loop. A unit case on the top channel would catch it in seconds.
- **R883-8-S4 | Docs.** Two sentences are hard to parse. `ctrl_loop.c:261` "…(THE ADMISSION), which serves it last of tier 1" could read "…; such a channel is served last of tier 1". `gptp_mbx.c:34` "one THE SHARE could never leave free" could read "a cost THE SHARE could never leave free".
- **R883-8-S5 | Docs, Robustness.** `GPTP_SOFTWARE.md:237` states the one-pass deferral after a full-due take. Together with "its due and no more", a burst of k gptp records holds THE DRAIN for about ceil(k/due) passes: k up to 7 per interface (`mailbox.yaml:1327`), the due 2, or 1 in a tick pass. One sentence would let a reader bound SRP's extra wait.
- **R883-8-S6 | Conformance.** `window_stimulus.py:18` cites "IEEE 802.1AS-2020 Table 11-4's EtherType". `mailbox.yaml:1315` cites "11.3.4 Table 11-3, 11.3.5" for the address and EtherType. Make the two agree, or name the constant once (the bare `0x88F7`).
- **R883-8-S7 | Docs.** `sw/litex/ctrl_memory_bus.py` is listed in no Markdown page. Its siblings `ctrl_memory_mutant.py` and `ctrl_memory_probe.py` are not either, while `TESTING.md:957` lists `ctrl_memory_decode.py`. One line beside it would cover the three helpers.

## Judgements requested

- **R884-7-F2, keeping the deferral.**
  - It is sound under RULING-1707 and THE SHARE, because it only defers tier 2 and never lengthens a pass.
  - RULING-1707 item 3 (serve-last, no aging bound) and option (iii) (the points reported, the held rows reported against the 0.75 ms cap) cover its effect.
  - The measurement at `336ed581` ran exactly this code: every image is byte-identical (above).
  - Deferrals in a row need at least a due of gptp records in each pass, so they are bounded by the channel's rate bucket. S5 asks for that bound in one sentence.
- **(a) No firmware image changed.** Reproduced on five images, two of them the 1x1/1if `--sw-gptp` platform image and the 8x8/2if plain image. All five equal the author's published hashes.
- **(b) The coverage ratchet at `140b5875`.** No floor lowered under the gate's own fraction rule, and `--check` passes at the head.
  - Some 100 % rows record a smaller covered count with a smaller total: `mbx_dma.h` 15/15 to 14/14, and `adp.c` branches 99/99 to 97/97. These are re-measurements, not drops.
- **(c) RULING-1707's contingency (iii) is unchanged.** These all say two harts only, with the one-hart points reported: `GPTP_SOFTWARE.md:11`, `:203-205`, `:302`, the PR's two-hart section, and the body's markers. I found no doc or PR text that claims a one-hart qualification.
- **(d) The pristine-code rule on touched files.** R883-8-F2, F3, S2, S4 and S7. The docs gates are all rc 0 at the head.

## Lens ledger (reviewer-owned)

| Lens | Status | Examined artifacts | Covering round | Exact head |
|---|---|---|---|---|
| Conformance | UNCLEAN (R883-8-F1, R883-7-F6) | `ctrl_loop.h:610-631` against the three rulings in issuecomment-7270139470; `gptp.c:51-57` and the head images' runtime symbols; `GPTP_SOFTWARE.md:196-302`; the PR body; `window_stimulus.py:18`; `mailbox.yaml:1308-1328` | R883-8 | `140b5875` |
| RTL | UNCLEAN (R883-8-F2) | `ctrl_loop.c:184-245,257-271,356-420` (the admission, `stated()`, tier 1's last, the rx_cap lifecycle from `:175`); `gptp_mbx.c:33-35,207-212`; `gptp_mbx.h:48-56`; `gptp.c:51-72` | R883-8 | `140b5875` |
| Robustness | CLEAN | the drain deferral's bound against `mailbox.yaml:1316-1328`; the static assertion (`static_assert_probe.txt`); the admission's no-clock path and its boundary (`admission_plants.log`: `admission-no-clock-waits`, `own-admission-boundary`); the image identity (`receipts/identity/`) | R883-8 | `140b5875` |
| Tests | UNCLEAN (R883-8-F2, F3) | `test_port_loop.cpp:2101-2186` (L29c); `loop_admission_mutants.py`; `ctrl_mutants.py:28,616`; the closed loop's `Makefile:25-31`, `sim_main.cpp:594-596`, `gptp_sw_mutants.py:41-42`; the 12 + 6 + 17 plant results; the moved modules and `moved_defs.txt`; the gates and coverage receipts | R883-8 | `140b5875` |
| Docs | UNCLEAN (R883-8-F1, F2, F3, R883-7-F6) | `GPTP_SOFTWARE.md`, `SPLIT_CONTROL_MEMORY.md:1201-1204`, `CI_WORKFLOWS.md:658`, `sw/firmware/ctrl/README.md:481-482,543-546`, `sw/firmware/gtest/README.md:236-242`, `ctrl_service_budget/README.md` (4 new lines and :565), `ctrl_split_hot.txt:1-45`, the new modules' headers, the PR body; docs gates rc 0 | R883-8 | `140b5875` |

## Real limits

- Not run by me:
  - the harness `run.py --self-test` (about 3,000 s) and the full legs;
  - the firmware gate's four shards;
  - the RV32 and boundary arms;
  - the census, the RTL benches and the preprocess identity probe.

  The delta touches no HDL. For these I rely on the author's receipts and on my identity proof.
- My image identity covers 5 of the 58 images the author lists, the two the brief required among them.
- I could not open the IEEE 802.1AS texts, so edition wording and table numbers are not verified (S6, R884-7-R3).
- The host ran other reviews alongside mine (load average about 96). The one cancellation timeout passed when re-run alone.
- My closed-loop `own-stated-none` plant was malformed and is not counted.
- The hosted snapshot was taken while 20 contexts were still queued or running.
- Physical calibration was not run. A skipped field context is not hardware proof.

## Pending manager duties

- Anchor the two design pages to issuecomment-7270139470 (R883-7-F6). Re-cite per R883-8-F1.
- Carry R883-8-R1 and R2 to the residue checklist, with the PR-body edits.
- Accept the hosted exhaustive contexts at the exact head once complete, and run the act replica.
- Validate the current-dev merge candidate: source base `287bf06f`, live dev `c4c59cfd`.
- The composition review items in the author's handoff: the merge delta, the 28th CI worker, the two ledger moves, `KL_ctrl_split`'s partial equivalence, and the 1x1/1if route at +0.023 ns, which is for the owner or manager to decide.

R883-8 FINISHED
