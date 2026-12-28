# Area budget

The AX7101 release fit is decided by the placed Vivado utilization report and
post-route timing, never by an elaboration estimate. Yosys out-of-context
figures are useful for comparing isolated fabric blocks; the builder's model is
useful for refusing obviously oversized configurations. Neither is a placement
result.

The [protocol processor baseline](../findings/PP_SHADOW_BASELINE.md) records issue [#231](https://github.com/kebag-logic/milan-fpga/issues/231).
It also records issue [#587](https://github.com/kebag-logic/milan-fpga/issues/587)'s 50 MHz 8x8 rerun.
It separates standalone synthesis from integrated implementation.
Its [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) binds both product geometries.
The [issue #234 baseline](../findings/234_PP_SHADOW_AREA_BASELINE.md) records the shipping image at [#883](https://github.com/kebag-logic/milan-fpga/issues/883)'s lane commit `a89802c8` on dev `46c971fa`, with processor `801ef228`: the image with all four lab fixes, the control-frame drop count, and processor #216's MRP Applicant and LeaveAll and #217's ENTITY available_index.
Its figures back the protocol processor budget and resource gate below.

The current command and media-clock claims are checked against the
[Milan feature status ledger](../reference/MILAN_FEATURE_STATUS.md):

<!-- milan-feature-status:start -->
| Feature ID | Status | Canonical value |
|---|---|---|
| `aem.served-command-set` | `implemented` | - |
| `crf.media-clock-consumption` | `implemented` | - |
<!-- milan-feature-status:end -->

## Contents

- **[Rules for optional blocks](#rules-for-optional-blocks)** -- The default-present, elaboration-time, safe-tie, and evidence rules every prune must follow.
- **[Tier 1 - implemented optional fabric blocks](#tier-1---implemented-optional-fabric-blocks)** -- The RTL parameter, SoC flag, configuration key, and permitted absence condition for each implemented prune.
- **[Isolated synthesis estimates](#isolated-synthesis-estimates)** -- Comparable Yosys resource estimates for the optional fabric blocks at the measured shape.
- **[Release accounting](#release-accounting)** -- The placed utilization, timing, identity, and repeated evidence required for a release candidate.
- **[Protocol processor budget and resource gate](#protocol-processor-budget-and-resource-gate)** -- The recorded baseline, Mark II estimates, unchanged policy and D7 re-record rule.

## Rules for optional blocks

1. Every optional block defaults to present.
2. Pruning is an elaboration-time decision, not a runtime disable bit.
3. The absent arm ties every exposed result to an inert value.
4. A prune names the physical/compliance evidence that must be repeated.
5. The builder refuses a configuration whose declared function needs a pruned
   block.

## Tier 1 - implemented optional fabric blocks

| block | `milan_datapath` | SoC flag | `board.features` | absent only when |
|---|---|---|---|---|
| media-clock servo | `MCSERVO_P` | `--no-media-clock-servo` | `media_clock_servo` | every media clock is internal |
| latency taps | `LTAP_P` | `--no-latency-taps` | `latency_taps` | stage instrumentation is not required |
| MAAP engine | `MAAP_P` | `--no-maap` | `maap` | never in supported configurations; every declared talker requires MAAP |
| I2S playback | `I2SPB_P` | `--no-i2s-playback` | `i2s_playback` | the board has no I2S DAC |
| RX address filter | `RXFILT_P` | `--no-rx-mac-filter` | `rx_mac_filter` | the fabric integration intentionally accepts the unfiltered control/media observation |
| PCM low-pass | `LPF_P` | `--no-render-lpf` | `render_lpf` | the physical render chain does not require the filter |
| datapath probe groups | `DPROBES_P` | `--no-datapath-probes` | `datapath_probes` | release diagnostics may be omitted and the reserved CSR range may read zero |

The builder tests require this table to agree with its option map and with the
real RTL generate arms.

## Isolated synthesis estimates

Measured with [`syn/yosys/ooc.sh`](../../syn/yosys/ooc.sh) at the 8-stream, 16-slot fabric shape. These
are comparison numbers, not guaranteed savings after placement.

> **Entity-shape provenance.** The stream and slot parameters above do not
> identify the generated entity shape bound through
> `` `include "gen/adp_shape_defaults.svh" ``. At the time of this measurement,
> [`ooc.sh`](../../syn/yosys/ooc.sh) named no `configs/generated/**` include directory, so the record
> does not establish which generated shape supplied the ACMP context counts.
> Treat these figures as **parameter-pinned and entity-shape-unknown** until
> they are repeated with a named configuration.

| block | LUT | FF | DSP | BRAM36 |
|---|---:|---:|---:|---:|
| media-clock servo | 814 | 789 | 1 | 0 |
| latency taps | 948 | 614 | 0 | 0 |
| MAAP engine | 634 | 269 | 0 | 0 |
| I2S playback | 454 | 631 | 0 | 1 |
| RX address filter | 801 | 1,691 | 0 | 0 |
| PCM low-pass | 864 | 756 | 1 | 0 |
| **total** | **4,515** | **4,750** | **2** | **1** |

The datapath-probe row was added after this measurement and is intentionally
not folded into the total.

## Release accounting

For every candidate, retain:

- the exact configuration and generated source manifest;
- placed Slice LUT, Slice, flip-flop, BRAM, and DSP rows;
- post-route WNS/TNS and the selected placement directive;
- a hierarchical comparison against the immediately preceding candidate;
- the optional-block presence table emitted by the builder.

A block removed for area changes the candidate's capabilities and may
invalidate media, timing, observability, or compliance evidence. Repeat the
named campaign before quoting the resulting image as release-ready.

## Protocol processor budget and resource gate

Issue [#234](https://github.com/kebag-logic/milan-fpga/issues/234) first measured the shipping 1x1 image at dev `1269cdaf`, processor pin `631eeb34`.
Later records cover PR [#634](https://github.com/kebag-logic/milan-fpga/issues/634) and [#661](https://github.com/kebag-logic/milan-fpga/issues/661)'s adoption of processor `ead80360`.
[Combination F](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-07-processor-2ad2f845) was measured for [#682](https://github.com/kebag-logic/milan-fpga/issues/682) at parent `4d253880` after merging dev `79b086d4`, processor `2ad2f845`.
It explicitly limits synthesis to one worker; the flow identity records this memory setting.
The [issue #234 baseline](../findings/234_PP_SHADOW_AREA_BASELINE.md) holds those measurements, differences and receipts.
Issue [#686](https://github.com/kebag-logic/milan-fpga/issues/686) re-recorded all three endpoints on 2026-10-08 at `e519e31f`, its merge of dev `291710b1`, after `KL_maap`'s Annex B change.
Issue [#645](https://github.com/kebag-logic/milan-fpga/issues/645) then re-recorded all three endpoints on merge result `a5ca6e51`, including dev `6aa25dec`, the GMII capture change and the listener settle recentre.
Its [receipts and differences](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-08-issues-645-and-647) retain the preceding [#686](https://github.com/kebag-logic/milan-fpga/issues/686) record.
Issue [#696](https://github.com/kebag-logic/milan-fpga/issues/696) then re-recorded all three endpoints on merge result `0df48637`, its merge of dev `8b61b709`, after `KL_maap`'s remaining Annex B corrections.
Its [receipts and differences](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-10-issue-696) retain the preceding [#645](https://github.com/kebag-logic/milan-fpga/issues/645) record.
After merging dev `e8454e27`, [#696](https://github.com/kebag-logic/milan-fpga/issues/696) re-recorded them at lane head `bee1b0d7` for `KL_maap`'s first-draw change.
Its [receipts and differences](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-10-issue-696-first-draw) retain the preceding record.
Issue [#708](https://github.com/kebag-logic/milan-fpga/issues/708) then re-recorded all three endpoints at lane head `435af429`, its merge of dev `734eb780`, adopting processor `2cbed0a9`.
Its [receipts and differences](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-16-processor-2cbed0a9) retain the preceding record.
Issue [#771](https://github.com/kebag-logic/milan-fpga/issues/771) then re-recorded all three endpoints at lane head `8de4b80b`, dev `d77a8afd` with processor `93fb0b2d` and FPGA-gPTP `55680bff`.
Its growth exceeded the LUT tolerances at every endpoint and the 8x8 FF tolerance; it is recorded under an [owner exception](https://github.com/kebag-logic/milan-fpga/issues/771#issuecomment-6333175429), and Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) addresses it.
Its [receipts and differences](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-22-processor-93fb0b2d-and-fpga-gptp-55680bff) retain the preceding record.
Issue [#632](https://github.com/kebag-logic/milan-fpga/issues/632) then re-recorded all three endpoints at lane head `5282b8b6`, its merge of dev `e5b480a3`, for the media clock phase alignment of [#632](https://github.com/kebag-logic/milan-fpga/issues/632) and [#764](https://github.com/kebag-logic/milan-fpga/issues/764).
Its route growth exceeded the slice and RAMB18 tolerances; it is recorded under the owner's [block-RAM exception](https://github.com/kebag-logic/milan-fpga/issues/632#issuecomment-6309313685) and its [extension to the LUT, FF and slice growth](https://github.com/kebag-logic/milan-fpga/pull/770#issuecomment-6357449062), and Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) recovers the area.
Its [receipts and differences](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-23-issues-632-and-764) retain the preceding record.
Issue [#799](https://github.com/kebag-logic/milan-fpga/issues/799) then re-recorded all three endpoints at lane head `8b76de69` on dev `97aab1d0`, adopting processor `f65c8ff7`.
Its growth exceeded the route's LUT tolerance and both standalone LUT and FF tolerances; it is recorded under the [owner decision of 2026-10-28](https://github.com/kebag-logic/milan-fpga/issues/799#issuecomment-6460917634), and Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) recovers the area.
Its [receipts and differences](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-28-processor-f65c8ff7) retain the preceding record.
Issue [#845](https://github.com/kebag-logic/milan-fpga/issues/845) then re-recorded all three endpoints on dev `87e9d03a`, adopting processor `92100657` with FPGA-gPTP `135afd04`.
Its growth exceeded the LUT and FF tolerances at all three endpoints; it is recorded under the [maintainer decision of 2026-11-06](https://github.com/kebag-logic/milan-fpga/issues/845#issuecomment-6689114981), and Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) recovers the area.
Its [receipts and differences](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-11-06-processor-92100657) retain the preceding record.
Issue [#843](https://github.com/kebag-logic/milan-fpga/issues/843) then re-recorded the route endpoint at lane commit `a6d7cdf3`, its merge of dev `1eb5289d`, adopting FPGA-gPTP `1616fc8f` with processor `92100657`.
Its route growth exceeded the LUT and DSP tolerances; it is recorded under the same [maintainer decision](https://github.com/kebag-logic/milan-fpga/issues/843#issuecomment-6689115541), and Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) recovers the area.
Its standalone endpoints keep #845's records: their top, `KL_pp_shadow`, holds no gPTP logic, and no source, generic or processor image of it differs from dev `1eb5289d`'s export.
That route and those standalone records were the gate's record; the route's [receipts and differences](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-11-07-fpga-gptp-1616fc8f) retain the preceding route record.
Issue [#851](https://github.com/kebag-logic/milan-fpga/issues/851) then re-recorded all three endpoints at lane commit `e44a4d20`, its merge of dev `0a75aa77`, adopting processor `044cb25f` with FPGA-gPTP `1616fc8f`.
Against #843's record the gate passed all three endpoints; they are re-recorded so that the record measures the merged tree, the first image with all four lab fixes.
That measurement was the gate's record; its [receipts and differences](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-11-08-processor-044cb25f-with-fpga-gptp-1616fc8f) retain the preceding record.
Issue [#854](https://github.com/kebag-logic/milan-fpga/issues/854) then re-recorded all three endpoints at lane commit `7a19f62b` on dev `ac0a01e3`, for the all-fabric tap's control-frame drop count.
Against #851's record the gate passed all three endpoints; they are re-recorded because the change moves the shipping image.
That measurement was the gate's record; its [receipts and differences](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-11-09-the-control-frame-drop-count) retain the preceding record.
Issue [#883](https://github.com/kebag-logic/milan-fpga/issues/883) then re-recorded all three endpoints at lane commit `a89802c8` on dev `46c971fa`, adopting processor `801ef228`.
That commit carried FPGA-gPTP `a64be73d`, which a later lane commit reverts to `1616fc8f`; the two pins' synthesis inputs are the same.
Against #854's record the gate passed all three endpoints; they are re-recorded because the change moves the shipping image.
That measurement was the gate's record; its [receipts and differences](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-11-11-processor-801ef228) retain the preceding record.
Commit `732726660a` then re-recorded the route alone at the Mark II flip train's final head, 54,002 LUTs and 71 RAMB36 with ExtraTimingOpt selected; it wrote the record only, and its figures stand in the record's JSON.
Issue [#1115](https://github.com/kebag-logic/milan-fpga/issues/1115) then re-recorded the route alone at lane commit `13ce42ec`, its merge of #1112's head `1de1cfde` with dev `6b996a74`, for the control lane's frame FIFO (A1).
Against that record the gate refused it, and the [manager disposition of 2026-12-24](#the-control-lanes-frame-fifo-2026-12-24) accepts it; that measurement is the gate's record, and its [receipts and differences](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-12-24-the-control-lanes-frame-fifo) retain the preceding record.
All these measurements use the same recipe identity and policy.
The route record's placement directive is ExtraPostPlacementOpt, the one flow difference the gate allows.
The [#686](https://github.com/kebag-logic/milan-fpga/issues/686) flow identity matches F, the one synthesis worker included.
The [#686](https://github.com/kebag-logic/milan-fpga/issues/686) repository inputs differ from F's only in [`KL_maap.sv`](../../hdl/ieee1722/maap/KL_maap.sv) and comment lines of [`milan_datapath.sv`](../../hdl/milan/milan_datapath.sv); the processor pins are F's.

### Headroom target

[NFR-RES-01](../reference/FR_NFR.md#35-resource-reliability-and-the-rest) in the [requirements](../reference/FR_NFR.md) is the accepted target.
Mark II needs fewer than 20,000 `xc7a100t` LUTs at 32x32.

That replaces the earlier 60 percent target, 38,040 LUTs.
The [#799](https://github.com/kebag-logic/milan-fpga/issues/799) route was 13,972 over it.

The shipping image must fit the device.
The resource gate holds it, with no other LUT bound:

| Resource | Device | Shipping route, #1115 A1 at `13ce42ec`, processor `801ef228`, ExtraPostPlacementOpt | Used | Target | Status |
|---|---:|---:|---:|---|---|
| Slice LUT | 63,400 | 54,574 | 86.08 % | [NFR-RES-01](../reference/FR_NFR.md#35-resource-reliability-and-the-rest): Mark II fewer than 20,000 at 32x32 (about 31.5 %); this image must fit the device | fits; no other LUT bound on this image |
| Slice register | 126,800 | 55,328 | 43.63 % | none stated | - |
| Slice | 15,850 | 15,849 | 99.99 % | must stay below the device to place | 1 free |
| Block RAM tile | 135 | 85 | 62.96 % | reserve: 13.5 tiles (10 %), the 121.5-tile ceiling, accepted (manager ruling) | 50 free |
| DSP | 240 | 17 | 7.08 % | none stated | - |
| WNS / WHS | - | +0.196 / +0.033 ns | - | [build gate](../integration/BUILDING.md#5-gates-before-a-build-is-good): at least +0.03 / 0 ns | met |

The table is the gate's record: 72 RAMB36 and 26 RAMB18 make its 85 tiles.
The slice row is the binding limit: the selected route places 15,849 slices, so placement has 1 of 15,850 left.
The two comparison directives place all 15,850; ExtraTimingOpt meets the build floor at every corner at +0.120 ns, and AltSpreadLogic_high misses it at +0.025 ns, which the gate allows on a route it does not select.
#854's route placed 15,820 slices, 30 left; #883's processor adds about 214 LUTs out of context, which the route absorbs at -73 LUTs and +29 slices.
The table held #883's record (53,461 LUTs, 87.5 tiles, +0.334 / +0.017 ns) until #1115, two records after it.
So the next growth on the shipping image has no slice margin at all; Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) is what recovers it.
The shipping route at FPGA-gPTP `135afd04` ([#806](https://github.com/kebag-logic/milan-fpga/issues/806)) on processor `f65c8ff7` placed 15,823 slices, 27 left.
That route met the build floor at every corner, at +0.032 / +0.034 ns. Its WNS was 0.408 ns under the +0.440 ns record then held, beyond the 0.25 ns fall tolerance.
Before [#818](https://github.com/kebag-logic/milan-fpga/issues/818) the gate refused that fall; under #818 it prints a WARNING and passes.
Timing recovery is ruled under [#814](https://github.com/kebag-logic/milan-fpga/issues/814)/[#818](https://github.com/kebag-logic/milan-fpga/issues/818); #806's route meets the build floor at every corner on its best directive.
The [#787](https://github.com/kebag-logic/milan-fpga/issues/787) route, processor `1be824fc` with the REBOOT reset, places 15,793 slices, so 57 are left.
That route's WNS, +0.107 ns, was 0.333 ns under the +0.440 ns record; its worst path was the SoC's SDRAM port arbitration, outside the change.
The re-pin to processor `a9e84b66`, routed with the [#814](https://github.com/kebag-logic/milan-fpga/issues/814) cuts on the recipe's three directives, passes the [#818](https://github.com/kebag-logic/milan-fpga/issues/818) gate.
Its best directive, AltSpreadLogic_high, has WNS +0.365 ns at every slow corner, 52,021 LUTs and 63 of 15,850 slices left.
The next growth on the shipping image therefore has no slice room and needs its own owner decision ([the extension](https://github.com/kebag-logic/milan-fpga/pull/770#issuecomment-6357449062)).
The adoption of processor `92100657` ([#845](https://github.com/kebag-logic/milan-fpga/issues/845)) is that growth.
The [maintainer decision of 2026-11-06](https://github.com/kebag-logic/milan-fpga/issues/845#issuecomment-6689114981) accepts it, with a re-baselined budget.
That decision covers the mandatory lab fixes on the shipping image: this processor pin and the gPTP pin of [#843](https://github.com/kebag-logic/milan-fpga/issues/843).
They cannot be dropped under "no failure is acceptable".
The integrated image with every lab fix is routed before the release build.
Against the twelfth record the gate refused that growth: `pp_resource_gate.py check` exited 1 on `route-1x1`, `ooc-1x1` and `ooc-8x8`.
The route and `ooc-1x1` ran in the gate's own form at lane commit `b16f0175`, and `ooc-8x8` at `bf6c5a67`; later commits change no synthesis input.
The thirteenth record held that route, and `check` exited 0 on all three endpoints against it.
On `route-1x1` the gate selected ExtraTimingOpt, the best of the three directives at WNS +0.373 ns.
It refused 52,529 LUTs (+517, tolerance +500) and 54,582 FFs (+875, tolerance +600).
That route's 15,835 slices (+55, tolerance +80), block RAM, DSP, WNS and WHS passed; 15 slices are left.
All three directives route without error and meet the build floor at every corner:

| Directive, processor `92100657` | WNS / WHS, worst corner | LUT | FF | Slice | Free |
|---|---|---:|---:|---:|---:|
| ExtraTimingOpt, selected | +0.373 / +0.012 ns | 52,529 | 54,582 | 15,835 | 15 |
| ExtraPostPlacementOpt | +0.198 / +0.015 ns | 52,497 | 54,579 | 15,780 | 70 |
| AltSpreadLogic_high | +0.047 / +0.018 ns | 52,554 | 54,580 | 15,835 | 15 |

On `ooc-1x1` it refused 24,996 LUTs (+650, tolerance +250) and 20,934 FFs (+530, tolerance +250); RAMB36, RAMB18 and DSP are unchanged.
On `ooc-8x8` it refused 36,864 LUTs (+2,708, tolerance +316) and 32,036 FFs (+2,254, tolerance +339); RAMB36, RAMB18 and DSP are unchanged.
These deltas are from the `f65c8ff7` records, so they include dev's own movement since then.
On ExtraPostPlacementOpt dev `cc204c6f` reads 51,994 LUTs and 54,101 FFs, so the adoption's own share there is +503 LUTs and +478 FFs.
No standalone figure exists at dev's pin `a9e84b66`; the latest measured, at processor `1be824fc`, was -53 LUTs and +7 FFs on `ooc-1x1` and +104 LUTs and +16 FFs on `ooc-8x8`, from the twelfth record.
The gate's sub-block rows, which it does not judge, put the SRP listener at +416 LUTs and +523 FFs on `ooc-1x1`.
Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) recovers the area.
The adoption of FPGA-gPTP `1616fc8f` ([#843](https://github.com/kebag-logic/milan-fpga/issues/843)) is the other lab-fix pin that decision covers.
Its route, at lane commit `a6d7cdf3`, its merge of dev `1eb5289d`, is the first with both pins.
Against the thirteenth record the gate refused it: `pp_resource_gate.py check` exited 1 on `route-1x1`.
On `route-1x1` the gate selects AltSpreadLogic_high, the best of the three directives at WNS +0.242 ns.
It refused 53,221 LUTs (+692, tolerance +500) and 15 DSPs (+2, tolerance 0).
That route's 54,754 FFs (+172, tolerance +600), 15,834 slices (-1, tolerance +80), block RAM, WNS and WHS passed; 16 slices are left.
The fourteenth record held that route, re-recorded with `record --write`, and `check` exited 0 against it.
The standalone endpoints keep #845's records, since `KL_pp_shadow` holds no gPTP logic.
Dev `1eb5289d` routed with the same recipe; its best directive, ExtraTimingOpt, passes the thirteenth record.
All six routes complete without error and meet the build floor at every corner:

| Directive | Dev WNS / WHS, worst corner | Dev LUT | Dev slice | This pin WNS / WHS, worst corner | LUT | FF | Slice | Free |
|---|---|---:|---:|---|---:|---:|---:|---:|
| AltSpreadLogic_high, selected | +0.121 / +0.025 ns | 52,968 | 15,817 | +0.242 / +0.012 ns | 53,221 | 54,754 | 15,834 | 16 |
| ExtraPostPlacementOpt | +0.122 / +0.036 ns | 52,845 | 15,841 | +0.062 / +0.024 ns | 53,166 | 54,757 | 15,846 | 4 |
| ExtraTimingOpt, dev's selection | +0.234 / +0.033 ns | 52,973 | 15,817 | +0.058 / +0.031 ns | 53,234 | 54,755 | 15,834 | 16 |

Best against best, the adoption adds 248 LUTs, 159 FFs, 17 slices and two DSPs, and WNS rises by 0.008 ns.
On each directive the gPTP engine `u_engine` grows by 469 to 475 LUTs, 166 FFs and two DSPs, FPGA-gPTP #100's Follow_Up information TLV logic; the rest of the image moves by packing.
The routed critical setup path has 16 logic levels on the SoC's 10 ns clock, outside the wrapper and the datapath.
It runs from the SDRAM bank machine's `milansoc_sdram_bankmachine6_row_reg[5]` to the write-to-read timer `milansoc_sdram_twtrcon_ready_reg`; its data delay is 9.301 ns, of which 6.248 ns is routing.
The adoption of processor `044cb25f` ([#851](https://github.com/kebag-logic/milan-fpga/issues/851)), processor #214's lab fix, is the fourth lab fix; #843's gPTP pin carries the other three.
Its route, at lane commit `e44a4d20`, its merge of dev `0a75aa77`, is the first with all four; later commits change no synthesis input.
Against the fourteenth record the gate passed it: `check` exited 0 on all three endpoints.
From dev `0a75aa77` to that commit only the processor gitlink moves a synthesis input, so the differences are this adoption's alone.
On `route-1x1` the gate selects AltSpreadLogic_high, the best of the three directives at WNS +0.210 ns.
Its 53,428 LUTs (+207, tolerance +500), 54,837 FFs (+83, tolerance +600), 15,829 slices (-5, tolerance +80), block RAM, 15 DSPs (0), WNS and WHS passed; 21 slices are left.
The fifteenth record held that route, re-recorded with `record --write` so that the record measured the merged tree, and `check` exited 0 on all three endpoints against it.
All three directives route without error; ExtraTimingOpt misses the WNS floor at its slow corners, and the gate judges the selected route against the floors:

| Directive, processor `044cb25f` with FPGA-gPTP `1616fc8f` | WNS / WHS, worst corner | LUT | FF | Slice | Free |
|---|---|---:|---:|---:|---:|
| AltSpreadLogic_high, selected | +0.210 / +0.036 ns | 53,428 | 54,837 | 15,829 | 21 |
| ExtraPostPlacementOpt | +0.112 / +0.036 ns | 53,383 | 54,837 | 15,848 | 2 |
| ExtraTimingOpt | +0.018 / +0.036 ns | 53,402 | 54,838 | 15,829 | 21 |

`ooc-1x1` moved by +203 LUTs and +76 FFs (tolerances +250 and +250), and `ooc-8x8` by +184 LUTs and +80 FFs (+316 and +339), against #845's standalone records; RAMB36, RAMB18 and DSP are unchanged.
Both standalone figures equal #851's first measurement on dev `1eb5289d`, at `a566d4f9`.
On dev `1eb5289d` the adoption's route share was +77 LUTs, +134 FFs and +14 slices, against dev's own route on this recipe, both at ExtraTimingOpt; WNS rose by 0.024 ns.
The gate's sub-block rows, which it does not judge, put the SRP encoder at +118 LUTs and +99 FFs on the route and +78 LUTs and +75 FFs on `ooc-1x1`.
The routed critical setup path has 37 logic levels on the processor's 20 ns clock, inside the wrapper and outside the encoder.
It runs from the AECP microcode CPU's `u_pp/u_aecp/u_ucpu/uop_e_r_reg[imm][1]` to the reset of the D3 debounce counter `u_pp/u_aecp/u_d3/deb_cnt_r_reg[10]`; its data delay is 19.258 ns, of which 12.942 ns is routing.
The preceding [#843](https://github.com/kebag-logic/milan-fpga/issues/843) image, at `a6d7cdf3`, used 53,221 LUTs and 15,834 slices, 16 free, at +0.242 / +0.012 ns, under the same [maintainer decision](https://github.com/kebag-logic/milan-fpga/issues/843#issuecomment-6689115541); the #843 paragraph above gives its critical path.
The all-fabric tap's control-frame drop count ([#854](https://github.com/kebag-logic/milan-fpga/issues/854)) moves the shipping image: on dev `ac0a01e3` the count is constant 0 and synthesis removes it with the FIFO's overflow register.
Its route, at lane commit `7a19f62b` on dev `ac0a01e3`, the live dev tip, is its own merge result; later commits change no synthesis input.
From the fifteenth record's commit `e44a4d20` to dev `ac0a01e3` no synthesis input moves, so the differences are this change's and the selected directive's.
Against the fifteenth record the gate passed it: `check` exited 0 on all three endpoints.
On `route-1x1` the gate selects ExtraPostPlacementOpt, the shipping directive and the best of the three at WNS +0.166 ns.
Its 53,534 LUTs (+106, tolerance +500), 54,850 FFs (+13, tolerance +600), 15,820 slices (-9, tolerance +80), block RAM, 15 DSPs (0), WNS (-0.044 ns) and WHS (-0.004 ns) passed; 30 slices are left.
The table above holds that route, re-recorded with `record --write`, and `check` exits 0 on all three endpoints against it.
All three directives route without error and meet the build floor at every corner:

| Directive, the drop count | WNS / WHS, worst corner | LUT | FF | Slice | Free |
|---|---|---:|---:|---:|---:|
| ExtraPostPlacementOpt, selected | +0.166 / +0.032 ns | 53,534 | 54,850 | 15,820 | 30 |
| AltSpreadLogic_high | +0.147 / +0.036 ns | 53,513 | 54,847 | 15,846 | 4 |
| ExtraTimingOpt | +0.127 / +0.036 ns | 53,512 | 54,847 | 15,846 | 4 |

At one directive, against the fifteenth record's own ExtraPostPlacementOpt route, the route moved by +151 LUTs, +13 FFs and -28 slices, WNS +0.054 ns and WHS -0.004 ns; the WNS fall against the record is the change of selected directive, not this change.
Of those FFs the change carries +10, the 8-bit count, the register of the last beat's classification and the FIFO's overflow register, as measured out of context and at the wrapper; the other +3 is placement replication in the SoC's DMA write bridge, as the AltSpreadLogic_high route's +10 FFs against the fifteenth record shows.
Both standalone endpoints moved by +10 LUTs and +10 FFs (tolerances +250 and +250 at 1x1, +316 and +339 at 8x8); RAMB36, RAMB18 and DSP are unchanged, and the processor `u_pp` does not move.
Out of context the tap's share, the change in the wrapper's remainder (the instance total less its children), is +7 LUTs and +9 FFs at 1x1 and +6 LUTs and +9 FFs at 8x8: the 8-bit count and the register of the last beat's classification; `ctl_fifo` adds +3 or +4 LUTs and +1 FF, its overflow register.
On the route the gate's wrapper row is the instance total, children included: +35 LUTs and +10 FFs, of which `u_pp` moved +27 LUTs with no RTL change, `ctl_fifo` +1 and +1, `u_nvm` -1 LUT, and the remainder +8 LUTs and +9 FFs.
The FF share is an exact count, because the hierarchy's FF totals are additive at this boundary; the LUT share is the change in the remainder, not a count of the tap's cells, because its LUT totals are not.
The routed critical setup path has 37 logic levels on the processor's 20 ns clock, inside the wrapper and outside the tap.
It runs from the AECP microcode CPU's `u_pp/u_aecp/u_ucpu/uop_e_r_reg[imm][1]` to the reset of the D3 debounce counter `u_pp/u_aecp/u_d3/deb_cnt_r_reg[13]`; its data delay is 19.393 ns, of which 12.899 ns is routing.
The preceding [#851](https://github.com/kebag-logic/milan-fpga/issues/851) image, at `e44a4d20`, used 53,428 LUTs and 15,829 slices, 21 free, at +0.210 / +0.036 ns; the #851 paragraph above gives its critical path.
The preceding [#845](https://github.com/kebag-logic/milan-fpga/issues/845) image, at `b16f0175`, used 52,529 LUTs and 15,835 slices, 15 free, at +0.373 / +0.012 ns, under the [maintainer decision of 2026-11-06](https://github.com/kebag-logic/milan-fpga/issues/845#issuecomment-6689114981); its critical path had 15 logic levels from the SoC's SDRAM bank machine to its write-to-read timer.
The [#799](https://github.com/kebag-logic/milan-fpga/issues/799) image before it, at `8b76de69`, used 52,012 LUTs and 15,780 slices, 70 free, at +0.440 / +0.036 ns, under the [owner decision of 2026-10-28](https://github.com/kebag-logic/milan-fpga/issues/799#issuecomment-6460917634); its critical path had 18 logic levels from the AXI-Lite-to-Wishbone bridge state to the SPI-flash PHY counter.
The [#632](https://github.com/kebag-logic/milan-fpga/issues/632) image before that, at `5282b8b6`, used 51,259 LUTs and 15,835 slices, 15 free, at +0.236 / +0.028 ns; its critical path had 13 logic levels from the SoC's write buffer level to `storage_13_dat1_reg[6]`.
The [#771](https://github.com/kebag-logic/milan-fpga/issues/771) image before that, at `8de4b80b`, used 50,759 LUTs and 15,728 slices, 122 free, at +0.291 / +0.036 ns; its critical path had 14 logic levels from the SDRAM controller's ZQ-calibration timer to its write-to-read counter.
The [#708](https://github.com/kebag-logic/milan-fpga/issues/708) image before that, at `435af429`, used 49,613 LUTs and 15,725 slices, 125 free, at +0.215 / +0.036 ns; its critical path had 17 logic levels from the AXI-Lite-to-Wishbone bridge state to the SPI-flash PHY counter.
The [#696](https://github.com/kebag-logic/milan-fpga/issues/696) first-draw image before that, at `bee1b0d7`, used 50,013 LUTs and 15,753 slices, 97 free, at +0.233 / +0.017 ns; its critical path had 27 logic levels inside the wrapper's `u_pp/u_aecp/u_d3`.
The [#696](https://github.com/kebag-logic/milan-fpga/issues/696) image before that, at `0df48637`, used 50,230 LUTs and 15,823 slices, 27 free, at +0.114 / +0.036 ns.
The [#645](https://github.com/kebag-logic/milan-fpga/issues/645) image before that used 50,267 LUTs and 15,779 slices, 71 free, at +0.299 / +0.031 ns.
The [#686](https://github.com/kebag-logic/milan-fpga/issues/686) image before that used 50,391 LUTs and 15,788 slices, 62 free, at +0.241 / +0.029 ns.
The earlier F image used 49,957 LUTs and 15,734 slices, 116 free, at +0.124 / +0.031 ns; its critical path had 18 logic levels from the AXI-Lite-to-Wishbone bridge state to the SPI-flash PHY counter.
The E image before F used 49,888 LUTs and 15,805 slices, 45 free, at +0.101 / +0.031 ns.
The baseline records F's endpoint and sub-block differences from E.

### Allocation to the protocol processor

The standalone wrapper uses 25,209 LUTs, 39.8 % of the device, at the shipping clock.
The superseded [#229](https://github.com/kebag-logic/milan-fpga/issues/229) milestone targeted a non-CPU stack below 30 %, 19,020 LUTs.
Read as `milan_datapath`, that stack names 44,964 LUTs in the routed image, 70.9 % of the device.
The wrapper names 25,219 of them in that rebuilt hierarchy.
The wrapper alone exceeds that historical allocation.

The active [#640](https://github.com/kebag-logic/milan-fpga/issues/640) acceptance bar is the [NFR-RES-01](../reference/FR_NFR.md#35-resource-reliability-and-the-rest) ceiling.
That is fewer than 20,000 LUTs at 32x32.

The image must also fit Block RAM, with timing met.

The next three sentences are history, against the replaced 60 percent.
The [owner kept that target on 2026-10-03](https://github.com/kebag-logic/milan-fpga/issues/234#issuecomment-5967924270).

All else unchanged, at the [#799](https://github.com/kebag-logic/milan-fpga/issues/799) record, that needed a 10,521-LUT wrapper.
That meant removing 13,972 LUTs, 57 % of the wrapper.

The [Mark II redesign plan](MARK_II_AREA_PLAN.md) ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) answers the new ceiling.

The [2026-10-05 schedule correction](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5988555968)
places milestone 12 before P3, with delivery planned by 2026-12-15.
The former Instrument-verification prerequisite no longer applies.
The [#396](https://github.com/kebag-logic/milan-fpga/issues/396) release campaigns run on the qualified redesigned image.
Until M9, comparisons retain the last recorded baseline and unchanged policy.
The [#232](https://github.com/kebag-logic/milan-fpga/issues/232), [#230](https://github.com/kebag-logic/milan-fpga/issues/230) and [#639](https://github.com/kebag-logic/milan-fpga/issues/639) storage changes are now adopted and measured; the remaining redesign stays under [#640](https://github.com/kebag-logic/milan-fpga/issues/640).

### Mark II planning ledger

This section is the Mark I plan, kept as history.
Its target was 38,040 LUTs.

The [Mark II area plan](MARK_II_AREA_PLAN.md) supersedes its target and order.
[NFR-RES-01](../reference/FR_NFR.md#35-resource-reliability-and-the-rest) now sets the ceiling.

Round 1d uses the three records committed on dev `5603c353`.
Their measurement inputs are `a5ca6e51`, as the endpoint notes state.
No new implementation run is claimed by this documentation update.

| Recorded endpoint | LUT | FF | RAMB36 / RAMB18 | DSP | Timing interpretation |
|---|---:|---:|---:|---:|---|
| `route-1x1` | 50,267 | 54,413 | 74 / 27 | 14 | +0.299 / +0.031 ns, routed setup/hold |
| `ooc-1x1` | 23,179 | 19,779 | 16 / 3 | 8 | Synthesis only, no integrated-fit claim |
| `ooc-8x8` | 30,135 | 27,380 | 21 / 5 | 8 | Synthesis only, no integrated-fit claim |

The [owner's decision](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5993114362) assigns the bare-metal split to milestone 12.
Integration precedes P3.
ADP, ACMP, MAAP, SRP, AECP and saved-state handling move.

The split placement is the shipping default since the flip (#665 S13).
All-fabric stays built and gated until the full qualification; then no all-fabric build remains.

The flip requires F2-F5 suites and bench acceptance.
[#664](https://github.com/kebag-logic/milan-fpga/issues/664) governs that qualification.

The hard-core port remains milestone 13.
Diagnostics stay in the shipping image under D2.
The optional-block table above grants no Mark II diagnostic-pruning credit.
MAAP remains required in either placement.
Relocation does not disable it.

The [plan ledger](MARK_II_AREA_PLAN.md#ledger) gives each saving's basis.
These figures are estimates of the complete qualified default image:

| Lane | Estimated saving, central | Image after, central | Dependency |
|---|---:|---:|---|
| F0-F5 split | 14,000 | 36,267 | Approved [#664](https://github.com/kebag-logic/milan-fpga/issues/664); both M0s measurements and memory-ledger reconciliation before flip; function, service and bench qualification |
| M2 retained SoC tables | 200 | 36,067 | Adopted pin; [L3](MARK_II_AREA_PLAN.md#l3-ram-friendly-retained-tables) names surviving MAC/CSR FIFOs; excludes DDR3 and M6/M7 tables |
| M5 CSR read path | 600 | 35,467 | Stable existing ABI and both placement faces |
| M6 media contexts | 600 | 34,867 | Fabric-owned counters, channel map and render state |
| M7 gPTP tables | 500 | 34,367 | Fabric gPTP deadlines preserved |
| M8a on-chip main memory | 1,000 | 33,367 | D4 approved; shape-sized [#70](https://github.com/kebag-logic/milan-fpga/issues/70)/F1 staging; packing/replacement estimate below |
| M8b smaller cacheless RV32I | 1,700 | 31,667 | D5 conditional: capture <= 24.5 ms at 8x8, boot and split load |
| M3 residual fabric AECP | 0 | 31,667 | 2,600 estimated only where fabric AECP remains |
| M10 shared gPTP/AECP engine | 0 | 31,667 | 1,200 estimated only with a separate retained AECP engine |
| M9 closure and re-record | No assumed saving | Measured at closure | [NFR-RES-01](../reference/FR_NFR.md#35-resource-reliability-and-the-rest) Mark II ceiling and timing met; formerly <= 38,040 LUT |

M2 has measured its lane: 34 LUTs post-synthesis, 128 routed, no block-RAM growth.
The [plan ledger](MARK_II_AREA_PLAN.md#m2-intermediate-measurement) gives both routes and why 34 is the reproducible figure.

M7 has measured its lane: the gPTP plane is 107-253 LUTs smaller.
It also sheds 1,149 FFs and frees one block-RAM tile.
The [plan ledger](MARK_II_AREA_PLAN.md#m7-intermediate-measurement) gives the routes and why the image delta is not credited.
This table keeps its planning estimates until the week-4 re-measure.

The split estimate includes the measured 3,102-LUT mailbox skeleton.
It also reserves 1,000 LUTs for remaining fabric integration.
Its 11,500-16,000 range includes mapping and integration uncertainty.
M3/M10 cannot save an engine already removed by F5.
M1 is dropped; F4 replaces M4.
The retained-fabric opportunities are not added to the default ledger.

M6 has measured its lane: 418 LUTs post-synthesis, 468 routed in its blocks, no block-RAM growth.
The [plan ledger](MARK_II_AREA_PLAN.md#m6-intermediate-measurement) gives both routes and why 418 is the reproducible figure.
This table keeps its planning estimates until the week-4 re-measure.

M8a is repriced to 1,000 LUTs, range 400-1,500.
The [census](../findings/649_RESOURCE_MAP_AND_SENSITIVITY.md#the-soc-tops-own-logic) counts 823 controller and 873 PHY LUT cells.
These are pre-packing cells, not packed LUT sites.
Its 3,231 anonymous LUT cells have no assigned owner.
No saving is credited to that unowned remainder.
[L11](MARK_II_AREA_PLAN.md#l11-the-soc-side) applies 50/75/100 percent packing assumptions.
It debits 400/250/100 LUTs respectively for replacement logic.
Round down to each [L11 case](MARK_II_AREA_PLAN.md#l11-the-soc-side).
They remain estimates requiring M8a's routed and memory-capacity checks.

The combined estimate spans 27,567-35,867 LUTs.
Its central estimate is 31,667.
Without the smaller core, the conservative estimate is 37,167.
These estimates prove neither routing nor timing nor memory capacity.
M8 must include F5's image, stack, contexts and saved-state staging.
All-fabric must retain its response/staging capacity too.
The 121.5-tile ceiling and 13.5-tile reserve remain unchanged.

The [owner's memory decision](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6081706413) replaces the approximately 128 KB firmware budget.
The [F5 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6081705916) allows 224 KB, AECP included.
The [ruling](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6101485877) binds it: up to 56 RAMB36 as mapped; M8a-1 maps 54 at the largest shape.
The [F5 preflight](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6081556432) measured 94,688 bytes for shipping 1x1 with one interface.
The largest supported shape with two interfaces measured 147,360 bytes.
Both fixtures retain F1 but exclude AECP and its descriptor image.
These are linked spans, not mapped RAMB36 measurements or irreducible minima.

The [memory ledger](MARK_II_AREA_PLAN.md#firmware-and-block-ram-ledger) gives each source and condition:

| Item | RAMB36 delta | RAMB18 delta | Tile delta | Image tiles after |
|---|---:|---:|---:|---:|
| Recorded route at `a5ca6e51` | 74 | 27 | 87.5 | 87.5 |
| L2 credited removals: AECP and SRP storage | -6 | -1 | -6.5 | 81 |
| Measured mailbox replacement | +1 | +10 | +6 | 87 |
| M8a-1: BIOS ROM and SRAM not built in the split, measured at `e8454e27` | -18 | 0 | -18 | 69 |
| M8a-1: firmware allocation as mapped, 8x8 with two interfaces | +53 | +2 | +54 | 123 |
| M2 maximum additional allocation | +2 | 0 | +2 | 125 |
| Conditional release of remaining wrapper storage, split only | -10 | -2 | -11 | 114 |

M8a-1 measured the BIOS ROM and SRAM at `e8454e27`: 16 + 2 RAMB36, no RAMB18.
The [historical SoC census](../findings/649_RESOURCE_MAP_AND_SENSITIVITY.md#the-soc-tops-own-logic) also counted the identifier's RAMB18, which stays.
The split builds neither BIOS memory, so no boot storage is retained outside the allocation.
Descriptor images, alignment and saved-state staging are inside it.
Keeping the BIOS memories would add 18: 143 and 132 tiles.
Neither fits the ceiling.

The nominal 50 tiles used approximately 4.5 KB raw capacity each.
A 4 KiB usable mapping requires 56 tiles for 224 KiB, the ruled limit.
Actual primitive counts decide fit: [M8a-1's mapping](SPLIT_CONTROL_MEMORY.md#5-fit) gives 54 at the largest shape.
With every bank in block RAM it gives 55.
Arithmetic in tiles: `87.5 - 6.5 + 6 - 18 + 54 + 2 = 125`.
The conditional release subtracts eleven once, giving 114.
These memory entries grant no additional LUT saving.
The LUT estimates remain 31,667 central and 27,567-35,867 across the range.
They depend on fitting the credited RAM conversions within the ledger.

With M2's unused +2 allowance, the ledger is 3.5 tiles over 121.5 before conditional reclamation.
The split takes it: 114 tiles leaves 7.5 below 121.5, or 6.5 with every bank in block RAM.
At 56 firmware tiles, the conditional total is 116, leaving 5.5.
The separate 13.5-tile reserve remains untouched in these estimates.
Unpriced integration buffers and M6 conversions consume the remaining allowance.
M7's measured route frees one tile instead: 74 RAMB36 and 25 RAMB18.

For the ruled 56-tile firmware allocation, the remaining wrapper stores give way first.
They are five RX pools, MRP strip, TX slots, timer, trace, RX validator and `ctl_fifo`.
The plan names their exact [scopes and counts](MARK_II_AREA_PLAN.md#firmware-and-block-ram-ledger): eleven tiles altogether.
These credits require full removal and debiting every replacement store.
D2 still requires equivalent diagnostics.
M2's measured MAC/CSR FIFO conversion adds no tile, so deferring it frees none.
If more capacity is needed, defer new M6/M7 RAM conversions; reprice every lost LUT saving.
Keep existing functionality, capacities and the 10 percent reserve.
Further unmet demand needs a manager ruling commissioning redesign.
Partial placement cannot claim retained AECP or wrapper storage as released.
With its six retained AECP tiles, the measured 54 gives `125 + 6 = 131`, 9.5 over 121.5.
That is before additional fabric-AECP staging.
M0s must replace that over-ceiling estimate with the actual allocation.

Both M0s routes, the default flip and M9 publish memory-ledger reconciliation.
Report linked text, rodata, data, BSS, stack and static pools.
Count pools once; identify alignment, descriptor images and staging separately.
Report usable bytes, RAMB36/RAMB18 allocation and unused firmware capacity.
Cover shipping and largest supported shapes at one and two interfaces.
List the five largest BSS consumers and a reduction option each.
F5 changes no footprint outside AECP's own implementation.
The flip needs routed LUT, FF, RAMB36/RAMB18 and timing evidence.
Firmware must reside in block RAM, with total use at most 121.5 tiles.
Missing evidence or exceeding that ceiling prevents the default flip.

The [fallback scenarios](MARK_II_AREA_PLAN.md#no-split-and-partial-flip-estimates) price retained fabric AECP separately.
No-split central is 45,667 before M3/M10.
Including them gives 41,867.
The partial case qualifies F0-F4 while F5 stays unqualified.
AECP, notification, originator and their NVM path remain fabric-owned.
F1/F3 owns moved binding persistence.
Integration must preserve single ownership.
The partial removal basis is 8,012 LUTs.
Mailbox, integration and mapping allowances leave 3,910 centrally.
The range is 1,410-5,910.
Remaining M-lane savings are 4,600 centrally.
Their range is 2,900-6,700.
For fabric AECP, M3/M10 add 3,800 centrally.
Their range is 2,400-5,100.
M3 must preserve a separate removable engine for M10.

The two headroom columns are history.
They measure the replaced 38,040 target and D8 margin.

| Placement | Case | Estimated image LUT | Headroom to replaced 38,040 | Headroom to replaced 37,659 |
|---|---|---:|---:|---:|
| Full split | Conservative | 35,867 | +2,173 | +1,792 |
| Full split | Central | 31,667 | +6,373 | +5,992 |
| Full split | Optimistic | 27,567 | +10,473 | +10,092 |
| No split, including M3/M10 | Conservative | 44,967 | -6,927 | -7,308 |
| No split, including M3/M10 | Central | 41,867 | -3,827 | -4,208 |
| No split, including M3/M10 | Optimistic | 38,467 | -427 | -808 |
| Partial, F5 unqualified | Conservative | 43,557 | -5,517 | -5,898 |
| Partial, F5 unqualified | Central | 37,957 | +83 | -298 |
| Partial, F5 unqualified | Optimistic | 32,557 | +5,483 | +5,102 |

Positive headroom meets that LUT bar; negative headroom misses.
Full split clears both bars in every estimated case.
No-split misses both throughout; partial central misses only D8.
Partial conservative misses both; partial optimistic clears both.
All cases conditionally include M8b; timing acceptance remains separate.
Without M8b, partial central is 39,657 and misses both.

No-split centrally needs another 4,208 LUTs to clear both.
Partial centrally needs 298; its conservative case needs 5,898.
F5 qualification enables the priced full-split outcome.
That removes M3/M10 credit.
Otherwise, week 4 needs a manager ruling commissioning further redesign.
That ruling must name its measured target and revised schedule.
No unpriced saving or margin exception is assumed.
A D8 exception alone cannot cure an [NFR-RES-01](../reference/FR_NFR.md#35-resource-reliability-and-the-rest) miss.

[D8](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5990755268)
requires at least 1 percent planning margin.
The replaced target's integer ceiling was 37,659 LUTs.

The binding bar was then 38,040 with timing met.
[NFR-RES-01](../reference/FR_NFR.md#35-resource-reliability-and-the-rest) has replaced it.

[M0s](MARK_II_AREA_PLAN.md#lane-sequence) is owned by the manager's resource bench.
Its tooling and both measurements precede week 4.
They also precede the default flip.
First, now: route integrated F0-F4 with AECP in fabric.
Second, after F5 merges: route the complete selected split.
Both select build switches; all-fabric was then the shipping default.
F5 integration must land by week 3 for this schedule.
Later qualification does not delay the pre-flip measurement requirement.
A missing route is a missed checkpoint, never a pass.

M0s supplies reviewed split-aware recipe and gate coverage before routing.
The all-fabric recipe requires its existing wrapper.
Selected split recipes check their own engine population.
Keep named placement endpoints with comparable whole-image metrics.
Retain all-fabric shipping and standalone 1x1/8x8 references independently.
D7 compares M0s figures against the last accepted gate record.
Later lane deltas also name their matching M0s placement.
Intermediate measurements enter the ledger; M9 alone re-records acceptance.
The week-4 checkpoint and M9 consume this measurement coverage.
The default flip additionally requires the selected functions' qualification.
Acceptance records and policy values remain unchanged.

### M0s step-1 intermediate status

The [step-1 ledger](MARK_II_AREA_PLAN.md#m0s-step-1-intermediate-status) records **STOP** at base `7c1b52be`.
F0-F4 firmware exists, but parent datapath integration is missing.
The mailbox remains idle and the wrapper remains unconditional.
Therefore no selected route or new area figure is reported.
LUT, FF, slices, RAMB36/RAMB18 and timing are **not measured**.
At base `7c1b52be` the comparison record was #645's 50,267-LUT route; [#696](https://github.com/kebag-logic/milan-fpga/issues/696)'s 50,013-LUT route replaced it, [#708](https://github.com/kebag-logic/milan-fpga/issues/708)'s 49,613-LUT route replaced that, [#771](https://github.com/kebag-logic/milan-fpga/issues/771)'s 50,759-LUT route replaced the #708 one, [#632](https://github.com/kebag-logic/milan-fpga/issues/632)'s 51,259-LUT route replaced the #771 one, [#799](https://github.com/kebag-logic/milan-fpga/issues/799)'s 52,012-LUT route replaced the #632 one, [#845](https://github.com/kebag-logic/milan-fpga/issues/845)'s 52,529-LUT route replaced the #799 one, and [#843](https://github.com/kebag-logic/milan-fpga/issues/843)'s 53,221-LUT route has since replaced the #845 one.
Its 74 RAMB36 plus 27 RAMB18 still total 87.5 tiles.
Those stored figures are not this lane's measurement.

[Measurement support](../testing/PP_SHADOW_BASELINE_RECIPE.md#selected-placement-measurements) names all-fabric, F0-F4 and complete split selections.
Missing or wrong-placement engines fail by name.
Whole-image comparison retains every existing gate tolerance and timing requirement.
The standalone 1x1/8x8 references retain their original recipes.
Acceptance records, schema and policy are unchanged.
Intermediate selected placements cannot re-record acceptance; M9 owns that step.

The future route must reconcile actual firmware and retained storage.
The ruled firmware limit is up to 56 RAMB36 as mapped.
M8a-1's 54 at the largest shape is an out-of-context mapping, not integrated consumption.
Partial placement cannot borrow the full split's reclamation credits.
The 121.5-tile ceiling preserves the separate 10 percent reserve.
Missing measurements cannot qualify the default flip.

### The resource gate

[`syn/ooc/pp_resource_gate.py`](../../syn/ooc/pp_resource_gate.py) judges one recipe measurement, and the route endpoint on its route set.
[`syn/ooc/pp_resource_baseline.json`](../../syn/ooc/pp_resource_baseline.json) records three endpoints: the shipping route and the 1x1 and 8x8 standalone syntheses.
Each endpoint holds its measured record and its policy.
The [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md#resource-gate) gives the commands.

| Endpoint | LUT | FF | Slice | RAMB36 | RAMB18 | DSP | WNS floor | WHS floor | Timing fall | BRAM tile ceiling |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | +500 | +600 | +80 | +0 | +0 | +0 | +0.030 ns | 0 ns | 0.25 ns | 121.5 |
| `ooc-1x1` | +250 | +250 | - | +0 | +0 | +0 | - | - | - | - |
| `ooc-8x8` | +316 | +339 | - | +0 | +0 | +0 | - | - | - | - |

A resource column is the growth a figure may take; a dash is not gated.
The route endpoint is judged on its route set ([ruling on #814](https://github.com/kebag-logic/milan-fpga/issues/814#issuecomment-6522621984), [#818](https://github.com/kebag-logic/milan-fpga/issues/818)).
The set is the recipe's three placement directives, ExtraPostPlacementOpt, AltSpreadLogic_high and ExtraTimingOpt.
One route the shipping image is already built from may be judged alone instead, marked as the shipping selection.
The gate selects the route with the best worst-corner WNS and names its directive.
That route's WNS and WHS must stay at or above their floors at every signoff corner.
Those floors are the build floor of [BUILDING.md section 5](../integration/BUILDING.md#5-gates-before-a-build-is-good).
Every other figure is judged on that route, against the unchanged tolerances and ceiling.
A WNS or WHS fall from the record by more than the timing fall prints a WARNING, also beside a floor failure, and never fails.
Standalone timing is not gated: those syntheses have no I/O constraints.
The tolerances, floors and ceiling are accepted as working policy (manager ruling).
`check-baseline` reads this table and refuses a baseline whose policy differs from it in any cell.
It also requires the route's BRAM tile ceiling.

Growth beyond a tolerance, a ceiling crossed or a timing floor crossed at any signoff corner exits 1.
A route of the set whose status report names an unrouted net or a routing error exits 1 too: the image does not fit.
Before #818, the 0.25 ns fall limit bound first: at +0.190 ns against the +0.440 ns record, above the +0.030 ns floor.
The ruling makes the floors the timing bound and the fall a warning, amending the #708 ruling's "no fall exception" for this gate.
At 99.5 % slice use, unchanged logic moved 0.3 to 0.57 ns between routes on #814; the fall measures placement, not the change.
The floor exception stays forbidden, and the floors and the 0.25 ns column are unchanged.
One more RAMB36, RAMB18 or DSP is always material.
A primitive count moves only when storage or arithmetic changes its mapping.

The LUT and FF tolerances are about 1 % of each record.
They were sized on the first record, at dev `1269cdaf`.
The next adoption, measured beside it as combination B, shows why that size.
It changes one processor block's logic, `u_nvm_port`, which grows by 83 LUTs and 33 FFs.
In the 1x1 standalone synthesis, the rest of the wrapper moved by a net +79 LUTs and +93 FFs.
That partition is the own logic of every instance the record lists outside `u_nvm_port`, 51 terms.
Its absolute movements sum to 391 LUTs and 121 FFs.
The processor top's own logic is one of those terms: -23 LUTs and +107 FFs; the 107 FFs are its timer-arm queues.
At 8x8 the whole wrapper came out 172 LUTs smaller.
A standalone tolerance below that movement would judge noise, not the change.
Both standalone endpoints passed B against the first record.

The routed image is different: it is the fit itself.
B's route grew by 625 LUTs, 366 of them outside the wrapper, where no RTL changed.
That exceeds the route's 500-LUT tolerance, so the gate rejected B with exit 1.
Optimization moving in response to a change is still that change's cost to the image.
Accepting B means recording its route as the new baseline, a reviewed decision.
A change under the tolerance passes, and the gate still prints the sub-block movements.
A figure that improves by more than its tolerance passes and prints "re-baseline recommended".
The policy stays growth-only: recording the improved measurement is what lowers the bar.

Outside the Mark II exception below, a merge moving the shipping image records its own re-baseline ([manager ruling](https://github.com/kebag-logic/milan-fpga/issues/234#issuecomment-5972491855)).
Its PR measures the three endpoints again on its merge result and writes them with `record --write`, the policy unchanged.
The route endpoint is written from its route set: the selected route's figures, the record's flow naming its directive.
So growth under a tolerance cannot pile up unrecorded across merges.
Growth over one is accepted or refused as the change that made it, never as a later PR's.
Each endpoint's `measured` note names the dev revision its record describes.

**Mark II exception, D7.** The [manager ruling](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5990755268)
keeps intermediate lane measurements in the [plan ledger](MARK_II_AREA_PLAN.md#ledger).
M0s supplies measured placement figures against the last gate record.
Each later lane publishes its comparison and matching M0s delta.
Growth remains visible across the default flip.

M9 re-records only after meeting [NFR-RES-01](../reference/FR_NFR.md#35-resource-reliability-and-the-rest)'s Mark II ceiling.
Timing must also be met.

An improvement recommendation does not authorize an intermediate re-record.
No tolerance, floor or ceiling is weakened.
A primitive increase remains a gate failure requiring explicit disposition.
The RAM-conversion estimate never waives that zero-growth policy.

The first re-baseline recorded PR [#634](https://github.com/kebag-logic/milan-fpga/issues/634)'s growth on 2026-10-03, in PR [#638](https://github.com/kebag-logic/milan-fpga/issues/638), which added the gate.
The [issue #234 baseline](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-03-after-pr-634) gives its delta per endpoint and sub-block.
The [second re-baseline](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-05-processor-ead80360) records the adopted `ead80360` image on dev `506d91db` for [#661](https://github.com/kebag-logic/milan-fpga/issues/661).
The [third re-baseline](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-06-processor-2ad2f845) records processor `2ad2f845` on dev `bd884631` for [#682](https://github.com/kebag-logic/milan-fpga/issues/682), including its changed measurement flow.
The [fourth re-baseline](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-07-processor-2ad2f845) records the same processor after [#682](https://github.com/kebag-logic/milan-fpga/issues/682) merges dev `79b086d4`, under the same measurement flow.
The fifth records [#686](https://github.com/kebag-logic/milan-fpga/issues/686)'s `KL_maap` change on its merge of dev `291710b1`, under the same flow.
Against F, its route moved by +434 LUTs, -11 FFs and +54 slices, and its WNS rose from +0.124 to +0.241 ns while WHS fell from +0.031 to +0.029 ns; both standalone records kept every figure.
In [#686](https://github.com/kebag-logic/milan-fpga/issues/686)'s routed hierarchy `KL_maap` uses 429 LUTs and 279 FFs, against 479 and 267 for the previous `KL_maap` in the [resource map](../findings/649_RESOURCE_MAP_AND_SENSITIVITY.md), and the wrapper 47 LUTs fewer than F; the rest of the LUT growth lies in blocks the change does not touch.
The [sixth re-baseline](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-08-issues-645-and-647) records [#645](https://github.com/kebag-logic/milan-fpga/issues/645) and [#647](https://github.com/kebag-logic/milan-fpga/issues/647) on their merge of dev `6aa25dec`.
Against [#686](https://github.com/kebag-logic/milan-fpga/issues/686), its route moved by -124 LUTs, +150 FFs and -9 slices, with WNS +0.058 ns and WHS +0.002 ns.
The [seventh](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-10-issue-696) records [#696](https://github.com/kebag-logic/milan-fpga/issues/696)'s remaining `KL_maap` corrections on its merge of dev `8b61b709`.
Against [#645](https://github.com/kebag-logic/milan-fpga/issues/645), its route moved by -37 LUTs, -105 FFs and +44 slices, with WNS -0.185 ns and WHS +0.005 ns; both standalone records kept every figure.
In its routed hierarchy `KL_maap` uses 425 LUTs and 339 FFs, against 429 and 279 at [#686](https://github.com/kebag-logic/milan-fpga/issues/686).
The [eighth](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-10-issue-696-first-draw) records [#696](https://github.com/kebag-logic/milan-fpga/issues/696)'s first-draw change at lane head `bee1b0d7`, after its merge of dev `e8454e27`.
Its inputs differ from the seventh's only in `KL_maap.sv`.
Its route moved by -217 LUTs, -2 FFs and -70 slices, with WNS +0.119 ns and WHS -0.019 ns; both standalone records kept every figure.
In its routed hierarchy `KL_maap` uses 468 LUTs and 339 FFs.
The [ninth](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-16-processor-2cbed0a9) records [#708](https://github.com/kebag-logic/milan-fpga/issues/708)'s adoption of processor `2cbed0a9` at lane head `435af429`, after its merge of dev `734eb780`.
Against dev `734eb780`'s own export, its route inputs differ only in the six processor RTL files the pin changes.
Against the eighth, its route moved by -400 LUTs, -1,953 FFs and -28 slices, with WNS -0.018 ns and WHS +0.019 ns, and RAMB18 fell from 27 to 25.
The RAMB18 fall and most of the FF fall are dev's Mark II M7, which merged under D7 without re-recording.
The standalone records moved by +135 LUTs and +42 FFs at 1x1 and +76 LUTs and +71 FFs at 8x8, the processor's own change.
All three endpoints passed against the preceding records before being written; every policy value stays unchanged.
The [tenth](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-22-processor-93fb0b2d-and-fpga-gptp-55680bff) records [#771](https://github.com/kebag-logic/milan-fpga/issues/771)'s adoption of processor `93fb0b2d` and FPGA-gPTP `55680bff` at lane head `8de4b80b`, dev `d77a8afd` with both pins and the eight parent adaptations.
Against the ninth, its route moved by +1,146 LUTs, +479 FFs and +3 slices, with WNS +0.076 ns and WHS unchanged; the standalone records moved by +514 LUTs and +179 FFs at 1x1 and +2,256 LUTs and +769 FFs at 8x8.
Against dev `d77a8afd` measured the same way, this adoption's own share is +770 route LUTs, +462 LUTs at 1x1, and +2,185 LUTs and +769 FFs at 8x8; dev's own records passed against the ninth.
Those shares exceed the LUT tolerances and the 8x8 FF tolerance, so the gate refused all three endpoints; the [owner exception](https://github.com/kebag-logic/milan-fpga/issues/771#issuecomment-6333175429) accepts the adoption's area for now, and Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) addresses it.
Its findings section carries the per-donor 1x1 ledger the decision cites; every policy value stays unchanged.
The [eleventh](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-23-issues-632-and-764) records [#632](https://github.com/kebag-logic/milan-fpga/issues/632) and [#764](https://github.com/kebag-logic/milan-fpga/issues/764)'s media clock phase alignment at lane head `5282b8b6`, its merge of dev `e5b480a3`.
Dev `e5b480a3`'s synthesis inputs differ from the tenth's only in comment lines of three files, so the tenth measures dev's own design and the movement is this change's.
Against the tenth, its route moved by +500 LUTs, +376 FFs and +107 slices, with RAMB18 +2, DSP -1, WNS -0.055 ns and WHS -0.008 ns; both standalone records kept every figure.
The slice and RAMB18 growth exceed their tolerances, so the gate refused the route; the owner's [block-RAM exception](https://github.com/kebag-logic/milan-fpga/issues/632#issuecomment-6309313685) and its [extension to the LUT, FF and slice growth](https://github.com/kebag-logic/milan-fpga/pull/770#issuecomment-6357449062) accept this change's area for now, and Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) recovers it.
Its findings section carries the per-instance attribution; every policy value stays unchanged.
The [twelfth](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-28-processor-f65c8ff7) records [#799](https://github.com/kebag-logic/milan-fpga/issues/799)'s adoption of processor `f65c8ff7` (its #202, #205 and #206) with mailbox contract 2.3, at lane head `8b76de69` on dev `97aab1d0`.
Dev merged PRs #777, #778, #779 and #783 after the eleventh without a new record, so its differences are theirs and this adoption's together.
Against the eleventh, its route moved by +753 LUTs, +499 FFs and -55 slices, with RAM, DSP unchanged, WNS +0.204 ns and WHS +0.008 ns; the standalone records moved by +518 LUTs and +404 FFs at 1x1 and +1,689 LUTs and +1,562 FFs at 8x8.
Almost all of it is the processor's #202 logic: the move, its quarantine and the owed Leave, per source.
The LUT growth exceeds every endpoint's tolerance and the standalone FF growth both, so the gate refused all three endpoints; the [owner decision of 2026-10-28](https://github.com/kebag-logic/milan-fpga/issues/799#issuecomment-6460917634) accepts it, and Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) recovers it.
The same figures were measured before the lane's mailbox contract 2.3 change, which moved no figure; every policy value stays unchanged.
The [thirteenth](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-11-06-processor-92100657) records [#845](https://github.com/kebag-logic/milan-fpga/issues/845)'s adoption of processor `92100657` (its #212) on dev `87e9d03a`, with FPGA-gPTP `135afd04`.
The route and `ooc-1x1` are measured at lane commit `b16f0175`, `ooc-8x8` at `bf6c5a67`; no synthesis input differs between them.
Dev moved the gPTP pin and the processor pin after the twelfth without a new record, so its differences are theirs and this adoption's together.
Against the twelfth, its route moved by +517 LUTs, +875 FFs and +55 slices, with RAM and DSP unchanged, WNS -0.067 ns and WHS -0.024 ns; the standalone records moved by +650 LUTs and +530 FFs at 1x1 and +2,708 LUTs and +2,254 FFs at 8x8.
The gate refused all three endpoints; the [maintainer decision of 2026-11-06](https://github.com/kebag-logic/milan-fpga/issues/845#issuecomment-6689114981) accepts it, and Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) recovers it.
The record now names ExtraTimingOpt, the directive the gate selected; every policy value stays unchanged.
The [fourteenth](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-11-07-fpga-gptp-1616fc8f) re-records the route alone for [#843](https://github.com/kebag-logic/milan-fpga/issues/843)'s adoption of FPGA-gPTP `1616fc8f` on dev `1eb5289d`, with processor `92100657`; the standalone records stay the thirteenth's.
The route is measured at lane commit `a6d7cdf3`, the merge of dev `1eb5289d`.
Dev merged PRs #841 and #842 after the thirteenth without a new record, so its differences are theirs and this adoption's together.
Against the thirteenth, the route moved by +692 LUTs, +172 FFs, -1 slice and +2 DSPs, with RAM unchanged, WNS -0.131 ns and WHS 0.000 ns.
The gate refused the LUT and DSP growth; the same [maintainer decision](https://github.com/kebag-logic/milan-fpga/issues/843#issuecomment-6689115541) accepts it, and Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) recovers it.
The record now names AltSpreadLogic_high, the directive the gate selected; every policy value stays unchanged.
The [fifteenth](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-11-08-processor-044cb25f-with-fpga-gptp-1616fc8f) records [#851](https://github.com/kebag-logic/milan-fpga/issues/851)'s adoption of processor `044cb25f` (its #214) at lane commit `e44a4d20`, its merge of dev `0a75aa77`, with FPGA-gPTP `1616fc8f`: the first image with all four lab fixes.
From dev `0a75aa77` only the processor gitlink moves a synthesis input, so its differences are this adoption's alone.
Against the fourteenth, its route moved by +207 LUTs, +83 FFs and -5 slices, with RAM and DSP unchanged, WNS -0.032 ns and WHS +0.024 ns; the standalone records moved by +203 LUTs and +76 FFs at 1x1 and +184 LUTs and +80 FFs at 8x8.
The gate passed all three endpoints; all three are re-recorded so that the record measures the merged tree.
The record still names AltSpreadLogic_high, and every policy value stays unchanged.
The [sixteenth](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-11-09-the-control-frame-drop-count) records [#854](https://github.com/kebag-logic/milan-fpga/issues/854)'s control-frame drop count at lane commit `7a19f62b` on dev `ac0a01e3`, the live dev tip, with processor `044cb25f` and FPGA-gPTP `1616fc8f`.
From the fifteenth's commit `e44a4d20` to dev `ac0a01e3` no synthesis input moves, so its differences are this change's and the selected directive's.
Against the fifteenth, its route moved by +106 LUTs, +13 FFs and -9 slices, with RAM and DSP unchanged, WNS -0.044 ns and WHS -0.004 ns; at one directive, ExtraPostPlacementOpt, the route moved by +151 LUTs, +13 FFs and -28 slices and WNS rose by 0.054 ns.
Of those FFs the change carries +10, as measured out of context and at the wrapper; the other +3 is placement replication in the SoC, and at AltSpreadLogic_high the route moved by +10 FFs.
The standalone records moved by +10 LUTs and +10 FFs at both 1x1 and 8x8.
The gate passed all three endpoints; all three are re-recorded because the change moves the shipping image.
The record now names ExtraPostPlacementOpt, the directive the gate selected; every policy value stays unchanged.
The [seventeenth](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-11-11-processor-801ef228) records [#883](https://github.com/kebag-logic/milan-fpga/issues/883)'s adoption of processor `801ef228` at lane commit `a89802c8` on dev `46c971fa`: against the sixteenth the route moved by -73 LUTs, +121 FFs and +29 slices, and the gate passed all three endpoints.
The eighteenth, `732726660a`, re-records the route alone at the Mark II flip train's final head (#665), under its rulings as area debt on [#640](https://github.com/kebag-logic/milan-fpga/issues/640): 54,002 LUTs, 55,203 FFs, 15,849 slices, 71 RAMB36, 27 RAMB18 and 15 DSPs, ExtraTimingOpt selected at +0.194 / +0.017 ns; it has no findings section.
Dev then moved the image without a record (#1132). PR #988's merge `2509db68` brought two primitive moves: `b670b961`'s frame-size product in `KL_avtp_rx_monitor_ctx.sv` maps to two DSP48E1 (15 to 17), and `c4e6f7ed` (#948) stores the depacketizer's frame in one RAMB36 where its frame FIFO used a RAMB36 and a RAMB18 (27 to 26).
They are dev's, measured at #1112's commit `47184b3a` without A1: synthesis of `732726660a` lists the eighteenth's 15 DSPs and 27 RAMB18, and its cell list differs from `47184b3a`'s in exactly those four cells; the route of `47184b3a` reads 17 DSPs and 26 RAMB18 on all three directives.
The [nineteenth](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-12-24-the-control-lanes-frame-fifo) re-records the route alone for [#1115](https://github.com/kebag-logic/milan-fpga/issues/1115)'s control-lane frame FIFO (A1) at lane commit `43ae0ac5`, A1's second round; the standalone records stay the seventeenth's, since `KL_pp_shadow` does not change.
Against the eighteenth the route moved by +264 LUTs, +172 FFs, -1 slice, +1 RAMB36, -1 RAMB18 and +2 DSPs, WNS -0.112 ns and WHS -0.006 ns; the RAMB18 and DSP moves are dev's above.
Against `47184b3a` routed the same way, A1's own share is +230 to +325 LUTs, +91 to +96 FFs and -17 to 0 slices on each directive, and +1 RAMB36 on all three.
Synthesis moves +163 LUTs, A1's own cells: `ctl_tx_fifo`, 61 LUTs and one RAMB36, 53 LUTs in `reboot_ctrl`, and the `gptp_ctl_mux` boundary.
The gate refused the RAMB36 and DSP growth; the [manager disposition of 2026-12-24](#the-control-lanes-frame-fifo-2026-12-24) accepts A1's RAMB36, and the DSP and RAMB18 moves stay dev's (#1132).
The record names ExtraTimingOpt, the directive the gate selected; every policy value stays unchanged.

#### The control lane's frame FIFO, 2026-12-24

The zero RAMB36 tolerance makes A1's tile a gate failure under D7, so it needs a disposition; the manager gave one on 2026-12-24, for the tile and then for the LUT growth.
+1 RAMB36 for the frame FIFO is accepted under the 121.5-tile ceiling. A1 alone is +1 tile, 84.5 to 85.5 at 1x1; the record reads 85 because dev's RAMB18 -1 (#1132) takes half a tile back. The 8x8 routes read 102 tiles.
The reason: class A ranks first, and slices, not block RAM, bind the shipping route.
The same FIFO in LUT RAM needs about 92 SLICEMs where the route has 2 slices free.
The LUT growth the first round measured, 72 over the 500 tolerance, was accepted as synthesis spread; the second round's route moves +264 LUTs, inside the tolerance, and its synthesis moves only A1's own +163.
At 8x8 the first round's comparison, -1,966 LUTs, came from routes of `37a92515`, a tree before #1112's merge of dev without the soft-core SoC's CHI window, and is withdrawn; the second round's 8x8 routes, on the merged split SoC, read 102 tiles.
The DSP and RAMB18 moves are not A1's and are not accepted here: they are dev's, attributed above, and #1132 asks why the gate did not catch them.

The gate refuses, with exit 2, to compare across a tool or recipe change.
That covers the Vivado build, the device, the design and its state, every flow command and the standalone clock.
Identical inputs with different figures are refused the same way.
So a tool's mapping change is never reported as an architectural regression.
Such a change needs a new baseline, recorded with `record --write` and reviewed as a diff.
`check` exits 0 within tolerance, 1 for a material regression only, and 2 for every input it cannot judge.
That contract holds by construction rather than input by input.
Exit 1 comes from one place, the comparison with the baseline.
Everything after the arguments are read runs inside one barrier.
Any exception there, expected or not, prints `NOT COMPARABLE:` with its reason and exits 2, so no input reaches a traceback or exit 1.
Every printed line is printable ASCII: any other character of a name or value is written escaped, as `\ud800`.
Every number the gate reads goes through one of two converters.
A whole number must be 1 to 15 ASCII digits, so its float is exact and finite; a decimal's float must be finite.
That covers every report count, the slack, the half BRAM tile, the budget cells and every number in the baseline file.
An unreadable measurement exits 2.
That covers a count or slack in any other form, and a timing summary with no timed endpoint or without its endpoint columns.
It also covers a route status report that is missing or lacks exactly one routable-nets, fully-routed-nets and routing-errors row.
`check` and `check-baseline` read the baseline file through one validator before using any field.
A baseline file that is missing or not strict JSON exits 2.
Strict JSON here has no NaN, no Infinity and no repeated key, and every key is 1 to 128 of `A-Z a-z 0-9 _ . : / -`.
That holds for every key of the baseline, the keys inside its notes included, and of the measurement's image manifest, the keys of its entries included.
The one exception is a sub-block scope name, which may also hold a generate index's brackets, as Vivado names `u_pp/g_rx_pool[5].u_rx_slots`.
A field not of the recorded shape exits 2 too: the kind, the record's and identity's fields and types, the input digest, the figures, the sub-block scopes, or a policy value that is not a number.
`record --write` never writes a baseline that this validator would refuse.
A seeded generative test changes baselines and reports at random: every case must exit 0, 1 or 2 without a traceback, give its reason with 2, and exit 2 when it breaks a documented shape.
The self-test runs 500 cases on its fixtures; `--fuzz` runs any number on a real measurement directory.

### Where the gate runs

Hosted CI has no Vivado.
The fast workflow runs the gate's self-test, its mutant campaign and `check-baseline` (manager ruling).
Those need only Python, so no runner or tool is added.
`check-baseline` refuses a baseline edit that breaks its own policy or departs from the policy table above.
The classifier files this page as read by a gate, so a change to it alone still runs that step.

The measurement and `check` need Vivado, so they run in the manager's local bank.
The manager's merge bank runs it for every PR that changes RTL, the processor pin or the build recipe (manager ruling).
That is the route and the 1x1 standalone synthesis.

The bank also catches a predecessor that moved the image without recording its re-baseline ([manager ruling](https://github.com/kebag-logic/milan-fpga/issues/234#issuecomment-5972491855)).
The trigger is the merge result's delta from the recorded baseline, not the PR's own diff.
That baseline is the dev revision each endpoint's `measured` note names.
So the bank runs the comparison for any merge whose dev delta since that revision touches RTL, the processor pin or the build recipe.
That holds even when the PR itself changes none of them.
Growth the PR did not make is not charged to it.
Outside Mark II, the predecessor's growth is first recorded with attribution,
as issue [#234](https://github.com/kebag-logic/milan-fpga/issues/234) recorded PR [#634](https://github.com/kebag-logic/milan-fpga/issues/634)'s; the PR uses that record.
For Mark II, D7 instead retains the last gate record until M9.
Its ledger distinguishes predecessor movement from the current lane's delta.
Both the comparison and any regression remain visible.
This is the bank's rule, stated here; it adds no tooling.
Here a route took 39 to 56 minutes and a 1x1 standalone synthesis 15 to 24, sharing the host.
That bank run is the local half of [#234](https://github.com/kebag-logic/milan-fpga/issues/234)'s fourth criterion (manager ruling); CONTRIBUTING is unchanged here.

A Yosys-based hosted ratchet is not proposed.
[The Yosys gate's documentation](../../syn/yosys/README.md#the-cells-record) records a deliberate decision against a checked-in cell baseline.
Yosys LUT counts do not predict Vivado's, and Yosys reports no timing.
The hosted Yosys gate also synthesizes the wrapper at its module defaults, eight streams each way.
That is not the shipping shape.
