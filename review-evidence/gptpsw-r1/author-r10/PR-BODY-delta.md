# PR #966: merging dev-soft-core-optimisation 287bf06f, and its round-8 fixes

> Twelve local commits on `884-gptp-firmware`, not pushed. The first seven were reviewed at `40ef67f6`:
> - `511018f5`: the merge;
> - `d2df1a3f`: the hot list relearned on it, and the memory ledger it measures;
> - `bfde88dd`: the gPTP port's divide by one-bit shifts;
> - `e9e34621`: the loop's admission for gptp records, the channel served last of tier 1;
> - `336ed581`: the admission's check read after THE DRAIN's charge (no change in behaviour);
> - `4a8b2004`: a test of the admission on the paths `fw_coverage` found untested (test only);
> - `40ef67f6`: `GPTP_SOFTWARE.md` for option (iii): gPTP in firmware documented two-hart only, its points reported.
>
> Five answer both reviews of `40ef67f6`. None changes a firmware image (proved below), so the measurements at
> `336ed581` stand:
> - `c741319f`: THE ADMISSION's contract stated in full, the loop's code made plain, test L29c, its planted defects in
>   `loop_admission_mutants.py`;
> - `2ff5e660`: the gPTP closed loop built as a gPTP image builds the loop, and the adapter's stated cost checked;
> - `35c91be4`: eight Python modules back under the idiom gate's 1,000 lines;
> - `d4a29be5`: the pages, the hot list's header and the source comments true at the head;
> - `140b5875`: the coverage ratchet re-recorded at the head's measurement, the gPTP port's gap stated as owed.
>
> This text describes the delta for the composition review.

## For the live PR body (owed by the manager; R883-7-F5, R884-7-R4, R884-7-R5)

The live body's top half, from "Behavior and integration" to "Owed before onward integration or qualification",
still describes the pre-merge head as current. Apply these before the composition review:
1. As the first line of the block that opens "At `631dc544`, with the executable sources and layout of final head
   `165476c7`", add: "Superseded by Round 5 and this text below: measured before `287bf06f` was merged; at the head
   the gPTP points are reported, not held."
2. Mark every pre-merge section the same way, as the record of its own head. In particular, none of these is
   current:
   - "final head `165476c7`";
   - "Work passes over the share | 0/5,139 | 0/5,217";
   - "All seven held 8x8/1if rows pass their unchanged ledger";
   - "59/64 RAMB36 ... 62 RAMB36, 152,072 B ROM ... `ctrl_plat` 20,160 B";
   - "Its 286 sections include 15 gPTP sections";
   - the route at `a6323318` as "the routed 8x8/1if software-gPTP image".
3. Replace "No CPU bound or allocated memory-tile limit changed" with: "No CPU bound changed. Two memory-tile
   entries moved, by #884's ruling of 2026-11-29: `platform-8x8-two-interfaces` 65.0 to 65.5 and the size
   fixture's `8x8-one-interface` 58.5 to 59.0, both recorded as debt."
4. After the closed loop's "48/48, 14/14 plants" in "Validation", add: "(at `40ef67f6` the closed loop built the loop
   without the admission; since `2ff5e660` it builds it as a gPTP image does, 15 plants)".
5. After "`gptp.c` at 665/704 lines and 346/437 branches" (now 667/706 and 346/437, re-recorded), add: "`gptp.c` is below Mark II's 100 % target. The
   recorded figure is a floor that must not fall, and the gap must close before the optimisation-to-`dev-soft-core`
   PR (#872)."
6. Post the three rulings of 2026-11-29 on #884 (`RULINGS-884-public.md` in this packet), then anchor the two design
   pages' citations to them (R883-7-F6).

## Round 8: what each finding of R883-7 and R884-7 changed

| Finding | What changed | Commit |
|---|---|---|
| R883-7-F1, R884-7-F1: the Python idiom gate red | Each module the merge summed past 1,000 lines moves one cohesive part into a module of its own; the budget is unchanged (table below) | `35c91be4`, `c741319f` |
| R883-7-F2, R884-7-F4: "no record calls the runtime's variable shifts" | Worded true: the divide no longer calls `__lshrdi3` or `__ashldi3`, and the servo's interval still calls `__ashrdi3` once per Sync and Follow_Up pair (`gptp.c`, `GPTP_SOFTWARE.md`). The hot list's two drop lines and its "learned at the head" sentence, and `SPLIT_CONTROL_MEMORY.md`, now say what is true. No code changes, so no lever | `c741319f`, `d4a29be5` |
| R883-7-F3, R884-7-F3: planted defects that escaped | Test L29c holds the order, the due and the cap; the closed loop checks the adapter's stated cost. Every reviewer plant is now caught | `c741319f`, `2ff5e660` |
| R884-7-F2: THE DRAIN deferred after the stated channel's full due | Kept, and stated: the header, `GPTP_SOFTWARE.md`'s admission and held-row text, and the arms table. L29c asserts it, and the `admission-looks-past-due` plant fails L29c on its words. Changing it would re-open the measurement, which the ruling of 17:07 closes | `c741319f`, `d4a29be5` |
| R883-7-F4, R884-7-F6: the contract and the code's readability | Header contract below; `stated()` replaces the `#ifdef` inside the rotation's condition; why-comments on the cap's save and restore and on the clock reuse; `GPTP_MBX_RECORD_US` worded as the measured figure it is; a cost THE SHARE could never leave free is refused at compile time (`gptp_mbx.c`) | `c741319f` |
| R884-7-F5: the 8x8/2if record figure | "the largest over the 86 groups the leg grades", in all three places and the table; the 24 `backlog-adp@verify` windows named as carrying none | `d4a29be5` |
| R884-7-F7: the arms table | The `port` row names THE ADMISSION's rules and how the arm builds the loop; the `portable` row says it is the one arm on the plain loop | `c741319f` |
| R883-7-F5: the PR body | Text above, for the manager | (packet) |
| R883-7-F6: the rulings are not on #884 | Public-safe text for the manager (`RULINGS-884-public.md`) | (packet) |

Residue, all applied in `d4a29be5`: R883-7-R1 and R2 (the wording in `GPTP_SOFTWARE.md`), R884-7-R1 (`ctrl_memory_ledger.py`
"seven images"), R884-7-R2 and R883-3-R1 (the comment ID in the hot list's header), R883-4-R2 (`aecp_face_mutants.py`'s
docstring), R883-4-R3 (`test_unit_driver.cpp`, `ok[21]`). R884-7-R3: this PR's own citations of the 10 ms turnaround now
name IEEE 802.1AS-2020 B.2.3 (checked against both editions: 2020 says "should", 2011 "shall", the 2011 one noted).
`docs/reference/STRICTER_READINGS.md:109` is the fabric plane's reading and not this PR's file, so it keeps its 2011
citation.

### THE ADMISSION, as the header now states it (`ctrl_loop.h`)

- While the loop has a clock, a record with a stated cost starts only while the pass's remaining share holds that
  cost. Otherwise it waits, its channel's bit kept, for a later pass.
- A stated channel that is neither tier 1's first nor THE DRAIN's is tier 1's last, out of the rotation. It is served
  only in a pass whose first channel left no record, after every other tier-1 take, its due and no more.
- Its take ends at its due with its bit kept, as any take that ends on its limit, even when that emptied its ring. So
  THE DRAIN's channel waits for the next pass then (R884-7-F2).
- A stated channel that is tier 1's first or THE DRAIN's keeps its tier, and tier 1's last does not serve it again
  (R883-7-F4(a)). No shipped image states one.
- With no clock, a stated record is taken at its due, in the same place.
- A waiting record has no aging bound, by the ruling of 17:07. The full legs measure the wait (R883-7-F4(b)).
- The loop refuses no cost. `gptp_mbx.c` asserts at compile time that `GPTP_MBX_RECORD_US` is under THE SHARE
  (R883-7-F4(c)). Planted at 2,000 us, the adapter does not build.

### The planted defects, all caught at `d4a29be5`

`loop_admission_mutants.py` holds 12, each failing the `port` arm at the L29, L29b or L29c assertion its words quote:
- the two that `ctrl_mutants.py` held;
- L29b's five, which were a one-off receipt until now (R883-7-S1);
- five for the rules that had no test:
  - `admission-before-first-done` (R883's `open-ignored`, R884's `served-while-first-left-records`);
  - `admission-due-one` (R883's `due-one`);
  - `admission-past-due` (R884's `served-past-its-due`);
  - `admission-looks-past-due` (THE DRAIN's deferral);
  - `admission-cap-not-restored` (R884's `cap-not-restored`).

`gptp_sw_mutants.py` adds `attach-states-no-cost` (R884's), killed by the closed loop's new check.

Both reviewers' own plant probes were re-run at `d4a29be5`, unchanged:
- R883's four: `open-ignored` and `due-one` now fail L29c; `boundary` fails L29 and `udiv-short` the gptp arm, as
  before;
- R884's six: five fail the `port` arm (L29, L29c). `attach-states-no-cost` passes it, as expected, since that arm
  builds no adapter; the closed loop kills it.

One disclosure: the cap's restore (`l->rx_cap = cap`) changes no behaviour in any configuration today. Every pass
sets `rx_cap` again before its first take, and THE DRAIN zeroes it when a clock is bound. With no clock, the rotation
zeroes it only when a channel kept its bit, so THE DRAIN does not run in that pass. L29c holds it as the state the
comment states ("the rotation's cap is put back"), so `admission-cap-not-restored` is caught by that assertion of
state, not by a change in what the loop takes.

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

## No image changes in round 8

The firmware commits change comments, a header's contract, one static helper and a static assertion, and every image
is byte-identical to `40ef67f6`'s:
- all 48 images the CPU budget harness links (`build.firmware`): eight arms at 1x1, 8x8/1if and 8x8, plain and
  `--with-gptp`;
- the 9 ELFs `plat_ledger.py` builds: the five platform images, the 8x8/1if gPTP one among them, and the four
  split-SoC stand-in and mapped images.

So the full legs, the held rows, the plain identity to `d2df1a3f` and the four routes, all at `336ed581`, stand for
the head. The plain loop's preprocessed tokens differ now, by the `stated()` helper. R883-7-F4's verification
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
    `ctrl_hot.py --check` reads the same 318 entries in the same order.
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

At `d4a29be5`, in clean clones, unless named:
- every image byte-identical to `40ef67f6`'s: 48 harness images, 9 platform and split-SoC images;
- `check_py_idiom.py` and its self-test, 54/54; `check_cpp_idiom`, `check_sh_idiom`, `check_sv_idiom`;
- the docs gates: inventory, paths, style, em-dash (0 findings over 609 added lines), TOC and anchors, docs_check;
- `suite_shards --selftest`, `ci_gate_workflows --check`, `test_suite_cancellation`, `test_ctrl_memory`,
  `ctrl_hot --check` and `--self-test` (318 entries, unchanged), `plat_ledger --self-test` (0 findings, 9/9),
  `load_grade --check`, `egress_ledger --selftest` (18 mutants), the firmware boundary gate (both legs);
- the harness self-test: 0 failures, on the harness sources of `35c91be4` (`d4a29be5` changes one comment in them);
- the closed loop: baseline PASS, 15/15 plants killed (built as the gPTP image builds the loop);
- the `port` arm 56/56, the `portable` arm 53/53, the `gptp` arm 64/64; the 12 admission mutants caught;
- both reviewers' probes, re-run at the head: R883's shift probe, attribution, plants; R884's helper probe, mutants
  and arms; the static assertion's plant;
- the firmware gate's four shards: 4/4 rc 0, no escape; shard 1's control table carries 887 caught, the 877 of `4a8b2004`
  and the 10 new admission mutants;
- `fw_coverage --check` PASS at `140b5875` (42 files; `ctrl_loop.c` 246/246 lines, 268/268 branches; `gptp.c`
  667/706, 346/437), its self-test 29/29; `140b5875` changes nothing else any gate here reads.

At `336ed581` (the measured firmware, unchanged since): the full legs and their plain and base counterparts, the
held rows, `egress_ledger --point 8x8-1if` on the plain image, and the routes below.

## Routes (`--sw-gptp` at `336ed581`, gating recipe; #818's floor: WNS >= +0.030 ns and WHS >= 0 at every corner)

The images are unchanged since, so these stand for the head.

| Route | LUT | FF | Block RAM tiles | DSP | WNS / WHS, worst corner | Floor |
|---|---:|---:|---:|---:|---|---|
| 8x8/1if ExtraPostPlacementOpt | 39,739 | 48,227 | 100.5 | 7 | +0.073 / +0.036 ns | met |
| 8x8/1if AltSpreadLogic_high | 39,750 | 48,227 | 100.5 | 7 | +0.192 / +0.036 ns | met, the winner |
| 8x8/1if ExtraTimingOpt | 39,754 | 48,227 | 100.5 | 7 | +0.186 / +0.036 ns | met |
| 1x1/1if AltSpreadLogic_high | 27,187 | 37,748 | 82 | 7 | +0.023 / +0.036 ns | **not met**, by 7 ps |

The 1x1/1if worst path is a reset fanout into the AAF packetizer's buffer (no logic level, 18.9 ns of route), with
no gPTP or mailbox cell on it. The fabric plane was not routed at this head, so the area against it is not a
measured A/B. Whether the 1x1/1if route stands is an owner or manager decision.
