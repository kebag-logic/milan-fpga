<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# hal: the control firmware's hardware abstraction layer (#1098)

The [control firmware](../README.md) reaches its hardware only through the ports this page names.
Everything else in the tree is portable C11 above the layer: the protocol cores' adapters, the loop, the composition and [the platform's boot](../plat/README.md).
A back end implements the ports for one target.
[`plat/litex_vexii/`](../plat/litex_vexii/README.md) is the first, the soft-core SoC's (CHI-P03).
[`host/`](../host) is the fabric's C model the host tests run on, not a target.

## Contents

- **[The ports](#the-ports)** -- The six ports, the mailbox's in three rows, their headers and calls, and which back end file implements each.
- **[The boot order](#the-boot-order)** -- Where the common boot order lives, and what a back end's entry supplies to it.
- **[The rules](#the-rules)** -- No port calls back into a core, each back end states its memory ordering, and the gate that holds the include rules.
- **[A port header the back end supplies](#a-port-header-the-back-end-supplies)** -- How a port with inline calls stays free of any target's names.
- **[A new back end](#a-new-back-end)** -- What a second target writes, and what it must not touch.

## The ports

| Port | Header | Calls | Soft-core back end |
|---|---|---|---|
| Mailbox bus | [`mbx/mbx_hal.h`](../mbx/mbx_hal.h) | `mbx_hal_read32`, `mbx_hal_write32`, `mbx_hal_wait` | [`mbx_plat_mmio.c`](../plat/litex_vexii/mbx_plat_mmio.c) |
| Mailbox bus, in place | [`mbx_mmio.h`](mbx_mmio.h) | the bus's two accesses as inline functions on `CTRL_MBX_BASE`, which the driver makes in place | the bus map's `CTRL_MBX_BASE` |
| Mailbox bus, record mover | [`mbx_dma.h`](mbx_dma.h) | the split placement's record mover on `CTRL_MBX_DMA_BASE` | the bus map's `CTRL_MBX_DMA_BASE` |
| CSR and discovery | [`ctrl_plat_io.h`](ctrl_plat_io.h) | `ctrl_plat_io_read32`, `ctrl_plat_io_write32` on an address the boot's environment gives | [`ctrl_plat_mmio.c`](../plat/litex_vexii/ctrl_plat_mmio.c) |
| Media (saved state) | [`ctrl_nvm/nvm_flash.h`](../../ctrl_nvm/nvm_flash.h) | `struct nvm_flash`: read, program, erase, busy, the clock | `ctrl_nvm/plat/nvm_flash_litespi.c` |
| Console and log sink | [`ctrl_plat_uart.h`](ctrl_plat_uart.h) | `ctrl_plat_uart_empty`, `_take`, `_full`, `_put` | [`ctrl_plat_uart_port.h`](../plat/litex_vexii/ctrl_plat_uart_port.h) |
| PHY | the CSR port, and [`ctrl_plat_cpu.h`](ctrl_plat_cpu.h) | `struct ctrl_plat_phy_bus`: three words (the MDIO pair and the link-status word) and the MAC's speeds, and `CTRL_PLAT_CPU_HZ` for MDC's half period | the bus map's addresses, [`ctrl_plat_cpu_port.h`](../plat/litex_vexii/ctrl_plat_cpu_port.h) |
| System | the CSR port, and [`ctrl_plat_cpu.h`](ctrl_plat_cpu.h) | the reload word `env.reboot` the boot writes 1 to, the CSR window's identity words, and the CPU clock | the bus map's `ctrl_reboot_req` |

The CSR and discovery port is one access pair, not one per register: the boot reads the window's identity and status and writes its policy through it, at addresses its environment (`struct ctrl_plat_env`, [`ctrl_plat.h`](../plat/ctrl_plat.h)) gives.
The PHY and the reload are words on that port too, so a back end supplies their addresses and no code.
The console is the only log sink: the boot's banner, ready and refusal lines and the console's answers all leave through it.

## The boot order

The boot order is common, not a port (CHI-P02).
[`ctrl_plat.c`](../plat/ctrl_plat.c) runs Milan v1.2 5.6.1's nine steps on any back end, as [the platform's page](../plat/README.md#the-boot) lists them.
A back end's entry is the composition root.
It fills `struct ctrl_plat_env` (the media port, the CSR window, the UART's registers, the generated words, the reload and PHY addresses), calls `ctrl_plat_boot`, then calls `ctrl_plat_step` forever.
On the soft core that is [`ctrl_plat_main.c`](../plat/litex_vexii/ctrl_plat_main.c), with the image's reset entry and link map beside it.

## The rules

- **No callback (CHI-P04).** A port returns before the loop dispatches any input, and never calls a protocol core or the store ([`mbx_hal.h`](../mbx/mbx_hal.h), #678).
  The UART's four calls each return at once: `take` only after `empty` answered false, `put` only after `full` answered false.
- **Memory ordering (CHI-P05).** Each back end states the ordering its accesses keep, on its own page.
  The mailbox's rule is in [the mailbox split](../../../../docs/design/MAILBOX_SPLIT.md#bus-adapters-and-the-hard-core): a weakly ordered core maps the window as device memory, or puts a barrier before each doorbell write.
- **The gate (CHI-P06).** [`ctrl_layer.py`](../test/ctrl_layer.py) reads every `#include` of the tree outside `test/` and `host/` and refuses:
  - above the layer, an SoC header (any `<...>` include but the C standard's), the SoC's bus map, a back end's header or a port header the back end supplies (`Portable.NoPlatformHeaderAboveTheLayer`);
  - in a back end, any header above the layer, so a port cannot reach a core (`Portable.NoPortReachesAboveTheLayer`);
  - what it cannot read: an include in any form but the plain one (a macro's, for example), an included file of the tree that is no `.c`, `.h` or `.S`, and a tree without a file above the layer, in it or in a back end.
  The `portable` arm runs it and fails on any finding; seven planted defects in the control campaign, `layer-*`, show each rule catches its case.
  The entry, the composition root, is not read: it alone includes the bus map and the boot.
- **The objects (CHI-P07).** The layer moved files and named calls; it changed no instruction. Every RV32 object and image the platform builds is byte-identical to the one before the layer.

## A port header the back end supplies

A port whose calls must be inline, so the console's pass costs no call, is declared in this directory as `static inline` prototypes, then includes a header of the same name with `_port` from the back end's include directory:

- [`ctrl_plat_uart.h`](ctrl_plat_uart.h) includes `ctrl_plat_uart_port.h`, which defines `struct ctrl_plat_uart` and the four calls;
- [`ctrl_plat_cpu.h`](ctrl_plat_cpu.h) includes `ctrl_plat_cpu_port.h`, which defines `CTRL_PLAT_CPU_HZ`, and refuses to compile without it.

So no file above the layer includes a header of the target, and only the layer includes a `_port` header (the gate's rule).
The saved-state shape (`nvm_shape_gen.h`) and the mailbox's base words (`CTRL_MBX_BASE`, `CTRL_MBX_DMA_BASE`, `CTRL_MBX_WFI`) already followed this pattern.

## A new back end

A second target adds a directory under `plat/` beside `litex_vexii/`, and writes:

- the two `_port` headers, and the access pair of [`ctrl_plat_io.h`](ctrl_plat_io.h) and [`mbx_hal.h`](../mbx/mbx_hal.h);
- a media port (`struct nvm_flash`);
- its entry, which fills the environment and runs the boot;
- its page, with the ordering its accesses keep.

It compiles the tree with `plat`, `hal` and its own directory on the include path, in that order, as [`ctrl_build.py`](../test/ctrl_build.py)'s `PLAT_INCLUDE_DIRS` lists for the soft core.
It changes nothing above the layer.
