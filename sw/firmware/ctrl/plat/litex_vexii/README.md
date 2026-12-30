<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# litex_vexii: the soft-core SoC's back end (#1098)

This directory implements [the layer's ports](../../hal/README.md#the-ports) on the split placement's soft-core SoC: the LiteX SoC with its VexiiRiscv control CPU (#665).
It is the layer's first back end (CHI-P03), and its image is the one [the platform's page](../README.md) describes.

| File | What it implements |
|---|---|
| [`ctrl_plat_main.c`](ctrl_plat_main.c) | the image's entry, the composition root: the environment from the bus map and the generated words, the LiteSPI flash port, the boot, the endless loop |
| [`ctrl_plat_mmio.c`](ctrl_plat_mmio.c) | the CSR and discovery port: one volatile 32-bit access each |
| [`mbx_plat_mmio.c`](mbx_plat_mmio.c) | the mailbox bus port on the window at `CTRL_MBX_BASE`; `mbx_hal_wait` returns at once, as no `CTRL_MBX_WFI` is defined |
| [`ctrl_plat_uart_port.h`](ctrl_plat_uart_port.h) | the console and log sink on LiteX's UART: its four registers, the receive event cleared after each byte taken |
| [`ctrl_plat_cpu_port.h`](ctrl_plat_cpu_port.h) | the CPU clock, the SoC's `CONFIG_CLOCK_FREQUENCY` |
| [`ctrl_mem.c`](ctrl_mem.c) | the core's word-wide `memcpy`, `memmove`, `memset` and `memcmp` |
| [`ctrl_split.ld`](ctrl_split.ld), [`ctrl_split_start.S`](ctrl_split_start.S), [`ctrl_split_hot.txt`](ctrl_split_hot.txt) | the image's memory map, its reset entry, and the order the map's hot list places a service pass's functions in ([split control memory](../../../../../docs/design/SPLIT_CONTROL_MEMORY.md)) |

The saved-state media port on this SoC is the store's, `ctrl_nvm/plat/nvm_flash_litespi.c`.
The bus map (`ctrl_plat_map_gen.h`) and the policy (`ctrl_plat_policy_gen.h`) are generated from the SoC's `csr.csv` and the configuration ([generated inputs](../README.md#generated-inputs)); only the entry reads them.
`mbx_plat_mmio.c` and the driver (`mbx/mbx.c`) are given the mailbox's address alone, in `ctrl_mbx_port.h`.

## Memory ordering

Every port of this back end is an uncached access, made in program order, and none needs a barrier.
The CSR window (`milan_csr`, `csr`, with the UART, the PHY's words and the reload word) and the mailbox window (`ctrl_mbx`) are peripheral regions the CPU never caches.
Its data cache sends every access to them to its IO bus, one at a time and in program order ([the CPU's data cache](../../../../../docs/design/SPLIT_CONTROL_MEMORY.md#the-windows-it-never-caches)).
So a ring word written before its doorbell reaches the fabric first, and a status word read after a doorbell is read at the fabric.
The flash window is uncached for the same reason, as that section explains: the store erases and programs it through a port no cache sees.

This build defines `CTRL_MBX_BASE`, so the driver makes the mailbox's accesses in place and never calls `mbx_hal_write32`.
A hard core with a weakly ordered memory model that is built the same way must map the windows as device memory; a barrier before each doorbell write helps only where the driver calls the port ([the mailbox split](../../../../../docs/design/MAILBOX_SPLIT.md#bus-adapters-and-the-hard-core)).
That is its back end's statement, not this one's.
