# Fabric AXI-Stream cores on the bare-metal SoC

This page defines the packet-stream boundary used by the supported LiteX
integration.

## Contents

- **[Interface model](#interface-model)** -- The MAC-facing AXI-Stream byte, packet, and backpressure contract and the fabric-only product flow.
- **[CSR model](#csr-model)** -- How firmware initializes and observes the datapath through the AXI-Lite window.
- **[Descriptor-memory model](#descriptor-memory-model)** -- The protocol processor's read-only AEM image interface and boot-time provisioning rule.
- **[Verification](#verification)** -- The RTL, SoC, UART, and external-wire evidence that closes the boundary.

## Interface model

`milan_datapath` receives and emits 64-bit MAC streams. Byte lane zero carries
the first wire byte; `tkeep` is contiguous on the final beat; `tlast` closes a
packet; and backpressure is honored at every registered merge. The MAC adapter
may cross clock domains only with a complete-packet asynchronous FIFO.

The all-fabric placement keeps control traffic in fabric.
The split placement ships since the flip (#665 S13).

All-fabric stays built and gated until the full qualification (NFR-SCOUT-02).
Then the processor is deleted and no all-fabric build remains.

Mark II passes selected control frames through filtered packet mailboxes.
The [split contract](../ARCHITECTURE_HW_SW_SPLIT.md#packet-mailbox-interface) defines the mailbox boundary.

Framing, timestamps and media remain fabric responsibilities.
The fabric gPTP plane owns gPTP today.
A move to the control CPU [waits for measurements](https://github.com/kebag-logic/milan-fpga/issues/884#issuecomment-8195246915) (#884).

The generic classifier/queue/CBS input remains inactive in today's shipping boundary.

## CSR model

Bare-metal firmware accesses the AXI-Lite Milan window.
It covers initialization, policy, state snapshots and diagnostics.

Interrupt status remains available in the CSR block.
Media progress remains firmware-independent.

gPTP progress does too, while the fabric plane owns gPTP.

Selected firmware control protocols require bounded mailbox service.
[NFR-SCOUT-03](../reference/FR_NFR.md#341-control-service-budget-and-normative-timing) defines that obligation.

## Descriptor-memory model

The protocol processor has a read-only memory request/response interface for
the AEM image. Firmware validates the generated raw image, copies it to the
reserved window, and only then enables the entity. This is a descriptor store,
not a packet path.

## Verification

`tb/verilator/milan_dp` checks packet byte order, arbitration, backpressure,
filter isolation, fabric audio, and protocol/time ownership. The SoC source
closure and elaboration gates check the Python-to-RTL wiring. Physical
acceptance additionally requires UART grading and an external packet capture.
