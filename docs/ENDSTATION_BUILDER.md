# Software-defined End-Station builder — spec basis (roadmap item 4)

This page describes the builder at both control placements.
Section 6 describes the descriptor-only host profile, which builds no gateware (#983).
The AX7101 configs ship the split since the flip (#665); the all-fabric build stays built and gated.

The [split contract](ARCHITECTURE_HW_SW_SPLIT.md) defines the transition and end state.
Split static control contexts use the same generated entity shape.

**Purpose.** One declarative config (`configs/endstation_*.yaml`, schema
`kebag-logic/milan-endstation-config`) drives gateware elaboration, the AEM
entity model, lwSRP tables and the protocol-processor memory reservation
consistently. The current compliance boundary is recorded in
[`testing/MILAN_V12_AUDIT_2026-08-16.md`](testing/MILAN_V12_AUDIT_2026-08-16.md).

This document is the specification-referenced design record for that
builder: the settled design decisions with their clause basis, and the
config-schema → AEM-descriptor mapping.

> **WHAT THE ENTITY MODEL STILL DRIVES, AND WHAT IT NO LONGER REACHES
> (2026-08-13).** The builder is unchanged and still the single source of
> truth for the *shape*: `soc_params.json` still sizes the gateware,
> `adp_shape_defaults.svh` still carries the advertised stream counts and
> capability words, and the protocol processor's ACMP arrays
> (`ACMP_SINKS_C` / `ACMP_SRC_C`) are sized from exactly that header.
>
> What changed is the other end of the chain. This repository's AECP/AEM
> engine was deleted in favour of the pinned `protocol-processor` submodule,
> whose AECP uCPU serves the command inventory recorded by the current audit.
> The builder now supplies the descriptor store used by `READ_DESCRIPTOR`:
>
> * the processor serves descriptors out of a **flat image in DRAM** at a
>   compile-time base with no base register;
> * this builder generates `aem_desc.bin`, `aem_desc.json`, and `aem_desc.map`
>   from the selected configuration. When the deployed board shape is written,
>   it packages the paired image and manifest beside the bitstream;
> * bare-metal firmware verifies the generated length and CRC and copies the raw QSPI image to
>   `PP_DESC_BASE_P` before the entity is enabled. A custom integration that
>   omits this step fails closed with `BAD_ARGUMENTS`;
> * the `aecp_aem_rom.svh` the builder **still writes** under
>   `sw/builder/out/<cfg>/` is the ROM of the **deleted** in-fabric
>   `KL_aecp_aem_store`. It has no RTL path (it is written nowhere an
>   `+incdir` can reach) and it is **not** the image the processor reads. Treat
>   it as an orphan, a readable artifact of the model rather than a deliverable.
>
> Say it plainly: the entity model is still the source of truth for what this
> device *is*, and the tracked build and boot flow connects that model to the
> processor's descriptor store. The old golden header (`aem_golden.h`) went
> with the deleted fabric `aecp` suite; the current image and wire checks replace
> that supply-chain evidence.
>
> The lwSRP emitters split. The engine table that used to land under the
> srp gen directory (lwsrp_table.svh) went with the applicant RTL — SRP is
> the processor's now.
> The CSR-facing subset [`hdl/common/csr/gen/lwsrp_csr_defaults.svh`](../hdl/common/csr/gen/lwsrp_csr_defaults.svh)
> **survives and is still `` `include ``-d by `milan_csr.sv`**, because the
> `0x680` reset words are an ABI and the register map keeps every register it
> ever had. Rows and gates below are marked where they are affected.

Every clause reference below was verified against the local standards PDFs
(`$STANDARDS_DIR`) using a 2026-07-22 pdftotext extraction. Cited documents: IEEE
1722.1-2021 ("1722.1"), IEEE 1722-2016 ("1722"), Milan Specification v1.2
Consolidated ("Milan"), IEEE 802.1Q-2022 ("Q").

The implementation lane ([`sw/builder/endstation_builder.py`](../sw/builder/endstation_builder.py), the three
emitters, the `test_builder.py` identity gate against today's ROM) runs in
parallel; this document is the contract it converges on. Its rows are reflected
in the generated [`traceability/MODULE_MATRIX.md`](traceability/MODULE_MATRIX.md)
and in executable verification where the behavior is implemented.

The [processor descriptor contract](reference/PP_DESCRIPTOR_OWNERSHIP.md)
allocates L1-L10 and ADP validation responsibilities under #509.
It distinguishes construction, tested refusals and remaining enforcement gaps.
The parent owns shipping semantics; the processor owns generic packing.
The processor contract update remains a separate reviewed delivery.

## Contents

- **[1. Artifacts and flow](#1-artifacts-and-flow)** -- What one config emits and, more usefully, who reads each file and where a stale one is caught. The descriptor ROM remains an orphan of the deleted fabric store; the flat image, manifest, and map are the processor deliverables. The section ends with the five tracked shapes side by side, where the 8x8 role-pool policy emits 72 clusters.
- **[2. Settled design decisions](#2-settled-design-decisions)** -- Ten recorded decisions with their clause basis, opening with the index that says which you can rely on today. D3 keeps talker `channels` and `clusters` separate, D8 records the role-tagged cluster pools, D10 names every cluster without moving `entity_model_id`, and D6 records the processor DRAM image contract and its implemented supply chain.
- **[3. Config schema → AEM descriptor mapping](#3-config-schema--aem-descriptor-mapping)** -- The field-by-field contract: 75 rows numbered 0 to 45 (letter suffixes where a key sits beside its neighbour) covering the 116 keys `load_config` reads on the five FPGA configs (some rows carry a `{...}` group; rows 16c, 24, 25 and 26 are derived facts and rows 33a to 33c generator-owned ones, with no key), held in step with the loaders by `test_builder.py` gate 32. Each row names the key, the descriptor, argv, constant or register it generates, the clause that governs it, and which consumer reads it. Rows 14 (AEM half), 25 (above one AAF stream per direction) and 27 (the provisioning half) carry *planned* marks; the config validates rather than erroring, and the trailer says where the build plan's own marks live (items 5 and 8, as it names them) and that it carries none for row 14's descriptors.
- **[4. What the 8x8 shape adds (endstation_ax7101_8x8.yaml)](#4-what-the-8x8-shape-adds-endstation_ax7101_8x8yaml)** -- Descriptor growth from 1×1 to 8×8 with the clause driving each count, and the new obligation the shape triggers: two or more AAF inputs make a CRF Media Clock Output mandatory, now enforced as a validation error. Also the honest split -- the model half is done, the provisioning half rides with item 5, and the area cost at 100 MHz is a measurement this page declines to claim.
- **[5. Relation to the bench suite and the traceability matrix](#5-relation-to-the-bench-suite-and-the-traceability-matrix)** -- Why the builder adds no normative behaviour of its own, and the two gates that hold it honest: today's config must reproduce the shipped ROM and `sweep.sh` argv byte-for-byte, and an unchanged model must keep an unchanged `entity_model_id`.
- **[6. The descriptor-only host profile](#6-the-descriptor-only-host-profile)** -- `board.target: host` (#983): a board that runs the split control firmware on the mailbox model, its gPTP owner its own PHC. It feeds the same descriptor generators through the same checks, and `build()` refuses it. The section lists the keys that differ, the station MAC substitution a board owns, and the host-only `(1, 1, 2)` shape, stated outside THE SHAPES.

## 1. Artifacts and flow

```
configs/endstation_<shape>.yaml          (single source of truth)
        │  endstation_builder.py
        ├── soc_params.json   → sw/litex/milan_soc.py design argv; read by
        │                       sw/litex/build.sh's named recipes, which
        │                       regenerate it per launch (#402). Flow flags
        │                       (--build, threads, directives) stay in
        │                       sw/litex/sweep.sh and build.sh
        ├── aem_overlay.json  → avdecc/gen_aem_store.py migration contract
        │                       (descriptor counts, formats, cluster/map
        │                        layout, entity identity)
        ├── lwsrp_table.json  → the SRP (802.1Q MSRP/MVRP) reservation table:
        │   lwsrp_table.svh     SR class, MRP timers, class-A bandwidth math,
        │                       the 0x680 CSR reset words, the engine's
        │                       elaboration parameters, one record per stream.
        │                       NOTE 2026-08-13: the ENGINE half of this
        │                       (hdl/ieee8021q/srp/gen/lwsrp_table.svh) went
        │                       with the deleted applicant; the CSR half
        │                       below is what still lands in the tree
        ├── platform_shape.json → protocol-processor DRAM reservation consumed
        │                        by milan_soc.py (base + fixed extent only)
        └── build_plan.md     → human review; shapes beyond current RTL
                                VALIDATE and are marked "planned" (a model
                                past the saved-state NAME block is refused
                                instead, #652)

plus, repo-level and single-sourced so nothing can drift:
    configs/generated/sweep_opts_<board>.sh    OPTS / L2, sourced by
                                               sw/litex/sweep.sh (its inline
                                               tables are the loud FALLBACK only)
    (deleted 2026-08-13)                       the DEPLOYED shape's lwSRP
                                               engine table went with the
                                               applicant RTL
    hdl/common/csr/gen/lwsrp_csr_defaults.svh  the CSR-facing SUBSET of it (the
                                               0x680 reset words + the
                                               PriorityAndRank byte) - SURVIVES
    configs/generated/<config>/gen/            this config's ADP shape include
      adp_shape_defaults.svh                   (select a shape by include path)

and, ONLY on an explicit `--write-rtl`, the ENTITY DEFINITION the gateware
compiles in:
    hdl/common/gen/adp_shape_defaults.svh  the advertised stream counts +
                                               capabilities (RO 0x618/0x61C)
                                               AND the ACMP context sizing
    (no RTL path since 2026-08-13)             the AEM descriptor ROM svh. Still
                                               emitted to out/<cfg>/, but its
                                               consumer (KL_aecp_aem_store) is
                                               deleted: an ORPHAN, and NOT the
                                               DRAM image the processor serves
                                               READ_DESCRIPTOR from
```

**`milan_csr.sv` and `milan_datapath.sv` both `` `include ``
`adp_shape_defaults.svh``**, so the number a controller is told and the number
of ACMP contexts that can answer it come from one config in one pass — the
processor's `ACMP_SINKS_C` / `ACMP_SRC_C` are sized from that same header.
The third member of that sentence has moved out of the gateware entirely:
**the descriptor set a controller enumerates is no longer compiled in at all.**
The processor's AECP uCPU answers `READ_DESCRIPTOR` from an image in DRAM.
`--write-fragment` and `--write-rtl` select the generated configuration artifacts.
The builder writes each file of the tree beside the old one and then gives it the old one's name. So a reader that runs beside the builder meets the whole old text or the whole new one (#1265).
The SoC's `build_desc_image()` packs and checks the deployed image.
The SoC writes it beside the bitstream.
Bare-metal boot verifies and copies it before entity enable.
An ordinary builder run leaves the deployment set unchanged.
`--write-rtl` is explicit rather than automatic because `build()` runs on
throwaway config variants during testing and a shape nobody chose must never
end up in the tree; `sw/litex/build.sh` and `sweep.sh` REFUSE to launch unless
the tracked definition is the config being built
(`scripts/check_entity_shape.py --built-config`). Before 2026-07-27 nothing
checked, the tracked ROM was the 1x1 shape, and every build compiled it in -
including the 8x8 ([historical ADP shape finding](history/v1/findings/ADP_SHAPE_STATIC_0727.md)). The generator's own
header (`sw/builder/endstation_builder.py`) is authoritative for this list.

The tree above says *what is emitted*; it cannot say **who reads each file
and where a stale one gets caught** — which is the question you actually
have after editing a config:

```mermaid
flowchart LR
    CFG["configs/endstation_SHAPE.yaml<br/>the single source of truth"]
    BLD["sw/builder/endstation_builder.py"]
    CFG --> BLD

    subgraph GW["Gateware shape"]
        SOC["soc_params.json"]
        SWP["configs/generated/<br/>sweep_opts_arty.sh - per BOARD"]
    end
    subgraph MODEL["Entity model"]
        OVL["aem_overlay.json"]
        IMG["aem_desc.bin + aem_desc.json<br/>aem_desc.map"]
    end
    subgraph RSV["Reservation"]
        LTJ["lwsrp_table.json<br/>lwsrp_table.svh"]
        LCD["lwsrp_csr_defaults.svh"]
    end
    subgraph PMEM["Protocol-processor memory"]
        PSH["platform_shape.json"]
    end
    PLAN["build_plan.md<br/>human review + resource estimate"]

    BLD --> SOC
    BLD --> SWP
    BLD --> OVL
    BLD --> IMG
    BLD --> LTJ
    BLD --> LCD
    BLD --> PSH
    BLD --> PLAN

    SOC -->|"design argv"| MSOC["sw/litex/milan_soc.py"]
    SWP -->|"sourced, OPTS / L2"| SWEEP["sw/litex/sweep.sh"]
    OVL -->|"--overlay"| GEN["avdecc/gen_aem_store.py"]
    GEN --> ROM["AEM descriptor ROM svh<br/>ORPHAN since 2026-08-13 -<br/>its store is deleted; NOT the<br/>DRAM image READ_DESCRIPTOR reads"]
    IMG --> LOAD["deployment pair + bare-metal boot<br/>verify and copy before enable"]
    LTJ --> SRPRTL["lwSRP engine table<br/>DELETED 2026-08-13 with<br/>the applicant RTL"]
    LCD --> CSRINC["hdl/common/csr/gen/<br/>lwsrp_csr_defaults.svh - TRACKED,<br/>INCLUDE-d by milan_csr.sv"]
    PSH -->|"descriptor + response bases"| MSOC
    MSOC --> BIT["bitstream"]
    SWEEP --> BIT
    CSRINC --> BIT
```

Two things in that graph are still **tracked in the repo** and compiled in:
`lwsrp_csr_defaults.svh` and `adp_shape_defaults.svh`, plus the per-board
sweep fragment. Those are the files that can go stale inside a commit, and
each has a byte-identity gate below. The two struck rows were tracked until
2026-08-13 and are now unbuilt outputs — the builder still *emits* the
overlay and the table JSON, because the model is still the source of truth
for the shape and for whatever serves it next; nothing in this gateware
consumes them. Everything else is regenerated into
`sw/builder/out/<config-stem>/` and is not tracked at all.

| Artefact | What it carries | Read by | Gate in [`sw/builder/test_builder.py`](../sw/builder/test_builder.py) |
|---|---|---|---|
| `soc_params.json` | the `milan_soc.py` **design** argv this config implies (no flow flags), and `_source_config`, the config that wrote it | [`sw/litex/milan_soc.py`](../sw/litex/milan_soc.py); [`sw/litex/build.sh`](../sw/litex/build.sh), which regenerates and reads it on every launch and refuses one that is missing, unreadable or another config's (#402) | 2 - argv equals `sweep.sh`'s design flags for arty *and* ax7101; [`scripts/check_sweep_shape.py`](../scripts/check_sweep_shape.py) - the artefact each `build.sh` recipe read is that config's current emission |
| `aem_overlay.json` | descriptor counts, stream formats, per-stream STREAM_PORT / cluster / map layout, entity identity | `avdecc/gen_aem_store.py --overlay`; `milan_soc.build_desc_image()` consumes it for deployment; `_entity_model_image()` consumes it for tests and audits | 3 (counts equal the hardcoded model), 6 (port-layout invariants), 10 (the former tracked-ROM identity gate), 15–17 (CRF output, dynamic maps), plus image identity and directory-shape gates |
| `aem_desc.bin` + `aem_desc.json` + `aem_desc.map` | flat processor image, paired manifest with derived base and identity, and readable directory report | the SoC generates these beside the bitstream; bare-metal firmware verifies and copies the raw QSPI image before entity enable | image identity, image/manifest pairing, directory shape, and builder artifact gates; root wire `READ_DESCRIPTOR` coverage grades the served result |
| `lwsrp_table.json` + `lwsrp_table.svh` | SR class, fixed timer assertions, build-time bandwidth budget and legacy table rows | **the lwSRP RTL tree is DELETED (2026-08-13)** -- the engine `.svh` no longer lands anywhere; the JSON is still emitted as a reference/budget artifact; it does not provision processor timers or TSpec | 18a–18d covered emitted word ⇄ RTL symbol ⇄ reset block ⇄ readback table ⇄ register-map Reset column. The RTL-symbol leg has no target any more; the CSR legs still bite through `lwsrp_csr_defaults.svh` |
| `lwsrp_csr_defaults.svh` | the CSR-facing **subset**: the `0x680` reset words + the PriorityAndRank byte | `` `include ``-d by [`hdl/common/csr/milan_csr.sv`](../hdl/common/csr/milan_csr.sv) | 20a — the loop is closed: no `0x680` literal survives in the RTL, and every flow compiling `milan_csr.sv` carries the include dir |
| `adp_shape_defaults.svh` | the **advertised shape**: `talker_stream_sources` / `listener_stream_sinks` (1722.1-2021 6.2.1.9/6.2.1.11), both capability words, and `TALKER_WIRE_CHANS_C` — the **emitted** channel width (roadmap item 00) | `` `include ``-d by **both** [`hdl/common/csr/milan_csr.sv`](../hdl/common/csr/milan_csr.sv) (the RO `0x618`/`0x61C` words) and [`hdl/milan/milan_datapath.sv`](../hdl/milan/milan_datapath.sv) (the ACMP source/sink context array sizing) | [`scripts/check_entity_shape.py`](../scripts/check_entity_shape.py) — config → svh → AEM descriptor counts, for every config, plus 7 mutation cases and a pre-build `--built-config` mode wired into `build.sh`/`sweep.sh`; [`scripts/check_wire_accountability.py`](../scripts/check_wire_accountability.py) — the advertised width against the **fabric that has to produce it** (expected red until roadmap item 5) |
| `adp_shape_defaults.svh` | the **advertised shape**: `talker_stream_sources` / `listener_stream_sinks` (1722.1-2021 6.2.1.9/6.2.1.11) and both capability words | `` `include ``-d by **both** [`hdl/common/csr/milan_csr.sv`](../hdl/common/csr/milan_csr.sv) (the RO `0x618`/`0x61C` words) and [`hdl/milan/milan_datapath.sv`](../hdl/milan/milan_datapath.sv) (the ACMP source/sink context array sizing) | [`scripts/check_entity_shape.py`](../scripts/check_entity_shape.py) — config → svh → AEM descriptor counts, for every config, plus 10 mutation cases and a pre-build `--built-config` mode wired into `build.sh`/`sweep.sh` |
| AEM descriptor ROM (`aecp_aem_rom.svh`) | the legacy AEM descriptor set generated from this config's `aem_overlay.json` | **ORPHANED 2026-08-13**: still written to `sw/builder/out/<cfg>/`, deliberately never into `hdl/` or any `gen/` include path because its consumer, `KL_aecp_aem_store`, is deleted. The processor instead serves the flat DRAM image generated from the same overlay during deployment ownership transfer | gate 10 (byte identity against the tracked ROM) has no tracked artefact to compare against. `check_entity_shape.py` still holds the config-to-shape leg that the processor's ACMP arrays depend on |
| AEM golden header (`aem_golden.h`) | the same ROM image as C, the oracle the deleted `aecp` suite compared against | **DELETED 2026-08-13** with the fabric `aecp` suite. The builder-generated flat image, manifest, map, image-shape gates, and root `READ_DESCRIPTOR` wire coverage replace the old supply-chain evidence | gate 24d compared the old golden and ROM. Current gates instead pair the processor image with its manifest and verify the served descriptor path |
| `platform_shape.json` | protocol-processor DRAM base and fixed extent, plus provenance metadata; no duplicate SoC inventory | [`sw/litex/milan_soc.py`](../sw/litex/milan_soc.py), which derives `PP_DESC_BASE_P` / `PP_RESP_BASE_P` | 19a–c (minimal schema, exact values for every config, retired keys refused); 27 (config → artifact → elaboration binding) |
| `build_plan.md` | human review, capability marks, the LUT/FF/BRAM36/DSP estimate and its OK / TIGHT / OVER verdict | a human | 4 (planned marks), 11 (estimate within ±15 % of the real place report), 12 (deterministic), 13 (verdict thresholds and UPPER BOUND labelling) |
| `configs/generated/sweep_opts_<board>.sh` | `OPTS` / `L2` for the board | sourced by [`sw/litex/sweep.sh`](../sw/litex/sweep.sh), whose inline tables are the loud fallback | 9 — byte-for-byte against `sweep.sh`, per board, and `sh -n` on all three files |

Five tracked shapes exist. Descriptor counts below are read out of the
**emitted** `aem_overlay.json`, not predicted. They are what
`gen_aem_store.py` is handed:

| | `arty_current` | `arty_4x4` | `arty_8ch` | `ax7101_1x1_tdm8` | `ax7101_8x8` |
|---|---|---|---|---|---|
| Board, audio interface | arty, `i2s_philips` | arty, `tdm8` | arty, `tdm8` | ax7101, `tdm8` | ax7101, `tdm32` |
| AAF listeners × talkers | 1 × 1 | 4 × 4 | 4 × 4 | 1 × 1 | 8 × 8 |
| Listener / talker channels | 8 / 2 | 4 / 4 | 8 / 8 | 8 / 8 | 8 / 8 |
| Talker `clusters` (D3) | 8 | 4 | 8 | *(unused under `role-pools`)* | *(unused under `role-pools`)* |
| `audio_interface.physical_channels` | default (2/2) | **8 / 2** | **8 / 2** | **8 / 8** | **0 / 1** |
| `cluster_mapping.policy` | `cluster-per-stream-channel` | `cap-at-interface` | `cap-at-interface` | `role-pools` (D8) | `role-pools` (D8) |
| `clocking.crf_output` | absent (legal at 1 listener) | enabled | enabled | enabled | enabled |
| STREAM_INPUT / STREAM_OUTPUT | 2 / 1 | 5 / 5 | 5 / 5 | 2 / 2 | 9 / 9 |
| STREAM_PORT_INPUT / _OUTPUT | 1 / 1 | 4 / 4 | 4 / 4 | 1 / 1 | 8 / 8 |
| AUDIO_CLUSTER | 16 | 32 | 64 | 25 | **80** |
| AUDIO_MAP | 1 | 4 | 4 | 0 | 0 |
| CLOCK_SOURCE | 3 | 6 | 6 | 3 | 10 |

The cluster row is where the policy bites and where a guess would have been
wrong. `cap-at-interface` takes `min(stream.clusters, interface channels per
direction)`. The TDM8 interface has eight channels per direction, so each 4ch
stream keeps all four clusters and `arty_4x4` emits 32.

The 8×8 row moved on 2026-07-28: it now selects **`role-pools`** (D8), so its
ports carry role-tagged pools instead of a copy of a stream field. Since #584
each of its 8 input ports owns **one** cluster: port 0's is the first channel
of the TDM render lane (`physical_channels.render: 1`, bound to the first input
port by `cluster_mapping.render_ports: first`), and ports 1-7 each own one
`unrouted` cluster. With the 8 output ports × (1 `pilot` + 8 `loopback`) that is
8 + 64 = **80**. Its capture pool is still **empty** (see D8 status).

## 2. Settled design decisions

The decisions below include planned and partially integrated work. Read this
index first; it states which behavior can be relied on today.

| # | Decision, in one line | Rests on | Status |
|---|---|---|---|
| **D1** | one STREAM_PORT per AAF stream, each owning a contiguous, nonempty cluster block; a static output port owns one AUDIO_MAP, an input port none; CRF gets no port | 1722.1 7.2.13, 7.2.19; Milan 5.3.3.8, 5.3.3.9, 5.4.2.27/28 | **implemented**: emitted and layout-gated (gate 6); a zero-cluster port is refused by name (#584) |
| **D2** | cluster policy is config-selectable; a stream channel maps to a mono MBLA AUDIO_CLUSTER | 1722.1 7.2.16/7.2.16.1; Milan 6.4, 5.3.10.1, 5.4.2.27 | **implemented** — both policies gated (gate 7) |
| **D3** | talker `clusters` is its own config field, never derived from `channels` | 1722.1 7.2.6, 7.4.10.2; Milan 5.3.7.1, 5.3.9.1, 6.3 | **implemented** — the shapes table above shows 8 vs 2 |
| **D4** | `entity_model_id` = deterministic hash of the model-shaping fields only, or a pin for flashed silicon | 1722.1 6.2.2.8 (incl. its exclusion list) | **implemented** — determinism, shape-sensitivity and the pin are gated (gate 8) |
| **D5** | the config is the single source of truth; flow flags stay in the launchers (`sweep.sh` and, since #402, `build.sh`); `audio_interface.kind` selects the ser/des family | engineering + 1722.1 7.2.7/7.2.14/7.2.3 | **implemented** for `i2s_philips` and `tdmN`; `aes3`/`spdif` ser/des exists, its SoC plumbing is *planned*; the JACK / EXTERNAL_PORT model is *planned* |
| **D6** | AEM store uses a DRAM descriptor tree loaded from a builder-emitted, verified image pair | engineering (area: ~80 RAMB36 vs ~36 free) | **implemented in the tracked flow**: the processor fetches the whole model from DRAM at a compile-time base; the builder emits the image, manifest, and map; bare-metal firmware verifies and copies the raw QSPI image before entity enable. See D6 below |
| **D7** | dynamic-map store keyed by the **target** stream channel, not the source cluster | Milan 5.4.2.27/28 (one source per stream channel) | **implemented**: generated input geometry and output ownership sideband feed atomic ADD/REMOVE transactions and live projections |
| **D8** | role-named 8×8 port model: per-platform cluster pools, a Pilot cluster, a stream-loopback lane, and one cluster on every input port | 1722.1 7.2.19 (port-relative offsets); Milan 5.3.3.8 | **model implemented** (2026-07-28): `role-pools` policy emits per-platform pools, gates 24a/24b + `sim_pools`; every input port owns a cluster since #584; whether a build has the loopback **fabric lane** is its `fabric.loopback_lane` |
| **D10** | every AUDIO_CLUSTER is named for its ROLE, not `"Input"`/`"Output"` | 1722.1 7.2.16; 6.2.2.8 (object_name excluded from model structure) | **implemented** (2026-07-28) — gates 24c/24d; `entity_model_id` provably unmoved |

> **D2 has moved on since it was written.** Since schema 1.1 (1.2 today) the
> field is `cluster_mapping.policy` (a `rule` key is an explicit error), and
> `cap-at-interface` — described below as the rejected alternative — is a
> supported policy that both NxN example shapes select. The row above states
> the schema; the section below states the reasoning that made
> `cluster-per-stream-channel` the default. Read them in that order.

### D1 — one STREAM_PORT per AAF stream

**Decision.** The builder's NxN model gives every AAF stream its own
STREAM_PORT_INPUT (listeners) / STREAM_PORT_OUTPUT (talkers), each owning a
contiguous, **nonempty** group of clusters (Milan v1.2 5.3.3.8; #584). A
STREAM_PORT_INPUT owns **no** AUDIO_MAP: Milan v1.2 5.3.3.9 forbids one, so
every listener is `map_mode: dynamic` and the builder refuses a static
listener map. A STREAM_PORT_OUTPUT owns exactly one AUDIO_MAP when it is
static and none when it is dynamic. The CRF STREAM_INPUT carries no audio
channels and gets no port. The 1(+CRF)x1 shape degenerates to one port per
direction.

**The cluster minimum is refused by name.** A resolved layout in which any
STREAM_PORT_INPUT or STREAM_PORT_OUTPUT owns no cluster is a `ConfigError`
naming `STREAM_PORT_CLUSTER_MINIMUM`, the port and Milan v1.2 5.3.3.8,
whatever policy produced it (`validate_cluster_minimum`; gate 6 and
`test_declarations.py`'s `test_stream_port_cluster_minimum`, with the
guard's removal planted).

**Clause basis.**
- 1722.1 7.2.13 (Table 7-23): each STREAM_PORT_INPUT/OUTPUT descriptor
  carries its own `number_of_clusters`/`base_cluster` and
  `number_of_maps`/`base_map` — the cluster/map ownership boundary in AEM
  *is* the port.
- 1722.1 7.2.19: an AUDIO_MAP "contained in" a port maps channels of
  STREAM_INPUTs/OUTPUTs to channels of the AUDIO_CLUSTERs "contained in the
  same" port, and `mapping_cluster_offset` is "the offset from the
  base_cluster of the STREAM_PORT_INPUT or STREAM_PORT_OUTPUT" — map
  contents are port-relative by construction.
- Milan 5.4.2.27/5.4.2.28: the static-vs-dynamic mapping regime is decided
  **per port** ("For each Stream Port Input and for each Stream Port Output
  that has no Audio Map, the PAAD-AE shall implement the
  ADD_AUDIO_MAPPINGS command…"; ports *with* Audio Maps answer
  NOT_SUPPORTED). 1722.1 7.2.13 encodes the same split: dynamic-mapping
  entities set `number_of_maps = 0` and serve GET_AUDIO_MAP (7.4.44).

**Why.** Port-relative map offsets mean each stream's map is the identity
map over its own cluster group regardless of global cluster numbering —
adding or removing a stream never rewrites another stream's map
contents, only base indices.

The 7.2.19 uniqueness rules (input: at most one entry per cluster channel;
output: at most one entry per stream channel across the entire
Configuration) hold trivially for per-port identity maps.

And because Milan's static/dynamic split is per-port, one-port-per-stream
is what later lets roadmap item 8 (dynamic maps, Milan Section 5.4.2.27) flip individual
streams to `number_of_maps = 0` without touching the rest of the model.

### D2 — cluster policy: mono cluster per stream channel (cap-at-interface rejected)

**Decision.** Schema 1.0 defines a single `cluster_mapping.rule`:
`mono-cluster-per-stream-channel` — every stream channel gets one mono
MBLA AUDIO_CLUSTER (1722.1 7.2.16/7.2.16.1), so a stream's cluster count
defaults to its channel count. The rejected alternative ("cap at
interface") would have sized the cluster space to the physical audio
interface width instead.

**Clause basis.**
- 1722.1 7.2.16: an audio cluster "describes groups of audio channels in a
  stream" with a per-cluster `channel_count` and a single `format` for all
  its channels (7.2.16.1: MBLA = Multi-bit Linear Audio) — mono clusters
  are legal and give per-channel granularity.
- Milan 6.4, third paragraph (+ its note): a Stream Input that advertises
  one 48 kHz Base format shall advertise **all** the other 48 kHz Base
  formats — i.e. every channel count in Milan 6.2's N ∈ {1, 2, 4, 6, 8},
  whatever the stream's own width. The model must be able to represent
  maps for the largest advertised format, not for the physical interface.
  Derived, not enumerated: see "Base format completeness" below.
- Milan 5.3.10.1: a mapped cluster channel must reference a Stream Input
  channel "lower than the number of channels in the current format" — with
  one mono cluster per stream channel the representable map space exactly
  tiles the format family.
- Milan 5.4.2.27: a (dynamic) mapping referencing a stream channel that
  does not exist in the currently set format is invalid — cluster capacity
  and format family have to agree, and they only agree for every member of
  the ut family (1722 I.2.4) if clusters cover the maximum channel count.

**Why.** Cap-at-interface makes the AEM model a function of the hardware
SKU: an 8ch-capable Stream Input behind Arty's 2ch I2S could not represent
mappings for channels 2..7, violating the Milan 6.4 all-channel-counts
posture the moment a controller selects a wider family member.

With cluster-per-stream-channel the model is constant across interface
families and the *physical* truth lives in the binding rule instead
(project wire-truth 1-to-1 rule, `c705091`): physical interface channels
bind in order to the first clusters per direction; extra stream channels
are virtual; missing physical channels render 0. Under `role-pools` the same
in-order binding of the render channels is the config's
`cluster_mapping.render_ports: first` (#584, D8 below); D8's default,
`every`, gives each input port its own copy of them.

Mono clusters also match the reference layout the ROM was byte-derived from.

### D3 — talker cluster count as config

**Decision.** `streams.talkers[].clusters` is an explicit config field,
independent of `streams.talkers[].channels` (today's shape: 8 output
clusters, 2-channel talker framer — the shipped ROM's reference layout).

**Clause basis.**
- 1722.1 7.2.6 + 7.4.10.2: GET_STREAM_FORMAT returns "the current stream
  format… equivalent to the current_format field in the addressed…
  descriptor" — the *declared current format* is the contract a controller
  reads, and it must equal what the framer actually transmits
  (channels_per_frame, 1722 7.3.3: "the number of audio channels
  represented in the audio sample frame").
- Milan 5.3.7.1: a Stream Output shall always be using a format from its
  advertised formats list (one ut entry may describe the whole family).
- Milan 5.3.9.1: "each channel of each Stream Output **(in the current
  format)** is either not mapped or mapped to a channel of an Audio
  Cluster" — the map/cluster space may be larger than the current format's
  channel count; only currently-formatted channels participate.
- Milan 6.3: a talker "may advertise any Base Format that is reasonable
  for its functionality" — the advertisement is a functional choice, not a
  hardware echo.

**Why.** Wire truth and model capacity are different quantities.

- The talker's `channels` is wire truth (what the framer emits — the value
  GET_STREAM_FORMAT must report, and the pure-ACMP compatibility gate:
  listeners with no SET_STREAM_FORMAT round-trip connect against the
  *current* format).
- The talker's `clusters` is model shape (how much routing capacity the
  entity exposes; today 8, per the reference layout).

Deriving one from the other silently is exactly the class of divergence
that produced the declared-8ch/wire-2ch silence incident — so both are
config, and the builder refuses to guess.

### D4 — entity_model_id derivation

**Decision.** `entity.entity_model_id` accepts either a pinned EUI-64 (the
form used for already-deployed silicon) or a derivation contract: a
deterministic hash of exactly the model-shaping config fields, folded into
a vendor-OUI-based EUI-64 base. Abstract contract only here — the concrete
field walk lives with the implementation lane.

**Clause basis (1722.1 6.2.2.8, all load-bearing).**
- "Different ATDECC Entity data models **shall** have different
  entity_model_id values", and "if a firmware revision changes the
  structure of an ATDECC Entity data model then it **shall** use a new
  unique entity_model_id" — any config change that alters a generated
  descriptor field must change the id.
- The clause then enumerates the fields **excluded** from "structure":
  - `object_name` everywhere; ENTITY `entity_name`, `firmware_version`,
    `group_name`, `serial_number`, `available_index`, `association_id`,
    `current_configuration`;
  - AUDIO_UNIT `current_sampling_rate`; STREAM_INPUT/OUTPUT
    `current_format`;
  - CLOCK_SOURCE `clock_source_identifier`/`flags`; CLOCK_DOMAIN
    `clock_source_index`; control current values;
  - AVB_INTERFACE `mac_address`.
- The ledger also masks the board-derived ENTITY `entity_id`, AVB_INTERFACE
  `clock_identity` and the model ID being checked. The remaining AVB_INTERFACE
  fields contribute to the digest, including clock quality, priorities, domain,
  log intervals and port number.
- These must **not** feed the hash, so renaming a unit, bumping
  `firmware_version`, changing a serial number or re-selecting a clock
  source never bumps the model id. This is what makes the derived
  `firmware_version` (row 4b) safe: it tracks `milan_csr.sv`'s `VERSION`
  parameter on every ABI bump and no `entity_model_id` follows it — least of
  all `endstation_arty_current`'s **pinned** deployed identity. Builder gate
  24 asserts exactly that.
- NOTE in 6.2.2.8: "The entity_model_id is not a device's product or model
  number" — hence hash-of-model, not SKU constant.
- 6.2.2.8 also defines dynamically-assigned ids via the EUI-64 I/G bit; the
  builder does not use them (controllers may not cache descriptors for
  dynamic ids — the caching benefit is the point of a stable id).

**Why + the pin override.** Controllers cache descriptor trees keyed by
entity_model_id (the ADP-6 traceability row's field catch: reusing an id
across ROM changes serves stale models — and the inverse, gratuitous id
churn, defeats caching and can strand saved bindings, cf. 1722.1's own
note on stale connections after entity_model_id changes).

Hashing covers the fields selected by `model_shape()`.
It does not automatically cover generator-owned descriptor fields.
The pin override preserves an explicitly supplied identity.
Builder gate 40 compares each configuration's packed descriptors with a ledger of its identities (#981).
It refuses a descriptor change, outside the excluded fields above, that keeps its configuration's id.
It also refuses an id the ledger retires or reserves.
The [identity table](reference/PP_DESCRIPTOR_OWNERSHIP.md#identity-reconciliation) lists the shipping ids.
Zero and all-ones model identities now raise `ConfigError` (#573).
Milan 5.3.3.1 and 5.6.2 require this validity check.

The [identity audit](reference/PP_DESCRIPTOR_OWNERSHIP.md#identity-reconciliation)
records these limits and their implementation owners.
Generator-owned evolution remains assigned to #495, alongside processor #38.
These gaps do not relax IEEE 1722.1 6.2.2.8.

### D5 — config as single source of truth (sweep flags generated)

**Decision.** The YAML config is the only place a design fact lives; the
`milan_soc.py` design argv (`soc_params.json`), the AEM overlay, and the
protocol-processor memory reservation are all emitted from it. Flow flags (`--build`,
`--vivado-max-threads`, `--place-directive`, output dirs) are explicitly
*not* end-station definition and stay in [`sw/litex/sweep.sh`](../sw/litex/sweep.sh)
and [`sw/litex/build.sh`](../sw/litex/build.sh); since #402 the named
`build.sh` recipes read their design argv out of `soc_params.json` rather
than restating it.

**Why (engineering, no clause needed).** Today the same fact can live in up to
three places — `sweep.sh` OPTS, `gen_aem_store.py` constants, and
`milan_soc.py` defaults — and every desynchronization so far became
a field incident: declared-8ch vs wire-2ch silence, the honest-counts
provisioning round, the AEM-default-8ch trap that rejected 2ch pure-ACMP
connects.

A generated artifact can be stale but never *divergent*; the
`test_builder.py` gate pins the emitted argv to `sweep.sh`'s BASE and the
overlay counts to the shipped ROM for today's shape.

**Audio-interface family subtask** (gaps item 4 subtask). The config's
`audio_interface.kind` — `tdm8|tdm16|tdm32|i2s_philips|aes3|spdif` — selects
the ser/des RTL family and its parameters (slots, word length, frame
format).

In RTL today: `i2s_philips` (`KL_i2s_playback` /
`aaf_talker_i2s`/`KL_aaf_capture_i2s`, the default) and the `tdmN` kinds.
The builder emits `--audio-interface tdmN`, which `milan_soc.py` maps to
the `milan_datapath` `AUDIO_IF_SLOTS_P` generate select instantiating the
`KL_tdm_capture` TDM slave (N slots × 32-bclk words, pulse or 50%-duty
frame sync, data delay 0/1).

Its per-slot pair stream feeds the `KL_aaf_packetizer` multi-channel
payload builder (TCTX `chans` = `channels_per_frame`, even 2..8 per
stream, partitioning the pair-slot space).

**The bus the master frames is declared, not hardcoded** (#399). A TDM bus
master generates bclk and fsync itself, so its frame rate and slot width are
build parameters: `clocking.sampling_rate_hz` emits `--audio-fs-hz` and the
slot width `audio_interface.word_length_bits` rides (`tdm_slot_bits`, the one
place the 24-in-32 rule is written) emits `--audio-word-bits`. Both reach
`milan_datapath` as `AUDIO_IF_FS_HZ_P` and `AUDIO_IF_WORD_BITS_P` and set
`AUDIO_IF_CLK_HZ_P` = `2 x SLOTS x slot bits x fs`, which is also the clock
`_CRG` asks its audio MMCM for. Each flag is emitted, and each parameter
passed, ONLY when the declaration is off the SoC's own default (48000 Hz,
32 bclks), so neither appears in the argv, sweep fragment or generated top
`.v` of a tracked config. When that clock is not 24.576 MHz, the audio MMCM
divides by 44 instead of 43, and the datapath gets the number as
`AUDIO_MMCM_DIV_P`: its servo checks the MMCM's divider registers against it.
Of the tracked configs only `ax7101_8x8`, a TDM32 master, states it.
Both plans stand in one place, `audio_clock_plan` in `milan_soc.py`. Gate 23l
grades all four combinations at `Instance("milan_datapath")`. Gates 23l and
23m also compare the division the audio MMCM itself is built with against the
one its servo expects. The audio clock itself stays out of this: it is
24.576 MHz by contract and `clocking.audio_pll_hz` is refused rather than
accepted when it says otherwise (row 13).

`aes3`/`spdif` are the biphase-mark family. Since 2026-07-26 the ser/des
RTL exists — `KL_aes3_rx` (recovered symbol clock, X/Y/Z subframe and
192-frame block framing, P-parity, channel status, honest lock/error
census) and `KL_aes3_tx` (the encoder), proven by [`tb/verilator/aes3`](../tb/verilator/aes3) — so
the config now SELECTS a real family member: one core serves both
transports and `audio_interface.kind` picks `CONSUMER_P` (AES3-2009
professional vs IEC 60958-3 consumer channel status) while
`word_length_bits` picks `WORD_BITS_P` (16/20/24). The builder emits those
parameters plus the serial clock the transport forces
(`sampling_rate_hz × 128 UI/frame × 4 oversample`, refused unless it is an
exact `audio_pll_hz` divide) in `build_plan.md` and in `interface_params`.
What is still a **planned** mark is the SoC plumbing: the `milan_datapath`
front-end generate for the AES3 family and the `milan_soc.py
--audio-interface` value that selects it (the `tdmN` path, reused). The
pair-stream contract lives in
[`hdl/ieee1722/aaf/doc/audio_frontend_family.md`](../hdl/ieee1722/aaf/doc/audio_frontend_family.md).

On the AEM side the physical interface is modeled by, per 1722.1:
- **JACK_INPUT/JACK_OUTPUT** (7.2.7): the physical connector, with
  `jack_type` from Table 7-12 — `SPDIF` and `AES_EBU` are dedicated types;
  TDM and I2S headers use the generic `DIGITAL` type.
- **EXTERNAL_PORT_INPUT/OUTPUT** (7.2.14): the Unit-side port "matching"
  the Jack, carrying the `signal_type`/`signal_index` chain into the unit.
- **AUDIO_UNIT** (7.2.3): "represents a single audio clock domain"; its
  external-port base/count fields and `sample_rates` list are where the
  interface's port count and the rate set surface.
- **AUDIO_CLUSTER** (7.2.16): the `signal_type`/`signal_index` fields tie
  clusters into that signal chain (INVALID for clusters on a
  STREAM_PORT_INPUT).

Today's ROM deviates knowingly: it defines **no** JACK/EXTERNAL_PORT
descriptors (deviation recorded in the `gen_aem_store.py` header — the
entity JSON's 8 external ports are not emitted). The schema reserves the
physical-side model for this subtask; the builder's capability marks call
every non-I2S `kind` "planned".

### D6 — descriptor storage split: BRAM hot stub + DRAM bulk tree (model as a file)

**Decision** (USER 2026-07-25). The AEM store splits in two:

- a small **BRAM stub** keeps the hot, latency-critical rows single-cycle —
  ENTITY, CONFIGURATION, the identity registers, the dynamic overlays and
  counter paths (none of which depend on the bulk ROM);
- the **bulk descriptor tree** (AUDIO_CLUSTERs, STRINGS/LOCALEs — cold and
  bulky) lives in **DRAM** behind a read-only fetch master, loaded at boot
  by bare-metal firmware from a **builder-emitted model blob** and verified against
  the D4 `entity_model_id` hash.

**Why.** The D8 per-port cluster pools cost roughly 250–300 KB — ~80 RAMB36
against ~36 free on the ship build (impossible in BRAM, trivial in 512 MB
DDR3). AECP is control-plane: at the measured DDR3 floor a 512 B descriptor
assembles in tens of µs against 250 ms-class protocol timeouts, and a full
fat-tree enumeration stays in the low milliseconds. DRAM-backed fabric
structures are established practice here (the descriptor store and latency
history buffer). The prize beyond area: the entity model becomes a **loadable
file** — a model change no longer needs a bitstream rebuild.

**Rules pinned with the decision:**

1. **Boot sequencing** — the entity **advertises only after the blob is
   loaded and hash-verified** (an advertised entity that cannot be
   enumerated is worse than a late one). Fabric ACMP saved-state restore is
   independent of the bulk tree and keeps working before the load.
2. **QoS** — the descriptor fetch master takes the lowest priority on the
   DRAM port; it never delays time-sensitive dataplane accesses; the bounded worst case gets
   documented with the RTL.
3. **Integrity** — a hash mismatch means no advertise plus a diagnostic CSR
   code, never a silently wrong model.

**Status 2026-08-16: the whole model landed in DRAM, and the tracked build and
boot supply chain is implemented.** The processor's descriptor store is the
read-only fetch master: the whole entity model lives in main memory at a
**compile-time** base. `milan_datapath` surfaces it as `o_desc_mem_*` /
`i_desc_mem_*`, and the LiteX SoC bridges it to the reserved top 1 MiB of
`main_ram`.
`milan_soc.build_desc_image()` packs the builder overlay using both generators:
`avdecc/gen_aemi_image.py` and the processor's `gen_desc_image.py`.
The packer's `build()` lints the model by default (processor 07 section 3.1).
The SoC CRC-binds those bytes into firmware constants.
It writes `aem_desc.bin`, `aem_desc.json`, and `aem_desc.map` beside gateware.
`_entity_model_image()` independently packs test and audit images the same way.
Gate 36b tests both emitters against the lint's named L6, L10 and L1 refusals.
Bare-metal boot verifies the image before copying and enabling advertisement.

The bare-metal boot checks the generated image length and CRC before copying
it to the fixed DRAM window and enabling the entity. It does not verify the D4
`entity_model_id` hash. A missing loader or image is warned about but does not
block advertisement, and a firmware-version mismatch loads the coherent stale
image while returning a distinct pairing verdict. An unloaded or damaged image
therefore still fails closed at the descriptor store with `BAD_ARGUMENTS`, and
a late valid load heals without a reset. The remaining gap is strict
advertisement gating and D4 hash enforcement, not the image supply chain.

### D7: direction-specific dynamic-map keys

**Decision** (USER 2026-07-25, completed 2026-08-17). The two directions use
the key protected by their respective uniqueness rule:

- A Stream Port Input store is keyed by its global cluster. Each entry holds
  the Stream Input index and channel feeding that cluster.
- A Stream Port Output store is keyed by Stream Output channel. Each entry
  holds the selected cluster's generated capture-source word, port owner, and
  exact cluster offset.

This permits legal fan-out of one source to several output channels while
preventing two mappings from claiming one output channel. It also prevents two
different input sources from claiming one input cluster. The builder emits the
input bases, counts, page partition, physical projection, output counts, and
capture-source templates into `adp_shape_defaults.svh` from the same normalized
model used by the descriptor image.

The processor validates `ADD_AUDIO_MAPPINGS` and `REMOVE_AUDIO_MAPPINGS` as
atomic transactions. The root commits the authoritative protocol stores and
projects only backed clusters into the render and capture crossbars. The
`0x900` window remains a local debug and override path, but its map writes are
refused while `LOCK_ENTITY` is held.

**The power-on map (#658).** Every dynamic Stream Port powers up mapped:
stream channel `c` maps to the port's cluster `c`, for every `c` below the
smaller of the stream's channel count and the port's cluster count.
`KL_chan_maps` computes the map from the generated `ADP_DMAP_*` constants,
the same bounds an `ADD` is validated against, and the boot writer projects it
into both crossbars. On the shipping AX7101 1x1 TDM8 shape, Stream In 0's
channels 0..7 render on TDM8 Out slots 0..7, and TDM8 In slots 0..7 feed
Stream Out 0's channels 0..7. Until the restore releases AECP the map follows
the restored formats, so a saved narrower format comes back with the higher
mappings already gone. No controller is registered by then, so nothing is
notified.

**A format change never edits a map** (Milan v1.2 5.4.2.7). A
`SET_STREAM_FORMAT` whose new format drops a channel that a mapping references
is refused with `BAD_ARGUMENTS`, and the format and the maps stay as they
were. So a controller adapting a listener to a narrower talker first
`REMOVE`s the mappings of the channels the new format drops, then sets the
format. Widening the format again adds no mapping back. The power-on map
makes this the common case: narrowing Stream In 0 from 8 to 4 channels needs
`REMOVE_AUDIO_MAPPINGS` of channels 4..7 first.

**Protocol validity and physical projection are separate questions.** A legal
`ADD` / `GET_AUDIO_MAP` / `REMOVE_AUDIO_MAPPINGS` on a cluster with no physical
projection SUCCEEDS, is stored, appears in the GET page, and changes no render
RAM word: 1722.1-2021 7.4.45.1 delegates that judgement to the entity, and the
generated headers say the same in words. A cluster offset outside the addressed
port's own cluster count is a different defect class and stays BAD_ARGUMENTS.
A `0x908` CSR write whose cluster key has no valid projection is suppressed at
the crossbar write gate and still MIRRORS into the in-range protocol store,
subject to the existing lock and transaction gates: the suppression is a CSR
behaviour and is not an AECP status.

**The physical render key is two terms.** The projection is
`render_lane_base(cfg) + pool.first + n`. `pool.first` keeps its one existing
meaning, the audio-interface channel index, which is also what the cluster
namer consumes, so cluster object names never move; the LANE BASE is the
separately derived term, chosen by the board (`i2s` when
`board.features.i2s_playback` is set, `tdm` when the config declares a TDM bus,
otherwise no lane at all). `physical_channels.render` is bounded by that lane's
width, not by the interface family width, and a shape declaring more is refused
at build time rather than advertising clusters that reach no pin (#447). The
lane table is `RENDER_PHYS_LANES`, mirrored in `avdecc/aem_assemble.py` and
pinned against the `milan_datapath` localparams by a builder gate. The shipping
AX7101 1x1 TDM8 shape's eight channels are published row by row, every
dimension kept distinct and every value derived from what the build emits, in
[`CHANNEL_MAP_64.md` section 3.1.2](CHANNEL_MAP_64.md); gate 16d fails on a row
that drifts from the generated shape header, the AEM overlay, the lane table or
the platform pin. Reset replay from nonvolatile storage
remains open in issue #70. The fabric contract is
[`CHANNEL_MAP_64.md`](CHANNEL_MAP_64.md) section 7.

### D8 — role-named 8×8 port model: per-platform cluster pools, Pilot cluster, loopback lane

**Decision** (USER sketch 2026-07-25, reconciled to D1/D2). The NxN model
keeps one STREAM_PORT per stream (D1) and mono clusters (D2), but ports are
**role-named** (for example, "TDM32 In 1", "Pilot Tone", and
"Loopback S1 ch 0"). Because a mapping's
`cluster_offset` is **port-relative** (1722.1 7.2.19), there are no shared
cluster pools: each port carries its own pool, and pool contents are
**derived from the platform config, never hardcoded** —

- the physical audio-interface channels actually routed by the board;
- virtual channels beyond that physical width under the two non-pool
  policies;
- on talker ports, **one Pilot cluster** (the tone source; fan-out is legal
  selection under D7);
- on talker ports, **stream_loopback clusters** (the received pair streams
  as talker sources — same media-clock domain, so coherent). This is a
  fabric lane backed by the capture mux when the build enables it.

Talker-port maps program the capture mux; listener-port maps program the
render map. The all-channels pilot run uses D7 fan-out (or the 0x900 bench
override until D7 lands). The CRF Media Clock Output rule (7.2.3) and the
clock tree are untouched by this decision.

#### D8 status: the model and fabric lane are implemented; each build declares whether the lane is present

**What landed.** `cluster_mapping.policy: role-pools` is a real third
policy. Under it a STREAM_PORT's cluster block is no longer a copy of the
stream's `clusters` field — it is the sum of role-tagged **pools**, and
every pool width is read out of the platform declaration:

| Pool | Width from | Where |
|---|---|---|
| `physical` | `audio_interface.physical_channels.{capture,render}` | both directions; the RENDER count is additionally bounded by the render LANE (#447), and it also selects `AUDIO_IF_RENDER_SLOTS_P` when the lane is the TDM bus and the board routes its header |
| `virtual` | the declared stream width beyond the physical channels | both directions under the two non-pool policies |
| `pilot` | `cluster_mapping.pools.pilot` (one `KL_tone_gen` cluster) | **talker ports only** |
| `loopback` | `cluster_mapping.pools.loopback` | **talker ports only** |
| `unrouted` | one cluster, whenever the physical render channels do not reach the port (#584) | **listener ports only** |

**Which input ports own the render channels** is `cluster_mapping.render_ports`
(#584). `every`, the default, gives each input port its own copy of the
`physical` render pool, so a render key is the projection of one cluster per
port and the last accepted edit drives it. `first` binds every physical render
channel to STREAM_PORT_INPUT 0's clusters, in order, so each render key is the
projection of exactly one cluster. A port that gets no physical render channel owns one
`unrouted` mono cluster, `Unrouted S<p>`: `signal_type` INVALID and
`signal_index` 0 (as every input cluster), and no projection in
`ADP_DMAP_IN_RPHYS_C`. Milan v1.2 5.3.3.8 asks for a cluster, not a jack, and
the name and the missing projection say that it reaches no pin. A mapping to it
is stored, returned and saved, and changes no route. No input cluster is named
for the loopback lane: its feed is the depacketizer clone of every received
stream, which no input mapping steers.

`physical_channels` is the load-bearing new field, and **zero is an
important value**: a build declares only what it backs. The 8x8 declared
`{capture: 0, render: 0}` on 2026-07-28, when the AX7101 had no TDM header.
The J11 header has since carried the TDM bus (`tdm`, with `tdm.dout` on
J11.5, as the 1x1 TDM8 build renders it), and since #584 the 8x8 declares
`render: 1`: the **first** render channel only. Its TDM32 bus could back only
a full 32-slot lane, which the crossbar's 8-key TDM window cannot, so
`KL_tdm_render_master` frames the bus's 32 slots (`BUS_SLOTS_P`), stores slot 0
alone and serializes zero in slots 1-31; the datapath and the builder accept a
master lane narrower than its bus, and a slave lane stays full-width. The
capture direction stays 0.

**Owner-approved departure (#584).** The owner's decision of 2026-11-22 asked
to back the input model with the loopback lane and the first TDM8 channel
only. This build departs from that wording in two ways, stated in
[#584's decision comment](https://github.com/kebag-logic/milan-fpga/issues/584#issuecomment-7077045073)
and approved by the owner on 2026-11-23
([#584](https://github.com/kebag-logic/milan-fpga/issues/584#issuecomment-7092564847)):

- **No input cluster is backed by the loopback lane, and the 8x8 builds no
  loopback lane** (`fabric.loopback_lane: false`, as before #584). The lane's
  feed is the depacketizer clone of every received stream, which no input
  mapping steers, so an input cluster named for it would claim a route no
  mapping can make. Ports 1-7 own `Unrouted S<p>` clusters, which reach no
  pin; they are not loopback clusters.
- **The first render channel is slot 0 of the 8x8's TDM32 bus**, `TDM32 Out 0`,
  standing for the decision's first TDM8 channel: the 8x8's bus is TDM32, and
  it has no TDM8 bus.

A block-RAM loopback fed through the input mapping is separate follow-up work. `tb/verilator/milan_dp_render`'s `ship8` case
grades this posture at the pins.

That is *why* the loopback pool matters rather than being a nicety: with
no capture cluster, the loopback clusters are the only source that can hand an
8x8 talker per-channel-distinct audio, on a build that has the lane.

**Power-on fall-through.** Only one segment can be the power-on source, so a
static AUDIO_MAP uses the first backed segment: `physical`, then (talker)
`loopback`, `pilot`, `virtual`. The builder's dynamic-map initial image
(`AEM_ODMAP_INIT_C`) follows the same rule, but no gateware has read it since
2026-08-13: a dynamic port powers up with the identity map of D7 instead. Talker *t*'s
loopback pool starts at received stream *t* channel 0, so the eight talkers
offer eight *different* source sets, not eight copies of one.

Because 7.2.19 offsets are port-relative, both talker ports carry the
**same** offsets `{3,4}` onto **different** global clusters — the property
D1 was chosen for, now checked over the wire.

**Emitted counts** (`endstation_ax7101_8x8.yaml`): 8 input ports × 1 cluster
(port 0 `TDM32 Out 0`, ports 1-7 `Unrouted S<p>`) + 8 output ports × (1 pilot +
8 loopback) = **80 AUDIO_CLUSTERs**; the packed descriptor image is 20,800 B
(19,520 B before #584).

**What a mapping to an 8x8 input cluster does** (#584). On STREAM_PORT_INPUT
0, a mapping of stream 0's channel c to its cluster is stored by the AECP
owner (GET_AUDIO_MAP returns it and saved state keeps it) and committed through
the EDIT window to input key 0, whose projection is render key 2. The render
crossbar then places listener 0's channel c, once per media tick, in slot 0 of
the 32-slot frame on `tdm.dout`, 24-in-32 MSB first. REMOVE clears it, and slot
0 renders zero. On ports 1-7 the mapping is stored, returned, saved and
committed to the port's input key, whose projection is invalid, so no render,
monitor, loopback or talker payload changes. At power-on each port holds the
D7 identity map, stream p channel 0 on its one cluster, so port 0 renders
listener 0's channel 0 in slot 0. On Ethernet an edit is its AECP response and
notification only.

**Build posture.** The loopback fabric lane is implemented and selectable.
`KL_chan_map_capture`'s
map entry is `{en[7], src[6:4], idx[3:0]}`, and bucket `5` is `SRC_LOOP`:
it de-interleaves the depacketizer payload clone into per-`{stream, pair}`
holds so talker *t* carries rx stream *t*. `milan_datapath` connects it
when `LOOPBACK_P` is set, which `milan_soc.py --loopback-lane` drives,
which the config declares as
`audio_interface.cluster_mapping.fabric.loopback_lane`.

That declaration is **off** on the AX for one reason: measured OOC on the
leaf at the 8×8 shape, driving the bucket costs **+2303 LUT / +1542 FF**
(32 pair holds × 48 b that cannot become LUTRAM — the bank takes a reset
and two writes per beat, so it is flops plus a 32:1 48-bit read mux), and
the device is at 61 039 / 63 400 LUT and dies in *packing*.

The important part is what the declaration also does: `primary_segment()`
reads the **same fact**, so with the lane off an unbacked loopback cluster is
not a candidate for the builder's power-on image, which arms one backed Pilot
cluster per output port and leaves the other seven keys unmapped. The gateware
does not read that image. Its identity map (D7) maps each 8×8 output's
stream channel 0 to the Pilot and channels 1..7 to the port's first loopback
clusters, which carry silence while the lane is off. Before task #65 the preference was unconditional, and because the
AX routes no audio pins the fall-through reached loopback — so every talker
woke mapped to a cluster whose fabric source did not exist. Milan v1.2
**5.3.9.1** makes the corrected image explicit and legal: a Stream Output
channel is "either **not mapped** or mapped to a channel of an Audio
Cluster". **5.4.2.26** requires `GET_AUDIO_MAP` to report an empty subset as
zero mappings.

The Pilot cluster's *source* does exist (`KL_tone_gen`, `src = 4 TONE`);
what is planned there is fanning ONE pilot cluster onto MANY stream
channels, which the cluster-keyed dynamic-map store forbids and **D7**
fixes.

**The size ceilings are real and enforced.** A stress shape with a
72-wide loopback pool plus 16 physical capture channels on every talker port
emits 8 × (16 + 1 + 72) = 712 AUDIO_CLUSTERs. Its first limit is the
saved-state NAME block: every AUDIO_CLUSTER is one writable name and every
writable name is one record in `KL_nvm_backend`'s NAME block, so generation
refuses the shape before writing anything, naming the model's writable-name
count and the block's capacity (#652; section 4 has the rule). Its second
limit is the AEM store: the image is past 64 KiB, the svh addresses the
store with 16-bit words throughout, and `gen_aem_store.py` *refuses* to emit
such a ROM. A shape that clears the NAME block and still overflows the store
is recorded as `aem_rom_unsupported`, the plan marks it planned, and
`--write-rtl` refuses it. Growing past the store is **D6's** job (BRAM hot
stub + DRAM bulk descriptor tree), exactly as D6 predicted. Growing past the
NAME block is a change to the saved-state record allocation
([saved-state design, section 4.2](design/SAVED_STATE_FASTCONNECT.md)).

Gates: `test_builder.py` 24a (pool composition, primary-role fall-through,
distinct per-talker loopback sets, the name refusal, and the 16-bit ceiling
on the stress shape's own overlay and, with the NAME capacity planted at its
count, through the build), 24b (8 refused
contradictory pool configs), and the `aecp` suite's `sim_pools`
harness — 120 checks reading the pooled model back over real AECP frames.

### D10 — every AUDIO_CLUSTER is named for what it IS

**Defect.** Every cluster of every shape was literally named `"Input"` or
`"Output"`. On an 8×8 board a controller operator saw eighty identical rows
with no way to tell a pilot tone from a dead TDM slot from a loopback lane.

**Decision (USER).** The name comes from the cluster's **role**:

| Role | object_name |
|---|---|
| `physical` | `"<IFACE> Out <n>"` / `"<IFACE> In <n>"` — e.g. `I2S Out 0`, `TDM16 In 3` |
| `virtual` | `"Virtual Out <n>"` / `"Virtual In <n>"` |
| `pilot` | `"Pilot Tone"` |
| `loopback` | `"Loopback S<s> ch <c>"` — the received stream channel it offers |
| `unrouted` | `"Unrouted S<p>"`: an input port's destination that reaches no pin (#584) |

An `Unrouted S<p>` cluster is never named for the loopback lane: no input
mapping steers that lane's feed, so a loopback name on an input cluster would
claim a route a mapping cannot make. On the 8x8 its use for ports 1-7, and
`TDM32 Out 0` standing for the first TDM8 channel, await the owner's
disposition on #584 (D8).

**Clause basis — and why this is free.** 1722.1-2021 6.2.2.8 lists
`object_name` among the fields that do **not** constitute "the structure of
an ATDECC Entity data model". So renaming clusters **must not** move
`entity_model_id`, and it does not: `model_shape()` never sees a name, and
all three shipped configs hash to exactly what they hashed before
(`arty_current` `0x001BC5AB73EC9D1D`, `arty_4x4` `0x001BC565E07E0DD6`).
`cstr()` pads every name to a fixed 64 bytes, so no descriptor length,
offset or directory entry moves either, only the name bytes. The exclusion also
means runtime `SET_NAME` can update the field without moving
`entity_model_id`. The generated image also contains an exact 64-byte name
table entry for each semantic name. The processor keeps that table and the
inline descriptor bytes coherent so GET_NAME and READ_DESCRIPTOR agree.

<!-- milan-feature-status:start -->
| Feature ID | Status | Canonical value |
|---|---|---|
| `aem.mandatory-missing-set` | `implemented` | - |
<!-- milan-feature-status:end -->

**The DEPLOYED shape's ROM did change**, deliberately: the tracked AEM
descriptor ROM, the `aecp` suite's golden header and
[`avdecc/aem_rom.json`](../avdecc/aem_rom.json) were all regenerated
together. Which was the trap — worth keeping, because it is a *two-writer*
trap and the next descriptor implementation will have the same shape:

> **The golden header was written ONLY by `python3 avdecc/gen_aem_store.py`.**
> The builder's `--write-rtl` wrote the ROM svh and
> [`hdl/common/gen/adp_shape_defaults.svh`](../hdl/common/gen/adp_shape_defaults.svh)
> and **not** the golden. Regenerating one and not the other is what turned
> the first D10 attempt red: measured 2026-07-28, the `aecp` suite reported
> exactly **16 failures — `desc 0x0014[0..15] byte-exact off=42`**, one per
> AUDIO_CLUSTER, at the `object_name` field, and nothing else. Regenerating
> the golden alone took it back to 490 checks / 0 failures. `test_builder.py`
> gate 24d then compared the golden's ROM bytes to the generated ones so a
> stale golden failed the builder gate instead of the suite.

Status: **the model half is implemented and still emitted; the tracked ROM, the
golden and the `aecp` suite are DELETED (2026-08-13)**, so gate 24d has nothing
left to compare. A controller can read cluster names again in principle —
`READ_DESCRIPTOR` is answered from the builder-generated processor image after
bare-metal firmware verifies and copies it from QSPI. A custom flow that skips the load receives
`BAD_ARGUMENTS`. Note that the
two-writer trap below is *not* retired by the deletion: it comes back the moment
the image generator becomes a second writer of the same model. `sim_pools`
sections [2]/[6] went with the suite. What survives is the naming rule itself
and its clause basis — including the
proof that renaming cannot move `entity_model_id`, which is a property of
the model, not of the ROM.

### D11 — Base format completeness is derived, and it is a listener rule

**Decision.** A config states a stream's **current** format and nothing
else. Milan v1.2 6.4's Base format family is derived by
`endstation_builder.base_format_complete()` and appended to every Stream
Input's `formats` list; Stream Outputs get no completion at all. Restating
the family in a config is a `ConfigError`.

**Clause basis.**
- Milan 6.2 + Table 6.1 define the Base Format Type: AAF, PCM, bit depth
  32, "sampling rate = SR, where SR is an element from {48 kHz, 96 kHz,
  192 kHz}", "number of channels = N, where N is an element from
  {1, 2, 4, 6, 8}", NS = 6/12/24 samples per PDU. Fifteen formats, listed
  as ATDECC format strings in Table 6.2 — reproduced by
  `aaf_pcm32()` from the field encoding (1722 I.2.4/I.2.4.1) and checked
  string-for-string by `test_builder.py` gate 29.
- Milan 6.4, third paragraph: "If the PAAD-AE Base Listener advertises
  support for a 48kHz (resp. 96kHz, 192kHz) Base format in a Stream Input,
  then it shall also advertise support for all the other 48kHz (resp.
  96kHz, 192kHz) Base formats in this Stream Input." Its Note: "This
  ensures that a Stream Input that supports the Base format supports all
  defined channel counts." Fifth paragraph extends the **rate** across
  every Base Stream Input of a Configuration.
- Milan 6.5: "If a PAAD-AE supports any count from 1 up to N channels per
  frame, then it should use the ut bit, as specified in [AVTP, Annex
  I.2.4], to describe all the related formats using a single ATDECC format
  string" — so the family is **one** entry, not five, and 5.3.3.4 confirms
  a controller must read it that way ("a single entry in the formats list
  can describe a range of formats when using the "up to" bit").
- Milan 6.3 is the **whole** of a Base Talker's obligation: one
  Configuration, one Stream Output advertising a Base format, Class A
  transport, and "A PAAD-AE Base Talker may advertise any Base Format that
  is reasonable for its functionality". Section 6 has no all-channel-counts
  rule and no cross-Stream-Output rate rule. The input/output asymmetry is
  that clause difference.
- Milan 5.3.3.4 keeps the CRF Media Clock streams out: a Stream
  Input/Output that supports the Pro Audio CRF Media Clock Stream Format
  "shall not support the [...] AAF Audio Stream Format, and vice versa".
  They are appended from `clocking.crf_format` / `crf_output_format`, so
  they never reach the completion at all.
- IEEE 1722-2016 I.2.4: "The ut field shall be set to zero (0) when the
  stream format is the current format of the stream" — the derived entry is
  appended, never made `formats[0]`.

**Why derived.** `endstation_arty_4x4.yaml` spelled the family out by hand
as a ut entry capped at **four** channels. That advertised Base channel
counts 1, 2 and 4 and left the 6- and 8-channel 48 kHz Base formats
unadvertised: a 6.4 violation visible only to a controller, in four Stream
Inputs at once, in a file where the encoding sat one character away from
the right one. Deriving it from the rate and 6.2's channel counts is the
only spelling that cannot be written wrong.

**Cost.** The completion adds one 8-octet entry per Stream Input, so a
STREAM descriptor is 138 + 8×2 = **154 octets** (1722.1-2021 Table 7-8 at
N = 2, R = 0) against `KL_aecp_desc_store`'s 576-octet line buffer.

## 3. Config schema → AEM descriptor mapping

Hexadecimal declarations require YAML strings.
This includes `platform.mac_address`, `entity.vendor_oui` and `entity.entity_capabilities`.
Numbers, booleans and explicit nulls receive field-named quote instructions.
Quoted hexadecimal text is hex digits with an optional `0x` or `0X` prefix and single underscores between digits.
Its digit count, leading zeros included, must fit the field's width.
A quoted MAC is six two-digit hex octets with one `:` or `-` separator throughout, or twelve digits of hexadecimal text.
Signs, surrounding whitespace, short or unpadded octets, mixed separators, and leading, trailing, doubled or separator-adjacent underscores refuse.
Each declared AAF `formats` must be a list.
Quote each entry; scalar strings and other non-lists refuse.
Omitted or empty lists retain the derived format defaults.
The [parameter guide](../sw/builder/README-parameters.md#entity-identity) covers every quoted hexadecimal field.

Every key `load_config` accepts has a row below, and
[`sw/builder/test_builder.py`](../sw/builder/test_builder.py) gate 32 holds
the two in step: it loads the five tracked configs through a recording
document, takes the union of the keys the loaders read, and refuses a key
without a row or a row naming no accepted key. The bound of that key set is
the paths those five configs take through the loaders, stated by rule: a
key read on a loader path that none of the five tracked configs takes is
never recorded, so it needs a tracked config that takes the path before the
gate can hold its row. That class includes the one-sided branches of
conditional expressions and `or` fallbacks, not only statement arms, such
as (`endstation_builder.py` lines) the AES3/S-PDIF serial-clock arm of
`_load_interface` (3606 to 3614; the tracked kinds are `i2s_philips`, `tdm8`
and `tdm32`), the literal `entity_model_id` arm of `load_config` (3761;
every tracked config says `hash-derived`, and `arty_current`'s
`model_id_pin` wins before it), the `map_page` arm of `_streams` (1215 to
1219; no tracked stream declares `map_page`), the explicit `entity_id`
operand of `_load_entity` (the conditional expression at 3242; every
tracked config says `mac-derived`), the no-`pilot` operand of `_role_pool`
(the conditional expression at 1294; both `role-pools` configs declare a
`pilot` pool) and the `or {}` fallback of `_load_cluster_pools` (3483;
every tracked config declares `cluster_mapping`). Those are examples, not
the list: gate 32 derives today's list by a branch census over the same
five loads (every conditional branch of the loader functions that read the
raw document with a side no load took, a side that lands on a join, on a
refusal or on a compiler re-entry excluded; a compiler re-entry is the
start of the branch's own statement, which no source path lands on and
which the 3.14 compiler re-enters for an inlined `any` or `all`) and prints
it as the report line `[gate 32] census: N untaken loader arms, where a key
read is not recorded: endstation_builder.py:<line> ...`, one `file:line`
per arm; the census reports and does not widen the gate's pass or fail.
The key column carries each key as a backticked dotted path (`{a,b}`
expands to one key per name); derived facts (rows 16c, 24, 25, 26) carry
no key.

Consumers: **AEM** = the entity model, via `aem_overlay.json`:
[`avdecc/aem_specs.py`](../avdecc/aem_specs.py) `spec_from_overlay` (lines
192 to 272) builds the descriptor set and
[`avdecc/gen_aemi_image.py`](../avdecc/gen_aemi_image.py) bakes the identity
block into `aem_desc.bin`, the image the bare-metal boot copies before entity
enable (section 1). **SoC** = [`sw/litex/milan_soc.py`](../sw/litex/milan_soc.py)
via the `soc_params.json` argv (the same string
`configs/generated/sweep_opts_<board>.sh` carries for `sw/litex/sweep.sh`;
the cell names the flag). **PMEM** = `milan_soc.py` via `platform_shape.json`
(`_platform_shape`, line 2687, into `PP_DESC_BASE_P` / `PP_RESP_BASE_P`).
**shape** = the generated `adp_shape_defaults.svh`, `` `include ``-d by
[`hdl/common/csr/milan_csr.sv`](../hdl/common/csr/milan_csr.sv) and
[`hdl/milan/milan_datapath.sv`](../hdl/milan/milan_datapath.sv) (the cell
names the symbol). **CSR** = the generated
[`hdl/common/csr/gen/lwsrp_csr_defaults.svh`](../hdl/common/csr/gen/lwsrp_csr_defaults.svh),
`` `include ``-d by `milan_csr.sv` (the `0x680` reset words; gates 18a and
20a). **fw** = identity and boot policy programmed at boot from GENERATED
CONSTANTS, not by a provisioning script: `milan_soc.py` reads
`aem_overlay.json` and `lwsrp_table.json` beside the bitstream and emits the
`MILAN_ENTITY_ID_*`, `MILAN_MODEL_ID_*`, `MILAN_STATION_MAC_*`,
`MILAN_N_TALKERS`, `MILAN_SR_VID`, `MILAN_LWSRP_CTRL_RESET` and
`MILAN_CRF_TX_CTRL_BOOT` that
[`sw/litex/boot_policy.py`](../sw/litex/boot_policy.py) derives from them
(`add_constant`, lines 3881 to 3883), and
[`sw/firmware/milan_baremetal/milan_baremetal.c`](../sw/firmware/milan_baremetal/milan_baremetal.c)
`configure_fabric` (lines 985 to 1006) writes them to the `0x600`, `0x100`,
`0x654`, `0x680`, `0x6CC` and `0x750` registers; the firmware page lists
[each word's owner](integration/BAREMETAL_FIRMWARE.md#what-step-2-writes-and-who-owns-each-word).
**plan** = `build_plan.md`, read by a
person. **check** = gate only: a builder refusal or a test gate is the only
reader, and the cell names it. **scratch** = the key lands in an artefact
nothing reads; the cell says where. `-` in the clause column = engineering
fact, no normative clause governs the field itself. Where a key's
classification waits on an open decision the cell links the issue: #399 (the
media-clock plan). Rows 30 and 35-44 record the settled #400/#403 contracts.
Line numbers are those of the cited file at the time of writing.

| # | Config field | Generates (descriptor / field) | Clause ref | Consumer |
|---|--------------|--------------------------------|-----------|----------|
| 0 | `schema` / `schema_version` | the schema id `kebag-logic/milan-endstation-config` and a `1.x` version; anything else is refused before any section is read (`_load_document`, `sw/builder/endstation_builder.py` lines 3423 to 3435). The tracked configs declare `1.2.0`; schema 1.2 added only optional keys (rows 2a, 3a, 4c, 4d and 9a), each defaulting to what every earlier image served, so a `1.1.x` config loads unchanged, argv, model id and image byte for byte (`test_builder.py` gate 25c) | - | check |
| 1 | `entity.name` | ENTITY `entity_name` (identity only, excluded from the model hash) | 1722.1 7.2.1, 6.2.2.8 | AEM (`aem_specs.py` line 225) |
| 2 | `entity.entity_model_id` / `entity.model_id_pin` | ENTITY + ADPDU `entity_model_id`: the pin wins, else `hash-derived` folds the model shape (D4), else the literal (`load_config`, lines 3755 to 3763) | 1722.1 6.2.2.8 | AEM (`gen_aemi_image.py` line 177); fw (`MILAN_MODEL_ID_*` into `ADP_MODEL_ID_LO/HI`) |
| 2a | `entity.vendor_oui` (optional, schema 1.2) | the vendor prefix of every hash-derived `entity_model_id`, default the 24-bit OUI `0x001BC5` (`MODEL_ID_OUI`): `derive_model_id` (line 3326) folds the shape hash's low 40 bits under a 24-bit OUI (up to 6 digits, IEEE RA MA-L) or its low 28 bits under a 36-bit OUI-36 (9 digits, MA-S), so it moves the id's top 24 or 36 bits and nothing else; under the default every id is the one it always was. **Changing it re-identifies the entity**: the OUI is part of `entity_model_id` by construction, so every controller cache keyed by the old id misses, exactly as a changed model would (D4). Refused at 7, 8 or more than 9 digits, with the I/G bit of its first octet set, or when row 2's pin or literal id carries another prefix, because that id wins and the declaration would reach no descriptor (`_vendor_oui`, line 3521; `load_config`, lines 4151 to 4167) | 1722.1 6.2.2.8 | AEM (row 2's id, `gen_aemi_image.py` line 186); fw (`MILAN_MODEL_ID_*`) |
| 3 | `entity.entity_id` | ENTITY/ADPDU `entity_id`: `mac-derived` (the default) expands row 6a's MAC to an EUI-64, an explicit EUI-64 wins (`derive_entity_id`, line 4135) | 1722.1 6.2.2.7 | AEM (`gen_aemi_image.py` line 176); fw (`MILAN_ENTITY_ID_*` into `ADP_ENTITY_ID_LO/HI`) |
| 3a | `entity.entity_capabilities` (optional, schema 1.2) | nothing it chooses. ENTITY and ADPDU `entity_capabilities` are `ADP_ENTITY_CAPS_C` (`protocol-processor/hdl/adp/pp_adp_pkg.sv` line 53), which the ADP engine sends with no CSR in the path and `gen_aemi_image.py` bakes into the image (`adp_entity_capabilities_declaration`, line 121). **Declared and verified**, like row 32's gPTP fields: a stated value that differs is a `ConfigError` naming that file and line (`_verify_entity_capabilities`, line 3539); absent, the image derives it as before | 1722.1 7.2.1 Table 7-2, Table 6-3 | check; AEM (`gen_aemi_image.py` line 187, from the constant) |
| 4 | `entity.vendor_name` / `entity.serial_number` / `entity.group_name` | ENTITY strings + LOCALE/STRINGS refs (all 6.2.2.8-excluded) | 1722.1 7.2.1, 7.2.11-12 | AEM (`aem_specs.py` lines 227 to 229) |
| 4b | `entity.firmware_rev` (optional, default 0); **there is no `entity.firmware_version` key and declaring one is refused** | ENTITY `firmware_version` = `VERSION[31:16]`.`VERSION[15:0]`.`firmware_rev`, DERIVED from [`hdl/common/csr/milan_csr.sv`](../hdl/common/csr/milan_csr.sv) (6.2.2.8-excluded, so it moves no model id) | 1722.1 7.2.1 Table 7-2 (offset 116, 64 octets), 7.2 (zero padding), 6.2.2.8 | AEM (`aem_specs.py` line 226); `firmware_version`: check (refused, line 3222) |
| 4c | `entity.locale` (optional, schema 1.2) | LOCALE `locale_identifier`, default `en-EN` (`LOCALE_IDENTIFIER`, `avdecc/aem_descriptors.py` line 162); carried in the overlay's `entity` block only when declared; non-empty UTF-8 of at most 64 octets with no NUL (`_aem_string`, line 3487). Not a `model_shape()` input, so it moves no hash-derived id: the decision recorded on #401 | 1722.1 7.2.11 | AEM (`aem_specs.py` line 247) |
| 4d | `names.{configuration,audio_unit,avb_interface,clock_domain,control_identify}` (optional, schema 1.2) | the `object_name` of CONFIGURATION, AUDIO_UNIT, AVB_INTERFACE, CLOCK_DOMAIN and the IDENTIFY CONTROL. Each defaults to the literal every earlier image carried: `Default`, `Audio Unit`, `AVB Interface 0`, `Clock Reference Format`, `Identify` (`OBJECT_NAMES`, `avdecc/aem_descriptors.py` line 152, which the builder imports as its accept table). Emitted in the overlay's `names` block only when declared, with row 4c's string rule (`_load_names`, line 3575); 6.2.2.8-excluded, so a name never moves a hash-derived id (gate 25a) | 1722.1 7.2.2, 7.2.3, 7.2.8, 7.2.22, 7.2.32, 6.2.2.8 | AEM (`aem_specs.py` line 246; `aem_assemble.py` lines 204 to 237) |
| 5 | `board.target` | `--board` (`emit_board_opts`, line 3994); the board table every constraint is checked against; the sweep fragment's file name | - | SoC (`milan_soc.py` line 3452) |
| 5a | `board.constraints.{sys_clk_hz,milan_clk_hz,l2_bytes,gtx_tx_invert,flashboot,uart_baudrate,eth_port}` | `--sys-clk-freq` (only off the board default), `--milan-clk-freq`, `--l2-bytes` (and the fragment's `L2=`), `--gtx-tx-invert`, `--with-spiflash --flashboot`, `--uart-baudrate`, `--eth-port` (`emit_board_opts` lines 3995 to 4003, `emit_soc_argv` lines 4092 to 4098). `milan_clk_hz` also reaches the gPTP microcode (`--clk-hz`, line 4917) and the `lwsrp_table.json` `module_params`. The Milan clock is fixed to `CPU_HZ` in [recipe.py](../tb/verilator/nvm_capture_cpu/recipe.py); divergent values refuse | - | SoC (`milan_soc.py` lines 3450 to 3485) |
| 5b | `board.constraints.phy` | nothing: it is checked against the board table (`_load_board`, line 3286) and printed in the plan (line 4632); the SoC derives the PHY from `--board` | - | check, plan |
| 5c | `board.constraints.num_queues` | nothing in the argv: it bounds `srp.class_queue` (`_srp_validate`, line 1700) and is published as the `lwsrp_table.json` `module_params` entry `milan_csr.NUM_QUEUES`, which gate 18c pins to `ethernet_packet_pkg::NUMBER_OF_QUEUES` (`test_builder.py` line 11421) | - | check |
| 5d | `board.gptp_owner` | nothing on an FPGA target: it is REFUSED there (`_load_board`), because that target's gPTP owner is its fabric plane (row 29, #259) and an ignored key would build that owner under a config that names another. The host profile reads it (section 6, row H2) | - | check |
| 5e | `board.constraints.floorplan` | nothing: it is REFUSED (`_load_board`), because the flag it set is gone. Its one effect was a timing exception on the system reset, and the reset now has a global line of its own (#1435). Delete the key from a configuration that still names it | - | check |
| 6 | `platform.pp_mem_phys` | protocol-processor DRAM reservation; fixed extent is builder-owned (`emit_platform_shape`, line 2999) | - | PMEM |
| 6a | `platform.mac_address` | the station MAC: the overlay `adp.mac_address` (`overlay_adp_block`, line 2314) that AVB_INTERFACE repeats; the `MILAN_STATION_MAC_*` constants; the gPTP microcode station identity (`--mac`, line 4915); row 3's default `entity_id`. A set U/L bit warns on stderr and still builds (`identity_warnings`, [#840](https://github.com/kebag-logic/milan-fpga/issues/840)) | 1722.1 7.2.8; 802-2014 8.2 | AEM (`gen_aemi_image.py` line 157); fw (into `MAC_ADDR_LO/HI`); SoC (`gptp_ucode.hex`, `p_GPTP_UCODE_HEX_P` line 838) |
| 7 | `clocking.sampling_rate_hz` | AUDIO_UNIT `current_sampling_rate` (6.2.2.8-excluded); the default Base format of every stream (rows 18, 22); the SRP frame geometry (row 43); the AES3 serial clock (row 13). **And, on a TDM bus master, the FABRIC's frame rate** (#399): `emit_design_opts` (line 4375) emits `--audio-fs-hz` whenever the declaration is off the SoC's own default, `milan_soc.py` passes it as `p_AUDIO_IF_FS_HZ_P` (line 1008) and derives `AUDIO_IF_CLK_HZ_P` = `2 x SLOTS x slot bits x fs` from it, which is also the rate `_CRG` gives the master's MMCM output. At the 48000 default the flag and the parameter are withheld, so a config declaring the shipping rate keeps a byte-identical argv and top `.v`. On any other front-end the audio clock is fixed and `milan_soc.py` REFUSES the flag rather than accepting a rate it cannot elaborate; such a config carries an item-6 plan mark instead | 1722.1 7.2.3; Milan 5.3.3.3, 6.2 | SoC (`milan_soc.py` lines 98, 1008; `milan_datapath.sv` line 139); AEM (`aem_specs.py` line 233); check (must be a Milan 6.2 base rate); plan |
| 8 | `clocking.audio_unit_rates_hz` | AUDIO_UNIT `sample_rates` list; defaults to `[sampling_rate_hz]`. Order is preserved, and the current rate must appear. Duplicate entries and lists exceeding eight entries raise `ConfigError`. The maximum mirrors [processor section 3.1, L10](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/blob/424c688fa2205b934a7689a58f2aa766420f2326/docs/architecture/07_memory_maps.md#31-descriptor-tree). It bounds the processor walk at descriptor offset 144. `test_builder.py` gate 36a covers refusals and the eight-entry boundary. It also checks the hand-built `pp_shadow` rate array against YAML. Both array values and declared length must match. Each entry is a rate family for row 18's completion; part of the model hash. The render path runs 48 kHz only, so since #399 **every entry it cannot run carries its OWN plan mark** (`_marks_media_clock`, line 4171) naming it as an advertised SET_SAMPLING_RATE target the fabric would not follow. Marking only the current rate published two promises and checked one | 1722.1 7.2.3 | AEM (`aem_specs.py` line 198); plan (one mark per unrunnable rate) |
| 9 | `clocking.media_clock_sources` | CLOCK_SOURCE set, in the class order of #629's decision D1 = L1 (`CLOCK_SOURCE_CLASS_ORDER`, line 151) whatever order the key lists: INTERNAL, then the CRF sink's INPUT_STREAM source (row 11), then `input_stream`'s one INPUT_STREAM source per AAF listener, located on that listener's STREAM_INPUT. Where INTERNAL and CRF are both declared, CRF is index 1 and AAF listener k index 2 + k; an absent class takes no index. #389 refused `input_stream` while the fabric followed no stream-derived clock; #629 restores it, followed by the AAF clock meter ([`MEDIA_CLOCK_FOLLOWING.md`](design/MEDIA_CLOCK_FOLLOWING.md)). Offering `crf` without row 11's sink is refused, that source being located on the sink's STREAM_INPUT (`_load_clocking`, line 3912); `input_stream` always has a listener to be located on, because the loader requires one (`_load_streams`, line 4303). The set is model shape (1722.1 6.2.2.8). The shape header carries `AEM_N_CLKSRC_C`, `AEM_CRF_CLKSRC_C` and the per-index kind and STREAM_INPUT tables `AEM_CLKSRC_KIND_C` / `AEM_CLKSRC_SI_C` (`_adp_shape_params`, line 2861), which `milan_datapath.sv`'s `media_clk_resolve` decodes the live clock-source index through; the servo prune gate (`validate_features`, line 3324) refuses every source but `internal` without the servo | 1722.1 7.2.9, 7.2.9.2, 7.2.32; Milan 5.3.3.6, 7.2.2 | AEM (`aem_specs.py` line 61); shape; check |
| 9a | `names.clock_sources.{internal,crf,stream}` (optional, schema 1.2) | the CLOCK_SOURCE `object_name` of the INTERNAL source, of the CRF sink's INPUT_STREAM source and of the per-AAF-listener INPUT_STREAM sources, default `Internal` / `CRF Clock` / `Stream Clock` (`CLOCK_SOURCE_NAMES`, line 141, written by `_overlay_clock_sources`, line 5060). A shape with more than one AAF listener numbers the stream name ` <k>` for listener k, and a declared stream name that the number would push past the 64-octet field is refused. A name for a source row 9 does not emit is refused (`_load_names`, line 3792). 6.2.2.8-excluded, so it moves no hash-derived id | 1722.1 7.2.9, 6.2.2.8 | AEM (the overlay's `clock_sources` names, `aem_specs.py` line 263) |
| 10 | `clocking.default_source` | nothing beyond validation (it must name a member of row 9) and the plan (line 4643). The CLOCK_DOMAIN `clock_source_index` reset is index 0 of row 9's set whatever this says (`aem_assemble.py` line 227) | 1722.1 7.2.32; Milan 5.3.11.1 | check, plan |
| 11 | `clocking.crf_sink` | CRF STREAM_INPUT (appended after the AAF listeners) + its INPUT_STREAM CLOCK_SOURCE (index 1 on every shipping shape, `AEM_CRF_CLKSRC_C`, by row 9's class order; the per-AAF-listener sources follow it since #629); the ADP sink count and MEDIA_CLOCK_SINK capability in the shape header (`adp_shape`, lines 2303 to 2309: `ADP_LISTENER_SINK_C`, `ADP_LISTENER_CAPS_C`), which sizes the processor's ACMP sink contexts. `KL_crf_rx` itself is instantiated whatever this says (`milan_datapath.sv` line 5132): no argv flag carries the key. This key and row 9's `crf` member must AGREE: either declared without the other is a `ConfigError` (`_load_clocking`, lines 3362 and 3372; #389) | Milan 7.2.2; 1722.1 7.2.9.2 | AEM (`aem_specs.py` line 210); shape |
| 12 | `clocking.crf_format` | CRF STREAM_INPUT `formats` entry (48 kHz base, 1 ts/PDU, interval 96); part of the model hash | Milan 7.3.2 | AEM (`aem_specs.py` line 239) |
| 13 | `clocking.audio_pll_hz` | the **AES3/S-PDIF serial-clock reference**, and nothing else in the gateware: the transport's serial clock must be an integer divide of it or the shape is refused (`_load_interface`, line 3829). It does NOT drive the audio MMCM, whose two-stage integer plan is fixed and silicon-proven (`milan_soc.py` lines 256 to 327), and re-rating that plan is roadmap item 6. So since #399 the key cannot DISAGREE with the fabric either: `_load_clocking` (line 3575) refuses any value other than the rate it reads out of `milan_soc.py` `AUDIO_CLK_HZ` (line 107), and the build plan carries an explicit item-6 mark stating both halves. No argv flag carries it | - | check (refused unless it is the rate the fabric produces), plan (explicit item-6 mark) |
| 14 | `audio_interface.kind` | ser/des RTL family + params (`i2s_philips` = default front-end; `tdmN` -> `--audio-interface` (line 4047) -> `AUDIO_IF_SLOTS_P` / `KL_tdm_capture`; `aes3`/`spdif` -> `KL_aes3_rx`/`KL_aes3_tx` `CONSUMER_P`, SoC plumbing planned: the build plan's item-4 mark, `_marks_interface` line 3841, which no tracked config triggers); the cluster name label (D10); part of the model hash; planned: JACK_IN/OUT `jack_type`, EXTERNAL_PORT_IN/OUT, AUDIO_UNIT ext-port counts (D5; the mark is this page's and D5's, the build plan carries none for them) | 1722.1 7.2.7 (Table 7-12), 7.2.14, 7.2.3 | SoC (`milan_soc.py` line 832); AEM: the cluster name label reaches the overlay's `audio_clusters` list (`_ClusterNaming`, line 1504; `aem_specs.py` lines 268 and 272); check (gate 24a, `test_builder.py` line 15178) for the overlay's `physical_binding` entry (line 4402), which no consumer opens; the JACK/EXTERNAL_PORT descriptors are planned (D5, no build-plan mark) |
| 15 | `audio_interface.word_length_bits` | the sample's VALID bits, which is not the slot they ride in. For the AES3 family it IS the transport's `WORD_BITS_P` (`emit_interface_params`, line 2841: plan and gate 21a only, the SoC plumbing is planned). For the TDM and I2S families `24` means 24 valid bits MSB-aligned in a 32-bclk slot (24-in-32): the SLOT width is `tdm_slot_bits` (line 909, the one place that rule is written), which emits `--audio-word-bits` off the SoC default and lands as `p_AUDIO_IF_WORD_BITS_P` (`milan_soc.py` line 1010) on `milan_datapath` line 149, from there the `KL_tdm_capture[_master]` `WORD_BITS_P` and the same bclk arithmetic as row 7. The front-ends take the top 24 bits of the slot onto a 24-bit pair bus, so a declaration at or under that width is carried without loss and one above it is TRUNCATED; `_marks_word_length` (line 4071) states which of the two this config gets. Part of the model hash (line 3044) | 1722 7.3.4 | SoC (`milan_soc.py` line 1010; `milan_datapath.sv` line 149); check (the family's range), plan (the valid-bit mark) |
| 16 | `audio_interface.cluster_mapping.policy`; a legacy `audio_interface.cluster_mapping.rule` key is refused | AUDIO_CLUSTER + AUDIO_MAP generation policy (D2). Schema 1.1 name; `endstation_builder.py` raises `ConfigError` on `rule` rather than accepting it (line 3580). Three policies: `cluster-per-stream-channel`, `cap-at-interface`, `role-pools` (D8) | 1722.1 7.2.16, 7.2.19; Milan 5.3.9.1/5.3.10.1 | AEM (`cluster_layout`, line 1409; overlay `cluster_policy`) |
| 16a | `audio_interface.physical_channels.{capture,render}` | the cluster ROLE split: channels the BOARD actually routes, per direction (default = the interface family width; `_cluster_widths`, line 1253, into the `physical` pool of `_role_pool`, line 1286). Clusters past it are `virtual` under the legacy policies and simply absent under `role-pools`. **0 is legal and load-bearing**: the AX7101 routes none | - (platform truth; the wire-truth 1-to-1 rule) | AEM: each port's `clusters` count and `pool` segments carry the split (`aem_specs.py` lines 250, 255 and 142), as does the `audio_clusters` list (lines 268 and 272); check (gate 24a, `test_builder.py` line 15178) for the overlay's `physical_binding` entry (line 4402), which no consumer opens; plan (line 4717) |
| 16b | `audio_interface.cluster_mapping.pools.{pilot,loopback}` | D8 role pools, read ONLY by `role-pools` (declaring them under another policy is a `ConfigError`). Widths become the port's cluster block (`_role_pool`, line 1286; `cluster_layout`, line 1409); `pilot`/`loopback` are talker-port-only. The static AUDIO_MAP is written against the first backed segment in `physical`, `loopback`, `pilot`, `virtual` order; part of the model hash (line 3088) | 1722.1 7.2.13, 7.2.16, 7.2.19 | AEM: each port's `clusters` count and `pool` segments carry the widths (`aem_specs.py` lines 250, 255 and 142), as does the `audio_clusters` list (lines 268 and 272); scratch for the overlay's `cluster_pools` entry (line 4396), which nothing reads |
| 16c | cluster ROLE (derived, D10) | AUDIO_CLUSTER `object_name`: `I2S Out 0` / `TDM16 In 3` / `Virtual Out 5` / `Pilot Tone` / `Loopback S3 ch 1`. **Excluded from the model hash**: 6.2.2.8 lists `object_name` among the fields that do not constitute model structure, so a rename never moves `entity_model_id` | 1722.1 7.2.16, 6.2.2.8 | AEM |
| 16d | `audio_interface.cluster_mapping.fabric.loopback_lane` | `--loopback-lane` (line 4069) -> `milan_datapath` `LOOPBACK_P` (`milan_soc.py` line 917), the rx -> talker LOOP bucket; and the overlay `cluster_fabric` word that decides whether a loopback cluster may be the power-on source (`aem_specs.py` line 139). One declaration, so the map cannot name a lane the bitstream lacks (gate 23e) | - | SoC; AEM |
| 16f | `audio_interface.cluster_mapping.render_ports` | Which STREAM_PORT_INPUTs own the `physical` render channels under `role-pools` (#584): `every` (D8, the default) gives each input port its own copy; `first` binds every physical render channel to STREAM_PORT_INPUT 0's clusters, in order, so each render key is the projection of one cluster, and a port they do not reach owns one `unrouted` cluster. Read only by `role-pools` (a `ConfigError` under another policy); hashed into `entity_model_id` only when declared | Milan v1.2 5.3.3.8; 1722.1 7.2.19, 6.2.2.8 | AEM, `ADP_DMAP_IN_RPHYS_C` |
| 16e | `audio_interface.channel_names` | AUDIO_CLUSTER `object_name` for channel k of every port (`_ClusterNaming`, line 1507); 6.2.2.8-excluded, so names never move a hash-derived id | 1722.1 7.2.16, 6.2.2.8 | AEM (`aem_specs.py` lines 267 to 272) |
| 16g | `audio_interface.cluster_mapping.fabric.input_loopback_lane` | Default-off boolean; `--input-loopback-lane` -> `milan_datapath.INPUT_LOOPBACK_P`. Adds independent input destinations and buffered source bucket 6: 8 physical plus 8 loop destinations at 1x1, or 1 physical plus 63 loop destinations at 8x8. Synchronous reads add one media frame; invalid or absent data produces silence. See [input-mapped loopback](design/INPUT_MAPPED_LOOPBACK.md) | Milan v1.2 5.3.3.8; 1722.1 7.2.19 | SoC; AEM; shape |
| 17 | `streams.listeners[].channels` | STREAM_INPUT default `current_format` channel count (= wire `channels_per_frame`); the stream count behind `--num-streams` (line 4038) | 1722.1 7.2.6; 1722 7.3.3; Milan 6.4 | AEM (`aem_specs.py` line 236); SoC (`milan_soc.py` line 831) |
| 17a | `streams.listeners[].name` / `streams.talkers[].name` | STREAM_INPUT / STREAM_OUTPUT `object_name` (default `Stream In k` / `Stream Out k`, line 1221); the `lwsrp_table.json` row names; 6.2.2.8-excluded | 1722.1 7.2.6, 6.2.2.8 | AEM (`aem_assemble.py` lines 210 and 220) |
| 18 | `streams.listeners[].formats` | STREAM_INPUT `formats` list. **Optional, and states the CURRENT format only** (`formats[0]`; defaults to the Base format for row 17's `channels` at `clocking.sampling_rate_hz`). Milan 6.4's family is DERIVED after it by `base_format_complete()` as one ut string per advertised rate, never enumerated per config: a hand-written ut entry is now a `ConfigError`, and so is a ut entry at `formats[0]` (1722 I.2.4 forbids ut in `current_format`) | 1722.1 7.2.6; Milan 5.3.8.1, 6.2, 6.4, 6.5; 1722 I.2.4 | AEM (`aem_specs.py` line 236) |
| 19 | `streams.listeners[].buffer_length_ns` | STREAM_INPUT `buffer_length` (ns, MAC ingress buffer); part of the model hash | 1722.1 7.2.6 (Table 7-8) | AEM (`aem_specs.py` line 238) |
| 19a | `streams.talkers[].buffer_length_ns` | nothing: `_streams` reads it for both directions (line 1224), but only STREAM_INPUT carries the field, so a talker's value is dropped by `_overlay_streams` (line 4205) and by the model hash (line 3062) | 1722.1 7.2.6 (an input-only field) | scratch |
| 20 | `streams.listeners[].clusters` | input AUDIO_CLUSTERs (mono MBLA) + STREAM_PORT_INPUT `number_of_clusters`/`base_cluster` + identity AUDIO_MAP (D1/D2) | 1722.1 7.2.13, 7.2.16, 7.2.19 | AEM |
| 20a | `streams.listeners[].map_mode` / `streams.talkers[].map_mode` and `streams.listeners[].map_page` / `streams.talkers[].map_page` | a dynamic port drops its AUDIO_MAP (7.2.13 `number_of_maps` = 0) and the overlay port carries `map_mode`/`map_page` (line 4324); the shape header's dynamic-map geometry (`ADP_DMAP_IN_*` / `ADP_DMAP_OUT_*`, lines 2581 to 2627) sizes the map engine in `KL_chan_maps.sv`, through its parameters. Every listener is dynamic (Milan 5.3.3.9: `static` is refused, line 1204); talkers are all-static or all-dynamic (line 3639); `map_page` needs `dynamic` (line 1216) | 1722.1 7.2.13, 7.2.19; Milan 5.3.3.9, 5.4.2.26-28 | AEM (`aem_specs.py` line 254); shape |
| 21 | `streams.talkers[].channels` | STREAM_OUTPUT `current_format` = framer wire truth (D3); `--talker-wire-chans` above the 2-channel default (`framer_wire_channels`, line 4054) and the shape header's `TALKER_WIRE_CHANS_C` (line 2651) | 1722.1 7.2.6, 7.4.10.2; Milan 5.3.7.1; 1722 7.3.3 | AEM (`aem_specs.py` line 241); SoC (`milan_soc.py` line 909); [`scripts/check_wire_accountability.py`](../scripts/check_wire_accountability.py) |
| 22 | `streams.talkers[].formats` | STREAM_OUTPUT `formats` list. Optional, defaults to the Base format for row 21's `channels` at `clocking.sampling_rate_hz`. **No family completion**: Milan 6.3 is the whole of a Base Talker's obligation and ends "may advertise any Base Format that is reasonable for its functionality"; 6.4's SHALL is Stream Inputs only. A talker cannot honour a wider claim because it emits one width, and `SET_STREAM_FORMAT` (served since 0x0053) admits only the talker's own declared shape for outputs | 1722.1 7.2.6; Milan 6.3 | AEM (`aem_specs.py` line 241) |
| 22a | `streams.talkers[].presentation_time_offset_ns` / `clocking.crf_output.presentation_time_offset_ns` | Omitted or explicit `2000000` only. Every declared output, including CRF, gets its indexed `ADP_STROUT_PRES_NS_C` factory row. Legal runtime SET_STREAM_INFO overrides its own valid row; GET_STREAM_INFO and transmitted timestamps consume that fold. No listener timing-acceptance window is introduced. | Milan v1.2 5.3.7.6, 5.4.2.9/.10 | generated shape; datapath timestamp and GET consumers |
| 22b | `streams.listeners[].presentation_time_offset_ns` | Refused: presentation offsets belong to Stream Outputs. This key cannot configure listener payload acceptance. | Milan v1.2 5.3.7.6 | validator refusal |
| 23 | `streams.talkers[].clusters` | output AUDIO_CLUSTERs + STREAM_PORT_OUTPUT bases + AUDIO_MAP (D1/D3) | 1722.1 7.2.13, 7.2.16, 7.2.19; Milan 5.3.9.1 | AEM |
| 24 | `len(listeners)` / `len(talkers)` (derived) | CONFIGURATION `descriptor_counts`; ADPDU `talker_stream_sources` / `listener_stream_sinks` (honest counts) in the overlay `adp` block and the shape header's `ADP_TALKER_SRC_C` / `ADP_LISTENER_SINK_C` (the RO `0x618`/`0x61C` words) | 1722.1 7.2.2, 6.2.2.10, 6.2.2.12 | AEM; shape; [`scripts/check_entity_shape.py`](../scripts/check_entity_shape.py) |
| 25 | stream count (NxN shapes, derived) | per-stream contexts: the protocol processor's ACMP source/sink arrays (`ACMP_SRC_C` / `ACMP_SINKS_C`, `milan_datapath.sv` lines 1354 and 1377) and its SRP attribute rows are sized from row 24's shape header; `--num-streams` sizes this fabric's MAAP and monitor contexts. The lwSRP applicant that took the engine table is deleted (section 1), so the emitted `lwsrp_table.json` `module_params` describe no elaborated engine. Above one AAF stream per direction the count is *planned*: the build plan marks it `planned (item 5 - NxN AAF streams)` whenever a direction declares more streams than `RTL_TODAY` holds (one AAF listener and one talker, line 219; `_marks_streams`, lines 3773 to 3785), and its note names the per-stream ACMP/MAAP/monitor contexts as what rides with item 5; the three NxN configs validate and build under that mark | Q 35.2.7 | shape; SoC; plan (item 5 above 1x1) |
| 26 | whole config (stream/cluster/L2 counts, derived) | build-plan `## Resource estimate`: LUT/FF/BRAM36/DSP vs xc7a100t + OK/TIGHT/OVER verdict (cost table calibrated from the real mf48 place report; NxN rows UPPER BOUND; recipe in [sw/builder/README-parameters.md](../sw/builder/README-parameters.md)) | - (engineering budget; area-70 directive) | plan |
| 27 | `clocking.crf_output.enabled` / `clocking.crf_output.format` | CRF STREAM_OUTPUT appended after the AAF talkers (mirrors the CRF sink: no STREAM_PORT/cluster/map, it carries no audio); `stream_flags` = CLOCK_SYNC_SOURCE\|CLASS_A (0x0003); domain wiring = the STREAM descriptor's own `clock_domain_index` 0 (7.2.9.2 defines no OUTPUT_STREAM CLOCK_SOURCE type, so the CLOCK_SOURCE/CLOCK_DOMAIN sets are unchanged); ADPDU `talker_stream_sources` +1 and MEDIA_CLOCK_SOURCE in the shape header (`adp_shape`, lines 2302 to 2307); both keys join the model hash. No argv flag carries the key: the overlay's CRF STREAM_OUTPUT becomes `MILAN_CRF_TX_CTRL_BOOT` (`boot_policy.py` line 57), which the firmware writes to `CRFT_CTRL` (`milan_baremetal.c` line 1005): `0x3`, talker enable and class-A declare, when the output is declared, and `0x0` when it is not, so an undeclared output is neither transmitted nor declared (#398). The model half is live and the provisioning half is *planned*: the build plan marks the output `planned (item 5 - NxN AAF streams)` on every config that enables it (`_marks_streams`, lines 3788 to 3795: the CRF STREAM_OUTPUT is advertised and the fabric talker `KL_crf_tx` exists; the stream's provisioning and its ACMP talker context ride with the item-5 NxN integration). **RULE ENFORCED**: >=2 AAF listener streams reject without it, citing Milan 7.2.3 | Milan 7.2.3, 7.3.2 (format 0x041060010000BB80), 7.3.3 (Class A); 1722.1 7.2.6, 7.2.6.1, 7.2.9.2, 7.2.32 | AEM (`aem_specs.py` line 243); shape; fw (`CRFT_CTRL`); plan (item 5, the provisioning half) |
| 28 | `board.features.{media_clock_servo,latency_taps,maap,i2s_playback,rx_mac_filter,render_lpf,datapath_probes}` (the seven tier-1 prune blocks) | ELABORATION-TIME prune of `KL_mmcm_drp_servo` / `KL_aaf_latency_taps` / `KL_maap` / `KL_i2s_playback` / `rx_mac_filter`+`tcam` / `KL_pcm_lpf` / the APRB+PBK probe groups via the `milan_datapath` parameters `MCSERVO_P` `LTAP_P` `MAAP_P` `I2SPB_P` `RXFILT_P` `LPF_P` `DPROBES_P` and the matching `milan_soc.py --no-*` flags (`OPTIONAL_BLOCKS`, line 352; `emit_board_opts`, line 4014). **Every tier-1 prune key defaults to `true` = PRESENT**, so a config that omits those keys keeps those blocks. `validate_features()` (line 2901) REFUSES a config that prunes a block another element still needs (servo vs non-internal `media_clock_sources`, MAAP vs any declared talker, playback vs `i2s_philips`, LPF kept with its only consumer pruned). Worth ~4.5 k LUT as a **yosys estimate**: recipe, per-block terms and re-measurement obligations in [docs/design/AREA_BUDGET.md](design/AREA_BUDGET.md#tier-1---implemented-optional-fabric-blocks) | - (engineering budget; area-70 directive) | SoC (gates 23d and 23f prove flag -> `Instance()` parameter), plan |
| 29 | `board.features.fabric_gptp` | Product ownership option, separate from row 28's seven prunes. It defaults `true`, requires `gptp:` (rows 31 to 33), emits `--fabric-gptp` (line 4072) and `gptp_ucode.hex`, and makes the integrated engine the sole product gPTP/publication owner. `false` is refused outright (line 3725); direct option OFF is verification-only hardware and never a configuration or deployable artifact | Milan v1.2 / 802.1AS ownership; #114/#116 | SoC, plan |
| 30 | `platform.rx_address_filter` | Only `promiscuous`, also the omitted default. `hardware` is refused with migration guidance. `boot_policy.fabric_constants()` generates `MILAN_TCAM_CTRL_BOOT=1` and `MILAN_MAC_CTRL_SET=8`; firmware writes the TCAM bypass explicitly and retains all-multicast. Reset and boot accept station/foreign unicast, broadcast and unregistered multicast. `board.features.rx_mac_filter` independently owns hardware presence. The AVTP listener tap precedes this filter. | REQ-MAC-02, REQ-CLS-03 | firmware boot; post-filter integration test |
| 31 | `gptp.priority1` | the fabric engine's `priority1`: `gen_gptp_ucode.py --p1` (`build()`, line 4916) into `gptp_ucode.hex`, the microcode ROM `milan_soc.py` hands to `milan_datapath` as `GPTP_UCODE_HEX_P` (line 842); AVB_INTERFACE `priority1` (`aem_descriptors.py` line 315); part of the model hash (line 3086) | 1722.1 7.2.8; 802.1AS-2011 8.6.2.1 | SoC; AEM |
| 31a | `gptp.clock_accuracy` | the fabric engine's clockAccuracy: `gen_gptp_ucode.py --clock-accuracy` (FPGA-gPTP #100), passed by `gptp_ucode_args()` into `gptp_ucode.hex`; AVB_INTERFACE `clock_accuracy`; part of the model hash. A board states its own value (#843): the AX7101 configs `0x22`, the Arty configs `0xFE`. An omitted key is `0xFE`, as 802.1AS-2011 8.6.2.3 b) sets for an unknown accuracy. A value outside IEEE 1588-2008 Table 6's `0x20` to `0x31` and `0xFE` is refused (`_gptp_clock_accuracy_key`) | 1722.1 7.2.8; 802.1AS-2011 8.6.2.3; IEEE 1588-2008 7.6.2.5 | SoC; AEM; check |
| 32 | `gptp.{priority2,clock_class,offset_scaled_log_variance,log_sync_interval,log_announce_interval,log_pdelay_interval}` | AVB_INTERFACE clock attributes (`aem_descriptors.py` lines 315 to 324). The fabric engine announces these from constants in `gptp-processor/hdl/ucode/gen_gptp_ucode.py`; the builder parses them (`gptp_engine_pins`, line 3137) and REFUSES a config stating any other value (`_gp_pinned`, line 3455), so the descriptor is the wire dataset. Declaring them is optional | 1722.1 7.2.8; 802.1AS-2011 8.6.2 | AEM; check |
| 33 | `gptp.domain` | AVB_INTERFACE `domain_number`; the ONLY legal value is 0 (`_gp_domain`, line 3408: Milan v1.2 section 2 pins 802.1AS-2011, whose 8.1 fixes the domain number) | 1722.1 7.2.8; 802.1AS-2011 8.1 | AEM (`aem_descriptors.py` line 320); check |
| 33d | `gptp.{ingress_latency_ns,egress_latency_ns}` | The board's own timestamp latency corrections, nanoseconds, and the fabric gPTP plane is their ONLY consumer: it SUBTRACTS the ingress value from every arrival stamp and ADDS the egress value to every reconstructed launch (`milan_datapath` `GPTP_INGRESS_LAT_NS_P` / `GPTP_EGRESS_LAT_NS_P`, reached through `--gptp-ingress-lat-ns` / `--gptp-egress-lat-ns`). BOTH KEYS ARE REQUIRED for every board (`_gp_lat`): a generated default would hide an unmeasured board behind a number nobody took, so a board that needs none states `0` and says why. Range 0 to 65535, the width of the read-only publication at CSR `0x7F0`. A flag is emitted only for a NON-ZERO value, so a board applying no correction keeps a byte-identical argv and generated top `.v`. NOT part of the model hash: they change a timestamp, not a descriptor, and 1722.1 6.2.2.8 ties the id to the data model's structure. `PTP_INGRESS_LAT` / `PTP_EGRESS_LAT` (`0x540`/`0x544`) stay inert scratch with no timestamp consumer | 802.1AS-2011 8.4.3 / 11.1.2 (ingressLatency, egressLatency); #358, #64 | SoC; [gPTP plane](design/GPTP_PLANE.md) |
| 33e | `gptp.{ingress_latency_100m_ns,egress_latency_100m_ns}` | The board's timestamp latency corrections while its MAC runs MII at 100 Mb/s (#1032), nanoseconds, with the same single consumer and sign rules as row 33d (`milan_datapath` `GPTP_INGRESS_LAT_MII_NS_P` / `GPTP_EGRESS_LAT_MII_NS_P`, reached through `--gptp-ingress-lat-mii-ns` / `--gptp-egress-lat-mii-ns`). `mii_latency_pair` decides from the board's MAC: only the deferred GMII/MII live switch (`GPTP_MII_SWITCH_P` in its PHY model's launch shape, `milan_soc.py`'s `gmii_mii`, #1058) applies the pair, and only a build with the builder's `--experimental-mii-live-switch` builds it. Such a build MUST state both keys, since a default zero would look like a measured one. A shipping build of a board that has that switch binds neither key, keeping them for it; a board without it is refused either key, since nothing would ever apply it. Each flag is emitted only for a non-zero value, as row 33d's. Range 0 to 65535: `GPTP_LAT` (`0x7F0`) reads the pair in force, so at 100 Mb/s it reads this pair. NOT part of the model hash, for row 33d's reason. The AX7101's 1702 / 568 ns and their derivation are in the gPTP plane document | 802.1AS-2011 8.4.3 / 11.1.2 (ingressLatency, egressLatency); #1032 | SoC; [gPTP plane](design/GPTP_PLANE.md#one-bus-at-both-speeds) |
| 33a | AVB_INTERFACE interface_flags (generator-owned, no key) | `0x0007`, the gPTP-grandmaster, gPTP and SRP support bits, written by `d_avb_interface` (`avdecc/aem_descriptors.py` line 333). Owner: the generator, because every product build has all three and no config can remove one: `board.features.fabric_gptp: false` is refused (row 29), so the fabric gPTP engine, which runs the BMCA and takes the grandmaster role when its vector is best, is in every build; and `protocol_processor_top.sv` instantiates `KL_srp_top` unconditionally (line 2111) | 1722.1 7.2.8 | AEM |
| 33b | AVB_INTERFACE port_number (generator-owned, no key) | the fabric gPTP engine's `OUR_PORTNUM_C` (`1` today), parsed from `gptp-processor/hdl/ucode/gen_gptp_ucode.py` by `gptp_engine_port_number` (`sw/builder/endstation_builder.py`), carried in the resolved `gptp:` dataset and written by `d_avb_interface` (`avdecc/aem_descriptors.py`). Owner: the generator, because the entity has exactly one port: CONFIGURATION `descriptor_counts` carries `(AVB_INTERFACE, 1)` (`d_configuration`), so no config selects among interfaces, but the number is DERIVED, not chosen. It read `0` until #462 while the engine announced `1` in every sourcePortIdentity, so a controller correlating this descriptor with the gPTP port identity read two numbers for one port; a second literal here would drift again on a submodule bump, which is why gate 37 parses the engine itself rather than asking the builder | 1722.1 7.2.8 | AEM |
| 33c | CONTROL (IDENTIFY) reset_time (generator-owned, no key) | `0` (NO AUTOMATIC RESET), written by `d_control_identify` with the rest of the IDENTIFY CONTROL (`avdecc/aem_descriptors.py`). Owner: the generator, because the Identify control is fixed by the model rather than configured: its value is volatile and 0 after reset (Milan 5.3.12), and the processor keeps whatever `SET_CONTROL` last wrote, with no timer that clears it. It declared `3` until #463, which under 7.2.22 promises a return to the default after 3 ms and is behaviour this entity does not have; no clause requires it, since 5.3.12's reset is a power cycle rather than a countdown and 5.4.2.17/.18 ask for the two commands and no expiry. Gate 37 reads the emitted field | 1722.1 7.2.22; Milan 5.3.12, 5.4.2.17/.18 | AEM |
| 34 | `soc.{cpu,cpu_count,software_profile,xlen,full,timing_opt,scala_args}` | `--cpu`, `--cpu-count`, `--software-profile`, `--xlen`, `--full`, `--timing-opt`, `--scala-args=` (`emit_soc_argv`, lines 4087 to 4099). Only the product profile is accepted (`_load_soc`, line 3657: VexiiRiscv, one RV32 hart, bare metal, `full: true`; the accepted values are in [README-parameters.md](../sw/builder/README-parameters.md#product-profile)). The Milan clock is fixed to `CPU_HZ` in [recipe.py](../tb/verilator/nvm_capture_cpu/recipe.py); divergent values refuse | - | SoC (`milan_soc.py` lines 3450 to 3481 and 3525) |
| 34a | `control.placement` | the control placement (#665), the `control` mapping's one key: absent or `all-fabric` emits nothing new; `split` adds `--ctrl-mailbox --ctrl-firmware sw/builder/out/<name>/ctrl_app.elf` to the design argv and `CTRL_SPLIT_P` = 1 to `datapath_params()` (`_load_control`, `emit_soc_argv`). Another value, another key or a key that is not a mapping refuses (gate 23n). The split recipe, `--placement split` (`with_placement`), builds a shipped config at either placement without editing it: its loaded config is the one the same file stating the key gives, the two placements' shape artifacts are byte for byte equal but for the ENTITY's `firmware_version` (2.96.0 all-fabric, 3.96.0 split since the flip, #665 S13), and it writes no tracked file, refusing `--write-rtl` and `--write-fragment` (gate 23o). The AX7101 configs state `split` since the flip; the rest state none (gate 23n) | - | gateware ([the placement switch](design/MAILBOX_SPLIT.md#the-placement-switch)) |
| 35 | `srp.sr_class` | Only `A`: fixed-profile validation. The emitted PriorityAndRank reaches a legacy CSR output without a datapath consumer. The processor owns live class constants. | Milan v1.2 4.2.7.2.1, 4.3.3.2 | validator; explicit legacy publication |
| 36 | `srp.vid` | Only startup/default `2`. Generates `LWSRP_VID_RST_C`, `MILAN_SR_VID`, `MILAN_AAF_CTRL_BOOT` and `ADP_SRP_DOM_DEF_VID_C`. The last binds `milan_datapath` -> `KL_pp_shadow.SRP_DOM_DEF_VID_P` -> `protocol_processor_top.SRP_DOM_DEF_VID_P` -> `KL_srp_top.DOM_DEF_VID_P`. Firmware provisions AAF/CRF defaults from the same declaration. Diagnostic RW registers remain separate; operational Domain adoption remains live. | Milan v1.2 4.2.7.2.1 | CSR reset; firmware boot; processor parameter |
| 37 | `srp.class_queue` | `LWSRP_CTRL[4:2]`, range-validated against the legacy queue geometry. Explicit ABI scratch: no live scheduling consumer. The queue chain is absent. | [Queue ownership](reference/EGRESS_QUEUE_MAP.md) | legacy scratch |
| 38 | `srp.enable_at_reset` / `srp.talker_declare_at_reset` | `LWSRP_CTRL[0]` / `[1]`: live cold-reset admission controls. Datapath AAF/CRF admission consumes them. Firmware ORs both bits on for normal boot. Neither bit enables the processor SRP engine. | Milan v1.2 5.3.7.3 | live reset controls; firmware OR-3 boot policy |
| 39 | `srp.stream_dmac_base` | Numeric values feed the legacy `LWSRP_DMAC_LO/HI` scratch words and unused table addresses. `maap` names live allocation but does not make numeric values an alternative allocator. Every declared talker requires `board.features.maap`; numeric scratch never permits its removal. | Milan v1.2 4.3.3.1, 4.3.5.1 | legacy scratch/table; MAAP presence validation |
| 40 | `srp.accumulated_latency_ns` | `LWSRP_LATENCY_RST_C` resets live CSR `0x6A0`; the datapath binds its value to processor `cfg_acc_lat_ns_i`. | IEEE 802.1Q 35.2.2.8.6 | live CSR |
| 41 | `srp.bandwidth_limit_pct` | Integer `1..75`: build-time budget refusal over derived AAF/CRF wire slopes. Lower values tighten build policy; they do not change the processor admission ceiling. | IEEE 802.1Q 34.3.1 | build validator; plan |
| 42 | `srp.timers_ms.{join,leave,leaveall}` | Fixed-profile assertions `200`, `5000`, `10000` ms respectively. Other values refuse. `leaveall` states the lower bound of the randomized 10-15 s interval, not a routed timer. Gate 40 checks donor timer constants and PRNG bounds. Emitted legacy table fields have no live timer consumer. | Milan v1.2 4.2.7.1.1 Table 4.3 | fixed-profile validator; legacy publication |
| 43 | `srp.tspec.policy` | Only `derived`; `pinned` refuses. The builder budgets wire geometry; the processor independently derives live wire TSpec. | Milan v1.2 4.3.3.2 Table 4.4 | build validator |
| 43a | `srp.tspec.interval_frames` | Only `1`, matching the fixed wire TSpec. Other values refuse. | Milan v1.2 4.3.3.2 Table 4.4 | fixed-profile validator |
| 43b | `srp.tspec.max_frame_bytes` | Validated 16-bit legacy `LWSRP_TSPEC` scratch field. Under derived policy it changes neither wire TSpec nor the build budget. | [Register map](reference/REGISTER_MAP.md) | explicit legacy scratch |
| 44 | `srp.rtl_table` | Boolean builder-publication ownership: the selected config writes `hdl/common/csr/gen/lwsrp_csr_defaults.svh`. Gate 20a checks tracked header equality and consumption. | Builder artifact ownership | live builder switch |
| 45 | `model_lint_waivers` | Passed through unread: the overlay's `model_lint_waivers`, then the kl-aem-image document's `lint_waivers`. The protocol processor's `gen_desc_image.build()` validates each one (one lint check on one descriptor scope, with a reason naming its tracking issue), lists it in the layout report (`aem_desc.map`) and refuses it once stale. No tracked configuration declares one: the 8x8's L1 waiver went when each of its STREAM_PORT_INPUTs gained a cluster (#584). | protocol-processor docs/architecture/07 section 3.1 (model lint) | packer lint; `aem_desc.map` |

72 rows. Three rows carry *planned* marks, and a config validates and builds
under each rather than erroring: row 14's JACK/EXTERNAL_PORT descriptors
(the AEM half, D5), row 25's stream count above one AAF stream per
direction and row 27's provisioning half. The build plan's marks live in
`rtl_capability_marks` (`endstation_builder.py` line 3975, the six
`_marks_*` functions from line 3769). It marks rows 25 and 27 `planned
(item 5 - NxN AAF streams)` (`_marks_streams`, lines 3773 to 3795: the
stream counts of the three NxN configs, and the CRF media-clock output on
the four configs that enable it). Its other *planned* mark on a tracked config,
`planned (item 8 - D7 target-keyed dynamic maps)` for the D8 Pilot fan-out
(`_marks_cluster_pools`, lines 3865 to 3873, on the two `role-pools`
configs), is the fan-out limit the D8 status block records in section 2,
not an artifact of a row here. It carries no mark for row 14's descriptors,
whose mark is this page's and D5's; row 14's AES3/S-PDIF plumbing clause is
`_marks_interface`'s item-4 mark, which no tracked config triggers.

## 4. What the 8x8 shape adds (`endstation_ax7101_8x8.yaml`)

Descriptor growth under D1–D3, relative to today's 1(+CRF)x1 model
(counts per 1722.1 7.2.2 CONFIGURATION `descriptor_counts`):

| Descriptor | today | 8x8 | clause driving the count |
|------------|-------|-----|--------------------------|
| STREAM_INPUT | 2 (1 AAF + CRF) | 9 (8 AAF + CRF) | 1722.1 7.2.6; Milan 7.2.2 (CRF input stays mandatory) |
| STREAM_OUTPUT | 1 | 9 (8 AAF + CRF output) | 1722.1 7.2.6; Milan 7.2.3 (>=2 AAF inputs => CRF Media Clock Output) |
| STREAM_PORT_INPUT / _OUTPUT | 1 / 1 | 8 / 8 (D1: one per AAF stream; CRF gets none) | 1722.1 7.2.13 |
| AUDIO_CLUSTER | 16 (8 in + 8 out) | 80 (`role-pools`, D8; one per input port, #584) | 1722.1 7.2.16; Milan 5.3.3.8, 6.4 |
| AUDIO_MAP | 1 | 0 (all ports dynamic) | 1722.1 7.2.19; Milan 5.3.3.9 |
| CLOCK_SOURCE | 3 (internal + CRF + 1 AAF listener) | 10 (internal + CRF + 8 AAF listeners, #629) | 1722.1 7.2.9.2; Milan 5.3.3.6 |
| ADP `talker_stream_sources` / `listener_stream_sinks` | 1 / 2 | 9 / 9 (CRF output counted) | 1722.1 6.2.2.10 / 6.2.2.12 |

Unchanged: ENTITY, CONFIGURATION, AUDIO_UNIT (still one clock domain,
1722.1 7.2.3), AVB_INTERFACE, CLOCK_DOMAIN, CONTROL, LOCALE, STRINGS.

> The tracked `endstation_ax7101_8x8.yaml` selects **`role-pools`** (D8), so
> the overlay it emits carries **80** clusters (8 input ports × 1: port 0's
> first TDM render channel and seven `unrouted`; 8 output ports × 1 `pilot` +
> 8 `loopback`; no capture cluster). All listener and talker ports are dynamic
> and therefore emit no AUDIO_MAP descriptors. See the shapes table in
> section 1 and the D8 status block.

**Milan obligation triggered by the shape.** With two
or more AAF Media Inputs, Milan 7.2.3 makes a **CRF Media Clock Output**
mandatory (7.2.2 already mandates the CRF input, which we have).

The builder now ENFORCES the rule (`clocking.crf_output`, mapping row 27:
a >=2-AAF-listener config without it is a validation error citing 7.2.3)
and the overlay/`gen_aem_store.py` advertise the CRF STREAM_OUTPUT
(Milan 7.3.2 format `0x041060010000BB80`, `clock_domain_index` 0,
CLOCK_SYNC_SOURCE|CLASS_A, no audio port, mirroring the CRF sink; counts
above include it).

**The saved-state NAME block bounds the model.** Each writable name
(ENTITY's two, then one per other named descriptor) is one record in
`KL_nvm_backend`'s NAME block, record ids `0x80` to `0xFF`
([saved-state design, section 4.2](design/SAVED_STATE_FASTCONNECT.md)). The
builder reads that capacity, `N_NAME_MAX_C`, out of
[`hdl/milan/KL_nvm_backend.sv`](../hdl/milan/KL_nvm_backend.sv), the
declaration the backend's elaboration guard bounds `N_NAME_P` by, and refuses
a configuration whose model has more names before it writes anything, naming
both figures and the declaration (#652). Until then the guard was the first
refusal, at synthesis. The shipping 1x1 TDM8 base widened to eight 8-channel
streams each way has 235 names and is refused; `test_builder.py` gate 38 holds
the boundary at 128 accepted and 129 refused.

The model count is not a compliance verdict. The current root uses the
processor-owned ADP, ACMP, and SRP plane, while the media engines remain in
this fabric. Runtime gaps recorded in
[`MILAN_V12_AUDIT_2026-08-16.md`](testing/MILAN_V12_AUDIT_2026-08-16.md)
mostly stand, though CRF clock selection is consumed since #74 (its bench
probe stays open), and CRF Stream Input counter coverage is closed by #529.
Physical area, timing, and interoperability evidence also remain separate
release obligations in that audit.

## 5. Relation to the bench suite and the traceability matrix

The builder does not add new normative behavior — it *generates* the
artifacts whose behavior the existing rows already verify (AEM-1..8,
M-FMT-1/2, ADP-7 honest counts, M-AECP-4 static-maps posture).

Its own gates are:

- (a) the `test_builder.py` identity gate — today's config must reproduce
  the shipped ROM's descriptor counts and `sweep.sh`'s design argv
  byte-for-byte;
- (b) on migration, `gen_aem_store.py` consuming the overlay must keep the
  bench conformance suite green on the DUT with an unchanged
  entity_model_id for an unchanged model (D4).

> **What those gates prove (2026-08-16).** The argv leg keeps the gateware shape
> honest. The model and image gates cover descriptor structure, identity, and
> image/manifest pairing. `READ_DESCRIPTOR` wire coverage then proves the
> processor can serve the loaded image. Do not read a green builder run alone
> as controller-path evidence; the image-pair and root wire gates are the
> separate evidence that carries the model to a controller.

Any new descriptor content the NxN shapes introduce (per-stream
ports/maps, CRF output) gets new traceability rows before it gets RTL,
per the matrix's review workflow.

## 6. The descriptor-only host profile

`board.target: host` (#983) describes an end station this repository builds
no gateware for. It is a board that runs the split placement's control
firmware as a host program on the mailbox model
([`sw/firmware/ctrl/host/mbx_model.c`](../sw/firmware/ctrl/host/mbx_model.c)),
and its gPTP owner is that board's own PHC. The annotated example is
[`configs/host/endstation_host_example.yaml`](../configs/host/endstation_host_example.yaml).
It carries #983's first stream inventory: one 8-channel AAF input, the CRF
input an AAF talker requires (Milan v1.2 7.2.2) and one 8-channel AAF output.
It has no CRF output, because it has no second AAF input (7.2.3). ADP
advertises one source and two sinks.

**What it feeds.** The same generators an FPGA config feeds:
`emit_aem_overlay`, the AEM image (`_entity_model_image`, the protocol
processor's packer and its model lint), and the firmware's
[`adp_entity.py`](../sw/firmware/ctrl/adp/adp_entity.py) (the ADP fields),
[`aecp_entity.py`](../sw/firmware/ctrl/aecp/aecp_entity.py) (the image AECP
serves, its CRC and its storage sizes) and
[`srp_entity.py`](../sw/firmware/ctrl/srp/srp_entity.py) (the shape header).
`build()` refuses the profile by name: it writes no SoC argv, sweep fragment,
shape include, lwSRP table or gPTP microcode for it.

**What is unchanged.** Every entity, clocking, names, stream, format, SRP,
platform, cluster-layout and model-id check of section 3 runs on it, in the
same functions and with the same words. That includes the Milan v1.2 7.2.3
CRF output rule, the 5.3.3.6 INTERNAL source rule, the 5.3.3.4 format and
buffer rules, 6.4's derived format family, the 5.3.3.9 dynamic input maps,
the 802.1AS-2011 8.1 domain rule, the IEEE 1588-2008 Table 6 clockAccuracy
values, SRP's class A ceiling and the reserved model ids. The FPGA targets
keep every check they had. The one addition is row 5d: an FPGA target naming
`board.gptp_owner` is refused, so its gPTP owner stays the fabric plane
(#259).

**What differs.** These rows are the keys only the host profile reads, and
the shared keys whose rule differs there. Gate 41 holds this table to the
host loaders as gate 32 holds section 3 to the FPGA ones.

| # | Key | On the host profile | Why |
|---|---|---|---|
| H1 | `board.target` | `host`, outside `BOARDS` (`HOST_TARGET`) | no pin, clock or PHY table applies |
| H2 | `board.gptp_owner` | required; `host-phc` is the only value | the board's own PHC owns gPTP time |
| H3 | `board.constraints.link_mbps` | required, `100` or `1000` | SRP's class A ceiling (Milan v1.2 5.6); an FPGA board takes its rate from `BOARDS` |
| H4 | `board.constraints.num_queues` | optional, default `5`, as row 5c | it bounds `srp.class_queue` |
| H5 | `audio_interface.kind` | `usb_audio` alone (`HOST_INTERFACES`); its cluster label is `USB` | the board's media program's interface; the FPGA front-ends are refused there, and `usb_audio` is refused on an FPGA target |
| H6 | `audio_interface.channels` | required, 1 to 32 | a USB Audio Class 2 function's width is configured, not a bus width |
| H7 | `gptp.port_number` | required, 1 to 65534 | the port the board's gPTP program announces from; an FPGA target's is generator-owned (row 33b) |
| H8 | `gptp.{priority1,priority2,clock_class,clock_accuracy,offset_scaled_log_variance,log_sync_interval,log_announce_interval,log_pdelay_interval}` | each required | the dataset that program announces, which AVB_INTERFACE repeats (IEEE 1722.1-2021 7.2.8); no engine supplies a pin (rows 31 and 32) |
| H9 | `control.placement` | must be `split` | the host program is that firmware; `all-fabric` names the protocol processor |

The host profile refuses `board.features` (it has no fabric blocks), the FPGA
`board.constraints` keys, a `soc:` section, `gptp.ingress_latency_ns` and
`gptp.egress_latency_ns` (the fabric plane's corrections, row 33d) and the
`role-pools` cluster policy (its pilot and loopback pools are fabric sources).
Two fabric derivations do not run there. The render-lane bound (#447) does
not apply. SRP's TSpec takes no framer supply cap. Its channel width is the
widest `channels_per_frame` any talker advertises among its formats
(`framer_declared_channels`). Every talker row uses that one width at
`clocking.sampling_rate_hz`. It is not each talker's current format. The
reason is that IEEE 802.1Q-2018 35.2.2.8.4 a) makes MaxFrameSize "the maximum
frame size that the Talker will produce", and here that is the widest
advertised format. The control firmware declares one fixed TSpec per source.
SET_STREAM_FORMAT moves an output that is not streaming to any format it
advertises, and the declaration stays in place. MSRP changes no FirstValue of
a declared StreamID short of a withdrawal and two LeaveAllTime periods
(35.2.2.8). So a talker whose current format is narrower than another it
advertises reserves for the wider one. Milan v1.2 4.3.3.2 Table 4.4 gives
each format's value, and the profile takes the largest. Gate 41 holds this
on a talker with a two-channel current format that also advertises eight
channels: its MaxFrameSize is the eight-channel 217 octets, not the
two-channel 73.

**The station MAC.** The image bakes `platform.mac_address` and the
mac-derived `entity_id` into three fields: ENTITY `entity_id`, AVB_INTERFACE
`mac_address` and `clock_identity`. A board that reads its MAC at run time
verifies the generated image against its CRC first, then substitutes its own
MAC in those three fields. That step belongs to the board's integration, not
to this repository.

**The firmware shape.** The host shape `(1, 1, 2)` is stated in
[`host/ctrl_loop_host.h`](../sw/firmware/ctrl/host/ctrl_loop_host.h), not in
THE SHAPES. [`ctrl_loop.h`](../sw/firmware/ctrl/loop/ctrl_loop.h) includes it
in their place through a guard before them, for a build that defines
`CTRL_HOST_PLATFORM` at that shape, and for no other. THE SHAPES themselves
are the FPGA rows, unchanged, so `shape_costs.py` and the service-budget
gates that read the table through it read it as before. The host figures are
1x1/1if's, held as a stated host scheduling profile rather than a
measurement; the header says what that profile claims and what it does not.
The figures the table gained after the host shape was first stated are
**budgets, not measurements**: the host states the 8x8/1if row's, a superset
of 1x1/1if's.

| figure | host | source | 1x1/1if |
|---|---|---|---|
| `CTRL_LOOP_ALONE_US` | 1,840 us (budget) | 8x8/1if | 925 us |
| `CTRL_LOOP_SRP_REG_US` | 125 us (budget) | 8x8/1if | 110 us |
| `CTRL_LOOP_SETTLE_ALONE` | 1 (budget) | 8x8/1if | 1 |
| `CTRL_LOOP_DECLARE_ALONE` | 1 (budget) | 8x8/1if | 0 |

THE DRAIN's three figures, which `ctrl_loop.h` states by shape after THE
SHAPES, sit behind the same guard, so the FPGA images read them as before.
Without the macro, or at two interfaces, the shape is refused as before. An
FPGA config whose shape is `(1, 1, 2)` (the all-fabric `arty_current`) would
take the host figures only under the macro, which no build input here
defines.

Gate 41 compiles these cases at one and two interfaces, each with the shape
header `srp_entity.py` writes for that interface count. It holds every FPGA
row the compiler selects to the row `shape_costs.py` reads, and the host
figures to the 1x1/1if row, each budget to the 8x8/1if row and to no less
than 1x1/1if's. It refuses the host row placed inside THE SHAPES' chain, and
the host figures stated in `ctrl_loop.h` beside the chain. It also grades
synthetic passes at the host figures through the service-budget grader's
slice rule: a pass of one SRP record is held to the 1,840 us budget and
refused one CPU cycle past it, and a pass of two records is held to the
950 us slice. The firmware's own tests run at the host shape as well, built
with `CTRL_HOST_PLATFORM` at the host example's entity
(`srp_arms.host_shape_arms`): THE DRAIN's charge for a record, THE SETTLE
and the re-declarations' call, with defects planted that depart from each
budget at the host shape alone. Two firmware tests do not run there: the one
for lwSRP's end-station options, which `srp_entity.py` states at the FPGA
shapes alone, and `SrpGate`, whose composition declares a second source.

The millisecond bounds the host keeps from 1x1/1if (`CTRL_LOOP_QUEUED_MS`
135, `CTRL_LOOP_TX_MS` 35) were derived with that row's 925 us pass alone,
under the 950 us slice. No test composes them with the 1,840 us budget.

Gate 42 plants the refusals: a `board`
that is not a mapping (an empty list, an empty string, a list naming a
target), refused by `load_config`'s `ConfigError` before the profile is
chosen, as it was before the host profile existed; the three ways an FPGA
config still refuses a missing fabric gPTP owner; the host profile's own
refusals; and the shared Milan and IEEE checks on the host example.
