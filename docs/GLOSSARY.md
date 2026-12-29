# Glossary

Current product terminology for the bare-metal Milan v1.2 end station.

## Contents

- **[AVB, TSN, and Milan](#avb-tsn-and-milan)** — Expands the networking and profile terms used throughout the repository.
- **[Time synchronization](#time-synchronization)** — Defines PHC, BMCA, gPTP state and timestamp-uncertainty vocabulary.
- **[FPGA and interfaces](#fpga-and-interfaces)** — Covers RTL, AXI, streaming, clock and board-interface terminology.
- **[Product architecture](#product-architecture)** — Names the bare-metal firmware, fabric and protocol-processor ownership layers.
- **[Evidence shorthand](#evidence-shorthand)** — Explains simulation, synthesis, board and external-validation labels.

## AVB, TSN, and Milan

<!-- milan-feature-status:start -->
| Feature ID | Status | Canonical value |
|---|---|---|
| `aem.served-command-set` | `implemented` | - |
<!-- milan-feature-status:end -->

| Term | Meaning |
|---|---|
| **AVB** | The IEEE 802.1 family for synchronized, bounded-latency media over Ethernet. |
| **TSN** | Time-Sensitive Networking, the broader family containing AVB functions. |
| **Milan** | The professional-audio interoperability profile targeted at version 1.2. |
| **AVTP** | IEEE 1722 media transport carrying presentation timestamps and validity fields. |
| **AVDECC** | IEEE 1722.1 discovery, enumeration, control, and connection management. |
| **ADP** | Entity discovery and advertise/depart protocol: in firmware in the split build, in the protocol processor in the all-fabric build. |
| **AECP/AEM** | Enumeration/control protocol and its descriptor model. The split build serves it in firmware, including notifications and counters; the all-fabric build serves the feature-ledger inventory in the protocol processor. |
| **ACMP** | Stream connection protocol. The selected control owner publishes settled binding state to the fabric: firmware in the split build, the protocol processor in the all-fabric build. |
| **SRP/MSRP/MVRP** | Reservation and VLAN registration protocols: in firmware in the split build, in the protocol processor in the all-fabric build. |
| **MAAP** | Multicast address acquisition for AVTP stream destinations. |
| **AAF** | AVTP Audio Format transport for sampled audio. |
| **CRF** | Clock Reference Format transport used to convey media-clock timing. |
| **CBS** | Credit-Based Shaper for stream-reservation traffic classes. |
| **Talker / Listener** | AVTP stream source / sink. |
| **Presentation time** | The gPTP time at which a listener renders media. |
| **PCP / VID** | VLAN priority code point / VLAN identifier. |
| **Structural zero** | A documented unsupported or ownerless field tied to zero, distinguishable from an implemented engine reporting no events. |

## Time synchronization

| Term | Meaning |
|---|---|
| **gPTP** | IEEE 802.1AS generalized precision time protocol. The fabric plane is the sole product owner today. gPTP moves to flexPTP on the control CPU when measurements show fewer FPGA resources and no loss of quality against the fabric plane; hardware timestamps and the PTP clock stay in the fabric ([#884](https://github.com/kebag-logic/milan-fpga/issues/884#issuecomment-8195246915)). |
| **PHC** | The in-fabric PTP Hardware Clock from which event and presentation timestamps are drawn. |
| **Grandmaster (GM)** | The selected source of domain time. |
| **Peer delay (pdelay)** | Link-delay measurement between adjacent time-aware ports. |
| **asCapable** | Qualification that an adjacent link can participate in the time-aware system. |
| **PathTrace** | Ordered clock identities traversed by the selected Announce. |
| **`tu`** | AVTP timestamp-uncertain flag. It asserts when fabric synchronization is not trustworthy and through the required holdover. |
| **Option OFF** | Verification-only `GPTP_PLANE_EN_P=0` elaboration with zero gPTP owners, zero publications, and `tu=1`. It is not a product image. |

## FPGA and interfaces

| Term | Meaning |
|---|---|
| **Artix-7 / xc7a100t** | FPGA family and device used on the AX7101 product board. |
| **LUT / FF / BRAM** | Logic table, flip-flop, and block-memory resources. |
| **WNS / TNS / WHS** | Setup and hold timing verdicts; negative slack is a failure. |
| **CDC** | Clock-domain crossing implemented with a reviewed synchronizer, toggle, handshake, or asynchronous FIFO. |
| **AXI4 / AXI-Lite / AXIS** | Burst memory, register-access, and streaming interfaces. |
| **CSR** | Control/status register. The Milan window starts at `0x9000_0000`; LiteX peripheral CSRs occupy a separate space. |
| **PLL** | A circuit in the FPGA that makes one clock from another. |
| **PHY** | The chip between the network cable and the FPGA. |
| **MAC** | The logic that sends and receives Ethernet frames. |
| **LiteEth** | The Ethernet MAC used here, from the LiteX project. |
| **FIFO** | A queue in logic: what goes in first comes out first. |
| **Handshake** | The sender holds a value until the receiver says it has taken it. |
| **I2S** | Serial audio bus for two channels. |
| **TDM** | Serial audio bus for more channels, one after the other. TDM8 has eight. |
| **Slot** | The place of one channel in a TDM frame, 32 bits here. |
| **Media clock** | The clock that sets the audio sample rate. |
| **ppm** | Parts per million: 10 ppm of 48 kHz is 0.48 Hz. |
| **GMII** | Parallel MAC-to-PHY interface used by the product board. |
| **MDIO** | Clause-22 PHY management interface. |
| **FCS** | Ethernet frame check sequence. |
| **MTU** | Maximum frame payload size; the product uses 1500 bytes. |
| **Verilator** | Simulator used by the self-checking RTL benches. |
| **Yosys / sv2v** | Open synthesis/lowering flow used by the portability gate. |
| **Vivado** | Tool used for final Xilinx implementation and bitstream generation. |

## Product architecture

| Term | Meaning |
|---|---|
| **End station** | A device at the end of a network cable; here, [the FPGA board that sends and receives audio](guides/END_STATION.md). |
| **Shape** | The number of audio streams in and out, such as 1x1 or 8x8. |
| **Entity model** | What a controller can read about the box: its names, streams, formats and clock sources. |
| **Bare-metal firmware** | The program that owns boot policy, identity, CSR setup, diagnostics, and persistence orchestration; in the split build the control protocols too. |
| **Split build** | The build that ships: control in firmware, audio and time in logic. `placement: split` selects it. |
| **All-fabric build** | The [older build](overview/FULL_FPGA_SOLUTION.md) with the control part in logic too. |
| **Flip** | The change that made the split build the shipping default (#665 S13). |
| **Switch-over** | The later step that deletes the all-fabric processor, after the full qualification. |
| **Mailbox** | The memory between logic and CPU, with one queue for each control protocol. |
| **VexiiRiscv** | The softcore: RV32IM with caches in the split build, cacheless RV32I in the all-fabric build. |
| **LiteX** | SoC construction framework used to integrate the softcore, memories, UART, flash, and Milan datapath. |
| **Protocol processor** | Pinned fabric engine implementing IEEE 1722.1 and SRP, wrapped by `KL_pp_shadow`. |
| **Class-D face** | Per-cycle processor publication bundle consumed directly by the datapath. |
| **Descriptor image** | Generated AEM image loaded into the processor's descriptor memory before entity enable. |
| **Publication bank** | Atomic fabric-owned GM, parent, path, delay, sync, asCapable, and related status snapshot. |
| **QSPI flash** | Nonvolatile device holding bitstream, firmware, descriptors, and the state region required by #70. |

## Evidence shorthand

| Term | Meaning |
|---|---|
| **Desk evidence** | Deterministic simulation, generation, lint, elaboration, and synthesis checks on one exact source candidate. |
| **Physical evidence** | Booted-board result tied to exact source, generated image, topology, capture point, method, and raw artifacts. |
| **#117** | Fabric-gPTP, GM transition, conformance, latency, and audio acceptance campaign: one AX7101 DUT against the Milan-validated reference peer. |
| **#70** | Persistent-state implementation and power-cut acceptance. |
| **#259** | Bare-metal-only product and repository migration. |
