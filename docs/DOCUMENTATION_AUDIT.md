# Documentation audit

**GENERATED** by `scripts/docs_inventory.py` from the tracked documents.
Do not hand-edit.

Regenerate after any document change, then run the gate.

```sh
python3 scripts/docs_inventory.py --write
python3 scripts/docs_inventory.py --check
```

## Contents

- **[Summary](#summary)** -- Counts by status and by lane.
- **[Status rules](#status-rules)** -- How each status is decided.
- **[Module directories](#module-directories)** -- Which code directories carry a README.
- **[Inventory](#inventory)** -- Every document, grouped by area.
- **[Findings](#findings)** -- Verified contradictions, with their corrections.

## Summary

Statements on D0 pages were checked at dev `1e80128f`.
Other pages wait for their area lane.

Findings cite source lines at dev `1f29f189` and its submodule pins.

| Status | Pages |
|---|---:|
| current | 246 |
| stale | 15 |
| superseded | 0 |
| obsolete | 21 |
| **total** | **282** |

| Lane | Pages | Current | Stale | Superseded | Obsolete | Verified by D0 |
|---|---:|---:|---:|---:|---:|---:|
| archive | 22 | 1 | 0 | 0 | 21 | 0 |
| design | 37 | 36 | 1 | 0 | 0 | 0 |
| findings | 23 | 23 | 0 | 0 | 0 | 0 |
| module READMEs | 131 | 131 | 0 | 0 | 0 | 0 |
| overview and guides | 23 | 21 | 2 | 0 | 0 | 12 |
| reference | 25 | 14 | 11 | 0 | 0 | 18 |
| repository contract | 4 | 4 | 0 | 0 | 0 | 0 |
| testing and CI | 17 | 16 | 1 | 0 | 0 | 0 |

## Status rules

| Status | Rule | Evidence shown |
|---|---|---|
| obsolete | The page is in the versioned archive under `docs/history/`. | The archive banner's current successor. |
| superseded | A banner in the first 15 lines names a replacement, or the data file records the judgement. | The banner's replacement or the recorded judgement. |
| stale | The data file records a verified contradiction on the page, or the page carries a statement recorded on another page. A page with an open finding is never current, and the gate fails a committed page that says otherwise. | The finding identifiers. |
| current | None of the above holds. | The page's generator, or no recorded contradiction. |

## Module directories

The README count includes subdirectories.

| Directory | README here | READMEs below |
|---|---|---:|
| `hdl/` | no | 18 |
| `hdl/common/` | yes | 3 |
| `hdl/ieee1722/` | no | 4 |
| `hdl/ieee17221/` | no | 1 |
| `hdl/ieee8021as/` | no | 3 |
| `hdl/ieee8021q/` | no | 2 |
| `hdl/milan/` | yes | 5 |
| `sw/` | yes | 14 |
| `sw/builder/` | yes | 1 |
| `sw/chi/` | no | 0 |
| `sw/firmware/` | no | 10 |
| `sw/litex/` | no | 1 |
| `sw/mailbox/` | no | 0 |
| `sw/trace/` | yes | 1 |
| `tb/` | no | 51 |
| `tb/avtp_packet_gen_sv/` | yes | 1 |
| `tb/common/` | no | 0 |
| `tb/itests/` | yes | 1 |
| `tb/tools/` | no | 0 |
| `tb/utests/` | no | 1 |
| `tb/verilator/` | yes | 48 |
| `syn/` | no | 2 |
| `syn/ooc/` | no | 0 |
| `syn/resmap/` | no | 0 |
| `syn/yosys/` | yes | 2 |
| `configs/` | no | 0 |
| `configs/generated/` | no | 0 |
| `configs/host/` | no | 0 |
| `scripts/` | no | 3 |
| `scripts/move_proof/` | no | 0 |
| `scripts/proof_fixtures/` | no | 3 |

## Inventory

Areas follow the directory tree.

- [root](#root) (7)
- [.github](#github) (1)
- [avdecc](#avdecc) (1)
- [docs](#docs) (10)
- [docs/design](#docsdesign) (27)
- [docs/development](#docsdevelopment) (1)
- [docs/diagrams](#docsdiagrams) (1)
- [docs/findings](#docsfindings) (23)
- [docs/fpga](#docsfpga) (2)
- [docs/guides](#docsguides) (11)
- [docs/history](#docshistory) (22)
- [docs/integration](#docsintegration) (8)
- [docs/limitations](#docslimitations) (3)
- [docs/litex](#docslitex) (2)
- [docs/overview](#docsoverview) (3)
- [docs/reference](#docsreference) (12)
- [docs/templates](#docstemplates) (2)
- [docs/testing](#docstesting) (15)
- [docs/traceability](#docstraceability) (3)
- [hdl](#hdl) (57)
- [scripts](#scripts) (3)
- [sw](#sw) (14)
- [syn](#syn) (2)
- [tb](#tb) (51)
- [tests](#tests) (1)

### root

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [AGENTS.md](../AGENTS.md) | maintainer | AGENTS.md - AI agent operating contract | `scripts`, `hdl`, 1722.1-2021, 1722-2016 | current | no recorded contradiction | area lane | repository contract |
| [CHANGELOG.md](../CHANGELOG.md) | maintainer | Milan FPGA product changelog | `tb/verilator/milan_dp`, `tb/verilator/pp_shadow`, `sw/litex`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | current | no recorded contradiction | area lane | repository contract |
| [CONTRIBUTING.md](../CONTRIBUTING.md) | maintainer | Contributing - house rules that keep this repo shippable | `scripts`, `syn/yosys`, `syn/ooc`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | repository contract |
| [QUICKSTART.md](../QUICKSTART.md) | all readers | QUICKSTART - clone → green test run in 30 minutes | `sw/litex`, `syn/yosys`, `tb/verilator`, 802.1Q, 802.1AS | current | no recorded contradiction | area lane | overview and guides |
| [README.md](../README.md) | all readers | milan-fpga: IEEE 1722 / 1722.1 and Milan on FPGA | `sw/litex`, `scripts`, `sw/builder`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | stale | 7 finding(s): D0-002, D0-003, D0-004, D0-005, D0-023, D0-046, D0-047 | D0 | overview and guides |
| [REQUIREMENTS.md](../REQUIREMENTS.md) | all readers | TSN/Milan FPGA requirements | `sw/firmware/ctrl_nvm`, `tb/verilator/gptp_txts`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | current | no recorded contradiction | D0 | reference |
| [THIRD_PARTY.md](../THIRD_PARTY.md) | integrator | Third-party dependencies | `sw/trace`, `scripts`, `third_party/lwSRP` | current | no recorded contradiction | area lane | reference |

### .github

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [.github/PULL_REQUEST_TEMPLATE.md](../.github/PULL_REQUEST_TEMPLATE.md) | maintainer | PULL_REQUEST_TEMPLATE.md | -- | current | no recorded contradiction | area lane | testing and CI |

### avdecc

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [avdecc/README.md](../avdecc/README.md) | integrator | AVDECC model tools | `avdecc`, `configs`, `sw/builder` | current | no recorded contradiction | area lane | module READMEs |

### docs

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [docs/AAF_LATENCY_TAPS.md](AAF_LATENCY_TAPS.md) | maintainer | AAF end-to-end latency - where every tap sits (roadmap item-11) | `hdl/ieee1722/aaf`, `configs`, `sw/builder`, 1722-2016 | current | no recorded contradiction | area lane | design |
| [docs/ARCHITECTURE_HW_SW_SPLIT.md](ARCHITECTURE_HW_SW_SPLIT.md) | firmware developer | Fabric and bare-metal firmware ownership | `tb/verilator/milan_dp`, `sw/firmware/ctrl_nvm`, `sw/firmware/ctrl`, Milan v1.2, 1722.1-2021, 802.1AS | current | no recorded contradiction | area lane | design |
| [docs/CHANNEL_MAP_64.md](CHANNEL_MAP_64.md) | maintainer | 64-channel fabric map | `hdl/ieee1722/aaf`, `avdecc`, `configs`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | design |
| [docs/DOCUMENTATION_AUDIT.md](DOCUMENTATION_AUDIT.md) | maintainer | Documentation audit | `scripts` | current | generated by `scripts/docs_inventory.py` | area lane | repository contract |
| [docs/DOC_GENERATION.md](DOC_GENERATION.md) | maintainer | Generate documentation | `scripts`, `tb/verilator/csr_page`, `tools/hdl_reference` | current | no recorded contradiction | area lane | overview and guides |
| [docs/ENDSTATION_BUILDER.md](ENDSTATION_BUILDER.md) | maintainer | Software-defined End-Station builder - spec basis (roadmap item 4) | `sw/litex`, `sw/builder`, `avdecc`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | current | no recorded contradiction | area lane | design |
| [docs/GLOSSARY.md](GLOSSARY.md) | all readers | Glossary | Milan v1.2, 1722.1-2021, 1722-2016, 802.1AS | current | no recorded contradiction | area lane | overview and guides |
| [docs/LATENCY_HISTORY_RING.md](LATENCY_HISTORY_RING.md) | maintainer | AAF latency history ring (`KL_lat_history_ring`) | `tb/verilator/lat_history_ring` | current | no recorded contradiction | area lane | design |
| [docs/MILAN_V12_ROADMAP.md](MILAN_V12_ROADMAP.md) | maintainer | Milan v1.2 - the road to full compliance | `protocol-processor`, `tb/verilator/milan_dp`, `avdecc`, Milan v1.2, 1722.1-2021, 802.1AS | current | no recorded contradiction | area lane | design |
| [docs/README.md](README.md) | all readers | Documentation index | `sw/firmware/ctrl`, `sw/firmware/ctrl_nvm`, `sw/firmware/gtest` | current | no recorded contradiction | D0 | overview and guides |

### docs/design

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [docs/design/AREA_BUDGET.md](design/AREA_BUDGET.md) | maintainer | Area budget | `syn/ooc`, `syn/yosys`, `configs/generated` | current | no recorded contradiction | area lane | design |
| [docs/design/CSR_REGISTER_NOTES.md](design/CSR_REGISTER_NOTES.md) | maintainer | CSR register design notes | `hdl/milan`, `configs`, `tb/verilator/milan_dp`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | current | no recorded contradiction | area lane | design |
| [docs/design/DATAPATH_FACE.md](design/DATAPATH_FACE.md) | maintainer | The datapath's face: its options and its ports | `scripts`, `sw/litex`, `tb/verilator/milan_dp` | current | no recorded contradiction | area lane | design |
| [docs/design/GMII_MII_MODE.md](design/GMII_MII_MODE.md) | maintainer | The AX7101's GMII/MII mode switch | `sw/firmware/ctrl` | current | no recorded contradiction | area lane | design |
| [docs/design/GM_LOSS_RECOVERY.md](design/GM_LOSS_RECOVERY.md) | maintainer | Grandmaster loss and recovery | `tb/verilator/milan_dp_gm_steps`, 1722-2016, 802.1AS | current | no recorded contradiction | area lane | design |
| [docs/design/GPTP_PLANE.md](design/GPTP_PLANE.md) | maintainer | Fabric gPTP plane | `tb/verilator/gptp_txts`, `tb/verilator/milan_dp`, `sw/litex`, Milan v1.2, 802.1AS | current | no recorded contradiction | area lane | design |
| [docs/design/GPTP_PORT.md](design/GPTP_PORT.md) | maintainer | The gPTP port | `hdl/ieee8021as/gptp_tsu`, Milan v1.2, 802.1AS | current | no recorded contradiction | area lane | design |
| [docs/design/INPUT_MAPPED_LOOPBACK.md](design/INPUT_MAPPED_LOOPBACK.md) | maintainer | Input-mapped block-RAM loopback | 1722.1-2021 | current | no recorded contradiction | area lane | design |
| [docs/design/INTERFACES.md](design/INTERFACES.md) | maintainer | Interfaces of the control stack and of the FPGA | `sw/litex`, `hdl/milan/mailbox`, `sw/firmware/ctrl` | current | no recorded contradiction | area lane | design |
| [docs/design/LISTENER_PATH.md](design/LISTENER_PATH.md) | maintainer | The listener's stream path: verdict, counters and payload | `hdl/ieee1722/avtp`, `tb/verilator/avtp_rxmon`, `hdl/ieee1722/aaf`, Milan v1.2, 1722.1-2021, 1722-2016 | current | no recorded contradiction | area lane | design |
| [docs/design/MAAP_FABRIC.md](design/MAAP_FABRIC.md) | maintainer | MAAP in fabric - design + reference contract (task #18) | `hdl/ieee1722/maap`, `hdl/milan`, `tb/verilator/maap`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q | current | no recorded contradiction | area lane | design |
| [docs/design/MAILBOX_SPLIT.md](design/MAILBOX_SPLIT.md) | firmware developer | Packet mailbox split: the contract, the HAL and the ADP slice (#665 lane F0) | `sw/firmware/ctrl`, `sw/mailbox`, `hdl/milan/mailbox`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q | current | no recorded contradiction | area lane | design |
| [docs/design/MARK_II_AREA_PLAN.md](design/MARK_II_AREA_PLAN.md) | maintainer | Mark II area plan | `syn/ooc`, `sw/litex`, `hdl/milan`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | current | no recorded contradiction | area lane | design |
| [docs/design/MARK_II_STREAM_ENGINES.md](design/MARK_II_STREAM_ENGINES.md) | maintainer | Mark II stream engines at 32x32 | Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS, 802.1BA | current | no recorded contradiction | area lane | design |
| [docs/design/MEDIA_CLOCK_FOLLOWING.md](design/MEDIA_CLOCK_FOLLOWING.md) | maintainer | Media-clock following: one selected AAF or CRF source | `hdl/ieee1722/crf`, `hdl/milan`, `sw/builder`, Milan v1.2, 1722.1-2021, 1722-2016 | current | no recorded contradiction | area lane | design |
| [docs/design/MEDIA_CLOCK_PATH.md](design/MEDIA_CLOCK_PATH.md) | maintainer | The media clock's path: receiver, servo, sample grid, talker | `hdl/ieee1722/crf`, `tb/verilator/crf_rx`, `tb/verilator/crf_tx`, Milan v1.2, 1722-2016 | current | no recorded contradiction | area lane | design |
| [docs/design/PRESENTATION_TIME_WRAP.md](design/PRESENTATION_TIME_WRAP.md) | maintainer | Presentation time, the 4.295 s wrap, and why a far-off clock alternates | `hdl/ieee1722/aaf`, `hdl/ieee1722/avtp`, `hdl/milan`, 1722-2016 | current | no recorded contradiction | area lane | design |
| [docs/design/REBOOT_RESET.md](design/REBOOT_RESET.md) | maintainer | The end-station reset on an AECP REBOOT | `sw/firmware/ctrl`, `sw/litex`, `tb/verilator/ctrl_service_budget`, Milan v1.2, 1722.1-2021, 802.1AS | current | no recorded contradiction | area lane | design |
| [docs/design/SAVED_STATE_FASTCONNECT.md](design/SAVED_STATE_FASTCONNECT.md) | maintainer | Saved state and fast connect - the backing store decision | `scripts`, `sw/litex`, `syn/yosys`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | design |
| [docs/design/SAVED_STATE_FORMAT_32X32.md](design/SAVED_STATE_FORMAT_32X32.md) | maintainer | Saved-state format for shapes up to 32x32 | `sw/firmware/ctrl_nvm`, `scripts`, `protocol-processor`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | design |
| [docs/design/SAVED_STATE_MATERIALIZATION.md](design/SAVED_STATE_MATERIALIZATION.md) | maintainer | Saved-state materialization: who writes the non-binding records, and how they come back | `hdl`, `tb`, `protocol-processor`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | design |
| [docs/design/SAVED_STATE_SNAPSHOT_OWNERSHIP.md](design/SAVED_STATE_SNAPSHOT_OWNERSHIP.md) | maintainer | Saved-state snapshot ownership and acknowledgement identity | `hdl/milan`, `sw/firmware/milan_baremetal`, `tb/verilator/nvm_cosim` | current | no recorded contradiction | area lane | design |
| [docs/design/SPLIT_CONTROL_MEMORY.md](design/SPLIT_CONTROL_MEMORY.md) | firmware developer | Split placement control memory | `tb/verilator/ctrl_service_budget`, `sw/firmware/ctrl`, `sw/litex`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | current | no recorded contradiction | area lane | design |
| [docs/design/TALKER_PATH.md](design/TALKER_PATH.md) | maintainer | The talker's stream path: channel map, sample banks and frames | `hdl/ieee1722/aaf`, `tb/verilator/capture_coherence`, `tb/verilator/chmap_capture`, Milan v1.2, 1722-2016 | current | no recorded contradiction | area lane | design |
| [docs/design/TIME_SYNC.md](design/TIME_SYNC.md) | maintainer | Time synchronization | `tb/verilator/capture_coherence`, `tb/verilator/milan_dp`, `tb/verilator/ptp`, Milan v1.2, 1722-2016, 802.1AS | current | no recorded contradiction | area lane | design |
| [docs/design/TRACE_LOGGING.md](design/TRACE_LOGGING.md) | firmware developer | Fault tracing: bare-metal DRAM ring and workstation bundles | `sw/trace` | current | no recorded contradiction | area lane | design |
| [docs/design/ZYNQ_ARM_HOST.md](design/ZYNQ_ARM_HOST.md) | maintainer | The Zynq-7020's ARM as control host | `sw/litex`, `hdl/common/csr`, `hdl/milan/chi` | current | no recorded contradiction | area lane | design |

### docs/development

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [docs/development/CODE_QUALITY.md](development/CODE_QUALITY.md) | maintainer | Code quality - the maintainability contract | `scripts`, `protocol-processor`, `syn/yosys`, 1722-2016, 802.1Q | current | no recorded contradiction | area lane | testing and CI |

### docs/diagrams

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [docs/diagrams/README.md](diagrams/README.md) | maintainer | Diagram catalog | `scripts`, 802.1Q, 802.1AS | current | no recorded contradiction | area lane | overview and guides |

### docs/findings

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [docs/findings/117_AUDIO_CONTINUITY.md](findings/117_AUDIO_CONTINUITY.md) | bench/qualification | Audio continuity against the reference peer on the ec0cc0c1 image | `avdecc`, `scripts`, 1722.1-2021 | current | no recorded contradiction | area lane | findings |
| [docs/findings/117_GPTP_SILICON_EVIDENCE.md](findings/117_GPTP_SILICON_EVIDENCE.md) | bench/qualification | gPTP silicon evidence for issue 117: one AX7101 against the reference peer | `scripts`, `configs`, `tb/tools`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | findings |
| [docs/findings/234_PP_SHADOW_AREA_BASELINE.md](findings/234_PP_SHADOW_AREA_BASELINE.md) | bench/qualification | Protocol processor area baseline for issue #234 | `hdl/milan`, `hdl/ieee1722/aaf`, `hdl/ieee1722/maap`, 1722-2016 | current | no recorded contradiction | area lane | findings |
| [docs/findings/387_SOFTWARE_GM_STEP.md](findings/387_SOFTWARE_GM_STEP.md) | bench/qualification | Software grandmaster steps on a running CRF stream | -- | current | no recorded contradiction | area lane | findings |
| [docs/findings/394_387_E1_SWITCH_CYCLES.md](findings/394_387_E1_SWITCH_CYCLES.md) | bench/qualification | Ten e1 switch power cycles | `sw/litex`, `hdl/ieee1722/avtp` | current | no recorded contradiction | area lane | findings |
| [docs/findings/397_SERVICE_BUDGET.md](findings/397_SERVICE_BUDGET.md) | bench/qualification | Firmware service intervals at 50 MHz | `tb/verilator/fw_service_budget`, Milan v1.2 | current | no recorded contradiction | area lane | findings |
| [docs/findings/451_TDM8_FIRST_LIGHT.md](findings/451_TDM8_FIRST_LIGHT.md) | bench/qualification | TDM8 first light, 2026-09-28 | `configs/generated`, `hdl/ieee1722/aaf`, `hdl/milan` | current | no recorded contradiction | area lane | findings |
| [docs/findings/451_TDM8_TIMING_SOC_BOARD.md](findings/451_TDM8_TIMING_SOC_BOARD.md) | bench/qualification | TDM8 link timing at the SoC board on the ec0cc0c1 image | -- | current | no recorded contradiction | area lane | findings |
| [docs/findings/451_USB_AUDIO_CAPTURE.md](findings/451_USB_AUDIO_CAPTURE.md) | bench/qualification | Capture through the USB Audio device on the ec0cc0c1 image | -- | current | no recorded contradiction | area lane | findings |
| [docs/findings/599_394_E1_LINK_CYCLES.md](findings/599_394_E1_LINK_CYCLES.md) | bench/qualification | Published link state over ten e1 switch power cycles | `scripts` | current | no recorded contradiction | area lane | findings |
| [docs/findings/606_FIRST_BIND_MEASUREMENT.md](findings/606_FIRST_BIND_MEASUREMENT.md) | bench/qualification | First talker bind on the 13eda870 image | `scripts`, 802.1Q | current | no recorded contradiction | area lane | findings |
| [docs/findings/608_75_WITHDRAWAL_AND_RESTART.md](findings/608_75_WITHDRAWAL_AND_RESTART.md) | bench/qualification | Listener withdrawal and reconnect restart on the 13eda870 image | Milan v1.2, 802.1Q | current | no recorded contradiction | area lane | findings |
| [docs/findings/617_DIN_FRAME_COHERENCE_BENCH.md](findings/617_DIN_FRAME_COHERENCE_BENCH.md) | bench/qualification | DIN frame coherence on the ec0cc0c1 image | -- | current | no recorded contradiction | area lane | findings |
| [docs/findings/629_MEDIA_CLOCK_FOLLOWING_BENCH.md](findings/629_MEDIA_CLOCK_FOLLOWING_BENCH.md) | bench/qualification | Media-clock following graded by THD+N, on the ec0cc0c1, bbf704ec and 5603c353 images | `tools`, `scripts`, `hdl/milan`, Milan v1.2, 1722.1-2021, 1722-2016 | current | no recorded contradiction | area lane | findings |
| [docs/findings/649_RESOURCE_MAP_AND_SENSITIVITY.md](findings/649_RESOURCE_MAP_AND_SENSITIVITY.md) | bench/qualification | Whole-image resource map and design-parameter sensitivity for issue #649 | `syn/resmap`, `sw/litex`, `syn/yosys` | current | no recorded contradiction | area lane | findings |
| [docs/findings/653_DISCONNECT_ORDER_BENCH.md](findings/653_DISCONNECT_ORDER_BENCH.md) | bench/qualification | Disconnect order seen by a controller, on the bbf704ec image | Milan v1.2, 1722.1-2021, 1722-2016 | current | no recorded contradiction | area lane | findings |
| [docs/findings/667_TALKER_START_BENCH.md](findings/667_TALKER_START_BENCH.md) | bench/qualification | Talker startup and soak observations | Milan v1.2, 1722.1-2021, 1722-2016 | current | no recorded contradiction | area lane | findings |
| [docs/findings/75_RECONNECT_RESTART_MEASUREMENT.md](findings/75_RECONNECT_RESTART_MEASUREMENT.md) | bench/qualification | Reconnect restart measurement | `scripts`, `tools` | current | no recorded contradiction | area lane | findings |
| [docs/findings/B14_BENCH_5603C353.md](findings/B14_BENCH_5603C353.md) | bench/qualification | B14 bench on dev 5603c353, 2026-10-10 | `hdl/ieee1722/avtp`, `hdl/ieee1722/crf`, `hdl/milan`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q | current | no recorded contradiction | area lane | findings |
| [docs/findings/CBS_DATAPATH_BUG.md](findings/CBS_DATAPATH_BUG.md) | bench/qualification | CBS datapath bug - classifier `tdest` mis-timing under back-to-back frames [FIXED] | `tb/verilator/classifier`, `tb/verilator/controller_rate`, `hdl/common/csr`, 802.1Q | current | no recorded contradiction | area lane | findings |
| [docs/findings/COMMERCIAL_TIMING_395.md](findings/COMMERCIAL_TIMING_395.md) | bench/qualification | Commercial-grade timing measurement for issue 395 | `sw/litex` | current | no recorded contradiction | area lane | findings |
| [docs/findings/PP_SHADOW_BASELINE.md](findings/PP_SHADOW_BASELINE.md) | bench/qualification | Protocol processor area baseline | -- | current | no recorded contradiction | area lane | findings |
| [docs/findings/README.md](findings/README.md) | bench/qualification | Findings retained in the bare-metal product tree | `scripts`, Milan v1.2 | current | no recorded contradiction | area lane | findings |

### docs/fpga

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [docs/fpga/DATAPLANE_WALKTHROUGH.md](fpga/DATAPLANE_WALKTHROUGH.md) | maintainer | One AAF frame, hop by hop | `hdl/milan`, Milan v1.2, 1722.1-2021, 1722-2016 | current | no recorded contradiction | area lane | design |
| [docs/fpga/FPGA_DESIGN.md](fpga/FPGA_DESIGN.md) | maintainer | FPGA design reference - every module in `hdl/`, and how they compose | `hdl/milan`, `hdl/common`, `tb/verilator/adp_tx`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | stale | 1 finding(s): D0-057 | area lane | design |

### docs/guides

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [docs/guides/BOARD_DEPLOYMENT.md](guides/BOARD_DEPLOYMENT.md) | bench/qualification | Board deployment guide | `sw/litex`, `configs`, `scripts` | current | no recorded contradiction | D0 | overview and guides |
| [docs/guides/END_STATION.md](guides/END_STATION.md) | maintainer | What is an end station here? | `sw/builder`, `configs`, `scripts`, Milan v1.2 | current | no recorded contradiction | area lane | overview and guides |
| [docs/guides/IMPLEMENTATION_DEVELOPER.md](guides/IMPLEMENTATION_DEVELOPER.md) | maintainer | Implementation developer guide | `hdl/milan`, `sw/litex`, `hdl/common/csr` | current | no recorded contradiction | D0 | overview and guides |
| [docs/guides/PROJECT_MANAGER.md](guides/PROJECT_MANAGER.md) | bench/qualification | Project manager guide | -- | current | no recorded contradiction | D0 | overview and guides |
| [docs/guides/README.md](guides/README.md) | all readers | Choose your documentation path | -- | current | no recorded contradiction | D0 | overview and guides |
| [docs/guides/SYSTEM_INTEGRATOR.md](guides/SYSTEM_INTEGRATOR.md) | integrator | System integrator guide | `sw/litex`, `tb/verilator/milan_dp` | current | no recorded contradiction | D0 | overview and guides |
| [docs/guides/VERIFICATION_DEVELOPER.md](guides/VERIFICATION_DEVELOPER.md) | verification | Verification developer guide | `scripts`, `sw/trace`, `protocol-processor` | stale | 3 finding(s): D0-026, D0-027, D0-066 | D0 | overview and guides |
| [docs/guides/gptp/HDL_DEVELOPER.md](guides/gptp/HDL_DEVELOPER.md) | maintainer | Fabric gPTP HDL-developer guide | `sw/builder` | current | no recorded contradiction | D0 | overview and guides |
| [docs/guides/gptp/MANAGER.md](guides/gptp/MANAGER.md) | bench/qualification | Fabric gPTP manager guide | -- | current | no recorded contradiction | D0 | overview and guides |
| [docs/guides/gptp/SYSTEM_INTEGRATOR.md](guides/gptp/SYSTEM_INTEGRATOR.md) | integrator | Fabric gPTP system-integrator guide | 802.1AS | current | no recorded contradiction | D0 | overview and guides |
| [docs/guides/gptp/TEST_DEVELOPER.md](guides/gptp/TEST_DEVELOPER.md) | verification | Fabric gPTP test-developer guide | `tb/verilator/gptp_shadow`, `tb/verilator/gptp_txts`, `gptp-processor` | current | no recorded contradiction | D0 | overview and guides |

### docs/history

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [docs/history/v1/MVP_TALKER.md (historical)](history/v1/MVP_TALKER.md) | maintainer | MVP Milan Talker (Arty, flash-standalone) | `hdl/ieee1722/crf`, `tb/verilator/aaf`, 1722-2016, 802.1Q | obsolete | versioned archive; successor [docs/fpga/DATAPLANE_WALKTHROUGH.md](fpga/DATAPLANE_WALKTHROUGH.md) | archive | archive |
| [docs/history/v1/NXN_ARCHITECTURE.md (historical)](history/v1/NXN_ARCHITECTURE.md) | maintainer | NxN AAF Milan Streams - Shared Engines + Per-Stream Context RAM | `sw/builder`, `hdl/milan`, `configs`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q | obsolete | versioned archive; successor [docs/overview/ARCHITECTURE.md](overview/ARCHITECTURE.md) | archive | archive |
| [docs/history/v1/README.md](history/v1/README.md) | maintainer | Version one history | `tests`, 1722.1-2021, 1722-2016, 802.1AS | current | archive index, held by `scripts/check_archive.py` | archive | archive |
| [docs/history/v1/SPEC_TRACEABILITY.md (historical)](history/v1/SPEC_TRACEABILITY.md) | maintainer | Spec ↔ test traceability matrix | `hdl/milan`, `protocol-processor`, `sw/builder`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | obsolete | versioned archive; successor [docs/traceability/MODULE_MATRIX.md](traceability/MODULE_MATRIX.md) | archive | archive |
| [docs/history/v1/design/GM_LOSS_RECOVERY.md (historical)](history/v1/design/GM_LOSS_RECOVERY.md) | maintainer | Grandmaster loss and recovery - one fabric-owned mechanism | 802.1AS | obsolete | versioned archive; successor [docs/design/GM_LOSS_RECOVERY.md](design/GM_LOSS_RECOVERY.md) | archive | archive |
| [docs/history/v1/design/GPTP_PLANE.md (historical)](history/v1/design/GPTP_PLANE.md) | maintainer | The fabric gPTP plane | `gptp-processor`, `hdl/ieee8021as/gptp_plane`, `tb/verilator/gptp_shadow`, Milan v1.2, 802.1AS | obsolete | versioned archive; successor [docs/design/GPTP_PLANE.md](design/GPTP_PLANE.md) | archive | archive |
| [docs/history/v1/design/MILAN_TALKER_SM.md (historical)](history/v1/design/MILAN_TALKER_SM.md) | maintainer | Minimal Milan v1.2 talker - ACMP state machine + AECP streaming (design) | `hdl/milan`, `tb/verilator/milan_dp`, `hdl/ieee17221`, Milan v1.2, 1722.1-2021 | obsolete | versioned archive; successor [docs/overview/ARCHITECTURE.md](overview/ARCHITECTURE.md) | archive | archive |
| [docs/history/v1/design/TIME_SYNC.md (historical)](history/v1/design/TIME_SYNC.md) | maintainer | Time synchronization - gPTP, the PHC, and the media clock | `hdl/ieee1722/crf`, `hdl/ieee1722/aaf`, `sw/litex`, Milan v1.2, 1722-2016, 802.1AS | obsolete | versioned archive; successor [docs/design/TIME_SYNC.md](design/TIME_SYNC.md) | archive | archive |
| [docs/history/v1/findings/ADP_SHAPE_STATIC_0727.md (historical)](history/v1/findings/ADP_SHAPE_STATIC_0727.md) | maintainer | The 8×8 board advertised the 1×1 shape - and the CRF talker with it | `configs`, `sw/builder`, `sw/litex` | obsolete | versioned archive; successor [docs/ENDSTATION_BUILDER.md](ENDSTATION_BUILDER.md) | archive | archive |
| [docs/history/v1/findings/MEDIA_CLOCK_LOCK_0810.md (historical)](history/v1/findings/MEDIA_CLOCK_LOCK_0810.md) | maintainer | Media clock lock: the periodic one sample slip (2026-08-10) | `hdl/ieee1722/crf`, `tb/verilator/aaf`, `tb/verilator/media_nco`, 1722-2016 | obsolete | versioned archive; successor [docs/design/TIME_SYNC.md](design/TIME_SYNC.md) | archive | archive |
| [docs/history/v1/findings/PERFORMANCE_GOAL.md (historical)](history/v1/findings/PERFORMANCE_GOAL.md) | maintainer | Throughput campaign record - >500 Mbit/s RX and TX (closed 2026-07-10/11) | -- | obsolete | versioned archive; successor [docs/overview/FULL_FPGA_SOLUTION.md](overview/FULL_FPGA_SOLUTION.md) | archive | archive |
| [docs/history/v1/findings/PP_SHADOW_AREA_0812.md (historical)](history/v1/findings/PP_SHADOW_AREA_0812.md) | maintainer | The protocol-processor plane, measured - 2026-08-12 | `syn/ooc`, `syn/yosys`, `configs/generated`, 1722.1-2021 | obsolete | versioned archive; successor [docs/design/AREA_BUDGET.md](design/AREA_BUDGET.md) | archive | archive |
| [docs/history/v1/reference/MILAN_V12_DEPENDENCY_MATRIX.md (historical)](history/v1/reference/MILAN_V12_DEPENDENCY_MATRIX.md) | maintainer | Milan v1.2 → FR/NFR dependency matrix | `hdl/milan`, `avdecc`, `protocol-processor`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | obsolete | versioned archive; successor [docs/reference/FR_NFR.md](reference/FR_NFR.md) | archive | archive |
| [docs/history/v1/reference/PROTOCOL_TRACEABILITY.md (historical)](history/v1/reference/PROTOCOL_TRACEABILITY.md) | maintainer | Protocol Traceability Map | `hdl/milan`, `hdl/ieee1722/aaf`, `hdl/ieee1722/avtp`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | obsolete | versioned archive; successor [docs/traceability/MODULE_MATRIX.md](traceability/MODULE_MATRIX.md) | archive | archive |
| [docs/history/v1/testing/MILAN_COMPLIANCE_MATRIX.md (historical)](history/v1/testing/MILAN_COMPLIANCE_MATRIX.md) | maintainer | Milan v1.2 compliance matrix - counters + notifications first | `hdl/milan`, Milan v1.2, 1722.1-2021 | obsolete | versioned archive; successor [docs/reference/MILAN_FEATURE_STATUS.md](reference/MILAN_FEATURE_STATUS.md) | archive | archive |
| [docs/history/v1/testing/PDU_GETTER_SETTER_VERIFICATION.md (historical)](history/v1/testing/PDU_GETTER_SETTER_VERIFICATION.md) | maintainer | Item-10 - PDU getter/setter verification (the plan, and what the AECP half can and cannot run) | `hdl/milan`, `protocol-processor`, `sw/builder`, Milan v1.2, 1722.1-2021 | obsolete | versioned archive; successor [docs/testing/MILAN_V12_AUDIT_2026-08-16.md](testing/MILAN_V12_AUDIT_2026-08-16.md) | archive | archive |
| [docs/history/v1/testing/PROTOCOL_SWEEP_PLAN.md (historical)](history/v1/testing/PROTOCOL_SWEEP_PLAN.md) | maintainer | Full protocol sweep - every mandatory command, every state machine, verified per clause | `tb/verilator/pp_shadow`, `hdl/milan`, `tb/tools`, Milan v1.2, 1722.1-2021, 802.1Q | obsolete | versioned archive; successor [docs/testing/RUNNING_TESTS.md](testing/RUNNING_TESTS.md) | archive | archive |
| [docs/history/v1/tests/CONFORMANCE_TESTING_HOWTO.md (historical)](history/v1/tests/CONFORMANCE_TESTING_HOWTO.md) | maintainer | BDD Conformance Testing - How It Runs | `tests/features`, `hdl/ieee17221`, `tests`, Milan v1.2, 1722.1-2021 | obsolete | versioned archive; successor [tests/README.md](../tests/README.md) | archive | archive |
| [docs/history/v1/traceability/ieee1722-2016.md (historical)](history/v1/traceability/ieee1722-2016.md) | maintainer | Traceability - IEEE 1722-2016 (AVTP: common header / AAF / CRF / MAAP) | `hdl/milan`, `hdl/ieee1722`, `hdl/ieee1722/avtp`, Milan v1.2, 1722-2016 | obsolete | versioned archive; successor [docs/traceability/MODULE_MATRIX.md](traceability/MODULE_MATRIX.md) | archive | archive |
| [docs/history/v1/traceability/ieee1722_1-2021.md (historical)](history/v1/traceability/ieee1722_1-2021.md) | maintainer | Traceability - IEEE 1722.1-2021 (ATDECC: ADP / ACMP / AECP+AEM) | `hdl/milan`, `tb/verilator/pp_shadow`, `avdecc`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1AS | obsolete | versioned archive; successor [docs/testing/MILAN_V12_AUDIT_2026-08-16.md](testing/MILAN_V12_AUDIT_2026-08-16.md) | archive | archive |
| [docs/history/v1/traceability/ieee8021as.md (historical)](history/v1/traceability/ieee8021as.md) | maintainer | Traceability - IEEE 802.1AS-2020 (gPTP) - hardware-assist scope | `hdl/ieee8021as/gptp_plane`, `tb/verilator/tsn_fuzz`, `hdl/ieee8021as/ptp_timestamp`, Milan v1.2, 802.1AS | obsolete | versioned archive; successor [docs/traceability/ieee8021as.md](traceability/ieee8021as.md) | archive | archive |
| [docs/history/v1/traceability/milan-v12.md (historical)](history/v1/traceability/milan-v12.md) | maintainer | Traceability - Milan v1.2 (Consolidated, 2023-11-30) - profile deltas | `hdl/milan`, `tb/verilator/pp_shadow`, `protocol-processor`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q | obsolete | versioned archive; successor [docs/reference/FR_NFR.md](reference/FR_NFR.md) | archive | archive |

### docs/integration

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [docs/integration/AXIS_CORES_ON_BAREMETAL_SOC.md](integration/AXIS_CORES_ON_BAREMETAL_SOC.md) | integrator | Fabric AXI-Stream cores on the bare-metal SoC | `tb/verilator/milan_dp` | stale | 1 finding(s): D0-034 | D0 | reference |
| [docs/integration/BAREMETAL_FIRMWARE.md](integration/BAREMETAL_FIRMWARE.md) | firmware developer | Bare-metal AX7101 firmware profile | `sw/litex`, `scripts`, `sw/builder` | stale | 5 finding(s): D0-011, D0-012, D0-013, D0-061, D0-062 | D0 | reference |
| [docs/integration/BOARD_PORTING_AX7101.md](integration/BOARD_PORTING_AX7101.md) | integrator | Board porting - Alinx AX7101 (XC7A100T-2FGG484I) | `sw/litex` | stale | 3 finding(s): D0-010, D0-038, D0-039 | D0 | reference |
| [docs/integration/BOARD_ZYNQ7020.md](integration/BOARD_ZYNQ7020.md) | integrator | Zynq-7020 test board: build, load and judge an image | `sw/litex`, `configs`, `sw/builder` | current | no recorded contradiction | area lane | reference |
| [docs/integration/BUILDING.md](integration/BUILDING.md) | integrator | Building bitstreams - the AX7101 build flow | `sw/litex`, `scripts`, `sw/builder` | current | no recorded contradiction | D0 | reference |
| [docs/integration/INTEGRATION_GUIDE.md](integration/INTEGRATION_GUIDE.md) | integrator | Datapath integration contract | `sw/litex`, `tb/verilator/milan_dp`, Milan v1.2, 802.1Q | stale | 3 finding(s): D0-063, D0-064, D0-065 | D0 | reference |
| [docs/integration/PORTING_GUIDE.md](integration/PORTING_GUIDE.md) | integrator | Porting guide | `syn/yosys` | current | no recorded contradiction | D0 | reference |
| [docs/integration/QSPI_FLASHBOOT.md](integration/QSPI_FLASHBOOT.md) | integrator | QSPI flash-boot - skip the multi-minute serial upload | `sw/litex`, `scripts` | stale | 5 finding(s): D0-024, D0-025, D0-035, D0-036, D0-037 | D0 | reference |

### docs/limitations

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [docs/limitations/LINK_RATE_FLOOR.md](limitations/LINK_RATE_FLOOR.md) | maintainer | The link-rate floor: no AVB below 100 Mb/s | `sw/firmware/ctrl`, `sw/firmware/nvm_hosttest`, `tb/verilator/adp_tx`, Milan v1.2, 802.1BA | current | no recorded contradiction | area lane | overview and guides |
| [docs/limitations/RECURRING_DEFECT_PATTERNS.md](limitations/RECURRING_DEFECT_PATTERNS.md) | maintainer | Recurring defect patterns - how this project's bugs actually look | `sw/litex`, `scripts`, `sw/builder`, 1722.1-2021 | current | no recorded contradiction | area lane | overview and guides |
| [docs/limitations/TROUBLESHOOTING.md](limitations/TROUBLESHOOTING.md) | bench/qualification | Troubleshooting - every problem hit bringing up the full-FPGA solution, and its fix | `tb/verilator/milan_dp`, `hdl/common`, `hdl/milan`, 1722.1-2021, 802.1Q | current | no recorded contradiction | area lane | overview and guides |

### docs/litex

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [docs/litex/CLOCK_DOMAINS.md](litex/CLOCK_DOMAINS.md) | integrator | Clocks: which part runs on which clock | `hdl/common`, `sw/litex`, `configs` | current | no recorded contradiction | area lane | design |
| [docs/litex/LITEX_SOC.md](litex/LITEX_SOC.md) | integrator | LiteX bare-metal SoC | `sw/litex`, `configs`, `scripts` | current | no recorded contradiction | area lane | design |

### docs/overview

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [docs/overview/ARCHITECTURE.md](overview/ARCHITECTURE.md) | all readers | Architecture | `hdl/common/csr`, `hdl/ieee1722`, `hdl/ieee8021q/ts`, Milan v1.2 | current | no recorded contradiction | area lane | overview and guides |
| [docs/overview/FULL_FPGA_SOLUTION.md](overview/FULL_FPGA_SOLUTION.md) | all readers | Full FPGA solution | `sw/litex`, Milan v1.2, 802.1AS | current | no recorded contradiction | area lane | overview and guides |
| [docs/overview/SYSTEM_DOMAIN_MAP.md](overview/SYSTEM_DOMAIN_MAP.md) | all readers | System domain map | `sw/litex`, `sw/firmware`, 1722-2016, 802.1Q | current | no recorded contradiction | area lane | overview and guides |

### docs/reference

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [docs/reference/CHI_CONTRACT.md](reference/CHI_CONTRACT.md) | integrator | Control host interface contract | `sw/chi`, `hdl/milan/chi`, `sw/firmware/ctrl` | current | generated by `sw/chi/gen_chi.py` | area lane | reference |
| [docs/reference/EGRESS_QUEUE_MAP.md](reference/EGRESS_QUEUE_MAP.md) | integrator | Egress queue map | `tb/verilator/milan_dp`, 802.1Q | current | no recorded contradiction | D0 | reference |
| [docs/reference/FR_NFR.md](reference/FR_NFR.md) | all readers | Milan v1.2 endpoint - Functional & Non-Functional Requirements (FR/NFR) | `sw/firmware/ctrl`, `tb/verilator/ctrl_service_budget`, `sw/mailbox`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | stale | 2 finding(s): D0-019, D0-020 | D0 | reference |
| [docs/reference/MAILBOX_CONTRACT.md](reference/MAILBOX_CONTRACT.md) | firmware developer | Packet mailbox contract, generated reference | `sw/mailbox`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q | current | generated by `sw/mailbox/gen_mailbox.py` | D0 | reference |
| [docs/reference/MILAN_COMPLIANCE_MATRIX.md](reference/MILAN_COMPLIANCE_MATRIX.md) | all readers | Milan v1.2 compliance matrix - all five standards, one page | `tb/verilator/aaf_clock_meter`, `hdl/milan`, `tb/verilator`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | stale | 7 finding(s): D0-021, D0-022, D0-029, D0-030, D0-031, D0-032, D0-045 | D0 | reference |
| [docs/reference/MILAN_FEATURE_STATUS.md](reference/MILAN_FEATURE_STATUS.md) | all readers | Milan feature status ledger | `scripts`, Milan v1.2 | current | no recorded contradiction | D0 | reference |
| [docs/reference/PP_DESCRIPTOR_OWNERSHIP.md](reference/PP_DESCRIPTOR_OWNERSHIP.md) | integrator | Processor descriptor ownership and evidence | `avdecc`, `sw/builder`, `scripts`, Milan v1.2, 1722.1-2021 | stale | 6 finding(s): D0-050, D0-051, D0-052, D0-053, D0-054, D0-055 | D0 | reference |
| [docs/reference/REGISTER_MAP.md](reference/REGISTER_MAP.md) | integrator | Milan CSR register reference | `scripts`, `sw/litex`, `configs`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | stale | 1 finding(s): D0-057 | D0 | reference |
| [docs/reference/REGISTER_MAP_CLASSES.md](reference/REGISTER_MAP_CLASSES.md) | integrator | Register-map production classes - needed / optional / debug | Milan v1.2, 1722-2016, 802.1AS | stale | 1 finding(s): D0-040 | D0 | reference |
| [docs/reference/STRICTER_READINGS.md](reference/STRICTER_READINGS.md) | integrator | Stricter and narrower readings | `sw/builder`, `sw/firmware/ctrl`, `configs`, Milan v1.2, 1722.1-2021, 802.1AS, 802.1BA | current | no recorded contradiction | area lane | reference |
| [docs/reference/SUBMODULES.md](reference/SUBMODULES.md) | integrator | Submodule integration map | `sw/firmware/ctrl`, `protocol-processor`, `third_party/lwSRP`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | current | no recorded contradiction | D0 | reference |
| [docs/reference/TRACE_EVENTS.md](reference/TRACE_EVENTS.md) | firmware developer | What is being logged - the trace event catalogue | `sw/trace` | stale | 2 finding(s): D0-048, D0-049 | D0 | reference |

### docs/templates

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [docs/templates/README-parameters.template.md](templates/README-parameters.template.md) | verification | README-parameters - `<module name(s)>` (TEMPLATE) | `hdl`, `configs`, `sw/builder`, 1722-2016 | current | no recorded contradiction | area lane | module READMEs |
| [docs/templates/README-tests.template.md](templates/README-tests.template.md) | verification | README-tests - `<module name(s)>` (TEMPLATE) | `hdl`, `tb/verilator`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | current | no recorded contradiction | area lane | module READMEs |

### docs/testing

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [docs/testing/726_STREAM_COUNTERS.md](testing/726_STREAM_COUNTERS.md) | bench/qualification | Stream counter packet counts and notification gaps | `tb/verilator/milan_dp`, `tb/tools`, `tb/verilator/adp_tx`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | testing and CI |
| [docs/testing/ASSERTIONS.md](testing/ASSERTIONS.md) | verification | Assertion-based verification with bound SVA checkers | `tb/verilator/ptp_ts`, `tb/common`, `hdl/common` | current | no recorded contradiction | area lane | testing and CI |
| [docs/testing/CI_IMAGE.md](testing/CI_IMAGE.md) | verification | CI tools image | `ci/image`, `scripts`, `tb/verilator/milan_dp` | current | no recorded contradiction | area lane | testing and CI |
| [docs/testing/CI_SIGNATURE.md](testing/CI_SIGNATURE.md) | verification | CI execution signatures | `scripts` | current | no recorded contradiction | area lane | testing and CI |
| [docs/testing/CI_WORKFLOWS.md](testing/CI_WORKFLOWS.md) | verification | CI workflow policy | `scripts`, `sw/litex`, `sw/builder`, Milan v1.2, 1722-2016 | current | no recorded contradiction | area lane | testing and CI |
| [docs/testing/MAILBOX_CI.md](testing/MAILBOX_CI.md) | verification | Mailbox CI ownership | `scripts`, `tb/verilator/mbx` | current | no recorded contradiction | area lane | testing and CI |
| [docs/testing/MILAN_V12_AUDIT_2026-08-16.md](testing/MILAN_V12_AUDIT_2026-08-16.md) | bench/qualification | Milan v1.2 implementation audit, 2026-08-16 | `tb/verilator/milan_dp`, `hdl/milan`, `protocol-processor`, Milan v1.2, 1722.1-2021, 802.1AS | current | no recorded contradiction | area lane | testing and CI |
| [docs/testing/MOVE_PROOF.md](testing/MOVE_PROOF.md) | verification | Move proofs | `scripts`, `scripts/move_proof`, `scripts/proof_fixtures` | current | no recorded contradiction | area lane | testing and CI |
| [docs/testing/PP_SHADOW_BASELINE_RECIPE.md](testing/PP_SHADOW_BASELINE_RECIPE.md) | verification | Protocol processor baseline recipe | `syn/ooc`, `configs/generated`, `sw/builder` | current | no recorded contradiction | area lane | testing and CI |
| [docs/testing/REFACTOR_PROOFS.md](testing/REFACTOR_PROOFS.md) | verification | Refactoring proofs | `scripts`, `syn/yosys`, `sw/builder` | current | no recorded contradiction | area lane | testing and CI |
| [docs/testing/RUNNING_TESTS.md](testing/RUNNING_TESTS.md) | verification | Running the tests | `scripts`, `sw/litex`, `sw/builder` | current | no recorded contradiction | area lane | testing and CI |
| [docs/testing/SIMULATION.md](testing/SIMULATION.md) | verification | Simulation - how the Milan design is simulated and verified | `tb/verilator`, `tb/verilator/milan_dp`, `sw/litex`, Milan v1.2, 1722.1-2021, 802.1Q | current | no recorded contradiction | area lane | testing and CI |
| [docs/testing/TESTING.md](testing/TESTING.md) | verification | Testing & verification - the complete map | `scripts`, `sw/litex`, `tb/verilator/milan_dp`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | stale | 1 finding(s): D0-057 | area lane | testing and CI |
| [docs/testing/evidence/REBASE-REGRESSION-2026-08-01-55a68a45.md](testing/evidence/REBASE-REGRESSION-2026-08-01-55a68a45.md) | verification | REBASE REGRESSION - targeted gate record against 55a68a45 | `scripts`, `tb/verilator` | current | no recorded contradiction | area lane | testing and CI |
| [docs/testing/methodology.md](testing/methodology.md) | verification | Testing methodology - levels, oracles, and the rules every lane is bound by | `scripts`, `tb/tools`, `tests` | current | no recorded contradiction | area lane | testing and CI |

### docs/traceability

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [docs/traceability/MODULE_MATRIX.md](traceability/MODULE_MATRIX.md) | verification | Module ↔ spec ↔ test traceability matrix | 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | reference |
| [docs/traceability/ieee8021as.md](traceability/ieee8021as.md) | verification | IEEE 802.1AS traceability | 802.1AS | current | no recorded contradiction | area lane | reference |
| [docs/traceability/ieee8021q.md](traceability/ieee8021q.md) | verification | Traceability - IEEE 802.1Q-2022 (VLAN / FQTSS-CBS / MRP / MSRP / MVRP) | `hdl/milan`, `tb/verilator/pp_shadow`, `hdl/ieee8021q/filtering`, Milan v1.2, 802.1Q, 802.1AS | current | no recorded contradiction | area lane | reference |

### hdl

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [hdl/common/README-tests.md](../hdl/common/README-tests.md) | verification | `common/common` -- modules & test coverage | `hdl/common` | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/common/csr/README-tests.md](../hdl/common/csr/README-tests.md) | verification | `common/csr` -- modules & test coverage | `hdl/common/csr` | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/common/csr/doc/milan_csr.md](../hdl/common/csr/doc/milan_csr.md) | maintainer | `milan_csr`: the registers | `hdl/common/csr`, `scripts`, `tb/verilator/csr`, 802.1Q | current | no recorded contradiction | area lane | module READMEs |
| [hdl/common/eth_event_counter/README-tests.md](../hdl/common/eth_event_counter/README-tests.md) | verification | `common/eth_event_counter` -- modules & test coverage | `hdl/common/eth_event_counter` | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/common/eth_event_counter/doc/ethernet_events.md](../hdl/common/eth_event_counter/doc/ethernet_events.md) | maintainer | Entity: ethernet_events | `hdl/common/eth_event_counter` | current | no recorded contradiction | area lane | module READMEs |
| [hdl/common/eth_event_counter/doc/event_counter.md](../hdl/common/eth_event_counter/doc/event_counter.md) | maintainer | Entity: event_counter | `hdl/common/eth_event_counter` | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee1722/aaf/README-parameters.md](../hdl/ieee1722/aaf/README-parameters.md) | maintainer | README-parameters - `KL_i2s_playback` | `hdl/ieee1722/aaf`, `configs`, `hdl` | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee1722/aaf/README-tests.md](../hdl/ieee1722/aaf/README-tests.md) | verification | `ieee1722/aaf` -- modules & test coverage | `hdl/ieee1722/aaf`, 1722-2016 | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/ieee1722/aaf/doc/KL_aaf_rx_depacketizer/KL_aaf_rx_depacketizer.md](../hdl/ieee1722/aaf/doc/KL_aaf_rx_depacketizer/KL_aaf_rx_depacketizer.md) | maintainer | Entity: KL_aaf_rx_depacketizer | `hdl/ieee1722/aaf`, `tb/verilator/aaf_audio_loop`, `tb/verilator/avtp_rxmon`, Milan v1.2, 1722-2016 | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee1722/aaf/doc/KL_i2s_playback/KL_i2s_playback.md](../hdl/ieee1722/aaf/doc/KL_i2s_playback/KL_i2s_playback.md) | maintainer | Entity: KL_i2s_playback | `hdl/ieee1722/aaf`, `tb/verilator/i2spb`, `tb/verilator/milan_dp` | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee1722/aaf/doc/TEST_RESULTS.md](../hdl/ieee1722/aaf/doc/TEST_RESULTS.md) | verification | AAF receive path - test results | `hdl/ieee1722/aaf`, `hdl/ieee1722/avtp`, `tb/verilator/aaf` | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee1722/aaf/doc/audio_frontend_family.md](../hdl/ieee1722/aaf/doc/audio_frontend_family.md) | maintainer | Audio capture front-end family - interface contract | `hdl/ieee1722/aaf`, `sw/builder`, `tb/verilator/aes3` | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee1722/avtp/README-tests.md](../hdl/ieee1722/avtp/README-tests.md) | verification | `ieee1722/avtp` -- modules & test coverage | `hdl/ieee1722/avtp`, 1722-2016 | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/ieee1722/avtp/doc/KL_avtp_rx_monitor/KL_avtp_rx_monitor.md](../hdl/ieee1722/avtp/doc/KL_avtp_rx_monitor/KL_avtp_rx_monitor.md) | maintainer | Entity: KL_avtp_rx_monitor | `hdl/ieee1722/avtp`, `tb/verilator/aaf_audio_loop`, `tb/verilator/avtp_rxmon`, Milan v1.2, 1722-2016 | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee1722/avtp/doc/TEST_RESULTS.md](../hdl/ieee1722/avtp/doc/TEST_RESULTS.md) | verification | AAF/AVTP stream field campaign (tsn-gen driven) | `hdl/ieee1722/avtp`, `tb/verilator/tsn_fuzz`, `hdl/ieee1722/aaf` | current | generated page | area lane | module READMEs |
| [hdl/ieee1722/avtp/doc/kl-avtp-common-parser/KL_avtp_common_parser.md](../hdl/ieee1722/avtp/doc/kl-avtp-common-parser/KL_avtp_common_parser.md) | maintainer | Entity: KL_avtp_common_parser | `hdl/ieee1722/avtp`, 1722-2016 | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee1722/crf/README-tests.md](../hdl/ieee1722/crf/README-tests.md) | verification | `ieee1722/crf` -- modules & test coverage | `hdl/ieee1722/crf`, 1722-2016 | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/ieee1722/maap/README-tests.md](../hdl/ieee1722/maap/README-tests.md) | verification | `ieee1722/maap` -- modules & test coverage | `hdl/ieee1722/maap`, 1722-2016 | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/ieee1722/maap/doc/KL_maap/KL_maap.md](../hdl/ieee1722/maap/doc/KL_maap/KL_maap.md) | maintainer | Entity: KL_maap | `hdl/ieee1722/maap`, 1722-2016 | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee17221/adp/README-tests.md](../hdl/ieee17221/adp/README-tests.md) | verification | `ieee17221/adp` -- modules & test coverage | `hdl/ieee17221/adp`, 1722.1-2021 | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/ieee17221/adp/doc/adp_tx_arbiter.md](../hdl/ieee17221/adp/doc/adp_tx_arbiter.md) | maintainer | adp_tx_arbiter | `hdl/ieee17221/adp`, `hdl/milan/doc`, `tb/verilator/adp_tx`, 802.1Q | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee8021as/gptp_plane/README-tests.md](../hdl/ieee8021as/gptp_plane/README-tests.md) | verification | `ieee8021as/gptp_plane` -- modules & test coverage | `hdl/ieee8021as/gptp_plane`, 802.1AS | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/ieee8021as/gptp_plane/doc/TEST_RESULTS.md](../hdl/ieee8021as/gptp_plane/doc/TEST_RESULTS.md) | verification | gPTP/802.1AS field campaign (tsn-gen driven) | `hdl/ieee8021as/gptp_plane`, `gptp-processor`, `tb/verilator/tsn_fuzz`, Milan v1.2, 802.1AS | current | generated page | area lane | module READMEs |
| [hdl/ieee8021as/gptp_tsu/README-tests.md](../hdl/ieee8021as/gptp_tsu/README-tests.md) | verification | `ieee8021as/gptp_tsu` -- modules & test coverage | `hdl/ieee8021as/gptp_tsu`, 802.1AS | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/ieee8021as/gptp_tsu/doc/KL_gptp_tsu.md](../hdl/ieee8021as/gptp_tsu/doc/KL_gptp_tsu.md) | maintainer | Entity: KL_gptp_tsu | `hdl/ieee8021as/gptp_tsu`, `syn/yosys`, `tb/verilator/gptp_tsu`, Milan v1.2, 802.1AS | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee8021as/ptp_timestamp/README-tests.md](../hdl/ieee8021as/ptp_timestamp/README-tests.md) | verification | `ieee8021as/ptp_timestamp` -- modules & test coverage | `hdl/ieee8021as/ptp_timestamp`, 802.1AS | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/ieee8021as/ptp_timestamp/doc/ptp_ts_core.md](../hdl/ieee8021as/ptp_timestamp/doc/ptp_ts_core.md) | maintainer | Entity: ptp_ts_core | `hdl/ieee8021as/ptp_timestamp`, `tb/verilator/ptp_ts`, 802.1AS | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee8021as/ptp_timestamp/doc/ptp_ts_top.md](../hdl/ieee8021as/ptp_timestamp/doc/ptp_ts_top.md) | maintainer | Entity: ptp_ts_top | `hdl/ieee8021as/ptp_timestamp`, `tb/verilator/ptp_ts`, 802.1AS | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee8021as/ptp_timestamp/doc/timestamp_counter.md](../hdl/ieee8021as/ptp_timestamp/doc/timestamp_counter.md) | maintainer | Entity: timestamp_counter | `hdl/ieee8021as/ptp_timestamp`, `tb/verilator/gptp_shadow`, `tb/verilator/ptp` | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee8021q/filtering/README-tests.md](../hdl/ieee8021q/filtering/README-tests.md) | verification | `ieee8021q/filtering` -- modules & test coverage | `hdl/ieee8021q/filtering`, 802.1Q | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/ieee8021q/filtering/doc/tcam.md](../hdl/ieee8021q/filtering/doc/tcam.md) | maintainer | `tcam` - ternary CAM destination-MAC database (design doc) | `hdl/ieee8021q/filtering`, `tb/verilator/tcam` | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee8021q/ts/README-tests.md](../hdl/ieee8021q/ts/README-tests.md) | verification | `ieee8021q/ts` -- modules & test coverage | `hdl/ieee8021q/ts`, 802.1Q | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/ieee8021q/ts/doc/credit_based_shaper/credit_based_shaper.md](../hdl/ieee8021q/ts/doc/credit_based_shaper/credit_based_shaper.md) | maintainer | Entity: credit_based_shaper | `hdl/ieee8021q/ts`, `tb/verilator/cbs`, `tb/verilator/shaper_core`, 802.1Q | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee8021q/ts/doc/traffic_classifier/traffic_classifier.md](../hdl/ieee8021q/ts/doc/traffic_classifier/traffic_classifier.md) | maintainer | Entity: traffic_classifier | `hdl/ieee8021q/ts`, `hdl/common`, `tb/verilator/classifier`, 802.1Q | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee8021q/ts/doc/traffic_controller_802_1q/traffic_controller_802_1q.md](../hdl/ieee8021q/ts/doc/traffic_controller_802_1q/traffic_controller_802_1q.md) | maintainer | Entity: traffic_controller_802_1q | `hdl/ieee8021q/ts`, 802.1Q | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee8021q/ts/doc/traffic_queues/traffic_queues.md](../hdl/ieee8021q/ts/doc/traffic_queues/traffic_queues.md) | maintainer | Entity: traffic_queues | `hdl/ieee8021q/ts` | current | no recorded contradiction | area lane | module READMEs |
| [hdl/ieee8021q/ts/doc/traffic_shaping_core/traffic_shaping_core.md](../hdl/ieee8021q/ts/doc/traffic_shaping_core/traffic_shaping_core.md) | maintainer | Entity: traffic_shaping_core | `hdl/ieee8021q/ts` | current | no recorded contradiction | area lane | module READMEs |
| [hdl/milan/README-tests.md](../hdl/milan/README-tests.md) | verification | `milan/milan` -- modules & test coverage | `hdl/milan` | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/milan/chi/README-tests.md](../hdl/milan/chi/README-tests.md) | verification | `milan/chi` -- modules & test coverage | `hdl/milan/chi` | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/milan/doc/KL_mac_tx_gate.md](../hdl/milan/doc/KL_mac_tx_gate.md) | maintainer | KL_mac_tx_gate | `hdl/milan/doc`, `hdl/milan`, `hdl/ieee17221/adp`, 802.1Q | current | no recorded contradiction | area lane | module READMEs |
| [hdl/milan/doc/KL_nvm_backend.md](../hdl/milan/doc/KL_nvm_backend.md) | maintainer | `KL_nvm_backend`: the device behind the saved state | `hdl/milan/doc`, `hdl/milan`, `scripts` | current | no recorded contradiction | area lane | module READMEs |
| [hdl/milan/doc/KL_pp_shadow.md](../hdl/milan/doc/KL_pp_shadow.md) | maintainer | `KL_pp_shadow`: the protocol processor in the datapath | `hdl/milan/doc`, `hdl/milan`, `tb/verilator/nvm_cosim`, Milan v1.2 | current | no recorded contradiction | area lane | module READMEs |
| [hdl/milan/mailbox/README-tests.md](../hdl/milan/mailbox/README-tests.md) | verification | `milan/mailbox` -- modules & test coverage | `hdl/milan/mailbox` | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/milan/mailbox/doc/KL_mbx_dma.md](../hdl/milan/mailbox/doc/KL_mbx_dma.md) | maintainer | `KL_mbx_dma`: the record mover | `hdl/milan/mailbox`, `hdl/milan/chi`, `tb/verilator/mbx` | current | no recorded contradiction | area lane | module READMEs |
| [hdl/milan/mailbox/doc/KL_mbx_evt.md](../hdl/milan/mailbox/doc/KL_mbx_evt.md) | maintainer | `KL_mbx_evt`: the mailbox's timers and events | `hdl/milan/mailbox`, `sw/mailbox`, `tb/verilator/mbx`, Milan v1.2 | current | no recorded contradiction | area lane | module READMEs |
| [hdl/milan/mailbox/doc/KL_mbx_rx.md](../hdl/milan/mailbox/doc/KL_mbx_rx.md) | maintainer | `KL_mbx_rx`: the receive side of the mailbox | `hdl/milan/mailbox`, `sw/mailbox`, `tb/verilator/mbx` | current | no recorded contradiction | area lane | module READMEs |
| [hdl/milan/mailbox/doc/KL_mbx_tx.md](../hdl/milan/mailbox/doc/KL_mbx_tx.md) | maintainer | `KL_mbx_tx`: the transmit side of the mailbox | `hdl/milan/mailbox`, `sw/mailbox`, `tb/verilator/mbx` | current | no recorded contradiction | area lane | module READMEs |
| [hdl/milan/map/README-parameters.md](../hdl/milan/map/README-parameters.md) | maintainer | README-parameters: `KL_chan_maps`, `KL_map_records`, `KL_map_pkg` | `hdl/milan/map`, `hdl/milan`, `scripts`, 1722.1-2021 | current | no recorded contradiction | area lane | module READMEs |
| [hdl/milan/map/README-tests.md](../hdl/milan/map/README-tests.md) | verification | `milan/map` -- modules & test coverage | `hdl/milan/map` | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/milan/map/doc/KL_chan_maps.md](../hdl/milan/map/doc/KL_chan_maps.md) | maintainer | KL_chan_maps | `hdl/milan/map`, `hdl/milan/query`, `sw/mailbox`, 1722.1-2021 | current | no recorded contradiction | area lane | module READMEs |
| [hdl/milan/map/doc/KL_map_records.md](../hdl/milan/map/doc/KL_map_records.md) | maintainer | KL_map_records | `hdl/milan/map`, `tb/verilator/map_records`, `scripts`, Milan v1.2 | current | no recorded contradiction | area lane | module READMEs |
| [hdl/milan/query/README-parameters.md](../hdl/milan/query/README-parameters.md) | maintainer | README-parameters: `KL_ctr_change_arb`, `KL_counter_query`, `KL_stream_query`, `KL_map_query`, `KL_query_pkg` | `hdl/milan/query`, `hdl/milan`, `hdl/milan/map`, 1722.1-2021 | current | no recorded contradiction | area lane | module READMEs |
| [hdl/milan/query/README-tests.md](../hdl/milan/query/README-tests.md) | verification | `milan/query` -- modules & test coverage | `hdl/milan/query` | current | generated by `docs/traceability/gen_module_matrix.py` | area lane | module READMEs |
| [hdl/milan/query/doc/KL_counter_query.md](../hdl/milan/query/doc/KL_counter_query.md) | maintainer | KL_counter_query | `hdl/milan/query`, `tb/verilator/counter_query`, `sw/mailbox`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | module READMEs |
| [hdl/milan/query/doc/KL_ctr_change_arb.md](../hdl/milan/query/doc/KL_ctr_change_arb.md) | maintainer | KL_ctr_change_arb | `hdl/milan/query`, `tb/verilator/ctr_change_arb`, `sw/mailbox`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | module READMEs |
| [hdl/milan/query/doc/KL_map_query.md](../hdl/milan/query/doc/KL_map_query.md) | maintainer | KL_map_query | `hdl/milan/query`, `tb/verilator/map_query`, `hdl/milan/map`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | module READMEs |
| [hdl/milan/query/doc/KL_stream_query.md](../hdl/milan/query/doc/KL_stream_query.md) | maintainer | KL_stream_query | `hdl/milan/query`, `tb/verilator/stream_query`, `sw/mailbox`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | module READMEs |

### scripts

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [scripts/proof_fixtures/comment_cases/README.md](../scripts/proof_fixtures/comment_cases/README.md) | maintainer | Comment cases reviewers wrote, for the comment-only form of scripts/move_proof.sh | `scripts/proof_fixtures`, `scripts` | current | no recorded contradiction | area lane | module READMEs |
| [scripts/proof_fixtures/move/README.md](../scripts/proof_fixtures/move/README.md) | maintainer | Fixtures of scripts/move_proof.sh | `scripts/proof_fixtures`, `scripts`, `configs/generated` | current | no recorded contradiction | area lane | module READMEs |
| [scripts/proof_fixtures/move_p1/README.md](../scripts/proof_fixtures/move_p1/README.md) | maintainer | The P1 move of scripts/move_proof_selftest.sh --heavy and --docs | `scripts/proof_fixtures`, `scripts`, `syn/yosys` | current | no recorded contradiction | area lane | module READMEs |

### sw

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [sw/README.md](../sw/README.md) | integrator | `sw/` - build the bare-metal Milan SoC | `sw`, `sw/litex`, `scripts` | current | no recorded contradiction | area lane | module READMEs |
| [sw/builder/README-parameters.md](../sw/builder/README-parameters.md) | integrator | End-station builder parameters | `sw/builder`, `configs`, `scripts`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | module READMEs |
| [sw/firmware/ctrl/README.md](../sw/firmware/ctrl/README.md) | firmware developer | ctrl: the bare-metal control-plane firmware (#665) | `sw/firmware/ctrl`, `tests`, `third_party/tsn-c-stack`, Milan v1.2, 1722.1-2021, 1722-2016 | current | no recorded contradiction | area lane | module READMEs |
| [sw/firmware/ctrl/aecp/README.md](../sw/firmware/ctrl/aecp/README.md) | firmware developer | AECP firmware owner | `sw/firmware/ctrl`, `tb/verilator/ctrl_service_budget`, `protocol-processor`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | module READMEs |
| [sw/firmware/ctrl/hal/README.md](../sw/firmware/ctrl/hal/README.md) | firmware developer | hal: the control firmware's hardware abstraction layer (#1098) | `sw/firmware/ctrl`, `sw/firmware/ctrl_nvm`, Milan v1.2 | current | no recorded contradiction | area lane | module READMEs |
| [sw/firmware/ctrl/maap/README.md](../sw/firmware/ctrl/maap/README.md) | firmware developer | Bare-metal MAAP | `sw/firmware/ctrl`, `sw/firmware/gtest`, `third_party/tsn-c-stack`, Milan v1.2, 1722-2016 | current | no recorded contradiction | area lane | module READMEs |
| [sw/firmware/ctrl/plat/README.md](../sw/firmware/ctrl/plat/README.md) | firmware developer | plat: the split placement's control firmware on its target (#665 S3) | `sw/firmware/ctrl`, `tb/verilator/ctrl_split_boot`, `sw/firmware/ctrl_nvm`, Milan v1.2, 1722.1-2021, 802.1AS | current | no recorded contradiction | area lane | module READMEs |
| [sw/firmware/ctrl/plat/litex_vexii/README.md](../sw/firmware/ctrl/plat/litex_vexii/README.md) | firmware developer | litex_vexii: the soft-core SoC's back end (#1098) | `sw/firmware/ctrl` | current | no recorded contradiction | area lane | module READMEs |
| [sw/firmware/ctrl/srp/README.md](../sw/firmware/ctrl/srp/README.md) | firmware developer | Bare-metal MSRP and MVRP | `sw/firmware/ctrl`, `tb/verilator/ctrl_service_budget`, `configs`, Milan v1.2, 1722.1-2021, 802.1Q | current | no recorded contradiction | area lane | module READMEs |
| [sw/firmware/ctrl_nvm/README.md](../sw/firmware/ctrl_nvm/README.md) | firmware developer | ctrl_nvm: the bare-metal saved-state store (#665 F1) | `sw/firmware/ctrl_nvm`, `sw/firmware/ctrl`, `scripts`, Milan v1.2 | current | no recorded contradiction | area lane | module READMEs |
| [sw/firmware/gtest/README.md](../sw/firmware/gtest/README.md) | firmware developer | gtest: the host unit tests of the bare-metal firmware (#665 lane FT) | `sw/firmware/gtest`, `sw/firmware/ctrl`, `sw/firmware/ctrl_nvm` | current | no recorded contradiction | area lane | module READMEs |
| [sw/firmware/nvm_hosttest/README.md](../sw/firmware/nvm_hosttest/README.md) | firmware developer | nvm_hosttest: the saved-state writer on a host model | `sw/firmware/nvm_hosttest`, `scripts`, `sw/firmware/milan_baremetal` | current | no recorded contradiction | area lane | module READMEs |
| [sw/litex/patches/README.md](../sw/litex/patches/README.md) | maintainer | LiteX ecosystem patches | `sw/litex`, `tb/verilator/ctrl_region_decode`, `scripts` | current | no recorded contradiction | area lane | module READMEs |
| [sw/trace/README.md](../sw/trace/README.md) | firmware developer | `sw/trace/` - the CTF fault log | `sw/trace` | current | no recorded contradiction | area lane | module READMEs |

### syn

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [syn/yosys/README.md](../syn/yosys/README.md) | maintainer | Open-toolchain synthesis check (Yosys) - device portability | `syn/yosys`, `scripts`, `tb/verilator`, 1722.1-2021, 802.1Q | current | no recorded contradiction | area lane | module READMEs |
| [syn/yosys/bench/README.md](../syn/yosys/bench/README.md) | maintainer | Yosys single-process bench | `syn/yosys`, `protocol-processor` | current | no recorded contradiction | area lane | module READMEs |

### tb

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [tb/avtp_packet_gen_sv/README.md](../tb/avtp_packet_gen_sv/README.md) | verification | Docs | `tb/avtp_packet_gen_sv` | current | no recorded contradiction | area lane | module READMEs |
| [tb/itests/README.md](../tb/itests/README.md) | verification | Integration testbenches (legacy, Vivado xsim) | `tb/itests`, `tb/avtp_packet_gen_sv`, `tb/common` | current | no recorded contradiction | area lane | module READMEs |
| [tb/utests/802_1q_traffic_shaper/README.md](../tb/utests/802_1q_traffic_shaper/README.md) | verification | Legacy 802.1Q traffic-shaper unit tests (Vivado xsim) | `tb/utests`, `tb/verilator`, `tb/verilator/cbs`, 802.1Q | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/README.md](../tb/verilator/README.md) | verification | Verilator verification harnesses | `tb/verilator`, `scripts`, `syn/yosys`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/aaf/README.md](../tb/verilator/aaf/README.md) | verification | AAF talker checks | `tb/verilator/aaf`, Milan v1.2, 1722-2016 | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/avtp_parser/README.md](../tb/verilator/avtp_parser/README.md) | verification | avtp_parser - the listener ACCEPT VERDICT, at every shipping shape | `tb/verilator/avtp_parser`, `hdl/ieee1722/avtp`, `tb/verilator/avtp_stream`, 1722-2016 | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/avtp_stream/README.md](../tb/verilator/avtp_stream/README.md) | verification | avtp_stream - AVTP stream parser verification | `tb/verilator/avtp_stream`, `hdl/ieee1722/avtp` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/cbs/README.md](../tb/verilator/cbs/README.md) | verification | CBS verification harness (IEEE 802.1Qav credit-based shaper) | `tb/verilator/cbs`, `hdl/common`, `hdl/ieee8021q/ts`, 802.1Q | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/clock_hold/README.md](../tb/verilator/clock_hold/README.md) | verification | clock_hold -- a listener while PTP time is uncertain | `tb/verilator/clock_hold`, `tb/verilator/follow_ring`, `tb/verilator/milan_dp_mclk` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/controller_rate/README.md](../tb/verilator/controller_rate/README.md) | verification | controller_rate - CBS end-to-end shaping/interference regression (bug FIXED; gating) | `tb/verilator/controller_rate`, `tb/verilator/classifier` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/counter_query/README.md](../tb/verilator/counter_query/README.md) | verification | counter_query -- the GET_COUNTERS answer face | `tb/verilator/counter_query`, `hdl/milan/query`, `scripts` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/csr/README.md](../tb/verilator/csr/README.md) | verification | CSR verification harness (`milan_csr` AXI4-Lite control plane) | `tb/verilator/csr`, `hdl/common/csr`, `tb/common` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/csr_page/README.md](../tb/verilator/csr_page/README.md) | verification | csr_page -- the register page against the compiled CSR block | `tb/verilator/csr_page`, `scripts` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/ctr_change_arb/README.md](../tb/verilator/ctr_change_arb/README.md) | verification | ctr_change_arb -- the GET_COUNTERS change arbiter | `tb/verilator/ctr_change_arb`, `hdl/milan/query`, `scripts`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/ctrl_arm_window/README.md](../tb/verilator/ctrl_arm_window/README.md) | verification | The control host interface window on an ARM's bus | `tb/verilator/ctrl_arm_window`, `sw/litex`, `configs/generated` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/ctrl_chi_window/README.md](../tb/verilator/ctrl_chi_window/README.md) | verification | Window simulation (#1097) | `tb/verilator/ctrl_chi_window`, `tb/verilator/ctrl_service_budget`, `sw/litex` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/ctrl_fetch_port/README.md](../tb/verilator/ctrl_fetch_port/README.md) | verification | Fetch port simulation (#1409) | `tb/verilator/ctrl_fetch_port`, `tb/verilator/ctrl_service_budget`, `sw/litex` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/ctrl_reboot/README.md](../tb/verilator/ctrl_reboot/README.md) | verification | REBOOT simulation (#871) | `tb/verilator/ctrl_reboot`, `hdl/milan`, `tb/tools`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/ctrl_region_decode/README.md](../tb/verilator/ctrl_region_decode/README.md) | verification | Region-decode simulation (#791) | `tb/verilator/ctrl_region_decode`, `sw/litex`, `tb/verilator/ctrl_service_budget` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/ctrl_service_budget/README.md](../tb/verilator/ctrl_service_budget/README.md) | verification | Split CPU service budget | `tb/verilator/ctrl_service_budget`, `tb/verilator/nvm_split_target`, `scripts`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/ctrl_service_hooks/README.md](../tb/verilator/ctrl_service_hooks/README.md) | verification | The F2-F5 timing hooks on the target core (#665 S5) | `tb/verilator/ctrl_service_hooks`, `tb/verilator/ctrl_service_budget`, `sw/firmware/ctrl`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/ctrl_split_boot/README.md](../tb/verilator/ctrl_split_boot/README.md) | verification | Split boot simulation (#665 S3) | `tb/verilator/ctrl_split_boot`, `tb/verilator/ctrl_service_budget`, `scripts`, Milan v1.2 | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/ctrl_wire_timing/README.md](../tb/verilator/ctrl_wire_timing/README.md) | verification | Wire timing in the split simulation (#665 S8) | `tb/verilator/ctrl_wire_timing`, `tb/verilator/milan_dp`, `sw/firmware/ctrl`, Milan v1.2, 1722.1-2021, 1722-2016 | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/fw_service_budget/README.md](../tb/verilator/fw_service_budget/README.md) | verification | Firmware service-budget measurement | `tb/verilator/fw_service_budget`, `tb/verilator/nvm_capture_cpu`, Milan v1.2 | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/gptp_ab/README.md](../tb/verilator/gptp_ab/README.md) | verification | gptp_ab -- how well the fabric gPTP plane keeps time | `tb/verilator/gptp_ab`, Milan v1.2, 802.1AS | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/gptp_plane/README.md](../tb/verilator/gptp_plane/README.md) | verification | gptp_plane -- the time-sync plane against the real PHC | `tb/verilator/gptp_plane`, `tb/verilator/gptp_shadow`, `hdl/ieee8021as/ptp_timestamp`, 802.1AS | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/gptp_shadow/README.md](../tb/verilator/gptp_shadow/README.md) | verification | gptp_shadow -- the fabric slice, wide faces, loop closed in fabric | `tb/verilator/gptp_shadow`, `tb/verilator/gptp_plane`, `third_party/verilog-axis` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/gptp_tables/README.md](../tb/verilator/gptp_tables/README.md) | verification | gptp_tables -- per-table lockstep of the fabric gPTP plane | `tb/verilator/gptp_tables`, `scripts`, `tb/verilator/gptp_shadow` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/gptp_tsu/README.md](../tb/verilator/gptp_tsu/README.md) | verification | gptp_tsu -- the timestamp unit for a gPTP in firmware | `tb/verilator/gptp_tsu`, `hdl/ieee8021as/gptp_tsu`, `tb/verilator/gptp_txts` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/gptp_txts/README.md](../tb/verilator/gptp_txts/README.md) | verification | `gptp_txts` - the gPTP egress timestamp closed loop | `tb/verilator/gptp_txts`, `sw/litex`, `hdl/common` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/input_loopback/README.md](../tb/verilator/input_loopback/README.md) | verification | Input-mapped loopback wire test | `tb/verilator/input_loopback`, `tb/verilator/input_loopback_dp`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/input_loopback_dp/README.md](../tb/verilator/input_loopback_dp/README.md) | verification | Enabled parent loopback integration | `tb/verilator/input_loopback_dp`, `tb/verilator/input_loopback` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/map_query/README.md](../tb/verilator/map_query/README.md) | verification | map_query -- the GET_AUDIO_MAP answer face | `tb/verilator/map_query`, `hdl/milan/query`, `scripts`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/map_records/README.md](../tb/verilator/map_records/README.md) | verification | map_records -- the saved channel maps | `tb/verilator/map_records`, `hdl/milan/map`, `scripts`, Milan v1.2 | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/mbx/README.md](../tb/verilator/mbx/README.md) | verification | mbx: the packet-mailbox fabric skeleton, through both bus adapters | `tb/verilator/mbx`, `sw/mailbox`, `sw/firmware/ctrl`, Milan v1.2, 1722-2016 | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/media_grid_align/README.md](../tb/verilator/media_grid_align/README.md) | verification | media_grid_align - the #74 grid-alignment loop, closed over the real NCO | `tb/verilator/media_grid_align`, `tb/verilator/milan_dp` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/media_nco/README.md](../tb/verilator/media_nco/README.md) | verification | `media_nco` - the steerable media sample grid | `tb/verilator/media_nco`, `hdl/ieee1722/crf`, `tb/verilator/capture_coherence`, Milan v1.2 | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/milan_dp/README.md](../tb/verilator/milan_dp/README.md) | verification | milan_dp - the `milan_datapath` integration suite | `tb/verilator/milan_dp`, `scripts`, `sw/firmware/ctrl`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1Q, 802.1AS | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/milan_dp_gm_steps/README.md](../tb/verilator/milan_dp_gm_steps/README.md) | verification | milan_dp_gm_steps: the GM step leg and its controls (#387, #602, #621) | `tb/verilator/milan_dp_gm_steps`, `tb/verilator/milan_dp` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/milan_dp_gptp/README.md](../tb/verilator/milan_dp_gptp/README.md) | verification | AX7101 physical gPTP integration suite | `tb/verilator/milan_dp_gptp`, `scripts`, `tb/verilator/milan_dp` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/milan_dp_mclk/README.md](../tb/verilator/milan_dp_mclk/README.md) | verification | milan_dp_mclk: media-clock following at the root (#629) | `tb/verilator/milan_dp_mclk`, `tb/verilator/milan_dp`, `tb/verilator/clock_hold`, 1722.1-2021, 1722-2016 | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/mmcm_servo/README.md](../tb/verilator/mmcm_servo/README.md) | verification | The media-clock servo's harnesses, and its phase runner clock by clock | `tb/verilator/mmcm_servo` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/nvm_backend/README.md](../tb/verilator/nvm_backend/README.md) | verification | nvm_backend -- the saved-state backing store, graded on bytes | `tb/verilator/nvm_backend`, `scripts`, `hdl/milan` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/nvm_capture_cpu/README.md](../tb/verilator/nvm_capture_cpu/README.md) | verification | Product CPU capture measurement | `tb/verilator/nvm_capture_cpu`, `scripts`, `sw/litex` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/nvm_cosim/README.md](../tb/verilator/nvm_cosim/README.md) | verification | nvm_cosim -- the saved-state snapshot ownership co-simulation | `tb/verilator/nvm_cosim`, `hdl/milan`, `scripts` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/nvm_split_target/README.md](../tb/verilator/nvm_split_target/README.md) | verification | Saved-state store on the split CPU | `tb/verilator/nvm_split_target`, `sw/firmware/ctrl_nvm`, `tb/verilator/ctrl_service_budget`, Milan v1.2, 1722.1-2021 | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/pp_shadow/README.md](../tb/verilator/pp_shadow/README.md) | verification | pp_shadow - milan_datapath with the protocol processor AS the control plane | `tb/verilator/pp_shadow`, `hdl/ieee17221`, `hdl/ieee17221/adp`, Milan v1.2, 1722.1-2021, 802.1Q | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/reboot_ctrl/README.md](../tb/verilator/reboot_ctrl/README.md) | verification | reboot_ctrl -- the end-station reset on an AECP REBOOT | `tb/verilator/reboot_ctrl`, `hdl/milan`, `tb/verilator/pp_shadow` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/stream_query/README.md](../tb/verilator/stream_query/README.md) | verification | stream_query -- the GET_STREAM_INFO, GET_AVB_INFO and GET_AS_PATH answer face | `tb/verilator/stream_query`, `sw/mailbox`, `hdl/milan/query` | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/tsn_fuzz/README.md](../tb/verilator/tsn_fuzz/README.md) | verification | `tsn_fuzz` - IEEE 1722 field-validation campaign | `tb/verilator/tsn_fuzz`, `scripts`, `hdl/ieee1722/avtp`, Milan v1.2, 1722.1-2021, 1722-2016, 802.1AS | current | no recorded contradiction | area lane | module READMEs |
| [tb/verilator/zynq_image_rx/README.md](../tb/verilator/zynq_image_rx/README.md) | verification | What the Zynq-7020 image receives without the receive filter | `tb/verilator/zynq_image_rx`, `sw/litex`, `hdl/ieee8021as/gptp_plane` | current | no recorded contradiction | area lane | module READMEs |

### tests

| Page | Audience | Purpose | Describes | Status | Evidence | Verified | Lane |
|---|---|---|---|---|---|---|---|
| [tests/README.md](../tests/README.md) | verification | AECP Test Strategy | `tests`, `tb/tools`, `scripts`, 1722.1-2021, 1722-2016, 802.1Q | current | no recorded contradiction | area lane | module READMEs |

## Findings

Each statement is quoted exactly from its page.
Its area lane fixes it.

A copy row shows the recorded spelling.
It names the recording page.

Remove an entry once no copy row remains.
An archive copy stays as written.

`Located` says whether the quote is still on its page.
`python3 scripts/docs_inventory.py --findings-dir DIR` writes each finding's line, one file per lane.

A text search misses a wrapped or marked-up copy.
That command still names its line.

| ID | Page | Located | Statement | Contradicted by | Correction |
|---|---|---|---|---|---|
| D0-002 | [README.md](../README.md) | on page | clock-source selection now reaches the media plane's wrapper but nothing there | `hdl/milan/milan_datapath.sv` lines 734-750: the stored CLOCK_SOURCE is resolved in `media_clk_resolve` and consumed by the INTERNAL, CRF and AAF followers (#74, #629) | State that SET_CLOCK_SOURCE selects the followed media clock (INTERNAL, CRF or one AAF input), and link the media-clock following design. |
| D0-003 | [README.md](../README.md) | on page | Stream restart latency after an ACMP rebind (2026-08, OPEN) | #75 is closed; the measurement is `docs/findings/75_RECONNECT_RESTART_MEASUREMENT.md`; the roadmap figure repeats it as open (12 to 90 s) | Retire section P1.6 and the roadmap bullet, and point at the #75 finding. |
| D0-004 | [README.md](../README.md) | on page | **Not the index-bus narrowing** in `KL_lwsrp_ctx.sv` | Commit `eff99a9c` (2026-08-13) deleted the fabric SRP context; no `KL_lwsrp_ctx.sv` is tracked, and `JOIN_TIME_MS_C` (line 447) has no definition in the tree | Remove the analysis of the deleted module with section P1.6. |
| D0-005 | [README.md](../README.md) | on page | is **steerability**. `media_tick_p` is a compile-time constant with no | `hdl/ieee1722/crf/KL_media_nco.sv` (steerable media grid, 2026-08-10) and `hdl/ieee1722/crf/KL_media_grid_align.sv` (#74) replaced the constant divider | Rewrite P1.7 as the current media-clock status (#629, #74) with a link to the media-clock following design, or retire it. |
| D0-023 | [README.md](../README.md) | on page | \| TSN datapath in fabric \| MAC · 802.1Qav CBS · gPTP | Same as D0-019: CAP.CBS reads 0 and no shaper is instantiated since 0x0056 | Remove CBS from the shipping datapath row, or mark it as an earlier measurement on an older image. |
| D0-046 | [README.md](../README.md) | on page | proof (#394) | #394 closed on 2026-09-29; the one-port link loss and return proof is recorded in `docs/findings/599_394_E1_LINK_CYCLES.md`, and the same figure marks the closed #389 as done | Mark the #394 link-loss and return proof done, with a pointer to the finding, as the figure does for #389. |
| D0-047 | [README.md](../README.md) | on page | open is the write side. See the mandatory gaps in | `docs/reference/milan_feature_status.json` `missing_mandatory_aem_operations` is empty and the README's own gated block (lines 136-139) says every mandated operation is served since 0x0002_0054, the setters included (`docs/reference/MILAN_COMPLIANCE_MATRIX.md` rows 5.4.2.5 to 5.4.2.16) | Name what is still open instead (the saved-state cold cycles, Auto Connect, the media plane's adoption of the sampling rate) and link the feature ledger. |
| D0-057 | [docs/fpga/FPGA_DESIGN.md](fpga/FPGA_DESIGN.md) | on page | presentation-time offset is pinned at the Milan 2 ms | Copy of the D0-057 statement on `docs/reference/REGISTER_MAP.md`. `docs/reference/REGISTER_MAP.md`'s own 0x0053 note (lines 351-356): SET_STREAM_INFO is served and "the stored offset feeds the framers' transit entries"; `docs/reference/MILAN_COMPLIANCE_MATRIX.md` row 5.3.7.6 / 4.4.2.1: the 2 ms default is settable via SET_STREAM_INFO and the stamp adds the offset as set | Say that 2 ms is the default and that SET_STREAM_INFO sets each Stream Output's offset, which the framers apply. |
| D0-026 | [docs/guides/VERIFICATION_DEVELOPER.md](guides/VERIFICATION_DEVELOPER.md) | on page | Migen scripts lack one aggregate runner. | `scripts/run_litex_sims.sh` lines 99-108 (`INVENTORY`) and line 150 (`run_aggregate`) run every standalone Migen simulation as one aggregate and refuse a missing or unlisted member; the page itself names the runner at line 23 | Say that `scripts/run_litex_sims.sh` is the aggregate runner of the standalone Migen simulations. |
| D0-027 | [docs/guides/VERIFICATION_DEVELOPER.md](guides/VERIFICATION_DEVELOPER.md) | on page | C has no general harness framework. | `sw/firmware/gtest/README.md` lines 3-13: the bare-metal control-plane firmware and its saved-state store are unit-tested on the host with GoogleTest and GoogleMock through one shared harness, graded by `sw/firmware/ctrl/test/test_ctrl_firmware.py` and `sw/firmware/ctrl_nvm/test/test_ctrl_nvm.py` | Name the shared host harness `sw/firmware/gtest/` for the control-plane firmware's C (`sw/firmware/gtest/README.md` lines 3-13). Call `sw/trace/test_trace_roundtrip.py` the round-trip of the supplied `sw/trace/` producer, and state separately that the shipping image does not link that producer (`sw/firmware/milan_baremetal/Makefile` line 6; D0-048). |
| D0-066 | [docs/guides/VERIFICATION_DEVELOPER.md](guides/VERIFICATION_DEVELOPER.md) | on page | \| C with Python \| Shipping trace producer \| | Same as D0-048: `sw/firmware/milan_baremetal/Makefile` line 6 builds `milan_baremetal.o` alone, and nothing outside `sw/trace/` includes `milan_trace.h`, so `sw/trace/test_trace_roundtrip.py` grades the supplied producer and not the shipping image | Write "Supplied trace producer", not linked by the shipping image (`sw/firmware/milan_baremetal/Makefile` line 6; `sw/trace/test_trace_roundtrip.py` lines 17-18 compile it on the host; D0-048). |
| D0-057 | [docs/history/v1/NXN_ARCHITECTURE.md (historical)](history/v1/NXN_ARCHITECTURE.md) | on page | presentation-time offset is pinned at the Milan 2 ms | Copy of the D0-057 statement on `docs/reference/REGISTER_MAP.md`. `docs/reference/REGISTER_MAP.md`'s own 0x0053 note (lines 351-356): SET_STREAM_INFO is served and "the stored offset feeds the framers' transit entries"; `docs/reference/MILAN_COMPLIANCE_MATRIX.md` row 5.3.7.6 / 4.4.2.1: the 2 ms default is settable via SET_STREAM_INFO and the stamp adds the offset as set | Say that 2 ms is the default and that SET_STREAM_INFO sets each Stream Output's offset, which the framers apply. |
| D0-057 | [docs/history/v1/SPEC_TRACEABILITY.md (historical)](history/v1/SPEC_TRACEABILITY.md) | on page | presentation-time offset is pinned at the Milan 2 ms | Copy of the D0-057 statement on `docs/reference/REGISTER_MAP.md`. `docs/reference/REGISTER_MAP.md`'s own 0x0053 note (lines 351-356): SET_STREAM_INFO is served and "the stored offset feeds the framers' transit entries"; `docs/reference/MILAN_COMPLIANCE_MATRIX.md` row 5.3.7.6 / 4.4.2.1: the 2 ms default is settable via SET_STREAM_INFO and the stamp adds the offset as set | Say that 2 ms is the default and that SET_STREAM_INFO sets each Stream Output's offset, which the framers apply. |
| D0-040 | [docs/history/v1/reference/MILAN_V12_DEPENDENCY_MATRIX.md (historical)](history/v1/reference/MILAN_V12_DEPENDENCY_MATRIX.md) | on page | **Nothing in this device persists a binding across a power cycle** | Copy of the D0-040 statement on `docs/reference/REGISTER_MAP_CLASSES.md`. `docs/design/SAVED_STATE_MATERIALIZATION.md` line 163: the binding survives a cold power cycle on silicon since 2026-09-21 (#70), through `KL_nvm_backend` (`hdl/milan/KL_pp_shadow.sv` line 1128) and the firmware journal writer (`sw/firmware/milan_baremetal/milan_baremetal.c` lines 1405 and 1656); only this retired journal-ingest CSR face is a structural zero (`hdl/milan/milan_datapath.sv` line 6709) | Keep the row a structural zero for its CSR face and point at the saved-state store that does persist bindings (`PP_NVM_*`, 0x934-0x93C). |
| D0-040 | [docs/history/v1/reference/PROTOCOL_TRACEABILITY.md (historical)](history/v1/reference/PROTOCOL_TRACEABILITY.md) | on page | **Nothing in this device persists a binding across a power cycle** | Copy of the D0-040 statement on `docs/reference/REGISTER_MAP_CLASSES.md`. `docs/design/SAVED_STATE_MATERIALIZATION.md` line 163: the binding survives a cold power cycle on silicon since 2026-09-21 (#70), through `KL_nvm_backend` (`hdl/milan/KL_pp_shadow.sv` line 1128) and the firmware journal writer (`sw/firmware/milan_baremetal/milan_baremetal.c` lines 1405 and 1656); only this retired journal-ingest CSR face is a structural zero (`hdl/milan/milan_datapath.sv` line 6709) | Keep the row a structural zero for its CSR face and point at the saved-state store that does persist bindings (`PP_NVM_*`, 0x934-0x93C). |
| D0-057 | [docs/history/v1/reference/PROTOCOL_TRACEABILITY.md (historical)](history/v1/reference/PROTOCOL_TRACEABILITY.md) | on page | presentation-time offset is pinned at the Milan 2 ms | Copy of the D0-057 statement on `docs/reference/REGISTER_MAP.md`. `docs/reference/REGISTER_MAP.md`'s own 0x0053 note (lines 351-356): SET_STREAM_INFO is served and "the stored offset feeds the framers' transit entries"; `docs/reference/MILAN_COMPLIANCE_MATRIX.md` row 5.3.7.6 / 4.4.2.1: the 2 ms default is settable via SET_STREAM_INFO and the stamp adds the offset as set | Say that 2 ms is the default and that SET_STREAM_INFO sets each Stream Output's offset, which the framers apply. |
| D0-057 | [docs/history/v1/testing/MILAN_COMPLIANCE_MATRIX.md (historical)](history/v1/testing/MILAN_COMPLIANCE_MATRIX.md) | on page | presentation-time offset is pinned at the Milan 2 ms | Copy of the D0-057 statement on `docs/reference/REGISTER_MAP.md`. `docs/reference/REGISTER_MAP.md`'s own 0x0053 note (lines 351-356): SET_STREAM_INFO is served and "the stored offset feeds the framers' transit entries"; `docs/reference/MILAN_COMPLIANCE_MATRIX.md` row 5.3.7.6 / 4.4.2.1: the 2 ms default is settable via SET_STREAM_INFO and the stamp adds the offset as set | Say that 2 ms is the default and that SET_STREAM_INFO sets each Stream Output's offset, which the framers apply. |
| D0-040 | [docs/history/v1/testing/PDU_GETTER_SETTER_VERIFICATION.md (historical)](history/v1/testing/PDU_GETTER_SETTER_VERIFICATION.md) | on page | **Nothing in this device persists a binding across a power cycle** | Copy of the D0-040 statement on `docs/reference/REGISTER_MAP_CLASSES.md`. `docs/design/SAVED_STATE_MATERIALIZATION.md` line 163: the binding survives a cold power cycle on silicon since 2026-09-21 (#70), through `KL_nvm_backend` (`hdl/milan/KL_pp_shadow.sv` line 1128) and the firmware journal writer (`sw/firmware/milan_baremetal/milan_baremetal.c` lines 1405 and 1656); only this retired journal-ingest CSR face is a structural zero (`hdl/milan/milan_datapath.sv` line 6709) | Keep the row a structural zero for its CSR face and point at the saved-state store that does persist bindings (`PP_NVM_*`, 0x934-0x93C). |
| D0-040 | [docs/history/v1/testing/PROTOCOL_SWEEP_PLAN.md (historical)](history/v1/testing/PROTOCOL_SWEEP_PLAN.md) | on page | **Nothing in this device persists a binding across a power cycle** | Copy of the D0-040 statement on `docs/reference/REGISTER_MAP_CLASSES.md`. `docs/design/SAVED_STATE_MATERIALIZATION.md` line 163: the binding survives a cold power cycle on silicon since 2026-09-21 (#70), through `KL_nvm_backend` (`hdl/milan/KL_pp_shadow.sv` line 1128) and the firmware journal writer (`sw/firmware/milan_baremetal/milan_baremetal.c` lines 1405 and 1656); only this retired journal-ingest CSR face is a structural zero (`hdl/milan/milan_datapath.sv` line 6709) | Keep the row a structural zero for its CSR face and point at the saved-state store that does persist bindings (`PP_NVM_*`, 0x934-0x93C). |
| D0-057 | [docs/history/v1/traceability/milan-v12.md (historical)](history/v1/traceability/milan-v12.md) | on page | presentation-time offset is pinned at the Milan 2 ms | Copy of the D0-057 statement on `docs/reference/REGISTER_MAP.md`. `docs/reference/REGISTER_MAP.md`'s own 0x0053 note (lines 351-356): SET_STREAM_INFO is served and "the stored offset feeds the framers' transit entries"; `docs/reference/MILAN_COMPLIANCE_MATRIX.md` row 5.3.7.6 / 4.4.2.1: the 2 ms default is settable via SET_STREAM_INFO and the stamp adds the offset as set | Say that 2 ms is the default and that SET_STREAM_INFO sets each Stream Output's offset, which the framers apply. |
| D0-034 | [docs/integration/AXIS_CORES_ON_BAREMETAL_SOC.md](integration/AXIS_CORES_ON_BAREMETAL_SOC.md) | on page | may cross clock domains only with a complete-packet asynchronous FIFO. | `sw/litex/milan_soc.py` lines 1553-1583 and 1871-1873: the shipping MAC adapter crosses each direction with a 16-beat buffered `stream.ClockDomainCrossing` (`_AXIS_CDC_DEPTH`, line 1413), not a complete-packet FIFO; the store-and-forward `PacketFIFO` (`tx_sf`, line 1810) is a separate transmit stage in the sys domain, and `configs/endstation_ax7101_1x1_tdm8.yaml` lines 43-44 put the datapath at 50 MHz against a 100 MHz sys clock, so the crossing is live | State the shipping crossing: a 16-beat buffered asynchronous FIFO per direction, with a store-and-forward packet FIFO before the MAC core on transmit; say what a port must preserve instead of naming a FIFO type the shipping SoC does not use. |
| D0-011 | [docs/integration/BAREMETAL_FIRMWARE.md](integration/BAREMETAL_FIRMWARE.md) | on page | pending #403, which decides the receive-filter posture | #403 closed as completed on 2026-09-26; `sw/litex/boot_policy.py` line 58 generates `MILAN_MAC_CTRL_SET` (bit 3), written at `sw/firmware/milan_baremetal/milan_baremetal.c` line 1827 | Name the generated `MILAN_MAC_CTRL_SET` word and drop the pending reference. |
| D0-012 | [docs/integration/BAREMETAL_FIRMWARE.md](integration/BAREMETAL_FIRMWARE.md) | on page | `srp.talker_declare_at_reset`, pending #400 | #400 closed as completed on 2026-09-26; the firmware writes `MILAN_LWSRP_CTRL_RESET \| 3u` at `sw/firmware/milan_baremetal/milan_baremetal.c` line 1833 | Drop the pending reference and state the forced bits as the shipped behaviour. |
| D0-013 | [docs/integration/BAREMETAL_FIRMWARE.md](integration/BAREMETAL_FIRMWARE.md) | on page | block count `MILAN_N_TALKERS` + 1 in `[15:8]` | `sw/litex/boot_policy.py` line 56: `MILAN_MAAP_CTRL_BOOT` is `len(stream_outputs) << 8 \| 1`, so the extra block exists only when the CRF output is declared | Write the generated `MILAN_MAAP_CTRL_BOOT`: one block per declared AAF output, plus one when the CRF output is enabled. |
| D0-061 | [docs/integration/BAREMETAL_FIRMWARE.md](integration/BAREMETAL_FIRMWARE.md) | on page | writes these words in this order and no others | `sw/firmware/milan_baremetal/milan_baremetal.c` line 1828: `configure_fabric()` also writes `MILAN_TCAM_CTRL` (0x700) with `MILAN_TCAM_CTRL_BOOT` = 1 (`sw/litex/boot_policy.py` line 59), right after `MAC_CTRL`; the table has no `TCAM_CTRL` row | Add the `TCAM_CTRL` (`0x700`) row between `MAC_CTRL` and `AAF_CTRL`: value `MILAN_TCAM_CTRL_BOOT` (1), the existing accept-all posture. |
| D0-062 | [docs/integration/BAREMETAL_FIRMWARE.md](integration/BAREMETAL_FIRMWARE.md) | on page | record below is the shipping option-on measurement; an elaboration estimate | The record below measures commit `1e80a106` (2026-08-19, line 2291): 15,849 of 15,850 slices and +0.033 ns WNS. The shipping route has moved since: the #787 re-pin record in `docs/reference/SUBMODULES.md` lines 511-517 and `docs/design/AREA_BUDGET.md` lines 149-150 gives +0.365 ns WNS with 63 of 15,850 slices free at processor `a9e84b66`, and the resource records live in `docs/design/AREA_BUDGET.md` | Call the table the first option-on record (commit `1e80a106`) and point at the current shipping route record instead of naming this one the shipping measurement. |
| D0-010 | [docs/integration/BOARD_PORTING_AX7101.md](integration/BOARD_PORTING_AX7101.md) | on page | acceptance remains on [#599](https://github.com/kebag-logic/milan-fpga/issues/599). | #599 closed as completed on 2026-09-29; the bench result is `docs/findings/599_394_E1_LINK_CYCLES.md` | Point at the #599 link-cycle finding instead of an open issue. |
| D0-038 | [docs/integration/BOARD_PORTING_AX7101.md](integration/BOARD_PORTING_AX7101.md) | on page | `s7ddrphy.A7DDRPHY` + `add_sdram(module=MT41J256M16, l2_cache_size=8192)` behind a new | `sw/litex/milan_soc.py` lines 3270-3274: `add_staged_sdram(..., l2_cache_size = 0)` with the comment "The product profile is cacheless end to end"; line 4301 refuses any `--l2-bytes` in the bare-metal profile | Write `l2_cache_size=0` and say the product SoC is cacheless. |
| D0-039 | [docs/integration/BOARD_PORTING_AX7101.md](integration/BOARD_PORTING_AX7101.md) | on page | `./sw/litex/milan_soc.py --full --xlen 64` elaborates and **exports a P&R-ready | `sw/litex/milan_soc.py` lines 3963-3966 make `baremetal` the only `--software-profile`, and lines 4298-4300 refuse it unless `--xlen 32`, so the command exits with an argument error instead of elaborating | Give the current elaboration command (RV32, the bare-metal profile) or mark section 4 as the dated record of an earlier RV64 build; the Contents entry repeats the same command. |
| D0-063 | [docs/integration/INTEGRATION_GUIDE.md](integration/INTEGRATION_GUIDE.md) | on page | The processor answers four Stream Input fields itself. | `protocol_processor_top.sv` in the `protocol-processor` submodule, lines 3624-3648 (`gsi_answer`, processor pin `a9e84b66`; lines 3573-3585 at `f65c8ff7`): for a Stream Input it writes five fields itself, the page's four and selector 6's `stream_vlan_id` [63:48] from its `bound_vlan_r` (line 3632), and it also masks selectors 0, 2 and 4 while the input is unsettled (lines 3639-3645). `hdl/milan/milan_datapath.sv` lines 6444-6445 say the same of the VLAN | Give each Stream Input word and flag its writer. Selector 0: `milan_datapath` writes every flag (`hdl/milan/milan_datapath.sv` lines 6194-6217), and while the input is unsettled the processor clears STREAM_ID_VALID, STREAM_DEST_MAC_VALID and STREAM_VLAN_ID_VALID (`0x52000000`, `protocol_processor_top.sv` in the `protocol-processor` submodule, line 3641). Selectors 1 (stream_format) and 3 (msrp_accumulated_latency): `milan_datapath` (lines 6401 and 6421). Selector 2 (stream_id): `milan_datapath` (line 6413), and the processor answers 0 while unsettled (top line 3642). Selector 4: `milan_datapath` writes stream_dest_mac [63:16] (line 6430), and the processor answers 0 there while unsettled (top line 3643); the processor writes msrp_failure_code [15:8] (top line 3628). Selector 5 (msrp_failure_bridge_id) and selector 7 (probing_status, acmp_status): the processor alone, never asked of `milan_datapath` (top lines 3593-3595, 3629, 3633). Selector 6: the processor writes stream_vlan_id [63:48], `bound_vlan_r` when settled and 0 otherwise (top lines 3631-3632); `milan_datapath` writes [47:0] (line 6451). A Stream Output's words pass through from `milan_datapath` unchanged (top line 3626). |
| D0-064 | [docs/integration/INTEGRATION_GUIDE.md](integration/INTEGRATION_GUIDE.md) | on page | `milan_datapath` answers every other word and every validity flag. | `protocol_processor_top.sv` in the `protocol-processor` submodule, lines 3631-3632 replace selector 6's VLAN and lines 3639-3645 clear `0x52000000`, the stream_id and the destination MAC while the input is unsettled, on the answer the wire carries; `hdl/milan/milan_datapath.sv` lines 6048-6053 state that it cannot see probing_status, so the processor applies that rule | Say that `milan_datapath` gathers the other words and the flags (`hdl/milan/milan_datapath.sv` lines 6194-6217 and 6392-6456), and that the processor's answer is final for a Stream Input: `protocol_processor_top.sv` in the `protocol-processor` submodule, lines 3624-3648 pass the gathered data through, then replace the VLAN and mask the three flags and two identity fields while the input is unsettled, which is probing_status other than PROBING_COMPLETED (lines 3621-3622). Keep the gather data as the parent's. D0-063 lists each word. |
| D0-065 | [docs/integration/INTEGRATION_GUIDE.md](integration/INTEGRATION_GUIDE.md) | on page | Never add a second source for the processor's four fields. | Same as D0-063: the processor owns five Stream Input fields, the VLAN included (`protocol_processor_top.sv` in the `protocol-processor` submodule, lines 3631-3632; `hdl/milan/milan_datapath.sv` lines 6444-6445) | Name all five: probing_status, acmp_status, msrp_failure_code, msrp_failure_bridge_id and stream_vlan_id (`protocol_processor_top.sv` in the `protocol-processor` submodule, lines 3628-3633). |
| D0-024 | [docs/integration/QSPI_FLASHBOOT.md](integration/QSPI_FLASHBOOT.md) | re-verify: quote not found | was deleted 2026-08-13 with this repository's own AECP/AEM engine, so nothing | `sw/firmware/milan_baremetal/milan_baremetal.c` lines 329-331 put saved-state slots A and B in `MILAN_FLASH_JOURNAL_OFFSET`, the `journal` range of `sw/litex/milan_soc.py` line 173; `nvm_commit()` (`sw/firmware/milan_baremetal/milan_baremetal.c` line 1405) erases, programs and verifies the alternate slot, and `nvm_boot()` (line 1656, called at line 1914) judges both slots at every boot | Say that the `journal` range holds the bare-metal firmware's two 64 KiB saved-state slots, written alternately and judged at every boot, which is why a reflash must not erase it; the `user` range stays reserved and unused. |
| D0-025 | [docs/integration/QSPI_FLASHBOOT.md](integration/QSPI_FLASHBOOT.md) | re-verify: quote not found | the protocol processor's NVM face is answered by a blank-flash responder, so a | `hdl/milan/KL_pp_shadow.sv` line 1128 instantiates `KL_nvm_backend` behind the processor's NVM face; `docs/design/SAVED_STATE_MATERIALIZATION.md` line 163 records the binding surviving a cold power cycle on silicon since 2026-09-21 (#70) | State that the restore walk reads the saved records back from the journal and that the binding survives a power cycle on silicon (#70); keep separate what is still owed physically: no board cold cycle grades the names or the channel maps yet (`docs/design/SAVED_STATE_MATERIALIZATION.md` lines 15-16 and 23). |
| D0-035 | [docs/integration/QSPI_FLASHBOOT.md](integration/QSPI_FLASHBOOT.md) | on page | The AEM copy goes through the BIOS's `copy_image_from_flash_to_ram`, so the | `sw/firmware/milan_baremetal/milan_baremetal.c` lines 1860-1892: `load_aem_image()` checks the `AEMI` magic, copies `MILAN_AEM_IMAGE_BYTES` with its own loop and then compares the CRC32 with the compiled-in `MILAN_AEM_IMAGE_CRC32`; nothing under `sw/` calls `copy_image_from_flash_to_ram` | Name `load_aem_image()` (`sw/firmware/milan_baremetal/milan_baremetal.c` lines 1860-1892) and its two rejection checks: a bad `AEMI` magic before the copy (lines 1869-1873) and a CRC32 mismatch after it (lines 1877-1883). State that `MILAN_AEM_IMAGE_BYTES` only bounds the copy and the CRC (lines 1874-1878), and that no length is compared or rejected. Keep the consequence: a failed check leaves the entity disabled (lines 1913 and 1915, `entity_advertise()` takes the verdict). |
| D0-036 | [docs/integration/QSPI_FLASHBOOT.md](integration/QSPI_FLASHBOOT.md) | on page | reachable with the standard quad read (`READ_1_1_4`, 0x6B). `mode="4x"` drives all four DQ, | `sw/litex/milan_soc.py` lines 3287-3302: the AX7101 uses `N25Q128A13(SpiCodes.READ_1_1_1_FAST)` with `add_spi_flash(mode="1x", clk_freq=int(12.5e6))`, because the quad read CRC-failed non-deterministically on silicon (2026-07-08); line 3309 skips the BIOS frequency calibration | State the single-lane fast read (0x0B, 1-1-1) at the 12.5 MHz request with `SPIFLASH_SKIP_FREQ_INIT`, and why the quad read was dropped. |
| D0-037 | [docs/integration/QSPI_FLASHBOOT.md](integration/QSPI_FLASHBOOT.md) | on page | `ax8x8` and `arty` differ from `ax7101` only in dataplane shape: | `sw/litex/build.sh` lines 382-399: `ax8x8` has never produced a bitstream, and `arty` is a retired DUT on another board (datapath 50 MHz, sys 83.333 MHz); `sw/litex/milan_soc.py` lines 3282-3288 give the Arty an S25FL128S on `READ_1_1_1` | Say that the named configs share the {bitstream, AEM} manifest, that `ax8x8` differs in dataplane shape and has not been built, and that `arty` is a retired DUT on another board. |
| D0-019 | [docs/reference/FR_NFR.md](reference/FR_NFR.md) | on page | \| **FR-QOS-01..03** \| **MET** \| Classifier + CBS untouched; | `docs/reference/EGRESS_QUEUE_MAP.md` lines 3-8 and `csr_default` in `hdl/common/csr/milan_csr.sv` (CAP.CBS = 0): since VERSION 0x0056 `milan_datapath` instantiates no classifier or shaper; the same page says so at lines 50 and 228-230 | Mark FR-QOS-01 and FR-QOS-02 not met in the product (the blocks exist and are verified, but are not instantiated), and keep FR-QOS-03 as the processor's admission ceiling. |
| D0-020 | [docs/reference/FR_NFR.md](reference/FR_NFR.md) | on page | 802.1Q / 802.1Qav *(already in HW)* | Same as D0-019: the classifier and CBS are not instantiated in the shipping datapath | Drop the already-in-HW marker, or say the blocks are verified but not instantiated. |
| D0-021 | [docs/reference/MILAN_COMPLIANCE_MATRIX.md](reference/MILAN_COMPLIANCE_MATRIX.md) | on page | \| 8.6.8.1 \| strict priority (non-CBS queues) \| fabric \| implemented | `docs/reference/EGRESS_QUEUE_MAP.md` lines 3-8: `milan_datapath` does not instantiate the shaper since 0x0056; the page describes the shipping image (line 3) | Mark the row as verified RTL that is not instantiated in the shipping image. |
| D0-022 | [docs/reference/MILAN_COMPLIANCE_MATRIX.md](reference/MILAN_COMPLIANCE_MATRIX.md) | on page | \| 8.6.8.2 \| credit-based shaper: idleSlope/sendSlope, transmitAllowed | Same as D0-021 | Mark the row as verified RTL that is not instantiated in the shipping image. |
| D0-029 | [docs/reference/MILAN_COMPLIANCE_MATRIX.md](reference/MILAN_COMPLIANCE_MATRIX.md) | on page | \| 9.4 / 9.6 \| C-TAG TPID 0x8100; TCI = PCP·DEI·VID \| fabric \| implemented | `hdl/milan/milan_datapath.sv` lines 684-694: the classifier the row cites as evidence is not instantiated since VERSION 0x0056; the shipping C-TAG is written by `KL_aaf_packetizer` (`hdl/ieee1722/aaf/KL_aaf_packetizer.sv` line 514) and `KL_crf_tx` (`hdl/ieee1722/crf/KL_crf_tx.sv` `frame_bytes`) and read by `avtp_stream_parser` (`hdl/ieee1722/avtp/avtp_stream_parser.sv` line 159), all instantiated in `milan_datapath` | Cite the instantiated framers and stream parser as the evidence instead of the uninstantiated classifier. |
| D0-030 | [docs/reference/MILAN_COMPLIANCE_MATRIX.md](reference/MILAN_COMPLIANCE_MATRIX.md) | on page | \| 6.9.3 / 6.9.4 \| PCP encoding on transmit; priority regeneration on receive \| fabric \| implemented | `hdl/milan/milan_datapath.sv` lines 684-694: receive priority regeneration is the classifier's (`CLS_PRIO_REGEN`), which `milan_datapath` does not instantiate since VERSION 0x0056; `git grep` finds no instance of `traffic_classifier` outside its own sources | Keep the transmit half (AAF and CRF TCI bytes) as implemented and mark receive priority regeneration as verified RTL that is not instantiated in the shipping image. |
| D0-031 | [docs/reference/MILAN_COMPLIANCE_MATRIX.md](reference/MILAN_COMPLIANCE_MATRIX.md) | on page | \| 8.6.6 + Table 8-4 \| queue per traffic class \| fabric \| implemented | Same as D0-030: no per-class queue bank (`traffic_queues`) is instantiated in `milan_datapath`, and `docs/reference/EGRESS_QUEUE_MAP.md` lines 3-8 say so | Mark the row as verified RTL that is not instantiated in the shipping image. |
| D0-032 | [docs/reference/MILAN_COMPLIANCE_MATRIX.md](reference/MILAN_COMPLIANCE_MATRIX.md) | on page | granted slope drives the class-A queue's idleSlope | `hdl/milan/milan_datapath.sv` lines 8583-8589: no shaper reads the slope or the verdict; the granted slope reaches only the `LWSRP_STATUS[9]` and `LWSRP_SLOPE` (0x698) diagnostics | Say that the granted slope reaches only the two diagnostics and that no shaper consumes it in the shipping image; keep the TSpec half. |
| D0-045 | [docs/reference/MILAN_COMPLIANCE_MATRIX.md](reference/MILAN_COMPLIANCE_MATRIX.md) | on page | \| 8.4.2.2 / 8.4.3 \| event messages timestamped at the reference plane; general messages never \| fabric (`ptp_ts_core/top`) \| | `hdl/milan/milan_datapath.sv` lines 684-687: the `ptp_ts_top` TX/RX record stampers left the datapath with the retired target (#259); the shipping event timestamps are the gPTP plane's RX-tap stamp and its reconstructed launch (`hdl/milan/milan_datapath.sv` lines 8843-8849, #360; `hdl/ieee8021as/gptp_plane/KL_gptp_txret.sv`) | Name the gPTP plane's RX tap and launch reconstruction as the owner and its suites (`tb/verilator/gptp_txts`, `tb/verilator/gptp_shadow`) as the evidence. |
| D0-050 | [docs/reference/PP_DESCRIPTOR_OWNERSHIP.md](reference/PP_DESCRIPTOR_OWNERSHIP.md) | on page | \| arty_current \| 32 \| 5792 \| 2 / 1 \| 1 / 1 \| 16 / 1 \| 1 / 2 \| | `python3 scripts/audit_pp_descriptors.py --output <file>` at this head measures 33 descriptors and 5952 bytes for arty_current, 68/10728 for arty_4x4, 100/15976 for arty_8ch, 42/7512 for ax7101_1x1_tdm8 and 124/19520 for ax7101_8x8; the CLOCK_DOMAIN offsets are 4008, 7120, 10320, 4928 and 12576 (the page's second table says 3920, 6768, 9968, 4840, 11872): the tables predate one INPUT_STREAM clock source per AAF input (#629) | Regenerate both measurement tables from the audit receipt at the head the page states. |
| D0-051 | [docs/reference/PP_DESCRIPTOR_OWNERSHIP.md](reference/PP_DESCRIPTOR_OWNERSHIP.md) | on page | All singleton counts are one; CLOCK_SOURCE count is two. | The same audit: the CONFIGURATION descriptor counts 3 CLOCK_SOURCEs on arty_current and ax7101_1x1_tdm8, 6 on arty_4x4 and arty_8ch, 10 on ax7101_8x8 (INTERNAL, CRF and one per AAF input, #629; the page's own row L6 at line 91 says so) | State the CLOCK_SOURCE count as 2 plus the AAF input count, per configuration. |
| D0-052 | [docs/reference/PP_DESCRIPTOR_OWNERSHIP.md](reference/PP_DESCRIPTOR_OWNERSHIP.md) | on page | Every domain's source list is exactly `[0,1]`. | The same audit: the CLOCK_DOMAIN source lists are [0..2] (arty_current, ax7101_1x1_tdm8), [0..5] (arty_4x4, arty_8ch) and [0..9] (ax7101_8x8), with lengths 82, 88 and 96 | Give the measured source lists and lengths, and the AAF-input entries the CRF-only text omits. |
| D0-053 | [docs/reference/PP_DESCRIPTOR_OWNERSHIP.md](reference/PP_DESCRIPTOR_OWNERSHIP.md) | re-verify: quote not found | \| arty_current \| `0x001BC50AC1000005` \| pin \| | The same audit: the entity_model_id values are 0x001BC50AC1000006 (arty_current, pin), 0x001BC549808B210C (arty_4x4), 0x001BC55491CCAA9B (arty_8ch), 0x001BC5C1935893E1 (ax7101_1x1_tdm8) and 0x001BC5572467AF35 (ax7101_8x8), all five different from the table | Regenerate the identity table from the audit receipt, or state the head it was measured at. |
| D0-054 | [docs/reference/PP_DESCRIPTOR_OWNERSHIP.md](reference/PP_DESCRIPTOR_OWNERSHIP.md) | on page | On arty_4x4, image byte 6741 changes; the ID remains unchanged. | The same audit's identity probe at this head: the reset_time control changes image byte 7093 and the model ID stays 0x001BC549808B210C (the page's next line quotes 0x001BC557FC6ABBC8); the residue it reproduces (#495) still holds | Update the byte offset and the quoted ID from the audit receipt. |
| D0-055 | [docs/reference/PP_DESCRIPTOR_OWNERSHIP.md](reference/PP_DESCRIPTOR_OWNERSHIP.md) | on page | Each accepted; no semantic refusal | `python3 scripts/audit_pp_descriptors.py` at this head: the packer probes for L10 (nine rate words, offset 143, count/extent mismatch, one byte short), L6 (source list reversed), L4 (buffer 2125999 ns, 47 formats) and L1, L2, L7, L8, L9 and ADP are all refused, by the processor's default model lint that #661 adopted (processor PR #144; the page's own lines 28 and 183 say so); the table records the earlier audit pin | Regenerate the processor rows from the current receipt, or mark the table as the record of the earlier pin and drop the PP60 defence-in-depth sentence that the lint has discharged. |
| D0-057 | [docs/reference/REGISTER_MAP.md](reference/REGISTER_MAP.md) | re-verify: quote not found | presentation-time offset is pinned at the Milan 2 ms | `docs/reference/REGISTER_MAP.md`'s own 0x0053 note (lines 351-356): SET_STREAM_INFO is served and "the stored offset feeds the framers' transit entries"; `docs/reference/MILAN_COMPLIANCE_MATRIX.md` row 5.3.7.6 / 4.4.2.1: the 2 ms default is settable via SET_STREAM_INFO and the stamp adds the offset as set | Say that 2 ms is the default and that SET_STREAM_INFO sets each Stream Output's offset, which the framers apply. |
| D0-040 | [docs/reference/REGISTER_MAP_CLASSES.md](reference/REGISTER_MAP_CLASSES.md) | re-verify: quote not found | **Nothing in this device persists a binding across a power cycle** | `docs/design/SAVED_STATE_MATERIALIZATION.md` line 163: the binding survives a cold power cycle on silicon since 2026-09-21 (#70), through `KL_nvm_backend` (`hdl/milan/KL_pp_shadow.sv` line 1128) and the firmware journal writer (`sw/firmware/milan_baremetal/milan_baremetal.c` lines 1405 and 1656); only this retired journal-ingest CSR face is a structural zero (`hdl/milan/milan_datapath.sv` line 6709) | Keep the row a structural zero for its CSR face and point at the saved-state store that does persist bindings (`PP_NVM_*`, 0x934-0x93C). |
| D0-048 | [docs/reference/TRACE_EVENTS.md](reference/TRACE_EVENTS.md) | on page | Every event type the bare-metal end-station can write into its DRAM | Nothing outside `sw/trace/` includes `milan_trace.h` or calls `MILAN_TRACE`; `sw/firmware/milan_baremetal/Makefile` line 6 builds `milan_baremetal.o` alone, so the shipping image writes no trace record; `docs/design/TRACE_LOGGING.md` lines 246-250 leave the integration to the board | Say the catalogue is the ABI of the producer in `sw/trace/`, which the shipping bare-metal image does not link yet (the text comes from `sw/trace/gen_trace_events.py` line 117). |
| D0-049 | [docs/reference/TRACE_EVENTS.md](reference/TRACE_EVENTS.md) | on page | Saved-state journal: 0x7C0 verdict + 0x7C4 SEQ, and the A/B slot decision on the write side. | `hdl/milan/milan_datapath.sv` lines 6709-6710 tie `jnl_stat_w` and `jnl_seq_w` (0x7C0, 0x7C4) to zero: the journal-ingest CSR face is a structural zero, and the saved-state verdicts now live in the firmware's slot judgement (`sw/firmware/milan_baremetal/milan_baremetal.c` lines 463-465, 1656-1694) | Describe the journal event from the firmware's slot verdicts (`nvm_verdict_a`/`_b`, the chosen slot) instead of the retired CSR pair; the text comes from `sw/trace/milan_trace.yaml`. |
| D0-057 | [docs/testing/TESTING.md](testing/TESTING.md) | on page | presentation-time offset is pinned at the Milan 2 ms | Copy of the D0-057 statement on `docs/reference/REGISTER_MAP.md`. `docs/reference/REGISTER_MAP.md`'s own 0x0053 note (lines 351-356): SET_STREAM_INFO is served and "the stored offset feeds the framers' transit entries"; `docs/reference/MILAN_COMPLIANCE_MATRIX.md` row 5.3.7.6 / 4.4.2.1: the 2 ms default is settable via SET_STREAM_INFO and the stamp adds the offset as set | Say that 2 ms is the default and that SET_STREAM_INFO sets each Stream Output's offset, which the framers apply. |
