<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# milan_dp — the `milan_datapath` integration suite

`make` builds **fifteen elaborations** of `hdl/milan/milan_datapath.sv` (the vendor-neutral
Section A.9 wrapper the LiteX SoC instantiates) and runs a self-checking harness
against each. `make` exits non-zero if any leg fails; **gate on the exit code**,
never on grepping the log — a compile error prints no `FAIL` line at all.

The `sim_nxn` legs regenerate their descriptor image in a unique directory
under `TMPDIR` (falling back to `/tmp`) and remove it after a successful load.
Set `TMPDIR` to a filesystem with enough quota when review lanes run in
parallel. A failed generator deliberately leaves that directory and names its
log in the failure so the artifact can be inspected.

The twenty-two ordinary simulations use `sim_pool.py` after all model builds.
They include the #508 GET_STREAM_INFO checks in `obj_notify`,
the #443 render CSR checks in `obj_aclk`, and `obj_crflic`.
Focused build and mutation targets retain their existing recipes.
`SIM_JOBS=2` is the default; `SIM_JOBS=1` reproduces sequential execution.
Only these two values are accepted, independently of make flags.
Build recipes, gPTP prerequisites and render mutation phases remain unchanged.
The mutation driver starts only after every ordinary simulation succeeds.

`run` then invokes `make counters`: four temporary `stream_counters.py`
elaborations (shapes 1 and 8, `uncertain` and `frames-only`) under `TMPDIR`,
each printing `RESULT: PASS`.
See [the stream counter measurements](../../../docs/testing/726_STREAM_COUNTERS.md).

Nine `sim_nxn` legs write only unique `milan_nxn_*` scratch directories:
`obj_notify`, `obj_dynmap`, `obj_nxn`, `obj_nxndv`, `obj_nxn8`, `obj_nxn4c`,
then `obj_maprec8`, `obj_maprec4` and `obj_drain`.
Each writes `generator.log`, `image.bin`, `image.json`, and eleven builder files.
Those include the private `gen/adp_shape_defaults.svh` shape header.
`obj_dynmap`, `obj_maprec8`, `obj_maprec4` and `obj_drain` also write one
unique `milan_nvm_*` directory each: its saved-state window.
Timestamp and file-operation audits found no repository writes.
The other six legs write no data files.
All private write sets are disjoint; no exclusive marks remain.
Any two ordinary legs can overlap within the two-child limit.
Presence of `MILAN_COUNTER_FRAME_OUT` serializes the entire ordinary set.
This includes empty values and preserves the final writer's outcome.

Each child's complete stdout/stderr stays together under `obj_legs/`.
Captures, banners and commands replay in legacy order.
Failed, crashed or missing children fail the recipe.
SIGINT, SIGTERM and SIGHUP terminate and reap owned descendants.
Started children retain attributable partial logs; unstarted children are named.
The ordered transcript also stays in `obj_legs/replay.log`.
Blocked stdout never delays cancellation, descendant cleanup, or shutdown.
Cancellation writes only immediately available stdout bytes after cleanup.
Drain or inspect the disk transcript for any remaining output.
Normal runs replay every byte, including through pipes.
Linux subreaper support is required before any child starts.
Run one suite invocation per working directory.

```sh
make -C tb/verilator/milan_dp run SIM_JOBS=1 VERILATOR_JOBS=8
make -C tb/verilator/milan_dp run SIM_JOBS=2 VERILATOR_JOBS=8
timeout -k 60 900 python3 tb/verilator/milan_dp/test_sim_pool.py
timeout -k 60 900 python3 tb/verilator/milan_dp/test_sim_pool_backpressure.py
```

The runner tests use real processes with controlled shared writes.
They cover exclusion, independent overlap, order, failures and descendant cleanup.
They also check frame serialization, complete output and Makefile inventory.
The docs workflow runs both on every pull request (#720).
A leg added to `ORDINARY_CASES` joins `LEGACY_LEGS` too, or the Makefile arm fails by name.
A case without `CASE_OPTIONS_<case>` stops `make run` by name before a suite is built or run.
A runner that ends before a leg starts fails the waiting arm with its status and stderr.
The step bounds each run as the commands above do; the SIGTERM fails the arm or control without a verdict by name.
Backpressure controls execute both direct and actual Makefile paths.
The Makefile path runs the `run` recipe with `MAKE=true`, so its suites and builds do nothing.
They cover blocked copies, final flushes, signals, and exit races.
Their consumer stays blocked until shutdown and reaping are observed.
Normal draining checks binary output against the complete ordered transcript.
Runner diagnostics contribute no checks to `suite_tally.py`.

| objdir | harness | shape | what it is for |
|---|---|---|---|
| `obj_dir` | `sim_main.cpp` | `endstation_arty_current`, N=1 | CSR, fabric protocol/media RX/TX, PHC, CLKV, CRF, RMON, and link guard |
| `obj_nxn` | `sim_nxn.cpp` | `endstation_arty_4x4`, N=4 | the 0x800 window → real engines, per-stream routing, TRAP-1 |
| `obj_nxndv` | `sim_nxn.cpp` | arty_4x4 with a GENERATED divergent header (input row 1 declares the 96 kHz base) | the per-row format facts: every tracked config is row-uniform, so only this leg can prove the verdict base and reset GET answer are the ADDRESSED row's and not row 0's -- same channel count on both rows, so the base is the one discriminator. `gen_divergent_shape.py` emits the header and the bench expectations at build time, like `ltn_rom.hex` |
| `obj_nxn8` | `sim_nxn.cpp` | `endstation_ax7101_8x8`, N=8 | the AX 8×8 target, one mono cluster per input port (#584), dynamic output maps, and loopback lane: the loopback-on control beside `milan_dp_render`'s `ship8`, the shipping lane-off render parameters at the pins |
| `obj_nxn4c` | `sim_nxn.cpp` | `endstation_arty_4x4`, N=4, 4 wire channels | the shipping Arty shape (framer width ≠ shadow reset) |
| `obj_nolpf` | `sim_main.cpp` | `endstation_arty_current`, `LPF_P=0` | the spent area lever: no digital acceptance surface may move |
| `obj_prune` | `sim_prune.cpp` | all six tier-1 blocks pruned | the inert values are STRUCTURAL zeros, not not-armed-yet zeros; `SLIP_LB` (#390) is read behind listener 0 bound, fed well-formed AAF PDUs and then starved, so a built ring would count. The same section then establishes the lane the way the [register map](../../../docs/reference/REGISTER_MAP.md) instructs, and in that order: the whole `0x914` word is graded against the `0xDEADDEAD` not-a-measurement poison, and `CHMAP_SNAP[1]` valid with it, before any projection of it, because that poison projects to the same `{mask_valid, valid, fed}` = 1, 1, 0 this leg expects; behind those two grades the readback answers 1, 1, 0, so the zero is a measured absent lane, and a readback left un-armed fails this leg instead of passing it |
| `obj_ax1x1` | `sim_main.cpp` | `endstation_ax7101_1x1_tdm8`, direct option OFF | AX7101 geometry and media datapath coverage plus exact ownerless gPTP state; this verification elaboration is not a flashable product image |
| `obj_aclk` | `sim_aclk.cpp` | same ownerless option-OFF geometry, true 391/1591 `clk_audio` ratio | two phases (#74): INTERNAL with the align loop engaged (#629 A2-a: the plan's -10.64 ppm drift gone, zero junction slips, the loop and NCO gate engaged; the aligner left disengaged at INTERNAL is mutant 3 of [`milan_dp_mclk`](../milan_dp_mclk/README.md#mutants), whose INTERNAL row it must fail), then CRF selected - the grids aligned (|ppm| < 0.5, zero junction slips), the servo in ACQUIRE through the live select, both 4.4.4.3 `mr` triggers and the 10.4.3 negative; the #390 ring phases ride the same instrument: the loopback ring is fed at the physical rate (6 x 512 x 1591/391 = 12500 + 52/391 axis cycles per PDU, the cadence a peer disciplined to the same CRF produces) and, since #629's A2-a holds the pop grid on it at INTERNAL too, shows zero dups at INTERNAL over the window in which the -10.64 ppm plan would dup once per fed pair. The closed form of that window: the burst-vs-tick phase walks 52/391 cycle per PDU, so the first dup would come (P - phi) / (52/391) PDUs after a restart (P = 2083.33 cycles, phi = the offset of the burst's first beat after the preceding tick); the harness aims the restart burst's `tlast` 0.93 of a tick after a media tick (band 0.90 to 0.96), predicts that dup from the first beat and watches a window of 1.5 times the prediction. The same aim and window under CRF show zero too, a ONE-SIDED sensitivity: a pop grid faster than the push by more than 7 ppm dups inside the window, a slower one would need about 300 ppm to skip (the grids' own two-sided check is [CRF] abs(ppm) < 0.5). `SLIP_LB`/`SLIP_TDM` (`0x8D4`/`0x8D8`) read their taps after induced ring and TDM-junction slips, and `CHMAP_LOOP` reads `{mask_valid, valid, fed}` = 1, 1, 1 here, behind the same whole-word `0xDEADDEAD` and `CHMAP_SNAP[1]` valid grades - the fed half of the two-leg lane-establishment pair whose other half is `obj_prune` |
| `obj_notify` | `sim_nxn.cpp` (`NOTIFY_TIMED_TB`) | `endstation_ax7101_1x1_tdm8`, direct option OFF, `PP_TIM_DIV_US_P=1` + `PP_TIM_DIV_MS_P=100` | Milan 5.4.5 scheduler timing: the GET_COUNTERS one-second limit and 30–60 s departing-controller monitor; retained gPTP writes are graded inert and emit no notification. Then `[GSI]` (#508): every GET_STREAM_INFO field the processor owns, through real ACMP, MSRP and AECP transitions on both sinks, and (#790) an input's stream fields only while settled; its mutation campaign is `make gsi-mutants`. Then `[UNB]` (#653): an unbind of each locked sink, graded for wire order and the Table 5.6 pair; its campaign is `make unb-mutants`. Then `[AIDX]` (#883, processor #217, #858): READ_DESCRIPTOR(ENTITY) carries the available_index of the last ENTITY_AVAILABLE on the wire after three advertisements, 0 after ENTITY_DEPARTING, and 0 then 1 after the re-enable, every other octet the image's (IEEE 1722.1-2021 Table 7-2, 6.2.2.15); its planted arms are in `make gsi-mutants` |
| `obj_dynmap` | `sim_nxn.cpp` (`DYNMAP_DEFAULT_TB`), `dynmap_probes.vlt` | `endstation_ax7101_1x1_tdm8`, the `obj_ax1x1` geometry, direct option OFF | `[DYNMAP]` (#658): the power-on audio maps on STREAM_PORT_INPUT 0 and STREAM_PORT_OUTPUT 0, over the wire and in both crossbar RAMs; SET_STREAM_FORMAT under Milan 5.4.2.7; the output clip in the boot window; a restored 4-channel input format; the boot window's guard arms, each staged on its own clock. Then, on a fresh boot, `[762-DP]` (#762) on this shipping geometry, with the elaborated parameters logged. Then `[MAPREC]` (#637): the channel-map records written and restored across a planted power cycle, the EMPTY list in both directions included. Then `[VOLATILE]` (#70): the lock, the registered-controller list and IDENTIFY, each proved set first, do not survive a planted power cycle (Milan v1.2 5.3.4.1, 5.3.4.2, 5.3.12). Its planted controls are `make dynmap-mutants`; see [the section below](#the-658-power-on-audio-maps-obj_dynmap) |
| `obj_maprec8` | `sim_nxn.cpp` (`MAPREC_MP_TB`), `dynmap_probes.vlt` | `endstation_ax7101_8x8`, eight dynamic output ports, direct option OFF | `[MAPREC]` (#637) across ports: a stream channel moved between output ports in both port orders and around a cycle, saved by the writer and restored, graded on GET_AUDIO_MAP, every key's owner and cluster, and the capture RAM; keys two records claim; a refused put-back that rolls every map back; PP_STAT's composed verdicts |
| `obj_maprec4` | `sim_nxn.cpp` (`MAPREC_MP_TB`), `dynmap_probes.vlt` | `endstation_arty_4x4`, four dynamic input ports, direct option OFF | `[MAPREC]` (#637) across ports: the first and last input ports' records and an emptied port between them, saved and restored, graded on GET_AUDIO_MAP, the stores and the render RAM; the last port's put-back under a restored 2-channel format |
| `obj_drain` | `sim_nxn.cpp` (`MAPREC_DRAIN_TB`), `dynmap_probes.vlt`, `drain_probes.vlt` | `endstation_ax7101_1x1_tdm8`, the `obj_ax1x1` geometry, direct option OFF, a 2 MHz fabric clock with no millisecond compressed | `[DRAIN]` (#1154): a write the map writer abandons before its last byte, ended by `KL_nvm_backend`'s starved-write bound once the memory has answered, and held for ever when the memory never answers; and a REBOOT during such a write and after its give-up; see [the section below](#the-write-the-map-writer-abandons-obj_drain-1154) |
| `obj_crflic` | `sim_crf_licence.cpp` | `endstation_ax7101_1x1_tdm8`, direct option OFF, the processor and `KL_maap` millisecond on one 100-cycle grid, a 2000 ms Table 5.4 interval | #530: nothing is emitted before a Listener Ready, the CRF and AAF gates require ACTIVE AND their per-source real grant every cycle (#551); changed-TSpec refusal keeps both licences closed with processor #112, and a bound CRF talker keeps its Talker Advertise through the Run B per-type LeaveAll exchange; and `[TSPEC]` (#774) grades every Talker Advertise the DUT declares against its own source's Milan v1.2 Table 4.4 TSpec and the AVTPDU that source emits; and `[ONEVEC]` (#851, processor #214) that every MSRP and MVRP MRPDU the DUT sends carries each attribute value at most once; and `[MRPAPP]` and `[MVRPLA]` (#883, processor #216) that a declaration sends New on two transmissions and then the Join its Registrar gives, and that with every declaration withdrawn MVRP still sends a LeaveAll every 9.5 to 15.5 s; its mutation campaign is `make crflic-mutants` |
| `obj_tspec8` | `sim_crf_licence.cpp` (`TSPEC_ONLY_TB`) | `endstation_ax7101_8x8`, eight AAF talkers of 8 wire channels and the CRF Media Clock Output, the `obj_crflic` compressed grid | #774: `[TSPEC]` alone on the largest shape. Every source is probed once, MAAP grants nine addresses, and each of the nine sources' Talker Advertise values must carry its own format's Table 4.4 TSpec: 217 for each AAF talker, 29 for the CRF output, MaxIntervalFrames 1. Its planted control is in `make crflic-mutants` |
| `obj_sidmove` | `sim_sid_move.cpp`, `sidmove_probes.vlt` | `endstation_ax7101_1x1_tdm8`, the shipping shape, AAF talker 0 and the CRF Media Clock Output, the `obj_crflic` compressed grid | processor #202: a peer takes the claimed MAAP block while the sources stream; each declaring source moves to a new Stream ID at its grant, and the AVTP stream_id on the wire, the PROBE_TX answer, GET_STREAM_INFO selector 2 and the Talker Advertise name each source's published `src_stream_id_o` before the move and after it. `make sidmove` runs it alone |
| `obj_sidmove8` | `sim_sid_move.cpp`, `sidmove_probes.vlt` | `endstation_ax7101_8x8`, AAF talkers 0 and 1, talker 1's TCTX unique ID named, the same grid | processor #202 as above on the 8x8 shape: the processor's published ID outranks a named TCTX unique ID on the wire. `make sidmove8` runs it alone |
| `obj_qseam`, `obj_qseam8` | `sim_query_seam.cpp` | `endstation_ax7101_1x1_tdm8` and `endstation_ax7101_8x8`, `CTRL_SPLIT_P = 1`, the datapath as the top | the four control windows at their seam, clock by clock: each beat's value and wait with the selector moved on the accepting edge, a link edge's counter-change event, the GET_AVB_INFO snapshot, the map edit's claims, beats and read-back maps on each port kind, software's write to a map around an edit, and the window digest a move compares |
| `obj_qseamgm` | `sim_query_seam.cpp`, `qseam_gptp_peer.hpp` | `endstation_ax7101_1x1_tdm8`, `CTRL_SPLIT_P = 1`, the gPTP plane on at the `gptp` leg's 2 MHz model, a link peer | the same windows across one grandmaster change: GET_AS_PATH, the GET_AVB_INFO and GET_AS_PATH change pulses, the AVB_INTERFACE event's grandmaster term and GPTP_GM_CHANGED |
| `obj_refusals` | none: the elaboration must fail | `gen_uneven_shapes.py`'s 3 AAF listeners beside 4 talkers, and its 4 listeners beside 3 talkers, on 4 streams; `endstation_arty_4x4` with a deadline of the saved maps at 2001 ms: the writer's in both placements, the restore's two in the split one; two divisions of the audio MMCM; `gen_short_widths.py`'s two copies of `KL_chan_maps`, each with one bit too few | the two row guards of `milan_datapath` (`gen_guard_aaf_sink_rows`, `gen_guard_aaf_source_rows`) and its guard of the MMCM's division; those of `KL_chan_maps`: of the saved maps' numbers (`g_amr_shape_check`), and of the bits that an output map's place stores for its owner and its cluster (`g_amap_owner_check`, `g_amap_cluster_check`): each build is refused, and by its guard's own message. `make run-refusals` |
| `obj_bootsa` | `sim_boot_sa.cpp`, `bootsa_probes.vlt`, `gen_boot_fw.py` | the `obj_gmstep` elaboration, product-default `endstation_ax7101_1x1_tdm8` with fabric gPTP at 2 MHz, its gPTP program generated for the config's station MAC | #839: from reset, through `milan_init()`'s own stage order and the firmware's own `configure_fabric()` and `entity_advertise()`, every frame at the MAC boundary carries the station MAC as its source address, up to and past the first ENTITY_AVAILABLE; see [the section below](#the-839-station-mac-from-reset-obj_bootsa). Its planted controls are `make bootsa-mutants` |
| `obj_gptp` | `sim_gptp.cpp` | product-default `endstation_ax7101_1x1_tdm8`, fabric gPTP at 2 MHz | selected-peer Pdelay/Announce/Sync publication through CSR and AECP; GM-switch AVB_INTERFACE/CLOCK_DOMAIN counters and dirty notifications; per-descriptor one-second suppression and pending release; AAF+CRF `tu` wire propagation; bounded PathTrace, coherent cutover, and inert legacy writes; FPGA-gPTP #94: asCapable falls at a link loss, when LINK_CTRL[0] withdraws the link and when the link guard loses the receive clock, a link loss inside the Pdelay_Req cease ends it, and the countdown exit is unchanged; #843: every Announce the DUT sends as grandmaster carries clockAccuracy `0x22`, from an image made through the builder's options for this config |
| `obj_gptplat` | `sim_gptp.cpp` | the `obj_gptp` elaboration with unequal ingress/egress latency corrections, running the `endstation_arty_current` config's image (`gptp_lat_ucode.hex`) | #358: each reconstructed timestamp moves by its own correction; #843: every Announce the DUT sends as grandmaster carries the Arty's clockAccuracy `0xFE` |
| `obj_gmstep` | `sim_gmstep.cpp` | the `obj_gptp` elaboration, product-default `endstation_ax7101_1x1_tdm8` with fabric gPTP at 2 MHz | #387/#602/#632: a 1.5 s PHC step under CRF selection asserts `tu`, and the presentation stage refuses and counts the PDUs stamped across the step, with no render re-base and unchanged `mr` and MEDIA_RESET; source-change and CRF propagation controls still toggle `mr`; the [`milan_dp_gm_steps`](../milan_dp_gm_steps) suite runs it: its `gmstep_mutants.py` plants five controls in the sweep and its `make gmstep-mutants` the whole inventory |

The separate `milan_dp_gptp` suite reuses this Makefile's physical recipe:

| objdir | harness | shape | what it is for |
|---|---|---|---|
| `obj_ax1x1gptp` | `sim_ax1x1gptp.cpp` | AX7101 1x1 TDM8, gPTP ON, the [contract clock](../../../docs/integration/BAREMETAL_FIRMWARE.md#build-contract) | Physical timer cadence, independent scheduled peer, eight-channel diagnostic loopback, loss/recovery/reset and stalls |

## Contents

- **[First AX7101 1x1 eight-channel run](#first-ax7101-1x1-eight-channel-run)** -- Run the focused datapath baseline and identify its coverage limits.
- **[AX7101 1x1 eight-channel gPTP physical-rate run](#ax7101-1x1-eight-channel-gptp-physical-rate-run)** -- Run combined clocks, peer exchange, and diagnostic audio checks.
- **[The #530 CRF talker licence leg (obj_crflic)](#the-530-crf-talker-licence-leg-obj_crflic)** -- The compressed-time leg that reproduces the Run B CRF bursts and early emission, what each phase proves, the failing arms, and the current per-AVTPDU FRAMES_TX law
- **[The #508 GET_STREAM_INFO seam (the GSI section of obj_notify)](#the-508-get_stream_info-seam-the-gsi-section-of-obj_notify)** -- The four Stream Input fields the processor now owns, the transitions the timed leg drives through real wiring, its mutants, and the boot walk every binding harness starts
- **[The #653 unbind order and Table 5.6 pair (the UNB section of obj_notify)](#the-653-unbind-order-and-table-56-pair-the-unb-section-of-obj_notify)** -- An unbind of each locked input, graded for the response-before-push order and the Table 5.6 pair, with its trace and its mutants
- **[The #858 ENTITY available_index (the AIDX section of obj_notify)](#the-858-entity-available_index-the-aidx-section-of-obj_notify)** -- READ_DESCRIPTOR(ENTITY)'s available_index against the last ENTITY_AVAILABLE on the wire, through advertisements, a departure and a re-enable, with its four planted arms
- **[The #658 power-on audio maps (obj_dynmap)](#the-658-power-on-audio-maps-obj_dynmap)** -- The power-on maps on both ports, Milan 5.4.2.7 on a format change, the boot-window clip, a restored format and the window's guard arms, with the leg's planted controls.
- **[The split placement's control path (obj_split, #665)](#the-split-placements-control-path-obj_split-665)** -- KL_mbx through KL_mbx_cdc to the CTRL_SPLIT_P = 1 datapath, end to end, with its planted defects and its make -j8 gate from a clean tree
- **[The answer windows at their seam (obj_qseam, obj_qseam8, obj_qseamgm)](#the-answer-windows-at-their-seam-obj_qseam-obj_qseam8-obj_qseamgm)** -- The split datapath's control windows driven clock by clock as the all-fabric processor drives them: every beat's value and wait, a link edge's counter-change event, the GET_AVB_INFO snapshot, the map edit's claims, beats and stored maps on each port kind, software's write to a map on every clock around an edit that opens, is refused, gives up or commits, a grandmaster change with the gPTP plane on, the window digest a move compares, and ninety-two planted defects
- **[The two-placement simulation (obj_twin_\*, #665)](#the-two-placement-simulation-obj_twin_-665)** -- One stimulus on the all-fabric and the split datapath, the split with its own firmware, compared protocol by protocol, with its ledger and owed rows, its per-half grades, twenty-one plants and what it finds
- **[The split build's SRP transmit path (obj_srptx, #867)](#the-split-builds-srp-transmit-path-obj_srptx-867)** -- lwSRP's MRPDUs from the SRP ring to the MAC in the split build: their form, source address and timer spacing, a held MAC, the #608 stop, the licence at the policer and the stream frames' stream_id, with the egress error per MRP timer, twenty-seven plants, four controls, two off-grid controls and thirteen code mutants
- **[The split image's audio maps on the render store (obj_twin_maps, #923)](#the-split-images-audio-maps-on-the-render-store-obj_twin_maps-923)** -- The platform firmware's ADD and REMOVE_AUDIO_MAPPINGS on the render map store through the EDIT window, the format verdict that follows them, a saved map restored at the next boot, and the planted defect #923 found
- **[One stream bound to several Stream Inputs on the split half (obj_twin8_\*, #948)](#one-stream-bound-to-several-stream-inputs-on-the-split-half-obj_twin8_-948)** -- The split half at the 8x8 shape with its own firmware: a controller binds two, then three Stream Inputs to one peer talker's stream over ACMP and unbinds one, each bound input counting and receiving every PDU, and the planted defect #948 found
- **[The #839 station MAC from reset (obj_bootsa)](#the-839-station-mac-from-reset-obj_bootsa)** -- The boot leg that drives the firmware's own boot order and grades every frame's source address up to and past the first ENTITY_AVAILABLE, the early-enable boots that hold MAAP, AAF and CRF, the octet comparison across the stamp, what it does not grade, and its twelve planted controls
- **[The #972 link from reset (obj_linkreset_\*)](#the-972-link-from-reset-obj_linkreset_)** -- The split datapath at 1x1/1if and 8x8/1if from reset with the PHY's link retained: no frame before the firmware's publication, the gPTP plane's frames after it, a refused boot that sends nothing, and a planted reset at link up caught
- **[The #1032 speed switch (obj_linkreset_\*)](#the-1032-speed-switch-obj_linkreset_)** -- The plane's pair in force and the shadow's ingress correction after each published speed, the shape held across a link-down, and seven plants.
- **[The #1137 lower-frame gate through a link-guard reset (obj_linkreset_gate1x1)](#the-1137-lower-frame-gate-through-a-link-guard-reset-obj_linkreset_gate1x1)** -- The MAC's lower-frame gate held closed through both phases of the guard's reset and a full control lane, every held frame leaving after it, no lost frame or stall reported, and three plants.
- **[GM step re-base leg (#387)](#gm-step-re-base-leg-387)** -- A grandmaster change that steps the PHC under CRF selection, graded against the #387 render and #602 restart decisions, with negative controls
- **[2026-08-13 — the control plane was SUBSTITUTED, and this suite was rewritten around it](#2026-08-13--the-control-plane-was-substituted-and-this-suite-was-rewritten-around-it)** -- What the legacy-plane deletion did to this suite: which checks were repointed to the protocol processor's class-D face and the 0x920 window, and which were deleted because their subject no longer exists
- **[The device answers AECP now — and what this suite can and cannot see of it](#the-device-answers-aecp-now--and-what-this-suite-can-and-cannot-see-of-it)** -- What the AECP µCPU answers, why every leg here starts with no descriptor memory and AECP held until the restore, and the dynamic-output-map capability that the substitution cost
- **[Check counts, before and after](#check-counts-before-and-after)** -- Per-leg check totals, with every row that was not re-measured after the last edit marked as such rather than projected
- **[Render phase records from the mutation controls](#render-phase-records-from-the-mutation-controls)** -- The record the render mutation arm prints around each build and run it already makes: the fields, the fixed case labels, and the limits that keep it an observation rather than a result
- **[Rules this suite is held to](#rules-this-suite-is-held-to)** -- The standing contract: gate on exit codes, never repoint a check to a structural zero without naming it as one, and never leave a check that passes vacuously
- **[The name map of the channel maps](#the-name-map-of-the-channel-maps)** -- Each inner name's path under `u_chan_maps`, for the proof of the move and the probe-path check

## First AX7101 1x1 eight-channel run

Run from the repository root:

```sh
git submodule update --init third_party/verilog-axis protocol-processor gptp-processor
make -C tb/verilator/milan_dp ax1x1 VERILATOR_JOBS=2
```

This selects the existing `obj_ax1x1` elaboration only.
The complete `make` sweep still includes the identical leg.

| Parameter | Selected baseline |
|---|---|
| Entity configuration | `endstation_ax7101_1x1_tdm8` |
| AAF streams | One talker and one listener |
| Wire channels | Eight |
| Audio interface | TDM8 master |
| Loopback lane | Enabled |
| I2S playback / render LPF | Disabled |
| Fabric gPTP | Disabled; ownerless verification boundary |
| Datapath frequency parameter | Default 100 MHz, not deployment's 50 MHz |
| Audio clocks | Toggled with the datapath, not the physical audio ratio |
| Harness | Unchanged `sim_main.cpp` assertions |

`VERILATOR_JOBS=2` limits compilation to two jobs.
It does not change simulation parameters or assertions.

Check the command's exit status and assertion summary.
Preserve every printed `SKIP`, `GAP`, and guarded-check count.
Excluded checks are not passes.

This is a first datapath baseline, not product qualification.
It excludes physical LiteEth/GMII behavior and CPU/DDR execution.
The [suite boundaries](../../../docs/testing/SIMULATION.md) explain those distinctions.

The separate `make gptp` target exercises fabric gPTP ownership.
It does not select this complete eight-channel/TDM8 parameter set.
The combined physical-rate leg below supplies separate evidence.

## AX7101 1x1 eight-channel gPTP physical-rate run

Run the focused leg with bounded compilation:

```sh
make -C tb/verilator/milan_dp ax1x1gptp VERILATOR_JOBS=4
```

The maintained DUT boundary is milan_datapath's AXI-Lite and MAC packet interfaces.
LiteEth/PHY, CPU/DDR, physical clock primitives and hardware compliance are not covered by this task.

The target elaborates one AAF stream in each direction.
Both streams carry eight channels.
TDM8 master and the backed loopback remain enabled.
I2S playback and render LPF remain pruned.
CSR shape words must both equal `0x48010002`.
Packet lengths and channel fields are checked separately.

| Model | Behavior |
|---|---|
| Milan and PHC | 50 MHz aliases; nominal PHC increment 20 ns |
| Audio and TDM | Plan A, 782/1591 of Milan; 24,575,738.529 Hz |
| Auxiliary phase clock | Explicit 200 MHz; four rising edges per Milan cycle |
| Phase quantization | Audio edges rounded upward onto 10 ns half-cycles; auxiliary edges every 2.5 ns |
| Reset | Both resets asserted together for 64 Milan cycles; release before the next falling edge; clocks continue |
| TDM master | FSYNC cadence and captured-pair counters measured; serial input silent |
| Peer clock | Independent 125 MHz timestamp edges; 10 us epoch offset; no drift |
| Peer link | 320 ns each direction; 20 us residence; independent event timestamps |
| Packet interface | Exact keep/last; RX beats every 80 ns; PTP ingress reservations; TX handshake collection |
| Response memory | Ordered 592-byte store for AECP gPTP getters |
| Descriptor memory | Builder-generated AEM image; 12-cycle initial read latency |
| Auxiliary feedback | MMCM locked; DRP/phase acknowledgments idle; INTERNAL media selection |
| Peer AAF talker | Six samples per PDU, one PDU per 3,072 audio-clock rising edges: it follows the DUT's INTERNAL media clock (#656) |
| Ethernet liveness | Synthetic receive/transmit clock toggles |

The ROM is separately generated as `gptp_ax1x1_ucode.hex`.
Generation uses `--clk-hz 50000000`, station MAC, and priority1.
The generator uses that frequency for its servo gains.
The engine timer independently receives the same frequency.
No gPTP or protocol-processor timers are compressed.
Boot Pdelay waits 1.2 seconds; requests repeat each second.
Sync/Follow_Up repeats every 125 milliseconds.
Announce repeats each second, initially phased at 250 milliseconds.
Sync loss waits beyond the real 375 ms timeout.
Peer loss includes the fifth unanswered request interval.
Recovery and reset reacquisition retain the original timers.

The peer timestamps scheduled arrival and departure events.
It never reads PHC to construct its timestamps.
Its delay oracle uses actual accepted packet event times.
The comparison allows 28 ns for timestamp quantization only.
This allowance contains no physical calibration correction.

Audio uses diagnostic provisioning through documented CSR windows.
`AAF_CTRL[1]` bypasses talker admission.
The listener stream override and capture-map window select loopback.
This run is **not licensed end-to-end streaming evidence**.
The closed admission gate is checked before enabling bypass.

The peer talker follows the DUT's media clock.
It sends one six-sample PDU per 3,072 rising edges of the modeled audio clock.
Since #629's A2-a the grid aligner holds the packet grid on that clock's FSYNC at INTERNAL.
The loopback queue fills from the received PDUs and drains on the packet grid.
A talker paced on the axis clock runs 10.64 ppm faster than that grid.
The queue then drops one sample every 1.958 s and counts it at `SLIP_LB`.
That honest slip between two clocks failed the order checks below (#656).
No duplicate or gap is the expectation only for a talker on the DUT's media clock.

Incoming PCM32 encodes channel identity and a monotonic sample index.
All eight returned channels must match that supplied ramp.
Packet sequence must remain continuous. Sample order advances by one
outside a declared settle recentre's exact consecutive events. Each output
may carry that action in at most two consecutive PDUs, starting with the
PDU containing its first action event. Other events in those PDUs and all
events outside them remain strictly ordered, with no grace interval and
unchanged loopback slip counters. The full-side declaration drops every
excess event above the pre-PDU target of five; the empty side repeats the
missing events, at most five.
Within that span the wire checker requires the exact declared repeat or gap,
including startup lock and reset reacquisition
([ruling](https://github.com/kebag-logic/milan-fpga/issues/645#issuecomment-5990646410)).
The expected step uses the declared eleven-event target less six arriving
events and the first pair's fill before the decision beat. Read-only capture
observations carry that expectation to the emitted PDU; observed audio and
the DUT's hold/drop controls do not define the allowance. Each decision
prints its step in events and both loopback slip counters. The checker
requires unchanged counters and rejects a nonconsecutive action or a step
extending into a third PDU. The six-phase capture regression also exercises
two outputs with enable offsets 0 through 5 ticks and plants a nonconsecutive
repeat, a third-PDU leak and an extra repeat outside the action.
Acquisition, healthy streaming, stalls, loss, recovery, and reset are graded.
Stable phases also compare outgoing uncertainty with public state.
CSR and AECP getters must expose consistent GM/parent/delay/PathTrace.
Identity reads consume both halves of each CSR snapshot, including reset checks.
AECP status must report successful descriptor validation.
Short responses retain Ethernet minimum-frame padding.
Final cumulative assertions include traffic between named audio windows.
Warm-up payload and transition-state comparisons are explicitly excluded.
Every exclusion prints `NOT RUN` and contributes no pass.
Cumulative assertions require their own executed comparisons.
Per-window order, sequence, and uncertainty assertions require new comparisons.
Earlier traffic cannot supply evidence for a later silent window.
Without comparisons, each prints an explicit uncounted omission.
Payload, sample-order, and packet-sequence counters are independent.
Reset restarts ordering history, preserving cumulative comparison counts.
A missing AEM image aborts before the first cycle.
Only its setup failure counts; no audio assertion passes.
The separate suite also grades this setup failure automatically.
Two admission controls exercise initial silence and silence after traffic.
Each silent window retains activity/payload failures and uncounted comparison omissions.
Peer-delay and arrival comparisons require an accepted response in the current reset epoch.
Cadence checks require two requests; stall comparisons require observed stalled beats.
Their missing prerequisites produce explicit, uncounted omissions.

The separate suite also runs two ordering controls through the real wire
checker. The first incoming PDU generated after the decision output PDU
repeats one sample's predecessor; its observed errors must be outside every
decision PDU.
The other leaves the real recentre unchanged but declares one fewer repeat,
so the measured step is larger than its allowance. Both must fail the
ordering assertion with valid channel payloads and packet sequence; unrelated
assertions must stay clean. Their expected nonzero DUT verdicts remain in
separate logs. The control driver returns zero only when both defects are
caught at the required PDU location.

For independent runs after one compilation:

```sh
make -j16 -C tb/verilator/milan_dp ax1x1gptp-build VERILATOR_JOBS=4
python3 tb/verilator/milan_dp_gptp/verify_recentres.py --jobs 2
```

Physical omissions include MAC buffers, preamble, FCS, and PHY timing.
Issue #360 remains outside this packet-interface simulation.
Other omissions: CPU/DDR execution, NVM, and ACMP/SRP admission.
Analog audio, pad delays, PLL lock transients, and metastability are absent.
Oscillator drift, jitter, and MMCM actuation are absent.
Physical rendering, CRF recovery, and multiple-responder cease are untested.
No hardware compliance claim follows from this run.

The negative control corrupts peer residence and one audio channel:

```sh
cd tb/verilator/milan_dp
sha256sum obj_ax1x1gptp/Vmilan_dp_ax1x1gptp gptp_ax1x1_ucode.hex obj_ax1x1gptp/aemi.bin
/usr/bin/time -f 'wall_clock_seconds=%e process_exit_status=%x' \
  ./obj_ax1x1gptp/Vmilan_dp_ax1x1gptp --negative-control
```

Expected: nonzero exit, peer-delay failure, and audio-payload failure.
The switch defaults off and changes no RTL or ROM.
It stops after the first real Pdelay exchange.
Later acquisition, loss/reset/stall arms are explicitly unexecuted.
Negative-control results never enter the broad sweep's passing count.
The 2026-09-07 control measured 27 checks and 3 expected failures, exit 1.
It took 192.37 wall seconds; all five later phases stayed uncounted.
The peer-delay assertion and both payload assertions detected corruption.

The focused compilation limit is at most four jobs.
Smaller positive `VERILATOR_JOBS` values remain available.

The original fixed-window scenario spans 18.443565400 simulated seconds over 922178270 cycles.
The opt-in extended target retains those windows and adds 3.5 s.
Of these, 2.5 s are the settling under the peer.
One second is the longer wait for the lost peer, up to its fifth missed answer.
The default now ends transition windows upon observed public state.
Polling uses AXI-Lite every simulated millisecond.
Each reached transition gets another millisecond for packet/publication settling.
Audio monitoring continues throughout polling and between named windows.
No physical clock, protocol timer, or comparison threshold changes.

| Phase | Required span and stopping condition |
|---|---|
| Geometry and initial audio | Clock measurement takes about 3.4 ms. Payload warm-up excludes 10 ms. The 20 ms audio window covers 160 PDUs and 960 samples. |
| First Pdelay | Boot request occurs at 1.2 s. Inspection follows its response and Follow_Up, before the second request. |
| Acquisition and public getters | Second exchange occurs at 2.2 s. Announce and Sync/Follow_Up select the GM at 2.25 s. Stop on the selected GM, with CLKV synchronised and `tu` still held. Then compare GM/parent/delay/path through CSR and AECP; each audio PDU from the first getter to 1 ms after the last answer carries `tu`, at least seven of them. Original 1.8 s window remains the failure bound. |
| Backpressure | Wait for the next DUT Pdelay at 3.2 s. Every transmitted frame stalls for 64 cycles. Stop after a stalled PTP frame, then settle its response. The polling bound permits one unchanged Pdelay interval; the cadence tolerance remains unchanged. Every outgoing PDU carries `tu`. |
| Settling under the peer | The new GM keeps `tu` at 1 for 2 to 2.25 s after its last step of the PHC. Stop when CLKV clears it, within 2.5 s, then compare the public state again. |
| Healthy audio | Twenty milliseconds compares all eight channels, ordering, and certain `tu`, under the peer's GM. |
| Sync loss | Last selected Sync expires after 375 ms. Loss starts after the last Sync, leaving about 300 ms. That expiry makes this station grandmaster. Stop on that public grandmaster state; the original 450 ms failure bound remains. |
| Peer loss | Five unanswered request intervals must finish. After the successful 4.2 s request, these finish around 10.2 s. Stop only after public loss and the sixth unanswered request. The combined loss deadline is 6.05 s. The change to the own role holds `tu` for 2 to 2.25 s; both edges are timed. Audio remains graded, with certain `tu` after that. |
| Recovery | Two fresh exchanges and selected Announce/Sync are required. Stop on the selected GM within the original 3 s bound, with `tu` held. Then grade 20 ms of audio that carries `tu`. |
| Reset | Assert both resets during active traffic. Warm-reset public health can return after one exchange. Continue through two completed exchanges, at 1.2/2.2 s, to grade the reset epoch's one-second cadence. Require the selected GM within 3 s, with `tu` held, then grade 20 ms of audio that carries `tu`. The closing transmit-flag phase ends with `tu` clear. |

The five missed intervals prevent a 600-second default run.
Acquisition, recovery, and reset also require real Pdelay exchanges.
The trimmed scenario requires 17.693807440 simulated seconds over 884690372 cycles.
The closing transmit-flag phase adds three simulated seconds.
This station takes the grandmaster role 375 ms after the last Sync.
Its `tu` then clears within 2.25 s, so three seconds hold both.
Consequently, the physical leg runs separately from the default sweep:

```sh
VERILATOR_JOBS=4 scripts/run_all_suites.sh /tmp/physical-logs --physical-gptp
make -C tb/verilator/milan_dp_gptp VERILATOR_JOBS=4
```

The wrapper calls the focused recipe and accounting regressions.
The physical harness contributes 157 checks.
Ten of them grade the transmitted flag words against Table 11-4.
Setup-abort contributes six; two no-TX controls contribute twenty.
The missing-response control contributes fourteen additional accounting checks.
It preserves real unanswered requests and their failed response/publication assertions.
The two controls of the recentre comparison contribute fourteen more.
The unchanged acquisition deadline expires before the acquired-publication check.
First-exchange, arrival and delay comparisons remain uncounted without an accepted response.
Its separate deadline is 10800 seconds, including compilation.
The four-core `ubuntu-24.04` job permits 210 minutes, including toolchain setup.
Per-suite deadlines follow the [workflow policy table](../../../docs/testing/CI_WORKFLOWS.md#exhaustive-validation).
[The #673 ruling](https://github.com/kebag-logic/milan-fpga/issues/673#issuecomment-6015726285) records the current increases.
The [workflow policy](../../../docs/testing/CI_WORKFLOWS.md) assigns nightly and manual execution.
Physical regressions are therefore caught nightly, outside the PR aggregate.
Expiry still reports TIMEOUT/UNKNOWN and exits nonzero.

The former 2400-second hosted budget expired on 2026-09-07.
Its twelve shard companions passed; the physical result remained unknown.
The reference machine needed approximately 2080 simulation seconds.
It uses an AMD EPYC 9554P with 128 logical CPUs.
That established a hosted/local ratio above approximately 1.15.
The killed run supplied no finite upper bound.
The scheduling decision used that conservative, unbounded end.
It did not treat the lower bound as a prediction.

Round-three measurements used Verilator 5.050 on 2026-09-07.
Each experiment was confined to four distinct logical CPUs.
Each allocation also ran one CPU-bound SHA-256 background worker.
Experiments used separate build directories and disjoint CPU allocations.
Every build used four compilation jobs.
All three tabulated models ran completely.

| Build configuration | Fresh build and run | Simulation only | Checks / failures |
|---|---:|---:|---:|
| Baseline, single thread, `-O2` | 2079.57 s | 2058.94 s | 127 / 0 |
| Verilator `-O3`, model/runtime C++ `-O3`, `--threads 1` | 2024.43 s | 2002.53 s | 127 / 0 |
| Same optimization, `--threads 3 --threads-max-mtasks 3` | 2050.32 s | 2027.80 s | 127 / 0 |

The three-thread build's coarse partition schedules all work serially.
The user harness retains Verilator's `OPT_FAST` default, `-Os`.
These measured flags do not set every translation unit to `-O3`.
It proves equivalent output, without demonstrating parallel acceleration.
Unrestricted parallel and intermediate partition trials were stopped as impractical.
Those incomplete trials provide no passing coverage or equivalence verdict.
The shipped recipe therefore selects the faster single-threaded optimization.
It improves complete local runtime by 2.65 percent.

All three completed simulation transcripts are byte-identical.
Their SHA-256 is `15e5f27266e8c56a28122492282012dbc4d6361a2b360780742321485886bdad`.
They retained 649624822 cycles and 12.992496440 simulated seconds.
Their payload/order/sequence comparison counts were 4981392/622672/103937.
Every publication value, phase, and assertion result was identical across them.

The killed hosted workload divided by the measured baseline exceeds 1.15408.
The optimistic optimized projection therefore exceeds 2336.36 seconds.
The interval has no finite upper bound.
A 30-percent margin would require at most 1680 seconds.
Even its optimistic end misses that target substantially.
The conservative, unbounded end therefore requires decision branch 2.
The new nightly deadline remains an operational limit awaiting hosted evidence.

The 2026-09-11 remeasurement covers the 16.992496440-second scenario.
It used Verilator 5.052, four compilation jobs, and four confined logical CPUs under background load.
The fresh build, physical run, and accounting controls took 3303.16 wall seconds.
The physical simulation alone took 2774.55 seconds for 16.992496440 simulated seconds.
The whole suite therefore used 61 percent of its 5400-second deadline locally.
Three hosted nightly runs of the previous scenario completed on 2026-09-08, 2026-09-10 and 2026-09-11.
Their whole suites took 2730.79, 4021.27 and 4091.59 seconds.
The two slower runs' physical simulations took 3208.32 and 3261.56 seconds.
Hosted simulation therefore took up to 1.58 times the 2058.94-second local baseline.
The projection scales the slowest hosted run.
Scaling its simulation by the cycle ratio 849624822/649624822 projects 4265.7 seconds.
The 830-second hosted remainder covers the build, image generation, and three accounting controls.
That remainder does not scale with the span.
The projected hosted suite time is therefore about 5096 seconds, 94 percent of the deadline.
Scaling by the measured local slowdown of 1.3476 instead projects about 5225 seconds, 97 percent.
The 5400-second deadline therefore still holds on projection, with a margin between 3 and 6 percent.
The 120-minute job keeps more than 30 minutes of margin on the same projection.
That margin is smaller than the 50 percent spread between the fastest and slowest hosted runs.

FPGA-gPTP #90 moved the asCapable loss to the fifth lost response.
The scenario then spanned one more Pdelay interval, 899637137 cycles.
Its two projections were 5347 and 5484 seconds.
The hosted record already showed one 5400.003-second timeout of this suite.
[#803](https://github.com/kebag-logic/milan-fpga/issues/803) therefore raised the deadline to 6900 seconds and the job to 145 minutes.

Two hosted runs of that scenario are known, both at `9f6eea14`.
On 2026-12-30 the suite passed in 5597 seconds.
Its physical simulation took 4465.75 of them.
On 2026-12-29 the suite was cut at 6900 seconds, after at least 17.25 of 17.99 simulated seconds.
Its simulation was therefore up to 1.60 times slower, about 7140 seconds in all.
At that ratio its whole suite would have taken about 8900 seconds.
[#1385](https://github.com/kebag-logic/milan-fpga/issues/1385) therefore raised the deadline to 10800 seconds and the job to 210 minutes.
The job keeps its 30 minutes for toolchain setup and evidence upload.

#1335 changed the phases, and the current scenario spans 884690372 cycles.
By the cycle ratio, the two machines would take 5523 and about 8800 seconds.
That is 51 and 82 percent of the deadline.

The original spans remain explicitly available:

```sh
make -C tb/verilator/milan_dp ax1x1gptp-extended VERILATOR_JOBS=4
# Equivalent entry from the separate suite:
make -C tb/verilator/milan_dp_gptp extended
```

Extended mode retains every original fixed-duration audio window.
The last extended run on record is of 2026-12-30: 157 checks, 0 failures.
It spanned 21.943645840 simulated seconds over 1097182292 cycles.
Both modes execute the same assertions and comparison thresholds.
The new elapsed-interval assertion also checks five unanswered Pdelay intervals.
Extended mode is excluded from the default sweep.

The normal log includes simulated duration and counted verdicts.
The recipe records wall duration, process status, and SHA-256 hashes.
Each phase has a bounded simulated deadline.
Transport timeout aborts print the remaining unexecuted scope.

The explicit physical driver runs this leg once through `milan_dp_gptp`.
The `milan_dp` default retains its fifteen legs.
`suite_tally.py` reads its separate physical-rate summary.
It also counts 40 setup, audio and missing-response accounting checks.
`suite_shards.py` selects `milan_dp_gptp` only through `--physical-gptp`.
The nightly/manual job runs that selection without sharding.
On GitHub the historical `milan_dp` directory runs as four `--ci-pieces` legs (#737).
Each leg, `milan_dp__0` to `milan_dp__3`, runs on its own worker.
Before #737 it ran alone on the last hosted worker (#444).
The existing `gptp` compressed smoke remains separately counted.
The option-OFF and fractional-audio legs retain their original models.

## The #530 CRF talker licence leg (`obj_crflic`)

Issue #530 records what the #117 silicon Run B measured on the AX7101 1x1
TDM8 image's CRF Media Clock Output. Two items were defects and the third
was a counter question:

1. **A bound CRF talker ended its own bursts.** The bench AVB switch applies
   a received LeaveAll per attribute type (802.1Q-2014 10.7.5.20 NOTE). The
   DUT's LeaveAll MRPDU flagged only its Domain message, so the switch never
   re-declared its Listener after it. The processor also re-aged the Listener
   registration at every flagged VectorHeader of the switch's own LeaveAll
   MRPDU. Once the 15 s PROBE_TX window had closed (Milan v1.2 4.3.3.1) the DA
   gate closed and the DUT withdrew its Talker Advertise. The protocol
   processor fixed both halves at pin `09f9bf38` (its issue 106).
2. **Emission began before a reservation existed.** Every talker gate read
   the processor's raw admission verdict, which the declaration alone raises,
   instead of its ACTIVE: Talker Advertise declared, a Listener Ready or Ready
   Failed registered, admitted (Milan v1.2 5.3.7.3). `milan_datapath` now
   requires `pp_cd_srp_active_w` AND `pp_cd_srp_sr_admitted_w` (#551).
3. **FRAMES_TX read 16 against 34,061 PDUs.** This historical result
   reflects the superseded interval interpretation.
   See [the current packet law](#frames_tx-counts-each-transmitted-avtpdu).

`sim_crf_licence.cpp` elaborates `endstation_ax7101_1x1_tdm8`, where the CRF
output is source uid 1. The processor's millisecond and `KL_maap`'s
millisecond sit on one 100-cycle grid (the `pp_shadow` recipe), and the Table
5.4 observation interval is 2000 of those milliseconds. The CRF grid is not
compressed: it runs off `clk_audio`, one PDU every 49,152 cycles (491.52
compressed ms). The leg writes the firmware boot values the #117 image
wrote (`AAF_CTRL` `0x00020001`, `LWSRP_CTRL` `0x13`, `MAAP_CTRL` `0x201`,
`CRFT_CTRL` `0x3`) and plays the two Run B peers:

- **The listener** probes a source, retries 4 s after a
  TALKER_DEST_MAC_FAIL answer and re-probes 0.5 s after a Talker Advertise
  Leave.
- **The switch port** declares Listener Ready 40 ms after the listener's
  successful probe. It re-declares, 2 ms after a DUT LeaveAll, only the
  attribute types that LeaveAll flags. It sends its own LeaveAll 9.99 s after
  each DUT LeaveAll, in the capture's layout: Listener JoinMt first, then the
  Domain, then LeaveAll-only Talker Advertise and Talker Failed vectors. It
  withdraws its Listener 2 ms after a Talker Advertise Leave.

The licence, both sources' ACTIVE, raw verdict, DA gate and Talker
Advertise state are sampled on every cycle.

| phase | what it proves |
|---|---|
| `[A]` | Run B's opening: both first probes go while `KL_maap` is still probing, so both are refused whatever the phase of the processor's 100 ms DA retry round; MAAP grants, the DUT declares Talker Advertise and is admitted, and no Listener Ready exists. No CRF or AAF PDU leaves, `CRFT_COUNT` stays 0 and `CRFT_CTRL[6]`/`[7]` read 0 (item 2). |
| `[B]` | The first Listener Ready opens each gate on the cycle ACTIVE rises. Every CRF PDU is C-tagged {PCP 3, VID 2} with the stream {MAC, uid 1} and the MAAP DA. |
| `[B2]` | The AAF closing edge: a withdrawn Listener closes the AAF gate on the cycle ACTIVE falls, while the talker still declares and is admitted. |
| `[C]` | Item 1: 76 s bound across at least three DUT and three switch LeaveAll MRPDUs, the last 45 s or more held by the registration alone. No self-Leave, no licence drop, and no gap over 1.5 CRF periods. Every DUT LeaveAll flags all four MSRP attribute types. Each switch LeaveAll restarts the DUT's leavealltimer (802.1Q-2014 Table 10-5 rLA!, processor issue 108, since processor pin `b2db3a97`): every DUT LeaveAll comes at least 10 s after the switch's preceding one, which is why the phase holds three of each rather than five. |
| `[D]` | A registered Asking Failed closes the licence; Ready Failed reopens it. |
| `[E]` | The unbind: the licence closes when the Listener registration ends, inside a fresh probe window, not when the window closes (Run B's last burst ran 9.95 s past its unbind). |
| `[F]` | FRAMES_TX follows wire AVTPDUs since STREAM_START, allowing one in-flight completion. The next STREAM_START resets it to the new run. |
| `[G]` | Each source and admission phase, with the same TSpec preloaded: an oversized re-declaration raises optimistic ACTIVE but receives no real grant. No licence edge, STREAM_START/STREAM_STOP pair, per-run counter reset or PDU follows. |
| `[H]` | Matching admitted re-declarations stream and reset the per-run counters. Logs measure ACTIVE-to-licence latency for each source and admission phase. |
| `[I]` | A refused 20,000-byte TSpec follows an admissible 224-byte TSpec. Both sources and phases require no licence, counter pair, reset or PDU. This is a required default pass with processor #112. |
| `[J]` | The reverse TSpec change admits 224 bytes after 20,000 bytes. Both sources and phases must stream; logs re-measure ACTIVE-to-licence latency. |
| `[TSPEC]` | #774, after `[E]` and before the staged TSpecs of `[G]`: every Talker Advertise value the DUT sent for each source carries that source's Milan v1.2 4.3.3.2 Table 4.4 TSpec (IEEE 802.1Q-2018 35.2.2.8.4): 24 x 8 + 24 + 1 = 217 for the AAF talker, 28 + 1 = 29 for the CRF output, MaxIntervalFrames 1. A packed vector's value n carries FirstValue's TSpec, since incrementing touches only the Unique ID and the destination address (35.2.2.8). Each MaxFrameSize is also the longest AVTPDU that source emitted plus one octet. |
| `[INV]` | Every cycle: CRF equals ACTIVE AND its real grant. AAF never opens without both terms. |
| `[ONEVEC]` | Processor #214, adopted by #851: every MSRP and MVRP MRPDU the DUT sends over the whole run carries each attribute value in at most one VectorAttribute. IEEE 802.1Q-2022 10.7.7 keeps one Applicant per value, and a VectorAttribute is an event for every value of its range (10.7.5.13 c), 10.8.2.10.1). Each value is expanded by its type's increment: the StreamID's Unique ID for Talker Advertise, Talker Failed and Listener (35.2.2.8 a)), SRclassID and SRclassPriority for the Domain (35.2.2.9), the VID for MVRP (11.2.3.1.7); a Listener value declared Ignore is skipped (35.2.2.7.2 a)). The section's own walk reads both applications' Message layouts, and the run must carry MRPDUs of both. |
| `[MVRPLA]` | Processor #216, adopted by #883 (#857), after `[E]` and before `[G]`: the listeners and the switch fall silent, the last probe window closes, every DA gate closes and every Talker Advertise is withdrawn, and the last user's leave sends VID 2 Lv (IEEE 802.1Q-2018 Table 10-3 Lv!). With nothing declared the MVRP LeaveAll state machine runs on: at least two MVRP LeaveAll MRPDUs follow the Lv, each 9.5 to 15.5 s after the one before (10.7.9, Table 10-5; Milan v1.2 Table 4.3), none overdue at the phase's end, and no MVRP message after the Lv declares a VID. MSRP, declaring the Domain alone, is held to the same LeaveAll bounds. No peer LeaveAll restarts either timer in this phase. |
| `[MRPAPP]` | Processor #216, adopted by #883 (#860), over the whole run: a declaration's first two messages are New and its third is the Join the Registrar gives (IEEE 802.1Q-2018 Table 10-3: VN tx! sN, AN tx! sN, then QA or AA by note 8; 10.7.6.3). The Domain, declared from LINK_UP and registered by the switch's Domain at boot, sends New, New, JoinIn. MVRP VID 2, joined by the first Talker Advertise, and each source's first Talker Advertise send New, New, JoinMt, since no peer registers either. No MVRP JoinIn and no Talker Advertise JoinIn appears in the whole run. Before #216 the Domain and VID 2 sent one New, and VID 2 a JoinIn with its Registrar MT. |

**Refused re-declaration fixture (#551).**
`crflic_probes.vlt` exposes captured SRP service request registers.
The harness stages a pending DECLARE/WITHDRAW_TALKER tuple at that boundary.
The processor executes it on the next clock.
No admission result, registrar, optimistic flag or licence is forced.
An actual MAC Listener Ready frame supplies the registering event.
Its measured decoder delay aligns it immediately after re-declaration.
The replay must reproduce that timing and raise optimistic ACTIVE.

An oversized 20,000-byte TSpec exceeds the real admission ceiling.
Cases `[G]` and `[H]` preload the graded TSpec.
Cases `[I]` and `[J]` change it; all four run by default.
`[TSPEC]` reads no declaration from `[G]` on, so these staged TSpecs are not graded as the source's own.
Withdrawal clears its grant before each case starts.
Both source indexes run at both phases of the two-cycle round.
Nonzero counter seeds distinguish preservation from an unnoticed reset.
Previous frames and observation intervals finish before those seeds apply.
Each case refreshes its genuine ACMP/MAAP declaration window.
The media clocks continue through several packet periods.
Matching admitted cases use a 224-byte TSpec and must stream.
This is boundary staging, not an end-to-end controller timing claim.

The processor now evaluates the current TSpec before granting admission.
Every declaration clears its source's grant until that evaluation completes.
A round that meets any pending declaration publishes nothing.
Other grants, the slope sum and over-limit retain their published values.
This follows [processor #112](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/112), adopted through #508.

The former `--unwarmed-refusal` opt-in is now unconditional.
The same command remains usable after building `crflic`:

```sh
cd tb/verilator/milan_dp
./obj_crflic/Vmilan_dp_crflic --unwarmed-refusal
```

The default and explicit invocations run the same cases.
Every assertion remains mandatory; any failure returns exit status 1.
The first declaration after reset is outside this arm's coverage.

Measured ACTIVE-to-licence latency at processor pin `990f9652`, in admission-clock cycles:

| TSpec history | Source | Round phase 0 | Round phase 1 |
|---|---|---|---|
| Same (224 to 224 bytes) | AAF source 0 | 5 | 5 |
| Same (224 to 224 bytes) | CRF source 1 | 3 | 5 |
| Changed (20,000 to 224 bytes) | AAF source 0 | 5 | 5 |
| Changed (20,000 to 224 bytes) | CRF source 1 | 3 | 5 |

The fixture uses a 100 MHz admission clock: 30--50 ns.
At 50 MHz, those cycles represent 60--100 ns.
Both histories fit the asserted bound of three two-source admission rounds.
The ordinary Listener Ready cases add zero cycles.
These measurements cover this two-source shape, not every supported geometry.
The optimistic window counts three published admission rounds.
Discarded rounds do not age it while a declaration remains pending.

**Failing arms.** The #530 rows retain their dated evidence.
The #551 campaign additionally removes each real-grant term.



| arm | how | result |
|---|---|---|
| the licence mutants | `make crflic-mutants`: each consumer reads raw admission, removing ACTIVE | Three named checks must fail; the clean leg must pass. |
| the real-grant mutants (#551) | Same command: every gate, CRF alone, or AAF source 0 alone reads ACTIVE without its real grant | Each refused-source licence check must fail. |
| talker 0's TSpec on every source (#774) | Same command: `KL_pp_shadow` gets `{ACMP_SRC_C{tctx_maxf_w[0]}}`, the integration before #774, built once as `obj_crflic` and once as `obj_tspec8` | On both shapes "CRF TSpec MaxFrameSize is Milan v1.2 Table 4.4's 28 + 1" must fail; each clean leg must pass. |
| the encoder never merges (#851, processor #214; both layers since #883) | Same command: in a copy of the processor's `hdl/` tree, `KL_srp_top.sv`'s intake takes every push twice and `KL_srp_encoder.sv`'s `sr_hit_w` is tied to 0, so every value pushed goes out twice, the processor's own `push-twice-encoder-appends` arm; built as `obj_crflic` with `PP_DIR` overridden. At #851 the encoder alone was planted. Since processor #216 each Applicant decides one message per tx! and no value is handed over twice in one window, so that arm alone passes the leg (measured at the #883 pins, 0 values doubled) | "no DUT MRPDU carries one attribute value in two VectorAttributes" must fail. |
| the Domain declared at LINK_UP in AN (#883, processor #216) | Same command: in a copy of the processor's `hdl/` tree, `KL_srp_domain.sv` enters AN instead of VN at LINK_UP, so one New goes out, as before #216 | "MSRP Domain {class A, 3, VID 2}: message 2 is New again (AN tx!: sN)" must fail. |
| a VID's first join in AN (#883, processor #216) | Same command: `KL_srp_vlan.sv`'s New! row goes straight to AN | "MVRP VID 2: message 2 is New again (AN tx!: sN)" must fail. |
| every VID Join encoded JoinIn (#883, processor #216) | Same command: `KL_srp_vlan.sv` encodes each message with its Registrar read as IN | "no MVRP JoinIn in the whole run: no VID was ever registered (10.7.6.3)" must fail. |
| an MVRP drain that needs a pending VID (#883, processor #216) | Same command: `KL_srp_encoder.sv` starts an MVRP drain only with a VID pending, so a LeaveAll with nothing declared never leaves | "MVRP, nothing declared: at least two LeaveAll MRPDUs after the withdrawal" must fail. |
| the MSRP leavealltimer's expiry lost (#883, the processor's `leaveall-expiry-lost` arm) | Same command: `KL_srp_top.sv` drops the MSRP LeaveAll slot's expiry, so MSRP sends no LeaveAll of its own | "MSRP, the Domain alone: at least two LeaveAll MRPDUs after the withdrawal" must fail. |
| processor `044cb25f` and FPGA-gPTP `1616fc8f`, the pins before #883 | Local control only: a scratch clone of the lane with both submodules checked out at those pins builds this leg with the #883 harness | 7 of 458 fail: the three `[MVRPLA]` MVRP checks (no MVRP LeaveAll after the withdrawal), the Domain's and VID 2's second message (each `0 1 1`: one New, then JoinIn), VID 2's third, and 185 VID JoinIns in the run. The Talker Advertise rows pass at both pins. At the #883 pins the same harness passes 458 of 458 |
| the pre-#112 processor `7a47f578` | Local control only: temporarily repin the existing submodule, build the same leg in a fresh directory, run once, then restore the pin of record | 34 failures total: 28 `[I]` assertions and 6 `[J]` admitted-case timing checks. In `[I]`, both sources at both phases pulse a grant/licence, add STREAM_START/STREAM_STOP and reset all three seeded counters. The same fixture passed at `990f9652`, the measurement pin. |
| the gate reverted | the first mutant, run as the reproduction before the fix | 23 of 85 fail, the Run B item 2 signature: the licence opens at 1770.38 ms, 1.34 ms after the first probe and before its TALKER_DEST_MAC_FAIL answer at 1772.00 ms; the first CRF PDU leaves at 1966.30 ms, 3.85 s before the first Listener Ready; and the licence never closes again, through Asking Failed and the unbind |
| processor pin `424c688f` | by hand, one of the two arms that need a second processor checkout: `git -C protocol-processor checkout 424c688f`, `make crflic CRFLIC_MDIR=obj_crflic_oldpin`, then restore the pin | 17 of 85 fail, the Run B item 1 signature: every DUT LeaveAll flags only the Domain. ACTIVE and the licence fall six times by the end of `[C]`, each 5.0 s after a LeaveAll that aged the Listener registration with no re-declaration. The DUT withdraws its Talker Advertise four times: once at a registration loss 5.0 s after a switch LeaveAll, three times 15.1 s after the listener's latest probe, as Run B's bursts ended |
| the previous processor pin `d352bbaa` | by hand, the other: `git -C protocol-processor checkout d352bbaa`, `make crflic CRFLIC_MDIR=obj_crflic_prevpin`, then restore the pin | 1 of 416 fails, the restart check: a received LeaveAll does not restart the timer at that pin, so `[C]` holds five DUT and five switch LeaveAll MRPDUs and the soonest DUT LeaveAll comes 2,210 ms after the switch's (10,210 ms at `b2db3a97`) |

The mutants remain an explicit campaign outside the default sweep.
Six additional elaborations exercise both missing-term failure modes.
The normal licence leg remains part of the default sweep.

**What it cannot show.** The switch's timing is modelled from the Run B
capture: its LeaveAll 9.99 s after each DUT LeaveAll. A switch with a fixed
LeaveAll period is not modelled. Since processor pin `b2db3a97` this
station's leavealltimer restarts on a received LeaveAll (processor docs 10
section 6.5, its issue 108), and `[C]` measures that lag, not the draw's
upper bound. The silicon rerun of #530 is the acceptance.

### FRAMES_TX counts each transmitted AVTPDU

The [2026-10-12 ruling](https://github.com/kebag-logic/milan-fpga/issues/726#issuecomment-6125741685)
supersedes the original interval interpretation.
IEEE 1722.1-2021 7.4.42.2.5 Table 7.159 defines the packet total.
`KL_talker_diag_ctx` counts every transmitted AVTPDU, with 32-bit wrap.
Milan Table 5.4 still supplies the reset at each start.
MEDIA_RESET and TIMESTAMP_UNCERTAIN retain their observation intervals.

Run B's recorded 16 counts and 34,061 PDUs remain historical evidence.
Those measurements describe the old implementation.
The current `[F]` checks compare FRAMES_TX against wire PDUs.
They allow one completion still in flight.
After restart, only the new run's packets count.
`CRFT_COUNT` remains the transmitter's independent PDU total at `0x764`.
The `tkdiag` and stream-counter fixtures cover reset and wrap.

## The #508 GET_STREAM_INFO seam (the GSI section of `obj_notify`)

Since processor pin `a8f8ce81` the processor owns four Stream Input fields.
Its top answers them from its own state:

| Field | Milan clause | State owner | Selector | Response bytes |
|---|---|---|---|---|
| `probing_status`, `acmp_status` | 5.3.8.6 | listener record, committed | 7, internal | `@76` (frame 90) |
| `msrp_failure_code` | 5.3.8.8 | SRP registrar | 4, byte `[15:8]` replaced | `@58` (frame 72) |
| `msrp_failure_bridge_id` | 5.3.8.8 | SRP registrar, gated on FAILED | 5, internal | `@60..@67` (frame 74..81) |

The processor never asks `milan_datapath` for selectors 5 and 7 of a Stream Input.
So the datapath answers neither, and leaves the selector 4 byte zero.
Its old bound/settled approximation and its zero bridge id are deleted.
The validity flags stay the datapath's: `MSRP_FAILURE_VALID`, `REGISTERING_FAILED`, `BOUND`.

Since processor pin `f65c8ff7` (processor #206, #790) the processor also gates
three of the datapath's Stream Input words on its committed probing status.
While it is not PROBING_COMPLETED, selector 0 has STREAM_ID_VALID,
STREAM_DEST_MAC_VALID and STREAM_VLAN_ID_VALID (`0x52000000`) cleared, and
selector 2 and selector 4 `[63:16]` answer 0 (Milan v1.2 5.4.2.10.1, Table 5.9).
The datapath's own rule, bound and a nonzero stream_id in the binding view,
is wider: the view keeps a stream's identity from settle to unbind. G11
grades the answer the wire carries.

`[GSI]` runs at the end of the timed leg, on the AX 1x1 shape.
Its two sinks are the AAF input (0) and the CRF input (1).
The section owns both MAC ports, so no frame is lost between waits.
Controllers A and B register for notifications first.

The adopted pin `0922e434` includes processor PR 115.
It adds a notification for a latency-only Talker refresh.
No existing notify or `[GSI]` check drives that isolated transition.
`gsi_talker_failed()` always sends accumulated latency 500000 ns.
G5 changes latency alongside initial registration and FailureInformation.
Those events coalesce into the single notification G5 already checks.
G6 repeats that latency unchanged; G7 changes FailureInformation alone.
The earlier notify phases inject no registering Talker attribute.
Their notification expectations therefore need no adaptation.
The processor's response tests own isolated latency-change coverage.

| Phase | What happens on the wire | Graded |
|---|---|---|
| G0 | nothing bound | both sinks DISABLED; STREAM_INPUT 2 answers NO_SUCH_DESCRIPTOR with the zero cdl-68 body |
| G1 | BIND_RX sink 0; the talker never answers | ACTIVE with `acmp_status` 0 at once; the duplicate probe pushes nothing |
| G2 | the second probe times out; sink 1's probe is refused | sink 0 ACTIVE/7 (LISTENER_TALKER_TIMEOUT), sink 1 ACTIVE/3 (TALKER_DEST_MAC_FAIL) |
| G3 | each retry expires; no talker was discovered | both PASSIVE, `acmp_status` 0, no new probe |
| G4 | UNBIND_RX sink 0, then fresh binds with answered probes | DISABLED, ACTIVE, then COMPLETED with the talker's stream_id |
| G5 | the bridge declares Talker Failed on each stream | code and 64-bit bridge id per sink, distinct values, flags set |
| G6 | the same Talker Failed, refreshed | no push |
| G7 | sink 1's FailureInformation changes | one push for sink 1, new values; sink 0 untouched |
| G8 | sink 0's Talker Failed is withdrawn | exactly two pushes per controller: registrar withdrawal, then settlement teardown; both PASSIVE with cleared failure fields; sink 1 quiet |
| G9 | STOP_STREAMING(sink 1) from A | B gets STOP_STREAMING, A does not; A and B each get one GET_STREAM_INFO for sink 1, carrying STREAMING_WAIT (processor #192) |
| G10 | a reset | both sinks DISABLED with nothing carried |
| G11 | #790, after the reset: BIND_RX sink 0; its probe answered; 10 s with no Talker attribute registered and the talker never discovered (TMR_NO_TK, Milan v1.2 5.5.3.5.36); UNBIND_RX | the three Table 5.9 flags and stream_id, stream_dest_mac and stream_vlan_id: clear and zero while ACTIVE before the first answer, the talker's while COMPLETED, clear and zero while PASSIVE with the settled stream still in the binding view, clear and zero once unbound |

Each named change pushes one GET_STREAM_INFO to each controller.
G8 has two changes, producing exactly two pushes per controller.
The first follows `srp_evt_tk_unreg_w`: the registrar withdraws its attribute.
The second follows `lstn_gsi_changed_r`: settlement tears down to PASSIVE.
Both trigger `protocol_processor_top.stri_events` at the adopted pin.
Both responses carry PASSIVE, zero ACMP status, and cleared failures.
The first already sees teardown because response gathers read live.
See [F06.13, field lineage](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/blob/990f96526bb89356c963a260ebbdcf2a77e6623a/docs/architecture/06_aecp_engine.md#fig-06-lineage) and [F05.5, settlement detail](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/blob/990f96526bb89356c963a260ebbdcf2a77e6623a/docs/architecture/05_acmp_engine.md#fig-05-settled).
G8 grades both ordered responses to each controller against that state.
Both bodies equal the subsequent solicited answer; sink 1 stays quiet.
Acceptance 2 names PASSIVE after a bind.
The processor reads Milan 5.5.3.5.3 and 5.5.3.5.29 as ACTIVE first.
A bind probes at once, and PASSIVE follows an unanswered probe's retry.
G1 and G3 grade that order (processor issue 43, PR 111).

**Failing arms.** `make gsi-mutants` runs `gsi_mutants.py`.
It plants each defect in a copy of the processor tree or the datapath.
The submodule checkout is never edited.
Measured on 2026-09-25 UTC: the clean leg passes 380/380 checks.

| Mutant | Named check that fails | Failures |
|---|---|---|
| the processor ties the bridge id to zero | G5 sink 0 `msrp_failure_bridge_id` | 7 of 380 |
| selector 5 goes back to the datapath, which answers zero | G5 sink 0 `msrp_failure_bridge_id` | 7 of 380 |
| the processor ties the failure code to zero | G5 sink 0 `msrp_failure_code` | 7 of 380 |
| the failure-code byte is left to the datapath | G5 sink 1 `msrp_failure_code` | 7 of 380 |
| the processor ties probing/ACMP status to zero | G2 sink 0 `acmp_status` | 21 of 380 |
| the processor reads the other sink's owners | G5 sink 0 beside the other sink, bridge id | 42 of 380 |
| the datapath's bound/settled approximation returns | G1 sink 0 `probing_status` | 14 of 380 |
| the processor duplicates withdrawal after 4096 cycles | G8 sink 0 unsolicited GET_STREAM_INFO count to A | 2 of 396 |

The duplicate also fails the exact count to B.
It replays `srp_evt_tk_unreg_w` after the legitimate pushes drain.
A simultaneous duplicate would coalesce, providing no extra push.

The #632 rows grade the presentation offset (Milan v1.2 5.4.2.9, 5.4.2.10.2).
An AAF output reads back its offset as set; the CRF output reads it applied.
Measured on 2026-10-22 UTC at processor pin `93fb0b2d`, which carries the stored-offset gate (processor PR #199).
The clean leg passes 461/461 checks.

| Mutant | Named check that fails | Failures |
|---|---|---|
| the push gate compares with GET_STREAM_INFO's word again | `[NOTIFY]` SET_STREAM_INFO CRF step 3 | 3 of 461 |
| GET_STREAM_INFO reads the CRF output's offset as set | `[NOTIFY]` SET_STREAM_INFO CRF step 2, the offset applied | 3 of 461 |
| GET_STREAM_INFO reads every output's offset rounded | `[NOTIFY]` SET_STREAM_INFO step 2, the offset as set | 3 of 461 |

The mutant's two extra responses receive the same content checks.
That adds sixteen checks to its run.

The #790 rows plant processor #206's settled gate open in the processor copy.
Measured on 2026-10-27 UTC at processor pin `f65c8ff7`.
The clean leg passes 499/499 checks, and every row above is still caught by its named check.
Three of them fail more checks, because G11's four answers carry fields those defects also break.
Tying probing/ACMP status to zero fails 24, reading the other sink's owners 50, and the old approximation 16.

| Mutant | Named check that fails | Failures |
|---|---|---|
| selectors 0, 2 and 4 pass through while unsettled | G11 sink 0 back in PROBING_PASSIVE, the stale ID: `stream_id` is zero | 3 of 499 |
| selector 0's three flags pass through | the same case: the three flags clear | 1 of 499 |
| selector 4's `stream_dest_mac` passes through | the same case: `stream_dest_mac` is zero | 1 of 499 |

The whole pass-through fails the stale case alone: the flags, `stream_id` and `stream_dest_mac`.
Before the first answer and once unbound, the binding view holds no stream.
So the datapath's own rule already reads unsettled there.
Selector 6's VLAN stays the processor's in every row.

The campaign runs explicitly: after the clean leg, thirteen mutant elaborations and fourteen mutant runs.
The microcode row runs the clean build with its own ROM.

**Every harness that binds a sink starts the restore walk.**
Since the same pin, the processor holds its ACMP listener from reset.
It releases it when the NVM binding walk ends.
`PP_CTRL[1]` starts that walk, as the firmware's `nvm_boot()` does.
`sim_main`, `sim_nxn`, `sim_aclk` and `milan_dp_render` now set it at boot.
Without it the 1x1 leg fails 24 checks: no sink ever probes.

**Every harness that sends AECP starts it too.** Since processor pin
`d352bbaa` AECP is also held from reset until the D3 walk after the binding
walk reaches its terminal, and that walk proves the AEM image first.
`gmstep`, `gptp`, `gptp-lat` and `ax1x1gptp` serve the image from reset and
start the walk before their first AECP command, each grading it COMPLETE
(`PP_STAT` done 1, CLOSED 0). The image-less legs (`sim_main`'s main, `nolpf`
and `ax1x1`, and `aclk`) serve no image, so their walk ends CLOSED
(`PP_STAT[16]`, busy 0, done 0, fail 1, D3 cause 7): the listener is released
and AECP stays held, and each leg grades that terminal. The `sim_nxn` legs
start the walk once the descriptor memory answers (the firmware's order), and
`milan_dp_render` waits out one commit-to-pin bound before T8 collects,
because the D3 walk moves that leg against the frame grid.

## The #653 unbind order and Table 5.6 pair (the UNB section of `obj_notify`)

Issue #653 reports a counters push that left before its UNBIND_RX response.
`[UNB]` runs that unbind at the end of the timed leg, after `[GSI]`.
It uses the same ports, on the AAF input (0) and the CRF input (1).
For each input it does the following:

1. registers controllers A and B;
2. binds from A, answers the PROBE_TX and locks the input off clean PDUs;
3. keeps the talker streaming through the unbind;
4. waits until the row has pushed nothing for one second;
5. unbinds from A, then waits past both 100 ms silence timeouts.

Step 4 opens the GET_COUNTERS limiter, so only the order can hold a push back.
Milan v1.2 5.3.8.10 counts the unbind as one MEDIA_UNLOCKED, never a STREAM_INTERRUPTED.
Table 5.6 then reads MEDIA_LOCKED = MEDIA_UNLOCKED: not synchronized.

| Check | Graded |
|---|---|
| U1 | the UNBIND_RX response is SUCCESS |
| U2 | a push reporting the unlock reaches each controller, and every such push leaves after the response |
| U3 | the source pair reads 1/1 as the response's last byte leaves, and GET_COUNTERS reads 1/1/0 right after it |
| U3 | every later push reads MEDIA_LOCKED = MEDIA_UNLOCKED |
| U4 | 10.5 M cycles after the command, past both timeouts, the pair still reads 1/1/0 |

Each input prints an `[i]` trace, in cycles after the command's last byte.
Measured on 2026-10-04 UTC:

| Event | AAF input 0 | CRF input 1 |
|---|---|---|
| listener queues its response | +193 | +193 |
| debounced bind level falls | +199 | +199 |
| MEDIA_UNLOCKED written at its source | +204 | +200 |
| UNBIND_RX response leaves | +277 | +277 |
| push reporting the unlock, to A / B | +2,294 / +3,057 | +2,294 / +3,057 |

At dev `fea346e7` the response also led on both inputs.
There the CRF unlock waited for the silence timeout, at +9,818,177.
So for 100 ms an unbound CRF input read MEDIA_LOCKED 1, MEDIA_UNLOCKED 0.
`KL_crf_rx` now counts the unlock on the bind fall, as the AAF monitor does.
The unit-level cases are in `tb/verilator/crf_rx`, section `[UNB]`.

**Failing arms.** `make unb-mutants` runs `unb_mutants.py`.
It plants each defect in a copy of the processor tree or of `KL_crf_rx`.
`CRFRX_SRC` in the Makefile names the CRF engine for that purpose.
Each mutant must fail its named checks and still pass its named holds.
Measured on 2026-11-06 at processor `92100657`: the clean leg passes 499/499 checks.

| Mutant | Named checks that fail | Failures |
|---|---|---|
| the ACMP lane is held 6,000 cycles, so the push overtakes the response | U2 order to A, AAF and CRF | 4 of 499 |
| the CRF unbind does not count its unlock, as at dev `fea346e7` | CRF U3 as the response left, and right after it | 2 of 499 |
| the CRF unbind keeps the lock, so the timeout counts again | CRF U4; CRF U3 every later push | 2 of 499 |
| the CRF unbind also counts a STREAM_INTERRUPTED | CRF U3 STREAM_INTERRUPTED; CRF U4 | 2 of 499 |
| the CRF unbind counts its unlock but arms no push | CRF U2 a push reached A | 2 of 499 |

The first mutant's holds are U1 and the push arriving, so the catch is the order.
Its 4 failures are exactly the four U2 order checks; nothing else in the leg moves.
The last mutant's 2 are the push to A and to B.
The campaign runs explicitly: five mutant elaborations and six runs.

## The #858 ENTITY available_index (the AIDX section of `obj_notify`)

The ENTITY descriptor's `available_index` is "the same as the available_index
field in ATDECC Discovery Protocol" (IEEE 1722.1-2021 Table 7-2). ADP
increments that field after each ENTITY_AVAILABLE it sends and resets it to 0
when it sends ENTITY_DEPARTING (6.2.2.15). Before processor #217 the processor
served the AEM image's descriptor whole, so the field always read the image's
constant 0. Since processor pin `801ef228` (#883) the descriptor carries the
index the last ENTITY_AVAILABLE carried.

`[AIDX]` runs last in `obj_notify`, on the compressed processor timebase. The
section's transmit dispatcher files every ADPDU the entity sends, so the oracle
is the wire: message_type (octet 15) and available_index (octets 50 to 53).
ENTITY_AVAILABLEs come TMR_ADVERTISE (5 s) plus a TMR_DELAY draw of 0 to 4 s
apart, and the first after an enable 0 to 2 s after it (Milan v1.2 5.6.3.5.2,
5.6.3.5.5, 5.6.3.5.9), so each wait is bounded at 10 s.

| case | stimulus | graded |
|---|---|---|
| A1 to A3 | the next three ENTITY_AVAILABLEs | after each, READ_DESCRIPTOR(ENTITY) octets 36 to 39 equal that frame's available_index; the three are consecutive and past 0 |
| D | `ADP_CTRL[0]` cleared (`PP_CTRL[0]` is clear, so it alone held the enable) | ENTITY_DEPARTING within 1 s; the descriptor reads 0 |
| R1, R2 | `ADP_CTRL[0]` set again | the first two ENTITY_AVAILABLEs carry 0 and then 1, and the descriptor reads each |

Every read also requires SUCCESS, no ADPDU sent while the command was answered,
and every other octet equal to the image's.

**Failing arms.** `make gsi-mutants` plants the processor's own #217 arms in
its copy of the processor tree. Measured at the #883 pins: the clean leg passes 535/535, and the campaign 19 of 19.

| Mutant | Named check that fails | Failures |
|---|---|---|
| the microcode copies the image's ENTITY descriptor whole, the AEM constant (a microcode mutant on the clean build) | A1 `available_index (octets 36..39) is the wire's` | 4 of 535 |
| the AECP engine answers 0 for the index gather | A1 `available_index (octets 36..39) is the wire's` | 4 of 535 |
| ADP serves the next frame's index, not the last one sent | A1 `available_index (octets 36..39) is the wire's` | 5 of 535 |
| ADP keeps the last index across ENTITY_DEPARTING | D `available_index (octets 36..39) is the wire's` | 1 of 535 |

At the pins before #883 (processor `044cb25f`, FPGA-gPTP `1616fc8f`), the
same harness fails 4 of 535: A1 to A3 and R2 read 0 against the wire's 31, 32,
33 and 1. D and R1 pass there by coincidence, since the expected index is 0.

## The #658 power-on audio maps (`obj_dynmap`)

The leg runs the shipping AX7101 1x1 TDM8 geometry. It grades #658's rulings
(comments 5988293154 and 5988843004) in `[DYNMAP]`, then runs `[762-DP]` on a
fresh boot, then [`[MAPREC]`](#the-channel-map-records-across-a-planted-power-cycle-maprec-637)
over an erased window, then `[VOLATILE]` on a fresh boot of its own, and
stops.

- **The power-on map.** On both stream ports, stream channel c maps to
  cluster c, for c below the smaller of the channel and cluster counts. Each
  page is read with GET_AUDIO_MAP. The two crossbar RAMs are read through the
  CSR snapshot: render keys 2..9 and capture keys 0..7.
- **A format change.** Milan v1.2 5.4.2.7 governs. With channels 4..7 mapped,
  8 -> 4 is refused BAD_ARGUMENTS, the format and both maps unchanged. A
  REMOVE of channels 4..7 lets 8 -> 4 succeed, and 4 -> 8 keeps 4 mappings.
- **The output clip.** No command can place a narrower output format, so
  `dynmap_probes.vlt` opens the processor's output format row. The leg stages
  4 channels there in a fresh boot window, and capture keys 4..7 must empty.
  With the row invalid again, as a D3 roll-back leaves it, they must refill.
- **A restore.** `gen_nvm_window.py` frames a saved-state window for the
  shipping config, from `scripts/nvm_shape.py`'s record set and
  `scripts/nvm_klj2.py`'s codec. Record `0x30` holds a 4-channel input format
  and every other record is erased. The script writes nothing unless the
  codec's own decoder accepts the container. The leg loads it as `nvm_boot()`
  does: re-base, fill, RELOAD, publish. Then it starts the restore walk. GET
  reads 4 channels and 4 identity mappings, and SET of 8 channels succeeds.
- **The boot window's guard arms** (review R490-1 F1). Four arms keep the
  stores and the crossbar RAMs one map across the window's end. The scenario
  above cannot move any of them: its terminal is COMPLETE, no CSR write comes
  near it, and AECP's first edit arrives long after the sweep. So each arm is
  staged in a fresh boot on the clock it guards, through `dynmap_probes.vlt`.
  - *The CSR hold and the CLOSED terminal.* The D3 writer's CLOSED flag is set
    on a chosen clock. One CSR map write commits at each offset from two
    clocks inside the window to four past the sweep, once per side. Each
    write lands in both the store and the RAM, or in neither. It is refused
    through offset 9 (the 8-key sweep and its drain clock) and lands from
    offset 10. CLOSED holds AECP, so the stores are read through the probe
    file.
  - *The sweep after the terminal.* Both format rows hold 4 channels in the
    window. A D3 roll-back invalidates them on the clock CLOSED ends the
    window, so only the sweep can write the whole image into the RAMs.
  - *The edit face's wait.* After a COMPLETE restore, output stream channels 6
    and 7 are removed. Channel 7 is then ADDed back on cluster 6 while the
    sweep after the terminal is held open for 1000 clocks. The ADD must be
    answered only after the sweep ends, and capture key 7 must keep the ADD's
    word: the boot writer writes the power-on word of every owned key.

**The volatile set (`[VOLATILE]`, #70).** Milan v1.2 5.3.4.1 clears the lock
by a power cycle, 5.3.4.2 the registered-controller list, and 5.3.12 makes
IDENTIFY 0 after reset (D3 section 9). The leg boots over a window holding
a saved entity name, and GET_NAME reads it back. Controller A registers, and
controller B's SET_NAME then notifies A. A sets IDENTIFY to 255, and
GET_CONTROL reads it back. A then locks the entity, and B's SET_NAME is
refused ENTITY_LOCKED while `AECP_STAT0[16]` reads the lock. The window still
holds the saved set: B's name is pending in the processor's debounce. The
planted power cycle `[MAPREC]` uses follows: the datapath reset with the window
kept, the firmware's load and the restore walk to its terminal. After it the
restore has applied the saved name again (PP_STAT blank 0), GET_CONTROL reads
0 and `AECP_STAT0[16]` reads no lock. B's SET_NAME is accepted, and that
accepted change notifies no controller. The registry check counts only over
an accepted change, so a lock that survives fails it as well. Nothing the
parent owns can carry these three across the cycle. So rows 64 to 66 below
delete each one's reset term in a copy of the processor's `hdl/` tree, the
plant the processor's own `protocol-processor/tb/pp_top/d3_mutants.py` volatile arms make.

The media path is graded end to end elsewhere, with no map command issued.
The listener: `tb/verilator/milan_dp_render`, `T18 POWER-ON`, decodes stream
channel c at TDM8 serial slot c. The talker: `tb/verilator/capture_coherence`,
the `milan_datapath` leg, decodes TDM capture slot c in stream channel c.

**Failing arms.** `make dynmap-mutants` runs `dynmap_mutants.py`. It plants
each defect in a copy of `milan_datapath.sv`, of `KL_chan_maps.sv` for the
maps, of `KL_map_records.sv` for the map records' writer and restore, of `KL_pp_shadow.sv` for the device-face
arbiter, or of the processor's `hdl/` tree for the volatile set, and builds
the named leg through its own suite's recipe.
That recipe keeps the leg's generated inputs (its ROMs, microcode and entity
image) with `-o`, so before the clean builds the campaign makes each selected
leg's inputs through that suite's own rules, and refuses a leg whose inputs
are still absent (#929). Until then a fresh clone, which has built nothing
in `milan_dp_render`, ran the listener leg without them and failed its
control.
Each mutant must fail its named check, every one of them where a row names
several, and each leg's clean build must still pass. `DYNMAP_MUTANT_JOBS`
runs that many at once, at most two of them building. Rows 64 to 66 plant in a
copy of the processor's `hdl/` tree instead (`PP_DIR`). The campaign prints
each row's failures and checks; the exact lists are in the scripts below, so
no count is kept here.

Rows 67 to 108 guard the seam checks (below). So do rows 27 and 29, because
the clock-by-clock case also catches a fourth attempt and a missing alarm.
The seam rows and the RTL text they plant live in `dynmap_seam_rows.py`,
which the campaign appends to its own rows, so they keep their numbers. To
add a seam row, add it there and its failure list to
`dynmap_seam_failures.py` (a row on the restore) or
`dynmap_seam_writer_failures.py` (a row on the map writer's own clocks).

A seam row is held to a stricter rule than the other rows. The leg must fail
exactly the checks its failure list holds, each as often as listed, and the
tally must count as many failures. An extra failure, a
missing one or a run with no tally refuses the row, so a seam row cannot pass
on collateral damage. Rows 15, 25, 26 and 28 break seam checks as well as
their own, so they are held to the same rule.

Fourteen older rows (1, 4, 12, 14, 17 to 20, 24, 30, 32 and 38 to 40) break
seam checks on the way to their own, because a seam case boots, edits and
writes records like every other case. Each lists exactly those seam checks
in `dynmap_seam_collateral.py`, and its other failures stay under the
ordinary rule. Any other row that fails a seam
check is refused. So no seam failure goes unlisted, and none can vanish
unseen.

Row 21 listed 144 such checks until #1135 and #1137. Its answer comes before
the map restore has ended, so the bench cuts the power inside the restore. The
cut fell on a clock where the backend's window read was asked for. The window
model took that read on the last clock before the reset and owed its beat ever
after, so every later restore ended on its timeout, with nothing restored. The
answer now comes later, no read is asked for on the cut's clock, and only row
21's own case fails. Since #1164 the bench's memories drop what they owe at
the reset, and the last case of the section cuts the power on such a read.

On the four legs built from `sim_nxn.cpp` (dynmap, maprec8, maprec4 and drain), a
catch also needs exit 1, the harness's own failing status. A signal, or any
other exit, is an abort, whatever the log says.

Before any plant, the campaign checks the rule against made-up logs. The
listed failures are a catch. None of these is:

- an unrelated failure added, a failure missing or moved, or a disagreeing or
  missing tally;
- a signal, exit 2 or exit 0;
- a seam failure that the row's lists do not hold, or a listed collateral
  failure missing.

Most seam rows fail their own case alone. Rows 67 and 68 delete a reset term,
so the state they leave outlives the power cycle that planted it: each later
boot inherits it, and their lists run on through the cases it reaches (row
68's into `[VOLATILE]`). Rows 73 and 79 move what a later aim or case relies
on, so their lists include those checks too. When a seam case's checks
change, rerun the rows that break them: the refusal prints the missing and
the extra checks, which are the edit the list needs.

The reset at the input record's read has no plant of its own. The walk
re-initialises every register a record read uses before each request, so a
reset term deleted there is equivalent. Row 82 names its quiet-window check,
and its outcome checks are the other points' checks.

Cases 17 to 19 grade each attempt after a failure from a watch that `step()`
keeps on every clock: each failure, relatch, request with the deadline clock
of its own wait for the grant, and grant, and the edges that raise the alarm
and clear the record's dirty bit. A grant on the deadline clock, taken as
progress, has no row: in case 19 the face is never granted after the
abandoned write, so a plant that stops a grant from counting passes. It needs
a stimulus that offers a grant on the deadline clock.

Rows 15 and 68 also fail the power cut on a window read (#1164): row 15
brings no saved list back, and row 68's restores end on their timeout.

Rows 4, 12, 15, 28, 68, 73, 94, 96 and 101 report more than the clean leg's
checks, because under those defects an aim takes more tries, and each try
adds a power cycle's checks. The leg needs the Verilator release CI builds
(5.050). A later release optimises away top-level nets the bench reads, so
the build fails.

| # | Leg | Mutant | Named check that fails |
|---:|---|---|---|
| 1 | dynmap | an empty reset: the power-on image holds no mapping | `[DYNMAP] power-on SPI 0: number_of_mappings` |
| 2 | dynmap | no clip after the restore: the window ignores a restored input format | `[DYNMAP] restored SPI 0: number_of_mappings` |
| 3 | dynmap | no output clip: the window ignores a STREAM_OUTPUT row | `[DYNMAP] window, output row staged at 4 ch: capture RAM keys 0..7 hold the output map` |
| 4 | dynmap | the boot writer never fills the crossbar RAMs | `[DYNMAP] power-on: render RAM keys 2..9 hold the input map` |
| 5 | dynmap | the CSR writer is not held while the boot writer is busy | `[DYNMAP] CSR hold, input: CSR refused in the window and for one sweep after CLOSED` |
| 6 | dynmap | the input store alone takes a CSR write while the writer is busy | `[DYNMAP] CSR hold, input: no CSR write splits the store from the RAM` |
| 7 | dynmap | the output store alone takes a CSR write while the writer is busy | `[DYNMAP] CSR hold, output: no CSR write splits the store from the RAM` |
| 8 | dynmap | the boot window ignores the CLOSED terminal | `[DYNMAP] CSR hold, input: CSR lands in both once the sweep after CLOSED has ended` |
| 9 | dynmap | no sweep after the restore's terminal | `[DYNMAP] CLOSED on the roll-back's clock: render RAM keys 2..9 hold the input map` |
| 10 | dynmap | no drain clock: busy ends while the last boot write is in flight | `[DYNMAP] CSR hold, input: CSR refused in the window and for one sweep after CLOSED` |
| 11 | dynmap | the edit face never waits for the boot writer | `[DYNMAP] edit meets the sweep: the ADD is answered only after the sweep ends` |
| 12 | dynmap | the map writer never marks a record dirty | `[MAPREC] empty: the window holds the codec's records and the pend has fallen` |
| 13 | dynmap | an empty saved list reads as an erased record (#763) | `[MAPREC] empty, after the power cycle: SPI 0: number_of_mappings` |
| 14 | dynmap | no first-dirty window: the change is written at the next tick | `[MAPREC] empty: the write waited out the 500 ms first-dirty window` |
| 15 | dynmap | the restore refuses every framed record | `[MAPREC] saved, after the power cycle: SPI 0: number_of_mappings` |
| 16 | dynmap | the restore ignores the record's crc16 | `[MAPREC] torn input record: SPI 0: number_of_mappings` |
| 17 | dynmap | a failed walk rolls nothing back | `[MAPREC] roll-back: SPI 0: number_of_mappings` |
| 18 | dynmap | the roll-back sweeps the RAMs and leaves the stores | `[MAPREC] roll-back: SPI 0: number_of_mappings` |
| 19 | dynmap | the roll-back puts the stores back and never sweeps the RAMs | `[MAPREC] roll-back: render RAM keys 2..9 hold the input list` |
| 20 | dynmap | the map restore runs over the D3 walk's roll-back | `[MAPREC] D3 roll-back: SPI 0: number_of_mappings` |
| 21 | dynmap | GET_AUDIO_MAP does not wait for the map restore | `[MAPREC] held GET: answered with the restored list` |
| 22 | dynmap | the format judge does not wait for the map restore | `[MAPREC] held SET_STREAM_FORMAT: BAD_ARGUMENTS against the restored list` |
| 23 | dynmap | the entity enable does not wait for the map restore | `[MAPREC] held GET: the entity enable waits for the map restore` |
| 24 | dynmap | every phase-5 beat marks its record, changed or not (DR2b) | `[MAPREC] unchanged: no record write follows an unchanged edit` |
| 25 | dynmap | a restore write counts as a change | `[MAPREC] saved: the restore itself writes no record` |
| 26 | dynmap | a change after the latch does not taint the write | `[MAPREC] taint: the window ends on the final list` |
| 27 | dynmap | a fourth attempt follows the third failure | `[MAPREC] failing writes: three attempts, then no more`; `[MAPREC] failing writes, clock by clock: three attempts, then the alarm` |
| 28 | dynmap | no backoff between attempts | `[MAPREC] failing writes: the attempts are at least 500 ms apart` |
| 29 | dynmap | the last failed attempt raises no alarm | `[MAPREC] failing writes: PP_STAT[4], the alarm, is raised`; `[MAPREC] failing writes, clock by clock: three attempts, then the alarm` |
| 30 | dynmap | the map restore has no per-wait deadline | `[MAPREC] silent memory: the walk ends at its per-wait deadline` |
| 31 | dynmap | the map restore has no aggregate deadline | `[MAPREC] slow memory: SPI 0: number_of_mappings` |
| 32 | dynmap (arbiter, `KL_pp_shadow.sv`) | the arbiter does not drain a read the map writer abandoned | `[MAPREC] silent memory, late answer: a later change reaches the window` |
| 33 | dynmap (arbiter, `KL_pp_shadow.sv`) | the arbiter's selection moves while the backend serves a command | `[MAPREC] shared face: both writers' records are in the window` |
| 34 | dynmap (arbiter, `KL_pp_shadow.sv`) | the map writer's pending is not reported | `[MAPREC] empty: PP_STAT pend rises with the accepted change` |
| 35 | dynmap (arbiter, `KL_pp_shadow.sv`) | the map writer's alarm does not reach nvm_alarm | `[MAPREC] failing writes: PP_STAT[4], the alarm, is raised` |
| 36 | listener (`milan_dp_render`) | an empty reset, under the listener's end-to-end check | `T18 POWER-ON: with no map command since the reset, the lane renders injected events` |
| 37 | talker (`capture_coherence`, `--quick`) | an empty reset, under the talker's end-to-end check | `[V] every requested column was decoded` |
| 38 | dynmap | the map restore's roll-back is not composed into PP_STAT fail | `[MAPREC] roll-back: PP_STAT fail 1`; `[MAPREC] first-record device error: PP_STAT fail 1`; `[MAPREC] slow memory: PP_STAT fail 1`; `[MAPREC] silent memory: PP_STAT fail 1` |
| 39 | dynmap | PP_STAT blank ignores a validated map record | `[MAPREC] saved, after the power cycle: PP_STAT blank 0`; `[MAPREC] empty, after the power cycle: PP_STAT blank 0` |
| 40 | dynmap | PP_STAT blank ignores the map restore's failure | `[MAPREC] first-record device error: PP_STAT blank 0` |
| 41 | dynmap | PP_STAT busy does not cover the map restore | `[MAPREC] saved: PP_STAT reads busy, not done, not blank, while the map restore holds` |
| 42 | dynmap | PP_STAT done does not wait for the map restore | `[MAPREC] saved: PP_STAT reads busy, not done, not blank, while the map restore holds` |
| 43 | dynmap | PP_STAT blank is published before the map restore ends | `[MAPREC] saved: PP_STAT reads busy, not done, not blank, while the map restore holds` |
| 44 | dynmap | the map restore takes every record it reads for a validated one | `[MAPREC] first boot: PP_STAT blank 1` |
| 45 | dynmap | a saved set the ADD rule refuses is never put back | `[MAPREC] put-back: SPI 0: number_of_mappings` |
| 46 | dynmap | an erased or refused record's port is never put back | `[MAPREC] first boot: SPI 0: number_of_mappings` |
| 47 | dynmap | no hole rule: a mapping after an UNUSED entry is not refused | `[MAPREC] hole, input: SPI 0: number_of_mappings`; `[MAPREC] hole, output: SPO 0: number_of_mappings` |
| 48 | dynmap | the layout version is not judged | `[MAPREC] wrong layout, input: SPI 0: number_of_mappings`; `[MAPREC] wrong layout, output: SPO 0: number_of_mappings` |
| 49 | dynmap | the record id is not judged | `[MAPREC] wrong id, input: SPI 0: number_of_mappings`; `[MAPREC] wrong id, output: SPO 0: number_of_mappings` |
| 50 | dynmap | a field outside every ADD range is dropped, not refused | `[MAPREC] range, input stream channel: SPI 0: number_of_mappings`; `[MAPREC] range, input cluster: SPI 0: number_of_mappings`; `[MAPREC] range, output stream: SPO 0: number_of_mappings`; `[MAPREC] range, output cluster: SPO 0: number_of_mappings` |
| 51 | dynmap | one input cluster, two mappings: not refused | `[MAPREC] conflicting keys, input: SPI 0: number_of_mappings` |
| 52 | dynmap | one output stream channel, two clusters: not refused | `[MAPREC] conflicting keys, output: SPO 0: number_of_mappings` |
| 53 | dynmap | the map restore runs over a D3 abort in pass 0 | `[MAPREC] D3 pass-0 abort: SPI 0: number_of_mappings` |
| 54 | maprec8 | the round-1 ordering: a port's reset set comes down just before its saved set | `[MAPREC] transfers, after the power cycle: port 0: the mappings are the expected list` |
| 55 | maprec8 | a refused put-back does not roll back | `[MAPREC] refused put-back: port 7: number_of_mappings` |
| 56 | maprec8 | the map restore's roll-back is not composed into PP_STAT fail, 8x8 | `[MAPREC] refused put-back: PP_STAT fail 1` |
| 57 | maprec8 | an output port refused a key another port holds is never put back | `[MAPREC] conflicting keys across ports: port 7: number_of_mappings` |
| 58 | maprec8 | every output port writes and reads output port 0's record | `[MAPREC] transfers, after the power cycle: port 7: the mappings are the expected list` |
| 59 | maprec4 | every input port writes and reads input port 0's record | `[MAPREC] inputs: the window holds the codec's records and the pend has fallen`; `[MAPREC] inputs, after the power cycle: port 0: the mappings are the expected list` |
| 60 | maprec4 | the last input port's refused saved set is never put back | `[MAPREC] put-back, last port: port 3: number_of_mappings` |
| 61 | dynmap | the validated-record test ignores the crc16 | `[MAPREC] lone crc-bad input record: PP_STAT blank 1` |
| 62 | dynmap | the validated-record test ignores the layout and the id | `[MAPREC] lone wrong-layout input record: PP_STAT blank 1`; `[MAPREC] lone wrong-id output record: PP_STAT blank 1` |
| 63 | dynmap | the validated-record test ignores the magic and the length | `[MAPREC] lone wrong-magic output record: PP_STAT blank 1` |
| 64 | dynmap (processor copy, `KL_aecp_notify.sv`) | the lock survives the power cycle | `[VOLATILE] the lock is clear after the restore: SET_NAME from B is SUCCESS` |
| 65 | dynmap (processor copy, `KL_aecp_notify.sv`) | the registered-controller list survives the power cycle | `[VOLATILE] the registry is empty after the restore: B's accepted change notifies no controller` |
| 66 | dynmap (processor copy, `KL_aecp_dyn_state.sv`) | the IDENTIFY value survives the power cycle | `[VOLATILE] IDENTIFY reads 0 after the restore` |
| 67 | dynmap | the walk's edit request survives a reset | `[MAPREC] reset inside the restore, a reset set's take-down requested: PP_STAT fail 0`; `[MAPREC] reset inside the restore, the input record's ADD requested: PP_STAT fail 0` |
| 68 | dynmap | the walk's record request survives a reset | `[MAPREC] reset inside the restore, the output record's request, not yet granted: PP_STAT fail 0` |
| 69 | dynmap | the walk keeps the edit face across a reset | `[MAPREC] reset inside the restore, then a boot with no map restore: the walk never took the edit face`; `...: a controller's REMOVE is SUCCESS` |
| 70 | dynmap | the edit server's open transaction survives a reset | `[MAPREC] reset inside the restore, then a boot with no map restore: the CSR writer reaches the input store` |
| 71 | dynmap | the done clears a record that a change names on its clock | `[MAPREC] edit at write completion: the window ends on the saved list after every try` |
| 72 | dynmap | a byte on the deadline's clock does not hold the deadline off | `[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: number_of_mappings` |
| 73 | dynmap | the restore's wait expires a millisecond early | `[MAPREC] expiry at the last beat, on the deadline clock: SPI 0: number_of_mappings` |
| 74 | dynmap | the restore's wait expires a millisecond late | `[MAPREC] expiry at the last beat, one clock late: SPI 0: number_of_mappings` |
| 75 | dynmap | the reboot controller's tick is one clock late | `[MAPREC] failing writes, clock by clock: the reboot controller's tick is the writer's millisecond` |
| 76 | dynmap | the alarm reaches the backend one clock late | `[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock the pend falls` |
| 77 | dynmap | the pend reaches the backend one clock late | `[MAPREC] failing writes, clock by clock: the alarm reaches the backend on the clock the pend falls` |
| 78 | dynmap | a write error restarts the millisecond | `[MAPREC] failing writes, clock by clock: one tick every millisecond to the end, never moved by a failure` |
| 79 | dynmap | a failed write rolls the maps back | `[MAPREC] failing writes, clock by clock: the maps hold the REMOVE through the three failures` |
| 80 | dynmap | the done drops another record's change on its clock | `[MAPREC] edit at write completion, an output change: the window ends on both new lists` |
| 81 | dynmap | the give-up drops another record's change on its clock | `[MAPREC] a change on the give-up clock: the changed record holds its new list` |
| 82 | dynmap | a completed restore marks the output record dirty | `[MAPREC] reset inside the restore, the input record's read, a burst in flight: no record is dirty` |
| 83 | dynmap | the alarm and the pend reach the backend one clock late together | `[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock after the third error` |
| 84 | dynmap | the alarm drops at every tick | `[MAPREC] failing writes, clock by clock: pend without the alarm to the second clock after the third error` |
| 85 | dynmap | the ticks stop once the alarm is up | `[MAPREC] failing writes, clock by clock: one tick every millisecond to the end` |
| 86 | dynmap | the done keeps its record dirty on another record's change | `[MAPREC] edit at write completion, an output change: every try writes the input record once` |
| 87 | dynmap | the give-up keeps its record dirty on another record's change | `[MAPREC] a change on the give-up clock: the aimed try writes the input record three times` |
| 88 | dynmap | a boot with nothing to restore takes the edit face for a clock | `[MAPREC] reset inside the restore, then a boot with no map restore: the walk never took the edit face` |
| 89 | dynmap | the give-up drops a change that names its own record | `[MAPREC] a change on the give-up clock, an input change: the aimed try writes the input record four times` |
| 90 | dynmap | a reset gives the walk the edit face for its first clock | `[MAPREC] reset inside the restore, then a boot with no map restore: the walk never took the edit face` |
| 91 | dynmap | the done tests an input change, not the record in hand | `[MAPREC] edit at the output record's write completion: that clock's edge leaves the output record dirty, and no other` |
| 92 | dynmap | the give-up tests an input change, not the record in hand | `[MAPREC] a change on the output record's give-up clock: the aimed try writes the output record four times, the last after the give-up` |
| 93 | dynmap | the writer's expiry wins over a done on the deadline clock | `[MAPREC] expiry at the record's last byte, on the deadline clock: the done is progress, so no abort, one write of the new list and no alarm` |
| 94 | dynmap | the writer's wait expires a millisecond early | `[MAPREC] expiry at the record's last byte, on the deadline clock: the done is progress, so no abort, one write of the new list and no alarm` |
| 95 | dynmap | the writer's expiry does not abandon the write | `[MAPREC] three writes ended by expiry: three attempts, each ended by its expiry, then the alarm and no fourth` |
| 96 | dynmap | the writer's wait counts from one after a byte | `[MAPREC] three writes ended by expiry: each expiry on the deadline clock of its own write's last byte` |
| 97 | dynmap | a done on the deadline clock still raises the abort | `[MAPREC] expiry at the record's last byte, on the deadline clock: its edge took the done as progress, to service with no abort, the record clean and no alarm` |
| 98 | dynmap | the second expiry raises the alarm | `[MAPREC] three writes ended by expiry: the record dirty without the alarm to the give-up's edge, then the alarm with nothing dirty, on every clock` |
| 99 | dynmap | the writer's bound grows by 300 ms after a failure | `[MAPREC] three writes ended by expiry: each expiry on the deadline clock of its own write's last byte` |
| 100 | dynmap | a failure rotates the dirty bits onto another record | `[MAPREC] failing writes, clock by clock: the input record alone is dirty to the second clock after the third error, then none, on every clock` |
| 101 | dynmap | a write byte's accept is not progress | `[MAPREC] expiry at the last byte's accept, on the deadline clock: the last byte's accept is progress, so no abort, one write of the new list and no alarm` |
| 102 | dynmap | an expiry before the last byte gives the record up at once | `[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: two more attempts, each a request never granted and ended by its expiry on the deadline clock of its own request` |
| 103 | dynmap | the first expiry of a wait for a grant gives the record up | `[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: two more attempts, each a request never granted and ended by its expiry on the deadline clock of its own request` |
| 104 | dynmap | an expiry before the last byte raises the alarm at once | `[MAPREC] expiry at the last byte's accept, one clock late: the third failure gives the record up: the record dirty and no alarm to its edge, then the alarm, nothing dirty, no fourth attempt and one write in all` |
| 105 | dynmap | the wait for a grant expires after 100 ms | `[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: two more attempts, each a request never granted and ended by its expiry on the deadline clock of its own request` |
| 106 | dynmap | the wait for a grant takes the restore's bound | `[MAPREC] expiry at the last byte's accept, one clock late: the abandoned write holds the device face: two more attempts, each a request never granted and ended by its expiry on the deadline clock of its own request` |
| 107 | dynmap | the back-off after a whole record relatches before its last millisecond | `[MAPREC] three writes ended by expiry: each next attempt relatched 500 ms or more after the last expiry, with no request or grant before it` |
| 108 | dynmap | a byte accepted on the deadline clock is not progress | `[MAPREC] expiry at the last byte's accept, on the deadline clock: the wait never expired` |
| 109 | drain (backend copy, `KL_nvm_backend.sv`) | a starved write is never ended: the backend holds the device face until reset | `[DRAIN] the starved write ends: the backend ended the write with one err` |
| 110 | drain (backend copy, `KL_nvm_backend.sv`) | the starve bound runs while the memory owes a beat, and ends that wait | `[DRAIN] the memory never answers: the backend gave no terminal` |
| 111 | drain (backend copy, `KL_nvm_backend.sv`) | a starved write ends with done, closing its half record | `[DRAIN] the starved write ends: the record stayed open on every clock from the drain's rise to the second attempt's done` |
| 112 | drain (backend copy, `KL_nvm_backend.sv`) | a starved write's err closes its record, so a capture could copy the half record | `[DRAIN] the starved write ends: the record stayed open on every clock from the drain's rise to the second attempt's done` |
| 113 | drain (backend copy, `KL_nvm_backend.sv`) | the input map record's whole-record WRITE leaves it open | `[DRAIN] the starved write ends: the second attempt's done closed the record` |
| 114 | drain (shadow copy, `KL_pp_shadow.sv`) | the processor gets a second done for each command on a name record | `[DRAIN] the starved write ends: no done reached the processor beyond one per grant` |
| 115 | drain (shadow copy, `KL_pp_shadow.sv`) | the processor gets no done for a command on a name record after the restore | `[DRAIN] the starved write ends: no grant of the processor's went without its done` |
| 116 | drain | the alarm is a pulse: it falls on the clock after the give-up | `[DRAIN] the memory never answers: the third failure gives the record up: the record dirty and no alarm to its edge, then the alarm on every clock to the end, nothing dirty and no fourth attempt` |
| 117 | drain | the wait for a grant expires after 1,400 ms | `[DRAIN] the memory never answers: the abandoned write holds the device face: two more attempts, each a request never granted and ended by its expiry on the deadline clock of its own request` |
| 118 | drain | the back-off after a failure lasts 900 ms | `[DRAIN] the memory never answers: each back-off ended within the millisecond after its 500 ms` |
| 119 | drain | the map writer withdraws its request 20 ms into its wait for the grant | `[DRAIN] the memory never answers: the abandoned write holds the device face: two more attempts, each a request never granted and ended by its expiry on the deadline clock of its own request`; `[DRAIN] the port abandons its write, answered 700 ms after its DEADLINE: the map writer's one request stood on every clock from its rise to its grant, with no failure` |
| 120 | drain (shadow copy, `KL_pp_shadow.sv`) | in a drain the processor's request reaches the face for 1,023 clocks, then not until the drain falls | `[DRAIN] the starved write ends: the processor's name request stood on every clock from its first ask in the drain to its grant` |
| 121 | drain | the reboot controller does not see the pending bit | `[DRAIN] a REBOOT during the starved write: the reload waited on every clock to the second attempt's done, and after it with the record written but not committed` |
| 122 | drain (backend copy, `KL_nvm_backend.sv`) | the alarm does not revoke nvm_backed | `[DRAIN] a REBOOT after the give-up: the reload waited for nothing: its wait lasted one clock` |
| 123 | drain (backend copy, `KL_nvm_backend.sv`) | the reboot controller sees no dirty record while a capture holds it | `[DRAIN] a REBOOT during the starved write: the reload waited on every clock to the acknowledgement that quotes the capture, which the backend accepted` |
| 124 | drain (backend copy, `KL_nvm_backend.sv`) | the alarm revokes nvm_backed only on a heartbeat | `[DRAIN] a REBOOT after the give-up: the alarm alone makes the writer not live, before the next heartbeat, and the record stays pending` |
| 125 | drain (backend copy, `KL_nvm_backend.sv`) | a running commit attests its capture, the firmware's attestation does not | `[DRAIN] a REBOOT during the starved write: the capture attested and the record dirty before the firmware starts the flash write` |

**The hold is one decision.** `KL_chan_maps` takes or refuses a CSR write once,
for the store and the RAM together (#1330). So one arm removes the hold's
term, and both sides then take the write too early (row 5, review R490-1's
probe P1). Two more arms let one store alone past it (rows 6 and 7), and the
store then differs from the RAM.

### The channel-map records across a planted power cycle (`[MAPREC]`, #637)

The dynmap leg then grades the parent's map record writer and restore
(Milan v1.2 5.3.9.1, 5.3.10.1). A power cycle here resets the whole datapath
and KEEPS the saved-state window memory, then runs the firmware's load of
it: re-base, RELOAD, publish, and the restore walk. The window stands in for
the slot the firmware commits and copies back; `tb/verilator/nvm_cosim`
grades that commit and copy. The leg compiles the map writer's millisecond
to 100 clocks (`-GAMR_MS_CYC_P`), so its 500 ms windows are 50,000 clocks and
its deadlines count the same millisecond. The processor's own timebase is
not compressed.

The oracle for every record the writer leaves is the repository's codec.
`gen_nvm_window.py` frames the expected records with `scripts/nvm_klj2.py`,
and the window must hold exactly those bytes, every other record erased.

- **The EMPTY list, both directions.** Every mapping of both ports is removed.
  Pending rises with the change, the window then holds both records as
  framed sets of UNUSED entries, and the write waited out the 500 ms window.
  After the power cycle both ports read zero mappings, and both crossbar
  RAMs are empty.
- **A non-empty, non-default list.** Three input and two output mappings
  that are not the power-on map. An unchanged ADD of the same list writes
  nothing (DR2b). After the power cycle GET_AUDIO_MAP and both RAMs read the
  lists, and the restore writes no record back.
- **The torn-record control.** One payload byte of the input record changes
  under its crc16, to a list the ADD rule would take. The input keeps its
  reset set, and the whole output record still comes back.
- **The parent's roll-back.** The output record's payload lanes answer a
  read error after the input record was applied. Every map returns to its
  reset set. The same on the input record, the walk's first, fails it
  before any record was validated.
- **The D3 walk rolled back.** The processor's roll-back terminal is planted
  (`dynmap_probes.vlt`). No map is restored.
- **A GET held at the terminal.** It reaches the read face while the map
  restore holds it and is answered with the restored list. The entity
  enable, requested with the walk, reaches the processor only after it.
- **A SET_STREAM_FORMAT held at the terminal.** The saved input list maps
  channel 6, so a 4-channel format would orphan it. The restore empties the
  port in its stage 0, so a judge asked while it runs would accept. The
  judge waits, sees the restored list and answers BAD_ARGUMENTS.
- **A change during the record write.** Slowed lane writes let a second edit
  land after the latch. The window ends on the final list.
- **One device face, two initiators.** The processor's D3 writer commits a
  user name with its lane writes slowed, while the map writer asks for the
  backend. Both records reach the window.
- **DR2c.** A record whose writes always fail is tried three times, at least
  500 ms apart, then gives the change up with the alarm.
- **A slow memory.** Every lane of both map records answers 15 ms late,
  inside each wait's 20 ms. Only the aggregate from `PP_CTRL[1]` can end the
  walk, and it does: the leg compiles that aggregate to 300 ms
  (`-GAMR_RS_AGG_MS_P`, a test value; the product keeps DR3a's 1,000 ms),
  and every map rolls back there.
- **A silent memory.** The output record's payload never answers. The
  restore ends at its 20 ms per-wait deadline, long before the aggregate,
  and rolls every map back. When the memory answers at last, a later change
  still reaches the window.
- **The value arms.** Each is a framed, crc-clean record the restore must
  refuse whole, in each direction, beside a whole record of the other
  direction that still comes back: a hole (a mapping after an UNUSED entry),
  a field outside every range an ADD accepts (an input stream channel or
  cluster, an output stream or cluster), two mappings for one key, a layout
  version that is not the parent's, and a record id that is not the port's.
- **The legal maximum.** Every key of both ports mapped, none as the
  power-on map maps it, comes back whole.
- **The put-back.** A restored 4-channel input format refuses the saved
  input list, and the port gets its reset set, clipped to 4 channels, back.
- **A D3 abort in pass 0.** A device error on the input format record ends
  the D3 walk done and failed, with no roll-back. The map restore runs after
  COMPLETE only, so every port keeps its reset set.
- **A lone record that is not validated.** The window's only record is a
  framed map record failing one term of the validated-record test: its crc16
  (a payload byte changed under it), its layout or its id, or its magic
  (each re-sealed). Every port keeps its reset set, and PP_STAT reads blank:
  neither walk validated a record.
- **PP_STAT.** Each case reads the composed verdicts once the restore has
  ended (done 1, busy 0, then fail and blank): blank on the first boot and
  after each lone record, neither after empty or saved lists, fail after
  each roll-back and both deadlines. Inside the saved case's map restore it
  reads busy, and neither done nor blank.

**The seam checks.** Eight more cases each put one stimulus on one clock of
the record engine. A change that moves the engine to another file
must give the same outcome on the same clock. The bench reads the engine
through `dynmap_probes.vlt`: its state, counts and millisecond counter, and
the events each case aims at, which are the change that names a record and
the record face's grant, byte, done, error and write-byte accept. It computes
the clock it aims at, and a premise check says the stimulus landed there.

- **A reset inside the restore.** The power fails at four points of the
  walk, each read off the signals it names. The walk presents its edit
  request for a reset set's take-down. A burst of the input record's read is
  in flight. The walk presents its edit request for the input record's ADD.
  The output record's request is not yet granted. The next restore brings
  both saved lists back and does not fail. From the power's return to
  1,500 ms after the restore, on every clock, no record is dirty and the
  backend's pend stays down. That pend is PP_STAT's (`nvm_pend_w`): the
  backend's own unflushed work, D3's, the AECP live writes' and the
  writer's. The memory also accepts no write to either record, a rewrite of
  the same bytes included, and no byte moves. Then the power fails on a
  take-down's beat with the server's transaction open, and the next boot's
  D3 walk rolls back, so no map restore runs. From the reset's release on
  that boot, on every clock, the walk never takes the edit face. The bench
  samples ownership inside its clock step and clears the sample at the
  release itself, so neither the reset's own clocks nor the register reads
  and writes a case makes in between can hide a clock of it. The CSR writer
  and a controller's REMOVE still reach the maps.
- **An edit at write completion.** The window model holds the write of a
  REMOVE's last byte. A change is sent so that it names its record on the
  clock that write's done reaches the engine. The bench reads both events
  themselves, measures the two latencies on each try and aims again, up to
  four tries. The rule has two halves: an ADD naming the input record must
  win over the done, and an output change must keep its own record dirty.
  The bench reads the dirty records as that clock's edge leaves them: the
  input record's bit alone after the ADD, the output record's alone after
  the output change. It counts the input record's writes until no record is
  dirty: two on every try with the ADD, for the REMOVE and the ADD, and one
  with the output change. The window ends on its lists after every try.
- **Expiry at the last beat.** The beat that holds the input record's last
  two bytes answers on the clock its wait expires. The bench pins the
  specified 20 ms itself, rather than reading the RTL's bound. On that clock
  the byte reaches the engine, holds the deadline off, and the restore brings
  both lists back. One clock later the deadline's edge has already taken the
  walk to its roll-back, with the abort, and the byte reaches the engine on
  the next clock. Every map rolls back.
- **The reboot tick through the third failure.** The failing writes of DR2c
  are graded on every clock, at what the reboot controller and the backend
  see. The reboot controller's tick is the writer's millisecond on each
  clock, one per millisecond to the end of the run, never moved by a failed
  write. The pend and no alarm hold until the second clock after the third
  write error, then the alarm and no pend hold on every clock to the end. On
  the same clocks the input record alone is dirty, then none: the bench reads
  the writer's dirty bits on every clock but does not fold them, so a
  failure that moves the record's bit fails the case and the digest stays
  the same. The maps hold the REMOVE through all three failures, and read
  the REMOVE's lists after them.
- **A change on the give-up clock.** The input record's writes fail three
  times, and a change lands on the clock the third failure gives the input
  record up. That clock's edge raises the alarm, and clears the input
  record's dirty bit unless the change names it. An output change must keep
  its own bit: the edge leaves the output record's bit alone, the output
  record is written, and the input record is written three times, none after
  the give-up. The writes keep failing until no record is dirty, so a fourth
  attempt would be seen. An input change, a second input mapping removed,
  must win: the edge leaves the input record's bit alone, and the input
  record is written a fourth time, with both mappings gone. The outcome is
  graded on the try that hit its clock. A try that misses is only a
  measurement: a change that lands while the third attempt is in flight is
  dropped by the give-up, which, unlike the done, does not read the taint.
  The backend's own pend stays up after a failed write (case 7), so the case
  waits for the writer's dirty bits instead.
- **The same changes on the output record.** The edit at write completion
  and the change on the give-up clock run again with the output record's
  write held or failing, so the change lands on that record's own done or
  give-up. Both clocks test the change against the record in hand
  (`amr_set_r_w`). On the input record's clocks that is the input bit, so a
  test of the input bit alone passed every case before. An ADD naming the
  output record must win over its done, and a second output mapping removed
  must win over its give-up, each writing the record again. An input change
  must keep its own bit on either clock, and let the output record's bit
  clear as it would alone.
- **Expiry at the record's last byte.** This is the writer's bound, the
  port's T-NVM-PORT-DEADLINE (D3 section 18.4), as expiry at the last beat is
  the restore's. The input record's write is held on its last byte, and its
  done reaches the engine on the clock D its wait expires. The bench pins the
  specified 1,000 ms itself, and works D out without the engine's wait
  count: from the clock the engine last had a byte accepted, and the
  millisecond counter's phase on that clock. A done on D is progress. The
  wait never expires, and D's edge takes the writer to its service with no
  abort, the record clean and no alarm, each read on its own. The record is
  written once, with its new list, and the writer goes quiet. One clock
  later D's edge, and no clock before it, has taken the writer to its
  back-off with the abort, more than 1,000 ms after the last byte and within
  the millisecond after. The done reaches the engine on the next clock. That
  is a failure. The writer relatches no sooner than 500 ms after it, with no
  request or grant before, and writes the record again with its new list and
  still no alarm.
- **Three writes ended by expiry.** These are DR2c's three failures, made by
  the writer's bound instead of a write error. Every write of the input
  record is held on its last byte. Each attempt's wait must expire on the D
  the bench works out from that attempt's own last byte. The bench answers
  the held lane on the clock after D, whatever the engine did, and waits for
  the lane to drain before the next attempt. The abort makes the backend
  drain each abandoned write, so no done reaches the engine. Each attempt
  relatches 500 ms or more after the last expiry, with no request or grant
  before. The third gives the record up
  with the alarm, and no fourth begins in the 1,000 ms after it: the case
  runs that long, and fails if it cannot. On every clock the input record is
  dirty with no alarm until the give-up's edge, then the alarm with nothing
  dirty, and the maps hold the REMOVE.
- **Expiry at the last byte's accept.** The same deadline, met by a byte
  instead of a done: every event of the device restarts the wait, and so
  does each byte the engine has accepted. The backend writes one byte per
  lane, so the case holds the lane of the record's second-last byte, and the
  engine waits on the accept of its last byte. The accept on D is progress:
  the wait never expires, and D's edge takes the writer on to its wait for
  the done, with no abort and no alarm, and the record is written once. One
  clock later D's edge has taken the writer to its back-off with the abort,
  and the last byte is never taken. A write abandoned before its last byte
  stays open in the backend, and the arbiter drains it until the backend
  ends it (`KL_pp_shadow.sv`, D3 section 6.4). This memory never ends it.
  Each of the two later attempts relatches 500 ms or more after the last
  failure and requests the port. It is never granted, and its wait for the
  grant expires on the D the bench works out from that request's own clock
  and phase. The third failure gives the record up: the record stays dirty
  with no alarm up to that edge, and then the alarm rises, nothing is dirty,
  and no fourth attempt comes.

The bench sees each attempt through a watch that `step()` keeps on every
clock: each failure, relatch, request and grant, at the clock it happened.
The 500 ms is counted from the failure's edge to the first relatch, request
or grant after it, so an attempt that requests early fails even when its
first byte is late.

The clock-by-clock case prints a digest of what it folds, on every clock:
`0x46ec8358fe735685 over 450000 clocks`, on the dynmap leg built with
Verilator 5.050. The change that moves the engine must reproduce it. If it
cannot, it must say which folded signal moved and why.

The digest was `0x75a56ce8bbcf29b5` until #1135 and #1137 changed the transmit
path. No folded signal moved. The case starts at the REMOVE's answer, which now
reaches the bench 10 clocks later. The bench before them gives today's digest
when its case starts 10 clocks after the answer.

After the seam checks, one last case cuts the power on the clock the backend
asks for a read of the window (#1164). The three memory models drop what they
owe while the datapath is in reset, and take nothing. So the next boot's
restore ends in the time an uncut one takes, 3,700 clocks after PP_CTRL[1],
with both lists back. The models before it took that read on the reset's
first clock and owed its beat for good: the next restore ended on its
timeout, 4,000,008 clocks after PP_CTRL[1], with nothing restored, and 19
checks failed.

To modify a case, keep its premise check: a stimulus that misses its clock
then fails the leg rather than passing on an easier clock. The window model's
hooks (`nm_rslow`, `nm_whold_addr`, the write count `nm_wcount` and the
first-byte watch `nm_watch_addr`) are how a case holds one lane, counts the
writes or counts a record's writes begun. A failing lane write answers its
error only when it commits, so a held lane holds its error too. The seam
checks add 296 checks to the leg.

The healthy map restore held the faces 598 to 672 clocks after
`restore_done`, under the processor's 4,096-clock gather watchdog. The window
model answers with no latency, so the board's DDR latency adds to that
figure.

### The map records across ports (`obj_maprec8`, `obj_maprec4`, #637)

The same section's second half (`MAPREC_MP_TB`) runs on the two shapes
whose dynamic ports are several, with the dynmap leg's compressed writer
millisecond. On the 8x8 shape a stream channel belongs to one of eight
dynamic output ports, and a controller may move it between them. Port 1
gives a channel to port 0, which comes first in the restore's walk. Port 0
gives one to port 7, which comes last. Ports 2, 3 and 4 pass a channel each
around a cycle. The writer saves the six changed records and a power cycle
restores them. GET_AUDIO_MAP on all eight ports, every key's owner and
cluster in the stores, and the capture RAM against its own reading before
the cycle all agree. Two windows then plant inconsistent records. When two
records claim one key, the first port's set wins and the other port gets
its reset set back. When a saved set claims an erased port's reset key,
that port's reset set cannot come back, so every map rolls back and
PP_STAT reads fail. On the 4x4 shape the four dynamic input ports hold
disjoint clusters. The leg saves and restores the first and last ports'
records and an emptied port between them. It then restores the last port
under a 2-channel format record that refuses its saved set, against a
reference boot over the format record alone. At 8x8 the three stages held
the faces about 13,700 clocks, past the processor's 4,096-clock gather
watchdog; that stays open with the other 8x8 obligations (D3 18.4).

### The write the map writer abandons (`obj_drain`, #1154)

Level: a reviewer of `KL_nvm_backend.sv`'s write states or of the device-face
arbiter's drain in `KL_pp_shadow.sv`.

When the map writer's 1,000 ms wait expires in the middle of a record, the
writer abandons the write, and the arbiter's drain holds the device face
until the backend ends it. The backend then waits for bytes nobody sends. Its
starved-write bound, `T_WSTARVE_MS_P` (50 ms), ends that wait with an err
once the memory owes the backend nothing. The processor port's own abandoned
write ends the same way.

`make drain` builds `sim_nxn.cpp` with `MAPREC_DRAIN_TB` and runs the
`[DRAIN]` section alone, on its own boot. The fabric clock is 2 MHz and no
millisecond is compressed, so the writer's, the processor's and the
backend's milliseconds are all 2,000 clocks. The bound then meets the
writer's waits at their shipped ratio. The dynmap leg compresses the
writer's millisecond alone; there the bound would end a drain long after the
writer gave up. The Makefile reads the bound from the backend's source, so
the harness cannot drift from it.

The leg empties both maps and saves a list across a power cycle, as the
dynmap leg does. A watch that `step()` keeps on every clock records the
drain, the backend's terminals, record 0x60's open bit, the processor's
requests, grants and answers, its port's own terminals, the map writer's
grants and dones, the alarm, the reboot controller's wait, and the firmware's
capture of the window. A request must stand from its rise to its grant, as
the face's contract says, so the watches also note when each request falls.
Every arm except the port's two arms boots that window, holds the input
record's write at its second-last byte's lane and removes one mapping. The
writer's wait expires on its deadline clock with the lane still owed, and the
watch of case 19's attempts runs from there.

- **The starved write ends.** The memory answers 100 ms after the expiry.
  More than 50 ms after that answer, and within the millisecond after, the
  backend ends the write with one err. The drain falls on that clock. The
  err reaches neither initiator. The record reads open on every clock from
  the drain's rise to the second attempt's done, and that done closes it:
  the record holds its new list, clean and closed, with no alarm. A SET_NAME
  480 ms before the expiry makes the processor ask for the device during the
  drain. Its request stands from that first ask to its grant, with no grant
  or done in the drain, and after the drain
  the name's ERASE and WRITE are each granted and answered by exactly one
  done. The port finishes the commit once and gives no err, so no DEADLINE.
- **The port abandons its write, twice.** A SET_NAME has the processor port
  write the name record, and the memory withholds its answer to the
  WRITE's second-last byte past the port's 1,000 ms DEADLINE. A REMOVE on
  the DEADLINE has the map writer ask for the face meanwhile, and the watch
  of its attempts runs from there. The memory answers 100 ms, then 700 ms,
  after the DEADLINE. Each time the backend ends the abandoned write with
  one err in the same window from the answer, the port's retry and the map
  writer's write are each served once, the writer's one request standing
  from its rise to its grant with no failure, both records end whole and
  closed, and there is no alarm.
- **The memory never answers.** The memory owes the backend its answer for
  the whole run, so the bound never runs. The drain stays up and the
  backend gives no terminal. The writer then fails as in case 19 one clock
  late, graded by the same checks: each of the two later attempts relatches
  500 ms after the last failure, within the millisecond after, requests,
  holds the request up, is never granted, and ends on the deadline clock of
  its own request, where the request falls. The third
  failure gives the record up. The record stays dirty and the alarm low up
  to that edge; then the alarm holds on every clock of the 1,000 ms the arm
  runs on, nothing is dirty, and there is no fourth attempt.
- **A REBOOT during the starved write.** The first arm again, with a live
  writer: a heartbeat and a REBOOT come 100 ms before the expiry. The reload
  waits through the abandoned write, its err and the back-off to the second
  attempt's done, then through the firmware's commit of the window. The
  firmware's acknowledgement comes more than 64 clocks after its start. The
  capture must read attested and the record dirty before the start, and still
  before the acknowledgement. The reload leaves on the acknowledgement that
  quotes the capture, once the backend has accepted it, and not before. Only
  when all of that holds does the next boot get the committed copy, and it
  restores the edit.
- **A REBOOT after the give-up.** The memory never answers and the heartbeats
  go on. The abandoned record stays open, so `nvm_pend` stays 1 until a
  reset. The alarm alone revokes `nvm_backed`: it reads 0 before the next
  heartbeat, and that heartbeat does not bring it back. The reload waits for
  nothing. The edit is lost, as the alarm has said, and the REBOOT is not
  late.

Measured on 2026-12-26: in the first arm the err came 101,999 clocks (51 ms)
after the answer, the record read open on every clock to the done and closed
on the clock after it, and the processor asked for the face on 261,897 of the
drain's 301,999 clocks, every clock from its first ask, with no grant. In the
port's two arms the err came 101,533 clocks after the answer. The map
writer's request rose 1,001,605 clocks after the DEADLINE and fell on its
grant: 3 clocks later when the memory answered at 100 ms, and 1,501,904
clocks after the DEADLINE when it answered at 700 ms. Where the memory never
answers, each relatch came 1,001,999 clocks after its failure, each request's
wait expired 3,004,000 clocks after it, on the clock the request fell, and
the alarm rose on the clock after the third failure and stayed up. The REBOOT
during the starved write began its wait 199,280 clocks before the expiry. The
second attempt's done came 1,002,290 clocks after the expiry, the
acknowledgement began 4,089 clocks after that done, and the wait ended 4,092
after it, one clock after the capture closed. The REBOOT after the give-up
waited one clock.

On the first form of this leg a processor copy whose port deadline is 100 ms
failed the name-commit check, with one port err, so that check reads the
port's own terminals; that copy was a one-off control, not a row.

Rows 109 to 125 of `make dynmap-mutants` run on this leg. Rows 109 to 113 and
122 to 125 plant in a copy of `KL_nvm_backend.sv` (`BACKEND_SRC`), rows 114,
115 and 120 in a copy of `KL_pp_shadow.sv` (`SHADOW_SRC`), rows 116 to 119 in
a copy of `KL_map_records.sv` (`MAPR_SRC`), and row 121 in the datapath. Each
must fail its `[DRAIN]` check with the harness's failing exit:

- 109: the bound removed, so the drain holds the face until reset;
- 110: the bound running while the memory owes a beat, which ends that
  wait too;
- 111: the starved write ended with done, closing its half record;
- 112: the err closes its record, which the retry then reopens;
- 113: the input map record's whole-record WRITE leaves it open;
- 114: a second done for each command on a name record;
- 115: no done for a command on a name record once the restore walk is over;
- 116: the alarm a pulse that falls on the clock after the give-up;
- 117: the wait for a grant expiring after 1,400 ms;
- 118: the back-off lasting 900 ms;
- 119: the map writer's request withdrawn 20 ms into its wait for the
  grant, which the arm whose memory never answers and the port's 700 ms arm each
  refuse;
- 120: the processor's request withdrawn in a drain after 1,023 clocks,
  until the drain falls;
- 121: the reboot controller's pending input tied low, so the reload leaves
  before the edit is written;
- 122: the alarm left out of what revokes `nvm_backed`, so a REBOOT after the
  give-up waits for a record that can never close;
- 123: the backend's dirty output without the captured half, so the reload
  leaves as the firmware arms its capture, before the flash holds the edit;
- 124: the alarm revokes `nvm_backed` only when a heartbeat comes with it, so
  a REBOOT between the two would wait;
- 125: the capture attested by the running commit, so the firmware writes the
  flash from a copy that nothing has attested yet.

To change the bound, change `T_WSTARVE_MS_P` in `KL_nvm_backend.sv`; the leg
follows it. To change an arm, edit `maprec_drain_released_section`,
`maprec_drain_port_section`, `maprec_drain_held_section`,
`maprec_drain_reboot_section` or `maprec_drain_reboot_given_up_section` in
`sim_nxn.cpp`, then rerun rows 109 to 125.

## The split placement's control path (`obj_split`, #665)

`make split` builds `tb_split_top.sv` and runs `sim_split.cpp`. The top
composes the split SoC's control path on two clocks:

- `KL_mbx` at 100 MHz, its host port the bench's only way in;
- `KL_mbx_cdc` and two byte FIFOs, sixteen bytes deep;
- `milan_datapath` at 50 MHz with `CTRL_SPLIT_P = 1`, at the shipping AX7101 shape;
- a second `KL_ctrl_split`, `u_tap`, from the datapath's own source, on the datapath clock and driven by the bench alone.

The receive filter is pruned (`RXFILT_P = 0`), the straight wire it is when
promiscuous. The gPTP plane is off, as in the broad legs. The grandmaster, its
domain and the head of the path are then constant 0, so the top drives those
three nets of the datapath from the bench, for `[EVT]`.
The bench's MAC sends each frame as it takes its last beat, so the top flips
the datapath's frame-end toggle (`i_ethtxend_tgl`) there, and the MAC's
lower-frame gate (#1118) runs as built. The broad legs elaborate
`milan_datapath` with `MAC_GATE_P = 0`: their MAC never flips the toggle, so
the gate would hold each lower frame to its timeout. The twin's all-fabric
half flips it as this top does. `tb/verilator/adp_tx` grades the gate against
a MAC with line time.

Each check writes the contract's registers (`mbx_contract.h`) and reads the
contract's registers or a datapath net its consumers read:

| Section | What it holds |
|---|---|
| `[PUB]` | each publication field reaches its class-D consumer, the Talker declaration as ADVERTISE (the encoding GET_STREAM_INFO tells from FAILED); a sink's stream_id only once `SID_VALID` is set; `STARTED` moves alone |
| `[FACE]` | a setting reaches the datapath only at its commit; the commit is acknowledged within `MBX_FACE_ACK_CYCLES` |
| `[WIN]` | `CTR`, `AMAP` and `GSI` close `DONE` under their own tag; one request answered twice gives one non-empty word |
| `[EDIT]` | the `EDIT` window on STREAM_PORT_OUTPUT 0 (#927), every beat closing `DONE` under its own tag. Phase 4 beat after beat, its records' cluster offsets alternating between one past the port's clusters (refused) and a mapping the live map holds (accepted): each verdict is its own record's. A REMOVE and an ADD through phases 0, 4, 1, 5 and 2 move channel 1 from cluster 1 to cluster 2, the live map then holding cluster 2's capture-source word, and two more put it back |
| `[RX]` | an ADP frame reaches the adp ring whole; an AAF frame never reaches the mailbox; the datapath's drop count (`pp_rx_drops_w`, `PP_DIAG[15:8]`) reads 0, and a burst at the MAC past its tap's FIFO is counted there, each frame handed out or counted lost |
| `[TX]` | a frame committed to the adp ring is held while the station MAC is unwritten and with its low half alone (#839's transmit gate, which holds the control lane in both placements), then leaves the MAC byte for byte once the bench writes both halves, as the platform's configure step does, its beats one a clock: the control lane's frame FIFO stores it whole ahead of the trunk (#1115) |
| `[LINK]` | the effective link sets `LINK.UP`, its loss clears it, and its return sets it again |
| `[CLA]` | at 1 Gb/s and at 100 Mb/s (the MAC's speed input and a MAC that takes beats at that line rate, with each frame's framing), the shape's AAF talker sending through `AAF_CTRL`'s diagnostic bypass (#1115): two maximum control frames are committed after a class A frame leaves; the MAC refuses once it has taken the first one's first beats, so that frame holds `adp_tx_mux` and the second fills the control lane's frame FIFO, which refuses its input, and a class A frame arrives during that refusal. Class A takes the boundary after the control frame in flight, its first beat within two of the MAC's ready clocks after that frame's last, and its wait from arrival is within the refusal left and one maximum control frame's line time. The MAC then refuses from the end of that class A frame until the second control frame is offered at `adp_tx_mux` and another class A frame arrives, and class A takes that contested boundary. The control frames' valid holds from the first beat to the last, a refused beat unchanged, and `A_TXARB_DIAG` reports no stall and no closed frame |
| `[POL]` | for every talker of the shape, LICENCE bit s alone reaches ACTIVE, admitted and the stream gate every talker's emission reads as bit s alone; the CRF source's licence term reads the gate's top bit; a cleared LICENCE closes them all. The split's generate drives the two nets the processor drives in the all-fabric build, and the gate and every consumer after it are one RTL in both placements (#867) |
| `[TAP]` | `u_tap` hands out ADP, AECP, ACMP and MAAP on 0x22F0, MSRP at 01-80-C2-00-00-0E and MVRP at 01-80-C2-00-00-21, each whole and counted; it refuses MSRP's and MVRP's EtherType at the other's group address, MSRP's at a unicast address, AAF and subtype 0xFD; a burst past its 4,096-byte FIFO filled to its last word counts each control frame it loses once and no refused frame or one-beat runt, and the count saturates at 255 |
| `[EVT]` | each kind of event, raised in the datapath and read as its record in the event ring. Each step lists the records it must post, with their interface and their count. A lost, a second or a strange record fails. The link's loss posts LINK and the counters of AVB_INTERFACE 0. A counter of STREAM_INPUT 7, STREAM_OUTPUT 2 or 15 posts that descriptor; the bench drives it at the datapath's own nets, for this build has one stream each way. The mailbox keeps a second record of a descriptor back for its holdoff, so one holdoff passes then, and no record may come. A REMOVE posts AMAP_LIVE_WRITE. A first grandmaster posts AVB_INFO_CHANGED, a new path AS_PATH_CHANGED. A second grandmaster in another domain posts GM with that id and that domain, AVB_INFO_CHANGED and the counters of AVB_INTERFACE 0 |
| `[RBT]` | last of all, the platform's reboot request, with the PHY hold and ICAPE2's CSIB looked at on every datapath clock. Without a request both stay idle over two millisecond ticks. A request holds the PHY on the second tick the controller can count, and it stays held until a reset. That reset comes off a tick; both pins are idle from its first clock to its last, it restarts the millisecond and it leaves nothing behind. A fresh request then runs to its reload: CSIB falls three milliseconds after the hold rises (`REBOOT_HOLD_MS_P` = 2 in this leg, and the tick that ends the last one), is low for eight clocks in a row, and the PHY stays held up to the next reset. A third runs with `F_NVM.OWED` committed (#1210): CSIB is still high two ticks past the hold's milliseconds, and falls on the next tick once the bit is low. A fourth keeps the bit high: CSIB falls at the hold's limit, to the clock (`REBOOT_HOLD_MAX_MS_P` = 8 in this leg, #1262). In the split only `KL_reboot_ctrl` counts this millisecond |

`make split` runs the binary only once it has linked. The rule builds it
(`build-split`), then runs it in a make of its own (`exec-split`). Both were
once plain prerequisites, so a parallel make started the run beside the link.
The run then failed on the missing binary, or ran an old one
([issuecomment-6724570965](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6724570965),
item 3).

[`split_parallel.py`](split_parallel.py) is the rule's gate. It clones the
committed HEAD into a scratch directory, with each submodule the leg reads at
its gitlink. Then it runs `make -j8 split` there, and passes on make's exit 0
and the leg's `failures: 0`. Its `--selftest` first plants the old rule in
another clean tree, where `make -j8 split` must fail on the missing binary.
The planted run has no prerequisite and the build takes minutes, so the run
starts long before the link.

```sh
python3 tb/verilator/milan_dp/split_parallel.py --selftest
```

`make split-mutants` runs `split_mutants.py`. It plants defects into copies of
the datapath's split branch and the #839 transmit gate on its control lane,
`KL_mbx_cdc`, its window, `KL_ctrl_split` and the control lane's frame FIFO
(`KL_ctl_tx_fifo`, cut through, #1115). Each is built through the leg's recipe
and must fail on the check it names, after a clean control passes. Fourteen of
them hold the Talker declaration's encoding, the tap's tuples and its drop
count, its refusal of a frame with a wrong FCS (#1035), and the datapath's own
count and bad-frame mark wired to it. Two hold the
licence's path to the stream gate: the licence on the next source's ACTIVE
term, and the CRF source's licence term on source 0's gate (#867). Two hold
#839's transmit gate on the firmware's control lane: the lane taken past the
gate, and the gate opened by the low half alone. Three hold the `EDIT`
record's capture-source word, which the split registers (#927): the window
raising req in the clock its fields load, the word registered a clock late,
and the word encoded from the record's stream channel. Others hold the reboot
path. Four plant the millisecond: a tick that never comes, one a clock early,
a period a clock short, and a divider no reset restarts. Three tie the
platform's request off or on, or invert it. Five plant the controller's
wiring: its reset tied off, the PHY released before the reset or while CSIB is
low, and CSIB falling on a tick before the hold or while the reset lasts. Two
keep `F_NVM.OWED` from the hold: the controller's input tied off, and
`IMG_VALID` read in its place (#1210). Three are at the hold's limit (#1262):
the limit fixed at the default, the hold a clock late, and the reload words
sent twice. Two hold the `[CLA]` row (#1135): the frame FIFO pausing a clock
once a refused beat is taken, every octet kept, which no other check of the
leg fails, and `adp_tx_mux` ranking the control lane above class A. Five hold
the `[EVT]` row (#1308): AVB_INFO and AS_PATH exchanged in the crossing, the
domain taken from the grandmaster's id, a new path that posts AVB_INFO as
well, a stream's counter change posted for the stream below it, and one posted
until the next transfer.

`make split-cdc` runs `split_cdc_check.py`. It elaborates `KL_mbx_cdc` with
the primitives as blackboxes. Every flop's inputs, every output and every
primitive's source inputs and resets must read only their own clock's domain,
and every clock pin must read one of the two clock inputs. Outside the
primitives nothing may change between two rising edges, so these are refused
too: a flop on the falling edge, a clock read as data, a loop of combinational
cells, and every cell the check cannot judge, such as a latch, a flop with an
asynchronous set or reset, a memory, or a module left in place. The one
allowance is the settings capture: the flop `fw_r` may take the data bits of
the bus `KL_mbx` holds, and only through a multiplexer that `u_fw_req`'s
destination pulse selects. Every plant must be refused by its own words: a raw
publication, LINK level, settings read and window answer; the held bus taken
every cycle, on the commit level, on the request pulse, while the pulse is
low, and by another flop; a reset from the other domain on each side; a
primitive clocked by a level; six ways to let the settings request change
between two rising edges; a memory; a raw crossing through two words that feed
each other's other bits; and a second definition of a primitive,
also under an escaped name.
That `KL_mbx` holds the bus until the acknowledgement is its own behaviour,
held by the `[FACE]` checks. It needs the pinned sv2v and Yosys, so it is not
a default case.
`rtl-fast`'s `split-cdc` job runs it, in a job of its own.

Not held here: the firmware itself. The two-placement simulation below runs it.
Of the counter changes only AVB_INTERFACE's is read here. Of the
reboot path, the reload's words are not read: the top brings out CSIB, not the
word port, so the leg counts their clocks. Nor does it grade the controller's
account of frames in the MAC (its beat and flush inputs), a drain with a
writer that still has records, or the hold at the product's 3,500 ms. The
`reboot_ctrl` bench grades all of these on the module alone.

`tb_split_top` brings the datapath's CSR window (its AXI4-Lite port) out for
that simulation; the split leg writes the station MAC through it, for the
`[TX]` checks, and `AAF_CTRL`'s enable and diagnostic bypass for the `[CLA]`
row, which sets them back after it.

## The answer windows at their seam (`obj_qseam`, `obj_qseam8`, `obj_qseamgm`)

**Level: Developer · Characterisation bench · the control windows, clock by clock**

`make qseam` builds `sim_query_seam.cpp` on `milan_datapath` itself, in the
split placement (`CTRL_SPLIT_P = 1`), at the shipping AX7101 shape and at the
8x8 shape, and once more at the shipping shape with the gPTP plane on. In that
placement the four control windows are plain ports, so the bench drives them
directly. The answer logic behind them is the same RTL in both placements.

The bench records how the unchanged datapath answers. A later pull request
that moves one of these services into its own module shows the same answers
on the same clocks.

### How it works

The bench drives req and the selector as the all-fabric processor does: req
stays high, and the next selector is driven on the edge that takes a beat. The
mailbox crossing drops req between beats, so `obj_split` never reaches the
one clock in which a stale answer could be taken.

For each registered window the bench first asks every candidate selector
once, with req dropped around it, and keeps the selectors whose answers
differ. It grades the clock each answer comes on: two clocks of wait for
GET_COUNTERS and GET_STREAM_INFO (the selector registers, then two serve
stages), and the page length plus two for GET_AUDIO_MAP. Then it gathers
those selectors back to back, twice round. Each beat must carry its own
selector's answer, and after each accepting edge wait must stay high one
clock longer than for a fresh ask. With fewer than three answers that differ
the gather would prove nothing, so it is not run.

| Section | What it holds |
|---|---|
| `[CTR]` | GET_COUNTERS: the counters_valid words of four descriptor types, an ENTITY and a FRAMES_RX quadlet, then AVB_INTERFACE 0's counters_valid, LINK_UP and LINK_DOWN walked with req held, so that only the word moves |
| `[AMAP]` | GET_AUDIO_MAP: number_of_maps, the mapping count and two mappings, on STREAM_PORT_INPUT 0 and STREAM_PORT_OUTPUT 0 |
| `[GSI]` | GET_STREAM_INFO flags and current format of both streams, GET_AVB_INFO selectors 0 and 1, the SET_STREAM_FORMAT judge, and the judge with its proposal moved alone under a held req |
| `[EVT]` | a link edge each way: one counter-change event naming AVB_INTERFACE 0, one clock after the edge, and LINK_UP or LINK_DOWN moving by one from its value just before the edge |
| `[AVB]` | the GET_AVB_INFO snapshot: taken on the clock req rises on selector 0, so a later selector 1, or a selector 0 reached with req held, still serves the link that clock saw |
| `[EDIT]` | ADD and REMOVE_AUDIO_MAPPINGS on port 0 of each kind: a duplicate REMOVE commits once, the same mapping twice in an ADD is one claim, the claimed side to another is refused, a phase-5 beat held for 16 clocks writes once on its first clock, and the map read back after every command |
| `[CSR]` | software's write to a map, register window `0x900` (#1330): on each clock from before to after an edit's open, an open that is refused, a give-up and an ADD that commits another place, the crossbar's RAM and the store both take it or both refuse it. The clock is the one on which the write reaches the maps, counted from the edit's first request, and the clocks that refuse are compared with a list written by hand. So are the words: what each one must put into the crossbar and into the store. The ADD's own word must be in both after every write. One place of the input map and one of the output map; the 8x8 has no second input place that is rendered, so no ADD there |

The claim is on an output's stream channel and on an input's cluster. Each
port kind runs the same three commands on a power-on mapping. A REMOVE frees
it, an ADD with conflicting claims on the freed side is dropped, and an ADD
puts the mapping back. Each map is read back from a fresh walk.

The last line before the tally is a digest of every window output and every
event output on every clock, and of every register word read (FNV-1a). A move compares its digest with the
parent's at the same shape. The `--` lines list each window's settled
answers, so a digest that moved can be traced to the answer that moved it.

One hazard of today is recorded as such. The format judge reads its proposal
live, and the proposal is not one of the fields the live match compares. With
req held, a proposal moved alone is answered at once with the previous
verdict. Both requesters drop req between proposals today. Two `[GSI] judge`
checks hold that behaviour, so the move that fixes it fails them on purpose
and changes them in the same pull request.

### The plane-on leg (`obj_qseamgm`)

GET_AS_PATH needs a grandmaster, and the AVB_INTERFACE event's grandmaster
term needs one that changes. With the plane off there is none, so
`obj_qseamgm` is elaborated as the `gptp` leg is: the plane on, the fabric
clock compressed to 2 MHz so its timers fit, and the PHC at 8 ns per cycle. It
runs the `[GM]` section alone. The two GSI change pulses move on more than the
grandmaster: the GET_AVB_INFO one also on asCapable, the pdelay and the
domain, the GET_AS_PATH one on any change of the served path. The leg grades
both across a grandmaster change.

The station is its own grandmaster from boot (FPGA-gPTP #82), two clocks
after reset. That is an acquisition, and the datapath does not count it: its
grandmaster detector needs a grandmaster before. So a change needs a second
one, and the leg puts a peer on the link
([`qseam_gptp_peer.hpp`](qseam_gptp_peer.hpp)), cut down from
`sim_gmstep.cpp`'s. It stands in for the MAC's launch observer, and it answers
every Pdelay_Req until the port is asCapable. Then it announces a grandmaster
with a better priority1, and that grandmaster's win is the change.

A timeline hook records the served grandmaster (`o_ctl_evt.gm_id`, the split
output beside the windows) and every change output on every clock from reset.
So the pulses and the event are timed against the grandmaster's move, not
against each other, and a second move or a stray event anywhere in the run is
seen.

| Check | What it holds |
|---|---|
| from boot | GET_AVB_INFO serves the station as grandmaster, and GET_AS_PATH walks a path of one, then zero. The acquisition is not counted: GPTP_GM_CHANGED reads 0, and the one AVB_INTERFACE event is the link's, a clock before |
| the change | the served grandmaster moves once, to the peer's. Each change pulse fires once, on that clock, and one AVB_INTERFACE 0 event follows two clocks later, with none for another index |
| across it | a gather opened on the count before the change, with req held on it through the change, then serves entry 0, the count again and GET_AVB_INFO selector 0 as captured before it, each beat on its clock |
| after it | an entry asked alone still serves the last captured path. Fresh captures serve the peer's grandmaster and the path entry by entry (grandmaster, peer, station, then zero), each beat on its clock, and GPTP_GM_CHANGED has moved by one |

### How to modify

- A new selector: add it to the window's `candidates()`. A selector whose
  answer equals another's is left out of the gather; the vacuity guard needs
  three that differ.
- A new shape: add a `build-` and `exec-` pair through `QSEAM_BUILD`, then list
  the case in `ORDINARY_CASES`, give it a `CASE_OPTIONS_<case>` banner, and add
  it to `LEGACY_LEGS` of `test_sim_pool.py`. The page length comes from the
  shape's generated header.
- A latency that changes on purpose: change the window's `latency()` in the
  same pull request, and say why there.
- The peer: it sends no Sync, because the leg grades the grandmaster's
  identity, not time. A check that needs time needs Sync and Follow_Up as
  `sim_gmstep.cpp` sends them. Without Sync the peer's grandmaster lasts only
  the station's syncReceiptTimeout (375 ms, 750000 clocks here). The port then
  ages and the station takes the grandmaster back, a second change, so a check
  placed later than that sees it. A `static_assert` keeps the graded tail well
  inside it.
- A new or renamed check: give it an arm in `query_seam_plants.py`, and name it
  in every arm whose run fails it. The driver refuses a check that no arm
  names, and an arm whose run fails a check it does not name.

### Impact and check

`make qseam-plants` runs `query_seam_plants.py`. It plants 86 defects in
copies of the datapath and of the modules under it, each one clock or one field: a window's live match
removed, a serve stage skipped and every answer zeroed, the word left out of
the counters match, the judge fixed, the event queue's pending bit and type,
the link counters, the GET_AVB_INFO capture, and the edit window's verdicts,
claims, commit, beat detection and stored maps on each port kind. Six plant
in software's write to a map: taken while an edit is asked for, taken between
the steps of a transaction, and on each side the word that reaches the
crossbar alone or the store alone. One arm
runs on the 8x8 only, where the output walk is longer than an input page.
Twenty-seven run on the plane-on leg: the port never enabled; the GET_AVB_INFO
and GET_AS_PATH snapshots never taken, stuck or read live; the path's tail
lost, every entry the head, the live match blind to the ordinal or the kind,
and each AS_PATH capture term dropped on its own; the station's first
grandmaster counted; the served grandmaster stuck at zero or a bit off; each
change pulse missing, doubled or late; the event's grandmaster term, the
event late, both pulses and the event late together, and the event on index
1; and GPTP_GM_CHANGED counting two.

The driver first refuses made-up runs with one extra failure, one missing, a
miscounted tally, the wrong exit status and an unmoved digest. It also refuses
clean listings that failed a check, were cut short or died before the tally.
Then each clean leg runs once, listing its checks: it must pass, print a
digest and list as many checks as it tallies. Every check the 1x1 and
plane-on legs list must be named by an arm.
Each arm must exit with the bench's failure status, fail exactly the checks it
names, and move the digest.

Reverting the pull request that adds the bench removes the two legs. Its first
commit, the `test_sim_pool.py` inventory of the sidmove, sidmove8 and split
legs, stands alone and can stay. Reverting the plane-on pull request removes
`obj_qseamgm`, the peer and its twenty-seven arms, and leaves the two legs as
they were: their digests do not change.

The default run is deterministic and starts from zeroed state. Under
`+verilator+rand+reset+2`, state the datapath does not reset changes some
answers: the stream input's current format, and so the judge's proposal, and
a FRAMES_RX quadlet. The counts of distinct answers, and so of checks, change
with them. The plane-on leg can stop at its boot guard (seeds 1 and 7 do):
GET_AVB_INFO does not serve the station as grandmaster. That is the intended
loud stop, and the guard prints what it got.

Not held here:

- The map restore's hold on the windows (all-fabric only; `dynmap_mutants.py`
  plants it).
- The counters of a running stream, and the clock domain's lock edge.
- In `obj_qseam` and `obj_qseam8`, GET_AS_PATH and the two change pulses:
  with the plane off the AS_PATH count is zero and both pulses are tied low.
  `obj_qseamgm` holds them across a grandmaster change.
- The other GET_AVB_INFO change terms: asCapable moving (its rise raises a
  pulse while the leg waits for it, which is not graded), a pdelay change and
  a domain change (the register file serves domain 0). A second hop in the
  path beyond the peer's.

The same recipe builds the top at another shape and interface count for the
[wire-timing harness](../ctrl_wire_timing/README.md) (#868):
`make build-split SPLIT_SHAPE=endstation_ax7101_8x8 SPLIT_STREAMS=8 SPLIT_IF=2`.
`SPLIT_SHAPE` names the generated config directory, `SPLIT_STREAMS` the
datapath's `N_STREAMS` (`tb_split_top`'s `N_STREAMS_P`), and `SPLIT_IF`
`KL_mbx`'s interfaces. Past one, the package, top and header are the contract
generator's variant (`gen_mailbox.py --variant-interfaces`), written into
`SPLIT_MDIR`. Interface 0 is the datapath's, through `KL_mbx_cdc`. Every
other interface has no datapath behind it: the bench drives it as the
[CPU budget harness](../ctrl_service_budget/README.md#the-test-soc) drives
`KL_mbx`. It gives the link level, and the frames at the mailbox's own byte
boundary, a whole frame at a time between interface 0's. The top
acknowledges the commit at the contract's bound, and holds the windows,
grandmaster and face events idle. `p_mbx_tx_end`, `p_mbx_tx_if` and
`p_mbx_tx_ch` observe each frame leaving `KL_mbx`. The defaults are the
shipping shape with one interface, with the split leg's and the twin's own
command line, so both legs build and run as before. `make print-split-srcs`,
at the same variables, prints the recipe's whole source list: the datapath's,
`KL_mbx`'s (the variant's past one interface) and `tb_split_top`'s. The
wire-timing harness records each of them, so a reused build is refused once
any of them changes.

## The two-placement simulation (`obj_twin_*`, #665)

`make twin` runs one stimulus ([`twin.hpp`](twin.hpp)) on two halves at the
shipping AX7101 shape and compares what each MAC sent
([`twin_compare.py`](twin_compare.py)). The contract is the plan's section S6
as [issuecomment-6716584453](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6716584453),
[issuecomment-6717765106](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6717765106),
[issuecomment-6722002738](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6722002738)
and [issuecomment-6724570965](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6724570965)
amend it.

- **The all-fabric half** ([`twin_fabric.cpp`](twin_fabric.cpp)) is
  `milan_datapath` at `CTRL_SPLIT_P = 0`, provisioned as `milan_baremetal.c`'s
  `milan_init()` does. It makes `configure_fabric()`'s fifteen writes through
  `ctrl_plat_csr.c`, which the platform trace proves equal to
  `milan_baremetal.c`'s. It serves the build's AEM image from main memory and
  runs `nvm_boot()`'s restore walk on blank media to its terminal. Then it
  makes `entity_advertise()`'s two enables.
- **The split half** ([`twin_split.cpp`](twin_split.cpp)) is `tb_split_top`
  with the split image's own platform, `ctrl_plat.c`'s boot and composition.
  [`twin_fw.py`](twin_fw.py) builds that firmware for the host, as the
  firmware's boot test builds it. `mbx_hal.h` is `KL_mbx`'s host port, as in
  `tb/verilator/mbx`'s co-simulation. The CSR window is the datapath's
  AXI4-Lite port, and the flash is the store's blank host model. The boot
  reaches its ready state. The same binary runs the SRP transmit path with
  `--srptx` ([below](#the-split-builds-srp-transmit-path-obj_srptx-867)); the
  wrappers that run links pass straight through here.
- **Two settings are simulation-only.** The processor's and `KL_maap`'s
  millisecond is `TWIN_MS_CYC` (1000) datapath cycles: `PP_TIM_DIV_US_P = 1`,
  `PP_TIM_DIV_MS_P` and `MAAP_CLK_HZ_P`. MAAP's first range is pinned in both
  halves at offset 0x0100 of the pool. The fabric takes it on its `MAAP_CTRL`
  write (`seed_valid`, `seed_offset`), the firmware as
  `CTRL_PLAT_MAAP_PREFERRED`. No product default changes.
- **Both datapaths elaborate alike** apart from the placement: the receive
  filter pruned and the gPTP plane off, as `tb_split_top` has them. Neither
  takes the broad legs' `-G` compressions, and both keep the MAC's lower-frame
  gate, each flipping the frame-end toggle on a frame's last beat.

The split half's millisecond is one `KL_mbx` tick. The bench services the
loop until it owes nothing, so the firmware is never late against its own
clock. The two clocks are never compared. A tick runs only as many datapath
cycles as that service takes, and ends once the MAC is idle. So a frame held
whole in the trunk's frame FIFO, or waiting out the gasket's gap, leaves in a
later tick: the split's times are the loop's, not the RTL's (#1115 moved the
first LeaveAll from 27510 to 27512 with the frames' bytes unchanged).

### The stimulus

Both halves run 75 s of modeled time. One controller enumerates and drives
the entity over AECP and ACMP: READ_DESCRIPTOR, GET_STREAM_FORMAT,
GET_COUNTERS, a bind, probe and unbind, and START and STOP of STREAM_INPUT 0.
A peer probes the MAAP range both halves hold.

A second controller, with its own MAC and entity ID, registers for unsolicited
notifications, so the first controller's commands are notified to it (IEEE
1722.1-2021 7.5.2). Both controllers answer the entity's CONTROLLER_AVAILABLE
as a live controller does (Milan v1.2 5.4.5.3), so each stays registered to
the end of the run.

The first controller also reaches every row of the F5 difference ledger
([issuecomment-6717765106](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6717765106),
item 6):

- a root READ_DESCRIPTOR at configuration 1, and a SET_STREAM_INFO with no
  sub-command;
- a SET_STREAM_FORMAT to the default, a START after the STOP, and a
  LOCK_ENTITY with its UNLOCK;
- the five Milan vendor-unique commands (Milan v1.2 5.4.3, 5.4.4);
- one HDCP_APM PDU with its fixed header, and a reserved message type;
- a second LOCK_ENTITY that it leaves to expire after 60 s (Milan v1.2
  5.4.2.2).

At 7500 ms it reads ENTITY again. Each half has then sent two ENTITY_AVAILABLE,
with available_index 0 and 1, so the descriptor's available_index shows which
one it reports (IEEE 1722.1-2021 Table 7-2;
[issuecomment-6722002738](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6722002738),
item 6).

### The comparison

| Protocol | How the halves are compared |
|---|---|
| ADP, ACMP, MAAP | each protocol's frames in order, raw bytes equal |
| AECP responses | in order, raw bytes equal, apart from the F5 ledger and the owed rows |
| AECP notices | in order within each (command_type, descriptor_type, descriptor_index), `sequence_id` out of the byte compare |
| AECP commands the entity sends | in order per controller, `sequence_id` out of the byte compare |
| MSRP | the declaration state at each half's LeaveAll boundaries: which attributes are declared, with their values, in order, a run of equal states counted as one |
| MVRP | not compared; graded in each half |

Frames are compared as the wire carries them: one shorter than 60 bytes is
padded with zeros to 60, as the SoC's MAC pads it (`LiteEthMACCore`
`with_padding`, `milan_soc.py`). An ADP or MAAP frame one half sent after the
other's last is not a difference while the other's next was not yet due. The
same holds for a CONTROLLER_AVAILABLE command to one controller: the next one
comes 30 to 60 s after the last one's response (Milan v1.2 5.4.5.3), and the
draw follows each half's own frame timing (#1115). Only such a command is
excused, and only when it is the other half's last command to that
controller again, `sequence_id` aside, and its own half's history allows it:
at least 30 s after the controller's response to that half's previous
command, whatever its status, since the firmware's monitor re-arms on any
answer (`aecp.c`), or, when no response came, 250 ms after that command as
its one retry, which carries that command's `sequence_id`.

[`twin_decode.py`](twin_decode.py) reads the captures, and
[`twin_grades.py`](twin_grades.py) grades each half on its own:

- ADP's first `ENTITY_AVAILABLE` within 2000 ms (Milan v1.2 5.6.3.5.2), its
  advertise gaps within 9000 ms (Table 5.50) and its `valid_time` (IEEE
  1722.1-2021 6.2.2.6), an `ENTITY_DISCOVER` answered within 4000 ms;
- MAAP's probe gaps in 500 to 600 ms and its announce gaps in 30000 to
  32000 ms (IEEE 1722-2016 Table B.8);
- each AEM, vendor-unique and HDCP_APM command answered within 240 ms (IEEE
  1722.1-2021 9.3.2.6);
- the notices' `sequence_id` per registered controller: one higher each time,
  no gap and no repeat (Milan v1.2 5.4.5.1);
- the `sequence_id` of the commands the entity sends (CONTROLLER_AVAILABLE):
  per destination controller, higher each time, gaps allowed, and each
  controller's response carrying its command's. IEEE 1722.1-2021 9.2.2.9 says
  only that it "is incremented on each command sent", so the counter may be
  the entity's or the controller's;
- each MRP participant's transmit opportunities (IEEE 802.1Q-2018 10.7.4, with
  Milan v1.2 Table 4.3's values): at most three in 300 ms, each LeaveAll 9.5
  to 15.74 s after the last, and a declaration repeated within 1.74 s;
- each MSRP and MVRP attribute's events, a trace a Table 10-3 Applicant can
  make ([The MRP Applicant grade](#the-mrp-applicant-grade));
- MVRP's VID 2 declared before the first stream frame (Milan v1.2 4.3.2) and
  while a sink is settled (4.4.1), beside the Table 10-3 grade of its events.

### The MRP Applicant grade

The halves send each MSRP attribute a different number of times. The counts
follow the transmit opportunities and the LeaveAll timer's random draw (IEEE
802.1Q-2018 10.7.4.3). So [`twin_mrp.py`](twin_mrp.py) grades each half's
attributes on their own, MSRP's and MVRP's alike
([issuecomment-6724570965](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6724570965),
item 2). Each attribute's events must be a trace the Applicant of Table 10-3
can make, with all its notes.

- **The Registrar is the application's.** MSRP's is Table 10-4 with the cell
  Milan v1.2 4.2.7.2.2 changes for the MSRP application: IN / rLv! goes to MT
  at once. MVRP's is Table 10-4 as printed: IN / rLv! goes to LV.
- **`operPointToPointMAC` is TRUE in both halves**, the port's for both its
  participants. The fabric ties the processor's `p2p_i` to 1. The split's
  firmware configures both participants with it.

The grade reads, for each attribute:

- **Each frame the half sent of the application.** A frame that carries a
  LeaveAll is a txLA! (IEEE 802.1Q-2022 10.7.5.8) for every attribute it
  carries, and the Applicant takes no rLA! with it. The sLA's rLA! reaches
  only the Registrar (10.7.6.6, Table 10-4), where it changes nothing txLA!
  has not. So a fitted declaration keeps its state, and a withdrawal just
  after the LeaveAll sends its Lv (lwSRP #20).
- **A value such a frame leaves out.** It took txLA!, which sends nothing
  only from a state whose txLA! action is none or bracketed, or txLAF!
  (10.7.5.9), which sends nothing from any state. txLAF! is allowed only where
  the frame is full: the frame plus the smallest vector the value could add
  exceeds 1500 octets (`MRPDU_ROOM`). That room is the split's lwSRP buffer
  and no fabric MRPDU is larger, so either half's full frame is full here.
  The sLA's rLA! still reaches the Registrar after txLAF!, so a Registrar
  IN goes to LV, and the value's next Join is JoinMt. The
  `leave-all-omission` plant holds the txLA! case. `twin_mrp.py --selftest`
  holds the txLA! case with the Registrar MT, and the txLAF! case with the
  Registrar MT and with it IN, as well as the Lv after the own LeaveAll and
  the octet counts. It prints the number of checks it ran, counted as they
  run.
- **Any other frame.** It is a tx! for each attribute it carries.
- **Each frame of the stimulus of the application, as received.** None
  reaches either half here, so the Registrar stays MT and
  `operPointToPointMAC` changes no transition. The grade still applies both,
  as the tables state them.
- **The events no frame shows.** periodic! and leavetimer! may happen between
  any two frames.
- **The application's requests.** The grade allows New!, Join! and Lv! only
  where the attribute's next message shows one: a New! before a New, a Join!
  before a declaration's first Join, a Lv! before a Lv. A declaration
  withdrawn and made again with no Lv between them would be the application
  changing its mind unseen, and nothing in the stimulus causes that.

For MSRP, the comparison then compares only the declaration state at the
LeaveAll boundaries: which attributes each half declares there, and their
values. MVRP is not compared. A trace no Applicant can make is a defect, not a
difference
([issuecomment-6722002738](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6722002738),
item 3).

### The ledger and the owed differences

Each F5 ledger row asserts its exact fabric and split values. A row that does
not hold is a finding. The rows are the
[AECP owner's](../../../sw/firmware/ctrl/aecp/README.md#verification-and-limits)
Observed difference rows and its non-AEM contract.

| Row | Fabric | Split |
|---|---|---|
| `root-configuration-index` (row 1) | `BAD_ARGUMENTS`, configuration_index 1 echoed | `SUCCESS`, the ENTITY descriptor at configuration_index 0 |
| `set-stream-info-current-fields` (row 2) | `NOT_SUPPORTED`, the command's fields echoed | `NOT_SUPPORTED`, STREAM_INPUT 0's current fields |
| `system-unique-id` (row 3) | SET and GET refused `NOT_IMPLEMENTED`, echoed | both `SUCCESS`, with the system_unique_id |
| `default-format-override-notice` (row 4) | no SET_STREAM_FORMAT notice | one, to the second controller |
| `reserved-message-type` (non-AEM) | message_type 11, status 1 | nothing |
| `hdcp-apm-data` (non-AEM) | `NOT_IMPLEMENTED`, the HDCP data echoed | `NOT_IMPLEMENTED`, no HDCP data |

The AECP owner's rows 5 and 6 are not rows here. At the processor pin
`a9e84b66` the fabric sends the GET_STREAM_INFO notice for STREAM_INPUT 0's
changed started state, and release notices with flags 1 (UNLOCK), as the split
does. The ledger records only real differences, so the notice comparison holds
both equal
([issuecomment-6722002738](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6722002738),
item 1).

The owed-difference list (`OWED` in `twin_compare.py`) is not the ledger. Each
row names the difference, its cause and the step that owes the fix, and
asserts its exact fabric and split values. A row whose difference has gone is
a finding too: the lane that fixes it deletes the row.

It holds no row at this head. #943 deleted `stream-output-0-dest-mac`, the
split's declared STREAM_OUTPUT 0 notices with stream_dest_mac 0 where the
fabric's carry `91e0f0000100`. The split datapath's face answers a
STREAM_OUTPUT's stream_dest_mac from the fabric MAAP engine's address, which
the split does not build (`hdl/milan/milan_datapath.sv`, `g_no_maap` and
`gsi_answer`'s selector 4). Since #943 the split's firmware answers it from
the Talker's MAAP address, the ACMP source port's
([AECP README](../../../sw/firmware/ctrl/aecp/README.md)), so both halves send
the same four notices (Milan v1.2 5.4.2.10.2, Table 5.11), and
`output-dest-mac-zero` plants the row's old behaviour.
#936 deleted the row before that, `stream-output-0-notices`. It owed the split's
missing notices of STREAM_OUTPUT 0, whose Talker Advertise since #895 is declared
after the PROBE_TX and withdrawn, as the fabric's is (#929). The split now sends
the fabric's four, at the same changes, to the same controllers
([SRP README, Talker declarations](../../../sw/firmware/ctrl/srp/README.md)).
The fabric's ENTITY available_index row (#858) went with processor 801ef228
(#893), which serves the last ENTITY_AVAILABLE's value: both halves now read 1.

Another row, `split-talker-failed`, held the split's Talker Failed for both
sources from boot, never withdrawn, against the fabric's Talker Advertise for
source 0. Its cause, no SRP adapter entry taking MAAP's allocation, went with
#895 (`srp_mbx_allocation`): at its head the split declares no Talker Failed in
this stimulus, and its Talker Advertise for source 0 runs from 5190 ms to its
Leave at 20190 ms, the fabric's from 5200 ms to 20000 ms. #929 deleted the row.
Its Talker attributes are now compared as every other MSRP attribute is, at the
LeaveAll boundaries and against Table 10-3, and `talker-failed-back` plants the
row's old behaviour.

`OWED_GRADES` holds an owed defect that one half's grade finds. Its row asserts
that half's exact behaviour and takes those grade findings out while it holds.
It too is a finding once the defect has gone. It holds no row at this head:
its three, the fabric's MVRP LeaveAll (#857) and its Domain's and VID 2's one
New and JoinIn (#860), went with processor 801ef228 (#893), which fixed them.

The split's MVRP passes the Table 10-3 grade with no row. The Milan v1.2 4.3.2
and 4.4.1 checks stay beside the grade
([issuecomment-6724570965](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6724570965),
item 2).

### The plants

`make twin-plants` runs twenty-one plants. Each must be refused by its words
twice. Against the unplanted capture of the half it plants, every finding must
be about the planted protocol. That control also counts each grade finding the
plant adds to the planted half, or takes from it. Between the placements, the
words must be in a finding the unplanted comparison does not make.

The first three plant the split half as it runs (`twin_split.cpp --plant`).
The rest plant a copy of one half's capture
([`twin_plants.py`](twin_plants.py), through `twin_compare.py --make-plant`).
None plants the fabric's at this head: the six that did landed the fixes of,
or moved the traces of, the owed fabric defects #893's pin fixed.

| Plant | What it changes | Refused by, between the placements |
|---|---|---|
| `byte-flip` | one byte of the second ADPDU | `ADP frame 1 differs at byte 34` |
| `srp-plus-k` | the first Talker vector's FirstValue one higher | `MSRP Talker Advertise stream_id 024b4c4b4c010001` |
| `missing-notification` | the first notice after the STOP_STREAMING response dropped | `the fabric sent and the split did not: AECP notice STOP_STREAMING 0x0005/0 to the second controller` |
| `uncovered-field` | a difference in a field no row covers: one byte of the first STREAM_INPUT 0 GET_STREAM_INFO notice | `AECP notice GET_STREAM_INFO 0x0005/0 frame 0 differs at byte 65` |
| `output-dest-mac-zero` | #943's defect back: the split's declared STREAM_OUTPUT 0 notices with stream_dest_mac 0, STREAM_DEST_MAC_VALID kept | `AECP notice GET_STREAM_INFO 0x0006/0 frame 0 differs at byte 66` |
| `output-notice-dropped` | #936's defect back: the split's STREAM_OUTPUT 0 notices dropped | `the fabric sent and the split did not: AECP notice GET_STREAM_INFO 0x0006/0 to the first controller` |
| `command-byte` | one byte other than `sequence_id` of the first CONTROLLER_AVAILABLE to the first controller | `AECP command 0 differs at byte 33` |
| `command-sequence` | the second CONTROLLER_AVAILABLE to the second controller given the first's `sequence_id` | `the CONTROLLER_AVAILABLE commands to the second controller go from sequence_id 0 to 0` |
| `response-sequence` | the first controller's answer to CONTROLLER_AVAILABLE one `sequence_id` higher | `the first controller's CONTROLLER_AVAILABLE response at ms 52806 carries sequence_id 2, its command's 1` |
| `controller-available-repeats` | the split's last CONTROLLER_AVAILABLE to the second controller sent twice more, 1 and 2 ms later with the next `sequence_id`s, each answered | `[DIFF] the split sent and the fabric did not: AECP command CONTROLLER_AVAILABLE to the second controller` |
| `controller-available-refused-repeats` | the second controller's answer to that command refused (NOT_IMPLEMENTED), and the command sent twice more, 250 and 500 ms later with the next `sequence_id`s, each refused: a refusal is a response | `[DIFF] the split sent and the fabric did not: AECP command CONTROLLER_AVAILABLE to the second controller` |
| `controller-available-fresh-retry` | the answer to that command dropped, and the command sent again 250 ms later with the next `sequence_id`, unanswered: a retry carries its command's | `[DIFF] the split sent and the fabric did not: AECP command CONTROLLER_AVAILABLE to the second controller` |
| `controller-available-destination` | that command's destination MAC with its last octet inverted | `AECP command CONTROLLER_AVAILABLE to the second controller` |
| `controller-available-type` | that command sent as ENTITY_AVAILABLE (`command_type` 0x0002), a trailing command of another type | `[DIFF] the split sent and the fabric did not: AECP command command 0x0002 to the second controller` |
| `table-10-3` | the split's second Domain New sent as JoinMt, as the fabric sends it | `[MRP] split MSRP Domain value 06030002: JoinMt at ms 190 is not an Applicant's message: from AN, Table 10-3's tx! sends New` |
| `received-join` | a peer's Domain JoinIn received at 30500 ms, so the Registrar goes IN | `[MRP] split MSRP Domain value 06030002: JoinMt at ms 31000 is not an Applicant's message: from AA with the Registrar IN, QA with the Registrar IN, Table 10-3's tx! sends JoinIn or nothing` |
| `leave-all-declaration` | the split's Domain withdrawn after 30 s by a legal trace (Lv, then Mt) | `MSRP declarations at the LeaveAll boundaries differ: the fabric's [{Talker Advertise stream_id 024b4c4b4c010000; Domain value 06030002} x1, {Domain value 06030002} x5], the split's [{Talker Advertise stream_id 024b4c4b4c010000; Domain value 06030002} x1, {Domain value 06030002} x1, {none} x3]` |
| `talker-failed-back` | the split's Talker declared as Talker Failed again, as before #895: each Talker Advertise vector re-encoded in place as Talker Failed of the same StreamID and events, code 2 | `MSRP declarations at the LeaveAll boundaries differ: the fabric's [{Talker Advertise stream_id 024b4c4b4c010000; Domain value 06030002} x1, {Domain value 06030002} x5], the split's [{Talker Failed stream_id 024b4c4b4c010000; Domain value 06030002} x1` |
| `leave-all-omission` | the split's first MSRP LeaveAll frame after 20 s carrying the declared Domain, sent without the Domain's vector (its LeaveAll kept) | `[MRP] split MSRP Domain value 06030002: nothing at ms 27512 (a LeaveAll) is not an Applicant's message: from AA, QA, Table 10-3's txLA! sends JoinMt` |
| `mvrp-join-in` | the split's second VID 2 message, a JoinMt with its Registrar MT, sent as JoinIn, as the fabric sends it | `[MRP] split MVRP VID 0002: JoinIn at ms 200 is not an Applicant's message: from AA, Table 10-3's tx! sends JoinMt` |
| `mvrp-received-join` | a peer's VID 2 JoinIn received at 30500 ms, so MVRP's Registrar goes IN | `[MRP] split MVRP VID 0002: JoinMt at ms 31010 is not an Applicant's message: from AA with the Registrar IN, QA with the Registrar IN, Table 10-3's tx! sends JoinIn or nothing` |

### What it finds at this head

ADP, ACMP and MAAP are equal, byte for byte, in order. The AECP responses,
notices and the entity's own commands are equal apart from the ledger, and no
owed row is left. The notices' `sequence_id` runs without a gap or a repeat in both
halves. CONTROLLER_AVAILABLE's rises per controller in both: the fabric counts
per controller (0 and 1 to the second, 0 to the first), the split per entity
(0 and 2 to the second, 1 to the first). Both halves meet every timing bound.
No stream frame is sent and no sink settles in this stimulus, so the 4.3.2
and 4.4.1 checks hold without being tested. At every LeaveAll boundary both
halves declare the Domain, and at the first one, while both declare it, each
half's Talker Advertise for source 0. Each half's Talker passes the Table 10-3
grade: the split's is New twice from 5190 ms, then JoinMt, then Lv at 20190 ms;
the fabric's New twice from 5200 ms, then JoinMt, Lv at 20000 ms, then Mt x5
from 21000 ms.

The comparison reads a Talker attribute by its type and StreamID
(`twin_mrp.declarations`), not its TSpec, and the halves' TSpecs differ: the
split's MaxFrameSize is 217, Milan v1.2 4.3.3.2 Table 4.4's 24 x 8 + 24 + 1
for the entity's 8 channels, the fabric's 73, the same formula at 2, though
both halves' notices carry the 8-channel format (`0205022002006000`). The twin
builds both datapaths at `TALKER_WIRE_CHANS_P`'s default of 2, where the
shipping AX shape builds 8 (`--talker-wire-chans 8`), and the fabric's source 0
declares its `LWSRP_TSPEC` word (`milan_datapath.sv`, the TSpec geometry's
reset). Which of the two sets the 73 is not diagnosed here. Reported on #929,
not held here.

`make twin` exits 0: everything else is a ledger row. The split's
Domain is New twice, then JoinMt (VN, AN, then AA by note 8, then QA). Its
VID 2 is JoinMt from 12 ms: the firmware declares it with Join!, not New!,
which takes VO to VP, then AA, then QA. Both pass the Table 10-3 grade.

At processor 801ef228 (#893) the fabric's pass it too, with no row:

- **The Domain** is New x2 from 200 ms, then JoinMt x78 from 600 ms, with no
  MSRPDU received (Table 10-3: VN, AN, then AA by note 8; #860).
- **VID 2** is New x2 from 5200 ms, then JoinMt x16 from 5600 ms and Lv at
  20000 ms, its Registrar MT throughout (10.7.6.3: sJ sends JoinMt; #860).
- **Its MVRP** sends a LeaveAll at 10201, 20600, 35400, 47000, 58800 and
  71400 ms, after VID 2's Lv as before it (IEEE 802.1Q-2018 10.7.9; #857).

```sh
make -C tb/verilator/milan_dp twin
make -C tb/verilator/milan_dp twin-plants
```

## The split build's SRP transmit path (`obj_srptx`, #867)

`make srptx` runs the split half's binary with `--srptx`
([`srptx.hpp`](srptx.hpp)) on three scenarios and two off-grid controls, and
[`srptx_grade.py`](srptx_grade.py) grades each. The path is the split SoC's:
lwSRP's MRPDU, the SRP adapter's record in the SRP channel's transmit ring,
`KL_mbx_tx`, the byte crossing, the datapath's `ctl_tx_mux`, then the MAC.
MSRP is on 0x22EA and MVRP on 0x88F5.

The bench sees the path in four places:

- **lwSRP's output.** Every MRPDU lwSRP hands the adapter in a transmit
  opportunity, and the adapter's answer: 0 for sent, or a refusal. The binary
  links with `--wrap` for `mrp_transmit`, `mrp_rx` and `mrp_port_configure`,
  so this is the library's own call at its own boundary. The adapter is not
  edited. When lwSRP takes a received MRPDU is recorded too. A poll that sends
  nothing is not: when the adapter polls lwSRP is its own choice (#990).
- **lwSRP's timers.** Every arm of a participant's LeaveAll, periodic, Join
  and Leave timer, and each expiry, read from the public `cs` field around
  the real `shlan_timer_tick` (`--wrap` for `shlan_timer_arm` and
  `shlan_timer_tick`).
- **The mailbox.** The SRP channel's `TX_HEAD` and `TX_TAIL` as the firmware
  writes and reads them, and every `LICENCE` write.
- **The MAC.** Every frame, with the time its first beat left. The policer is
  sampled at the end of each millisecond: the stream gate, the AAF talker's
  gate and the CRF source's licence term.

Each wrapper passes straight through outside `--srptx`. With the wrappers
linked, the twin's split capture is the same, byte for byte.

**Time.** A modeled millisecond is one `KL_mbx` tick. A time is the tick's
millisecond plus the RTL time since the tick: 10 ns a mailbox cycle, 20 ns a
datapath cycle. After a millisecond's service, the RTL runs until neither the
MAC nor the receive side has moved a beat for 2,048 datapath cycles. That is
past `ctl_tx_mux`'s 512-cycle gap and the path's latency. The loop is then
serviced again and drained again. So a committed frame leaves at its RTL time
inside its millisecond, and a received frame is taken, answered and sent
inside it. Without this drain, the twin's half stops clocking once the
firmware owes nothing, and a frame sent right after another leaves about
10 modeled milliseconds later. The firmware's own instructions take no
simulated time. The CPU's cost is S2's harness's figure
([`ctrl_service_budget`](../ctrl_service_budget/README.md)). The capture
records the longest millisecond's RTL time, and the grade refuses a capture
where it reaches 1 ms (`[BENCH]`).

| Scenario | Stimulus | Graded for |
|---|---|---|
| `wire` | the twin's stimulus, run to 600 s, the production composition | `[WIRE]`, `[SA]`, `[TIME]`, `[TX]` |
| `hold` | the same to 40 s, a PROBE_TX of each source at 19.5 s and 19.6 s, a peer's MSRP and MVRP LeaveAll every 200 ms from 20 s to 30 s, and the MAC refusing every beat from 22 s to 29 s, which fills the SRP transmit ring (each rLA! makes the Applicant send again, IEEE 802.1Q-2018 10.7.6.6) | `[WIRE]`, `[SA]`, `[TX]`, and `[TIME]`: a request the hold delays counts from the hold's end, and no interval is measured across it |
| `licence` | a peer's Listener Ready for source 0 at 3 s, its LeaveAll with no re-declaration at 16 s, and its withdrawal (Lv) at 18 s, while the Registrar is in LV; the peer answers each of the split's MSRP LeaveAlls with its JoinIn until its own LeaveAll | every section, with `[608]` and `[LIC]` |
| `licence`, off grid (`licence-16280`, `licence-16240`) | the licence scenario with the peer's LeaveAll at 16,280 ms and at 16,240 ms (`--peer-leave-all-ms`), off the 1,000 ms grid of lwSRP's periodic timer: 100 ms and 60 ms after a Join expiry that found nothing to send | every section, as `licence` |

**The licence scenario's fixture.** At this base every split source declares
Talker Failed. The platform configures its sources unallocated, and the
adapter entry that re-declares a source once MAAP allocates is deferred until
S2b ([plat README, Not yet done](../../../sw/firmware/ctrl/plat/README.md#not-yet-done);
[issuecomment-6505997821](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6505997821),
item 3). No split talker can hold a licence, so nothing can stop. The licence
scenario alone wraps `srp_mbx_init`, and hands the adapter source 0 allocated
at MAAP's pinned range, the address MAAP takes in this simulation, as that
entry would. The fixture is the scenario's input, not the platform's, and
every finding of that scenario names it. Until that entry lands, the #608
case is held in the split build only under the fixture.

| Section | What it holds | Authority |
|---|---|---|
| `[WIRE]` | every MSRP and MVRP frame is a well-formed MRPDU: ProtocolVersion, AttributeType and AttributeLength, the MSRP AttributeListLength with its AttributeList EndMark where it ends, each vector, each AttributeList EndMark and the PDU EndMark, nothing after it but zeros; at most 1,500 octets, and the frame at most 1,500 bytes; one Message per AttributeType; no attribute value twice in one MRPDU; a LeaveAll on every AttributeType of its application (MSRP 1 to 4, MVRP 1); the group address of its application. `srp_wire_compare.py`'s decoder also reads every MSRP frame | IEEE 802.1Q-2018 10.8.1, 10.8.2, 10.7.9, 10.8.2.6, 35.2.2.1/.2, 11.2.3.1.3; lwSRP PR #18; [issuecomment-6087462816](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6087462816) |
| `[SA]` | every MRPDU's source address is the port's MAC, from the first frame after reset | #839; IEEE 802.1AC-2016 11.1 |
| `[TIME]` | per participant, at egress, each bound widened by the approved service allowance, T_svc = 20 ms. No four transmit opportunities in 1.5 x JoinTime less T_svc (280 ms); each transmit opportunity a Join timer sent within JoinTime's range, 180 to 240 ms, of the one before, widened by T_svc on each side (160 to 260 ms); each request answered within JoinTime + T_svc (220 ms) by a frame lwSRP built after it, a request being an expiry of lwSRP's periodic or LeaveAll timer or the arrival of a peer's LeaveAll; that frame built within the same 220 ms, in a hold too, unless the adapter refused an MRPDU; the answer to the LeaveAll timer carries the LeaveAll, unless a peer's came first; the answer to a peer's LeaveAll declares every value the application declares (New, JoinIn or JoinMt), or withdraws it (Lv): an In or an Mt does neither; after a New, or a declaration's first message, the attribute's next message within JoinTime + T_svc (220 ms); each LeaveAll within LeaveAllTime to 1.5 x LeaveAllTime of the last one sent or received, or of reset, with the transmit opportunity's wait (JoinTime) added (9,780 to 15,220 ms), and none missing before a peer's LeaveAll or the run's end | IEEE 802.1Q-2018 10.7.4.1, 10.7.4.3, 10.7.11 (a point-to-point participant's requested transmit opportunity), Tables 10-3, 10-5 and 10-7; Milan v1.2 4.2.7.1.1 and Table 4.3 for the timer values ([FR_NFR](../../../docs/reference/FR_NFR.md) 3.4.1); #867 item 3; [issuecomment-6681686082](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6681686082), item 3 |
| `[TX]` | every MRPDU the adapter accepted left the MAC, byte for byte, in the order accepted, and nothing else did; while the MAC was held, the adapter refused an MRPDU with the ring too full for its record, and the MRPDU it refused was the next one it sent | #867 item 4; the adapter's retention ([SRP README](../../../sw/firmware/ctrl/srp/README.md#protocol-commitments)) |
| `[608]` | the talker held its licence before the peer's LeaveAll, and stopped at the LeaveTime deadline that LeaveAll started, within T_svc, not at one the withdrawal restarted; no stream frame left after the gate closed | #608; IEEE 802.1Q-2018 Table 10-4 (LV/rLv! is no transition); Milan v1.2 4.2.7.2.2 (only IN/rLv! changes) |
| `[LIC]` | at every millisecond, the policer's ACTIVE, admitted and stream gate equal the `LICENCE` the firmware last wrote; the AAF talker's gate opens only under source 0's licence; the CRF source's term reads the top gate bit; no stream frame leaves while no source holds a licence | #867 item 6; Milan v1.2 5.3.7.3 |
| `[SID]` | the licence scenario: a stream leaves, and every stream frame's AVTPDU stream_id is one a Talker Advertise the split declared on the wire carries: the datapath stamps `SRC_SID_HI:SRC_SID_LO`, which the MAAP adapter writes before the source's `DA_GATE` bit opens | #905; [`KL_mbx_pkg.sv`](../../../hdl/milan/mailbox/KL_mbx_pkg.sv) `SRC_SID_LO`; IEEE 1722-2016 4.4.4.8; Milan v1.2 5.3.7.5 |
| `[BENCH]` | the bench's own assumptions: each modeled millisecond under 1 ms of RTL time, lwSRP's port timers where the bench finds them, and the adapter configuring lwSRP with the firmware's JoinTime constant; and the scenario itself: its hold, its fixture, its length (`wire` runs 600 s; the grader takes a shorter run only with `--ms`), and each peer frame the rules need, applied when due and saying what the scenario sends: its message, stream, event and state; and transmit opportunities that hold as many MRPDUs as the adapter accepted | `srptx.hpp`, `srptx_evidence.py` |
| `[RX]` | lwSRP took the peer's MRPDUs one for one, in order and byte for byte | `srptx_evidence.py` |
| `[TMR]` | each participant's timers, to the run's end: every arm followed by its expiry in the centisecond it is due; the periodic timer running 900 to 1,500 ms and the LeaveAll timer 9,500 to 15,500 ms, each armed again at its expiry, and each periodic arm for a time in that range, the last one too; the LeaveAll timer armed at reset, armed again where lwSRP took a peer's LeaveAll, and before its expiry nowhere else; one Join timer arm for each MRPDU the adapter accepted | IEEE 802.1Q-2018 10.7.4.1, 10.7.4.3, 10.7.4.4; Milan v1.2 Table 4.3; `srptx_evidence.py` |

**Three modules.** [`srptx_capture.py`](srptx_capture.py) reads a capture and
matches each event to the frame that carries it.
[`srptx_evidence.py`](srptx_evidence.py) names what a capture must hold and
does not. [`srptx_grade.py`](srptx_grade.py) holds the rules on what is
matched. A rule grades the events it finds, so a capture that lacks them proves
nothing, and the second module refuses it.

**What it is for.** The grade refuses a product that breaks a rule, and a
capture that lost events or holds too few of them.

**What it does not judge.**

- A capture rewritten by hand.
- Which values the application should declare, and when it should withdraw one.
  An answer is held to what the frames before it declared, and an Lv in it is
  taken as the application's own withdrawal.
- The Registrar's state in a frame: In or Mt, JoinIn or JoinMt.
- The Leave timer, but for the one `[608]` holds.
- Where in its range the LeaveAll timer is drawn.
- The CPU's time: the firmware's instructions take none here.
- Two kinds of request, named below under "What it does not date".

**A request is an event, not a poll.** Until #990 the grade dated a request
from lwSRP's last transmit poll that sent nothing. The adapter polls lwSRP only
when an MRPDU is due, so that poll can be most of a second old while the frame
leaves in time. Now a request is what makes lwSRP owe a transmit opportunity:
an expiry of its periodic or its LeaveAll timer, or a peer's LeaveAll at the
port. The rule holds the whole path, from the timer or the port through the
adapter, the ring, `KL_mbx_tx` and `ctl_tx_mux` to the MAC.

**Which frame answers it.** The first MRPDU of the application that lwSRP
built once it had the request. Two identities decide that, and both follow an
order the path keeps:

- A frame at the MAC is the MRPDU the adapter accepted at the same place in
  the order. lwSRP built that MRPDU in the transmit opportunity where it first
  offered it. When the adapter refuses an MRPDU, lwSRP keeps it and offers the
  same one again, so it still belongs to its first offer. A frame that waited
  behind a hold is therefore no answer to what came after lwSRP built it.
- A peer's LeaveAll reaches lwSRP in the call that took it. The bench records
  each received MRPDU the adapter hands lwSRP, its bytes and lwSRP's answer,
  and the k-th MRPDU of an application at the port is the k-th that lwSRP took.

The answer is then timed at the MAC. Where a hold begins before the bound is
over, the bound counts from the hold's end; a hold that begins later excuses
nothing.

A hold stops the MAC, not lwSRP. So the answer must also be built within the
same bound, in a hold too. That bound moves only for a refusal: while the
adapter has no room in the ring, it counts from the refusal's end.

The report gives, for each application, how many requests were
graded, how many of those from a hold's end, how many the run's end cut off,
and the longest answer no hold delayed. An application with no request graded
is a finding.

**Whose frame it is.** lwSRP's Join timer holds every transmit after one until
it expires (`join_wait`). What was asked before the expiry leaves at the
expiry, so such a frame is the Join timer's, and the grade measures its
interval from the frame before. A LeaveAll frame the Join timer held counts
too. A frame with a request between the last Join expiry and itself answers
that request, and has no upper Join bound. The off-grid controls hold that
case: the peer's LeaveAll at 16,280 ms lands 100 ms after a Join expiry that
found nothing to send, and lwSRP answers at 16,281.047 ms, 281.043 ms after
the frame before.

**What it does not date.** Two kinds of request. By IEEE 802.1Q-2018
Table 10-3 a peer's Lv, JoinMt or Mt can also make the Applicant ask for a
transmit opportunity. The grade reads the frame that answers one as the Join
timer's, so a stimulus that sends one between two periodic expiries can be
refused with no defect. The licence scenario sends its Lv at 18,000 ms, where
the periodic timer expires. The firmware's own requests, a declaration or a
withdrawal, stand in no timer and no received MRPDU. A frame that declares a
value anew or withdraws one can therefore come at any time after a Join
expiry, and the upper Join bound is not held for it. An In or an Mt declares
and withdraws nothing, so the bound is held for a frame of those alone. The
next message of a new declaration is held, by its own rule.

`[TX]` aligns the two sequences by position: equal, a swapped pair, one
accepted and lost, or one sent and never accepted. Periodic MRPDUs repeat byte
for byte, so it never searches ahead. A frame matches an accepted MRPDU only
if it left in the millisecond of its acceptance or the next, or behind a hold.
Identical MRPDUs queued behind one hold cannot be told apart, so a loss among
them is named at the first position no frame can fill.

The split leg's `[POL]` section (`make split`) holds the same licence path
per bit, for every talker of the shape.

### What it finds

Every scenario and both off-grid controls grade with no finding (#990). From
#810 to #990 each of them reported `[TIME]` findings, all from the bench's old
date of a request. From #901 to #990 the hold scenario did not fill the ring.

**What fills the ring.** lwSRP sends at most one MRPDU of each application a
JoinTime, so a hold must last long enough. A probed source declares its Talker
for 15 s, so the probes at 19.5 s keep two Talkers declared through the hold.
Before the MAC stand `KL_ctl_tx_fifo`'s 256 beats and then the ring's 512
words. In the hold the adapter offers two Talkers and the Domain, an MSRP MRPDU
of 78 octets, and an MVRP MRPDU of 12. The ring refuses the first one 5.5 s into
the hold, which lasts 7 s.

| Scenario | MRPDUs | Measured |
|---|---|---|
| `wire` | 1,303, each accepted and sent | the first MRPDU at 1 ms after reset; one frame per transmit opportunity (654 MSRP, 649 MVRP) |
| `hold` | 171, each accepted and sent | the ring held 510 of its 512 words when the adapter refused a 25-word MSRP record at 27,520 ms; it kept that MRPDU, retried it 591,998 times, and sent it first when the MAC resumed at 29,000 ms; the queue left about 10 us apart |
| `licence` | 68, each accepted and sent | the licence from 3,002 ms; the peer's LeaveAll armed the Listener's Leave timer at 16,001 ms, and the withdrawal re-armed nothing; it expired at 21,000 ms, and `LICENCE` was cleared 1.2 us after that tick; the stream gate closed that millisecond; 119 stream frames, the last at 20,960 ms |
| `licence-16280`, `licence-16240` | 68 each, each accepted and sent | the Join timer expired at 16,180.001 ms with nothing to send; lwSRP answered the peer's LeaveAll at 16,281.047 ms and at 16,241.047 ms, 281.043 and 241.043 ms after the frame before: each a requested transmit opportunity |

The egress interval error per MRP timer in the `wire` scenario, in us. The
interval error is each egress interval less the interval its timer was armed
with: for JoinTime, 180 ms after the frame that armed it; for periodic, 1 s
after a periodic frame; for LeaveAll, the draw armed at the earlier LeaveAll's
expiry. "After the tick" is each frame's egress after the tick its timer
expired at.

| Participant | Timer | N | Interval error min / mean / max | After the tick min / mean / max |
|---|---|---:|---|---|
| MSRP | JoinTime | 18 | -1,008.26 / -55.12 / 2.66 | 2.82 / 3.09 / 3.44 |
| MSRP | periodic | 547 | -0.03 / 0.00 / 0.03 | 2.82 / 2.85 / 3.80 |
| MSRP | LeaveAll | 40 | -90,000.00 / 250.00 / 89,999.97 | 5.48 / 6,284.56 / 90,005.49 |
| MVRP | JoinTime | 22 | -1,008.26 / -48.76 / 9.50 | 3.54 / 5.95 / 13.15 |
| MVRP | periodic | 541 | -9.61 / 0.00 / 9.61 | 3.54 / 13.12 / 14.20 |
| MVRP | LeaveAll | 37 | -40,012.40 / -0.00 / 40,012.41 | 3.64 / 2,861.09 / 40,016.05 |

N counts the intervals. A LeaveAll frame the Join timer held counts in the
JoinTime interval, and its egress after the tick counts under LeaveAll. So
9 MSRP and 12 MVRP Join timer frames are measured after the tick.
The JoinTime error's -1.01 ms is the centisecond grid. A Join timer armed by a
frame 1 ms after a tick expires on its eighteenth tick, 179 ms later. The
LeaveAll's 90 and 40 ms are the transmit opportunity's wait. A LeaveAll timer
that expires while the Join timer runs waits for it (IEEE 802.1Q-2018
10.7.4.1), within JoinTime. The MVRP frame of an opportunity leaves about
11 us after the MSRP frame of the same millisecond, behind `ctl_tx_mux`'s gap.
The largest egress after a Join or periodic tick, 14.20 us, is far inside the
20 ms T_svc. In every scenario and off-grid control, each transmit
opportunity a Join timer sent left 178.948 to 180.010 ms after the one before,
inside 160 to 260 ms. Frames that declare anew or withdraw stand apart: four of
them left later, 240.002 to 601.051 ms, when the firmware asked for them.
The grade dates 1,644 requests in the five runs, and the runs' ends cut off
none. 84 of them, in `hold`, count from the hold's end. The other 1,560 were
answered within 180.015 ms, inside 220 ms. Every answer was built within
181.003 ms of its request, or of the adapter's refusal.

The Join bound is JoinTime's range, not the 180 ms the adapter configures
(`CTRL_LOOP_JOIN_CS`), widened on each side. A frame delayed within T_svc
shortens the interval after it, and the lower bound leaves room for that.

The split's AAF frames carried stream_id 0 until #905: no firmware wrote the
publication block's `SRC_SID`, so the datapath's framer read 0 once a talker
streamed. The MAAP adapter now writes each source's before its `DA_GATE` bit
opens ([maap README](../../../sw/firmware/ctrl/maap/README.md)), and `[SID]`
holds every stream frame's stream_id to the one the split's own Talker
Advertise declares.

### The plants and the mutants

`make srptx-plants` plants each check's defect into a copy of a capture
([`srptx_plants.py`](srptx_plants.py)). Each must be refused by its words,
and no finding of its unplanted capture may hold them. A plant on a `[TIME]`
bound sits 1 ms past what #867 item 3 allows. The plants hold item 3's 20 ms
as their own figure, apart from the grade's, so a grade bound off item 3's
fails them.

| Plant | Scenario | Refused by |
|---|---|---|
| `malformed-endmark` | wire | `MSRP AttributeList EndMark missing where its AttributeListLength ends` |
| `doubled-declaration` | wire | `MSRP Domain value 06030002 declared 2 times in one MRPDU` |
| `doubled-message` | wire | `2 Messages of AttributeType 4, not one per AttributeType` |
| `leave-all-wrong-type` | wire | `a LeaveAll on AttributeTypes [4], not on every MSRP AttributeType [1, 2, 3, 4]` |
| `oversized` | wire | `past 1500 octets and the 1500-byte frame` |
| `zero-source` | wire | `[SA] MSRP frame at ms 1 from 000000000000, not the port's MAC` |
| `join-late` | wire | `followed at ms 230, past JoinTime + T_svc (220 ms` |
| `join-late-past-t-svc` (the second and third MSRP frames and their records later, the second 221 ms after the first) | wire | `followed at ms 222, past JoinTime + T_svc (220 ms` |
| `join-early-past-t-svc` (a short Join timer: the second and third MSRP frames, their records and timers earlier, the second 159 ms after the first) | wire | `a Join timer's transmit opportunity at ms 160, 159.000 ms after the one before, outside JoinTime's range widened by T_svc (160 to 260 ms` |
| `join-interval-late` (a long Join timer: its frame after an MSRP LeaveAll 261 ms after that LeaveAll, where no New is followed) | wire | `a Join timer's transmit opportunity at ms 41121, 261.000 ms after the one before, outside JoinTime's range widened by T_svc (160 to 260 ms` |
| `acknowledgement-late` (a long Join timer: the frame after the split's MSRP LeaveAll, which adds the Registrar's In alone, 261 ms after it) | licence | `a Join timer's transmit opportunity at ms 14441, 261.000 ms after the one before, outside JoinTime's range widened by T_svc (160 to 260 ms` |
| `requested-late` (the MSRP frame that answers the periodic timer at ms 1000, its record and the Join timer it armed, 221 ms after that expiry) | wire | `MSRP: the periodic timer's expiry at ms 1000.001 was followed at ms 1221, 221.000 ms later, past JoinTime + T_svc (220 ms` |
| `requested-late-mvrp` (the same move of the MVRP frame, the MSRP one in time) | wire | `MVRP: the periodic timer's expiry at ms 1000.001 was followed at ms 1221, 221.000 ms later, past JoinTime + T_svc (220 ms` |
| `silent-before-hold` (no MSRP MRPDU from ms 20600 to the hold, at the MAC and at the adapter) | hold | `MSRP: the peer's LeaveAll at ms 20600.000 was followed at ms` |
| `silent-in-hold` (no MSRP MRPDU built from ms 22200 to 23400, in the hold, which hides the silence at the MAC) | hold | `MSRP: the peer's LeaveAll at ms 22200.000 was answered by an MRPDU lwSRP built at ms` |
| `request-unanswered` (no MSRP MRPDU taken by lwSRP) | hold | `MSRP: the peer's LeaveAll at ms 20000.000 was never followed, past JoinTime + T_svc` |
| `peer-answered-late` (the MSRP frame that answers the peer's LeaveAll at ms 16000, its record and the Join timer it armed, 221 ms after it; the periodic timer's frame of the same millisecond was built before lwSRP took the LeaveAll) | licence | `MSRP: the peer's LeaveAll at ms 16000.000 was followed at ms 16221, 221.000 ms later, past JoinTime + T_svc (220 ms` |
| `peer-answered-late-mvrp` (peer-answered-late's move of the MVRP frame that answers the peer's MVRP LeaveAll at ms 20100, before the hold) | hold | `MVRP: the peer's LeaveAll at ms 20100.000 was followed at ms 20321, 221.000 ms later, past JoinTime + T_svc (220 ms` |
| `peer-answered-in-part` (the MSRP frame that answers the peer's LeaveAll at ms 16000, and its record, without the Talker Advertise) | licence | `MSRP: the peer's LeaveAll at ms 16000.000 was answered by an MRPDU that does not declare MSRP Talker Advertise stream_id 024b4c4b4c010000` |
| `peer-answered-undeclared` (the same frame and its record, the Talker Advertise as Mt) | licence | `MSRP: the peer's LeaveAll at ms 16000.000 was answered by an MRPDU that does not declare MSRP Talker Advertise stream_id 024b4c4b4c010000` |
| `queue-late` (every frame from the hold's end on leaves 220 ms later, those the hold kept too) | hold | `MSRP: the peer's LeaveAll at ms 27600.000 was followed at ms` |
| `held-answered-late` (the first MSRP frame lwSRP built after the hold, its record and the Join timer it armed, 221 ms after the hold's end, where the MRPDUs built before leave) | hold | `MSRP: the periodic timer's expiry at ms 29000.001 was followed at ms 29221, 220.999 ms later, past JoinTime + T_svc (220 ms` |
| `leave-all-hidden` (the split's MSRP LeaveAll frame and its record without the LeaveAll, before the peer's LeaveAlls start) | hold | `MSRP: the LeaveAll timer's expiry at ms 14030.001 was followed at ms 14180 by an MRPDU without its LeaveAll` |
| `leave-all-late` (the split's first MSRP LeaveAll in the next MSRP frame, 820 ms later) | wire | `MSRP: the LeaveAll timer's expiry at ms 14030.001 was followed at ms 14180 by an MRPDU without its LeaveAll` |
| `leave-all-owed` (a first LeaveAll timer of 1,700 cs: no LeaveAll of the split's before the peer's at ms 16000) | licence | `[TIME] MSRP: the peer's LeaveAll at ms 16001.043 16001.043 ms after the last LeaveAll (reset)` |
| `receive-lost` (lwSRP's take of one of the peer's MSRP LeaveAlls) | hold | `[RX] MSRP: the peer sent 50 MRPDUs and lwSRP took 49` |
| `receive-mistaken` (lwSRP's take of the peer's LeaveAll gone, and an MRPDU the peer did not send taken 40 ms after it) | licence | `[RX] MSRP: the peer sent 5 MRPDUs and lwSRP took 5; they part at MRPDU 4, sent at ms 16000` |
| `receive-lost-mvrp` (lwSRP's take of the peer's last MVRP LeaveAll) | hold | `[RX] MVRP: the peer sent 50 MRPDUs and lwSRP took 49` |
| `receive-doubled` (the peer's last MSRP LeaveAll taken by lwSRP twice) | hold | `[RX] MSRP: the peer sent 50 MRPDUs and lwSRP took 51` |
| `receive-early` (lwSRP's take of the peer's LeaveAll 10 ms before it came) | licence | `[RX] MSRP: the peer sent 5 MRPDUs and lwSRP took 5; they part at MRPDU 4, sent at ms 16000` |
| `expiries-unseen` (no expiry recorded) | wire | `[TMR] MSRP: the periodic timer was armed at ms 1000 before its expiry` |
| `timers-unseen` (no timer recorded) | wire | `[TMR] MSRP: the LeaveAll timer was not armed at reset` |
| `timers-unseen-mvrp` (no MVRP timer recorded) | wire | `[TMR] MVRP: the LeaveAll timer was not armed at reset` |
| `join-stopped` (the MSRP Join timer's third expiry gone, which no arm follows at once) | wire | `[TMR] MSRP: the Join timer was due at ms 540 and never expired` |
| `leave-all-stopped` (the MSRP LeaveAll timer's arms and expiries gone after its first expiry) | wire | `[TMR] MSRP: the LeaveAll timer was not armed after its expiry at ms 14030` |
| `expiry-late` (the MSRP periodic timer's second expiry, and the arm it makes, 10 ms late) | wire | `[TMR] MSRP: the periodic timer was due at ms 2000 and never expired` |
| `expiry-early` (the MSRP periodic timer's second expiry, and the arm it makes, 10 ms early) | wire | `[TMR] MSRP: the periodic timer expired at ms 1990, due at ms 2000` |
| `periodic-stopped` (no MSRP periodic arm or expiry after the second) | wire | `[TMR] MSRP: the periodic timer was due at ms 3000 and never expired` |
| `periodic-once` (an MSRP periodic timer never armed after its first expiry) | wire | `[TMR] MSRP: the periodic timer was not armed after its expiry at ms 1000` |
| `periodic-slow` (an MSRP periodic timer of 3 s) | wire | `[TMR] MSRP: the periodic timer had not expired by ms 2500, armed at ms 1000` |
| `periodic-fast` (an MSRP periodic timer that runs 800 ms once) | wire | `[TMR] MSRP: the periodic timer ran 800 ms to ms 1800` |
| `last-millisecond-lost` (the last millisecond's frames, records and timers gone) | wire | `[TMR] MSRP: the periodic timer was due at ms 600000 and never expired` |
| `leave-all-rearmed` (the MSRP LeaveAll timer armed again with no LeaveAll received) | wire | `[TMR] MSRP: the LeaveAll timer was armed at ms 3000 before its expiry, due at ms 14030` |
| `join-unseen` (no MSRP Join timer recorded) | wire | `[TMR] MSRP: 0 Join timer arms for 654 MRPDUs the adapter accepted` |
| `too-short` (the first 900 ms alone) | wire | `[TIME] MSRP: no request to grade in 900 ms` |
| `wire-cut` (the first 3 s alone) | wire | `[BENCH] a wire run of 3000 ms, not 600000` |
| `fixture-unseen` (the licence fixture reported off) | licence | `[BENCH] the licence scenario ran without the licence fixture` |
| `peer-leave-all-unseen` (the peer's LeaveAll, which has no one time, never applied) | licence | `[BENCH] the licence scenario's MSRP LeaveAll, the peer, no re-declaration was never applied` |
| `one-peer-unseen` (one of the peer's fifty MSRP LeaveAlls never applied) | hold | `[BENCH] the hold scenario's MSRP LeaveAll, the peer due at ms 25000 was never applied` |
| `relabelled` (the wire capture named hold) | wire | `[BENCH] a hold run of 600000 ms, not 40000` |
| `peer-unseen` (no peer frame applied) | hold | `[BENCH] the hold scenario's MSRP LeaveAll, the peer due at ms 20000 was never applied` |
| `hold-unseen` | hold | `[BENCH] the hold scenario held the MAC in [], not in [[22000, 29000]]` |
| `peer-empty` (the peer's MRPDUs without their bytes, and none taken) | hold | `[BENCH] the hold scenario's MSRP LeaveAll, the peer at ms 20000 is no MRPDU, not MSRP LeaveAll` |
| `withdrawal-elsewhere` (the peer's withdrawal for another stream) | licence | `[BENCH] the licence scenario's MSRP Listener Ready Lv at ms 18000 is MSRP Listener 024b4c4b4c010001 Lv Ready, not MSRP Listener 024b4c4b4c010000 Lv Ready` |
| `opportunities-unseen` (no transmit opportunity recorded) | wire | `[BENCH] MSRP: the recorded transmit opportunities hold 0 MRPDUs, and the adapter accepted 654` |
| `stimulus-unseen` (the peer's withdrawal never applied) | licence | `[BENCH] the licence scenario's MSRP Listener Ready Lv due at ms 18000 was never applied` |
| `rate` | wire | `four transmit opportunities in` |
| `leave-all-missing` | wire | `after the last LeaveAll (reset), outside 9780 to 15220 ms` |
| `bench-overrun` | wire | `[BENCH] a modeled millisecond took 1200.000 us of RTL time` |
| `timer-layout` | wire | `[BENCH] a Join timer arm outside its participant's state` |
| `records-empty` (the adapter's records without their bytes) | hold | `[TX] the MSRP MRPDU the adapter accepted at ms 1 never left the MAC` |
| `records-cut` (the adapter's records without the PDU EndMark) | hold | `[TX] the MSRP MRPDU the adapter accepted at ms 1 never left the MAC` |
| `dropped-under-backpressure` | hold | `never left the MAC` |
| `reordered` | hold | `out of the order accepted` |
| `backpressure-unseen` | hold | `never saw the SRP transmit ring full` |
| `refused-with-room` | hold | `the ring had room` |
| `retention-lost` | hold | `was not the next MSRP MRPDU the adapter sent` |
| `late-stop` | licence | `[608] the talker stopped at ms 23000.001, not at the LeaveTime deadline` |
| `never-stopped` | licence | `[608] the talker never stopped` |
| `stream-after-stop` | licence | `stream frame(s) after the stream gate closed` |
| `gate-not-licence` | licence | `the policer reads active 0x1, admitted 0x1, gate 0x0, and the firmware's LICENCE is 0x1` |
| `aaf-without-licence` | licence | `AAF talker's gate is open without` |
| `stream-without-licence` | licence | `while no source holds its licence` |
| `stream-id-unwritten` | licence | `which no Talker Advertise the split declared carries` |

Each control makes the same move to 1 ms inside the bound, and must grade
with no finding. Together with its plant, it holds the grade's bound to the
millisecond item 3 sets.

| Control | Scenario | Moves |
|---|---|---|
| `join-late-within-t-svc` | wire | `join-late-past-t-svc`'s frames, the second 219 ms after the first |
| `join-early-within-t-svc` | wire | `join-early-past-t-svc`'s frames, the second 161 ms after the first |
| `join-interval-late-within` | wire | `join-interval-late`'s frame, 259 ms after that LeaveAll |
| `requested-within` | wire | `requested-late`'s frame, 219 ms after the expiry |
| `peer-answered-within` | licence | `peer-answered-late`'s frame, 219 ms after the LeaveAll |
| `held-answered-within` | hold | `held-answered-late`'s frame, 219 ms after the hold's end |

Each off-grid control must grade with no finding and hold its case. That
case is the first MSRP frame after the peer's LeaveAll, sent after a Join
expiry that found nothing to send: a requested transmit opportunity, not the
Join timer's. A stimulus that no longer reaches the case fails
`make srptx-plants`.

`make srptx-mutants` plants the defect in the code itself
([`srptx_mutants.py`](srptx_mutants.py)). Each arm plants one line in a copy
of lwSRP, the SRP adapter, the MAAP adapter or the datapath, and builds the
split half through its own recipe: `twin_fw.py --replace` for a firmware
unit, `DP_SRC` for the datapath. It then runs the arm's scenario, and the grade must report the arm's
words. A clean control first builds the tracked sources the same way, and
each scenario an arm runs must grade with no finding. A build failure is never
a catch, and only a whole grade counts, for a control and for an arm: the
simulation exits 0, the grader writes a new report of that scenario and run
length whose findings are a list of texts, and its exit status is 1 with
findings and 0 without. Each defect stands where it reaches the wire. The adapter counts the
JoinTime itself, so a shorter timer in lwSRP alone changes no frame, and the
datapath stamps the station MAC (#839), so a wrong address from the firmware
does not leave.

| Arm | Planted in | Scenario | Refused by |
|---|---|---|---|
| an AttributeList EndMark of 0x0001 | lwSRP `tx_close` | wire, 3 s | `MSRP AttributeList EndMark missing where its AttributeListLength ends` |
| each declaration encoded twice | lwSRP `tx_message` | wire, 3 s | `declared 2 times in one MRPDU` |
| a LeaveAll on the last AttributeType alone | lwSRP `mrp_transmit` | wire, 16 s | `a LeaveAll on AttributeTypes [4], not on every MSRP AttributeType [1, 2, 3, 4]` |
| a refused MRPDU reported sent | the adapter's `send_pdu` | hold | `never left the MAC` |
| a source address stamped 0 | `milan_datapath.sv`, `ctl_sa_stamp` | wire, 3 s | `[SA] MSRP frame at ms 1 from 000000000000, not the port's MAC` |
| a Join timer of 23 centiseconds | lwSRP `mrp_transmit` | wire, 3 s | `MSRP: the periodic timer's expiry at ms 1000.001 was never followed` |
| a JoinTime of 10 centiseconds | the adapter's `SRP_JOIN_CS` | wire, 3 s | `ms after the one before, outside JoinTime's range widened by T_svc (160 to 260 ms` |
| a JoinTime of 15 centiseconds | the adapter's `SRP_JOIN_CS` | wire, 3 s | `ms after the one before, outside JoinTime's range widened by T_svc (160 to 260 ms` |
| a LeaveAll drawn past 1.5 x LeaveAllTime | lwSRP `leaveall_draw` | wire, 40 s | `outside 9780 to 15220 ms` |
| a withdrawal in LV that restarts LeaveTime (#608) | lwSRP's Registrar table | licence | `[608] the talker stopped at ms` |
| a LeaveAll that waits for the next periodic transmission (#990) | the adapter's `tick` | wire, 29 s | `MSRP: the LeaveAll timer's expiry at ms 27510.001 was followed at ms 28000` |
| a transmit opportunity passed over after the hold (#990) | the adapter's `build_mrpdu` | hold | `MSRP: the peer's LeaveAll at ms 29000.000 was followed at ms 29360` |
| no MSRP transmit opportunity for 1,200 ms once an MRPDU waits in the ring (#990) | the adapter's `build_mrpdu` | hold | `MSRP: the peer's LeaveAll at ms 25000.000 was answered by an MRPDU lwSRP built at ms` |
| a peer's LeaveAll that does not reach the Talker Advertises (#990) | lwSRP's `rx_on_leaveall` | hold | `was answered by an MRPDU that does not declare MSRP Talker Advertise stream_id` |
| an acknowledgement in a declaration's place after a peer's LeaveAll (#990): the first Talker Advertise after it is sent as In | lwSRP's `rx_on_leaveall` and its ThreePackedEvent | licence | `MSRP: the peer's LeaveAll at ms 16000.000 was answered by an MRPDU that does not declare MSRP Talker Advertise stream_id 024b4c4b4c010000` |
| a LeaveAll timer that a peer's MSRP LeaveAll does not restart (#990) | lwSRP's `rx_on_leaveall` | licence | `[TMR] MSRP: 1 of the peer's 1 LeaveAlls did not restart the LeaveAll timer` |
| a LeaveAll timer that every second MVRP LeaveAll of the peer restarts (#990) | lwSRP's `rx_on_leaveall` | hold | `[TMR] MVRP: 25 of the peer's 50 LeaveAlls did not restart the LeaveAll timer` |
| a received MRPDU dropped before lwSRP (#990) | the adapter's `apply_receive` | hold | `[RX] MSRP: the peer sent 50 MRPDUs and lwSRP took 49` |
| every second MSRP MRPDU of the peer dropped before lwSRP (#990) | the adapter's `apply_receive` | hold | `[RX] MSRP: the peer sent 50 MRPDUs and lwSRP took 25` |
| a Registrar's acknowledgement on a Join timer of 28 centiseconds (#990) | the adapter's `build_mrpdu` | licence | `MSRP: a Join timer's transmit opportunity at ms 14460, 279.997 ms after the one before, outside JoinTime's range widened by T_svc (160 to 260 ms` |
| a periodic timer that runs once (#990) | lwSRP `pt_event` | wire, 3 s | `[TMR] MSRP: the periodic timer was not armed after its expiry at ms 1000` |
| a periodic timer of 300 centiseconds (#990) | lwSRP `pt_event` | wire, 3 s | `[TMR] MSRP: the periodic timer had not expired by ms 2500, armed at ms 1000` |
| a periodic timer of 151 centiseconds, armed with 150 (#990) | lwSRP `pt_event` | wire, 3 s | `[TMR] MSRP: the periodic timer was due at ms 2500 and never expired` |
| a periodic timer of 300 centiseconds at the run's end alone (#990), whose expiry the run does not reach | lwSRP `pt_event` | licence | `[TMR] MSRP: the periodic timer was armed at ms 26000 for 300 cs` |
| a first LeaveAll drawn at 1,700 centiseconds (#990) | lwSRP `mrp_port_configure` | licence | `[TIME] MSRP: the peer's LeaveAll at ms 16001.043 16001.043 ms after the last LeaveAll (reset)` |
| a Listener's message that restarts the LeaveAll timer (#990) | lwSRP `rx_on_attr` | licence | `[TIME] MSRP: the peer's LeaveAll at ms 16001.043 16001.043 ms after the last LeaveAll (reset)` |
| a JoinTime off the firmware's constant (#990) | the adapter's `SRP_JOIN_CS` | wire, 3 s | `[BENCH] the adapter configures a JoinTime of 20 cs, and the firmware's constant is` |
| a field before lwSRP's Join timer | lwSRP's port state | wire, 3 s | `[BENCH] a Join timer arm outside its participant's state` |
| the split's ACTIVE term held open | `milan_datapath.sv` | licence | `[LIC] at ms 1 the policer reads active 0x3, admitted 0x0` |
| no source's `SRC_SID` written (#905): the MAAP adapter's start writes none | `maap_mbx.c` | licence | `which no Talker Advertise the split declared carries` |

```sh
make -C tb/verilator/milan_dp srptx
make -C tb/verilator/milan_dp srptx-plants
make -C tb/verilator/milan_dp srptx-mutants
```

## The split image's audio maps on the render store (`obj_twin_maps`, #923)

`make twin-maps` runs the split half's binary with `--maps`
([`twin_split.cpp`](twin_split.cpp), `maps_main`): the platform firmware
boots on `tb_split_top` as the twin's split half does, and the bench sends it
AEM commands through the MAC and reads the input maps' store,
`amap_in_store_r` ([`twin_probes.vlt`](twin_probes.vlt) makes it readable;
the RTL is unchanged). Each check prints PASS or FAIL with its label and words,
and the binary exits 1 on any FAIL:

| Label | What it holds |
|---|---|
| `MAPS-BOOT` | the store holds the boot map, STREAM_PORT_INPUT 0's eight identity mappings, and GET_AUDIO_MAP agrees |
| `MAPS-REFUSED` | with the mappings in place, SET_STREAM_FORMAT of STREAM_INPUT 0 to 4 channels answers BAD_ARGUMENTS (Milan v1.2 5.4.2.7); later, with a mapping of channel 2 in place, 2 channels does too |
| `MAPS-REMOVE`, `MAPS-STORE` | REMOVE_AUDIO_MAPPINGS of all eight answers SUCCESS and the removal reaches the store; GET_AUDIO_MAP agrees |
| `MAPS-FORMAT` | once the mappings are removed, 1, 2, 4 and 6 channels each answer SUCCESS, 7 (a format the input does not support) BAD_ARGUMENTS, and 8 SUCCESS |
| `MAPS-ADD`, `MAPS-EDIT` | ADD_AUDIO_MAPPINGS of an edited map (stream channels 0 and 1 swapped onto clusters 1 and 0, channel 2 on cluster 2) answers SUCCESS and the edited map reaches the store; GET_AUDIO_MAP agrees |
| `MAPS-SAVED` | once the saved-state store has made the edited map durable, a power cycle (SRP's participants released, the RTL reset, the flash powered on with what it holds) and the platform's boot from the start restore it, and the restored map reaches the store through the `EDIT` window; GET_AUDIO_MAP agrees |

`make twin-maps-plants` plants the defect #923 found: `--plant no-edit` cuts
the core's edit port after the boot, so no map edit reaches the store. The run
must exit 1 and print the `MAPS-STORE`, `MAPS-FORMAT` (4 channels) and
`MAPS-EDIT` failures by their words (`TWIN_MAPS_PLANT_WORDS`). Like the twin and
`srptx`, these targets are this leg's own, outside the suite's `run` inventory.


## One stream bound to several Stream Inputs on the split half (`obj_twin8_*`, #948)

`make twin-fanout` builds the split half at the 8x8 shape with one interface:
`tb_split_top` at `N_STREAMS_P = 8`, with the 8x8 split image's platform
firmware (`twin_fw.py` on `configs/endstation_ax7101_8x8.yaml`). It runs the
binary with `--fanout` ([`twin_split.cpp`](twin_split.cpp), `fanout_main`).
The twin's own shape, 1x1, has one AAF Stream Input. Its comparison is also
between two placements of one datapath, so a defect inside that datapath is
no difference between them. This leg grades the split half on its own.

After the boot, a controller binds STREAM_INPUT 0 and 1 to one peer talker's
stream over ACMP. The talker answers each PROBE_TX_COMMAND with the stream's
stream_id (IEEE 1722.1-2021 8.2.1.5). The controller then binds STREAM_INPUT 2
as well, and unbinds 1. Four AAF PDUs of the stream follow each step. Each
check prints PASS or FAIL with its label and words, and the binary exits 1 on
any FAIL:

| Label | What it holds |
|---|---|
| `FAN-TWO` | inputs 0 and 1 each count every PDU in GET_COUNTERS (TIMESTAMP_VALID, Table 7-157 @24, counted on receipt); input 1 receives each (its DEPKT tally, the `0x800` window's PDUS word); input 2 counts and receives nothing; the depacketizer's shared total grows by one PDU per receiving input |
| `FAN-THREE` | the same for inputs 0, 1 and 2 |
| `FAN-UNBIND` | with input 1 unbound, inputs 0 and 2 go on counting and receiving, and input 1 counts and receives nothing |

Input 0's PDUS word is the flat alias of the depacketizer's shared total
(`milan_csr`'s index-0 snapshot of `PCMRX_CNT`). So input 0's share is graded
through that total and the other inputs' tallies. FRAMES_RX commits at the end
of Milan's observation interval, one second of datapath cycles, which this
leg's short milliseconds do not reach. So it reads TIMESTAMP_VALID, and
`sim_nxn`'s `[FAN]` section reads FRAMES_RX on the 8x8 datapath at its short
interval.

`make twin-fanout-plants` builds the same binary on a parser planted with the
defect #948 found (`twin_fanout_plant.py`: each PDU to the highest matching
table entry alone). The run must exit 1 and print the four failures
`TWIN8_PLANT_WORDS` names, among them input 0 starved beside input 1. Like the
twin, these targets are this leg's own, outside the suite's `run` inventory.

`sim_nxn`'s `[FAN]` section also stops one of the two inputs bound to the
stream (Milan v1.2 5.3.8.7, STOP_STREAMING over AECP), input 4 and then 6,
and starts each again. While one is stopped, the other receives every PDU
(its DEPKT tally) and the stopped input receives none, while its FRAMES_RX
still counts each, a PDU received on this Stream Input (Table 5.6). After
START both receive. Last, inputs 6 and 7 take the shortest Base format, one
channel at 48 kHz (Milan v1.2 Table 6.1: 24 octets, 62-octet frames, 66
behind a C-VLAN tag), and each counts and receives every PDU. Such a frame
ends before the monitor's enqueue pulse. `make fan-stop-plants` builds
`obj_nxn8` on a datapath whose stop gate is not per input
(`fan_stop_plant.py`): `shared`, a stopped input among a PDU's accepting
inputs discarding the PDU for all of them, and `one-index`, the accept
pulse's one-index stop applied to every input's share.
Each run must exit 1 and print the failures `FAN_STOP_WORDS_<plant>` names.
This target is outside the suite's `run` inventory too.

## The #839 station MAC from reset (`obj_bootsa`)

The defect: the processor's SRP engine runs from reset. The firmware writes
the station MAC only in `configure_fabric()`. The first MSRP PDU of every
boot therefore left with source address 00:00:00:00:00:00 (IEEE 802.1AC-2016
11.1 and IEEE 802.1Q-2022 6.8.1: the source_address is the individual address
of the source MSAP).

The fix it grades is in `milan_datapath`. Beside the CSR instance,
`mac_addr_seq` records the first write to each half of the `MAC_ADDR_LO/HI`
pair, observed on the CSR slave's own write handshake, so `milan_csr` is
unchanged. Until both halves are written, the datapath holds the four
transmitters that take their source address from that pair (the processor's
control lane, MAAP, the AAF talkers and the CRF talker) at frame start. It
also stamps octets 6 to 11 of every control-lane frame from the pair. The stamp is needed because the
processor builds a PDU into its TX slot before it offers it. The gPTP plane
is not held: its program ROM carries the same station MAC, and no gate on its
path to the MAC is the firmware's (its one gate is the MAC's autonomous
lower-frame gate, #1118).

The boot is the firmware's, not a copy of it. `gen_boot_fw.py` copies the
CSR accessors, `configure_fabric()` and `entity_advertise()` out of
`sw/firmware/milan_baremetal/milan_baremetal.c`. Its only edits route the CSR
load and store to this harness's AXI4-Lite master and blank the store's
fence. It compiles them against `boot_policy.fabric_constants()` of the
shipping 1x1 config. It also reads the stage order out of `milan_init()` and
refuses a firmware that calls another stage. The leg runs a 400 ms BIOS window
with no CSR access, then the four stages in that order: `configure_fabric()`,
`load_aem_image()` (no CSR access; the builder's AEM image is served from
reset), `nvm_boot()` (stood in for by the restore walk it ends with on blank
media; its saved-state traffic is not modelled) and `entity_advertise(1)`.
It runs past the first ENTITY_AVAILABLE to the re-advertisement. A controller
then asks one READ_DESCRIPTOR and one GET_TX_STATE_COMMAND, and the AAF talker
is opened through the `AAF_CTRL[1]` diagnostic bypass. Once MAAP holds its
claim, a listener sends one PROBE_TX_COMMAND to the AAF stream output. The
destination is then valid (Milan v1.2 4.3.3.1), so the talker declares its
Talker Advertise and first joins its VLAN by MVRP (Milan v1.2 4.3.2), and an
MVRP frame leaves. The talker refuses a probe until its destination
allocation has been answered, so the leg repeats the probe, up to five times,
until it answers SUCCESS.

Two more boots then grade the pair's sequencing in an order the firmware
does not use: one half alone, 300 processor ms, then the other. Either half
alone must open no CSR-addressed transmitter, and the second must release the
processor's frame with the whole address.

Two more boots then enable the three transmitters that `configure_fabric()`
enables only after the pair, at reset release instead. Each writes
`MAAP_CTRL`, `AAF_CTRL` (enable and the `AAF_CTRL[1]` bypass) and `CRFT_CTRL`
with the firmware's own boot words, before any MAC write. It then holds the
pair unwritten for 400 processor ms and writes it. The first boot enables
MAAP, and MAAP and the CRF talker offer frames inside the held window. Its AAF
talker cannot, whatever the window's length:

- the AAF gate needs MAAP's claim while MAAP is enabled (`aaf_gate`,
  `hdl/milan/milan_datapath.sv:2214-2217`);
- MAAP holds a claim only in ANNOUNCE (`addr_valid_o` of `hdl/ieee1722/maap/KL_maap.sv`),
  and reaches ANNOUNCE only when it sends its fourth PROBE
  (`probe_left_r`);
- MAAP sends a PROBE only once the previous one has left
  (`!tx_busy_r`), and its first stays in `tx_busy_r`, its `tvalid`,
  until its last beat is accepted;
- the hold gives MAAP `tready` 0 until the pair is written
  (`milan_datapath.sv:8818`).

So the second boot leaves MAAP off, which opens the AAF gate's MAAP term, and
the AAF talker and the CRF talker offer frames inside the held window. Each
source that offered must not have sent, and each must send from the station
MAC once the pair is written.

It grades every frame of the first boot (through the controller's and the
listener's exchanges) on valid/ready at `m_axis_mac_tx`:

- the processor offered a frame before the station MAC was written, so the
  leg reached the defect's precondition;
- no frame carries the all-zero source address;
- no CSR-addressed transmitter's frame leaves before both halves are written;
- each protocol's frames carry the station MAC as source address;
- each fixed-address protocol's destination (octets 0 to 5) is its own for
  MSRP, MVRP, gPTP, ADP, ACMP and MAAP, and the controller's MAC for AECP;
- every frame is a known protocol's: its EtherType (octets 12 and 13, or 16
  and 17 behind a C-TAG) and, for AVTP, its subtype name one of the graded
  kinds;
- MSRP, MVRP, gPTP, ADP, AECP, ACMP, MAAP and AAF frames were all sent, and
  CRF frames too where the config declares the CRF Media Clock Output;
- `A_TXARB_DIAG` reads no arbiter stall or abort.

On the stamp's own valid/ready, in every boot, it compares each control-lane
octet outside octets 6 to 11 with the same octet entering the stamp (the IFG
gasket's output). Every one must leave unchanged. The octet's position is the
leg's own count of the frame's kept octets.

In each early-enable boot it grades instead:

- that each source it requires offered a frame while the pair was unwritten
  (its own `tvalid`, ahead of the transmit gate): MAAP and the CRF talker in
  the MAAP-on boot, the AAF talker and the CRF talker in the MAAP-off boot
  (CRF where the config declares the CRF Media Clock Output);
- that no frame of that source left before the pair was written;
- that MAAP, AAF and CRF frames (AAF and CRF with MAAP off) left after it
  (CRF where the config declares the CRF Media Clock Output);
- that no CSR-addressed frame left early, no frame carried the all-zero
  address, every frame carried the station MAC, and `A_TXARB_DIAG` is clean.

```sh
make -C tb/verilator/milan_dp bootsa
make -C tb/verilator/milan_dp bootsa-mutants
```

`bootsa_mutants.py` plants twelve controls in copies of the RTL. Each must
fail the leg by every check it names. The first is the defect as shipped, no
hold and no stamp: it fails on the all-zero source address and on the MSRP
frame's source. The others:

- take the hold or the stamp away alone;
- let either half alone complete the pair;
- move the stamp onto the destination;
- keep the stamp's beat position across a frame's end;
- let the stamp's beat position wrap past the source address instead of
  saturating, which fails the octet comparison;
- take the hold away from MAAP, the AAF talkers and the CRF talker together,
  which fails the MAAP and CRF checks of the MAAP-on boot and the AAF check of
  the MAAP-off boot;
- take the hold away from each of the three alone, which fails that source's
  own check.

What it does not grade: `nvm_boot()`'s own CSR traffic.

## The #972 link from reset (`obj_linkreset_*`)

The question: from reset, does the split datapath send anything before the
firmware publishes the PHY's verified link? The datapath's effective link
(`eff_link_w`) is the SoC's link-status word AND `LINK_CTRL[0]` AND the link
guard's estimate. The gPTP plane's port enable, the mailbox's LINK level and
the AVB_INTERFACE counters all read it. With the PHY's link retained, as after
a reload that kept it, `LINK_CTRL[0]` resets to 1 and the guard's estimate
qualifies, so the word's reset decides. The split's word resets to link down
(`sw/litex/mac_link_status.py`, which `milan_soc.py`'s MilanMAC resets the
word from). Before #972 it reset to link up.

`sim_link_reset.cpp` elaborates `milan_datapath` at `CTRL_SPLIT_P = 1`, the
gPTP plane at its product default, with each shape's parameters as the split
SoC's export hands them (`LINKRESET_1X1_G`, `LINKRESET_8X8_G`). Since #1032
those include the AX7101 MAC's at both speeds, from the builder's statement
of the export under the deferred live switch (#1058, the
builder's `--experimental-mii-live-switch`, which no shipping or lab image
builds; `linkreset_export.py`): `REBOOT_MAC_MIN_MBPS_P` 100,
`GPTP_MII_SWITCH_P` 1 and both latency pairs. An export the helper refuses, or
one that prints nothing, stops `make` before any Verilator command. The word's
speed field is the datapath's `i_mac_speed`, as MilanMAC wires it. The fabric
clock is 10 MHz and the plane's image is generated for it. The word is a sys
register at the reset the Makefile reads from `mac_link_status.py`, crossed by
two flops into the datapath clock, as MilanMAC's MultiReg crosses it. The bench
is the MAC behind the boundary through the shared launch observer.
The firmware's boot before its PHY poll arms is its own code:
`ctrl_plat_csr.c`'s identity check and CSR policy, built for the host with the
shape's generated policy, each access an AXI4-Lite transaction, at 3 ms. Two
arms run from a fresh model at each shape:

- **published**: the firmware's publication at 1,500 ms, after the plane's
  boot cadence (1,200 ms), whose Pdelay_Req a link qualified from reset sends.
  No frame crosses the MAC boundary before it; the plane's first Pdelay_Req
  (`INITIAL_SEND_PDELAY_REQ` at the port's rise) follows it.
- **refused**: no policy and no publication, as on a boot refused at the CSR
  identity check. No frame in 1,600 ms.

Each arm also checks that `LINK_CTRL[0]` and the guard's estimate qualify
throughout, so only the word holds the link down, and that `o_ctl_evt.link_up`,
the mailbox's LINK level, stays down before the publication.

`make linkreset` builds both shapes and runs the four arms;
`make linkreset-plants` runs `linkreset_plants.py`. Its plant is made at the
cause: a copy of `mac_link_status.py` whose link_up reset is 1 whatever owns
the PHY. Under it the published arm must fail at each shape with "no frame
crosses the MAC boundary before the firmware's publication". The leg is outside
the hosted case inventory (`ORDINARY_CASES`), which takes a case only with a
hosted measurement; run it by name.

At the #972 head:

| Shape | published | refused | plant |
|---|---|---|---|
| 1x1/1if | PASS, 0 frames before; first Pdelay_Req 0.032 ms after the publication | PASS, 0 frames | caught: a Pdelay_Req before the publication |
| 8x8/1if | PASS, 0 frames before; first Pdelay_Req 0.032 ms after the publication | PASS, 0 frames | caught: a Pdelay_Req before the publication |

With the export's #1032 parameters, the four arms still pass (10 and 6 checks
at each shape), and the plant is caught at each.

## The #1032 speed switch (`obj_linkreset_*`)

With the switch enabled, the MAC's applied mode crosses into the datapath through two registers. Both GPTP_LAT (0x7F0) and the receive tap use that selection. A down or refused word preserves the applied mode.

`sim_link_reset.cpp --speed-switch 1` runs on the linkreset models of both
shapes. Their #1032 parameters are the builder's statement of the export
(`linkreset_export.py`), so both pairs are the AX7101's: 656 / 219 ns at
1 Gb/s and 1702 / 568 ns at 100 Mb/s. The speed-switch stimulus covers these publications:

1. 1000 Mb/s up, then down;
2. 100 Mb/s up, then down;
3. 1000 Mb/s up, a refused 100-half word, then down with the speed field a cycle before its link bit;
4. 1000 Mb/s up, then down with its speed field a cycle after its link bit.

After the reset and after each publication, two checks:

- `GPTP_LAT` reads the pair of the shape in force;
- the PHC less the shadow's corrected stamp is that pair's ingress latency
  (probes `ptp_now_w` and `ts_arr_corr_w`, `linkreset_probes.vlt`).

A last check counts the shape's changes over the run (`gptp_mii_w`): two,
at the 100 Mb/s link and at the next 1000 Mb/s one, with no transient.

`make speedswitch` builds both shapes and runs the readback and correction checks on each.
`make speedswitch-plants` runs `speedswitch_plants.py` in a clean checkout. It
plants seven defects in place, rebuilds the 1x1 model, and requires each run
to fail its named check. It restores and verifies each source, and the
restored head must pass.

| Plant | Defect | Caught by |
|---|---|---|
| `pair-select-inverted` | `GPTP_LAT` publishes the other shape's pair | `GPTP_LAT, from reset` |
| `shape-from-raw-speed` | the shape follows a down word's speed field | `GPTP_LAT, 100 Mb/s published down: its MII shape held` |
| `shape-inverted` | the shape taken from the wrong speed | `GPTP_LAT, 1000 Mb/s published up` |
| `applied-shape-disconnected` | the shape stays GMII at 100 Mb/s | `GPTP_LAT, 100 Mb/s published up` |
| `shape-from-refused-word` | the raw speed overrides the applied mode | the refused 100-half word |
| `shadow-ingress-unswitched` | the shadow removes the GMII ingress latency at every speed | the ingress check at 100 Mb/s |
| `shadow-shape-tied-off` | the shadow is never told the shape | the ingress check at 100 Mb/s |

Like linkreset, the leg is outside the hosted case inventory: run it by name.

## The #1137 lower-frame gate through a link-guard reset (`obj_linkreset_gate1x1`)

The MAC's lower-frame gate (`KL_mac_tx_gate`) admits a lower-class frame only
while no other one is inside the MAC. A link-guard reset loses the frames the
MAC holds, so the gate must not count one there: it holds the lower lanes
closed for the whole reset and the two clocks the MAC's input crossing stays
in reset after it, and restarts empty only from a reset of both MAC sides.

`sim_link_reset.cpp --gate-reinit 1` runs on a 1x1/1if split model built with
the shipping AX7101 MAC figures (`../adp_tx/gate_export.py`, without the live
switch) and `MAC_GATE_P = 1`. The bench MAC loses every frame its eth side
holds when `o_eth_rst` rises, and keeps them through a reset of the sys side
alone. Its input crossing (`mac_tx_cdc`) resets with `o_mac_reinit` and
releases two clocks after it falls (`i_mac_tx_xing_rst`): the beats it takes
in reset are destroyed, and a frame that kept its last beat but lost another
reaches the line malformed. Firmware frames are compared byte for byte, but
for the source address the datapath writes. The firmware's frames enter on
the control lane. The firmware publishes the link at 20 ms, and the arms then
start the reset through `LINK_CTRL[1]` behind the `A_ETH_GUARD` key:

- **HOLD**: a frame offered as `eth_rst` rises;
- **SETTLE**: a frame offered about 600 clocks before the reset's release,
  after `eth_rst` falls;
- **FULL**: 40 frames offered as HOLD starts, more than the control lane's
  frame FIFO holds, so `ctl_tx_mux` is refused through the reset too;
- **LANE 6**: a frame whose end the MAC never reports, its late end, a
  second such frame, a reset of the sys side alone (`LINK_CTRL[2]` set), then
  a reset with the guard on;
- **CLASS A**: the AAF talker opened by `AAF_CTRL[1]`, each episode started so
  that a class A last beat lands on edge d of the release, d = -1 to +3
  (each miss moves the next episode's start by its error), two firmware
  frames behind it;
- **QUARANTINE**, from the datapath's reset: the AAF talker on, a firmware
  frame counted in the MAC whose end never comes, and `LINK_CTRL` 5, 7, 5, a
  reset of the sys side alone, before the gate's timeout; two more firmware
  frames offered, a second such reset a millisecond later, then a reset with
  the guard on.

In HOLD and SETTLE, no lower frame enters the MAC inside the reset, and the gate
is closed on every clock of it and of the crossing's reset. The frame held
through the reset leaves within 64 clocks of the release, whole. A second
frame, offered 8 clocks after the release, leaves within the gasket's gap and
its fill. In FULL, every frame leaves after the release. Then lane 6 of
`A_TXARB_DIAG` reports neither the gate's timeout (bit 14) nor a stuck gate
(bit 6), and no merge reports a stall (`[23:16]`). A lost end sets both bits;
its late end clears bit 6 and leaves bit 14; a sys-only reset leaves a stuck
gate stuck; a reset with the guard on clears bit 6, and a frame after it
leaves within its gap. With class A ending on each edge, both firmware frames
behind it leave and the gate is never left stuck. No lower frame reaches the
line with a destroyed beat (class A frames do, with a count reported: the
talkers are not held by the reset). The datapath's reset clears lane 6. In
QUARANTINE, bits 6 and 14 read 1 as soon as the reset has ended, a
millisecond on and after the second reset, although class A frames go on
ending; no lower frame enters the MAC and no class A beat waits; the reset
with the guard on clears bit 6 and the two held frames leave. Every CSR access
is answered.

At the #1137 head: 59 checks pass. Each held frame leaves 10 clocks after the
release and the next one 522 clocks after its offer; 40 of 40 frames leave in
FULL; `A_TXARB_DIAG` reads `0xa7000000`, then `0xa7004040` at a lost end,
`0xa7004000` after its late end and after the recovery, and `0xa7004040` after
the sys-only reset. Class A lands on each edge within four episodes, and the
two firmware frames behind it leave 145 and 665 clocks after the release. In
QUARANTINE it reads `0xa7004040` throughout while 16 class A frames leave, and
the held frames leave 10 and 530 clocks after the recovery.

`make gatereinit` builds the model and runs the leg. `make gatereinit-plants`
runs `gatereinit_plants.py` in a clean checkout. It plants each defect in place,
rebuilds the model, requires the named check to fail, then restores and
verifies the source:

| Plant | Defect | Caught by |
|---|---|---|
| `gate-recovery-unwired` | the gate is not held by the link guard's reset | `the gate is closed on every clock of the reset and its crossing's (HOLD)` |
| `gate-xing-reset-unwired` | the gate is not told of the crossing's reset | `the gate is closed on every clock of the reset and its crossing's (HOLD)` |
| `gate-forgets-on-sys-only-reset` | every reset is taken as an empty MAC | `a sys-only reset leaves the gate stuck (bit 6)` |
| `lane6-lock-tied` | lane 6's lock bit tied to 0 | `a lost end: lane 6 reads the gate stuck (A_TXARB_DIAG bit 6)` |
| `lane6-abort-tied` | lane 6's abort bit tied to 0 | `a lost end: lane 6 latches its timeout (A_TXARB_DIAG bit 14)` |
| `gate-reinit-unwired` | the gate is not told of the guard's reset level | `quarantine: lane 6 closed and reported at once after a sys-only reset (bits 6 and 14)` |
| `class-a-gated-while-stuck` | class A is held while lane 6 reads the gate closed | `quarantine: no class A beat waits` |
| `gptp-ctl-watchdog-runs-through-reset` | `gptp_ctl_mux`'s watchdog runs through the reset except on the switch build | `no merge reports a stall through the resets` |
| `ctl-tx-watchdog-runs-through-reset` | `ctl_tx_mux`'s watchdog runs through the reset except on the switch build | `no merge reports a stall through the resets` |

Like linkreset, the leg is outside the hosted case inventory: run it by name.

## GM step re-base leg (#387)

The true-ratio leg also commands an absolute software settime under the
running stream. `RENDER-SETTIME` requires the domain's instants to move by the
settime and every event, queued before it or stamped after it, to be
presented at its presentation time with no slip and nothing refused: the
presentation stage takes no re-base (#632).

`make gmstep` builds `obj_gmstep` from `sim_gmstep.cpp` on the `gptp` leg's
elaboration: the AX7101 1x1 TDM8 entity, fabric gPTP on, a 2 MHz fabric clock
and an 8 ns PHC. It drives issue #387's acceptance 3: a grandmaster change
that steps the PHC by 1.5 s while the AAF listener is bound and locked under
CRF selection. The [#602 ruling](https://github.com/kebag-logic/milan-fpga/issues/602#issuecomment-5859297355) excludes PHC-only restart causes.

| Phase | What it grades |
|---|---|
| Acquisition | Pdelay to asCapable, then GM A's Sync; the link-up pair steps once, above 20 us; the published grandmaster is GM A |
| Media | SET_CLOCK_SOURCE to the CRF answers SUCCESS and the root resolves it; the CRF sink locks; the talker gate opens; the real source change toggles outgoing `mr` exactly once |
| Baseline | every PDU's six events presented once, in order, at one offset after its send, nothing refused and no slip at the presentation stage; the talker streams with `tu` clear; the GM-change detector pulsed once from reset, at this station's own identity -> GM A, before the talker's first baseline PDU |
| GM change | one plane step of 1.5 s, after the commit; `tu` set in the first cycle the bank names GM B, held at least a quarter tick after the step, then clear, with talker PDUs graded both inside the hold and after it; every talker PDU carries the verdict of its instant; the talker keeps its gate, sequence and rate, and no pause beyond four of its intervals up to the end of the window; the listener stays locked and its FRAMES_RX moves by the PDUs it accepted; the PDUs stamped in GM B's time and placed before this listener's step refused, each counted once, and their frames one counted slip; every other PDU presented once, in order, at the baseline's offset; outgoing `mr` stays unchanged; MEDIA_RESET adds zero |
| Selected CRF restart | a received CRF `mr` toggle propagates exactly once; the sink stays locked; no PHC step supplies the restart |
| Coincident restart | 32 delays between a received CRF toggle and software settime; at least one observed same-cycle overlap of the received pulse and PHC re-base pulse; every trial actually steps the PHC and emits exactly one outgoing toggle, with more than eight outgoing PDUs and the selected sink still locked |

**The boot grandmaster is a grandmaster change.** Since FPGA-gPTP #82 the
station is its own grandmaster from boot and publishes its own identity until
a peer wins (IEEE 802.1AS-2011 9.6.2.1, 10.2.3.13). The step to GM A is
therefore a change, and the datapath's detector (`g_gm_recentre`) pulses there;
only the first publication out of reset, 0 -> id, is exempt. The baseline
records that pulse and that the talker, opened after it, still streams.
`gmstep_probes.vlt` opens the detector's pulse and register to the harness,
read only.

The coincident check grades suppression of the CRF restart.
An extra request inside its pending window merges with that restart.
The isolated PHC-step checks grade the exclusion of an added request.

**The refused PDUs are the step's, not the commit's.** Every PDU the stage
refuses must have been sent between the peer's step (at its first GM B Sync)
and this listener's (the plane's step pulse), and the stage must count each.
Outgoing `mr` stays unchanged throughout the window.
The talker's counters are read before, between and after both events.
MEDIA_RESET must not move in either interval.
A stage emptied on the grandmaster identity change, which in this scenario
lands about 160000 cycles before the step, or on the step itself loses PDUs
the clean leg presents, uncounted, and fails.

**The presentation law is graded at the stage's output.** Every sample names
its PDU's sequence number and event, and the event handed to the TDM lane at
each media event is decoded off the stage's first beat. In this compressed
model the stage counts one frame per media tick (41.7 cycles) but divides
timestamp differences by the true 48 kHz period, so the peer's 2 ms
presentation offset puts every PDU a fixed 96 frames after the frame it
arrives in. The presentation instant is graded at the true clock ratio by the
true-ratio leg and by `milan_dp_render`; here the leg grades that every PDU
keeps that one offset across the event.

**Start phase.** The binary's optional second argument, `GMSTEP_FEED_DELAY`
through `make`, idles that many fabric cycles before the peer's media feed
starts. One media tick is 41.67 cycles at 2 MHz, and its divider's pattern
repeats after 125 cycles (three ticks). Delays 0 to 41 start the feed at 42
different phases of that pattern, not at every one. At head `471892a9`, both
round-2 reviews measured 103 checks and zero failures at all 42 delays ([R366-2](https://github.com/kebag-logic/milan-fpga/pull/603#issuecomment-5861287085),
[R367-2](https://github.com/kebag-logic/milan-fpga/pull/603#issuecomment-5861301512)).

**The peer's streams are tagged.** Its AAF and CRF PDUs carry a VLAN tag, PCP 3
and VID 2, as class A streams do on the wire. Of the frames this peer sends, the
processor's receive tap keeps only the untagged AECP commands, so its FIFO holds
no stream PDU. Each command is sent once, and one that is not answered fails a
check that names its opcode and sequence (#1163).

**It runs in the default sweep, with its negative controls, in its own suite.**
`run` here no longer runs it: the #621 phase made it this suite's costliest leg.
The [`milan_dp_gm_steps`](../milan_dp_gm_steps) suite runs the clean leg once.
Then it invokes its [`gmstep_mutants.py`](../milan_dp_gm_steps/gmstep_mutants.py).
That driver rebuilds through this suite's `gmstep-build` recipe.
In the sweep it passes `--no-small-steps`, which leaves out only the #621 phase.
No sweep control names a check in that phase; its README tabulates them.
`GMSTEP_MDIR` selects a disposable build directory.
`DP_SRC`, `CLKV_SRC`, `RQ_SRC` and `MCR_SRC` select mutated copies.
Each control must fail its named check:

| Control | Planted in | Named check it fails | Runs in |
|---|---|---|---|
| the PHC re-base restart term is restored | datapath | restart: a PHC-only step leaves outgoing mr unchanged | the sweep |
| the source-change term is removed | restart engine | source control: a real source change toggles mr once | the sweep |
| selected CRF `mr` propagation is removed | datapath | CRF control: selected CRF mr propagates exactly once | the sweep |
| the grandmaster identity empties the render stage | datapath | render: every PDU not presented was refused by the stage and counted once | the sweep |
| the step empties the render stage (the effect of #387's retired re-base on the queue) | datapath | render: every PDU not presented was refused by the stage and counted once | the sweep |
| the refused PDUs are not counted | render stage | render: every PDU not presented was refused by the stage and counted once | `gmstep-mutants` |
| `tu` reaches the talkers four cycles late | clock validity | tu: set in the first cycle the bank names GM B | `gmstep-mutants` |
| the plane's step does not re-arm the holdover | datapath | tu: held at least the 2 s holdover after the step | `gmstep-mutants` |
| `tu` stops the talker | datapath | licence: the talker never pauses beyond four of its intervals | `gmstep-mutants` |
| the grandmaster change stops the talker for good (the first detector pulse while the talker's gate is open: the GM A -> GM B event, not the boot pulse) | datapath | licence: the talker never pauses beyond four of its intervals | `gmstep-mutants` |
| a gap in the presented frames leaves no counted slip | render stage | render: the refused PDUs' frames are one counted slip | `gmstep-mutants` |
| software settime is restored as an `mr` cause | datapath | CLKV: the settime leaves mr unchanged (#602) | `gmstep-mutants`, option-off leg |
| PHC adjtime is restored as an `mr` cause | datapath | CLKV: PHC-only steps leave INTERNAL mr unchanged (#602) | `gmstep-mutants`, option-off leg |
| both PHC restart causes are restored | datapath | CLKV: the settime leaves mr unchanged (#602) | `gmstep-mutants`, option-off leg |
| PHC adjtime becomes an `mr` cause 16 cycles later | datapath | CLKV: PHC-only steps leave INTERNAL mr unchanged (#602) | `gmstep-mutants`, option-off leg |
| PHC adjtime becomes an `mr` cause 256 cycles later | datapath | CLKV: PHC-only steps leave INTERNAL mr unchanged (#602) | `gmstep-mutants`, option-off leg |
| a PHC step suppresses a coincident CRF restart | datapath | coincident: a PHC step does not suppress the CRF restart | `gmstep-mutants` |
| the detector exempts this station's own boot identity | datapath | boot grandmaster: the detector pulsed once, at this station's own identity -> GM A | `gmstep-mutants` |
| the processor's answers never reach the wire | datapath | media: SET_CLOCK_SOURCE to the CRF answers SUCCESS | `gmstep-mutants` |
| the answers to one pair of GET_COUNTERS are lost, sequences 0x7402 and 0x7406 | datapath | AECP command 0x0029, sequence 0x7402, is answered | `gmstep-mutants` |

Each control costs one datapath elaboration.
The sweep carries five controls named by the two acceptances.

The explicit `make -C tb/verilator/milan_dp_gm_steps gmstep-mutants` target runs all twenty-three controls, each at feed delay 0.
Eighteen run the whole gmstep leg, the #621 phase included.
Five run the option-off leg, which has no such phase.
The `CONTROLS` list in [`gmstep_mutants.py`](../milan_dp_gm_steps/gmstep_mutants.py) defines that inventory.

It includes the twenty tabulated above, plus three #545 controls.
The additions cover the policy level and applied-rate tail.

See the [explicit-campaign rule](../../../docs/testing/TESTING.md#1-verilator-rtl-harnesses---tbverilator-the-live-regression).
Five controls grade the option-off leg (`sim_main.cpp`, rebuilt through
`option-off-build` with `OPTOFF_MDIR` and `DP_SRC` overridden) on an INTERNAL
media clock, where the harness issues a CLKV adjtime and then a software
settime: neither changes `mr`, and settime adds no MEDIA_RESET.
Each event compares its preceding `mr` level with its resulting level.
The adjtime verdict uses the level after the settle interval, immediately
before the settime baseline. The 16-cycle and 256-cycle delayed causes
must fail the adjtime check alone.
The adjtime-only control must leave the settime check clean.
The settime-only control must leave the adjtime check clean.
Restoring both causes must still fail the settime check.
The runner enforces those sibling-check exclusions and prints every failure. A clean binary
older than its recipe's inputs is rebuilt, not graded.

What the leg does not grade:

- The grid aligner. The TDM clocks are held, so it stays disengaged. By [owner decision on #387](https://github.com/kebag-logic/milan-fpga/issues/387#issuecomment-5810378282) it gets no re-centre of its own: #539 keeps the step out of its reference at the CRF servo, and #545 and #546 close the remaining paths. Option B, an explicit counted re-lock, is revisited only if #545 or #546 cannot close its path.
- The CRF servo. The MMCM DRP answers zero. `Vphc_step` grades step and slew discard (#539, #545).
- An lwSRP licence. The talker is opened by `AAF_CTRL[1]`; no SRP peer exists here.
- A pending genuine restart. Under #602 a PHC-only step adds no request. Genuine requests still merge until a PDU at the adopted level has gone out (ruling 5818091077). `tb/verilator/tkdiag` T17 and T18 grade the restart engine PDU by PDU, and its `mcr_mutants.py` plants the engine that cancels, a shared target, and a pending window that ends at the adoption or runs to the end of the hold.
- The step policy's thresholds. The donor's engine suite proves them; this leg only relies on them.
- The physical re-base. The #117 bench measures it.

The talker's cadence in this compressed model is not the product's, so its
stream is graded against its own baseline rate.

#632 retired the counted render re-base with the setpoint stage: the
presentation stage places every PDU by its own timestamp and takes none.
Until then the disabled-re-base control failed the counted-event check, as
[#387 ruling 5802264260](https://github.com/kebag-logic/milan-fpga/issues/387#issuecomment-5802264260) recorded.
The render stage and the media-clock restart remain separate.

## 2026-08-13 — the control plane was SUBSTITUTED, and this suite was rewritten around it

The entire legacy IEEE 1722.1 / SRP control plane is **deleted**:
`hdl/ieee17221/aecp/**`, `hdl/ieee17221/acmp/**`,
`hdl/ieee17221/adp/{adp_advertiser, KL_adp_parser, adp_pkg}.sv` and
`hdl/ieee8021q/srp/**`. `milan_datapath` instantiates `hdl/milan/KL_pp_shadow.sv`
**unconditionally** as THE control plane, `tx_drain_i` is 0, and the processor's
packed TX rides the control lane through `ctl_tx_mux`.

That is not a refactor from a test's point of view. Whole classes of witness
stopped existing, and a harness that kept reading them would have been asserting
against structural zeros — the exact failure mode the zeros are documented to
prevent. **Every deleted check below names its subject and why it is gone; every
repointed check names its old witness and its new one.** Nothing was neutered to
make a run pass.

### What the plane deletion cost this suite, honestly

Three things are structurally unreachable **on these legs**, and the reason is
arithmetic rather than a defect:

1. **The ADP advertisement.** Milan 5.6.3.5.2 makes the first advertisement wait
   `T-ADP-DELAY-START`, a PRNG draw of 0…2000 ms. `milan_dp` passes no
   `-GPP_TIM_DIV_*`, so the processor's millisecond is the silicon one —
   100,000 axis cycles — and the draw is up to 2·10⁸ of them. *Measured: no
   ADPDU in 40,000,000 cycles.*
2. **The talker's destination address, and therefore ACMP `SUCCESS`, the SRP
   Talker Advertise, MSRP/MVRP on the wire and every class-A tag.**
   `acmp_declaring_o` is reachable only through a MAAP `ALLOC_DA` success, and
   `KL_maap` is elaborated here at the silicon rate (`MAAP_CLK_HZ_P` defaults to
   `MILAN_CLK_FREQ_HZ`), so its Annex B claim walk, four PROBEs about 550 ms
   apart and then the announce, is ~1.6·10⁸ cycles away. *Measured: still PROBING after
   40,000,000 cycles.* Waiting would add ~25 minutes **per elaboration** to a
   ten-leg suite.
3. **A MAAP-granted destination address for talkers `t > 0`**, which is the same
   arithmetic as (2) seen from the framer: a source that never reaches
   `acmp_declaring_o` never gets a DMAC. `cfg_aaf_bypass` (AAF_CTRL[1]) is the
   escape hatch these legs use to keep the framers awake without one.

**Where that coverage went:** `tb/verilator/pp_shadow` elaborates the *same*
gateware with both millisecond scales compressed onto one grid
(`-GPP_TIM_DIV_MS_P=100`, `-GMAAP_CLK_HZ_P=100000`) and grades the DA gate, the
`SUCCESS` `PROBE_TX` answer with its `stream_id` and `stream_dest_mac`, the
whole 82-octet ADPDU byte-exact against the `0x600` CSR group, and the
MSRP/MVRP frames sharing `ctl_tx_mux` with MAAP. It is not lost coverage; it
moved to the only suite that can run it.

**What stayed here** is everything the data path owns and everything the control
plane can still do at real-time rates: the listener BIND_RX ladder (the
processor answers, launches its own PROBE_TX, and settles — this harness now
plays the talker), the ACMP responder, the stream-table alias (TRAP-1), the SRP
**Domain adoption** surface (`0x788` and the AAF C-TAG really do move together),
AAF/CRF wire truth, the channel-map crossbars, PCMRX and fabric-render policy,
I2S, CBS/queues/classifier, PTP, the TCAM/RX filter, latency taps, the loopback
lane, and the LiteX CSR boundary itself.

### Two RTL findings this suite used to report — both now CLOSED in `hdl/`

**`aecp_in0_fmt` was tied to `64'd0`.** That net is `fmt0_i` for
`KL_avtp_rx_monitor_ctx` — **the expected format for `STREAM_INPUT[0]`** — and
the monitor's first acceptance term is `subtype == fmt[63:56]`, so against a
zero format a *perfectly conformant* AAF PDU on the bound `stream_id` was
counted `UNSUPPORTED_FORMAT` and never reached the depacketizer or fabric render.
Stream 0 accepted nothing. `milan_datapath.sv` now folds the setting over the
declaration: `aecp_in0_fmt` reads the processor's published SET_STREAM_FORMAT
row 0 when a controller has set one and the generated `ADP_STRIN0_FMT_C`
otherwise. Likewise, `aecp_pres_offset` uses its generated per-output default row.
That row comes from `ADP_STROUT_PRES_NS_C`, rather than zero. The declaration is the default; the setter owns the rest
(issue #67).

`sim_main.cpp` grades the acceptance path again end to end and byte-exact:
untagged and C-tagged conformant PDUs advance PCMRX and produce all six
48-byte-payload render beats, `MEDIA_LOCKED` asserts, an unbound `stream_id` does not move
`FRAMES_RX`, and the TCAM prefilter section proves both halves of its property
again (the filtered observer leg goes silent **while** PCMRX and fabric render keep consuming).
The gate is shown to be *discriminating* and not merely open by the wrong-rate
PDU two sections later: `nsr 0x07` still counts `UNSUPPORTED_FORMAT` and
delivers no PCMRX or render traffic.

**The CRF clock-source compare had no driver.** `aem_crf_clksrc_w` lost its
only writer with the old AECP response builder, while `KL_mmcm_drp_servo` and
`mcr_restart_p_w` still compared it against `aecp_clk_src`; `0 == 0` read TRUE,
so the fabric behaved as if the CRF media clock were selected. Both nets are
**deleted** — first for an interim trio of constants, and since #74 for the
LIVE resolve: `media_clk_resolve` compares the stored selection against the
shape's generated `AEM_CRF_CLKSRC_C` once, registered, with the `16'hFFFF`
no-descriptor fold keeping a CRF-less shape structurally false. The
consumers read the resolved nets. `sim_main.cpp` and `sim_nxn.cpp` assert
the consequence on this suite's never-selects-CRF legs — `mnco_servo_en_w`
0 and `MCSRV_STAT[2:0]` IDLE at the live default — while `obj_aclk`'s [CRF]
phase and `[CRF-SEL]` grade the selected half. On the broken build
`MCSRV_STAT` read `0x21`.

## The device answers AECP now — and what this suite can and cannot see of it

"No AECP" is dead as a premise. The protocol processor carries an AECP µCPU
(`KL_aecp_ucpu` + `KL_aecp_desc_store` + `KL_aecp_engine`, driven from
`ucode.hex`) and handles 31 AEM opcodes plus Milan `GET_MILAN_INFO`. The served
set includes descriptor reads, lock and configuration operations, read-side
stream and clock commands, sampling-rate and clock-source setters, the stream
setters (`SET_STREAM_FORMAT` both directions and `SET_STREAM_INFO`'s
MSRP_ACC_LAT_VALID sub-command, with this fabric answering the format verdict
and consuming the published settings - the `#67` block in `sim_nxn.cpp` grades
the whole loop), Identify,
registration, counters, AVB information, AS path, and both audio-map
directions. `IDENTIFY_NOTIFICATION` sent as a command returns `BAD_ARGUMENTS`
(IEEE Section 7.4.39.2 beats Section 9.3.5.3.3). Commands outside the implemented inventory
receive a conformant `NOT_IMPLEMENTED` echo with the command payload and length
preserved and the frame padded to the 60-octet minimum. The exact inventory is
gated by [`aecp_engine_steps.py`](../../../tests/steps/aecp_engine_steps.py) and
the pinned processor's
[`06_aecp_engine.md`](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/blob/44489453cf362c7a41c9e020f4896f967dc2a4d1/docs/architecture/06_aecp_engine.md).

**This suite backs no descriptor memory, on purpose and on record.**
`milan_datapath` exposes nine ports for the AEM image the store fetches
(`o_desc_mem_req_valid` … `i_desc_mem_rsp_err`). Every leg here drives
`i_desc_mem_req_ready` **low explicitly**, in the reset section, next to a
comment that says what that means: it is `KL_aecp_desc_store`'s documented
degrade path — the watchdog abandons the burst, the image never validates, and
`READ_DESCRIPTOR` comes back well formed but empty-handed. A zero left at a port
by accident and a zero driven by a decision look identical on a waveform, so it
is stated. Until processor pin `d352bbaa` the `[AECP]` checks in `sim_nxn.cpp`
graded that path (a `BAD_ARGUMENTS` answer at `cdl = 20`). That arm is retired
in every leg: AECP is now held from reset until the restore, and the restore
needs the image in place, so with no memory the command is never answered.
The `[AECP]` checks grade the hold instead: the first `READ_DESCRIPTOR` is held
unanswered, a second is dropped at the ingress slot gate and counted in
snapshot word 37, and the held one is answered at the release once `[AECP-IMG]`
serves the image and starts the walk. The wedged-response-memory arm
(`[AECP-WTMO]`) needs AECP released, so it runs after `[AECP-IMG]` in every
leg, `notify` included; its heal answers `SUCCESS`, and word 36 is read both
at the wedge and after the heal.

**The SERVED path lives in `tb/verilator/pp_shadow`**, which backs those ports
with a real `AEMI` image and grades `SUCCESS` with the descriptor bytes compared
octet for octet, the locate miss, the bad configuration index, the
`NOT_IMPLEMENTED` echo, the two silent-refusal cases, and the no-memory degrade
with recovery.

**`[NOTIFY]` is Milan 5.4.5 on the wire (issue #69).** The broad `sim_nxn`
legs elaborate the direct option-OFF verification boundary. Two controllers
register, and the section grades requester exclusion, no-op suppression,
per-controller sequence IDs, byte-identical notification content, and the
departing-controller monitor over the real RX and TX trunks. Its gPTP block
pins the ownerless option-OFF boundary: maximal writes to GM, parent, domain,
pdelay, CLKV, and AS_PATH remain inert; public state stays
zero with `tu=1`; solicited `GET_AVB_INFO`/`GET_AS_PATH` serve that ownerless
state; and no gPTP, counter, or path notification is manufactured.

The product-on assertions live in `obj_gptp`, where the fabric engine supplies
the evidence. A selected peer drives Pdelay, Announce, and a legal
Sync/Follow_Up through the real MAC tap. Sync lock and a later GM switch must
move the CLOCK_DOMAIN LOCKED/UNLOCKED counters; the GM switch must also move
AVB_INTERFACE GPTP_GM_CHANGED. Both dirty paths must appear at `pp_ctr_evt_*`,
emit descriptor-specific unsolicited `GET_COUNTERS`, and match the following
solicited counter bodies. The same CLKV verdict is checked in MAC-bound AAF and
CRF headers as `tu=0` while locked and `tu=1` before Sync and during GM-change
holdover. A LINK_DOWN/LINK_UP pair inside one compressed processor second also
proves that the second AVB_INTERFACE event is suppressed, retained dirty, and
released exactly once when that descriptor's limiter opens. These checks fail
if either `ctr_avb_dirty_w`, `ctr_ckd_dirty_w`, or either media `tu` connection
is removed.

The timed option-OFF leg keeps the scheduler timebase compressed for the
30–60 s controller monitor. `[CTRS]`/`[CTRS-OUT]`/`[CTRS2]` still grade the
served counter geometry and lossless descriptor arbiter; their gPTP writes
specifically prove that ownerless state cannot create a hidden counter edge.

**`[CTRS-CRF]` is the CRF Media Clock Input's row (#529).** The shape appends
that Stream Input at index `N_STREAMS`, and its ten Milan Table 5.16 counters
are `KL_crf_rx`'s. On every broad `sim_nxn` leg, before the 5.3.8.7 section
binds the sink, the section reads `GET_COUNTERS(STREAM_INPUT, N_STREAMS)`
through the processor. It checks the full SUCCESS response from reset (cdl 148,
mask `0xF3F`, ten zeros, every unclaimed quadlet zero). It writes a distinct
full-width signature into each root tally wire by name and reads each quadlet
back, with `CRF_STATUS` as the second reader of three of them. That arm grades
the gather mux only: it cannot see which `KL_crf_rx` output drives a wire. It
proves that no AAF input carries a CRF quadlet or loses `0xFFF`, and that index
`N_STREAMS + 1` is still NO_SUCH_DESCRIPTOR with the empty body. Raising the
bench lever at `0x738` is the not-bound to bound edge. It must wipe the row and
reach the descriptor arbiter as {STREAM_INPUT, `N_STREAMS`} alone. The harness
records every tuple the arbiter hands over in that window, of any type and at
any index, so another STREAM_INPUT row, a STREAM_OUTPUT row (the CRF output's
at the same index included), AVB_INTERFACE 0, CLOCK_DOMAIN 0 or any other tuple
there fails. Real PDUs of the followed stream then carry FRAMES_RX (per-AVTPDU
law) and STREAM_INTERRUPTED (per-event law) from `0xFFFFFFFF` through zero.
Last, in a fresh era and with no tally seeded, each of the ten is moved by its
own engine event to a count no other tally shares. The events are rejected
PDUs, sequence gaps of one and of two or more, two runs of eight clean PDUs
that each lock, `mr` toggles, `tu` bits, timestamps in the past and beyond the
early limit, and the engine's 100 ms silence timeout for the unlock. The
harness advances that timeout counter to its last millisecond, which runs for
real. This arm grades each `KL_crf_rx` output binding, not only the mux. The
timed leg's `[NOTIFY-CRF]` raises the same edge with two controllers
registered. The push must reach both controllers, each copy byte-identical from
the body on to the solicited answer. A second edge inside the same processor
second is withheld until the one-second limit releases it, and the next two
seconds without a change bring no further push. Each of these wiring mutations
turns at least one of those checks red: the row removed, two quadlets permuted,
a 16-bit slice, a claimed tv pair, the dirty source removed, the CRF row
answering for the AAF inputs, the AAF guard answering for the CRF input, one
tally unwired, the row's pending bit never cleared, and the CRF pulse also
raising the AAF inputs, STREAM_OUTPUT `N_STREAMS`, AVB_INTERFACE 0,
CLOCK_DOMAIN 0 or a tuple at an undeclared index. Each of the 45 pairwise
exchanges of the ten `KL_crf_rx` output bindings turns both of its quadlets red
on `obj_nxn` and `obj_nxn8`.

**`[762-DP]` grades the AAF half of #762 through the datapath.** It runs on
every broad `sim_nxn` leg, right after the 5.3.8.7 discard section, on AAF
Stream Input 0. It also runs in `obj_dynmap`, after `[DYNMAP]` and before
`[MAPREC]`, on the shipping AX7101 1x1 TDM8 geometry, which no broad leg
elaborates. There a fresh boot precedes
the TRAP-1 bind, the discard section and the case. The leg first prints the
elaborated stream, audio and prune parameters, which `dynmap_probes.vlt` opens.
Two checks require one AAF input and the CRF Media Clock Input at sink
`N_STREAMS`, so sink 1 is the CRF sink. The leg keeps the `obj_ax1x1`
verification substitutes: gPTP option OFF, the 100 MHz fabric clock and the
render lane pruned. STOP_STREAMING and START_STREAMING arrive over the wire, and
every count is read with `GET_COUNTERS(STREAM_INPUT, 0)`. Its PDUs carry the
input's current format, read with GET_STREAM_FORMAT, because a PDU in another
format counts UNSUPPORTED_FORMAT and is discarded (#765). While the input is
stopped, a gap of two lost PDUs moves SEQ_NUM_MISMATCH and the 100 ms silence
moves MEDIA_UNLOCKED, but neither moves STREAM_INTERRUPTED. After START and a
relock past the 8-PDU settle window, the same gap counts STREAM_INTERRUPTED
once. The harness advances the monitor's silence watchdog to 3 ms short of its
limit, as the CRF arm does, and the last ticks run for real. The engine rule is
graded in `tb/verilator/avtp_rxmon`; this section grades the one wire into it,
`KL_avtp_rx_monitor_ctx`'s `stopped_i` port in `milan_datapath`. With that port
tied to `'0` or fed sink 1's level, the stopped gap and the stopped silence each
count. On `obj_dynmap`, sink 1's level is the CRF sink's. With it fed the bound
level, the gap after START does not count.

`sim_nxn.cpp`'s `[T66]` covers the other side of the same coin.
`GET_AUDIO_MAP` succeeds on both Stream Port directions, and
`ADD_AUDIO_MAPPINGS` plus `REMOVE_AUDIO_MAPPINGS` use the processor's two-pass
transaction face to update the live root stores. The harness proves full-page
ADD and readback, idempotent ADD, all-or-nothing refusal after a late invalid
row, duplicate-safe REMOVE, cross-port output ownership, running-output
refusal, and generated input-port geometry through the live crossbar RAM. It
derives the AX7101 output cluster count from the generated descriptor, accepts
and round-trips every published offset, preserves a clear fabric-source marker
for unbacked clusters, rejects same-key and cross-port replacement, and refuses
the first offset beyond the model.

## Check counts, before and after

"Before" is the state after the compile fix that made the suite build at all
(`sim_nxn.cpp` reached deleted RTL through Verilator XMRs and did not compile,
so *no* leg ran). Every after value below was measured in one broad run
on 2026-09-06 UTC for Issue #367, except the separate physical suite.
The eleven existing legs retain their 2026-09-02 counts.
Round two separates the physical leg's driver deadline.
No row projects unexecuted checks.
These are pre-merge measurements from the two implementation branches.
No count is inferred for their merged tree.

Rows dated 2026-09-24 UTC were re-measured for #508, in one sweep at its head.
These dated counts are historical, not re-measured for #602 here.
The #602 gmstep run below was measured on 2026-09-27 UTC.
Its controls now total twenty, five in the default sweep.

| leg | before (measured) | #508 round 1 (measured; date noted below) | note | dev c266432d record / later dated measurement |
|---|---|---|---|---|
| `obj_gptp` (`sim_gptp`) | not available | **181 / 0** (2026-09-24 UTC) | product-default fabric-owner run; inert-write negatives, both counter dirty paths, limiter pending-release, AAF+CRF `tu`, the three drop-counter routes at 0x7E8/0x7EC | **164 / 0** |
| `obj_dir` (`sim_main`) | 273 checks / 75 fail | **231 / 0** (2026-09-24 UTC) | the focused ownerless option-OFF target; exact CRF `tu=1` on every captured PDU | **233 / 0** (2026-09-24 UTC); historical #387 count, not re-measured here. #602 now checks PHC-only `mr` stability and zero step-caused MEDIA_RESET |
| `obj_notify` (`sim_nxn`, timed) | not in the old table | **345 / 0** (2026-09-24 UTC) | the compressed-timebase 5.4.5 notify leg | **117 / 0**; **421 / 0** (#653, 2026-10-04 UTC): 383 at dev `fea346e7` plus 38 `[UNB]` checks |
| `obj_crflic` (`sim_crf_licence`) | not in the old table | **85 / 0** (2026-09-24 UTC) | #530; its three mutants are caught by `make crflic-mutants` | same |
| `obj_nxn` (`sim_nxn`) | 378 / - (did not compile) | **1709 / 0** (2026-09-24 UTC) | the old 145 was already stale at #294's merge (issue #314 measured 1673 there); the suite has kept growing since | **1679 / 0** |
| `obj_nxndv` (`sim_nxn`) | not in the old table | **1711 / 0** (2026-09-24 UTC) | the divergent-shape leg | **1682 / 0** |
| `obj_nxn8` (`sim_nxn`) | 512 / not available | **3137 / 0** (2026-09-24 UTC) | `[T66]` grades atomic audio-map mutation (the old row's "current run summary below" pointer named a section that never existed - this cell is the measurement) | **3179 / 0** |
| `obj_nxn4c` (`sim_nxn`) | 378 / - | **1709 / 0** (2026-09-24 UTC) | | **1679 / 0** |
| `obj_nolpf` (`sim_main`) | 273 / 75 | **231 / 0** (2026-09-24 UTC) | re-run current (the old "not rerun after the `tu` assertion" caveat is retired) | **233 / 0** (2026-09-24 UTC); historical #387 count, not re-measured here. #602 now checks PHC-only `mr` stability and zero step-caused MEDIA_RESET |
| `obj_prune` (`sim_prune`) | 31 / 0 | **33 / 0** (2026-09-24 UTC) | the old 31 was already stale at #294's merge (issue #314 measured 28 there); #390 adds the `SLIP_LB` structural zero, read behind listener 0 bound, fed and then starved, plus the `CHMAP_LOOP` lane-establishment read that makes the zero a measurement, whole word against the `0xDEADDEAD` poison and `CHMAP_SNAP[1]` valid before the projection (5 checks) | **33 / 0** |
| `obj_ax1x1` (`sim_main`) | 273 / 73 | **228 / 0** (2026-09-24 UTC) | 5 sections guarded out on this shape | **230 / 0** (2026-09-24 UTC); historical #387 count, not re-measured here. #602 now checks PHC-only `mr` stability and zero step-caused MEDIA_RESET |
| `obj_aclk` (`sim_aclk`) | 5 / 0 | **140 / 0** (2026-09-24 UTC) | the #74 two-phase rework: INTERNAL drift kept, CRF alignment + servo + mr added; #390 adds the loopback-ring beat at INTERNAL, the zero-slip window under CRF, the SLIP CSR pair and the `CHMAP_LOOP` lane-establishment read behind its whole-word poison and `CHMAP_SNAP[1]` grades, and the priming PDU's loop-tap transit, which is what grades the drain that separates this phase's own priming PDU from one the render-law phases left in flight (25 checks); the balance is the #386 render law, which landed in this same leg with PR #435 | **139 / 0** |
| `obj_gmstep` (`sim_gmstep`) | not in the old table | not in #508 round 1 | #387/#602; five controls in the sweep, twenty-one in `gmstep-mutants` (five option-off); 32 coincident-event delays | **103 / 0** (#602, 2026-09-27 UTC) |
| `obj_ax1x1gptp` (`sim_ax1x1gptp`) | **126 / 0** before round two | **127 / 0** (2026-09-07 UTC) | Separate `milan_dp_gptp` suite; trimmed waits; additional four-interval assertion; original spans remain opt-in | same |

Earlier re-measurement had stopped because the `protocol-processor` submodule
working tree went out from under the build — `protocol_processor_top.sv` had an
uncommitted `KL_aecp_engine` instantiation and a nine-pin `desc_mem_*` port that
the source list did not name, so elaboration failed with `MODMISSING`. That is
resolved: the submodule is at its recorded pin, the Makefile names
`ucpu_pkg.sv`, `KL_aecp_ucpu.sv`, `KL_aecp_desc_store.sv` and
`KL_aecp_engine.sv`, and it generates `ucode.hex` next to `ltn_rom.hex`.

The `sim_nxn` drop is the deleted lwSRP attribute-row and ACMP context-table
windows: eight whole sections whose subject is a table `milan_datapath` now ties
to zero. Each one is replaced in place by a block comment naming the subject,
the tie-off, the measurement behind "unreachable", and where the coverage went.

### Two checks that were failing for reasons worth writing down

* **`[T67]` cadence read 3072 cycles/PDU instead of 12500.** With
  `aecp_odmap_dyn_w` tied off, `CHMAP_CTRL[0]` is the *whole* selector between
  the `media_tick`-paced crossbar and the `clk_audio/512` zero-fill path, and
  `[T66]` had deliberately left it at 0. Every leg but `obj_aclk` clocks
  `clk_audio` 1:1 with `axis_clk`, so the static path measured 195.3 kHz and
  looked like a 6× cadence defect. `[T66]` now leaves the crossbar armed and
  `[T67]`'s banner states which grid it is on.
* **The `0x002C` boot seed.** Until #658 there was no seeder, so key 0 read
  empty, and the check was written to fail the day a seeder returned. One did:
  the parent's boot writer fills the capture RAM with the power-on map. The
  check now reads key 0 as the Pilot word, every output port's GET page as the
  identity and every capture key as its cluster's word, with `CHMAP_CTRL[0]`
  still 0.

Issue #443 adds `RENDER-CSR` checks to `obj_aclk`.
They read `RENDER_STAT` (`0x8DC`) through AXI-Lite.
The expected word samples independent taps at the capture edge.
Checks cover reset (idle, nothing queued), the lead queued ahead of the first presentation, convergence, the refused PDUs and backpressure.
Talker and invalid-listener selections return zero; writes are ignored.

The additional control campaign is explicit:

```sh
make -C tb/verilator/milan_dp render-csr-controls
```

| Control | Required result |
|---|---|
| Clean `--render-csr-only` | All checks pass, including reset after the refused PDUs |
| Lead field tied zero | Fails `RENDER-CSR: queued mirrors taps` |
| Bit 9 forces listener 0 | Fails `RENDER-CSR: bit 9 preserves talker rejection` |
| Stage instance removed, outputs tied zero | `--render-csr-absent` passes despite accepted ingress |

Temporary control sources leave tracked RTL unchanged.
Three extra elaborations stay outside the default sweep's deadline.
The default sweep still runs the positive CSR checks.
The two-stream `milan_dp_render` leg separately checks listener selection.

## Render phase records from the mutation controls

`render_mutants.py` prints one flushed `RENDER-PHASE` line around each build
and each short-mode run it already makes (Issue #445). They are an observation
of WHEN each phase ran and nothing else: they add no check, no tally and no
verdict, they change no command, argument, status or exit, and the `[PASS]` /
`[FAIL]` lines and the closing check tally are the ones this driver printed
before. The measurement they exist for is which case and phase the sweep's
per-suite guard lands in when the suite is killed with results missing.

Each line is `RENDER-PHASE ` followed by a JSON object. Every record carries
`seq`, a sequence number that advances even when a write fails, so a lost
record leaves a visible gap; and `t_s`, seconds since the `origin` record,
from a monotonic clock read for observation only. Durations compare inside
one run and mean nothing across runs.

| `event` | when | fields beyond `seq`, `event`, `t_s` |
|---|---|---|
| `origin` | once, before any phase | `clock`, `unit`: the origin every later `t_s` counts from |
| `baseline` | before the positive controls | `case`, `selected`: `prebuilt` when the executable the sweep already built was reused, `fallback-build` when this driver built the unmutated leg itself |
| `start` | before an existing build or run call | `case`, `phase`, `mode`, `idle_s`: the gap since the previous phase ended, or since the origin |
| `end` | after that call returned | `case`, `phase`, `mode`, `elapsed_s`, `status`, and `returncode` on a build |
| `interrupted` | inside the existing SIGTERM handler | `state`: `active` with the running `case`, `phase`, `mode`, `elapsed_s` and `incomplete`, or `idle` with `idle_s` |
| `end-of-run` | after the last phase, before the tally | `state`, `idle_s` |

`case` is a fixed logical label: `control` for the unmutated leg, and the
mutation's own name with spaces and hyphens turned into underscores for each
of the four defects. `phase` is `build` or `simulation`. `mode` is the short
mode the leg runs, and is `null` on a build, which serves both control legs.
The six outcomes this arm grades are the two `control` modes and the four
mutations, and `case` with `mode` names each one.

`status` is what the existing call returned, so it reads differently per
phase: a `simulation` end carries the child's integer return status (negative
is the signal that killed it), and a `build` end carries `built` or
`no-executable`, which is what the build helper returns to its caller.

A `build` end carries `returncode` as well: the exit status the `make` recipe
itself returned, which the helper does see. The two answer different questions,
and a diagnostic needs both: a recipe that returned 0 and left no executable
behind is a different failure from one that returned 2, and `status` alone
reports them identically. A build that completed always observed the status,
so a `null` `returncode` would mean it never reached the record.

The limits, so a reader does not over-read a record:

* **A phase with a `start` and no `end` is incomplete.** It earns no pass and
  no caught mutation, and the driver's own verdict lines stay the only result.
* **Missing records make the diagnostic incomplete, never a different
  outcome.** A write that fails, a kill before the handler runs, or a log the
  sweep truncated loses records; nothing recomputes them, and no case's result
  is inferred from another's.
* **A missing timing is `null`, not a number.** Reading the clock is part of
  the telemetry, so a reading the clock will not give costs that record its
  `t_s`, `elapsed_s` or `idle_s` and nothing else: no offset is estimated from
  a neighbour, and the run's results, verdicts, tally, exit 143 and cleanup are
  the ones it would have had with no instrument at all. A `null` origin makes
  every later `t_s` `null`, which is a run with the phase order recorded and
  no durations.
* **`interrupted` reports which call was running, not which record was last.**
  A phase stops being the running one before the record that closes it is
  written, so a kill can never report a phase both ended and incomplete. In
  the moment between a call returning and its `end` record reaching the log,
  the driver is genuinely idle and a kill there says `idle`; the `end` record
  it displaced is then one of the missing records above.
* **Nothing about the child is recorded**: no path, no environment, no
  captured output. The captured output still reaches the log through the
  existing failure paths only.
* **A case whose pattern check fails builds and runs nothing**, so it
  contributes no phase record at all; its existing `[FAIL]` line is the report.
* **The clock is the host's.** A duration includes whatever else that machine
  was doing, and the per-suite guard (3600 s for this suite under #387) is
  still owned by `scripts/run_all_suites.sh`.

`test_render_phase_observation.py` holds this contract with pure fixtures: a
fake clock (including one that refuses readings), a recording stream that can
hand the kill to the installed handler at a chosen record, stubbed build and
wait results, and a guard in place of the subprocess handle, so an arm that
reaches a real process launch fails instead of running one.

```sh
python3 tb/verilator/milan_dp/test_render_phase_observation.py
```

## Rules this suite is held to

* **Gate on exit codes.** A compile error prints no `FAILED` line, so grepping
  the output for "fail" reads as green.
* **A check that asserts a structural zero must say so, and say why.**
  Otherwise it is deleted — a zero that nobody can distinguish from "idle" is
  not evidence.
* **No vacuous passes.** Where a property becomes unprovable (the class-A
  tag withdrawal) the check is removed and the gap is printed as a `[GAP]`
  line on every run, rather than left passing for the wrong reason. (The
  10.4.3 `mr` gate carried such a line until #74 made the trigger reachable;
  `obj_aclk`'s [MR] arm grades it now, both directions.)
* **Name the shape.** Every leg puts its config's generated directory *first* on
  the include path. Without it the build falls through to
  `hdl/common/gen/`, which is whichever config last ran `--write-rtl`.

The gmstep leg also drives a policy-legal 90 us offset.
Real Sync pairs raise and clear the exported slew level.
It measures fractional PHC advances into each staged servo sample.
The last measured slew increment identifies the release tail.
The phase checks wiring; it does not grade media-loop settling.
Run `python3 gmstep_mutants.py --slew` in `../milan_dp_gm_steps` for the connection controls.
Tied-low input, missing tail and added addend delay must fail.
These controls also belong to that suite's `make gmstep-mutants`.

## The name map of the channel maps

[`move_proof/p6.map`](move_proof/p6.map) pairs each register, memory and net that left `milan_datapath` for
[`KL_chan_maps`](../../../hdl/milan/map/doc/KL_chan_maps.md) with its path under `u_chan_maps`. Its third column names
the placement of a name that only one of them builds. `scripts/move_proof.sh --map` proved the move with it, and
`scripts/probe_paths.py --map` reads it and reports a bench or a waiver that still uses an old name. This suite does not
read it.

To prove the move again, give the two commits, one per side, the map and a planted defect to `scripts/move_proof.sh`, as
[Move proofs](../../../docs/testing/MOVE_PROOF.md) shows.
