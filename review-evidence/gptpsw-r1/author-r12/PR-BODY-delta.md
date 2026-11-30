# PR #966: merging dev-soft-core-optimisation 287bf06f, and its round-8, round-9 and round-10 fixes

> Fourteen commits on `884-gptp-firmware` past the reviewed base: thirteen pushed (to `83dbf50f`), the last local.
> The first seven were reviewed at
> `40ef67f6`:
> - `511018f5`: the merge;
> - `d2df1a3f`: the hot list relearned on it, and the memory ledger it measures;
> - `bfde88dd`: the gPTP port's divide by one-bit shifts;
> - `e9e34621`: the loop's admission for gptp records, the channel served last of tier 1;
> - `336ed581`: the admission's check read after THE DRAIN's charge (no change in behaviour);
> - `4a8b2004`: a test of the admission on the paths `fw_coverage` found untested (test only);
> - `40ef67f6`: `GPTP_SOFTWARE.md` for option (iii): gPTP in firmware documented two-hart only, its points reported.
>
> Five answer both reviews of `40ef67f6`, and were reviewed at `140b5875`:
> - `c741319f`: THE ADMISSION's contract stated in full, the loop's code made plain, test L29c, its planted defects in
>   `loop_admission_mutants.py`;
> - `2ff5e660`: the gPTP closed loop built as a gPTP image builds the loop, and the adapter's stated cost checked;
> - `35c91be4`: eight Python modules back under the idiom gate's 1,000 lines;
> - `d4a29be5`: the pages, the hot list's header and the source comments true at the head;
> - `140b5875`: the coverage ratchet re-recorded at the head's measurement, the gPTP port's gap stated as owed.
>
> One answers both reviews of `140b5875`:
> - `83dbf50f`: the stated channel's two live place rules tested and planted; each 2026-11-29 ruling cited by its time
>   and item, the design pages anchored to the rulings comment; the stated take's comments and the new modules'
>   headers true.
>
> One answers R883-9 (R884-9 was POSITIVE at `83dbf50f`):
> - `80893b97`: L29c's held and no-clock cases post a stated record past the due, so a stated take given a cap short of
>   its due fails; the short cap planted as `admission-cap-short` (test only).
>
> No commit since `40ef67f6` changes a firmware image (proved below), so the measurements at `336ed581` stand.
> This text describes the delta for the composition review.

## For the live PR body, round 10 (owed by the manager; R883-9-R1, R883-9-R2, R883-9-R3)

The live body carries the Round 9 section already. Apply these edits:
1. Add as the first line of "The planted defects, all caught at `d4a29be5`": "At `83dbf50f` the table holds 14:
   these 12, `admission-gated-by-rotation` and `admission-cap-not-given` (Round 9). At `80893b97` it holds 15, with
   `admission-cap-short` (Round 10)." (R883-9-R1)
2. In the Round 8 table, row R883-7-F6, the commit cell "(owed)" becomes "`83dbf50f` (Round 9)". (R883-9-R2)
3. In "No image changes in round 8", the memory table's `8x8-one-interface` row: "the ruling of 12:48" becomes "the
   ruling of 12:48, item 5". (R883-9-R3)
4. Add the "Round 10" section below, before "Round 9".
5. Replace "Validation" and "Routes" with the sections of the same names below.

## Round 10: what R883-9 changed (`80893b97`)

| Finding | What changed |
|---|---|
| R883-9-F1 (MINOR, Tests): L29c's held and no-clock cases claimed "its due" but posted one stated record, so a stated take given a cap short of its due passed | Each case posts `CTRL_LOOP_RX_PER_PASS + 1` stated records and asserts that exactly the due is taken (`due_c + due_d`). The short cap (`l->rx_cap = 1u;`) is planted as `admission-cap-short` (R883-9-S1) and caught on "L29c the stated channel is given its due where the rotation zeroed the cap"; the no-clock case fails on its own words with it too. `GPTP_SOFTWARE.md`'s verification table counts 15. Test only: every image is byte-identical (Validation) |
| R883-9-R1 to R883-9-R3 | Live PR body edits 1 to 3 above |
| R883-9-R4 | The author packet's `REPORT.md` opens with a statement per round: round 8 over its heads `d4a29be5` to `140b5875`, round 9 at `83dbf50f`, round 10 at `80893b97` |
| R883-9-S2 | Not taken (optional): a stated record that waits on the admission also keeps THE DRAIN back for that pass. The behaviour predates the delta and is unchanged |

## For the live PR body (owed by the manager; R883-7-F5, R883-8-R1, R883-8-R2, R884-8-R4, R884-8-R5)

The live body's top half, from "Behavior and integration" to "Owed before onward integration or qualification",
carries the round-8 markers already. Apply these edits:
1. "Two memory-tile entries moved, by #884's ruling of 2026-11-29" (Measurements and validation) becomes: "Two
   memory-tile entries moved: `platform-8x8-two-interfaces` 65.0 to 65.5 by #884's ruling of 2026-11-29, 08:58,
   item 2, and the size fixture's `8x8-one-interface` 58.5 to 59.0 by the ruling of 12:48, item 5, both recorded as
   debt." (R883-8-R1)
2. "with the executable sources and layout of final head `165476c7...`" becomes "... of the then head
   `165476c7...`". (R884-8-R5)
3. In "Validation", "At `d4a29be5`, in clean clones, unless named: ... the closed loop: baseline PASS, 15/15 plants
   killed" becomes the "Validation" section below, at `83dbf50f`: the closed loop there ran in a clean clone at the
   head. (R884-8-R4)
4. In the round-8 table, the R883-7-F4 row's "why-comments on the cap's save and restore" becomes "why-comments on
   the cap's save and restore (round 9 states the restore's purpose truly: nothing later in the pass reads it
   differently today)". (R883-8-R2)
5. Add the "Round 9" section below after the round-8 table.

The three rulings of 2026-11-29 are posted ([#884, issuecomment-7270139470](https://github.com/kebag-logic/milan-fpga/issues/884#issuecomment-7270139470)); `83dbf50f` anchors the two design
pages' citations to them (R883-7-F6).

## Round 9: what each finding of R883-8 and R884-8 changed (`83dbf50f`)

| Finding | What changed |
|---|---|
| R884-8-F1: two live rules of the stated channel's place had no test that could fail | L29c gains two cases, each with its plant in `loop_admission_mutants.py`. With the records held to their cap (`rx_held`, as SRP's rebuild after a link change holds them), the rotation zeroes the cap and the stated take is still given its due (`admission-cap-not-given`). With no clock, a record another tier-1 channel left does not hold the stated channel back; only tier 1's first channel does (`admission-gated-by-rotation`). Both are caught on their own words. L29c's dead store `rx = probe.rx` is gone. Test-only: no firmware source moved |
| R883-8-F1, R884-8-R2: misattributed and date-only ruling citations | Every citation names its ruling by time and item. THE ADMISSION is the 12:48 ruling's item 2, its first lever; serve-last and no aging bound are the 17:07 ruling's item 3; the hot list's unrelearned order is 12:48 item 4 (the fixes stay apart from the merge and the relearn, and none may change a plain image), and the text says so; the divide is 12:48 item 2, its third lever; the ledger entries are 08:58 item 2 and 12:48 item 5. Source comments carry no comment ID |
| R883-7-F6, R884-8-R1: the design pages' anchors | `GPTP_SOFTWARE.md` (the two-hart line, 17:07 item 5; no aging bound, 17:07 item 3) and `SPLIT_CONTROL_MEMORY.md` (the platform entry, 08:58 item 2; the size fixture's entry, 12:48 item 5; the unrelearned order, 12:48 item 4) link to the rulings comment |
| R883-8-F2: the stated take's two statements no behaviour depends on | The comments now say what is true: the take's `most` is its cap, so it never reads its `stop`, and THE ADMISSION reads `l->deadline` itself; the cap is put back so `rx_cap` keeps its meaning for the rest of the pass, though nothing after reads it differently today. L29c's state assertion is labelled an invariant, not a behaviour, and so is `admission-cap-not-restored` in the table's docstring and the page's verification table. The statements stay: removing them changes the gPTP images and re-opens the measurement RULING-1707 closed; the comment-only fix moves no byte (proved below) |
| R883-8-F3: leftovers in the modules the idiom fix made | `tx_ring.tx_records`'s docstring says frame; `suite_measure.py` loses its shebang and carries the SPDX lines the other modules carry (R884-8-S4); `test_ctrl_memory.py` keeps two blank lines where `Stim` was cut |
| R884-8-F2: `ctrl_memory_bus.py` named in no page | `TESTING.md`'s memory-test paragraph names it and the memory test's three older helpers, `ctrl_memory_elf.py`, `ctrl_memory_probe.py` and `ctrl_memory_mutant.py` (R883-8-S7) |
| R884-8-R3: one 2011-edition citation left | `FR_NFR.md`'s NFR-SCOUT-03 cites IEEE 802.1AS-2020 B.2.3, "a shall in the 2011 edition's B.2.3" |
| R884-8-R6, R883-8-S4: two hard sentences | `gptp_mbx.c`: "a cost THE SHARE could never leave free would starve its channel, so this one is held under it"; `ctrl_loop.c`'s `stated()`: "such a channel is served last of tier 1" |
| R883-8-S5, R884-8-S1: THE DRAIN's wait after full-due takes | The header and `GPTP_SOFTWARE.md` state the bound: passes that each take the full due defer THE DRAIN again, so its wait lasts while the gptp channel holds a due a pass, which its rate bucket bounds (a burst of seven an interface, refilled one every 10 ms) |
| R883-8-S2: L29c's literals | Derived from `CTRL_LOOP_RX_PER_PASS` |
| R883-8-S6: the EtherType's clause | `window_stimulus.py` cites 11.3.5, as `mailbox.yaml`'s gptp channel does |

Not done, optional: R883-8-S1 and R884-8-S3 (the static assertion held under THE SHARE less THE DRAIN's slice; the
assertion stays as reviewed), R883-8-S3 (a unit case on the top channel; the closed loop kills that plant), R884-8-S2
(the stop is now stated in the comment, R883-8-F2), R884-8-S5 (`run.main`'s joined import, for when `main` is next
touched).

## Round 8: what each finding of R883-7 and R884-7 changed

| Finding | What changed | Commit |
|---|---|---|
| R883-7-F1, R884-7-F1: the Python idiom gate red | Each module the merge summed past 1,000 lines moves one cohesive part into a module of its own; the budget is unchanged (table below) | `35c91be4`, `c741319f` |
| R883-7-F2, R884-7-F4: "no record calls the runtime's variable shifts" | Worded true: the divide no longer calls `__lshrdi3` or `__ashldi3`, and the servo's interval still calls `__ashrdi3` once per Sync and Follow_Up pair (`gptp.c`, `GPTP_SOFTWARE.md`). The hot list's two drop lines and its "learned at the head" sentence, and `SPLIT_CONTROL_MEMORY.md`, now say what is true. No code changes, so no lever | `c741319f`, `d4a29be5` |
| R883-7-F3, R884-7-F3: planted defects that escaped | Test L29c holds the order, the due and the cap; the closed loop checks the adapter's stated cost. Every reviewer plant is now caught | `c741319f`, `2ff5e660` |
| R884-7-F2: THE DRAIN deferred after the stated channel's full due | Kept, and stated: the header, `GPTP_SOFTWARE.md`'s admission and held-row text, and the arms table. L29c asserts it, and the `admission-looks-past-due` plant fails L29c on its words. Changing it would re-open the measurement, which the ruling of 17:07 closes | `c741319f`, `d4a29be5` |
| R883-7-F4, R884-7-F6: the contract and the code's readability | Header contract below; `stated()` replaces the `#ifdef` inside the rotation's condition; why-comments on the cap's save and restore (round 9 states the restore's purpose truly: nothing later in the pass reads it differently today) and on the clock reuse; `GPTP_MBX_RECORD_US` worded as the measured figure it is; a cost THE SHARE could never leave free is refused at compile time (`gptp_mbx.c`) | `c741319f` |
| R884-7-F5: the 8x8/2if record figure | "the largest over the 86 groups the leg grades", in all three places and the table; the 24 `backlog-adp@verify` windows named as carrying none | `d4a29be5` |
| R884-7-F7: the arms table | The `port` row names THE ADMISSION's rules and how the arm builds the loop; the `portable` row says it is the one arm on the plain loop | `c741319f` |
| R883-7-F5: the PR body | Text above, for the manager | (packet) |
| R883-7-F6: the rulings are not on #884 | Public-safe text for the manager (`RULINGS-884-public.md`), posted as issuecomment-7270139470; the pages' anchors in round 9 | (packet), `83dbf50f` |

Residue, all applied in `d4a29be5`: R883-7-R1 and R2 (the wording in `GPTP_SOFTWARE.md`), R884-7-R1 (`ctrl_memory_ledger.py`
"seven images"), R884-7-R2 and R883-3-R1 (the comment ID in the hot list's header), R883-4-R2 (`aecp_face_mutants.py`'s
docstring), R883-4-R3 (`test_unit_driver.cpp`, `ok[21]`). R884-7-R3: this PR's own citations of the 10 ms turnaround now
name IEEE 802.1AS-2020 B.2.3 (checked against both editions: 2020 says "should", 2011 "shall", the 2011 one noted).
`docs/reference/STRICTER_READINGS.md:109` is the fabric plane's reading and not this PR's file, so it keeps its 2011
citation.

### THE ADMISSION, as the header now states it (`ctrl_loop.h`)

- While the loop has a clock, a record with a stated cost starts only while the pass's remaining share holds that
  cost. Otherwise it waits, its channel's bit kept, for a later pass (#884's ruling of 2026-11-29, 12:48, item 2).
- A stated channel that is neither tier 1's first nor THE DRAIN's is tier 1's last, out of the rotation (17:07,
  item 3). It is served only in a pass whose first channel left no record, whatever the other tier-1 channels left,
  after their takes, its due and no more, given where the rotation zeroed the cap.
- Its take ends at its due with its bit kept, as any take that ends on its limit, even when that emptied its ring. So
  THE DRAIN's channel waits for the next pass then, and again after each pass that takes the full due; the gptp
  channel's rate bucket bounds that run.
- A stated channel that is tier 1's first or THE DRAIN's keeps its tier, and tier 1's last does not serve it again.
  No shipped image states one.
- With no clock, a stated record is taken at its due, in the same place.
- A waiting record has no aging bound (17:07, item 3). The full legs measure the wait.
- The loop refuses no cost. `gptp_mbx.c` asserts at compile time that `GPTP_MBX_RECORD_US` is under THE SHARE.
  Planted at 2,000 us, the adapter does not build.

### The planted defects, all caught at `83dbf50f`

`loop_admission_mutants.py` holds 14, each failing the `port` arm at the L29, L29b or L29c assertion its words quote:
- the two that `ctrl_mutants.py` held;
- L29b's five;
- seven for the place rules:
  - `admission-before-first-done` (served while the first channel holds records);
  - `admission-gated-by-rotation` (R884-8's `rv-open-after-rotation`: held back by any tier-1 channel's records);
  - `admission-cap-not-given` (R884-8's `rv-cap-not-given`: the stated take on the zeroed cap);
  - `admission-due-one`, `admission-past-due`, `admission-looks-past-due` (the due, and THE DRAIN's deferral);
  - `admission-cap-not-restored`, the one that changes no behaviour: an invariant of the loop's state, caught by
    L29c's read of the field, and labelled so.

`gptp_sw_mutants.py` holds 15, `attach-states-no-cost` among them, killed by the closed loop at the head.

### The Python idiom gate, fixed at the cause

The merge summed both sides' additions in seven modules that each side held at 1,000 lines or fewer. `e9e34621` took
`ctrl_mutants.py` past the limit too. Each now moves one cohesive part into a module of its own. Each new module
starts with a header saying what it does and how it is tested, and the repository's docs name it.

| Module, lines at `40ef67f6` | Now | What moved, and where |
|---|---:|---|
| `scripts/suite_shards.py`, 1006 | 869 | the `--measure` log reader and its self-test, to `scripts/suite_measure.py` (the flag and `--selftest` are unchanged; `test_suite_cancellation.py`'s fixture installs it beside the selector) |
| `sw/litex/test_ctrl_memory.py`, 1001 | 946 | arm 3's Wishbone cycles, to `sw/litex/ctrl_memory_bus.py` |
| `ctrl_service_budget/build.py`, 1012 | 959 | `symbols` and `code_modules`, to `link_map.py` (build.py imports both, so `hooks_build.py` and the self-test's stubs are unchanged) |
| `ctrl_service_budget/grade.py`, 1005 | 972 | `tx_records` and `TX_RING`, to `tx_ring.py` |
| `ctrl_service_budget/run.py`, 1001 | 983 | `print_joins`, to `join_grade.py`, beside the bounds it prints |
| `ctrl_service_budget/scenario.py`, 1001 | 968 | `descriptor_value` and `map_edit`, to `aem_image.py` |
| `ctrl_service_budget/selftest.py`, 1005 | 981 | `stimulus` and `channel_of`, to `window_stimulus.py` (`channel_of`'s gptp test written plainly) |
| `sw/firmware/ctrl/test/ctrl_mutants.py`, 1004 | 998 | the admission's two mutants (line 244 among them), to `loop_admission_mutants.py` |

`check_py_idiom.py` rc 0 at `d4a29be5`: long module 10 of 10, over-long line 0 of 0, long function 9 of 9, every other
ratchet at or under its budget. `scripts/py_idiom.budget` is unchanged. R883's attribution probe lists the base's own
ten modules at the head.

## No image changes in rounds 8 to 10

The firmware commits change comments, a header's contract, one static helper and a static assertion, and every image
is byte-identical to `40ef67f6`'s, at `d4a29be5`, at `83dbf50f` and again at `80893b97` (clean clones):
- all 48 images the CPU budget harness links (`build.firmware`): eight arms at 1x1, 8x8/1if and 8x8, plain and
  `--with-gptp`;
- the 9 ELFs `plat_ledger.py` builds: the five platform images, the 8x8/1if gPTP one among them, and the four
  split-SoC stand-in and mapped images;
- the 1x1/1if platform image built `--sw-gptp`, `e8e2a49f...5366b749`, the routed bitstream's firmware.

So the full legs, the held rows, the plain identity to `d2df1a3f` and the three 8x8/1if routes, all at `336ed581`,
stand for the head; the 1x1/1if route was run again at the head (Routes). The plain loop's preprocessed tokens differ now, by the `stated()` helper. R883-7-F4's verification
accepts the ELF identity in its place, and that identity is the stronger proof.

## What the merge brings in

- 444 commits of `dev-soft-core-optimisation`, from `59b09884` to `287bf06f`.
- The base's submodule pins, unchanged: gptp-processor `3ce71b76`, lwSRP `e27b34c9`, tsn-c-stack `5a07d9b7`. This PR
  moves no pin.
- Mailbox contract 2.5 stays this PR's. The base is at 2.4, so the two do not collide.

## How each conflict was resolved

- **CPU-budget harness** (`build.py`, `scenario.py`, `selftest.py`, `README.md`): the base's ledgered 8x8/1if point
  (#584) and this PR's gPTP points are kept side by side. The gPTP windows run after every base window, so a plain
  build's group order is the base's.
- **Split datapath bench** (`tb_split_top.sv`, `sim_split.cpp`): the base's `N_STREAMS_P` (#948) and this PR's
  `GPTP_SW_P` are both kept, and `check_identity` and `check_gptp` both run.
- **Firmware boundary gate** (`ctrl_configs.py`, `sw/firmware/ctrl/README.md`): five Verilator builders, the base's
  `input_loopback_dp` (#979) and this PR's `gptp_sw`.
- **Sweep sharder and CI** (`scripts/suite_shards.py`, `.github/workflows/rtl.yml`, `docs/testing/*`):
  - the base's figures and its eight milan_dp legs (#998);
  - this PR's `gptp_sw` 860 s and `gptp_tsu` 120 s, both provisional;
  - split-sw's 22 s on milan_dp leg 2, where the round-robin deal puts the inventory's index 26.
  With them merged, 27 workers left seven regular workers over the 1,276 s budget, up to 1,304 s. So a 28th worker
  is added, as #979 added the 27th. The fail-fast lists come from `ci_gate_workflows.py`.
- **Register reference**: regenerated from the merged RTL.
- **Hot list** (`ctrl_split_hot.txt`, `ctrl_split.ld`; `d2df1a3f`): learned again by the base's four windows on the
  1x1/1if image, arm A, built `--with-gptp`.
  - 325 functions are learned. The filter over 144 link maps drops seven: the base's five, and the compiler
    runtime's `__lshrdi3` and `__ashldi3`, which only gPTP images then linked. Since `bfde88dd` no image links them.
  - 318 entries are listed, 24 of them gPTP's, and every map is clean. Round 8 changes the header's comments only;
    `ctrl_hot.py --check` reads the same 318 entries in the same order. Round 9 re-cites its licence to run
    unrelearned (12:48 item 4), comments again.
  - The fix commits run on this order unrelearned: they change no plain image.
- **Memory ledger** (`ctrl_memory.py`, `ctrl_memory_ledger.py`, `test_ctrl_memory.py`, `SPLIT_CONTROL_MEMORY.md`,
  `GPTP_SOFTWARE.md`), every figure measured:

  | Entry | Change | Why |
  |---|---|---|
  | `platform-8x8-two-interfaces` | 65.0 -> 65.5 | #884's ruling of 2026-11-29 (08:58), item 2: contract 2.5's 64 B of `ctrl_plat` and about 200 B of `rom` |
  | `8x8-one-interface` (size fixture) | 58.5 -> 59.0 | the ruling of 12:48: contract 2.5's 176 B on the `declaring-outputs` arm, 48 B past 58.5 |
  | `8x8-one-interface-gptp` | 62.0 | 3.0 over its plain arm |
  | `8x8-two-interfaces-gptp` | 66.5 | 4.0 over (3.5 before the merge) |
  | `platform-8x8-one-interface-gptp` | 64.5, `ctrl_plat` 20,480 B | 3.5 over |

## Plain images (`--sw-gptp` off) against 287bf06f

- They differ only by contract 2.5 and the relearned link order.
- The 12 objects that differ are all in `mbx_contract.h`'s dependency closure.
- A control build, 287bf06f with only the contract-2.5 generator set, leaves a residue of five objects. Each traces to
  this PR's statements: the TIMESTAMP event, `mbx_pub_gptp`, the face's gPTP answer port.
- The fix commits leave them alone: the 28 plain ELFs are byte-identical at `336ed581` to `d2df1a3f`'s, and every
  image is byte-identical at `d4a29be5` to `40ef67f6`'s.
- The plain CSR map is unchanged.
- In the plain gateware every module elaborates identically, with two exceptions:
  - `milan_datapath`: identical logic cells, plus contract 2.5's five ports to `KL_mbx`;
  - `KL_ctrl_split`: contract 2.5's ingress trailer, gated off by `GPTP_P = 0`; its equivalence is 698 of 1,008
    points proven, the rest inconclusive in the RX FIFO's data path.

## Software gPTP needs the second hart (#884's ruling of 2026-11-29, 17:07, option (iii))

The ruling accepted this configuration at 8x8/1if if its full leg kept THE SHARE, and otherwise chose option (iii):
the PR merges with the gPTP points reported, gPTP in firmware documented two-hart only (#872). The full leg did not
keep it.

| At `336ed581`, full legs, built `--with-gptp` | 8x8/1if (125 groups) | 8x8/2if (110 groups) | Bound |
|---|---:|---:|---|
| Work passes over THE SHARE | **2** of 391,945 | **16** of 301,286 | none |
| Worst work pass | **2.111 ms** (`srp-register-both`) | **4.370 ms** (`srp-register-both-owed`) | 2.000 ms |
| A gptp record under the composed load, last released | 9.555 ms | **11.581 ms**, the largest over the 86 graded groups | 10 ms |
| Pdelay turnaround | 0.244 ms | 0.398 ms | 10 ms, IEEE 802.1AS-2020 B.2.3 |
| Held rows above the plain image's, most | +0.355 ms | | reported |

- **8x8/1if:** the two passes over THE SHARE are SRP passes, 2.111 and 2.062 ms. The gPTP adapter runs 75 cycles
  in each, so no gptp record is in them. The plain image's same passes at the same head take 1.921 and 1.845 ms:
  the gPTP image's layout makes SRP's code about 19,000 cycles dearer. THE ADMISSION cannot bound that, and the
  ruling allows no further lever.
- **8x8/2if:** the gptp record is past 10 ms. It is the largest over the 86 groups the leg grades. The 24
  `backlog-adp@verify` windows are refused and carry no gptp figure, and at 8x8/1if the leg's largest is in that
  family (`backlog-adp@verify-7`). The sixteen passes over THE SHARE are in the SRP registration groups and
  `aecp-largest-notice`. Their number and groups are the base's: the plain image and `287bf06f` have the same
  sixteen, up to 3.671 and 4.025 ms. The gPTP image's are up to 0.70 ms longer.
- **Refused in the gPTP image's legs**, reported with the points: GET_AS_PATH at both points, answered SUCCESS from
  the adapter's snapshot as designed; at 8x8/2if the 24 `backlog-adp@verify` groups; at 8x8/2if
  `aecp.register_burst`'s three probes, in both images.
- **The plain images are unchanged**, and no plain ledger moves. No held ledger is added for a gPTP point.

## Validation

At `80893b97`, in clean clones (0 tracked files modified before and after every gate):
- every image byte-identical to round 9's, so to `40ef67f6`'s: the 48 harness images (the reviewer's four among
  them), the 9 `plat_ledger.py` images, and the 1x1/1if `--sw-gptp` platform image `e8e2a49f...5366b749`, which the
  route's prep built again at the head;
- the `port` arm 56/56, the `portable` arm 53/53; the 15 admission mutants caught, each on its own words,
  `admission-cap-short` on "L29c the stated channel is given its due where the rotation zeroed the cap";
- R883-9's probes, re-run at the head with its scripts unedited: `admission_probe.py`, the baseline passing, the 15
  table mutants caught, `rev-cap-one` now caught, `rev-gate-both` caught, `rev-stop-unread` passing (equivalent, as
  the comment states), `rev-rx-per-pass-3` leaving L29c unaffected; `held_due_probe.py`'s two runs of the head's test
  (its two strengthened runs patch the fixture the head now holds): clean code 0 failures, the cap of one 2 failures,
  each on its case's own words, as the probe's strengthened test did at `83dbf50f`;
- the firmware gate's four shards: 4/4 rc 0, no escape; shard 1's control table 890 of 890 caught (889 and
  `admission-cap-short`);
- `fw_coverage --check` PASS (42 files; `ctrl_loop.c` 246/246 lines, 268/268 branches; `gptp.c` 667/706, 346/437,
  unchanged), its self-test 29/29; `load_grade --check`; `egress_ledger --selftest` (18 mutants);
  `plat_ledger --self-test` (0 findings);
- `check_py_idiom.py` and its self-test, 54/54; `check_cpp_idiom`, `check_sh_idiom`; `check_gptp_docs`;
- the docs gates: inventory, paths, style, em-dash (0 findings over 622 added lines), TOC and anchors, docs_check.

Carried from `83dbf50f`, since no file in their scope changed (the commit touches `test_port_loop.cpp`,
`loop_admission_mutants.py` and `GPTP_SOFTWARE.md` only): the gPTP closed loop (baseline PASS, 51 checks; 15/15
plants killed), the harness self-test, the firmware boundary gate, `check_sv_idiom`, `suite_shards --selftest`,
`ci_gate_workflows --check`, `test_suite_cancellation`, `test_ctrl_memory`, `ctrl_hot --check` and `--self-test`.

At `336ed581` (the measured firmware, unchanged since): the full legs and their plain and base counterparts, the
held rows, `egress_ledger --point 8x8-1if` on the plain image, and the 8x8/1if routes below.

## Routes (`--sw-gptp`, gating recipe; #818's floor: WNS >= +0.030 ns and WHS >= 0 at every corner)

8x8/1if at `336ed581`, whose images are unchanged since, so they stand for the head; 1x1/1if at the head `80893b97`,
best of three directives (the 2026-10-30 rule).

| Route | LUT | FF | Block RAM tiles | DSP | WNS / WHS, worst corner | Floor |
|---|---:|---:|---:|---:|---|---|
| 8x8/1if ExtraPostPlacementOpt | 39,739 | 48,227 | 100.5 | 7 | +0.073 / +0.036 ns | met |
| 8x8/1if AltSpreadLogic_high | 39,750 | 48,227 | 100.5 | 7 | +0.192 / +0.036 ns | met, the winner |
| 8x8/1if ExtraTimingOpt | 39,754 | 48,227 | 100.5 | 7 | +0.186 / +0.036 ns | met |
| 1x1/1if AltSpreadLogic_high | 27,187 | 37,748 | 82 | 7 | +0.023 / +0.036 ns | not met |
| 1x1/1if **ExtraTimingOpt** | 27,186 | 37,748 | 82 | 7 | **+0.078 / +0.036 ns** | **met, the best of three** |
| 1x1/1if ExtraPostPlacementOpt | 27,213 | 37,748 | 82 | 7 | +0.001 / +0.036 ns | not met |

At every 1x1/1if directive the worst setup path is the same reset fanout into the AAF packetizer (no logic level,
18.8 to 18.9 ns of route), with no gPTP or mailbox cell on it; the directives' spread is placement on that net. The
fabric plane was not routed at this head, so the area against it is not a measured A/B.
