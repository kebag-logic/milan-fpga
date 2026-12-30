<!-- SPDX-FileCopyrightText: 2026 Kebag Logic -->
<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->

# Media-clock following: one selected AAF or CRF source

Relates to #629. **Implemented by lane M2** on branch `629-media-clock-impl`;
[Implementation notes](#implementation-notes) lists where the implementation
departs from a statement below. Its processor part **landed at `631eeb34`**
([Protocol-processor changes](#protocol-processor-changes)). The design was
written against dev `d4dd7426`. Every code citation is `path:line` at that
commit, and every `protocol-processor/` path is at the then-pinned submodule
commit `b2db3a97`.

The end station is to follow either an AAF talker's media clock or a CRF
talker's media clock, with exactly one source selected at a time through its
CLOCK_DOMAIN. The decision is recorded in #629's body (2026-10-01). It reverses
#389 option (a) for AAF Stream Inputs, and the CRF path stays.

This page records the clause reading behind the change, the current state, the
design with its options, the change lists for this repository and for the
protocol processor, and the test plan. The page itself carried no RTL,
builder, model, configuration or processor change; lane M2 made them.

**Where the decisions stand: every one is ruled.**

- The [rulings on round 1](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5935520588)
  accepted D2, D3 and D6, filed D7 as
  [#632](https://github.com/kebag-logic/milan-fpga/issues/632) and the
  processor part as
  [protocol-processor #141](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/141),
  and sent D4 to the owner.
- The [round 2 assignment](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5935864862)
  re-opened D1 and D5, and the
  [round 3 assignment](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5936791368)
  added D8, the AAF meter's rate estimator.
- The [rulings on round 3](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5937449258)
  took D8 = E8 and D5 = C1 together with E8, kept D1 = L1, confirmed D2's
  wording "keeps the mean of each 16", and filed the CRF receiver's own rate
  weakness as [#633](https://github.com/kebag-logic/milan-fpga/issues/633).
- The owner decided D4 = A2-a
  ([decision](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5937643550)),
  and recorded the oscillator grade as a known risk
  ([decision](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5937848189);
  see [Limits](#limits)).
- The [round 4 assignment](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5938156583)
  chose the manager's option (b) for a lost AAF PDU: it voids its own group
  and does not restart E8's history ([Lost PDUs](#lost-pdus)).

[Decisions](#decisions) lists each one with its ruling.

## Contents

- **[Baseline](#baseline)** -- What bench lane B6 measured on the shipping image: CRF following works, AAF following is absent, and the two outputs disagree at INTERNAL.
- **[Clause findings](#clause-findings)** -- The clause reading by question: a source per AAF input, a stopped stream, the `mr` rules, and what the current reading gets wrong.
- **[Current state](#current-state)** -- The builder, entity model, processor and fabric as they are at dev `d4dd7426`, each fact with its `path:line`.
- **[Design](#design)** -- The chain, the source order, the AAF clock meter with its rate estimator and loss rule, selection, switching, the settle recentre, holdover, uncertain time, `mr`, A2, the domain counters, phase alignment to a followed CRF stream with its per-interface constants, and the area, with options.
- **[Parent-visible changes](#parent-visible-changes)** -- Every requirement, configuration, builder, model, RTL, register, gate and document change in this repository.
- **[Protocol-processor changes](#protocol-processor-changes)** -- The cross-repository plan under protocol-processor #141: no processor RTL change, its documentation and tests.
- **[Test plan](#test-plan)** -- Simulation cases each with a failing mutant, and the bench cases by the B6 method.
- **[Decisions](#decisions)** -- Each of the eight choices with its options and its ruling, each linked to the comment that made it.
- **[Limits](#limits)** -- What this design does not establish.
- **[Implementation notes](#implementation-notes)** -- Where lane M2 departed from a statement on this page, what it did instead, and where that is recorded.

## Baseline

Bench lane B6 measured the image of dev `ec0cc0c1`
([PR #630](https://github.com/kebag-logic/milan-fpga/pull/630), its findings
page at head `26dfc82f`, merged into dev at `7f0927bb` after this page's
base):

- **The DUT follows a CRF talker.** With CLOCK_SOURCE 1 selected the servo
  read LOCKED 6.5 s after the set, and the DUT's TDM clock and the reference
  peer's output advanced with 0 net steps in 30,237,600 frames (case B CRF,
  PASS).
- **AAF following is not in the image.** No CLOCK_SOURCE exists on an AAF
  Stream Input since #389.
- **At INTERNAL the DUT's two outputs disagree.** Its CRF output runs on the
  physical audio clock and its AAF stream on the free-running packet grid,
  10.64 ppm apart. A listener following the DUT's CRF drops one AAF frame per
  1.96 s beat (case A2, FAIL). It is tracked on #74
  ([comment](https://github.com/kebag-logic/milan-fpga/issues/74#issuecomment-5932380322)).

## Clause findings

### (a) A source per AAF Stream Input beside the CRF source

| Clause | What it says | Consequence |
|---|---|---|
| Milan v1.2 5.3.3.6 | Each Clock Domain has at least one CLOCK_SOURCE. For each Stream Input that supports the CRF Media Clock Stream Format, or for the single AAF Stream Input when the Configuration has no CRF input, there is exactly one INPUT_STREAM CLOCK_SOURCE located on that STREAM_INPUT. At least one INTERNAL source exists when the Configuration has a Stream Output. | A minimum set. "Exactly one" binds each CRF-capable input, and the single AAF input of a Configuration without a CRF input. No clause sets a count for an AAF input beside a CRF input. |
| IEEE 1722.1-2021 7.2.9, 7.2.9.2 (Table 7-17) | INPUT_STREAM: "the clock is sourced from the media clock of an Input Stream". The location type and index name the descriptor that holds it. | An AAF STREAM_INPUT is a valid location. |
| IEEE 1722.1-2021 7.2.32 (Table 7-61) | `clock_sources` lists the CLOCK_SOURCE indices the domain's `clock_source_index` may be set to. `clock_sources_count` is at most 216. | No ordering or grouping rule. The bound is far above the 10 sources of the 8x8 shape. |
| Milan v1.2 7.2.2 | An AAF Media Talker, and a listener with two or more AAF inputs, implements a CRF Media Clock Input per clock domain. | The CRF input must exist. The clause restricts no source. |
| Milan v1.2 7.6, 7.6.2 | 7.6 is a recommendation. Its model "only deals with" followers that receive their media clock "through separate CRF Streams". 7.6.2 associates each Clock Domain with one Media Clock Domain. | AAF sources sit outside 7.6's media-clock-management model, so a controller working by 7.6 does not select them. That this entity has one Clock Domain is a fact of its model, not of 7.6.2. |

**Answer.** An INPUT_STREAM CLOCK_SOURCE per AAF Stream Input may sit beside
the CRF input's source. The clauses require the CRF input's source, set no
count for an AAF input beside it, cap the list at 216, and set no order. One
source per AAF Stream Input is this design's choice. The protocol processor
adds one rule of its own: the list is the identity permutation 0..count-1,
because its SET_CLOCK_SOURCE membership test is `index < clock_sources_count`
([`07_memory_maps.md:135`](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/blob/b2db3a970cedbbff2f8ba813acb96122c442bc58/docs/architecture/07_memory_maps.md?plain=1#L135),
`protocol-processor/hdl/aecp/ucode/gen_ucode.py:1410-1419`).

### (b) When the selected stream stops

What the clauses require:

- **A listed source in use, and the selection saved.** Milan v1.2 5.3.11.1: at
  any time the domain uses one of its listed sources, and the current source
  is saved in non-volatile memory and restored after a power cycle.
- **No non-ATDECC change while locked.** Milan v1.2 5.4.2.15: "If the PAAD-AE
  is locked by a controller", it changes no clock source by non-ATDECC means.
  The clause sets nothing for an entity that no controller has locked.
- **The counters.** Milan v1.2 5.3.11.2 (Table 5.7): LOCKED and UNLOCKED count
  each lock and unlock of "the media clock used in the Clock Domain", with
  LOCKED equal to UNLOCKED or one more. The meaning of "locked" is left to the
  manufacturer. The Stream Input keeps its own MEDIA_LOCKED and MEDIA_UNLOCKED
  (Milan v1.2 Table 5.6).
- **`mr` on its own streams,** if it is also a talker: see (c).

What the clauses permit:

- **An entity-initiated change of source, while no controller holds the
  lock.** No clause forbids one outside 5.4.2.15's locked scope, so a fallback
  to another listed source is permitted then. Milan v1.2 5.3.11.1 says the
  PAAD-AE "is able to dynamically change the clock source to any of the
  CLOCK_SOURCE descriptors associated with the Clock Domain", but the same
  clause expects the user to set each domain's source correctly, so it reads
  as a capability rather than as a licence for the entity to choose.
- **Free-wheel.** IEEE 1722-2016 10.6: when CRF timestamps are lost due to
  network packet loss, "the media clock free-wheels until the CRF stream
  resumes". 4.4.4.7, NOTE: a listener
  that sees `tu` usually stops adjusting its media clock and lets it
  free-wheel. No clause says what a listener does when a followed AAF stream
  stops; these are the nearest cases.
- **Re-acquire** when the stream returns. Milan sets no holdover duration.

What this design chooses:

- **No fallback, at any time.** The selection stays until a controller changes
  it, whether or not a controller holds the lock, and the media clock holds
  over (see [Lock loss, holdover and restart](#lock-loss-holdover-and-restart)).
  The reasons:
  - 5.4.2.15 requires it while locked, so one rule covers both cases;
  - 5.3.11.1 expects the user to set each domain's source correctly, and a
    silent change would leave GET_CLOCK_SOURCE reading a source the user did
    not set;
  - the stored index belongs to the protocol processor, which publishes
    CLOCK_DOMAIN 0's index to the fabric as an output only
    (`protocol-processor/hdl/aecp/KL_aecp_dyn_state.sv:114`, `:352`). A fabric
    fallback would need a write path, a saved-state write and the
    unsolicited notification of IEEE 1722.1-2021 7.4.23, none of which exist.

  A ruling can change this choice. Milan permits a fallback while unlocked.

The phrases "need not be seamless" and "any appropriate action to minimize the
disruption" (IEEE 1722-2016 4.4.4.3, first paragraph, and 10.4.3) describe a
listener's reaction to a talker-signalled media clock restart, the `mr` toggle.
They do not describe a stopped stream, so this page uses them under (c) only.

### (c) `mr` for a talker whose media clock follows a received stream

- **Source change.** IEEE 1722-2016 4.4.4.3: the talker toggles `mr` on a change
  in the source of its media clock, and holds the new value for at least eight
  AVTPDUs of a continuous stream. PICS Table F.7 items AAF-5 and AAF-6 make both
  mandatory for AAF.
- **Reacting to a received toggle.** 4.4.4.3, first paragraph: a listener "may"
  use the bit to adjust quickly to the new media clock; the change "need not be
  seamless", and the listener may take "any appropriate action to minimize the
  disruption". 10.4.3 makes the quick adjustment a shall for a CRF listener.
- **CRF disruption and echo.** 4.4.4.3, third paragraph: when a talker receives
  a CRF stream, every stream deriving timestamps from it shall toggle `mr` if
  the CRF stream is disrupted or its `mr` toggles. 10.4.3: a CRF listener shall
  toggle `mr` in the outgoing streams that derive timestamps from the CRF
  stream. Both shalls name CRF only.
- **Which `mr` counts.** 4.4.4.3 last paragraph and 10.4.3 last paragraph: a
  listener uses only the `mr` of the stream it recovers its media clock from.
- **A followed AAF stream.** No clause makes its disruption or its received
  toggle a shall. Two readings permit acting on them. The talker toggles "each
  time a media clock restart is needed" (4.4.4.3). PICS AAF-5 asks whether
  `mr` is toggled "when the device's media clock source has changed", which
  can be read to cover the entity falling into holdover when its followed
  stream stops. This design acts on both, for symmetry with CRF.
- **Phase, for the same talker.** IEEE 1722-2016 10.8, Equation (15): a talker
  that recovers its clock from CRF keeps its timestamps within +/-5.0 % of a
  sample period of the CRF timing points, modulo whole periods (+/-1,041.7 ns at
  48 kHz). 4.3.5: streams generated from a recovered stream differ from it in
  presentation time by a whole number of nominal periods. See
  [Phase alignment](#phase-alignment).

### (d) Where the current reading is wrong

1. **An exclusive set where the clause gives a minimum.** The 5.3.3.6 paraphrase
   is right as a minimum. FR-CLK-03 ([`FR_NFR.md:237`](../reference/FR_NFR.md), "No
   CLOCK_SOURCE is advertised on an AAF listener"), its status row (`:155`),
   descriptor rule L6 ([`PP_DESCRIPTOR_OWNERSHIP.md:89`](../reference/PP_DESCRIPTOR_OWNERSHIP.md),
   "AAF-derived sources are unsupported") and [`TIME_SYNC.md:141-145`](TIME_SYNC.md#media-boundary)
   and `:198` state #389's product decision, not the clause. With #389 (a)
   reversed, each changes.
2. **BAD_ARGUMENTS is attached to the wrong clauses.** #629's body and the
   compliance matrix's 5.4.2.15/.16 row
   ([`MILAN_COMPLIANCE_MATRIX.md:120`](../reference/MILAN_COMPLIANCE_MATRIX.md)) attach the refusal of an
   unlisted index to Milan v1.2 5.4.2.15 and 5.4.2.16, and FR-CLK-03 states it
   with no clause. Those clauses defer to IEEE 1722.1-2021 7.4.23 and 7.4.24,
   and 7.4.23.1 names no status for an unlisted index. The refusal
   follows from 7.2.32 (the list is the set the index may take) and Table 7-141
   (BAD_ARGUMENTS: a value "deemed to be bad"). 7.4.23.1 adds the rule the
   processor already keeps: a failed response carries the current value. Three
   places credit 7.4.23.1 with the membership test itself: L6 in this
   repository ([`PP_DESCRIPTOR_OWNERSHIP.md:89`](../reference/PP_DESCRIPTOR_OWNERSHIP.md)),
   the processor's L6
   ([`07_memory_maps.md:135`](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/blob/b2db3a970cedbbff2f8ba813acb96122c442bc58/docs/architecture/07_memory_maps.md?plain=1#L135))
   and its range-check comment (`protocol-processor/hdl/aecp/ucode/gen_ucode.py:1414`).
3. **Milan 7.2.2 is cited for a restriction it does not make.** The builder
   (`sw/builder/endstation_builder.py:3893-3899` and the docstring at
   `:5019-5028`) and the model consumer (`avdecc/aem_specs.py:234-241`) cite it
   for "only INTERNAL and the CRF sink drive the media clock". 7.2.2 requires a
   CRF input and restricts no source.
4. **A2's clause.** #74's comment cites Milan v1.2 7.2.3 for "a talker's CRF
   output must represent the same media clock as its AAF streams". 7.2.3 only
   requires that output to exist. The requirement holds on another basis: IEEE
   1722.1-2021 7.2.32 makes a CLOCK_DOMAIN "a source of a common clock signal",
   and Table 7-8 (7.2.6) has every STREAM_OUTPUT name in `clock_domain_index`
   "the Clock Domain providing the media clock for the Stream". Both outputs
   name CLOCK_DOMAIN 0. Milan v1.2 7.1's informative note says the same. A2 is
   a real defect on that basis.
5. **`mr` on an AAF disruption is a reading, not the literal shall.** #629's
   body says the 4.4.4.3 disruption rule "applies to AAF and CRF following
   alike". The literal shall names CRF only. Under the PICS AAF-5 reading in
   (c) the statement is defensible, and this design applies it either way.
6. **Three RTL comments are stale.** `hdl/milan/milan_datapath.sv:607` says the
   root cannot select CRF, and `:5576-5578` says it "hardwires INTERNAL against
   NONE", both untrue since #74. `:3112` says the CRF media clock is source
   "(2)", an index from before #389.
7. **The compliance matrix.** The 7.2.3 row
   ([`MILAN_COMPLIANCE_MATRIX.md:187`](../reference/MILAN_COMPLIANCE_MATRIX.md)) reads implemented with no
   A2 caveat. The 5.4.2.15/.16 row (`:120`), the 5.3.11.1 row (`:175`) and the
   7.2.2 row (`:186`) restate the #389 set. No row records IEEE 1722-2016 10.8 or
   4.3.5.
8. **A flag label.** `avdecc/aem_descriptors.py:456` emits `clock_source_flags`
   `0x0002` and labels it STREAM_ID. IEEE 1722.1-2021 Table 7-16 puts STREAM_ID
   at bit 15 and LOCAL_ID at bit 14, and the standard numbers bit 0 as the most
   significant, so `0x0002` is LOCAL_ID. Milan v1.2 5.3.3.6 leaves the value
   unimposed, so this is not a conformance defect. The per-AAF sources would
   inherit the value, so the model lane decides it.

## Current state

### Builder and entity model

| Fact | Where |
|---|---|
| Every shipping configuration declares `media_clock_sources: [internal, crf]` | `configs/endstation_ax7101_1x1_tdm8.yaml:128`, `configs/endstation_ax7101_8x8.yaml:146`, `configs/endstation_arty_8ch.yaml:132`, `configs/endstation_arty_4x4.yaml:96`, `configs/endstation_arty_current.yaml:166` |
| `_load_clocking` refuses `input_stream` by name and admits only `internal` and `crf` | `sw/builder/endstation_builder.py:3887-3902` |
| `crf` needs the CRF sink, and the sink needs `crf` | `sw/builder/endstation_builder.py:3956-3971` |
| The CLOCK_SOURCE overlay: INTERNAL at 0 when declared, then the CRF source located on STREAM_INPUT `len(L)`, the sink after the AAF listeners | `sw/builder/endstation_builder.py:5018-5045` (INTERNAL only when declared, `:5034`) |
| `CLOCK_SOURCE_NAMES` has no stream entry, and `_load_names` refuses `names.clock_sources.stream` | `sw/builder/endstation_builder.py:141`, `:3784-3790` |
| Before #389 the order was INTERNAL, one source per AAF listener, then CRF | `sw/builder/endstation_builder.py:4180-4203` at `aea44c071^` |
| The source set is model shape, so a change moves `entity_model_id` (IEEE 1722.1-2021 6.2.2.8) | `sw/builder/endstation_builder.py:3414-3419` |
| A config that prunes the servo may offer only `internal` | `sw/builder/endstation_builder.py:3292-3301` |
| Every Stream Output requires INTERNAL; a configuration without outputs may omit it | `sw/builder/endstation_builder.py:4262-4267` |
| The model consumer knows `internal` and `crf`, and refuses `input_stream` as retired | `avdecc/aem_specs.py:22`, `:35`, `:234-241` |
| One rule gives the RTL its two facts, the count and the CRF index | `avdecc/aem_descriptors.py:428-442` |
| CLOCK_SOURCE descriptor, and a CLOCK_DOMAIN listing the identity permutation, reset selection index 0 | `avdecc/aem_descriptors.py:445-462`, `:464-482` (`:476`); emitted at `avdecc/aem_assemble.py:231-236` |
| Every advertised input format has 6 samples per PDU | `avdecc/aem_descriptors.py:133` |
| The shape header carries `AEM_N_CLKSRC_C` and `AEM_CRF_CLKSRC_C` (`16'hFFFF` when no CRF source) | `sw/builder/endstation_builder.py:2836-2853`; generated `configs/generated/endstation_ax7101_1x1_tdm8/gen/adp_shape_defaults.svh:54-55` |
| The builder's own test asserts two sources and CRF at index 1 on every shipping shape | `sw/builder/test_builder.py:19580-19590` |
| Two gates pin the CRF compare's source text | `scripts/check_gptp_docs.py:114`, `docs/diagrams/timesync_chain.gen.py:49` |
| A saved-state image is refused whole when its `entity_model_id` differs from the running image's | `sw/firmware/milan_baremetal/milan_baremetal.c:634-636`; [`SAVED_STATE_FASTCONNECT.md:638-640`](SAVED_STATE_FASTCONNECT.md), [`SAVED_STATE_MATERIALIZATION.md:1153-1158`](SAVED_STATE_MATERIALIZATION.md) |

### Protocol processor

| Fact | Where |
|---|---|
| SET_CLOCK_SOURCE accepts an index below the located domain's `clock_sources_count`, stores it, marks it for persistence and notifies; otherwise BAD_ARGUMENTS with the current index | `protocol-processor/hdl/aecp/ucode/gen_ucode.py:1410-1419`, `:1433-1440` |
| The list shape the check relies on (L6, identity permutation) | [`07_memory_maps.md:135`](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/blob/b2db3a970cedbbff2f8ba813acb96122c442bc58/docs/architecture/07_memory_maps.md?plain=1#L135) |
| The selection is saved state, D3 record `0x0A` + domain, u16 | [`07_memory_maps.md:343`](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/blob/b2db3a970cedbbff2f8ba813acb96122c442bc58/docs/architecture/07_memory_maps.md?plain=1#L343), [`07_memory_maps.md:479`](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/blob/b2db3a970cedbbff2f8ba813acb96122c442bc58/docs/architecture/07_memory_maps.md?plain=1#L479); REQ-AEM-013 at [`00_MILAN_COMPLIANCE_REVIEW.md:377`](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/blob/b2db3a970cedbbff2f8ba813acb96122c442bc58/docs/00_MILAN_COMPLIANCE_REVIEW.md?plain=1#L377) |
| A restored index is accepted only below the domain's count | the compare at `protocol-processor/hdl/aecp/KL_aecp_nvm_writer.sv:501-503`; the rule stated at `:84-90` |
| Only CLOCK_DOMAIN 0's index is exported to the parent | `protocol-processor/hdl/aecp/KL_aecp_dyn_state.sv:114`, `:352` |
| The 5.3.3.6 paraphrase as a model rule | REQ-MDL-005 at [`00_MILAN_COMPLIANCE_REVIEW.md:420`](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/blob/b2db3a970cedbbff2f8ba813acb96122c442bc58/docs/00_MILAN_COMPLIANCE_REVIEW.md?plain=1#L420) |

### Fabric

The chain has one master per link (the time-synchronization design's
[Media boundary](TIME_SYNC.md#media-boundary)): CRF, then the MMCM servo, then
the physical audio clock and its TDM frame grid, then the grid aligner, then the
packet grid.

| Fact | Where |
|---|---|
| The stored index arrives as `pp_aecp_clk_src_index_w` | `hdl/milan/milan_datapath.sv:704`, `:7529-7535` |
| One registered compare makes `crf_clk_selected_r` (index equals `AEM_CRF_CLKSRC_C`) | `hdl/milan/milan_datapath.sv:1554-1570` |
| CRF receiver: bound by the ACMP sink-1 bind or the CSR lever | `hdl/milan/milan_datapath.sv:5508-5572` (`:5537-5538`) |
| Its `tu_i` takes the parser's `tv` net, because the CRF header carries `tu` where the common header carries `tv` | `hdl/milan/milan_datapath.sv:5530-5534` |
| Its rate is a 256-PDU, 512 ms window of CRF timestamps, in ns per window | `hdl/ieee1722/crf/KL_crf_rx.sv` `rate_o`, `RATE_LOG2_C` |
| Its jump bound is 2,048 ns, derived for a CRF talker inside the local PHC envelope with no arrival jitter | `hdl/ieee1722/crf/KL_crf_rx.sv` `TS_JUMP_NS_C` |
| Its lock: 8 clean PDUs in; 100 ms of silence or an unbind out, each one unlock (#653) | `hdl/ieee1722/crf/KL_crf_rx.sv` `SETTLE_C`, `TOUT_CYC_C`, `w_bind_fall_w` |
| Its rate history restarts on a `tu` edge, a timestamp jump, a sequence gap, the bind edge or silence | `hdl/ieee1722/crf/KL_crf_rx.sv` `rate_break_w`, `rate_valid_o` |
| Its received-`mr` reference is seeded silently by an era's first accepted PDU; the bind edge and the silence re-seed | `hdl/ieee1722/crf/KL_crf_rx.sv` `mr_seeded_r` |
| Servo: frequency only; the error is local rate minus remote rate per 512 ms; CRF_DELTA is not a loop input | `hdl/ieee1722/crf/KL_mmcm_drp_servo.sv` `ew_r`, `u_cmd_r` |
| Servo select is `clk_src_i == crf_src_idx_i` | `hdl/ieee1722/crf/KL_mmcm_drp_servo.sv` `sel_i`; bound at `hdl/milan/milan_datapath.sv:5608-5612` |
| The servo samples the reference rate once per 512 ms window, and runs PI only on a valid rate | `hdl/ieee1722/crf/KL_mmcm_drp_servo.sv` `pp_rate_r`, `pp_run_r` |
| Lock qualification is an error under 1,024 ns per window (2 ppm) for four windows; one window outside drops LOCKED to ACQUIRE | `hdl/ieee1722/crf/KL_mmcm_drp_servo.sv` `LOCK_THR_P`, `LOCK_WIN_P`, `lock_cnt_r` |
| Servo IDLE clears the trim and integrator; HOLDOVER freezes the trim and re-enters ACQUIRE with a two-window skip | `hdl/ieee1722/crf/KL_mmcm_drp_servo.sv` `IDLE_S`, `HOLDOVER_S` |
| Grid aligner and NCO steering engage only on `crf_clk_selected_r` | `hdl/milan/milan_datapath.sv:5733-5748` |
| INTERNAL is a free-running packet grid by a recorded rule, slips accepted | `hdl/milan/milan_datapath.sv:5713-5718`, `hdl/ieee1722/crf/KL_media_grid_align.sv:38-41` |
| The aligner disengages on a dead TDM feed | `hdl/ieee1722/crf/KL_media_grid_align.sv:95-100`, `:257-272` |
| `mr` CRF triggers (disruption, received toggle) are gated on `crf_clk_selected_r` | `hdl/milan/milan_datapath.sv:3108-3156` |
| `mr` source-change trigger: any change of the stored index, every output including the CRF output | `hdl/milan/milan_datapath.sv:3180-3203`, `hdl/ieee1722/avtp/KL_media_clock_restart.sv:211-213`, `:230` |
| A second restart request merges only until the output's first PDU at the adopted level | `hdl/ieee1722/avtp/KL_media_clock_restart.sv:236-246`, `:252`, `:261` |
| #386 render recentre after a settled source change (retired with the setpoint stage by #632) | `hdl/milan/milan_datapath.sv:6079-6126` |
| CLOCK_DOMAIN LOCKED and UNLOCKED count edges of the gPTP clock-validity verdict that `tu` also carries, by a recorded rule | `hdl/milan/milan_datapath.sv:3469-3475`, `:3492` |
| The RX parser hands every matched AVTPDU's listener index, timestamp, `tv`, `tu`, `mr`, sequence number and format header to the fabric | `hdl/milan/milan_datapath.sv:5418-5446` |
| The format header holds AAF's format, `nsr`, `channels_per_frame`, `bit_depth`, `stream_data_length` and `sp`; the common-header `tu` is byte o+3 bit 0 | `hdl/ieee1722/avtp/avtp_stream_parser.sv:165-177` |
| The AAF listener's format check compares the current format's subtype, format, `nsr`, depth and channel count, with `sp` clear (#765), and the frame size, so the samples per PDU (#948) | `fmt_ok_w` in `hdl/ieee1722/avtp/KL_avtp_rx_monitor_ctx.sv` |
| The RX monitor's media-lock ports for an external clock are wired but unused | `hdl/milan/milan_datapath.sv:5858-5865` (#74 ledger item 3) |
| `PCMRX_TS` (`0x6C8`) is stream 0's last accepted timestamp, a CSR snapshot | `last_ts_o` of `hdl/ieee1722/avtp/KL_avtp_rx_monitor_ctx.sv`, `avtprx_last_ts` in `hdl/milan/milan_datapath.sv`, `i_pcmrx_ts` of `hdl/common/csr/milan_csr.sv` |
| CSR words at or above `0x800` read zero unless the read window claims them | `rd_in_window` in `hdl/common/csr/milan_csr.sv` |
| The AAF talker latches its presentation time on the packet grid | `tsw_val_r` in `hdl/ieee1722/aaf/KL_aaf_packetizer.sv` |

### The CRF output's clock (A2)

`KL_crf_tx` divides `clk_audio_i` by 512 and stamps every 96th event
(`hdl/ieee1722/crf/KL_crf_tx.sv` `ev_ns_i`, bound at
`hdl/milan/milan_datapath.sv:5756-5758`). So the CRF output carries the
physical audio clock: 47,999.4893 Hz on the fixed MMCM plan. The AAF talker
stamps on the packet grid, an exact 48,000.0000 Hz at INTERNAL
([Talker capture handoff](TIME_SYNC.md#talker-capture-handoff)). Under CRF
selection the aligner holds the packet grid on the physical grid, so the two
agree. At INTERNAL they are 10.64 ppm apart. That is A2. Since #632 the
divider is retired: `KL_crf_tx` stamps every 96th domain media event, the
instant the AAF talkers stamp too ([Phase alignment](#phase-alignment)).

## Design

### The chain

The design adds one measurement and widens one decode. Everything after the
servo's input is reused unchanged.

```mermaid
flowchart LR
    CRFRX[KL_crf_rx] --> SEL{selected reference}
    METER[AAF clock meter] --> SEL
    SEL --> SERVO[KL_mmcm_drp_servo]
    SERVO --> AUDIO[clk_audio and TDM frame grid]
    AUDIO --> ALIGN[KL_media_grid_align]
    ALIGN --> TICK[packet grid]
    AUDIO --> DOMEV[domain media event]
    DOMEV --> CRFTX[CRF output]
    DOMEV --> AAFTX[AAF talkers]
    TICK --> AAFTX
    DOMEV -. phase .-> SERVO
    CRFRX -. timing points .-> SERVO
```

One master per link still holds: exactly one measurement drives the servo, the
one the selection names. Since #632 the servo also phases the domain media
event to a followed CRF stream's timing points, and both outputs stamp that
event ([Phase alignment](#phase-alignment)).

### Source list and order

Decision D1 is ruled L1, on index stability
([rulings](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5937449258)).
The order is a builder rule. The RTL decodes
the stored index through a generated table
([Selection decode and gating](#selection-decode-and-gating)), so the order
reaches only people and scripts that select a source by its index.

| Option | Order | For | Against |
|---|---|---|---|
| **L1, ruled** | By class: INTERNAL, then CRF, then one source per AAF Stream Input in STREAM_INPUT order. On the five shipping shapes: INTERNAL 0, CRF 1, AAF input k at 2 + k | The CRF index does not depend on the listener count: it is 1 wherever INTERNAL and CRF are both declared, as today. B6's procedure (SET_CLOCK_SOURCE 1), the builder's own check (`sw/builder/test_builder.py:19588`) and the notes that state the index (`sw/litex/milan_soc.py:872-874`, `tb/verilator/mmcm_servo/sim_main.cpp:197`) keep their meaning. Adding or removing AAF listeners moves only the AAF indices. | CLOCK_SOURCE order is not STREAM_INPUT order: the CRF source sits on STREAM_INPUT N but is index 1. No clause asks for either order. |
| L2 | The pre-#389 order: INTERNAL, AAF 0..N-1, then CRF at N + 1 | CLOCK_SOURCE k + 1 sits on STREAM_INPUT k for every stream source, CRF included | CRF's index becomes N + 1: 2 on the 1x1 shape, 9 on the 8x8 shape. Every procedure, script and check that selects CRF by its index becomes shape-dependent. |

**Saved state does not decide it.** Round 1 argued that a saved CRF selection
restores onto CRF under L1 and onto AAF input 0 under L2. That is withdrawn.
The source set is model shape, so this change moves `entity_model_id`
(`sw/builder/endstation_builder.py:3414-3419`), and a saved-state image whose
model id differs is refused whole
(`sw/firmware/milan_baremetal/milan_baremetal.c:634-636`;
[`SAVED_STATE_FASTCONNECT.md:638-640`](SAVED_STATE_FASTCONNECT.md)). The
clock-source restore rule is defence in depth "for a configuration that pins
its id; no shipped configuration does"
([`SAVED_STATE_MATERIALIZATION.md:1153-1158`](SAVED_STATE_MATERIALIZATION.md)).
So no saved selection crosses this update under either order. Within one
image both orders persist the selection the same way (Milan v1.2 5.3.11.1).

**What the update does to saved state.** Each regenerated image moves its
model id once (D6). On first boot each unit refuses its saved image, so none
of its saved records is restored, its clock source included. The domain comes
up on the CLOCK_DOMAIN descriptor's initial index, 0
(`avdecc/aem_descriptors.py:476`), which is INTERNAL on every shipping shape.
The release note says so.

**Shapes without INTERNAL or CRF.** The class order holds on every shape, and
an absent class takes no index. A configuration without outputs may omit
INTERNAL (`sw/builder/endstation_builder.py:4262-4267`), and the overlay emits
INTERNAL only when it is declared (`:5034`). On such a shape CRF is index 0 and
AAF input k is 1 + k. "CRF is index 1" therefore holds where both INTERNAL and
CRF are declared, which all five shipping shapes do.

Under either option the CLOCK_DOMAIN keeps the identity list, so the
processor's range check stays the membership test. The 8x8 shape grows from 2
to 10 sources: 8 more 86-octet CLOCK_SOURCE descriptors and 16 more octets of
CLOCK_DOMAIN. Its shape had 10 sources before #389.

### Measuring an AAF stream's media clock

An AAF talker's media clock is in its presentation times (IEEE 1722-2016 4.3.2:
the presentation time "is also used to recover the stream's media clock").
Milan v1.2 6.2 fixes 6 samples and one timestamp per PDU at 48 kHz, in normal
timestamp mode. So 16 PDUs span 96 samples, exactly the CRF
`timestamp_interval` (Milan v1.2 7.3.2).

Decision D2 is ruled M1, in the
[rulings](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5935520588)'
words "one meter on the selected input keeps one AAF timestamp in 16 and
feeds the existing servo unchanged". Round 2 fixed the meter's input contract
inside it: the supported format, the jump bound and the pick, which keeps the
mean of each 16 rather than one timestamp in 16. Round 3 changed the rate
estimator the pick feeds (D8, [The rate estimator](#the-rate-estimator)). The
[rulings on round 3](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5937449258)
confirm the wording "keeps the mean of each 16", with its rate from D8. Round 4
adds what a lost PDU does ([Lost PDUs](#lost-pdus)). The servo stays
unchanged throughout.

| Option | What | For | Against |
|---|---|---|---|
| M0 | Compare AAF timestamps with the local packet grid and steer the NCO (the #389 option (b) wording) | No new ring | Makes the packet grid a second master beside the aligner, and the audio MMCM does not follow, so the TDM I/O keeps slipping |
| **M1, ruled** | One AAF clock meter, measuring only the selected AAF Stream Input | `KL_crf_rx` stays bit for bit; one ring; the servo sees the units it already takes | A switch between AAF inputs restarts the measurement: 512 ms before the rate is valid under E1, 4.096 s under E8 |
| M2 | One meter per AAF Stream Input | A switch finds a warm rate | 8 rings on the 8x8 shape, for a switch that holds over anyway |
| M3 | Share `KL_crf_rx`'s ring through a source mux | Saves one RAMB18 under E1; nothing under E8, which needs none | Changes the proven CRF receiver and the meaning of `CRF_RATE`, which the bench reads |

#### Where the meter sits and what it reads

It is a new module beside `KL_crf_rx`, on `axis_clk`, with no new clock
crossing. Its input is the parser bundle (`hdl/milan/milan_datapath.sv:5418-5446`),
the tap `KL_crf_rx` uses. `PCMRX_TS` is not usable: it is a stream-0 CSR
snapshot without a per-PDU strobe.

| Field | Net or source | Use |
|---|---|---|
| match and listener index | `avtprx_match` with the followed input's bit of the match vector, `avtprx_vec_w[aaf_follow_idx_r]`; the index is `aaf_follow_idx_r` | the PDU belongs to the followed Stream Input, among every input bound to its stream (#948). The parser's `avtprx_idx`, the highest matching entry, is a diagnostic only |
| `subtype` | `avtprx_subtype` | AAF (`0x02`) |
| `tv` | `avtprx_tv_bit` | set; a clear `tv` means the timestamp is ignored (IEEE 1722-2016 4.4.4.5) |
| `tu` | `avtprx_tu_bit`, byte o+3 bit 0 | history restart on either edge. Not the `tv` net that `KL_crf_rx` takes for the CRF header (`hdl/milan/milan_datapath.sv:5530-5534`): copying that wiring would never see an AAF `tu` edge |
| `mr` | `avtprx_mr_bit` | the received restart |
| `sequence_num` | `avtprx_seq` | the pick, and gap detection |
| `avtp_timestamp` | `avtprx_ts`, 32 bits | the measurement |
| `format`, `nsr`, `channels_per_frame`, `stream_data_length`, `sp` | `avtprx_fsh` (`hdl/ieee1722/avtp/avtp_stream_parser.sv:176-177`; IEEE 1722-2016 7.3, Figure 26) | the supported-format check |

The meter keeps no Milan v1.2 Table 5.6 counter. The Stream Input's counters
stay in the RX monitor.

#### The supported format

The meter consumes only Milan v1.2 6.2's 48 kHz Base format: `format`
INT_32BIT, `nsr` 48 kHz, `sp` clear (normal timestamp mode, a timestamp in
every PDU: IEEE 1722-2016 7.2.4, 7.5), and 6 samples per PDU.

AAF carries no samples-per-PDU field. The meter derives it from the PDU's own
fields: `stream_data_length` must equal 6 x 4 x `channels_per_frame` octets,
with `channels_per_frame` nonzero (IEEE 1722-2016 7.3.3, 7.3.5). Every PDU of a
stream carries the same number of samples (7.3.5), so the check is stable for
a stream. The RX monitor compares the frame size too (#948), but with the bound
input's current format, and its verdict does not reach the meter
(`fmt_ok_w` in `hdl/ieee1722/avtp/KL_avtp_rx_monitor_ctx.sv`), so the meter has
its own check. The two agree on every shipping shape, because every advertised
input format has 6 samples per PDU (`avdecc/aem_descriptors.py:133`).

The number of channels and `bit_depth` are not compared with the Base formats.
Neither changes the media clock: the timestamps and the 6 samples per PDU give
it alone. A stream whose channel count or depth is not the bound input's is
found by the RX monitor's format compare, which checks both (#765).

A PDU outside this format is not consumed. A stream of it never locks the
meter, so the servo holds over rather than following a guess. Refused, and
why:

- other rates: the audio MMCM plan is fixed at 24.576 MHz (see
  [Limits](#limits));
- sparse mode: a timestamp in every eighth PDU only (7.2.4);
- any other sample count at 48 kHz. Under the fixed 16-PDU pick below every
  count stays aligned across the wrap, but the pick spacing is no longer 2 ms.
  A per-format pick of 96 samples, 96 / count PDUs, would keep 2 ms and would
  survive the wrap for 3, 12, 24, 48 and 96 samples per PDU, because 96 / count
  divides 256. For 1, 2, 4, 8, 16 and 32 it would break at every wrap (round-1
  external review's probe). None of them is a Milan base format at 48 kHz, so
  the meter refuses them all rather than carry a per-format divisor.

#### The pick

The meter keeps one value per group of 16 PDUs, the PDUs whose `sequence_num`
modulo 16 runs from 0 to 15. 16 PDUs of 6 samples are 96 samples, 2 ms
nominal. `sequence_num` is 8 bits and wraps from 255 to 0 (IEEE 1722-2016
4.4.4.6). 16 divides 256, so the groups stay aligned across every wrap.

The kept value is the group mean, with `ts_i` the timestamp of the group's
PDU i:

```text
pick = ts_0 + (sum over i = 0..15 of (ts_i - ts_0 - i * 125,000 ns)) / 16
```

125,000 ns is one PDU's 6 samples at 48 kHz, exactly. The arithmetic is exact
modulo 2^32, like the ring's (`hdl/ieee1722/crf/KL_crf_rx.sv` `ts_hist_r`). The
division floors, so each pick is low by less than 1 ns, by an amount that
varies with its group's remainder. A rate difference therefore carries at most
1 ns of it, inside the 1-LSB tolerance of the meter suite's first row. Every
PDU of the group is required. A sequence gap voids the group, and so does any
`|ts_i - ts_0 - i * 125,000|` above the jump bound below. The two voids differ
in what they restart: see [Lost PDUs](#lost-pdus).

| Option | Kept value | For | Against |
|---|---|---|---|
| P1 | The group's first PDU, as round 1 proposed | `KL_crf_rx`'s rule exactly; no adder | Independent per-PDU error reaches the rate whole: under round 2's estimator it fails the servo's lock test; under E8 it passes, with four times the rate noise of P2 |
| **P2, chosen** | The group mean | Independent error falls by a factor of 4 (the square root of 16) in the rate the servo follows; error alternating per PDU cancels | About 80 to 130 LUT more; a lost PDU anywhere in the group voids it, not only a lost first PDU. Under the loss rule an isolated voided group costs nothing ([Lost PDUs](#lost-pdus)) |

#### The timestamp-quality assumption

The meter is designed for AAF presentation times within +/-1,426 ns of an
ideal grid at the talker's own rate. The basis:

- **A talker that follows CRF.** IEEE 1722-2016 10.8, Equation (15): its
  timestamps stay within +/-5.0 % of a sample period of the received CRF timing
  points, +/-1,041.7 ns at 48 kHz. Those timing points carry the CRF talker's
  own error. `KL_crf_rx` assumes under 384 ns for it
  (`hdl/ieee1722/crf/KL_crf_rx.sv` `TS_JUMP_NS_C`). The sum is about 1,426 ns.
- **What a CRF listener must accept.** Equation (16): a listener slaving to CRF
  accepts streams within +/-25 % of a sample period (+/-5,208 ns), and "may
  interpret the stream as invalid" beyond. That bounds tolerance in the CRF
  case only.
- **A talker on its own clock.** No clause bounds the regularity of its
  presentation times. 4.3.2 sets no tolerance, and Milan v1.2 7.4 bounds only
  the oscillator's frequency, +/-50 ppm.
- **Measurement.** This repository holds no measurement of a real talker's AAF
  timestamps. The bench lane measures the reference peer's through the meter's
  status word (see [Bench](#bench)).

#### The jump bound

The spacing of two adjacent picks may stray from 2 ms by at most 4,096 ns. The
bound is derived the way `KL_crf_rx` derives its own (`hdl/ieee1722/crf/KL_crf_rx.sv` `TS_JUMP_NS_C`), with
the 10.8 term in place of the local-PHC assumption:

- two picks, each up to 1,426 ns off the grid: 2,852 ns;
- the rate term over 2 ms at 300 ppm (200 ppm PHC trim and a 100 ppm
  oscillator margin, `:280-292`): 601 ns;
- 3,453 ns in all, rounded up to a power of two: 4,096 ns.

It stays far below one sample period, 20,833 ns. A one-sample step in the
talker's timestamps splits across at most two consecutive group means, one of
which moves by at least half a sample, 10,417 ns, so it is caught. A step below
the bound that the void does not catch enters the rate as a transient. Under
E8 ([The rate estimator](#the-rate-estimator)) that is an eighth of the step
for eight windows.

**The tolerance the two rules give.** The in-group void and the pick spacing
compare with the same 4,096 ns. Two adjacent group means are 2 ms apart within
2J plus the 600 ns rate term, and an in-group deviation is within 2J plus
562.5 ns (15 PDUs at 300 ppm), for error of peak J per timestamp. So the meter
accepts every error shape up to +/-1,748 ns per timestamp at 300 ppm, and up to
+/-2,048 ns at 0 ppm. Correlated error meets the spacing limit first.
Independent error meets the in-group limit, +/-1,766 ns at 300 ppm, first,
because the mean of 16 rarely moves far. The design point, +/-1,426 ns, is
322 ns inside. The round-3 desk model finds the first restarts between
+/-1,740 and +/-1,760 ns for correlated error and between +/-1,760 and
+/-1,800 ns for independent error at 300 ppm, and between +/-2,040 and
+/-2,060 ns at 0 ppm.

| Option | Bound | For | Against |
|---|---|---|---|
| B1 | 2,048 ns, `KL_crf_rx`'s | none beyond reuse | Never validates a talker at the 10.8 limit: round 1's external review drove `KL_crf_rx` at +/-1,041 ns and `rate_valid` never rose |
| **B2, chosen** | 4,096 ns, from 10.8 Equation (15) | Validates the 10.8 talker; still catches a one-sample step | A sub-bound phase step is followed as a transient |
| B3 | 16,384 ns, from Equation (16) | Tolerates any stream a CRF listener must accept | Equation (16) is the CRF domain's acceptance, not a talker bound; a one-sample step against error in the opposite direction comes within reach |

#### The rate estimator

Decision D8 is ruled E8
([rulings](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5937449258)).

**The test the rate must pass.** The servo samples the reference rate once per
512 ms window and subtracts it from its own measurement of the audio clock
over a window: `e = locerr - rate`
(`hdl/ieee1722/crf/KL_mmcm_drp_servo.sv` `pp_rate_r`, `ew_r`). One window with `|e|`
at or above 1,024 ns, 2 ppm, drops LOCKED to ACQUIRE, and LOCKED needs four
clean windows in a row (`:232-233`, `:648`, `:564-568`). Whatever error the
meter's rate carries reaches `e`.

**No estimator over 512 ms can pass it for every error shape.** IEEE 1722-2016
10.8 Equation (15) bounds the size of a talker's timestamp error, not its
shape. Over a span T, a phase ramp of 2J across the span cannot be told from a
rate offset of 2J / T.

- **Any estimator, linear or not: at least J / T.** Given only the data, no
  estimator can tell those two cases apart, so the best it can do is split
  the difference. At J = 1,042 ns and T = 512 ms that is 1,042 ns per
  window, 2.04 ppm, which is already 18 ns above the 2 ppm test.
- **The tight figure is 2J / T.** Error-free data of slope s is consistent
  with every rate from s - 2J / T to s + 2J / T: each pairs with a ramp that
  stays inside +/-J, rising for the lower rate and falling for the upper,
  with the phase offset free. An estimator that splits the difference
  between those two ends is still 2J / T from one of them, 4.07 ppm at
  1,042 ns. The pairwise argument above sees only one end, which is why it
  gives half.
- **Linear estimators.** Every unbiased linear estimator over a span T has a
  worst case of at least 2J / T, because its weights must sum to zero and
  weigh the sample times to one. The two-point difference attains the bound.
  A least-squares slope reaches 3J / T, the worst case being a 2J step at
  mid-span, and helps only error that is independent from sample to sample.

Either figure exceeds the test, so the conclusion does not depend on which
is used. Round 2's two-point difference over 512 ms (E1) therefore fails
correlated error in the 10.8 range. Round 2's "group" shape, alternating per
group, was its best case: the servo's window spans 256 picks, which is even,
so the pattern cancels exactly.

**The servo amplifies what the estimator lets through.** The servo's PI
(`:228-229`: the error shifted right by 1 into the integrator, by 2 for the
proportional term) drives a plant of gain 1 by design, one window late. From
estimator error to `e` the worst-case (l1) gain of that loop is 2.125. For a
two-point difference over N windows of 512 ms, the worst-case `|e|` per
nanosecond of J is:

| N | Span | Open loop (2 / N) | Closed loop | At J = 1,042 ns | At J = 1,426 ns |
|---|---|---|---|---|---|
| 1 (E1) | 512 ms | 2.00 | 4.01 | 4,182 ns | 5,723 ns |
| 4 (E4) | 2,048 ms | 0.50 | 1.02 | 1,058 ns | 1,448 ns |
| 6 | 3,072 ms | 0.33 | 0.70 | 726 ns | 993 ns |
| **8 (E8)** | 4,096 ms | 0.25 | 0.53 | 550 ns | 753 ns |

At a plant gain of 0.8 or 1.2, E8's figure at 1,426 ns is 700 or 890 ns.

**E8, ruled.** The meter's rate becomes a two-point difference over
8 x 256 picks, 4.096 s, in the servo's units:

```text
rate = (P_now - P_8_snapshots_ago - 8 * 512,000,000) >>> 3
```

Every 256 group intervals the meter writes the current pick into an 8-entry
ring and reads, at the same address, the snapshot it overwrites, which is 8
snapshots old: `KL_crf_rx`'s read-old, write-new ring
(`hdl/ieee1722/crf/KL_crf_rx.sv` `ts_hist_r`) at 8 entries instead of 256. The
difference is exact modulo 2^32 as the ring's is, because the deviation stays
far inside +/-2^31 ns. The rate is valid once 2,048 group intervals have passed
since the history last restarted, and it updates every 512 ms; between updates
the servo samples the held value. The intervals and the snapshot points are
counted on the group grid, so a lost PDU moves neither
([Lost PDUs](#lost-pdus)).

- **Bound.** For every error shape within +/-J, the rate is within 2J / 8 of the
  talker's, 357 ns at +/-1,426 ns, and the servo's window error after it locks
  stays under 753 ns. The desk model, which adds +/-20 ns of quantisation to
  the local window, finds at most 773 ns.
- **Area.** The 256-entry block-RAM ring goes, and with it the meter's RAMB18.
  The 8 x 32-bit ring is 256 FF, or about 24 LUT of distributed RAM behind one
  address. A 3-bit index, a 4-bit fill count and a 12-bit group counter, in
  place of a 9-bit fresh count, add a few FF. Against round 2's meter: one
  RAMB18 fewer, about 10 to 30 LUT and under 10 FF more.
- **Latency.** The rate is valid 4.096 s after a history restart, against
  512 ms under E1. It is the mean rate over the last 4.096 s, so it lags a real
  frequency change by about 2 s. In the desk model the servo reads LOCKED
  7.3 s after an ideal talker's first PDU, from the MMCM plan's 10.64 ppm
  offset, against 3.7 s under E1. A history restart holds the servo's trim
  and state for 4.096 s, because the servo runs no PI on an invalid rate
  (`:613-615`). A lost PDU does not cause one ([Lost PDUs](#lost-pdus)).
- **Against the clauses.** No clause sets a media-clock lock time, as both
  round-3 reviews found. The 4.096 s hold after a `tu` edge is consistent with
  Milan v1.2 4.4.2.3, which asks a listener to keep its media clock
  free-wheeling "for an appropriate amount of time" after `tu` resets. It also
  fits Milan v1.2 Annex B.1, which is informative and recommends a holdover
  of at least 5 s across a grandmaster change. The servo holds its trim for as
  long as the rate is invalid, with no time limit, and the hold ends when the
  rate is valid again.
- **What it also buys.** A real talker frequency step reaches `e` at about a
  quarter of its size under E8. The round-4 desk model sweeps the step across
  16 phases of the servo's window. E8 keeps LOCKED at every phase up to 7 ppm,
  leaves it at one phase in 16 at 8 ppm, and at every phase from 8.5 ppm. Under
  E1 the threshold depends on the phase. A 2 ppm step drops LOCKED at one
  phase in 16, when it is aligned with the window boundary (round 3's linear
  figure). It drops at half of them at 2.5 ppm and at all of them from
  3.5 ppm. A sub-bound phase step reaches the rate at an eighth of its size.
- **Residual.** Correlated error beyond the meter's own tolerance, +/-1,748 ns
  at 300 ppm, restarts the history continuously. The rate then never validates,
  and the servo holds its trim and its state; the meter's restart count shows
  it. Loss beyond the loss rule's bound restarts the history too, and costs
  the rate's validity in proportion to how often it comes
  ([Lost PDUs](#lost-pdus)). The bound also assumes a plant gain near 1; at
  1.2 it is 890 ns.

| Option | Estimator | Lock test under every shape of 10.8 size | Area against round 2's meter | Latency to a valid rate |
|---|---|---|---|---|
| E1 | Two-point over 512 ms: round 2, `KL_crf_rx`'s rule | No: worst case 5,723 ns at +/-1,426 ns | none | 512 ms |
| LS1 | Least-squares slope over 512 ms | No: worst case 3J open loop; 1 s and 2 s periodic error fail | one DSP48 and about 100 to 150 LUT of running sums | 512 ms |
| E4 | Two-point over 2,048 ms | Open loop yes (713 ns); closed loop no (1,448 ns) | as E8, with 4 entries | 2,048 ms |
| **E8, ruled** | Two-point over 4,096 ms | Yes: 357 ns open loop, 753 ns closed loop | one RAMB18 fewer, about 10 to 30 LUT more | 4,096 ms |
| L | E1, with the servo's lock rule changed: qualify on the mean of eight windows, or widen the threshold | Yes, if wide enough | small | 512 ms |

L is not recommended. It changes the servo, which D2 keeps unchanged, and
unless it is made per source it also weakens what LOCKED means on the CRF
path.

**The desk model.** The round-3 model applies every rule this page states,
including the within-group void that the round-2 model omitted, and grades
each estimator open loop and in closed loop against the servo's PI (the
round 3 evidence on PR #631). The round-4 model adds PDU loss and the loss
rule; without loss it gives the same figures in every case both models run
(the round 4 evidence on PR #631). It models the rules, not any talker. Each
case runs 120 s. "Windows" is the fraction of 512 ms windows, after the servo first
locks, whose `|e|` is under 1,024 ns; "worst" is the largest `|e|`; "drops"
counts LOCKED-to-ACQUIRE transitions. The worst-case shape holds +/-J over each
512 ms block, with the sign pattern of the loop's impulse response.

| Error, peak per timestamp; 0 ppm unless stated | E1 + P2, round 2 | E8 + P2 |
|---|---|---|
| independent per PDU, +/-1,426 ns, 300 ppm | windows 0.960, worst 1,618 ns, 5 drops | 1.000, worst 197 ns |
| alternating sign per group, +/-1,426 ns | 1.000, worst 137 ns | 1.000, worst 137 ns |
| random sign per group, +/-1,042 ns | 0.286, worst 4,195 ns, 4 drops | 1.000, worst 539 ns |
| random sign per group, +/-1,426 ns, 300 ppm | 0.316, worst 5,694 ns, 6 drops | 1.000, worst 696 ns |
| uniform per group, +/-1,426 ns | 0.380, worst 4,381 ns, 7 drops | 1.000, worst 458 ns |
| 10 ms periodic, +/-1,042 ns | 0.799, 45 drops | 1.000, worst 272 ns |
| 10 ms periodic, +/-1,426 ns | never locks | 1.000, worst 345 ns |
| 1 s periodic, +/-1,426 ns | 0.099, worst 5,703 ns, 5 drops | 1.000, worst 316 ns |
| 2 s periodic, +/-1,426 ns | never locks | 1.000, worst 127 ns |
| worst case for the estimator, +/-1,426 ns | worst 5,736 ns, 3 drops | 1.000, worst 773 ns |
| independent per PDU, +/-2,500 ns | never valid: about 120 groups voided per second | never valid |

E8 has no drop in any row. No row restarts the history except the last. In the
same model E4 drops LOCKED 12 times in 120 s under a random sign per group at
+/-1,426 ns, and LS1 never locks under 2 s periodic error. A one-sample step
(+/-20,833 ns) and a half-sample step restart the history at all 16 group
positions under both estimators, so a real step is still rejected. Sub-bound
steps of 2,000 and 3,000 ns that neither rule catches leave E8 LOCKED, with at
most 432 ns of window error; under E1 they drop LOCKED. Round 2's +/-2,500 ns
row (valid 0.996, windows 0.987) came from a model without the void rule. With
the rule applied the history never validates, as the tolerance above
predicts.

P2 is kept under E8, although the bound does not need it: E8 with P1 passes
every row too. The mean keeps four times less independent error in the rate
the servo turns into recovered-clock wander. Under independent error of
+/-1,426 ns at 0 ppm, the largest open-loop rate error is 104 against 351 ns,
and the largest closed-loop window error `|e|` is 184 against 465 ns.

#### Lost PDUs

The manager chose option (b) of the round-3 external review's second finding
([round 4 assignment](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5938156583),
item 2). An isolated lost PDU voids its own group but does not restart E8's
history.

**What round 3 cost.** Under round 3's rules any lost PDU restarted the
history. The rate needs 2,048 intervals, 32,784 consecutive PDUs, so lost
PDUs that came at least once in every 4.1 s kept it invalid for good. From a
cold start the servo then never left ACQUIRE, and a locked servo held its
trim. Random loss at the same mean rate left it valid about 37 % of the time.

**The clause basis.** IEEE 1722-2016 4.4.4.6: a listener can use
`sequence_num` to detect AVTPDUs lost in transit. 10.1 lists tolerance of lost
packets among CRF's properties, because clocks free-wheel between defined
clock points, and 10.6 lets the media clock free-wheel while CRF timestamps
are lost. No clause sets a loss tolerance for an AAF listener that recovers a
media clock. The rule gives the meter the same property for isolated losses.

**The rule.**

1. **A loss void restarts nothing.** A sequence gap voids the group it falls
   in, whether the PDU was lost or not consumed (a clear `tv`, or another
   format). `KL_crf_rx` restarts its rate on any gap
   (`hdl/ieee1722/crf/KL_crf_rx.sv` `rate_break_w`); the meter keeps its history.
   The deviation check still runs up to the gap. Each PDU is compared with
   the group's PDU 0 as it arrives, so a deviation before the gap restarts
   the history at once, as in a fully received group (rule 2). The PDUs after
   the gap, to the group's end, are neither checked nor used, and a group
   that lost its PDU 0 has no reference and is not checked.
2. **Every other restart stays.** A deviation void (an in-group
   `|ts_i - ts_0 - i * 125,000|` above 4,096 ns), a pick spacing outside
   2 ms +/- 4,096 ns, a `tu` edge, the bind edge, 100 ms of silence, a change
   of the followed listener and entry into AAF following each restart the
   history, as in round 3.
3. **Continuity across the gap is checked.** The next valid pick is compared
   with the last one across k group intervals, k taken from the two groups'
   `sequence_num[7:4]`, modulo 16. k = 1 is rule 2's adjacent check. With one
   voided group between them (k = 2) the spacing must be 4 ms +/- 5,120 ns.
   Every other k restarts the history: k >= 3, two or more voided groups,
   and k = 0, which is 16 group intervals. Longer gaps alias. 17 and 18
   intervals read as k = 1 and 2, and a run of 256 lost PDUs, or a multiple,
   leaves no sequence gap at all. Each then misses k x 2 ms, or a PDU's
   125 us inside its group, by a multiple of 32 ms, so its check fails and
   the history restarts. In the round-5 desk model every run of 2 to 33
   whole lost groups, and of 255, 256, 257 and 512 lost PDUs from a group's
   PDU 0 or its PDU 5, restarts the history once. One lost group restarts
   nothing.
4. **Snapshots stay on the group grid.** The meter counts group intervals
   since the restart, k at a time, and writes a snapshot when the count
   reaches a multiple of 256. When the snapshot group itself is loss-voided,
   the snapshot is the midpoint of its two neighbours,
   `last + ((new - last) >>> 1)` modulo 2^32. The midpoint is exact for any
   constant talker rate; a rate change inside those 4 ms moves it by at most
   1 ns per ppm of change. Its error is the mean of two picks' errors, so it
   is at most J, like a pick's. The rate is valid once the count reaches
   2,048, as before.

A real step is still caught. Inside a fully received group it voids the group
by its deviation, and at a group boundary it fails the pick spacing (rule 2).
In a loss-voided group the deviation check still sees a step between the
group's PDU 0 and its gap (rule 1). The check across the gap sees the whole of
any other step in or beside the voided group: one at its PDU 0, one after the
gap, or one in a group that lost its PDU 0 (rule 3).

**The bound.** A single bound B_k across k group intervals must admit the
design point and still catch a half-sample step:

- 2J + 601k <= B_k, for two picks at J = 1,426 ns plus the 300 ppm rate term
  of 601 ns per 2 ms ([The jump bound](#the-jump-bound));
- B_k < 10,417 - 2J - 601k.

| k | Voided groups between the picks | B_k must lie in | This design |
|---|---|---|---|
| 1 | none | 3,453 to 6,963 ns | 4,096 ns, unchanged |
| 2 | one | 4,054 to 6,362 ns | 5,120 ns |
| 3 | two | 4,655 to 5,761 ns | restart |
| 4 or more | three or more | none | restart |

So no single bound spans three voided groups. One would serve two, but filling
a snapshot inside a two-group gap needs a division by 3, so the design
restarts there: the bound is one voided group at a time. Across one voided
group the meter tolerates +/-1,960 ns per timestamp at 300 ppm and
+/-2,560 ns at 0 ppm. Both exceed the adjacent check's +/-1,748 and
+/-2,048 ns ([The jump bound](#the-jump-bound)), so loss leaves the meter's
tolerance unchanged. The round-4 desk model finds the same edges with one PDU
lost in every 0.3 s.

The value is graded at both edges, with ideal timestamps and the step at the
lost PDU 0 of a group, so that only the check across the gap can see it. At
+300 ppm a +3,900 ns step, the step that picks at -1,950 and +1,950 ns make,
inside the +/-1,960 ns above, lands 5,100 ns from 4 ms and must not restart. At -300 ppm a half-sample step, opposed by picks at
+J before the gap and -J after it, lands 6,365 ns off and must restart. In the
round-5 desk model the first restarts under any bound below 5,100 ns, and the
second escapes any bound from 6,365 ns, so the pair passes only for a bound
from 5,100 to 6,364 ns. k = 1's 4,096 ns fails the first, and 6,400 or
8,192 ns fails the second.

**What it holds under.** The rate stays valid, within E8's bound, and the servo
stays LOCKED, under every loss pattern in which each loss-voided group has two
fully received neighbours. Lost PDUs always meet that, at any phase, when any
two of them share a group or lie at least 32 PDUs (4 ms) apart: up to 250
loss events a second. One lost PDU in 1 s, or in 0.3 s, is far inside. A
filled snapshot errs by at most J, and the fill delays that rate update by one
group, 2 ms. For any sequence of E8 rates whose snapshots each err by at most
J, the servo's window error stays under 2.125 x 2J / 8: 758 ns at
+/-1,426 ns, against 753 ns without fills.

**Beyond the bound.** Two adjacent voided groups restart the history. They
come from a run of 17 or more lost PDUs, a shorter run that crosses a group
boundary, or two losses in adjacent groups. A locked servo then holds its trim
and stays LOCKED through the 4.096 s refill. The invalid rate holds the PI and
the lock count (`hdl/ieee1722/crf/KL_mmcm_drp_servo.sv` `pp_run_r`), and LOCKED
falls only on a lock count of zero (`:567-568`). The rate validates again once
4.096 s pass without such a gap. Gaps that recur within every 4.1 s keep it
invalid for good, as a 2-PDU run across a group boundary once a second does
in the table below.

**Random loss degrades the rate gradually, with no cliff.** Under independent
loss at a rate p per PDU a group is voided with probability
q = 1 - (1 - p)^16. Runs of two or more voided groups begin about 500 q^2
times a second, and exactly 500 q^2 (1 - q), because 500 q^2 counts every
adjacent pair, so a run of three twice. The rate is valid when no such run has
begun in the last 4.096 s, so it is valid about e^(-4.096 x 500 q^2) of the
time. A cold start still locks. LOCKED needs about seven valid windows, three
to converge from the MMCM plan's 10.64 ppm and four to qualify, and an invalid
rate holds the PI and the lock count, so those windows may come from separate
valid stretches. The round-5 desk model ran 32 seeds at each rate, 600 s each
and 1,200 s from 16 lost PDUs a second, with independent error of
+/-1,042 ns:

| Lost PDUs a second (p) | Restarts a second: 500 q^2; model | Rate valid: e^(-4.096 x 500 q^2); model | Cold-start LOCKED: median; middle half; slowest |
|---|---|---|---|
| 0.8 (1e-4) | 0.0013; 0.0011 | 0.995; 0.995 | 7.3 s; 7.3 s; 7.3 s |
| 4 (5e-4) | 0.032; 0.031 | 0.88; 0.88 | 7.3 s; 7.3 to 8.9 s; 15.0 s |
| 8 (1e-3) | 0.126; 0.122 | 0.60; 0.60 | 7.8 s; 7.3 to 11.4 s; 26.3 s |
| 11 (1.4e-3) | 0.246; 0.242 | 0.37; 0.37 | 17.3 s; 10.4 to 26.8 s; 37.0 s |
| 16 (2e-3) | 0.497; 0.482 | 0.13; 0.14 | 29.1 s; 16.0 to 41.1 s; 74.9 s |
| 24 (3e-3) | 1.10; 1.05 | 0.011; 0.015 | 288 s; 159 to 387 s; 968 s |

The model's validity counts the windows from 8.4 s on, after the cold-start
fill. Every seed locked, and no case dropped LOCKED. The approximate formula
is within 0.01 of the model at every rate up to 16 a second. At 24 a second
its 0.011 is below the model's 0.015; the exact run rate gives 0.014. Both
round-4 reviews found the same falloff: 37 to 39 % valid at 11 a second, and a
cold start that locks there. The internal review's median, 18.5 s over 8
seeds, waits for one restart-free stretch long enough for the whole lock. The
servo does not have to, which puts the model's median at 17.3 s. The external
review's single run, locked at 20.6 s, lies inside the model's middle half.

So validity falls smoothly. By the exact rate it is 90 % at about 3.6 lost
PDUs a second, 50 % at 9.4, 10 % at 17 and 1 % at about 25. Round 3's rule
restarted on every lost PDU, so its validity was e^(-4.096 x 8,000 p): 37 % at
one lost PDU in 4.1 s on average (p = 3e-5), and 1 % at 1.1 a second.

The loss table below keeps round 4's single-seed rows at p = 1e-4 and 1e-3,
300 s each. They fit the formula within one run's spread. They had 1 and 41
restarts against 0.38 and 37.2 expected, and validity of 0.98 and 0.55
against 0.98 and 0.59. That expectation counts every window, as those rows
do, so it is the formula times the 0.986 of 300 s that the 4.1 s cold fill
leaves. One 300 s run at p = 1e-3 spreads by about 0.05 across the round-5
seeds.

**The desk model with losses.** The round-4 model runs each case from the
talker's first PDU, for 120 s unless stated, with independent error. The
periodic rows ran at +/-1,042 ns (0 ppm) and at +/-1,426 ns (300 ppm), and the
two agree except where a range is given; the rows that name one amplitude ran
at that one. "Valid" is the fraction of all 512 ms windows with a valid rate.
0.966 is the no-loss figure: the first 4.1 s are the fill. The round-5 model
re-ran this table with the same seeds and rule 1's deviation check up to the
gap, and every row is unchanged (the round 5 evidence on PR #631).

| Loss pattern | Loss rule (b) | Restart on any loss (round 3) |
|---|---|---|
| none | valid 0.966; LOCKED at 7.3 s | the same |
| 1 PDU in 1 s | valid 0.966; 0 restarts; 0 drops; LOCKED at 7.3 s | never valid; never locks |
| 1 PDU in 0.3 s | the same | never valid; never locks |
| 1 PDU in 5 s | the same | valid 0.18; LOCKED at 15.5 s |
| 1 PDU in every snapshot group (every 512 ms) | 234 fills; 0 restarts; worst `\|e\|` 123 to 175 ns | never valid |
| 1 PDU in 32 (every 4 ms) | 29,999 voided groups; 0 restarts; 0 drops | never valid |
| a 2-PDU run inside a group, 1 in 1 s | 0 restarts | never valid |
| a 2-PDU run across a group boundary, 1 in 1 s | beyond the bound: never valid; never locks | the same |
| the same from 20 s on, after the first LOCKED, 60 s at +/-1,426 ns | the rate invalid from 20 s; LOCKED kept, 0 drops; the trim held | not run |
| independent loss, p = 1e-4, 300 s at +/-1,042 ns | valid 0.98; 1 restart; 0 drops | valid 0.02 |
| independent loss, p = 1e-3, 300 s at +/-1,042 ns | valid 0.55; 41 restarts; 0 drops | never valid |

**The error-shape results still hold.** The model re-ran every round-3 shape
(ten shapes, two amplitudes, 0 and 300 ppm) five times: without loss, and with
1 PDU lost in 1 s, in 0.3 s, in every snapshot group and in 32. It added the
worst-case shape at plant gains 0.8 and 1.2, with and without fills: 204 cases
in all. None restarts the history or drops LOCKED, and every window after the
first LOCKED stays under 1,024 ns. Without fills the worst case is unchanged:
773 ns at a plant gain of 1, and 868 ns at 1.2. With every snapshot filled it
falls to 425 ns, because a fill averages two picks. The round-5 model re-ran
the 204 cases, and every figure is unchanged.

**Steps in a loss-voided group.** The round-5 model places the steps as the
step row of the test plan does: at positions 1 to 15 of a group that lost its
PDU 0, and at positions 0 to 14 of one that lost its PDU 15, a one-sample and
a half-sample step of each sign, 120 cases. Each restarts the history exactly
once. 56 restart at the step's PDU, by the deviation check before the gap:
positions 1 to 14 of the second placement. The other 64 restart at the next
valid pick, across the gap. With the check across the gap removed those 64 do
not restart, and LOCKED drops twice in each of them; the 56 still restart.

Round 4's model took the deviation verdict at a group's last PDU, so a
loss-voided group was never checked. Its 64 steps, each in a group that lost
its PDU 15 (its PDU 0 for a step at 15), met only the check across the gap,
and without it none restarted, each case dropping LOCKED twice. Rule 1 now
states the check up to the gap, which is what a compare made as each PDU
arrives does without holding a verdict to the group's end. The other round-4
sections re-run line for line, except five cases beyond the tolerance with
loss. Those are never valid in either model, and restart a little more often
because their partial groups are now checked. The tolerance edges are
unchanged.

**Area.** About 40 to 70 LUT and under 10 FF: k from `sequence_num[7:4]`; a
second spacing and bound (4 ms, 5,120 ns); a group counter that steps by 1 or
2 in place of the fresh count; and the midpoint adder on the ring's write
data. The deviation check up to a gap adds nothing: it is the compare that the
void and the status word's largest deviation already make at each PDU, gated
off after a gap.

The meter counts no loss itself. The Stream Input's SEQ_NUM_MISMATCH and
STREAM_INTERRUPTED (Milan v1.2 Table 5.6) already count it in the RX monitor
([The counters](LISTENER_PATH.md#the-counters)).

#### History, lock, era and outputs

- **History restarts:** `KL_crf_rx`'s rules (`:397-410`) except its
  restart on a sequence gap. They are a `tu` edge, a pick spacing outside
  2 ms +/- 4,096 ns, a group voided by its deviation (before a gap too), the
  bind edge, 100 ms of silence, a change of the followed listener, and entry
  into AAF following. The loss rule adds a gap of two or more voided groups
  (every k other than 1 and 2), and a failed check across a gap
  ([Lost PDUs](#lost-pdus)). Under E8 the rate is valid after 2,048 group
  intervals.
- **Lock:** 8 clean consecutive accepted PDUs in, not counting one that shows
  a gap; 100 ms without one out
  (`hdl/ieee1722/crf/KL_crf_rx.sv` `SETTLE_C`), the AAF media-lock contract
  `KL_crf_rx` mirrors. As there, a sequence gap breaks the settle run before
  lock and does not drop a lock already held (`:576-577`). The servo-with-meter
  and counter rows of the test plan grade the second half: with a held lock
  cleared on a gap, every lost PDU would put the servo in HOLDOVER
  (`hdl/ieee1722/crf/KL_mmcm_drp_servo.sv` `HOLDOVER_S`).
- **Enable.** The meter runs only while `aaf_clk_selected_r` is high. That is
  the one selection gate on its outputs, `mr` pulses included. While it is low
  the meter holds its era reset: no lock, no rate, no pulse.
- **Era and the `mr` seed.** The received-`mr` reference is seeded silently by
  the first accepted PDU of an era, as `KL_crf_rx` seeds its own (`:385`,
  `:593-594`). An era starts at the followed Stream Input's bind edge, after
  100 ms of silence, at every change of the followed listener, and at entry
  into AAF following from INTERNAL or CRF. Each start clears the settle run,
  the history and the seed in one cycle.
- **Lock falls, and which one is a disruption.** Only the meter's own 100 ms
  timeout is a disruption: it drops the lock and pulses `disrupt_p` once,
  as the CRF receiver's timeout drops its lock
  (`hdl/ieee1722/crf/KL_crf_rx.sv` `tout_r`). A change of the followed listener,
  entry into AAF following and exit from it also clear the lock in one cycle,
  because the measurement no longer describes the stream now followed, but
  they pulse nothing. The bind edge clears no lock: an unbind is declared by
  the timeout that follows it. Since #653 `KL_crf_rx` differs here: it drops
  its lock at the unbind and counts that unlock (`:627-631`).
- **Outputs:** `locked`; the rate in ns per 512 ms; `rate_valid`; the one-cycle
  pulses `disrupt_p` and `mr_toggle_p`; a status word with the lock, the rate
  validity, the followed listener and a history-restart count; and the
  largest `|ts_i - ts_0 - i * 125,000|` seen this era (`max_dev_ns_o`). The
  root composes the two into `AAFM_STAT`. The history-restart count and the
  largest deviation are the bench's measurement of a talker's timestamp
  regularity. The largest deviation also holds the talker's rate offset
  across a group: about 190 ns at 100 ppm.

#### Inside the module

`KL_aaf_clock_meter` works in two sequences: three stages for each PDU (S1 to
S3) and six for each complete group (G1 to G6). Four choices in it do not show
in the code:

- **No handshake, but a spacing the parser keeps.** Two consumed PDUs must be
  at least 2 cycles apart, because S2 compares a PDU with the last sequence
  number and the group's reference, which S3 writes for the PDU before. The
  parser fires at most once per frame, and an Ethernet frame has at least 64
  octets, so its pulses are at least 64 / (`TDATA_WIDTH` / 8) cycles apart:
  8 at 64 bits. Two complete groups are 16 PDUs apart, so the stages of two
  groups never overlap.
- **No DSP.** The expected `stream_data_length` is a product with a constant,
  written as shifts and adds. Yosys does not honour the `use_dsp` attribute
  that `KL_media_nco` uses for the same purpose.
- **The group's reference goes through an adder.** The module holds the
  timestamp the next PDU should have, not that of PDU 0. A copy of PDU 0's
  timestamp from one register to another has no logic between them. When the
  placer put the two in different clock regions, that path fell under the
  required hold margin (#927).
- **The snapshot ring has no reset.** It is distributed RAM, read and written
  at one address in the same cycle: the old entry out, the new one in. The fill
  count keeps an entry from use before it is written.

### Selection decode and gating

`media_clk_resolve` (`hdl/milan/milan_datapath.sv:1560-1570`) keeps one
registered decode, now against a generated table rather than one constant. The
builder emits, per CLOCK_SOURCE index, its kind (internal, CRF or AAF) and its
STREAM_INPUT index, from the same rule that emits `AEM_N_CLKSRC_C`. The decode
registers:

- `crf_clk_selected_r`, unchanged in meaning;
- `aaf_clk_selected_r` and the followed listener `aaf_follow_idx_r`;
- `follow_sel_r`, either of the two.

An index without a table entry decodes as no source to follow, as the
`16'hFFFF` fold does today. The processor cannot store such an index anyway.

| Consumer | Today | Proposed |
|---|---|---|
| Servo select (`:5608-5609`) | `clk_src_i == crf_src_idx_i` inside the servo | a one-bit `sel_i` = `follow_sel_r`; the compare leaves the servo |
| Servo reference (`:5610-5612`) | `KL_crf_rx` | `KL_crf_rx` under CRF, the meter under AAF, through one registered mux |
| Servo reference lock | `crf_locked_w` | the selected measurement's lock, held low for one cycle on every change of the followed source (W2) |
| Aligner `sel_i` and NCO enable (`:5740`, `:5748`) | `crf_clk_selected_r` | `follow_sel_r` |
| #386 settle (`:6091-6092`, `:6115`; retired by #632) | `crf_clk_selected_r` | `follow_sel_r` |
| I2S playback `servo_en_i` (`:6153`) | `crf_clk_selected_r` | `follow_sel_r` |
| `mr` CRF triggers (`:3155-3156`) | `crf_clk_selected_r` | unchanged |
| `mr` AAF triggers | none | the meter's `disrupt_p` and `mr_toggle_p`, ORed into the restart request beside the CRF terms; the meter's enable, `aaf_clk_selected_r`, is their one gate (see [`mr`](#mr)) |
| `KL_media_clock_restart` source change (`:3189`) | the stored index | unchanged |

The servo's reference ports are renamed from `crf_*` to `ref_*`, because they
no longer carry only CRF. Its state machine and arithmetic are unchanged.

### Switching sources

Decision D3 is ruled W2.

| Option | Behaviour | For | Against |
|---|---|---|---|
| W1 | Every switch passes through servo IDLE | No servo change beyond the select | IDLE clears the trim (`KL_mmcm_drp_servo.sv` `IDLE_S`): each switch between two streams steps the audio clock back to the bare MMCM plan, then re-runs VERIFY and acquisition from zero |
| **W2, ruled** | A switch between two followed sources keeps `follow_sel_r` high. On every change of the followed source the root presents the reference as unlocked for at least one cycle, so the servo always passes HOLDOVER, trim frozen, into ACQUIRE with its two-window skip and its lock count cleared (`:571-579`) | The existing HOLDOVER path; no trim step; the aligner stays engaged, so the packet grid never re-engages | A switch onto a CRF input that is already locked would otherwise keep LOCKED across the change; the one-cycle presentation is what prevents it, so a test grades it |

Under W2 a switch between two streams is declared by one `mr` toggle, a few
seconds of HOLDOVER and ACQUIRE (about
3 s onto a CRF input, and about 6 s onto an AAF input under E8), and one
[settle recentre](#settle-recentre) 8 servo windows after LOCKED. A
switch onto an AAF input also starts a new meter era: the meter re-locks after
8 PDUs, and under E8 its rate is valid 4.096 s later. The switch leaves no frame slip,
because the fine phase shift steps the audio clock glitch-free and the aligner
holds the packet grid on it. A switch to or from INTERNAL behaves as the CRF
switch does today: servo IDLE and an aligner disengage, or the reverse. Under
A2-a the aligner stays engaged there too. A switch from INTERNAL onto a
followed source is the one that moves a running stream: the servo locks
frequency only, so the phase walks until it locks, and the loopback ring may
slip within the [declared transient](#the-declared-transient) before the
settle recentre.

### Settle recentre

Ruled on #645
([ruling](https://github.com/kebag-logic/milan-fpga/issues/645#issuecomment-5982568394)),
from the diagnosis in
[#645's first STOP](https://github.com/kebag-logic/milan-fpga/issues/645#issuecomment-5982557846).
The loopback ring follows the
[third ruling](https://github.com/kebag-logic/milan-fpga/issues/645#issuecomment-5987852678):
16 entries, with its target derived as (depth + 6) / 2 = 11 events. It
answers #645 and #647.

**Why.** The servo locks frequency only (`KL_mmcm_drp_servo.sv` `u_cmd_r`). A
switch from INTERNAL starts from the INTERNAL-to-source offset, the meter's
E8 rate is valid only 4.1 s after the set, and so the phase of every running
stream walks about 0.24 tick per ppm of that offset before LOCKED (1.43 ticks
at the bench's 5.92 ppm) and a few hundredths after it. The #386 recentre
fired 43 ms after the set, before that walk, and reached the render stage
alone (#632 retired both). The capture crossbar's loopback ring, the one
`SLIP_LB` counts, had no
recentre at all: the beat at INTERNAL parks it within a tick of its empty
edge, and the walk then left it anywhere in (0, 1) tick at LOCKED, where a
late PDU slipped it seconds to tens of seconds later (#645). An aligner
pull-in at INTERNAL, a held serial clock, moved a running stream by the
folded phase step and armed no recentre at all (#647).

**What.** One more recentre per transient. Until #632 it ran beside #386's
at-switch render recentre; #632 retired that one with the setpoint stage,
whose presentation stage places every sample by its timestamp and takes no
recentre ([The listener](#the-listener-each-sample-at-its-presentation-time-632)):

| Term | Value |
|---|---|
| Armed by | a change of the selected CLOCK_SOURCE index; the aligner's re-engagement; at INTERNAL, a listener bind's first PDU, the accepted `tlast` beat that primes the stream's loopback queue ([A bind at INTERNAL](#a-bind-at-internal), bench lane B17); and, while none is pending, an aligner excursion past the two-axis-cycle quiet band outside recovery, which is how a pull-in under a running stream arms it |
| Fires under following | once the servo has read LOCKED for 8 of its 512 ms windows running (196,608 media ticks, 4.096 s, from the servo's own window constant `MCSRV_WIN_LOG2_C`). The PI's phase tail falls about 0.64 a window, so 3 % of what was left at LOCKED is left at the recentre. A build with the servo pruned (`MCSERVO_P` = 0) never reads LOCKED, so there the ceiling fires it |
| Fires at INTERNAL | once the engaged aligner has rested inside both its 1/64-sample settle band and the two-axis-cycle quiet band for 2,048 ticks running, or has remained disengaged for the same 2,048 ticks (no pull to wait out). An excursion while the recentre is pending restarts that run |
| Ceiling | 2^20 media ticks (21.8 s) from the arming, whatever the loops do |
| Reaches | the loopback ring of every stream the capture crossbar keeps (`KL_chan_map_capture` `lb_recentre_i`). Until #632 it also reached the render stage at its next PDU end |
| Loopback target | 11 events at a class-A PDU end in a 16-entry ring: five events of the previous PDU still queued when the next one's first event lands, so that event pops 5 to 6 ticks after it lands. Decided as the stream's next PDU starts, on what its first pair has left: fewer than five holds the missing number of pops, one per walk; five does nothing; more than five drops exactly the excess above five from every pair before its next pop. All pairs act in the same walks, so they stay in lockstep |
| Counted | on the loopback ring neither `SLIP_LB` counter moves: the recentre is the declared discontinuity, not a slip |

**Quiet band and recovery.** The
[recovery ruling](https://github.com/kebag-logic/milan-fpga/issues/645#issuecomment-6010634115)
replaces the former four-settle-band arm. The arm threshold is two axis
cycles: twice the quiet +/-1-cycle excursion. Unlike the 1/64-sample
settling band, it does not scale with the clock frequency. The absolute-error comparator
arms strictly above that threshold. All 128 campaign phases, both offset
signs crossed with four arrival envelopes, must contribute their complete
signed quiet distributions before this choice is accepted; the standing
`quiet_distributions.py` check rejects incomplete data and out-of-band
excursions. Quiet windows are selected by stimulus time, not measured error.

Measured at 6.25 MHz over all 128 phases and their 512 quiet windows,
320,462,699 samples, the quiet error never leaves +/-1 axis cycle, so the
band is exactly twice the largest quiet excursion. In every one of those
runs the standing checks find no settle pulse, excursion arm or pending
settle in a quiet window, and each of the run's three transients gets exactly
one settle recentre. The preserved four-band implementation gives the same
histograms, sample for sample, because the arm does not feed the aligner.

| Axis clock | Quiet band | Use |
|---|---|---|
| 6.25 MHz | +/-320 ns | full arrival-phase campaigns |
| 25 MHz | +/-80 ns | fine-pull boundary and recovery regressions |
| 50 MHz | +/-40 ns | shipping board shapes |
| 100 MHz | +/-20 ns | datapath integration benches |

After every settle action, excursion arming is disabled until the engaged
aligner spends 2,048 consecutive media ticks inside that quiet band.
Disengagement or any out-of-band axis cycle restarts the recovery dwell.
The counter is shared with the pending dwell; source changes and aligner
re-engagement still arm immediately. This prevents the same pull's recovery
undershoot from arming a second action. The controller regression compiles
this production block at all four clock rates and checks the full dwell,
interrupted dwell, reset, source-change priority, disengaged settling and
ceiling. The fine-pull regression checks a +9-axis-cycle peak that crosses a
gradable render-law boundary, while a no-hold leg must never arm.

**Recovery-window residual.** A second INTERNAL pull beginning after the
previous settle action but before this recovery qualification completes is
not guaranteed another recentre. Its resulting loopback shift may persist
(the presentation stage needs no recentre, #632). This exception applies only
to that second pull; an isolated pull gets exactly one action and a pull
starting after re-arm must re-centre the loopback ring. The window is state-qualified, not a fixed timeout: continuing
noise or further pulls can extend it. The evidence records the largest
observed window over the declared stimulus set, not a finite bound for an
arbitrarily disturbed input. The worst observed isolated-pull window is
**0.551148640 s**, across 32 hold/arrival-phase cases at 6.25 MHz and the
seven nonzero fine-hold cases at 25 MHz. It occurs after the 56 us hold at
6.25 MHz. The longest fine-hold window is 0.538336080 s after a 43.29 us
hold. Each completed recovery contains 2,048 uninterrupted quiet ticks;
the minimum quiet dwell itself is 42.667 ms at 48 kHz. There is no finite
worst-case duration if further disturbances prevent that dwell.

`small_pulls.py` starts a second hold 0.10 s after a prior action, inside
its measured 0.409918800 s isolated recovery, and grades the persistent
render-law shift with no second action. Starting the same second hold
1.50 s after the prior action instead must give one new action and restore
the law. The second stimulus is independently checked against the actual
recovery state, so moving it outside the declared window cannot pass the
residual check.
Removing recovery qualification, raising the arm above the +9-cycle pull,
or lowering the quiet band to zero must each fail a named standing check.

Measured in `tb/verilator/follow_ring` at the bench's offsets, the settle
recentre fires 10.75 s after a set from INTERNAL (LOCKED at 6.66 s), 7.04 s
after AAF to CRF and 9.96 s after CRF to AAF, each 4.096 s after LOCKED.
After a 52 us serial-clock hold at INTERNAL it fires once the aligner rests
in its band: 0.85 s after the hold at that suite's 6.25 MHz axis clock. A
switch to INTERNAL arms it too: when the aligner never left the quiet band it
fires once the 2,048-tick INTERNAL dwell ends, and the presentation stage,
which takes none, presents across it (`milan_dp_render` T31).

**Storage and arrival envelope.** The ring holds one class-A PDU plus ten
events of margin. At 1x1 it uses 64 words of 48 bits, up from 32;
at 8x8 it is 512 by 48 bits, still within one RAMB36. Each pair pointer
gains one bit. Synthesis chooses the memory primitive; the vendor area
report records the mapping. The ruled PDU arrival envelope is 0 to 60 us late against
the nominal PDU grid (about 2.9 ticks). Both the empty-side margin and the
full-side margin must remain at least one tick at every campaign phase.
The empty-side measure is the first event's push-to-pop interval; the
full-side measure is the minimum interval from freeing a ring slot to
reusing it for a new push, over every event of each PDU.

**The loopback lane's latency.** The 11-event target puts the loopback
ring's first event 5 to 6 ticks after its PDU lands, three ticks (62.5 us)
later than the former 8-event target. That cost falls on the capture
crossbar's diagnostic loopback, a received stream's channels re-sent by
the DUT's talker. The declared AAF presentation path and the listener's
presentation at the timestamp (#632) are unchanged by it. A bind primes the ring where its first PDU lands; at INTERNAL the
bind's settle recentre centres it ([A bind at INTERNAL](#a-bind-at-internal)).

#### The declared transient

From a switch to its settle recentre the rings may move, and that is
declared as part of the source switch, as #629's fabric item allows: the
servo's pull-in walk (in the loopback ring, and, where it carries a stream's
timestamps across half a period of the frame grid, one counted presentation
slip; until #632 also the at-switch #386 render recentre and the walk in the
render ring), and loopback slips within this bound. Measured in `tb/verilator/follow_ring` at
the bench's 5.92 ppm between the DUT's INTERNAL clock and the followed
talker, with the talker slow or fast, across 16 set phases over one
INTERNAL beat and four arrival lateness models (none, 0 to 5 us uniform,
2 us plus a rare 0 to 24 us tail, and 0 to 60 us uniform): at most 3 frames
slipped from an INTERNAL-to-AAF set to its settle recentre, at most 2
without the tail. The walk accounts for 2 (about 0.24 tick per ppm of
offset, so the bound grows with it); the third is the tail meeting the ring
near its empty edge during the walk. A stream-to-stream switch moves the
ring's phase by hundredths of a tick and slipped nothing before its settle
recentre under any of those arrival models. A slip
counts as before the settle recentre only up to the end of the PDU the
loopback ring decides on; one after that is the recentre's own.

An aligner pull-in at INTERNAL is the same kind of transient, from the hold
to its settle recentre: a pull toward the loopback ring's empty edge slips
it once where the pull is larger than its margin. Measured over 16 feed
phases: none at a 52 us hold (a +0.53-tick pull), and 4 phases slipped once
at a 56 us hold (-0.33 tick). Every phase got exactly one settle recentre,
0.85 s and 0.19 s after the two holds at follow_ring's 6.25 MHz axis clock.
At `milan_dp_render`'s 100 MHz, the integration check waits for the settle
pulse before grading the running stream. Its measured latency is retained
in each run's log: the two-cycle quiet band is narrower in time at that
clock rate, and the recovery trajectory also depends on prior activity.

After an isolated transient's settle recentre nothing moves: no loopback
slip, the loopback ring centred, and the presentation stage on its law,
every sample at its nearest frame with no slip (#632).
The follow_ring campaigns grade this at every phase. A further INTERNAL
pull starting inside recovery has only the narrow residual declared above;
it does not grant a slip allowance to a quiet running stream.

Startup lock and reset reacquisition also arm the settle recentre. Their
recentres are declared discontinuities, under the
[stage-2d ruling](https://github.com/kebag-logic/milan-fpga/issues/645#issuecomment-5990646410),
with the same bound as a source-change recentre. The
[round-2 ruling](https://github.com/kebag-logic/milan-fpga/issues/645#issuecomment-6009543884)
and [span amendment](https://github.com/kebag-logic/milan-fpga/issues/645#issuecomment-6009767440)
require a symmetric, exact action: the loopback ring holds at most five
pops (five repeated sample events), or drops every excess event above five
left before the PDU (up to eleven with depth sixteen). The decision uses the first pair's pre-PDU fill;
every pair takes the same step, and neither `SLIP_LB` counter increments
for that step. This bound describes the recentre itself, separately from
the frequency-pull-in slips measured above.

An ordering check accounts for the exact declared step in each output fed
by that queue, recording its size in events and both slip counters. Its
repeats or drops are consecutive source events and occupy at most two
consecutive output PDUs: the PDU where the action starts and the next one.
Independent talker enable histories give outputs different packet epochs.
Every event outside the declared action remains strictly ordered, including
other events in those PDUs. There is no grace interval. Nonconsecutive
actions, a third affected PDU, any extra repeat or gap, and a step larger
than declared must fail. The zero-glitch run in #396 grades steady state outside these
declared startup, reset and source-change events; it does not turn a
recentre into a steady-state slip allowance.

**Why sixteen entries.** The former eight-entry ring had only about three
ticks of combined early and late headroom. At the fixed target of eight,
0 to 5 us uniform lateness caused four drops after 48 settle decisions:
a late decision PDU left too little space for the next, earlier one.
Sixteen entries with the derived target provide about five ticks on each
side before arrival variation. The acceptance campaigns cover sixteen
switch phases with no lateness, uniform 0 to 5 us, uniform 0 to 2 us plus
a probability 1e-4 tail of 0 to 24 us, and uniform 0 to 60 us. They require
zero slips from the decision PDU's end and at least one tick of margin on
both sides. INTERNAL pull-in campaigns retain the same zero-slip bar.
A 64-PDU reference window was rejected by the ruling: it delays the
loopback action by about 8 ms and establishes no arrival bound.

#### A bind at INTERNAL

Ruled on #645
([design round](https://github.com/kebag-logic/milan-fpga/issues/645#issuecomment-6187595500)),
from bench lane B17 ([PR #741](https://github.com/kebag-logic/milan-fpga/pull/741),
[its report](https://github.com/kebag-logic/milan-fpga/issues/645#issuecomment-6187529947)).

**What B17 measured.** On the dev `5603c353` image the DUT was on INTERNAL
and the reference peer followed the DUT's CRF, so the two clocks were within
0.0017 ppm. Each of 10 binds of the peer's AAF talker to the DUT's
STREAM_INPUT 0 slipped the loopback ring one frame (`SLIP_LB` +2 dups), 0.07
to 5.67 s after the bind. Each slip fell at the bind's first burst of PDUs
more than 20 us late, peaking at 24.6 to 29.3 us. B17's reader lists only
PDUs more than 10 us late, and it listed none before that burst. The 10 to
23 later bursts, up to 30.3 us, slipped nothing.

**Why.** A bound stream's first PDU primes its loopback queue where it lands
(`KL_chan_map_capture`, PRIME). Pops start at the first media tick after its
accepted `tlast`, so a PDU's first event pops less than about a tick after it
lands, by a margin the arrival phase sets. At INTERNAL nothing armed the
settle recentre at a bind, so the ring kept that margin until a burst later
than it arrived. The dup it caused moved the ring a tick further from its
empty edge, which is why no later burst slipped it again. B17's cycle 5
bounds the margin its bind primed from both sides (its `c05.json`): below
24.565 us, the peak of the first burst, which slipped the ring; and above
30.260 - 20.833 = 9.427 us, since that slip moved the ring one tick off its
empty edge and the cycle's 30.260 us later burst then slipped nothing. The
other nine cycles are consistent with that window: each one's own later
burst bounds its margin above 6.74 to 9.24 us, and its first burst peaked
at 24.97 to 29.31 us. That B17 listed no PDU more than 10 us late before a
first burst bounds nothing: the listing has a 10 us threshold.

**The arm.** Each LOOP stream waits from its bind's rise (`KL_stream_table`
`bind_rise_o`) for its first accepted `tlast` beat, the beat that primes its
queue. At INTERNAL that beat arms the settle recentre (`milan_datapath.sv`
`settle_bind_arm_w`), which fires by the unchanged "Fires at INTERNAL" rule:
2,048 settled or disengaged ticks (42.7 ms) after the beat, with the 21.8 s
ceiling. The ring acts at the stream's next PDU, holding up to five pops:
the declared discontinuity of the bind, counted in `recentres_o` and not in
`SLIP_LB`. An unbind before the first PDU ends the wait with no arm. A later
PDU, another stream's PDU, or a PDU with no bind before it arms nothing, and
a shape without the loopback lane (`LOOPBACK_P` = 0, as the shipping 8x8
shape builds) has no arm. The arm is the first PDU, not the bind's rise:
B17's first PDUs came 7.9 to 163.5 ms after the bind's command, and a
recentre 42.7 ms after the rise would find the queue unprimed, which ignores
it.

**Under following nothing changes.** There the beat ends the wait and arms
nothing; the switch rules alone arm the settle recentre. A bind under
following therefore still primes the ring where its first PDU lands, and
nothing centres it until the next settle recentre. In `follow_ring` under
CRF following, B17's cycle-5 burst slips such a ring one frame, as a bind at
INTERNAL did before this arm. This is a limit of the ruled scope, stated
here; it is not declared as bounded behaviour.

**Every stream takes it.** The settle recentre is one pulse to every
stream's loopback queues (and, until #632, to the render stage). On a shape
with more than one
listener stream and the loopback lane, a bind at INTERNAL therefore also
recentres the other running streams: a ring at its target moves nothing,
and one that has drifted takes the declared step. The shipping 1x1 TDM8
shape has one listener stream.

**Measured in `follow_ring`, before #632.** These figures are the
measurement taken when the settle pulse also recentred the #386 render stage,
kept as the record of the arm's effect on the ring; they are not re-taken.
Since #632 the render stage takes no recentre, and the harness grades, per
bind, one settle recentre on the LOOP queue, no loopback slip after it, and
the presentation stage on its law across it (`sweep.py` `bind`). The bind
case replays B17's cycles: the first
PDU's delay after the bind, the first burst's time after that PDU and its
peak, then the largest later burst. A burst's later PDUs each arrive
1.538 us less late, the mean slope of B17's ten first bursts. `sweep-bind`
runs all ten cycles with the first PDU at 16 phases across one media tick,
without lateness and with uniform 0 to 5 us (B17's lateness p99.9 was 4.4 to
6.1 us): 320 binds. 177 of them prime the ring inside B17's window, 9.427
to 24.565 us, over the whole interval the harness measures before the ring
acts.

- **Without the arm** (dev `f6260253`'s datapath): each of the 177 in-window
  binds slips the ring exactly one frame, at its first burst, as at the bench.
  The 143 binds outside the window slip too: 43 one frame, 99 two frames, and
  one a frame and a pair.
- **With it:** every one of the 320 binds gets one arm at its first PDU, one
  settle recentre 2,047.0 to 2,048.0 ticks later and one counted render
  recentre (the #386 stage's, before #632), and no bind slips the ring after
  it acts. The 177 in-window binds
  move neither `SLIP_LB` counter. After the recentre the ring's empty-side
  margin is at least 3.48 ticks and its full-side margin at least 4.88.
- **The arming window.** For the 42.7 ms between the arm and the firing the
  ring keeps its primed margin, and the arm changes nothing there: every slip
  in it below is the same, to the microsecond, on dev's datapath, so it is
  pre-existing on dev and the arm does not remove it.
  - *Out of the window.* In `sweep-bind`, 6 of the 143 out-of-window binds
    slip one frame, 0.13 to 2.13 ms after the first PDU, all with 0 to 5 us
    of lateness at phases 0.8125 and 0.875, which prime the ring nearest its
    empty edge (3.8 and 2.6 us without lateness). The 16-phase grid
    understates it. On 32 phases with 0 to 5 us of lateness, 19 of 169
    out-of-window binds slip one frame, at four phases, 0.78125 to 0.875, up
    to 2.50 ms after the first PDU. On 128 phases of cycle 7, with and without
    lateness, 6 of 116 do, up to 2.88 ms after it.
  - *In the window.* An in-window bind can take a one-pair dup (`SLIP_LB`
    +1 dup, half a frame) 0.13 to 0.25 ms after its first PDU. On 32 phases
    with 0 to 5 us of lateness that is 1 of 151 in-window binds (cycle 7 at
    phase 0.84375). On 128 phases of cycle 7 it is 2 of 140 (phases 0.890625
    and 0.9296875, 0 to 5 us). `sweep-bind`'s 16 phases include none of them.
    [#743](https://github.com/kebag-logic/milan-fpga/issues/743) owns its
    mechanism.

  The primed margin of every out-of-window bind that slipped dipped to
  3.52 us or less, against the 9.427 us B17's cycle 5 supports. The three
  in-window dups came at margins of 17.44 us and more, well inside B17's
  window. These are limits of the ruled firing rule, stated here and not
  declared.

### Lock loss, holdover and restart

The same rules apply to either kind of followed source.

1. **Loss.** The selected measurement's `locked` falls after 100 ms with no
   accepted PDU: the stream stopped, was unbound or STOPPED, or was rejected.
   A followed CRF input's lock falls at the unbind itself, counting one
   MEDIA_UNLOCKED (#653); a followed AAF input's meter lock still falls at its
   own 100 ms timeout. HOLDOVER and the restart request follow either fall.
2. **Holdover.** The servo enters HOLDOVER: the trim is frozen and the audio
   clock keeps the last followed rate (`KL_mmcm_drp_servo.sv` `HOLDOVER_S`). While
   the TDM feed is live, the aligner keeps the packet grid on the physical
   grid. On a dead feed its watchdog disengages it and the packet grid
   free-runs (`KL_media_grid_align.sv:95-100`). Holdover lasts until the
   stream returns or the selection changes. There is no timeout and no
   fallback: the selected index and GET_CLOCK_SOURCE are unchanged. That is
   this design's choice under (b); Milan requires it only while a controller
   holds the lock (5.4.2.15).
3. **Declared.** One `mr` toggle on every output; the Stream Input's
   MEDIA_UNLOCKED; and the CLOCK_DOMAIN's UNLOCKED, under D5's ruled C1, as
   the servo leaves LOCKED.
4. **Restart.** The stream returns. The measurement locks after 8 PDUs, and its
   rate is valid 512 ms later for CRF and 4.096 s later for AAF under E8. The
   servo re-enters ACQUIRE with its two-window
   skip, and reads LOCKED after four windows within 2 ppm
   (`KL_mmcm_drp_servo.sv` `LOCK_WIN_P`). Each disruption toggles once. The
   return of a followed AAF stream raises no second toggle. The return of a
   followed CRF stream raises one at the sink's re-lock (#761), because the
   media clock's source changes from holdover back to the CRF (4.4.4.3).

### Uncertain time

Added for [#1335](https://github.com/kebag-logic/milan-fpga/issues/1335), from
its approved design. It replaces what the sections above say about a `tu` edge
and about our own `tu` while a stream is followed.

**Why.** The talker stamps its media clock in its own PTP time. The end
station measures its audio clock in its own. While the two times differ, for
example because one of them has a new grandmaster and the other has not,
following brings their difference into the sound. So the end station stops
following for that time, and keeps what it has.

**The rule.**

1. **Uncertain** is: the followed stream's `tu` is 1, or our own verdict is 1.
   Our own verdict is 1 without a grandmaster, and for 2 s after each
   discontinuity: another grandmaster, or a clock that was set or stepped. A
   talker's `tu` is the same verdict (IEEE 1722-2016 4.4.4.7, Milan v1.2
   4.3.5.2).
2. **Only a change counts.** What was already 1 when the servo locked does not
   count until it falls, and the fall counts once. So a talker that always
   sends `tu`, and a build without a grandmaster, can be followed.
3. **A hold starts only from LOCKED,** at an uncertain moment that counts. It
   ends 5 s after the last one. Before the lock nothing is held, so a lock
   takes no longer than without the rule (Milan v1.2 4.4.2.3; the 5 s are
   those of Annex B.1.2).
4. **In a hold the trim is frozen and the lock stays.** No rate and no phase
   is taken from the stream (IEEE 1722-2016 4.4.4.7 NOTE and 10.7 NOTE 2).
5. **In a hold, and for each PDU with `tu` 1, the presentation counts.** The
   PDU starts on the frame after the stream's last one, further by the frames
   of the PDUs that `sequence_num` shows as lost. Its timestamp is used only
   if the stream has no last frame (Milan v1.2 Annex B.1, "without loss of
   audio samples"). So a stream only moves forward, and never over samples
   that still wait. Three places are none:

   | What the count gives | What happens | What it costs |
   |---|---|---|
   | More than 80 lost PDUs, 10 ms: the interruption time | The number is taken for a repeat or a late PDU. The PDU is dropped and does not move the stream | The PDU; for a real repeat, nothing |
   | A frame beyond the queue | This PDU is dropped and counts as too early. The next one goes after the last frame, if it fits | The PDU, 6 frames |
   | A frame so near that it could be read before its samples are there | The queue has run empty. The stream starts again at the queue's normal depth, 1 ms | One slip |

   The last frame is known for 256 frames after its samples have played, 5.3 ms
   at 48 kHz: two lengths of the queue. So a repeated PDU does not play again
   when the queue is empty. A new binding forgets the last frame at once.

   So a loss is counted while the last frame is known. That is the time that
   still waits in the queue and 5.3 ms: about 57 PDUs in one piece where 2 ms
   wait. After a longer loss the stream starts again.

   A lost PDU counts as 6 frames at 48 kHz, the length of a class A PDU. A
   talker with PDUs of another length is placed wrong by the difference, for
   each lost PDU and without a counted slip.
6. **Return.** The servo goes on from its held trim with the meter's next
   valid rate. PDUs go by their timestamps again. That is no slip if both
   ways give the same frame, and one if they do not. A stream that started
   again in the hold stands at 1 ms, and its timestamps mostly ask for 2 ms. So
   a new start in a hold costs a second slip at the return.
7. **A hold of 15 s is a lost reference,** also one that would end at that
   moment. It counts one UNLOCKED of the clock domain. Each hold is timed
   alone. The trim stays frozen and the presentation goes on counting. It ends
   5 s after the last uncertain moment, through a new lock.
8. **Who is grandmaster plays no part.** The end station holds in the same way
   when it is the grandmaster itself.

```mermaid
stateDiagram-v2
    [*] --> FREE
    FREE --> FOLLOW: the servo locks
    FOLLOW --> HOLD: an uncertain moment that counts
    HOLD --> FOLLOW: 5 s after the last one
    HOLD --> LOST: 15 s in HOLD
    LOST --> FREE: 5 s after the last one
    FOLLOW --> FREE: the stream stops, or the servo gives up
    HOLD --> FREE: the stream stops, or the servo gives up
```

**The parts.**

| Part | Module | What it does |
|---|---|---|
| Our own verdict | `KL_ptp_clock_validity` | 2 to 2.25 s of `tu` after a discontinuity. It also gives the quarter-second tick |
| The hold | `KL_media_clock_hold` | The states above, counted in quarters of a second: 5 to 5.25 s, and 15 to 15.25 s |
| The servo's inputs | `milan_datapath` | No valid rate in a hold, and without one the servo corrects no phase; no reference in LOST |
| The count | `KL_render_queue` | Point 5, for each stream on its own. A dropped repeat counts in `untimed_o`, which no register shows. A PDU beyond the queue counts in `early_o`, and a controller sees it in `RENDER_STAT[31:16]` |
| The lock | `milan_datapath` | While a stream is followed, the clock domain is locked if the servo is. Otherwise it is locked if our own time is certain |

**One point changed after the approval.** The approved rule sent every place
outside the queue to the normal depth. For a place beyond the queue that was a
jump back, over samples that still waited. When a PDU was lost after the jump,
old sound played in its place. Now that one PDU is dropped. It costs 6 frames,
and nothing old plays.

This costs more often where the two times drift apart and nobody says so. At
40 ppm, 115 frames in a minute do not fit. The bench's row `tu-first-apart`
shows both ways for one minute:

| | Approved point | Now |
|---|---|---|
| Faults in the sound | 2 | 14 |
| Size of each | 75 frames, 1.6 ms | 6 frames, 0.125 ms |
| Together | 150 frames | 84 frames |

An eighth of a millisecond is missing each time. That is a click, which a steady
tone can make audible. Nobody has listened to it yet.

**After a PDU beyond the queue the stream comes back to its last frame.** The
dropped PDU leaves its number, but not its frame. So the PDU with the next
number has its place directly after the last frame. It is dropped too if it
does not fit there: PDUs that come in a burst can be lost one after the other.
The last frame stands still while the reader goes on, one frame each time. So
there is room again within 7 frames, about the time of one PDU.

**A talker that starts again** without a new binding begins with any
`sequence_num`. While the last frame is known, that number can look like a
repeat or like a loss.

- Like a repeat: its PDUs are dropped until one of two things happens. Either a
  number comes that is higher than the last one: after 50, a talker that starts
  again with 45 loses six PDUs, and its 51 plays. Or the last frame is
  forgotten. That takes about 8 ms at most: up to 128 frames that still wait in
  the queue, and 256 after them. Where 2 ms wait it is 57 PDUs, 7.1 ms.
- Like a loss: it plays, or its first PDU is dropped and the second plays.

A talker that sends its last second again looks the same. The repeats are
dropped until the last frame is forgotten. Then the rest of that second plays, because nothing
tells it from a new start.

**What it does not do.**

- A stream whose `tu` stays 1 for good after a lock ends in LOST. Its last
  rate is kept. A new bind follows it again, by point 2.
- A talker that sets `tu` again and again can end in LOST too. A hold ends only
  with 21 quarters in one piece without an uncertain moment. The quarters run
  freely, so those take 5 to 5.25 s. What decides is how long `tu` is 0, not how
  far apart its starts are: 250 ms of `tu` every 5.1 s leave 4.85 s, and the
  lock falls after 15 s.
- If `tu` is 0 for 5.25 s or more each time, each hold ends before the next one
  starts. Then none of them reaches 15 s, unless `tu` itself is 1 for so long,
  and the lock stays.
- If the two times still differ after the hold, the end station follows the
  timestamps. LATE_TIMESTAMP and EARLY_TIMESTAMP show it.
- In a hold these two counters still judge the timestamp. So they can rise
  while the sound is right.
- With INTERNAL as the clock source there is no hold. A stream whose PDUs carry
  no `tu` then goes by its timestamps, also while our own time is uncertain.
- A stream that stops for 100 ms, or a new clock source, ends the hold at once.
  The servo then locks again, by a time that can still be uncertain.
- Our own talkers send `tu` for 2 to 2.25 s after a discontinuity. Annex B.1.1
  names 0.25 s, which this project reads as the least time
  ([the reason](GM_LOSS_RECOVERY.md)).
- The state and its reason are not in a register yet
  ([#1366](https://github.com/kebag-logic/milan-fpga/issues/1366)).
- The Stream Input does not count a lost hold in MEDIA_UNLOCKED yet
  ([#1367](https://github.com/kebag-logic/milan-fpga/issues/1367)).
- By timestamps, a stream can still go back, over samples that wait. There are
  two causes. The talker's time goes back. Or a hold ends, and the timestamps
  name an earlier place than the count did: our time ended ahead of the
  talker's, or the talker left out numbers in the hold without losing a PDU. A
  PDU that is lost right after it can then leave old samples to play
  ([#1369](https://github.com/kebag-logic/milan-fpga/issues/1369)).

**How to change it.** The two times are parameters of `KL_media_clock_hold`,
the 2 s one of `KL_ptp_clock_validity`, and the 80 PDUs a constant of
`KL_render_queue`. The table of cases is
[`tb/verilator/clock_hold`](../../tb/verilator/clock_hold/README.md); each of
the points 1 to 7 has a planted defect there that a named row refuses.

### `mr`

- **A source change** toggles every output's `mr` once, through the existing
  edge on the stored index (`KL_media_clock_restart.sv:236`). That includes the
  CRF output, which is a CRF talker for 10.4.3.
- **A followed CRF stream** keeps its disruption and received-toggle triggers,
  and since #761 the sink's re-lock requests one restart too: the media clock
  moves from holdover back onto the CRF, a change of its source (4.4.4.3).
- **A followed AAF stream** gains the same two, from the meter: `disrupt_p`,
  when its own 100 ms timeout drops its lock, and `mr_toggle_p`, a toggle of
  its received `mr`. A source that is not followed is ignored (4.4.4.3 and
  10.4.3, last paragraphs): the meter runs only while an AAF source is
  selected, and measures only that one.
- **One request per switch, by construction.** A switch is declared by the
  source-change edge alone. The meter's era start at the switch, and its exit
  when AAF following ends, clear its lock with no `disrupt_p`, because only
  its timeout pulses it. Its new `mr` seed is taken silently from the new
  input's first PDU. So nothing but the source change requests a restart on a
  switch.

  How much this matters depends on when the second request would land. A
  request merges while an output's adopted level has not yet been carried by
  a reported PDU (`KL_media_clock_restart.sv:236-246`). Per output, that
  window ends with the first PDU launched after the switch: within one AAF
  period, 125 us, plus its launch-to-report time on an AAF output, and within
  one CRF period, 2 ms, on the CRF output.
  - Were the lock clear at the switch to pulse `disrupt_p`, its request would
    land a few cycles after the source-change edge. That is inside every
    output's window, because a PDU launched after the switch cannot be
    reported within a few cycles, so it merges and the wire cannot show it.
    The rule is still kept, because the request is wrong, and the test plan
    grades it where it is visible.
  - A stale seed's echo lands at the new input's first accepted PDU. With the
    new talker already streaming that is within 125 us, inside some outputs'
    windows and after others'. With a talker that starts later it lands after
    every window, and each output puts a second toggle on the wire after its
    8-PDU hold.
  - A 100 ms lock fall lands after every window. It is a real disruption, and
    its toggle is the declared one.
- **Merging.** A loss of the followed stream and a SET_CLOCK_SOURCE in the
  same moment still merge into one toggle per output (#387).

### The CRF output and A2

**Under following, this design fixes A2, while the TDM feed is live.** With
either kind of stream source selected, the servo carries the followed rate into
the physical clock and the aligner holds the packet grid on it. The CRF output
and the AAF streams are then one clock. B6's case B CRF shows it for CRF:
`SLIP_TDM` stayed static. AAF following inherits the same chain. On a dead TDM
feed the aligner disengages (`KL_media_grid_align.sv:95-100`) and the packet
grid free-runs, as at INTERNAL today. Since #632 both outputs stamp the domain
media event, so they are one grid as well as one clock, whatever the packet
grid's phase ([Phase alignment](#phase-alignment)).

**At INTERNAL, the owner decided A2-a** (D4,
[decision](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5937643550)).
The grid aligner is engaged at INTERNAL too whenever the TDM feed is live, so
the CRF output, the AAF streams and the TDM I/O are one clock in every mode.
This reverses the recorded INTERNAL free-run rule and #74's "preserve clean
INTERNAL free-running" item for the grid. It is implemented in this issue's
fabric lane. Its INTERNAL accuracy is a known risk (see [Limits](#limits)).

| Option | Change | For | Against |
|---|---|---|---|
| **A2-a, decided by the owner** | Engage the aligner at INTERNAL too, whenever the TDM feed is live | One clock in every mode: the CRF output, the AAF streams and the TDM I/O agree, and the INTERNAL beat goes away | Reverses the recorded INTERNAL free-run rule (`hdl/milan/milan_datapath.sv:5713-5718`). INTERNAL then runs at the MMCM plan, 10.64 ppm under nominal (plan A), plus the board oscillator's own error: inside Milan v1.2 7.4's +/-50 ppm only for an oscillator grade of +/-39 ppm or better. Tests that pin the INTERNAL free run change. |
| A2-b | Stamp the CRF output from the packet grid, every 96 ticks | Keeps the free-run rule | The TDM I/O still beats against both outputs. `KL_crf_tx` loses its physical event source. |
| A2-c | A2-a, plus a fixed open-loop trim of the MMCM by the plan's 10.64 ppm at INTERNAL | Puts INTERNAL on nominal against the board oscillator | Adds a servo mode, and the aligner is still needed |
| A2-0 | Leave INTERNAL as it is | No change | A2 stays at INTERNAL, tracked on #74 |

A2-a costs a gate, in this issue's fabric lane.

### CLOCK_DOMAIN LOCKED and UNLOCKED

Decision D5 is ruled C1, together with E8
([rulings](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5937449258)).
UNLOCKED counts while the followed source's servo is not LOCKED. The ruling
reverses the 2026-08-14 rule that the counters follow `tu`, which was written
before CRF selection existed.

Since #1335 `tu` has no part in the level while a stream is followed: a short
uncertainty is a hold, and a hold keeps the lock
([Uncertain time](#uncertain-time)). At INTERNAL the level is `~tu` as before.
The text below is the decision as it was made.

**The recorded rule.** The domain's LOCKED and UNLOCKED count edges of
`~clkv_tu_w`, the gPTP clock-validity verdict that the `tu` bit also stamps into
every AVTPDU (`hdl/milan/milan_datapath.sv:3469-3475`, `:3492`). The reason
given there was "One clock-validity authority, two views; a LOCKED count that
disagreed with the tu bit on the wire would be two answers to one question".
Milan v1.2 5.3.11.2 leaves "locked" to the manufacturer, so the rule is
conformant. The rule was written on 2026-08-14 (commit `c947acd8d`, VERSION
0x0047). The stored clock source first reached the media plane on 2026-09-02
(commit `c92159ac9`, #74); until then the root held the CRF selection at zero.
So when the rule was written the media clock was always INTERNAL, and its
validity and gPTP validity were one question. Under the rule, a followed
source in holdover reads LOCKED.

| Option | Locked level | For | Against |
|---|---|---|---|
| C0 | `~tu`, unchanged | One authority; the rule stands; no counter moves on a servo excursion | Holdover, and a following that never converges, both read LOCKED. The loss shows only in the Stream Input's MEDIA_UNLOCKED (Milan v1.2 Table 5.6) and in the servo status word `MCSRV_STAT` (`0x8F8`). |
| **C1, ruled (with E8)** | `~tu`, and either INTERNAL selected or the servo in LOCKED | Counts what Table 5.7 names, "the media clock used in the Clock Domain", while following: LOCKED means frequency lock to the source. Equal to C0 at INTERNAL. | **Reverses the recorded rule while following:** during holdover the wire's `tu` reads 0 while the domain counts UNLOCKED. The counters also move when the servo drops from LOCKED to ACQUIRE on one window outside 2 ppm (`KL_mmcm_drp_servo.sv` `lock_cnt_r`). Under E8 a talker inside the design assumption never causes that; it takes error beyond the assumption or a talker frequency step above about 8 ppm. Under E1, correlated error inside 10.8 causes it: 45 drops in 120 s in the desk model's 10 ms periodic row. LOCKED returns late, about 7 s after a return under E8. |
| C2, not taken (the choice had D8 kept E1) | `~tu`, and either INTERNAL selected or the reference lock the servo sees: the followed measurement's lock (8 PDUs in, 100 ms out), held low one cycle at a switch | Counts the followed stream's loss and return exactly, and one pair per switch; never moves on a servo excursion; LOCKED returns 8 PDUs after a return | Reverses the rule the same way. Reads LOCKED while the servo is still acquiring, and when a following never converges. |
| C3, not recommended | Keep one authority by also raising `tu` while a followed source is not locked | One level for both views | Widens `tu` beyond IEEE 1722-2016 4.4.4.7, which is about gPTP discontinuities, and tells every listener of this entity's streams to stop recovering its media clock (4.4.4.7 NOTE) |

**Why C1's reversal is acceptable.** Once the domain can follow a stream, "is
gPTP time valid" and "is the media clock locked to its source" are two
questions. The `tu` bit keeps answering the first, which is its 4.4.4.7
meaning. Table 5.7 asks the second. C1 still counts edges of one registered
level, so the 5.3.11.2 invariant stays structural. Under C1 the banner at
`:3469-3475` is rewritten to say this, and the test plan grades the counters.

**Why C1 with E8, on the round-3 evidence the ruling took.** Under E8 the
servo stays LOCKED for every error shape inside the design assumption, so C1's
counters move at a loss, at a return and at a switch, the same events C2
counts. C1 counts the return when the frequency lock is real, about 7 s later;
C2 counts it when the reference arrives. The round-2 cost, "at most one pair
per about 2.5 s" on a servo excursion, is withdrawn: under E1 such excursions
are routine for correlated error inside 10.8, and under E8 they do not occur
inside the assumption. Had D8 kept E1, C2 would have been the choice, because
C1 would then count each excursion as an unlock of the media clock. The loss
rule keeps this true under PDU loss. A lost PDU restarts nothing, and a
restart beyond the bound holds the servo in LOCKED, so neither moves C1's
counters ([Lost PDUs](#lost-pdus)). Nor does a gap clear the meter's held
lock, which would send the servo to HOLDOVER and count an UNLOCKED; the
counter row's loss leg grades that. The Stream Input's MEDIA_UNLOCKED counts
the loss of the stream under every option.

### Phase alignment

**Implemented for a followed CRF stream** by
[#632](https://github.com/kebag-logic/milan-fpga/issues/632) and
[#764](https://github.com/kebag-logic/milan-fpga/issues/764), under the
[assignment](https://github.com/kebag-logic/milan-fpga/issues/632#issuecomment-6284510903)
and its two addenda ([in/out latencies](https://github.com/kebag-logic/milan-fpga/issues/632#issuecomment-6284578201),
[one reference per clock domain](https://github.com/kebag-logic/milan-fpga/issues/632#issuecomment-6284659263),
which replaces the first addendum's item 1). D7 filed the gap. Before it the
servo locked frequency only, so IEEE 1722-2016 10.8 (+/-5 % of a sample
period, for a talker following CRF) and 4.3.5 (whole periods between a
recovered stream and a stream generated from it) held only by chance. #764
measured nine engagements settling anywhere in the period, five of them past a
quarter sample, with gPTP two orders of magnitude better. Milan v1.2 7.6.1
asks a follower for "frequency and phase". AAF following keeps the rate loop
alone; it is the follow-on below.

The servo stays the domain's single master: the phase term is a term of its own
integrator, not a second loop (the assignment's mechanism ruling). The packet
grid and the aligner are unchanged.

#### One reference per clock domain

Several media interfaces may share one media clock: a Milan v1.2 CLOCK_DOMAIN
is one domain, one clock source, any number of streams and interfaces. So the
phase has one reference point per domain, the **domain media event**, and the
detector never compares against a particular interface's pins.

| Fact | Value | Where |
|---|---|---|
| The event | the instant, in gPTP ns, at which each frame of the domain's frame grid starts at the media interface | `hdl/ieee1722/crf/KL_media_domain_event.sv` |
| What it observes | the frame-timing owner's frame marker: the strobe of the pair that closes the frame at the capture crossbar, the marker the grid aligner follows (#617) | `hdl/milan/milan_datapath.sv` `frame_mark_w` |
| Back-dating | the owner's marker latency, derived from its parameters: the closing pair's last bit, the front end's FIFO write, and 4.5 datapath cycles of read side | `hdl/ieee1722/crf/KL_media_if_latency_pkg.sv`; `milan_datapath` `DOM_MARK_LAT_NS_C` |
| Liveness | four frames with no marker read the grid dead: the servo holds its phase term off, and the packet-grid tick, stamped with the live PHC, stands in, so the domain's outputs still share one grid | `KL_media_domain_event` `live_o` |
| Consumers | the servo's phase detector; `KL_crf_tx`, whose every 96th event is a timing point; and the AAF talkers, through the capture crossbar, which banks each frame's instant with the frame | `milan_datapath` |

#### The per-source contract

| Source | Phase reference | Loop | Clause |
|---|---|---|---|
| CRF stream | its timing points: the timestamp of every accepted, consumed PDU (`KL_crf_rx` `ts_p_o`), on whole periods of its media clock by Equation (14) | the servo's phase term holds the domain event on them modulo Ps; `MCSRV_STAT[9]` reads settled once the window phase and every sample of it sit inside +/-5 % of Ps, four full windows running | IEEE 1722-2016 10.7, 10.8 Equation (15); Milan v1.2 7.6.1 |
| AAF stream, the follow-on | its presentation times. An AAF talker that itself follows CRF stamps within +/-5 % of that CRF's timing points (10.8); one on its own clock has no clause bound on its phase, and its presentation offset need not be a whole number of periods | the rate loop alone: `ph_en_i` is low under an AAF source, so the phase stays where the pull-in left it, as before #632. A phase reference for it needs a decision on that offset | Milan v1.2 7.6.1; IEEE 1722-2016 4.3.5 |
| INTERNAL | none | no servo; the domain's outputs still stamp one grid, so with offsets of whole periods they stay whole periods apart | IEEE 1722-2016 4.3.5 |

#### Detector and loop

1. **Detector.** Per accepted, consumed PDU of the followed stream, d = (the
   latest domain event's instant) - (the PDU's CRF timestamp). Ps = 62,500/3 ns
   is not a whole number of nanoseconds, so the fold works in 1/3 ns: 3d mod
   62,500 by a restoring divider, moved into [-Ps/2, Ps/2). The fold is exact,
   because a CRF timestamp and a domain event both lie on whole periods.
   The phase is circular, so each folded sample is then unwrapped against a
   tracking reference before it is summed: the last counted window's phase,
   or, until a window has counted, the first sample since the last hold. A
   sample moves by whole periods to within Ps/2 of that reference, so samples
   either side of +/-Ps/2 add as the one phase they are and never cancel.
   Folded on their own, alternate samples of +/-10,416 ns summed to zero and
   read settled (R678-1-F3). The samples are summed over the servo's 512 ms
   window, and the window phase Theta is that sum over the nominal 256 PDUs,
   a shift: a window short of PDUs only pulls less. Theta is re-folded once
   into [-Ps/2, Ps/2), so every pull is the short way. A window keeps at most
   264 samples, the nominal count plus 1/32, which no rate inside the
   authority reaches; a talker sending faster than its declared interval then
   cannot carry the sum past 264 unwrapped samples of up to Ps, inside its 26
   bits. A window counts with at least 64 PDUs and no hold inside it. It reads
   settled only full, with its phase and every one of its samples inside the
   band, so no mean of out-of-band samples settles. A phase at +/-Ps/2 reads
   as itself and pulls at the slew limit, so the loop leaves the fold within
   a window or two; the engagements at the fold below are bounded like any
   other.
2. **Loop.** The window phase Theta enters the integrator one window late,
   clamped: integ += 3/128 of a trim unit per ns of Theta each window, beside
   the rate term e/2, with u = integ + e/4. The loop is therefore type 2
   against phase, with the rate loop as its damping. The integrator now keeps
   8 fractional bits, so neither term is floored: the floored `e >>> 1` held
   mean(e) at P(e odd), a drift of up to 1.95 ns/s that no term saw (#764).
3. **Where it runs.** Only in LOCKED, with the domain event live, a valid
   reference history and a followed CRF stream. Each of these holds it:
   leaving LOCKED (HOLDOVER, ACQUIRE, IDLE at INTERNAL), an `mr` toggle of the
   followed stream, a broken reference history (a timestamp jump, a `tu` edge
   or a sequence gap: `ref_rate_valid_i` low), and a local PHC step (#539) or
   policy slew (#545), which move the timescale the domain event is stamped
   in. A hold lets the term go at once, spoils the open window and restarts
   the tracking reference, so only a clean window re-engages it. A correction
   not yet started is dropped, and that includes a hold on the very edge
   whose window closes: the snapshot reads the hold itself, not only the
   valid flag the hold clears after it (R678-1-F4). A window that closed a
   cycle before the hold commits its correction, as the rate update does. A
   re-acquisition pulls at most Ps/2, at the slew limit, whatever the event
   moved: a 27 us slew is re-acquired as the 6.2 us it folds to.

| Term | Value | Why |
|---|---|---|
| Phase gain | 3/128 trim unit per ns (`PH_GAIN_LSH_P = 1`) | phase pole 0.944 per window (time constant 17 windows, 8.9 s), rate pole 0.70 (2.8 windows, 1.4 s): six times apart, so the rate loop has settled before the phase moves. The phase loop's bandwidth is about 0.018 Hz against the rate loop's 0.11 Hz |
| Slew limit | `PH_SLEW_NS_P = 256` ns of phase per window, 0.5 ppm: Theta clamped at +/-5,461 ns | the integrator settles at e = -2 x 3/128 x Theta, so a clamped Theta moves the phase 256 ns a window. The audio clock then moves at most 0.5 ppm through the fine phase shift: glitch-free, no slip, and inside the 2 ppm lock test, so the servo stays LOCKED |
| Integrator fraction | 8 bits (`IF_C`) | carries `e / 2^KI_SHIFT_P` and the phase term exactly; an elaboration guard refuses a `KI_SHIFT_P` above it |
| Settled | the window phase and every sample of the window inside +/-5 % of Ps (1,041.7 ns), 4 full windows running (`PH_SETTLE_WIN_P`) | `MCSRV_STAT[9]`, read only; the phase word itself reaches no CSR. It falls at once on every hold and rises only after 4 clean full windows |
| Pull-in from Ps/2 | about 41 windows at the slew limit, then the pole | inside the band 23 to 28 s after an engagement in simulation |

#### Re-acquisition

Measured in `tb/verilator/media_phase` at the silicon 512 ms window:

| Event | Held by | Inside +/-5 % of Ps after | Held to the end, largest phase |
|---|---|---|---|
| Engagement at +0.44 Ps | first LOCKED | 27.5 s | 723 ns |
| Engagement at -0.36 Ps | first LOCKED | 23.4 s | 679 ns |
| The phase put at +Ps/2 (2 ns inside it) and at -Ps/2, the reference's timestamps truncated to 8 ns and jittered +/-48 ns | reference history restart; re-engaged at -0.49 Ps | 26.4 s and 26.6 s, settled never read outside the band | 619 ns and 599 ns |
| Reference phase step of 0.37 Ps | reference history restart (jump beyond 2,048 ns) | 21.7 s | 570 ns |
| `mr` toggle with a 1.8 us jump | `mr`; the jump is inside the receiver's bound, so the rate loop takes most of it | 0.4 s | 145 ns |
| 15 s holdover, the oscillator moved 0.5 ppm | HOLDOVER, ACQUIRE | 27.3 s from +0.48 Ps | 742 ns |
| 15 s at INTERNAL | IDLE | 24.3 s from +0.24 Ps | 706 ns |
| The local PHC slews 27 us at 200 ppm | the #545 slew level | 20.0 s from +0.30 Ps, the short way (27 us is 1.3 Ps) | 662 ns |
| The local PHC steps +7 us, no slew level | the #539 step | 22.3 s from +0.34 Ps | 563 ns |
| 4 ppm oscillator ramp over 80 s | none | held throughout | 643 ns |

The restart signalling of #761 is unchanged: the phase term raises no `mr`, no
MEDIA_RESET and no CLOCK_DOMAIN count. A settle recentre (#645) fires once the
servo has read LOCKED for 8 windows, so up to half a tick of a later phase pull
lands in the render and loopback rings after it, inside their bands.

#### The domain's outputs

- **CRF output.** `KL_crf_tx` counts 96 domain events per PDU and stamps the
  96th's instant plus the Equation (14) offset and, since #773, its TC (the
  [next section](#the-talkers-capture-to-wire-latency)). Its own /512 /96
  divider of `clk_audio_i` and its clock crossing are retired.
- **AAF talkers.** The time base is the instant of the frame the capture walk
  reads. `KL_chan_map_capture` banks each frame's instant
  (`KL_media_domain_event` `mark_ns_o`) beside the frame and loads it into the
  walk with it, so the coincidence law and a queued tick give the frame and its
  instant together. The capture age (256 to 785 axis cycles under CRF) and the
  pair offset ((3 - p) pair periods on TDM8) never reach the timestamp. A time
  base latched at the tick instead named the frame before whenever a frame
  closed on the tick's own cycle: a whole sample off, which `capture_coherence`
  caught at the engagement placed on the walk's crossing. Since #773 the stamp
  adds, before the offset, the crossing estimate and Milan's fixed delay, eight
  whole periods on both shipping shapes (the
  [next section](#the-talkers-capture-to-wire-latency)).
- Both outputs therefore stamp the same frame instants whatever the packet
  grid's phase (4.3.5), and those instants sit on the followed stream's timing
  points once the phase settles (10.8). Each output adds its own whole-period
  terms (#773) and its own offset: the CRF output whole periods, an AAF talker
  its offset as set (next bullet), so with offsets of whole periods, as the
  factory 2 ms is, the outputs stay whole periods apart. This is the assignment's item 3 by its second option:
  the constant is folded out at the detector's own reference, and no aligner
  target moves.
- **Presentation offsets: AAF as set, CRF in whole periods.** An AAF talker
  applies its offset (SET_STREAM_INFO) exactly as set: Milan v1.2 5.4.2.9 sets
  the offset to the commanded value, and no clause of Milan v1.2, IEEE
  1722.1-2021 or IEEE 1722-2016 puts AAF timestamps on whole media clock
  periods. Each AAF timestamp is its frame's instant plus the eight periods of
  #773 plus the offset as set, to the ns. The one round-up rule is IEEE 1722-2016 10.7 Equation (14) (PICS
  CRF-19), and it is the CRF output's: `KL_mtt_round` rounds the CRF output's
  row alone up to a whole number of media clock periods, and `KL_crf_tx`
  stamps it (`ROUND_MTT_P = 0`, its own converter and multiplier block not
  elaborated). A listener presents each sample at its own presentation time
  (the listener section below; `render_queue`'s `[round]` phase places
  timestamps up to 0.49 of a period off the frame grid on the nearest frame),
  so an AAF offset that is no whole number of periods costs a receiver
  nothing. 4.3.5's whole periods between the outputs, and 10.8 Equation
  (15)'s +/-5 % of a period from a followed stream's timing points, hold for
  AAF offsets of whole periods, the factory 2 ms among them. With any other
  offset the stream sits the offset's fraction of a period off the CRF timing
  points (2,010,000 ns at 48 kHz is 96.48 periods: 10,000 ns, 0.48 Ps, modulo
  Ps), outside Equation (15)'s band when it follows a CRF stream; the #632
  ruling of 2026-10-21 takes the offset as set (5.4.2.9) there too. The
  reference talker reads back what is set as well: a SET of 2,010,000 ns
  reads back 2,010,000. An earlier revision of #632 rounded every output's
  row; that ruling kept the rounding for the CRF output alone.
- **What a controller reads, and what a SET answers.** GET_STREAM_INFO's
  `msrp_accumulated_latency` is "the presentation time offset currently used
  by the talker" (Milan v1.2 5.4.2.10.2), so it reads each row as its output
  uses it: an AAF output's as set, the CRF output's as applied. What
  GET_STREAM_INFO reads is what each output stamps. SET_STREAM_INFO is not a
  readback. It sets the offset to the commanded value, and its successful
  response echoes that value (5.4.2.9), as the notification after it does
  (5.4.5.1; IEEE 1722.1-2021 7.5.2). On an AAF output the two agree. On the
  CRF output they differ for an offset that is not a whole number of periods:
  a SET of 2,010,000 ns answers 2,010,000, and GET_STREAM_INFO then reads
  2,020,834. The CRF rule is not idempotent in whole ns either: a period count
  that is no multiple of three has a ceiling (2,020,834 ns for 97 periods)
  above it, so a controller that writes back what GET_STREAM_INFO read for
  the CRF output sets a different value, which applies one period more (98
  periods, 2,041,667 ns). The values a controller ordinarily sets, multiples
  of 62,500 ns (0.25, 0.5, 1 and 2 ms), are exact, and idempotent. Whether a
  SET modified the state, so that the other registered controllers are told
  (5.4.5.2), is judged on the value as set: an identical SET pushes nothing,
  and a changed one pushes once. `milan_dp`'s `[NOTIFY]` grades four steps on
  AAF output 0 (the held 2,000,000 ns, a change to 2,010,000, the same again,
  a change to 2,020,834; GET_STREAM_INFO reads each as set) and the same four
  on the CRF output (GET_STREAM_INFO reads 2,020,834 after steps 2 and 3, and
  step 4 is the write-back, read as 2,041,667). The gate is the processor's
  SET_STREAM_INFO program. The processor stores no offset until a controller
  or a restore sets one, so the gate compares the commanded value with the
  stored offset once one is set, and before that with GET_STREAM_INFO's word,
  the factory offset in force. A SET of 0 on an output never set therefore
  pushes, as the offset in force moves from 2 ms to 0. Before the CRF
  output's first SET, a factory CRF offset that is not whole periods is
  compared as applied, so a SET of exactly that value pushes; every factory
  offset this repository ships is 2 ms, whole periods. The processor pin
  `93fb0b2d` carries that gate (processor PR #199, adopted by #771), so all
  eight steps pass on the pinned processor. A gate that compares with
  GET_STREAM_INFO's word instead passes the four AAF steps, where that word
  is the stored value, and fails CRF steps 3 and 4: `gsi_mutants.py` plants
  it.
- **Past 2^32 ns.** The ceiling adds up to one period, so at 48 kHz a CRF
  offset above 4,294,958,333 ns rounds past 2^32: 0xFFFFFFFF applies as
  206,159 periods, 4,294,979,167 ns, a 33-bit value. A CRF timestamp is all 64
  bits (10.4.13.1, Equation (13)), so the CRF output adds bit 32 too: without
  it, it would stamp 2^32 ns early, about 8,962 ns off its grid modulo Ps.
  GET_STREAM_INFO's field is 32 bits, so it reads such a row as 0xFFFFFFFF,
  the largest value it can carry, never as its low word (11,871 ns for
  0xFFFFFFFF). An AAF offset is never rounded, so it stays 32 bits, and an AAF
  timestamp is the low 32 bits of gPTP time (IEEE 1722-2016 4.4.4.9, Equation
  (6)): the frame's instant plus its periods and the offset, modulo 2^32. A
  controller cannot
  set an offset from 2^31 on (5.4.2.9 bounds it at 0x7FFFFFFF, and the
  processor refuses bit 31), so only a factory row reaches one.
  `media_phase`'s `ofs` grades 0, 1, 20,833, 20,834, 62,500, 2,000,000,
  2,010,000 and 0xFFFFFFFF ns on AAF rows and on the CRF row (and on the CRF
  row 4,294,958,333 and 4,294,958,334, the largest whose rounding fits 32 bits
  and the first whose does not), from the CRF row's factory value in reset,
  from rows set at reset and at run time: every AAF timestamp a frame instant
  plus its row as set, to the ns; GET_STREAM_INFO's word for every row; the
  CRF row on all 33 bits and every CRF timestamp on all 64 against an
  independent Equation (14) result and the frame grid. Its planted defects are
  the AAF rows stamped rounded and read back rounded (round 2's binding), the
  CRF row stamped as set, and the carry dropped at its four places.
  `milan_dp`'s output walk requires every stamp, on every output of the 4x4
  and 8x8 shapes, to be a domain media event's instant plus one whole number
  of periods per output (#773) plus the offset GET_STREAM_INFO reads, at 2 ms,
  1 ms and 2,010,000 ns, and since #773 at 125 us on every output, with every
  PDU's hand-over inside IEEE 1722-2016 Equation (1)'s window.
- **Sources outside the frame bank.** A talker channel mapped from the stereo
  I2S hold, the tone or the loopback carries no frame instant of its own: its
  column is stamped with the physical frame's.

#### The talkers' capture-to-wire latency

[#773](https://github.com/kebag-logic/milan-fpga/issues/773) found the AAF
talker late after #770. At a 125 us offset every PDU reached the wire after
its own `avtp_timestamp`: -15.9 to -10.2 us on the bench. The stamp's base had
become the instant the PDU's first frame started at the media interface
(4.3.5), and the PDU cannot leave until its sixth frame has closed and been
carried to the MAC: 128.0 to 148.8 us later at 1x1, more than 125 us at both
shipping shapes ([measured and derived](https://github.com/kebag-logic/milan-fpga/issues/773#issuecomment-6380097334)).
The [ruling](https://github.com/kebag-logic/milan-fpga/issues/773#issuecomment-6380110812)
reads Milan v1.2 5.3.7.6's two parts:

- **The crossing estimate.** The AAF talker estimates the Ingress Time
  Reference Plane crossing (IEEE 1722-2016 4.3.3) as the end of the PDU's
  sample span: the first frame's instant plus six periods
  (`KL_aaf_packetizer` `SAMPLES_PER_FRAME_C`).
- **The fixed delay.** Milan's "fixed delay value (between 0 and 125
  microseconds)" covers that estimate's uncertainty: the fewest whole periods
  covering the worst hand-over after it. That is two periods, 41.7 us, at both
  shipping shapes. A delay above 125 us is refused at elaboration
  (`KL_aaf_packetizer` `g_lead_delay`).
- **The stamp** is the instant plus 8 Ps (166,667 ns, rounded up once, 0.33 ns
  above the periods) plus the offset as set. These are whole periods, so 4.3.5's
  relation to the CRF output and 10.8's band against a followed stream's timing
  points hold as before: a listener presents every sample on the same frame
  grid, eight periods later. GET_STREAM_INFO still reads the offset as set
  (5.4.2.10.2).
- **The end-to-end latency**, from a sample's frame at the capture pins to its
  presentation at a listener, is the offset plus 8 Ps: 291,667 ns at 125 us
  and 2,166,667 ns at 2 ms.
- **CRF.** Equation (14) adds TC, "the amount of time that samples spend
  accumulating in the Talker's transmit buffer". It is the fewest whole
  periods covering the path from the timing point's frame instant to the PDU's
  hand-over: 2 periods (41,667 ns) at 1x1 and 1 (20,834 ns) at 8x8
  (`KL_crf_tx` `TC_P`). Equation (14)'s round-up of the offset is unchanged,
  and GET_STREAM_INFO reads the offset alone.

Each talker derives its periods at elaboration from its own pipeline and the
terms `milan_datapath` states beside the packetizer (`TLK_*`). Every term is
its worst case. The hand-over is the datapath's MAC transmit port with the MAC
ready and no other frame ahead, as the ruling counts it:

| Term | Derivation | 1x1 TDM8 | 8x8 TDM32 |
|---|---|---:|---:|
| The span's end to the last frame's close at the crossbar | the marker latency less one period (`TLK_SPAN_NS_C`) | 20,964 - 20,833 = 131 ns | 5,308 - 20,833 = -15,525 ns |
| Capture age, the close to the walk's tick | the tick spacing rounded up, plus one cycle (`age_max_cyc`) | 1,043 cycles | 1,043 cycles |
| Capture walk, the tick to the last talker's last pair | 4 + LOOP pairs + 26 x (4N - 1) cycles (`walk_pair_cyc`) | 86 cycles | 811 cycles |
| Packetizer, the last pair to the last beat | 4 + np + beats - 1 cycles at 8 channels, 3 more for N > 1 (`PIPE_CYC_C`) | 57 cycles | 60 cycles |
| **Hand-over after the estimate** | the sum, at 50 MHz | **23,851 ns** | **22,755 ns** |
| **Fixed delay** | the fewest periods covering it | **2 (41,667 ns), 17,816 ns spare** | **2, 18,912 ns spare** |
| CRF: the timing point's pulse after its instant | the marker latency and the event's register | 20,984 ns | 5,328 ns |
| CRF: `KL_crf_tx`, the pulse to the last beat | 8 beats + 1 cycle (`PIPE_CYC_C`) | 180 ns | 180 ns |
| **CRF: TC** | the fewest periods covering 21,164 and 5,508 ns | **2 (41,667 ns), 20,503 ns spare** | **1 (20,834 ns), 15,326 ns spare** |

A frame ahead at the transmit arbiters is outside this count, which is #773's
hand-over with the MAC ready and no frame ahead. `crf_dp_mux` and `adp_tx_mux`
are strict-priority packet arbiters that never cut a frame (#1106): class A
ranks first at `adp_tx_mux`, and CRF ranks first at `crf_dp_mux`. So a PDU waits
for the frame in flight at each, for as long as its source takes to feed it. At
`crf_dp_mux` a CRF PDU waits for at most an 8-channel AAF PDU (30 beats) and an
AAF PDU for at most one CRF PDU (8 beats; CRF sends one per 2 ms), each one beat
a cycle. At `adp_tx_mux` the frame in flight is a gPTP frame, one beat a cycle
from the plane's frame FIFO, or a control frame, one beat a cycle from the
control lane's frame FIFO, which stores each frame whole before it requests the
trunk (#1115): a 1,514-octet frame holds the trunk 190 cycles, 3.8 us at
50 MHz. A PDU behind one waits about 198 (AAF) or 220 (CRF) cycles, 4.0 and
4.4 us, inside every spare in the table. Unbuffered, the packer's one octet a
cycle held the trunk 1,702 cycles, past every spare. A test shape whose fabric
clock is compressed (`milan_dp_mclk` at 4 MHz, five periods) has less margin:
there the 220 cycles are 55 us.

The MAC's own backpressure is outside the datapath. Its figures at 1 Gb/s are
derived, not measured. A maximum tagged frame holds the wire for 12,336 ns
(1,542 octets with its preamble and gap):

- **One frame ahead at the MAC.** It uses 12.3 us of the spare. That leaves
  5,480 ns (1x1) or 6,576 ns (8x8) for an AAF PDU, and 8,167 or 2,990 ns for a
  CRF PDU.
- **The same frame through the arbiters first.** The MAC's transmit FIFO sends
  a frame only once it holds it whole. So a maximum frame from a source that
  feeds it one beat a cycle, as a buffered source does, that took the
  arbiters just ahead of the PDU, with the other output's PDU between them,
  puts the PDU's egress 16,208 ns (AAF) or 18,040 ns (CRF) past its
  uncontended egress. That leaves 1,608 or 2,704 ns for AAF and 2,463 ns for
  the 1x1 CRF output. The 8x8 CRF output's PDU leaves up to 2,714 ns after
  its timestamp less the applied offset. That is after the hand-over, which is
  Equation (1)'s TT, so it is transit that the stream's latency budget carries.
  The control lane's frame FIFO (#1115) makes it such a source.
- **At most one lower frame.** The MAC's lower-frame gate (#1118) starts a
  gPTP or control frame only once the one before it has left the MAC, so a
  PDU finds at most one lower frame ahead of it there, and never a MAC full of
  them. The MAC refuses every beat while its ten frame slots hold whole
  frames: LiteX's PacketFIFO keeps its param_depth of eight, one more, and
  the buffered FIFO's output register. The 1x1 burst (two PDUs) and the 8x8
  burst (nine PDUs) each fit them with the lower frame, so every PDU's
  hand-over waits at most the lower frame's 190 beats at every rate: 188
  cycles (3.8 us) past its uncontended hand-over
  (`tb/verilator/adp_tx/sim_trunk.cpp`, run A; run K grades the ten slots
  and the first refusal, on a frame's first beat). One slot fewer, the
  bench's conservative stress case (run A9), the 8x8 burst's last AAF PDU
  waits for the lower frame's slot: 586 cycles (11.7 us) at 1 Gb/s, inside
  the 18.9 us AAF spare.
- **Not covered.** The MAC's own crossing and pipeline. 100 Mb/s, where one
  maximum frame holds the wire for 123,360 ns, more than any spare: an
  isolated burst's hand-over there proves no sustained 8x8 guarantee, and in
  the stress case the last AAF PDU waits 6,137 cycles (122.7 us).

Equation (1)'s lower bound puts the hand-over after the timestamp less the
offset less TUmax. With TUmax at the 125 us timing uncertainty Milan v1.2
5.3.7.6 supposes, that holds for any lead up to the earliest hand-over plus
125 us. The earliest hand-over is 106.9 us after the stamp's base, for a
start-up PDU stamped from the live PHC (below; 112.3 us for a grid-live PDU,
8x8 talker 0 at age 0). So any lead up to 231.8 us holds, and the lead is
166.7 us.

**The listener's buffer.** Take this device's own talker at the 2 ms default
with zero transit. There are two bounds, one for each base the stamp can have:

- **Grid live.** A PDU stamped from the domain's frame grid is handed over at
  least 127,991 ns (1x1) or 112,275 ns (8x8, talker 0 at age 0) after its
  frame's instant. It arrives at most 2,038,676 or 2,054,392 ns before its
  timestamp.
- **Start-up.** A PDU whose first pair came before the grid was live (at
  start-up, or once four frames pass without a marker) is stamped from the
  live PHC at that pair (`aaf_tbase_w`). It is handed over five tick spacings
  (5,208 cycles at least), the walk on to its last pair (78 cycles) and the
  packetizer (57 cycles for talker 0, 60 for the others) later: at least 5,343
  cycles, 106,860 ns, at both shapes. It arrives at most 2,059,807 ns before
  its timestamp (184,807 ns at 125 us). `capture_coherence`'s datapath leg
  reaches that bound: its largest 2 ms `[HOLD]` maximum is 2,059,807 ns, in 9
  of its 23 runs; the other 14 reach 2,059,787 ns, where the five tick
  spacings take one cycle more.

Both are inside Milan v1.2 4.4.2.1's 2.126 ms. A PDU's last event is presented
five periods after its first, so a start-up PDU's last event is at most
2,163,974 ns after arrival. That is 492.1 us (1x1) or 487.0 us (8x8) inside
the render queue's 2,656,119 or 2,650,942 ns
([supported range](#the-listener-each-sample-at-its-presentation-time-632)).
A grid-live PDU's is at most 2,142,843 or 2,158,559 ns, 513.3 or 492.4 us
inside; before #773 it was 1,976,176 or 1,991,892 ns. These are at the nominal
frame rate. A media clock fast by a fraction d shortens the five periods
before each hand-over by 104,167 d ns (104 ns at 1,000 ppm).

**Proof.** `capture_coherence`'s datapath leg runs the shipping 1x1 shape with
the CRF output on, at 2 ms and at 125 us (`DP-CRF125-0..7`, both outputs).
For every PDU at the MAC port it requires the following:

- `[WIRE]`: the hand-over is at or before the timestamp less the offset (the
  CRF output's applied offset), and after it less 125 us;
- `[GRID]`: every AAF stamp less its offset and 8 periods, and every CRF stamp
  less its offset and TC, is a domain media event's instant;
- `[HOLD]`: no AAF stamp is more than 2.126 ms after its hand-over.

The `[PIN]` grade puts every stamp less the offset and 8 periods on the
frame's instant at the pins. Over 31 runs the AAF margin is 17,823 to 59,807
ns, where 59,807 is a run's first PDU, stamped from the live PHC before the
grid is live. The CRF margin is 20,503 ns, the derived spare: the CRF PDU never
waited behind an AAF PDU in these runs.

The mutation arm plants these defects, and each is caught:

- the AAF lead dropped (#770's stamp);
- the fixed delay one period short (7 Ps);
- the AAF stamp 125 us late (the lower bound and `[HOLD]`);
- the CRF TC dropped, and one period short (1 Ps);
- the CRF stamp 125 us late.

A fixed delay pushed past 125 us is refused by the build. `milan_dp`'s output
walk requires Equation (1)'s window and one whole number of periods per output
on the 4x4 and 8x8 test shapes, at 2 ms, 1 ms, 2,010,000 ns and 125 us. Those shapes run their audio clock with the
axis clock, so their periods are their own. The 8x8 TDM32 figures are derived
only: no harness runs that shape at its clocks.

#### Per-interface constants

Each interface's constants are derived from its own parameters by
`KL_media_if_latency_pkg`, relative to the domain event. Adding an interface
adds its constants and a back-dating of its own marker (another
`KL_media_domain_event` on its own closing pair, as `pin_wrap.sv` does), never
a second loop.

The closing pair is the pair of a frame that reaches the capture crossbar
last (`close_slot()`). On a TDM bus it is the last pair the crossbar keeps
(`CMAP_TDM_FRAME_PAIRS_C`, at most four); on a bus wider than TDM8 that is an
inner pair, so the marker latency is counted to that pair's last bit, never to
the frame's end. On the I2S blend it is the I2S pair at merged slot 0: the I2S
front end writes a pair when its frame ends, a whole frame after its instant,
after the TDM pairs kept and before the next frame's first one. Closing on the
TDM pair banked the I2S pair of an earlier frame under the TDM frame's instant
(R677-1-F1). Measured with sample values at the pins, that frame was two
periods older: `KL_aaf_capture_i2s` (and the flat `aaf_talker_i2s` it was
split from) copied the crossing FIFO's registered read on the pop edge, so
every strobe carried the pair before it. Both now alias that read as the TDM
front ends do, so each I2S pair rides its own strobe, on the I2S-only shape
too.

| Interface | Closing pair | Marker latency: bits + write + read | Shipping value | Graded at the pins |
|---|---|---|---|---|
| AX7101 1x1, TDM8 x 32 master, data delay 1 (`KL_tdm_capture_master`) | 3 of 4, the frame's last | 256 bit periods at 12.288 MHz + 1 cycle at 24.576 MHz + 4.5 cycles at 50 MHz | 20,833 + 41 + 90 = 20,964 ns | yes: `capture_coherence` `[PIN]` through the whole datapath, and `media_phase` pins interface A |
| AX7101 8x8, TDM32 x 32 master on 98.304 MHz | 3 of 16, a quarter of the frame in | 256 bit periods at 49.152 MHz + 1 cycle at 98.304 MHz + 4.5 at 50 MHz | 5,208 + 10 + 90 = 5,308 ns | the front end and its closing pair: `media_phase` pins interface C |
| Arty 4x4 and 8ch, TDM8 master with the I2S pair blended at slot 0 | the I2S pair: slot 0 of the merged stream, the last of its frame to arrive | 64 bit periods at 3.072 MHz + 5 cycles at 24.576 MHz + 4.5 at 50 MHz (the I2S front end's) | 20,833 + 203 + 90 = 21,126 ns; the TDM8 frame starts one audio clock cycle, 40.7 ns, after the I2S frame | yes: `media_phase` blend, both interfaces' pins through the capture crossbar's frame bank, six reset phases: the I2S pair -29 to -11 ns and every TDM pair +11 to +29 ns from the banked instant |
| Arty current, I2S (`KL_aaf_capture_i2s`) | its one pair | 64 bit periods at 3.072 MHz + 5 cycles at 24.576 MHz + 4.5 at 50 MHz | 20,833 + 203 + 90 = 21,126 ns | the same front end and latency, graded in the blend |
| A TDM slave (`KL_tdm_capture`), TDM8 | 3 of 4 | 256 bit periods + 1 bit period + 4.5 datapath cycles | 20,833 + 81 + 90 = 21,004 ns at 50 MHz | no shipping shape; derived |
| Synthetic TDM4 x 32, data delay 0 (`pin_wrap.sv` B) | 1 of 2 | 127 bit periods at 6.144 MHz + 1 cycle at 24.576 MHz + 4.5 at 50 MHz | 20,671 + 41 + 90 = 20,802 ns | `media_phase` pins interface B |
| Any TDM interface, slot k | | slot k's MSB after the frame instant: (k x word bits + data delay) bit periods | (32k + 1) x 81.4 ns on the 1x1 shape: 81.4 ns to 18,310.5 ns | subtracted by every pin grade above |

#### The listener: each sample at its presentation time (#632)

The first addendum reads the listener as "render latency equals the
presentation time offset", with the post-grid pin delay counted against that
offset, and the second asks for each interface's constants to be applied "to
the presentation of the streams that interface carries". Round 4 of PR #770
([assignment](https://github.com/kebag-logic/milan-fpga/pull/770#issuecomment-6316458183),
owner decisions on #632,
[6309219099](https://github.com/kebag-logic/milan-fpga/issues/632#issuecomment-6309219099) and
[6309313685](https://github.com/kebag-logic/milan-fpga/issues/632#issuecomment-6309313685))
does that on the TDM listener path: `KL_render_queue` replaces the #386 setpoint
stage between the depacketizer and the render crossbar, and every sample reaches
every interface's pins at its presentation time. Review finding R678-1-F1 (the
listener at the pin) is done by it.

**The law.** A PDU's `avtp_timestamp` is the presentation time of its first
sample, gPTP nanoseconds modulo 2^32 (IEEE 1722-2016 4.4.4.9), and event k of
an AAF PDU is presented k media periods later (7.5). The domain's media event
above counts the domain's frames: frame n starts at the pins at E_n. At each
PDU's header the stage takes d = `avtp_timestamp` - E_n (32-bit wrap) and
divides it by Ps exactly, in thirds of a nanosecond (Ps = 62,500 / 3 ns at 48
kHz; long division of 3d, one quotient bit per cycle, the remainder rounding
to the nearest, so the frame is known 13 cycles after the header and the
depacketizer holds the payload 16): the PDU's first event belongs to frame
F0 = n + round(d / Ps), event k
to F0 + k, and each sample is written into its frame's row. d is signed: a
PDU stamped behind the latest domain event has F0 at or before n, and its
events still ahead of the frames already read are written like any other.
The divider takes d plus the late reach, 504 frames (10.5 ms at 48 kHz, a
whole number of nanoseconds), so every d from that far behind to beyond the
queue divides the same way; the wrapped difference is read from 2^31 ns plus
the reach behind to 2^31 ns less the reach ahead. On every domain
event n, interface i reads frame n + K_i. K_i is the interface's out-lead,
`out_lead_frames()` in `KL_media_if_latency_pkg`: the whole frames from the
event's frame instant (the event comes its marker latency after it) to the
frame start at that interface's pins that adopts what a read at the event
commits, through its read-to-adoption path (`out_pipe_ns()`: the stage's
reads, the crossbar, the slot adapter, the frame crossing into the interface's
clock and its prefetch). Every sample of frame F so reaches every interface's
pins in the frame that starts at E_F, slot k's MSB its slot offset later. The
datapath refuses, at elaboration, an out-lead that the shortest and the
longest of those paths would put on different frame starts (a 50 ns guard
either side).

| Interface | Event latency | Read-to-adoption path | K |
|---|---|---|---|
| AX7101 1x1, TDM8 master at 50 MHz | 20,964 ns | 3 serial cycles to 2 frames | 2 |
| AX7101 8x8, TDM32 master | 5,308 ns | the same terms on the 98.304 MHz bus | 1 |

Each interface carries its own out-lead against the one domain event, so two
interfaces whose post-grid delays differ by a frame or more read different
frames at the same event and still present the same sample at the same time
(`tb/verilator/media_phase` `render`: K = 2 and 3, a frame-long output hold on
the second).

**Tolerance.** When the timestamps sit on the domain's frame grid (a talker
on this media clock, or a followed stream once the servo's phase term holds
the grid on its timing points, 10.8 Eq. 15), every sample is at its
presentation time inside 10.8's +/-5 % of Ps (1,042 ns at 48 kHz). At any
other phase (INTERNAL against a foreign talker, a grid after a hold) every
sample is at the frame instant nearest its presentation time, within Ps / 2.

**The supported range** is the queue's depth, derived from the longest hold
it must keep: Milan v1.2 4.4.2.1's 2.126 ms, so the queue is sized for the
2 ms presentation time offset, Milan v1.2 5.3.7.6's default, and no deeper
option is built. ROWS = 2^ceil(log2(ceil((2.126 ms + event latency) / Ps) +
2)) rows per stream: 128 at 48 kHz on both shipping shapes. A sample is
written for every interface when, at its arrival, its presentation time is
more than K_max x Ps - event latency + Ps / 2 ahead (it must arrive before its
frame is read), and for at least the last reader up to (K_min + ROWS - 1.5) x
Ps - event latency ahead:

| Shape | K | Event latency | Ahead of its presentation time at arrival |
|---|---|---|---|
| 1x1 TDM8 | 2 | 20,964 ns | 31,119 ns to 2,656,119 ns |
| 8x8 TDM32 | 1 | 5,308 ns | 25,942 ns to 2,650,942 ns |

A PDU's lead at arrival is its timestamp less its arrival. For a talker that
stamps its capture instant plus its presentation time offset, that is the
offset less the PDU's transit (the talker's capture to this listener's
depacketizer). This device's own talker stamps its frame's instant plus 8 Ps
plus the offset ([the talkers' capture-to-wire latency](#the-talkers-capture-to-wire-latency)),
so its lead is the offset plus 166,667 ns less the transit. Its PDU's first
event lies in the range at the 2 ms default for any transit under 2,135,548 ns
(1x1) or 2,140,725 ns (8x8), and for offsets up to 2,489,452 ns (1x1) or
2,484,275 ns (8x8) plus the transit. A six-event PDU's last event is five
periods further ahead, so the whole PDU lies in the range for offsets up to
2,385,285 or 2,380,108 ns plus the transit.

The last part of the transit is this listener's own: from the frame's first
beat at the MAC's output to the first sample at the depacketizer's. A PDU is
accepted after the frame's last beat, which alone says that its FCS is right
(#1035). A PDU for several inputs is then read out once for each, one after
the other. Simulated at 50 MHz with a VLAN-tagged frame of 234 octets (eight
channels) at 1 Gb/s, to the input that is served last:

| Inputs on one stream | Before #1035 | Now | Now, on the PDU at which every input locks |
|---|---|---|---|
| 1 | 2,360 ns | 2,380 ns | 2,380 ns |
| 2 | 3,280 ns | 3,460 ns | 3,500 ns |
| 8 | 8,800 ns | 9,940 ns | 10,220 ns |

So with eight inputs on one stream at the 2 ms default, the 8x8 shape's last
input leaves 2,130,505 ns for the way from the capture in this device's own
talker to this MAC. For a talker that stamps its capture plus the offset and
no more, it leaves 1,963,838 ns. #1035 took up to 1,400 ns of either.

Outside the range nothing is re-centred: a PDU's events past the queue are
refused by the too-early rule, counted in `early_o`, and its events whose frames every interface has read by
the late rule, counted in `late_o`, its other events presented either way
(`RENDER_STAT[31:16]` counts each such PDU once). A talker of this device
still accepts any offset from 0 to 0x7FFFFFFF ns (Milan v1.2 5.4.2.9), since
it cannot know its listeners' buffering. IEEE 1722.1-2021 7.4.77.1 bounds a controller's Max Transit Time by
the buffering of the stream's listeners, which each STREAM_INPUT declares in
`buffer_length` (TTmax <= Tbuf - TUmax - PSTmax, its NOTE): every shipping
shape declares 2,126,000 ns, the builder's floor (Milan v1.2 5.3.3.4), and
the queue holds 2,656,119 ns (1x1) and 2,650,942 ns (8x8) ahead at arrival,
so the declared limit is backed. The builder accepts a larger
`buffer_length_ns`; the queue's depth does not grow with it.

**The rules, per event, and their counters.** They hold for a PDU that goes by
its timestamp. A PDU that goes by the count follows
[Uncertain time](#uncertain-time), point 5. Against R, the frame every
interface has read, each event of a PDU on its own frame, whatever the PDU's
timestamp:

| Rule | Condition | Action | Counter |
|---|---|---|---|
| late | an event's frame is at or before R: every interface has presented it | the event is dropped, the PDU's events ahead of R written (a PDU stamped behind the latest domain event included); the PDU counts once | `late_o`, and `refused_o` (`RENDER_STAT[31:16]`) |
| too early | an event's frame is ROWS or more past R: beyond the queue | the event is dropped; the PDU counts once | `early_o`, and `refused_o` (`RENDER_STAT[31:16]`) |
| untimed | `tv` clear (1722-2016 4.4.4.5: no valid timestamp), or the payload starts before its frame is known | not written; the PDU counts once | `untimed_o` |
| slip | a presenting stream's read finds its frame empty (a gap), or a PDU's first event lands on a frame its stream already wrote (an overlap: the later sample wins) | as stated; counted once per run of empty frames and once per overlapping PDU | `slips_o` |

The rules hold for a PDU of any length the depacketizer passes (a Milan
48 kHz PDU carries six events; the depacketizer's 2048-byte frame FIFO drops a
longer frame, so a PDU carries at most 252 payload beats, 504 one-channel
events, the stage's `MAX_EV_P`): the walk keeps each sample's frame, F0 and
one more per event, and once an event lies past the queue the PDU's later
events are refused with it, before a frame number could wrap. A PDU stamped
more than the late reach behind the latest domain event is late in every
event: its last event is at most 503 frames after its first, so at or before
that event's frame, which every interface has read.

The listener's Milan STREAM_INPUT counters LATE_TIMESTAMP and EARLY_TIMESTAMP
(1722.1-2021 Table 7-157) stay the RX monitor's, unchanged; the stage's
counters are its own taps.

**At stream start** a fresh stream's first sample is presented at its
presentation time. Its frames before that read empty: digital silence, with no
prefill and no slip. A bind wipe empties the stream's rows (`flush_i`, the
task #32 eviction pulse), as reset does.

**After a gPTP step** E_n and the talkers' timestamps step together. Frames
already queued keep their rows: they were placed in the old time base and the
frame count does not step. A PDU stamped in one time base and placed in the
other lands where its stamp says against the new one: late or too early when
the step reaches past the queue, and counted there; otherwise on frames off
by the step, one gap or overlap, counted in `slips_o`. Nothing re-centres
(`milan_dp_gm_steps`: across a 1.5 s grandmaster change the two PDUs the
talker stamped in the new time before this listener stepped are refused as
too early, their frames are one slip, and every other PDU keeps one offset).

**After a hold of the media clock** (a held serial clock, a servo HOLDOVER
that moves the frame grid) the frames already queued keep their frame numbers,
so they reach the pins the hold's length late: the interface's clock did not
run. The stream's later PDUs, placed against the moved grid, take over within
the queue's lead; the snapping leaves one gap or overlap, counted in
`slips_o`, and every later sample is at its nearest frame
(`milan_dp_render` `[PULLIN]`: within Ps / 2 + 100 ns).

**What replaces #386's recentres.** The #386 prefill, rails and at-switch
recentre, and #387's PHC re-base of the render stage, are retired with the
setpoint stage: every PDU is placed by its own timestamp against the domain
event, which steps with the PHC and follows the frame grid through every
source change, so no fill exists to re-centre. #645's settle recentre stays,
for the capture crossbar's LOOP queues only (`settle_recentre_p_r`). The
datapath's builder census pins the stage's flush to the bind wipe alone, and
refuses a new reader of the PHC's adjtime and settime strobes.

**The storage.** Two inferred block-RAM banks per stage, synchronous read, no
device primitive: word (s, row, lane) in bank `lane[0] ^ row[0]` at {s, row,
lane >> 1}, a 24-bit sample and its valid bit, so a beat's two samples are
two writes on two ports and a read takes one pair from each bank at one
address. Vivado out of context (`AreaOptimized_high`, the stage alone), as
of round 6 of PR #770 with the per-event late rule: 2 RAMB18, 531 LUT, 236 FF
and no LUTRAM at the 1x1 parameters (one 8-channel stream at 48 kHz); 6
RAMB36, 883 LUT, 402 FF and no LUTRAM at 8x8. Round 4's stage, which refused
a PDU stamped behind the latest event whole, measured 553 LUT, 228 FF and 890
LUT, 387 FF. These are the stage's own figures, not the routed image's.

**Out of scope.** `KL_i2s_playback` (the Arty I2S DAC) keeps its own fill law
and elastic crossing FIFO, fed by the raw render tap, unchanged.

**Where it is graded.**

| Suite | What it proves |
|---|---|
| `tb/verilator/render_queue` | the stage, byte-exact against a model of the law on two shapes (two streams and two interfaces at 8 lanes; one stream at 7), every rule, PDUs stamped behind the latest event (`[behind]`: a frame and 0.3 Ps behind, 250 and 500 frames behind with their last events ahead, at and past the late reach), the lap, the flush, the wrap; 26 planted defects |
| `tb/verilator/media_phase` `render` | two interfaces a frame apart, at their pins with the slot-MSB decoder: every sample at its presentation time, the supported range, the rules; B's constant dropped, an untimed read, a frame off, the late and the early rule removed, each killed |
| `tb/verilator/milan_dp_render` | the shipping 1x1 datapath at its pins: the first event, CRF and INTERNAL, eighteen feed phases, a source change and the serial-clock hold |
| `tb/verilator/milan_dp` `aclk` | the queue's output on the shipping shape at the true clock ratio: the arrival moved, a PHC step and a settime under the stream, the three rules, the source changes, `RENDER_STAT` |
| `tb/verilator/milan_dp_gm_steps` | the grandmaster change |
| `tb/verilator/follow_ring` | the source changes, the aligner's pull-ins and the binds of #645 and #647, with the settle recentre on the LOOP queue only |

#### The measured -0.46 Ps

#764 measured the DUT's AAF stream a constant -0.458 to -0.461 Ps from its own
CRF output, on 9 engagements, two images and two cold boots. These terms
explain all of it:

- The retired CRF divider sat on the frame grid. A simulation of the base RTL
  (`KL_crf_tx` at dev `e26f1816` beside the TDM8 master, one audio clock and
  reset, three reset phases) puts its events +40 to +60 ns after the frame
  sync at the pins: +0.002 to +0.003 Ps.
- So the constant is the old AAF stamp's distance from its own frame: the
  marker latency (one frame plus 131 ns, +0.006 Ps folded) plus the frame's
  age at the tick, until the walk latched the first pair.
- -0.46 Ps folds to +0.54 Ps. Less the marker's +0.006 Ps and plus the
  divider's +0.003 Ps, that leaves 0.536 Ps, 11.2 us, or about 559 axis cycles
  of age at 50 MHz. That lies inside the 256 to 785 cycles
  [recorded](TIME_SYNC.md#talker-capture-handoff) for a CRF lock, which a lock
  fixes, and it is the only solution in that band. The bench data cannot split
  it further, since no CSR publishes the age.

Both outputs now stamp the frame instant, so the age leaves both, and no aligner
target was chosen for it.

#### Proof

| Check | Where | Planted defects that must fail it |
|---|---|---|
| An arbitrary engagement phase (+0.44 and -0.36 Ps): inside the band within 45 s, held, the pull at most 400 ns a window, the short way | `tb/verilator/media_phase` `engage`, `engage2` | the phase term removed; its sign flipped; the rate damping removed; the slew clamp removed |
| A reference phase step, an `mr` toggle, a 15 s holdover, 15 s at INTERNAL, a 4 ppm ramp: re-acquired and held | `media_phase` `step`, `mr`, `holdover`, `internal`, `ramp` | covered by the engagement defects above |
| The phase term lets go at each event that holds it: the engaged bit (`phase_o[20]`) low within 10 ms of the step, 5 ms of the `mr` toggle, INTERNAL and the slew level, 200 ms of HOLDOVER | `media_phase` `step`, `mr`, `holdover`, `internal`, `slew` | the history hold removed (`step`); the `mr` hold removed (`mr`); the state and history holds removed (`holdover`, where either alone suffices); the state hold and the IDLE reset removed (`internal`); the slew level left out of the hold (`slew`) |
| A talker sending 4 % faster than its declared interval for one window, its timestamps on its grid: the window keeps exactly 264 samples, the cap, and the phase is held | `media_phase` `burst` | the cap removed |
| A 27 us policy slew of the local PHC: re-acquired the short way and held | `media_phase` `slew` | the short way is the window re-fold's, graded alone by det `cross`; the slew's hold is graded in the row above |
| The integrator carries every odd error exactly, the phase term off | `media_phase` `carry` | the integrator floored |
| Every DUT CRF timestamp is one of its own frame instants, and on the reference's grid | every `media_phase` case | the domain event not back-dated; the CRF output stamped 0.46 Ps off its grid |
| Three interfaces of one domain, each stamp graded at every slot's MSB pin instant; every CRF timing point a frame instant of all three | `media_phase` pins | B's constant dropped; A's and B's swapped; C's counted to the frame's end instead of its closing pair |
| The shipping talker's timestamps graded at the TDM8 pins through the whole datapath, INTERNAL and CRF, with the engagement placed across the walk's crossing; every domain event a frame's sync at the pins | `tb/verilator/capture_coherence` `[PIN]` | the live PHC at the walk; the time base latched at the tick (the engagement on the crossing); the marker latency's frame term dropped; its write term dropped |
| The walk carries its frame's instant through the coincidence law and a queued tick | `tb/verilator/chmap_capture` `[F]`, `[Q]` | the instant latched at the snapshot instead of loaded with the frame |
| The detector alone, every boundary placed exactly: samples either side of +/-Ps/2 (balanced, 129:127, 160:96, jittered) read the half-period phase and pull at the slew limit, never settled; a mean in band of samples out of it never settles; settled rises at the fourth full in-band window and not before, falls at every hold and at the first out-of-band window; a phase crossing +Ps/2 re-folds the short way; d = +/-(2^25 - 1) ns is sampled and +/-2^25 ns is not; each hold on, one cycle before and one after a window's closing edge commits no correction, none and the whole one | `media_phase` det (`sim_det.cpp`) | the tracking fold removed; the window's re-fold removed; settled from the mean alone; the snapshot reading only the valid flag; settled the engaged bit; the fold-range guard removed; the fold not centred |
| Engagements at +/-Ps/2 under 8 ns timestamp truncation and +/-48 ns jitter; a local PHC step | `media_phase` `edge`, `edge2`, `phcstep` | the PHC step left out of the hold (`phcstep`) |
| Every case: settled never reads 1 at a window whose true phase is outside the band, and `MCSRV_STAT[9]` mirrors `phase_o[21]` on every cycle | every `media_phase` loop case | settled the engaged bit (det) |
| Four AAF outputs and the CRF output of one domain with offsets 0, 1, 20,833, 20,834, 62,500, 2,000,000, 2,010,000 and 0xFFFFFFFF ns on both (and 4,294,958,333 and 4,294,958,334 on the CRF row), set at reset and at run time: every AAF timestamp a frame instant plus its row as set, to the ns; every CRF timing point a frame instant plus its row rounded by Equation (14), all 64 bits; GET_STREAM_INFO reading an AAF row as set and the CRF row as applied | `media_phase` ofs (`sim_ofs.cpp`); on the shipping datapath, `milan_dp`'s nxn legs (4x4, 8x8) grade every stamp of every output against the domain events at 2 ms, 1 ms and 2,010,000 ns, and `[NOTIFY]` the four SET_STREAM_INFO steps on an AAF output and on the CRF output | the AAF rows stamped rounded and read back rounded; the CRF output stamping its row as set; the carry dropped at its four places; on the datapath, GET_STREAM_INFO reading the CRF row as set or every row rounded (`gsi_mutants.py`); the CRF output stamping its row as set and the AAF talkers stamping theirs rounded were planted once on the nxn leg for PR #770, each failing its exact-stamp check |
| The in-tree I2S + TDM8 blend: the I2S pair and every TDM pair of each frame the crossbar banks started at its pins within +/-5 % of Ps of the banked instant, unfolded, six reset phases | `media_phase` blend (`sim_blend.cpp`) | the frame closed on its TDM pair with the TDM latency; the I2S pair copied a pop late |

`make -C tb/verilator/media_phase mutants` runs that suite's campaign as its own
target; `capture_coherence`'s run in its default target. The bench proof, the
#764 method over 10 minutes with the INTERNAL and unbind re-engagements, follows
after merge.

### Area estimate

`syn/yosys/ooc.sh KL_crf_rx`, run for this page at the AX7101 1x1 TDM8 shape,
reports 433 LUT, 544 FF, 1 RAMB18 and 147 CARRY4. Both round-1 reviews
reproduced it. That is a Yosys estimate, not a placement.

| Block | LUT | FF | RAMB18 | Basis |
|---|---:|---:|---:|---|
| M1 meter, E8 | 380 to 580 | 270 to 420 | 0 | `KL_crf_rx` without its ten Milan v1.2 Table 5.6 counters, interval tick and late/early checks; plus the format check, the group mean (a 32-bit subtract, a 21-bit offset accumulator, a 17-bit sum and a 32-bit add: about 80 to 130 LUT and 70 to 100 FF), the era logic, the two pulses and the status word; E8's 8-entry ring in place of the 256-entry block-RAM ring (about 10 to 30 LUT and under 10 FF more, one RAMB18 fewer); and the loss rule (about 40 to 70 LUT and under 10 FF, [Lost PDUs](#lost-pdus)) |
| Decode table and reference mux | 50 to 80 | 20 to 40 | 0 | a table of at most 10 entries and a 34-bit two-way mux |
| Servo select | about -10 | 0 | 0 | the 16-bit compare leaves the servo |
| A2-a | under 5 | 0 | 0 | one gate |
| D5, C1 | under 5 | 0 | 0 | one gate and a state compare |
| **Total** | **about 420 to 660** | **about 290 to 460** | **0** | Under E1 the meter would keep its RAMB18 and about 20 LUT less |

For scale, the servo itself is 871 LUT and 792 FF at this commit, as the round-1
internal review re-measured it with `syn/yosys/ooc.sh KL_mmcm_drp_servo` at the
same shape. [Area budget](AREA_BUDGET.md#isolated-synthesis-estimates) lists 814
LUT and 789 FF from an earlier record. M2 would cost one meter per AAF input:
about 2,700 to 4,100 LUT on the 8x8 shape, and 8 RAMB18 under E1. M3 would
have saved the RAMB18 that E8 removes anyway, for about 40 LUT of muxing. The
figures are re-measured by
`syn/yosys/ooc.sh` once the RTL exists, and the release fit is decided by the
placed report.

## Parent-visible changes

| Area | Change | Where |
|---|---|---|
| Requirements | FR-CLK-03: the selectable set is INTERNAL, the CRF source and one INPUT_STREAM source per AAF Stream Input; an unlisted index is refused per IEEE 1722.1-2021 7.2.32 and Table 7-141. FR-CLK-04: as a follower the entity recovers the media clock from the selected CRF or AAF stream, for the 48 kHz base format; on loss it holds over with no fallback, as this design's choice. The status row restates the #389 record as reversed for AAF. | [`FR_NFR.md:155`](../reference/FR_NFR.md), `:237`, `:238` |
| Configuration | `clocking.media_clock_sources` admits `input_stream` again, meaning one source per AAF listener. The five shipping configurations add it (D6). At the update every unit refuses its saved state once and comes up on INTERNAL (see [Source list and order](#source-list-and-order)); the release note says so. | `configs/endstation_*.yaml`, the lines listed under [Builder and entity model](#builder-and-entity-model) |
| Builder | `_load_clocking` accepts `input_stream`. `_overlay_clock_sources` emits the class order of D1 on every shape. `CLOCK_SOURCE_NAMES` gains a stream entry, and `_load_names` stops refusing `names.clock_sources.stream`. The servo prune gate is unchanged: `input_stream` needs the servo. The shape header gains the per-index kind and STREAM_INPUT tables beside `AEM_N_CLKSRC_C`. The two-source assertions of the builder's own test change. | `sw/builder/endstation_builder.py:3887-3902`, `:5018-5045`, `:2836-2853`, `:141`, `:3784-3790`; `sw/builder/test_builder.py:19580-19590` |
| Entity model | `CS_TYPE` gains `input_stream` (INPUT_STREAM, `0x0002`), and `CS_RETIRED` loses it. `clock_source_shape` returns the tables. `aem_emit.py` emits them into the ROM header. The CLOCK_DOMAIN keeps the identity list. The `clock_source_flags` value is decided ((d) item 8). Every regenerated image gets a new `entity_model_id` (IEEE 1722.1-2021 6.2.2.8). | `avdecc/aem_specs.py:22`, `:35`, `:234-241`; `avdecc/aem_descriptors.py:428-442`, `:456`; `avdecc/aem_emit.py:220-224` |
| Generated | Every shape header and AEM image, by `sw/builder/endstation_builder.py` per configuration, and the tracked `hdl/common/gen` copy by its `--write-rtl` | `hdl/common/gen/adp_shape_defaults.svh`, `configs/generated/endstation_arty_4x4/gen/adp_shape_defaults.svh`, `configs/generated/endstation_arty_8ch/gen/adp_shape_defaults.svh`, `configs/generated/endstation_arty_current/gen/adp_shape_defaults.svh`, `configs/generated/endstation_ax7101_1x1_tdm8/gen/adp_shape_defaults.svh`, `configs/generated/endstation_ax7101_8x8/gen/adp_shape_defaults.svh` |
| RTL, new | The M1 meter on `axis_clk`, as designed above: the format check, the group-mean pick, the 4,096 ns bound, the estimator D8 rules (E8: the 8-entry snapshot ring), the loss rule (a lost PDU voids its group only; the check across one voided group; the midpoint fill of a voided snapshot group), the enable, the era rules, `disrupt_p` and `mr_toggle_p`, and the status word. Generated only when the shape declares an AAF source. | beside `hdl/ieee1722/crf/KL_crf_rx.sv` |
| RTL, root | The decode and its consumers, as in [Selection decode and gating](#selection-decode-and-gating), with the one-cycle unlocked presentation; the meter on the parser bundle, its `tu` from the common-header bit, its enable from `aaf_clk_selected_r`; the meter's two pulses ORed into the restart request, which gains a `public_flat_rd` tap like the nets at `:704-706`; A2-a (D4) and C1 (D5) as ruled; the banner at `:3469-3475` rewritten for C1; the three stale comments corrected | `hdl/milan/milan_datapath.sv:607`, `:1560-1570`, `:3112`, `:3155-3156`, `:3469-3475`, `:3492`, `:5576-5578`, `:5594-5627`, `:5740`, `:5748`, `:6091-6115`, `:6153` |
| RTL, servo | `clk_src_i` and `crf_src_idx_i` become a one-bit `sel_i`; `crf_locked_i`, `crf_rate_i` and `crf_rate_valid_i` become `ref_*`. Behaviour is unchanged. The harnesses that bind these ports change with them. | `hdl/ieee1722/crf/KL_mmcm_drp_servo.sv` `sel_i`; `tb/verilator/mmcm_servo/`, `tb/verilator/mmcm_servo_autorepair/sim_autorepair.cpp`, `tb/verilator/crf_rx/crf_talker_wrap.sv`, `tb/verilator/milan_dp/sim_main.cpp` |
| RTL, unchanged | `KL_crf_rx`, `KL_crf_tx`, `KL_media_grid_align`, `KL_media_nco`, `KL_media_clock_restart` | |
| Ports, pins, parameters | No new top-level port, pin, SoC change or root parameter. The meter's presence derives from the shape header, not a new knob. | |
| Registers | Two read-only words in the unmapped `0x8E0` to `0x8F4` window beside `MCSRV_STAT`: the meter's status (locked, rate valid, the followed listener, the history-restart count, the largest timestamp deviation) and its rate in `CRF_RATE`'s units. Each needs its term in the CSR read window, or it reads zero: the trap that once hid `MCSRV_STAT`. VERSION moves. | [`REGISTER_MAP.md:1833`](../reference/REGISTER_MAP.md), `rd_in_window` in `hdl/common/csr/milan_csr.sv` |
| Gates and diagrams | Under L1 the CRF row of the decode can keep the text `pp_aecp_clk_src_index_w == AEM_CRF_CLKSRC_C`, which two gates pin; if the decode replaces it, both change with it | `scripts/check_gptp_docs.py:114`, `docs/diagrams/timesync_chain.gen.py:49` |
| Documentation | the time-synchronization design's [Media boundary](TIME_SYNC.md#media-boundary); the compliance matrix rows of (d); L6 at [`PP_DESCRIPTOR_OWNERSHIP.md:89`](../reference/PP_DESCRIPTOR_OWNERSHIP.md), with its 7.4.23.1 credit; [`ENDSTATION_BUILDER.md:990`](../ENDSTATION_BUILDER.md); [`README-parameters.md:118-119`](../../sw/builder/README-parameters.md); the feature-status ledger; this page's status | |

## Protocol-processor changes

These are a cross-repository plan, filed as
[protocol-processor #141](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/141),
"SET/GET_CLOCK_SOURCE over INTERNAL, CRF and one source per AAF input
(milan-fpga #629)".

- **RTL and microcode: none required.** The SET_CLOCK_SOURCE range check
  (`protocol-processor/hdl/aecp/ucode/gen_ucode.py:1410-1440`) and the restore
  compare (`protocol-processor/hdl/aecp/KL_aecp_nvm_writer.sv:501-503`) accept
  any index below `clock_sources_count` over an identity list, of any length.
  GET reads the stored index. The export is CLOCK_DOMAIN 0 only
  (`protocol-processor/hdl/aecp/KL_aecp_dyn_state.sv:114`, `:352`), which is
  the one domain.
- **Documentation:** L6 ([`07_memory_maps.md:135`](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/blob/b2db3a970cedbbff2f8ba813acb96122c442bc58/docs/architecture/07_memory_maps.md?plain=1#L135))
  and REQ-MDL-005 ([`00_MILAN_COMPLIANCE_REVIEW.md:420`](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/blob/b2db3a970cedbbff2f8ba813acb96122c442bc58/docs/00_MILAN_COMPLIANCE_REVIEW.md?plain=1#L420))
  state the 5.3.3.6 set as a minimum, and allow one INPUT_STREAM source per AAF
  input beside the CRF input's. They and the range-check comment
  (`protocol-processor/hdl/aecp/ucode/gen_ucode.py:1414`) credit BAD_ARGUMENTS
  to IEEE 1722.1-2021 7.2.32 and Table 7-141, not to 7.4.23.1.
- **Tests,** at the processor's top-level bench, each with a failing mutant:
  - SET_CLOCK_SOURCE over a 10-source domain accepts index 9, notifies once,
    and reads back;
  - index 10 answers BAD_ARGUMENTS carrying the current index, stores and
    notifies nothing;
  - a saved AAF index survives the D3 save and restore (the D3S1/D3R1 pair for
    REQ-AEM-013);
  - a saved index at or above a smaller image's count is refused on restore.
- **Order:** the processor issue lands first, or with the parent change. The
  parent then bumps the submodule pin, which carries the tests even though no
  processor RTL moves.
- **Status: landed at `631eeb34`.**
  [Processor PR 142](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/142)
  merged the documentation and the four tests as D3C1 to D3C4 in
  `protocol-processor/tb/pp_top`, with six mutants that each fail a named D3C
  check; D3C3 is the D3S1/D3R1 pair for an AAF index. Its only `hdl/` change
  is a comment in the microcode generator. #635 moves the parent's pin to `631eeb34`. The line citations
  above are at `b2db3a97`; at `631eeb34` the range-check comment is
  `protocol-processor/hdl/aecp/ucode/gen_ucode.py:1654-1663`, and the
  SET_CLOCK_SOURCE program with its refusal tail is `:1674-1711`.

## Test plan

### Simulation

Each new check is shown failing at the base or under a named mutant before it
is trusted, as in `tb/verilator/media_grid_align`. Every row that compares a
rate also asserts `rate_valid`, so a rate frozen at its reset value cannot
pass.

| Suite | Case | Pass | Failing mutant |
|---|---|---|---|
| A new meter suite under `tb/verilator` | A synthetic AAF stream at 0, +/-10.64, +/-50 and +/-100 ppm, ideal timestamps | `rate_valid` high; the rate equals `KL_crf_rx`'s on the equivalent CRF stimulus within 1 LSB | Decimation by 1 (every PDU kept): every 125 us spacing is outside 2 ms +/- 4,096 ns, so `rate_valid` never rises |
| Same | Timestamp error at the design point, +/-1,426 ns at +300 ppm, in four shapes: independent per PDU; a random sign per group; 10 ms periodic; and the worst case for the estimator, +/-1,426 ns held per 512 ms block with the signs of the loop's impulse response. Each runs 120 s with a pinned stimulus seed | No restart; `rate_valid` high; every rate within 360 ns of the planted rate (2J / 8, plus rounding); in the independent case within 256 ns | Rate over 512 ms (E1): the random-sign, periodic and worst-case rates leave 360 ns. Separately, bound 2,048 ns (B1): the independent case voids groups and restarts. Separately, first-PDU pick (P1): the independent case leaves 256 ns. A window does so by chance, about 8 % of windows each, so the seed and the 120 s (about 230 windows) make the failure certain: 13 of 227 windows in the desk model |
| Same | Beyond the tolerance: a random sign per group at +/-1,800 ns and +300 ppm, and independent +/-2,100 ns at 0 ppm; a one-sample step (+/-20,833 ns) and a half-sample step at each of the 16 group positions | Each error case restarts the history, and `rate_valid` stays low until the error stops and returns 2,048 picks later; each step restarts the history once | Bound 16,384 ns (B3): the +/-1,800 ns case raises no restart. Separately, the within-group void removed: the +/-2,100 ns case raises no restart |
| Same | Format: 6 samples per PDU accepted; 12 and 8 samples per PDU at 48 kHz, sparse mode, `nsr` 96 kHz and INT_24BIT refused | Only the 6-sample stream locks the meter; for the others the servo stays in HOLDOVER or IDLE | The `stream_data_length` check removed: the 12-sample stream locks the meter |
| Same | Sequence wrap: 10 s continuous, 312 wraps | Zero restarts; `rate_valid` high from 4.1 s on | Pick continuity compared without the 8-bit wrap: a restart at every wrap |
| Same | Lock and unlock | Lock after 8 PDUs; unlock 100 ms after the last | Timeout disabled: no unlock |
| Same | History restarts: `tu` edge on the common-header bit, a selection change, entry into AAF following, the bind edge, a 32-bit timestamp wrap. A lost PDU restarts nothing (the loss rows below) | `rate_valid` falls and returns after 2,048 intervals; the timestamp wrap does not restart | No restart on the `tu` edge. Separately, `tu` taken from the `tv` net (the CRF wiring): the `tu` case fails |
| Same | Periodic single-PDU loss: one PDU lost in every 1 s, and separately in every 0.3 s, each for 120 s at the design point (+/-1,426 ns, +300 ppm), independent per PDU and with a random sign per group | No history restart; `rate_valid` high from 4.1 s on and never falls; every rate within 360 ns of the planted rate | Restart on any loss (round 3's rule): `rate_valid` never rises in any of the four cases, because every restart lands inside the 4.096 s fill |
| Same | A loss in a snapshot group: ideal timestamps at +100 ppm, PDU 5 of the snapshot group at 3 x 512 ms lost, against the same stream without the loss | No restart; every rate equals the no-loss run's within 1 LSB | The snapshot taken from the next pick less 2 ms: one rate 25 ns off. Separately, a voided snapshot group restarting the history: one restart |
| Same | The bound, at +100 ppm, ideal timestamps: two lost PDUs in adjacent groups; a run of 17; a run of 2 across a group boundary; a run of 2 inside a group; single losses 32 PDUs apart for 10 s | Exactly one restart for each of the first three; none for the last two | A gap of more than one voided group accepted: no restart in the first three |
| Same | The gap bound's value, ideal timestamps, the step at the lost PDU 0 of a group: (a) at +300 ppm, a +3,900 ns step, 5,100 ns from 4 ms across the gap; (b) at -300 ppm, a half-sample step (+10,417 ns), with every timestamp before it at +1,426 ns and every one from it at -1,426 ns, 6,365 ns off | No restart in (a); exactly one in (b) | The gap bound at k = 1's 4,096 ns: a restart in (a). Separately, the bound scaled with k, 8,192 ns: no restart in (b). Any bound below 5,100 ns fails (a), and any from 6,365 ns fails (b) |
| Same | A step inside a loss-voided group, at the design point: a one-sample and a half-sample step of each sign, (a) at each of positions 1 to 15 of a group that loses its PDU 0, and (b) at each of positions 0 to 14 of a group that loses its PDU 15 | Each restarts the history exactly once: in (a) and at position 0 of (b) at the next valid pick, across the gap; at positions 1 to 14 of (b) at the step's PDU, by the deviation check before the gap | No check across a gap: no restart in any case of (a), nor at position 0 of (b), and the rate carries the step; positions 1 to 14 of (b) still restart |
| Same | Selection | Another listener's PDUs, wrong subtype, `tv` clear, a STOPPED input: none is measured | The listener compare ignored: the meter follows the wrong stream |
| Same | The meter's pulses, counted at its ports. While locked: a change of the followed listener onto a talker at the opposite `mr` level; entry from INTERNAL onto a talker at `mr` 1; exit to CRF; 100 ms of silence; an unbind and a rebind; a toggle of the followed talker's `mr`. With the enable low: talker 0 toggling its `mr` | Exact counts: no `disrupt_p` and no `mr_toggle_p` at the change, the entry or the exit; one `disrupt_p` at the silence and one at the unbind's timeout, none at the rebind; one `mr_toggle_p` at the toggle; nothing while the enable is low | No re-seed at an era start: one `mr_toggle_p` at the new talker's first PDU. Separately, an era-start lock clear reported on `disrupt_p`: one pulse at the change. Separately, `disrupt_p` tied low: none at the silence. Separately, the enable tied high: pulses while it is low |
| `tb/verilator/mmcm_servo` | One-bit select; a reference switch with the select held | HOLDOVER, then ACQUIRE with the integrator kept, then LOCKED | Switch through IDLE (W1): the integrator-kept check fails |
| Same, with the meter driving the servo's reference ports | A synthetic AAF talker at +20 ppm with +/-1,426 ns of timestamp error, 60 s in the worst-case shape, then 60 s with a random sign per group, then 60 s with independent error, one PDU lost in every 0.3 s and the talker stepped to +24 ppm at the leg's start | LOCKED within 10 s of the first PDU and never left; every window's `\|e\|` under 1,024 ns after the first LOCKED; by the end of the loss leg the servo's trim has followed the 4 ppm step within 0.5 ppm | Rate over 512 ms (E1): LOCKED is left, or never reached. Separately, restart on any loss: the rate never validates in the loss leg, so the trim stays 4 ppm off. LOCKED is held, so only the trim check fails. Separately, the meter's held lock cleared on a sequence gap: LOCKED is left at the loss leg's first lost PDU for HOLDOVER and not regained in the leg, and the trim stays 4 ppm off |
| `tb/verilator/milan_dp`, true-ratio leg | INTERNAL, an AAF source and the CRF source selected in turn, with an AAF talker and a CRF talker both present at different planted offsets (for example +20 and -15 ppm) | The media clock follows the selected talker's offset within 0.5 ppm with zero junction slips; at INTERNAL the aligner stays engaged and `SLIP_TDM` stays static (D4 = A2-a) | The decode kept as the CRF-only compare: AAF selection leaves the grid free-running. Separately, the reference mux stuck on `KL_crf_rx`: AAF selected, the clock lands on the CRF talker's offset. Separately, the aligner left disengaged at INTERNAL (no A2-a): `SLIP_TDM` moves at INTERNAL |
| Same | W2 at the root: following AAF input 0 with the servo LOCKED, a switch to a CRF stream already locked | `MCSRV_STAT` shows HOLDOVER, then ACQUIRE with the lock count cleared and the integrator kept, then LOCKED | The one-cycle unlocked presentation removed: the servo stays LOCKED across the switch |
| Same | Switches AAF to CRF to AAF, and AAF input 0 to input 1, with the two AAF talkers at opposite `mr` levels: (i) both talkers streaming, each switch repeated at 16 phases across one CRF output period; (ii) AAF input 0 to input 1 with input 1's talker silent at the switch and starting 5 ms after it; (iii) an INTERNAL dwell with AAF talker 0 toggling its `mr` | At a `public_flat_rd` tap on the restart request: no pulse at any switch, one per disruption. On the wire: exactly one toggle per output per switch, held 8 PDUs, at every phase of (i) and in (ii); none in (iii). Each output's MEDIA_RESET moves once per switch; never more than one #645 settle recentre per switch (until #632: one #386 recentre); aligner engaged throughout; `SLIP_TDM` static | No re-seed on a change of the followed listener: a request pulse at every switch onto the other talker, and in (ii) a second toggle on every output. Separately, the meter's raw lock-fall edge wired as the disruption, as the CRF term takes its raw lock edges: a request pulse at every switch. Separately, the meter's enable tied high: requests and toggles in (iii) |
| Same | Lock loss of the selected AAF and of the selected CRF stream, then return | HOLDOVER; one toggle per disruption; none on the AAF return, one on the CRF return (#761); the index unchanged; LOCKED again after the return | `disrupt_p` not ORed into the request: no toggle at the AAF loss. Separately, either edge of the selected CRF's lock dropped from the request: no toggle at that edge |
| Same | The followed AAF stream toggles its own `mr`; an unfollowed one does | Echoed once when followed, ignored otherwise | Echo ungated |
| Same | CLOCK_DOMAIN counters across a holdover, a return, a switch, and 60 s with one PDU lost in every 0.3 s | C1, as ruled: UNLOCKED moves at the loss and at the switch, LOCKED when the servo reads LOCKED again; neither moves during the PDU-loss leg. LOCKED equals UNLOCKED or UNLOCKED + 1 at every sample | C0's level (`~tu` only): no UNLOCKED at the loss. Separately, C2's level (the reference lock): LOCKED counted 8 PDUs after the return, before the servo reads LOCKED. Separately, the meter's held lock cleared on a sequence gap: the servo enters HOLDOVER at the leg's first lost PDU, so UNLOCKED moves there, and each later loss, 0.3 s on, returns it to HOLDOVER before its two-window skip ends, so LOCKED moves only after the leg: 2.6 s after it ends in the round-5 desk model. The loss leg grades this mutant alone: under C0's level, C2's level or restart on any loss neither counter moves in it |
| Same | The two meter words read over the CSR bus | Each field equals the meter's: lock, rate validity, followed listener, restart count, largest deviation, rate | The read-window term missing: both words read zero |
| Same, AECP model walk | The regenerated source set | `[AECP-MODEL]` walks every descriptor; SET_CLOCK_SOURCE accepts each listed index, reads back, and the decode follows it (the servo leaves IDLE for every stream source); `count` answers BAD_ARGUMENTS with the current index | The decode table generated from the previous shape: the last AAF index is accepted and reads back, but decodes as no source, so the follow check fails |
| `tb/verilator/milan_dp_render`, `[LAW]` (#643) | INTERNAL with the aligner engaged (A2-a), after its settled report: engaged with the error inside 1/64 sample for 2,048 ticks, within the 32,768-tick ceiling. Then a fresh stream at the INTERNAL grid's own cadence at each of 18 feed phases, a phase being a fixed delay after an observed media tick: 16 over one tick, plus +927 and +1,156 | The report arrives within the ceiling, counted from the start of `[LAW]`'s own wait, and holds through every phase. Since #632, at every phase the fresh stream's first event is the first rendered, every event is rendered once, in order, each slot's MSB at its presentation time inside +/-5 % of Ps, and the stage counts one slip, the stream's end (until #632: the #386 fill law, 14 events at every PDU end and the first event inside (8, 9] ticks) | A2-a removed (`mga_sel_w` without `int_clk_selected_r`): the aligner is never engaged at INTERNAL, so all 18 phases fail their settled check. Separately, the presentation law planted wrong at every `[LAW]` phase (`tdm8_render_mutants.py`) |
| Same, `[PULLIN]` (#647, the [settle recentre](#settle-recentre)) and `tdm8render-pullin` | INTERNAL after the settled report, a fresh stream at a `[LAW]` feed phase on the law, then T14's serial-clock hold (5,200 cycles, folded to half a sample) under the running stream, and up to 2 s of it for the settle recentre, the aligner traced every 64 ms. The explicit `tdm8render-pullin` target runs the standing phase, +1,562, after the full serial/CRF/LAW history (`--with-pullin`), plus all 18 `[LAW]` phases after boot, one leg each. The default target omits `[PULLIN]` | Presented at the timestamp before the hold; exactly one settle recentre after it (#645, for the LOOP queues), with `SLIP_LB` static from it on; the presentation stage counts the hold's slips during the transient and none after it, and every event after the window is at the frame nearest its presentation time, within Ps / 2 + 100 ns (#632; until #632 the render stage executed the settle recentre and was graded back on its fill law) | The settle recentre never pulses: no recentre after the hold |
| `tb/verilator/follow_ring` (#645, #647) | The real meter, CRF receiver, servo (its silicon loop, 512 ms windows), NCO, aligner, loopback ring, domain media event and presentation stage (#632), with `milan_datapath`'s decode, reference mux, A2-a select, the settle recentre's arming edges and the settle recentre copied verbatim. Lane B8 uses both peer offsets, -11.02 and +0.82 ppm against the DUT's -5.1 ppm INTERNAL clock. `b8`: the INTERNAL-to-AAF set, then AAF to CRF and CRF to AAF; `pullin`: a 52 us serial-clock hold at INTERNAL under a stream on the DUT's own clock; `bind`: bench lane B17's cycles 5, 4 and 9 at INTERNAL as measured, with uniform 0 to 5 us of lateness, then cycle 5 under CRF following ([A bind at INTERNAL](#a-bind-at-internal)). `sweep-b8` and the tail run: 16 set phases over one INTERNAL beat at no lateness, 0 to 5 us, 2 us plus a 1e-4 tail of 0 to 24 us, and 0 to 60 us; `sweep-pullin`: 16 feed phases over one tick at holds of 52 and 56 us; `sweep-bind`: all ten B17 cycles at 16 first-PDU phases over one tick, without lateness and with 0 to 5 us. `small_pulls.py` adds fine holds, a no-hold leg and two pulls on each side of recovery; `quiet_distributions.py` requires all 128 phases and complete signed histograms; `settle_control.py` checks the controller at all four axis rates | One settle recentre per transient, 4.096 s after LOCKED under following; at most the declared transient's slips before it; after it, from the end of the PDU the loopback ring decided on, no loopback slip, the loopback ring centred (nominal margin in (5, 6] ticks), with at least one tick on both the empty and full sides; the presentation stage on its law (every event once, in order, at the frame nearest its presentation time, and no slip) after it and across it. A stream-to-stream switch slips nothing and moves the ring under 0.1 tick before its settle recentre. At INTERNAL each bind's first PDU arms one settle recentre, which fires 2,048 ticks later, and the bind's stream is on the presentation law from its first PDU; no `SLIP_LB` change through B17's bursts for a bind priming inside B17's window (9.427 to 24.565 us) at the leg's and `sweep-bind`'s phases; the ring centred after it. Finer phase grids find an in-window one-pair dup before the ring acts, pre-existing on dev and not removed by the arm ([#743](https://github.com/kebag-logic/milan-fpga/issues/743); [A bind at INTERNAL](#a-bind-at-internal)). Under following a bind arms nothing. | `mutants.py`: the settle recentre never pulses (no recentre after the pull-in); it is withheld from the loopback ring (the ring is not centred); under following it waits for the aligner's band, not 8 LOCKED windows (it fires before the LOCKED dwell); it empties the presentation stage too, the shape of the retired #386 recentre (the PDUs queued across it are lost); W1, a switch through servo IDLE (the ring moves more than 0.1 tick); OVERSHOOT, the loopback target one past the depth (a drop a PDU after the decision, which a 1 ms grace would have hidden); SINGLE-DROP, an incomplete full-side action; HELD-DUP, every held pop counted as a dup (the walk before a pair's first commit, the `[LRC]` counter check and the span counter check fail); STARVED-HELD-DUP, a held pop counted only on a still-empty pair (that walk and the `[LRC]` counter check fail); NO-ARM, a fine hold that arms no recentre; NO-RECOVERY, two actions from one hold; HIGH-ARM, a +9-cycle peak that arms no recentre; QUIET-ARM, pending correction without a hold; NO-BIND-ARM, the bind arm removed (every bind slips at B17's first burst); BIND-RISE, the arm at the bind's rise (cycles 4 and 9, whose first PDUs come after the 42.7 ms recentre, slip); FOLLOWING-ARM, the arm ungated under following (a bind under CRF following arms) |
| `tb/verilator/chmap_capture`, `[LRC]` | One 4-channel stream of the LOOP bucket, its six-event PDUs at one beat per cycle, `lb_recentre_i` pulsed before a PDU starting with none, four, five, six or ten events of the previous PDU left; none left with a walk between the PDU's first beat and the second pair's first commit, and the same stimulus without the pulse; unprimed; flushed after the pulse; the pulse on a PDU's first beat | None left holds five pops, four holds one pop, five moves nothing, six drops one and ten drops five, on both pairs in lockstep; the following PDU proves the action occurs once; an unprimed stream ignores the pulse, a flush cancels it, a pulse on a PDU's first beat acts at the next PDU; neither slip counter moves, including for a held walk on a pair still empty because its first commit of the PDU has not landed, where the same walk without the pulse counts one dup | (the module's own leg; the integration's planted controls are follow_ring's) |
| `sw/builder` tests | `input_stream` accepted; the class order on every shipping shape and on a listener-only shape without INTERNAL (CRF at 0); the servo prune refusal; the shape tables; `entity_model_id` moves | All pass | A planted overlay in L2 order fails the order check |

**Why the switch row has three checks.** The round 3 evidence on PR #631
drives the unmodified `KL_media_clock_restart.sv` in the pinned HDL simulator
with an AAF output and a CRF output, each PDU reported some cycles after its
launch:

- the switch alone gives exactly one toggle per output at every switch phase:
  1,600 of 1,600 at cycle resolution on a scaled clock, and 32 of 32 at
  100 MHz with 125 us and 2 ms PDU periods;
- a missing re-seed with the new talker starting 5 ms after the switch gives
  a second toggle on both outputs at every phase, 1,600 of 1,600 and 32 of 32,
  so check (ii) kills it whatever the phase;
- the same mutant with the new talker already streaming shows on the wire at
  only some phases, 17 % scaled and 27 % at 100 MHz, so check (i) alone could
  pass with it;
- a second request 1 to 4 cycles after the switch, which is what an era-start
  lock clear on `disrupt_p` would raise, never reached the wire: 0 of 13,056
  trials over two report latencies on each clock.

So the era-start rule has no wire-level mutant. It is graded at the meter's
ports and at the request tap, where every one of its mutants fails at every
switch. The request tap is a harness probe on a net, as `crf_clk_selected_r`
already is (`hdl/milan/milan_datapath.sv:705`); it adds no port or register.

**The render law's grading instant (#643), retired.** Until #632 the suite
graded #386's fill law at the setpoint stage's own reference, the PDU end,
with an ambiguity window where a pop met a PDU end
([ruling](https://github.com/kebag-logic/milan-fpga/issues/643#issuecomment-5973450039),
[round 2](https://github.com/kebag-logic/milan-fpga/issues/643#issuecomment-5974715857)).
The presentation law has no such boundary: the stage places every event by its
timestamp, so `[LAW]` grades each event at the pins against its presentation
time, and the `tdm8render-law-boundary` scan, which measured that window's
walk, is retired with it.

- **What is graded through a pull-in.** T30's INTERNAL window opens while the
  aligner is still pulling the grid in after T14's serial-clock hold. Its
  pins are graded at their presentation times, with the hold's slips counted
  during the transient. Until #632 a stream running through such a pull-in
  kept the displacement the pull gave it
  ([#647](https://github.com/kebag-logic/milan-fpga/issues/647)), and the
  [settle recentre](#settle-recentre) moved it back; the presentation stage
  needs no recentre, and `[PULLIN]` grades it on a running stream.
- **The boot pull-in.** From boot, at the model's 100 MHz, the aligner's
  error swings from about -200 cycles through zero to about +49 and then
  decays over some 10,000 ticks. The swing through zero spends just over
  2,048 ticks inside the settle band, so the declared report can be met at
  that crossing. The full leg reaches `[LAW]` long after it; the short
  `--law-only` leg dwells past it, as `--crf-only` does. This overshoot is
  measured at the INTERNAL boot pull-in only.
- **The shortened epoch history (#657).** `--epoch-only` skips `[SERIAL]`.
  It therefore takes `--crf-only`'s existing boot pull-in dwell.
  Its old 120 ms post-selection wait started during boot, and its four #386
  recentre checks observed zero actions. #632 retired those checks with the
  #386 source-change trigger; the epoch's selections are graded at the pins
  with no slip, and the settle recentre remains a separately tested action.

### Bench

The B6 method (PR #630) unchanged: the identity gate, the analysis tool proven
on synthetic captures first, the format rule before every bind (the listener
takes the talker's format, never the reverse), clock sources set only on the
listener and read back, and a full restore with read-back.

| Case | Set-up | Pass |
|---|---|---|
| B AAF | The reference peer's AAF talker bound to the DUT's STREAM_INPUT 0; the DUT's CLOCK_DOMAIN set to the source located there (index 2, D1 = L1) and read back; the tone runs from the DUT's TDM input through its AAF talker to the peer's listener on the peer's own clock | Servo LOCKED within 15 s of the set and never left during the capture; 0 net steps between the DUT's TDM clock and the peer's output; tone blocks at the 24-bit floor outside capture-path losses; `SLIP_TDM` static; the meter's history-restart count unchanged after lock. Its largest timestamp deviation is recorded: the measurement of the reference peer's AAF timestamp regularity that the design's assumption lacks |
| B CRF | B6's case B CRF repeated on the new image | As B6 |
| B INTERNAL, control | The DUT on INTERNAL with the peer's streams bound | The metric shows the mismatch, as in B6 |
| A1 on the new image | The DUT on INTERNAL; the peer follows the DUT's AAF stream, as B6 ran it | Passes, as in B6 |
| A2 at INTERNAL | As B6 | Passes (D4 = A2-a) |
| INTERNAL accuracy | The DUT on INTERNAL; its media clock against the reference peer's, by B6's frame-rate ratio of two hardware-clocked captures | Recorded as an observation, not graded ([owner decision](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5937848189)). Milan v1.2 7.4's +/-50 ppm and the known risk in [Limits](#limits) are its context |
| A2 under following | Not run as a bench case: a peer that follows the DUT while the DUT follows the peer has no reference (see [Limits](#limits)). B AAF and B CRF grade the same chain: a static `SLIP_TDM` means the DUT's packet grid and physical grid agree, and so do its AAF and CRF outputs | Graded through B AAF and B CRF |
| Switch | The DUT switches between the peer's AAF and CRF streams while its talker streams to the peer's listener | One MEDIA_RESET per switch on the DUT's talker (Milan v1.2 Table 5.4); the servo LOCKED again after each; tone at the floor outside the switch |
| Lock loss | Unbind the followed stream for 10 s, then rebind | Servo HOLDOVER, then LOCKED; the DUT talker's MEDIA_RESET moves once; GET_CLOCK_SOURCE unchanged throughout; the CLOCK_DOMAIN's LOCKED and UNLOCKED move as D5 rules and keep the 5.3.11.2 invariant |
| Synthetic controls | Slips and drift planted in a synthetic capture | Each found at its planted size |

## Decisions

| ID | Question | Options | Ruling | Ruled by |
|---|---|---|---|---|
| D1 | Source order | L1, L2 | **L1**: the CRF index stays 1 on every shape that declares INTERNAL and CRF, independent of the listener count, so procedures, scripts and checks that select CRF by index keep their meaning. The saved-state reason given in round 1 is withdrawn: no saved selection crosses the update under either order | [Rulings on round 3](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5937449258): L1 stands, on index stability |
| D2 | AAF measurement | M0, M1, M2, M3 | **M1**, with round 2's input contract: the 48 kHz base format only, the group-mean pick (P2) and the 4,096 ns bound (B2). It "keeps the mean of each 16", with its rate from D8 | [Rulings on round 1](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5935520588): M1. [Rulings on round 3](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5937449258): the wording confirmed |
| D3 | Switching between two followed sources | W1, W2 | **W2** | [Rulings on round 1](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5935520588) |
| D4 | A2 at INTERNAL | A2-a, A2-b, A2-c, A2-0 | **A2-a**: the aligner engaged at INTERNAL too, in this issue's fabric lane. It reverses the recorded INTERNAL free-run rule. Its INTERNAL accuracy is a known risk ([Limits](#limits)) | The owner: [D4 = A2-a](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5937643550); [the known risk](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5937848189) |
| D5 | CLOCK_DOMAIN LOCKED and UNLOCKED | C0, C1, C2, C3 | **C1, with E8**: unlocked while a followed source's servo is not LOCKED. It reverses the recorded LOCKED-equals-`~tu` rule while following, for the reason given above. Under E8 and the loss rule the counters move only at a loss of the stream, a return and a switch | [Rulings on round 3](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5937449258) |
| D6 | Shipping configurations | all five, or the AX7101 1x1 TDM8 first | **All five**, in one regeneration, because each moves `entity_model_id` once. Every unit loses its saved state at that update | [Rulings on round 1](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5935520588) |
| D7 | Phase alignment (IEEE 1722-2016 10.8, 4.3.5) | in #629, or a new issue | **A new issue**: [#632](https://github.com/kebag-logic/milan-fpga/issues/632), since implemented for a followed CRF stream ([Phase alignment](#phase-alignment)) | [Rulings on round 1](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5935520588) |
| D8 | The AAF meter's rate estimator | E1, LS1, E4, E8, L | **E8**: a two-point difference over 4.096 s from an 8-entry snapshot ring. It is the only option that meets the servo's lock test under every error shape of 10.8 size without changing the servo: 753 ns worst case in closed loop at +/-1,426 ns. One RAMB18 fewer than round 2's meter; the rate is valid 4.096 s after a history restart instead of 512 ms. Round 4 adds the loss rule, so a lost PDU no longer restarts it ([Lost PDUs](#lost-pdus)) | [Rulings on round 3](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5937449258): E8. [Round 4 assignment](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5938156583): the loss rule, option (b) |

The `mr` treatment of a followed AAF stream (a toggle on its loss and an echo
of its toggles) and the holdover without fallback are this design's choices
under (b) and (c). They are stated in the design rather than asked, and a
ruling can change either.

## Limits

- **Desk work only, when written.** No RTL of this design existed then; lane
  M2's suites now grade it ([Implementation notes](#implementation-notes)).
  Round 3 ran the unmodified `KL_media_clock_restart.sv` in the pinned HDL
  simulator to grade the switch test. The area estimate rests on one
  out-of-context measurement of `KL_crf_rx`. The meter's numbers come from a
  desk model of its rules, not of any talker or network. Round 4's loss rule
  and round 5's deviation check up to a gap are shown there only.
- **The closed-loop figures are a model of the servo's PI, not of its RTL.**
  The model takes the PI's shifts, clamps and slew limit and the lock rule
  from `KL_mmcm_drp_servo.sv`, on a plant of gain 1 one window late, with
  +/-20 ns of local window quantisation. For the loss legs, round 5 adds the
  state machine's HOLDOVER and two-window skip (`:562-579`, `:613-618`) and
  the meter's lock. The fine phase-shift actuator, the
  PHC step and policy-slew guards and the gPTP plane's own wander are not
  modelled. The E8 bound has 271 ns of margin at a plant gain of 1, and 134 ns
  at 1.2. The servo row with the meter in front of it is what proves it.
- **The CRF path has the same property.** `KL_crf_rx`'s 512 ms two-point rate
  meets the lock test under every error shape only for error under about
  255 ns per timestamp in closed loop (1,024 / 4.01); it assumes 384 ns
  (`hdl/ieee1722/crf/KL_crf_rx.sv` `TS_JUMP_NS_C`). B6 found the CRF path locked on
  the bench. The ruling keeps `KL_crf_rx` unchanged, so this is outside #629
  and is filed as [#633](https://github.com/kebag-logic/milan-fpga/issues/633).
  Its rate also restarts on any sequence gap (`:405-407`), which the loss rule
  here would address if #633 takes it.
- **INTERNAL accuracy under A2-a is a known risk.** A2-a puts INTERNAL on the
  audio MMCM plan plus the error of the board oscillator the audio clock is
  derived from. The plan is 10.64 ppm under nominal (plan A); a TDM-master
  shape takes plan B, 0.66 ppm under (`sw/litex/milan_soc.py:347-356`). On
  the AX7101 shapes the source is the board's 200 MHz oscillator
  (`:232`, `:341`). So, on plan A, A2-a meets Milan v1.2 7.4's +/-50 ppm at
  INTERNAL only for an oscillator grade of +/-39 ppm or better (+/-49 ppm on
  plan B). The part does not mark its grade. By the
  [owner's decision](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5937848189)
  the grade is assumed adequate, and it is unconfirmed. No PLL-plan search or
  per-grade analysis is required, and a closer plan may be taken only if it
  costs nothing. The bench records this unit's INTERNAL clock against the
  reference peer as an observation ([Bench](#bench)). The Arty shapes take
  their 100 MHz input instead (`:228-230`), to which the same arithmetic
  applies.
- **PDU loss beyond the loss rule's bound.** Two adjacent voided groups
  restart E8's history, and the rate is then invalid for 4.096 s. Under
  independent loss that costs validity gradually, with no threshold. The rate
  is valid about e^(-4.096 x 500 q^2) of the time, with
  q = 1 - (1 - p)^16: about 60 % at 8 lost PDUs a second, 37 % at 11, and
  about 1 % at 24 ([Lost PDUs](#lost-pdus)). A locked servo holds its trim and
  stays LOCKED while the rate is invalid. A cold start still locks, later as
  loss grows: in the desk model's median, 7.8 s at 8 lost PDUs a second,
  17.3 s at 11 and 288 s at 24. Only gaps that recur within every 4.1 s keep
  the rate invalid for good. The meter's restart count shows it.
- **The baseline is cited through PR #630.** B6's findings page merged into
  dev at `7f0927bb`, after this page's base, so this branch does not carry
  it.
- **No measured AAF timestamp quality.** The meter is designed for the 10.8
  talker bound plus the CRF timing points' error. An AAF talker on its own
  clock has no clause bound; the bench lane measures the reference peer's.
- **No loop detection.** Two entities that each follow the other's stream have
  no reference. Milan v1.2 5.3.11.1 leaves correct clock sources to the user,
  and 7.6 leaves election to a controller.
- **48 kHz, 6 samples per PDU, normal timestamp mode only.** The audio MMCM
  plan is fixed at 24.576 MHz (`sw/builder/endstation_builder.py:3937-3955`)
  and the CRF base frequency is 48 kHz, so the meter refuses other rates and
  formats rather than scaling them.
- **Saved state at the update.** Every unit loses its saved state once when the
  regenerated image first boots.
- **Rx media lock is unchanged.** The RX monitor's unused external-clock
  media-lock rule stays #74's ledger item 3.

## Implementation notes

Lane M2 implemented this page. Where a statement above did not hold as
written, the implementation and the place it is recorded are:

| Statement | What M2 did | Where |
|---|---|---|
| Registers: "VERSION moves" | VERSION stays `0x0002_0060`, as for #443's `RENDER_STAT`: the release step owns the minor bump. Kept by the [ruling on #629 (comment 5946491571)](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5946491571) | [`CHANGELOG.md`](../../CHANGELOG.md), [`REGISTER_MAP.md`](../reference/REGISTER_MAP.md#0x8e0-----aaf-clock-meter--629-kl_aaf_clock_meter) |
| Builder row: "a listener-only shape without INTERNAL (CRF at 0)" | The loader refuses a configuration with no talker, so no such shape builds; the rule is graded at `_overlay_clock_sources` directly | `sw/builder/test_builder.py` gate 33 |
| AECP model walk: "the servo leaves IDLE for every stream source" | The servo leaves IDLE only on a locked reference (`KL_mmcm_drp_servo` IDLE), and the walk streams nothing; the walk grades the decode, the servo's select and the meter's status word instead | `tb/verilator/milan_dp/sim_nxn.cpp` `[CLKSRC-WALK]` |
| Servo row with the meter in front: suite `tb/verilator/mmcm_servo` | In `tb/verilator/aaf_clock_meter` (`sim_servo.cpp`, 180 s): that suite builds the meter, and `mmcm_servo`'s default target already runs its clean checks close to the 1800 s guard (#545) | the `aaf_clock_meter` row of [`TESTING.md`](../testing/TESTING.md) |
| Counter row: "60 s with one PDU lost in every 0.3 s" | 3 s at the root: 60 s costs about 20 minutes there, past the suite guard, and the leg's mutant fails at the first lost PDU. The 60 s loss leg with the meter in front of the servo runs in the meter suite | `tb/verilator/milan_dp_mclk`, `tb/verilator/aaf_clock_meter/sim_servo.cpp` |
| Counter row at the root | The ownerless elaboration holds `tu` at 1, so a test double of `KL_ptp_clock_validity` supplies a valid `tu` in that suite only | `tb/verilator/milan_dp_mclk/clkv_double.sv` |
| Switch row: "one #386 recentre" per switch | Graded over 0.8 s gaps until #632 retired the #386 recentre with the setpoint stage. Since then the 16-phase sweep grades never more than one #645 settle recentre per switch (none queued), the 0.8 s row the request and the toggles, and `follow_ring`'s `[SW]` legs one settle recentre per switch, 8 LOCKED windows after LOCKED | `tb/verilator/milan_dp_mclk`, `tb/verilator/follow_ring` |
| Area: the meter at 270 to 420 FF | 617 FF out of context: the per-PDU and group-end pipelines register their 32-bit operands. LUT, 559, is inside the estimate | `syn/yosys/ooc.sh KL_aaf_clock_meter` (Yosys out of context: 559 LUT including 16 LUTRAM, 617 FF, 0 RAMB18, 0 DSP, since #927's group reference; 574 LUT and 636 FF before it); [#629 STOP, item 8](https://github.com/kebag-logic/milan-fpga/issues/629#issuecomment-5946475441) |
| AECP walk mutant: "the decode table generated from the previous shape" | Planted as the decode table one source short in the root suite's schemata, where the last AAF index then decodes as no source | `tb/verilator/milan_dp_mclk/mclk_mutants.py` id 14 |
| History restarts row: "`tu` taken from the `tv` net (the CRF wiring): the `tu` case fails" | The meter takes `tu` as a port, so this wiring mutant is planted where the wire is: the root suite binds the meter's `tu_i` to `avtprx_tv_bit`, and its leg A row, the followed talker's `tu` set and then cleared, must fail | `tb/verilator/milan_dp_mclk/mclk_mutants.py` id 15 |

After M2, #645 and #647 added the [settle recentre](#settle-recentre)
([ruling](https://github.com/kebag-logic/milan-fpga/issues/645#issuecomment-5982568394)):
the "one #386 recentre" of a switch above was the at-switch one, and the
settle recentre followed it once the plane had settled; #632 retired the
at-switch one with the setpoint stage. Its suites are
the `follow_ring`, `[PULLIN]` and `[LRC]` rows of the
[simulation plan](#simulation). #645's bind round then added the arm at a
listener bind's first PDU at INTERNAL ([A bind at INTERNAL](#a-bind-at-internal)),
graded by `follow_ring`'s `bind` leg and `settle_control.py`.

#632 and #764 then added [phase alignment](#phase-alignment) for a followed
CRF stream: the servo's phase term against the domain media event, the CRF
output and the AAF talkers stamping that event, and the per-interface
constants. The `media_phase`, `capture_coherence` `[PIN]` and `chmap_capture`
rows of that section's proof table grade it.
