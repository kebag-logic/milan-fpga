# Protocol processor area baseline for issue #234

Measured 2026-10-03 for issue #234, the first step of the #229 area epic.
The [2026-10-07 re-baseline](#re-baseline-of-2026-10-07-processor-2ad2f845) records processor pin `2ad2f845` after merging dev `79b086d4` for #682.
Issue #686 re-recorded the three endpoints on 2026-10-08 after merging dev `291710b1`.
Issues #645 and #647 [re-recorded them](#re-baseline-of-2026-10-08-issues-645-and-647) on their merge of dev `6aa25dec`.
Issue #696 [re-recorded them](#re-baseline-of-2026-10-10-issue-696) with its `KL_maap` corrections on its merge of dev `8b61b709`.
Its [next record](#re-baseline-of-2026-10-10-issue-696-first-draw) added #696's first-draw change on its merge of dev `e8454e27`.
Issue #708's [record](#re-baseline-of-2026-10-16-processor-2cbed0a9) adopted processor `2cbed0a9` on its merge of dev `734eb780`.
Its [next record](#re-baseline-of-2026-10-22-processor-93fb0b2d-and-fpga-gptp-55680bff) adopted processor `93fb0b2d` and FPGA-gPTP `55680bff` for #771, under an owner exception.
Its [next record](#re-baseline-of-2026-10-23-issues-632-and-764) added the media clock phase alignment of #632 and #764 on its merge of dev `e5b480a3`, under two owner exceptions.
Its [next record](#re-baseline-of-2026-10-28-processor-f65c8ff7) adopted processor `f65c8ff7` for #799 on dev `97aab1d0`, under an owner decision.
Its [next record](#re-baseline-of-2026-11-06-processor-92100657) adopted processor `92100657` for #845 on dev `87e9d03a`, under a maintainer decision.
Its [next record](#re-baseline-of-2026-11-07-fpga-gptp-1616fc8f) adopted FPGA-gPTP `1616fc8f` for #843 on its merge of dev `1eb5289d`, under the same decision, and kept #845's standalone records.
Its [next record](#re-baseline-of-2026-11-08-processor-044cb25f-with-fpga-gptp-1616fc8f) adopted processor `044cb25f` for #851 on its merge of dev `0a75aa77`, the first image with all four lab fixes.
Its [next record](#re-baseline-of-2026-11-09-the-control-frame-drop-count) added #854's control-frame drop count on dev `ac0a01e3`, with no pin moved.
Its [next record](#re-baseline-of-2026-11-11-processor-801ef228) adopted processor `801ef228` for #883 on dev `46c971fa`; commit `732726660a` then re-recorded the route alone, with no section here.
The [current record](#re-baseline-of-2026-12-24-the-control-lanes-frame-fifo) re-records the route alone for #1115's control-lane frame FIFO on its merge of dev `6b996a74`, with no pin moved.
The later sections preserve combinations A through F as history.
Those earlier records cover the processor adoption and parent AAF packetizer change.
The #771 record moved the processor pin from `2cbed0a9` to `93fb0b2d` and the gPTP pin from `e4869fd0` to `55680bff`.
Dev then moved the processor pin to `ed211803` (#780), and the #799 record moved it to `f65c8ff7`; the gPTP pin stayed `55680bff`.
Dev then moved the gPTP pin to `135afd04` and the processor pin to `a9e84b66`, and the #845 record moved the processor pin to `92100657`.
The #843 record moved the gPTP pin to `1616fc8f`, and the #851 record moved the processor pin to `044cb25f`; the #854 record moved no pin.
Issue #883's record moved the processor pin to `801ef228`; the gPTP pin stays `1616fc8f`, and no later record moves a pin.
No processor source is edited.
The [area budget](../design/AREA_BUDGET.md#protocol-processor-budget-and-resource-gate) states the budget and the gate built on these figures.

## Contents

- **[Re-baseline of 2026-12-24, the control lane's frame FIFO](#re-baseline-of-2026-12-24-the-control-lanes-frame-fifo)** -- The current record: #1115's frame FIFO on the control lane at lane commit `13ce42ec`, the route alone on the recipe's three directives with ExtraPostPlacementOpt selected, the gate's refusal and its disposition, dev's DSP and RAMB18 moves since `732726660a`, A1's own share against `47184b3a` per directive, route-corner timing, worst paths and run receipts.
- **[Re-baseline of 2026-11-11, processor 801ef228](#re-baseline-of-2026-11-11-processor-801ef228)** -- The preceding section's record: #883's processor `801ef228` on dev `46c971fa`, gPTP kept at `1616fc8f`, remeasured at three endpoints, the route on the recipe's three directives with ExtraPostPlacementOpt selected, the change at each directive against the preceding record's own routes, sub-block movements, route-corner timing, worst paths and input receipts.
- **[Re-baseline of 2026-11-09, the control-frame drop count](#re-baseline-of-2026-11-09-the-control-frame-drop-count)** -- The preceding record: #854's control-frame drop count on dev `ac0a01e3`, remeasured at three endpoints, the route on the recipe's three directives with ExtraPostPlacementOpt selected, the change at one directive against the preceding record's own route, the tap's own share, sub-block movements, route-corner timing, worst paths and input receipts.
- **[Re-baseline of 2026-11-08, processor 044cb25f with FPGA-gPTP 1616fc8f](#re-baseline-of-2026-11-08-processor-044cb25f-with-fpga-gptp-1616fc8f)** -- The preceding record: processor `044cb25f` on the merge of dev `0a75aa77`, the first image with all four lab fixes, remeasured at three endpoints, the route on the recipe's three directives with AltSpreadLogic_high selected, the adoption's share on both bases, sub-block movements, route-corner timing, worst paths and input receipts.
- **[Re-baseline of 2026-11-07, FPGA-gPTP 1616fc8f](#re-baseline-of-2026-11-07-fpga-gptp-1616fc8f)** -- The preceding route record, under the same maintainer decision: FPGA-gPTP `1616fc8f` with processor `92100657` on the merge of dev `1eb5289d`, the route alone on the recipe's three directives with AltSpreadLogic_high selected, against dev's own route, the engine's share, route-corner timing and input receipts.
- **[Re-baseline of 2026-11-06, processor 92100657](#re-baseline-of-2026-11-06-processor-92100657)** -- The route record before it and the standalone records before the current ones, under a maintainer decision: processor `92100657` on dev `87e9d03a`, remeasured at three endpoints, the route on the recipe's three directives with ExtraTimingOpt selected, sub-block movements, route-corner timing and input receipts.
- **[Re-baseline of 2026-10-28, processor f65c8ff7](#re-baseline-of-2026-10-28-processor-f65c8ff7)** -- The preceding record, under an owner decision: processor `f65c8ff7` and mailbox contract 2.3 on dev `97aab1d0`, remeasured at three endpoints, the same figures as before the contract change, sub-block movements, route-corner timing and input receipts.
- **[Re-baseline of 2026-10-23, issues #632 and #764](#re-baseline-of-2026-10-23-issues-632-and-764)** -- The preceding record, under two owner exceptions: the media clock phase alignment on its merge of dev `e5b480a3`, remeasured at three endpoints, its share against dev's own route, the per-instance attribution, route-corner timing and input receipts.
- **[Re-baseline of 2026-10-22, processor 93fb0b2d and FPGA-gPTP 55680bff](#re-baseline-of-2026-10-22-processor-93fb0b2d-and-fpga-gptp-55680bff)** -- The preceding record, under an owner exception: both pins adopted on dev `d77a8afd`, remeasured at three endpoints, with this adoption's share against dev's own measurement, the per-donor 1x1 ledger, route-corner timing and input receipts.
- **[Re-baseline of 2026-10-16, processor 2cbed0a9](#re-baseline-of-2026-10-16-processor-2cbed0a9)** -- Processor `2cbed0a9` adopted on #708's merge of dev `734eb780`, remeasured at three endpoints, with its input difference from dev, unchanged policy, route-corner timing and input receipts.
- **[Re-baseline of 2026-10-10, issue #696 first draw](#re-baseline-of-2026-10-10-issue-696-first-draw)** -- #696's first-draw change after its dev merge, remeasured at three endpoints, with unchanged policy, route-corner timing, MAAP slack and input receipts.
- **[Re-baseline of 2026-10-10, issue #696](#re-baseline-of-2026-10-10-issue-696)** -- The MAAP correction lane's merge with dev remeasured at three endpoints, with unchanged policy, route-corner timing, MAAP slack and input receipts.
- **[Re-baseline of 2026-10-08, issues #645 and #647](#re-baseline-of-2026-10-08-issues-645-and-647)** -- The reviewed composition remeasured at three endpoints, with unchanged policy, route-corner timing and input receipts.
- **[Re-baseline of 2026-10-07, processor 2ad2f845](#re-baseline-of-2026-10-07-processor-2ad2f845)** -- The same processor after merging dev `79b086d4`, with all three endpoints remeasured, unchanged policy and the complete input-digest provenance.
- **[Re-baseline of 2026-10-06, processor 2ad2f845](#re-baseline-of-2026-10-06-processor-2ad2f845)** -- The adopted pin on dev `bd884631`, its recorded synthesis worker limit, three measured endpoints, corner timing and declaration-warning counts.
- **[Re-baseline of 2026-10-05, processor ead80360](#re-baseline-of-2026-10-05-processor-ead80360)** -- The adopted pin on dev `506d91db`, its three measured endpoints, storage mappings and changes from C.
- **[Re-baseline of 2026-10-03, after PR #634](#re-baseline-of-2026-10-03-after-pr-634)** -- The three endpoints measured again at dev `54643724`, their delta from the first record per endpoint and sub-block, and its sources: the AAF clock meter, one more name entry and the firmware ROM.
- **[Combinations](#combinations)** -- The first record's dev head and the next processor adoption, and the only functional HDL change between them.
- **[Method](#method)** -- The recipe, tools and clocks, the standalone clock taken from the build, and the 8x8 parameters from an elaboration.
- **[Shipping route](#shipping-route)** -- Whole-image LUT, FF, slice, block RAM, DSP and timing for both, the critical paths and the routed hierarchy.
- **[Standalone synthesis](#standalone-synthesis)** -- The wrapper alone at 1x1 and 8x8, and how far blocks a change did not touch still move.
- **[Processor sub-blocks](#processor-sub-blocks)** -- LUT, FF, RAMB, DSP and CARRY4 per SRP, ADP, ACMP, AECP, notification, NVM and packet-storage block, and the cost of each stream context.
- **[Storage mapping](#storage-mapping)** -- Which arrays became flip-flops, distributed RAM or block RAM, with source lines, flop counts and read-side logic.
- **[Yosys reconciliation](#yosys-reconciliation)** -- The flattened Yosys mapping of the same geometry, and the three contributions that explain its gap to Vivado.
- **[Reduction ranking](#reduction-ranking)** -- The 1x1 levers by measured cost and estimated saving, with #230, #232, #233 and #639 placed among them.
- **[Run receipts](#run-receipts)** -- Every Vivado and Yosys run's exit status, duration and log digest.

## Re-baseline of 2026-12-24, the control lane's frame FIFO

This re-baseline records [#1115](https://github.com/kebag-logic/milan-fpga/issues/1115)'s frame FIFO on the control lane (A1), the route alone.
It measures lane commit `13ce42eceae3b1538adefef4a6cf39663b6f9d7f`, which merges #1112's head `1de1cfde0424a988fffed93de9bbb099d012c1cb` with dev `6b996a742200416195d31d1a2f911259f8a70619`; the lane's later commits change no synthesis input; the processor pin stays `801ef228` and the gPTP pin `1616fc8f`.
The preceding record is commit `732726660a`'s, a route-only record with no section here; the standalone records stay [#883's](#re-baseline-of-2026-11-11-processor-801ef228), since `KL_pp_shadow` does not change.
From dev to the lane the synthesis inputs that move are A1's: `milan_datapath.sv` (the `ctl_tx_fifo` instance and its elaboration check) and `KL_reboot_ctrl.sv` (the REBOOT wait counts the FIFO).
Dev's own moves since `732726660a` are measured at #1112's commit `47184b3a`, routed the same way without A1.

**Gate verdict.** Against the preceding record `check` exits 1 on the route.
LUTs grew by 572 against a tolerance of 500, RAMB36 by 1 against 0 and DSPs by 2 against 0; FFs, slices, RAMB18 and timing pass.
The [manager disposition of 2026-12-24](../design/AREA_BUDGET.md#the-control-lanes-frame-fifo-2026-12-24) accepts the LUT and RAMB36 growth as A1's.
The DSP growth and the RAMB18 fall are dev's ([#1132](https://github.com/kebag-logic/milan-fpga/issues/1132)), recorded below and not counted in A1's figures.
Every tolerance, floor and ceiling stays unchanged.

The route was measured through the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) with `--single-thread-synthesis`, with `general.maxThreads` 32 and `synth.maxThreads` 1.
It is judged on its [route set](../testing/PP_SHADOW_BASELINE_RECIPE.md#resource-gate): the shipping route and its two comparison directives, placed from one synthesis checkpoint at the default seed.
The gate selected ExtraPostPlacementOpt, the shipping directive; the preceding record selected ExtraTimingOpt.
The resource gate reports matching measurement identities against the preceding record apart from that directive, the one flow difference it allows.

| Endpoint | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 54,574 | 55,328 | 15,849 | 72 / 26 | 17 | 3,783 | +0.196 | +0.033 |

| Directive | WNS / WHS, worst corner | LUT | FF | Slice | Free |
|---|---|---:|---:|---:|---:|
| ExtraPostPlacementOpt, selected | +0.196 / +0.033 ns | 54,574 | 55,328 | 15,849 | 1 |
| ExtraTimingOpt | +0.120 / +0.036 ns | 54,581 | 55,328 | 15,850 | 0 |
| AltSpreadLogic_high | +0.025 / +0.033 ns | 54,595 | 55,328 | 15,850 | 0 |

Every directive routes with no unrouted net and no routing error.
The selected route and ExtraTimingOpt meet the +0.030 ns WNS floor and the 0 ns WHS floor at every signoff corner; AltSpreadLogic_high misses the WNS floor by 0.005 ns.
The gate judges the selected route against the floors, and the shipping image is built from that route.

| Difference from the preceding record | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | +572 | +125 | 0 | +1 / -1 | +2 | +0.002 | +0.016 |
| Tolerance | 500 | 600 | 80 | 0 / 0 | 0 | 0.25 | 0.25 |
| Of which dev's, at `47184b3a` | - | - | - | 0 / -1 | +2 | - | - |

**Dev's moves.** PR #988's merge `2509db68` reached dev after `732726660a` and moves two primitives.
`b670b961`'s frame-size product in `KL_avtp_rx_monitor_ctx.sv` maps to two DSP48E1, `avtp_rx_monitor/frame_octets0` and `frame_octets1`, so 15 DSPs become 17.
`c4e6f7ed` (#948) stores the depacketizer's frame in one RAMB36, `aaf_rx_depkt/fmem_r_reg`, where its frame FIFO used a RAMB36 and a RAMB18, so 27 RAMB18 become 26.
Synthesis of `732726660a` lists the record's 15 DSPs and 27 RAMB18, and its cell list differs from `47184b3a`'s in exactly those four cells.
The route of `47184b3a` reads 17 DSPs and 26 RAMB18 on all three directives, so `check` refuses dev itself on the DSP count.

**A1's own share.** Against `47184b3a`, routed with the same recipe, directive by directive:

| Directive | `47184b3a` LUT / FF / slice / WNS | This record LUT / FF / slice / WNS | Change |
|---|---|---|---|
| ExtraPostPlacementOpt | 53,926 / 55,280 / 15,845 / +0.178 ns | 54,574 / 55,328 / 15,849 / +0.196 ns | +648 / +48 / +4 / +0.018 ns |
| AltSpreadLogic_high | 53,955 / 55,282 / 15,849 / +0.352 ns | 54,595 / 55,328 / 15,850 / +0.025 ns | +640 / +46 / +1 / -0.327 ns |
| ExtraTimingOpt | 53,957 / 55,282 / 15,849 / +0.193 ns | 54,581 / 55,328 / 15,850 / +0.120 ns | +624 / +46 / +1 / -0.073 ns |

A1 adds one RAMB36 on every directive and moves no RAMB18 or DSP; CARRY4 grows from 3,777 to 3,783.
After synthesis the LUT count moves from 57,021 to 57,650, +629.
A1's own cells carry about 163 of them: `ctl_tx_fifo` 60 LUTs, 40 FFs and the RAMB36, `reboot_ctrl` 53 and the `gptp_ctl_mux` boundary 50.
The rest is +232 inside the VexiiRiscv CPU and +232 in the top's own logic, which A1 does not touch; the two trees' synthesis inputs are otherwise identical, the top netlist differing only in its timestamp.
The 8x8 route moved by -1,966 LUTs for the same change.
The gate's sub-block rows, which it does not judge, move by at most 73 LUTs, all inside the processor, which A1 does not change.

The selected route uses 85 RAM tiles and leaves 1 of 15,850 slices free, as the preceding record did.
WNS is 0.166 ns above its +0.030 ns floor; WHS is 0.033 ns above zero.

| Route corner | WNS ns | WHS ns |
|---|---:|---:|
| `Slow_0C` | +0.196 | +0.069 |
| `Slow_85C` | +0.196 | +0.069 |
| `Fast_0C` | +1.407 | +0.033 |
| `Fast_85C` | +1.407 | +0.033 |

Each path below is `report_timing`'s worst path of the selected routed checkpoint at the named corners, and its slack equals that corner's WNS or WHS.
The worst setup path is in the processor's AECP block on the 20 ns clock: from `u_aecp/u_ucpu/desc_base_r_reg[1]` to the reset of `u_aecp/u_d3/deb_cnt_r_reg[17]`, 29 logic levels, data delay 19.355 ns (5.660 ns of logic, 13.695 ns of routing).
The worst hold path is in the SoC's Ethernet receive converter, from `liteethmaccore_rx_converter_converter_source_payload_data_reg[79]` to the block RAM `storage_22_reg_1`, at +0.033 ns at the fast corners.
AltSpreadLogic_high's worst setup path is in the VexiiRiscv DMA write bridge and ExtraTimingOpt's in the SoC's read beat count, both on the 10 ns clock.

The route was written with `record --write` after its `check`, which returned 1 against the preceding record as above.
`check-baseline` passes, and `check` returns 0 on the route against the new record.
The endpoint note identifies the measured lane commit, the preceding record's figures and the differences.

| Endpoint | Input SHA-256 |
|---|---|
| `route-1x1` | `0f2bf5290f7518b7be274d5f26ec7b67f83e3d9553b584604f067c24d6043641` |

The measurement log contains no `Synth 8-4445` diagnostic, only the recipe's command that promotes it to an error.
Its one `Synth 8-6901` is the parent's `crft_emit_en_w`.
The two comparison routes ran at once from the shipping route's synthesis checkpoint after it; a first attempt was stopped mid-route and run again from the same checkpoint.
The largest Vivado memory peak was 8,415 MB, in the shipping route.
The run times reflect a host shared with other lanes.

| Run | rc | Minutes | Log SHA-256 | Log bytes |
|---|---|---:|---|---:|
| `route-1x1`, ExtraPostPlacementOpt, with synthesis | 0 | 92.8 | `52880f60479fcdd0755f06a890bc4df990bc3f96080a4d7de71381ea3be2f2ec` | 970,433 |
| `route-1x1`, AltSpreadLogic_high | 0 | 31.9 | `97d847a90852001ab209dc3e7c0ae09d4aec67e93124d36babf006434e829193` | 470,334 |
| `route-1x1`, ExtraTimingOpt | 0 | 36.9 | `da84895441d3420c2145cfb644648a73b05408bc2d716aad01d73a44491ff797` | 442,150 |

## Re-baseline of 2026-11-11, processor 801ef228

This re-baseline records [#883](https://github.com/kebag-logic/milan-fpga/issues/883)'s adoption of processor `801ef2283ec793e35a2590fc6593c90313a64041` (protocol-processor PRs #218 and #219, for its #216 and #217); the gPTP pin stays `1616fc8f062fbf58c35ad31674b5b233207bbdb8`.
All three endpoints measure lane commit `a89802c8dc278fabeff06fd2a79070611187a8f7` on dev `46c971fa0a09e2c8ca21acb95769defdc06c3068`, the live dev tip, so the lane is its own merge result.
That commit carried FPGA-gPTP `a64be73de32f3ec5084cf908a530218e9006453e` (FPGA-gPTP PR #103, for its #102); lane commit `8edfae99` reverts it to `1616fc8f`, and the lane's other later commits change no synthesis input.
`ooc-8x8` is out of context only; it was not routed.
From the [preceding record](#re-baseline-of-2026-11-09-the-control-frame-drop-count)'s commit `7a19f62b` to dev `46c971fa` no synthesis input moves: the diff lists documentation, CI and register-reference tooling, testbench files, `sw/builder/test_builder.py` and the baseline JSON only.
From dev to `a89802c8` the synthesis inputs that move are the processor's: its SRP sources `KL_srp_top.sv`, `KL_srp_domain.sv`, `KL_srp_vlan.sv`, `KL_srp_encoder.sv` and `srp_pkg.sv` (#216), and `KL_adp_engine.sv`, `KL_aecp_engine.sv`, the AECP microcode generator and `protocol_processor_top.sv` (#217).
FPGA-gPTP `a64be73d` changes test infrastructure only; its `hdl/` and `syn/` are byte-identical to `1616fc8f`'s and its ROM digest is unchanged.
So the differences below are the processor adoption's, and the record holds at the final pins.
An export at the final pins reads the same 131 files and the same six ROM images; the gate's input digest of it differs only because the exporter's hierarchy comment lists black boxes in a different order.

**Gate verdict.** Against the preceding record `check` exits 0 on all three endpoints.
The route moved by -73 LUTs against a tolerance of 500, `ooc-1x1` by +214 against 250 and `ooc-8x8` by +218 against 316.
All three are re-recorded, because the change moves the shipping image ([area budget](../design/AREA_BUDGET.md#protocol-processor-budget-and-resource-gate)).
Every tolerance, floor and ceiling stays unchanged, and every gated figure passed.

All three endpoints were measured through the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) with `--single-thread-synthesis`, with `general.maxThreads` 32 and `synth.maxThreads` 1.
The route is judged on its [route set](../testing/PP_SHADOW_BASELINE_RECIPE.md#resource-gate): the shipping route and its two comparison directives, placed from one synthesis checkpoint at the default seed.
The gate selected ExtraPostPlacementOpt, the shipping directive, as the preceding record did.
An RTL elaboration supplies the 8x8 bound parameters; each standalone run uses the shipping 20 ns clock with `--integrated-clock`.
The resource gate reports matching measurement identities against the preceding record.

| Endpoint | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 53,461 | 54,971 | 15,849 | 74 / 27 | 15 | 3,753 | +0.334 | +0.017 |
| `ooc-1x1` | 25,423 | 21,084 | - | 16 / 3 | 8 | 1,657 | +4.196 | +0.159 |
| `ooc-8x8` | 37,276 | 32,192 | - | 21 / 5 | 8 | 2,335 | +1.139 | +0.159 |

| Directive | WNS / WHS, worst corner | LUT | FF | Slice | Free |
|---|---|---:|---:|---:|---:|
| ExtraPostPlacementOpt, selected | +0.334 / +0.017 ns | 53,461 | 54,971 | 15,849 | 1 |
| ExtraTimingOpt | +0.218 / +0.036 ns | 53,474 | 54,974 | 15,850 | 0 |
| AltSpreadLogic_high | +0.162 / +0.039 ns | 53,494 | 54,976 | 15,850 | 0 |

Every directive routes with no unrouted net and no routing error, and meets the +0.030 ns WNS floor and the 0 ns WHS floor at every signoff corner; the gate judges the selected route against the floors, and the shipping image is built from that route.

| Difference from the preceding record | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | -73 | +121 | +29 | 0 / 0 | 0 | +0.168 | -0.015 |
| Tolerance | 500 | 600 | 80 | 0 / 0 | 0 | 0.25 | 0.25 |
| `ooc-1x1` | +214 | +64 | - | 0 / 0 | 0 | +0.869 | 0.000 |
| Tolerance | 250 | 250 | - | 0 / 0 | 0 | - | - |
| `ooc-8x8` | +218 | +66 | - | 0 / 0 | 0 | 0.000 | 0.000 |
| Tolerance | 316 | 339 | - | 0 / 0 | 0 | - | - |

**The change at each directive.** Both records selected ExtraPostPlacementOpt, so the route row above compares one directive on one base.
Against the preceding record's own three routes, directive by directive:

| Directive | Preceding record LUT / FF / slice / WNS | This record LUT / FF / slice / WNS | Change |
|---|---|---|---|
| ExtraPostPlacementOpt | 53,534 / 54,850 / 15,820 / +0.166 ns | 53,461 / 54,971 / 15,849 / +0.334 ns | -73 / +121 / +29 / +0.168 ns |
| AltSpreadLogic_high | 53,513 / 54,847 / 15,846 / +0.147 ns | 53,494 / 54,976 / 15,850 / +0.162 ns | -19 / +129 / +4 / +0.015 ns |
| ExtraTimingOpt | 53,512 / 54,847 / 15,846 / +0.127 ns | 53,474 / 54,974 / 15,850 / +0.218 ns | -38 / +127 / +4 / +0.091 ns |

The flip-flop growth is the same on every directive, +121 to +129; the LUT figure falls on every directive, by 19 to 73.
Out of context the processor grows by about 214 LUTs, and in the routed image placement and optimization absorb it; the area budget counts the routed figures all the same.
Out of context the processor's own sub-blocks carry the growth: `u_pp` +212 LUTs and +65 FFs at 1x1 and +221 and +69 at 8x8, within the wrapper's +214 / +64 and +218 / +66.
At 1x1 the SRP block moves by +166 LUTs and +35 FFs, its talker by +214 LUTs, the VLAN participant by -48 LUTs and +18 FFs, and the AECP block by +99 LUTs with its D3 writer at +178; at 8x8 the SRP block moves by +222 LUTs and +34 FFs, of which the VLAN participant is +178 and +18, and ADP by +15 LUTs and +32 FFs, the 32-bit last index of the one interface (#217).
On the route the gate's sub-block rows, which it does not judge, put `u_pp` at +166 LUTs and +58 FFs and the wrapper at +138 and +58; its listed rows are `u_aecp/u_d3` +257, `u_srp` +157 / +27, `u_srp/u_talker` +118 / -4, `u_aecp` +95, `u_aecp/u_ucpu` -79, `u_event_router` +65, `u_timer` -47, `u_aecp/u_dyn` -45, `u_adp` -6 / +32 and `u_srp/u_domain` +28 / +9.

The selected route uses 87.5 RAM tiles and leaves 1 of 15,850 slices free, against 30 at the preceding record.
Each route's status report has no unrouted net or routing error, and the IOB packing check passes.
WNS is 0.304 ns above its +0.030 ns floor; WHS is 0.017 ns above zero.
Standalone setup slack is an unconstrained-I/O synthesis result, not an integrated 8x8 fit or a routed timing verdict.

| Route corner | WNS ns | WHS ns |
|---|---:|---:|
| `Slow_0C` | +0.334 | +0.045 |
| `Slow_85C` | +0.334 | +0.045 |
| `Fast_0C` | +1.350 | +0.017 |
| `Fast_85C` | +1.350 | +0.017 |

Each path below is `report_timing`'s worst path of the selected routed checkpoint at the named corners, and its slack equals that corner's WNS or WHS.
The worst setup path is in the SoC, on its 10 ns clock, outside the processor: from the SDRAM controller's `milansoc_sdram_bankmachine0_row_reg[11]` to the reset of `milansoc_sdram_twtrcon_count_reg[0]`, 15 logic levels, data delay 9.207 ns (3.136 ns of logic, 6.071 ns of routing).
The worst hold path is in the TDM render's clock crossing, from `chan_tdm_render/bank_r_reg[4][16]` to the block RAM `u_fcdc/mem_r_reg_1`, at +0.017 ns at the fast corners.
AltSpreadLogic_high's and ExtraTimingOpt's worst setup paths are the same SDRAM controller's, on the same clock.

Each endpoint was written with `record --write` after its `check`, which returned 0 at all three against the preceding record.
`check-baseline` passes, and `check` returns 0 at all three endpoints against the new record.
The endpoint notes identify the measured lane commit, the preceding record's figures and the differences.

| Endpoint | Input SHA-256 |
|---|---|
| `route-1x1` | `0c7a1ee8d60c1b65223007fbba16c917792054075d34d668c6b6a90c1261bb9e` |
| `ooc-1x1` | `684f85afc0dff53e94a93302af5cab3a283f957c52b5910f19c3463a2646ea37` |
| `ooc-8x8` | `df59c704bbc974e07f3ddc5bb7d99aea8b04ac5e353f6ca63ab76d10e2053c94` |

No completed measurement log contains a `Synth 8-4445` diagnostic; each carries only the recipe's command that promotes it to an error.
Each synthesis log's one `Synth 8-6901` is the parent's `crft_emit_en_w`.
At most two Vivado runs went at once, each in its own slot: `rtl-8x8` and then `ooc-8x8` beside the shipping route, `ooc-1x1` beside its place and route, then the two comparison routes one after the other.
The largest Vivado memory peak was 8,540 MB, in the shipping route.
The run times reflect a host shared with other lanes.

| Run | rc | Minutes | Log SHA-256 | Log bytes |
|---|---|---:|---|---:|
| `route-1x1`, ExtraPostPlacementOpt, with synthesis | 0 | 171.6 | `bd4f0b440f2bf80195dfdaa779199ced511e7cd6d9d8a01cd53dc2be9af09c51` | 1,028,013 |
| `route-1x1`, AltSpreadLogic_high | 0 | 43.6 | `f573a387823244a3bed82dd28b612d111fa417825b85adc366548c2e8eb7ef5c` | 360,302 |
| `route-1x1`, ExtraTimingOpt | 0 | 65.4 | `802de1d2cf1eeb64b199b78e0ea7c38d9fafbd6823b42243657ff529cc88d8ec` | 384,101 |
| `ooc-1x1` | 0 | 43.4 | `11ce8123fdd67f7881ecb4b9ba9b25f07b76ba9d21fd749a922961455a0489f6` | 315,693 |
| `rtl-8x8` | 0 | 3.2 | `21a0fb0b6860a4b75e406e831b00150c74b3d4b114bf47a9960f3a159e940421` | 209,519 |
| `ooc-8x8` | 0 | 124.3 | `9751033da4df05d3d12e7160b2cf7c6133bf6110c67fbcff4a32a4191db31c64` | 320,638 |

## Re-baseline of 2026-11-09, the control-frame drop count

This re-baseline records [#854](https://github.com/kebag-logic/milan-fpga/issues/854): the all-fabric tap's control-frame drop count, `PP_DIAG[15:8]`, now read from its FIFO's own overflow indication.
All three endpoints measure lane commit `7a19f62b4e622d1d7d563184363a42e2644776c1` on dev `ac0a01e354d20f5ecac1569c4e7afb3abcbf6f36`, the live dev tip, so the lane is its own merge result; the lane's later commits change no synthesis input.
Processor `044cb25f` and FPGA-gPTP `1616fc8f` are unchanged.
`ooc-8x8` is out of context only; it was not routed.
From the [preceding record](#re-baseline-of-2026-11-08-processor-044cb25f-with-fpga-gptp-1616fc8f)'s commit `e44a4d20` to dev `ac0a01e3` no synthesis input moves: the diff lists documentation, testbench files and the baseline JSON only.
So the differences below are this change's, and on the route the selected directive's.
On dev `drop_evt_w` is constant 0, so synthesis removes the 8-bit count and the FIFO's overflow register; both now exist, with `last_kept_r`, the register of the last beat's classification.
From dev to `7a19f62b` the synthesis inputs that differ are `KL_pp_shadow.sv` and one comment line of `milan_csr.sv`.

**Gate verdict.** Against the preceding record `check` exits 0 on all three endpoints.
The route grew by 106 LUTs against 500, `ooc-1x1` by 10 against 250 and `ooc-8x8` by 10 against 316.
All three are re-recorded, because the change moves the shipping image ([area budget](../design/AREA_BUDGET.md#protocol-processor-budget-and-resource-gate)).
Every tolerance, floor and ceiling stays unchanged, and every gated figure passed.

All three endpoints were measured through the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) with `--single-thread-synthesis`, with `general.maxThreads` 32 and `synth.maxThreads` 1.
The route is judged on its [route set](../testing/PP_SHADOW_BASELINE_RECIPE.md#resource-gate): the shipping route and its two comparison directives, placed from one synthesis checkpoint at the default seed.
The gate selected ExtraPostPlacementOpt, the shipping directive.
An RTL elaboration supplies the 8x8 bound parameters; each standalone run uses the shipping 20 ns clock with `--integrated-clock`.
The resource gate reports matching measurement identities against the preceding record.

| Endpoint | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 53,534 | 54,850 | 15,820 | 74 / 27 | 15 | 3,741 | +0.166 | +0.032 |
| `ooc-1x1` | 25,209 | 21,020 | - | 16 / 3 | 8 | 1,649 | +3.327 | +0.159 |
| `ooc-8x8` | 37,058 | 32,126 | - | 21 / 5 | 8 | 2,329 | +1.139 | +0.159 |

| Directive | WNS / WHS, worst corner | LUT | FF | Slice | Free |
|---|---|---:|---:|---:|---:|
| ExtraPostPlacementOpt, selected | +0.166 / +0.032 ns | 53,534 | 54,850 | 15,820 | 30 |
| AltSpreadLogic_high | +0.147 / +0.036 ns | 53,513 | 54,847 | 15,846 | 4 |
| ExtraTimingOpt | +0.127 / +0.036 ns | 53,512 | 54,847 | 15,846 | 4 |

Every directive meets the +0.030 ns WNS floor and the 0 ns WHS floor at every signoff corner; the gate judges the selected route against the floors, and the shipping image is built from that route.
The ExtraPostPlacementOpt figures equal the change's first route, at lane commit `e87f2179`, whose synthesis inputs differ from `7a19f62b` only in comment lines.

| Difference from the preceding record | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | +106 | +13 | -9 | 0 / 0 | 0 | -0.044 | -0.004 |
| Tolerance | 500 | 600 | 80 | 0 / 0 | 0 | 0.25 | 0.25 |
| `ooc-1x1` | +10 | +10 | - | 0 / 0 | 0 | 0.000 | 0.000 |
| Tolerance | 250 | 250 | - | 0 / 0 | 0 | - | - |
| `ooc-8x8` | +10 | +10 | - | 0 / 0 | 0 | 0.000 | 0.000 |
| Tolerance | 316 | 339 | - | 0 / 0 | 0 | - | - |

**The change at one directive.** The preceding record selected AltSpreadLogic_high, and this one ExtraPostPlacementOpt, so the route row above compares two directives.
The preceding record's own ExtraPostPlacementOpt route, in its section, is the same directive on the same base:

| Figure | Preceding record, ExtraPostPlacementOpt | This record, ExtraPostPlacementOpt | Change |
|---|---:|---:|---:|
| LUT | 53,383 | 53,534 | +151 |
| FF | 54,837 | 54,850 | +13 |
| Slice | 15,848 | 15,820 | -28 |
| WNS / WHS, worst corner | +0.112 / +0.036 ns | +0.166 / +0.032 ns | +0.054 / -0.004 ns |

At one directive WNS rose, so the 0.044 ns fall against the record is the change of selected directive, not this change.
Both figures move with placement.
The change carries +10 FFs: the 8-bit count, `last_kept_r` and the FIFO's overflow register, as measured out of context and at the wrapper, which holds 20,038 FFs at all three directives.
The other +3 at ExtraPostPlacementOpt is placement replication in the SoC, in the DMA write bridge's `aligner` (146 FFs against 143 at AltSpreadLogic_high, from the same synthesis checkpoint), outside `milan_datapath`, which holds 43,435 FFs at all three directives.
The AltSpreadLogic_high comparison shows it: at the preceding record's selected directive the route moved by +10 FFs, from 54,837 to 54,847.

**The tap's own share.** The gate's `wrapper` row is the `KL_pp_shadow` instance total, its children included: `u_pp`, the processor, `ctl_fifo`, the tap's FIFO, and `u_nvm`.
The tap's own share is the change in the wrapper's remainder, the instance total less those children:

| Scope | `route-1x1` LUT / FF | `ooc-1x1` LUT / FF | `ooc-8x8` LUT / FF |
|---|---:|---:|---:|
| the wrapper, the instance total | +35 / +10 | +10 / +10 | +10 / +10 |
| `u_pp` | +27 / 0 | 0 / 0 | 0 / 0 |
| `ctl_fifo` | +1 / +1 | +3 / +1 | +4 / +1 |
| `u_nvm` | -1 / 0 | 0 / 0 | 0 / 0 |
| the wrapper's remainder, the tap's share | +8 / +9 | +7 / +9 | +6 / +9 |

The flip-flop share is an exact count: the hierarchy's FF totals are additive at this boundary, and the remainder equals the wrapper's own-cell row, 332 FFs on every route, 340 at 1x1 and 341 at 8x8.
The LUT share is the change in the remainder, not a count of the tap's cells, because the hierarchy's LUT totals are not additive at this boundary: the own-cell row is 18 LUTs, 17 at 8x8, yet the total less its children is +1, 0 and 0 LUTs on the three routes and -5 and -6 standalone.
Out of context the processor does not move, so the standalone rows are the change alone: +9 FFs in the tap, the 8-bit count and `last_kept_r`, and +1 FF in `ctl_fifo`, its overflow register, with a change of +6 or +7 LUTs in the tap's remainder and +3 or +4 in the FIFO.
On the route `u_pp` moved by +27 LUTs with no RTL change: that is placement and optimization across two directives, which the [area budget](../design/AREA_BUDGET.md#protocol-processor-budget-and-resource-gate) counts against the change all the same.
The gate's other listed route rows, which it does not judge, are all inside `u_pp`: `u_listener` +19, `u_aecp/u_d3` -11, and seven rows of 3 LUTs or fewer.
In the routed hierarchy, `milan_datapath` moved by +133 LUTs to 44,964, of which the wrapper moved by +35 to 25,219.
The rest of the datapath moved by +98 LUTs, and the image outside it by -27.

The selected route uses 87.5 RAM tiles and leaves 30 slices free.
Each route's status report has no unrouted net or routing error, and the IOB packing check passes.
WNS is 0.136 ns above its +0.030 ns floor; WHS is 0.032 ns above zero.
Standalone setup slack is an unconstrained-I/O synthesis result, not an integrated 8x8 fit or a routed timing verdict.

| Route corner | WNS ns | WHS ns |
|---|---:|---:|
| `Slow_0C` | +0.166 | +0.050 |
| `Slow_85C` | +0.166 | +0.050 |
| `Fast_0C` | +1.633 | +0.032 |
| `Fast_85C` | +1.633 | +0.032 |

Each path below is `report_timing`'s worst path of the selected routed checkpoint at the named corners, and its slack equals that corner's WNS or WHS.
The worst setup path has 37 logic levels on the 20 ns processor clock, inside the wrapper and outside the tap.
It runs from the AECP microcode CPU's `u_aecp/u_ucpu/uop_e_r_reg[imm][1]` to the reset of the D3 debounce counter `u_aecp/u_d3/deb_cnt_r_reg[13]`.
Its data delay is 19.393 ns: 6.494 ns of logic and 12.899 ns of routing.
The worst hold path is in the SoC, from the CPU's memory-bus register `mBusAxi_w_s2mPipe_rData_data_reg[252]` to the block RAM `storage_11_reg_3`, at +0.032 ns at the fast corners.
AltSpreadLogic_high's and ExtraTimingOpt's worst setup paths are in the SoC, on its 10 ns clock.

Each endpoint was written with `record --write` after its `check`, which returned 0 at all three against the preceding record.
`check-baseline` passes, and `check` returns 0 at all three endpoints against the new record.
The endpoint notes identify the measured lane commit, the preceding record's figures and the one-directive comparison.

| Endpoint | Input SHA-256 |
|---|---|
| `route-1x1` | `401aabd7080837073732ee56c3f990a7e845d488708d2c15b8e6db707ad04840` |
| `ooc-1x1` | `27ef2ef69d4a14c6d29c5354a7d646ad32ec93e4db9ea60be2dbe34cc169ee56` |
| `ooc-8x8` | `f185c126b037e9cef3bd9dec0f1e830d885944ec6537cfce133090e68455d5ae` |

All 18 recorded memory-image entries were rehashed after measurement and match.
No completed measurement log contains a `Synth 8-4445` diagnostic.
Each synthesis log's one `Synth 8-6901` is the parent's `crft_emit_en_w`.
Up to three Vivado runs went at once, each in its own slot: `rtl-8x8` and `ooc-8x8` beside the shipping route's synthesis, then the two comparison routes and `ooc-1x1` beside its place and route.
The largest Vivado memory peak was 8,537 MB, in the shipping route.

| Run | rc | Minutes | Log SHA-256 | Log bytes |
|---|---|---:|---|---:|
| `route-1x1`, ExtraPostPlacementOpt, with synthesis | 0 | 68.1 | `fc2be49d556d3dcdb24ea2bdcc6a5f17fd877116f5f4b39350e22d03dab0f9d6` | 910,032 |
| `route-1x1`, AltSpreadLogic_high | 0 | 27.0 | `0c251dd4e9d642ab2c2dcd7beb40fcf439443a17d4f69b76514a169d2bcd7ba9` | 453,021 |
| `route-1x1`, ExtraTimingOpt | 0 | 22.9 | `f2e986d942d622b23352bde2d8a74cd159e9231dfc584ab4f91b7678db4e956c` | 412,791 |
| `ooc-1x1` | 0 | 21.0 | `f359269d9b7f87d53f950f5f9dfb37140b054a63edfafddaa121e15ab3584a3c` | 315,782 |
| `rtl-8x8` | 0 | 1.3 | `f1b773a309c50be82aa4c1d0bd149c71502865db9196caf9e704b033ef6f1a46` | 207,987 |
| `ooc-8x8` | 0 | 37.8 | `2e7cd457ed0a821c45ec102bf57efdbf13cb1560f46fc8a791cadd4dca1a3a4d` | 319,267 |

## Re-baseline of 2026-11-08, processor 044cb25f with FPGA-gPTP 1616fc8f

This re-baseline records [#851](https://github.com/kebag-logic/milan-fpga/issues/851)'s adoption of processor `044cb25f4ed2187bd238490650e73d5d189855d1` (protocol-processor PR #215, for its #214) on dev `0a75aa77`, which carries [#843](https://github.com/kebag-logic/milan-fpga/issues/843)'s FPGA-gPTP `1616fc8f`.
All three endpoints measure lane commit `e44a4d20d95858124b83048c0db4980b3e05a238`, the lane's merge of dev `0a75aa774b89ac89351700f63dd8cbb89694af6c`.
It is the first route with all four lab fixes; the lane's later commits change no synthesis input.
`ooc-8x8` is out of context only; it was not routed.
From dev `0a75aa77` to that commit the only synthesis input that moves is the processor gitlink.
Dev `0a75aa77`'s synthesis inputs are those the [preceding route record](#re-baseline-of-2026-11-07-fpga-gptp-1616fc8f) measured at `a6d7cdf3`, so the route's differences below are this adoption's alone.
The standalone endpoints synthesize `KL_pp_shadow` alone; its bound parameters equal those of #845's standalone records but for the ROM paths, whose images are byte-identical, so their movement is this adoption's too.
Only `protocol-processor/hdl/srp/KL_srp_encoder.sv` changes in processor HDL: one pending entry per attribute value, found by a search of the table before a push is accepted.

**Gate verdict.** Against the preceding record `check` exits 0 on all three endpoints.
The route grew by 207 LUTs against 500, `ooc-1x1` by 203 against 250 and `ooc-8x8` by 184 against 316.
The preceding record's route carried processor `92100657`, and its standalone records were #845's, so all three are re-recorded: the record measures the merged tree.
Every tolerance, floor and ceiling stays unchanged, and every gated figure passed.

All three endpoints were measured through the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) with `--single-thread-synthesis`, with `general.maxThreads` 32 and `synth.maxThreads` 1.
The route is judged on its [route set](../testing/PP_SHADOW_BASELINE_RECIPE.md#resource-gate): the shipping route and its two comparison directives, placed from one synthesis checkpoint at the default seed.
The gate selected AltSpreadLogic_high, as for the preceding record.
An RTL elaboration supplies the 8x8 bound parameters; each standalone run uses the shipping 20 ns clock with `--integrated-clock`.
The resource gate reports matching measurement identities against the preceding record.

| Endpoint | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 53,428 | 54,837 | 15,829 | 74 / 27 | 15 | 3,741 | +0.210 | +0.036 |
| `ooc-1x1` | 25,199 | 21,010 | - | 16 / 3 | 8 | 1,649 | +3.327 | +0.159 |
| `ooc-8x8` | 37,048 | 32,116 | - | 21 / 5 | 8 | 2,329 | +1.139 | +0.159 |

| Directive | WNS / WHS, worst corner | LUT | FF | Slice | Free |
|---|---|---:|---:|---:|---:|
| AltSpreadLogic_high, selected | +0.210 / +0.036 ns | 53,428 | 54,837 | 15,829 | 21 |
| ExtraPostPlacementOpt | +0.112 / +0.036 ns | 53,383 | 54,837 | 15,848 | 2 |
| ExtraTimingOpt | +0.018 / +0.036 ns | 53,402 | 54,838 | 15,829 | 21 |

ExtraTimingOpt misses the +0.030 ns WNS floor at its slow corners; the gate judges the selected route against the floors, and the shipping image is built from that route.

| Difference from the preceding record | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | +207 | +83 | -5 | 0 / 0 | 0 | -0.032 | +0.024 |
| Tolerance | 500 | 600 | 80 | 0 / 0 | 0 | 0.25 | 0.25 |
| `ooc-1x1` | +203 | +76 | - | 0 / 0 | 0 | 0.000 | 0.000 |
| Tolerance | 250 | 250 | - | 0 / 0 | 0 | - | - |
| `ooc-8x8` | +184 | +80 | - | 0 / 0 | 0 | 0.000 | 0.000 |
| Tolerance | 316 | 339 | - | 0 / 0 | 0 | - | - |

The standalone figures equal #851's first measurement, at lane commit `a566d4f9` on dev `1eb5289d`.
Their input digests differ from it because the export's read set also holds FPGA-gPTP sources and images, which `KL_pp_shadow` does not instantiate.

**The adoption's share on each base.** Before its sync #851 measured the adoption on dev `1eb5289d` at lane commit `a566d4f9`, and [PR #846](https://github.com/kebag-logic/milan-fpga/pull/846)'s second round routed dev `1eb5289d` itself on this recipe.
Both route sets selected ExtraTimingOpt:

| Figure | Dev `1eb5289d` | Processor `044cb25f` on it | Change | Dev `0a75aa77`, the preceding record | This record | Change |
|---|---:|---:|---:|---:|---:|---:|
| Directive | ExtraTimingOpt | ExtraTimingOpt | | AltSpreadLogic_high | AltSpreadLogic_high | |
| LUT | 52,973 | 53,050 | +77 | 53,221 | 53,428 | +207 |
| FF | 54,595 | 54,729 | +134 | 54,754 | 54,837 | +83 |
| Slice | 15,817 | 15,831 | +14 | 15,834 | 15,829 | -5 |
| WNS / WHS, worst corner | +0.234 / +0.033 ns | +0.258 / +0.036 ns | +0.024 / +0.003 ns | +0.242 / +0.012 ns | +0.210 / +0.036 ns | -0.032 / +0.024 ns |

The encoder's own row moves alike on both bases: +101 LUTs and +99 FFs on the first against the thirteenth record, +118 and +99 here.
The rest of each share is placement, which moves with the base and the directive.

The gate prints each endpoint's largest sub-block movements against the preceding record, LUT and FF; a block it did not list is marked so:

| Block | `route-1x1` | `ooc-1x1` | `ooc-8x8` | Change |
|---|---:|---:|---:|---|
| the wrapper | +247 / +105 | +203 / +76 | +184 / +80 | |
| `u_pp` | +242 / +105 | +203 / +76 | +201 / +77 | the processor |
| `u_pp/u_srp` | +129 / +108 | +131 / +75 | +108 / +71 | the SRP block |
| `u_pp/u_srp/u_encoder` | +118 / +99 | +78 / +75 | +105 / +71 | #214: the value search, its key and index registers, and the in-place merge |
| `u_pp/u_srp/u_listener` | -69 / 0 | -33 / -1 | -51 / 0 | |
| `u_pp/u_srp/u_vlan` | +49 / 0 | +52 / 0 | not listed | |
| `u_pp/u_aecp` | +87 / -2 | +52 / +3 | not listed | |
| `u_pp/u_aecp/u_dyn` | +87 / 0 | not listed | not listed | |
| `u_pp/u_aecp/u_d3` | -65 / 0 | +33 / 0 | +18 / 0 | |
| `u_pp/u_aecp/u_ucpu` | +63 / 0 | not listed | not listed | |
| `u_pp/u_event_router` | -67 / 0 | -63 / 0 | not listed | |
| `u_pp/u_tx_slots` | not listed | not listed | +124 / 0 | |

In the routed hierarchy, `milan_datapath` moved by +200 LUTs to 44,831, of which the wrapper moved by +247 to 25,184.
The rest of the datapath moved by -47 LUTs, and the image outside it by +7.
The processor's storage table (processor docs 10, Section 5.1) lists the encoder's new registers: a 73-bit search key, a 4-bit entry index and a search flag.

The selected route uses 87.5 RAM tiles and leaves 21 slices free.
Each route's status report has no unrouted net or routing error, and the IOB packing check passes.
WNS fell by 0.032 ns and is 0.180 ns above its +0.030 ns floor; WHS is 0.036 ns above zero.
Standalone setup slack is an unconstrained-I/O synthesis result, not an integrated 8x8 fit or a routed timing verdict.

| Route corner | WNS ns | WHS ns |
|---|---:|---:|
| `Slow_0C` | +0.210 | +0.069 |
| `Slow_85C` | +0.210 | +0.069 |
| `Fast_0C` | +1.520 | +0.036 |
| `Fast_85C` | +1.520 | +0.036 |

Each path below is `report_timing`'s worst path of the selected routed checkpoint at the named corners, and its slack equals that corner's WNS or WHS.
The worst setup path has 37 logic levels on the 20 ns processor clock, inside the wrapper and outside the encoder.
It runs from the AECP microcode CPU's `u_aecp/u_ucpu/uop_e_r_reg[imm][1]` to the reset of the D3 debounce counter `u_aecp/u_d3/deb_cnt_r_reg[10]`.
Its data delay is 19.258 ns: 6.316 ns of logic and 12.942 ns of routing.
The worst hold path runs from the gPTP engine's `u_engine/frame_cid_r_reg[34]` to its RAM `u_engine/evq_pd_ctx_r_reg_0_3_114_119`, at +0.036 ns at the fast corners.
ExtraPostPlacementOpt's worst setup path is in the SoC, on its 10 ns clock; ExtraTimingOpt's is the same AECP-to-D3 kind, at 34 logic levels.

Each endpoint was written with `record --write` after its `check`, which returned 0 at all three against the preceding record.
`check-baseline` passes, and `check` returns 0 at all three endpoints against the new record.
The endpoint notes identify the measured lane commit and the preceding record's figures.

| Endpoint | Input SHA-256 |
|---|---|
| `route-1x1` | `6eace23d2f36282170f810eb3329422045ebf64d2b2ed717b8d3c1bb6ee05cd8` |
| `ooc-1x1` | `411ff583c8428aab0a567ea0a22a9631c89c052135aa46dc051b17a3a90604e9` |
| `ooc-8x8` | `f1ffc8db9c3354f4fc2d9587f408aead6defbd77b7d5cd87f59bd796511c3b58` |

All 18 recorded memory-image entries were rehashed after measurement and match.
No completed measurement log contains a `Synth 8-4445` diagnostic.
Each synthesis log's one `Synth 8-6901` is the parent's `crft_emit_en_w`.
This lane's runs went one route at a time; `ooc-8x8` synthesized beside the shipping route.
The largest Vivado memory peak was 8,527 MB, in the shipping route.

| Run | rc | Minutes | Log SHA-256 | Log bytes |
|---|---|---:|---|---:|
| `route-1x1`, ExtraPostPlacementOpt, with synthesis | 0 | 54.3 | `f511ea51b14bbe261746d0b85468396493231edc49a274053544383a62fc1278` | 823,247 |
| `route-1x1`, AltSpreadLogic_high | 0 | 17.4 | `39a4cac0d9547f04458d268a03171cd744a0edf337c13d76217545574a154f04` | 356,706 |
| `route-1x1`, ExtraTimingOpt | 0 | 14.1 | `6ac25237e2a6a01fc612fdeaef9bce96a0a1d51b2addf2128869466a250d4495` | 255,897 |
| `ooc-1x1` | 0 | 12.9 | `ade37e656659f5a708642661af1cfbfc5e35fc147d530dbd6e1a69d37ce0b6b5` | 315,644 |
| `rtl-8x8` | 0 | 1.5 | `9ef0c7edf742a377237a9c6b47b033a091c83b59e2a74b87dcd292fe0ee23543` | 207,988 |
| `ooc-8x8` | 0 | 36.7 | `d55762f53ea5376402b00fde07da62703d8c2ff181f712b65e93a22271fe1b40` | 319,256 |

## Re-baseline of 2026-11-07, FPGA-gPTP 1616fc8f

This re-baseline records [#843](https://github.com/kebag-logic/milan-fpga/issues/843)'s adoption of FPGA-gPTP `1616fc8f062fbf58c35ad31674b5b233207bbdb8` (FPGA-gPTP PRs #99 and #101, for its #98 and #100), with clockAccuracy per board.
`route-1x1` measures lane commit `a6d7cdf3e29fd07f98e3fcd0b4d1402302f65a3e`, the lane's merge of dev `1eb5289db8fc9d139ce90cad2e380b4515793806`, with processor `92100657`.
It is the first route with both lab-fix pins; the lane's later commits change no synthesis input.
Dev merged PRs #841 and #842 after the [preceding record](#re-baseline-of-2026-11-06-processor-92100657) without a new one, so the differences below are theirs and this adoption's together.
Only the route is re-recorded: the standalone endpoints synthesise `KL_pp_shadow`, which holds no gPTP logic, and no source, generic or processor image of it differs from dev `1eb5289d`'s export, so `ooc-1x1` and `ooc-8x8` keep the preceding record's figures.

**Maintainer decision.** Against the preceding record the gate refused the route with exit 1.
It grew by 692 LUTs against 500 and by two DSPs against 0.
The [maintainer decision of 2026-11-06](https://github.com/kebag-logic/milan-fpga/issues/843#issuecomment-6689115541) accepts the area growth of the mandatory lab fixes on the shipping image, with a re-baselined budget; it is the decision #845's record cites (https://github.com/kebag-logic/milan-fpga/issues/845#issuecomment-6689114981), and it names this gPTP pin.
This record is written under that decision; Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) recovers the area.
Every tolerance, floor and ceiling stays unchanged, and every other gated figure passed.

The route was measured through the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) with `--single-thread-synthesis`, with `general.maxThreads` 32 and `synth.maxThreads` 1.
It is judged on its [route set](../testing/PP_SHADOW_BASELINE_RECIPE.md#resource-gate): the shipping route and its two comparison directives, placed from one synthesis checkpoint at the default seed.
The gate selected AltSpreadLogic_high, so the record's flow names that directive where the preceding record's named ExtraTimingOpt.
The resource gate reports matching measurement identities against the preceding record.
Dev `1eb5289d` was routed the same way, one run at a time, for the comparison; against the preceding record its best directive, ExtraTimingOpt, passes the gate with exit 0.

| Endpoint | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 53,221 | 54,754 | 15,834 | 74 / 27 | 15 | 3,726 | +0.242 | +0.012 |

| Directive | Dev WNS / WHS, worst corner | Dev LUT | Dev slice | This pin WNS / WHS, worst corner | LUT | FF | Slice | Free |
|---|---|---:|---:|---|---:|---:|---:|---:|
| AltSpreadLogic_high, selected | +0.121 / +0.025 ns | 52,968 | 15,817 | +0.242 / +0.012 ns | 53,221 | 54,754 | 15,834 | 16 |
| ExtraPostPlacementOpt | +0.122 / +0.036 ns | 52,845 | 15,841 | +0.062 / +0.024 ns | 53,166 | 54,757 | 15,846 | 4 |
| ExtraTimingOpt, dev's selection | +0.234 / +0.033 ns | 52,973 | 15,817 | +0.058 / +0.031 ns | 53,234 | 54,755 | 15,834 | 16 |

| Difference from the preceding record | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | **+692** | +172 | -1 | 0 / 0 | **+2** | -0.131 | 0.000 |
| Tolerance | 500 | 600 | 80 | 0 / 0 | 0 | 0.25 | 0.25 |

Best against best, against dev `1eb5289d`:

| Figure | Dev `1eb5289d`, ExtraTimingOpt | This pin, AltSpreadLogic_high | Change |
|---|---:|---:|---:|
| LUT | 52,973 | 53,221 | +248 |
| FF | 54,595 | 54,754 | +159 |
| Slice of 15,850 | 15,817 | 15,834 | +17 |
| RAMB36 / RAMB18 | 74 / 27 | 74 / 27 | 0 |
| DSP | 13 | 15 | +2 |
| WNS / WHS, slow corners | +0.234 / +0.061 ns | +0.242 / +0.071 ns | +0.008 / +0.010 ns |
| WNS / WHS, fast corners | +1.553 / +0.033 ns | +1.383 / +0.012 ns | -0.170 / -0.021 ns |

On the same directive the routed hierarchy names the gPTP engine as the growth:

| Directive | `u_engine` LUT, dev to this pin | FF | DSP | `alinx_ax7101` LUT | FF |
|---|---:|---:|---:|---:|---:|
| ExtraPostPlacementOpt | 4,235 to 4,710, +475 | +166 | +2 | +321 | +161 |
| AltSpreadLogic_high | 4,236 to 4,705, +469 | +166 | +2 | +253 | +158 |
| ExtraTimingOpt | 4,236 to 4,705, +469 | +166 | +2 | +261 | +160 |

On AltSpreadLogic_high its `u_ucpu` holds +256 of those LUTs, `u_timer` +110 and `u_parser` +57; the two DSPs are the information TLV's frequency multiply.
FPGA-gPTP #100's out-of-context figures predicted +475 LUTs and two DSPs.
In the routed hierarchy of the selected route `milan_datapath` holds 44,631 LUTs and the wrapper 24,937.
Against the preceding record the gate's sub-block rows, which it does not judge, move the wrapper by +42 LUTs and -4 FFs; no wrapper source changed.

The selected route uses 87.5 RAM tiles and leaves 16 slices free.
Each route's status report has no unrouted net or routing error, and the IOB packing check passes.
WNS fell by 0.131 ns and is 0.212 ns above its +0.030 ns floor; WHS is 0.012 ns above zero.

| Route corner | WNS ns | WHS ns |
|---|---:|---:|
| `Slow_0C` | +0.242 | +0.071 |
| `Slow_85C` | +0.242 | +0.071 |
| `Fast_0C` | +1.383 | +0.012 |
| `Fast_85C` | +1.383 | +0.012 |

The worst setup path has 16 logic levels on the SoC's 10 ns clock, outside the wrapper and the datapath.
It runs from the SDRAM bank machine's `milansoc_sdram_bankmachine6_row_reg[5]` to the write-to-read timer `milansoc_sdram_twtrcon_ready_reg`.
Its data delay is 9.301 ns: 3.053 ns of logic and 6.248 ns of routing.
The worst hold path runs from the SoC's `milansoc_rdat1_reg[2]` to the block RAM `storage_43_reg`, at +0.012 ns at the fast corners.

The endpoint was written with `record --write` after its `check`, which returned 1.
`check-baseline` passes, and `check` returns 0 against the new record.
The endpoint note identifies the measured lane commit and cites the maintainer decision.

| Endpoint | Input SHA-256 |
|---|---|
| `route-1x1` | `3eb58b65ce9c76d6a47a412dfb5d626298cdf847e9caa57e9ceaffb0efd99df4` |

All 6 recorded memory-image entries were rehashed after measurement and match.
No completed measurement log contains a `Synth 8-4445` diagnostic; the one match is the script's own `set_msg_config` line.
The synthesis log's one `Synth 8-6901` is the parent's `crft_emit_en_w`.
Runs went one at a time.

| Run | rc | Minutes | Log SHA-256 | Log bytes |
|---|---|---:|---|---:|
| `route-1x1`, ExtraPostPlacementOpt, with synthesis | 0 | 49.1 | `06f2cfbf372cbf12896b455c74285fff9377390b4963204b3161b76c681bac81` | 1,043,761 |
| `route-1x1`, AltSpreadLogic_high | 0 | 18.2 | `3279e647fd85d2987991f7b3eb0bea1bb5f8f715da21fefc09860651f6175d00` | 350,937 |
| `route-1x1`, ExtraTimingOpt | 0 | 15.1 | `0026d6e546ea12a1c0cb674ac756f0313b3c03e8e4b1358bcd3f443c6b31523d` | 339,214 |

## Re-baseline of 2026-11-06, processor 92100657

This re-baseline records [#845](https://github.com/kebag-logic/milan-fpga/issues/845)'s adoption of processor `9210065779b0f698fd7bdb22323a1ed5b8482677` (protocol-processor PR #213, for its #212).
`route-1x1` and `ooc-1x1` measure lane commit `b16f0175ac402e124314a40d1ea9573e431684dc` on dev `87e9d03aa2a4797957ac0124d0c7851a2eec234c`, with FPGA-gPTP `135afd04`.
`ooc-8x8` measures lane commit `bf6c5a67778a5e5d479ae51b3b4377ad4f763801`, out of context only; it was not routed.
No synthesis input differs between those commits, and the lane's later commits change none.
Dev moved the gPTP pin to `135afd04` and the processor pin to `a9e84b66` after the [preceding record](#re-baseline-of-2026-10-28-processor-f65c8ff7) without a new one, so the differences below are theirs and this adoption's together.
The route's differences also span a change of placement directive.

**Maintainer decision.** Against the preceding record the gate refused all three endpoints with exit 1.
The route grew by 517 LUTs and 875 FFs against 500 and 600; `ooc-1x1` by 650 LUTs and 530 FFs against 250 each; `ooc-8x8` by 2,708 LUTs and 2,254 FFs against 316 and 339.
The [maintainer decision of 2026-11-06](https://github.com/kebag-logic/milan-fpga/issues/845#issuecomment-6689114981) accepts the area growth of the mandatory lab fixes on the shipping image, with a re-baselined budget.
It covers this processor pin and the gPTP pin of [#843](https://github.com/kebag-logic/milan-fpga/issues/843), and the integrated image with every lab fix is routed before the release build.
This record is written under that decision; Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) recovers the area.
Every tolerance, floor and ceiling stays unchanged, and every other gated figure passed.

All three endpoints were measured through the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) with `--single-thread-synthesis`, with `general.maxThreads` 32 and `synth.maxThreads` 1.
The route is judged on its [route set](../testing/PP_SHADOW_BASELINE_RECIPE.md#resource-gate): the shipping route and its two comparison directives, placed from one synthesis checkpoint at the default seed.
The gate selected ExtraTimingOpt, so the record's flow names that directive where the preceding record's named ExtraPostPlacementOpt.
An RTL elaboration supplies the 8x8 bound parameters; each standalone run uses the shipping 20 ns clock with `--integrated-clock`.
The resource gate reports matching measurement identities against the preceding record.

| Endpoint | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 52,529 | 54,582 | 15,835 | 74 / 27 | 13 | 3,675 | +0.373 | +0.012 |
| `ooc-1x1` | 24,996 | 20,934 | - | 16 / 3 | 8 | 1,636 | +3.327 | +0.159 |
| `ooc-8x8` | 36,864 | 32,036 | - | 21 / 5 | 8 | 2,317 | +1.139 | +0.159 |

| Directive | WNS / WHS, worst corner | LUT | FF | Slice | Free |
|---|---|---:|---:|---:|---:|
| ExtraTimingOpt, selected | +0.373 / +0.012 ns | 52,529 | 54,582 | 15,835 | 15 |
| ExtraPostPlacementOpt | +0.198 / +0.015 ns | 52,497 | 54,579 | 15,780 | 70 |
| AltSpreadLogic_high | +0.047 / +0.018 ns | 52,554 | 54,580 | 15,835 | 15 |

| Difference from the preceding record | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | **+517** | **+875** | +55 | 0 / 0 | 0 | -0.067 | -0.024 |
| Tolerance | 500 | 600 | 80 | 0 / 0 | 0 | 0.25 | 0.25 |
| `ooc-1x1` | **+650** | **+530** | - | 0 / 0 | 0 | -0.869 | 0.000 |
| Tolerance | 250 | 250 | - | 0 / 0 | 0 | - | - |
| `ooc-8x8` | **+2,708** | **+2,254** | - | 0 / 0 | 0 | 0.000 | 0.000 |
| Tolerance | 316 | 339 | - | 0 / 0 | 0 | - | - |

On ExtraPostPlacementOpt dev `cc204c6f` reads 51,994 LUTs and 54,101 FFs, so this adoption's own share there is +503 LUTs and +478 FFs.
No standalone figure exists at dev's pin `a9e84b66`, so its share of the standalone growth is not measured.
The latest standalone figures, at processor `1be824fc`, were -53 LUTs and +7 FFs on `ooc-1x1` and +104 LUTs and +16 FFs on `ooc-8x8`, from the preceding record.

The gate prints each endpoint's largest sub-block movements against the preceding record, LUT and FF; a block it did not list is marked so:

| Block | `route-1x1` | `ooc-1x1` | `ooc-8x8` | Change |
|---|---:|---:|---:|---|
| `u_pp` | +424 / +502 | +656 / +528 | +2,692 / +2,254 | the processor |
| `u_pp/u_srp` | +666 / +496 | +726 / +522 | +2,488 / +2,242 | the SRP block |
| `u_pp/u_srp/u_listener` | +443 / +522 | +416 / +523 | +2,279 / +2,239 | #212: the listener keeps one port Talker registrar per Stream Input |
| `u_pp/u_srp/u_decoder` | +347 / 0 | +341 / 0 | +141 / +2 | |
| `u_pp/u_srp/u_vlan` | +102 / 0 | +170 / 0 | -167 / 0 | |
| `u_pp/u_srp/u_talker` | -174 / -2 | -238 / 0 | +47 / +1 | |
| `u_pp/u_aecp` | -255 / +2 | -64 / 0 | +60 / 0 | |
| `u_pp/u_timer` | +72 / 0 | +80 / 0 | +180 / 0 | |
| `u_pp/u_notify` | -113 / 0 | -80 / 0 | not listed | |

In the routed hierarchy, `milan_datapath` moved by +388 LUTs to 43,906, of which the wrapper moved by +402 to 24,895 and `KL_maap` by -67 to 473.
The rest of the datapath moved by +53 LUTs, and the image outside it by +129.
The 8x8 listener holds nine Stream Inputs where the 1x1 listener holds two.

The selected route uses 87.5 RAM tiles and leaves 15 slices free.
Each route's status report has no unrouted net or routing error, and the IOB packing check passes.
WNS fell by 0.067 ns and is 0.343 ns above its +0.030 ns floor; WHS is 0.012 ns above zero.
Standalone setup slack is an unconstrained-I/O synthesis result, not an integrated 8x8 fit or a routed timing verdict.

| Route corner | WNS ns | WHS ns |
|---|---:|---:|
| `Slow_0C` | +0.373 | +0.038 |
| `Slow_85C` | +0.373 | +0.038 |
| `Fast_0C` | +1.567 | +0.012 |
| `Fast_85C` | +1.567 | +0.012 |

The worst setup path has 15 logic levels on the SoC's 10 ns clock, outside the wrapper and the datapath.
It runs from the SDRAM bank machine's `milansoc_sdram_bankmachine0_pipe_valid_source_payload_addr_reg[7]` to the write-to-read timer `milansoc_sdram_twtrcon_ready_reg`.
Its data delay is 9.170 ns: 3.100 ns of logic and 6.070 ns of routing.
The worst hold path runs from the AECP response block's `lane_d_r_reg[51]` to the block RAM `storage_40_reg_1`, at +0.012 ns at the fast corners.

Each endpoint was written with `record --write` after its `check`, which returned 1 at all three.
`check-baseline` passes, and `check` returns 0 at all three endpoints against the new record.
The endpoint notes identify the measured lane commit and cite the maintainer decision.

| Endpoint | Input SHA-256 |
|---|---|
| `route-1x1` | `91f650a9870d89552757db0fdd7392fcc8b6efd654239fde4cbc2140ca9e779e` |
| `ooc-1x1` | `575279aa12c6cb8e4262a85b276c8021659c15aa7d6289eb86e30bc97b0b875e` |
| `ooc-8x8` | `ce6d4134f01fa492f93bed149ec67faffa5dc475ef9dcbe53fe11b11b6f9b336` |

All 18 recorded memory-image entries were rehashed after measurement and match.
No completed measurement log contains a `Synth 8-4445` diagnostic.
Each synthesis log's one `Synth 8-6901` is the parent's `crft_emit_en_w`.
Runs went one at a time.
The largest Vivado memory peak was 8,827 MB, in the shipping route.

| Run | rc | Minutes | Log SHA-256 | Log bytes |
|---|---|---:|---|---:|
| `route-1x1`, ExtraPostPlacementOpt, with synthesis | 0 | 56.3 | `c3f3fc0e6b1a7b1a105a4c56ed541bc513c6b364aa02ed2df8a0313c77b53609` | 879,124 |
| `route-1x1`, AltSpreadLogic_high | 0 | 17.8 | `5b88516ce387e55f62102fcf73f896cac9f9362d713f9675167276df686fe8e0` | 355,571 |
| `route-1x1`, ExtraTimingOpt | 0 | 18.3 | `404c822e536e8d66c81a1250cbac392b8971410f5aeab6ec738e2f65ed281948` | 362,434 |
| `ooc-1x1` | 0 | 11.5 | `bf78c449ca8513d0297b3994e4f22caba6f3b0cc2c8ceb0374dd7223dd32f36b` | 313,796 |
| `rtl-8x8` | 0 | 1.2 | `b88d740d8ef8f217bd8a360fddfadbefb141091627940679826541df6875dc58` | 206,519 |
| `ooc-8x8` | 0 | 32.8 | `bfafd6d5fac95bed909e174f2409e75c29ad8e45b689fe7bbb51efeebbfcc66a` | 319,133 |

## Re-baseline of 2026-10-28, processor f65c8ff7

This re-baseline records [#799](https://github.com/kebag-logic/milan-fpga/issues/799)'s adoption of processor `f65c8ff7c673aaa8e2ea8da654f081ddb13588d8` (protocol-processor PRs #204, #207 and #208, for its #202, #205 and #206), with mailbox contract 2.3.
It measures lane head `8b76de6908930bc6f2bcb309d79e19c1ad0c3fea` on dev `97aab1d0f28bd753a3e11df6278d5cac54f964dd`, with FPGA-gPTP `55680bff`.
The lane's later commits change no synthesis input.
Dev merged PRs #777, #778, #779 and #783 after the [preceding record](#re-baseline-of-2026-10-23-issues-632-and-764) without a new one, so the differences below are theirs and this adoption's together.

**Owner decision.** Against the preceding record the gate refused all three endpoints with exit 1.
The route grew by 753 LUTs against a 500 tolerance; `ooc-1x1` by 518 LUTs and 404 FFs against 250 each; `ooc-8x8` by 1,689 LUTs and 1,562 FFs against 316 and 339.
The [owner decision of 2026-10-28](https://github.com/kebag-logic/milan-fpga/issues/799#issuecomment-6460917634) accepts the growth and this re-baseline; Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) recovers the area.
This record is written under that decision.
Every tolerance, floor and ceiling stays unchanged, and every other gated figure passed.

All three endpoints were measured through the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) with `--single-thread-synthesis`.
The route keeps the shipping directives, with `general.maxThreads` 32 and `synth.maxThreads` 1.
An RTL elaboration supplies the 8x8 bound parameters; each standalone run uses the shipping 20 ns clock with `--integrated-clock`.
The resource gate reports matching measurement identities against the preceding record.
The same three endpoints, measured at the lane's `05b26476` the day before, gave the same figures in every field.
That head precedes the mailbox contract 2.3 and publication census change, which moved every input digest and no figure.

| Endpoint | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 52,012 | 53,707 | 15,780 | 74 / 27 | 13 | 3,631 | +0.440 | +0.036 |
| `ooc-1x1` | 24,346 | 20,404 | - | 16 / 3 | 8 | 1,579 | +4.196 | +0.159 |
| `ooc-8x8` | 34,156 | 29,782 | - | 21 / 5 | 8 | 2,128 | +1.139 | +0.159 |

| Difference from the preceding record | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | **+753** | +499 | -55 | 0 / 0 | 0 | +0.204 | +0.008 |
| Tolerance | 500 | 600 | 80 | 0 / 0 | 0 | 0.25 | 0.25 |
| `ooc-1x1` | **+518** | **+404** | - | 0 / 0 | 0 | +0.859 | 0.000 |
| Tolerance | 250 | 250 | - | 0 / 0 | 0 | - | - |
| `ooc-8x8` | **+1,689** | **+1,562** | - | 0 / 0 | 0 | 0.000 | 0.000 |
| Tolerance | 316 | 339 | - | 0 / 0 | 0 | - | - |

The growth is in the processor.
The gate prints each endpoint's largest sub-block movements against the preceding record, LUT and FF; a block it did not list is marked so:

| Block | `route-1x1` | `ooc-1x1` | `ooc-8x8` | Change |
|---|---:|---:|---:|---|
| `u_pp` | +712 / +452 | +519 / +404 | +1,684 / +1,564 | the processor |
| `u_pp/u_srp/u_talker` | +201 / +255 | +222 / +253 | +949 / +1,146 | #202: the parked copy of a withdrawn declaration, for its owed Leave |
| `u_pp/u_talker` | +190 / +146 | +204 / +146 | +686 / +414 | #202: the move, its search and the quarantine records |
| `u_pp/u_aecp` | +164 / +2 | not listed | not listed | the AECP blocks, which #206 and #780's pin both touch |
| `u_pp/u_notify` | +71 / +3 | +90 / +3 | +72 / 0 | |
| `u_pp/u_dispatch` | -83 / 0 | -109 / 0 | not listed | |

Post-place, `milan_datapath` moved by +754 LUTs to 43,518, of which the wrapper moved by +717 to 24,493 and `KL_maap` by +51 to 540.
The rest of the datapath moved by -14 LUTs, and the image outside it by -1.
The wrapper's 8x8 growth is larger because the moved Stream ID, its quarantine record and the owed Leave are per source, nine sources at 8x8.

The shipping route uses 87.5 RAM tiles and leaves 70 slices free.
Its route-status report has no unrouted net or routing error, and the IOB packing check passes.
WNS rose by 0.204 ns and is 0.410 ns above its +0.030 ns floor; WHS is 0.036 ns above zero.
Standalone setup slack is an unconstrained-I/O synthesis result, not an integrated 8x8 fit or a routed timing verdict.

| Route corner | WNS ns | WHS ns |
|---|---:|---:|
| `Slow_0C` | +0.440 | +0.074 |
| `Slow_85C` | +0.440 | +0.074 |
| `Fast_0C` | +1.660 | +0.036 |
| `Fast_85C` | +1.660 | +0.036 |

The worst setup path has 18 logic levels on the SoC's 10 ns clock, outside the wrapper and the datapath.
It runs from the AXI-Lite-to-Wishbone bridge state `FSM_onehot_socbushandler0_axilite2wishbone_state_reg[1]` to the SPI-flash PHY counter `milansoc_spiflash_phy_cnt_reg[8]`.
Its data delay is 9.531 ns: 3.279 ns of logic and 6.252 ns of routing.
The worst hold path is in the gPTP plane's engine, from `frame_cid_r_reg[22]` to its distributed RAM `evq_pd_ctx_r_reg_0_3_102_107`, at +0.036 ns.

Each endpoint was written with `record --write` after its `check`, which returned 1 at all three.
`check-baseline` passes, and `check` returns 0 at all three endpoints against the new record.
The endpoint notes identify the measured lane head and cite the owner decision.

| Endpoint | Input SHA-256 |
|---|---|
| `route-1x1` | `4bcc485859afa3ab3bad8999923121fd10f45cc134f9225017e32b002e396508` |
| `ooc-1x1` | `1271b588ced74ccead99cdc7e9bd50569154642c96882f00b3af2cd53167210e` |
| `ooc-8x8` | `42810f2b00da2532c8b8657b123fcad5347b15606fefbc19a5b9d1cfcf60fdee` |

All 18 recorded memory-image entries were rehashed after measurement and match.
No completed measurement log contains a `Synth 8-4445` diagnostic.
Each log's one `Synth 8-6901` is the parent's `crft_emit_en_w`.
Runs were serial under the exclusive lock.
The largest Vivado memory peak was 8,497 MB, in the route.

| Run | rc | Minutes | Log SHA-256 | Log bytes |
|---|---|---:|---|---:|
| `route-1x1` | 0 | 62.2 | `f25552d645fc9e9ccdea927b35772a98d4a099b7d25664e10f7565ce81b7b2e8` | 905,387 |
| `ooc-1x1` | 0 | 14.5 | `202246969999d82cb8016b65d4bf1bc1c968f129f9e08ec049b89e277abf5334` | 319,520 |
| `rtl-8x8` | 0 | 1.3 | `8674866843fa926448109efeae7329a4dddc9a379ccb033b108e14f25cfafd5f` | 212,545 |
| `ooc-8x8` | 0 | 26.8 | `022c1e56fdfc34bc5409d20fabef43aafb9deffe840d9a34d4bca2d3ff65daf9` | 330,486 |

## Re-baseline of 2026-10-23, issues #632 and #764

This re-baseline records the media clock phase alignment of [#632](https://github.com/kebag-logic/milan-fpga/issues/632) and [#764](https://github.com/kebag-logic/milan-fpga/issues/764), PR [#770](https://github.com/kebag-logic/milan-fpga/pull/770).
It measures lane head `5282b8b68983b3b5f7d9be4635c8847dbe6c38a1`, the lane's merge of dev `e5b480a385841f19420570bbba7c46da101d1303` (merge commit `dc9cda7dfcb4be6e58f11d9c6d1594d81b44c0a6`) plus documentation, with processor `93fb0b2d` and FPGA-gPTP `55680bff`.
Its synthesis inputs equal the merge's, and the commit that writes this record changes none of them.
Dev `e5b480a3`'s synthesis inputs differ from the [preceding record](#re-baseline-of-2026-10-22-processor-93fb0b2d-and-fpga-gptp-55680bff)'s, measured at `d664cf54`, only in comment lines of `KL_gptp_shadow.sv`, `KL_pp_shadow.sv` and [`milan_datapath.sv`](../../hdl/milan/milan_datapath.sv), the AS_PATH count notes.
So the preceding record measures dev's own design, and every difference below is this change's.

**Owner exceptions.** Against the preceding record the gate refused `route-1x1` with exit 1, for slices, +107 against a +80 tolerance, and RAMB18, +2 against zero.
The two RAMB18 are the render queue's block RAM, which the [owner chose](https://github.com/kebag-logic/milan-fpga/issues/632#issuecomment-6309313685) for #632.
The [owner decision of 2026-10-23](https://github.com/kebag-logic/milan-fpga/pull/770#issuecomment-6357449062) extends that exception to this change's measured LUT, FF and slice growth: +500 LUTs, +376 FFs and +107 slices; Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) recovers the area.
This record is written under both exceptions.
It leaves 15 of the device's 15,850 slices free, so the next growth on the shipping image has no slice room and needs its own owner decision.
Every tolerance, floor and ceiling stays unchanged, and every other gated figure passed.

All three endpoints were measured through the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) with `--single-thread-synthesis`.
The route keeps the shipping directives, with `general.maxThreads` 32 and `synth.maxThreads` 1.
An RTL elaboration supplies the 8x8 bound parameters; each standalone run uses the shipping 20 ns clock with `--integrated-clock`.
The resource gate reports matching measurement identities against the preceding record.
The same three endpoints, measured at the merge `dc9cda7d` the day before, gave the same figures in every field.

| Endpoint | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 51,259 | 53,208 | 15,835 | 74 / 27 | 13 | 3,584 | +0.236 | +0.028 |
| `ooc-1x1` | 23,828 | 20,000 | - | 16 / 3 | 8 | 1,537 | +3.337 | +0.159 |
| `ooc-8x8` | 32,467 | 28,220 | - | 21 / 5 | 8 | 2,016 | +1.139 | +0.159 |

| Difference from the preceding record | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | +500 | +376 | **+107** | 0 / **+2** | -1 | -0.055 | -0.008 |
| Tolerance | 500 | 600 | 80 | 0 / 0 | 0 | 0.25 | 0.25 |
| `ooc-1x1` | 0 | 0 | - | 0 / 0 | 0 | 0.000 | 0.000 |
| `ooc-8x8` | 0 | 0 | - | 0 / 0 | 0 | 0.000 | 0.000 |

Both standalone scripts read the shipping export's whole source list, so this change's datapath sources move their input digests.
The wrapper's own sources are unchanged, and every standalone figure equals the preceding record.

The route's growth is in the datapath, measured post-place against the preceding record's own route report.
`milan_datapath` moved by +516 LUTs and +379 FFs.
Parent rows include their descendants; the rows below are the changed blocks.

| Block | LUT | FF | Change |
|---|---:|---:|---|
| `g_mmcm_servo.mmcm_servo` | +380 | +200 | the phase loop on the servo's integrator; its tick crossing `u_tick_cdc` +59 LUTs |
| `render_queue` | +345 | +170 | new: the listener's presentation stage, with the two RAMB18 |
| `render_setpoint` | -381 | -137 | retired: the #386 setpoint stage the queue replaces |
| `g_pres_crf.pres_round` | +130 | +159 | new: the CRF output's IEEE 1722-2016 10.7 Equation (14) rounder |
| `media_domain_event` | +6 | +79 | new: the clock domain's media event |
| `crf_tx` | -59 | -141 | its free-running divider retired, and with it the block's one DSP |
| `chan_map_capture` | -19 | +64 | the capture crossbar banks each frame's pin instant |
| `crf_rx` | 0 | +33 | |
| `aaf_rx_depkt` | -5 | +20 | |

Blocks this change does not touch moved by up to about 100 LUTs between the two routes: `csr` +102, `ts_counter` +76, `g_gptp_plane.u_gptp_shadow` -79 and `aaf_latency_tap_bank` -58.
Outside the datapath the top moved by -66 LUTs and the CPU by +41.
The DSP fall is `crf_tx`'s; the gate prints it as an improvement.

The shipping route uses 87.5 RAM tiles and leaves 15 slices free.
Its route-status report has no unrouted net or routing error, and the IOB packing check passes.
WNS fell by 0.055 ns and is 0.206 ns above its +0.030 ns floor; WHS is 0.028 ns above zero.
Standalone setup slack is an unconstrained-I/O synthesis result, not an integrated 8x8 fit or a routed timing verdict.

| Route corner | WNS ns | WHS ns |
|---|---:|---:|
| `Slow_0C` | +0.236 | +0.055 |
| `Slow_85C` | +0.236 | +0.055 |
| `Fast_0C` | +1.509 | +0.028 |
| `Fast_85C` | +1.509 | +0.028 |

The worst setup path has 13 logic levels on the SoC's 10 ns clock, outside the wrapper and the datapath.
It runs from `milansoc_write_w_buffer_level0_reg[0]` to `storage_13_dat1_reg[6]`.
Its data delay is 9.471 ns: 1.754 ns of logic and 7.717 ns of routing.
The worst hold path is in the datapath's TDM render block, from `g_tdm_render_live.g_master.chan_tdm_render/bank_r_reg[1][17]` to its crossing memory `u_fcdc/mem_r_reg_0`, at +0.028 ns.
The rebuilt datapath uses 42,764 LUTs, of which the wrapper uses 23,776 and `KL_maap` 489.

Each endpoint was written with `record --write` after its `check`: `route-1x1` returned 1 and both standalone endpoints 0.
`check-baseline` passes, and `check` returns 0 at all three endpoints against the new record.
The endpoint notes identify the measured lane head and cite both owner decisions.

| Endpoint | Input SHA-256 |
|---|---|
| `route-1x1` | `e67f9619f8dcec5397f8777a6f7548f9a70549afbd915be1224369934cbd8650` |
| `ooc-1x1` | `13a8056fa6f891c45618f2d8977af332cd0fe885bbe363c3adc674d22237b230` |
| `ooc-8x8` | `abff4d25c0a9b14919f8bdabf08edd26e59f804b48f3ef80bf3c395f7bfaf277` |

All 18 recorded memory-image entries were rehashed after measurement and match.
No completed measurement log contains a `Synth 8-4445` diagnostic.
Each log's one `Synth 8-6901` is the parent's `crft_emit_en_w`.
Runs were serial under the exclusive lock.
The largest Vivado memory peak was 8,406 MB, in the route.

| Run | rc | Minutes | Log SHA-256 | Log bytes |
|---|---|---:|---|---:|
| `route-1x1` | 0 | 41.9 | `9885862042ffe424feef627f6f53d5f7f879a5ec7130601b83a568f1d916e82e` | 890,033 |
| `ooc-1x1` | 0 | 12.6 | `fbeed3ae1d6c5820696ac460f7f87914fdbe137c30cdab006360e3f95e46ae55` | 322,749 |
| `rtl-8x8` | 0 | 1.2 | `36665ebe2463e93f10986a7b8dd8b7d9cb984d5b3a6da41562979b5a683e21e4` | 219,937 |
| `ooc-8x8` | 0 | 24.7 | `69dfc35eac97d025473acca5fccb0269f33bcaf852173af11f23a8b538b4c570` | 330,874 |

## Re-baseline of 2026-10-22, processor 93fb0b2d and FPGA-gPTP 55680bff

This re-baseline adopts processor `93fb0b2d736b36588ea7321e25fba2f8819ea41f` and FPGA-gPTP `55680bff3b287b9a7b0c759f51471fa617c17335` for [#771](https://github.com/kebag-logic/milan-fpga/issues/771).
It measures lane head `8de4b80ba84967e04da38e0eaed68c0b6b5256e0`, which is dev `d77a8afdbc960d70d1ceeee9af1163624f102b16` with both gitlinks moved, the eight parent adaptations and the pin-derived records.
Against dev's own inputs, the synthesis inputs differ only in the two pins and one connection in [`KL_pp_shadow.sv`](../../hdl/milan/KL_pp_shadow.sv).
That connection drives every slot of the processor's per-source TSpec input with the wrapper's one 16-bit value.
The lane's later commits change records and documentation only; all three input digests reproduce at `d664cf54`.
Against the [preceding record](#re-baseline-of-2026-10-16-processor-2cbed0a9) at `435af429`, the inputs also carry dev's changes since `734eb780`, which merged within tolerance without re-recording.

**Owner exception.** The gate refused all three endpoints with exit 1 against the preceding record, for LUT growth and, at 8x8, FF growth.
The [owner decision of 2026-10-22](https://github.com/kebag-logic/milan-fpga/issues/771#issuecomment-6333175429) accepts this adoption's area for now; Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) addresses it.
This record is written under that exception.
Every tolerance, floor and ceiling stays unchanged, and every other gated figure passed.

All three endpoints were measured through the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) with `--single-thread-synthesis`.
The route keeps the shipping directives, with `general.maxThreads` 32 and `synth.maxThreads` 1.
An RTL elaboration supplies the 8x8 bound parameters; each standalone run uses the shipping 20 ns clock with `--integrated-clock`.
The resource gate reports matching measurement identities against the preceding record.

| Endpoint | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 50,759 | 52,832 | 15,728 | 74 / 25 | 14 | 3,452 | +0.291 | +0.036 |
| `ooc-1x1` | 23,828 | 20,000 | - | 16 / 3 | 8 | 1,537 | +3.337 | +0.159 |
| `ooc-8x8` | 32,467 | 28,220 | - | 21 / 5 | 8 | 2,016 | +1.139 | +0.159 |

| Difference | From the preceding record, LUT / FF | Tolerance, LUT / FF | From dev `d77a8afd` measured the same way, LUT / FF |
|---|---:|---:|---:|
| `route-1x1` | **+1,146** / +479 | 500 / 600 | **+770** / +210 |
| `ooc-1x1` | **+514** / +179 | 250 / 250 | **+462** / +177 |
| `ooc-8x8` | **+2,256** / **+769** | 316 / 339 | **+2,185** / **+769** |

The right-hand column is this adoption's own share.
Dev's own measurements, with both gitlinks at their `d77a8afd` pins and the wrapper's TSpec connection as dev has it, passed against the preceding record: route-1x1 at 49,989 LUTs (+376), ooc-1x1 at 23,366 (+52) and ooc-8x8 at 30,282 (+71).
Route slices moved by +3 against the preceding record and by -58 against dev's own route; RAMB36, RAMB18 and DSP are unchanged at every endpoint.

The 1x1 cost of each separable donor change was measured in standalone synthesis, one point per donor merge, each with that point's own generated ROMs.
The processor rows use `KL_pp_shadow` and sum exactly to its +462 LUTs and +177 FFs; the gPTP rows use `KL_gptp_shadow`.

| Donor change | 1x1 LUT | 1x1 FF |
|---|---:|---:|
| FPGA-gPTP #82, boot grandmaster (PR #83) | +278 | +7 |
| processor #188 and #189, Listener registration (PR #195) | +190 | +140 |
| processor #190, per-source TSpec, every slot driven (PR #194) | +117 | +2 |
| processor #193, one Listener declaration per StreamID (PR #198) | +102 | +8 |
| processor #192, started/stopped notification (PR #197) | +54 | -8 |
| processor #185 and #186, CONTROL and UNLOCK (PR #196) | +34 | +33 |
| processor #176, SET_STREAM_INFO 2013 body (PR #183) | +34 | +5 |
| FPGA-gPTP #84 and #85, grandmaster sync and pathTrace (PR #86) | +32 | -2 |
| processor #181, notification-router cut (PR #187) | +7 | +5 |
| processor #184, MSRP Domain JoinMt (PR #191) | -25 | -3 |
| processor #177, GET_AVB_INFO status (PR #182) | -51 | -5 |
| processor PRs #173, #175, #174, #180 and #199; FPGA-gPTP PR #78 | 0 | 0 |

In the routed image the adoption's +770 LUTs split into the gPTP plane, +415, and the wrapper, +353.
Most of the 8x8 standalone growth is in the SRP listener `u_pp/u_srp/u_listener`, +2,112 LUTs and +720 FFs against the preceding record.
Processor PRs #195 and #198 both change that block; the per-merge points were measured at 1x1 only.
Processor PR #198 measured its own 8x8 cost as +1,335 LUTs and +618 FFs.

The shipping route uses 86.5 RAM tiles and leaves 122 slices free.
Its route-status report has no unrouted net or routing error, and the IOB packing check passes.
WNS rose by 0.076 ns and is 0.261 ns above its +0.030 ns floor; WHS is 0.036 ns above zero.
Standalone setup slack is an unconstrained-I/O synthesis result, not an integrated 8x8 fit or a routed timing verdict.
The 1x1 standalone worst path runs from `u_pp/u_aecp/u_ucpu/desc_base_r_reg[1]` to `u_pp/u_aecp/u_d3/deb_cnt_r_reg[0]`, through 32 logic levels.

| Route corner | WNS ns | WHS ns |
|---|---:|---:|
| `Slow_0C` | +0.291 | +0.102 |
| `Slow_85C` | +0.291 | +0.102 |
| `Fast_0C` | +1.660 | +0.036 |
| `Fast_85C` | +1.660 | +0.036 |

The worst setup path has 14 logic levels on the SoC's 10 ns clock, outside the wrapper.
It runs from `milansoc_sdram_zqcs_timer_count1_reg[26]` to the reset pin of `milansoc_sdram_twtrcon_count_reg[0]`.
Its data delay is 9.255 ns: 1.998 ns of logic and 7.257 ns of routing.
The worst hold path is in the SoC, from `milansoc_rdat1_reg[22]` to `storage_43_reg/DIBDI[14]`.
The rebuilt datapath uses 42,248 LUTs, of which the wrapper uses 23,789 and `KL_maap` 474.
Parent resource rows include their descendants and must not be added to them.

Each endpoint was written with `record --write` after its `check` returned 1; `check-baseline` passes.
The endpoint notes identify the measured lane head and cite the owner decision.

| Endpoint | Input SHA-256 |
|---|---|
| `route-1x1` | `4a26ec65ba57a50610e5cd4d6c03261d6dcfc8efe2158f74be59da172611eff7` |
| `ooc-1x1` | `9388010b698451b45c64016c6e4ab796280b0cdf6abae3f36a7f35496667ec03` |
| `ooc-8x8` | `8c12fce203505ac8f70d3f3f4be71a5b24068d5e2e92811c2bf82f1ec5fb4e66` |

All 18 recorded memory-image entries were rehashed after measurement and match.
No completed measurement log contains a `Synth 8-4445` diagnostic.
Each log's one `Synth 8-6901` is the parent's `crft_emit_en_w`.
Runs were serial under the exclusive lock.
The largest Vivado memory peak was 8,352 MB, in the route.
The lane's receipts hold the gate verdicts, the printed records, the per-merge tables and the attribution runs' digests.

| Run | rc | Minutes | Log SHA-256 | Log bytes |
|---|---|---:|---|---:|
| `route-1x1` | 0 | 44.3 | `8068664a26d0f2e2ef578d4652779e4483e3c7a2fdfec43771454f21e8698167` | 809,861 |
| `rtl-8x8` | 0 | 1.1 | `cc370cd4b8b58ebbfab1823c346ae05d5a409777c221ecc4119978edea68c911` | 199,032 |
| `ooc-1x1` | 0 | 12.1 | `9186250e18f104f1ab964ab08284185981c723f50b9396c33264b95e1fe289f0` | 306,714 |
| `ooc-8x8` | 0 | 24.8 | `4ea92313bff450f6da22268ab1464823de74d71b4f3855809b418ea4eddb61d8` | 314,694 |

Dev `d77a8afd`'s own inputs were measured in the same worktree through the same recipe, for the right-hand column above.
Both gitlinks were at their `d77a8afd` pins and the wrapper was byte-identical to dev's; each run had a fresh export.

| Dev `d77a8afd` run | rc | Minutes | Log SHA-256 | Log bytes |
|---|---|---:|---|---:|
| `route-1x1` | 0 | 41.2 | `dfeffe32b806bf7b1f4af98adf6d0b5422adec2682b1019b1c668738d5e2eefa` | 720,398 |
| `ooc-1x1` | 0 | 10.2 | `4e60bb90c316981cdfbc6761a0256397fa813f2243a10f5968a7012b4f720509` | 305,830 |
| `rtl-8x8` | 0 | 1.0 | `994b5b2b8b952c1bfbe77fdb009081b00e620540f112143b1b97b3fd2471d4d5` | 199,131 |
| `ooc-8x8` | 0 | 29.2 | `f05a4c1900f6a5364fbad616f10045b6c9c379597909a7abcd62b621c72f1bf0` | 311,625 |

## Re-baseline of 2026-10-16, processor 2cbed0a9

This re-baseline adopts processor `2cbed0a987c1e68402658d69459ab7e5aa571adc` for [#708](https://github.com/kebag-logic/milan-fpga/issues/708) and measures lane head `435af429dc313465954c8bb59892f8bcc08ccf45`.
That head holds #708's merge of dev `734eb780dc93896a5961cd95180f79475a401650` (merge commit `a1dfbfad`).
Against dev `734eb780`'s own export, the route inputs differ only in the six processor RTL files the pin changes.
Those are `KL_acmp_talker.sv`, `KL_pp_acmp_listener.sv`, `pp_acmp_pkg.sv`, `KL_aecp_notify.sv`, `KL_pp_tx_arbiter.sv` and `protocol_processor_top.sv`.
The generated top, every other read file, the generics and the six memory images are identical.
Against the [preceding record](#re-baseline-of-2026-10-10-issue-696-first-draw) at `bee1b0d7`, the inputs also carry dev's changes since `e8454e27`.
Those include the Mark II lanes that merged under D7 without re-recording ([area budget](../design/AREA_BUDGET.md#the-resource-gate)).
The wrapper's own source differs from the preceding record's only in one comment line of [`KL_pp_shadow.sv`](../../hdl/milan/KL_pp_shadow.sv).

All three endpoints were measured through the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) with `--single-thread-synthesis`.
The route keeps the shipping directives, with `general.maxThreads` 32 and `synth.maxThreads` 1.
Synthesis and implementation finish in one process.
An RTL elaboration supplies the 8x8 bound parameters; each standalone run uses the shipping 20 ns clock with `--integrated-clock`.
The resource gate reports matching measurement identities against the preceding record.

| Endpoint | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 49,613 | 52,353 | 15,725 | 74 / 25 | 14 | 3,399 | +0.215 | +0.036 |
| `ooc-1x1` | 23,314 | 19,821 | - | 16 / 3 | 8 | 1,500 | +3.884 | +0.159 |
| `ooc-8x8` | 30,211 | 27,451 | - | 21 / 5 | 8 | 1,895 | -1.942 | +0.159 |

| Difference from the preceding record | LUT | FF | Slice | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|
| `route-1x1` | -400 | -1,953 | -28 | -0.018 | +0.019 |
| `ooc-1x1` | +135 | +42 | - | +7.446 | +0.000 |
| `ooc-8x8` | +76 | +71 | - | +0.336 | +0.000 |

The route's RAMB18 count fell by 2 and its CARRY4 count rose by 2; each standalone CARRY4 count rose by 6.
Every other RAMB36, RAMB18 and DSP difference is zero.
The route's RAMB18 fall and most of its FF fall come from dev, not the pin.
In its own route, Mark II M7 freed 2 RAMB18 and 1,193 FFs in the gPTP plane ([ledger](../design/MARK_II_AREA_PLAN.md#m7-intermediate-measurement)).
The standalone wrapper sees no functional parent change, so its movements are the processor's.
In the 1x1 standalone synthesis, the largest are `u_tx_slots` +131 LUTs, `u_aecp/u_resp` -117, `u_notify` +77 / +17 FFs and `u_listener` +78 / +9 FFs.
The shipping route uses 86.5 RAM tiles and leaves 125 slices free.
Its route-status report has no unrouted net or routing error, and the IOB packing check passes.
WNS is 0.185 ns above its +0.030 ns floor and fell by 0.018 ns; WHS is 0.036 ns above zero.
The [#708](https://github.com/kebag-logic/milan-fpga/issues/708) reference for dev's own shipping route is +0.346 ns; the fall from it is 0.131 ns, inside the 0.25 ns limit.
That figure comes from the shipping launcher's multi-worker synthesis, so it is a reference, not a gate comparison.
Standalone setup slack is an unconstrained-I/O synthesis result, not an integrated 8x8 fit or a routed timing verdict.
The 1x1 standalone worst path now runs from `u_pp/u_talker/maap_stale_r_reg[1]` to `u_pp/u_event_router/sel_r_reg[0]`, through 31 logic levels.

| Route corner | WNS ns | WHS ns |
|---|---:|---:|
| `Slow_0C` | +0.215 | +0.102 |
| `Slow_85C` | +0.215 | +0.102 |
| `Fast_0C` | +1.683 | +0.036 |
| `Fast_85C` | +1.683 | +0.036 |

The worst setup path has 17 logic levels on the SoC's 10 ns clock, outside the wrapper.
It runs from `FSM_onehot_socbushandler0_axilite2wishbone_state_reg[3]` to `milansoc_spiflash_phy_cnt_reg[8]/D`.
Its data delay is 9.724 ns: 3.494 ns of logic and 6.230 ns of routing.
The worst hold path is in the gPTP plane, from `u_engine/frame_cid_r_reg[34]` to `evq_pd_ctx_r_reg_0_3_114_119/RAMA/I`.
The rebuilt datapath uses 41,063 LUTs, of which the wrapper uses 23,114 and `KL_maap` 482.
In the routed hierarchy, `u_pp/u_listener` moved by +100 LUTs and +12 FFs, and `u_pp/u_talker` by +51 LUTs; processor #168 changes both.
Parent resource rows include their descendants and must not be added to them.

Each `pp_resource_gate.py check` passed against the preceding records before `record --write` replaced its endpoint.
Every tolerance, floor and ceiling remains unchanged.
The endpoint notes identify the measured lane head rather than the later records-only commit.

| Endpoint | Input SHA-256 |
|---|---|
| `route-1x1` | `af3597b2bacbe13bb2d871cc2fc3c061bbf3595c708929fdaa5a46de232419bd` |
| `ooc-1x1` | `a8a05debfe69361a29f38ef7095627bcfa7c9e8b458c16fae26a848dbdf7e417` |
| `ooc-8x8` | `23a6c117ab7b2c53ae863dd296b0146e9fe093f2929099352d9c54106670c2fc` |

All 24 recorded memory-image entries were rehashed after measurement and match.
No completed measurement log contains a `Synth 8-4445` diagnostic.
Each log's one `Synth 8-6901` is the parent's `crft_emit_en_w`.
Runs were serial under the exclusive lock.
The largest Vivado memory peak was 7,829 MB, in the route.
The measured route's checkpoint was written to a bitstream with the shipping script's own configuration properties: 3,825,992 bytes, with no DRC error or warning.
The lane's receipts hold executed Tcl, input manifests, gate output and reports, with sizes and digests for artifacts over 200 KB.

| Run | rc | Minutes | Log SHA-256 | Log bytes |
|---|---:|---:|---|---:|
| `route-1x1` | 0 | 45.2 | `f999e306a9e6f15ae16e8091809f6f494d8e68a88642502a51e6b8f0acedac05` | 719,382 |
| `rtl-8x8` | 0 | 1.1 | `ddb8cfbf1d5b15438777b369329fe0ee70e0fb1d47bf847b351ee14419c6d925` | 207,108 |
| `ooc-1x1` | 0 | 10.6 | `c0014ca69d6a266a3d10b3e5deece3d561111ecac1e6bb444ebd213beb2164fb` | 314,014 |
| `ooc-8x8` | 0 | 32.1 | `eca23d349680a79272417578bb9b008d4ba7098f3ebc46c523b1c2788b394def` | 319,840 |

## Re-baseline of 2026-10-10, issue #696 first draw

This re-baseline follows the [round-6 assignment](https://github.com/kebag-logic/milan-fpga/issues/696#issuecomment-6097504752) and measures lane head `bee1b0d712773de799e50f8d9cfc7a02263651f4`.
That head holds #696's merge of dev `e8454e2751d05b02ee8e5a571857589ab358ab86` (merge commit `941ba746`) and `KL_maap`'s first-draw change.
The processor remains `2ad2f845dd583f8310075fa2380cb60a04fd091a`.
Against the [preceding record](#re-baseline-of-2026-10-10-issue-696) at `0df48637`, each endpoint's inputs differ only in [`KL_maap.sv`](../../hdl/ieee1722/maap/KL_maap.sv).
The generated top, every other read file, the generics and the memory images are unchanged.

All three endpoints were measured through the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) with `--single-thread-synthesis`.
The route keeps the shipping directives, with `general.maxThreads` 32 and `synth.maxThreads` 1.
Synthesis and implementation finish in one process.
An RTL elaboration supplies the 8x8 bound parameters; each standalone run uses the shipping 20 ns clock with `--integrated-clock`.
The resource gate reports matching measurement identities against the preceding record.

| Endpoint | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 50,013 | 54,306 | 15,753 | 74 / 27 | 14 | 3,397 | +0.233 | +0.017 |
| `ooc-1x1` | 23,179 | 19,779 | - | 16 / 3 | 8 | 1,494 | -3.562 | +0.159 |
| `ooc-8x8` | 30,135 | 27,380 | - | 21 / 5 | 8 | 1,889 | -2.278 | +0.159 |

| Difference from the preceding record | LUT | FF | Slice | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|
| `route-1x1` | -217 | -2 | -70 | +0.119 | -0.019 |
| `ooc-1x1` | +0 | +0 | - | +0.000 | +0.000 |
| `ooc-8x8` | +0 | +0 | - | +0.000 | +0.000 |

Every RAMB36, RAMB18, DSP and CARRY4 difference is zero.
The standalone wrapper does not instantiate `KL_maap`, so neither standalone endpoint can see the change.
The shipping route uses 87.5 RAM tiles and leaves 97 slices free.
Its route-status report has no unrouted net or routing error, and the IOB packing check passes.
WNS is 0.203 ns above its +0.030 ns floor and rose by 0.119 ns; WHS is 0.017 ns above zero.
Standalone setup slack is an unconstrained-I/O synthesis result, not an integrated 8x8 fit or a routed timing verdict.

| Route corner | WNS ns | WHS ns |
|---|---:|---:|
| `Slow_0C` | +0.233 | +0.066 |
| `Slow_85C` | +0.233 | +0.066 |
| `Fast_0C` | +1.410 | +0.017 |
| `Fast_85C` | +1.410 | +0.017 |

The worst setup path has 27 logic levels on the 20 ns clock.
It runs from `u_pp/u_aecp/u_d3/rec_r_reg[3]` to the reset pin of `u_pp/u_aecp/u_d3/deb_cnt_r_reg[29]`, both in the wrapper.
Its data delay is 18.991 ns: 4.977 ns of logic and 14.014 ns of routing.
The rebuilt datapath uses 41,299 LUTs, of which the wrapper uses 22,993.
`KL_maap` uses 468 LUTs and 339 FFs, against 425 and 339 in the preceding record.
Its worst incoming setup path keeps +3.906 ns of slack, its worst outgoing +5.963 ns, and its worst incoming hold +0.175 ns.
The worst incoming path has 16 logic levels, from the real-time clock counter through the first draw into the offset register.
The wrapper moves by +120 LUTs and -6 FFs with its sources unchanged; these are merged-image mapping results.
Parent resource rows include their descendants and must not be added to them.

Each `pp_resource_gate.py check` passed against the preceding records before `record --write` replaced its endpoint.
Every tolerance, floor and ceiling remains unchanged.
The endpoint notes identify the measured lane head rather than the later records-only commit.

| Endpoint | Input SHA-256 |
|---|---|
| `route-1x1` | `29b603ffb306c3cdc07e7dd2bdb35091dd8a30b22ad6402f4b8a8d48528d8e1a` |
| `ooc-1x1` | `b2a2e9dfe56b79bfc6748f34dcca5808e1b229fffcdd0ac079685f4b95c0ca15` |
| `ooc-8x8` | `3b3ed3f9fa6242804f65d9009b59f112deea3d05d6206796e5ba1da9b97391a3` |

All recorded source, header and memory-image bytes were rehashed after measurement.
No completed measurement log contains a `Synth 8-4445` diagnostic.
Runs were serial under the exclusive lock, with no competing build in this lane.
An external stop ended the first 8x8 standalone attempt during synthesis; it was rerun in full and the stopped attempt is not used.
The largest Vivado memory peak was 7,964 MB, in the route; the service recorded no out-of-memory event.
The lane's receipts hold executed Tcl, input manifests, gate output and reports, with sizes and digests for artifacts over 200 KB.

| Run | rc | Minutes | Log SHA-256 | Log bytes |
|---|---:|---:|---|---:|
| `route-1x1` | 0 | 52.7 | `d9f952dbd5f1c018261caf58bb11a686c56be6dc63da9e89473a9e4d98ccf185` | 818,672 |
| `rtl-8x8` | 0 | 1.4 | `6cc79615b73a307b12c60a41f3f500813feb05d0e60b4be0f6b59bf49b568825` | 213,944 |
| `ooc-1x1` | 0 | 25.5 | `0d620fe35a39f6f4ddc4b1a3b8f1a29cf69117486290c0688e847f57e1dcd57e` | 319,289 |
| `ooc-8x8` | 0 | 53.2 | `8345a4cd14bf1742c4f87006fe3fbd2b2e53cd68f2868353b9cb7108ba4832fb` | 324,996 |

## Re-baseline of 2026-10-10, issue #696

This re-baseline follows the [manager ruling](https://github.com/kebag-logic/milan-fpga/issues/696#issuecomment-6089712293) and measures merge result `0df486370990fddf9b60096be2f2371150692a10`.
It merges dev `8b61b70902f3ebf118e56967277e2686731081bd` into `39571196045ddcc881f9ad0957742537175441d6`.
The processor remains `2ad2f845dd583f8310075fa2380cb60a04fd091a`.
The preceding records describe #645 and #647 at `a5ca6e5110d515bf5f894f87b94f9bf6f6836bbb`; they omit #696's `KL_maap` corrections and dev's later changes.

All three endpoints were measured through the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) with `--single-thread-synthesis`.
The route keeps the shipping directives, with `general.maxThreads` 32 and `synth.maxThreads` 1.
Synthesis and implementation finish in one process.
An RTL elaboration supplies the 8x8 bound parameters; each standalone run uses the shipping 20 ns clock with `--integrated-clock`.
The resource gate reports matching measurement identities against the #645 record.

| Endpoint | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 50,230 | 54,308 | 15,823 | 74 / 27 | 14 | 3,397 | +0.114 | +0.036 |
| `ooc-1x1` | 23,179 | 19,779 | - | 16 / 3 | 8 | 1,494 | -3.562 | +0.159 |
| `ooc-8x8` | 30,135 | 27,380 | - | 21 / 5 | 8 | 1,889 | -2.278 | +0.159 |

| Difference from #645 | LUT | FF | Slice | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|
| `route-1x1` | -37 | -105 | +44 | -0.185 | +0.005 |
| `ooc-1x1` | +0 | +0 | - | +0.000 | +0.000 |
| `ooc-8x8` | +0 | +0 | - | +0.000 | +0.000 |

Every RAMB36, RAMB18 and DSP difference is zero.
The shipping route uses 87.5 RAM tiles and leaves 27 slices free.
Its route-status report has no unrouted net or routing error, and the IOB packing check passes.
WNS is 0.084 ns above its +0.030 ns floor; WHS is 0.036 ns above zero.
The WNS fall of 0.185 ns is within the 0.25 ns timing-fall limit.
Standalone setup slack is an unconstrained-I/O synthesis result, not an integrated 8x8 fit or a routed timing verdict.

| Route corner | WNS ns | WHS ns |
|---|---:|---:|
| `Slow_0C` | +0.114 | +0.102 |
| `Slow_85C` | +0.114 | +0.102 |
| `Fast_0C` | +1.518 | +0.036 |
| `Fast_85C` | +1.518 | +0.036 |

The worst setup path has 16 logic levels, from `milansoc_sdram_zqcs_timer_count1_reg[1]` to `milansoc_sdram_bankmachine1_level_reg[0]`.
Its data delay is 9.574 ns: 2.279 ns of logic and 7.295 ns of routing.
Both ends lie in the soft CPU's SDRAM controller, outside `milan_datapath`.
The rebuilt datapath uses 41,367 LUTs, of which the wrapper uses 22,873.
`KL_maap` uses 425 LUTs and 339 FFs.
Its worst incoming setup path keeps +4.037 ns of slack, its worst outgoing +6.719 ns, and its worst incoming hold +0.135 ns.
The wrapper moves by -472 LUTs and +3 FFs despite the unchanged processor pin; these are merged-image mapping results.
Parent resource rows include their descendants and must not be added to them.

Before the merge, the same `KL_maap` at `39571196` routed at +0.029 ns WNS, below the floor.
That path lay inside the soft CPU's DMA write bridge, and that measurement was not recorded.

Each `pp_resource_gate.py check` passed against the preceding records before `record --write` replaced its endpoint.
Every tolerance, floor and ceiling remains unchanged.
The endpoint notes identify the merge input rather than the later records-only commit.

| Endpoint | Input SHA-256 |
|---|---|
| `route-1x1` | `a657424864b80a757be6e87cfee55730474d6a60e6d346c27edd3892446e4fab` |
| `ooc-1x1` | `80fe5d9017b819d9c13b08f5529be7f26fde2bfb414607c4e3c270b915223d09` |
| `ooc-8x8` | `cf62186b9d52d5876c8dffa92d46432c428236f1a5396ddb65cd45cc6195a4c4` |

All recorded source, header and memory-image bytes were rehashed after measurement.
No completed measurement log contains a `Synth 8-4445` diagnostic.
Runs were serial under the exclusive lock, with no competing build in this lane.
The largest Vivado memory peak was 8,026 MB, in the route; the service recorded no out-of-memory event.
The lane's receipts hold executed Tcl, input manifests, gate output and reports, with sizes and digests for artifacts over 200 KB.

| Run | rc | Minutes | Log SHA-256 | Log bytes |
|---|---:|---:|---|---:|
| `route-1x1` | 0 | 50.2 | `2e333d94600d66d1f9710359fa368c932050c0a5cd617b4780462d2a571a5f4e` | 820,111 |
| `rtl-8x8` | 0 | 1.2 | `edf6e734efa37c1bda6da6a469911d10de6726392976486cdf3ce44f87dded56` | 214,698 |
| `ooc-1x1` | 0 | 22.3 | `32010da91eb3c06d5393e6643a46e079cb749f16cd97a132be97150592948a30` | 319,329 |
| `ooc-8x8` | 0 | 43.0 | `9c8b17eddfbfa588e348b0a466f2e0b57e756004236ad8a8ea952e67959c6b08` | 325,020 |

## Re-baseline of 2026-10-08, issues #645 and #647

This re-baseline follows the [round-2f assignment](https://github.com/kebag-logic/milan-fpga/issues/645#issuecomment-6061613334) and measures merge result `a5ca6e5110d515bf5f894f87b94f9bf6f6836bbb`.
It merges dev `6aa25dec977c6ad78bf4ff6275de47fb81d0c246` into `85db353400c6bf3965d279a9f5b5d47e08a0d1ed`.
Its tree `47e1e22d511016d3772c33419afc84ca88930f55` is the [composition review's](https://github.com/kebag-logic/milan-fpga/pull/672#issuecomment-6061607463) tree.
The processor remains `2ad2f845dd583f8310075fa2380cb60a04fd091a`.
The preceding records describe #686's inputs at `e519e31ff55af7dcae253da280baad531a7ad40c`; they omit the GMII capture change and this lane's listener settle recentre.

All three endpoints were measured through the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) with `--single-thread-synthesis`.
The route uses `AreaOptimized_high`, `ExploreArea`, `ExtraPostPlacementOpt` and `AggressiveExplore`, with `general.maxThreads` 32 and `synth.maxThreads` 1.
Synthesis and implementation finish in one process, as in #686.
The 8x8 integrated synthesis supplies its bound parameters; each standalone run uses the shipping 20 ns clock with `--integrated-clock`.
The resource gate reports matching measurement identities against #686.

| Endpoint | LUT | FF | Slice | RAMB36 / RAMB18 | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 50,267 | 54,413 | 15,779 | 74 / 27 | 14 | 3,402 | +0.299 | +0.031 |
| `ooc-1x1` | 23,179 | 19,779 | - | 16 / 3 | 8 | 1,494 | -3.562 | +0.159 |
| `ooc-8x8` | 30,135 | 27,380 | - | 21 / 5 | 8 | 1,889 | -2.278 | +0.159 |

| Difference from #686 | LUT | FF | Slice | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|
| `route-1x1` | -124 | +150 | -9 | +0.058 | +0.002 |
| `ooc-1x1` | +0 | +0 | - | +0.000 | +0.000 |
| `ooc-8x8` | +0 | +0 | - | +0.000 | +0.000 |

Every RAMB36, RAMB18 and DSP difference is zero.
The shipping route uses 87.5 RAM tiles and leaves 71 slices free.
Its route-status report has no unrouted net or routing error, and the IOB packing check passes.
WNS is 0.269 ns above its +0.030 ns floor; WHS is 0.031 ns above zero.
Standalone setup slack is an unconstrained-I/O synthesis result, not an integrated 8x8 fit or a routed timing verdict.

| Route corner | WNS ns | WHS ns |
|---|---:|---:|
| `Slow_0C` | +0.299 | +0.063 |
| `Slow_85C` | +0.299 | +0.063 |
| `Fast_0C` | +1.434 | +0.031 |
| `Fast_85C` | +1.434 | +0.031 |

The worst setup path has 14 logic levels, from `milansoc_write_w_buffer_level0_reg[1]` to `storage_13_dat1_reg[14]`.
Its data delay is 9.294 ns: 1.963 ns of logic and 7.331 ns of routing.
The rebuilt datapath uses 41,689 LUTs, of which the wrapper uses 23,345.
The wrapper moves by +264 LUTs and -5 FFs despite the unchanged processor pin; these are merged-image mapping results, not an isolated cost of the settle logic.
Parent resource rows include their descendants and must not be added to them.

Each `pp_resource_gate.py check` passed against the preceding records before `record --write` replaced its endpoint.
Every tolerance, floor and ceiling remains unchanged.
The endpoint notes identify the merge input rather than the later records-only commit.
The updated [budget](../design/AREA_BUDGET.md) retains the unmet 60 percent LUT target and its existing owner decision.

| Endpoint | Input SHA-256 |
|---|---|
| `route-1x1` | `95a6cc95786fa743da28e2aa603d3a6af08200c86bf4bb7c452aeba7ec072c4c` |
| `ooc-1x1` | `2dd522bd12b3480a8817cf2bb3dd969ac7be6f3d80be70d13fe32ce5576011a5` |
| `ooc-8x8` | `5604984543f875b19f344900a8b183adf81281c02ba42517ff894502f7a07f0c` |

All recorded source, header and memory-image bytes were rehashed after measurement.
No completed measurement log contains a `Synth 8-4445` diagnostic.
Runs were serial under the shared lock, with no competing build in this lane.
Peak sampled service memory was 13,151,162,368 bytes, below 17 GB.
The review packet's `resource-receipts/` holds executed Tcl, input manifests, gate output and reports.
Its inventory records full sizes and digests for artifacts over 200 KB; excerpts are labelled.

| Run | rc | Minutes | Log SHA-256 | Log bytes |
|---|---:|---:|---|---:|
| `route-1x1` | 0 | 54.8 | `94c0471debaa23a0fd20d9050298173facb997735ffa8bbf451f68cbd82de0ac` | 829,160 |
| `integrated-8x8` | 0 | 51.5 | `7de9180470d8c509455827d47efd91de099ca5632498e3f711dd116b10a34a3a` | 612,837 |
| `ooc-1x1` | 0 | 20.3 | `83bb90cb0cbfcce185bec18daa761d5dc43f8c51a9732358fd44d917f8139480` | 309,154 |
| `ooc-8x8` | 0 | 36.1 | `8303d957a73b90aad126a29a8badc3fd8b6b72da3d1c458696447043f5a49439` | 314,751 |

## Re-baseline of 2026-10-07, processor 2ad2f845

Combination F records [#682's round-2 merge](https://github.com/kebag-logic/milan-fpga/issues/682#issuecomment-6028334443) of dev `79b086d44eb62d007d38e18f5618b98e8e2a33e6`.
Its RTL inputs are parent `4d2538809d739d97c09f3f0bee194fb14e1cec18`; the processor remains `2ad2f845dd583f8310075fa2380cb60a04fd091a`.
E below is the same adoption before that dev merge.
Both use Vivado 2026.1 build 6511674, `xc7a100tfgg484-2`, the shipping 50 MHz wrapper clock and the same implementation directives.
Both explicitly set `synth.maxThreads` to one and `general.maxThreads` to 32.
Their recipe identities match, including the worker setting.
The [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) emits the setting with `--single-thread-synthesis`.
The route's synthesis and implementation finish in separate processes, joined by its synthesis checkpoint; both exit zero.

With E's exports retained, all three resource input digests change through `hdl/ieee1722/aaf/KL_aaf_packetizer.sv` from dev.
That change aligns startup to the first enabled stereo pair.
The fresh shipping exports also reorder entries in their generated hierarchy comments.
Their non-comment RTL and ROM contents are unchanged.
The gate still includes those comments: F records the actual fresh-export digests.
Read-only substitution of the previous packetizer bytes and export comment ordering reproduces each E input digest exactly.
The re-baseline rule therefore requires all three measurements again, even for standalone processor endpoints.
The measured differences below belong to the merged parent input, not another processor revision.
The 8x8 wrapper parameters still come from RTL elaboration of its shipping export.
Neither standalone endpoint claims an integrated 8x8 fit.

**Three endpoints, E / F**

| Endpoint | LUT | FF | Slice | RAMB36 | RAMB18 | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 49,888 / 49,957 | 54,267 / 54,274 | 15,805 / 15,734 | 74 / 74 | 27 / 27 | 14 / 14 | 3,385 / 3,385 | 0.101 / 0.124 | 0.031 / 0.031 |
| `ooc-1x1` | 23,179 / 23,179 | 19,779 / 19,779 | - | 16 / 16 | 3 / 3 | 8 / 8 | 1,494 / 1,494 | -3.562 / -3.562 | 0.159 / 0.159 |
| `ooc-8x8` | 30,135 / 30,135 | 27,380 / 27,380 | - | 21 / 21 | 5 / 5 | 8 / 8 | 1,889 / 1,889 | -2.278 / -2.278 | 0.159 / 0.159 |

F uses 87.5 BRAM tiles and leaves 116 slices free.
The route-status report has no unrouted net or routing error.
Its worst setup path has 18 logic levels and 9.808ns  (logic 3.461ns (35.288%)  route 6.347ns (64.712%)) data delay.
It starts at `FSM_onehot_socbushandler0_axilite2wishbone_state_reg[3]/C` and ends at `milansoc_spiflash_phy_cnt_reg[8]/D`.
Standalone timing is an internal synthesis estimate without I/O constraints; its negative setup slack is not a routed timing verdict.

| Default-route corner | WNS ns | WHS ns |
|---|---:|---:|
| `Slow_0C` | +0.124 | +0.059 |
| `Slow_85C` | +0.124 | +0.059 |
| `Fast_0C` | +1.246 | +0.031 |
| `Fast_85C` | +1.246 | +0.031 |

**Processor sub-block differences**

Each cell is F minus E in LUT / FF. Parent rows include descendants; do not add them to their children.
The generated record retains every reported scope.

| Scope relative to the wrapper | Route 1x1 | Standalone 1x1 | Standalone 8x8 |
|---|---:|---:|---:|
| `wrapper` | +34 / +6 | +0 / +0 | +0 / +0 |
| `u_pp` | +32 / +6 | +0 / +0 | +0 / +0 |
| `u_pp/u_notify` | +16 / +6 | +0 / +0 | +0 / +0 |
| `u_pp/u_originator` | -6 / +0 | +0 / +0 | +0 / +0 |
| `u_pp/u_srp` | -9 / +0 | +0 / +0 | +0 / +0 |
| `u_pp/u_aecp` | +25 / +0 | +0 / +0 | +0 / +0 |
| `u_pp/u_aecp/u_d3` | +15 / +0 | +0 / +0 | +0 / +0 |
| `u_pp/u_listener` | -4 / +0 | +0 / +0 | +0 / +0 |
| `u_pp/u_nvm_port` | +2 / +0 | +0 / +0 | +0 / +0 |
| `u_nvm` | -2 / +0 | +0 / +0 | +0 / +0 |

The route's `milan_datapath` has 41,394 LUTs and 43,045 FFs, including the wrapper's 23,128 LUTs and 18,790 FFs.
Outside the wrapper, the image has 26,829 LUTs and 35,484 FFs.
The notification spacing (#148), registrar expiry collision (#134) and held deregistration (#158) change processor behavior.
The declaration-order change (#22) preserves behavior; C11 and #42 update documentation and tests.
The full parent-visible list is in [SUBMODULES](../reference/SUBMODULES.md).

**Recorded and checked**

`pp_resource_gate.py record --write` records all three F endpoints twice, with identical bytes.
Every tolerance, floor and ceiling is unchanged.
All three `check` commands and `check-baseline` then exit zero.
The generated recipes repeat identically.
All three records bind the changed input digests; every recipe identity is unchanged from E.
The resource-policy table remains the authority.

| Synthesis log | Processor Synth 8-6901 | Parent Synth 8-6901 |
|---|---:|---:|
| `route-1x1` | 0 | 1 |
| `ooc-1x1` | 0 | 1 |
| `ooc-8x8` | 0 | 1 |

The processor count is zero in both standalone logs, satisfying processor #22's adoption check.
The per-file table covers all 46 processor sources and is retained with the handoff.
The separate parent warning is `crft_emit_en_w` in `hdl/milan/milan_datapath.sv:3168`.
No completed synthesis log contains a Synth 8-4445 or Synth 8-7186 diagnostic.
Each endpoint's six generated images rehash to their recorded byte count and digest.

| Successful process | rc | Log SHA-256 | Bytes |
|---|---:|---|---:|
| route synthesis | 0 | `36cfdfb1d671f49cfd50287ec0fad66a91df65e334c529adcfc209aa8e4d1110` | 610,136 |
| route implementation | 0 | `e53ec868447a291841ab6e0c72f22e0c554d5969895d7158e43eeccc747c5a96` | 333,095 |
| standalone 1x1 | 0 | `5c9255bfd58f5dd8251975e7f3021f1a635f13b5f03a36d4ac024ff6163e4e58` | 307,948 |
| standalone 8x8 | 0 | `3a91c0869793f8ac6ba55e35a8cbfb7203e77c6317b66d3d3d89cdad1fdddfb9` | 313,521 |

Each run held the shared Vivado lock, with no other heavy build in this lane beside it.
Large logs, reports and checkpoints remain outside the handoff directory, with their byte sizes and SHA-256 digests recorded there.
Combination E and the earlier storage analysis and rankings below remain historical.

## Re-baseline of 2026-10-06, processor 2ad2f845

Combination E adopts processor `2ad2f845dd583f8310075fa2380cb60a04fd091a` for [#682](https://github.com/kebag-logic/milan-fpga/issues/682).
Its RTL inputs are parent `2a97d4e8874a90a620d2b9234620eff9aec57bcb`, based on dev `bd884631684ccf5060339efa92263d5c3e5c262c`.
D below is the previous record, processor `ead80360` on dev `506d91db`.
Both use Vivado 2026.1 build 6511674, `xc7a100tfgg484-2`, the shipping 50 MHz wrapper clock and the same implementation directives.
E explicitly sets `synth.maxThreads` to one to stay within the measurement process's memory limit; `general.maxThreads` remains 32.
The [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) emits that setting with `--single-thread-synthesis` and records it in each endpoint's flow identity.
The route's synthesis and implementation finish in separate processes, joined by its synthesis checkpoint.
Both processes exit zero; the fresh implementation uses the exported commands and directives.
The shipping export, source lists, generated images and timing constraints are unchanged by this execution method.

The changed flow makes D and E NOT COMPARABLE at the gate, with the expected diagnostic exit 2.
The figures below are measured differences, not an isolated architectural comparison.
Intervening dev includes the default audio-map writer (#658), the default-disabled mailbox (#665) and the NAME-capacity guard (#652).
Those predecessors also contribute to E's inputs; no parent RTL or firmware source changes in #682.
The processor top remains byte-identical, including all ports and parameters.
The 8x8 wrapper parameters come from RTL elaboration of its shipping export.
Neither standalone endpoint claims an integrated 8x8 fit.

**Three endpoints, D / E**

| Endpoint | LUT | FF | Slice | RAMB36 | RAMB18 | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 50,318 / 49,888 | 54,214 / 54,267 | 15,789 / 15,805 | 74 / 74 | 27 / 27 | 14 / 14 | 3,377 / 3,385 | 0.108 / 0.101 | 0.036 / 0.031 |
| `ooc-1x1` | 23,178 / 23,179 | 19,776 / 19,779 | - | 16 / 16 | 3 / 3 | 8 / 8 | 1,494 / 1,494 | -2.58 / -3.562 | 0.159 / 0.159 |
| `ooc-8x8` | 29,853 / 30,135 | 27,370 / 27,380 | - | 21 / 21 | 5 / 5 | 8 / 8 | 1,889 / 1,889 | -4.095 / -2.278 | 0.159 / 0.159 |

E uses 87.5 BRAM tiles and leaves 45 slices free.
The route-status report has no unrouted net or routing error.
Its worst setup path has 21 logic levels and 9.871 ns data delay: 2.730 ns logic and 7.141 ns routing.
It starts at `VexiiRiscvLitex_f5f08b170311db53220574624f819159/dma_bridge_write_bridge/aligner/downW_header_reg[2]/C` and ends at `VexiiRiscvLitex_f5f08b170311db53220574624f819159/dma_bridge_write_bridge/onPerId_bridge/onAw_halted_fork2/logic_linkEnable_1_reg/D`.
Standalone timing is an internal synthesis estimate without I/O constraints; its negative setup slack is not a routed timing verdict.

| Default-route corner | WNS ns | WHS ns |
|---|---:|---:|
| `Slow_0C` | +0.101 | +0.085 |
| `Slow_85C` | +0.101 | +0.085 |
| `Fast_0C` | +1.492 | +0.031 |
| `Fast_85C` | +1.492 | +0.031 |

**Processor sub-block differences**

Each cell is E minus D in LUT / FF. Parent rows include descendants; do not add them to their children.
The generated record retains every reported scope.

| Scope relative to the wrapper | Route 1x1 | Standalone 1x1 | Standalone 8x8 |
|---|---:|---:|---:|
| `wrapper` | +208 / +29 | +1 / +3 | +282 / +10 |
| `u_pp` | +234 / +28 | +19 / +1 | +281 / +10 |
| `u_pp/u_notify` | +87 / +24 | +71 / +1 | -29 / +6 |
| `u_pp/u_originator` | -37 / +0 | -25 / +0 | +25 / +0 |
| `u_pp/u_srp` | +39 / +1 | -10 / +0 | +141 / +0 |
| `u_pp/u_aecp` | +163 / +4 | -18 / -1 | +21 / +0 |
| `u_pp/u_aecp/u_d3` | -43 / +1 | +9 / +0 | -2 / -1 |
| `u_pp/u_listener` | -19 / +0 | +1 / +0 | -12 / +3 |
| `u_pp/u_nvm_port` | -10 / +0 | -12 / +0 | +5 / +0 |
| `u_nvm` | -21 / +0 | -18 / +0 | +0 / +0 |

The route's `milan_datapath` has 41,356 LUTs and 43,038 FFs, including the wrapper's 23,094 LUTs and 18,784 FFs.
Outside the wrapper, the image has 26,794 LUTs and 35,483 FFs.
The notification spacing (#148), registrar expiry collision (#134) and held deregistration (#158) change processor behavior.
The declaration-order change (#22) preserves behavior; C11 and #42 update documentation and tests.
The full parent-visible list is in [SUBMODULES](../reference/SUBMODULES.md).

**Recorded and checked**

`pp_resource_gate.py record --write` records all three E endpoints twice, with identical bytes.
Every tolerance, floor and ceiling is unchanged.
All three `check` commands and `check-baseline` then exit zero.
The three generated effective recipes also repeat identically, with unchanged design-input digests.
The generator's default output stays unchanged; controls check that the optional worker setting is the only added line.
The resource-policy table remains the authority.

| Synthesis log | Processor Synth 8-6901 | Parent Synth 8-6901 |
|---|---:|---:|
| `route-1x1` | 0 | 1 |
| `ooc-1x1` | 0 | 1 |
| `ooc-8x8` | 0 | 1 |

The processor count is zero in both standalone logs, satisfying processor #22's adoption check.
The per-file table covers all 46 processor sources and is retained with the handoff.
The separate parent warning is `crft_emit_en_w` in `hdl/milan/milan_datapath.sv:3168`.
No completed synthesis log contains a Synth 8-4445 or Synth 8-7186 diagnostic.
Each endpoint's six generated images rehash to their recorded byte count and digest.

| Successful process | rc | Log SHA-256 | Bytes |
|---|---:|---|---:|
| route synthesis | 0 | `6f7da8653eaf0844def3aaff4639e2f63a163332a354c8aaed40ba0cb54d2bb1` | 608,759 |
| route implementation | 0 | `4b3710cb81aa7e5fb62c4e2ddf8970ace89439edd65673ffb6e39e4218e2bee4` | 214,950 |
| standalone 1x1 | 0 | `c9ec21b3261684bf4678f873ca949e0fc824db40a2a6eee95399d190922bbed4` | 308,409 |
| standalone 8x8 | 0 | `c0dc92e325ae5466c70a5aa4c63f746601014bea8405672cab4c45a69864bcb7` | 313,987 |

Each run held the shared Vivado lock, with no other heavy build in this lane beside it.
Interrupted runs and the provisional checkpoint route are excluded from these receipts.
Large logs, reports and checkpoints remain outside the handoff directory, with their byte sizes and SHA-256 digests recorded there.
The D storage analysis and earlier rankings below remain historical.

## Re-baseline of 2026-10-05, processor ead80360

Combination D is parent `ca129e3805dbd45d1289325bc0c8bef06d05f6a2`, on dev `506d91dbeeba585d72d2e80d92fca799c719f8ee`.
It adopts processor `ead8036035affd53ef4b29979190f2f4f67084c0` for [#661](https://github.com/kebag-logic/milan-fpga/issues/661).
The comparison is C, the record shipped by parent `241f9184`, measured at dev `54643724` with processor `631eeb34`.
Both use the [same recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md), Vivado 2026.1 build 6511674, `xc7a100tfgg484-2`, directives and 50 MHz clock.
The 8x8 parameters come from RTL elaboration of its shipping export; neither standalone endpoint is an integrated 8x8 fit claim.
The shape still has 39 name entries at 1x1 and 107 at 8x8.
The firmware sources, census and both processor ROMs are unchanged by this adoption.

**Three endpoints, D against C**

| Endpoint | LUT C / D | FF C / D | Slice C / D | RAMB36 C / D | RAMB18 | DSP | CARRY4 C / D | WNS C / D ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 50,767 / 50,318 | 59,634 / 54,214 | 15,832 / 15,789 | 79 / 74 | 27 | 14 | 3,506 / 3,377 | +0.193 / +0.108 |
| `ooc-1x1` | 24,332 / 23,178 | 25,345 / 19,776 | - | 21 / 16 | 3 | 8 | 1,623 / 1,494 | -1.616 / -2.580 |
| `ooc-8x8` | 31,556 / 29,853 | 33,937 / 27,370 | - | 26 / 21 | 5 | 8 | 2,001 / 1,889 | -1.947 / -4.095 |

The route saves 449 LUTs, 5,420 FFs, 43 slices and five RAMB36s.
It uses 87.5 BRAM tiles and leaves 61 slices free.
All 100,970 routable nets are fully routed; the routing-error count is zero.
WNS is +0.108 ns and WHS +0.036 ns, meeting both #661's 50 MHz acceptance and the stricter +0.030 ns build floor.
Its critical path starts at `u_pp/u_notify/wr_ix_r_reg[0]_replica/C` and ends at `u_pp/u_tx_arbiter/slot_r_reg[0]/D`.
The path has 42 logic levels and 19.743 ns data delay, 71.418 percent routing.
Notification still feeds the critical path after its registry moves to RAM.
Standalone WNS is an internal synthesis estimate, without I/O constraints; it is not a route verdict.

**Processor sub-block changes**

Each cell is D minus C in LUT / FF.
Rows include descendants and must not be added to their children.
The generated baseline records every reported scope, including the smaller movements.

| Scope relative to the wrapper | Route 1x1 | Standalone 1x1 | Standalone 8x8 |
|---|---:|---:|---:|
| `wrapper` | -1,018 / -5,510 | -1,154 / -5,569 | -1,703 / -6,567 |
| `u_pp` | -1,028 / -5,509 | -1,161 / -5,567 | -1,706 / -6,567 |
| `u_pp/u_notify` | -1,043 / -2,040 | -1,121 / -2,044 | -778 / -2,046 |
| `u_pp/u_srp` | -633 / -2,425 | -695 / -2,460 | -1,531 / -3,444 |
| `u_pp/u_listener` | +67 / -56 | +119 / -56 | +77 / -42 |
| `u_pp/u_aecp` | +544 / +91 | +570 / +98 | +1,138 / +235 |
| `u_pp/u_aecp/u_d3` | +564 / +96 | +628 / +98 | +1,016 / +235 |
| `u_pp/u_aecp/u_store` | +1 / +0 | -5 / +0 | +79 / +0 |
| `u_pp/u_aecp/u_dyn` | +18 / +0 | -16 / +0 | -23 / +0 |
| `u_pp/u_nvm_port` | +83 / +33 | +86 / +33 | +64 / +33 |
| `u_nvm` | +6 / +0 | +7 / +0 | +3 / +0 |

[Processor PR #153](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/153) measured notification at -927 LUT / -2,012 FF in its route.
D measures -1,043 / -2,040 there, and its notification registry maps to 64 RAM32M with no registry data flops.
The PR's standalone totals fell by 894 / 2,042 at 1x1 and 925 / 2,175 at 8x8.
The parallel counter-stamp bank intentionally remains in flops; it is not an unfinished registry conversion.

[Processor PR #154](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/154) measured SRP at -629 LUT / -2,424 FF in its route.
D measures -633 / -2,425, and -1,531 / -3,444 at 8x8, against that PR's standalone SRP -1,392 / -3,445.
The two FIFO payloads infer separate RAM32M banks, eight primitives each.
Their pointers and output registers remain flops; the payload arrays do not.
Walk-only fields move to distributed RAM while fields read by parallel matchers remain registers.
The shared SRP evaluator is later work under #640.

[Processor PR #155](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/155) measured a whole-route change of -282 LUT / -1,093 FF and five fewer RAMB36s.
Its listener cost +123 LUT / -55 FF; D's listener is +67 / -56 at 1x1 and loses the same five RAMB36s at all three endpoints.
Synthesis infers the listener's 376-bit record as 63 RAM32M; optimization retains 52 in each measured endpoint.
The eight timer-arm rings infer eight RAM32M each, with 54 RAM32M plus one RAM32X1D retained in the route, 61 plus one at standalone 1x1, and 64 at 8x8.
Those mapped queue cells contain no data flops.
The PR explains why their savings appear across consuming engines after optimization, rather than only in processor top own logic.

The positive D3 movement is the new saved-name walker from [processor PR #150](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/150).
That PR measured whole-wrapper 1x1 growth of 683 LUT / 94 FF; D's D3 block grows by 628 / 98 standalone.
Its 8x8 D3 growth is 1,016 / 235; the PR's isolated writer measurement was 1,520 / 217.
P2's port watchdog accounts for the route's +83 LUT / +33 FF, also measured in combination B below.
These individual PR deltas use different intermediate pins and are evidence for the affected blocks, not additive predictions of the combined pin.

Outside the wrapper, D's route grows by 569 LUT / 90 FF relative to C.
The rebuilt `milan_datapath` total is 41,657 LUT / 43,006 FF, a change of -543 / -5,427.
Its part outside the wrapper therefore moves by +475 / +83; the rest of the image accounts for +94 / +7.
Dev between C and this lane also contains #653's CRF unbind fix in `KL_crf_rx.sv` and `milan_datapath.sv`.
The comparison includes that predecessor; it does not attribute all outside-wrapper movement to the processor or claim an isolated measurement of #653.
No parent RTL is changed in #661.

**Recorded and checked**

All three endpoints pass against C and recommend a re-baseline for the improved FF and RAMB36 counts.
`pp_resource_gate.py record --write` records D at all three endpoints; every tolerance, floor and ceiling is unchanged.
All three then pass `check`, and `check-baseline` passes.
Each `measured` note names the measured parent head, its dev base and the adopted processor pin.
The remaining changes in this lane record evidence and documentation only.
The original ranking and Yosys comparison below remain labelled historical; the RAM mappings above describe D.
The three area lanes have removed the large flop payloads identified by #234's criterion 2.
The 60 percent LUT target remains unmet: 50,318 LUTs are 79.37 percent, 12,278 above the target.
The owner's redesign decision under #640 still governs that separate target.

| Run | rc | Minutes | Log SHA-256 | Bytes |
|---|---:|---:|---|---:|
| `route-1x1` | 0 | 45.9 | `921faf3099cf68dea08095b05545a1acb4a747baa828c5cd900e62bdcd8bf7a3` | 830,422 |
| `ooc-1x1` | 0 | 24.4 | `696e3752054c3175c69847bb9c0fc6363fa4513196c9741051eecfdfae0a320d` | 309,573 |
| `ooc-8x8` | 0 | 20.5 | `5877f98de1b50f2336ffc49a9ed73e38e4fd2815123a654c37bdd2eb7536cb07` | 313,217 |

Each run held the Vivado lock, with no other heavy build in this lane beside it.
The interrupted 8x8 attempt is excluded; its fresh repeat is the receipt above.
Every endpoint's six image entries rehashed to the recorded byte count and SHA-256 after completion.
No completed log contains a `Synth 8-4445` or `Synth 8-7186` diagnostic.
The full reports and checkpoints stay outside the evidence packet; that packet records their sizes and SHA-256 digests.

## Re-baseline of 2026-10-03, after PR #634

After the first record, dev merged PR #634 (`bbf704ec`) and PR #644, which changes documentation only.
PR #634 changes the shipping image's inputs, so the first record no longer described dev's image.
Against it, dev's route exits 1 at the gate.
This section measures the three endpoints again and records them as the gate's baseline.
That records PR #634's growth as PR #634's, by the [re-baseline rule](../design/AREA_BUDGET.md#the-resource-gate).

Combination C is this lane's merge of dev `546437243e87eb5a78783a9e3cd5d1badcc3423e`, commit `4d81e10d`.
Its processor pin is still `631eeb34`.
This PR changes no build input, so C's image is dev's.
C used A's recipe, tools, host, directives and seed.

PR #634 reaches the endpoints through three inputs:

| Input | Change | Endpoints |
|---|---|---|
| AAF clock meter, `KL_aaf_clock_meter` | new: one instance, `g_aaf_meter.aaf_clock_meter`, because the 1x1 shape offers one AAF clock source | route |
| AEM name entries | the shape header's `AEM_NAME_ENTRIES_C`, bound as the wrapper's `DESC_NAME_ENTRIES_P` (`milan_datapath.sv:7681`): 38 to 39 at 1x1, 99 to 107 at 8x8 | all three |
| Firmware ROM, `alinx_ax7101_rom.init` | constants only, same size: the AEM image grows from 7,352 to 7,512 bytes with a new CRC, the entity model ID changes, and the NVM name count goes from 38 to 39 | route |

`DESC_NAME_ENTRIES_P` is the only wrapper parameter that moved at either shape.
No wrapper source changed, and the processor's microcode and timer ROMs are byte-identical.
The parameter reaches two blocks.
One is the AECP descriptor store, `u_pp/u_aecp/u_store`, whose name table holds eight 64-bit lanes per entry.
The other is the NVM backend, `u_nvm`, which keeps one NAME record per entry.

**Shipping route**

| Combination | LUT | FF | Slice | RAMB36 | RAMB18 | BRAM tiles | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A, dev `1269cdaf` | 50,128 | 59,006 | 15,815 | 79 | 27 | 92.5 | 14 | 3,405 | +0.063 | +0.036 |
| C, dev `54643724` | 50,767 | 59,634 | 15,832 | 79 | 27 | 92.5 | 14 | 3,506 | +0.193 | +0.024 |
| C minus A | +639 | +628 | +17 | 0 | 0 | 0 | 0 | +101 | +0.130 | -0.012 |
| C, percent of `xc7a100t` | 80.07 | 47.03 | 99.89 | 58.52 | 10.00 | 68.52 | 5.83 | - | - | - |

C routes all 106,622 routable nets fully, with 0 nets with routing errors.
It meets the [build gate](../integration/BUILDING.md#5-gates-before-a-build-is-good), and 18 slices are left.
Its critical path starts at `u_pp/u_notify/rows_r_reg[9][68]` and ends at `u_pp/u_tx_arbiter/slot_r_reg[0]`.
That is 39 logic levels and 19.545 ns, 71 percent of it routing, and it starts in the registry that lever 1 below moves.
Against the first record, C exceeds the LUT tolerance by 139 and the FF tolerance by 28.
So the gate exits 1 on it with "RESULT: MATERIAL REGRESSION".

| Scope in the routed hierarchy | LUT A / C | LUT change | FF A / C | FF change |
|---|---:|---:|---:|---:|
| Whole image | 50,128 / 50,767 | +639 | 59,006 / 59,634 | +628 |
| `milan_datapath` | 41,527 / 42,200 | +673 | 47,804 / 48,433 | +629 |
| `milan_datapath/g_aaf_meter.aaf_clock_meter`, the meter | - / 483 | +483 | - / 630 | +630 |
| `milan_datapath/pp_shadow`, the wrapper | 23,937 / 23,904 | -33 | 24,263 / 24,265 | +2 |
| The rest of `milan_datapath` | 17,590 / 17,813 | +223 | 23,541 / 23,538 | -3 |
| CPU core | 3,526 / 3,524 | -2 | 4,735 / 4,734 | -1 |
| SoC top-level logic | 4,857 / 4,847 | -10 | 6,072 / 6,072 | 0 |

The meter is the largest source.
It places 483 LUTs, 32 of them as memory, and 630 FFs, as PR #634 published.
That is 76 percent of the image's LUT growth and all of its FF growth.
The other top-level instances and the report's cross-child LUT-sharing adjustment make up the remaining -22 LUTs.

The rest of `milan_datapath` grew by 223 LUTs.
PR #634 changed the source of four of its moved instances: `csr` (`milan_csr.sv`) +58, `media_nco` +9, `media_grid_align` +1 and `g_mmcm_servo.mmcm_servo` -2.
The other moved instances' modules are unchanged.
The largest are `aaf_latency_tap_bank` +68, `talker_diag` +61, `ctl_tx_mux` +54 and `chan_map_capture` +33.
Their movement comes from the changed `milan_datapath.sv` around them or from optimization; the reports do not separate the two.

Inside the wrapper the name entry shows where it reaches: `u_nvm` +19 LUTs and `u_pp/u_aecp/u_store` +9.
Blocks it does not reach moved more: `u_pp/u_aecp/u_dyn` -83, `u_pp/u_aecp/u_d3` +25 and `u_pp/u_notify` +14.
The firmware ROM's new constants move no block RAM, and the SoC top-level logic around it moved by -10 LUTs.

**Standalone synthesis**

| Shape and combination | LUT | FF | RAMB36 | RAMB18 | BRAM tiles | DSP | CARRY4 | Internal WNS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1x1, A | 24,343 | 25,344 | 21 | 3 | 22.5 | 8 | 1,623 | -1.616 |
| 1x1, C | 24,332 | 25,345 | 21 | 3 | 22.5 | 8 | 1,623 | -1.616 |
| 1x1, C minus A | -11 | +1 | 0 | 0 | 0 | 0 | 0 | 0 |
| 8x8, A | 31,562 | 33,929 | 26 | 5 | 28.5 | 8 | 2,001 | -1.947 |
| 8x8, C | 31,556 | 33,937 | 26 | 5 | 28.5 | 8 | 2,001 | -1.947 |
| 8x8, C minus A | -6 | +8 | 0 | 0 | 0 | 0 | 0 | 0 |

The name entries are the standalone endpoints' only changed input.
At 1x1 the two blocks they reach move: `u_nvm` by -11 LUTs and +1 FF, and `u_pp/u_aecp/u_store` by +7 LUTs.
`u_pp/u_aecp/u_d3`, which the parameter does not reach, moves by -7 LUTs, and two other blocks by one LUT each.
At 8x8, eight more entries move `u_nvm` by -5 LUTs and +8 FFs, and `u_pp/u_aecp/u_store` by -3 LUTs.
Two other blocks move by one LUT each.
No block RAM, DSP or carry count moves at either shape.
Both standalone endpoints pass the gate against the first record too.

**Recorded**

`record --write` wrote all three endpoints into [`pp_resource_baseline.json`](../../syn/ooc/pp_resource_baseline.json).
Every tolerance, floor and ceiling stayed unchanged.
Each endpoint's `measured` note names dev `54643724`.
Against the new record, `check` exits 0 on all three runs and `check-baseline` passes.
The ranking, storage mapping and Yosys reconciliation below stay A's: no wrapper source changed.

| Combination | Run | rc | Minutes | Log | Log SHA-256, first 16 | Log bytes |
|---|---|---:|---:|---|---|---:|
| C | Integrated route, 1x1 | 0 | 39.2 | `baseline.log` | `57efe65ef4f02e2d` | 817,907 |
| C | RTL elaboration, 8x8 parameters | 0 | 1.1 | `elaborate.log` | `ab04ec47f060de17` | 213,657 |
| C | Standalone synthesis, 1x1 | 0 | 19.3 | `baseline.log` | `c4a5ebf768070c2e` | 247,793 |
| C | Standalone synthesis, 8x8 | 0 | 23.5 | `baseline.log` | `312bacb6db2c49b6` | 247,911 |

Each run held the host's Vivado lock and was this lane's only Vivado; another lane's Vivado shared the host during the route.
No log contains a `Synth 8-4445` diagnostic, and every recorded image rehashed to its digest after the runs.

## Combinations

The first record measured two trees with the same recipe, tools and host.

| Combination | Parent | Protocol processor | Parent patches |
|---|---|---|---|
| A | dev `1269cdafb4bb964c757baae0f0c5a932d43f540b` | `631eeb342ca1e3fa80e734077a56a943aee76ff1`, the current pin | none |
| B | the same | `ddb3119dbbce59f81bf7a536a1ad90a20546edb2` | the C8 and P2 parent-adoption patches, revision `cdf49d1a` |

B is the next processor adoption, built as a local scratch commit and never published.
Between the two pins only two processor HDL changes are functional.
`KL_pp_nvm_port` gains its device deadline, `MEM_TIMEOUT_CYC_P`.
`protocol_processor_top` binds it to `NVM_MEM_TMO_CYC_P`, equal to `CLK_HZ_P`.
Three other HDL files change only in comments.
The C8 patch changes the builder's descriptor-lint pass-through and the 8x8 configuration's lint waiver.
The P2 patch changes documentation only.
Neither patch changes a `KL_pp_shadow` parameter at either shape.

The gPTP processor is `5dce647ab5a01a6ecff9a982b22e3a4a1d946d3d` in both.
The AXIS library is `48ff7a7e2ef782cf778d47910cf85835c64b1bce` in both.

## Method

The [baseline recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) was followed for both trees.
Vivado 2026.1 build `6511674` targeted `xc7a100t-fgg484-2`.
Each tree was exported with `sw/litex/build.sh ax7101` and `ax8x8` previews.
Their `milan_soc.py` command ran without `--build`.

The integrated endpoint routes the shipping `endstation_ax7101_1x1_tdm8` image.
Synthesis uses `AreaOptimized_high` and optimization `ExploreArea`.
Placement uses `ExtraPostPlacementOpt`; physical optimization and routing use `AggressiveExplore`.
Every run used 32 threads and the default seed.
The Milan datapath clock is 50 MHz in both shapes.

The standalone endpoint synthesizes `KL_pp_shadow` out of context.
It binds every wrapper parameter the integrated elaboration reported.
It keeps the integrated source set, include order and synthesis directive.
Its clock is the build's own: `--integrated-clock` derives 20 ns from `CLK_HZ_P`.
The #231 baseline used 10 ns, so its standalone figures are not directly comparable.

The 8x8 shape needed no integrated synthesis.
An RTL elaboration of its integrated script supplied the wrapper's parameter block.
The 1x1 control below shows that block equals the full synthesis's.

| Shape | Processor inputs / outputs | Stream ports in / out | Name entries | `CLK_HZ_P` |
|---|---:|---:|---:|---:|
| 1x1 shipping | 2 / 2 | 1 / 1 | 38 | 50,000,000 |
| 8x8 | 9 / 9 | 8 / 8 | 99 | 50,000,000 |

The extra processor stream contexts belong to CRF.
The remaining wrapper parameters are equal at both shapes and in both trees.

## Shipping route

The routed `endstation_ax7101_1x1_tdm8` image, whole design, default flow:

| Combination | LUT | FF | Slice | RAMB36 | RAMB18 | BRAM tiles | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A | 50,128 | 59,006 | 15,815 | 79 | 27 | 92.5 | 14 | 3,405 | +0.063 | +0.036 |
| B | 50,753 | 59,014 | 15,827 | 79 | 27 | 92.5 | 14 | 3,423 | +0.101 | +0.036 |
| B minus A | +625 | +8 | +12 | 0 | 0 | 0 | 0 | +18 | +0.038 | 0 |
| A, percent of `xc7a100t` | 79.07 | 46.53 | 99.78 | 58.52 | 10.00 | 68.52 | 5.83 | - | - | - |

Both routes finish with zero routing errors and no failing endpoint.
The resource gate reads each run's `alinx_ax7101_route_status.rpt`, and A's reads clean.
A routes all 105,566 routable nets fully, with 0 nets with routing errors; B routes all 105,559.
The gate reads that report at every check; the baseline file does not store it.
All four signoff corners agree with the summary.
Setup is worst at the slow corners and hold at the fast corners.
Both meet the [build gate](../integration/BUILDING.md#5-gates-before-a-build-is-good): WNS at least +0.03 ns, WHS at least 0.

Both critical paths end at `u_pp/u_tx_arbiter` inside the protocol processor.
A starts at `u_pp/u_rx_validator/hdr_ctlr_eid_r_reg[28]`: 36 logic levels, 19.684 ns.
B starts at `u_pp/u_notify/rows_r_reg[5][69]`: 37 logic levels, 19.507 ns.
Routing is about 74 percent of each path's delay.

The routed hierarchy splits the image as follows.
Its names are rebuilt after cross-boundary optimization.
They describe placement, not source ownership.

| Scope in the routed hierarchy | LUT A / B | FF A / B | RAMB36 / RAMB18 | DSP |
|---|---:|---:|---:|---:|
| Whole image | 50,128 / 50,753 | 59,006 / 59,014 | 79 / 27 | 14 |
| `milan_datapath`, the non-CPU stack | 41,527 / 42,175 | 47,804 / 47,815 | 30 / 12 | 14 |
| `milan_datapath/pp_shadow` | 23,937 / 24,196 | 24,263 / 24,274 | 21 / 3 | 8 |
| CPU core | 3,526 / 3,509 | 4,735 / 4,736 | 2 / 5 | 0 |
| SoC top-level logic | 4,857 / 4,854 | 6,072 / 6,068 | 47 / 10 | 0 |

B adds 259 LUTs under the wrapper's name and 389 elsewhere in the datapath.
No datapath RTL changed between A and B.
Integrated synthesis already moved the whole image by 402 LUTs, from 52,807 to 53,209.
So most of the routed growth is optimization moving in response to the change.

## Standalone synthesis

`KL_pp_shadow` out of context at the build's 20 ns clock:

| Shape and combination | LUT | FF | RAMB36 | RAMB18 | BRAM tiles | DSP | CARRY4 | Internal WNS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1x1, A | 24,343 | 25,344 | 21 | 3 | 22.5 | 8 | 1,623 | -1.616 |
| 1x1, B | 24,505 | 25,470 | 21 | 3 | 22.5 | 8 | 1,638 | -0.496 |
| 1x1, B minus A | +162 | +126 | 0 | 0 | 0 | 0 | +15 | - |
| 8x8, A | 31,562 | 33,929 | 26 | 5 | 28.5 | 8 | 2,001 | -1.947 |
| 8x8, B | 31,390 | 33,844 | 26 | 5 | 28.5 | 8 | 2,016 | -1.221 |
| 8x8, B minus A | -172 | -85 | 0 | 0 | 0 | 0 | +15 | - |

Standalone WNS is a synthesis estimate with no I/O constraints.
It is not a closure verdict: the integrated route meets timing at the same clock.

A control run repeats A's 1x1 standalone synthesis at #231's 10 ns clock.
It measures 24,370 LUTs, 25,345 FFs, 21 RAMB36, 3 RAMB18, 8 DSPs and 1,623 CARRY4.
That is within 27 LUTs and one FF of the 20 ns run, with equal block RAM, DSP and carry counts.
So the clock does not explain the step from #231's 1x1 figures.
The wrapper has grown since #231's revision, processor pin `990f9652`: 2,020 LUTs, 812 FFs and 3 DSPs.
The three DSPs are in the parent's NVM backend, `u_nvm`.

In the 1x1 standalone synthesis, B grows `u_nvm_port` by 83 LUTs and 33 FFs.
That block's deadline is the only functional processor change.
The rest of the wrapper moved by a net +79 LUTs and +93 FFs.
That partition is the own logic of every instance the gate record lists outside `u_nvm_port`, 51 terms.
The record lists the wrapper and three levels below it; each term is one listed instance without its listed children.
Its absolute movements sum to 391 LUTs and 121 FFs.
The processor top's own logic, `u_pp` outside its sub-blocks, is one term: -23 LUTs and +107 FFs.
Those 107 FFs are its timer-arm queues `armq_r`, 1,260 flops in B against A's 1,153.
At 8x8 the same change measures 172 LUTs and 85 FFs smaller than A.
The adopted block still grows there, by 66 LUTs and 33 FFs.
These figures set the gate's tolerances in the budget.

## Processor sub-blocks

The standalone hierarchy attributes resources inside the wrapper.
Instance names are relative to `KL_pp_shadow`; RAMB and DSP counts are exact.
CARRY4 counts come from the primitive census under each instance.

**1x1 shipping shape, A / B**

| Sub-block | Instances | LUT A / B | FF A / B | RAMB36 A / B | RAMB18 A / B | DSP A / B | CARRY4 A / B |
|---|---|---:|---:|---:|---:|---:|---:|
| SRP | `u_pp/u_srp` | 4,573 / 4,555 | 6,439 / 6,438 | 0 / 0 | 1 / 1 | 2 / 2 | 247 / 247 |
| ADP | `u_pp/u_adp` | 628 / 629 | 479 / 479 | 0 / 0 | 0 / 0 | 1 / 1 | 44 / 44 |
| ACMP talker | `u_pp/u_talker` | 894 / 881 | 551 / 551 | 0 / 0 | 0 / 0 | 0 / 0 | 18 / 18 |
| ACMP listener | `u_pp/u_listener`, `u_pp/u_lsn_admit` | 1,441 / 1,516 | 1,111 / 1,100 | 5 / 5 | 0 / 0 | 0 / 0 | 31 / 34 |
| AECP engine, total | `u_pp/u_aecp` | 5,598 / 5,604 | 3,500 / 3,500 | 6 / 6 | 0 / 0 | 1 / 1 | 355 / 354 |
| AECP microcontroller | `u_pp/u_aecp/u_ucpu` | 1,608 / 1,609 | 495 / 495 | 3 / 3 | 0 / 0 | 0 / 0 | 68 / 68 |
| AECP saved-state writer (NVM manager) | `u_pp/u_aecp/u_d3` | 1,073 / 1,076 | 485 / 485 | 0 / 0 | 0 / 0 | 0 / 0 | 88 / 88 |
| Notification | `u_pp/u_notify` | 3,175 / 3,193 | 3,299 / 3,299 | 0 / 0 | 0 / 0 | 0 / 0 | 182 / 179 |
| NVM port | `u_pp/u_nvm_port` | 453 / 536 | 127 / 160 | 0 / 0 | 0 / 0 | 0 / 0 | 58 / 73 |
| NVM manager arbiter | `u_pp/u_nvm_arb` | 13 / 7 | 4 / 4 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| ACMP binding store (NVM manager) | `u_pp/u_nvm_shadow` | 815 / 812 | 1,118 / 1,118 | 0 / 0 | 0 / 0 | 0 / 0 | 51 / 51 |
| NVM backend (wrapper) | `u_nvm` | 603 / 610 | 475 / 475 | 0 / 0 | 0 / 0 | 4 / 4 | 47 / 47 |
| Packet storage: RX pools | `u_pp/g_rx_pool[*].u_rx_slots` | 252 / 256 | 206 / 206 | 5 / 5 | 0 / 0 | 0 / 0 | 19 / 19 |
| Packet storage: TX slots | `u_pp/u_tx_slots` | 347 / 349 | 138 / 138 | 1 / 1 | 0 / 0 | 0 / 0 | 5 / 5 |
| Packet storage: trace ring | `u_pp/u_trace` | 37 / 40 | 18 / 18 | 1 / 1 | 0 / 0 | 0 / 0 | 4 / 4 |
| Packet storage: control frame FIFO (wrapper) | `ctl_fifo` | 79 / 79 | 33 / 33 | 1 / 1 | 1 / 1 | 0 / 0 | 3 / 3 |
| Wrapper total | `wrapper` | 24,343 / 24,505 | 25,344 / 25,470 | 21 / 21 | 3 / 3 | 8 / 8 | 1,623 / 1,638 |

**8x8 shape, A / B**

| Sub-block | Instances | LUT A / B | FF A / B | RAMB36 A / B | RAMB18 A / B | DSP A / B | CARRY4 A / B |
|---|---|---:|---:|---:|---:|---:|---:|
| SRP | `u_pp/u_srp` | 8,702 / 8,652 | 11,191 / 11,191 | 0 / 0 | 1 / 1 | 2 / 2 | 463 / 462 |
| ADP | `u_pp/u_adp` | 809 / 769 | 465 / 465 | 1 / 1 | 0 / 0 | 1 / 1 | 86 / 86 |
| ACMP talker | `u_pp/u_talker` | 1,564 / 1,512 | 569 / 569 | 1 / 1 | 1 / 1 | 0 / 0 | 19 / 19 |
| ACMP listener | `u_pp/u_listener`, `u_pp/u_lsn_admit` | 1,616 / 1,534 | 1,125 / 1,133 | 5 / 5 | 0 / 0 | 0 / 0 | 30 / 30 |
| AECP engine, total | `u_pp/u_aecp` | 6,141 / 6,156 | 4,684 / 4,684 | 7 / 7 | 0 / 0 | 1 / 1 | 358 / 358 |
| AECP microcontroller | `u_pp/u_aecp/u_ucpu` | 1,608 / 1,614 | 495 / 495 | 3 / 3 | 0 / 0 | 0 / 0 | 68 / 68 |
| AECP saved-state writer (NVM manager) | `u_pp/u_aecp/u_d3` | 1,282 / 1,397 | 530 / 530 | 0 / 0 | 0 / 0 | 0 / 0 | 88 / 88 |
| Notification | `u_pp/u_notify` | 2,921 / 2,886 | 3,799 / 3,799 | 0 / 0 | 0 / 0 | 0 / 0 | 67 / 67 |
| NVM port | `u_pp/u_nvm_port` | 455 / 521 | 127 / 160 | 0 / 0 | 0 / 0 | 0 / 0 | 57 / 72 |
| NVM manager arbiter | `u_pp/u_nvm_arb` | 20 / 23 | 4 / 4 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| ACMP binding store (NVM manager) | `u_pp/u_nvm_shadow` | 790 / 788 | 1,013 / 1,014 | 2 / 2 | 1 / 1 | 0 / 0 | 51 / 51 |
| NVM backend (wrapper) | `u_nvm` | 1,118 / 1,121 | 1,026 / 1,026 | 0 / 0 | 0 / 0 | 4 / 4 | 57 / 57 |
| Packet storage: RX pools | `u_pp/g_rx_pool[*].u_rx_slots` | 254 / 253 | 206 / 206 | 5 / 5 | 0 / 0 | 0 / 0 | 19 / 19 |
| Packet storage: TX slots | `u_pp/u_tx_slots` | 364 / 221 | 138 / 138 | 1 / 1 | 0 / 0 | 0 / 0 | 5 / 5 |
| Packet storage: trace ring | `u_pp/u_trace` | 28 / 28 | 18 / 18 | 1 / 1 | 0 / 0 | 0 / 0 | 4 / 4 |
| Packet storage: control frame FIFO (wrapper) | `ctl_fifo` | 79 / 79 | 33 / 33 | 1 / 1 | 1 / 1 | 0 / 0 | 3 / 3 |
| Wrapper total | `wrapper` | 31,562 / 31,390 | 33,929 / 33,844 | 26 / 26 | 5 / 5 | 8 / 8 | 2,001 / 2,016 |

`u_pp/u_aecp/u_d3` is the AECP saved-state writer, which manages its NVM records.
`u_pp/u_nvm_shadow` is the ACMP binding store, the other NVM manager.
`u_pp/u_nvm_arb` arbitrates both onto the one NVM port.
The fourth receive pool, `g_rx_pool[3]`, is absent from both hierarchies.

From 1x1 to 8x8 the processor gains seven stream contexts in each direction.
Dividing each block's growth by seven gives its cost per added context:

| Instance | LUT 1x1 | LUT 8x8 | LUT per context | FF 1x1 | FF 8x8 | FF per context |
|---|---:|---:|---:|---:|---:|---:|
| `u_pp/u_srp/u_talker`, the SRP talker FSM | 662 | 2,147 | 212 | 714 | 2,260 | 221 |
| `u_pp/u_srp/u_listener`, the SRP listener FSM | 420 | 2,012 | 227 | 667 | 2,615 | 278 |
| `u_pp/u_srp/u_admission` | 337 | 847 | 73 | 271 | 977 | 101 |
| `u_pp/u_srp`, total | 4,573 | 8,702 | 590 | 6,439 | 11,191 | 679 |
| `wrapper`, total | 24,343 | 31,562 | 1,031 | 25,344 | 33,929 | 1,226 |

The talker FSM grows with the sources and the listener FSM with the sinks.
The wrapper row also carries seven more stream ports and 61 more name entries.
SRP takes 57 percent of the wrapper's LUT growth and 55 percent of its FF growth.
The SRP encoder does not grow with the stream count; the decoder grows by 267 LUTs and no FFs.

## Storage mapping

Vivado's final mapping reports and the primitive census give each array's actual primitive.
Flip-flop counts are census cells under each array's register name, 1x1 shape, A.
Read-cone LUTs are the combinational cells after the array inside its own module.
A cone can include logic shared with other inputs, so it bounds the saving from above.

**Arrays held in flip-flops**

| Array | Source | 1x1 shape | Intended | Actual | FF | Read-side logic |
|---|---|---|---|---|---:|---|
| Notification controller registry, `rows_r` | `KL_aecp_notify.sv:329` | 16 x 128 bits | distributed RAM, by attribute | flip-flops | 2,048 | 2,292 LUTs in the cone |
| SRP timer-arm FIFOs, `tf_ram_r` | `KL_srp_top.sv:947` | 2 x 32 x 47 bits | a FIFO memory | flip-flops | 2,304 | 648 LUTs and 288 MUXF7 |
| Processor timer-arm queues, `armq_r` | `protocol_processor_top.sv:2921` | 8 x 4 x 47 bits | a packed shift queue | flip-flops | 1,153 | 1,178 LUTs on the write side |
| Counter throttle timestamps, `ctr_last_r` | `KL_aecp_notify.sv:392` | 6 x 32 bits; 20 at 8x8 | reset with the block | flip-flops | 192 | 48 CARRY4 compares |

For the registry Vivado reports `Synth 8-7186`: the attribute is ignored.
"`rows_r` is not inferred as ram due to incorrect usage".
It is read at three sites: `:337`, `:551-552` and a 16-way identity compare at `:541-544`.
The SRP FIFOs are one two-dimensional array written for both FIFOs in one process (`:959-968`).
The throttle stamps are reset with the block (`:934`) and compared in parallel (`:1034-1037`).
The timer-arm queues need one LUT per flop to shift.
Constant fields leave fewer flops than the declared bits in both queue structures.

**Arrays in distributed or block RAM**

| Array | Source | 1x1 shape | Actual |
|---|---|---|---|
| Notification command queue, `cmdq_*` | `KL_aecp_notify.sv:371-376` | 16 x 132 bits | 24 RAM32M |
| Descriptor index, `idx_r` | `KL_aecp_desc_store.sv:279` | 32 x 128 bits | 22 RAM32M |
| Descriptor lines and names, `line_r`, `name_r` | `KL_aecp_desc_store.sv:291`, `:303` | 72 x 64 and 304 x 64 bits | block RAM |
| AECP map staging, `amap_stage_r` | `KL_aecp_engine.sv:1188` | 256 x 64 bits | block RAM |
| Microcontroller microcode, `rom_r` | `KL_aecp_ucpu.sv:149` | 2,048 x 48 bits | 3 RAMB36 |
| Microcontroller register file, `rf_r` | `KL_aecp_ucpu.sv:159` | 16 x 64 bits | 33 RAM32M |
| ACMP listener records, `rec_ram_r` | `KL_pp_acmp_listener.sv:385` | 2 x 376 bits | 5 RAMB36 |
| Receive pools, `mem_r` | `KL_pp_rx_slots.sv:193` | 5 x 2,048 bytes | 5 RAMB36 |
| Transmit slots, `mem_r` | `KL_pp_tx_slots.sv:263` | 3,072 bytes | 1 RAMB36 |
| Trace ring, `mem_r` | `KL_pp_trace_ring.sv:86` | 256 x 128 bits | 1 RAMB36 |
| Timer slots, `slot_ram_r` | `KL_pp_timer_service.sv:108` | 61 x 40 bits | 1 RAMB36 |
| Wrapper control-frame FIFO | `axis_fifo`, in `ctl_fifo` | 512 x 73 bits | 1 RAMB36, 1 RAMB18 |

The table lists the arrays the #232 inventory names and the packet stores.
The remaining block RAMs are the MRP strip buffer, the SRP decoder's RAM and the validator's MRP memory.
The listener records use five RAMB36 for 752 bits at 1x1.
The width, 376 bits, sets the count, not the depth.

The AECP response buffer is no longer on chip.
`KL_aecp_resp_buf.sv` writes it to the integrator's main memory at `RESP_BASE_P`.
Its 5,079-flop spill in #229's history therefore cannot recur.
`u_pp/u_aecp/u_resp` now holds 260 FFs.

Issue #234's second acceptance criterion is not met at A.
Two buffers still spill into about 2,000 FFs each: the registry and the SRP FIFOs.
The registry's own attribute shows that spill is unintended.

## Yosys reconciliation

The recipe's Yosys comparison maps the same numeric parameters with `synth_xilinx -family xc7 -flatten`.
Yosys 0.66 and sv2v v0.0.13 ran it; Yosys reports no timing and proves no fit.

| Shape and combination | Logic LUT | LUT RAM equivalents | LUT total | FF | RAMB36 | RAMB18 | DSP | CARRY4 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1x1, A | 44,582 | 5,996 | 50,578 | 23,831 | 15 | 4 | 10 | 2,067 |
| 1x1, B | 44,685 | 5,996 | 50,681 | 23,876 | 15 | 4 | 10 | 2,083 |
| 8x8, A | 87,066 | 6,160 | 93,226 | 33,453 | 16 | 4 | 10 | 8,134 |
| 8x8, B | 86,903 | 6,160 | 93,063 | 33,498 | 16 | 4 | 10 | 8,150 |

The Yosys LUT total minus Vivado's LUT count splits into three measured parts at A:

| Contribution | 1x1 | 8x8 |
|---|---:|---:|
| Yosys logic LUTs minus Vivado's raw `LUT1` to `LUT6` cells | 17,328 | 51,733 |
| Vivado's LUT-combining adjustment, raw cells minus logic LUTs | 4,153 | 4,809 |
| Yosys LUT RAM equivalents minus Vivado's LUTs as memory | 4,754 | 5,122 |
| Total, equal to the gap | 26,235 | 61,664 |

Vivado's raw cell census is 27,254 at 1x1 and 35,333 at 8x8.
Its combined logic LUTs are 23,101 and 30,524.

The memory part follows the mapping reports.
Yosys maps the controller registry, the listener records and the timer slots to LUT RAM.
Vivado keeps the registry in flops and puts the other two in block RAM.
Both tools keep the SRP timer-arm FIFOs in flops, so that spill is the RTL's shape, not one vendor's.
That is why Yosys reports fewer flops and fewer block RAMs.

The recipe's hierarchy-preserving mapping locates the raw-logic part at A.
It maps the same converted source without `-flatten` and partitions both netlists by source scope:

| Raw logic contribution | Yosys 1x1 | Vivado 1x1 | Difference 1x1 | Yosys 8x8 | Vivado 8x8 | Difference 8x8 |
|---|---:|---:|---:|---:|---:|---:|
| `u_pp/u_srp` | 14,743 | 5,265 | 9,478 | 29,732 | 9,814 | 19,918 |
| `u_pp/u_talker`, the ACMP talker | 1,243 | 1,041 | 202 | 21,457 | 1,837 | 19,620 |
| `u_pp` own logic | 7,280 | 487 | 6,793 | 12,128 | 515 | 11,613 |
| `u_pp/u_notify` | 5,780 | 3,367 | 2,413 | 6,387 | 3,085 | 3,302 |
| Remaining scopes | 21,152 | 17,094 | 4,058 | 24,188 | 20,082 | 4,106 |
| Hierarchical total | 50,198 | 27,254 | 22,944 | 93,892 | 35,333 | 58,559 |
| Flattening residual | -5,616 | 0 | -5,616 | -6,826 | 0 | -6,826 |
| Flattened total | 44,582 | 27,254 | 17,328 | 87,066 | 35,333 | 51,733 |

SRP dominates at both shapes, as in #231.
At 8x8 the ACMP talker joins it: Yosys maps it to nearly twelve times Vivado's raw cells.
That one scope accounts for about half of Yosys's logic growth from 1x1 to 8x8.
Vivado's talker grows only from 1,041 to 1,837 raw cells.
So it is a portability finding, not a Vivado area lever.

Yosys LUT totals move with B in the same direction as Vivado's standalone figures: +103 at 1x1, -163 at 8x8.
Its flop count rises by 45 at both shapes.
Its LUT counts remain a portability alarm, never an implementation estimate.

## Reduction ranking

The ranking is for the 1x1 shipping shape, measured at A.
Costs are measured; savings are estimates until a matched before-and-after run measures them.
Each estimate keeps the array's contents and protocol behaviour, and changes only its storage or evaluation.
Every lever changes processor RTL, so each belongs to its own processor lane.

| Rank | Lever | Issue | Where | Measured cost, 1x1 | Estimated saving, 1x1 | Estimate basis |
|---:|---|---|---|---|---|---|
| 1 | Hold the controller registry in distributed RAM and walk it for the command-hit check | #232 | `KL_aecp_notify.sv:329`, `:541-544`, `:551-552` | 2,048 FF; 2,292 LUTs in the read cone | about 2,000 FF and 1,500 LUT | one 16-deep RAM of 22 RAM32M and one 112-bit comparator replace 16 parallel comparators and two 16-way read multiplexers |
| 2 | Infer the two SRP timer-arm FIFOs as distributed RAM | #230 (joins its scope) | `KL_srp_top.sv:947`, `:959-973` | 2,304 FF; 648 LUT and 288 MUXF7 read multiplexer | about 2,300 FF, 580 LUT and 288 MUXF7 | two 32-deep distributed RAMs of 8 RAM32M each, 64 LUTs, behind the existing 72-flop read registers |
| 3 | Replace the eight processor timer-arm shift queues with RAM-backed FIFOs | #639 | `protocol_processor_top.sv:2921` | 1,153 FF; 1,178 LUT on the write side | about 1,100 FF and 1,000 LUT | eight 4-deep distributed RAM FIFOs, about 260 LUTs, keep the depth and the drain order |
| 4 | Share the SRP per-stream FSM evaluation across stream contexts | #230 | `KL_srp_talker_fsm.sv:351-392`, loops `:401-816`; `KL_srp_listener_fsm.sv:348-388`, loops `:403-850` | talker FSM 662 LUT, 714 FF; listener FSM 420 LUT, 667 FF | about 440 LUT | one evaluator per FSM instead of two saves one context's marginal cost, 212 and 227 LUTs; the per-stream context flops stay, since a 2-deep RAM would cost about as many LUTs; at 8x8 about 3,100 LUTs, and context RAM pays |
| 5 | Serialize the counter throttle check and store its timestamps in RAM | #232 | `KL_aecp_notify.sv:392`, `:934`, `:1034-1037` | 192 FF, 48 CARRY4 | about 190 FF, 50 LUT and 48 CARRY4 | 6 stamps at 1x1; 640 FFs at 8x8 |
| 6 | Hold the two listener records in distributed RAM or flops | #639 | `KL_pp_acmp_listener.sv:385` | 5 RAMB36 for 752 bits | 5 block RAM tiles, for about 250 more LUTs | 63 RAM32M for the 376-bit record |

Levers 1 to 5 together remove an estimated 5,600 FFs and 3,600 LUTs from the 1x1 wrapper.
Lever 6 trades LUTs for block RAM and only matters if block RAM becomes short.
Lever 1 also removes the source of B's and C's critical paths.

Slices, not LUTs, stop placement: 35 were left at A and 23 at B, and 18 are left at C, after PR #634.
Removing that many flops and LUTs should free several hundred slices or more.
Only a route of the changed image can measure it, so no slice saving is claimed.

Even levers 1 to 5 leave C's image near 47,200 LUTs, about 74 percent of the device.
That is still about 9,100 LUTs above NFR-RES-01's 60 percent; at A it was 46,500 and 8,500.
The owner's decision on that gap is in the [budget](../design/AREA_BUDGET.md#allocation-to-the-protocol-processor): a redesign, #640.

#233 is the 1x1 specialization.
Its phase-1 audit found every stream-shaped wrapper and processor parameter already derived for 1x1.
Its remaining candidates are small: a 5-bit VLAN reference count that 3 bits would serve, and FIFO and queue depths.
Levers 2 and 3 move those FIFOs and queues into RAM, where depth costs almost nothing.
The 15-entry descriptor index sits in a 32-deep RAM32M either way.
So #233 is not needed for placement headroom, and it cannot close the NFR-RES-01 gap.

## Run receipts

Every run below returned rc 0 and was started without a pipeline.
Minutes include time shared with another run on the same host.
No measured log contains a `Synth 8-4445` diagnostic.
The single match in each is the echoed command that promotes it to an error.
Every recorded memory image still hashed to its recorded digest after the runs.

| Combination | Run | rc | Minutes | Log | Log SHA-256, first 16 | Log bytes |
|---|---|---:|---:|---|---|---:|
| A | Integrated route, 1x1 | 0 | 55.7 | `baseline.log` | `395cded8cb594609` | 771,306 |
| B | Integrated route, 1x1 | 0 | 50.0 | `baseline.log` | `22827544082d3165` | 773,586 |
| A | Standalone synthesis, 1x1 | 0 | 24.1 | `baseline.log` | `a0e4b8840d222fff` | 247,587 |
| B | Standalone synthesis, 1x1 | 0 | 14.8 | `baseline.log` | `b56d184831a5332e` | 243,973 |
| A | RTL elaboration, 8x8 parameters | 0 | 1.4 | `elaborate.log` | `811fb62b09f3e05e` | 213,350 |
| B | RTL elaboration, 8x8 parameters | 0 | 1.4 | `elaborate.log` | `d34b71c4d92ea891` | 213,416 |
| A | RTL elaboration, 1x1 control | 0 | 1.0 | `elaborate.log` | `c48fd7ef6f0aecf4` | 216,663 |
| A | Standalone synthesis, 8x8 | 0 | 26.6 | `baseline.log` | `fc79d75051306915` | 247,514 |
| B | Standalone synthesis, 8x8 | 0 | 22.3 | `baseline.log` | `fdd2ed5b027fc2dc` | 246,365 |
| A | Storage cone probe, 1x1 | 0 | 0.4 | `probe.log` | `982c90f8b6c93edd` | 6,411 |
| A | Yosys flattened, 1x1 | 0 | 2.6 | `ooc.sh.log` | `f2d242b6c25cebf6` | 299 |
| B | Yosys flattened, 1x1 | 0 | 2.9 | `ooc.sh.log` | `49856a4424805472` | 299 |
| A | Yosys flattened, 8x8 | 0 | 4.6 | `ooc.sh.log` | `da030111144b9bcf` | 299 |
| B | Yosys flattened, 8x8 | 0 | 4.6 | `ooc.sh.log` | `fd4429350b7b5c07` | 299 |
| A | Yosys hierarchical, 1x1 | 0 | 1.7 | `hierarchical.log` | `653c9c0f496408e2` | 10,322,436 |
| A | Yosys hierarchical, 8x8 | 0 | 2.9 | `hierarchical.log` | `613178858673d3c9` | 15,287,495 |
| A | Standalone synthesis, 1x1 at 10 ns (#231 clock control) | 0 | 18.2 | `baseline.log` | `389bfa697ea02e95` | 247,605 |

B's first route launch was stopped during synthesis, before any report, to stay within the host's memory budget.
It was rerun alone; only the rerun is listed.
B's Yosys run first refused, rc 2, because `syn/yosys/rom_digests.tsv` has no rows for `ddb3119d`.
Recording them in B's scratch tree, with `ooc.sh --record-rom-digests`, gave the same digests as `631eeb34`.
The next adoption must add those two rows, or `ooc.sh` refuses at its pin.

Reports, checkpoints and full digests stay outside the repository, with the measurement directories.
