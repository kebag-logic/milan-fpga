# Milan v1.2 endpoint  -  Functional & Non-Functional Requirements (FR/NFR)

**System:** a small **Milan v1.2** audio endpoint (PAAD  -  Professional Audio AVB
Device)  -  a **stereo (2-channel) talker + listener at 48 kHz**  -  implemented on
the fully-FPGA RISC-V platform (VexiiRiscv + LiteX on Alinx AX7101). The
release uses one control hart: in the split placement it is RV32IM with a 16 KiB two-way instruction cache
(64-byte lines, one refill at a time) and an 8 KiB direct-mapped data cache; in the all-fabric placement it is RV32I
and stays cacheless (NFR-SCOUT-01).
The release scales media capacity through fabric stream contexts, channels, sample rates, and, in future profiles, replicated physical ports.

- **Current Milan v1.2 implementation verdict:** [`../testing/MILAN_V12_AUDIT_2026-08-16.md`](../testing/MILAN_V12_AUDIT_2026-08-16.md)
- **Current entity definitions:** [`configs/endstation_*.yaml`](../../configs) through the [end-station builder](../ENDSTATION_BUILDER.md)
- **Platform & phasing:** the completed PS-to-fabric migration plan (#259, in git history)
- **Shipping HW AEM/AECP design:** the former root engine and its design page are
  **deleted** (2026-08-13); AECP now lives in the pinned `protocol-processor`
  submodule's AECP uCPU. The current served-command inventory and root
  integration boundaries are recorded in the implementation-status ledger in
  Section 2.0.

Requirement keywords per RFC 2119 (**MUST / SHOULD / MAY**). Each requirement has a
**priority** (M=MUST, S=SHOULD, C=MAY), a **source**, and a **verification method**
(T=test, A=analysis, D=demonstration, I=inspection).

---

## Contents

- **[1. Scope, actors, and the baseline system](#1-scope-actors-and-the-baseline-system)** -- What "the baseline endpoint" concretely means, plus the `P_CH`/`P_SI`/`P_SO`/`P_SR`/`P_PORTS` parameter table every later requirement is written against. States the asymmetry that drives Section 2.7: the talker is fixed stereo, the listener is format-adaptive.
- **[2. Functional Requirements (FR)](#2-functional-requirements-fr)** -- Opens with **[Section 2.0, the implementation-status ledger](#20-implementation-status-after-the-protocol-processor-substitution-2026-08-13)**: which groups the protocol processor owns, which AECP commands it serves, which dynamic outputs the root integration does not yet consume, and which mandatory requirements remain open. Read it before any row, and read a refusal as a refusal. Then nine subsections of MUST/SHOULD rows with priority and verification method, covering ADP through AECP/MVU, ACMP, MAAP/SRP, clocking, streaming, QoS and management.
- **[3. Non-Functional Requirements (NFR)](#3-non-functional-requirements-nfr)** -- The line-rate, packet-rate, timing, resource, fabric scale-up, and future multi-port bounds for the one-hart bare-metal product.
- **[4. Scalability architecture](#4-scalability-architecture)** -- How configuration grows fabric streams, channels, rates, and optional endpoint replicas with one control hart, bounded protocol service and fabric media deadlines.
- **[5. Steps to comply with Milan v1.2 (procedure)](#5-steps-to-comply-with-milan-v12-procedure)** -- The ordered twelve-step path from bare platform to conformance run, each step citing the FRs it discharges. Ends with the explicit out-of-scope list -- redundancy, gPTP delayAsymmetry, rates beyond 192 kHz, AEM authentication.
- **[6. Traceability (summary)](#6-traceability-summary)** -- One compact table joining each functional area to its Milan clause, its entity-model artifact, and its plan milestone -- the index to use when you need "which requirement covers this".
- **[7. Verification approach](#7-verification-approach)** -- Which evidence class answers which kind of requirement: Verilator harnesses for leaf blocks, controller, fabric-gPTP and CSR tooling for interop, YAML models for PDU byte-exactness, and repetition at full profile for the scale claims.

## 1. Scope, actors, and the baseline system

### 1.1 Baseline (the "small" endpoint)
One entity, one network port, on **one softcore**:

```
   Controller (Hive / avdecc_l2.py)                Media (AVB peer / DAC)
            │  1722.1 AVDECC (L2)                          │ audio
            ▼                                              ▼
   ┌───────────────────────── AX7101 (xc7a100t) ────────────────────────┐
   │  VexiiRiscv core0, bare-metal RV32I firmware                       │
   │   • boot policy, CSR init, identity, persistence, UART diagnostics │
   │   • ADP/AECP/ACMP/MAAP + SRP: the protocol processor, in fabric    │
   ├───────────────────────────────────────────────────────────────────┤
   │  FPGA datapath (HW): integrated gPTP default owner + PHC steering  │
   │    GMII MAC ─ AVTP talker/listener (no classifier/CBS in the trunk)│
   └───────────────────────────────────────────────────────────────────┘
                                   │ GMII 1 GbE
                                   ▼  AVB/TSN network (bridge)
```
Baseline stream profile, 48 kHz, 32-bit, Class A (2 ms, 8000 pkt/s), + a CRF
media-clock stream:
- **Talker:** 1 AAF source, **fixed stereo (2 ch)**  -  "stereo" is a talker property.
- **Listener:** 1 AAF sink, **format-adaptive**  -  advertises the Milan Base Audio
  Formats (1/2/4/8 ch @48 kHz) and adapts `current_format` to the connected talker
  via `SET_STREAM_FORMAT` (Milan v1.2 Section 5.4), rendering the mapped stereo subset.

### 1.2 Scaling parameters (referenced throughout)
| Param | Meaning | Baseline | Scale-up target | Scale-out lever |
|-------|---------|----------|-----------------|-----------------|
| `P_CH` | channels per stream | 2 | 8 → 64 |  -  |
| `P_SI` / `P_SO` | stream sinks / sources | 1 / 1 | 8 / 8 | fabric contexts |
| `P_SR` | sample-rate set | {48k} | {48,96,192k} |  -  |
| `P_PORTS` | AVB interfaces / entities | 1 | 1 | future replicated fabric endpoint |

The release CPU count is fixed at one.
Media capacity grows through fabric contexts, channels and sample rates.
Control state grows through static, entity-sized contexts in the selected owner.
Each supported shape must meet Section 3.4 service bounds.

The diagram above describes the all-fabric placement.
Until the switch-over, a build selects each control function's placement.

The split build is the shipping default since the flip (#665 S13).
The all-fabric build stays built and gated until the switch-over.

The switch-over needs the full qualification: all streams, counters and the audio soak.
Mark II then runs every control protocol as firmware only.

No all-fabric option remains after it (NFR-SCOUT-02).
See the [placement contract](../ARCHITECTURE_HW_SW_SPLIT.md#1-ownership-rule).

### 1.3 Actors
AVDECC **Controller**; peer **Talker**/**Listener** entities; **802.1AS**
grandmaster/bridge; **SRP** bridge; local **media** app.

---

## 2. Functional Requirements (FR)

### 2.0 Implementation status after the protocol-processor substitution (2026-08-13)

**Read this before any row below.** A requirement is what the system must do;
this ledger is what it currently does. **No requirement has been deleted or
downgraded to make the page look green** — several are simply not met, and
say so.

One row changed level by a recorded decision, not to look green. FR-MVU-02
now carries the RECOMMENDED level that Milan v1.2 itself gives its four
commands ([owner decision on #510](https://github.com/kebag-logic/milan-fpga/issues/510#issuecomment-5789766089),
2026-09-23). Those commands still answer `NOT_IMPLEMENTED`, and Section 2.3
says so.

Until the switch-over, this ledger describes the all-fabric placement.

It does not claim Mark II firmware integration or timing acceptance.
F0 and F1 are merged, default-off foundations for that integration.

On 2026-08-13 this repository's own ADP advertiser, ACMP talker and listener,
AECP/AEM engine and lwSRP applicant were **deleted** and replaced by the
pinned `protocol-processor` submodule (architecture of record v2.0), wrapped
by `hdl/milan/KL_pp_shadow.sv` and instantiated unconditionally. The
processor owns **ADP, ACMP, SRP — and now AECP**: its AECP uCPU has landed and
the entity is reachable on AECP.

**What that engine does, exactly.** The processor's concrete operation decode is
the `OP_*_C` table in `protocol-processor/hdl/aecp/KL_aecp_engine.sv`. The
canonical documented inventory is the Milan feature status ledger, whose check
also matches the compliant bench's served-operation table. The engine includes
`READ_DESCRIPTOR`, `ACQUIRE_ENTITY`, `LOCK_ENTITY`, entity and configuration
operations, stream and clock getters, sampling-rate operations,
`SET_CLOCK_SOURCE`, Identify control, `GET_STREAM_INFO`,
`GET_AVB_INFO`, `GET_AS_PATH`, `GET_COUNTERS`, `GET_AUDIO_MAP`, unsolicited
registration, and Milan `GET_MILAN_INFO`. `READ_DESCRIPTOR` has command-specific
`SUCCESS`, `NO_SUCH_DESCRIPTOR`, and `BAD_ARGUMENTS` paths. `ACQUIRE_ENTITY`
returns `NOT_SUPPORTED`, never `SUCCESS`, with the zero-owner command form
required by Milan Delta 7. The validator silently refuses a foreign target and
an AECP response presented as input. Unsupported commands receive a conformant
fallback response, but that fallback does not implement their required behavior.

**Read the ledger with that in mind: an echo is not an implementation.** A row
below that reads NOT IMPLEMENTED is not describing silence. It describes a
device that answers "no" correctly and does not perform the operation. The
end-station builder generates `aem_desc.bin`, `aem_desc.json`, and
`aem_desc.map` from the selected configuration. The tracked bare-metal deployment
packages the paired artifacts; firmware verifies the generated length and CRC and copies the image to
`PP_DESC_BASE_P` before entity enable. A custom integration that omits that step
still fails closed with `BAD_ARGUMENTS`. The Table 5.22 counter-change producer,
the other root-observed notification triggers, and the departing-controller
monitor are implemented at 0x0055. Saved-state persistence is partial.

These repeated claims are checked against the
[Milan feature status ledger](MILAN_FEATURE_STATUS.md):

<!-- milan-feature-status:start -->
| Feature ID | Status | Canonical value |
|---|---|---|
| `aem.served-command-set` | `implemented` | - |
| `aem.acquire-entity-refusal` | `not-supported` | - |
| `aem.mandatory-missing-set` | `implemented` | - |
| `crf.media-clock-consumption` | `implemented` | - |
| `aaf.media-clock-following` | `implemented` | - |
| `state.nonvolatile-persistence` | `partial` | - |
| `notifications.change-events` | `implemented` | - |
| `notifications.controller-liveness` | `implemented` | - |
<!-- milan-feature-status:end -->

| Requirement group | Verdict | Where it lives now |
|---|---|---|
| **FR-DISC-01..05** (ADP) | **OWNED BY THE PROTOCOL PROCESSOR** | `KL_adp_engine`. Advertisement content is the entity model via `adp_shape_defaults.svh`; `available_index` is published to the CSR plane. The historic `ADP_CTRL.en` still enables the entity (ORed with `PP_CTRL[0]`), but the ADPDU *content* CSR words are write-only scratch that reach nothing |
| **FR-ENUM-01** (`READ_DESCRIPTOR`) | **IMPLEMENTED AND SUPPLIED** | The uCPU's descriptor store fetches over a read-only master at compile-time `PP_DESC_BASE_P`. The builder generates the image, JSON manifest, and map; bare-metal firmware verifies and copies the paired image from QSPI before entity enable. An omitted or invalid image fails closed with `BAD_ARGUMENTS`, a locate miss returns `NO_SUCH_DESCRIPTOR`, a late load heals without reset, and the 4096-cycle watchdog prevents a stalled memory path from hanging the responder |
| **FR-ENUM-02** (the Milan-mandatory descriptor tree) | **IMPLEMENTED IN THE TRACKED BUILD FLOW** | The selected entity configuration generates the mandatory descriptor tree and flat image artifacts. The tracked board flow packages and loads them. Custom integrations must preserve the same load-before-enable ordering |
| **FR-CTRL-01..05** (acquire/lock, get/set, unsolicited, counters, fast enumeration) | **PARTLY MET** | The processor serves the mandatory command inventory. `ACQUIRE_ENTITY` returns Milan Delta 7 `NOT_SUPPORTED` with no owner. FR-CTRL-03's registration, successful-command notifications, Table 5.22 scheduler, and departing-controller monitor are implemented. FR-CTRL-04 serves every supported counter bank and rate-limits each descriptor's push to at most once per second. The declared CRF Stream Input's bank is served and pushed since #529. Persistence remains open |
| **FR-CTRL-06** (validate cdl / message_type / target, correct status) | **PARTLY MET** | Met: the duty to answer, correct response shape and identity fields, silent refusal of a foreign target or response-as-input, command-specific `BAD_ARGUMENTS`, `NOT_SUPPORTED`, and descriptor-locate statuses, and lock conflict behavior within the served inventory. The mandatory commands listed in the current audit still need their own payload validation and behavior before this group can be closed |
| **FR-MVU-01..03** (Milan Vendor Unique, GET_MILAN_INFO) | **FR-MVU-01 and FR-MVU-03 MET; FR-MVU-02 (SHOULD) NOT SERVED BY DECISION** | The engine recognizes the Milan protocol ID and serves `GET_MILAN_INFO`. Its `features_flags` REDUNDANCY bit reads zero because this is a declared non-redundant end station ([decision on #394](https://github.com/kebag-logic/milan-fpga/issues/394#issuecomment-5789765478)). `SET/GET_SYSTEM_UNIQUE_ID` and `SET/GET_MEDIA_CLOCK_REFERENCE_INFO` are RECOMMENDED by Milan v1.2 Sections 5.4.4.2 to 5.4.4.5 and stay outside the served inventory by the [decision on #510](https://github.com/kebag-logic/milan-fpga/issues/510#issuecomment-5789766089): each answers MVU `NOT_IMPLEMENTED` (Milan Table 5.19) with the command echoed. Implementation moves to P4 (#416) if the conformance lab requires it |
| **FR-CONN-01/02** (ACMP connect/disconnect/state, program the datapath) | **OWNED BY THE PROTOCOL PROCESSOR** | `KL_acmp_talker` + the listener half; the bind record and the talker declaration reach the fabric as class-D wires. The CBS/classifier programming has no object in the shipped datapath, since that chain is not instantiated (the scope note under FR-SRP-03) |
| **FR-CONN-03/04** (fast-connect, nonvolatile connection state) | **PARTLY MET** | The binding is journaled into flash and restored by the boot walk; a bind survives a cold power cycle on silicon (2026-09-21, #70). Fast connect after the restore (FR-CONN-03) and the started-state restore across a cold cycle are unproven |
| **FR-MAAP-01** | **MET, in this fabric** | `KL_maap` remains the all-fabric allocator. The processor also contains `KL_pp_maap`, but this integration disables it with `cfg_maap_internal_i = 0` and reaches the selected fabric engine through `KL_pp_maap_shim`. The talker cannot declare without an `ALLOC_DA` success, so the DA gate *is* the talker gate. Since #686 `KL_maap` follows IEEE 1722-2016 Annex B on the DEFEND destination and `control_data_length` (B.2.1), the timer intervals (B.3.4), the four-PROBE walk and the ANNOUNCE conflict cell (Table B.7); `tb/verilator/maap` grades each against the clause. The deviations it still carries are listed in [MAAP_FABRIC.md](../design/MAAP_FABRIC.md#annex-b-contract) |
| **FR-SRP-01/02/03** | **OWNED BY THE PROTOCOL PROCESSOR** | Its SRP engine registers/deregisters and admits. Its ACTIVE (Talker Advertise declared, a Listener Ready or Ready Failed registered, admitted) drives every talker gate since #530, and the adopted domain drives the C-TAGs. No shaper is instantiated, so the granted slope and the raw admission bit are read back as status only (`LWSRP_SLOPE` `0x698`, `LWSRP_STATUS[9]`); see the scope note below and [EGRESS_QUEUE_MAP.md](EGRESS_QUEUE_MAP.md#credit-based-shaping) |
| **FR-CLK-01/02/05** (gPTP, PHC, HW timestamps) | **MET** | Untouched by the substitution |
| **FR-CLK-03/04** (select the media clock among INTERNAL, the CRF sink's source and one source per AAF Stream Input; recover it from the selected CRF or AAF stream) | **CRF following MET AT THE ROOT INTEGRATION (#74); AAF following implemented and graded in simulation (#629, PR #634); bench acceptance open** | The processor stores `SET_CLOCK_SOURCE` and refuses an index the CLOCK_DOMAIN does not list with `BAD_ARGUMENTS` (the current index answered, nothing stored or notified), `KL_pp_shadow.sv` exports the stored index, and the root's `media_clk_resolve` arms the MMCM-DRP servo and the `KL_media_grid_align` packet-grid chain from it: grid alignment proven in sim at the true 391/1591 ratio, `mr` reachable on both 4.4.4.3 triggers. **The #389 record, as reversed by #629.** Issue #389's decision (a) (2026-09-09) cut the advertised set to INTERNAL and the CRF sink's INPUT_STREAM source, with no CLOCK_SOURCE on an AAF listener and no stream-derived recovery, because a source was then advertised, stored and served with no recovery engine behind it. The owner decision recorded in #629's body (2026-10-01) reverses that decision for AAF Stream Inputs and keeps the CRF path: the entity follows either a CRF talker's or an AAF talker's media clock, one selected source at a time, by the design in [`MEDIA_CLOCK_FOLLOWING.md`](../design/MEDIA_CLOCK_FOLLOWING.md). FR-CLK-03 and FR-CLK-04 in Section 2.6 are amended to that decision. The silicon J11.8-vs-J11.9 probe stays open on issue #74, and the bench acceptance of AAF following is a later #629 bench lane |
| **FR-STR-01/02/04/05** (AAF encapsulation, de-encapsulation, listener counters, parameterisation) | **MET** | The media plane is intact |
| **FR-STR-03/03a/03b** (listener format adaptation via SET_STREAM_FORMAT) | **MET AT THE CONTROL PLANE (0x0053); wire reshape deferred** | `SET_STREAM_FORMAT` is served for both stream directions with the Milan 5.4.2.7 refusals and a per-row format verdict; a stored setting becomes the served current format and drives STREAM_INPUT 0's acceptance filter. The *wire-truth* rule still governs de-interleaving, so render adaptation follows channels_per_frame off the wire; what remains deferred is the framers re-shaping from a stored format, recorded in the audit with the SET_CONFIGURATION precedent. Since #765 the filter compares the channel count, and the CRF input its subtype: a mismatch counts `UNSUPPORTED_FORMAT` and is discarded (`avtp_rxmon` `[UF]`, `crf_rx` `[FMT]`). Inputs above 0 still read their format from the LCTX window, not from `SET_STREAM_FORMAT` |
| **FR-QOS-01..03** | **MET** | Classifier + CBS untouched; the Σ idleSlope ceiling is enforced by the processor's admission now |
| **FR-MGT-01** (IDENTIFY) | **IMPLEMENTED IN THE PROCESSOR, UNCONSUMED AT ROOT** | Identify `SET_CONTROL` and `GET_CONTROL` are served by the processor, and `KL_pp_shadow.sv` exports `aecp_identify_o` to the root wire `pp_aecp_identify_w`. Nothing consumes the wire and the root ties `o_identify` low. The controller-visible state exists while the physical Identify output remains dark. An inbound `IDENTIFY_NOTIFICATION` command is separately refused with `BAD_ARGUMENTS` as required by Section 7.4.39.2 |
| **FR-MGT-02** (names settable and persisted) | **PARTLY MET** | `SET_NAME` and `GET_NAME` are served for every generated semantic name, and SET is coherent with READ_DESCRIPTOR. The writable names are volatile because nonvolatile restoration remains open |
| **NFR-\*** | unchanged in kind | The budgets and bounds still apply. Two are worth re-reading against the new plane: **NFR-LAT-01** (the presentation-time bound is now the Milan **2 ms default and is not configurable**, since `SET_MAX_TRANSIT_TIME` is unimplemented — a default, not a zero) and **NFR-SCUP-04** (the AEM memory it sizes has moved out of the gateware into main memory) |

The honest one-line summary: **this device discovers over ADP, connects over
ACMP, reserves over SRP, streams audio and serves the processor's AECP command
inventory, including READ_DESCRIPTOR and GET_COUNTERS.** The tracked builder
and board flow supply the descriptor image. Unsupported commands receive the
conformant fallback, and the current audit lists the remaining mandatory gaps.

### 2.1 Discovery  -  ADP  *(1722.1-2021 Section 6; Milan v1.2 Section 5.2)*
| ID | Requirement | Pri | Ver |
|----|-------------|-----|-----|
| FR-DISC-01 | The entity MUST advertise `ENTITY_AVAILABLE` ADPDUs and re-advertise within `valid_time`; `available_index` MUST increment after each transmitted `ENTITY_AVAILABLE` and reset to 0 when an `ENTITY_DEPARTING` is transmitted or after a power cycle (1722.1-2021 Section 6.2.2.15). | M | T |
| FR-DISC-02 | The entity MUST answer `ENTITY_DISCOVER` (global and targeted) with an advertisement. | M | T |
| FR-DISC-03 | The entity MUST send `ENTITY_DEPARTING` on shutdown / link down. | M | T |
| FR-DISC-04 | Advertised fields (`entity_id`, `entity_model_id`, capabilities, talker/listener counts, `gptp_grandmaster_id`, `identify_control_index`, `interface_index`) MUST equal the ENTITY descriptor in the entity model. | M | T,I |
| FR-DISC-05 | `entity_id` MUST be an EUI-64 derived from the AVB_INTERFACE MAC and be stable across reboots. | M | A |

#### 2.1.1 The declared discovery time

The entity declares a discovery time of 6.0 s: a controller that sees the entity's link come up waits that long for its first `ENTITY_AVAILABLE` ([#970](https://github.com/kebag-logic/milan-fpga/issues/970), its ruling of 2026-11-22).
It is derived here for the split placement, term by term, from the interface's link-up as its PHY reports it:

| Term | Bound | Source |
|---|---:|---|
| The PHY's link published to the datapath: one poll period, then the poll's frames | 250 ms | the release's link publication bound ([397_SERVICE_BUDGET.md, PHY poll derivation and simulation](../findings/397_SERVICE_BUDGET.md#phy-poll-derivation-and-simulation)), graded by the split boot simulation (`tb/verilator/ctrl_split_boot/run.py`, `PUBLICATION_MS`); the period is `CTRL_PLAT_PHY_POLL_US`, 125 ms (`ctrl_plat_phy.h`, THE PACE) |
| The PHY link time: the link guard's settle before the MAC is released, once the link's clocks return | 0 added: 41.94 ms at 50 MHz, inside the publication | `hdl/common/KL_link_guard.sv`, `SETTLE_CYC_C` |
| The LINK event to ADP's TMR_DELAY armed | 30 ms | ADP's row bound (section 3.4.1); the event is taken by pass `CTRL_LOOP_EVT_PASSES` (`ctrl_loop.h`, `adp_mbx.h`) |
| TMR_DELAY on LINK_UP | 0 to 4,000 ms, uniform | Milan v1.2 5.6.3.5.3 and Table 5.50; IEEE 1722.1-2021 6.2.4.2.2 |
| The expiry to the committed `ENTITY_AVAILABLE` | 30 ms | ADP's row bound (section 3.4.1) |
| The frame to the wire | 17 ms | `CTRL_LOOP_T_EGRESS_OTHER_MS` (`ctrl_loop.h`), an ADP record's |
| **Sum** | **4,327 ms** | |

The declared 6.0 s leaves 1,673 ms above the sum.
A startup with the link up draws 0 to 2,000 ms instead (Milan v1.2 5.6.3.5.2), less than LINK_UP's draw.
A grandmaster change adds nothing to the first advertisement: in DELAY it is ignored (Milan v1.2 Table 5.51), and the frame samples the grandmaster when it is built (IEEE 1722.1-2021 6.2.2.16); in WAITING it is announced by a new `ENTITY_AVAILABLE` after its own 0 to 4 s draw (5.6.3.5.7).
The boot path adds nothing either ([#972](https://github.com/kebag-logic/milan-fpga/issues/972)): the split's link-status word resets to link down (`sw/litex/mac_link_status.py`), so the datapath sees no link before a poll publishes the PHY's verified one, and the boot restarts no negotiation the PHY already holds.
A boot whose PHY must be advertised again (#840), or whose BMCR does not negotiate (forced, isolated or resetting), renegotiates before that first publication, so before the link-up this derivation starts from.
`sw/firmware/ctrl/test/test_adp.cpp` G1 to G5 hold ADP's part on the host model: each first `ENTITY_AVAILABLE` within its draw, inside the 6,000 ms stated here.
**The draw is uniform** (IEEE 1722.1-2021 6.2.4.2.2, and Milan v1.2 Table 5.49: several entities powered up together).
The core's generator is xorshift32, whose sequence has the maximum length of 2^32 - 1; the core seeds it on each transition out of DOWN, a startup with the link up and a LINK_UP, with the sum of the MAC address and the platform's microsecond clock, mixed with the entity ID and the interface (`adp_mbx.h`, THE DRAW).
H4 to H6 hold the first draws of neighbouring entities started together, and of one entity's boots, uniform over both ranges; H7 holds the seed's terms.
H8 to H10 hold one fresh sample at each qualified LINK_UP and at the startup draw, none at a duplicate or disabled LINK_UP, and the draw set by the clock at the LINK_UP; `test_plat_boot.cpp` B25 to B27 hold the platform's microsecond clock, its wiring before ADP starts, and the reading at a LINK_UP on either interface.
The all-fabric placement's boot path is not covered by #972, and this derivation does not claim it.

### 2.2 Enumeration & control  -  AECP/AEM  *(1722.1-2021 Sections 7 and 9; Milan v1.2 Section 5.3–5.4)*
| ID | Requirement | Pri | Ver |
|----|-------------|-----|-----|
| FR-ENUM-01 | The entity MUST serve every descriptor in the model via `READ_DESCRIPTOR`, byte-matching the JSON entity model. | M | T |
| FR-ENUM-02 | The AEM descriptor tree MUST include the Milan-mandatory set: ENTITY, CONFIGURATION, AUDIO_UNIT, STREAM_INPUT (AAF + CRF), STREAM_OUTPUT, AVB_INTERFACE, CLOCK_DOMAIN, CLOCK_SOURCE, STREAM_PORT_IN/OUT, AUDIO_CLUSTER, AUDIO_MAP, CONTROL(IDENTIFY), LOCALE, STRINGS. | M | I |
| FR-CTRL-01 | `ACQUIRE_ENTITY` and `LOCK_ENTITY` MUST be supported with the Milan timeouts; a locked entity MUST reject conflicting SETs with `ENTITY_LOCKED`. | M | T |
| FR-CTRL-02 | `GET/SET_CONFIGURATION`, `GET/SET_NAME`, `GET/SET_STREAM_FORMAT`, `GET/SET_CLOCK_SOURCE`, `SET_SAMPLING_RATE` MUST be supported for the descriptors that expose them (per the model's `dynamic`/`nonvolatile` fields). | M | T |
| FR-CTRL-03 | `REGISTER/DEREGISTER_UNSOLICITED_NOTIFICATION` MUST be supported for ≥ 16 controllers; state changes MUST emit unsolicited responses to registered controllers. | M | T |
| FR-CTRL-04 | Solicited `GET_COUNTERS` MUST return the 1722.1-2021/Milan counter sets for STREAM_INPUT, STREAM_OUTPUT and AVB_INTERFACE (see model `counters`) within NFR-LAT-02. Only unsolicited counter notifications are limited to at most one per descriptor per second (Milan v1.2 5.4.5.2, Table 5.22). | M | T |
| FR-CTRL-05 | `GET_DYNAMIC_INFO` (fast enumeration) MUST be supported per Milan v1.2 5.4.2.29. | M | T |
| FR-CTRL-06 | AECP MUST validate `control_data_length`, `message_type=AEM_COMMAND`, and target `entity_id`; malformed/unsupported commands MUST return the correct AECP status (`NOT_IMPLEMENTED`, `BAD_ARGUMENTS`, `ENTITY_LOCKED`, …). | M | T |

### 2.3 Milan Vendor Unique  -  MVU  *(Milan v1.2 Section 5.4.3)*
| ID | Requirement | Pri | Ver |
|----|-------------|-----|-----|
| FR-MVU-01 | The entity MUST implement the MVU protocol (`protocol_id 00-1B-C5-0A-C1-00`) and answer `GET_MILAN_INFO` with `protocol_version`, `features_flags`, `certification_version`. | M | T |
| FR-MVU-02 | `GET/SET_SYSTEM_UNIQUE_ID` and `GET/SET_MEDIA_CLOCK_REFERENCE_INFO` SHOULD be supported: Milan v1.2 Sections 5.4.4.2 to 5.4.4.5 (with Section 7.6) mark them a recommendation that a future revision will make a requirement. Directed limitation for the October release ([owner decision on #510](https://github.com/kebag-logic/milan-fpga/issues/510#issuecomment-5789766089), 2026-09-23): not served, so each answers MVU `NOT_IMPLEMENTED` (Milan Table 5.19) with the command echoed. Revisit: implementation moves to P4 (#416) if the conformance lab requires it; the processor's [donor issue 55](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/55) and [donor issue 56](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/56) carry the command behavior, and the parent owns any integration seam. | S | T |
| FR-MVU-03 | `features_flags` bit 31 `REDUNDANCY` (Milan v1.2 Table 5.20) MUST report 0. Directed limitation: this is a declared non-redundant end station with one AVB_INTERFACE on one cabled port. Milan v1.2 Section 8 seamless network redundancy is optional (Sections 4.2.5 and 8.1) and out of scope for the October release ([owner decision on #394](https://github.com/kebag-logic/milan-fpga/issues/394#issuecomment-5789765478), 2026-09-23). Revisit with the P4/P5 PCB (#416/#417). | M | I |

### 2.4 Connection management  -  ACMP  *(1722.1-2021 Section 8; Milan v1.2 Section 5.5)*
| ID | Requirement | Pri | Ver |
|----|-------------|-----|-----|
| FR-CONN-01 | The entity MUST support `CONNECT_TX/RX`, `DISCONNECT_TX/RX`, `GET_TX/RX_STATE` as talker and listener. | M | T |
| FR-CONN-02 | On a successful connection the entity MUST program the HW datapath: classifier queue for the stream's VLAN/PCP and CBS idleSlope/hi/lo for the reservation. | M | T |
| FR-CONN-03 | ACMP MUST implement the Milan **fast-connect** / state-restore behavior (re-establish saved connections on power-up/link-up). | M | T |
| FR-CONN-04 | Connection state MUST persist (nonvolatile) across reboot for fast-connect. | S | T |

### 2.5 Addressing & reservation  -  MAAP, SRP  *(1722 Annex B; 802.1Qat/Qak; Milan Section 5.6)*
| ID | Requirement | Pri | Ver |
|----|-------------|-----|-----|
| FR-MAAP-01 | The talker MUST allocate stream destination multicast MACs via MAAP (PROBE/DEFEND/ANNOUNCE) and defend them. | M | T |
| FR-SRP-01 | The entity MUST register/deregister SRP (MSRP) Talker Advertise / Listener Ready and reserve bandwidth for Class A streams. | M | T |
| FR-SRP-02 | The entity MUST register the stream VLAN via MVRP. | M | T |
| FR-SRP-03 | On reservation grant the CBS shaper MUST be configured to the reserved idleSlope; on failure the stream MUST NOT transmit. | M | T |

> **Scope (VERSION `0x0002_0060`):** FR-CONN-02's queue/CBS programming and
> FR-SRP-03's shaper configuration have no object in the shipped datapath - the
> classifier/CBS chain is not instantiated ([REQUIREMENTS.md section 5](../../REQUIREMENTS.md)).
> FR-SRP-03 still requires silence when admission fails.
> Every talker licence requires ACTIVE and its real admission grant.
> ACTIVE includes the registered Listener Ready or Ready Failed (#530).
> The real grant excludes the processor's optimistic admission term (#551).
> Refused re-declarations cannot open CRF or AAF licences.
> No STREAM_START/STREAM_STOP pair, Table 5.4 reset or PDU follows.
> The `milan_dp` licence leg checks both sources and admission phases.
> Its grant-removal mutants must fail the refused-case checks.
>
> The processor now evaluates the current TSpec before granting admission.
> Every declaration clears its source's grant until that evaluation completes.
> A round that meets any pending declaration publishes nothing.
> Other grants, the slope sum and over-limit retain their published values.
> This follows [processor #112](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/112), adopted through #508.
> The default licence leg requires identical and changed TSpecs to pass.

### 2.6 Time & media clock  -  gPTP, CRF  *(802.1AS; 1722-2016 Section 10; Milan Section 5.7)*
| ID | Requirement | Pri | Ver |
|----|-------------|-----|-----|
| FR-CLK-01 | The entity MUST run 802.1AS gPTP as a time-aware endpoint (Class A), sync to the grandmaster, and report GM changes. | M | T |
| FR-CLK-02 | The PHC MUST use a fixed, free-running clock at the frequency declared by the product configuration, independent of link speed. Its increment and fractional adjustment MUST implement REQ-PTP-01 at that frequency. The timestamp resolution and error budget MUST be documented and verified against the existing synchronization requirement. | M | A,T |
| FR-CLK-03 | The media clock MUST be selectable (CLOCK_DOMAIN → CLOCK_SOURCE) among INTERNAL, the CRF sink's INPUT_STREAM source and one INPUT_STREAM source per AAF Stream Input, located on that input (Milan v1.2 5.3.3.6 sets the CRF input's source as a minimum; IEEE 1722.1-2021 7.2.9.2 allows the location). Exactly one source is selected at a time. The CLOCK_DOMAIN lists them in class order: INTERNAL, then the CRF source, then AAF Stream Input k, so INTERNAL is index 0, CRF index 1 and AAF Stream Input k index 2 + k wherever INTERNAL and CRF are both declared. An index the CLOCK_DOMAIN does not list MUST be refused with `BAD_ARGUMENTS` (IEEE 1722.1-2021 7.2.32 and Table 7-141). Owner decision on #629 (2026-10-01), reversing #389 option (a) for AAF Stream Inputs; design [`MEDIA_CLOCK_FOLLOWING.md`](../design/MEDIA_CLOCK_FOLLOWING.md), decision D1. | M | T |
| FR-CLK-04 | As a media-clock talker the entity MUST source a CRF stream. As a follower it MUST recover the media clock from the selected source: a CRF stream, or an AAF stream's presentation timestamps in Milan v1.2 6.2's 48 kHz Base format (6 samples per PDU, normal timestamp mode). On loss of the followed stream the media clock MUST hold over on the selected source, with no fallback to another source (this design's choice; Milan v1.2 5.4.2.15 requires it while a controller holds the lock), and MUST re-acquire when the stream returns. `mr` MUST toggle on a source change and on a disruption of the followed stream (IEEE 1722-2016 4.4.4.3; the literal shall names CRF, and the AAF case is the PICS AAF-5 reading the design applies). Owner decision on #629 (2026-10-01); design [`MEDIA_CLOCK_FOLLOWING.md`](../design/MEDIA_CLOCK_FOLLOWING.md). | M | T |
| FR-CLK-05 | Hardware ingress and egress timestamps MUST represent each frame's event at the timestamp reference point required by the selected protocol edition. They MUST be delivered with correct frame identity to the fabric gPTP plane and diagnostics. Direct capture or reconstruction from a per-frame hardware observation is permitted only with an independently verified error bound. The digital observation point, clock-domain transfer error and measured physical correction MUST be documented separately; variable frame queueing MUST NOT be replaced by a guessed constant correction. | M | T |

> **Scope (#511):** FR-CLK-01's time-aware endpoint does not model IEEE
> 802.1AS-2011 `delayAsymmetry`. Section 8.3 does not require it, and Section
> 10.2.4.8 makes the unmodelled value zero. REQ-PTP-06's two per-board
> elaboration constants stay the only timestamp corrections, and the gPTP
> processor's live UART tuner stays donor-bench-only. This is a directed
> limitation by the
> [owner decision on #511](https://github.com/kebag-logic/milan-fpga/issues/511#issuecomment-5789766257);
> the revisit trigger and the adoption plan are in the
> [gPTP plane record](../design/GPTP_PLANE.md#propagation-asymmetry-is-not-modelled).

### 2.7 Streaming  -  AVTP AAF talker/listener  *(1722-2016 Section 7; Milan Section 6)*
| ID | Requirement | Pri | Ver |
|----|-------------|-----|-----|
| FR-STR-01 | The talker MUST encapsulate `P_CH`-channel AAF PCM (48 kHz, 32-bit, 6 samples/frame, Class A) with a valid AVTP presentation time = capture time + offset. | M | T |
| FR-STR-02 | The listener MUST de-encapsulate AAF, validate `avtp_timestamp`, de-jitter to presentation time, and render at the media clock. | M | T |
| FR-STR-03 | The **listener MUST be format-adaptive**: STREAM_INPUT MUST advertise every supported format (the Milan Base Audio Formats, `number_of_formats > 1`) and set its `current_format` to the **connected talker's** format via `SET_STREAM_FORMAT` at connection  -  it MUST NOT be fixed. A received AAF AVTPDU MUST match the adapted `current_format` (subtype/format/nsr/bit-depth/channels/sparse); mismatches MUST count `UNSUPPORTED_FORMAT` and MUST be discarded. A discarded PDU was still received, so its sequence_num MUST advance the input's sequence state, and it MUST count nothing else (#775). Milan v1.2 4.4.2.2 and Table 5.6 govern; Table 6.2 makes the channel count part of the format. A PDU on the CRF Media Clock Input's stream_id with another subtype is a mismatch too. | M | T |
| FR-STR-03a | The **talker** sources a **fixed** format (this device: stereo/2 ch); "stereo" is a talker property only. A talker with multiple producible formats MAY list them, but the transmitted format is fixed per connection. | M | I,T |
| FR-STR-03b | When adapting to a talker with more channels than the device renders, the listener MUST render the mapped subset (AUDIO_MAP) and MUST still lock/validate the full advertised format. | M | T |
| FR-STR-04 | The listener MUST maintain the STREAM_INPUT counters (MEDIA_LOCKED/UNLOCKED, LATE/EARLY_TIMESTAMP, SEQ_NUM_MISMATCH, UNSUPPORTED_FORMAT, …) and recover from stream faults (MEDIA_RESET) per Milan. | M | T |
| FR-STR-05 | Baseline: `P_SI=1`, `P_SO=1`, talker `P_CH=2`, listener advertises the base set; the design MUST be parameterized so `P_CH`, `P_SI`, `P_SO`, `P_SR` scale without protocol changes (see Section 4). | M | I,A |

### 2.8 QoS datapath  -  802.1Q / 802.1Qav  *(already in HW)*
| ID | Requirement | Pri | Ver |
|----|-------------|-----|-----|
| FR-QOS-01 | Frames MUST be classified by PCP into traffic classes/queues (programmable tables) with Class A → its shaped queue. | M | T |
| FR-QOS-02 | The CBS (802.1Qav) MUST shape SR queues to their idleSlope with hi/lo credit; non-SR traffic MUST use strict priority (unshaped). | M | T |
| FR-QOS-03 | Σ idleSlope of shaped queues MUST NOT exceed 75 % of port rate. | M | A,T |

### 2.9 Management  *(Milan Section 5.3.3.10)*
| ID | Requirement | Pri | Ver |
|----|-------------|-----|-----|
| FR-MGT-01 | The IDENTIFY CONTROL MUST put the device into identification mode while its value ≠ 0. | M | T |
| FR-MGT-02 | Names (entity/group/config) MUST be settable and persisted; factory reset MUST restore defaults. | S | T |

---

## 3. Non-Functional Requirements (NFR)

### 3.1 Performance & real-time
| ID | Requirement | Pri | Ver |
|----|-------------|-----|-----|
| NFR-PERF-01 | The datapath MUST sustain line-rate 1 GbE for the shaped streams without frame loss at baseline load. | M | T |
| NFR-PERF-02 | The AVTP talker/listener MUST sustain the Class A packet rate (8000 pkt/s per stream) continuously. | M | T |
| NFR-LAT-01 | End-to-end (talker capture → listener render) latency MUST meet the Milan Class A presentation-time bound using the product's 2 ms per-output default. | M | T |
| NFR-LAT-02 | AVDECC command responses MUST meet their applicable normative limit in Section 3.4.1 in either placement until the switch-over, and in firmware after it. Firmware paths MUST also meet NFR-SCOUT-03; a 250 ms transaction timeout MUST NOT replace the 240 ms AECP response bound or the 200 ms Milan ACMP timeout. | M | T |
| NFR-LAT-03 | **Mark II talker latency.** For every talker stream, the interval from the last sample of a packet at the TDM pin to the first bit of its frame on the wire SHOULD be below 65 µs, and as short as possible ([owner decision on #640](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545820658), 2026-10-31; the owner called 65 µs the ideal target; the [owner decision of 2026-11-01](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6558021030) makes 65 µs a target that does not bind every legal stream setup). The interval covers capture, packetizing, the class A shaper (IEEE 802.1Q-2022 8.6.8.2 and 34.6.1.1; Milan v1.2 4.3.4) and the MAC. The [stream-engine design](../design/MARK_II_STREAM_ENGINES.md#talker-latency-budget) derives the bound at 16 reservations per port at 48, 96 and 192 kHz, stating its idleSlope, interference and phase-rule assumptions. It shows the bound below 65 µs when each port carries 16 reservations of one base format (63.431 µs worst, at 48 kHz). It does not show it for mixed channel counts (up to 95.867 µs at 48 kHz). Those 16-reservation bounds are accepted and published. With [fewer reservations](../design/MARK_II_STREAM_ENGINES.md#fewer-reservations-on-a-port) no maximum is derived, and the stream-engine lane [owes that derivation](../design/MARK_II_STREAM_ENGINES.md#open-design-items). The largest figure reached there is 143.347 µs, with six co-phased one-channel streams at 48 kHz; it is quoted as reached, not as a limit. No connection is refused because of any of these figures. Verified by analysis (that derivation and its executable model) and by test: the Mark II latency taps, which measure this pin-to-wire interval itself, on every talker stream, on the bench, at 32x32, with one format and with mixed formats per port. The bench measures every case against the target and reports it; a case above 65 µs is reported, not failed. A case is graded against a bound only where one is derived, which is the 16-reservation table; there, a measurement above its bound contradicts the analysis and is a finding. | S | A,T |
| NFR-DET-01 | The media/AVTP path MUST be deterministic: bounded, jitter-controlled processing independent of best-effort/management load. | M | T |

### 3.2 Time accuracy
| ID | Requirement | Pri | Ver |
|----|-------------|-----|-----|
| NFR-TIME-01 | gPTP synchronization error to the grandmaster MUST be ≤ 1 µs (Milan endpoint target). | M | T |
| NFR-TIME-02 | Media-clock recovery MUST hold long-term rate error within the AAF/CRF tolerance (no periodic MEDIA_RESET during a healthy stream). | M | T |
| NFR-TIME-03 | PHC frequency-adjust (adjfine) resolution MUST be ≤ 1 ppb-class (Q8.24 ns increment). | S | A |

### 3.3 Scale-**up** (same node, bigger workload)
| ID | Requirement | Pri | Ver |
|----|-------------|-----|-----|
| NFR-SCUP-01 | The end-station model, generated artifacts, and fabric datapath MUST be parameterized by `P_CH`, `P_SI`, `P_SO`, `P_SR` so a larger endpoint (for example 8-channel, 48/96/192 kHz) is a configuration change, not a redesign. | M | A,I |
| NFR-SCUP-02 | Increasing `P_CH`/`P_SR` MUST only linearly increase media bandwidth, buffer and DSP costs. ADP/AECP/ACMP wire semantics MUST remain unchanged; the selected control placement (firmware only after the switch-over) MUST meet NFR-SCOUT-03 at every supported shape. | M | A |
| NFR-SCUP-03 | FPGA resource use MUST stay within the `xc7a100t` budget at the largest supported single-node profile (document the profile that first exceeds it). | S | A |
| NFR-SCUP-04 | The builder MUST generate and size the flat AEM image from the selected entity model. Bare-metal boot MUST validate and install it before entity enable: at the descriptor base for fabric AECP, or in the validated image store for firmware AECP. Descriptor growth MUST NOT require an RTL edit. | S | I |

### 3.4 Fabric scale-out and future ports
| ID | Requirement | Pri | Ver |
|----|-------------|-----|-----|
| NFR-SCOUT-01 | The release architecture MUST use one control hart: in the split placement it is RV32IM, with a 16 KiB two-way set-associative instruction cache (64-byte lines, LRU replacement, one refill at a time) and the coherent 8 KiB direct-mapped data cache (64-byte lines), coherent with the DMA port, with the mailbox, CSR and flash windows uncached; in the all-fabric placement it is RV32I and stays cacheless. Stream capacity MUST grow through fabric media contexts and static, entity-sized control contexts in the selected placement (firmware only after the switch-over). Every supported shape MUST meet NFR-SCOUT-03 without adding harts or a software media path. | M | A,D |
| NFR-SCOUT-02 | ADP, ACMP, AECP (including unsolicited notifications and counter serving), MAAP, SRP and saved-state handling MUST run as bare-metal firmware in Mark II, with no retained-fabric option in the end state ([owner decision on #665](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6545457321), 2026-10-31). Until that firmware passes its suites and the bench qualification for all streams, counters and audio soak, a build switch keeps the all-fabric processor as the shipping default; at the switch-over the processor is deleted, with no dual maintenance. Each function MUST have one state owner. Framing, timestamps on both ports, ingress filtering and media MUST remain fabric-owned. Lever 5 of the [area plan](../design/MARK_II_AREA_PLAN.md#open-owner-decisions) (the MMCM servo in firmware) would move media-clock control to firmware; that conflicts with this row and with NFR-SCOUT-03's audio rule, and it is an open owner decision. gPTP moves to firmware under #665 F6 ([owner decision on #640](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545655255)), as `flexptpd` ([17:04](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545820658)); the fabric gPTP plane stays its owner until F6 passes the gPTP qualification, and then leaves. The mailbox filter MUST exclude tagged frames, match each channel's exact VLAN-tag/destination-MAC/EtherType/AVTP-subtype tuple, then apply its identity term. Own unicast MUST mean the receiving AVB interface's MAC, never any unicast. AECP MUST accept (command AND target_entity_id = own) OR (response AND controller_entity_id = own). Untagged control frames failing their tuple MUST increment FILTER_MISMATCH. Per-channel token buckets MUST remain; NFR-SCOUT-08 defines the table and checks. | M | A |
| NFR-SCOUT-03 | Each moved control path MUST meet the single project service budget T_svc = 20 ms, approved by the owner on 2026-10-29, or its family's normative 10 % ceiling where that is tighter: its bound is min(T_svc, ceiling), under Section 3.4.1 and measured by Section 3.4.2. Numeric normative response timeouts MUST also hold with margin; ordering, spacing and timer obligations remain independently normative. Audio deadlines MUST depend only on bounded fabric handshakes, independent of firmware service latency. gPTP deadlines MUST do so while the fabric plane owns gPTP; under #665 F6 each gPTP path MUST state and test its firmware service bound, with the hardware timestamps kept in fabric. | M | A,T |
| NFR-SCOUT-04 | The PHC, MAC trunk, CSR window, and fabric egress arbiter MUST each have one coherent owner and deterministic arbitration across all elaborated streams. | M | A,T |
| NFR-SCOUT-05 | A future `P_PORTS ≥ 2` profile MAY replicate complete fabric endpoint instances with distinct AVB interfaces and entity identities; the current release profile remains one port. Such a profile is not Milan v1.2 Section 8 redundancy, which pairs two AVB interfaces under one entity and is out of scope for the current release (#394, FR-MVU-03). Mark II adopts Section 8 redundancy at the 32x32 shape: one entity with a Primary and a Secondary AVB interface, each logical stream a redundant pair ([owner decision on #640](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545621753), 2026-10-31). Its design is the [stream-engine page](../design/MARK_II_STREAM_ENGINES.md#redundancy-pairing-and-listener-merge), approved before any RTL lane opens; FR-MVU-03 holds until that implementation lands. | S | A,D |
| NFR-SCOUT-06 | Increasing stream or endpoint instance counts MUST NOT change the CSR register definitions or end-station configuration schema. | M | I |
| NFR-SCOUT-07 | Per-stream and per-port fabric resource costs MUST be documented so a target stream/channel/port shape can be checked against the device budget. | S | A |
| NFR-SCOUT-08 | The fabric mailbox ingress filter MUST enforce the exact tuples and identity terms in [product ownership](../../REQUIREMENTS.md#1-product-ownership), including tagged-frame exclusion, per-interface own unicast, MAAP_DEFEND to own unicast (IEEE 1722-2016 B.2.1), both AECP directions and FILTER_MISMATCH for untagged control tuple failures, while retaining per-channel token buckets. The single-source [mailbox contract](../../sw/mailbox/mailbox.yaml) MUST carry these rules. Verify with H-ADP, H-ACMP, H-AECP, H-MAAP and H-SRP in Section 3.4.2, including planted filter defects through both bus adapters and the host mailbox model. | M | A,I,T |

### 3.4.1 Control service budget and normative timing

This section implements the [#664 service-budget ruling](https://github.com/kebag-logic/milan-fpga/issues/664#issuecomment-6009675758).
**Project budget: `T_svc = 20 ms`, approved by the owner on 2026-10-29** ([#665](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6495692075)).
It replaces the 10 ms this section proposed for approval.
It is not a numeric timeout supplied by a standard.

NFR-SCOUT-03 also requires every numeric normative timeout to hold with margin.
So each moved path is graded against `min(T_svc, C)`, where `C` is its family's 10 % ceiling, derived in the table further below:

| Path family | Ceiling C | Bound, min(T_svc, C) | Source of C |
|---|---:|---:|---|
| SRP/MRP | 20 ms | 20 ms | T_svc, by the [owner's ruling of 2026-11-06](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6681686082), over the 18 ms of IEEE 802.1Q-2018 10.7.11 and Milan v1.2 Table 4.3, JoinTime 180 ms x 10 % |
| ACMP, and discovery to connection | 20 ms | 20 ms | Milan v1.2 5.5.2.3, Table 5.26: 200 ms x 10 % |
| AECP responses and notifications | 24 ms | 20 ms | IEEE 1722.1-2021 9.3.2.6 and 7.5.2; Milan v1.2 5.4.3.4 and 5.4.5.2: 240 ms x 10 % |
| An AECP command answered IN_PROGRESS | 12 ms | 12 ms | The IN_PROGRESS cadence in the AECP derivation row below: 120 ms x 10 %. Answered only by a change of face state the datapath has not acknowledged (#665) |
| MAAP | 50 ms | 20 ms | IEEE 1722-2016 B.3.4.2, Table B.8: 500 ms x 10 % |
| ADP | 200 ms | 20 ms | Milan v1.2 5.6.3.5.2: 2 s x 10 % |
| Optional identification | 15 ms | 15 ms | IEEE 1722.1-2021 7.5.1: 150 ms x 10 %. Not enabled; it is the bound if it ever is |

Each immediate path measures mailbox RX commitment to TX commitment.
Events start at their occurrence, including time awaiting event-ring space.
A timer event starts at its armed deadline, not dequeue.
TX commitment means the complete record's accepted `TX_HEAD` write.
The last required recipient's commit ends a notification fan-out.
Backlog, preemption, state access and saved-state service consume this budget.
TX-ring backpressure also consumes it; freeing space never restarts timing.

Some paths intentionally wait under a normative timer or spacing rule.
Their full RX/event-to-TX interval MUST also be recorded.
Let `W` denote only that required or selected normative wait.
The bound is `elapsed <= W + min(T_svc, C)` for that action.
All software overhead around the wait shares that one bound.
No extra budget is granted at timer arm, expiry or retry.
Notices queued behind one another have their own bound, by the [owner's ruling of 2026-11-06](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6681686082), [as amended](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6682851386).
At most 16 controllers register per AVB Interface (Milan v1.2 5.3.4.2), and each registration is notified on its own port (Milan v1.2 5.4.5.1): 16 recipients at 1x1/1if and at most 32 at 8x8/2if.
A datapath reset can leave a notice pending for every observation of every descriptor that has one: 12 at 1x1/1if and 40 at 8x8/2if.
A single retried notice is committed within 20 ms of its port's answer.
The first notice of a queue is committed within 20 ms of its port's answer at 1x1/1if and within 22 ms at 8x8/2if, which the [maintainer's decision of 2026-11-08](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6718341163) allows there (`AECP_QUEUED_FIRST_MS`).
Under the control loop's priority tiers ([#894](https://github.com/kebag-logic/milan-fpga/issues/894); the [round 23 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6732443213) and [decision D](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6759183115)), a queue's first notice is tier 1's and every notice queued behind it is tier 2's, its rounds a slice each behind tier 1 and SRP's records.
Under the tiers each tier-1 channel's last record of its burst, beside every channel's burst at once, is held by every source at 1x1/1if ([#894's ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6840564634), item 2; `tb/verilator/ctrl_service_budget/rows_tiers.py`, `flip_grade.py`). The held records are AECP's, also with every command of its burst answered by the largest legal notice (IEEE 1722.1-2021 9.2.2.6), ACMP's, ADP's and MAAP's. The check fails when a channel the loop serves has no such row.
AECP's rows take T_svc's 20 ms: an entity responds to an AECP command within 240 ms, and the controller times it out at 250 ms (IEEE 1722.1-2021 9.3.2.6; Milan v1.2 5.4.3.4).
R4L, whose commands are paced edits (below), takes that 240 ms less the two fabric allowances below, `T_ingress` and an AECP record's `T_egress`, since 9.3.2.6's response time is measured at the wire: 222 ms at its commit, 240 ms less 1 ms and the image's 17 ms, derived in the code and never typed (`paced_rows.PACED_BOUNDS`, from `CTRL_LOOP_T_INGRESS_MS` and `CTRL_LOOP_T_EGRESS_OTHER_MS`, `sw/firmware/ctrl/loop/ctrl_loop.h`), by [#894's pace ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6848507008), item 1, and its [egress ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867990126), item 1, with `T_egress` as #1121's rulings of 2026-12-24 derive it (below); AECP's ordinary rows, R4 and the first queued notice, keep 20 ms. A command in AECP's ring behind a paced edit waits for the pace with it, within the same 222 ms. The row is held at 1x1/1if, 203.59 ms, with 18.41 ms of room; the model's figures at 8x8 are reported, 209.68 ms at 8x8/1if and 211.12 at 8x8/2if ([why their caveat does not reach R4L](../design/SPLIT_CONTROL_MEMORY.md#one-join-time-and-t_egress-at-each-rate-1121)).
ACMP's, ADP's and MAAP's take 30 ms, by the [ruling of 2026-11-13 on the owner's questions](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6844175391) ([confirmed by the owner](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6844947317)), option A:

- ACMP's is 15 % of its command's 200 ms timeout (Milan v1.2 5.5.2.3, Table 5.26, replacing IEEE 1722.1-2021 Table 8-1's values).
- ADP has no response deadline: AVAILABLE follows a DISCOVER after a random delay of 0 to 4 s (Milan v1.2 5.6.3.5.4, Table 5.50; IEEE 1722.1-2021 6.2.4.2.2).
- MAAP has no DEFEND deadline: its three probes are 500 to 600 ms apart (IEEE 1722-2016 B.3.4.2, Tables B.7 and B.8).

The largest legal notice is counted in AECP's R4L row and in THE TRANSMIT's MRPDU row with every AECP notice the largest legal one (txL), whose bound the specs set (below; IEEE 802.1Q-2018 10.7.11; Milan v1.2 Table 4.3; [#894's ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6844175391)); every other row counts an AECP notice at its stated cost.
THE TRANSMIT's MRPDU rows, tx and txL, take the bound the specs leave after the join time the split arms: Milan v1.2 Table 4.3's 240 ms JoinTime maximum less that time and `T_egress` below, since IEEE 802.1Q-2018 10.7.11's requested opportunity is on the wire (10.7.11 lets an implementation modify the timer values). The split arms it at 18 cs, 180 ms, the least of Table 4.3's 180 to 240 ms, at the 1 cs resolution 10.7.11 allows, one value at every rate (#1121's rulings of 2026-12-24), so those rows take 52 ms: 240 ms less 180 ms and the image's `T_egress`, the 100 Mb/s one, 8 ms. 180 + 52 + 8 is 240 ms, with no margin. It is derived in the code as 240 ms less the armed value and `T_egress` and never typed (`CTRL_LOOP_JOIN_CS`, `CTRL_LOOP_T_EGRESS_MS`, `CTRL_LOOP_TX_BOUND_MS`, `sw/firmware/ctrl/loop/ctrl_loop.h`); by [#894's contingent ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6858269025), item 3, since at 20 cs, and its 40 ms, txL was over at every pace that holds R4L within 240 ms, and its [egress ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867990126), item 1, which counts `T_egress`. At 19 cs those rows took 49 ms and left `T_egress` 1 ms, which holds at neither rate. #908 stays open until the join time is 20 cs again with txL within 40 ms.
Both texts bound JoinTime as a timer value at the participant, not the spacing of MRPDUs on the wire: the join timer "controls the interval between transmit opportunities that are applied to the Applicant state machine" (IEEE 802.1Q-2018 10.7.4.1); a requested opportunity "shall occur within the value specified for JoinTime subject to not more than three such transmission opportunities occurring in any period of 1.5 × JoinTime" (10.7.11); and "Allowed MRP Timer values shall be defined as described in Table 4.3" (Milan v1.2 4.2.7.1.1). So the upper edge is the armed value, the commit's lateness and `T_egress` within 240 ms, and the lower edge is a count, not an interval: one interval between a participant's MRPDUs on the wire may be under 180 ms (170 ms less `T_egress` at 18 cs), but no participant has more than three in any 270 ms, 1.5 times the least JoinTime.
The CPU budget harness holds every join interval it sees, commit to commit, at each rate a link runs, to at most 240 ms less that rate's `T_egress` for an SRP record: 232.0 ms at 100 Mb/s and 234.0 ms at 1 Gb/s. It holds the lower edge as the count, at most three commits of a participant in any 270 ms, and as a static check that `CTRL_LOOP_JOIN_CS` arms at least 18 cs (`join_grade.py`; #1121's rulings of 2026-12-24, which replace the contingent ruling's item 4); the bench capture holds the wire to the same two edges, at most 240.0 ms between a participant's MRPDUs and at most three of them in any 270 ms.
The CPU budget harness times THE TRANSMIT's MRPDU row from its participant's transmit opportunity, not from the expiry of the timer that requested it: where the participant's join timer still runs, that timer's expiry, at which IEEE 802.1Q-2018 10.7.4.1 sends the requested MRPDU. In a simulated log it passes, it proves three things for each LeaveAll timer's expiry (`mrpdu_grade.py`; [#665's ruling of 2026-11-16](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6930885185), Q1; [PR #934's review](https://github.com/kebag-logic/milan-fpga/pull/934#issuecomment-6932841237)): the testbench recorded the participant that owns it at the expiry itself (its interface and MRP application, from the timer callback's own argument bound at the participant's creation); that owner's next committed MRPDU carries the LeaveAll; and that MRPDU is committed within 52 ms of the owner's first transmit opportunity. The second and third hold where the log runs on past that opportunity and the bound; an expiry the log ends before proves nothing. For every MRP timer's expiry, a join, periodic or LeaveAll timer's, it proves that the testbench recorded its owner at the expiry, and against that owner's first transmit opportunity, derived from the posted TICKs as above: that the first build that can be the owner's after it settles it within 52 ms of it: the owner's first frame committed within 52 ms, or the owner's own build that sends nothing run within 52 ms. The testbench records each build's participant at the build itself; a build recorded as another participant's, or any build before the owner's opportunity, never settles the expiry, and a build with no participant recorded settles it only on the owner's frames. Where no build can settle it and the log ends within 52 ms of the opportunity, the expiry is unresolved and proves nothing; otherwise the run fails. Another participant's callback, running join timer, build or frame never defers the deadline, settles the expiry or times its row; the row runs from the owner's opportunity to the commit of the owner's frame ([PR #934's internal review](https://github.com/kebag-logic/milan-fpga/pull/934#issuecomment-6938623769); [its second external review](https://github.com/kebag-logic/milan-fpga/pull/934#issuecomment-6942847358); [its third internal review](https://github.com/kebag-logic/milan-fpga/pull/934#issuecomment-6945831260)). An expiry with no recorded owner fails the run (#665). The bound is unchanged.
In those two rows every AECP command is one that the largest legal notice answers, at the costs the CPU budget harness measures for it ([#894's slice ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6845846512); `long_notice.py`): its record, and the poll that sends its notice.
Every ADD or REMOVE_AUDIO_MAPPINGS that is checked, and every SET_CONFIGURATION accepted, is paced ([#904](https://github.com/kebag-logic/milan-fpga/issues/904), [#894's ruling of 2026-11-14](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6883864236); `AECP_PACE_MS`, `sw/firmware/ctrl/aecp/aecp_mbx.h`): AECP's next record waits in its ring, never dropped, until the pace after the paced record was taken. The gate compares whole milliseconds, the edit stamped with the clock read as it is taken, so two edits are taken more than the pace less 1 ms apart and a window of w ms holds at most ceil((w + 1) / P) of them (`paced_rows.edits`, held to a simulation of the gate; [#894's egress ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867990126), item 2): txL charges that many at the largest legal command's record and every other AECP arrival at an ordinary record's cost, and R4L's burst takes one a pace. The pace must be the smallest whole ms, at most 13, that holds txL within its bound and R4L within its bound, 222 ms (238 ms before #1121), at 1x1/1if, and THE TRANSMIT's row within its stated figure at 8x8/1if (#1121) (`tb/verilator/ctrl_service_budget/paced_rows.py`): 8 ms held it before the merge of #810's re-measured costs; at those costs none held it within 40 ms; with the join time at 19 cs and txL's bound at 50 ms 6 ms held it; with `T_egress` counted (49 ms, above) and the largest legal command's record re-measured under the bounded map work (975 us), 7 ms held it, txL 47.98 ms; and with AMAP_LIVE_WRITE's cost re-measured at 30 us ([#894's ruling of 2026-11-14](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6870437042), item 4), 8 ms held it, txL 48.09 ms and R4L 188.39 ms (#894, #908). Every other row charges each AECP record it counts at an ordinary record's cost and at most that many of them as paced records, each at the paced class's record, the dearer of a one-row edit's and an accepted SET_CONFIGURATION's, 305 us at 1x1/1if since GET_AS_PATH's read (#897) and AECP's REBOOT's merge on #894's head (#871), each alone (300 before them) (`edit_rows.EDIT_RECORD_US`; [#894's class-split amendment](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6878532871) and its ruling of 2026-11-14, item 3): #904's one-pass check had raised the edit's past the ordinary 235 us, its cut leaving it at 240 us for an input map and 260 for an output map, and #923's commit of each edit to the datapath's map store through the `EDIT` window at 275 and 295 us (`edit_rows.PACED`), and SET_CONFIGURATION's, which the answering-ports arm's ports reach, is 300 us after its own cut, its running check reading one window word a stream and its stream entries written only when its index moves. With it, a TICK at 50 us and ACMP's owed frame at 55 us, 8 ms then held txL, 48.23 ms, and R4L, 188.41 ms, and every 1x1/1if row held by every source (ACMP 28.80 ms, the last queued notice 127.86). The final pass then restated AECP's timer slot at 70 us, a LINK at 155, a build of one at 735 and, once the SRP drain's record cost (`CTRL_LOOP_SRP_UNIT_US`) was the load gate's 280 us, a TICK at 55: the last queued notice at 1x1/1if was then 132.71 ms, over its 130 ms, at the 900 us slice, and the slice rule chose 950 us, the built slice on #894's head `07ed787e` ([#894's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6888782796)): there 8 ms held txL, 48.43 ms, and R4L, 188.48 ms, and every 1x1/1if row held by every source (the last queued notice 127.21 ms, ACMP 28.95). Composed with SRP's Talker declarations' costs (#895), each the side's that moved it, 9 ms held txL at #894's edit cut, 47.97 ms, and R4L, 203.49; with the polls' base and a pass's events' fixed part measured again on that composition (215 and 35 us at 1x1/1if) the last queued notice was 134.94 ms at 900 us, and the loop was built at the slice rule's 950 us ([#895's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6886630886), item 1), where every row held; composed with #894's SET_CONFIGURATION cut the pace by the rule was 9 ms at round 7B's merge `7e3db6b9` (txL 52.09 ms at 8, 48.40 at 9) and at 950 us the last queued notice was 134.74 ms, over its 130; measured again after the ruling's one cut (item 3), the polls' base was 225 us, as at this head, and the last queued notice 135.43 ms at 950 us, over its 130 at every slice from 650 to 1,100 us, the ruling's stop. By [#895's ruling of 2026-11-15 on that stop](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6892130675) the bound follows the row to 140 ms and the slice rule takes 900 us there, where 9 ms holds txL, 48.58 ms, and R4L, 203.57, and every 1x1/1if row holds by every source, the last queued notice 136.65 ms (#895). With GET_AS_PATH read through the face (#897; [#897's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/897#issuecomment-6890824581), item 4) an ordinary AECP record at 1x1/1if is 245 us and the paced class 305, the same work with its fetches moved by the read's code, and on its merge of `dev-soft-core` `70f4056f` each cost is the side's that moved it from their merge base `234bc149`: every 1x1/1if row holds by every source at the built 900 us, the last queued notice 136.99 ms within its 140, ACMP 29.82 and txL 48.77 ms, the pace stays 9 ms and the slice rule still chooses 900 us (#897). With AECP's REBOOT merged on #894's head ([#871](https://github.com/kebag-logic/milan-fpga/issues/871)), whose image moves the hot code, the survey over every 1x1/1if leg restated by the rule SRP's record at 285 us, and the SRP drain's unit with it, AECP's ordinary record at 240, the paced class's at 305 (310 on #665's final head with its cuts, its one-row edit's 29,331 CPU cycles, now the dearer member) and a pass's events' fixed part at 40: there the slice rule still chose 950 us, 8 ms still held txL, 48.75 ms, and R4L, 188.52 ms, and every 1x1/1if row held by every source (ACMP 29.22 ms, the last queued notice 134.74, so its bound was 135 ms). With the join time at 18 cs and `T_egress` derived at each rate (#1121's rulings of 2026-12-24), txL's bound is 52 ms and R4L's 222 ms: 8 ms holds txL, 49.65 ms, and 7 ms does not, 53.20 ms. But at 8 ms THE TRANSMIT's row at 8x8/1if is 84.12 ms, over the 80 ms `CTRL_LOOP_TX_MS` states there, so the pace must hold that row as well and is 9 ms at every rate: 79.49 ms there, and at 1x1/1if txL 48.08 ms and R4L 203.59 ms. A final pass holds each AECP record it measures to its class, runs every group of arm A, and runs the answering-ports arm's accepted SET_CONFIGURATION, its SET_STREAM_INFO and its GET_AS_PATH answered with its entries, and its accepted REBOOT and a refused one (`tb/verilator/ctrl_service_budget/record_classes.py`).
The rows cover legal notices only: a control_data_length of at most 524 (IEEE 1722.1-2021 9.2.2.6). A command past it is [#903](https://github.com/kebag-logic/milan-fpga/issues/903)'s, and its behaviour is unchanged.
Each path's measured service keeps T_svc, as the table below states.
At 1x1/1if every notice queued behind the first is committed within 140 ms, the owner's bound, and within the queued rule's figure under it that the tree states, 135 ms at this head (`AECP_QUEUED_MS`, `sw/firmware/ctrl/aecp/aecp_mbx.h`, stated for each shape as `CTRL_LOOP_QUEUED_MS` in THE SHAPES, `sw/firmware/ctrl/loop/ctrl_loop.h`; 135 ms for the row's 132.95 ms with the AECP notice item restated to 165 us by [#977's ruling of 2026-11-26](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7180135694), item 1, 130 ms for the row's 127.43 ms on the composed train with #977, its walk at 35 us, 130 ms on the SRP cut's head and on #894's head, and 130 ms at 8x8/1if, its own, never 1x1/1if's), and the first within its 20 ms: the rows by every source hold both at the built design's slice (`tb/verilator/ctrl_service_budget/rows_tiers.py`, `flip_grade.py`), and the CPU budget harness fails a run whose measured queue passes either (`notice_window.py`).
The 130 ms is [#894's amendment](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6862465874) to its contingent ruling, item 2: after #908's cuts the last queued notice's row was 125.84 ms (127.21 at #894's head; 134.74 with AECP's REBOOT merged on it, #871, so 135 ms there), over decision D's 125 ms, half of the 250 ms a controller waits on an AECP command, and the bound is that row rounded up to the next 5 ms, never over 140 ms (`tb/verilator/ctrl_service_budget/queued_bound.py` derives it and the flip check refuses any other statement). Composed with SRP's Talker declarations (#895), the row is 135.43 ms at the 950 us slice after the one cut of [#895's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6886630886) (item 3): 10.43 ms over decision D's 125, 5.43 over #894's amended 130, and 4.57 within the amendment's 140. So by [#895's ruling of 2026-11-15 on that composition](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6892130675), item 1, the bound follows its row in #895 alone, 140 ms at 1x1/1if, and #894's head keeps 130, which 8x8/1if keeps on their composition, keyed on its shape; at the slice rule's 900 us there the row is 136.65 ms, which rules the same 140. On the SRP cut's head the owner's decision of 2026-11-20 ([#665](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-7044585511), ruling item 4) restated 1x1/1if's notice path from its measurement there; the slice rule then takes 950 us, where the row is 127.31 ms, which rules 130 ms, and 140 ms stays the owner's bound. With #977 the AECP notice item measured 15,464 CPU cycles over every arm and group, 165 us by the recorded rule; at it the row is 132.95 ms, which rules 135 ms, and ACMP's row keeps 0.60 ms of its 30 ([#977's ruling of 2026-11-26](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7180135694), item 1). The next step of the grid would reach 140 ms and goes to the owner. #908 stays open while it is over 125 ms.
Each stated cost of a notice, of a round's cold start and of a pass given whole is the most measured over every instance plus 5 %, and the CPU budget harness fails a round or a pass given whole over its stated cost; a refused attempt's, `AECP_ATTEMPT_US`, is held by that round check and restated only where a ruling measures it: at 8x8/1if a round's cold start and a refused attempt are the line over its rounds measured, plus 5 %, 165 and 25 us ([#894's round 3 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6878014227), item 1; [SPLIT_CONTROL_MEMORY.md section 13](../design/SPLIT_CONTROL_MEMORY.md#the-shapes-and-8x81if)).
One exception, by the [maintainer-delegated decision of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6842347916): a round's cold start at 8x8/2if, `AECP_ROUND_COLD_US`, is 185 us, 2.7 % over the most measured, 180.16 us, not 5 %.
Its reason was the loop search's, before THE TIERS retired it: 185 us was the most THE RETRY's search held the first notice of a queue to 22 ms at, and 186 us failed it then. Under THE TIERS the 8x8/2if first queued notice is a tier row, 21.11 ms by every source at this head (20.93 at #894's), stated 22 ms and reported (#890); the decision and its 185 us stand.
The exception expires at the 8x8/2if flip: [#890](https://github.com/kebag-logic/milan-fpga/issues/890) closes only with a measured cold start of at most 176.1 us, or on a new owner decision.
At 8x8/2if the stated bounds stand, 22 ms for the first and 62 ms for every other within a ceiling of 70 ms, [amended on 2026-11-07](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6707464945): its rows by every source do not fit under the tiers, and are reported, not held, by the [owner's decision of 2026-11-12](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6814835849), owed to #872; the flip there holds the long-window load at 0.75 (#890) and a fresh measurement in which every row fits its bound.
At 8x8/1if, one AVB Interface with the 8x8 streams, the flip holds the contract-rate run on the built image, its largest-notice, `srp` and queued-notice groups included, by [#894's ruling on its round 7](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867393730), item (b), and [its round 2 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6871343905): no budget miss beyond the rows the egress decides, every join interval within the harness's commit-side gate, 181.0 to 239.0 ms when it was measured (#1121 restates the gate at each rate, above), every measured row within its bound (20, 30, 90 ms, the first queued notice's 20 and the last's 130 ms, the MRPDU's 49 ms and the paced R4L's 238 ms then, 52 and 222 ms since #1121, [#894's egress ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867990126), item 1), the long-window load at most 0.79 ([#977's owner decision of 2026-11-28 on the 8x8/1if load ceiling](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7235670586), for the deliveries a registering record defers, a load term since [the manager's decision on #977's deferred deliveries](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7229657853); 0.77 by [#977's owner decision of 2026-11-27](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7213594113), for the registration cost its swap record states by the rule; 0.76 from [its decision of 2026-11-25](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7160202807), which raised it from 0.75; `flip_grade.FLIP`) and the platform image at most 56.0 RAMB36. Measured on the image whose SRP adapter copies a Listener's change where lwSRP reports it ([#930](https://github.com/kebag-logic/milan-fpga/issues/930)), which the head carries (at 8x8/1if with the hold-off's one immediate restated to 2,027 cs for THE TRANSMIT's 75 ms, the legs it reaches measured again, [SPLIT_CONTROL_MEMORY.md section 13](../design/SPLIT_CONTROL_MEMORY.md#the-shapes-and-8x81if)), holds, as the image that merges dev-soft-core `70f4056f` (#901's Talker declarations) and round 3's image (whose THE RETRY's round costs are its shape's, [#894's round 3 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6878014227)) each did at their own figures: every row the CPU decides within its bound, every join interval within the gate, every round of THE RETRY within its statement, and the load 0.735 at the pin (0.718 on the image that merges `70f4056f`); on that image six of the seven rows the egress decides grew past their ledger figures, by 0.190 to 0.273 ms, and [#894's ruling of 2026-11-16](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6914952893), item 1, moves the six to the rule's figures at that measurement, and with #930's copies `service.aecp.last` grew by phase past its figure, by 0.109 ms, which [#894's ruling of 2026-11-17](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6934688411) moves to the rule's ([SPLIT_CONTROL_MEMORY.md section 13](../design/SPLIT_CONTROL_MEMORY.md#the-shapes-and-8x81if)).
The rows the egress decides are `backlog-owed`'s seven, set by the scenario's 60 ms egress hold: they miss in the same form at 1x1/1if and at 8x8/2if and stay recorded misses in the ledger by their row names ([SPLIT_CONTROL_MEMORY.md section 13](../design/SPLIT_CONTROL_MEMORY.md#the-shapes-and-8x81if)), each figure the scenario's 60 ms hold plus the service behind it at the largest of its stated measurements plus 5 %, rounded up to 0.01 ms ([#894's ledger ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6892938049), item 2), not passing, since this clause charges TX backpressure to the service budget; a new or larger miss fails the leg (the round 2 ruling, item (a)), which `tb/verilator/ctrl_service_budget/egress_ledger.py` holds: a row over its ledger figure, whatever its name, or any other miss, fails.
Its rows by every source are reported, not held, owed to #872; a measured row the CPU decides over its bound, or the load over 0.75, starts #872's second-hart study ([the trigger](https://github.com/kebag-logic/milan-fpga/issues/872#issuecomment-6862464924), as the round 2 ruling restates it). The load trigger was met at 0.757 on 2026-11-25: the study runs, and the owner ruled no second hart for this image ([#977's ruling of 2026-11-26](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7180135694), item 3).
Tier 2's slice, THE TRANSMIT's builds, an SRP record's stated cost, which the slice starts a record only within, and THE RETRY's round costs, a round's cold start and a refused attempt's (`AECP_ROUND_COLD_US`, `AECP_ATTEMPT_US`), with the last queued notice's bound (`AECP_QUEUED_MS`) and THE TRANSMIT's figure (`CTRL_LOOP_TX_MS`), are stated for each static shape the builder states, its interfaces and its streams, never by the interface count alone, and a shape not listed fails the build (THE SHAPES, `sw/firmware/ctrl/loop/ctrl_loop.h`; `tb/verilator/ctrl_service_budget/shape_costs.py`, which names a point whose round costs fall back to the interface count's; [#894's round 3 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6878014227), item 1): at 8x8/1if the slice is one MRPDU's build measured there plus 5 %, 1,475 us, within the ruling's 1,600 us, an SRP record 365 us, the load gate's record.srp there, its measured record 350 us (32,936 CPU cycles with #930's Listener copies), and THE RETRY's round 165 us once and 25 us a refused attempt. The harness holds a pass's polls at each shape's own stated costs (`poll_grade.py`). At 8x8/1if the record and the polls are its measurement on the tree that merges #902 plus 5 % (the round 2 ruling, items (b)(ii) and (b)(iii)). Each shape also states the pass of a record THE DRAIN takes alone, from the pass's start to the record's end (`CTRL_LOOP_ALONE_US`; [#977's ruling of 2026-11-27 on the alone records](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7216582862), item 1): the longest pass of one SRP record measured over every group of every arm plus 5 %, at most 1,935 us, 925 us at 1x1/1if, under its slice, and 1,840 us at 8x8/1if. The harness holds a pass of one SRP record to the larger of it and the slice, the slice statement staying as it is; the rows by every source open on that larger figure with THE SETTLE of the record a term beside it (105 us at 1x1/1if; 425 us at 8x8/1if, the ruling's 415 restated by the rule over the registering groups; item 3); at 8x8/1if the polls' base is 350 us and the walk 150 us (item 2); and a pass that carries a record alone makes no binding change, the next delivery owing it (item 4).
The most notices a datapath reset can leave pending (`AECP_NOTICES_MOST`, `sw/firmware/ctrl/aecp/aecp.h`) is at one interface the image's own descriptors', which the shape header states: 12 at 1x1/1if and 40 at 8x8/1if, where it was the 1x1's 12 before (the round 2 ruling, item (b)(iv)). Each pending notice is kept in its descriptor's event, so none is dropped at any count; the host suite holds every notice the 8x8 descriptors hold kept and sent once, and a build whose descriptors hold more than the count fails.
Under the search both bounds held with other ports still refusing: each refused attempt was charged to its round, on the assumption that a port, one window read, answers for all it serves or for none, so a queue has at most all but one of the ports refusing.
The same decision of 2026-11-08 allows two more rows 22 ms at 8x8/2if: an AECP record beside queued notices, and a link change composed with SRP's burst.
Every other row, and every row at 1x1/1if, keeps T_svc.
A zero random draw gives `W=0`.
For a periodic expiry alone, the deadline starts the service interval.
State-machine inputs requiring no transmission finish at state/timer commitment.
Their transition service has the same project bound.

| Moved path | Normative timing and source | Derivation: related interval and 10% ceiling | Additional normative obligation |
|---|---|---|---|
| ADP startup AVAILABLE | Milan v1.2 5.6.3.5.2: random delay 0 to 2 s | 2 s random-window extent gives 200 ms; the bound is `T_svc=20 ms`. Zero draws are serviced immediately, never treated as a positive interval | Preserve the selected draw and startup state |
| ADP DISCOVER, GM_CHANGE, LINK_UP and periodic AVAILABLE | Milan v1.2 5.6.3.5.3/.4/.5/.7/.9 and Table 5.50: 0 to 4 s random delay; fixed 5 s advertise timer. Milan 5.6.2: `valid_time=10`; IEEE 1722.1-2021 6.2.2.5: two-second units, hence 20 s validity | min(4 s, 5 s, 20 s) x 10% = 400 ms. For the whole ADP function, startup tightens this to 200 ms | Apply Table 5.51; a DISCOVER or GM change in DELAY does not restart it. Advertisement and discovery aging are separate timers |
| ADP SHUTDOWN to DEPARTING | Milan v1.2 5.6.3.5.8/.11 requires transmission, without a numeric shutdown-response maximum | Related ADP minimum positive window extent is 2 s, giving 200 ms. The 20 ms service bound, T_svc, is project policy | Stop the applicable timer and send DEPARTING. Preserve its order before a restart's AVAILABLE |
| Listener ADP AVAILABLE, DEPARTING and discovery aging | Milan v1.2 5.6.4.1, Table 5.54 and 5.6.4.5.1-.4: process each matching bound sink; arm/reset TMR_NO_ADP from received `valid_time`. IEEE 1722.1-2021 6.2.2.5: two-second units; Milan 5.6.2 sends 10, hence 20 s | Milan validity 20 s gives 2 s; the minimum legal received validity is 2 s, giving 200 ms (also the related ADP startup ceiling). A resulting ACMP action uses the tighter 200 ms transaction interval (Milan 5.5.2.3, Table 5.26), giving 20 ms, equal to T_svc. The same 20 ms bound covers reception or original expiry through discovery and connection commitments, including any resulting TX commit | Preserve received validity, interface/GM/domain guards and restart event ordering. Record normative connection waits separately; do not restart the service allowance at discovery-to-connection handoff |
| ACMP PROBE_TX, GET_TX_STATE, BIND_RX, UNBIND_RX, GET_RX_STATE | Milan v1.2 5.5.2.3, Table 5.26: each transaction times out at 200 ms, replacing the applicable IEEE 1722.1-2021 Table 8-1 value | 200 ms x 10% = 20 ms, equal to T_svc; service <= 20 ms. The complete command transaction must finish inside 200 ms with measured margin | A retry cannot enlarge one attempt's timeout; delayed probe/backoff events retain Milan 5.5.3 timers |
| AECP solicited AEM, descriptor and counter responses | IEEE 1722.1-2021 9.3.2.6: respond within 240 ms; transaction timeout 250 ms | min(240, 250) ms x 10% = 24 ms; service <= T_svc = 20 ms; a command answered IN_PROGRESS, 12 ms (the last column). The complete response must meet 240 ms with margin | IN_PROGRESS is answered only by a change of face state whose acknowledgement it waits for (#665, [the face's writer](../design/MAILBOX_SPLIT.md#the-firmwares-writer)); its one final response follows within the 120 ms cadence, whose 12 ms ceiling is below T_svc and so is that path's bound, min(T_svc, 12 ms). No getter answers IN_PROGRESS |
| AECP MVU response | Milan v1.2 5.4.3.4: response within 240 ms; transaction timeout 250 ms | 240 ms x 10% = 24 ms; service <= T_svc = 20 ms, with the same wire-response margin | Apply the MVU-specific response and refusal rules |
| AECP successful-command and asynchronous notifications | Milan v1.2 5.4.5.2; IEEE 1722.1-2021 7.5.2: immediate notification after the successful state-changing response; Table 5.22 defines asynchronous triggers, without a numeric delivery maximum | Related AECP response interval 240 ms gives 24 ms; the bound is `T_svc=20 ms`, a project event-to-commit budget, not a new normative timeout, and for notices queued behind one another the queue's bound above | Response precedes its notification, including cross-protocol causality (#653). Do not wait out T_svc deliberately; notify immediately |
| AECP GET_COUNTERS push | Milan v1.2 5.4.5.2, Table 5.22: at most one notification per descriptor per second. Counter updates: Milan 5.3.7.7/5.3.8.10, at most 1 s | Spacing gives 100 ms; shared AECP response interval tightens the ceiling to 24 ms. Service <= T_svc = 20 ms once eligible; record the preceding rate-limit wait separately | One second is minimum spacing, not a maximum delivery latency. Coalesce pending changes; preserve counter observation and reset semantics |
| AECP liveness, unlock and optional identification | Milan v1.2 5.4.5.3: 30 to 60 s monitor then CONTROLLER_AVAILABLE; 5.4.2.2: 60 s unlock. IEEE 1722.1-2021 7.5.1/7.5.1.2.1: three Identify notifications, spaced 150 ms when enabled | 150 ms x 10% = 15 ms is the tightest enabled notification interval, and the bound, below T_svc, while identification is enabled; service <= 20 ms otherwise. Probe responses still obey 9.3.2.6 | Preserve registration, retry, removal and identification ordering; the optional feature is not enabled by this requirement |
| MAAP PROBE and conflict DEFEND | IEEE 1722-2016 B.3.4.2 with constants B.3.3/Table B.8: strictly 500 ms < probe interval < 600 ms; `MAAP_PROBE_RETRANSMITS=3`. B.3.2/Table B.7 defines conflict handling; B.3.5.5 defines the conflicting-PROBE event and B.3.6.6 the DEFEND action | 500 ms x 10% = 50 ms; service <= T_svc = 20 ms. Three retransmissions do not multiply the per-action budget | DEFEND on the applicable conflicting PROBE transition. The probe interval is not a normative received-PROBE response timeout |
| MAAP ANNOUNCE and reallocation | IEEE 1722-2016 B.3.4.1 with constants B.3.3/Table B.8: strictly 30 s < announcement interval < 32 s; B.3.2/Table B.7 governs loss and retry | Announcement gives 3 s; the shared 500 ms probe interval tightens this to 50 ms | Preserve randomization, strict bounds and address-loss handling; service time cannot push a timer beyond its upper bound |
| SRP/MRP MSRP and MVRP join, leave, periodic and LeaveAll | IEEE 802.1Q-2018 10.7.4/10.7.11, Table 10-7; Milan v1.2 4.2.7.1.1, Table 4.3 overrides: JoinTime 200 ms (180 to 240), LeaveTime 5000 ms (4500 to 7500), periodic 1000 ms (900 to 1500), LeaveAll 10 to 15 s (+/-0.5 s) | Conservative shortest allowed interval: 180 ms x 10% = 18 ms, relaxed to T_svc = 20 ms by the [owner's ruling of 2026-11-06](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6681686082). LeaveTime gives 450 ms; periodic 90 ms; LeaveAll 950 ms. The bound is T_svc; it fits each. Under the control loop's priority tiers (option B, [#665](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6732443213)) SRP's records take decision D's 90 ms, and an MRPDU a timer owes 52 ms at the split, the most lateness the MRP timer budget holds ([#894's ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6840564634), item 1; 40 ms at the 200 ms default): the armed JoinTime, 180 ms (above), plus it and the image's 8 ms `T_egress` within Table 4.3's 240 ms, with no margin ([#894's contingent ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6858269025), item 3, and its [egress ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867990126), item 1; #1121's rulings of 2026-12-24), where 90 ms would give 279 ms | Under the control loop's priority tiers ([#894](https://github.com/kebag-logic/milan-fpga/issues/894)) SRP's records are tier 2: the composed burst's last SRP record and SRP's last record beside a link change are held by every source to decision D's 90 ms, half of MRP's JoinTime as the firmware applies it (R5 and R6, `tb/verilator/ctrl_service_budget/rows_tiers.py`). Every MRPDU a join, periodic or LeaveAll timer makes owed is THE TRANSMIT's tier-2 build. By every source it waits for tier 1's records, and at 1x1/1if it is committed within 52 ms of the centisecond that owes it ([#894's ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6840564634), item 1): `CTRL_LOOP_TX_BOUND_MS`, the tx row of `rows_tiers.py` held by `flip_grade.py` (34.00 ms with SRP's Talker declarations composed with #894's SET_CONFIGURATION cut and measured again, at the slice rule's 900 us, [#895](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6876349305)), and `CTRL_LOOP_TX_MS`, that row rounded up, held to it at compile time in `ctrl_loop.c`: 35 ms since GET_AS_PATH's read composed with them puts the row at 34.20 (#897; 34 before). At 8x8/2if, whose rows are reported, `CTRL_LOOP_TX_MS` is 105 ms, its tx row's 104.69 rounded up (104.25 with SRP's Talker declarations' costs restated there), and a withdrawn Talker's hold-off, `SRP_REDECLARE_CS`, which counts it and a JoinTime inside two nominal longest LeaveAll periods (#951, #956), follows it: 2,971 cs at two interfaces, 2,978 at 1x1/1if, and 2,974 at 8x8/1if (each 1 cs more than before the 18 cs join time, #1121), whose `CTRL_LOOP_TX_MS` is its own tx row rounded up, 80 ms for the 79.49 ms of its row opened on a record's pass alone with its SETTLE (79.48 at the ruling's 415 us SETTLE; [#977's ruling of 2026-11-27 on the alone records](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7216582862), item 5, approved by [the owner's decision of 2026-11-27](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7217388999)), 77 ms for the 76.81 ms of #665's final head with its cuts ([#665's ruling of 2026-11-18, re-ruled](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6972255348), item 2a; 75 ms for 74.26 before them), held to that row by `flip_grade.py --check` (`tx_held`) and at most 80 ms, so the transmit term stays 8 cs there, each figure stated for its shape (THE SHAPES), never by the interface count, so a withdrawn Talker's hold-off follows its own shape's row. The earlier figures are history: #951 added both terms past the two periods (3,027 cs at 8x8/1if), and before it the hold-off was two LeaveAllTime periods with the terms above them, 2,026 cs at 70 ms and 2,027 at 75 to 80 ms ([#895's ruling of 2026-11-15 on that figure](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6895331865), items 1 to 3; #894's head keeps 99). Counted inside the two periods, the terms cover the declaration's latest departure, so a longer row declares a changed destination sooner, 10 ms sooner at two interfaces than at 99 ms, and it reaches the wire no later than the two periods, 30.0 s, after the Leave's request, at every withdrawal phase and join timer state (the owner's decision of 2026-11-21 on #956; IEEE 802.1Q-2018 35.2.2.8, 10.7.4.3). The CPU budget harness measures it in every group against that bound, `CTRL_LOOP_TX_BOUND_MS` as `ctrl_loop.h` derives it (`mrpdu_grade.py`; [#894's round 2 ruling for 8x8/1if](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6871343905), item (b)(i)), where it held it to T_svc's 20 ms before. lwSRP arms a participant's join timer as an MRPDU is committed, so its next transmit opportunity comes within JoinTime plus that lateness, and its frame within `T_egress` more, inside Table 4.3's 240 ms. Its periodic and LeaveAll timers restart at their expiry (IEEE 802.1Q-2018 Tables 10-6 and 10-5), so each of their MRPDUs is on the wire late by at most that and `T_egress` against a fixed schedule: 950 to 1050 ms, and 9.96 to 15.04 s. 10.7.11 a) holds: 2 x 240 + 6 x 10 = 540 ms, under LeaveTime's least. At 8x8/2if the rows by every source are reported, not held (the [owner's decision of 2026-11-12](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6814835849), owed to #872). The loop before the tiers held both by construction. A point-to-point requested transmit opportunity occurs within JoinTime, at most three per 1.5 x JoinTime. Timer resolution stays <= 1 centisecond; delayed service must not lose ticks |

MRP's 10 % ceiling of 18 ms is relaxed to T_svc by the owner's ruling of 2026-11-06, so MRP's paths are graded against 20 ms.
ACMP's ceiling, which also bounds a discovery input's resulting ACMP action, equals T_svc at 20 ms.
Every other family's ceiling is above T_svc, so T_svc is its bound.
An AECP command answered IN_PROGRESS is bound by its 120 ms cadence at 12 ms, below T_svc.
Optional identification would bound its path at 15 ms; it is not enabled.
MRP timer resolution is a separate precision requirement, not service allowance.

Normative timer bounds include service and egress effects where applicable.
At the 200 ms MRP default, 40 ms remains before 240 ms; at the split's 180 ms (above), 60 ms.
At the split, THE TRANSMIT's MRPDU bound, 52 ms, and the image's `T_egress` below, 8 ms, take the whole 60 ms, so a requested opportunity is on the wire within Table 4.3's 240 ms ([#894's egress ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867990126), item 1; #1121's rulings of 2026-12-24); the MRP paths' service bound, T_svc's 20 ms, lies inside it.
A MAAP probe interval drawn within 20 ms of its 600 ms upper bound cannot absorb the 20 ms service bound blindly.
Schedule with measured error margins while preserving randomization and strict bounds.
No budget converts a minimum interval into a response deadline.

For numeric response deadlines, measure the complete interval separately.
Ingress, service, TX queuing, arbitration, serialization and network allowance count.
Require `T_ingress + T_svc + T_egress + T_network < timeout`, where `T_svc` is the path's bound, `min(T_svc, C)`.
For AECP, also enforce its separate 240 ms response endpoint.
Publish each measured allowance and the remaining positive margin.
A mailbox commit alone cannot prove the wire deadline.
Dropped or unserved accepted records fail, rather than disappearing from measurements.

`T_ingress` is per path (#917).
A record that finds its channel's token is published within 64 mailbox cycles of its last byte, and its allowance is 1 ms.
A record its channel's bucket holds (#917; [the held frame](../design/MAILBOX_SPLIT.md#the-held-frame)) is published at the channel's next refill: its allowance is one refill period of its channel plus that 1 ms.
The [channel table](MAILBOX_CONTRACT.md#channels-and-the-ingress-filter) states each channel's held allowance, generated from its `refill_ms`.

At the approved budget it holds for each numeric response deadline, with this margin, for a record that finds a token and for a held one.
Each row states its deadline, the channel its command arrives on, its timeout, its bound and `T_egress`, and the header states the proposal's bound.
[`gen_mailbox.py`](../../sw/mailbox/gen_mailbox.py) writes the other six columns from [`mailbox.yaml`](../../sw/mailbox/mailbox.yaml): `T_ingress` and both margins for a token, then the same for a held record, whose `T_ingress` is the row's channel's `refill_ms` plus 1 ms.
`gen_mailbox.py --check` fails, naming the row, when a written cell differs from what the contract gives or a margin is not positive; `--write` rewrites the cells, so a change to a channel's `refill_ms` moves its rows.

<!-- response-margins:start -->
| Response deadline | Channel | Timeout | Bound | `T_egress` | `T_ingress`, a token | Left for `T_network`: the margin | At the 10 ms proposal | `T_ingress`, held | The margin, held | At the 10 ms proposal, held |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ACMP command to its response (Milan v1.2 5.5.2.3, Table 5.26) | `acmp` | 200 ms | 20 ms | 17 ms | 1 ms | 162 ms | 172 ms | 6 ms | 157 ms | 167 ms |
| AECP command to its response (IEEE 1722.1-2021 9.3.2.6) | `aecp` | 240 ms | 20 ms | 17 ms | 1 ms | 202 ms | 212 ms | 6 ms | 197 ms | 207 ms |
| AECP command to its response, the controller's transaction timeout (9.3.2.6) | `aecp` | 250 ms | 20 ms | 17 ms | 1 ms | 212 ms | 222 ms | 6 ms | 207 ms | 217 ms |
| AECP MVU command to its response (Milan v1.2 5.4.3.4) | `aecp` | 240 ms | 20 ms | 17 ms | 1 ms | 202 ms | 212 ms | 6 ms | 197 ms | 207 ms |
<!-- response-margins:end -->

Neither fabric allowance is a measurement. Each is a bound the design gives:
- `T_ingress`, 1 ms for a record that finds a token: `KL_mbx_rx` commits it within 64 mailbox cycles of its last byte, 0.64 us at 100 MHz, as the CPU budget harness requires of such a commit; the receive chain ahead of it is 656 ns in the board's configuration.
  A held record's commit comes at its channel's next refill, at most one refill period after its last byte, so its allowance is that period plus the same 1 ms; the harness requires it of every held record and measures the held path from the frame's last byte (`grade.py`, group `aecp-held`).
  That measurement already contains the held delay, and it is graded against the bound; the held margins above subtract the held `T_ingress` again on top of the bound, which counts the delay twice and is conservative.
- `T_egress`, from a record's commit to its frame's last octet on the line, is a bound at each port rate, derived from the hardware's constants by [`egress_bound.py`](../../tb/verilator/ctrl_service_budget/egress_bound.py) and rounded up to the ms (#1121).
  `KL_mbx_tx` sends the SRP channel's ring first and the others in commit order (#1109), so it has two figures:

  | Record | 1 Gb/s | 100 Mb/s | The image's |
  |---|---:|---:|---|
  | An SRP record | 5.222 ms, stated 6 | 7.749 ms, stated 8 | 8 ms, `CTRL_LOOP_T_EGRESS_MS` |
  | An ADP, ACMP, MAAP or AECP record | 9.738 ms, stated 10 | 16.720 ms, stated 17 | 17 ms, `CTRL_LOOP_T_EGRESS_OTHER_MS`, which the margins above use |

  Ahead of an SRP record can be, all at once: the frames past the rings, 65 of the shortest, 64 in the control path's frame FIFO (#1115) and one in the packer or the clock crossing; the record being read, a maximum frame; and the SRP ring's own records, 55 of the shortest beside the record itself in 512 words.
  Ahead of any other record can be those; every other channel's ring full of its engine's shortest record, its own included; and the SRP records committed while it waits, each a maximum frame: at most three a participant in any 270 ms (IEEE 802.1Q-2018 10.7.11, "not more than three"; `join_grade.py` holds every run to it and `srp_own_leaveall.cpp` the SRP adapter), so 12 for MSRP and MVRP at two interfaces.
  The mailbox driver refuses a record under 25 bytes (`MBX_TX_LEAST_BYTES`), the shortest MRPDU's frame, an MVRP LeaveAll with no value. It counts each refusal, and `milan_status` reports the count (`MBX_TX_REFUSED`). The other engines' shortest frames are 60 bytes (MAAP), 70 (ACMP), 82 (ADP) and 38 (AECP).
  Each frame ahead costs its beats and then the longest of three waits: the gasket's 512 clocks, its own line time with the opening of the MAC's lower-frame gate (#1118), and the next frame's store in the FIFO. Added to them are the lower frame in the MAC, the six gPTP frames the plane may send, the class A still queued from earlier intervals, and class A at 75 % of each 125 us interval.
  Leaving any one of these out moves a figure in us that `ctrl_loop.h` states, and `flip_grade.py --check` fails on it. The MAC's own delay from a frame's last beat to its first octet is neither counted nor measured.
  An image does not state its link's rate to the firmware, so every image takes the 100 Mb/s figures, which hold at 1 Gb/s too. A shipping AX7101 image runs its link at 1 Gb/s alone, and an MII image at 100 Mb/s alone; 10 Mb/s is published as link down ([LINK_RATE_FLOOR.md](../limitations/LINK_RATE_FLOOR.md)).
  The bounds hold while class A is within 75 % of the rate the link runs. The builder admits class A against the board's rate, so they would not hold for the deferred live rate switch (#1058) admitted at 1 Gb/s and linked at 100 Mb/s.
  On the trunk's RTL the longest waits measured are 3.86 ms at 1 Gb/s and 6.55 ms at 100 Mb/s for an SRP record, and 6.69 and 14.79 ms for another channel's (`sim_trunk.cpp`, run M).
  The 240 ms of Table 4.3 holds with no margin: 180 ms armed, THE TRANSMIT's 52 ms and 8 ms of `T_egress`.

The datapath tap that carries both is open ([MAILBOX_SPLIT.md](../design/MAILBOX_SPLIT.md#open-items)).
An egress held longer than the allowance, as the composed owed row's 60 ms hold models, is outside this table and open under [tsn-c-stack #26](https://github.com/kebag-logic/tsn-c-stack/issues/26).
`T_network` is the requester's own egress and ingress and the wire both ways.
The inequality holds for any network whose round trip, outside the end station, stays below the margin; H-ACMP and H-AECP measure it on the wire.

### 3.4.2 Control service test hooks

These hooks are acceptance requirements for the integration lanes.
They are not claims of implemented instrumentation or passing target timing.
Use a monotonic elapsed-time clock, independent of PHC steps.
Record placement, shape, core clock, input identity and timestamp resolution.
A measured upper bound includes that resolution and instrumentation error.

| Hook | Trace to requirements | Start and completion observations | Required checks |
|---|---|---|---|
| H-ADP | FR-DISC-01..05; NFR-SCOUT-01..03; NFR-SCOUT-08 | ADP `RX_HEAD` commit or startup/GM/link/shutdown occurrence; timer arm and original deadline; AVAILABLE/DEPARTING `TX_HEAD` commit and wire departure; filter checks observe ingress, RX publication, core delivery and FILTER_MISMATCH | Startup, DISCOVER, periodic, GM, both link edges, shutdown/restart; full rings; zero/max draws; ignored events and stale tags; DEPARTING before AVAILABLE; tagged-frame, wrong-destination and wrong-AVTP-subtype rejection; FILTER_MISMATCH count. |
| H-DISC | FR-DISC-01..05; FR-CONN-01..04; NFR-SCOUT-01..03 | Received ENTITY_AVAILABLE/ENTITY_DEPARTING `RX_HEAD` commit or original TMR_NO_ADP deadline to every matching sink's discovery/timer and resulting connection-state commitment; include the last resulting `TX_HEAD` commit and wire observation where transmission follows | Every Table 5.54 cell; received-valid_time arm/reset and expiry; available_index restart; interface and GM/domain mismatch; departing; all matching bound sinks; late receive handling or aging must fail independently of H-ADP |
| H-ACMP | FR-CONN-01..04; NFR-LAT-02; NFR-SCOUT-01..03; NFR-SCOUT-08 | ACMP `RX_HEAD` commit to the matched response `TX_HEAD`; originated command commit to response receipt; discovery/probe timer deadline to its action; filter checks observe ingress, RX publication, core delivery and FILTER_MISMATCH | Each Table 5.26 command, success/refusal, retry, distinct sequence/unique IDs, restore and fast connect; wire round-trip < 200 ms with margin; tagged-frame, wrong-destination and wrong-AVTP-subtype rejection; FILTER_MISMATCH count; own-unicast receive tolerance and foreign-unicast rejection. |
| H-AECP | FR-ENUM-01/02; FR-CTRL-01..06; FR-MVU-01..03; NFR-SCUP-04; NFR-LAT-02; NFR-SCOUT-08 | AECP `RX_HEAD` commit to matched response `TX_HEAD`, plus received-command and emitted-response wire observations; filter checks observe ingress, RX publication, core delivery and FILTER_MISMATCH | AEM/MVU, descriptors, getters/setters, counters and refusals; longest image/state access; locks; malformed/truncated requests; response <= 240 ms with margin; own-target commands and own-controller responses pass; CONTROLLER_AVAILABLE response reaches the core (Milan v1.2 5.4.5.3), while a response for another controller_entity_id is dropped even when target_entity_id = own; a foreign-target command is dropped even when controller_entity_id = own. Reject another interface's unicast MAC and a foreign destination. |
| H-NOTIFY | FR-CTRL-03; FR-MGT-01/02; NFR-SCOUT-02/03 | Causal command RX or asynchronous state-change occurrence to the last required notification `TX_HEAD`; record response commit and every recipient's wire departure | Successful-command ordering, cross-channel ACMP response then AECP notice, all registered recipients, departure probes, unlock, enabled Identify spacing, full transmit rings |
| H-COUNTERS | FR-CTRL-04; FR-STR-04; NFR-OBS-01; NFR-SCOUT-02/03 | Fabric counter snapshot/update event to the last push `TX_HEAD`; previous notification wire time supplies eligibility; solicited GET_COUNTERS uses H-AECP | Every descriptor bank and stream, coherent snapshots, resets/wrap, multiple changes while rate-limited; >= 1 s per-descriptor wire spacing; <= 1 s counter update |
| H-MAAP | FR-MAAP-01; NFR-SCOUT-02/03; NFR-SCOUT-08 | MAAP `RX_HEAD` commit or original timer deadline to PROBE/DEFEND/ANNOUNCE `TX_HEAD`; state completion when no frame is required; filter checks observe ingress, RX publication, core delivery and FILTER_MISMATCH | Conflict in each state, three probe retransmissions, allocation loss/retry, strict probe/announce intervals, ring stalls and boundary draws; tagged-frame, wrong-destination and wrong-AVTP-subtype rejection; FILTER_MISMATCH count; MAAP_DEFEND to own unicast reaches the core (IEEE 1722-2016 B.2.1), while MAAP_PROBE or MAAP_ANNOUNCE to own unicast and MAAP_DEFEND to a foreign unicast are rejected and counted. |
| H-SRP | FR-SRP-01..03; FR-CONN-02; NFR-SCOUT-01..03; NFR-SCOUT-08 | SRP `RX_HEAD` commit or fabric timer deadline to MRPDU `TX_HEAD`; registrar/state-apply commitment for non-transmitting transitions; filter checks observe ingress, RX publication, core delivery and FILTER_MISMATCH | MSRP/MVRP joins, withdrawal, malformed vectors, LeaveAll/periodic expiry, coalesced tick backlog, reservation/licence updates; JoinTime and LeaveTime bounds; tagged-frame and wrong-destination rejection for MSRP and MVRP; wrong AVTP subtype cannot select srp; FILTER_MISMATCH count. MSRP/MVRP have no AVTP subtype field. |

The five filter hooks also start before mailbox publication.
Inject each table row's valid frame as a positive control.
Change tag, destination, EtherType, subtype and identity separately where applicable.
Rejected input MUST create neither an RX record nor core delivery.
Use an unassigned AVTP subtype for the wrong-subtype rejection.
Also inject untagged AAF and CRF; neither has a channel.
For MSRP/MVRP, test AVTP substitutions without inventing an MRP subtype.
Each untagged control tuple mismatch MUST increment FILTER_MISMATCH once.
Valid input and tagged input MUST NOT increment that counter.
Observe token-bucket enforcement separately from tuple and identity refusal.
AECP rejection cases must also test the opposite ID matching.
AECP acceptance cases use unrelated opposite IDs.
The response case includes the CONTROLLER_AVAILABLE liveness reply.
Repeat own-MAC checks for each configured AVB interface and record index.
Plant each acceptance-rule defect; require its named hook to fail.
PR #685 (#665 lane FC) implements these filter checks in the mailbox suite, before F2 to F5.

H-DISC follows discovery events through their connection actions.
All matching sinks share one service allowance for the received record.
State commitment does not restart timing before a resulting TX.
Only normative waits contribute `W`; total service remains within the path's bound, 20 ms.
Record the original aging deadline and the received validity separately.
Test received validity 1, 10 and 31, without substituting 10.
An unchanged discovery state still requires observing completed input handling.
These checks follow Milan v1.2 Table 5.54:

| Discovery input and state | Required H-DISC check | Milan v1.2 clause |
|---|---|---|
| AVAILABLE in TK_NOT_DISCOVERED | Reject GM/domain mismatch; otherwise save interface/index, arm received validity, commit discovery and EVT_TK_DISCOVERED's connection action | 5.6.4.5.1 |
| AVAILABLE in TK_DISCOVERED | Ignore interface mismatch; a rising available_index refreshes index/validity. On index <= last, apply EVT_TK_DEPARTED first; GM/domain mismatch stops aging and leaves TK_NOT_DISCOVERED, otherwise apply EVT_TK_DISCOVERED then refresh index/validity | 5.6.4.5.2 |
| DEPARTING in TK_DISCOVERED | Ignore interface mismatch; otherwise stop aging, commit TK_NOT_DISCOVERED and EVT_TK_DEPARTED's connection action | 5.6.4.5.3 |
| Original TMR_NO_ADP expiry in TK_DISCOVERED | Commit TK_NOT_DISCOVERED and EVT_TK_DEPARTED's connection action within the same service allowance, including delayed event publication | 5.6.4.5.4 |
| DEPARTING or stray expiry in TK_NOT_DISCOVERED | DEPARTING is ignored; no aging timer may remain armed. Inject a stale expiry and require no invented departure or connection action | Table 5.54, ignored and impossible cells |

Each hook MUST run at every supported stream/channel/rate shape.
Exercise simultaneous protocol traffic, maximum legal backlog and NVM write-back.
Test saturation, reset, timer wrap, CPU stalls and both bus adapters.

Until the switch-over, test every supported placement combination.
Cover cross-protocol state changes in each.

Plant late-service and reordered-output defects that the named checks reject.
Late service remains a failed bound even if recovery succeeds.
A stopped core must not leave a fabric ADP advertiser running.
Audio and gPTP must retain their deadlines under these loads.

F0 proves mailbox-access counts under stated assumptions, not target milliseconds.
F1 proves model-time flash bounds, not the complete loop's CPU time.
See [F0 service latency](../design/MAILBOX_SPLIT.md#service-latency)
and [F1 service bounds](../../sw/firmware/ctrl_nvm/README.md#the-service-bound).
Their integration must establish the proposed budget before changing defaults.

### 3.5 Resource, reliability, and the rest
| ID | Requirement | Pri | Ver |
|----|-------------|-----|-----|
| NFR-RES-01 | **Mark II:** the routed image at the 32x32 shape (16x16 logical streams, each redundant on both networks, on one TDM8 bus) MUST use fewer than 20,000 LUTs of `xc7a100t` (about 31.5 % of 63,400), and as few as possible. It MUST also fit the device's Block RAM and meet the build's timing gate at every corner ([owner decision on #640](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545523624), 2026-10-31). This ceiling replaces the earlier target of at most 60 % LUT (38,040), which the owner kept on 2026-10-03 for this redesign to meet ([#234 ruling](https://github.com/kebag-logic/milan-fpga/issues/234#issuecomment-5967924270)). **Shipping image until Mark II:** the current all-fabric image (1 core, stereo 48 k) MUST fit `xc7a100t`; as that ruling says, the resource gate (#638) holds it at its recorded figures. It measures 52,008 LUTs (82.03 %) and carries no other LUT bound. Plan and measured basis: [Mark II area plan](../design/MARK_II_AREA_PLAN.md). Verified by analysis of the routed image's utilization and timing reports, re-recorded in the resource gate by the change that reaches the target. | M | A |
| NFR-REL-01 | A stream fault (link flap, GM change, talker loss) MUST auto-recover without a reboot; counters MUST record the event. | M | T |
| NFR-REL-02 | Fabric liveness monitors SHOULD detect a stalled time or media engine. Control liveness SHOULD detect a stalled selected protocol owner, including firmware, and recover or report it without a full-board reboot. Expired control-service bounds MUST NOT be hidden by continued advertising. | S | T |
| NFR-REL-03 | **Mark II save time.** A saved-state change MUST be durable in flash at most 0.5 s after the change, worst case, at the 32x32 shape ([owner decision on #823](https://github.com/kebag-logic/milan-fpga/issues/823#issuecomment-6545924397), 2026-10-31). No flash erase may sit on the save path: a save appends only the changed records to a pre-erased slot, and compaction runs off the save path and loses no saved change, with or without a power cut. The [save-path derivation](../design/MARK_II_STREAM_ENGINES.md#the-05-s-save-path) uses the flash datasheet maxima (359.75 ms worst case) and states its burst assumption, which is an open owner question there; #823 and #665 F1 restate `T-NVM-COMMIT-TIMEOUT` against it. The same bound applies to the firmware writer (#665 F1). Verified by analysis (that derivation) and by test: a host flash model at datasheet maxima, with a save at every page boundary of a compaction (including between the last replay page and the header) and one during the header page, a header that programs intact but fails its read-back followed by a save, and a power cut before, inside and after every page, including before and after the standby's header sector is erased, then bench power cuts at 32x32. | M | A,T |
| NFR-OBS-01 | The system MUST expose gPTP status/publication counters and CSRs (from the fabric gPTP plane until F6, then from the firmware gPTP daemon), AVDECC counters, MAC/RMON counters, and protocol/media liveness through the CSR contract. | S | D |
| NFR-MAINT-01 | The entity model MUST be single-source (JSON) and shared HW/SW/test; divergence MUST be caught in CI. | M | I |
| NFR-PORT-01 | The firmware MUST build for the shipping RV32I bare-metal profile with no OS dependency, and MUST stay buildable for a wider core should the profile grow. | S | A |
| NFR-SEC-01 | Milan v1.2 does not mandate AEM authentication; the entity MUST advertise `AEM_AUTHENTICATION` = not-required and behave safely when unauthenticated. | M | I |

---

## 4. Scalability architecture

### 4.1 One design, three axes
- **Scale streams:** grow `P_SI/P_SO`; shared engines retain one context record
  per stream and generated descriptors advertise the same shape.
- **Scale media:** grow `P_CH` and `P_SR`; capture, packetize, map, and render
  remain fabric paths whose resource and bandwidth costs are measured.
- **Scale ports/entities:** a future `P_PORTS` profile may replicate a complete
  fabric endpoint and physical interface. The current product remains one port
  and one RV32 control hart.

### 4.2 Plane partitioning (the basis for scale-out)
| Plane | Functions | Real-time? | Product owner | Scales to |
|-------|-----------|-----------|---------------|-----------|
| **Control** | ADP, AECP/AEM+MVU, ACMP, MAAP, MSRP/MVRP | normative limits plus T_svc in firmware | one owner per function; current shipping fabric until the firmware qualifies, then Mark II firmware only (NFR-SCOUT-02) | static generated control contexts |
| **Media** | AVTP talker/listener, sample transport, presentation-time, media-clock | hard (µs) | AAF/CRF and physical-audio fabric | channels and stream contexts |
| **Time** | gPTP state machines/servo, PHC discipline, CRF generate/observe | hard (µs) | integrated fabric gPTP owner + PHC today; Mark II: firmware gPTP under #665 F6, with one PHC and one timestamp unit per port in fabric | one coherent time domain per AVB interface |
| **Boot/policy** | image verification, CSR initialization, persistence, diagnostics | not per frame | one bare-metal RV32I hart | fixed at one in release profiles |

### 4.3 One control CPU, fabric capacity

The single core handles selected control protocols through bounded mailbox service.
Media and time processing remain continuous fabric paths.
More streams grow fabric media contexts and static control-state pools.
Firmware capacity is admitted only after worst-case service verification.
No additional harts or software media workers supply stream capacity.

```text
  one-port endpoint:
    RV32: boot, identity, saved state, diagnostics
          selected ADP / ACMP / AECP / MAAP / SRP
               | packet mailboxes and state-apply transactions
    fabric: ingress filter, framing, timestamps, control timers
            selected all-fabric control engines (until the switch-over)
            AAF/CRF, physical audio, gPTP and PHC
               | ordered fabric egress arbitration
            one MAC / physical port
```

### 4.4 Multi-entity scale-out (`P_PORTS`)
Any future additional port is an independent fabric endpoint slice: MAC,
AVB_INTERFACE, distinct `entity_id`, protocol/media/time context, and generated
entity model. The current release does not claim this profile; it is accepted
only after the replicated source, clock, CSR, and wire evidence closes.

### 4.5 Sizing (NFR-SCOUT-07)
For every supported `P_SI/P_SO`, `P_CH`, `P_SR`, and `P_PORTS` shape, publish
the builder estimate, open-synthesis delta, placed utilization, timing, and
wire-rate result. The supported ceiling is the largest shape that fits and
passes those gates; CPU count is not part of the formula.

---

## 5. Steps to comply with Milan v1.2 (procedure)

The ordered path from the baseline endpoint to a Milan-conformant device. Each step
cites the FRs it satisfies and the milestone in
the completed PS-to-fabric migration plan (#259, in git history).

1. **Platform up**  -  bare-metal RV32I firmware on the AX7101 with the HW
   datapath (MAC/PHC/AVTP). *(M-A5)*
2. **gPTP (802.1AS)**  -  enable the integrated fabric owner and verify its
   wire/CSR/publication behavior plus ≤ 1 µs sync. Booted acceptance against
   the Milan-validated reference peer remains #117. *(FR-CLK-01/02, NFR-TIME-01)*
3. **Entity model**  -  select an `endstation_*.yaml` configuration. The
   builder generates `aem_desc.bin`, `aem_desc.json`, and `aem_desc.map`; the
   tracked bare-metal boot verifies and copies the paired image from QSPI to
   `PP_DESC_BASE_P` before enabling the entity. Verify a byte-exact
   `READ_DESCRIPTOR` walk. *(FR-ENUM-01/02)*
4. **ADP**  -  advertise/discover/depart with correct `available_index`. *(FR-DISC-\*)*
5. **AECP/AEM + MVU**  -  enumerate (READ_DESCRIPTOR byte-match), acquire/lock,
   set/get, GET_COUNTERS, GET_MILAN_INFO. *(FR-ENUM/CTRL/MVU)*
6. **Media clock**  -  CLOCK_DOMAIN/CLOCK_SOURCE selection; CRF talker + recovery.
   *(FR-CLK-03/04)*
7. **AVTP streaming**  -  AAF stereo 48 k talker + listener with presentation time.
   *(FR-STR-\*)*
8. **MAAP + SRP/MVRP**  -  allocate multicast, reserve Class A bandwidth, program CBS.
   *(FR-MAAP/SRP, FR-CONN-02)*
9. **ACMP**  -  connect/disconnect + Milan fast-connect/state-restore. *(FR-CONN-\*)*
10. **Fault behavior**  -  stream-interruption and single-port link-loss
    recovery (a non-redundant end station, #394), counters, IDENTIFY.
    *(FR-STR-04, NFR-REL-01, FR-MGT-01)*
11. **Conformance**  -  run the internal Milan conformance plan (bench suite) + `srcs/the-private-test-repo`
    (`avdecc_l2.py`, fabric-gPTP capture/CSR oracles) and the `tsn-gen` AECP PDU
    checks. *(all Ver=T)*
12. **Scale**  -  re-run with every claimed fabric stream/channel/rate shape
    and any future replicated-port profile to prove Sections 3.3/3.4.
    *(NFR-SCUP/SCOUT)*

> Features intentionally **out of scope for now** (documented, not required
> here). The first two are recorded decisions: each is a directed limitation
> with its revisit trigger, not an omission.
>
> - Seamless network **redundancy** (Milan v1.2 Section 8). This is a declared
>   non-redundant end station: one AVB_INTERFACE on one cabled port, and
>   `GET_MILAN_INFO` reports the REDUNDANCY flag as 0 (FR-MVU-03). Milan v1.2
>   Sections 4.2.5 and 8.1 make redundancy optional. Section 8.3.1 requires at
>   least two AVB-capable Ethernet ports, and the build elaborates one MAC on
>   one selected port (`--eth-port e1|e2`). Out of scope for the October release by
>   the [owner decision on #394](https://github.com/kebag-logic/milan-fpga/issues/394#issuecomment-5789765478)
>   (2026-09-23); revisited with the P4/P5 PCB (#416/#417). A future
>   `P_PORTS ≥ 2` profile (NFR-SCOUT-05) is a separate entity per port, not
>   Section 8 redundancy. Mark II adopts Section 8 redundancy at the 32x32
>   shape (NFR-SCOUT-05, #640, 2026-10-31); this release stays non-redundant.
> - IEEE 802.1AS-2011 **delayAsymmetry** (Sections 8.3, 10.2.4.8 and 14.6.9).
>   Not modelled, so its value is zero; the REQ-PTP-06 elaboration constants
>   remain the only timestamp corrections, and the live UART tuner stays
>   donor-bench-only. Excluded for v1.2 by the
>   [owner decision on #511](https://github.com/kebag-logic/milan-fpga/issues/511#issuecomment-5789766257)
>   (2026-09-23); revisit before a second cabled port or a claim of IEEE
>   802.1AS management, whose Table 14-6 requires a read-write
>   `delayAsymmetry` object (the Section 2.6 scope note and the
>   [gPTP plane record](../design/GPTP_PLANE.md#propagation-asymmetry-is-not-modelled)).
> - Sample rates beyond 48/96/192 kHz, and AEM authentication.

---

## 6. Traceability (summary)

| Area | FR/NFR | Milan v1.2 | Entity model | Plan milestone |
|------|--------|-----------|--------------|----------------|
| Discovery | FR-DISC-\*, NFR-SCOUT-01..03 | Sections 5.6.2/5.6.3/5.6.4 | `adp`, ENTITY | Current fabric ledger: Section 2.0; split F0/F3, hooks H-ADP/H-DISC/H-ACMP |
| Enum/Control | FR-ENUM/CTRL, NFR-LAT-02, NFR-SCOUT-01..03 | Sections 5.3/5.4 | full descriptor tree | Current fabric ledger: Section 2.0; split F5, hooks H-AECP/H-NOTIFY/H-COUNTERS |
| MVU | FR-MVU-\* | Sections 5.4.3 and 5.4.4 | `milan_mvu` | M-B3 -- `GET_MILAN_INFO` served; the RECOMMENDED system-unique-id and media-clock-reference commands of FR-MVU-02 answer `NOT_IMPLEMENTED` by the #510 decision, P4 (#416) if the conformance lab requires them (Section 2.0) |
| Connection | FR-CONN-\*, NFR-LAT-02, NFR-SCOUT-01..03 | Section 5.5; Table 5.26 | STREAM_\*, selected state owner | Current fabric ledger: Section 2.0; split F1/F3, H-ACMP; cold restore remains unproven |
| MAAP/SRP | FR-MAAP/SRP, NFR-SCOUT-01..03 | Sections 4.3.1/4.2.7; Table 4.3 | STREAM_\*, admission | Current fabric ledger: Section 2.0; split F2/F4, H-MAAP/H-SRP |
| Mailbox ingress filter | NFR-SCOUT-02/08 | 5.4.5.3; IEEE 1722.1-2021 8.2.1/Table B.1; IEEE 1722-2016 B.2.1; IEEE 802.1Q-2018 Table 10-1 | [mailbox YAML](../../sw/mailbox/mailbox.yaml), per-interface MAC and entity identity | PR #685 (#665 lane FC), before F2 to F5; H-ADP/H-ACMP/H-AECP/H-MAAP/H-SRP |
| Time/clock | FR-CLK-\* | Section 5.7 | CLOCK_DOMAIN/SOURCE, CRF | M-A5, M-B4 |
| Streaming | FR-STR-\*, NFR-LAT-03 | Sections 4.3.4 and 6 | STREAM_INPUT/OUTPUT | (D5); Mark II: [stream engines](../design/MARK_II_STREAM_ENGINES.md) |
| Saved state | NFR-REL-03 | Sections 5.3.5.1, 5.3.7.1, 5.3.7.6, 5.3.8.1, 5.3.8.2, 5.3.8.3, 5.3.8.7, 5.3.9.1, 5.3.10.1, 5.3.11.1, 5.3.13 and 5.5.2.4 | saved-state image | Mark II: #823 format, #665 F1 writer; [save path](../design/MARK_II_STREAM_ENGINES.md#the-05-s-save-path) |
| QoS | FR-QOS-\* | 802.1Q/Qav |  -  (HW) | M-A5 |
| Scale-up | NFR-SCUP-\* |  -  | small ↔ full JSON | Section A/Section B params |
| Scale-out | NFR-SCOUT-\*, NFR-SCUP-02/04, NFR-REL-02 | Sections 3.4.1/3.4.2 list timing clauses | fabric media / static selected-owner control contexts | Section 4; every shape, placement and hook |
| Redundancy | FR-MVU-03, NFR-SCOUT-05 | Sections 4.2.5 and 8 | one AVB_INTERFACE | out of scope for the current release by the #394 decision; Mark II adopts it at 32x32 (#640, 2026-10-31); Section 5 out-of-scope list |
| gPTP asymmetry | FR-CLK-01, REQ-PTP-06 | Section 4.2.6 (IEEE 802.1AS-2011 8.3, 10.2.4.8) | no `gptp` asymmetry key | not modelled, zero, by the #511 decision; [gPTP plane record](../design/GPTP_PLANE.md#propagation-asymmetry-is-not-modelled) |

## 7. Verification approach
- **Split control:** Sections 3.4.1/3.4.2 bind every moved path.
  Host-model, target-time and bench proofs are separate obligations.
  The [unit-test contract](../ARCHITECTURE_HW_SW_SPLIT.md#6-verification-boundary) governs F2 to F5.
- **HW leaf blocks:** Verilator self-checking harnesses (CBS, classifier, PTP,
  CSR, the AAF/CRF chain). **The 13 suites that covered the deleted control
  plane — aecp, acmp, adp, lwsrp and their siblings — are deleted with it**;
  the processor's own verification lives in the pinned submodule, and the
  datapath-level coverage is `tb/verilator/milan_dp`.
- **Integration/interop:** Hive + `srcs/the-private-test-repo/controller/avdecc_l2.py`
  (ADP and ACMP; on AECP, GET_COUNTERS serves the declared counter banks and
  the tracked flow loads the descriptor image before entity enable), and fabric
  gPTP wire/CSR/publication checks.
- **PDU byte-exactness:** the AECP PDU model campaigns have a responder again.
  `aecp_read_descriptor` is a real byte-exact test **once an image is in DRAM**;
  the rest measure the echo's header discipline, which is the conformance floor
  and not command coverage. The AAF campaign survives unchanged.
- **Conformance:** the internal Milan conformance plan (bench suite). Expect
  the AECP/AEM clause rows to fail, and record them as failing -- Section 2.0 is the
  reason, not an excuse to re-grade them. **A conformant refusal is not a pass**:
  a row asking what a command DOES is not answered by the fact that it replies.
- **Scale:** repeat the suite at every claimed fabric stream/channel/rate shape
  and at any future replicated-port profile.
