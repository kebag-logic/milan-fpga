<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# hal: the control firmware's hardware abstraction layer (#1098)

**Level: Developer.** Control firmware ports and back ends.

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
| Mailbox bus, in place | [`mbx_mmio.h`](mbx_mmio.h) | the bus's two accesses as inline functions on `CTRL_MBX_BASE`, which the driver makes in place | `ctrl_mbx_port.h`, generated: `CTRL_MBX_BASE` alone, the bus map's value |
| Mailbox bus, record mover | [`mbx_dma.h`](mbx_dma.h) | the split placement's record mover on `CTRL_MBX_DMA_BASE` | the image build's `CTRL_MBX_DMA_BASE`, the address the SoC pins the mover at |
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
It fills `struct ctrl_plat_env`: the media port, the CSR window, the console's handle (`struct ctrl_plat_uart`, whatever the back end puts in it), the generated words, the reload and PHY addresses.
Then it calls `ctrl_plat_generated_image`, which puts the generated entity image into that environment and returns.
The entry starts its media port's clock, calls `ctrl_plat_boot`, and calls `ctrl_plat_step` forever.
On the soft core that is [`ctrl_plat_main.c`](../plat/litex_vexii/ctrl_plat_main.c), with the image's reset entry and link map beside it.

## The rules

- **No callback (CHI-P04).** A port returns before the loop dispatches any input, and never calls a protocol core or the store ([`mbx_hal.h`](../mbx/mbx_hal.h), #678).
  The UART's four calls each return at once: `take` only after `empty` answered false, `put` only after `full` answered false.
- **Memory ordering (CHI-P05).** Each back end states the ordering its accesses keep, on its own page.
  The mailbox's rule is in [the mailbox split](../../../../docs/design/MAILBOX_SPLIT.md#bus-adapters-and-the-hard-core): a weakly ordered core maps the window as device memory, or puts a barrier before each doorbell write.
  A barrier in the back end's `mbx_hal_write32` works only in a build without `CTRL_MBX_BASE`: with it the driver makes each access itself (`mbx/mbx.c`) and never calls that function, so there the window must be device memory.
- **The gate (CHI-P06).** [`ctrl_layer.py`](../test/ctrl_layer.py) judges what the compiler read, not how a line is written.
  [`ctrl_boundary.py`](../test/ctrl_boundary.py) records every compile the builders make, with each file it read and the file that asked for it, and hands that record over.
  Refused, each by name (`layer: ...`):
  - above the layer, a read of an SoC header, the SoC's bus map, a back end's header, a port header a back end supplies, or the tests' equipment;
  - in the layer, a read of anything but the C standard headers, the layer, `ctrl_cc.h` and a port header;
  - in a back end, a read of anything but the C standard headers, the layer, `ctrl_cc.h`, the SoC's generated headers and its own directory's, so a port cannot reach a core or the boot;
  - a header the build's command line forces into a file (`-include`), but those on the gate's written list: `ctrl_mbx_port.h` for the two units that make the mailbox's accesses, the host tests' windows for the same two, and for every unit the SRP shape and a two-interface variant of the mailbox contract;
  - an SoC header that reaches a file through a port header, but the one on the written list: `soc.h` through `ctrl_plat_cpu_port.h`;
  - a file no recorded compile reads, but the two on the written list (`chi_contract.h`, and the store's own `nvm_shape_gen.h`, in place of which every builder here writes its own), and an assembler file with its own `.include` or `.incbin`: nothing is known of what it reads.

  Direct requests come from preprocessing with the recorded compile's flags and defines, including requests satisfied by an existing header guard.
  A recorded include edge identifies the header; a guarded repeat searches beside a quoted reader before the compile's include path.
  A port header must belong to a back end; its name ending in `_port.h` alone grants no permission.
  Assembler `.include` and `.incbin` are refused without regard to case in that preprocessed input.
  The gate catches mistakes in recorded configurations; it does not inspect inactive branches, assembly embedded in C strings, or deliberately hidden includes.
  A macro a build defines with `-D` is no header, so its value is not a hardware dependency the gate grades.
  Only the named protocol public-header roots and equipment directories are registered; an unrelated vendor header is unknown.
  Every directory under `plat/` is a back end, and so is the store's `plat/`.
  A back end's `ctrl_plat_main.c` is its entry, the composition root, and is not judged: it alone reads the bus map and the boot.
  [`layer_plants.py`](../test/layer_plants.py) plants a defect for each of these and for each spelling of an include that a reader of lines misses; the gate's self-test compiles each and requires its name.
- **The objects (CHI-P07).** The layer moved files and named calls; it changed no instruction. Every RV32 object and image the platform builds is byte-identical to the one before the layer.

## A port header the back end supplies

A port whose calls must be inline, so the console's pass costs no call, is declared in this directory as `static inline` prototypes, then includes a header of the same name with `_port` from the back end's include directory:

- [`ctrl_plat_uart.h`](ctrl_plat_uart.h) includes `ctrl_plat_uart_port.h`, which defines `struct ctrl_plat_uart` and the four calls;
- [`ctrl_plat_cpu.h`](ctrl_plat_cpu.h) includes `ctrl_plat_cpu_port.h`, which defines `CTRL_PLAT_CPU_HZ`, and refuses to compile without it.

So no file above the layer includes a header of the target directly, and only the layer includes a `_port` header (the gate's rule).
The target's names can still be seen above it: what a `_port` header includes, its reader's file reads too.
The saved-state shape (`nvm_shape_gen.h`) came before this pattern, and files above the layer include it.
The mailbox's words (`CTRL_MBX_BASE`, `CTRL_MBX_DMA_BASE`, `CTRL_MBX_WFI`) are macros, not a header the layer includes: the platform's image build gives the two bases to `mbx/mbx.c` and `mbx_plat_mmio.c` and to no other unit.

## A new back end

A second target adds a directory under `plat/` beside `litex_vexii/`, and writes:

- the two `_port` headers, and the access pair of [`ctrl_plat_io.h`](ctrl_plat_io.h) and [`mbx_hal.h`](../mbx/mbx_hal.h);
- a media port (`struct nvm_flash`), whose `now_us` is also the time the loop and the PHY poll count by;
- its entry `ctrl_plat_main.c`, which fills the environment, calls `ctrl_plat_generated_image`, starts the media port's clock and runs the boot;
- its page, with the ordering its accesses keep.

It must also have:

- `CTRL_PLAT_CPU_HZ`, even where no PHY is polled: the poll is compiled into every image;
- the C library's `memcpy`, `memmove`, `memset`, `memcmp` and `vsnprintf` (the soft core has [`ctrl_mem.c`](../plat/litex_vexii/ctrl_mem.c) and a runtime archive), and the compiler's own helpers.

Two words are its choice:

- `CTRL_MBX_BASE` makes the driver access the window in place. Without it every access is a call of the back end's `mbx_hal_read32` and `mbx_hal_write32`.
- `CTRL_MBX_DMA_BASE` gives the driver the record mover. It fits only where the fabric has the mover and an address the CPU uses is the address the bus sees: the driver hands the mover a plain 32-bit pointer.

It compiles the tree with `plat`, `hal` and its own directory on the include path, in that order, as [`ctrl_build.py`](../test/ctrl_build.py)'s `PLAT_INCLUDE_DIRS` lists for the soft core.
It changes nothing above the layer.
The gate takes the new directory as a back end by its place, but its exceptions need explicit registration in `ctrl_layer.py`: `FORCED` for any unit receiving the inline mailbox header, `DOORS` for vendor headers reached through a port header, and scoped system-header permissions if the target needs headers beyond `STANDARD`.
Each registration needs a passing compile and a planted forbidden read; do not broaden the common permissions for one target.
