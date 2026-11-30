# PR #966: merging dev-soft-core-optimisation 287bf06f

> Seven local commits on `884-gptp-firmware`, not pushed:
> - `511018f5`: the merge;
> - `d2df1a3f`: the hot list relearned on it, and the memory ledger it measures;
> - `bfde88dd`: the gPTP port's divide by one-bit shifts;
> - `e9e34621`: the loop's admission for gptp records, the channel served last of tier 1;
> - `336ed581`: the admission's check read after THE DRAIN's charge, so the loop's planted defects find the lines
>   they quote (no change in behaviour);
> - `4a8b2004`: a test of the admission on the paths `fw_coverage` found untested (test only);
> - `40ef67f6`: `GPTP_SOFTWARE.md` for #884's ruling of 2026-11-29 (17:07), its option (iii): gPTP in firmware
>   documented two-hart only, its points reported.
>
> The firmware is measured at `336ed581`; the two commits after it change a test and that document, no firmware.
> This text describes the delta for the composition review.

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
  is added, as #979 added the 27th. The fail-fast lists come from `ci_gate_workflows.py`. The sharder, fail-fast,
  suite-pieces and gate-workflow self-tests pass.
- **Register reference**: regenerated from the merged RTL.
- **Hot list** (`ctrl_split_hot.txt`, `ctrl_split.ld`; `d2df1a3f`): learned again by the base's four windows on the
  1x1/1if image, arm A, built `--with-gptp`.
  - 325 functions are learned. The filter over 144 link maps (eight arms, three points, plain and gPTP) drops seven:
    the base's five, and the compiler runtime's `__lshrdi3` and `__ashldi3`, which only gPTP images linked.
  - 318 entries are listed, 24 of them gPTP's, and every map is clean.
  - The relearn moves no object's bytes. It moves 8 B of `rom` at three platform points and no tile.
- **Memory ledger** (`ctrl_memory.py`, `ctrl_memory_ledger.py`, `test_ctrl_memory.py`, `SPLIT_CONTROL_MEMORY.md`,
  `GPTP_SOFTWARE.md`), every figure measured:

  | Entry | Change | Why |
  |---|---|---|
  | `platform-8x8-two-interfaces` | 65.0 -> 65.5 | #884's ruling of 2026-11-29 (08:58), item 2: contract 2.5's 64 B of `ctrl_plat` and about 200 B of `rom` |
  | `8x8-one-interface` (size fixture) | 58.5 -> 59.0 | the same rule: contract 2.5's 176 B on the `declaring-outputs` arm, 48 B past 58.5 |
  | `8x8-one-interface-gptp` | 62.0 | 3.0 over its plain arm |
  | `8x8-two-interfaces-gptp` | 66.5 | 4.0 over (3.5 before the merge) |
  | `platform-8x8-one-interface-gptp` | 64.5, `ctrl_plat` 20,480 B | 3.5 over |

  The pinned sizes are `PLAT_1X1_2` 20,032 B, `PLAT_8X8_2` 22,080 B and `PLAT_8X8_1_GPTP` 20,480 B (the admission's
  fields among them). `plat_ledger.py --self-test` reports 0 findings and 9/9 controls.

## Plain images (`--sw-gptp` off) against 287bf06f

- They differ only by contract 2.5 and the relearned link order.
- The 12 objects that differ are all in `mbx_contract.h`'s dependency closure.
- A control build, 287bf06f with only the contract-2.5 generator set, leaves a residue of five objects. Each traces to
  this PR's statements: the TIMESTAMP event, `mbx_pub_gptp`, the face's gPTP answer port.
- The fix commits leave them alone: the 28 plain ELFs (24 size-fixture images, eight arms at three points, and 4
  platform images) are byte-identical at `336ed581` to `d2df1a3f`'s.
- The plain CSR map is unchanged.
- In the plain gateware every module elaborates identically, with two exceptions:
  - `milan_datapath`: identical logic cells, plus contract 2.5's five ports to `KL_mbx`;
  - `KL_ctrl_split`: contract 2.5's ingress trailer, gated off by `GPTP_P = 0`; its equivalence is 698 of 1,008
    points proven, the rest inconclusive in the RX FIFO's data path.

## The two fix commits, for THE SHARE at 8x8/1if

At `d2df1a3f` one work pass of `backlog-owed` in the gPTP image at 8x8/1if took 2.067 ms, over THE SHARE. Its trace
shows two gptp records after the AECP drain, about 0.14 ms each.

- `bfde88dd`, `gptp.c`'s `udiv64`: the same shift-and-subtract with constant one-bit shifts, so no record calls the
  runtime's `__lshrdi3` or `__ashldi3`, about 4,700 cycles fewer a divide. It is equivalent:
  - a new test holds it to the host's divide over edge and pseudo-random dividends, and a planted short loop is
    caught;
  - the closed loop is 48/48, 14/14 plants, with the lock table identical.
- `e9e34621` and `336ed581`, `ctrl_loop.c/.h` (THE ADMISSION) and `gptp_mbx.c/.h`: a channel may state the cost of
  one of its records. The gptp channel states 400 us (`GPTP_MBX_RECORD_US`): the heaviest pass's gPTP work where the
  port runs alone at its defined load, 39,859 cycles, rounded up.
  - **The order:** that channel is tier 1's last, served once every other tier-1 channel's take is done, up to its
    due. Each of its records starts only while the pass's remaining share holds that cost; otherwise it waits, its
    bit kept, for a later pass. Served last, the admission reads what the pass has really left; in the rotation it
    was read before the other channels' unconditional dues, and a held row stood 0.68 ms above plain.
  - Only images built with gPTP compile it (`CTRL_LOOP_ADMISSION`), so the plain ELFs are byte-identical.
  - The port arm builds the loop that way and tests it; the portable arm tests the plain loop. L29 holds the
    admission and the order (two mutants in `ctrl_mutants.py`).
  - `4a8b2004` adds L29b. At `336ed581`, `fw_coverage --check` refused `ctrl_loop.c` at 263/268 branches: five
    arcs of the admission no test took. L29b takes all five: a cost naming no channel changes nothing; with no
    clock a stated record is taken at its due; past the cap the admission reads the take's own clock; and a
    stated channel that is tier 1's first or THE DRAIN's is served by that tier alone. Five planted defects, one
    per arc, each fail L29b at the assertion naming it.

## Software gPTP needs the second hart (#884's ruling of 2026-11-29, 17:07, option (iii))

The ruling accepted this configuration at 8x8/1if if its full leg kept THE SHARE, and otherwise chose option (iii):
the PR merges with the gPTP points reported, gPTP in firmware documented two-hart only (#872). The full leg did not
keep it.

| At `336ed581`, full legs, built `--with-gptp` | 8x8/1if (125 groups) | 8x8/2if (110 groups) | Bound |
|---|---:|---:|---|
| Work passes over THE SHARE | **2** of 391,945 | **16** of 301,286 | none |
| Worst work pass | **2.111 ms** (`srp-register-both`) | **4.370 ms** (`srp-register-both-owed`) | 2.000 ms |
| A gptp record under the composed load, last released | 9.555 ms | **11.581 ms** | 10 ms |
| Pdelay turnaround | 0.244 ms | 0.398 ms | 10 ms, IEEE 802.1AS-2020 B.2.3 |
| Held rows above the plain image's, most | +0.355 ms | | reported |

- **8x8/1if:** the two passes over THE SHARE are SRP passes, 2.111 and 2.062 ms. The gPTP adapter runs 75 cycles
  in each, so no gptp record is in them. The plain image's same passes at the same head take 1.921 and 1.845 ms:
  the gPTP image's layout makes SRP's code about 19,000 cycles dearer. THE ADMISSION cannot bound that, and the
  ruling allows no further lever.
- **8x8/2if:** the gptp record is past 10 ms. The sixteen passes over THE SHARE are in the SRP registration groups
  and `aecp-largest-notice`, and the plain image at the same head has the same sixteen, up to 3.671 ms.
  `287bf06f` itself has the same sixteen on the same groups (up to 4.025 ms) and the same three `register_burst`
  refusals, so they are the base's, not this PR's.
- **Refused in the gPTP image's legs**, reported with the points:
  - GET_AS_PATH at both points: the harness states ENTITY_MISBEHAVING (its datapath leaves the face's window
    unanswered), and the gPTP image answers SUCCESS from the adapter's snapshot, as designed;
  - at 8x8/2if, the 24 `backlog-adp@verify` groups, each window opened outside its save's verify phase (the plain
    image grades the three run on it);
  - at 8x8/2if, `aecp.register_burst`'s three probes, in both images.
- **The plain images are unchanged:** the 28 plain ELFs are byte-identical to `d2df1a3f`'s. The plain 8x8/1if held
  rows are within their ledger (`egress_ledger.py --point 8x8-1if`, PASS) and identical to `d2df1a3f`'s, and no
  plain ledger moves.
- `GPTP_SOFTWARE.md` (Service bounds, Open items) states all of the above. No held ledger is added for a gPTP point.

## Validation

At `336ed581` (the firmware's head), unless named:
- the 28 plain ELFs byte-identical to `d2df1a3f`'s;
- `plat_ledger.py --self-test`: 0 findings, 9/9 controls; `test_ctrl_memory`, `ctrl_hot --check`;
- the port, portable, gptp and gptp_ubsan arms; the closed loop 48/48, 14/14 plants, the lock table identical;
- the firmware gate's four shards: 877 of 877 mutants caught at `4a8b2004`, 4/4;
- `fw_coverage`: its self-test 29/29; `--check` FAIL at `336ed581` (above), PASS (`ctrl_loop.c` 268/268 branches) at `4a8b2004`;
- `load_grade.py --check` PASS; `egress_ledger.py --selftest` PASS (18 mutants); `--point 8x8-1if` on the plain
  image PASS;
- the full legs and the plain and base counterparts (above);
- the docs gates (inventory, paths, style, em-dash, docs_check) at the last commit.

## Routes (`--sw-gptp` at `336ed581`, gating recipe; #818's floor: WNS >= +0.030 ns and WHS >= 0 at every corner)

| Route | LUT | FF | Block RAM tiles | DSP | WNS / WHS, worst corner | Floor |
|---|---:|---:|---:|---:|---|---|
| 8x8/1if ExtraPostPlacementOpt | 39,739 | 48,227 | 100.5 | 7 | +0.073 / +0.036 ns | met |
| 8x8/1if AltSpreadLogic_high | 39,750 | 48,227 | 100.5 | 7 | +0.192 / +0.036 ns | met, the winner |
| 8x8/1if ExtraTimingOpt | 39,754 | 48,227 | 100.5 | 7 | +0.186 / +0.036 ns | met |
| 1x1/1if AltSpreadLogic_high | 27,187 | 37,748 | 82 | 7 | +0.023 / +0.036 ns | **not met**, by 7 ps |

The 1x1/1if worst path is a reset fanout into the AAF packetizer's buffer (no logic level, 18.9 ns of route), with
no gPTP or mailbox cell on it. The fabric plane was not routed at this head, so the area against it is not a
measured A/B.
