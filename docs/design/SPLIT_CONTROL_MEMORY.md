# Split placement control memory

Status: **M8a-1 implemented** behind `--ctrl-mailbox` (#640 lane M8a, plan L11a).
The split image's boot, service checks and route are M8a-2, after the placement switch (#665).
The all-fabric build keeps its BIOS; the split placement ships since the flip (#665 S13).

In the split placement the control firmware owns the CPU's reset entry and runs from block RAM.
No BIOS ROM or BIOS SRAM is built there.
[`ctrl_memory.py`](../../sw/litex/ctrl_memory.py) is the one statement of the map, the bank plan and the checks.
[`milan_soc.py`](../../sw/litex/milan_soc.py) builds the memory from the linked image (`CtrlMemory`, `add_ctrl_memory`).

## Contents

- **[1. Memory map](#1-memory-map)** -- The two firmware regions, what each section of the image occupies, why each region spans the whole budget, and how the CPU decodes them exactly.
- **[2. Block RAM from the image](#2-block-ram-from-the-image)** -- Power-of-two banks of RAMB18 granules, the error answer past the last bank, and the build switch.
- **[3. Named refusals](#3-named-refusals)** -- The checks every image passes before any block RAM is built, the two ledgered images' named overrides, and the three planted controls.
- **[4. Boot console and diagnostics](#4-boot-console-and-diagnostics)** -- What the split image loses and keeps without a BIOS, and why it builds no DDR3 and no processor memory bridge.
- **[5. Fit](#5-fit)** -- Linked spans and block RAM at the four points for the size fixture and the target platform, the platform's added bytes by part, mapped out of context, and the ledger rows, with the largest point over budget owed to lane S14.
- **[6. Reproduce](#6-reproduce)** -- The link, the plan, the mapping and the test.
- **[7. The CPU's instruction cache](#7-the-cpus-instruction-cache)** -- The split CPU's fetch L1: its parameters and why, its block RAM and logic against the ledger, the region decode, the requirement it conflicts with, and its own read port on `rom`.
- **[8. The CPU's multiply and divide](#8-the-cpus-multiply-and-divide)** -- The split CPU's RV32M, the image built and audited for it, its logic out of context, and the requirement amended for it.
- **[9. The CPU's data cache](#9-the-cpus-data-cache)** -- The split CPU's LSU L1: its size from the composed bursts, why it is coherent, the windows it never caches, where the stack falls in it, its area against the ledger, and the requirement amended for it.
- **[10. The CPU clock the composed rows need](#10-the-cpu-clock-the-composed-rows-need)** -- The composed rows measured against the CPU clock alone and with its bus, the rows no clock moves, timing out of context, and what is left at the highest clock that closes.
- **[11. The firmware's work on the record paths](#11-the-firmwares-work-on-the-record-paths)** -- What the AECP and SRP record paths executed, the indexed AECP scans, the SRP copies kept until they change, the hot code placed first, and the composed rows after them at a 100 MHz test clock and at 150 MHz.
- **[12. The remaining firmware levers at the present clock](#12-the-remaining-firmware-levers-at-the-present-clock)** -- The indexed descriptor lookup, the hot list's gate, ACMP's wire packing as a TSN stack change, the record copies and lwSRP's receive checked, the composed rows after them at a 100 MHz test clock, what a larger fetch L1 would save by the model, and, with the CPU on `sys` at 100 MHz, a save in a composed window, its worst case, aged windows, THE RETRY, and THE TRANSMIT with every pass class.
- **[13. The larger fetch L1 and the record mover](#13-the-larger-fetch-l1-and-the-record-mover)** -- The 16 KiB two-way fetch L1 and its area and timing out of context, the bulk copies and fills, the mailbox's record mover, lwSRP's receive path as a change to lwSRP, the composed rows after them at a 100 MHz test clock, the rows again at the approved T_svc = 20 ms and with contract 2.3's face writer, the refills per window, what holds the 8x8 rows, every row and pass at the Milan clock of 2026-10-29, every row and pass with the CPU on `sys` at 100 MHz, a save in each flash phase and both links at once, with the store's step held to the pass's share, a save's worst case under any input, with one build a pass either way, the queued notices at stated costs, the polls by source: a base every pass is charged and the heavy items, each at its stated cost, and the long-window load of every source at its arrival bound, graded with tsn-c-stack #32 and held to 0.70 at 1x1/1if and 8x8/2if, and a burst of names and a change in flight under the held load, every acknowledged change durable within 5 s of its response at 1x1/1if and 8x8/1if (#920).
- **[14. The 32x32 estimate](#14-the-32x32-estimate)** -- The service load per row at four times the 8x8 streams, an estimate against T_svc; each per-item cost measured on the 32x32/2if simulation shape, with the line's error against it; one CPU, measured on the cacheless core at 100 MHz; gPTP's share, a labelled assumption; and what it leaves to the owner.

## 1. Memory map

| Region | Origin | Size | Holds |
|---|---|---:|---|
| `rom` | `0x0000_0000`, the CPU's reset address | 224 KiB | `.text` with the reset entry first, `.rodata`, the initial bytes of `.data` |
| `sram` | `0x1000_0000` | 224 KiB | `.data`, `.bss`, the 8 KiB stack |

Both origins are LiteX's VexiiRiscv `rom` and `sram` origins.
`add_ctrl_memory` refuses a CPU whose reset address or `sram` origin differs.
The other regions are `spiflash`, `milan_csr`, `ctrl_mbx` and `csr`, as in the all-fabric image.
The split image has no `main_ram`: it builds no DDR3 and no integrated main RAM (decision D4, [section 4](#4-boot-console-and-diagnostics)).
The split CPU sees `spiflash` uncached and not executable ([section 9](#9-the-cpus-data-cache)).

Each region spans the whole 224 KiB budget.
The VexiiRiscv netlist is generated from the region list, so it does not depend on the image.
Both shipped shapes elaborate the same CPU netlist.

### The CPU's region decode

The pinned VexiiRiscv generator checks each fetch and load against each region it is handed through SpinalHDL's `AddressMapping.terms`.
That splits a region into aligned power-of-two terms, one mask compare each.
A region based at 0 is the exception: it is taken whole, as the one term `(address & ~(size - 1)) == 0`, which is exactly the region only when the size is a power of two.
So the 224 KiB `rom` at 0 became `(address & 0xfffc8000) == 0`, which leaves out every address with bit 15 set.
The 224 KiB `sram` at 0x1000_0000 was already exact, as terms of 128, 64 and 32 KiB.
So no split image could boot: the first fetch or load above 0x8000 took an access fault and the core restarted ([#791](https://github.com/kebag-logic/milan-fpga/issues/791)).

`add_ctrl_memory` therefore hands the generator each region as its aligned power-of-two pieces (`milan_soc.exact_cpu_decode`, `ctrl_memory.cpu_regions`).
Both `rom` and `sram` become 128 KiB at the origin, 64 KiB at origin + 0x2_0000 and 32 KiB at origin + 0x3_0000 (`ctrl_memory.decode_pieces`).
Each piece is an aligned power of two, which one mask compare decodes exactly, at 0 as anywhere else, and together the pieces are exactly [origin, origin + 224 KiB).
So handing the generator aligned pieces makes every region exact, without depending on how it decomposes a region.
Each piece keeps its region's mode and bus, and a region that is already an aligned power of two is handed over as itself.
The SoC's own bus regions, its decoder, `csr.csv` and `regions.ld` keep the whole regions.
`CtrlMemory`'s banks are unchanged.
The split is made in the CPU's own netlist-naming step, so the netlist's name and its decode both follow the pieces.
After LiteX's finalize the build is refused by name, instead of building a decode other than the pieces, in two re-pinned LiteX shapes.
One is a LiteX whose VexiiRiscv stops calling that step.
The other leaves the generator a region list other than that step's aligned power-of-two pieces, on the CPU or its classes: a list collected again after naming, say, or kept on the instance.
The pinned LiteX runs the generator inside that finalize, so the second refusal names the netlist the build may have cached under the pieces' name, for removal.
At a LiteX or generator re-pin, run the two checks the [re-pin procedure](../../sw/litex/patches/README.md) names: the hosted run of the region-decode simulation (`test_ctrl_region_decode`, #1230) does not build its planted decodes.
This needs no generator patch. The all-fabric SoC does not call `add_ctrl_memory`, so its regions, which are powers of two, and its CPU netlist are unchanged.

[`test_ctrl_memory.py`](../../sw/litex/test_ctrl_memory.py) grades the pieces against a search over every aligned split, and the hookup on a stand-in CPU.
It also requires the split export to hand the generator the pieces.
The [region-decode simulation](../../tb/verilator/ctrl_region_decode/README.md) runs the generated CPU.
It fetches and loads at the last word of each region and at each seam between pieces.
It also fetches and loads one word past each region's end, where the access must fault before the bus.
It reads the netlist's own fetch, load and cache decode at every 32-bit address against the SoC's regions.
Each of its three planted decodes, the single mask, the power-of-two cover and a cached device window, fails checks it names.

[`ctrl_split.ld`](../../sw/firmware/ctrl/plat/litex_vexii/ctrl_split.ld) links the firmware into these regions.
It includes `regions.ld`, which `ctrl_memory.py regions` writes.
[`ctrl_split_start.S`](../../sw/firmware/ctrl/plat/litex_vexii/ctrl_split_start.S) is the reset entry.
It sets the stack and `gp`, copies `.data` from its initial bytes in `rom` and clears `.bss`.
`gp` points 2 KiB past the start of `.data`, so the linker can make an access to the first 4 KiB of variables one instruction shorter.
A CPU reset therefore re-enters with power-on state.

## 2. Block RAM from the image

`ctrl_memory.plan` reads the linked ELF.
The `rom` need runs to the last initial byte; the `sram` need runs to the top of the stack.
Each need is rounded up to 2,048-byte granules, one RAMB18 of 512 32-bit words.
The granule count's binary digits are the banks, largest first.

Each bank is LiteX's own `wishbone.SRAM` of power-of-two depth.
It maps to whole block RAMs with no rounding.
A region therefore wastes less than one granule, and `rom` less than one RAMB36 when the cache has [its own read port](#the-caches-own-read-port-on-rom).
Largest first keeps every bank aligned to its own size, so the bank decode is a compare of high address bits.
An address of the region past the last bank answers `err` at once instead of aliasing a bank.

`rom` is read-only and initialised with the image; `sram` is uninitialised.
The Builder then builds no BIOS: `add_ctrl_memory` sets LiteX's own `integrated_rom_initialized`.
`main()` does not add the shipping firmware library, which has no BIOS to link into.

`--ctrl-mailbox` requires `--ctrl-firmware <elf>`, and `--ctrl-firmware` alone is refused.
The default build passes neither, and its export is digest-identical to the base (section 5).

## 3. Named refusals

Every refusal raises `ctrl_memory.Refusal`, whose `check` names it and whose `rule` names the rule that refused.
`ctrl_memory.RULES` registers each rule, and this table lists the same rules in the same order:

| Check | Rule | Refuses |
|---|---|---|
| `reset entry` | `entry address` | An image entering anywhere but `rom`'s first byte |
| `reset entry` | `entry bytes` | An image with no initial bytes at the reset address |
| `reset entry` | `cpu origins` | A CPU whose reset address or `sram` origin is not this map's |
| `memory map` | `elf class` | A file that is not a little-endian ELF32 file |
| `memory map` | `elf machine` | An ELF32 file for a machine other than RISC-V |
| `memory map` | `elf truncated` | A header, table, name or load segment running past the end of the file |
| `memory map` | `outside regions` | A section outside both regions |
| `memory map` | `loads outside rom` | Initial bytes loading outside `rom`, the only region the bitstream initialises |
| `memory map` | `load coverage` | A section with initial bytes that the load segments' file bytes, which program `rom`, do not all carry |
| `memory map` | `nobits in rom` | A NOBITS section in `rom`, which the firmware cannot write |
| `memory map` | `writable in rom` | A writable section with initial bytes running in `rom`, which drops its writes |
| `memory-map overlap` | `regions` | The two regions sharing an address |
| `memory-map overlap` | `addresses` | Two sections sharing an address |
| `memory-map overlap` | `initial bytes` | Two sections sharing a load address |
| `allocation over budget` | `budget` | Banks totalling more than 56 RAMB36, a RAMB18 counting half, or more than a ledgered point's tiles; that point's override on any other image |
| `staging buffer` | `stage symbol` | An image with no `nvm_stage` |
| `staging buffer` | `stage size` | An `nvm_stage` that is not the selected shape's stage: its KLJ3 container plus one record header |

The budget is the owner's 224 KB at 4,096 usable bytes per RAMB36 (#640 ruling 6101485877).
An allocation of exactly 56.0 RAMB36 is accepted; 56.5 is refused.

Three images may plan past the budget, each only as its own point (#665 rulings 6412739248, 6425357821 and 6505997821, the owner's [decision of 2026-11-12](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6824896581), and the owner's rule of 2026-11-15 as [#923's ruling of 2026-11-16](https://github.com/kebag-logic/milan-fpga/issues/923#issuecomment-6906679024) applies it, which #665's [ruling of 2026-11-17](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6950343235) keeps for the composed flip train: the control memory's ROM may overflow as debt owed to S14).
Two are 8x8 with two interfaces; the third, the target platform's 8x8 image with one interface, is a product image, a shipping one. Since #584 a fourth, the size fixture's 8x8 image with one interface, plans past the budget too. [Section 5](#5-fit) ledgers all four as owed to lane S14:

| Name in `ctrl_memory.LEDGERED` | Image | Its symbols | RAMB36 |
|---|---|---|---:|
| `8x8-one-interface` | the size fixture's, one interface | `nvm_stage` of 14,250 B, `image_allocation` of 8 B | 58.5 |
| `8x8-two-interfaces` | the size fixture's | `nvm_stage` of 14,250 B, `image_allocation` of 16 B | 62.5 |
| `platform-8x8-two-interfaces` | the target platform's | `nvm_stage` of 14,250 B, `ctrl_plat` of 22,784 B | 66.0 |
| `platform-8x8-one-interface` | the target platform's, one interface | `nvm_stage` of 14,250 B, `ctrl_plat` of 19,648 B | 61.5 |

These entries count `rom` without [the cache's own read port](#the-caches-own-read-port-on-rom): with it an image may plan, on top of its entry, what rounding its `rom` up to whole RAMB36 costs it, 0 or 0.5.

The size fixture's entry is 58.0 RAMB36, half a tile past the 57.5 of rulings 6412739248 and 6425357821 (#665): a TX record's commit judges its own move, which adds 112 to 120 B of `rom` to every image, and with tsn-c-stack `715589c` the fixture's 8x8 image with two interfaces passes the 122,880 B of `rom` that 57.5 holds ([section 5](#5-fit)).
The platform's entry is 60.0 RAMB36, refused at 60.5, by the owner's [decision of 2026-11-12](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6824896581) for the flip: ROM debt of 4.0 RAMB36 owed to S14 ([section 5](#5-fit)).
The size fixture's entry is 58.5 since the merge of the pin move's round 4 head, by the [ruling of 2026-11-12](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6831583372) on round 30's STOP, within the owner's cap: KLJ3's stage takes its `sram` a 56th granule ([section 5](#5-fit)).
It is 59.0 since the merge of #810's `084cf7a8` into #894's tiers, by the fallback of #894's [ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6844175391), item 2: the composed fixture's image is over 58.5, so its cap is raised to 59.0 as debt owed to S14, with no hold ([section 5](#5-fit)).
The platform's entry is 60.5 since SRP's Talker declarations' merge with the tiers, by [#895's ruling of 2026-11-14](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6876349305), item 4: the composed image plans 60.5, 184 B of `rom` past the 131,072 B that 60.0 holds, so its entry is raised to the owner's cap, as the [ruling of 2026-11-12](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6831583372) raised the size fixture's to its own; ROM debt of 4.5 RAMB36 owed to S14 ([section 5](#5-fit)).
With GET_AS_PATH's read through the face composed on them (#897), the image plans 60.5 too, 992 B of `rom` past 60.0 (168 B on the tiers alone), and [#897's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/897#issuecomment-6890824581), item 1, takes that entry as it stands.
With AECP's REBOOT merged on #894's tiers (#871) the image plans 60.5 too, past the 60.0, and by the owner's [decision of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6892332745) the entry is raised to it, at the next half tile, as ROM debt owed to S14. That decision makes no ledger cap a stop for the flip lanes; the image must still fit the device and the build meet timing at every corner.
The size fixture's entry is 59.5 since GET_AS_PATH's read composed with SRP's Talker declarations (#897), 59.0 before it: the CPU budget harness's 8x8/2if arms, the size fixture with their test ports, need 127,096 to 127,416 B of `rom`, past the 126,976 B that 59.0 holds, and by [the owner's decision of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6892332745) an image past its entry raises it to the next half tile, as named debt owed to S14, the caps no longer a stop ([section 5](#5-fit)). Its image is refused half a tile past it, at 60.0. The platform's entry held #895's cap, 60.5, refused at 61.0, until the PHY poll's merge.
The platform's entry is 61.0 since the split's PHY poll and its 1000BASE-T-only advertisement (#919, #840) merged with SRP's Talker declarations (dev-soft-core `70f4056f`). The composed image plans 61.0, 652 B of `rom` past the 133,120 B that 60.5 holds, with `ctrl_plat` 64 B more. Its entry is raised to that measurement by the owner's rule of 2026-11-15, which supersedes the 60.5 cap until S14 ([#923's ruling](https://github.com/kebag-logic/milan-fpga/issues/923#issuecomment-6906679024)). That is ROM debt of 5.0 RAMB36 owed to S14, and the image is refused at 61.5 ([section 5](#5-fit)).
The platform's 8x8 image with one interface plans 56.5 by the same composition, 1,132 B of `rom` past the 131,072 B that 56.0 holds. Its own entry ledgered it at 56.5, refused at 57.0, by the same rule: ROM debt of half a tile owed to S14, cold code to flash (decision D3).
SRP's Talker declarations following each source's validity (#895) add 64 B to `ctrl_plat` at both two-interface points on the tiers' image (#894), and none at one interface, where the 64 B the tiers add take the same padding: 17,536, 19,072, 18,176 and 20,352 B. The gate and base `srp_mbx_gate` keeps from its last call (#895's one cut, [section 13](#the-composition-with-894s-set_configuration-cut-895)) add 64 B at 8x8 with one interface, 18,240 B, and none at the other three, where they take the padding; their images at this branch's head are planned in [section 5](#5-fit). GET_AS_PATH's read adds none to `ctrl_plat` at any point (#897).
Within that cap, the saved-state store's name marks over layout 3's id space and its step a pass (#920) add 296 to 304 B of `rom` to every image over those, and to `ctrl_plat` 128 B at 1x1 with one interface or two and at 8x8 with two, and 64 B at 8x8 with one, where the 36 words take padding the other changes left: 17,664, 19,200, 18,304 and 20,480 B; the platform's 8x8 image with two interfaces holds 132,040 B of `rom` in its 60.5 RAMB36 ([the saved-state store's burst](#a-burst-of-names-and-a-change-in-flight-920)).
Since #923 (the map edits' commit through the `EDIT` window, 2,168 B of `rom` at every platform point) each entry is its image's measured tiles, by #923's ruling of 2026-11-16: the owner's rule of 2026-11-15 supersedes the 60.5 cap until S14.
At #923's head the size fixture's was 59.5, the platform's two-interface image's 61.0 with `ctrl_plat` at 20,416 B, and the platform's one-interface image, which was 56.0 with 888 B of `rom` spare, had its own entry at 56.5.
Each binding's latest Talker kind (#925, `srp_mbx.h`'s `latest_kind`) adds 64 B at 8x8 with two interfaces, 20,416 B, its `sram` 114,288 B and its plan still 60.5 RAMB36, and none at the other three, where it takes the padding (`plat_ledger.py` at #925's head: 17,536, 19,072, 18,240 and 20,416 B; `rom` 88 B more at 1x1 and 32 B more at 8x8, the 8x8 one-interface image's plan still 56.0).
The StreamIDs held with their latest Talker kind (#925, `srp_mbx.h`'s `srp_held`: half the SRP pool's medium and large blocks, 16, 32, 40 and 81 entries of 10 B) add 192, 320, 384 and 832 B: 17,728, 19,392, 18,624 and 21,248 B. At 8x8 with two interfaces the image's `sram` is then 115,120 B, 432 B past 56 granules, so it plans 61.0 RAMB36, and its entry is 61.0 by the owner's [decision of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6892332745): an image past its entry raises it to its measured size, at the next half tile, as debt owed to S14. With the receive filter's hold of a changed declaration, `rom` is 552 B more at 1x1 and 520 B more at 8x8 (`plat_ledger.py` at #925's round-3 head: 118,128, 119,712, 130,752 and 132,304 B); the other three points plan 43.0, 44.0 and 56.0 as before, the 8x8 one-interface image with 320 B of `rom` before its next granule.
In the composed flip train (#665's [ruling of 2026-11-17](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6950343235)), measured by `plat_ledger.py` and the CPU budget harness's builds ([section 5](#5-fit)), the size fixture's entry is 60.0: with the map edits' commit (#923) every arm's image needs 129,920 to 130,424 B of `rom`, past the 129,024 B that 59.5 holds, and with #925's changes on them 130,472 to 130,968 B, within the 131,072 B that 60.0 holds.
With the largest legal record's cut ([section 13](#the-largest-legal-record-on-the-composed-flip-train-665)) the entry is 60.5, by the same rule and #665's [ruling of 2026-11-17, amended](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6959600243): the harness's `answering-ports` arm needs 131,128 B of `rom`, 56 B past the 131,072 B that 60.0 holds, and the other five arms 130,624 to 130,948 B, within it; ROM debt of 4.5 RAMB36 owed to S14.
The platform's two-interface entry is 63.0 with each AAF Stream Input's current format written into its receive-monitor context (#946): its `rom` is 140,008 B, 744 B past the 139,264 B that 62.5 holds beside its 115,504 B of `sram`, with `ctrl_plat` unchanged.
It is 62.5 before #946, with `ctrl_plat` at 21,568 B since #936 (21,504 B before it): its `sram` is 115,440 B, 752 B past 56 granules, and its `rom` 138,560 B (62.0 with the commit before #925's changes, `ctrl_plat` at 20,672 B and 137,888 B of `rom`, 672 B past the 137,216 B that 61.5 holds).
Its one-interface entry is 58.5 with a waiting SET_STREAM_FORMAT's running check made again (#950) and ACMP's source port's Listener Asking Failed (#954): its `rom` is 139,304 B, 40 B past the 139,264 B that 58.0 holds, with `ctrl_plat` unchanged, by the owner's rule of 2026-11-15.
It is 58.0 with the largest legal record's cut and the hot list relearned on it on the train with #936, and still 58.0 with #946's writes, 138,432 B of `rom`; it is 137,472 B before them, 256 B past the 137,216 B that 57.5 holds; it is 57.5 before them, with `ctrl_plat` at 18,944 B and 136,984 B of `rom` (18,496 B and 136,304 B before #925's changes, 1,136 B past the 135,168 B that 57.0 holds).
With the Talkers SRP keeps for StreamIDs no binding holds (#969), the two-interface entry is 63.5, 408 B of `rom` past the 141,312 B that 63.0 holds beside its 115,760 B of `sram`, and the one-interface entry 58.5, 872 B of `rom` past the 139,264 B that 58.0 holds, by the same rule (below, with the kept Talkers).
On the post-flip composition train (#956, #957, #950, #954, #948, #584, #969, #973, #972) ([section 5](#5-fit)) each entry is its composed image's measured tiles by the same rule: the platform's two-interface image 64.5 (143,368 B of `rom` and 117,632 B of `sram`, `ctrl_plat` at 21,888 B), its one-interface image 59.5 (141,616 B and 100,096 B, `ctrl_plat` at 19,136 B), the size fixture's one-interface image 57.5 (its `declaring-outputs` arm, 133,128 B of `rom`; every other arm and plant 57.0) and its two-interface image 61.5 (every arm and plant).
With #977's drain charge, sink index and lwSRP's end-station options composed on that train ([its ruling of 2026-11-23](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7091882145)), the platform's one-interface image is 60.5, its `rom` 145,448 B, 1,064 B past the 144,384 B that 59.5 holds, `ctrl_plat` at 19,200 B; its two-interface image stays 64.5, 145,048 B of `rom` and `ctrl_plat` at 21,952 B; and the size fixture's are 58.0 and 62.0, every arm's within them, by the same rule.
With the kept list's and the held table's last-octet sets and their copies (#977; #969's rule of a kept record within the bound one), `ctrl_plat` is 18,240, 19,968, 19,264 and 22,016 B (1x1 and 8x8, one and two interfaces); the platform's two-interface image is 65.0, 145,736 B of `rom`, 328 B past the 145,408 B that 64.5 holds beside 117,760 B of `sram`; its one-interface image stays 60.5 (146,128 B of `rom`); the size fixture's one-interface image is 58.5, its `answering-ports` and `declaring-outputs` arms past the 137,216 B of `rom` that 58.0 holds (up to 137,630 B), and its two-interface image stays 62.0 (its arms up to 137,206 B of `rom`), by the same rule.
With #977's pin of tsn-c-stack `f71c8870` (its ACMP completion cut, 512 B of `rom` an image) and the hot list relearned on it, the size fixture's two-interface image is 62.5: its `answering-ports`, `answering-every-port` and `declaring-outputs` arms plan 137,228 to 137,728 B of `rom`, past the 137,216 B that 62.0 holds, its other arms 136,912 to 137,136 B, and 116,544 to 116,608 B of `sram`, by the same rule: ROM debt of 6.5 RAMB36 owed to S14. Its one-interface image stays 58.5 (137,368 to 138,152 B of `rom`), and the platform's images stay 65.0 and 60.5 (146,256 and 146,648 B of `rom`, `ctrl_plat` unchanged; `plat_ledger.py` at `7c300127`). With the pin at tsn-c-stack `175cf9e0` (PR 38's long ENTITY_DISCOVER read), the join-timer fix and the hot list relearned on them, about 160 B more `rom` an image, every image stays within its entry: the size fixture's 62.5 and 58.5 (137,070 to 137,890 and 137,530 to 138,314 B of `rom` over the arms), and the platform's 65.0 and 60.5 (146,416 and 146,808 B of `rom`; `plat_ledger.py` at `fda89791`).
With #977's delivery bound (one binding change or loss completion a delivery, none in a pass that carries an SRP record alone; [its ruling of 2026-11-27 on the alone records](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7216582862), item 4) and the hot list relearned on it, the platform's one-interface image is 61.0: its `rom` 147,712 B, 256 B past the 147,456 B that 60.5 holds, 100,224 B of `sram`, `ctrl_plat` unchanged at 19,264 B, by the same rule: ROM debt of 5.0 RAMB36 owed to the hybrid XIP lane's issue. The platform's two-interface image stays 65.0 (147,312 B of `rom`), and the 1x1 images 46.5 and 47.5 (132,576 and 133,248 B; `plat_ledger.py` at `c63e9d58`).
The saved-state store's 100 ms window for its binding records (#1009) adds 72 B of `rom` at the platform's 1x1 points and 64 B at its 8x8 points, and no `sram` and no tile at any (`plat_ledger.py`: 127,640 and 129,424 B at 1x1, 141,744 and 143,496 B at 8x8, against `dev-soft-core` `c34e7d8b`'s 127,568, 129,352, 141,680 and 143,432 B); the size fixture's arms 64 to 72 B and no tile, each from its own plan: with one interface 132,472 B (no variant), 133,256 B (`declaring-outputs`) and 132,976 B (`answering-ports`), 57.0, 57.5 and 57.0 RAMB36 as at the base (132,408, 133,192 and 132,904 B), and with two 134,160, 134,976 and 134,656 B, 61.5 each as at the base (134,088, 134,912 and 134,592 B). No entry moves.
With #1009's window composed on #977's images (`dev-soft-core` `71bad8c0` merged), #977's population bound (40 B of `rom` at each platform 8x8 point: `plat_ledger.py` reads 147,136 and 146,744 B at `aad9a682`, the merge without it) and the hot list relearned on them, every image stays within its entry. The platform's 8x8 images are 60.5 and 65.0 (147,176 and 146,784 B of `rom`, one and two interfaces), its 1x1 images 132,032 and 132,720 B within the 56-RAMB36 budget (`plat_ledger.py` at `07c4575e`). The size fixture's one-interface image is 58.5 (137,816 to 138,600 B of `rom` over the arms, 98,944 to 99,008 B of `sram`), its two-interface image 62.5 (137,360 to 138,184 B, 116,544 to 116,608 B of `sram`). The relearn moves no byte of `rom`: the one-interface arms plan the same bytes at `7ae3ac2d` and `07c4575e`, and the two-interface figures are `7ae3ac2d`'s.
Each stream's SRP values for GET_STREAM_INFO (#1050: a Talker Failed's FailureInformation for each source, and each sink's accumulated latencies and FailureInformation) add 64 B to `ctrl_plat` at 1x1 with one interface, 128 B with two, 320 B at 8x8 with one and 640 B with two: 18,368, 20,160, 19,648 and 22,720 B, over the 18,304, 20,032, 19,328 and 22,080 B that the PHY poll's readout (#1032) leaves. #1032 set the platform's 8x8 entries at 61.5 and 66.0. With the saved-state store reset from a zero literal, AECP's cold reads through one copy of each wire reader and each sink's FailureInformation in its padding, the platform's 8x8 images plan 61.5 and 65.5 (149,368 and 149,168 B of `rom`, 100,608 and 118,464 B of `sram`; `plat_ledger.py`), and no entry moves.
An ACMP timer expiry served at its pass's poll (#1045: each interface's ACMP mailbox notes the current arm's expiry) adds 64 B to `ctrl_plat` with two interfaces and none with one: 18,368, 20,224, 19,648 and 22,784 B. The platform's 8x8 images plan 61.5 and 65.5 (149,376 and 149,224 B of `rom`, 100,608 and 118,528 B of `sram`; `plat_ledger.py`), its 1x1 images 47 and 48 RAMB36 within the 56-RAMB36 budget, and no entry moves.
#1050's records took the size fixture's two-interface 8x8 image to 63.0 tiles, past its 62.5: 608 B more `sram`, where 192 were left.
A source record grew from 32 to 40 B and a sink record from 26 to 44 B, and the image holds 18 of each. The sources were there twice, in the adapter and in the table it was initialised from (2 x 144 B), and the sinks once (320 B with their alignment).
The table is now on the frame of the start-up function that hands it over (#1171), and the image is back at 62.5 tiles:

| Size fixture, 8x8, two interfaces | `sram`, B | Left before the next granule, B | RAMB36 | SRP adapter, B | Source table, B |
|---|---:|---:|---:|---:|---:|
| before #1050 (`97376e0d`) | 116,544 | 192 | 62.0 | 5,808 | 576 |
| with #1050 (`b8246ca8`) | 117,152 | 1,632 | 63.0 | 6,272 | 720 |
| before #1171 (`db70b184`) | 117,168 | 1,616 | 63.0 | 6,272 | 720 |
| with the table on the frame | 116,448 | 288 | 62.5 | 6,272 | on the frame |

The platform's images keep the same table in `ctrl_plat` and were never past their entries. The least room among them is at 8x8 with one interface, 61.5 of 61.5 tiles: 40 B of `rom` before the next granule, #1121's firmware included, which is 96 B longer there.
Each image is refused half a tile past its entry, at 63.0 and 59.0 (the size fixture's), 66.5 and 62.0 (the platform's), as `ctrl_memory_ledger.py`'s boundary cases hold them.

Each override recognises its image by the image's own symbols.
`nvm_stage` is the 8x8 shape's staging buffer.
The second is the image's own object, sized by the two interfaces.
For the size fixture it is the per-interface table `image_allocation`, 8 bytes per interface.
For the platform it is its one static object, `struct ctrl_plat`, whose size follows the interface count and the shape's streams.
A change to that struct changes the size, so the override refuses the image until its entry is measured again.
A point's own measurement names its override, through `ctrl_memory.py plan --ledgered-point`, `ctrl_srp_image.py --ledgered-point` or `ctrl_plat_image.py --ledgered-point`.
The product SoC build plans an image at the entry whose every symbol it carries at its listed size (`ctrl_memory.own_point`, called by `add_ctrl_memory`; #923's ruling of 2026-11-16), and every other image at the budget, so every unledgered product SoC build is still held to 56 RAMB36. `ctrl_plat_image.py` without `--ledgered-point` plans the same way. `plan` itself names no point.
The [CPU budget harness](../../tb/verilator/ctrl_service_budget/README.md) names the size fixture's for that point only, for its image and its SoC plan (`build.py`, `LEDGERED_POINTS`).
The platform image's ledger gate, [`plat_ledger.py`](../../tb/verilator/ctrl_split_boot/plat_ledger.py), links the platform's image at every point and the size fixture's at both 8x8 points, names each override at its own point only, prints each image's room and the tiles left of its entry, and runs in CI as `sw/litex/test_ctrl_ledger.py` (#1171) ([section 6](#6-reproduce)).
`budget` refuses either override on any other image, the other override's image among them, and refuses its point past its tiles.
`rom`'s contents are the load segments' file bytes and nothing else.
So `entry bytes` reads them as well as the sections: the first word at the reset address must be in them.
`load coverage` requires them to carry every byte of every section with initial bytes.
`add_ctrl_memory` checks the CPU's origins, then reads and plans the image, which runs every other rule but the two staging rules.
`main()` runs the staging check before any export; the shape comes from `--entity-gen-dir`.

[`test_ctrl_memory.py`](../../sw/litex/test_ctrl_memory.py) plants a defect for every rule and requires that rule to refuse it.
It plans each ledgered point's image at its tiles by name; [`ctrl_memory_ledger.py`](../../sw/litex/ctrl_memory_ledger.py) holds the cases.
It requires `add_ctrl_memory` to plan each ledgered point's image at its own entry, and `budget` to refuse that image without the override and half a tile past its tiles, directly and through `add_ctrl_memory`; `add_ctrl_memory` also refuses an unledgered 8x8 image at 56.5, one with another `ctrl_plat` and one with none, and the product image half a tile past and with a `ctrl_plat` of another size.
It also plants each override on the same image's other points, on the other overrides' images, and on an 8x8 image carrying one of its two symbols alone, and requires `budget` to refuse each.
An override name the ledger does not hold is refused by `budget` too.
Ten planted ledgers each widen one entry to another point or image, or past its tiles.
The platform's two-interface entry loses its staging buffer or `ctrl_plat`, takes the 8x8 one-interface `ctrl_plat`, or plans 64.0.
The fixture's loses `image_allocation`, or plans the platform's 63.5.
The one-interface entry loses `ctrl_plat`, takes the 1x1 one-interface image's symbols or the two-interface `ctrl_plat`, or plans 59.0.
Each must turn the test red with the ledger's own entries, which the test pins, set aside.
It also requires this table to equal `ctrl_memory.RULES`.
For every rule it rebuilds the code with that rule removed or weakened, and requires a named failure.
Three of those rebuilds let an override plan any image, any image carrying its symbols, or any image with its staging buffer, and three more plan no image at its entry in the SoC build, or find its entry by its staging buffer or its symbols' names alone.

The three planted controls fail by name in the test and in the SoC build itself.
The test drives `milan_soc.py`'s own `main()` on the shipping 1x1 config's argv, with ELFs it writes:

- an allocation over budget, 58 RAMB36, refused by `budget`;
- a memory-map overlap, `.bss` at `.data`'s address, refused by `addresses`;
- a staging buffer of another shape, the 8x8 stage in the 1x1 build, refused by `stage size`.

A fourth case empties the reset segment's file bytes and keeps its section, refused by `entry bytes`.
Each is refused before any Verilog or init file is written.
`--ctrl-mailbox` alone and `--ctrl-firmware` alone are each refused.
The passing split export holds the image's banks and no BIOS ROM or SRAM, and its `rom` banks hold the image.

The same three controls, on the firmware linked at `c20ed894`, were also run once through the SoC build:

- an allocation over budget: the 8x8 two-interface image with a 16 KiB stack, 56.5 RAMB36;
- a memory-map overlap: `.bss` linked at `.data`'s address, which GNU ld accepts;
- a staging buffer of another shape: the 1x1 image in an 8x8 build, 3,344 against 13,264 bytes.

That run printed KLJ2 stage sizes, as `c20ed894` linked them.
Section 5 gives both formats' stage sizes.

## 4. Boot console and diagnostics

The split image loses:

- the LiteX BIOS and its console: banner, memory, flash, SDRAM and boot commands;
- the BIOS DDR3 initialisation (`sdram_init`);
- the shipping firmware's UART commands, because `libmilan_baremetal` is not linked.

It keeps the UART, `timer0`, `ctrl` (reset, scratch, bus errors) and the identifier memory.
It also keeps every Milan CSR.
Any console in the split image is the control firmware's.
The [target platform](../../sw/firmware/ctrl/plat/README.md#the-console) brings one, under decision D6 (#665): `milan_status` and `milan_gettime` in `milan_baremetal.c`'s lines, and one boot banner.
It also writes the CSR initialisation `milan_baremetal.c` writes for the same shape ([the CSR window](../../sw/firmware/ctrl/plat/README.md#the-csr-window)).

The split builds no DDR3 (#665 S9, decision D4).
The placement switch removed `KL_pp_shadow` from the split datapath, so no processor memory master remains.
`--ctrl-mailbox` therefore builds neither DDR3 nor integrated main RAM, nor the three processor memory bridges and their `ppmem` observer.
The bridges' window still binds the datapath's `PP_DESC_BASE_P` and `PP_RESP_BASE_P`, which the split datapath does not read, and places the build's descriptor image.
`--full` builds the MAC and the flash there, and `--ctrl-mailbox --with-dram` is refused.
The all-fabric build is unchanged: its 21 export files are byte for byte the base's, apart from the run's timestamps, the checkout and output paths, and LiteX's comment-only hierarchy tree.

The CSR map loses the `ddrphy`, `sdram` and `ppmem` banks, so the banks LiteX allocates after `ddrphy` move down.
The flash map the platform image links against is generated from the split export's `csr.csv` ([section 6](#6-reproduce)), so it follows them.
The identity gate refuses a split image that carries a `main_ram` region, a `ddrphy` or `sdram` bank or `ddram` pads ([the split image's identity](MAILBOX_SPLIT.md#the-split-images-identity)).

## 5. Fit

The image is the full F0-F5/F1 composition, linked by `ctrl_srp_image.py --with-aecp --layout split` with an 8 KiB stack.
It holds the descriptor image (7,512 / 20,800 B since #584, 19,520 B before it), the shape's `nvm_stage` and the lwSRP pool.
The stage was 3,344 / 13,264 B in KLJ2 and is 3,454 / 13,594 B in the split's KLJ3 (#823): ten-byte record headers. Since #584 the 8x8 stage is 14,250 B, its eight input ports' one-cluster maps and names.

The ledger at lane S1's face writer (#665) is planned by `ctrl_memory.plan`.
It links the firmware of `e493dccd` against its base `e76a755a`, with one runtime for both:

| Point | `rom` need, B | `sram` need, B | Planned RAMB36 equivalents | Base `e76a755a` | Against the 56-RAMB36 budget |
|---|---:|---:|---:|---:|---|
| 1x1, one interface (shipping) | 104,424 | 46,256 | 37.0 | 35.5 | within |
| 1x1, two interfaces | 106,008 | 57,648 | 40.5 | 38.5 | within |
| 8x8, one interface | 118,144 | 86,832 | 50.5 | 49.0 | within |
| 8x8, two interfaces (largest) | 119,800 | 112,992 | 57.5 | 56.0 | **over by 1.5 tiles, owed to lane S14** |

The face writer adds 6,496 to 6,592 B of `rom` and 336 B of `sram` at each point.
Its `applied` acknowledgement path, as `989c9f53` built it, accounts for 392 to 400 B of that `rom` and 16 B of that `sram`; at 8x8 with one interface it doubles `rom`'s last bank to 4 KiB, half a tile.
The model in which acknowledged state is the only truth a controller sees (#665, 6421238472) adds 1,056 B of `rom` and 224 B of `sram` at every point, against `989c9f53`, which did not have it:

- the record of the values a change overwrites, and its ten call sites;
- the swap that undoes and redoes the change;
- the held SUCCESS response, and the command's re-answer as a refusal;
- the wait's resolution, done or failed;
- the lock expiry's kept notification;
- the lock check's refusal while a change waits.

All 224 B of `sram` are the core's new state: the held response (`AECP_HELD_BYTES`, 122 B) with its interface, length and requester, the four recorded values, the noted change, the wait's deadline and its three flags.
Holding an expired lock by its owner until its release is applied, and refusing SET_SYSTEM_UNIQUE_ID as every change is while one waits, add 64 B more of `rom` and no `sram` at every point, against `6d2b77bb`.
The other three points keep their RAMB36 count: only at 8x8 with two interfaces do the added bytes cross a granule, in `rom`.
The shipping point has 24 B of `rom` left before its next granule would make it 37.5.
At 8x8 with two interfaces `rom`'s banks hold 119,800 B in 120,832 and `sram`'s 112,992 B in 114,688.
That is 57.5 RAMB36, a tile and a half over the budget, with 1,032 B of `rom` left before the next granule would make it 58.0.
Without this model the point had 104 B left at 57.0, so returning to 57.0 needs 1,016 B of `rom`.
RV32I has no compressed instructions. Two compactions were measured on throwaway edits at `4e3aab32`, and neither is taken:

- constant port tables in `aecp_face.c`, `aecp_mbx.c` and `ctrl_app_aecp.c`: 64 B of `rom`;
- IN_PROGRESS carrying the held SUCCESS body instead of re-answering the command: 64 B more.

Together they would leave 119,672 B, still 57.5.
The owner's decision D3 (#665, 6409738976) moves cold code and the descriptor image to QSPI flash in lane S14.
The rulings of 2026-10-26 ledger this point as owed to S14: one tile (#665, 6412739248), then a tile and a half (#665, 6425357821).
Only that point's measurement plans it, by name ([section 3](#3-named-refusals)); a SoC build plans past 56 only an image at the entry whose symbols it carries (below).
**The flip's ROM criterion is the owner's [decision of 2026-11-12](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6824896581)** (option A), which supersedes, for the flip only, the requirement of 56 RAMB36 or fewer at every point with S14 merged.
The flip proceeds with the two 8x8 points with two interfaces held as named ROM debt owed to S14, the move of cold code and the descriptor image to QSPI flash (decision D3):

- the target platform's image may plan 60.0 RAMB36, capped at 60.5; its debt is 4.0 RAMB36, 16,384 B of cold code to move, and since SRP's Talker declarations' merge with the tiers 60.5, the cap, by [#895's ruling of 2026-11-14](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6876349305), item 4, which [#897's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/897#issuecomment-6890824581), item 1, takes for GET_AS_PATH's read on them (#897), and the owner's [decision of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6892332745) for AECP's REBOOT on them (#871): a debt of 4.5 RAMB36, the cap fully used; since the PHY poll and its advertisement merged with them (#919), 61.0, by the owner's rule of 2026-11-15, which supersedes the cap until S14 ([#923's ruling](https://github.com/kebag-logic/milan-fpga/issues/923#issuecomment-6906679024)): a debt of 5.0 RAMB36, 20,480 B; at #925's head 61.0, the StreamIDs it holds taking its `sram` a 57th granule; and in the composed flip train 62.5 (#665): a debt of 6.5 RAMB36;
- the size fixture's image may plan 58.0, capped at 58.5, and since #894's composed image 59.0, the cap of the fallback of #894's [ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6844175391), item 2, and since GET_AS_PATH's read composed with SRP's Talker declarations 59.5, by [the owner's decision of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6892332745) (#897): a debt of 3.5 RAMB36;
- the target platform's 8x8 image with one interface, a shipping image, may plan 56.5 by the same rule, its own entry, which the product SoC build plans by the image's symbols (#919): a debt of half a tile;
- every other point, including every 1x1/1if point, stays at or under 56.

**Since #923** the owner's rule of 2026-11-15 governs, under [#923's ruling of 2026-11-16](https://github.com/kebag-logic/milan-fpga/issues/923#issuecomment-6906679024): the control memory's ROM may overflow for now as debt owed to S14, and a measured overflow raises its entry and names the debt, with no stop.
It supersedes the 60.5 cap of 2026-11-12 until S14, and the flip PR reports every point.
The physical fit on the device and the timing floor still gate every built image.
At #923's head the entries are:

- the target platform's 8x8 image with two interfaces, 61.0 RAMB36, a debt of 5.0;
- the size fixture's 8x8 image with two interfaces, 59.5;
- the target platform's 8x8 image with one interface, a product image, 56.5, a debt of 0.5 RAMB36, 1,280 B of `rom`, its own entry, which the product SoC build plans it at by its symbols;
- every other point stays at or under 56.

**Since #584** each 8x8 STREAM_PORT_INPUT owns one AUDIO_CLUSTER (Milan v1.2 5.3.3.8): 8 more descriptors and writable names, a descriptor image 1,280 B larger (20,800 B) and a stage 656 B larger (14,250 B). Every 8x8 image was linked again at that head and at its base, the flip's reviewed head `dd163e41`, with one runtime for both; the 1x1 points are unchanged to the byte:

| Point | Base `rom` / `sram`, B | #584 `rom` / `sram`, B | RAMB36, base to #584 | Entry |
|---|---:|---:|---:|---|
| the target platform's 8x8, one interface (product) | 139,208 / 98,160 | 140,544 / 99,904 | 58.0 to 59.0 | 59.0, a debt of 3.0 RAMB36 owed to S14 |
| the target platform's 8x8, two interfaces | 140,784 / 115,504 | 142,120 / 117,312 | 63.0 to 64.0 | 64.0, a debt of 8.0 |
| the size fixture's 8x8, one interface | 130,032 / 96,928 | 131,368 / 98,672 | 56.0 to 57.0 | 57.0, a new entry, a debt of 1.0 |
| the size fixture's 8x8, two interfaces | 131,536 / 114,320 | 132,880 / 116,064 | 60.5 to 61.0 | 61.5, a debt of 5.5: its arms (answering-ports, declaring-outputs, the saved-state harness's guard probe) plan 61.5 |

The growth is not uniform. `rom` grows 1,336 B at three points and 1,344 B at the size fixture's two-interface image; `sram` grows 1,744 B at three points and 1,808 B at the target platform's two-interface image. What grows is the descriptor image and its names (1,280 B), the stage (656 B) and the input ports' map rows; how each image's linker places them between `rom` and `sram` was not measured symbol by symbol, so no share is stated per section. Each entry is the most any image of its point plans: every labelled variant of the CPU budget harness, every arm of the split saved-state harness and every planted mutation was linked at both 8x8 points, at the head and at the base (56.0 and 60.5 at the base, 57.0 and 61.5 at the head).

Each entry is the image's measured tiles by the owner's rule of 2026-11-15 (#923's ruling of 2026-11-16): the ROM may overflow as recorded debt, and the physical fit and the timing floor gate every built image.

In the composed flip train (measured [below](#5-fit)) the entries were:

- the target platform's 8x8 image with two interfaces, 63.5 RAMB36 with the Talkers SRP keeps for StreamIDs no binding holds (#969), a debt of 7.5, 30,720 B of cold code to move;
- the size fixture's 8x8 image with two interfaces, 60.5, a debt of 4.5;
- the target platform's 8x8 image with one interface, a product image, 58.5 with the kept Talkers (#969), a debt of 2.5, 10,240 B, its own entry, which the product SoC build plans it at by its symbols;
- every other point stays at or under 56.

On the post-flip composition train (#956, #957, #950, #954, #948, #584, #969, #973, #972) they are 64.5 (a debt of 8.5), 61.5 (5.5), 59.5 (3.5), and the size fixture's 8x8 image with one interface 57.5 (1.5). The saved-state store's binding window (#1009) leaves each as it is.
With #977 composed on that train ([section 3](#3-named-refusals)) they are 64.5 (a debt of 8.5), 62.0 (6.0), 60.5 (4.5) and 58.0 (2.0).

S14 is the first lane after the flip.
`ctrl_memory.LEDGERED` holds the platform's two-interface entry at 64.5 on the post-flip composition train (#956, #957, #950, #954, #948, #584, #969, #973, #972), 64.0 with each 8x8 STREAM_PORT_INPUT's AUDIO_CLUSTER (#584), 63.5 in the composed flip train (#665), its measured tiles with the Talkers SRP keeps for StreamIDs no binding holds (#969), 63.0 with each AAF Stream Input's current format written into its receive-monitor context (#946), 62.5 with the StreamIDs held with their latest Talker kind (#925) on the train's other changes, 62.0 with the map edits' commit (#923) before them, 61.5 on the train before the commit, 61.0 since the PHY poll's merge (#919), at #923's head and at #925's, 60.5 before them, its cap since SRP's Talker declarations' merge with the tiers (#895), which GET_AS_PATH's read composed on them takes (#897), as AECP's REBOOT on them does (#871), and 60.0 before that; the platform's one-interface entry at 59.5 on the post-flip composition train, 59.0 with #584's clusters, 58.5 in the composed train with the kept Talkers (#969), 58.0 with the largest legal record's cut and the hot list relearned on it, 57.5 before them, 57.0 on the train before the commit, 56.5 with the PHY poll (#919) and at #923's head; and the size fixture's at 61.5 with #584's clusters (its one-interface image at 57.5 on the post-flip composition train, 57.0 with #584's), 60.5 in the composed train with the largest legal record's cut, 60.0 before it, 59.5 since GET_AS_PATH's read composed with SRP's Talker declarations (#897), by [the owner's decision of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6892332745), and at #923's head, 59.0 before it, its cap since the tiers' merge (#894), and 58.5 before that by the [ruling of 2026-11-12](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6831583372) on round 30's STOP (below). Each is refused half a tile past ([section 3](#3-named-refusals)).
These figures are planned, not mapped.

The ledger at lane S2b's merge of S1's face writer (#665, `dev-soft-core` `f4c9ad4f`) is planned the same way.
It links the merged firmware of `51fa5f18` against the branch before the merge, `bf1773c0`, with one runtime for both:

| Point | `rom` need, B | `sram` need, B | Planned RAMB36 equivalents | Before the merge, `bf1773c0` | Against the 56-RAMB36 budget |
|---|---:|---:|---:|---:|---|
| 1x1, one interface (shipping) | 103,520 | 44,960 | 36.5 | 35.0 | within |
| 1x1, two interfaces | 104,968 | 56,352 | 40.0 | 38.5 | within |
| 8x8, one interface | 117,128 | 85,536 | 50.0 | 48.5 | within |
| 8x8, two interfaces (largest) | 118,584 | 111,696 | 56.5 | 55.0 | **over by half a tile**, within the 57.5 ledgered and owed to lane S14 |

The merge adds 6,264 to 6,376 B of `rom` and 336 B of `sram` at each point, the face writer's.
Each point plans half a tile under S1's own ledger above, and the largest a whole tile, because the branch's compactions (sections 11 to 13) are in both.
These figures are planned, not mapped.

**The split's KLJ3 format (#823).** The size fixture was linked again at its base `a9d69c77` and with KLJ3, one runtime for both:

| Point | Base `rom` / `sram`, B | KLJ3 `rom` / `sram`, B | Delta, B | RAMB36, base to KLJ3 |
|---|---:|---:|---:|---:|
| 1x1, one interface (shipping) | 104,448 / 46,272 | 105,160 / 46,624 | +712 / +352 | 37.0 to 37.5 |
| 1x1, two interfaces | 106,032 / 57,648 | 106,744 / 58,016 | +712 / +368 | 40.5 to 41.0 |
| 8x8, one interface | 118,168 / 86,848 | 118,872 / 87,424 | +704 / +576 | 50.5 to 51.0 |
| 8x8, two interfaces (largest) | 119,824 / 113,008 | 120,536 / 113,584 | +712 / +576 | 57.5 to 57.5 |

The `sram` delta is the stage's two bytes a record and the store's open bits, 36 words per array.
Every point stays within 56 RAMB36, and the ledgered point within its 57.5, with 296 B of `rom` left before 58.0.
The target platform's image was not linked again; its `ctrl_plat` is unchanged.

The [target platform](../../sw/firmware/ctrl/plat/README.md)'s image (#665 S3) replaces the size fixture's `main` with the platform's, and links with `ctrl_plat_image.py`.
Planned by `ctrl_memory.plan` from the firmware of `b8628704`, beside the fixture at the same commit, both linked with the same runtime:

| Point | Platform `rom` / `sram` need, B | Platform RAMB36 | Fixture `rom` / `sram` need, B | Fixture RAMB36 | Platform minus fixture, B | Against the budget |
|---|---:|---:|---:|---:|---:|---|
| 1x1, one interface (shipping) | 109,560 / 47,168 | 39.0 | 104,448 / 46,272 | 37.0 | +5,112 / +896 | within |
| 1x1, two interfaces | 111,200 / 58,592 | 42.0 | 106,032 / 57,648 | 40.5 | +5,168 / +944 | within |
| 8x8, one interface | 123,304 / 87,760 | 52.0 | 118,168 / 86,848 | 50.5 | +5,136 / +912 | within |
| 8x8, two interfaces (largest) | 125,048 / 113,936 | 59.0 | 119,824 / 113,008 | 57.5 | +5,224 / +928 | **over by 3.0 tiles, ledgered at 59.0, owed to lane S14** |

At 8x8 with two interfaces the platform's `rom` banks hold 125,048 B in 126,976 and its `sram` banks 113,936 B in 114,688.
That is 59.0 RAMB36, three tiles over the budget and a tile and a half over the fixture's 57.5.
It cannot reach 57.5 within the platform's files, because each region is planned in power-of-two banks of whole granules.
The fixture's own `sram` (113,008 B) already needs 28.0 tiles, so `rom` would have to fit 29.5 tiles (120,832 B).
That is a cut of 4,216 B from the platform's 5,224 B of `rom`.
The owner's ruling of 2026-10-29 (#665, 6505997821) ledgers that point at 59.0, owed to lane S14 under decision D3: the boot and the CSR policy are cold code, which D3 moves to flash.
It amends ruling 6425357821's 57.5 for this one image, and `ctrl_memory.LEDGERED` names it `platform-8x8-two-interfaces` ([section 3](#3-named-refusals)).
Every other point stays within 56 RAMB36.
For the flip the owner's decision of 2026-11-12 (above) ledgers this point at 60.0, as ROM debt owed to S14, and #895's ruling of 2026-11-14 at its 60.5 cap (above).

At this branch's head the two images are built alike, RV32IM with the record mover and the word-wide primitives (`ctrl_plat_image.py` takes `ctrl_srp_image.py`'s split flags and audits), and the branch's compactions are in both:

| Point | Platform `rom` / `sram` need, B | Platform RAMB36 | Fixture `rom` / `sram` need, B | Fixture RAMB36 | Against the budget |
|---|---:|---:|---:|---:|---|
| 1x1, one interface (shipping) | 109,152 / 45,920 | 38.5 | 104,048 / 45,008 | 36.5 | within |
| 1x1, two interfaces | 110,808 / 57,344 | 41.5 | 105,656 / 56,400 | 40.0 | within |
| 8x8, one interface | 122,792 / 86,496 | 51.5 | 117,656 / 85,584 | 50.0 | within |
| 8x8, two interfaces (largest) | 124,480 / 112,672 | 58.5 | 119,264 / 111,744 | 57.0 | **over by 2.5 tiles**, within the 59.0 and the 57.5 ledgered, owed to lane S14 |

These are planned, not mapped.
THE STEP (`ctrl_loop.h`, section 13) and SRP's one build a pass add 336 to 424 B of `rom` and 16 to 32 B of `sram` at each point; at 8x8 with two interfaces each image takes half a tile more than the round before's 58.0 and 56.5 (#665, 2026-11-02): the fixture's `rom`, 424 B more, one more 2 KiB bank, and the platform's `sram`, 32 B more than the 112,640 B its banks held exactly.
THE STEP's age limit, SRP's turn read before the poll's visits and the store's walk-free mark add 152 to 224 B of `rom` and up to 16 B of `sram` at each point (#665, 2026-11-03); only the platform's 1x1 two-interface image takes half a tile more, 41.5, its `rom` 216 B past the 110,592 B, 54 banks of 2 KiB, that it filled exactly.
`ctrl_plat` is 20,288 B at the largest point and 20,096 B before this branch's merge of the tsn-c-stack pin move (its 152 B in `app`, the struct padded to its 64-byte alignment); the ledger last named 19,968 B, a size the struct had already outgrown at round 27's head (20,096 B measured there), and 19,960 B before the age limit's two fields, 19,944 B before THE STEP's four fields and 21,240 B when the ledger above named it, so the ledger names the new size, as it requires when that struct changes. Its size at each point was measured in the composed build by `ctrl_plat_image.py` at that merge: 17,472, 19,008, 18,112 and 20,288 B (`ctrl_memory_ledger.py`; 17,536, 19,008, 18,176 and 20,288 B at #894's head `07ed787e`, below, and 17,536, 19,072, 18,240 and 20,352 B at this branch's, at this section's end).

At round 29's head (`b2d39235`), the merge of the pin move's round 2 head (tsn-c-stack `715589c`) with the record commits of #665, planned by `ctrl_memory.plan` from both images built alike, one runtime and one split SoC export a shape:

| Point | Fixture `rom` / `sram` need, B | Fixture RAMB36 | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B |
|---|---:|---:|---:|---:|---:|
| 1x1, one interface (shipping) | 107,896 / 45,552 | 38.0 | 112,968 / 46,512 | 39.5 | 17,472 |
| 1x1, two interfaces | 109,600 / 56,944 | 41.0 | 114,696 / 57,968 | 43.0 | 19,008 |
| 8x8, one interface | 121,440 / 86,416 | 51.5 | 126,560 / 87,392 | 52.5 | 18,112 |
| 8x8, two interfaces (largest) | 123,112 / 112,576 | 58.0, ledgered | 128,264 / 113,568 | 59.5, within its 60.0 | 20,288 |

With SRP's Talker declarations following each source's validity (#895: a source declares only while MAAP holds its destination and a probe of the last 15 s or a registered Listener asks for it, withdraws when that lapses, and holds a changed destination two LeaveAllTime periods), at #895's round 2 head (`18300f6e`), which merged #810's round 29 head, planned the same way:

| Point | Fixture `rom` / `sram` need, B | Fixture RAMB36 | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B |
|---|---:|---:|---:|---:|---:|
| 1x1, one interface (shipping) | 108,872 / 45,568 | 38.5 | 113,936 / 46,576 | 39.5 | 17,536 |
| 1x1, two interfaces | 110,664 / 56,976 | 41.5 | 115,760 / 58,032 | 43.0 | 19,072 |
| 8x8, one interface | 122,400 / 86,464 | 51.5 | 127,504 / 87,456 | 53.0 | 18,176 |
| 8x8, two interfaces (largest) | 124,136 / 112,624 | 58.0, ledgered 58.5 | 129,288 / 113,632 | 60.0, ledgered | 20,352 |

Against #810's round 29 head (`b2d39235`, the table above), each image linked at both commits from the same runtime archives and split SoC exports, the declarations add 944 to 1,064 B of `rom` (the most at both 1x1 two-interface images) and 16 to 64 B of `sram` an image; `ctrl_plat` grows 64 B at every point. The size fixture's 8x8 image with two interfaces held 124,136 B of `rom` in 124,928 and 112,624 B of `sram` in 112,640, 58.0 tiles, with 16 B of `sram` to spare; its `answering-every-port` arm held 124,444 B of `rom` and 112,688 B of `sram`, 58.5 tiles, within the 58.5 its entry ledgered there. The platform's image at that point planned 60.0 tiles, `rom` 129,288 B in 131,072, within the 60.0 its entry ledgered there (cap 60.5); lane S14 owes 4.0 RAMB36, 16,384 B of cold code, to bring it to 56.

Before #895, the size fixture's 8x8 image with two interfaces held 123,112 B of `rom` in 124,928, 58.0 tiles, 1,816 B before its next granule, within the 58.0 its entry then ledgered ([section 3](#3-named-refusals); 126,608 B within its 59.0 at this branch's head, [section 13](#the-bound-and-the-slice-at-140-ms-895)).
The platform's image at that point planned 59.5 tiles, within the 60.0 its entry ledgers by the owner's [decision of 2026-11-12](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6824896581) (above): its `rom` needed 128,264 B in 129,024 (131,752 B in 133,120 at this branch's head, [section 13](#the-bound-and-the-slice-at-140-ms-895)), 1,288 B past the 126,976 of its banks at the 59.0 of ruling 6505997821, and so did this branch's head before the merge (127,664 B) and round 27's (127,544 B). Every link of that image since round 27 was refused first by a stale `ctrl_plat` size, so its tiles were not read, and no gate linked the platform image with its override. [`plat_ledger.py`](../../tb/verilator/ctrl_split_boot/plat_ledger.py) now does, at every point: it links the platform's image against the split SoC's own maps with the override its point takes, and grades each image against the ledger, each check apart so that a stale key does not hide a plan past its tiles: the link, the image's `ctrl_plat` against `ctrl_memory_ledger.py`'s record and its override's key, and its plan against its override's tiles or the 56-RAMB36 budget, with every override of the platform's image linked at a point. Seven planted ledgers must each be refused as they require: a stale key, a plan past its tiles, both at once, a stale record, the budget under a point's plan, the override not taken and an override no point links ([section 6](#6-reproduce)).
The CPU budget harness's 8x8/2if `answering-every-port` arm, the size fixture with a test port that answers every notice ([section 13](#the-polls-by-source)), was then the image nearest its ledger: its build was refused once its `rom` passed 122,880 B, the granule past which the plan would take 58.0 tiles against the 57.5 then ledgered ([section 3](#3-named-refusals)) (#665, the [round 25 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6751196896), item 5). With the entry at 58.0 the granule was 124,928 B; at 58.5, the cap then, the point's `rom` and `sram` banks were 124,928 and 114,688 B, and any further growth at that point was a STOP (below); at the head the entry is 59.0, its cap since the tiers' merge (above).

| Image | Arm's `rom`, B | Margin to the granule, B |
|---|---:|---:|
| `a30c9986` (the merge of `dev-soft-core` `1d6bf555`, the arm's readers sharing its path reader) | 122,868 | 12 |
| `3a1d14c2` (SRP's retry bounded by its source, `struct srp_mbx`'s two frame buffers last) | 122,556 | 324 |
| `3a1d14c2` with tsn-c-stack #32 at the pin (a scratch build) | 123,012 | 132 over |
| This head (a notice addressed in place, SRP's comparisons by `same`) | 122,636 | 244 |
| This head with tsn-c-stack #32 at the pin (a scratch build, refused by the ledger) | 123,084 | 204 over |
| The merge of the pin move (tsn-c-stack `715589c`, which carries #32), the entry at 58.0 | 123,420 | 1,508 under 124,928 |
| The merge of the pin move's round 4 head and of `dev-soft-core` `0fb66211` (round 30), the entry at 58.5 | 124,116 | 812 under 124,928 |
| The merge of `dev-soft-core` `cec88385` with GET_AS_PATH read through the face (#897), the arm's `a_path` in the face's `path` port | 124,452 | 476 under 124,928 |
| The merge of `894-tiers` `5b264bf2` (#894's tiers) with GET_AS_PATH read through the face, the entry at 59.0 | 126,012 | 964 under 126,976 |
| The merge of `894-tiers` `234bc149` (#902's round 13) with GET_AS_PATH read through the face, the entry at 59.0 | 126,436 | 540 under 126,976 |
| The merge of `dev-soft-core` `70f4056f` (#901) with GET_AS_PATH read through the face, the entry at 59.5 | 127,252 | 1,772 under 129,024 |
| SRP's Talker declarations (#895), the entry at 58.0 | 124,444 | 484 under 124,928, but its `sram`, 112,688 B, is 48 B past 112,640: refused at 58.0, 58.5 tiles |

With SRP's Talker declarations the arm's `sram` passes its granule. SRP's adapter holds three source masks and an owed flag an interface (16 B each in its 8-byte-aligned interface struct), a hold-off counter a source and the unit fixture's flag: 48 B at 8x8/2if, and the arm's test port 64 B more. The cuts the ruling names, the masks 16 bits wide outside the interface struct, one hold-off counter an interface and no flag, recover about 30 B of the 48, so the entry is 58.5, its cap (#895, issuecomment-6824623445, item 2).

The retry's rule added about 104 B of code, and with the two 1.5 KB buffers last every other field of the adapter is within a load's reach of its address, which takes 348 B of address arithmetic off `srp_mbx.o` (11,916 to 11,568 B of `.text`). The other arms at `3a1d14c2`: `answering-later` 122,400 B, `answering-ports` 122,416 B, arm A 122,248 B. Round 26's cuts ([section 13](#the-long-window-load)) add 80 B to arm A (122,328 B at this head) and to the arm: the notice's addressing in place, `same` and its calls, less the pool's two `memcpy` calls. tsn-c-stack #32 grows the core's `acmp.o` from 12,748 to 13,300 B of `.text`, so the pin move that carries it owes this arm 204 B of `rom`, or its next granule.

**With the control loop's tiers** (#894, at #894's head `07ed787e`, which #902 merged into `dev-soft-core`; this branch's head is planned at this section's end; the [ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6839847820): each point within its cap, measured from the built image, rom and sram separately). The owed-notice queue's slots each hold the largest legal AECPDU, 552 B (`AECP_OWED_BYTES`, the [ruling of 2026-11-13 on the owner's questions](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6844175391) ([confirmed by the owner](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6844947317)), option A), 16 of them at one interface (`AECP_MBX_OWED_SLOTS`), 6,144 B more `sram` there than 128 B slots took. Where the count is 0, at two interfaces, the integrator names neither the slots nor the queue's operations (`aecp_owed_queue`), so the image links none of the queue's code: 200 B less `rom` in the size fixture's two-interface images and 208 B less in the platform's. Each image, linked as `ctrl_srp_image.py` and `ctrl_plat_image.py` link it, against the caps (56 RAMB36 everywhere; at 8x8 with two interfaces the size fixture's 59.0 and the platform's 60.5), at the merge of #810's `084cf7a8` into the tiers with #904's map checks and THE PACE ([section 13](#the-tiers)):

| Point | Fixture `rom` / `sram` need, B, at #894's head (the ruling's head) | Fixture RAMB36 | Platform `rom` / `sram` need, B, at #894's head (the ruling's head) | Platform RAMB36 | Against the cap |
|---|---:|---:|---:|---:|---|
| 1x1, one interface (shipping) | 111,024 (110,400) / 55,152 | 41.0 (40.5) | 116,072 (115,456) / 56,224 | 42.5 | within 56 |
| 1x1, two interfaces | 112,312 (111,696) / 57,312 | 41.5 | 117,384 (116,768) / 58,336 | 43.5 | within 56 |
| 8x8, one interface | 124,528 (123,936) / 96,240 | 54.0 | 129,624 (129,032) / 97,264 | 56.0 | at 56, accepted |
| 8x8, two interfaces (largest) | 125,792 (125,200) / 113,168 | 59.0 | 130,920 (130,328) / 114,160 | 60.0 | within 59.0 and 60.5, ledgered at 59.0 and 60.0 |

The size fixture's 8x8 image with two interfaces holds 125,792 B of `rom` in 126,976 at #894's head (125,200 at the ruling's head), past the 124,928 B that 58.5 holds, so its entry is 59.0 by the fallback of #894's [ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6844175391), item 2 ([section 3](#3-named-refusals)). The platform's image there holds 130,920 B of `rom` in 131,072 at #894's head, 152 B before the granule its ledger's 60.0 holds (130,328 B and 744 B at the ruling's head). The platform's 8x8 one-interface image plans exactly 56.0, which the budget accepts ([section 3](#3-named-refusals)); its `sram` needs 97,264 B in 98,304. `ctrl_plat` is 17,536, 19,008, 18,176 and 20,288 B at the four points on #894's head (`ctrl_memory_ledger.py` records this branch's, 17,536, 19,072, 18,240 and 20,352 B). #904's map checks and THE PACE added 480 to 488 B of `rom` at each point before the merge (`aecp_maps.c`, `aecp_mbx.c`), and the pace's stamp takes the tail padding of `struct aecp`, so no struct the ledger pins grows.
The sync of dev `6b66f66d` (#665) adds 32 to 40 B of `rom` at each point to dev-soft-core's `70f4056f` and moves no tile: the shipping configs' #840 identity (entity_id, entity_model_id and MAC) is compiled in as immediates, and `sram` is unchanged. At the sync's head the platform's 8x8 one-interface image holds 130,224 B of `rom` in 131,072, 56.0 RAMB36 with 848 B to spare, and its two-interface image 131,784 B in 133,120, at its ledger's 60.5.

**With the PHY poll** (#919: `plat/ctrl_plat_phy.c`, the release's PHY poll on THE STEP, and #840's 1000BASE-T-only advertisement on it). The size fixture composes no PHY, so its images are unchanged. Each image is linked as `plat_ledger.py` links it, against the split SoC's own `csr.csv`, at the head, with dev-soft-core `70f4056f`, this branch's base since its merge, in parentheses:

| Point | Platform `rom` / `sram` need, B | Platform RAMB36 | `ctrl_plat`, B | Against its limit |
|---|---:|---:|---:|---|
| 1x1, one interface (shipping) | 119,500 (117,488) / 56,288 (56,224) | 43.5 (43.0) | 17,600 (17,536) | within 56 |
| 1x1, two interfaces | 121,084 (119,072) / 58,464 (58,400) | 44.5 (44.0) | 19,136 (19,072) | within 56 |
| 8x8, one interface (shipping) | 132,204 (130,200) / 97,392 (97,328) | 56.5 (56.0) | 18,240 (18,240) | at its entry's 56.5, S14's debt, 916 B of `rom` left |
| 8x8, two interfaces (largest) | 133,772 (131,752) / 114,352 (114,224) | 61.0 (60.5) | 20,416 (20,352) | at its entry's 61.0, S14's debt, 1,396 B of `rom` left |

By file, from the two link maps, `rom` grows only in the platform's own objects:
- `ctrl_plat_phy.o`, 1,939 B: the poll's 1,354 B and the advertisement's 585 B, 64 of them the check of its restart's outcome;
- `ctrl_plat.o`, 60 to 68 B: the poll's arm, its THE STEP binding and the refused stage's call;
- `ctrl_plat_main.o`, 12 B: the bus map's three PHY addresses.

That is 2,011 to 2,019 B an image. `struct ctrl_plat` takes the poll's state, which the 64-byte aligned struct's padding holds at 8x8 with one interface and which takes one more alignment unit, 64 B, at the other three points. The 8x8 one-interface image passes 56.0 with the poll alone, as #895's declarations merged with it. Its entry is the owner's rule of 2026-11-15 ([#923's ruling](https://github.com/kebag-logic/milan-fpga/issues/923#issuecomment-6906679024)), as the two-interface entry's 61.0 is.

Before #810's merge the size fixture's images were 40.5, 41.0, 53.5 and 58.0 RAMB36 and the platform's 42.0, 43.0, 55.5 and 59.5 with #904's checks and THE PACE, and 40.0, 41.0, 53.5 and 58.0 and 42.0, 43.0, 55.5 and 59.5 without them; before the slots grew and the queue was compiled out, 38.5, 41.0, 52.0 and 58.0 and 40.5, 43.0, 54.0 and 59.5.

**With AECP's REBOOT** (#871, merged on #894's tiers at `41ca9f87`: the platform's receive gate and reset port, AECP's acceptance and release, and THE RETRY held after the SUCCESS), measured from the built images by `tb/verilator/ctrl_split_boot/plat_ledger.py` (the platform's) and `ctrl_srp_image.py` (the size fixture's), each against its shape's split SoC export:

| Point | Fixture `rom` / `sram` need, B | Fixture RAMB36 | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B | Against the cap |
|---|---:|---:|---:|---:|---:|---|
| 1x1, one interface (shipping) | 111,392 / 55,216 | 41.0 | 117,276 / 56,352 | 43.0 | 17,664 | within 56 |
| 1x1, two interfaces | 112,680 / 57,376 | 42.5 | 118,604 / 58,464 | 43.5 | 19,136 | within 56 |
| 8x8, one interface | 124,896 / 96,304 | 54.5 | 130,828 / 97,392 | 56.0 | 18,304 | at 56, accepted |
| 8x8, two interfaces (largest) | 126,160 / 113,232 | 59.0 | 132,140 / 114,288 | 60.5 | 20,416 | ledgered at 59.0 and 60.5 |

The platform's images take 1,796 to 1,836 B more `rom` than at #894's head, and `ctrl_plat` 128 B more at every point (the gate's saved bindings and the REBOOT's state in `struct aecp`).
At 8x8 with two interfaces the platform's image plans 60.5 RAMB36, past the 60.0 its entry held, so by the owner's [decision of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6892332745) the entry is raised to 60.5, ROM debt owed to S14 ([section 3](#3-named-refusals)).
The size fixture's image at that point holds 126,160 B of `rom` in the 126,976 B of its 59.0, within its entry.

The figures by part below are `b8628704`'s.

By part, from the two link maps, with one section per function and object, the platform's bytes minus the fixture's at each point (`rom` / `sram`, B):

| Part | 1x1, one interface | 1x1, two interfaces | 8x8, one interface | 8x8, two interfaces |
|---|---:|---:|---:|---:|
| The boot: `ctrl_plat_boot` with the composition, MAAP owner and SRP source set-up it inlines, `ctrl_plat_step` and the image hook; the three configurations it holds (`config`, `aecp_config`, `srp_config`) | +1,528 / +128 | +1,656 / +144 | +1,532 / +128 | +1,692 / +144 |
| The CSR policy: identity, the fifteen writes, status and time of day (`ctrl_plat_csr.c`) | +788 / 0 | +788 / 0 | +788 / 0 | +788 / 0 |
| The console (`ctrl_plat_console.c`, its digit table and its state) | +1,748 / +588 | +1,748 / +588 | +1,748 / +588 | +1,748 / +588 |
| The console's and the boot's strings, merged | +762 / 0 | +762 / 0 | +762 / 0 | +762 / 0 |
| MAAP's port: the window's two accesses, the allocation report and `maap_csr.c`, with its state | +916 / +32 | +916 / +32 | +916 / +32 | +916 / +32 |
| ACMP's talker sources: `source`, `locked`, `stream`, `notice` | +164 / 0 | +164 / 0 | +164 / 0 | +164 / 0 |
| SRP's licence port | +48 / 0 | +48 / 0 | +48 / 0 | +48 / 0 |
| AECP's observations: `random_value`, `path` | +12 / 0 | +12 / 0 | +12 / 0 | +12 / 0 |
| `main`, the generated policy and stream table, and `env` (`ctrl_plat_main.c`) | +168 / +56 | +168 / +56 | +224 / +56 | +224 / +56 |
| The bus port (`ctrl_plat_mmio.c`) | +16 / 0 | +16 / 0 | +16 / 0 | +16 / 0 |
| The rest of `struct ctrl_plat`, against the fixture's `image_allocation`, `image_licences` and two constant port tables | -80 / +114 | -80 / +128 | -80 / +107 | -80 / +114 |
| The size fixture's `main` and its callbacks, removed (`ctrl_aecp_image.c`) | -980 / 0 | -1,052 / 0 | -1,012 / 0 | -1,088 / 0 |
| Every other object: the same sources, built against the platform's bus map | +16 / 0 | +16 / 0 | +16 / 0 | +16 / 0 |
| Alignment | +6 / -22 | +6 / -4 | +2 / +1 | +6 / -6 |
| **The platform minus the fixture** | **+5,112 / +896** | **+5,168 / +944** | **+5,136 / +912** | **+5,224 / +928** |

The other members of `struct ctrl_plat` are the objects the fixture holds with the same types: the application, SRP, AECP, its bridge and face, ACMP's configuration, the saved state and the sources.
They are equal in both images, and so are the AEM image, its pools and lwSRP's pool.
The ports' rows are the platform's callbacks; the fixture's stand-ins for them are in its removed `main` row.
The rest of `struct ctrl_plat` is its stage, version, MAAP allocations, licences and drop count, and the ACMP and AECP port tables the fixture keeps constant in `rom`.
The five largest `.bss` objects at the shipping point are lwSRP's pool (9,920 B), the application (8,880 B), SRP (4,824 B), the descriptor image's values (4,527 B) and AECP (3,352 B).
At the largest point they are lwSRP's pool (48,064 B), F1's `nvm_stage` (13,264 B), the descriptor image's values (11,753 B), the application (10,064 B) and SRP (5,896 B).
The held open (`ctrl_app_open_held`) adds 24 B of `rom` and 16 B of `sram` to the fixture too; at the shipping point its `rom` then fills its last granule exactly, still 37.0.

The figures below link the firmware of `8ab2b539`, which carries dev `c6bd08c6`: F-INT's publication writers and lwSRP `08ee86e8`.
Mapped out of context by `syn/ooc/ctrl_memory_ooc.py`: Vivado 2026.1, `xc7a100t-fgg484-2`, `AreaOptimized_high`.

| Point | `rom` need, B | `sram` need, B | Planned RAMB36 equivalents | As mapped RAMB36 / RAMB18 | As mapped tiles | LUT cells / FF | Byte floor |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1x1, one interface (shipping) | 96,624 | 45,776 | 35.5 | 34 / 2 | 35.0 | 128 / 8 | 35 |
| 1x1, two interfaces | 98,056 | 57,152 | 38.0 | 37 / 1 | 37.5 | 89 / 7 | 38 |
| 8x8, one interface | 110,344 | 86,336 | 48.5 | 46 / 2 | 47.0 | 417 / 42 | 48 |
| 8x8, two interfaces (largest) | 111,848 | 112,464 | 55.0 | 53 / 2 | 54.0 | 266 / 34 | 55 |

"Planned" is `ctrl_memory.plan` with every bank in block RAM.
The banks hold 97.2 to 99.8 percent of their bytes.
The byte floor is the flat linked span at 4,096 B per RAMB36, rounded up.
Every point is within the 56-RAMB36 budget.
The largest leaves 2 tiles as mapped.
The budget check reads the planned 55.0, so its banks can grow 4 KiB (1.0 tile) before it is refused; with the unused bytes inside them, 5,064 B.

Two Vivado optimisations put the ROM below its plan:

- it trims a ROM bit column that is constant across a bank, so `16384x31` takes 15 RAMB36 and one RAMB18;
- it maps a small or sparse ROM bank into logic: the 1,024-word bank at 8x8 with one interface, and the 512-word bank at 8x8 with two interfaces.

At 1x1 every `rom` bank is in block RAM.
At 8x8 that logic, with the `rom` region's bank decode and read multiplexer, is most of each point's LUT cells: 327 of 417 with one interface, and 169 of the largest point's 266.
A LUT cell is one LUT primitive, as `ctrl_memory_ooc.py` counts them; `report_utilization` gives 161 Slice LUTs for the largest point's `rom` region.
The decode and multiplexer are not free: two `rom` banks with none in logic take 36 LUT cells, and the largest point's five `sram` banks 97.
The `sram` banks map exactly as planned, and their LUT cells are the bank decode and read multiplexer.
LiteX's memory emitter carries no `ROM_STYLE`, so the build keeps Vivado's default.
Forcing the logic bank into block RAM would recover only that bank's share of the 169, which this mapping does not separate.
M8a-2's route weighs that share against at most 1.0 tile.

The firmware of `ce10328c`, on dev `ac2c5e77`, planned 35.0 / 38.0 / 48.5 / 54.5 and mapped 34.0 / 37.5 / 47.0 / 53.0 tiles at the same points.
Dev `c6bd08c6` added 1,792 B of `.text` and 264 B of `.bss` at the largest point, and its `rom` gained a fifth bank.

The tsn-c-stack pin move from `70936b77` to `715589c` (#665) brings tsn-c-stack PRs 29, 28, 33 and 34 and the ACMP adapter's kept command and its redelivery.
Planned by `ctrl_memory.plan` from both images at both pins, on dev-soft-core `1d6bf555` and with the move, each pin's image built by the pinned RV32 SDK (`scripts/ci_rv32_sdk.py`) and linked with one runtime:

| Point | Fixture `rom` / `sram` need, B | Fixture RAMB36 | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B |
|---|---:|---:|---:|---:|---:|
| 1x1, one interface (shipping) | 104,984 (+528) / 46,416 (+144) | 37.5 | 110,048 (+488) / 47,328 (+160) | 39.0 | 18,584 (+152) |
| 1x1, two interfaces | 106,552 (+512) / 57,808 (+160) | 41.0 (was 40.5) | 111,640 (+440) / 58,736 (+144) | 42.0 | 20,080 (+152) |
| 8x8, one interface | 118,696 (+520) / 86,992 (+144) | 50.5 | 123,800 (+496) / 87,904 (+144) | 52.0 | 19,240 (+152) |
| 8x8, two interfaces (largest) | 120,352 (+520) / 113,152 (+144) | 57.5, ledgered | 125,504 (+456) / 114,096 (+160) | 59.0, ledgered | 21,392 (+152) |

One plan moves: the fixture's 1x1 with two interfaces needs 56 B of `rom` past its three banks (106,496 B), so it takes a fourth of 2,048 B and plans 41.0, accepted (#665 issuecomment-6807277620; the owner's firmware block-RAM limit, 224 KB, covers it).
Every other bank of both images is the one it was at `70936b77`; the platform image keeps 42.0 at that point.
The `rom` growth past the kept command is its redelivery, the ACMP adapter's poll taking the records waiting behind it (`acmp_mbx.h`, THE KEPT COMMAND).
The `sram` growth is the adapter's kept record (`MBX_CH_ACMP_MAX_FRAME_BYTES` with its length and interface), the adapter's pointer to the loop it attached to (the redelivery takes records in that loop's buffer), and the core's walk marks and owed-bound state.
`__lshrdi3` leaves every image (tsn-c-stack#27).
The platform's override is re-measured at `ctrl_plat`'s new size ([section 3](#3-named-refusals)); at the old size `ctrl_plat_image.py` refuses the image by name.
The tightest point is the fixture's 8x8 with one interface, 88 B of `rom` before its next granule.

On dev-soft-core `0fb66211`, which carries #874 (lane S7's lwSRP transmit path), #880 (the saved-state format for shapes up to 32x32, with the split's KLJ3 stage, #823), #889 (the split image's identity gate) and #888 (the split CPU's region decode), the pin move's branch merged it (its round 4 head, `8bc1dfc0`) and planned both images again at all four points, at `0fb66211` and with that merge, without this branch's record commits:
Each image was built by the pinned RV32 SDK and linked with one runtime; the platform's against the `csr.csv` and flash map of the merge's own split export (`gen_flash_port.py`):

| Point | Fixture `rom` / `sram` need, B | Fixture RAMB36 | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B |
|---|---:|---:|---:|---:|---:|
| 1x1, one interface (shipping) | 105,696 (+528) / 46,784 (+160) | 37.5 | 110,760 (+488) / 47,680 (+144) | 39.5 (was 39.0) | 18,584 (+152) |
| 1x1, two interfaces | 107,264 (+512) / 58,160 (+144) | 41.0 | 112,352 (+440) / 59,104 (+160) | 42.0 | 20,080 (+152) |
| 8x8, one interface | 119,400 (+520) / 87,568 (+144) | 51.0 | 124,504 (+488) / 88,480 (+144) | 52.5 | 19,240 (+152) |
| 8x8, two interfaces (largest) | 121,064 (+520) / 113,728 (+144) | 58.0 (was 57.5), ledgered | 126,208 (+448) / 114,672 (+160) | 59.0, ledgered | 21,392 (+152) |

Two plans move against `0fb66211`.
The fixture's 8x8 with two interfaces had 288 B of `rom` left at 57.5; it needs 232 B past its five banks (120,832 B) and plans 58.0, its `rom` in four banks of 122,880 B.
The platform's 1x1 with one interface had 320 B left at 39.0; it needs 168 B past its four banks (110,592 B), takes a fifth of 2,048 B and plans 39.5.
On that branch both images carry the KLJ3 stage, `nvm_stage` of 3,454 / 13,594 B, and its own `ctrl_plat`, 21,392 B at the largest point.
The smallest margins at that merge are 288 B of `rom`, at the platform's 1x1 with two interfaces, and 16 B of `sram`, at the platform's 8x8 with two interfaces, whose next granule would plan 59.5 against the 59.0 its override held there.

**At this branch's head, the merge of the pin move's round 4 head `8bc1dfc0` into this branch** (round 30), planned the same way from both images built alike at the four points, the platform's by [`plat_ledger.py`](../../tb/verilator/ctrl_split_boot/plat_ledger.py) against each shape's own split export, one runtime for both:

| Point | Fixture `rom` / `sram` need, B | Fixture RAMB36 | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B |
|---|---:|---:|---:|---:|---:|
| 1x1, one interface (shipping) | 108,600 / 45,920 | 38.5 | 113,672 / 46,880 | 39.5 | 17,472 |
| 1x1, two interfaces | 110,304 / 57,312 | 41.0 | 115,400 / 58,336 | 43.0 | 19,008 |
| 8x8, one interface | 122,136 / 87,008 | 51.5 | 127,256 / 87,984 | 53.0 | 18,112 |
| 8x8, two interfaces (largest) | 123,808 / 113,168 | 58.5, its ledger's cap | 128,960 / 114,160 | 59.5, within its 60.0 | 20,288 |

Both images carry the KLJ3 stage, so both overrides are keyed on `nvm_stage` of 13,594 B, and `ctrl_plat` is this branch's struct, unchanged by the merge at every point (`ctrl_memory_ledger.py`).
The KLJ3 hot path's `nvm_any` is a count the compiler inlines, so it leaves the split link script's hot list, in both its copies (`ctrl_split_hot.txt`, `ctrl_split.ld`): a hot-list name with no section refuses the link.
**The size fixture's 8x8 image with two interfaces plans 58.5 RAMB36, the cap of the owner's decision, and its entry ledgers 58.5** (the [ruling of 2026-11-12](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6831583372) on round 30's STOP): its `rom` needs 123,808 B in 124,928, as at round 29's head (123,112 B in the same banks), and its `sram` 113,168 B, 528 B past the 112,640 B of the 55 granules round 29's 112,576 B filled, so `sram` takes a 56th granule. The KLJ3 stage and the store's open bits add the `sram` (#823's own table: +576 B at that point); neither side plans past 58.0 alone, the pin move's branch because its `rom` (121,064 B) takes one granule fewer. The half tile is ROM debt owed to S14 on top of the 58.0 allowance: 528 B of `sram` past 55 granules, which a firmware cut (928 B of `rom` or 528 B of `sram`) would recover, a design change outside a sync round. The cap is now fully used: any further growth at that point, a granule of either region, is a STOP. Every other point of both images is within its ledger, the platform's largest within its 60.0 and every other point within 56; S14, the first lane after the flip, owes both 8x8 points with two interfaces.

**At this branch's `9e30c2c3`, #895 on #810's head `084cf7a8`**, planned the same way (`plat_ledger.py` builds each shape's split export and runtime; the fixture and the CPU budget harness's two 8x8/2if variant arms are linked on them by `ctrl_srp_image.py`):

| Point | Fixture `rom` / `sram` need, B | Fixture RAMB36 | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B |
|---|---:|---:|---:|---:|---:|
| 1x1, one interface (shipping) | 109,984 / 45,952 | 38.5 | 115,056 / 46,944 | 40.0 | 17,536 |
| 1x1, two interfaces | 111,920 / 57,360 | 42.0 | 117,024 / 58,400 | 43.5 | 19,072 |
| 8x8, one interface | 122,688 / 87,056 | 51.5 | 127,800 / 88,048 | 53.0 | 18,176 |
| 8x8, two interfaces (largest) | 124,568 / 113,216 | 58.5, its ledger's cap | 129,728 / 114,224 | 60.0, within its 60.0 | 20,352 |

Three changes move these images against `084cf7a8`'s, each image linked at each commit from the same inputs.
SRP's Talker declarations (#895) add 944 to 1,064 B of `rom` and 16 to 64 B of `sram` an image, and 64 B to `ctrl_plat` at every point.
Each source's stream_id published to `SRC_SID` (#905, `maap_mbx.c`) adds 640 to 792 B of `rom` and up to 16 B of `sram`; its 8 B fit `ctrl_plat`'s padding.
#894's names patch, carried here unchanged by the [ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6844175391) as [applied to #895](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6857334948), holds the writable names as their runs and takes 224 to 240 B of `rom` from the 1x1 images and 1,048 to 1,056 B from the 8x8 ones.
In all, 544 to 1,624 B of `rom` an image.
The size fixture's 8x8 image with two interfaces held 124,568 B of `rom` in 124,928 there, 360 B to spare, within the 58.5 its entry then ledgered; the harness's `answering-every-port` arm, that image with its test port, held 124,876 B (52 B to spare) and 113,280 B of `sram`, and its `valid-destinations` arm 124,728 B (200 B to spare), each 58.5.
Without the names patch both arms planned 59.0, past the cap, at #895's merge of `084cf7a8` already (125,140 and 124,992 B), and with #905 the fixture did too (125,576 B).
No entry or cap moved: every other point of both images was within 56, and the platform's largest planned 60.0 with 1,344 B of `rom` to spare in 131,072.

**At round 6's head `bf0844f1`, #895 on #894's round 11 `9606b3a9`**, planned the same way ([#895's ruling of 2026-11-14](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6876349305), item 4):

| Point | Fixture `rom` / `sram` need, B | Fixture RAMB36 | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B |
|---|---:|---:|---:|---:|---:|
| 1x1, one interface (shipping) | 112,152 / 55,184 | 41.0 | 117,216 / 56,224 | 43.0 | 17,536 |
| 1x1, two interfaces | 113,696 / 57,360 | 42.5 | 118,784 / 58,400 | 43.5 | 19,072 |
| 8x8, one interface | 124,816 / 96,288 | 54.5 | 129,928 / 97,264 | 56.0, accepted | 18,176 |
| 8x8, two interfaces (largest) | 126,320 / 113,232 | 59.0, its ledger's | 131,464 / 114,224 | 60.5, its ledger's cap | 20,352 |

Measured in round 4 against #894's head `5b264bf2`, each image linked from the same inputs, SRP's Talker declarations add 504 to 1,608 B of `rom` an image, the most at the 1x1 two-interface points, and 0 to 64 B of `sram`, 64 B at both two-interface points; the pace and THE TRANSMIT restatements leave every image's linked ROM and SRAM sizes unchanged. Against this branch's round-5 head `62298ab5`, #894's one-row edit's cut (round 11, [section 13](#the-one-row-edit)) adds 224 B of `rom` to each 1x1 image and 208 B to each 8x8 one, no `sram`, and moves no image to another granule.
The platform's 8x8 image with two interfaces held 131,464 B of `rom` there, 392 B past the 131,072 that 60.0 holds, so its entry is 60.5, the cap of the owner's decision: 1,656 B of `rom` left then, a debt of 4.5 RAMB36 owed to S14, and the cap fully used, so any further growth at that point past its granule is a stop.
The size fixture's 8x8 image with two interfaces held 126,320 B in 126,976 there (656 B to spare), the harness's `answering-every-port` arm 126,628 B (348 B) and its `valid-destinations` arm 126,488 B (488 B), each within the 59.0 #894's entry carries; 58.5 is out of reach, #894's own fixture being 59.0. Every other point of both images was within 56, the platform's 8x8 one-interface image at 56.0 with 1,144 B of `rom` to spare.

**At #895's head, #901's review head `16ba667d`, merged into `dev-soft-core` as `70f4056f`** (its images identical by sha256 to its round 9's `449d29d2`, [section 13](#the-transmits-figure-at-two-interfaces-895)), planned the same way (`ledger.sh` on a clean clone; `plat_ledger.py` passes at every point):

| Point | Fixture `rom` / `sram` need, B | Fixture RAMB36 | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B |
|---|---:|---:|---:|---:|---:|
| 1x1, one interface (shipping) | 112,424 / 55,200 | 41.0 | 117,488 / 56,224 | 43.0 | 17,536 |
| 1x1, two interfaces | 113,984 / 57,376 | 42.5 | 119,072 / 58,400 | 44.0 | 19,072 |
| 8x8, one interface | 125,088 / 96,304 | 55.0 | 130,200 / 97,328 | 56.0, accepted | 18,240 |
| 8x8, two interfaces (largest) | 126,608 / 113,248 | 59.0, its ledger's | 131,752 / 114,224 | 60.5, its ledger's cap | 20,352 |

The platform's 8x8 image with two interfaces holds 131,752 B of `rom` in 133,120, 1,368 B left at 60.5 RAMB36, its debt of 4.5 RAMB36 owed to S14. The size fixture's 8x8 image with two interfaces holds 126,608 B in 126,976 (368 B to spare), the harness's `answering-every-port` arm 126,916 B (60 B) and its `valid-destinations` arm 126,776 B (200 B), each 59.0. The platform's 8x8 one-interface image holds 130,200 B in 131,072 at 56.0 (872 B), its `ctrl_plat` 18,240 B since the gate's kept gate and base (#895's one cut). Every other point of both images is within 56.

**At the merge of #894's tiers at its round-13 head, `894-tiers` `234bc149`, with GET_AS_PATH read through the face's GSI window** (#897: the platform's stub and the fixture's removed), planned the same way, the platform's by `plat_ledger.py`, one runtime for both, the change against the same plan at `234bc149`:

| Point | Fixture `rom` / `sram` need, B | Fixture RAMB36 | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B |
|---|---:|---:|---:|---:|---:|
| 1x1, one interface (shipping) | 111,344 (+320) / 55,152 | 41.0 | 116,392 (+304) / 56,224 | 42.5 | 17,536 |
| 1x1, two interfaces | 112,632 (+320) / 57,312 | 41.5 | 117,704 (+312) / 58,336 | 43.5 | 19,008 |
| 8x8, one interface | 124,848 (+320) / 96,240 | 54.0 | 129,944 (+304) / 97,264 | 56.0, the budget | 18,176 |
| 8x8, two interfaces (largest) | 126,112 (+320) / 113,168 | 59.0, its entry | 131,240 (+312) / 114,160 | 60.5, its entry, the owner's cap | 20,288 |

The read adds no `sram` and moves no writable object: every symbol of `.data`, `.bss` and the stack has the address and size it has at `234bc149`, in both images at the four points. `ctrl_plat` is unchanged at every point. The platform's 8x8 image with two interfaces needs 168 B of `rom` past the 131,072 B that 60.0 holds, so it plans 60.5, and its entry is 60.5, the owner's cap, by [#895's ruling of 2026-11-14](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6876349305), item 4, which [#897's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/897#issuecomment-6890824581), item 1, takes as it stands for this image: 1,880 B of `rom` left in 133,120, a debt of 4.5 RAMB36 owed to S14, the cap fully used, of whose half tile GET_AS_PATH's read uses 312 B. Once #901's review head is composed with this branch, the platform's image at that point is graded against those 133,120 B, the order of the merges #902, #901, #898 (the same ruling, items 3 and 5). The fixture's 8x8 image with two interfaces holds 126,112 B in 126,976, 864 B before its next granule, within the 59.0 its entry ledgers. The fixture's 1x1 image with two interfaces holds 112,632 B in 112,640, 8 B before its next granule, and the platform's 8x8 image with one interface 129,944 B of the 131,072 B its 56.0 holds, 1,128 B before the budget's next granule. Every other point of both images is within 56.

**At the merge of `dev-soft-core` `70f4056f` (#901) with GET_AS_PATH read through the face (#897)**, planned the same way, the platform's by `plat_ledger.py`, which passes at every point, the change against #901's head:

| Point | Fixture `rom` / `sram` need, B | Fixture RAMB36 | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B |
|---|---:|---:|---:|---:|---:|
| 1x1, one interface (shipping) | 112,744 (+320) / 55,200 | 41.5 | 117,800 (+312) / 56,224 | 43.0 | 17,536 |
| 1x1, two interfaces | 114,304 (+320) / 57,376 | 42.5 | 119,384 (+312) / 58,400 | 44.0 | 19,072 |
| 8x8, one interface | 125,408 (+320) / 96,304 | 55.0 | 130,504 (+304) / 97,328 | 56.0, the budget | 18,240 |
| 8x8, two interfaces (largest) | 126,928 (+320) / 113,248 | 59.0, within its 59.5 entry | 132,064 (+312) / 114,224 | 60.5, its entry, the owner's cap | 20,352 |

The read adds the same 304 to 320 B of `rom` it adds on #894's tiers alone, and no `sram` and no `ctrl_plat` at any point. It moves no writable object: every symbol of `.data`, `.bss` and the stack has the address and size it has at `70f4056f`, in both images at the four points ([#909](https://github.com/kebag-logic/milan-fpga/issues/909)). The platform's 8x8 image with two interfaces holds 132,064 B of `rom` in 133,120, 992 B past the 131,072 that 60.0 holds and 1,056 B left at 60.5 RAMB36, its entry, the owner's cap, with a debt of 4.5 RAMB36 owed to S14: within the 133,120 B [#897's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/897#issuecomment-6890824581), item 3, grades the composed image of #901 and #898 against. The size fixture's 8x8 image with two interfaces holds 126,928 B in 126,976, 48 B before its next granule, and the CPU budget harness's arms on it, the fixture with their test ports, plan 59.5: the answering-ports arm 127,416 B, the `answering-every-port` arm 127,252 and the `valid-destinations` arm 127,096, in 129,024, so the entry is 59.5, raised to the next half tile as named debt owed to S14 by [the owner's decision of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6892332745); its 1x1 image with one interface takes another 2 KiB granule, 41.5. Every other point of both images is within 56; the platform's 8x8 image with one interface holds 130,504 B of the 131,072 its 56.0 holds, 568 B before the budget's next granule.

**At #923's head**, the map edits' commit through the `EDIT` window, the images at `16ba667d` and at the head, each linked from one runtime and one flash map per shape (the CPU budget harness's 1x1 and 8x8 builds):

| Point | Fixture `rom` / `sram` need, B | Fixture RAMB36 | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B |
|---|---:|---:|---:|---:|---:|
| 1x1, one interface (shipping) | 114,600 / 55,200 | 41.5 (41.0) | 119,648 / 56,224 | 43.5 (43.0) | 17,536 |
| 1x1, two interfaces | 116,160 / 57,376 | 43.0 (42.5) | 121,232 / 58,400 | 44.5 (44.0) | 19,072 |
| 8x8, one interface (shipping) | 127,264 / 96,304 | 55.5 (55.0) | 132,352 / 97,328 | 56.5 (56.0), its entry's | 18,240 |
| 8x8, two interfaces (largest) | 128,784 / 113,248 | 59.5 (59.0), its entry's | 133,912 / 114,288 | 61.0 (60.5), its entry's | 20,416 |

The parenthesis is `16ba667d`'s. The commit adds 2,168 B of `rom` to every platform image and 2,176 to 2,232 B to every fixture image, `sram` only at the platform's two-interface point (64 B, `ctrl_plat`'s next line), all of it the change's own code. In text compiled for the split image (`rv32im -Os`) it is `aecp_maps.c` +1,720 B (the command's commit 144 B, the restored maps' commit 1,124 B), `aecp_face.c` +1,012 B (the `EDIT` window's transaction), `ctrl_app_aecp.c` +68, `aecp_mbx.c` +60, `mbx.c` +44 and `aecp_commands.c` +12. The platform's 8x8 one-interface image had 888 B of `rom` left at 56.0, so it takes its next granule. No compaction is taken (#923's ruling).

**In the composed flip train** (#665: the frozen PRs merged in order on `dev-soft-core` `cb96336d`, under #665's [ruling of 2026-11-17](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6950343235)), planned the same way. Its platform images are linked by `plat_ledger.py` and its size fixture's by the CPU budget harness's 8x8/2if build in every arm. The train's sixth step is before #923's commit, its seventh adds it and its eighth #925's StreamIDs held with their latest Talker kind:

| Point | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B | Against its limit |
|---|---:|---:|---:|---|
| 1x1, one interface (shipping) | 124,344 (123,576; 121,408) / 56,672 (56,544) | 44.5 (44.5; 44.0) | 17,984 (17,856) | within 56 |
| 1x1, two interfaces | 125,944 (125,184; 123,016) / 59,040 (58,720) | 45.5 (45.5; 45.0) | 19,712 (19,392) | within 56 |
| 8x8, one interface (shipping) | 136,984 (136,304; 134,136) / 98,096 (97,648) | 57.5 (57.5; 57.0) | 18,944 (18,496) | at its entry's 57.5, S14's debt, 232 B of `rom` left |
| 8x8, two interfaces (largest) | 138,560 (137,888; 135,720) / 115,440 (114,608) | 62.5 (62.0; 61.5) | 21,504 (20,672) | at its entry's 62.5, S14's debt, its `sram` a 57th granule, 704 B of `rom` left |

The parentheses are the seventh step's and the sixth's; the sixth's `sram` and `ctrl_plat` are the seventh's. #923's commit adds 2,168 B of `rom` at every point, as at #923's head, and no `ctrl_plat` byte: its edit port takes 4 B in two members whose padding holds them. The train's earlier steps took `ctrl_plat` 320 B past #923's base at 8x8 with two interfaces and each image half a tile past the entries they stated, so each entry is its measured tiles by the owner's rule of 2026-11-15. The size fixture's 8x8 image with two interfaces needs 129,920 to 130,424 B of `rom` over the harness's six arms at the seventh step (113,440 to 113,504 B of `sram`), 60.0 RAMB36, past the 129,024 B that 59.5 holds, and 130,472 to 130,968 B at the eighth (114,288 to 114,352 B of `sram`), still 60.0. #925's changes take `ctrl_plat` 128 to 832 B more at the four points, and at 8x8 with two interfaces its `sram` past 56 granules, as at #925's head.

**At #936's head**, each image linked from the same inputs as at its base `70f4056f`, the fixture and its two harness arms by the CPU budget harness's `build.firmware()` on each shape's split export's flash map, the platform's by `plat_ledger.py` (which passes at every point):

| Point | Fixture `rom` / `sram` need, B | Fixture RAMB36 | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B |
|---|---:|---:|---:|---:|---:|
| 1x1, one interface (shipping) | 112,624 / 55,216 | 41.0 | 117,688 / 56,224 | 43.0 | 17,536 |
| 1x1, two interfaces | 114,216 / 57,408 | 42.5 | 119,304 / 58,464 | 44.0 | 19,136 |
| 8x8, one interface | 125,280 / 96,320 | 55.0 | 130,392 / 97,328 | 56.0, accepted | 18,240 |
| 8x8, two interfaces (largest) | 126,832 / 113,280 | 59.0, within its 59.5 | 131,976 / 114,288 | 60.5, its ledger's | 20,416 |

SRP's record of the STREAM_OUTPUT notices and its report as owed output add 192 to 232 B of `rom` an image, the most at the 1x1 two-interface points, and 0 to 64 B of `sram`: 16 or 32 B in the fixture's images, none in the platform's one-interface images and 64 B in its two-interface images, its `ctrl_plat`.
The harness's `answering-every-port` arm at 8x8 with two interfaces needs 127,140 B in 129,024, 59.5, its `valid-destinations` arm 126,992 B and its `talker-notices` arm 127,048 B, each in 129,024, 59.5: each past the 59.0 entry, which the owner's decision of 2026-11-15 raises to 59.5 as debt owed to S14 ([section 3](#3-named-refusals)). The `talker-notices` arm runs at one interface, where it needs 112,808 B at 1x1 (41.5) and 125,464 B at 8x8 (55.0). The fixture needs 126,832 B (144 B to spare at 59.0).
The platform's 8x8 image with two interfaces holds 131,976 B of `rom` in 133,120, 1,144 B left at its 60.5. Its 8x8 one-interface image holds 130,392 B in 131,072 at 56.0 (680 B), and its 1x1 one-interface image 117,688 B at 43.0. Both product images keep their banks: 64, 32, 16 and 4 KiB at 1x1/1if and one 128 KiB bank at 8x8/1if.

**At the composed train's tenth step on #936's final head** (#944's frozen head `d1aa4c44` merged on the ninth, with the largest legal record's cut and the hot list relearned on it, #665's [ruling of 2026-11-18](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6967930396)), planned the same way:

| Point | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B | Against its limit |
|---|---:|---:|---:|---|
| 1x1, one interface (shipping) | 124,832 / 56,736 | 44.5 | 18,048 | within 56 |
| 1x1, two interfaces | 126,432 / 59,040 | 45.5 | 19,712 | within 56 |
| 8x8, one interface (shipping) | 137,472 / 98,096 | 58.0 | 18,944 | at its entry's 58.0, S14's debt, 1,792 B of `rom` left |
| 8x8, two interfaces (largest) | 139,048 / 115,504 | 62.5 | 21,568 | at its entry's 62.5, S14's debt, 216 B of `rom` left |

#936 adds 64 B of `ctrl_plat` at 1x1 with one interface and at 8x8 with two. The 8x8 one-interface image needs 256 B past the 137,216 B that 57.5 holds, so its entry is 58.0 as debt owed to S14 by the owner's rule of 2026-11-15. The size fixture's 8x8 image with two interfaces needs 130,952 to 131,448 B of `rom` over the harness's six arms (114,320 to 114,384 B of `sram`), within its 60.5.

**At the composed train's twelfth step** (#947's head `66c6edf3` merged on the eleventh: each AAF Stream Input's current format written into its receive-monitor context, #946), planned the same way:

| Point | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B | Against its limit |
|---|---:|---:|---:|---|
| 1x1, one interface (shipping) | 125,792 / 56,736 | 45.0 | 18,048 | within 56 |
| 1x1, two interfaces | 127,400 / 59,040 | 46.0 | 19,712 | within 56 |
| 8x8, one interface (shipping) | 138,432 / 98,160 | 58.0 | 18,944 | at its entry's 58.0, S14's debt, 832 B of `rom` left |
| 8x8, two interfaces (largest) | 140,008 / 115,504 | 63.0 | 21,568 | at its entry's 63.0, S14's debt, 1,304 B of `rom` left |

The writes add 960 to 968 B of `rom` an image and 64 B of `sram` at 8x8 with one interface, with every `ctrl_plat` unchanged. The 8x8 two-interface image needs 744 B past the 139,264 B of `rom` that 62.5 holds beside its `sram`, so its entry is 63.0 as debt owed to S14 by the owner's rule of 2026-11-15. The size fixture's images do not change: 130,952 to 131,448 B of `rom` over the six arms, within its 60.5.

**With a waiting SET_STREAM_FORMAT's running check made again and the source port's Listener Asking Failed** (#950, #954, on the flip train's head `15168e14`), planned the same way (`plat_ledger.py`):

| Point | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B | Against its limit |
|---|---:|---:|---:|---|
| 1x1, one interface (shipping) | 126,536 / 56,736 | 45.0 | 18,048 | within 56 |
| 1x1, two interfaces | 128,136 / 59,040 | 46.0 | 19,712 | within 56 |
| 8x8, one interface (shipping) | 139,304 / 98,160 | 58.5 | 18,944 | at its entry's 58.5, S14's debt, 2,008 B of `rom` left |
| 8x8, two interfaces (largest) | 140,880 / 115,504 | 63.0 | 21,568 | at its entry's 63.0, S14's debt, 432 B of `rom` left |

The two changes add 96 to 104 B of `rom` an image (126,432, 128,032, 139,208 and 140,784 B on the train's head), with every `ctrl_plat` and `sram` unchanged. The 8x8 one-interface image needs 40 B past the 139,264 B of `rom` that 58.0 holds, so its entry is 58.5 as debt owed to S14 by the owner's rule of 2026-11-15.

**With those and a withdrawn Talker's hold-off inside its two periods and a Listener registration's notice** (#956, #957 stacked on #950, #954, merged with `dev-soft-core` `854bd723`), planned the same way (`plat_ledger.py`):

| Point | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B | Against its limit |
|---|---:|---:|---:|---|
| 1x1, one interface (shipping) | 126,456 / 56,736 | 45.0 | 18,048 | within 56 |
| 1x1, two interfaces | 128,216 / 59,040 | 46.0 | 19,712 | within 56 |
| 8x8, one interface (shipping) | 139,240 / 98,160 | 58.0 | 18,944 | within its entry's 58.5, 2,072 B of `rom` left; 24 B under the 139,264 B that 58.0 holds |
| 8x8, two interfaces (largest) | 140,960 / 115,504 | 63.0 | 21,568 | at its entry's 63.0, S14's debt, 352 B of `rom` left |

Each image is the sum of the two changes' own, within 8 B by alignment: #956's and #957's alone are 126,360, 128,112, 139,136 and 140,864 B, and #950's and #954's add 96 to 104 B to each. Every `ctrl_plat` and `sram` is unchanged. Together the 8x8 one-interface image needs 58.0 again; its entry stays 58.5, the raise #950's image needed alone; whether to restore 58.0 is the owner's to decide, not this merge's.

**With the kept Talkers (#969)**, on the flip PR's head `dd163e41`, the Talkers SRP keeps for StreamIDs no binding holds (`srp_mbx.c` `keep_talker`, `count_kept`) add 928 to 952 B of `rom` to every platform image: in cold code, and 16 B in `reset_interface`, which zeroes the kept count with the participants a reset destroys. Of the hot list's 261 functions in the 1x1 and 8x8 one-interface platform images, 152 change in offset or size: `reset_interface` grows 16 B at its own offset, the 151 functions the hot list places after it each start 16 B later at their own size, and the 109 before it do not move; and to `ctrl_plat` 64 B at 1x1 with two interfaces, 128 B at 8x8 with one and 256 B at 8x8 with two, and none at 1x1 with one, where they take its padding: the kept list and its count, and the StreamIDs held, half the kept bound more. They take no SRP pool block of their own: the pool's fixed 16 blocks an interface fund them (`srp_mbx.h`, `SRP_KEPT_TALKERS`). Planned by `plat_ledger.py` against the base's:

| Point | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B | Against its limit |
|---|---:|---:|---:|---|
| 1x1, one interface (shipping) | 127,376 (126,432) / 56,736 | 45.5 (45.0) | 18,048 | within 56 |
| 1x1, two interfaces | 128,984 (128,032) / 59,104 (59,040) | 46.0 | 19,776 (19,712) | within 56 |
| 8x8, one interface (shipping) | 140,136 (139,208) / 98,288 (98,160) | 58.5 (58.0) | 19,072 (18,944) | at its entry's 58.5, S14's debt, 1,176 B of `rom` left |
| 8x8, two interfaces (largest) | 141,720 (140,784) / 115,760 (115,504) | 63.5 (63.0) | 21,824 (21,568) | at its entry's 63.5, S14's debt, 1,640 B of `rom` left |

The base left 544 B of `rom` before the next granule at 1x1 with one interface and 56 B at 8x8 with one, so the shipping images each take half a tile more. The size fixture's 8x8 image with one interface, which the split SoC's export plans as the stand-in within 56, holds 130,960 B of `rom` (130,032 at the base) in 131,072 and 97,072 B of `sram` (96,928) in 98,304: 56.0, as before.

**On the post-flip composition train (#956, #957, #950, #954, #948, #584, #969, #973, #972)**, PRs #958, #961, #959, #975, #971, #978 and #974 merged on `dev-soft-core` `854bd723` (code head `d6c398c8`), planned the same way (`plat_ledger.py`):

| Point | Platform `rom` / `sram` need, B | Platform RAMB36 | Platform `ctrl_plat`, B | Against its limit |
|---|---:|---:|---:|---|
| 1x1, one interface (shipping) | 127,512 / 56,736 | 45.5 | 18,048 | within 56 |
| 1x1, two interfaces | 129,296 / 59,168 | 46.5 | 19,840 | within 56 |
| 8x8, one interface (shipping) | 141,616 / 100,096 | 59.5 | 19,136 | at its entry's 59.5, S14's debt of 3.5 RAMB36 |
| 8x8, two interfaces (largest) | 143,368 / 117,632 | 64.5 | 21,888 | at its entry's 64.5, S14's debt of 8.5 RAMB36 |

These are the composed images' own figures, measured, not the PRs' figures added: `ctrl_plat` is 64 B larger at 1x1 with two interfaces and at both 8x8 points than with #969's kept Talkers alone. Each 8x8 image plans half a tile past the entry #584 gave it (59.0 and 64.0), so each entry is raised to its measured tiles by the owner's rule of 2026-11-15. The size fixture's images were linked at both 8x8 points for every labelled arm of the CPU budget harness, every arm of the split saved-state harness and every planted mutation: with one interface the `declaring-outputs` arm plans 57.5 (133,128 B of `rom`, 98,848 B of `sram`), past the 57.0 #584 ledgered, and every other image 57.0; with two interfaces every image plans 61.5, its entry.

**With the seeded ADP draw (#970)**, measured the same way (`plat_ledger.py`) against this change's own base `c34e7d8b` (127,568 / 129,352 / 141,680 / 143,432 B of `rom`), the same points take 127,832 B (1x1, one interface, 264 B more), 129,624 B (1x1, two, 272 B), 141,944 B (8x8, one, 264 B) and 143,688 B (8x8, two, 256 B), with `sram`, the tiles and `ctrl_plat` unchanged. The stack pin to `a795471c`, which #1013 also moves, adds nothing at any of the four points.

Before: the base image's BIOS ROM took 16 RAMB36 and its SRAM 2, measured at `e8454e27`.
One LiteX SRAM of the whole need of that revision's largest image, 221,728 B, took 64 RAMB36.
The ledger rows are in the [plan](MARK_II_AREA_PLAN.md#firmware-and-block-ram-ledger): 114 tiles after the split's release.

## 6. Reproduce

Link the image with the fixture, then plan it:

```sh
python3 sw/firmware/ctrl/test/ctrl_srp_image.py --config configs/endstation_ax7101_8x8.yaml \
  --interfaces 2 --with-aecp --layout split --ledgered-point 8x8-two-interfaces --output "$OUT" \
  --libc "$RUNTIME/libc.a" --compiler-runtime "$RUNTIME/libcompiler_rt.a"
python3 sw/litex/ctrl_memory.py plan "$OUT/ctrl_app.elf" --stage-bytes 14250 \
  --ledgered-point 8x8-two-interfaces
```

This is the ledgered point, so both commands name its override.
Without `--ledgered-point`, both refuse it, past the 56-RAMB36 budget.
The image plans 62.5 RAMB36, its entry's 62.5 ([section 3](#3-named-refusals)); half a tile past the entry is refused under its override too.
The fixture's one-interface 8x8 image takes its own, `8x8-one-interface`; its 1x1 images take none, and refuse one.

Link the target platform's image at the same point, against the `csr.csv` of a split export of that shape (`$SOC`) and the [flash map](../../sw/firmware/ctrl/plat/README.md#generated-inputs) `gen_flash_port.py` writes from that export (`$FLASH_MAP`):

```sh
python3 sw/firmware/ctrl/test/ctrl_plat_image.py --config configs/endstation_ax7101_8x8.yaml \
  --interfaces 2 --ledgered-point platform-8x8-two-interfaces --csr-csv "$SOC/csr.csv" --flash-map "$FLASH_MAP" \
  --output "$OUT" --libc "$RUNTIME/libc.a" --compiler-runtime "$RUNTIME/libcompiler_rt.a"
```

It names the platform's own override, under which it plans 65.5 RAMB36 of the 66.0 ledgered; half a tile past the entry is refused under its override too.
Without `--ledgered-point`, the script takes the entry whose symbols the image carries, which is the same one; with the fixture's override it is refused.
Its report (`$OUT/size.json`) holds the plan and the five largest `.bss` objects, with `ctrl_plat` counted by member.

Link all six images against the ledger, the platform's at its four points and the size fixture's at both 8x8 ones, each against its shape's own split SoC export and flash map, then grade the ten planted ledgers on them:

```sh
python3 tb/verilator/ctrl_split_boot/plat_ledger.py --build-dir "$OUT" --self-test
```

It prints a `POINT` and a `ROOM` line for each point, a `CONTROL` line for each planted ledger and `plat_ledger: PASS` when every point passes; `--controls` grades the planted ledgers alone on a finished run, and `--regrade` grades its images again.

`ctrl_image_runtime.py` builds the runtime archives; see the [control firmware](../../sw/firmware/ctrl/README.md#linked-size).

Map the regions out of context with the LiteX interpreter and Vivado:

```sh
python3 syn/ooc/ctrl_memory_ooc.py "$MAP" s8i2="$OUT/ctrl_app.elf" --ledgered s8i2=platform-8x8-two-interfaces
cd "$MAP"
vivado -mode batch -nojournal -source ctrl_memory_ooc.tcl
```

The mapper refuses an image past 56 RAMB36, as the SoC build does.
`--ledgered TAG=POINT` plans the image named by its tag at that ledgered point's tiles, so the ledger can map the target platform's largest point (#665 S9).
It is refused on any other image, and on a tag that names no image.

Build a split SoC by adding `--ctrl-mailbox --ctrl-firmware "$OUT/ctrl_app.elf"` to a shipping export.

The test runs in the LiteX aggregate:

```sh
python3 sw/litex/test_ctrl_memory.py
```

## 7. The CPU's instruction cache

The split placement's CPU fetches through an L1 instruction cache ([#665 S2c](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6421463860), owner decision of 2026-10-26).
`milan_soc.ctrl_cpu_args` hands the pinned VexiiRiscv generator its own fetch L1 options, under `--ctrl-mailbox` only.
The all-fabric CPU's arguments are unchanged, so its netlist and every shipped config's export are too.
The [split service budget](../../tb/verilator/ctrl_service_budget/README.md#the-instruction-cache) measures it.

| Parameter | Value | Reason |
|---|---|---|
| Size | 4 KiB: 64 sets | The knee of the measured sweep: 8 KiB costs one more tile for about 2 % on the longest pass of the backlog windows that released their load; the composed maximum, a lower bound at every size, does not rank the sizes |
| Ways | 1, direct-mapped | Two ways cost half a tile more at the same size |
| Line | 64 bytes | The generator's fixed `FetchL1Plugin` line at the pinned revision; a refill is sixteen 32-bit beats on the CPU's peripheral bus |
| Refills | one at a time, no prefetch | The generator's defaults; the next-line prefetcher needs a second refill slot |
| Data cache | none when this cache was chosen; [section 9](#9-the-cpus-data-cache) adds one | With the DMA port, an LSU L1 makes the generator build its coherent interconnect and hub instead of [patch 0005](../../sw/litex/patches/0005-vexiiriscv-cacheless-litex.patch)'s non-coherent fabric. The data side's measured cost was mostly byte-loop stores to `sram`, which the firmware removed first. |

Every executable region is cacheable: `rom` and `sram`. The split builds no `main_ram`.
The flash window was cacheable too, until the data cache made it neither cacheable nor executable for the split CPU ([section 9](#9-the-cpus-data-cache)).
So the cache never fetches uncached.
The cache adds no region and changes none.
Its region check is the cacheless fetch's expression, read at the cache's own fetch stage.
The non-power-of-two `rom` decode of [#791](https://github.com/kebag-logic/milan-fpga/issues/791) was therefore the same with and without the cache.
Its fix, the region pieces of [section 1](#the-cpus-region-decode), is the generator's region list, which the cache does not change.
The table below was measured on the CPU netlist before that fix; the fix changes only the region compare terms, and has not been mapped out of context.

Out of context, Vivado 2026.1 with `AreaOptimized_high` on `xc7a100t-fgg484-2`, the product split CPU netlist the `--ctrl-mailbox` export reads:

| CPU | LUT | FF | RAMB36 / RAMB18 | Tiles | Routed WNS / WHS at 20 / 10 ns |
|---|---:|---:|---:|---:|---:|
| Split, cacheless (base `e76a755a`) | 3,091 | 5,017 | 2 / 5 | 4.5 | +0.305 / +0.064 ns |
| Split, 4 KiB instruction cache | 3,082 | 5,190 | 3 / 6 | 6.0 | +0.607 / +0.003 ns |
| Difference | -9 | +173 | +1 / +1 | +1.5 | |

The cache's tiles are the CPU's, outside `rom` and `sram`, so the 56-RAMB36 firmware allocation is unchanged.
They are debited in the [plan's ledger](MARK_II_AREA_PLAN.md#firmware-and-block-ram-ledger): 1.5 tiles, in the split only.
The route closes at the shipping clocks, the CPU at 50 MHz and its bus at 100 MHz; the integrated route is M8a-2's.

The owner amended [NFR-SCOUT-01](../reference/FR_NFR.md#34-fabric-scale-out-and-future-ports) for this cache on 2026-10-27 ([decision](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6434741232), [correction](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6434744436)), following the 2026-10-26 decision that the cache is the first approach.
It had required "one cacheless RV32I control hart", which this cache contradicted.
It then required one RV32I control hart: in the split placement with a 4 KiB direct-mapped instruction cache (64-byte lines, one refill at a time) and no data cache; in the all-fabric placement cacheless.
Section 8 records the later amendment for the split hart's multiply and divide.
Any change to the cache's geometry, or a data cache, needs the owner's decision again.

### The cache's own read port on `rom`

When the cache misses, the CPU waits for a line: 64 bytes, sixteen words.
Over the bus each word is a request of its own, and the data side uses the same bus.
So the cache reads `rom` through a port of its own ([#1409](https://github.com/kebag-logic/milan-fpga/issues/1409)).
A block RAM has two ports: the bus reads through one of them, the cache through the other.

```mermaid
flowchart LR
  cache["Instruction cache"] --> split{"Is the line in rom?"}
  split -- yes --> count["Counter in the CPU:<br/>one address per cycle"]
  count -- "fetch_rom_address" --> banks["Second port of each rom bank,<br/>then the choice of the bank"]
  banks -- "fetch_rom_data, fetch_rom_error" --> cache
  split -- no --> bus["SoC bus"]
  data["Data cache"] --> bus
  bus -- "first port of each bank" --> banks
```

A line takes 18 cycles after the one in which the cache asks for it:

| Cycle | CPU | Program memory |
|---|---|---|
| 0 | The cache asks for a line whose address is in `rom` | |
| 1 | The address of the first word is on the port | |
| 2 | The next address | The banks have read the first word |
| 3 | The first word goes into the cache | The bank is chosen; the word and its error are in registers |
| 18 | The sixteenth word goes into the cache | |
| 19 | A new line may start | |

**The CPU counts, the memory only answers.**
The counter is in the CPU's netlist and the CPU's reset clears it.
So a reset in the middle of a line leaves nothing behind in the memory.

**The memory never waits.**
The cache must therefore take each word when it comes, and ask for one line at a time.
The CPU generator refuses any other setting ([patch 0009](../../sw/litex/patches/README.md)).
It also refuses a CPU with a clock of its own, because the memory runs on the bus clock.

**An address past the last bank gives an error.**
The cache keeps the error with the line, and the CPU takes an instruction access fault.
A fetch over the bus gets no such error, though the memory answers one: the bridge between the CPU and the bus waits for a word and does not look at errors.
There each of the sixteen words waits for the bus's timeout of 1,000,000 cycles and arrives as all ones, and the CPU then takes an illegal instruction trap ([#1336](https://github.com/kebag-logic/milan-fpga/issues/1336)).

**Each bank stays one memory on the chip.**
Synthesis builds a memory that is never written once for each read port: the whole 8x8 design then takes 135 block RAM tiles.
So the cache's port of each bank also has a write that never happens, and the design takes 103 tiles, against 102 without the port.

**The port costs at most half a tile in the plan.**
One port of a RAMB18 is at most 18 bits wide when both ports read on their own, so a 2 KiB bank needs a whole RAMB36.
With the port `plan` therefore rounds `rom` up to whole RAMB36; a ledgered image may plan that on top of its entry in [section 3](#3-named-refusals).
The chip shows one tile more, not half a tile: without the port synthesis builds the 2 KiB bank from LUTs, which `plan` counts as half a tile.

Fetches from `sram`, and every load and store, use the bus as before.
The memory map does not change.

For developers:

- `CtrlMemory` adds the port to `rom` with `fetch_port=True`, which `add_ctrl_memory` passes for a CPU that has the option. `connect_fetch_rom_port` connects it and passes `--fetch-rom-port=<origin>,<size>`.
- The option is one of the CPU's arguments, and LiteX names the netlist from those. So a cached netlist without the port is never used for one with it.
- The all-fabric CPU does not get the option, and its netlist does not change.
- The write's enable is the register `rom_never_written`. It is always 0, and its attribute `dont_touch` keeps synthesis from seeing that. A constant 0 does not help. [`test_ctrl_memory.py`](../../sw/litex/test_ctrl_memory.py) reads the generated Verilog for it.
- The whole 8x8 design in synthesis, without and with the port: 41,966 and 41,919 LUT, 51,022 and 51,060 FF, 102 and 103 block RAM tiles.

The [fetch port simulation](../../tb/verilator/ctrl_fetch_port/README.md) checks every word, each cycle of a reset, the error, the two ports together, and lines of `rom` and `sram` straight after each other.

## 8. The CPU's multiply and divide

The split placement's CPU has RV32M ([#665 S2b round 3](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6445197853), owner decision of 2026-10-27).
`milan_soc.CTRL_MULDIV` adds the pinned VexiiRiscv generator's `--with-mul --with-div` to `ctrl_cpu_args`, under `--ctrl-mailbox` only: its `MulPlugin`, and its `DivPlugin` at the generator's defaults, a radix-2 divider built for area.
The ISA does not depend on the cache, so the harness's cacheless and sweep arms (`--fetch-l1 none`, `SETSxWAYS`) keep RV32M and run the same image.
The all-fabric CPU's arguments are unchanged, so its netlist is too; [`test_soc_options.py`](../../sw/builder/test_soc_options.py) proves both, with eleven planted controls.

The split image is built for it.
`ctrl_srp_image.py --layout split` compiles and links with `-march=rv32im` (`ctrl_build.SPLIT_RV32_FLAGS`).
It refuses an object without the RV32IM attribute, an object that calls a software multiply or divide helper (`fw_rv32.muldiv_findings`), and a linked ELF that is not RV32IM.
The flat layout and `ctrl_image.py` stay RV32I.
So every 32-bit multiply and divide of the split image is an instruction.
The saved-state store's clock (`ls_now_us`), lwSRP's `parse_pass` and LeaveAll draw, MAAP's and ADP's random draws, AECP's controller monitor and map commands, and the pool's index arithmetic no longer call `__udivsi3`, `__umodsi3` or `__mulsi3`, and SRP's `declare_sources` no longer calls `__muldi3`.
At the shipping 1x1 point the image calls one runtime helper still, `__lshrdi3`, at nine call sites: tsn-c-stack's `wire_put_be` (`include/wire.h`) shifts its value as 64 bits, in its five out-of-line copies and where the SRP glue inlines it.
Removing that shift is the stack's change, not this placement's.

Out of context, Vivado 2026.1 with `AreaOptimized_high` on `xc7a100t-fgg484-2`, the product split CPU netlist the `--ctrl-mailbox` export reads at the shipping 1x1 config, both netlists exported from the same image so that only the extension differs:

| CPU | LUT | FF | DSP48E1 | RAMB36 / RAMB18 | Tiles | Routed WNS / WHS at 20 / 10 ns |
|---|---:|---:|---:|---:|---:|---:|
| Split, 4 KiB instruction cache | 3,082 | 5,190 | 0 | 3 / 6 | 6.0 | +0.607 / +0.003 ns |
| Split, 4 KiB instruction cache and RV32M | 3,481 | 5,433 | 4 | 3 / 6 | 6.0 | +0.826 / +0.073 ns |
| Difference | +399 | +243 | +4 | 0 / 0 | 0 | |

The first row reproduces section 7's cached CPU exactly.
The extension adds no block RAM, so neither the 56-RAMB36 firmware allocation nor the [plan's ledger](MARK_II_AREA_PLAN.md#firmware-and-block-ram-ledger) changes; its logic and its four DSP slices are the CPU's, in the split only.
Both routes complete with no routing error and close at the shipping clocks, the CPU at 50 MHz and its bus at 100 MHz; the integrated route is M8a-2's.

The owner amended [NFR-SCOUT-01](../reference/FR_NFR.md#34-fabric-scale-out-and-future-ports) for this extension on 2026-10-27 ([decision](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6445197853)).
It had required one RV32I control hart in both placements.
It then required one control hart: in the split placement it is RV32IM, with a 4 KiB direct-mapped instruction cache (64-byte lines, one refill at a time) and no data cache; in the all-fabric placement it is RV32I and stays cacheless.
[The architecture](../ARCHITECTURE_HW_SW_SPLIT.md) repeated that wording.
Any other extension, or M on the all-fabric hart, needs the owner's decision again.
Section 9 records the later amendment for the data cache.

## 9. The CPU's data cache

The split placement's CPU has an L1 data cache ([#665 S2b round 4](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6460942408), owner decision of 2026-10-28).
`milan_soc.CTRL_LSU_L1` adds the pinned VexiiRiscv generator's `--lsu-l1 --lsu-l1-sets=128 --lsu-l1-ways=1` to `ctrl_cpu_args`, with the instruction cache, under `--ctrl-mailbox` only.
The harness's cacheless arm (`--fetch-l1 none`) has neither cache.
The all-fabric CPU's arguments are unchanged, so its netlist is too; [`test_soc_options.py`](../../sw/builder/test_soc_options.py) proves both, with seventeen planted controls.

| Parameter | Value | Reason |
|---|---|---|
| Size | 8 KiB: 128 sets | The smallest size measured to drain the composed bursts within T_svc at a burst of 2; the owner kept it with today's bursts, below |
| Ways | 1, direct-mapped | At 4 KiB two ways gain 0.67 ms on the composed window; 8 KiB direct-mapped gains 1.35 ms |
| Line | 64 bytes | The generator's `LsuL1Plugin` line at the pinned revision |
| Coherency | the generator's hub, with the DMA port | Below |
| Uncached windows | `ctrl_mbx`, `milan_csr`, `csr`; `spiflash`, which is no longer executable either | Below |

### Coherent with the DMA port

The protocol-memory bridges reach LiteDRAM through the CPU's DMA slave.
With an LSU L1, patch 0005 keeps the generator's coherency (`lsuL1Coherency`), so the generator joins that slave, the fetch L1 and the data L1 in its coherent bus behind a hub (`Soc.scala`, `splited.wc`).
The hub probes the data cache before a DMA access completes: a DMA write cannot leave a stale line in the CPU, and a DMA read sees a line the CPU holds dirty.
That is the generator's own fabric, unchanged.

The non-coherent alternative is not this generator's.
Its non-coherent split fabric (`splited.nc`) attaches no DMA port, so the protocol-memory bridges would lose their path to LiteDRAM.
Keeping the DMA window uncached by region instead is refused too: with an LSU L1 the generator rejects an uncached memory-bus region (patch 0005's assertion).
Either would need further generator patches.
Coherency costs speed, not safety: through the hub the fetch L1's refills take longer.
Measured on contract 2.2's bursts at 1x1, the ACMP command behind a full ACMP ring took 10.82 ms on a coherent 4 KiB data cache, and 9.45 ms on the same cache without the DMA port, which is not a product CPU.

### The windows it never caches

- **`ctrl_mbx`, `milan_csr` and `csr`** are `rw` peripheral regions without the cacheable flag, as before.
  The data cache sends every access to them to its IO bus, one at a time and in program order, so every ring word, register and doorbell is read and written at the fabric.
- **`spiflash`** is the one region this cache changes.
  The saved-state store reads the flash through the window, then erases and programs it through the LiteSPI command master, which no cache sees ([`nvm_flash_litespi.c`](../../sw/firmware/ctrl_nvm/plat/nvm_flash_litespi.c)), and blank-checks and verifies it through the window again.
  A line the cache held before an erase would read stale after it.
  `milan_soc.ctrl_uncached_flash` therefore hands the generator the window without its cacheable flag (`r,p`), so every flash read is an IO access.
  LiteX's rule that a region outside its IO region is cached is a rule for CPUs whose caches follow the IO region alone; VexiiRiscv takes each region's cacheability from its region list.
  The window also stops being executable: the split image runs from `rom` ([`ctrl_split.ld`](../../sw/firmware/ctrl/plat/litex_vexii/ctrl_split.ld)), so a fetch from flash faults instead of running uncached, and section 7's rule that every executable region is cacheable still holds.
  The harness's labelled hybrid-XIP arm executes from the flash on its own test SoC; an XIP placement would need the window cacheable for fetch, so it needs its own decision.
- **`rom`, `sram` and `main_ram`** are cached.
  Only the CPU writes `sram`, and nothing writes `rom`; `main_ram` is the DMA's target and is coherent through the hub.

### Size, from the composed bursts

The [CPU budget harness](../../tb/verilator/ctrl_service_budget/README.md#backlog-rows) offers every receive channel its admitted burst at once, with fifteen grandmaster changes.
At 8x8 with two interfaces the last record it releases is SRP's, which takes a record only once the window's events are taken.
On contract 2.2's bursts no size measured drains it within T_svc: with a 16 KiB cache the composed rows still miss at both points.
At the smaller bursts the harness measured for the owner's other 2026-10-28 decision, the last SRP record of the 8x8 composed window is released after:

| Bursts | Data cache | ms |
|---|---|---:|
| ADP, AECP and SRP 2; ACMP and MAAP 3 | 4 KiB | 11.58 |
| the same | 4 KiB, two ways | 10.91 |
| the same | 8 KiB | 10.23 |
| the same | 16 KiB | 9.89 |
| every channel 2 | 4 KiB | 10.59 |
| every channel 2 | 8 KiB | 9.45 |

8 KiB is the smallest size that fits, with every channel's burst at 2.
The owner did not adopt those bursts ([decision of 2026-10-28](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6474448683)): contract 2.2's admission stays, so nothing it admits today is dropped.
At a burst of 2 the harness's own command sequences were refused at ingress, 19 to 31 a run.
Among them were back-to-back AECP and ACMP commands and an ENTITY_DEPARTING of a bound talker, and 4 of 16 controllers missed their notification.
The same decision keeps this cache at 8 KiB with today's bursts.
There it takes 10 to 22 % off the composed rows that the CPU's work decides, and leaves the rest to the CPU clock ([section 10](#10-the-cpu-clock-the-composed-rows-need)).
The harness observes this CPU's loads and stores at its data cache's IO bus, which carries every mailbox access; cached accesses never reach a bus it observes.

### Where the stack falls in it

The stack is the 8 KiB after `.bss` ([`ctrl_split.ld`](../../sw/firmware/ctrl/plat/litex_vexii/ctrl_split.ld), aligned to 16 bytes), the cache's own size, so every frame's set is the end of `.bss` plus its depth, modulo 8 KiB.
A change to `.bss` moves every frame against every static object by the same bytes, and a frame that lands on the set of an object a loop reads between two of its own accesses costs two refills an iteration.
The harness measured two such moves on #895 (committed-PC traces of the same pass on both images: the same instructions and instruction refills, the extra cycles in waits at loads and stores):

- #905's state, at 24 bytes of `struct maap_mbx`, put `acmp_declaring`'s saved registers on the set of the size fixture's `image_aecp_bridge.acmp_owner`, which `ctrl_app_aecp`'s source port loads once a source, in every 8x8/2if image.
  `refresh_demand` asks it of every source on each MAAP poll: about 2,300 CPU cycles a poll, and the `answering-every-port` arm's polls' base reached 32,597 cycles over its stated 32,500.
  At 8 bytes, one source's `SRC_SID` words in flight at a time ([maap README](../../sw/firmware/ctrl/maap/README.md)), the frame keeps the set #810's image measured.
- #810's merge into #895 (`nvm_stage` 110 bytes larger, and the saved-state store's 552-byte `nvm`) moved the 1x1/1if stack 368 bytes against SRP's objects, which stay where they were.
  In the `valid-destinations` arm, a pass given whole to a build of one MRPDU went from 35,270 to 45,339 CPU cycles at the same 6,799 instructions, over the 43,000 `CTRL_LOOP_BUILD_ONE_PASS_US` states at 1x1/1if; the extra waits are spread over SRP's and MRP's functions.

### Area

Out of context, Vivado 2026.1 with `AreaOptimized_high` on `xc7a100t-fgg484-2`, the product split CPU netlist the `--ctrl-mailbox` export reads at the shipping 1x1 config:

| CPU | LUT | FF | DSP48E1 | RAMB36 / RAMB18 | Tiles | Routed WNS / WHS at 20 / 10 ns |
|---|---:|---:|---:|---:|---:|---:|
| Split, 4 KiB instruction cache and RV32M (section 8) | 3,481 | 5,433 | 4 | 3 / 6 | 6.0 | +0.826 / +0.073 ns |
| and a 4 KiB data cache, measured, not chosen | 4,511 | 7,321 | 4 | 5 / 11 | 10.5 | +0.443 / +0.075 ns |
| and the 8 KiB data cache | 4,544 | 7,321 | 4 | 6 / 11 | 11.5 | +0.291 / +0.066 ns |
| Difference, 8 KiB data cache | +1,063 | +1,888 | 0 | +3 / +5 | +5.5 | |

The data cache's own bank is two RAMB36.
Its coherent fabric adds the rest: a second clock-domain crossing from the CPU to the bus, one for the cached and one for the IO side, each a RAMB36 and a RAMB18, and the hub's RAMB18.
Both routes complete with no routing error and close at the shipping clocks, the CPU at 50 MHz and its bus at 100 MHz; the integrated route is M8a-2's.

The tiles are the CPU's, outside `rom` and `sram`, so the 56-RAMB36 firmware allocation is unchanged.
They are debited in the [plan's ledger](MARK_II_AREA_PLAN.md#firmware-and-block-ram-ledger): 5.5 tiles, in the split only.
That leaves the ledger 0.5 tiles below its 121.5-tile ceiling after the conditional release, and over it with every bank in block RAM or at the full 56-tile allocation.

The owner amended [NFR-SCOUT-01](../reference/FR_NFR.md#34-fabric-scale-out-and-future-ports) for this cache on 2026-10-28 ([decision](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6460942408)).
It had required no data cache on the split hart.
It then required one control hart: in the split placement it is RV32IM, with a 4 KiB direct-mapped instruction cache (64-byte lines, one refill at a time) and an 8 KiB direct-mapped data cache (64-byte lines), coherent with the DMA port, with the mailbox, CSR and flash windows uncached; in the all-fabric placement it is RV32I and stays cacheless.
[The architecture](../ARCHITECTURE_HW_SW_SPLIT.md) repeated that wording.
The owner amended it again on 2026-10-29 for a larger instruction cache ([section 13](#13-the-larger-fetch-l1-and-the-record-mover)).

## 10. The CPU clock the composed rows need

The owner kept this cache and contract 2.2's admission, and asked for the split CPU clock that brings every composed row within T_svc, measured before the product clock is set ([decision of 2026-10-28](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6474448683)).
The rows are the [CPU budget harness](../../tb/verilator/ctrl_service_budget/README.md#backlog-rows)'s four backlog groups, at 1x1/1if and 8x8/2if, in arms A and B, with both caches.
No clock brings them all within T_svc.
This section is the measurement; the product clocks are unchanged, the CPU at 50 MHz and its bus at 100 MHz.

### What a faster clock has to move

- `_CRG` drives the CPU's `cpu_clk` from `milan`, which the Milan datapath shares, and that datapath's time base is cycle arithmetic on the clock's frequency.
  A faster CPU alone therefore needs a PLL output of its own.
- `rom` and `sram` sit on the bus, `sys`, behind the generator's crossing, so every instruction and data line refill crosses it and waits on the bus clock.
  LiteDRAM's PHY runs at four times that clock (`sys4x`).
- That PLL has one output left, and every output is an exact division of its VCO.
  The VCO must also give the bus's 100 MHz, `milan`'s 50 MHz, the PHY's 400 MHz and the 200 MHz IODELAY reference, so it is 800, 1200 or 1600 MHz.
  Above 100 MHz that leaves 120, 150, 160 and 200 MHz; the 112.5, 125 and 140 MHz points below are measurements only.

### Method

The harness runs with three labelled test-only variants, none in the tree:

- the CPU's clock set apart from the config's `milan_clk_hz`, with the image and the bus unchanged;
- a sampler that also observes the CPU edges that no bus edge shares; at 100 MHz, where every CPU edge is a bus edge, its 1x1 arm A logs are byte-identical to the harness's;
- the bus clock moved with the CPU, with every script wait kept in milliseconds; at 100 MHz its scripts are identical.

The images and the CPU netlist are section 9's, so the clock is the only change, and the 50 MHz column is section 9's run.

### The rows against the clock

Each cell is the worst instance over the four groups in ms, arm A / arm B, bold where it misses T_svc (10 ms).
The owed window's last AECP record is a row of its own, because its response waits for the held egress.

| 1x1/1if: row | CPU 50 | CPU 100 | CPU 112.5 | CPU 150 | CPU and bus 112.5 | CPU and bus 150 |
|---|---:|---:|---:|---:|---:|---:|
| ACMP record, last | **14.23** / **14.10** | 9.72 / 8.55 | 8.45 / 8.48 | 7.90 / 7.04 | 8.13 / 7.60 | 5.78 / 5.97 |
| ADP record, last | **10.41** / 9.78 | 6.66 / 6.14 | 5.91 / 5.91 | 5.53 / 4.90 | 5.57 / 5.59 | 4.11 / 4.14 |
| MAAP record, last | **10.45** / 9.82 | 6.69 / 6.12 | 5.94 / 5.95 | 5.57 / 4.89 | 5.61 / 5.57 | 4.14 / 4.17 |
| AECP record, last | **29.26** / **29.09** | **20.07** / **18.78** | **18.23** / **18.17** | **16.09** / **15.94** | **17.19** / **16.70** | **12.75** / **12.94** |
| SRP record, last | **33.84** / **29.81** | **21.40** / **20.03** | **20.23** / **18.64** | **17.86** / **16.56** | **19.24** / **17.80** | **14.22** / **12.93** |
| AECP record, last, in the owed window | **68.27** / **68.24** | **65.76** / **65.76** | **65.34** / **65.37** | **64.69** / **64.91** | **65.06** / **65.09** | **63.69** / **63.78** |
| A response with 7 frames owed ahead of it | **65.75** / **66.36** | **64.06** / **64.03** | **63.74** / **63.74** | **63.63** / **63.45** | **63.55** / **63.56** | **62.56** / **62.63** |
| An ACMP command behind the owed input | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** |

| 8x8/2if: row | CPU 50 | CPU 100 | CPU 112.5 | CPU 150 | CPU and bus 112.5 | CPU and bus 150 |
|---|---:|---:|---:|---:|---:|---:|
| An ENTITY_AVAILABLE behind a full ADP ring | **12.13** / **12.12** | 7.91 / 7.42 | 7.34 / 6.66 | 6.35 / 5.86 | 7.03 / 6.40 | 5.64 / 4.39 |
| SRP record, first | **15.82** / **12.24** | 8.14 / 8.06 | 7.57 / 7.46 | 6.28 / 5.07 | 7.24 / 7.17 | 4.21 / 4.32 |
| ADP record, last | **16.09** / **16.08** | **10.60** / 9.89 | 9.85 / 9.15 | 8.71 / 7.94 | 9.63 / 8.80 | 7.59 / 6.86 |
| MAAP record, last | **16.07** / **16.12** | **10.64** / 9.91 | 9.90 / 9.13 | 8.75 / 7.93 | 9.67 / 8.78 | 7.62 / 6.85 |
| An ACMP command behind a full ACMP ring | **19.52** / **19.11** | **12.37** / **12.02** | **11.50** / **11.10** | **10.27** / 9.60 | **10.99** / **10.68** | 8.52 / 8.27 |
| ACMP record, last | **24.44** / **22.16** | **15.99** / **14.31** | **14.93** / **12.61** | **12.38** / **10.84** | **14.74** / **12.72** | **11.01** / 9.07 |
| AECP record, last | **53.03** / **46.75** | **33.42** / **30.52** | **30.84** / **27.16** | **26.77** / **24.11** | **31.06** / **26.63** | **23.14** / **19.64** |
| SRP record, last | **66.78** / **49.88** | **43.15** / **30.49** | **37.43** / **29.23** | **32.36** / **25.08** | **35.93** / **27.38** | **25.67** / **20.43** |
| AECP record, last, in the owed window | **77.50** / **77.05** | **71.55** / **70.91** | **70.41** / **69.96** | **69.24** / **68.75** | **70.01** / **69.51** | **67.55** / **67.15** |
| A response with 7 frames owed ahead of it | **72.54** / **72.14** | **68.32** / **67.73** | **68.11** / **67.02** | **66.39** / **65.99** | **67.14** / **67.38** | **65.40** / **65.03** |
| An ACMP command behind the owed input | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** |

The other composed rows fit at 50 MHz in both arms, at both points.

### Three rows no clock moves

- **A response with 7 frames owed ahead of it** includes the scenario's 60 ms egress hold, so it takes 62.6 to 72.5 ms at every clock.
- **An ACMP command behind the owed input** is never answered at any clock.
  The core owes at most `ACMP_OWED_MAX` (8) responses and drops the commands beyond them.
- **The owed window's last AECP record** is released 5.7 to 11.5 ms after the egress returns, at a 100 MHz CPU, so the hold sets it too.

### Why the CPU alone cannot close the rest

The harness counts each instruction line refill's wait at the CPU's fetch bus, and the bus clock sets that wait.
At a 100 MHz CPU, the windows that set the last AECP and SRP record rows spend 10.5 to 11.6 ms in refill waits alone at 1x1, and 10.9 to 14.2 ms at 8x8.
Fitting every instance to T = A/f + B over the four CPU clocks leaves B, the part no CPU clock removes.
In the bound-talker windows, B for those records is 8.3 to 9.9 ms at 1x1, which needs a CPU of 580 MHz or more.
At 8x8 it is 11.2 to 16.1 ms, more than T_svc, which no CPU clock closes.
At 8x8 the last ACMP record also needs 280 MHz in arm A and 182 MHz in arm B, and the ACMP command behind a full ring 153 and 138 MHz.

### The CPU and its bus together

With the bus moved too, the rows shrink almost in proportion to the clocks.
From 100 to 150 MHz the last AECP and SRP record rows take 0.60 to 0.69 times as long.
Scaled the same way from 150 MHz, the last SRP record needs about 215 MHz at 1x1 and 385 MHz at 8x8.

### Timing out of context

The product split CPU netlist (`VexiiRiscvLitex_796aec55cd5b8093ecb99c528d9a1284`, section 9's), with `rom` and `sram` built from the 1x1 image and its LiteDRAM crossing brought out to pins, is synthesized as in section 9 (`AreaOptimized_high`, `xc7a100t-fgg484-2`).
It is placed and routed with the CPU and bus clocks asynchronous, the generator's crossing between them.
Its bus side carries `rom`, `sram`, the crossings and the CSR bank; LiteDRAM, whose PHY clock is four times the bus's, is not in it.

| CPU clock | Bus clock | CPU WNS / WHS, ns | Bus WNS / WHS, ns | Closes |
|---:|---:|---:|---:|---|
| 100 MHz | 100 MHz | +0.952 / +0.041 | +2.440 / +0.070 | yes |
| 112.5 MHz | 100 MHz | +0.608 / +0.077 | +1.991 / +0.071 | yes |
| 120 MHz | 100 MHz | +0.581 / +0.074 | +2.239 / +0.072 | yes |
| 125 MHz | 100 MHz | +0.703 / +0.051 | +2.017 / +0.070 | yes |
| 140 MHz | 100 MHz | +0.205 / +0.003 | +2.305 / +0.070 | yes |
| 150 MHz | 100 MHz | +0.273 / +0.068 | +2.325 / +0.058 | yes |
| 160 MHz | 100 MHz | -0.139 / +0.041 (5 endpoints) | +2.081 / +0.071 | no |
| 112.5 MHz | 112.5 MHz | +0.706 / +0.031 | +1.476 / +0.072 | yes |
| 120 MHz | 120 MHz | +0.359 / +0.063 | +0.793 / +0.070 | yes |
| 125 MHz | 125 MHz | +0.648 / +0.031 | +0.994 / +0.070 | yes |
| 140 MHz | 140 MHz | +0.186 / +0.029 | +0.892 / +0.070 | yes |
| 150 MHz | 150 MHz | +0.310 / +0.040 | +0.807 / +0.070 | yes |
| 215 MHz | 215 MHz | -1.568 / +0.030 (1,340 endpoints) | -0.614 / +0.070 (258) | no |
| 431.6 MHz | 431.6 MHz | -3.931 / +0.045 (8,286 endpoints) | -2.805 / +0.071 (2,145) | no |

No route has a routing error.
The critical path at 160 MHz runs inside the CPU.
Out of context, with nothing else on the device, these are upper bounds; the integrated route is M8a-2's.

### What is left at the highest clock that closes

- **The CPU alone at 150 MHz**, the next step, 160 MHz, missing by 0.139 ns: at 1x1 the last AECP and SRP records still miss, 15.9 to 17.9 ms.
  At 8x8 so do the last ACMP record, 10.8 and 12.4 ms, the ACMP command behind a full ring in arm A, 10.27 ms, and the last AECP and SRP records, 24.1 to 32.4 ms.
- **The CPU and its bus at 150 MHz**: at 1x1 the last AECP and SRP records, 12.75 to 14.22 ms.
  At 8x8 the last ACMP record in arm A, 11.01 ms, and the last AECP and SRP records, 19.6 to 25.7 ms.
- **At every clock**, the three rows no clock moves.

So the CPU and its bus would both have to move, to about 215 MHz at 1x1 and 385 MHz at 8x8, and 215 MHz already fails out of context.
Setting the product clock is the owner's decision.
[Section 11](#11-the-firmwares-work-on-the-record-paths) measures the rows again after the firmware's own changes.

## 11. The firmware's work on the record paths

Before the product clock is chosen, the owner asked for the firmware work every clock needs on the AECP and SRP record paths ([assignment of 2026-10-29](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6486770462)).
This section is what those paths executed, the three changes, and the composed rows after them, at a 100 MHz CPU clock and with the CPU and its bus at 150 MHz.
Neither was the product's that day, when the product clocked the split CPU at 50 MHz and its bus at 100 MHz ([section 13](#at-the-milan-clock-and-the-per-pass-share)); the owner moved the CPU to `sys` at 100 MHz on 2026-10-30 ([section 13](#the-split-cpu-on-sys-at-100-mhz)).
No clock, cache geometry, admission, `ACMP_OWED_MAX` or scenario hold changed.

### What a window executed

The harness ran with a labelled, test-only profiling variant, not in the tree.
It charges each CPU cycle to the function of the last committed PC, each instruction line refill to the function that holds the line, and each data cache line refill and write-back to the running function.
A helper's cycles (`ctrl_mem`, the compiler runtime) are charged to the function that called it.
With its own lines removed, its 16 group logs at 100 MHz are byte-identical to section 10's.
Each window runs from the group's first loaded record's commit to the row's release, as in section 10.

At 100 MHz, before the changes:

- Instruction line refills took 6.1 to 16.8 ms of each window, 35 to 64 % of it outside the owed window.
  The windows' passes run 203 functions, some 46 KB of code, through the 4 KiB direct-mapped fetch L1.
  In the four windows traced, 35 to 55 % of the refills fetched a line the same pass had already fetched.
- In the 8x8 bound-talker windows, a data cache line refill was outstanding for 6.2 to 10.9 ms.
- In arm A's 8x8 `backlog-adp` window, the last SRP record's (40.66 ms):
  - AECP's event scans in `arm` and `aecp_poll` took 7.8 ms. Every call walked the events of all 124 descriptors, while the image's unanswered stream observations kept a few retrying.
  - The SRP adapter's registrar walks took 8.6 ms: `snapshot` through `mrp_attr_visit` and `registrations`, with the `memcmp` they call. It walked once before and once after every record, every poll and every tick, on each interface.
  - `mrp_reclaim` walked each participant's attributes twice a poll, 1.0 ms.

### The three changes

- **(a) AECP's scans walk an index** (`sw/firmware/ctrl/aecp/aecp.c`).
  The events holding a notice or a retry are linked in descriptor order through their rows (`aecp.live`), and `arm` and the notice scan of `aecp_poll` walk only them.
  A bit per registration (`aecp.used`) leaves the registry scans only the used ones.
  `aecp_open` relinks every row, as its rescan read every row.
  `aecp_find`, the descriptor lookup, is unchanged here: on these rows it reads the ENTITY, the model's first descriptor, in 44 instructions a record.
  Section 12 indexes it.
- **(b) The SRP adapter keeps its copies until something they copy changes** (`sw/firmware/ctrl/srp/srp_mbx.c`).
  `snapshot` walks the registrar only after a Registrar state change (lwSRP's transition observer), an indication, a binding, or one of the adapter's own declarations, which rewrite the value of an attribute a registration may share.
  Otherwise it keeps the copies and runs each sink's capture, as a walk would.
  A record that changes no registration walks nothing; of the composed load's 32 Listener Ready records, only the first changes one.
  `mrp_reclaim` runs only after a transition or a receive, and stays owed while the participant holds the owed frame, which lwSRP never reclaims.
  Since [#665's ruling of 2026-11-20](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-7029526172) (item 3) it is owed only after a change into a state it frees (Registrar MT, Applicant VO, AO or QO) or a receive that created an attribute and left it as created; see [lwSRP's receive path](#lwsrps-receive-path-as-a-change-to-lwsrp).
  lwSRP itself is unchanged.
  Since [#930](https://github.com/kebag-logic/milan-fpga/issues/930) a Listener's change is copied where lwSRP reports it, so it walks nothing.
  Its indication copies its declaration and the transition observer its presence.
  A Registrar state change owes no walk either: each change of what the walk copies comes with an indication, since every Registrar change into or out of MT does (IEEE 802.1Q-2018 Table 10-4) and lwSRP indicates a value changed while it registers.
  A walk now follows a Talker's indication, a binding, one of the adapter's own declarations or a participant's creation.
  `srp_listeners.cpp` holds the copies to the walk's schedule as this cut left it: random record sequences at 1x1/1if and 8x8/1if make the same mailbox writes, licence calls and state in both, with a planted defect at each copy and mark caught by name.
- **(c) The service loop's hot code first** (`sw/firmware/ctrl/plat/litex_vexii/ctrl_split.ld`).
  The 203 functions a service pass ran in the composed windows, 46,064 bytes, are placed ahead of the rest of `.text`, in the order a pass first ran them.
  Since contract 2.3's face writer replaced the size fixture's stream observation, `ctrl_aecp_image a_stream`, 202 are listed, in the same order.
  The order comes from committed-PC traces of four windows, and a model of the fetch L1 (4 KiB, direct mapped, 64-byte lines) chose it.
  The model reads 4 to 8 % fewer refills than those windows measured.
  In it, packing the same functions in their linked order saves at most 5 % of the refills, and their run order 17 to 29 %; an order learned at one point holds at the other.
  In run order, a function a pass runs after another takes the next cache sets instead of evicting it.
  On the composed flip train the list is learned again at its head, on the largest legal record's cut ([section 13](#the-largest-legal-record-on-the-composed-flip-train-665)), by the procedure `plat/litex_vexii/ctrl_split_hot.txt` records: the backlog windows and, by [#665's ruling of 2026-11-17](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6959600243), item 1, a third, the largest legal AECP command's group, `aecp-largest-notice`, its functions appended after theirs in the order it first ran them. By [the ruling of 2026-11-18](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6967930396), item 1, the list keeps a traced entry only if its section links in every split image `ctrl_srp_image.py` holds to it: of the 268 the windows ran on the final head with attempt 2's cuts, `aecp owe` and `aecp owed_drain`, the owed-notice queue's, which the size fixture compiles out at two interfaces (`AECP_MBX_OWED_SLOTS`, #894), are dropped, so 266 are listed, none placed by hand; the list's header names the three traces by sha256.
  With #977's pin of tsn-c-stack `f71c8870` (its ACMP completion cut) the list is learned again at that head by the same three windows on the 1x1/1if split image, arm A, each traced from 300,000 bus cycles before its first record's commit on that image: of the 283 functions they ran, five do not link in the size fixture's 8x8/2if images and are dropped by the ruled filter (`aecp owe` and `aecp owed_drain` as before, lwSRP's `find_attr`, which links as `find_attr.isra.0` there, and its bucket keys `msrp_attr_key` and `mvrp_attr_key`, which only the one-interface images build), so 278 are listed, none placed by hand, checked against all 72 link maps the list serves (eight arms, three points, each image as itself and as the SoC plan's stand-in and mapped images).
  With the pin moved to tsn-c-stack `175cf9e0` (the same two commits rebased onto its `main` `a795471c`, PR 38's long ENTITY_DISCOVER read) and the join-timer fix (a build waits for posted centiseconds, `mbx_tick_pending`), the list is learned again at that head by the same three windows, of 205,700, 273,797 and 900,000 PCs: of the 284 functions they ran, the same five are dropped, so 279 are listed, `mbx_tick_pending` the one new, every one of the 72 link maps clean ([#977's ruling of 2026-11-26](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7180135694), item 4).
  With the pin at tsn-c-stack `0f72ca69` (tests only past `5d03517f`, whose ACMP completion and PR 40's ADP seed it carries), #1015's ADP clock and #977's population bound, the list is learned again at that head by the same three windows, of 205,603, 273,120 and 900,000 PCs: of the 275 functions they ran, the same five are dropped, so 270 are listed, none new, every one of the 72 link maps clean ([#977's ruling of 2026-11-27](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7210763364), item 5). Nine of ADP's entries leave the list: its advertise path (`adp_timer_expired`, `advertise`, `send`, `adp_build`, `wire_put_be`, `port_gptp`, `port_send`), which the third window ran before, and the DELAY entry after a grandmaster change (`enter_delay`, `port_timer_start`). At this pin's seeded draw no window runs them.

Behaviour is unchanged apart from timing:

- The firmware self-test passes with its existing tests unchanged.
  Each change adds unit tests, with 100 % line and branch coverage on both files, and planted defects that those tests catch.
- In every group log, at both points, in both arms and at both clocks, each mailbox channel's egress frames, per interface and in order, are those before the changes.
  So is each mailbox register's own sequence of values, but for:
  - ADP at 8x8: which interface's first advertisement leaves first at boot, and in `backlog-owed` one periodic advertisement fewer in the shorter run;
  - MAAP's address, which the TSN stack seeds with the clock at start, so it follows boot timing;
  - the transmit records' `SEQ`, which counts frames across channels in send order;
  - the timer deadlines and the event ring's acknowledgements, which carry milliseconds.

### The rows after

Each cell is the worst instance over the four groups in ms, arm A / arm B, bold where it misses T_svc (10 ms).
The 150 MHz columns move the CPU and its bus together, with section 10's variants; their "before" is section 10's run.
| 1x1/1if: row | CPU 100, before | CPU 100, after | CPU and bus 150, before | CPU and bus 150, after |
|---|---:|---:|---:|---:|
| ACMP record, last | 9.72 / 8.55 | 6.99 / 7.20 | 5.78 / 5.97 | 4.88 / 4.76 |
| ADP record, last | 6.66 / 6.14 | 4.87 / 5.08 | 4.11 / 4.14 | 3.39 / 3.39 |
| MAAP record, last | 6.69 / 6.12 | 4.86 / 5.12 | 4.14 / 4.17 | 3.41 / 3.41 |
| AECP record, last | **20.07** / **18.78** | **13.95** / **14.62** | **12.75** / **12.94** | 9.26 / 9.64 |
| SRP record, last | **21.40** / **20.03** | **15.14** / **14.59** | **14.22** / **12.93** | 9.91 / 9.85 |
| AECP record, last, in the owed window | **65.76** / **65.76** | **64.20** / **64.19** | **63.69** / **63.78** | **62.74** / **62.78** |
| A response with 7 frames owed ahead of it | **64.06** / **64.03** | **62.92** / **62.91** | **62.56** / **62.63** | **62.13** / **61.96** |
| An ACMP command behind the owed input | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** |
| An ACMP command behind a full ACMP ring | 6.21 / 6.19 | 5.34 / 5.38 | 4.14 / 4.13 | 3.56 / 3.59 |
| An ENTITY_AVAILABLE behind a full ADP ring | 5.04 / 4.29 | 3.59 / 3.88 | 3.04 / 3.13 | 2.58 / 2.59 |
| An event behind 15 others | 1.82 / 1.80 | 1.54 / 1.55 | 1.21 / 1.20 | 1.03 / 1.03 |
| ACMP, ADP, AECP, MAAP record, first | 1.61 to 1.66 | 1.37 to 1.43 | 1.07 to 1.10 | 0.92 to 0.95 |
| SRP record, first | 3.31 / 3.23 | 2.77 / 2.79 | 2.16 / 2.15 | 1.85 / 1.86 |

| 8x8/2if: row | CPU 100, before | CPU 100, after | CPU and bus 150, before | CPU and bus 150, after |
|---|---:|---:|---:|---:|
| ACMP record, last | **15.99** / **14.31** | **11.30** / **10.72** | **11.01** / 9.07 | 7.47 / 7.26 |
| ADP record, last | **10.60** / 9.89 | 8.70 / 8.18 | 7.59 / 6.86 | 5.75 / 5.57 |
| MAAP record, last | **10.64** / 9.91 | 8.69 / 8.17 | 7.62 / 6.85 | 5.74 / 5.56 |
| AECP record, last | **33.42** / **30.52** | **19.50** / **19.60** | **23.14** / **19.64** | **13.23** / **13.61** |
| SRP record, last | **43.15** / **30.49** | **22.47** / **20.94** | **25.67** / **20.43** | **14.52** / **13.60** |
| AECP record, last, in the owed window | **71.55** / **70.91** | **66.89** / **66.41** | **67.55** / **67.15** | **64.59** / **64.47** |
| A response with 7 frames owed ahead of it | **68.32** / **67.73** | **64.99** / **65.03** | **65.40** / **65.03** | **63.33** / **63.27** |
| An ACMP command behind the owed input | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** |
| An ACMP command behind a full ACMP ring | **12.37** / **12.02** | **10.44** / 9.88 | 8.52 / 8.27 | 6.90 / 6.70 |
| An ENTITY_AVAILABLE behind a full ADP ring | 7.91 / 7.42 | 5.70 / 5.34 | 5.64 / 4.39 | 4.06 / 3.81 |
| An event behind 15 others | 3.09 / 3.13 | 2.74 / 2.68 | 2.06 / 2.09 | 1.83 / 1.79 |
| ACMP, ADP, AECP, MAAP record, first | 2.91 to 2.98 | 2.51 to 2.62 | 1.94 to 1.99 | 1.68 to 1.74 |
| SRP record, first | 8.14 / 8.06 | 5.60 / 5.42 | 4.21 / 4.32 | 3.70 / 3.61 |

The ENTITY_AVAILABLE behind the ADP ring with its bucket refilling, an observation, stays under 0.5 ms in every run.

### Instruction refills per window

The line refills of the work passes in each group's composed window, arm A / arm B, and their wait in ms.

| Window | CPU 100, before | CPU 100, after | CPU and bus 150, before | CPU and bus 150, after |
|---|---:|---:|---:|---:|
| 1x1 `backlog` | 7,215 / 7,282 (6.39 / 6.44) | 5,559 / 5,654 (4.92 / 4.99) | 7,000 / 7,064 (4.13 / 4.16) | 5,524 / 5,524 (3.26 / 3.25) |
| 1x1 `backlog-adp` | 13,180 / 13,889 (11.66 / 12.27) | 9,582 / 9,409 (8.58 / 8.35) | 13,474 / 13,439 (7.95 / 7.91) | 9,539 / 9,554 (5.70 / 5.66) |
| 1x1 `backlog-adp-refill` | 14,943 / 14,889 (13.22 / 13.15) | 11,450 / 10,113 (10.24 / 8.98) | 15,830 / 14,875 (9.33 / 8.76) | 11,521 / 10,216 (6.87 / 6.04) |
| 1x1 `backlog-owed` | 16,373 / 16,749 (14.48 / 14.79) | 11,340 / 11,555 (10.12 / 10.25) | 16,298 / 17,102 (9.61 / 10.07) | 11,304 / 11,521 (6.72 / 6.81) |
| 8x8 `backlog` | 12,742 / 12,176 (11.38 / 10.87) | 9,063 / 9,148 (8.10 / 8.17) | 12,481 / 11,914 (7.43 / 7.09) | 8,905 / 9,107 (5.31 / 5.42) |
| 8x8 `backlog-adp` | 15,990 / 13,711 (14.31 / 12.28) | 10,874 / 10,390 (9.74 / 9.25) | 14,955 / 13,860 (8.92 / 8.28) | 10,641 / 10,123 (6.36 / 6.01) |
| 8x8 `backlog-adp-refill` | 16,906 / 14,428 (15.13 / 12.93) | 11,523 / 10,925 (10.33 / 9.75) | 16,584 / 15,105 (9.89 / 9.03) | 12,044 / 10,992 (7.20 / 6.53) |
| 8x8 `backlog-owed` | 18,788 / 18,133 (16.80 / 16.31) | 12,526 / 12,588 (11.24 / 11.26) | 19,216 / 18,319 (11.45 / 10.99) | 12,740 / 12,506 (7.63 / 7.46) |

The changes take out 21 to 34 % of each window's refills.
(a) and (b) took out instructions and data cache refills, and (c) most of the instruction refills.
With (a) and (b) alone, the 1x1 `backlog` windows refilled more lines than before (7,661 / 7,415), their code having moved.

### What is left

- **At 100 MHz**:
  - at 1x1, the last AECP and SRP records, 13.95 to 15.14 ms;
  - at 8x8, the last ACMP record (11.30 / 10.72), arm A's ACMP command behind a full ring (10.44), and the last AECP and SRP records (19.50 to 22.47 ms).
- **With the CPU and its bus at 150 MHz**:
  - every composed row at 1x1 fits but section 10's three rows no clock moves;
  - at 8x8, the last AECP and SRP records still miss, 13.23 to 14.52 ms.
- **What the windows now run**:
  - the mailbox driver's record copies (`mbx_rx_take`, `mbx_tx_send`, `memcpy`, `memset`);
  - ACMP's core (`finish`, and `wire_put_be`'s 64-bit shifts through `__lshrdi3`);
  - lwSRP's receive (`rx_on_attr`, `parse_pass`).
  Instruction refills are still 4.9 to 11.3 ms of each window at 100 MHz.

The owner kept the product's clocks on 2026-10-29, the CPU at 50 MHz and its bus at 100 MHz; section 12 takes the firmware levers left at them, and the decision of 2026-10-30 moved the CPU to `sys` ([section 13](#the-split-cpu-on-sys-at-100-mhz)).

## 12. The remaining firmware levers at the present clock

The owner kept the split CPU and its bus at their clocks on 2026-10-29 ([decision](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6488028169)), the CPU at 50 MHz and its bus at 100 MHz, and the [assignment of the same day](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6489248781) took the firmware levers left on the record paths.
Every figure here is at a 100 MHz CPU clock, then a test clock behind the crossing and not the product's 50 MHz of that day, measured with section 11's profiling variant.
[Section 13](#the-split-cpu-on-sys-at-100-mhz) measures the rows at the product's clock, `sys` at 100 MHz.
No clock, cache geometry, admission, `ACMP_OWED_MAX`, scenario hold or RTL changed.

### The changes

- **`aecp_find` answers from an index** (`sw/firmware/ctrl/aecp/aecp_commands.c`).
  `aecp_init` builds it from the model's keys (`aecp_index`, `aecp.runs`): for each configuration and each descriptor type of IEEE 1722.1-2021 Table 7-1, where its descriptors start and how many there are, each at the position of its index.
  A lookup is the run's start plus the index.
  A model `aecp_image_load` built is one run per key.
  A key outside the indexed configurations (the first; every shipped model has one) or types, or placed any other way, is scanned for as before, so every model is found as it was.
  The firmware never changes a key after `aecp_init`.
  The self-test's cases that do now rebuild the index with the change, and the fixture's teardown fails any case that leaves `aecp_find` answering differently from a scan of the model.
- **The hot list is gated** (`sw/firmware/ctrl/test/ctrl_hot.py`).
  `plat/litex_vexii/ctrl_split_hot.txt` records section 11's order with the traces it came from.
  The script's list must be that one, entry for entry, and every entry must name a section of the linked image, read from its link map.
  `ctrl_srp_image.py` applies both rules to every split image it links, and the firmware self-test runs the gate's planted defects.
- **ACMP's 64-bit wire fields** are packed by the TSN stack's `wire_put_be` (`include/wire.h`).
  Its 64-bit shift by a variable count is a call to the compiler runtime's `__lshrdi3` for each byte.
  Packing in two 32-bit halves takes the call out, bit for bit.
  The stack is pinned (`ctrl_build.stack_pin` refuses any other tree), so this is a change to tsn-c-stack, drafted for that repository's own review and not in this branch.
  It is measured below with the pin moved in a scratch tree only.
  With it nothing calls `__lshrdi3`, so the runtime's hot-list entry went with the pin move: this branch's merge of it drops the entry from `plat/litex_vexii/ctrl_split_hot.txt` and from the link script's list, which `ctrl_hot.py` holds equal, and the image is refused while either keeps it.
- **The mailbox driver's record copies** were checked and left as they are.
  - A received record is copied once, from its ring into the loop's frame, a word at a time, and every module reads it there.
  - A transmitted record is built once and copied once into its ring, a word at a time when the frame starts on a word.
    In the traced windows only MAAP's frames start elsewhere: its transmit queue sits at an unaligned offset of the stack's `struct maap`, seven frames a window.
  - The other copies are the stack's (ACMP's owed queue copies a frame it built on the stack) and the SRP adapter's retry, which copies a record only after lwSRP refused it storage.
- **lwSRP's receive path** (`parse_pass`, `rx_on_attr` and the attribute lookups, with the helpers they call) takes 2.3 to 4.4 ms of each window that carries SRP records, 13 to 31 %.
  It is the largest single path there, but it holds no row.
  Without any of it, the missing rows' worst instances would still be 11.0 to 11.7 ms at 1x1 and 16.1 to 17.7 ms at 8x8 (10.1 to 10.7 and 16.1 to 17.2 with the stack's change).
  lwSRP is unchanged.

### The rows

Each cell is the worst instance over the four groups in ms, arm A / arm B, bold where it misses T_svc (10 ms).
"Before" is section 11's "after"; "with the stack's change" adds the tsn-c-stack draft to this branch.

| 1x1/1if: row | before | after | with the stack's change |
|---|---:|---:|---:|
| ACMP record, last | 6.99 / 7.20 | 6.62 / 6.76 | 6.06 / 6.37 |
| ADP record, last | 4.87 / 5.08 | 4.94 / 5.06 | 4.27 / 4.50 |
| MAAP record, last | 4.86 / 5.12 | 4.93 / 5.09 | 4.31 / 4.54 |
| AECP record, last | **13.95** / **14.62** | **13.45** / **14.37** | **12.95** / **13.44** |
| SRP record, last | **15.14** / **14.59** | **15.30** / **14.84** | **14.28** / **13.91** |
| AECP record, last, in the owed window | **64.20** / **64.19** | **64.19** / **64.22** | **64.16** / **64.07** |
| A response with 7 frames owed ahead of it | **62.92** / **62.91** | **62.90** / **62.94** | **62.90** / **62.88** |
| An ACMP command behind the owed input | **never** / **never** | **never** / **never** | **never** / **never** |
| An ACMP command behind a full ACMP ring | 5.34 / 5.38 | 5.44 / 5.40 | 4.89 / 4.86 |
| An ENTITY_AVAILABLE behind a full ADP ring | 3.59 / 3.88 | 3.63 / 3.86 | 3.18 / 3.42 |
| An event behind 15 others | 1.54 / 1.55 | 1.57 / 1.57 | 1.44 / 1.43 |
| ACMP, ADP, AECP, MAAP record, first | 1.37 to 1.43 | 1.40 to 1.44 | 1.27 to 1.32 |
| SRP record, first | 2.77 / 2.79 | 2.83 / 2.83 | 2.62 / 2.60 |

| 8x8/2if: row | before | after | with the stack's change |
|---|---:|---:|---:|
| ACMP record, last | **11.30** / **10.72** | **10.69** / **10.70** | **10.51** / **10.59** |
| ADP record, last | 8.70 / 8.18 | 8.13 / 8.14 | 8.01 / 8.06 |
| MAAP record, last | 8.69 / 8.17 | 8.12 / 8.13 | 8.00 / 8.04 |
| AECP record, last | **19.50** / **19.60** | **19.26** / **19.73** | **19.11** / **20.39** |
| SRP record, last | **22.47** / **20.94** | **21.76** / **21.07** | **21.30** / **20.86** |
| AECP record, last, in the owed window | **66.89** / **66.41** | **66.52** / **66.64** | **66.68** / **66.74** |
| A response with 7 frames owed ahead of it | **64.99** / **65.03** | **64.70** / **64.82** | **64.85** / **64.91** |
| An ACMP command behind the owed input | **never** / **never** | **never** / **never** | **never** / **never** |
| An ACMP command behind a full ACMP ring | **10.44** / 9.88 | 9.85 / 9.86 | 9.66 / 9.73 |
| An ENTITY_AVAILABLE behind a full ADP ring | 5.70 / 5.34 | 5.45 / 5.34 | 5.24 / 5.43 |
| An event behind 15 others | 2.74 / 2.68 | 2.65 / 2.66 | 2.61 / 2.61 |
| ACMP, ADP, AECP, MAAP record, first | 2.51 to 2.62 | 2.48 to 2.53 | 2.44 to 2.48 |
| SRP record, first | 5.60 / 5.42 | 5.36 / 5.35 | 5.27 / 5.29 |

The ENTITY_AVAILABLE behind the ADP ring with its bucket refilling, an observation, stays under 0.5 ms in every run.
Arm A's 8x8 ACMP command behind a full ring now fits.
Some rows moved the other way (the 1x1 last SRP record in arm A, the 8x8 last AECP record in arm B): code that moves changes which lines the fetch L1 holds.

### Instruction refills per window

The line refills of the work passes in each group's composed window, arm A / arm B, and their wait in ms.

| Window | before | after | with the stack's change |
|---|---:|---:|---:|
| 1x1 `backlog` | 5,559 / 5,654 (4.92 / 4.99) | 5,551 / 5,539 (4.90 / 4.90) | 5,471 / 5,473 (4.84 / 4.84) |
| 1x1 `backlog-adp` | 9,582 / 9,409 (8.58 / 8.35) | 10,053 / 9,766 (8.92 / 8.63) | 9,655 / 9,354 (8.53 / 8.27) |
| 1x1 `backlog-adp-refill` | 11,450 / 10,113 (10.24 / 8.98) | 11,698 / 10,463 (10.38 / 9.25) | 11,260 / 10,064 (9.95 / 8.90) |
| 1x1 `backlog-owed` | 11,340 / 11,555 (10.12 / 10.25) | 11,629 / 11,627 (10.32 / 10.28) | 11,362 / 11,284 (10.03 / 9.96) |
| 8x8 `backlog` | 9,063 / 9,148 (8.10 / 8.17) | 9,029 / 9,087 (8.04 / 8.08) | 8,985 / 9,111 (7.96 / 8.07) |
| 8x8 `backlog-adp` | 10,874 / 10,390 (9.74 / 9.25) | 10,686 / 10,380 (9.53 / 9.26) | 10,575 / 10,215 (9.40 / 9.03) |
| 8x8 `backlog-adp-refill` | 11,523 / 10,925 (10.33 / 9.75) | 11,626 / 10,906 (10.35 / 9.71) | 11,608 / 10,713 (10.31 / 9.48) |
| 8x8 `backlog-owed` | 12,526 / 12,588 (11.24 / 11.26) | 12,331 / 12,592 (11.01 / 11.25) | 12,427 / 12,474 (11.05 / 11.06) |

The levers took out instructions, 3 to 10 % of a window's with the stack's change, and no refills: each window refills within 5 % of before.

### What holds the rows

In each window still over T_svc, instruction refills wait 43 to 61 % of the window (7.1 to 9.6 ms) and a data cache line refill is outstanding for 8 to 19 % (1.0 to 3.9 ms).
By function, the largest are the memory primitives' copies and fills (`ctrl_mem`'s `forward` and `memset`, 1.2 to 1.6 ms each at 8x8, called most from ACMP's views and records and from the AECP command bodies), the mailbox driver (`mbx_rx_take` and `mbx_tx_send`, about 1.0 to 1.2 ms each), lwSRP's receive path (above) and ACMP's core.
None of them alone would bring a missing row within T_svc.

### What a larger fetch L1 would save, by the model

Section 11's model of the fetch L1 (64-byte lines, a miss on each committed PC whose line is not held) takes its size and ways as parameters here, with least recently used replacement.
It ran on committed-PC traces of every window, arm A, at both points, of this branch and with the stack's change.
At the product's 4 KiB direct-mapped geometry it reads 3 to 8 % fewer refills than the traces measured.
Each window's measured refill wait is scaled by the fraction of refills the model removes; nothing else in the window moves.
The worst window of each row that misses, in ms, bold where it would still miss:

| Row | Geometry now | 4 KiB 2-way | 4 KiB 4-way | 8 KiB 1-way | 8 KiB 2-way | 16 KiB 1-way | 16 KiB 2-way | 16 KiB 4-way |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1x1 AECP record, last | **13.46** | **13.16** | **13.14** | **11.85** | **10.98** | 9.93 | 8.96 | 8.75 |
| 1x1 SRP record, last | **15.34** | **14.98** | **14.97** | **13.42** | **12.30** | **11.11** | 9.91 | 9.58 |
| 8x8 ACMP record, last | **10.74** | **10.33** | **10.24** | 9.91 | 9.26 | 9.29 | 8.40 | 8.37 |
| 8x8 AECP record, last | **19.27** | **18.84** | **18.69** | **17.67** | **16.95** | **15.36** | **14.44** | **13.99** |
| 8x8 SRP record, last | **21.80** | **21.34** | **21.16** | **19.93** | **19.17** | **17.10** | **16.09** | **15.47** |
| 1x1 AECP record, last, with the stack's change | **12.96** | **12.87** | **12.81** | **11.13** | **10.32** | 9.34 | 8.34 | 8.23 |
| 1x1 SRP record, last, with the stack's change | **14.31** | **14.20** | **14.14** | **12.24** | **11.34** | **10.14** | 8.90 | 8.74 |
| 8x8 ACMP record, last, with the stack's change | **10.56** | 9.98 | 9.68 | 9.68 | 8.82 | 9.14 | 8.09 | 8.01 |
| 8x8 AECP record, last, with the stack's change | **19.12** | **18.70** | **18.38** | **17.49** | **16.41** | **15.41** | **14.29** | **13.96** |
| 8x8 SRP record, last, with the stack's change | **21.33** | **20.87** | **20.51** | **19.43** | **18.22** | **17.01** | **15.66** | **15.23** |

By the model, a 16 KiB two-way fetch L1 brings both 1x1 rows within T_svc, and 8 KiB direct-mapped the 8x8 last ACMP record.
At 8x8 no geometry up to 16 KiB four-way brings the last AECP or SRP record within T_svc: the instructions themselves, the data cache's refills and the mailbox's bus waits are left.
The geometry stays the owner's decision.

### What is left

- At 100 MHz the last AECP and SRP records still miss at both points, 12.95 to 15.30 ms at 1x1 and 19.11 to 21.76 ms at 8x8, and at 8x8 the last ACMP record, 10.51 to 10.70 ms.
- The stack's change reaches this branch only through tsn-c-stack's own review, then a pin move with the hot list's runtime entry removed.

## 13. The larger fetch L1 and the record mover

This section composes two lanes' text. In #894's passages (PR #902, merged into `dev-soft-core` with `07ed787e`'s tree) "the head" is #894's head and its figures that image's; the subsections marked (#895) state this branch's at the round each names. This branch's head is [the bound and the slice at 140 ms](#the-bound-and-the-slice-at-140-ms-895) and [THE TRANSMIT's figure at two interfaces](#the-transmits-figure-at-two-interfaces-895): its rows, statements and images are those.

The owner took three of section 12's open items on 2026-10-29 ([decision and assignment](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6492443864)):
- a 16 KiB two-way fetch L1 on the split hart;
- a firmware and bus-path round for the 8x8 rows: bulk copies and fills, a DMA for the mailbox driver's record transfers, and a change to lwSRP's receive path;
- the TSN stack's wire-halves change from section 12, measured staged as there.

Every figure in this section up to [At the Milan clock](#at-the-milan-clock-and-the-per-pass-share) is at a 100 MHz CPU clock with the bus at 100 MHz: section 11's profiling variant ran the split CPU at that clock (`CSB_CPU_HZ`), behind the generator's crossing, as a test clock.
That subsection has every row and every pass at the two clocks of its day, when the product clocked the split CPU from the Milan clock, 50 MHz, with its bus at 100 MHz.
The owner's decision of 2026-10-30 then put the CPU on `sys`, the bus clock, at 100 MHz, with no crossing, and [The split CPU on `sys`](#the-split-cpu-on-sys-at-100-mhz) has every row and pass there.

### The fetch L1

| Parameter | Value | Reason |
|---|---|---|
| Size | 16 KiB: 128 sets | The owner's decision; section 12's model put both 1x1 rows within the 10 ms T_svc then proposed at this size and ways |
| Ways | 2, least recently used | The pinned generator replaces by its pseudo-LRU, which at two ways is exact LRU |
| Line | 64 bytes | The generator's fixed line, as section 7 |
| Refills | One at a time, no prefetch | The generator's default, as section 7 |
| Region decode | Unchanged | Section 7's cover; only rom is executable |

`milan_soc.CTRL_FETCH_L1` holds it; `ctrl_cpu_args` hands it to the generator with the data cache and RV32M, and the all-fabric CPU keeps exactly `--xlen=32`.
`sw/builder/test_soc_options.py` restates the geometry and kills a larger and a smaller cache, a third way, one way, and the 4 KiB direct-mapped cache it replaces.

The owner amended [NFR-SCOUT-01](../reference/FR_NFR.md#34-fabric-scale-out-and-future-ports) for it on the same day.
It now requires one control hart: in the split placement it is RV32IM, with a 16 KiB two-way set-associative instruction cache (64-byte lines, LRU replacement, one refill at a time) and the coherent 8 KiB direct-mapped data cache (64-byte lines), coherent with the DMA port, with the mailbox, CSR and flash windows uncached; in the all-fabric placement it is RV32I and stays cacheless.
[The architecture](../ARCHITECTURE_HW_SW_SPLIT.md) repeats that wording.

**Out of context** (Vivado 2026.1, `AreaOptimized_high`, `xc7a100t-fgg484-2`), the split CPU and its firmware memory, the CPU clock and the bus at 10 ns, section 10's recipe:

| Split CPU | CPU WNS / WHS, ns | Bus WNS / WHS, ns | LUT | FF | The CPU's RAMB36 / RAMB18 | The CPU's tiles |
|---|---:|---:|---:|---:|---:|---:|
| 4 KiB direct-mapped fetch L1 (section 10) | +0.952 / +0.041 | +2.440 / +0.070 | 3,902 | 6,828 | 6 / 11 | 11.5 |
| 16 KiB two-way fetch L1 | +0.659 / +0.031 | +2.660 / +0.072 | 3,948 | 6,879 | 9 / 11 | 14.5 |

The route has no routing errors, and its worst CPU path is the generator's memory bridge into its read pipe (8.93 ns, 84 % route).
The cache's data takes four RAMB36 where the 4 KiB cache took one; its tags stay in the core's RAMB18.
That is CPU memory outside the 224 KB firmware allocation, so no image's plan changes with it.
[The area plan's ledger](MARK_II_AREA_PLAN.md) takes the 3 tiles: 124 after the conditional release, 2.5 over its 121.5-tile ceiling.

### The memory primitives

`plat/litex_vexii/ctrl_mem.c`'s aligned copy and fill now move eight words a turn, then the rest by its bits, a step each: four words, two, one, a halfword, a byte.
Before, they moved four words a turn and the rest in a word loop and a byte loop.
Most calls on the record paths fill or copy a few tens of aligned bytes, so a call's fixed instructions weigh as much as its words.
In the 8x8 windows `memset` runs 15 % fewer instructions and `forward` 6 % fewer; their time is mostly the data cache's refills, which no primitive removes.
The host suite's every-alignment tests cover each new step, and six planted defects are caught.

### The record mover

[`KL_mbx_dma`](../../hdl/milan/mailbox/KL_mbx_dma.sv) sits on the mailbox's host port between `KL_mbx_wb` and `KL_mbx` and masters the CPU's coherent DMA port.
It keeps that port's rule, one request and none until its answer, and holds the port for a CPU request from its issue to its answer, which `KL_mbx` gives one cycle after the request or, for a register read, two (#870, `dev-soft-core` `3ba76ae7`); its own requests are ring reads and writes, answered the cycle after.
Until round 30 it took a CPU request's answer to be the next cycle's, so at the merge of `0fb66211` the CPU's mailbox ID and CAPS reads were never answered and the firmware stopped at boot ("mailbox contract mismatch"); the mover's bench now answers register reads two cycles late (D11) and plants the one-cycle routing (`cpu-answer-one-cycle`).
- A receive move reads a chunk of ring words into a 16-word buffer, then writes it to memory as one AXI4 burst.
- A transmit move reads a burst from memory and writes each beat to the ring.
- A burst never crosses a 64-byte line.

It adds nothing to the mailbox contract:
- it moves the ring words the driver's loop moved, in ring order;
- a transmit word's lanes past the length are zero, and a receive move leaves memory past the length untouched;
- the header words, counters and doorbells stay the driver's;
- while a move runs it owns the port, and an access of the CPU's waits for it.

Its four control registers are a CSR bank of their own (`milan_soc.CTRL_MBX_DMA_REGISTERS`), pinned below the mailbox's.
The driver (`hal/mbx_dma.h`) writes three of them and polls the fourth: four register accesses a record instead of one uncached access a word.
The split image moves every received payload and every transmitted payload on a word with it; any other build keeps the word loops.

Its word count is formed in 13 bits, so every length the 12-bit field allows, 4093 to 4095 included, is its whole words; in 12 bits those three wrapped to none, and a receive held the host port.
Out of context at 10 ns, with the mailbox's recipe, it takes 396 LUTs, 700 FFs and no block RAM, with 4.775 ns of setup and 0.189 ns of hold slack; before the 13-bit sum it took 395 LUTs.
Its bench checks it against a driver's word loop written from the contract, with a model of `KL_mbx`'s port and an AXI4 memory that stalls and errs, at every length to 96 bytes, the largest frame and the field's largest lengths; 21 planted defects are caught.
The driver's own use of it, the split image's record-mover arm, has a host test over a register model of the mover ([`test_mbx_dma_driver.cpp`](../../sw/firmware/ctrl/test/test_mbx_dma_driver.cpp)).

The CPU budget harness puts the same mover in its own test SoC and observes `KL_mbx`'s side of it.
Each request holds its fields through its answer, as `KL_mbx_wb`'s do, so the harness's observer and grader are unchanged.
With it, the driver runs half its instructions: `mbx_tx_send` takes 0.40 to 0.45 ms of an 8x8 window where it took 0.98 to 1.03, and `mbx_rx_take` 0.65 to 0.71 where it took 0.85 to 0.93.
What `mbx_rx_take` keeps is its poll and the data cache's refills of the frame the mover wrote.

### lwSRP's receive path, as a change to lwSRP

Two exact changes, drafted for lwSRP's own review and measured staged; the parent's pin stays:
- `mrp_reclaim` walks a port's attributes only after one was created or changed to a reclaimable state since the last walk, and frees the same attributes at the same calls.
  The SRP adapter calls it after every receive, and each call walked the whole list: 0.68 to 0.75 ms of an 8x8 SRP window, mostly data-cache refills, 0.18 ms with the change.
- `parse_pass` clears a decoded value only on the pass that delivers it; the validation pass cleared 64 bytes an attribute for nothing.

The adapter needs no change: its reclaim flag still saves the call.
Since #665's ruling of 2026-11-20 (item 3) the adapter owes its reclaim by the first change's rule itself, lwSRP's pin unchanged: lwSRP reports every Applicant and Registrar change to its observer but an attribute's creation, and a receive's created attributes are the room for attributes it took from the pool, so the adapter calls `mrp_reclaim` only where it frees an attribute.
At 8x8/1if, valid-destinations' `srp-talker-held` walked MSRP's attributes in every poll after its records and builds, about 3,000 cycles a walk and 3,840 at most (`item.reclaim`), the walk's mean flat from 5 s to its end, so no attribute was freed then.
Moving the pin is the gitlink and `ctrl_arms.LWSRP_REV` together.

### The rows

Each cell is the worst instance over the four groups in ms, arm A / arm B, bold over its own bound at the approved budget ([3.4.1](../reference/FR_NFR.md#341-control-service-budget-and-normative-timing)): min(T_svc = 20 ms, the family's ceiling), so 18 ms for the SRP rows and 20 ms for every other.
These are the figures round 8 published, graded then against the 10 ms proposed.
"Before" is section 12's "after"; "with the stack's change" adds section 12's TSN stack draft to it.
"After" is this branch: the fetch L1, the primitives and the mover.
"After, with both changes" adds the TSN stack draft and the lwSRP draft, staged.
"The fetch L1 alone" is section 12's firmware on the new CPU.

| 1x1/1if: row | before | with the stack's change | the fetch L1 alone | after | after, with both changes |
|---|---:|---:|---:|---:|---:|
| ACMP record, last | 6.62 / 6.76 | 6.06 / 6.37 | 5.66 / 5.43 | 5.09 / 5.02 | 4.41 / 4.55 |
| ADP record, last | 4.94 / 5.06 | 4.27 / 4.50 | 4.02 / 3.88 | 3.77 / 3.56 | 3.22 / 3.24 |
| MAAP record, last | 4.93 / 5.09 | 4.31 / 4.54 | 4.06 / 3.92 | 3.81 / 3.60 | 3.25 / 3.27 |
| AECP record, last | 13.45 / 14.37 | 12.95 / 13.44 | 10.52 / 10.42 | 9.56 / 9.93 | 8.64 / 9.00 |
| SRP record, last | 15.30 / 14.84 | 14.28 / 13.91 | 11.03 / 10.71 | 10.41 / 9.91 | 9.11 / 9.26 |
| AECP record, last, in the owed window | **64.19** / **64.22** | **64.16** / **64.07** | **62.72** / **62.68** | **62.40** / **62.32** | **62.25** / **62.36** |
| A response with 7 frames owed ahead of it | **62.90** / **62.94** | **62.90** / **62.88** | **61.92** / **61.89** | **61.70** / **61.64** | **61.60** / **61.68** |
| An ACMP command behind the owed input | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** |
| An ACMP command behind a full ACMP ring | 5.44 / 5.40 | 4.89 / 4.86 | 4.19 / 4.14 | 3.91 / 3.69 | 3.44 / 3.44 |
| An ENTITY_AVAILABLE behind a full ADP ring | 3.63 / 3.86 | 3.18 / 3.42 | 3.04 / 2.97 | 2.88 / 2.72 | 2.46 / 2.48 |
| An event behind 15 others | 1.57 / 1.57 | 1.44 / 1.43 | 1.27 / 1.26 | 1.22 / 1.17 | 1.10 / 1.10 |

| 8x8/2if: row | before | with the stack's change | the fetch L1 alone | after | after, with both changes |
|---|---:|---:|---:|---:|---:|
| ACMP record, last | 10.69 / 10.70 | 10.51 / 10.59 | 9.10 / 9.10 | 8.51 / 8.94 | 8.62 / 8.28 |
| ADP record, last | 8.13 / 8.14 | 8.01 / 8.06 | 6.91 / 6.91 | 6.68 / 6.86 | 6.64 / 6.52 |
| MAAP record, last | 8.12 / 8.13 | 8.00 / 8.04 | 6.89 / 6.89 | 6.66 / 6.84 | 6.63 / 6.50 |
| AECP record, last | 19.26 / 19.73 | 19.11 / **20.39** | 15.88 / 16.16 | 14.92 / 15.89 | 14.47 / 15.22 |
| SRP record, last | **21.76** / **21.07** | **21.30** / **20.86** | 16.89 / 16.64 | 16.30 / 16.39 | 15.81 / 15.19 |
| AECP record, last, in the owed window | **66.52** / **66.64** | **66.68** / **66.74** | **65.13** / **65.15** | **64.66** / **64.79** | **64.79** / **64.68** |
| A response with 7 frames owed ahead of it | **64.70** / **64.82** | **64.85** / **64.91** | **63.76** / **63.78** | **63.44** / **63.51** | **63.78** / **63.42** |
| An ACMP command behind the owed input | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** |
| An ACMP command behind a full ACMP ring | 9.85 / 9.86 | 9.66 / 9.73 | 8.42 / 8.42 | 7.87 / 8.29 | 7.98 / 7.63 |
| An ENTITY_AVAILABLE behind a full ADP ring | 5.45 / 5.34 | 5.24 / 5.43 | 4.52 / 4.42 | 4.23 / 4.32 | 4.24 / 4.38 |
| An event behind 15 others | 2.65 / 2.66 | 2.61 / 2.61 | 2.19 / 2.19 | 2.15 / 2.20 | 2.15 / 2.12 |

The first records fit everywhere.
After this branch's changes every row the CPU decides fits its bound, at both points, with the drafts staged or not: at 8x8 the last AECP record takes at most 15.89 ms against 20, and the last SRP record at most 16.39 ms against 18.
Only the three rows the egress hold and `ACMP_OWED_MAX` decide miss ([What is left](#what-is-left)).

Behaviour is unchanged apart from timing, group by group, by section 12's comparison:
- this branch against the fetch L1 alone is identical in every part, at both points and arms;
- the fetch L1 alone against section 12's head differs only in MAAP's clock-seeded addresses at 1x1, as section 12 found;
- with both changes, the only other difference is the cross-channel SEQ of four transmit records in one 8x8 run, which follows the sends' timing; every egress frame is identical.

### At the approved budget

The owner approved T_svc = 20 ms on 2026-10-29 and kept 8x8 in the split's scope ([decision](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6495692075)).
NFR-SCOUT-03 still requires every numeric normative timeout to hold with margin, so each path is graded against min(T_svc, its family's ceiling), and the CPU budget harness grades so (`grade.budget_ms`).
Every composed row was measured again at the branch's head, at the 100 MHz test clock, at both points, in both arms, with the two drafts staged and without them, as above.
Every group log and every linked image is byte-identical to the legs above: the firmware, the RTL and what the harness observes are unchanged, and only the grading moved.

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, last | 20 | 5.09 / 5.02 | 4.41 / 4.55 | 8.51 / 8.94 | 8.62 / 8.28 |
| ADP record, last | 20 | 3.77 / 3.56 | 3.22 / 3.24 | 6.68 / 6.86 | 6.64 / 6.52 |
| MAAP record, last | 20 | 3.81 / 3.60 | 3.25 / 3.27 | 6.66 / 6.84 | 6.63 / 6.50 |
| AECP record, last | 20 | 9.56 / 9.93 | 8.64 / 9.00 | 14.92 / 15.89 | 14.47 / 15.22 |
| SRP record, last | 18 | 10.41 / 9.91 | 9.11 / 9.26 | 16.30 / 16.39 | 15.81 / 15.19 |
| An ACMP command behind a full ACMP ring | 20 | 3.91 / 3.69 | 3.44 / 3.44 | 7.87 / 8.29 | 7.98 / 7.63 |
| An ENTITY_AVAILABLE behind a full ADP ring | 20 | 2.88 / 2.72 | 2.46 / 2.48 | 4.23 / 4.32 | 4.24 / 4.38 |
| An event behind 15 others | 20 | 1.22 / 1.17 | 1.10 / 1.10 | 2.15 / 2.20 | 2.15 / 2.12 |
| AECP record, last, in the owed window | 20 | **62.40** / **62.32** | **62.25** / **62.36** | **64.66** / **64.79** | **64.79** / **64.68** |
| A response with 7 frames owed ahead of it | 20 | **61.70** / **61.64** | **61.60** / **61.68** | **63.44** / **63.51** | **63.78** / **63.42** |
| An ACMP command behind the owed input | 20 | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** |

At the 100 MHz test clock every row the CPU decides fits, at both points, in both arms, with the drafts staged or not.
The tightest is the 8x8 last SRP record: 1.61 ms under its 18 ms bound without the drafts, and 2.19 ms with them.
The 8x8 last AECP record keeps 4.11 ms without them and 4.78 ms with them.
The three bold rows are the egress's, at every clock and with every lever: the 60 ms egress hold sets the owed window's AECP record and the response with 7 frames owed ahead of it, and `ACMP_OWED_MAX` drops the command behind the owed input.

### With contract 2.3's face writer

This branch merged `dev-soft-core` `f4c9ad4f`, with lane S1's [PR #795](https://github.com/kebag-logic/milan-fpga/pull/795): contract 2.3's face block, the port census and the AECP owner's face writer (#665).
The image now commits the AECP owner's settings through the face block.
The CPU budget harness acknowledges each commit at the contract's bound, `FACE_ACK_CYCLES` bus cycles after `fw_send_o` rises ([the test SoC](../../tb/verilator/ctrl_service_budget/README.md#the-test-soc)).
The record mover, the fetch L1, the bulk primitives and the hot list stay as above.
The hot list lost one entry, the size fixture's `a_stream`, which the face's port replaced ([section 11](#11-the-firmwares-work-on-the-record-paths)).
The CPU's netlist is unchanged.
Every composed row was measured again at the merge, at the 100 MHz test clock, at both points, in both arms, with the two drafts staged and without them, graded as above:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, last | 20 | 5.51 / 5.30 | 4.60 / 4.76 | 8.79 / 8.82 | 8.30 / 8.12 |
| ADP record, last | 20 | 3.93 / 3.77 | 3.28 / 3.41 | 6.67 / 6.69 | 6.31 / 6.33 |
| MAAP record, last | 20 | 3.97 / 3.81 | 3.26 / 3.44 | 6.65 / 6.68 | 6.29 / 6.32 |
| AECP record, last | 20 | 10.25 / 10.43 | 9.36 / 9.98 | 15.10 / 15.84 | 13.74 / 14.61 |
| SRP record, last | 18 | 10.53 / 10.40 | 9.97 / 10.19 | 16.95 / 16.32 | 15.60 / 15.40 |
| An ACMP command behind a full ACMP ring | 20 | 4.07 / 4.04 | 3.64 / 3.70 | 8.13 / 8.15 | 7.64 / 7.45 |
| An ENTITY_AVAILABLE behind a full ADP ring | 20 | 3.02 / 2.87 | 2.58 / 2.60 | 4.13 / 4.32 | 3.33 / 4.03 |
| An event behind 15 others | 20 | 1.24 / 1.23 | 1.14 / 1.15 | 2.09 / 2.10 | 2.01 / 2.02 |
| AECP record, last, in the owed window | 20 | **62.81** / **62.90** | **62.84** / **62.83** | **65.03** / **64.94** | **65.02** / **65.09** |
| A response with 7 frames owed ahead of it | 20 | **61.99** / **62.06** | **62.01** / **62.00** | **63.70** / **63.64** | **63.69** / **63.74** |
| An ACMP command behind the owed input | 20 | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** |

At the 100 MHz test clock every row the CPU decides still fits, at both points, in both arms, with the drafts staged or not.
The tightest is the 8x8 last SRP record: 1.05 ms under its 18 ms bound without the drafts, 0.56 ms less than before the merge, and 2.40 ms with them.
The 8x8 last AECP record keeps 4.16 ms without the drafts and 5.39 ms with them.
At 1x1 every such row keeps at least 7.47 ms: the last SRP record takes 10.53 ms against 18.
The first records take at most 5.12 ms, and the refilling bucket's row at most 0.23 ms.
The three bold rows are the egress's, as before.

No row here answers IN_PROGRESS.
Each commit is acknowledged within the contract's bound, so no change of face state waits.
The 12 ms bound FR_NFR 3.4.1 gives a command answered IN_PROGRESS has no measured row on the CPU.

### Instruction refills per window

The line refills of the work passes overlapping each group's composed window, with their wait, in ms, arm A / arm B:

| Window | before | the fetch L1 alone | after | after, with both changes |
|---|---:|---:|---:|---:|
| 1x1 `backlog` | 5,551 (4.90) / 5,539 (4.90) | 1,514 (1.34) / 1,497 (1.33) | 1,493 (1.32) / 1,488 (1.32) | 1,539 (1.36) / 1,529 (1.36) |
| 1x1 `backlog-adp` | 10,053 (8.92) / 9,766 (8.63) | 4,100 (3.63) / 3,877 (3.43) | 4,203 (3.71) / 4,176 (3.69) | 3,734 (3.30) / 3,697 (3.28) |
| 1x1 `backlog-adp-refill` | 11,698 (10.38) / 10,463 (9.25) | 4,216 (3.73) / 3,865 (3.42) | 4,488 (3.97) / 4,121 (3.64) | 3,995 (3.53) / 3,714 (3.29) |
| 1x1 `backlog-owed` | 11,629 (10.32) / 11,627 (10.28) | 3,856 (3.42) / 3,791 (3.36) | 4,049 (3.57) / 4,052 (3.58) | 3,642 (3.21) / 3,616 (3.22) |
| 8x8 `backlog` | 9,029 (8.04) / 9,087 (8.08) | 3,620 (3.27) / 3,569 (3.22) | 3,922 (3.48) / 3,936 (3.49) | 3,972 (3.55) / 4,021 (3.59) |
| 8x8 `backlog-adp` | 10,686 (9.53) / 10,380 (9.26) | 4,124 (3.73) / 4,000 (3.62) | 4,464 (4.01) / 4,376 (3.89) | 4,409 (3.96) / 4,473 (4.00) |
| 8x8 `backlog-adp-refill` | 11,626 (10.35) / 10,906 (9.71) | 4,314 (3.90) / 4,018 (3.63) | 4,642 (4.18) / 4,383 (3.90) | 4,522 (4.06) / 4,409 (3.94) |
| 8x8 `backlog-owed` | 12,331 (11.01) / 12,592 (11.25) | 3,847 (3.49) / 3,770 (3.42) | 4,170 (3.75) / 4,195 (3.73) | 4,002 (3.61) / 4,244 (3.79) |

The fetch L1 takes 60 to 70 % of the refills out of every window.
Section 12's model had predicted the refill count well, but not the rows: measured, they came out 0.8 to 1.6 ms above its figures, because the rest of each window did not stay as the model held it.

### What holds the 8x8 rows

With both changes, each 8x8 window whose last AECP or SRP record took 13.2 to 15.8 ms runs 266,000 to 311,000 instructions.
It waits on instruction refills for 3.0 to 4.0 ms and has a data-cache refill outstanding for 2.5 to 3.7 ms.
By module family it is spread: lwSRP 2.4 to 3.5 ms, ACMP's core 2.3 to 2.6, the memory primitives 2.0 to 2.5, AECP 1.1 to 2.0, the SRP adapter 1.4 to 2.0, the mailbox driver 1.3 to 1.7.
No single function holds 1.3 ms.
The levers this page has named are taken; what is left is the work itself at the composed 8x8 load.

### At the Milan clock, and the per-pass share

This subsection is the record of 2026-10-29, before the [owner's decision of 2026-10-30](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6514866239): the product clocked the split CPU from the Milan clock, 50 MHz, with its bus at 100 MHz (`cpu_clk` from `ClockSignal("milan")`; `milan_clk_hz` in both ax7101 configurations, which the builder holds to the bare-metal build contract's clock).
The figures above in this section, and in sections 11 and 12, are at a 100 MHz CPU clock, or 150 MHz where section 11 says so: test clocks, not that day's product ([#665 correction](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6508196970)).
The owner's decisions of 2026-10-29, no clock increase and T_svc = 20 ms, were taken on those figures, and that decision of 2026-10-30 answered the clock question again.

The CPU budget harness then ran the split CPU at the Milan clock by default, and any other CPU clock only as a labelled option.
Every composed row was measured at both clocks, at both points, in both arms, with the two drafts staged and without them, graded as above.
The images are byte-identical to the merge's legs above, the CPU's netlist is the same, and at 100 MHz every probe's CPU cycles at 1x1 arm A equal those legs'.
The mover's word count now takes the length field's 4093 to 4095 without a wrap; no record has such a length, and the rows do not move.

With the CPU at that day's product clock, the Milan clock, 50 MHz, and the bus at 100 MHz (ms, arm A / arm B, bold over the row's own bound):

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, last | 20 | 8.65 / 8.90 | 7.64 / 7.46 | 14.37 / 14.72 | 13.79 / 13.80 |
| ADP record, last | 20 | 6.08 / 6.38 | 5.51 / 5.36 | 11.20 / 11.23 | 10.59 / 10.61 |
| MAAP record, last | 20 | 6.11 / 6.42 | 5.50 / 5.34 | 11.19 / 11.21 | 10.57 / 10.59 |
| AECP record, last | 20 | 15.95 / 17.05 | 14.87 / 15.76 | **25.02** / **25.61** | **24.02** / **24.11** |
| SRP record, last | 18 | 17.81 / 17.02 | 16.34 / 16.26 | **28.25** / **27.25** | **25.66** / **25.45** |
| An ACMP command behind a full ACMP ring | 20 | 6.83 / 6.78 | 6.01 / 6.09 | 13.57 / 13.60 | 12.71 / 12.72 |
| An ENTITY_AVAILABLE behind a full ADP ring | 20 | 4.55 / 4.88 | 4.38 / 4.26 | 7.63 / 7.87 | 7.32 / 7.23 |
| An event behind 15 others | 20 | 2.06 / 2.06 | 1.88 / 1.89 | 3.63 / 3.64 | 3.46 / 3.48 |
| AECP record, last, in the owed window | 20 | **64.73** / **64.67** | **64.66** / **64.65** | **68.53** / **68.46** | **68.71** / **68.75** |
| A response with 7 frames owed ahead of it | 20 | **63.41** / **63.33** | **63.35** / **63.33** | **66.26** / **66.20** | **66.41** / **66.45** |
| An ACMP command behind the owed input | 20 | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** |

With the CPU at that day's labelled 100 MHz option, behind the crossing, and the bus at 100 MHz, the same legs as the merge's above:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, last | 20 | 5.51 / 5.30 | 4.60 / 4.76 | 8.79 / 8.82 | 8.30 / 8.12 |
| ADP record, last | 20 | 3.93 / 3.77 | 3.28 / 3.41 | 6.67 / 6.69 | 6.31 / 6.33 |
| MAAP record, last | 20 | 3.97 / 3.81 | 3.26 / 3.44 | 6.65 / 6.68 | 6.29 / 6.32 |
| AECP record, last | 20 | 10.25 / 10.43 | 9.36 / 9.98 | 15.10 / 15.84 | 13.74 / 14.61 |
| SRP record, last | 18 | 10.53 / 10.40 | 9.97 / 10.19 | 16.95 / 16.32 | 15.60 / 15.40 |
| An ACMP command behind a full ACMP ring | 20 | 4.07 / 4.04 | 3.64 / 3.70 | 8.13 / 8.15 | 7.64 / 7.45 |
| An ENTITY_AVAILABLE behind a full ADP ring | 20 | 3.02 / 2.87 | 2.58 / 2.60 | 4.13 / 4.32 | 3.33 / 4.03 |
| An event behind 15 others | 20 | 1.24 / 1.23 | 1.14 / 1.15 | 2.09 / 2.10 | 2.01 / 2.02 |
| AECP record, last, in the owed window | 20 | **62.81** / **62.90** | **62.84** / **62.83** | **65.03** / **64.94** | **65.02** / **65.09** |
| A response with 7 frames owed ahead of it | 20 | **61.99** / **62.06** | **62.01** / **62.00** | **63.70** / **63.64** | **63.69** / **63.74** |
| An ACMP command behind the owed input | 20 | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** |

At that day's 50 MHz:
- **At 1x1/1if every row the CPU decides fits**, in both arms, with the drafts staged or not.
  The tightest is the last SRP record, 17.81 ms against 18; the last AECP record takes at most 17.05 ms.
- **At 8x8/2if the last AECP record misses its bound**: 25.02 to 25.61 ms against 20, and 24.02 to 24.11 with both drafts.
- **At 8x8/2if the last SRP record misses its bound**: 27.25 to 28.25 ms against 18, and 25.45 to 25.66 with both drafts.
- Every other row the CPU decides fits at 8x8; the tightest of them is the last ACMP record, at most 14.72 ms against 20.

At the 100 MHz option every row the CPU decides fits at both points, as above.
The three egress-held rows miss at both clocks, as before.

**The per-pass share.**
A pass is the only opportunity to take an input, and the deepest admitted wait is seven owed frames, answered in pass 8 after the room returns, so nine passes must fit the smallest bound every input shares (`ctrl_loop.h`, THE SHARE).
That bound is SRP's 18 ms, so the share is 2.0 ms of CPU time: 100,000 CPU cycles at 50 MHz and 200,000 at 100 MHz.
The harness holds every work pass of every group to it, apart from the rows (`share.py`, `grade.pass_share`), and a pass over it fails the run unless `--record-share-findings` records it.

Each group's work passes against the share, over the four groups' runs (arm A / arm B: the passes over it of the passes run, and the longest pass in ms, bold where any is over):

| CPU clock | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|
| 50 MHz (that day's product) | 0 of 1273, 1.89 / 0 of 1245, 1.89 | 0 of 1264, 1.71 / 0 of 1246, 1.72 | **32 of 1310, 3.46** / **30 of 1286, 3.47** | **24 of 1307, 3.28** / **23 of 1285, 3.30** |
| 100 MHz (option) | 0 of 1272, 1.14 / 0 of 1248, 1.14 | 0 of 1273, 1.04 / 0 of 1249, 1.06 | **1 of 1311, 2.29** / **2 of 1284, 2.30** | **1 of 1332, 2.20** / **1 of 1298, 2.20** |

- **At 1x1/1if every pass fits the share at both clocks**: the longest is 1.89 ms at 50 MHz.
- **At 8x8/2if, at 50 MHz, 23 to 32 of each run's passes are over it**, in two kinds:
  - in every group, three passes before any load, at about 172, 368 and 568 ms of the run: 101,111 to 120,378 cycles, 2.02 to 2.41 ms; lwSRP's MRP work for the two interfaces is about half of each (`mrp_mad`, 59,778 of the 119,836 cycles of the one the experiment below shows);
  - in every composed window, up to six of its first passes: 100,328 to 173,282 cycles, 2.01 to 3.47 ms, whose largest modules are the memory primitives, ACMP's core, lwSRP and the SRP adapter.
- **At 8x8/2if, at 100 MHz, one or two passes are over it**: the `backlog` window's first, 2.29 to 2.30 ms, and 2.20 ms with both drafts.

**A split by the loop's own constant does not bring them within it.**
In a labelled experiment, not on this branch, `CTRL_LOOP_RX_PER_PASS` took one record of a channel a pass instead of two (owner decision D4(b) set two), at 8x8/2if, arm A, without the drafts:

| 8x8/2if, arm A, without the drafts | Bound, ms | CPU 50 MHz (that day's product): two records a pass (the branch) | one (the experiment) | CPU 100 MHz (option): two | one |
|---|---:|---:|---:|---:|---:|
| ACMP record, last | 20 | 14.37 | 19.25 | 8.79 | 11.79 |
| ADP record, last | 20 | 11.20 | 13.99 | 6.67 | 8.32 |
| MAAP record, last | 20 | 11.19 | 12.64 | 6.65 | 7.50 |
| AECP record, last | 20 | **25.02** | **22.84** | 15.10 | 14.11 |
| SRP record, last | 18 | **28.25** | **34.87** | 16.95 | **20.86** |
| An ACMP command behind a full ACMP ring | 20 | 13.57 | 17.69 | 8.13 | 10.42 |
| An ENTITY_AVAILABLE behind a full ADP ring | 20 | 7.63 | 11.69 | 4.13 | 7.29 |
| An event behind 15 others | 20 | 3.63 | 3.02 | 2.09 | 1.77 |
| Work passes over the 2.0 ms share | 2.0 | **32 of 1310, longest 3.46 ms** | **18 of 1380, longest 2.84 ms** | **1 of 1311, longest 2.29 ms** | 0 of 1380, longest 1.67 ms |

At 50 MHz it shortens the composed windows' longest pass but leaves the passes before any load as they were, and it lengthens the last SRP and ACMP records, which take twice as many passes.
At 100 MHz every pass then fits the share, and the last SRP record misses its 18 ms bound.
No figure of records a pass serves both the share and the rows at 8x8, so the branch keeps two.
The passes before any load are lwSRP's MRP work, which a record count does not reach.
So at that day's clock the 8x8 last AECP and SRP records and the 8x8 passes missed, and the owner decided the split CPU's clock on 2026-10-30 ([below](#the-split-cpu-on-sys-at-100-mhz)).

### The split CPU on `sys` at 100 MHz

The [owner's decision of 2026-10-30](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6514866239) moved the split CPU from the Milan clock to `sys`, the 100 MHz bus clock the mailbox, its record mover and the firmware memory run on.
`milan_soc.CTRL_CPU_CD` names that domain, and `MilanSoC` refuses any other for the split placement, the Milan clock among them.
The all-fabric CPU, the Milan datapath clock, the PHC, the media grids and every `MILAN_CLK_FREQ_HZ` derivation do not change.

The memory crossing is removed, not kept degenerate.
With the CPU on the bus's own clock the generator's `with_cpu_clk` is off and `cross_cpu_memory_ports` leaves the CPU alone, so no `StreamFifoCC` or `cpu_clk` port is built: a crossing between one clock's edges would cost its cycles and its area for nothing.
Every CPU-clock constant comes from the CPU's own clock: the mailbox's millisecond tick from `sys`, the loop's share as 200,000 CPU cycles, and the harness's `cpu_hz` from `MilanSoC.cpu_clk_freq`.
The CPU budget harness and the split boot simulation both build through `ctrl_cpu_cd` and refuse a CPU with a clock of its own; a CPU budget build that records its CPU anywhere else is refused, built or reused.

Out of context, the product split CPU netlist on `sys` (`VexiiRiscvLitex_7ee512a1cb1c336731b7f28188c9814f`) with `rom` and `sram` built from the 1x1 image, its LiteDRAM port brought out to pins, routed at 10 ns with the method of section 9:

| Split CPU | WNS / WHS, ns | LUT | FF | The CPU's RAMB36 / RAMB18 | The CPU's tiles | Route |
|---|---:|---:|---:|---:|---:|---|
| 16 KiB two-way fetch L1, behind the crossing at 100 MHz ([above](#the-fetch-l1)) | CPU +0.659 / +0.031, bus +2.660 / +0.072 | 3,948 | 6,879 | 9 / 11 | 14.5 | no routing error |
| 16 KiB two-way fetch L1, on `sys` at 100 MHz | +1.605 / +0.070 | 3,543 | 5,643 | 6 / 7 | 9.5 | no routing error |

Without the crossing the CPU is 405 LUTs, 1,236 FFs and 5 tiles smaller.
Its worst path runs from the generator's peripheral bridge into the interrupt controller's gateways, 8.015 ns, 76 % route.
Out of context, with nothing else on the device, this is an upper bound; the routed split image is lane S9's.

Every composed row was measured on the merged head, with the CPU on `sys` at 100 MHz and the bus on the same clock, at both points, in both arms, with the two drafts staged and without them, graded against min(T_svc, its family's ceiling) with T_svc = 20 ms (ms, arm A / arm B, bold over the row's own bound):

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, last | 20 | 5.16 / 5.06 | 4.34 / 4.52 | 7.76 / 7.98 | 7.42 / 7.30 |
| ADP record, last | 20 | 3.65 / 3.59 | 3.18 / 3.22 | 5.81 / 5.85 | 5.26 / 5.08 |
| MAAP record, last | 20 | 3.68 / 3.63 | 3.22 / 3.26 | 5.80 / 5.84 | 5.30 / 5.12 |
| AECP record, last | 20 | 9.67 / 10.02 | 8.72 / 9.48 | 14.41 / 15.16 | 13.79 / 14.05 |
| SRP record, last | 18 | 9.95 / 10.00 | 9.49 / 9.68 | 15.88 / 15.96 | 14.84 / 14.81 |
| An ACMP command behind a full ACMP ring | 20 | 3.45 / 3.47 | 3.03 / 3.11 | 6.51 / 6.73 | 6.19 / 6.21 |
| An ENTITY_AVAILABLE behind a full ADP ring | 20 | 2.73 / 2.74 | 2.42 / 2.45 | 3.53 / 4.19 | 3.95 / 4.11 |
| An event behind 15 others | 20 | 0.88 / 0.89 | 0.78 / 0.80 | 1.44 / 1.45 | 1.35 / 1.35 |
| AECP record, last, in the owed window | 20 | **62.66** / **62.73** | **62.75** / **62.77** | **64.99** / **64.95** | **64.94** / **65.01** |
| A response with 7 frames owed ahead of it | 20 | **62.07** / **61.93** | **61.94** / **61.95** | **63.68** / **63.93** | **63.91** / **63.68** |
| An ACMP command behind the owed input | 20 | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** |

Every row the CPU decides fits, at both points, in both arms, with the drafts staged or not.
The tightest is the 8x8 last SRP record, 15.96 ms against 18, 14.84 with both drafts; the 8x8 last AECP record takes at most 15.16 ms against 20.
At 1x1 they take 10.00 and 10.02 ms.
The three egress-held rows miss as before: they hold the egress for 60 ms, and stay with [tsn-c-stack #26](https://github.com/kebag-logic/tsn-c-stack/issues/26).

The per-pass share, 2.0 ms, 200,000 CPU cycles: the passes over it of the work passes run over the four backlog groups, and the longest in ms (arm A / arm B):

| 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---:|---:|---:|---:|
| 0 of 1277, 1.07 / 0 of 1250, 1.07 | 0 of 1279, 0.98 / 0 of 1250, 0.98 | 0 of 1319, 1.97 / 0 of 1286, 1.92 | 0 of 1310, 1.77 / 0 of 1302, 1.77 |

No pass is over the share in any leg, nor in any of the harness's other groups, which arm A also ran at both points.
Over every group the longest at 8x8 is 1.97 ms, at 1x1 1.21 ms.

**The pass that was over it.**
On the merged head before this change one 8x8 pass was over the share in each arm, 2.21 and 2.22 ms, in the `backlog` window, and in no other window.
It was the pass that took the row's own LINK event: SRP's `reset_interface` destroyed the interface's participants and built new ones in the event, about 110,000 CPU cycles at 8x8 of the 200,000.
The count of events a pass takes is not what sets it: at six events a pass that pass was 2.207 ms, and at four 2.108 ms, the LINK event arriving in a later pass with the same work (labelled experiments, not on this branch).
So a link change now takes two passes (`srp_bounds.h`): the pass that takes it withdraws and destroys, the next pass's poll builds, and SRP's receive waits until then, so no record meets an interface with no participants and neither pass also runs an SRP record.
Any number of link edges in a pass builds once, which a pass of eight used to do eight times.

**The other groups.**
Three things the composed rows do not reach showed only when every group ran at 100 MHz.
The flash window was cacheable in the test SoC, for the hybrid-XIP arm, so the saved-state store read flash through the data cache, which the product never does: its read and its buffer met at one cache index, and one pass in each save took 12.4 ms at 8x8 and 4.1 ms at 1x1 (a labelled control restores it).
The window is now the product's in every arm but hybrid-XIP's, and a build with another is refused.
An AECP group sent its next frame when the last settled, so at 100 MHz it outran the channel's refill of one frame every 5 ms, and the filter refused the frames past its burst; each frame now waits that period.
And through the product's uncached window a read of the store's whole page takes 1.40 ms, which with lwSRP's periodic work in the same tick put an 8x8 pass at 2.26 ms.
The store's blank check and verify now read back 128 bytes a step (`NVM_READ_BYTES`), so a save's read-back takes twice as many ticks: at 8x8 the blank check and the verify are 2.08 s of ticks, 1.04 s before, and a save there is 4,697.1 ms from the change to durable on a flash with no busy time (measured at that head on 2026-11-02, [below](#a-save-in-a-composed-window-and-both-links-at-once)).
The owner's 0.5 s ([#823](https://github.com/kebag-logic/milan-fpga/issues/823)) is the append-only design's, not this image's.

**The hybrid-XIP arm's two windows.**
At the CPU's old 50 MHz, the 1x1, 4 KiB arm's `backlog-adp` and `backlog-adp-refill` were refused: the fifteen grandmaster changes arrive 8 bus cycles apart and the source coalesces while its record waits, so with k records held only 16 - k + 1 commit, and those windows opened with 4 or 5 records held.
That was the window's definition, not the firmware's defect: it named a population only a drained ring can take, and waited a fixed time for one.
Every backlog window now opens on a drained ring (`scenario.OPEN_WINDOW`), its table gives the records held at its opening, and a refusal names them.
At 100 MHz all four windows take their fifteen, with no record held, so that arm's composed maximum covers all four ([the harness](../../tb/verilator/ctrl_service_budget/README.md#the-instruction-cache)).

### A save in a composed window, and both links at once

This subsection is the record of 2026-11-02 (#665); the one above is the record of `c954b8a9`, the head before it.
Two kinds of pass the groups above never staged were over the share at that head, measured with the probe groups published in the review of [PR #810](https://github.com/kebag-logic/milan-fpga/pull/810) (a labelled patch, not on this branch).
In a pass that also carried a composed window's heaviest work, the saved-state store's flash step took the pass to 2.39 ms in `backlog`'s window, 3 of 6 tick phases over, and to 2.72 ms in `backlog-adp`'s, 7 of 8 over.
With both links changing together SRP built both interfaces in one pass: 2.08 ms under `backlog-adp`'s load, 2.004 ms under `backlog`'s.
No row missed its bound in any of them; the closest was the last SRP record, 17.55 ms against 18.

**The store's steps on the product SoC.**
One save with no other load, the CPU on `sys` at 100 MHz, through the product's uncached flash window and its command master.
Each cell is the flash port's and the store's CPU cycles in the step's pass, the most of any step of its kind, from a measurement-only build that prints every pass running the flash port and every journal read (not on this branch):

| Step | 1x1/1if | 8x8/2if |
|---|---:|---:|
| Erase issue | 5,051 | 5,112 |
| Busy poll, the erase or the program not yet done | 3,994 | 4,710 |
| Blank-check read-back, 128 bytes | 73,491 | 72,841 |
| Page program issue | 95,373 | 95,386 |
| Verify read-back, 128 bytes, compared with the stage | 76,234 | 76,737 |

A read-back reads 128 bytes through the uncached window, each byte one SPI read; a program step issues one page through the command master a byte at a time.
The program's issue is the longest step, 95,386 cycles, within the 1.0 ms THE STEP gives it.

**THE STEP.**
The loop now owns the pass's time (`ctrl_loop.h`, THE STEP).
It reads the store's clock once as a pass starts, and after the polls of a pass that took no event and no record it hands the store's step the clock's value at which the pass has spent its share.
The store's centisecond consumer only owes a step, and the step is taken only while `NVM_STEP_US`, 1.0 ms, is left before that deadline: a pass that carries one has spent at most 1.0 ms before it and adds the step's own cost.
A step without room stays owed, and the centiseconds that pass meanwhile owe it once, so the store never takes two steps in one pass or catches up in a burst.
It waits for a pass that took no input because a step in a pass that took records delays the records behind them.
With the room gate alone every pass of the 14 save windows then graded fit, but at 8x8 the deferred read-backs fell in the passes that drain SRP's full ring, and the last SRP record took 18.02 to 18.21 ms against 18 in four blank-check windows (a labelled attempt, not on this branch).
The harness now holds every pass to the share, those that write nothing to the mailbox too, by their run's longest, since a deferred step can be all such a pass does.

**A save in each flash phase.**
`save_window.py` opens `backlog-adp`'s window, the heaviest the harness stages, during each flash phase of a save, at eight phases of that phase's heavy step: 1.25 ms apart across the 10 ms tick for the blank check and the verify, 2.5 ms apart across the program phase's 20 ms.
Each phase starts at a flash event of the save itself, and `grade.save_phase` refuses a window that did not open inside it.
The 24 windows ran at both points, in both arms, with the two drafts staged and without them: no pass is over the share in any of them, 0 of 99,289 passes.
Over the lone save, in a build that printed every pass running the flash port, a pass that carries a step is at most 1.21 ms at 1x1 (a blank-check read-back's) and 1.26 ms at 8x8 (a page program's issue), arm A without the drafts; over the 24 windows at 8x8, the same arm, it is at most 1.02 ms; arm B's windows and the drafted ones were bounded only by their longest pass, 1.98 ms at 8x8, which carries none ([the passes at the next head](#a-saves-worst-case-and-one-build-a-pass-either-way) are every one that carries a step).
Their rows (ms, arm A / arm B, bold over the row's own bound):

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, first | 20 | 1.48 / 1.46 | 1.41 / 1.37 | 1.85 / 1.87 | 1.71 / 1.81 |
| ADP record, first | 20 | 1.47 / 1.45 | 1.40 / 1.36 | 1.84 / 1.86 | 1.70 / 1.80 |
| MAAP record, first | 20 | 1.51 / 1.49 | 1.43 / 1.39 | 1.88 / 1.89 | 1.73 / 1.84 |
| AECP record, first | 20 | 1.52 / 1.50 | 1.44 / 1.40 | 1.89 / 1.90 | 1.74 / 1.85 |
| SRP record, first | 18 | 2.68 / 2.59 | 2.44 / 2.41 | 4.39 / 4.38 | 4.08 / 4.01 |
| ACMP record, last | 20 | 5.95 / 5.92 | 5.47 / 5.33 | 8.89 / 9.30 | 8.20 / 8.39 |
| ADP record, last | 20 | 4.44 / 4.42 | 4.10 / 4.02 | 6.44 / 6.85 | 5.94 / 6.24 |
| MAAP record, last | 20 | 4.47 / 4.46 | 4.14 / 4.06 | 6.48 / 6.89 | 5.96 / 6.28 |
| AECP record, last | 20 | 10.86 / 11.15 | 10.22 / 10.34 | 15.86 / 16.79 | 14.51 / 15.38 |
| SRP record, last | 18 | 11.17 / 11.14 | 10.60 / 10.31 | 16.99 / 17.29 | 15.79 / 15.46 |
| An ENTITY_AVAILABLE behind a full ADP ring | 20 | 3.57 / 3.55 | 3.32 / 3.26 | 5.29 / 5.40 | 4.87 / 4.96 |

Every row fits in every window, at both points, in both arms, with the drafts staged or not.
The tightest is the 8x8 last SRP record, 17.29 ms against 18 in arm B and 16.99 in arm A, 15.79 and 15.46 with both drafts; the last AECP record takes at most 16.79 ms against 20, and at 1x1 the two take at most 11.17 and 11.15 ms.
A save adds to them because its step can be running when the window's records arrive, and they wait for that pass: at 8x8 the last SRP record takes 0.43 and 0.83 ms more, arm A and arm B, than in `backlog-adp`'s window with no save, 16.56 and 16.46 ms.

**The planted store step.**
`--mutation store-step-unbounded` hands the step a deadline no pass reaches and takes it in every pass that owes it, as before THE STEP.
At 8x8, arm A, it puts 15 of the 24 windows over the share, the longest pass 2.71 ms.
In 5 of them every row fits its bound, so only the share catches it; in 10 the last SRP record is over 18 ms as well, 18.004 to 18.59, and in one it is over, 19.00 ms, with no pass over.
The run prints `CONTROL store-step-unbounded caught`, and a run in which every window with a pass over also had a row over would print `ESCAPED`.

**A save from the change to durable.**
From the SET_NAME to the end of the step that reads back the container's last bytes, which moves the authority, one save with no other load, on the harness's flash model, which has no busy time: at 8x8 4,697.1 ms at `c954b8a9` and 4,697.4 ms at this head; at 1x1 2,018.4 ms at this head.
The first 1,000 ms are DR2a's first-dirty window, then the capture and the seal; the blank check and the verify read back 128 bytes a step, one step a tick, 104 ticks each at 8x8 for 13,256 bytes, 27 at 1x1 for 3,336, where a whole page a step took half as many.
A real part's erase and page-program waits add to it; the store polls them, a step a tick.
The owner's 0.5 s ([#823](https://github.com/kebag-logic/milan-fpga/issues/823)) is the append-only design's in Mark II, not this image's, and this change does not claim it.

**Both links at once.**
A poll now builds one interface at most (`srp_bounds.h`): the other is built on the next pass, and the interface whose build waited goes first after that.
`Srp.JointLinkChangeBuildsOneInterfaceAPass` fails on an image that builds both in one pass.
At this head, at 8x8, the same probe groups put no pass over the share: both links dropping under `backlog-adp`'s load (`y-links`) take a longest pass of 1.76 / 1.82 ms (arm A / arm B), and under `backlog`'s (`x-links-same`) 1.54 / 1.56 ms.
With a save in progress, arm A, `backlog`'s window's longest pass is 1.63 ms and `backlog-adp`'s 1.98 ms, against 2.39 and 2.72 ms at `c954b8a9`.
Every row fits in them, the last SRP record at most 16.62 ms.

**The rows at this head.**
The four backlog windows, every leg rebuilt at this head (ms, arm A / arm B, bold over the row's own bound):

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, first | 20 | 0.78 / 0.79 | 0.71 / 0.72 | 1.32 / 1.39 | 1.23 / 1.24 |
| ADP record, first | 20 | 0.82 / 0.83 | 0.75 / 0.76 | 1.37 / 1.43 | 1.28 / 1.28 |
| MAAP record, first | 20 | 0.81 / 0.81 | 0.73 / 0.74 | 1.35 / 1.41 | 1.26 / 1.26 |
| AECP record, first | 20 | 0.82 / 0.82 | 0.74 / 0.75 | 1.36 / 1.42 | 1.27 / 1.28 |
| SRP record, first | 18 | 2.88 / 2.92 | 2.68 / 2.70 | 5.42 / 5.61 | 5.06 / 5.06 |
| ACMP record, last | 20 | 5.06 / 5.18 | 4.79 / 4.60 | 7.85 / 8.31 | 7.28 / 7.37 |
| ADP record, last | 20 | 3.52 / 3.68 | 3.38 / 3.30 | 5.85 / 6.07 | 5.38 / 5.35 |
| MAAP record, last | 20 | 3.54 / 3.72 | 3.42 / 3.33 | 5.84 / 6.06 | 5.36 / 5.33 |
| AECP record, last | 20 | 9.68 / 10.17 | 9.44 / 9.60 | 14.69 / 15.96 | 13.58 / 14.35 |
| SRP record, last | 18 | 10.58 / 10.47 | 9.74 / 9.58 | 16.56 / 16.46 | 15.33 / 14.81 |
| An ACMP command behind a full ACMP ring | 20 | 3.59 / 3.63 | 3.27 / 3.28 | 6.59 / 7.01 | 6.36 / 6.37 |
| An ENTITY_AVAILABLE behind a full ADP ring | 20 | 2.81 / 2.81 | 2.54 / 2.53 | 3.60 / 4.42 | 3.29 / 3.95 |
| An ENTITY_AVAILABLE behind the ADP ring, its bucket refilling (observed) | 20 | 0.08 / 0.10 | 0.13 / 0.06 | 0.12 / 0.12 | 0.19 / 0.25 |
| An event behind 15 others | 20 | 0.92 / 0.93 | 0.85 / 0.88 | 1.47 / 1.54 | 1.38 / 1.39 |
| AECP record, last, in the owed window | 20 | **62.90** / **63.01** | **62.90** / **62.87** | **65.10** / **65.31** | **65.12** / **65.14** |
| A response with 7 frames owed ahead of it | 20 | **62.05** / **62.14** | **62.03** / **62.02** | **63.75** / **64.19** | **63.75** / **63.76** |
| An ACMP command behind the owed input | 20 | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** |

Every row the CPU decides fits, at both points, in both arms, with the drafts staged or not; the three egress-held rows miss as before, and stay with [tsn-c-stack #26](https://github.com/kebag-logic/tsn-c-stack/issues/26).
Against `c954b8a9` the 8x8 last SRP record rose from 15.88 and 15.96 ms to 16.56 and 16.46.
A pass of SRP's drain now runs 68 more instructions, the clock read THE STEP makes as each pass starts, but takes about 3,300 more CPU cycles, about half of them waiting on instruction fetch because the code's layout moved (`backlog-adp`, arm A, the pass 11.1 ms into the window at each head); the record waits sixteen such passes.

The per-pass share, 2.0 ms: the passes over it, those that write nothing to the mailbox counted by their run's longest, of the work passes run, and the longest in ms (arm A / arm B):

| Groups | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|
| The four backlog windows | 0 of 1280, 1.10 / 0 of 1251, 1.10 | 0 of 1276, 1.01 / 0 of 1250, 1.01 | 0 of 1314, 1.96 / 0 of 1286, 1.95 | 0 of 1317, 1.86 / 0 of 1286, 1.82 |
| A save's 24 windows | 0 of 11195, 1.22 / 0 of 8643, 1.21 | 0 of 11134, 1.18 / 0 of 8631, 1.16 | 0 of 18088, 1.95 / 0 of 11745, 1.98 | 0 of 18111, 1.86 / 0 of 11742, 1.83 |
| Every group the leg ran | 0 of 19927, 1.22 / 0 of 10496, 1.21 | 0 of 13012, 1.18 / 0 of 10483, 1.16 | 0 of 27214, 1.96 / 0 of 13648, 1.98 | 0 of 20045, 1.86 / 0 of 13645, 1.83 |

**The boot simulation's flash window.**
The split boot simulation now builds the product's uncached flash window, and refuses an export without it.
At `c954b8a9` the window alone moves the boot to ready from 24.660 to 25.413 ms at 1x1 and from 64.271 to 65.026 ms at 8x8; at that subsection's head it was 25.515 and 64.885 ms, and at the next subsection's 25.477 and 64.584 ms ([the boot simulation](../../tb/verilator/ctrl_split_boot/README.md#results)).

### A save's worst case, and one build a pass either way

This subsection is the record of 2026-11-03 (#665); the one above is the record of `4f58214f`, the head before it.
At that head a save advanced only through passes that took no input, and nothing bounded how long input could keep them from coming (the round 13 reviews of [PR #810](https://github.com/kebag-logic/milan-fpga/pull/810)).

**THE STEP's age limit.**
A step not run for more than `CTRL_LOOP_STEP_AGE` centiseconds, two, is the whole of the next pass: the loop calls it before it takes any input, with the deadline read as the pass starts, and returns one, so the input it held off is taken by the next pass (`ctrl_loop.h`, THE STEP).
The age is the centiseconds the loop has dispatched since the step last ran or owed nothing; a step it had no room for keeps its age.
Under input that leaves no pass empty the store then steps once every three ticks, and an input waits one step at most: the longest step's own CPU time is at most 0.966 ms (`NVM_STEP_US` gives it 1.0 ms), and a pass taken whole by an aged step is that step and the loop's clock read; from [the next subsection](#aged-windows-a-change-while-a-save-is-in-flight-and-the-retry)'s head on, also THE RETRY's round, so an input waits one step and one round.
`Loop.L13AnAgedStepIsAPassOfItsOwn` and its ten planted defects hold the rule.

**Why two.**
The limit decides how often a window takes an aged step, not whether: a window that opens with the step's age at the limit, after input that left no pass empty, takes one among its records at its next centisecond at any limit, and no window takes two, since none drains in two ticks.
The step's age counts the centiseconds dispatched since it last ran or owed nothing, and in every window the harness stages from idle, at both points, in both arms, with and without the drafts, at most two centiseconds were posted in TICK records between two passes that carried a step (one at 1x1): with the limit at two a window opened from idle takes no aged step, and with it at one it would take one at its second centisecond.
Every row fits with the aged step a window opened at the limit takes, at each placement measured: the least margin is 0.101 ms, against 0.77 ms stated here at first, which held for windows opened from idle only ([the next subsection](#aged-windows-a-change-while-a-save-is-in-flight-and-the-retry)).
At `a3f23bba` the heaviest windows held the step off longest: at 8x8 the longest gap between two passes that carried a step, in a save's verify windows, was 26.36 ms in arm A and 26.40 ms in arm B, with two centiseconds between them; at 1x1 it was 19.69 ms, with one.
In the starved saves, where every step comes through the limit, the longest gap is 31.3 to 31.5 ms at 8x8 and 31.0 to 31.1 ms at 1x1: three ticks and the passes that dispatch them.

**A save's worst case.**
The store owes a step each centisecond, and the loop takes one at least every three ticks under any input, so with no save in flight a change is durable at most

> T ≤ 1,000 ms + S × 3 × 10 ms + 10 ms

after its change.
1,000 ms is DR2a's first-dirty window; S is its steps from the first after that window to durable: the step that starts the capture, one for each changed record and one that finds none left, the seal's 256-byte stretches of the container less its trailer, the erase and its wait, the blank check's 128-byte read-backs, each page's issue and its wait, and the verify's read-backs; 10 ms covers the change's own pass and the passes between a tick and the aged step it triggers.
A SET_NAME of the entity marks both its names (`aecp_nvm.c` marks every name of the descriptor it names), so at 8x8/2if, KLJ3's 13,584-byte container since the merge of `dev-soft-core` `0fb66211` (13,256 bytes in KLJ2), S = 1 + 3 + 54 + 2 + 107 + 108 + 107 = 382 and T ≤ 12,470 ms; at 1x1, 3,444 bytes (3,336 in KLJ2), S = 102 and T ≤ 4,070 ms; each further changed record adds one step, 30 ms (`nvm_store.h`, `save_window.bound_ms`).
A change marked while a save is in flight, once its capture has passed the change's record, waits for the rest of that save first, so a change's worst case is longer: 22,870 ms at 8x8/2if and 6,070 ms at 1x1 ([the next subsection](#aged-windows-a-change-while-a-save-is-in-flight-and-the-retry)).
That is on the harness's flash model, which has no busy time: a part's erase adds at most its erase time, and each page program at most its program time (the next subsection gives the product part's figure).
The owner's 0.5 s ([#823](https://github.com/kebag-logic/milan-fpga/issues/823)) applies to the firmware writer of the append-only design through this same step; this image states its own worst case and does not meet 0.5 s.

**A binding record's window (#1009).**
A change to a binding record (BIND_RX, UNBIND_RX, STARTED and STOPPED; Milan v1.2 5.3.8.3 and 5.5.3.5.3) waits 100 ms instead of 1,000 ms (`NVM_BIND_DEBOUNCE_MS`), so with no save in flight it is durable at most 100 ms + S × 3 × 10 ms + 10 ms after its change, with its save's S; a binding change marked while a save is in flight opens the next 100 ms window, and its save starts at the later of that window's end and the first idle step after the save in flight. Each save stays a whole commit, one erase.
With the part's erase and page-program times modelled in the harness (120 ms and 0.5 ms, calibrated on the board's readings of the base image's whole save), BIND_RX, STOP_STREAMING, START_STREAMING and UNBIND_RX on an idle store are durable at most 550.5 ms after their response at 8x8/1if and 304.5 ms at 1x1/1if; a BIND_RX that arrives during a SET_NAME's save at most 891.2 ms and 395.0 ms, just after that save's capture (ten arrivals, the seal to the verify's end); and 64 binds and unbinds 10 ms apart leave every sink as last commanded at most 646.4 ms and 306.5 ms after its last command's response, in 2 and 4 saves ([the harness's bind groups](../../tb/verilator/ctrl_service_budget/README.md)).

**A save under load.**
`save-held` holds every receive channel at its contract refill rate with its bursts from the save's change until its worst case has passed: admission's records at once, again every as many refill periods, each channel's bursts 0.2 ms apart, AECP's first one refill period after the change, since the SET_NAME takes one of its tokens.
`save-starved` adds a grandmaster change as every pass starts, an event source the contract coalesces but does not rate, so no pass takes nothing and the store steps only through the age limit.
Each is timed from the change to the read-back that completes its verify (`save_grade.save_time`), and a held group that commits fewer records than its load offered is refused:

| Save, ms from the change to durable (arm A / arm B) | Worst case, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| `save`, alone | 4,070; 12,110 | 2,019.2 / 2,018.4 | 2,018.3 / 2,018.3 | 4,697.4 / 4,697.4 | 4,697.4 / 4,698.3 |
| `save-held` | 4,070; 12,110 | 2,019.0 / 2,018.1 | 2,018.1 / 2,018.1 | 4,696.9 / 4,696.7 | 4,697.0 / 4,731.1 |
| `save-starved` | 4,070; 12,110 | 4,049.0 / 4,048.1 | 4,047.9 / 4,048.0 | 12,087.0 / 12,087.0 | 12,087.1 / 12,088.0 |
| `save-starved`, longest gap between flash steps | | 30.98 / 30.97 | 31.08 / 31.05 | 31.33 / 31.25 | 31.48 / 31.42 |

Every save is within its worst case at both points, in both arms, with the drafts staged or not, and no pass is over the share in either held group.
Under the held load alone a save takes what it takes alone, 4,696.7 to 4,731.1 ms at 8x8 against 4,697.4 to 4,698.3 ms, since the contract's records leave passes that take nothing: its longest gap between flash steps is 17.7 to 19.5 ms.
Starved, it steps through the limit, every 31.0 to 31.5 ms, and is durable 12,087.0 to 12,088.0 ms after its change at 8x8, 22 ms inside the worst case, and 4,047.9 to 4,049.0 ms at 1x1.
Each channel's longest record under the held load is within its bound: at 8x8 the SRP record at most 14.81 ms against 18 and the AECP record 11.49 ms against 20.
A read-back run in the log spans one step's reads, or two steps' within a millisecond of each other, as a step held off past a tick and the next one can be; the time to durable counts their bytes.

**The planted age limit's removal.**
`--mutation store-step-ageless` takes the step only in a pass that took no input, as before the age limit.
At 8x8, arm A, under `save-starved`'s load it never takes the step after the change: the save is not durable 12,618.4 ms after its change, past its 12,110 ms worst case, with no pass over the share, and the run prints `CONTROL store-step-ageless caught`.
The planted store step, `--mutation store-step-unbounded`, is caught at this head too: 13 of 18,918 passes over the share in the 24 windows, the longest 2.718 ms; in 5 windows every row fits its bound, so only the share catches it, in 8 the last SRP record is over 18 ms as well, 18.08 to 19.13 ms, and in 3 it is over with no pass over.

**A persisted change beside a full burst.**
In the first run of the held groups one 8x8 pass was over the share in both held groups, up to 2.135 ms in arm A and 2.085 ms in arm B, 1 ms after the change: AECP's mark of the SET_NAME's two names walked the records from the first, once to name the record and once more in the store, 22,088 CPU cycles in the pass that drained the first bursts.
A record is now marked by its id without the walk (`nvm_rec_id_of`, `nvm_store_changed_id`), so a mark costs the same in any pass, and the held channels but AECP burst at the change, so the marks fall among their first bursts' records.
At this head that pass is 1.711 ms in arm A, its marks within it, and no pass of either held group is over the share in any leg.

**Every pass that carries a step.**
The harness now prints each pass that enters the store's step, those that write nothing to the mailbox too, and gives the store's and its flash port's own CPU time in it.
Over every group a point runs, the longest pass that carries a step is 1.22 ms at 1x1 and 1.29 ms at 8x8, arm A without the drafts (1.23 and 1.27 ms in arm B, at most 1.18 and 1.25 ms with the drafts), and the longest step's own time 0.97 ms (96,579 cycles, a page program's issue), within the 1.0 ms `NVM_STEP_US` gives it.

The steps of one save with no other load, arm A, each kind's longest: the store's and its flash port's own CPU cycles, then the pass that carried it (at 8x8 an idle step's pass also carries the polls' periodic work):

| Step | 1x1/1if, own / pass | 8x8/2if, own / pass |
|---|---:|---:|
| Idle | 3,170 / 46,642 | 2,982 / 102,374 |
| Capture or seal, or idle in the first-dirty window | 35,645 / 46,508 | 34,700 / 66,886 |
| Erase issue | 4,741 / 12,477 | 5,451 / 22,889 |
| Busy poll | 3,775 / 11,506 | 5,013 / 22,451 |
| Blank-check read-back, 128 bytes | 76,495 / 120,202 | 75,869 / 121,069 |
| Page program issue | 95,184 / 102,986 | 95,525 / 126,870 |
| Verify read-back, 128 bytes | 76,048 / 83,867 | 76,917 / 122,059 |

**One build a pass either way.**
The poll now reads whether the interface with the turn builds before it visits either interface (`srp_mbx.c`, `turn_builds`).
Visited first, a withdrawing interface with the turn had spent its withdrawal by the time the other was examined, so interface 1 waited three passes behind interface 0's withdrawal where the rule allows one.
`Srp.JointLinkChangeBuildsInterfaceOneBesideAWithdrawal` holds the mirrored case, and `build-turn-read-after-its-visit` plants the old reading.
The round 12 review's link groups at this head, at 8x8: both links dropping under `backlog-adp`'s load (`y-links`) take a longest pass of 1.741 / 1.809 ms (arm A / arm B), under `backlog`'s (`x-links-same`) 1.531 / 1.556 ms; with a save in progress, arm A, `backlog`'s window's longest pass is 1.640 ms and `backlog-adp`'s 1.977 ms (`x-save`, `y-save`).

**A save's verify phase, bounded.**
`grade.save_phase` now refuses a verify window that opens after the save's read-backs have read back every programmed byte, which the harness reads off its journal reads (`FLASHRD`), so a window graded as the verify's is the verify's.

**The rows at this head.**

CPU 100 MHz on sys (the product split CPU clock), bus 100 MHz. Cells are arm A / arm B, ms, bold over the bound.

The four backlog windows:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, first | 20 | 0.78 / 0.77 | 0.72 / 0.71 | 1.32 / 1.32 | 1.23 / 1.23 |
| ADP record, first | 20 | 0.82 / 0.81 | 0.76 / 0.75 | 1.36 / 1.37 | 1.28 / 1.27 |
| MAAP record, first | 20 | 0.80 / 0.80 | 0.75 / 0.73 | 1.34 / 1.35 | 1.26 / 1.26 |
| AECP record, first | 20 | 0.81 / 0.81 | 0.76 / 0.74 | 1.35 / 1.36 | 1.27 / 1.27 |
| SRP record, first | 18 | 2.87 / 2.85 | 2.69 / 2.65 | 5.45 / 5.43 | 5.05 / 5.06 |
| ACMP record, last | 20 | 5.11 / 5.16 | 4.53 / 4.61 | 7.87 / 8.51 | 7.34 / 7.72 |
| ADP record, last | 20 | 3.58 / 3.67 | 3.28 / 3.29 | 5.85 / 6.07 | 5.44 / 5.56 |
| MAAP record, last | 20 | 3.57 / 3.70 | 3.26 / 3.33 | 5.83 / 6.10 | 5.43 / 5.59 |
| AECP record, last | 20 | 10.04 / 10.37 | 9.07 / 9.67 | 14.83 / 15.93 | 13.49 / 14.33 |
| SRP record, last | 18 | 10.67 / 10.59 | 9.88 / 9.64 | 16.35 / 15.90 | 15.58 / 14.87 |
| an ACMP command behind a full acmp ring | 20 | 3.57 / 3.54 | 3.27 / 3.22 | 6.64 / 6.70 | 6.37 / 6.29 |
| an ENTITY_AVAILABLE behind a full adp ring | 20 | 2.83 / 2.80 | 2.54 / 2.52 | 3.62 / 4.63 | 3.31 / 4.27 |
| an ENTITY_AVAILABLE behind the adp ring, its bucket refilling (observed) | 20 | 0.14 / 0.12 | 0.08 / 0.11 | 0.11 / 0.19 | 0.08 / 0.22 |
| an event behind 15 others | 20 | 0.92 / 0.92 | 0.87 / 0.85 | 1.47 / 1.48 | 1.39 / 1.38 |
| AECP record, last, in the owed window | 20 | **62.93** / **62.95** | **62.93** / **62.85** | **65.13** / **65.13** | **65.13** / **65.04** |
| a response with 7 frames owed ahead of it | 20 | **62.07** / **62.10** | **62.06** / **62.01** | **63.78** / **63.77** | **63.76** / **63.69** |
| an ACMP command behind the owed input | 20 | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** |

A save's windows (`save_window.py`), 24 at each leg:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, first | 20 | 1.43 / 1.44 | 1.42 / 1.32 | 1.96 / 1.91 | 1.84 / 1.69 |
| ADP record, first | 20 | 1.42 / 1.43 | 1.41 / 1.31 | 1.95 / 1.90 | 1.83 / 1.68 |
| MAAP record, first | 20 | 1.46 / 1.47 | 1.44 / 1.35 | 1.99 / 1.93 | 1.86 / 1.71 |
| AECP record, first | 20 | 1.47 / 1.48 | 1.45 / 1.36 | 2.00 / 1.94 | 1.87 / 1.72 |
| SRP record, first | 18 | 2.73 / 2.58 | 2.45 / 2.35 | 4.37 / 4.21 | 4.09 / 3.99 |
| ACMP record, last | 20 | 5.95 / 5.89 | 5.43 / 5.29 | 9.02 / 9.23 | 8.30 / 8.32 |
| ADP record, last | 20 | 4.43 / 4.40 | 4.08 / 3.97 | 6.57 / 6.79 | 6.08 / 6.15 |
| MAAP record, last | 20 | 4.46 / 4.43 | 4.11 / 4.01 | 6.61 / 6.82 | 6.12 / 6.18 |
| AECP record, last | 20 | 10.91 / 10.92 | 9.87 / 10.34 | 15.96 / 16.56 | 14.86 / 15.31 |
| SRP record, last | 18 | 11.46 / 11.22 | 10.51 / 10.32 | 17.23 / 16.91 | 16.48 / 15.56 |
| an ENTITY_AVAILABLE behind a full adp ring | 20 | 3.55 / 3.53 | 3.31 / 3.21 | 5.42 / 5.35 | 5.03 / 4.87 |

save-held, every receive channel at its refill rate with its bursts:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ADP record, every channel at its refill rate, the longest | 20 | 2.76 / 2.73 | 2.28 / 2.26 | 4.78 / 4.80 | 4.43 / 4.44 |
| ACMP record, every channel at its refill rate, the longest | 20 | 4.39 / 4.32 | 3.66 / 3.63 | 8.11 / 8.17 | 7.17 / 7.09 |
| AECP record, every channel at its refill rate, the longest | 20 | 5.57 / 5.41 | 5.04 / 4.96 | 10.92 / 11.00 | 9.82 / 9.76 |
| MAAP record, every channel at its refill rate, the longest | 20 | 2.82 / 3.01 | 2.27 / 2.54 | 5.30 / 5.33 | 4.84 / 4.85 |
| SRP record, every channel at its refill rate, the longest | 18 | 8.09 / 8.01 | 7.07 / 7.09 | 14.12 / 14.20 | 13.42 / 13.38 |

save-starved, the same and a grandmaster change as every pass starts:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ADP record, every channel at its refill rate, the longest | 20 | 2.85 / 2.82 | 2.37 / 2.35 | 4.86 / 4.88 | 4.51 / 4.53 |
| ACMP record, every channel at its refill rate, the longest | 20 | 4.55 / 4.47 | 3.82 / 3.85 | 8.27 / 8.50 | 7.32 / 7.28 |
| AECP record, every channel at its refill rate, the longest | 20 | 6.10 / 6.09 | 5.60 / 5.54 | 11.49 / 11.35 | 10.36 / 10.35 |
| MAAP record, every channel at its refill rate, the longest | 20 | 2.94 / 2.89 | 2.37 / 2.40 | 5.41 / 5.61 | 4.95 / 4.97 |
| SRP record, every channel at its refill rate, the longest | 18 | 8.67 / 8.69 | 7.65 / 7.68 | 14.60 / 14.81 | 13.88 / 13.89 |

The share is 2.0 ms. Passes over it, of the work passes run, and the longest in ms, arm A / arm B:

| Groups | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|
| The four backlog windows | 0 of 1264, 1.11 / 0 of 1251, 1.10 | 0 of 1285, 1.01 / 0 of 1250, 1.01 | 0 of 1311, 1.97 / 0 of 1285, 1.92 | 0 of 1313, 1.89 / 0 of 1287, 1.77 |
| A save's windows | 0 of 10748, 1.22 / 0 of 8643, 1.23 | 0 of 11112, 1.18 / 0 of 8633, 1.17 | 0 of 18324, 1.96 / 0 of 11744, 1.95 | 0 of 17871, 1.86 / 0 of 11737, 1.85 |
| save-held | 0 of 3411, 1.03 / 0 of 3395, 1.03 | 0 of 3405, 1.04 / 0 of 3421, 1.03 | 0 of 8474, 1.69 / 0 of 8489, 1.69 | 0 of 8504, 1.63 / 0 of 8499, 1.63 |
| save-starved | 0 of 44390, 0.97 / 0 of 43629, 0.97 | 0 of 39664, 0.97 / 0 of 43670, 0.97 | 0 of 52488, 1.71 / 0 of 52090, 1.72 | 0 of 52624, 1.66 / 0 of 53926, 1.66 |
| Every group run | 0 of 66819, 1.22 / 0 of 57520, 1.23 | 0 of 56068, 1.18 / 0 of 57576, 1.18 | 0 of 88204, 1.97 / 0 of 74225, 1.95 | 0 of 80929, 1.89 / 0 of 76066, 1.85 |

Every row the CPU decides fits, at both points, in both arms, with the drafts staged or not; the three egress-held rows miss as before, and stay with [tsn-c-stack #26](https://github.com/kebag-logic/tsn-c-stack/issues/26).
The tightest is the 8x8 last SRP record in a save's window, 17.23 ms against 18 in arm A and 16.91 ms in arm B; in the backlog windows it is 16.35 and 15.90 ms.
No pass is over the share in any group of any leg; the longest, 1.97 ms at 8x8, carries no step.

### Aged windows, a change while a save is in flight, and THE RETRY

This subsection is the record of 2026-11-04 (#665) at `5e2651d5`; the one above is the record of `a3f23bba`, the head before it.
The round 14 reviews of [PR #810](https://github.com/kebag-logic/milan-fpga/pull/810) found two statements of that subsection the head does not hold: that no aged step lands among a window's records, and that 12,110 ms is a change's worst case at 8x8/2if.
Measuring windows opened at the step's worst age then put one pass over the share, which THE RETRY (below) keeps out.

**An aged step can land among a window's records.**
THE STEP's age counts the centiseconds dispatched since the step last ran or owed nothing, so only a pass that takes nothing, or the step, ends it (`ctrl_loop.h`).
Every window the harness staged opened after a pass that took nothing, at age zero.
Input that leaves no pass empty before a window, such as a grandmaster change as every pass starts, carries the age into it, and a window that opens with the age at its limit takes an aged step at its next centisecond, among its records, whatever the limit.
It takes one at most: a window's drain, from its opening to the release of its last record, is shorter than two ticks, and after that step the age starts again.
A window opened at age zero takes none at a limit of two, since its third centisecond comes 20 ms or more after it opens, at the worst tick phase just past 20 ms: the longest drain of any window opened from idle is 17.274 ms (8x8, arm A, `backlog-adp@verify-5`), 2.726 ms short. This restates the 3.6 ms of the subsection above, which held for the eight sampled tick phases only.
A step that is running as a window opens ends the age too, so such a window takes no aged step among its records either: the two costs do not meet in one window.

**The aged windows.**
`save_window.aged_window` opens `backlog-adp`'s window in each flash phase with the age at its limit, two, and one short of it, one: after the phase's flash event, a grandmaster change as every pass starts, two of the store's steps, which leave the phase's heavy step next (a blank-check read-back, a page program's issue, a verify read-back), the age's centiseconds in TICK records, then one of eight delays spread evenly across the whole tick, 0.625 to 9.375 ms, and the window opens as the flood stops.
`save_grade.aged_window` proves the age off the log, the centiseconds the TICK records carried since the last pass that carried a step, every pass between them a work pass, and refuses a window at the limit with no aged step taking its phase's heavy step in it, among its records or, where the window drains before its next centisecond, just after them.
Every aged window of every leg was graded with 0 refusals.
At the limit the aged step came among the window's records in 24 of 24 windows at 8x8 in every leg and at 1x1 without the drafts, and in 22 of 24 at 1x1 with the drafts, where the other two drain before their next centisecond and take it just after their last record. One short of it, 14 and 13 of 24 at 8x8 (arm A, arm B) took one among their records and 1 and 3 just after them; at 1x1, 1 of 24 among and 1 and 2 after.

CPU 100 MHz on sys (the product split CPU clock), bus 100 MHz. Cells are arm A / arm B, ms, bold over the bound.

A save's windows opened with the step's age at its limit, two (save_window.aged_window), 24 at each leg:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, first | 20 | 1.13 / 1.12 | 1.05 / 0.92 | 1.31 / 1.30 | 1.24 / 1.57 |
| ADP record, first | 20 | 1.12 / 1.11 | 1.04 / 0.91 | 1.31 / 1.29 | 1.23 / 1.56 |
| MAAP record, first | 20 | 1.16 / 1.15 | 1.08 / 0.94 | 1.34 / 1.33 | 1.27 / 1.24 |
| AECP record, first | 20 | 1.17 / 1.16 | 1.09 / 0.95 | 1.35 / 1.34 | 1.28 / 1.25 |
| SRP record, first | 18 | 2.59 / 2.57 | 2.09 / 2.26 | 4.30 / 4.33 | 4.12 / 3.97 |
| ACMP record, last | 20 | 6.29 / 6.16 | 5.68 / 5.53 | 9.68 / 9.52 | 8.96 / 8.97 |
| ADP record, last | 20 | 4.74 / 4.65 | 4.30 / 4.20 | 7.18 / 7.02 | 6.72 / 6.77 |
| MAAP record, last | 20 | 4.78 / 4.68 | 4.34 / 4.23 | 7.22 / 7.05 | 6.76 / 6.58 |
| AECP record, last | 20 | 11.42 / 11.81 | 10.51 / 10.80 | 16.83 / 17.50 | 15.53 / 16.01 |
| SRP record, last | 18 | 11.97 / 11.79 | 11.11 / 11.10 | 17.74 / 17.90 | 16.41 / 16.58 |
| an ENTITY_AVAILABLE behind a full adp ring | 20 | 3.86 / 3.76 | 3.51 / 3.42 | 5.73 / 5.58 | 5.40 / 5.56 |

The same one short of it, one, 24 at each leg that ran them (both arms, without the drafts):

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, first | 20 | 0.81 / 1.13 | - / - | 1.68 / 1.67 | - / - |
| ADP record, first | 20 | 0.80 / 1.12 | - / - | 1.67 / 1.66 | - / - |
| MAAP record, first | 20 | 0.84 / 0.84 | - / - | 1.34 / 1.33 | - / - |
| AECP record, first | 20 | 0.85 / 0.85 | - / - | 1.35 / 1.34 | - / - |
| SRP record, first | 18 | 2.91 / 2.29 | - / - | 4.30 / 4.34 | - / - |
| ACMP record, last | 20 | 6.07 / 6.03 | - / - | 8.90 / 8.67 | - / - |
| ADP record, last | 20 | 4.50 / 4.50 | - / - | 6.41 / 6.20 | - / - |
| MAAP record, last | 20 | 4.53 / 4.54 | - / - | 6.34 / 6.24 | - / - |
| AECP record, last | 20 | 10.98 / 11.38 | - / - | 16.79 / 17.47 | - / - |
| SRP record, last | 18 | 12.22 / 12.34 | - / - | 17.65 / 17.81 | - / - |
| an ENTITY_AVAILABLE behind a full adp ring | 20 | 3.28 / 3.61 | - / - | 5.07 / 5.03 | - / - |

Aged windows: the least margin and its row, the aged steps among their records (count, the longest aged pass, CPU cycles (ms), and the kinds), per age, arm A / arm B:

| Age | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|
| 2 | 6.025 (11.975, blank-aged2-0); 24 aged in 24, longest 90,295 (0.903), issue/read-back / 6.212 (11.788, blank-aged2-0); 24 aged in 24, longest 83,823 (0.838), issue/read-back | 6.886 (11.114, blank-aged2-0); 22 aged in 24, longest 89,723 (0.897), issue/read-back / 6.900 (11.100, blank-aged2-0); 22 aged in 24, longest 91,818 (0.918), issue/read-back | 0.256 (17.744, program-aged2-1); 24 aged in 24, longest 92,022 (0.920), issue/read-back / 0.101 (17.899, verify-aged2-2); 24 aged in 24, longest 95,825 (0.958), issue/read-back | 1.591 (16.409, program-aged2-5); 24 aged in 24, longest 91,477 (0.915), issue/read-back / 1.419 (16.581, verify-aged2-4); 24 aged in 24, longest 92,887 (0.929), issue/read-back |
| 1 | 5.776 (12.224, blank-aged1-7); 1 aged in 24, longest 84,970 (0.850), read-back / 5.660 (12.340, blank-aged1-7); 1 aged in 24, longest 77,764 (0.778), read-back | - / - | 0.351 (17.649, verify-aged1-4); 14 aged in 24, longest 91,638 (0.916), issue/read-back / 0.187 (17.813, verify-aged1-6); 13 aged in 24, longest 84,324 (0.843), issue/read-back | - / - |

The least margin with an aged step at its worst placement measured is 0.101 ms, the 8x8 last SRP record at 17.899 ms in `backlog-adp@verify-aged2-2`, arm B; arm A's is 0.256 ms (`program-aged2-1`, 17.744 ms), and with the drafts 1.419 ms. The reviews' windows of round 14 ran on `a3f23bba`'s image (17.840 and 17.775 ms there); the staged windows are this head's.
The program phase's aged step is a page program's issue in every program window, and the blank check's and the verify's a 128-byte read-back, in every leg.

**Why two.**
The limit decides how often, not whether, a window takes an aged step: at any limit a window opened at the limit takes one at its next centisecond, and no window takes two.
At one, a window opened from idle would take one at its second centisecond too; at two it takes none, and every row fits with the one a window opened at the limit takes, at its worst placement measured.
Three would add a tick to every step of a save under such input, 4 ticks a step and 15,810 ms alone at 8x8/2if.

**The planted heavier aged step.**
`--mutation store-step-aged-heavier` holds the CPU 0.8 ms longer in the pass given whole to an aged step, by the step's own clock, about one read-back step more.
On the verify's eight aged windows at the limit, 8x8, arm A, every window's last SRP record is over 18 ms, 18.386 to 18.743 ms, with no pass over the share, and the run prints `CONTROL store-step-aged-heavier caught`.

**A change while a save is in flight.**
A change marked once the running capture has passed its record is not that capture's (`nvm_mark`): its record is dirty again, and only an idle step starts a capture, so it waits for the rest of the save in flight before its own save starts.
Since #920 that save opens no first-dirty window: it starts at the first idle step after the save in flight ([below](#a-burst-of-names-and-a-change-in-flight-920)); until then it waited for its own window where that was longer, `max(1,000 ms, ...)`, which at these containers it never was.
The worst is a change marked just after the capture took the first record it names, two steps into that save: it waits for the save's other S<sub>f</sub> - 2 steps, then its own S steps, so

> T ≤ (S<sub>f</sub> - 2) × 3 × 10 ms + S × 3 × 10 ms + 10 ms

after it. For a SET_NAME of the entity beside another's save in flight, S<sub>f</sub> = S = 382 at 8x8/2if and T ≤ 22,870 ms; 102 at 1x1 and T ≤ 6,070 ms; each further record of either save adds 30 ms (`nvm_store.h`, `save_window.bound_ms`).
`save-second` stages it: under a grandmaster change as every pass starts, a SET_NAME just after a step, then 1,035 ms later and one step on, once the capture has started and taken the entity's first name, a SET_NAME of the entity to another value.
`save_grade.save_time` times the second from its mark to durable in the save after the first, and refuses it unless it came after the first's first-dirty window and before the first save's erase:

Ms from the second change to durable against its stated worst case, arm A / arm B (steps; longest gap between flash steps, ms):

| Group | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|
| save-second | 6029.8 of 6,070 (102; 30.979) / 6029.8 of 6,070 (102; 30.94) | 6029.8 of 6,070 (102; 30.911) / 6029.9 of 6,070 (102; 30.922) | 22110.0 of 22,150 (370; 30.942) / - | - / - |

The review's 1x1 probe, its own plant on a clean clone of `a3f23bba` (a second SET_NAME 1,500 ms after the first under the same flood), gave, in round 15, the review's own analysis byte for byte: the second SET_NAME durable 5,608.954 ms after it, over the 4,070 ms then stated and within the 6,070 ms above. At this head `save-second` is durable within its worst case at both points, in both arms, with and without the drafts.

**On the product's flash part.**
The harness's flash model has no busy time.
The part of [section 9.4 of the fast-connect design](SAVED_STATE_FASTCONNECT.md#94-the-deadlines), the N25Q128 at its datasheet maximum, erases a 64 KiB sector in up to 3 s (tSE) and programs a page in up to 5 ms (tPP).
A wait's polls come one a step: the poll that finds the erase done is at most one step period after it ends, so the erase adds at most tSE to a save, and a page's wait at most tPP, since its first poll comes at the next tick or later and a second one more than a tick after its issue.
A save so adds at most tSE + pages × tPP: 3,270 ms at 8x8 (54 pages of KLJ3's 13,584 bytes, one interface or two) and 3,070 ms at 1x1 (14).
A SET_NAME of the entity is then durable at most 15,740 ms after it alone and 29,410 ms beside another's save in flight at 8x8, 7,140 and 12,210 ms at 1x1.
At KLJ2's 13,256 bytes and 52 pages this paragraph gave 3,260, 15,370 and 28,670 ms at 8x8/2if; #920 restates them at KLJ3's container ([below](#a-burst-of-names-and-a-change-in-flight-920)).

The owner's 0.5 s ([#823](https://github.com/kebag-logic/milan-fpga/issues/823)) applies to the firmware writer of the append-only design through this same step; this image states its own worst case and does not meet 0.5 s.

**A change-notice retry kept out of a burst's pass (THE RETRY).**
At `bc4685ec`, the head THE RETRY starts from, one pass was over the share: at 8x8/2if, arm A, `backlog-adp@blank-aged1-7`'s second pass, 202,116 CPU cycles, 2.021 ms.
It was the composed burst's heaviest pass, which takes the records and dispatches the centisecond posted 0.625 ms after the window opened, and it held 4,679 more cycles of AECP than the same pass of the window opened from idle: arm A's size fixture never answers the face block, so AECP's change notices after the grandmaster changes are retried with the backoff of `aecp.h` (1, 2, 4, then every 8 ms), and one came due in that pass.
The retry is the product's: a held or resetting datapath, or a slow answer, takes the same path, so the share holds it ([the ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6620376502)).
A burst's pass does not need a centisecond to be that heavy: at that head `backlog-adp@verify-aged1-2`'s second pass, 195,683 cycles, held a retry and dispatched none.
So a retry is now taken by no pass that takes an input or dispatches a centisecond (`ctrl_loop.h`, THE RETRY): AECP's poll and its timer's sink hold a due retry, arm no timer for it and report it owed (`aecp.retry_hold`), and only the loop calls its round (`aecp_retry`), in a pass that took no input and dispatched no centisecond, after its polls and before THE STEP, whose deadline counts the round's time, or after the step in the pass given whole to an aged step, the only pass free of input under input that leaves none empty.
The round tries every due notice, one observation-port call each, and builds the first its port answers.
`Loop.L16TheRetryOnlyInAPassThatTakesNothing`, `Mailbox.RetryWaitsForAPassThatTakesNothing` and `Core.HeldRetryWaitsForTheRoundAndTheRoundForAnOwedResponse` hold the rule, with 25 planted defects, 11 in the loop and 14 in AECP, `retry-in-the-bursts-pass` (the round released in any pass) among them.
Its bound, stated beside `CTRL_LOOP_STEP_AGE`: with nothing posted after it, a due retry waits through the passes that take the input posted before it and dispatch the centiseconds then owed, and the next pass takes it; under input that leaves no pass empty it waits for the next aged step's pass, at most three ticks.
A pass that takes it holds its polls' owed output, one round, and THE STEP only before its deadline; an aged step's pass holds the step and one round.
At this head no pass of any leg is over the share. `backlog-adp@blank-aged1-7`'s heaviest pass is 197,193 cycles (1.972 ms), with AECP's command cycles at the level of a pass that holds no round. The aged step's passes that hold a round, which re-arms AECP's timer and so writes to the mailbox, take at most 92,022 cycles (0.920 ms) at 8x8; the round, the loop's call and the re-arm are at most 9,770 cycles of that.

**The scan in the hot list, and the layout.**
The round shares AECP's event scan with the poll. When `ctrl_split_hot.txt` was traced, the scan was inlined in `aecp_poll`; with a second caller it is now a function of its own (`scan`). Linked after the hot region, it cost every pass that scans; the hot list now places it where its code ran, between `mbx_now_ms` and `arm`.
Even so, the code that grew ahead of SRP's drain moves its functions against the fetch L1. An 8x8 SRP drain pass now refills 216 to 222 fetch lines where it refilled 199 to 210 at `a3f23bba`'s image, about 2,000 cycles. It also runs 41 more instructions, `arm`'s held check for each live event. It now takes 69,300 to 71,100 cycles against 66,300 to 68,100.
Over SRP's drain that is about 0.3 ms. In arm B, which retries nothing, the tightest aged window's last SRP record moved from 17.563 to 17.899 ms. In arm A the retries no longer in the burst take about as much back: `verify-aged2-2` went from 17.852 to 17.530 ms.
The burst's heaviest pass holds no retry and is 199,112 cycles at 8x8 (`backlog-adp`, 1.991 ms), 888 cycles short of the share; it was 196,985. The hot list is not traced again here.
A notice whose port answers is built at its next retry, within 8 ms, and where no input waits in the pass after the one that takes the retry's timer, inside its 20 ms bound; behind a backlog it waits until the backlog is taken, and under input that leaves no pass empty until the next aged step, where it can come later than 20 ms after the port answers (`aecp.h`).

**The rows at this head.**

CPU 100 MHz on sys (the product split CPU clock), bus 100 MHz. Cells are arm A / arm B, ms, bold over the bound.

The four backlog windows:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, first | 20 | 0.79 / 0.79 | 0.71 / 0.70 | 1.32 / 1.32 | 1.25 / 1.23 |
| ADP record, first | 20 | 0.83 / 0.83 | 0.75 / 0.75 | 1.36 / 1.36 | 1.29 / 1.28 |
| MAAP record, first | 20 | 0.81 / 0.82 | 0.73 / 0.73 | 1.34 / 1.34 | 1.27 / 1.26 |
| AECP record, first | 20 | 0.82 / 0.83 | 0.74 / 0.74 | 1.35 / 1.35 | 1.28 / 1.27 |
| SRP record, first | 18 | 2.87 / 2.88 | 2.64 / 2.63 | 5.42 / 5.43 | 5.12 / 5.08 |
| ACMP record, last | 20 | 5.32 / 5.22 | 4.51 / 4.62 | 7.95 / 8.54 | 7.94 / 7.55 |
| ADP record, last | 20 | 3.77 / 3.71 | 3.26 / 3.29 | 5.90 / 6.07 | 5.71 / 5.61 |
| MAAP record, last | 20 | 3.81 / 3.75 | 3.25 / 3.33 | 5.89 / 6.11 | 5.74 / 5.60 |
| AECP record, last | 20 | 10.32 / 10.64 | 9.25 / 9.65 | 14.88 / 15.92 | 14.20 / 14.64 |
| SRP record, last | 18 | 10.64 / 10.61 | 10.11 / 9.94 | 16.81 / 16.42 | 15.14 / 15.09 |
| an ACMP command behind a full acmp ring | 20 | 3.56 / 3.57 | 3.22 / 3.20 | 6.68 / 6.68 | 6.38 / 6.41 |
| an ENTITY_AVAILABLE behind a full adp ring | 20 | 2.88 / 2.84 | 2.55 / 2.51 | 3.55 / 4.64 | 4.39 / 3.99 |
| an ENTITY_AVAILABLE behind the adp ring, its bucket refilling (observed) | 20 | 0.10 / 0.14 | 0.10 / 0.11 | 0.20 / 0.23 | 0.18 / 0.11 |
| an event behind 15 others | 20 | 0.93 / 0.94 | 0.85 / 0.85 | 1.47 / 1.47 | 1.40 / 1.39 |
| AECP record, last, in the owed window | 20 | **62.98** / **62.97** | **62.95** / **62.94** | **65.26** / **65.24** | **65.09** / **65.24** |
| a response with 7 frames owed ahead of it | 20 | **62.11** / **62.32** | **62.08** / **62.06** | **63.87** / **63.84** | **63.72** / **63.87** |
| an ACMP command behind the owed input | 20 | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** |

A save's windows opened from idle (save_window.py), 24 at each leg:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, first | 20 | 1.50 / 1.51 | 1.39 / 1.41 | 1.87 / 1.90 | 1.66 / 1.68 |
| ADP record, first | 20 | 1.49 / 1.50 | 1.38 / 1.40 | 1.86 / 1.89 | 1.66 / 1.68 |
| MAAP record, first | 20 | 1.52 / 1.54 | 1.41 / 1.44 | 1.89 / 1.92 | 1.69 / 1.71 |
| AECP record, first | 20 | 1.53 / 1.55 | 1.42 / 1.45 | 1.90 / 1.93 | 1.70 / 1.72 |
| SRP record, first | 18 | 2.91 / 2.66 | 2.43 / 2.44 | 4.42 / 4.37 | 4.39 / 3.96 |
| ACMP record, last | 20 | 6.05 / 6.01 | 5.46 / 5.41 | 8.94 / 9.26 | 8.16 / 8.40 |
| ADP record, last | 20 | 4.50 / 4.50 | 4.09 / 4.08 | 6.44 / 6.78 | 5.94 / 6.19 |
| MAAP record, last | 20 | 4.54 / 4.54 | 4.12 / 4.12 | 6.48 / 6.82 | 5.98 / 6.23 |
| AECP record, last | 20 | 10.89 / 11.43 | 10.30 / 10.46 | 16.24 / 16.87 | 14.70 / 15.41 |
| SRP record, last | 18 | 11.53 / 11.40 | 10.78 / 10.76 | 17.24 / 17.22 | 15.79 / 15.75 |
| an ENTITY_AVAILABLE behind a full adp ring | 20 | 3.62 / 3.62 | 3.29 / 3.30 | 5.34 / 5.35 | 4.77 / 4.89 |

save-held, every receive channel at its refill rate with its bursts:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ADP record, every channel at its refill rate, the longest | 20 | 2.77 / 2.79 | 2.28 / 2.27 | 4.83 / 4.80 | 4.60 / 4.48 |
| ACMP record, every channel at its refill rate, the longest | 20 | 4.38 / 4.42 | 3.68 / 3.65 | 8.23 / 7.84 | 7.19 / 7.24 |
| AECP record, every channel at its refill rate, the longest | 20 | 5.68 / 5.80 | 5.18 / 5.21 | 11.37 / 11.34 | 10.02 / 10.06 |
| MAAP record, every channel at its refill rate, the longest | 20 | 2.83 / 2.85 | 2.65 / 2.60 | 5.37 / 5.33 | 4.92 / 4.90 |
| SRP record, every channel at its refill rate, the longest | 18 | 8.21 / 8.53 | 7.51 / 7.48 | 14.53 / 14.83 | 13.62 / 13.65 |

save-starved, the same and a grandmaster change as every pass starts:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ADP record, every channel at its refill rate, the longest | 20 | 2.85 / 2.87 | 2.38 / 2.35 | 4.90 / 5.16 | 4.58 / 4.58 |
| ACMP record, every channel at its refill rate, the longest | 20 | 4.53 / 4.57 | 3.87 / 3.82 | 8.55 / 8.51 | 7.40 / 7.43 |
| AECP record, every channel at its refill rate, the longest | 20 | 6.20 / 6.30 | 5.81 / 5.85 | 11.66 / 11.66 | 10.63 / 10.70 |
| MAAP record, every channel at its refill rate, the longest | 20 | 2.94 / 2.96 | 2.86 / 2.77 | 5.63 / 5.60 | 5.04 / 5.04 |
| SRP record, every channel at its refill rate, the longest | 18 | 8.73 / 9.09 | 8.10 / 8.13 | 15.11 / 15.08 | 14.13 / 14.19 |

The share is 2.0 ms. Passes over it, of the work passes run, and the longest in ms, arm A / arm B:

| Groups | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|
| The four backlog windows | 0 of 1289, 1.12 / 0 of 1249, 1.11 | 0 of 1292, 1.02 / 0 of 1252, 1.00 | 0 of 1328, 1.99 / 0 of 1288, 1.93 | 0 of 1334, 1.82 / 0 of 1285, 1.86 |
| A save's windows from idle | 0 of 12463, 1.23 / 0 of 8645, 1.24 | 0 of 12459, 1.24 / 0 of 8635, 1.21 | 0 of 21379, 1.98 / 0 of 11744, 1.95 | 0 of 22538, 1.88 / 0 of 11745, 1.87 |
| Aged windows at the limit | 0 of 25308, 1.23 / 0 of 21822, 1.23 | 0 of 24743, 1.22 / 0 of 22573, 1.20 | 0 of 28802, 1.97 / 0 of 18246, 1.95 | 0 of 29937, 1.88 / 0 of 18208, 1.86 |
| Aged windows one short of it | 0 of 22915, 1.40 / 0 of 19420, 1.47 | 0 of 0, 0.00 / 0 of 0, 0.00 | 0 of 27582, 1.97 / 0 of 17031, 1.96 | 0 of 0, 0.00 / 0 of 0, 0.00 |
| save-held | 0 of 3392, 1.04 / 0 of 3354, 1.05 | 0 of 3405, 1.04 / 0 of 3403, 1.04 | 0 of 8417, 1.70 / 0 of 8476, 1.69 | 0 of 8490, 1.63 / 0 of 8486, 1.61 |
| save-starved | 0 of 42175, 0.97 / 0 of 40711, 0.98 | 0 of 40800, 0.97 / 0 of 43249, 0.97 | 0 of 52543, 1.75 / 0 of 51902, 1.72 | 0 of 53866, 1.66 / 0 of 52681, 1.65 |
| save-second | 0 of 80579, 0.96 / 0 of 77687, 0.97 | 0 of 76999, 0.96 / 0 of 81995, 0.96 | 0 of 120075, 1.37 / 0 of 0, 0.00 | 0 of 0, 0.00 / 0 of 0, 0.00 |
| Every group run | 0 of 197118, 1.40 / 0 of 173490, 1.47 | 0 of 160300, 1.24 / 0 of 161709, 1.21 | 0 of 269272, 1.99 / 0 of 109304, 1.96 | 0 of 116785, 1.88 / 0 of 93022, 1.87 |

Saves, ms from the change to durable against the stated worst case, arm A / arm B (steps; longest gap between flash steps, ms):

| Group | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|
| save | 2018.3 of 4,070 (102; 10.844) / 2018.2 of 4,070 (102; 10.912) | 2018.3 of 4,070 (102; 10.888) / 2018.2 of 4,070 (102; 10.941) | 4697.3 of 12,110 (370; 12.542) / 4697.4 of 12,110 (370; 12.453) | 4698.4 of 12,110 (370; 12.612) / 4697.4 of 12,110 (370; 12.632) |
| save-held | 2018.1 of 4,070 (102; 14.528) / 2018.0 of 4,070 (102; 14.651) | 2018.1 of 4,070 (102; 14.021) / 2018.0 of 4,070 (102; 13.958) | 4696.9 of 12,110 (370; 20.085) / 4696.9 of 12,110 (370; 19.857) | 4731.3 of 12,110 (370; 17.748) / 4696.9 of 12,110 (370; 18.752) |
| save-starved | 4048.1 of 4,070 (102; 31.096) / 4048.0 of 4,070 (102; 30.993) | 4047.9 of 4,070 (102; 31.122) / 4048.0 of 4,070 (102; 31.107) | 12087.1 of 12,110 (370; 31.424) / 12087.0 of 12,110 (370; 31.314) | 12088.1 of 12,110 (370; 31.366) / 12086.8 of 12,110 (370; 31.242) |
| save-second | 6029.8 of 6,070 (102; 30.979) / 6029.8 of 6,070 (102; 30.94) | 6029.8 of 6,070 (102; 30.911) / 6029.9 of 6,070 (102; 30.922) | 22110.0 of 22,150 (370; 30.942) / - | - / - |

Passes that carry the store's step, every group: count, the longest pass and the longest step, CPU cycles (ms), arm A / arm B:

| 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---:|---:|---:|---:|
| 30477: 123,345 (1.233); 96,082 (0.961) / 26876: 123,539 (1.235); 96,486 (0.965) | 19050: 123,503 (1.235); 95,835 (0.958) / 19050: 121,294 (1.213); 96,041 (0.960) | 40537: 131,058 (1.311); 96,423 (0.964) / 35701: 127,174 (1.272); 96,571 (0.966) | 25115: 126,044 (1.260); 96,278 (0.963) / 25120: 125,953 (1.260); 96,126 (0.961) |

### THE RETRY's age limit, THE TRANSMIT, THE TICK's cap and every pass class

This subsection is the record of 2026-11-05 (#665) at the code head `65a56d02`. Its legs ran on clean clones of `12e5ec56`, whose firmware is `65a56d02`'s; the commits after it change tests, plants, the harness's new control, comments, one named constant and the compile-time check that reads it, and documents, and the images they build are the legs' byte for byte. The subsection above is the record of `5e2651d5`.
Two of its statements no longer held when this note was written: a retried notice was then inside its 20 ms under any input, by construction, and the least margin it states, 0.101 ms, was taken before a staging that composes every channel's burst under input that leaves no pass empty: that staging put the 8x8 last SRP record past its 18 ms and one pass over the share, from a cause that predates THE RETRY ([the ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6634982529)). THE TIERS (#894) have since replaced the retry's, THE TRANSMIT's and SRP's bounds ([below](#the-tiers)): the first queued notice is a tier row, 14.72 ms within 20 at 1x1/1if and 21.11 ms at 8x8/2if at this head, stated 22 and reported (14.66 and 20.93 at #894's head); SRP's R5 and R6 are tier rows held to decision D's 90 ms, 75.84 and 73.36 ms at 1x1/1if at this head (74.07 and 69.86 at #894's); and `CTRL_LOOP_SRP_MS` is removed.

**THE RETRY's age limit.**
Under input that leaves no pass empty a held change-notice retry waited for the next aged step's pass, up to three ticks, on top of the 8 ms spacing, which put a retried notice past its 20 ms ([the ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6630265194)).
A held retry `CTRL_LOOP_RETRY_AGE_MS` (4 ms) past its time, on AECP's own millisecond clock from the earliest held retry, then took the next pass whole, before any input (`aecp_retry_aged`, `ctrl_loop.h`).
So a retry's round was committed within `CTRL_LOOP_RETRY_MS`, 4 + 3 x 2 = 10 ms, of its time, and a retried notice within 8 + 10 = 18 ms of its port's answer; `aecp_mbx.c` held the sum to `AECP_NOTICE_MS` at compile time.
`notice_window.py`'s groups time it from the port's answer, in the labelled `answering-later` arm, under `save-starved`'s input (every receive channel at its refill rate with its bursts, a grandmaster change as every pass starts) with a save in flight, at eight phases of the spacing, and each channel's longest record under that load is a row too:

CPU 100 MHz on sys (the product split CPU clock), bus 100 MHz; over the eight groups, the least to the most, ms, bold over the bound:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts | 8x8/2if, struct-ends layout |
|---|---:|---:|---:|---:|---:|---:|
| a retried notice, from its port's answer to its last recipient's commit | 20 | 12.30 to 12.41 | 12.32 to 13.20 | 12.54 to 12.99 | 12.47 to 13.51 | 12.77 to 12.84 |
| ACMP record, the longest held | 20 | 5.35 to 6.14 | 4.85 to 5.16 | 9.14 to 9.84 | 8.49 to 9.04 | 9.09 to 9.93 |
| ADP record, the longest held | 20 | 2.26 to 4.00 | 1.57 to 3.88 | 5.61 to 7.52 | 5.38 to 6.95 | 5.94 to 7.63 |
| MAAP record, the longest held | 20 | 2.60 to 3.40 | 2.38 to 3.28 | 5.02 to 5.72 | 4.79 to 5.17 | 4.93 to 5.78 |
| AECP record, the longest held | 20 | 10.03 to 10.81 | 9.39 to 9.77 | 15.76 to 16.43 | 14.77 to 15.53 | 15.75 to 16.45 |
| SRP record, the longest held | 18 | 10.74 to 10.88 | 10.23 to 10.42 | 16.48 to 17.11 | 15.98 to 16.46 | 16.58 to 17.10 |

With the age removed (`--mutation retry-ageless`, at this head's firmware) every group's notice is late, 30.29 to 30.32 ms at 1x1/1if and 30.66 to 30.88 ms at 8x8/2if, and the run prints `CONTROL retry-ageless caught` at both points.

**The composed burst under input that leaves no pass empty.**
The notice groups are the first to stage it: at the load's first instant every channel's bucket burst comes at once while a grandmaster change starts every pass, with a bound sink, 16 registrations an interface and a save in flight.
At `d0eef1cb`, at 8x8/2if, every group's last record of SRP's first burst was 19.047 to 19.666 ms after its commit, 18.975 to 19.421 ms on `65251a2f`'s firmware, and one pass was 201,540 cycles.
In `notice-retried-4` the 32 SRP records commit at +0.80 to +0.83 ms and the last is taken by the sixteenth pass that takes SRP's records, two a pass (D4(b)): 0.72 ms of the pass running, one pass of 1.23 ms that took no SRP record because a TICK record posted during it left the event level set at SRP's readiness check, the sixteen passes, 17.45 ms, and two aged retry rounds, 0.26 ms.
Five of the sixteen carry an MRPDU build a centisecond's join timers start, about 2.4 to 2.9 ms in all, and the last AECP record (19.657 ms against 20) waits behind the same passes.
So the lever that moves SRP, AECP and the heaviest pass together is to take the build out of every pass that takes a record.

**THE TRANSMIT.**
SRP's MRPDU build was then deferrable work of its own pass class (`ctrl_loop.h`, THE TRANSMIT; `srp_mbx.c`, `transmit`).
The loop marked a pass that took no record, at most `CTRL_LOOP_TX_EVENTS` (one) events and no centisecond before its polls (`tx_pass`), and called the build after them, before THE RETRY and THE STEP, whose deadline counts its time.
SRP's poll built nothing and declared nothing; the build's call made the interface's declarations and then built one MRPDU, the participants in turn, in the order the poll ran them before.
A centisecond, a received record, a walk that changes a binding's declaration, an unbinding that withdraws one, a Domain change or a new participant held a build, and the poll reported a held build owed.
Once SRP's tick has counted more than `CTRL_LOOP_TX_AGE` (two) centiseconds while it is held, the next pass after one not given whole was the build's alone, before any input, with THE RETRY's round after it; no two passes given whole ran back to back.
Its bound, `CTRL_LOOP_TX_MS`, from the hold to the end of the pass that takes it, under any input: three ticks, then seven passes of the share, 30 + 7 x 2 = 44 ms (before THE TIERS; under them it is the tx row's statement, 34 and 105 ms at that head, [below](#the-transmits-figure-at-two-interfaces-895); 34 and 99 at #894's head); every participant's owed MRPDU, one a call, was then within 2 x `MBX_N_IF` x 44 = 176 ms at two interfaces, inside the 200 ms JoinTime (IEEE 802.1Q Table 10-7). Under THE TIERS no such product is claimed: the MRP timer budget, `CTRL_LOOP_TX_BOUND_MS` (49 ms at the head's 19 cs join timer), holds the tx row at 1x1/1if, and at 8x8/2if the rows are reported, not held ([#890](https://github.com/kebag-logic/milan-fpga/issues/890)).
A frame a build left owed stayed the poll's (A3), one a pass, and a pass whose poll sent it built no other.
Three of that head's behaviours were kept by where the work then stood, each found against its own trace on the way: a Domain adopted in a record's pass would have left its VID unlicensed to the next poll, so the declarations run in the build's call, as they ran beside the build before (Milan 4.3.2); a reclaim before the declarations gave a retained receive's room to an adoption the head refused, so the reclaim follows them; and in a pass whose build does not follow, the poll reclaims, so a record the next pass takes finds the room.
`LoopBring.L18TransmitBindingRefusals`, `Loop.L19TheTransmitOnlyInAPassThatTakesNoRecord`, `Loop.L20AnAgedTransmitIsAPassOfItsOwn`, `Srp.TransmitWaitsForAPassThatTakesNoRecord`, `Srp.AHeldBuildTakesAPassOfItsOwnPastItsAge` and `Srp.AnOwedFrameComesBeforeTheBuild` held the rule at that head, with 43 planted defects, 24 in the loop and 19 in SRP's adapter, each failing its named test then.

**SRP's bound, and what THE TRANSMIT gives its records.**
`CTRL_LOOP_SRP_MS` stated SRP's bound beside `CTRL_LOOP_STEP_AGE`, `CTRL_LOOP_RETRY_MS` and `CTRL_LOOP_TX_MS`: min(T_svc = 20 ms, its ceiling), 18 ms, THE SHARE's nine passes ([FR_NFR.md 3.4.1](../reference/FR_NFR.md#341-control-service-budget-and-normative-timing) then). Under THE TIERS it is removed, and SRP's R5 and R6 are tier rows held to decision D's 90 ms: 74.07 and 69.86 ms at 1x1/1if ([below](#the-tiers)).
By pass class, no pass that took a record carried a build.
Beside the passes a record of SRP's admitted burst waited stood at most one pass given whole to an aged build, since two stood `CTRL_LOOP_TX_AGE` ticks apart, more than 18 ms (`srp_mbx.c` held the two to each other at compile time), at most one given whole to an aged step, three ticks apart, and the aged retries' passes, at least a millisecond and `CTRL_LOOP_RETRY_AGE_MS` apart.
That count did not reach the composed burst's own passes: its 32 SRP records at 8x8/2if, two a pass, were taken in sixteen, more than the nine THE SHARE counted, so that row fitted by the measured cost of those sixteen passes, not by the constants.
At that head it fitted: in the notice groups the last record of SRP's first burst was 16.48 to 17.11 ms after its commit at 8x8/2if, 15.98 to 16.46 ms with both drafts, and 10.23 to 10.88 ms at 1x1/1if; over every window staged, the last SRP record was at most 17.765 ms, a save's verify window opened one short of the age limit, arm A (the tables below).
A pass among those a record waited could still carry a build where it took no record at all: an event posted during it held SRP's records back (`srp_mbx.c`, `rx_order_ready`), and no other channel's record waited. A frame SRP owed was sent in place of a build, and owed centiseconds were dispatched by a pass that built none, so that was the one case, and the measured rows included it.
The same held of the four backlog windows, whose SRP ring was full: the row had fitted by measurement since the backlog windows were first staged, and that head did not change how it was bounded.

**THE TICK's cap.**
With THE TRANSMIT alone the notice groups' last SRP record fell to 16.790 ms and the last AECP record to 16.266 ms, but one pass was 195,756 cycles, 4,244 under the share: the pass that dispatches the 10 ms centisecond beside the burst's first records, about 43,000 cycles of the centisecond's consumers (lwSRP's timers and the walks after them) beside two records a channel (a labelled pre-check on the code head's working tree before this cap, not this head's measurement).
So a pass that dispatches a centisecond takes one record of a channel, `CTRL_LOOP_RX_PER_TICK_PASS`, and the rest wait for the next pass; THE BOUND's passes grow by one for each such pass among them.
`Loop.L21APassThatDispatchesACentisecondTakesOneRecordOfAChannel` holds it, with three plants; `rx-pass-unbounded` now plants the receive loop's bound and the cap together, since either alone still stops a pass at two records.

**The first registration.**
The heaviest pass that takes a record at this head is 190,420 cycles, the third pass of `backlog-adp@verify-0`'s window (8x8/2if, arm A), with eight events and the burst's records.
In the notice groups the heaviest is the burst's first pass that takes SRP's first two records, which register a Listener new to the participant: 188,980 cycles (`notice-retried-3`).
Traced by committed PC (`BUDGET_TRACE_AFTER`, on the code head's working tree, whose pass is the same 188,980 cycles), it spends about 40,000 cycles more than a later burst pass with the same records: lwSRP's attribute searches (`memcmp` 12,663 against 992, `find_attr`, `mrp_attr_registered_ports`), the adapter's walk (`mrp_attr_visit`, `registrations`, `snapshot`) and a block from the pool.
`memcmp` is already word-wise (`ctrl_mem.c`); the count is lwSRP's linear searches, which no pass class moves.

**Every pass class.**
THE SHARE's reason is that no pass may run past 2.0 ms; the ruling asks each kind of pass to sit at least 6,490 cycles under it, the swing the data layout alone made on the same records ([the ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6634982529)).
A pass's class is read off its `PASS` line: what it wrote (an event's or a channel's tail) says what it took, and its modules say which callbacks ran.
The heaviest measured pass of each class, CPU cycles and its margin under the 200,000-cycle share, over every group of every leg at this head, both arms pooled (CPU 100 MHz on sys, bus 100 MHz):

| Class | What it holds | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts | 8x8/2if, struct-ends layout |
|---|---|---:|---:|---:|---:|---:|
| records | takes a record: its events, its records, two a channel (one in a pass that dispatches a centisecond), and the polls | 116,176 (83,824 under; backlog-adp@verify-5) | 105,756 (94,244 under; backlog-adp@verify-5) | 190,420 (9,580 under; backlog-adp@verify-0) | 182,362 (17,638 under; backlog-adp@blank-aged2-2) | 189,156 (10,844 under; notice-retried-3) |
| events | takes events and no record: the polls, and at most one event beside THE TRANSMIT's build | 52,247 (147,753 under; notice-retried-0) | 50,444 (149,556 under; notice-retried-0) | 140,363 (59,637 under; save-starved) | 134,776 (65,224 under; save-starved) | 137,715 (62,285 under; save-starved) |
| none | takes nothing and writes to the mailbox: the polls' owed output, THE TRANSMIT's build, THE RETRY's round, THE STEP before its deadline | 128,083 (71,917 under; backlog-adp@blank-aged1-7) | 115,948 (84,052 under; notice-retried-7) | 171,351 (28,649 under; srp) | 131,973 (68,027 under; save-held) | 135,904 (64,096 under; save-held) |
| whole-step | given whole to an aged step: the step and THE RETRY's round | 97,378 (102,622 under; save-starved) | 97,160 (102,840 under; save-starved) | 97,347 (102,653 under; save-starved) | 97,806 (102,194 under; save-starved) | 98,174 (101,826 under; save-starved) |
| whole | given whole to an aged retry: one round | 9,610 (190,390 under; notice-retried-0) | 9,378 (190,622 under; notice-retried-3) | 12,571 (187,429 under; notice-retried-0) | 12,419 (187,581 under; notice-retried-7) | 13,186 (186,814 under; notice-retried-0) |
| whole-transmit | given whole to an aged build: one build and one round | - | - | - | - | - |
| idle | writes nothing to the mailbox: the polls with nothing owed, or THE STEP before its deadline (a run's longest) | 106,887 (93,113 under; acmp-notk) | 106,401 (93,599 under; backlog-adp@verify-0) | 118,647 (81,353 under; acmp-notk) | 117,495 (82,505 under; save-held) | 117,708 (82,292 under; backlog-adp@verify-0) |
| build | of the above, one that carries THE TRANSMIT's build or the poll's owed SRP frame | 128,083 (71,917 under; backlog-adp@blank-aged1-7) | 115,948 (84,052 under; notice-retried-7) | 171,351 (28,649 under; srp) | 134,776 (65,224 under; save-starved) | 137,715 (62,285 under; save-starved) |
| step | of the above, one that carries the store's step | 128,083 (71,917 under; backlog-adp@blank-aged1-7) | 115,948 (84,052 under; notice-retried-7) | 130,212 (69,788 under; acmp-notk) | 127,428 (72,572 under; save-held) | 127,657 (72,343 under; save-held) |

Every class sits at least 9,580 cycles under the share at both points, at the head's layout and at the struct-ends layout: the closest is a pass that takes a record at 8x8/2if, 190,420 cycles, 3,090 cycles more than the ruling's 6,490 under.
No staged group holds a pass given whole to an aged build, since a pass that takes no record comes before a build ages in every staging; `Loop.L20AnAgedTransmitIsAPassOfItsOwn` and `Srp.AHeldBuildTakesAPassOfItsOwnPastItsAge` make one.
It holds one build and one round and no poll, so at most the heaviest pass that carries a build and the heaviest round: 171,351 + 12,571 = 183,922 cycles at 8x8/2if and 128,083 + 9,610 = 137,693 at 1x1/1if.
The struct-ends layout ran the 8x8 notice groups and arm A's backlog windows, a save's windows from idle, its aged windows at the limit and the three saves; the classes whose heaviest falls in groups outside them, a pass that takes nothing in `srp` (171,351 cycles), and one that writes nothing and one that carries the store's step in `acmp-notk` (118,647 and 130,212), sit 28,649 cycles or more under the share.
The struct-ends layout moves THE RETRY's and THE TRANSMIT's fields to the ends of their structs, so the image's other data keep the offsets they had before them (a labelled scratch layout, not on this branch).

**The controls.**

- `--mutation transmit-beside-records` gives THE TRANSMIT's pass to every pass, so the build follows the polls of a pass that takes the composed burst's records, as before THE TRANSMIT. At 8x8/2if, in the eight notice groups, every group's longest held SRP record is 19.59 to 20.11 ms, over its 18 ms, the longest AECP record 18.40 to 19.17 ms, with no pass over the share, and the run prints `CONTROL transmit-beside-records caught`.
- `--mutation retry-ageless`, above: `CONTROL retry-ageless caught` at both points.
- `--mutation store-step-aged-heavier` holds the CPU 0.8 ms longer in the pass given whole to an aged step. On the verify's eight aged windows at the limit, 8x8, arm A, every window's last SRP record is over 18 ms, 18.137 to 18.568 ms, with no pass over the share, and the run prints `CONTROL store-step-aged-heavier caught`.

**The rows at this head.**

CPU 100 MHz on sys (the product split CPU clock), bus 100 MHz. Cells are arm A / arm B, ms, bold over the bound.

The four backlog windows:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, first | 20 | 0.82 / 0.79 | 0.73 / 0.73 | 1.34 / 1.35 | 1.25 / 1.32 |
| ADP record, first | 20 | 0.86 / 0.84 | 0.77 / 0.78 | 1.39 / 1.39 | 1.29 / 1.36 |
| MAAP record, first | 20 | 0.84 / 0.82 | 0.75 / 0.76 | 1.37 / 1.37 | 1.27 / 1.34 |
| AECP record, first | 20 | 0.86 / 0.83 | 0.77 / 0.77 | 1.38 / 1.38 | 1.28 / 1.36 |
| SRP record, first | 18 | 3.05 / 2.96 | 2.76 / 2.78 | 5.49 / 5.42 | 5.10 / 5.36 |
| ACMP record, last | 20 | 5.16 / 5.19 | 4.61 / 4.68 | 8.47 / 8.90 | 8.19 / 8.06 |
| ADP record, last | 20 | 3.66 / 3.70 | 3.32 / 3.35 | 6.58 / 6.77 | 6.16 / 6.33 |
| MAAP record, last | 20 | 3.65 / 3.74 | 3.31 / 3.39 | 5.49 / 5.43 | 5.11 / 5.36 |
| AECP record, last | 20 | 10.01 / 10.27 | 9.39 / 9.62 | 14.21 / 15.28 | 13.55 / 13.98 |
| SRP record, last | 18 | 10.81 / 10.55 | 10.18 / 9.89 | 16.45 / 15.72 | 14.68 / 15.15 |
| an ACMP command behind a full acmp ring | 20 | 3.78 / 3.66 | 3.38 / 3.40 | 7.11 / 6.81 | 6.33 / 6.89 |
| an ENTITY_AVAILABLE behind a full adp ring | 20 | 2.94 / 2.85 | 2.61 / 2.58 | 4.69 / 5.49 | 5.01 / 4.95 |
| an ENTITY_AVAILABLE behind the adp ring, its bucket refilling (observed) | 20 | 0.08 / 0.14 | 0.09 / 0.05 | 0.09 / 0.18 | 0.08 / 0.09 |
| an event behind 15 others | 20 | 0.97 / 0.94 | 0.88 / 0.89 | 1.51 / 1.51 | 1.40 / 1.50 |
| AECP record, last, in the owed window | 20 | **63.03** / **62.97** | **62.91** / **63.00** | **64.81** / **64.87** | **64.78** / **64.96** |
| a response with 7 frames owed ahead of it | 20 | **62.16** / **62.13** | **62.07** / **62.13** | **63.55** / **63.62** | **63.56** / **63.66** |
| an ACMP command behind the owed input | 20 | **never** / **never** | **never** / **never** | **never** / **never** | **never** / **never** |

A save's windows opened from idle (save_window.py), 24 at each leg:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, first | 20 | 1.52 / 1.45 | 1.44 / 1.42 | 1.86 / 1.83 | 1.77 / 1.87 |
| ADP record, first | 20 | 1.51 / 1.44 | 1.43 / 1.41 | 1.85 / 1.82 | 1.76 / 1.86 |
| MAAP record, first | 20 | 1.55 / 1.47 | 1.46 / 1.45 | 1.89 / 1.85 | 1.79 / 1.90 |
| AECP record, first | 20 | 1.56 / 1.48 | 1.47 / 1.46 | 1.90 / 1.86 | 1.80 / 1.91 |
| SRP record, first | 18 | 2.72 / 2.58 | 2.50 / 2.47 | 4.22 / 3.70 | 3.89 / 3.70 |
| ACMP record, last | 20 | 6.12 / 5.89 | 5.59 / 5.45 | 9.35 / 9.26 | 8.42 / 8.57 |
| ADP record, last | 20 | 4.68 / 4.41 | 4.17 / 4.12 | 7.02 / 7.13 | 6.45 / 6.62 |
| MAAP record, last | 20 | 4.61 / 4.44 | 4.21 / 4.16 | 6.41 / 6.63 | 6.08 / 6.41 |
| AECP record, last | 20 | 10.68 / 11.05 | 10.18 / 10.25 | 15.64 / 15.94 | 14.19 / 15.05 |
| SRP record, last | 18 | 11.59 / 11.26 | 11.05 / 10.74 | 17.52 / 16.44 | 15.08 / 15.53 |
| an ENTITY_AVAILABLE behind a full adp ring | 20 | 3.88 / 3.55 | 3.38 / 3.34 | 5.76 / 5.86 | 5.30 / 5.45 |

A save's windows opened with the step's age at its limit, two (save_window.aged_window), 24 at each leg:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, first | 20 | 1.17 / 0.79 | 1.02 / 1.09 | 1.28 / 1.65 | 1.52 / 1.62 |
| ADP record, first | 20 | 1.16 / 0.78 | 1.01 / 1.08 | 1.27 / 1.64 | 1.51 / 1.61 |
| MAAP record, first | 20 | 0.90 / 0.81 | 0.75 / 1.11 | 1.31 / 1.28 | 1.20 / 1.27 |
| AECP record, first | 20 | 0.91 / 0.82 | 0.76 / 1.12 | 1.32 / 1.29 | 1.21 / 1.28 |
| SRP record, first | 18 | 2.41 / 2.30 | 2.11 / 2.13 | 4.17 / 3.61 | 4.19 / 3.49 |
| ACMP record, last | 20 | 6.79 / 6.57 | 6.19 / 6.02 | 10.16 / 10.06 | 9.19 / 9.34 |
| ADP record, last | 20 | 5.37 / 5.20 | 4.87 / 4.78 | 7.97 / 7.92 | 7.40 / 7.39 |
| MAAP record, last | 20 | 4.53 / 4.37 | 4.11 / 4.03 | 6.51 / 6.41 | 6.04 / 6.16 |
| AECP record, last | 20 | 11.17 / 11.29 | 10.52 / 10.61 | 16.26 / 16.63 | 14.51 / 15.52 |
| SRP record, last | 18 | 11.92 / 11.62 | 11.22 / 11.20 | 17.66 / 17.29 | 15.68 / 16.31 |
| an ENTITY_AVAILABLE behind a full adp ring | 20 | 4.57 / 4.41 | 4.14 / 4.06 | 6.67 / 6.65 | 6.25 / 6.22 |

The same one short of it, one, 24 at each leg that ran them (both arms, without the drafts):

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ACMP record, first | 20 | 1.17 / 1.12 | - / - | 1.28 / 1.64 | - / - |
| ADP record, first | 20 | 1.16 / 1.11 | - / - | 1.27 / 1.63 | - / - |
| MAAP record, first | 20 | 0.86 / 0.83 | - / - | 1.30 / 1.28 | - / - |
| AECP record, first | 20 | 0.87 / 0.84 | - / - | 1.31 / 1.29 | - / - |
| SRP record, first | 18 | 3.12 / 2.16 | - / - | 5.03 / 3.58 | - / - |
| ACMP record, last | 20 | 6.01 / 5.93 | - / - | 9.30 / 9.08 | - / - |
| ADP record, last | 20 | 4.58 / 4.56 | - / - | 7.05 / 6.95 | - / - |
| MAAP record, last | 20 | 4.00 / 3.80 | - / - | 6.25 / 6.05 | - / - |
| AECP record, last | 20 | 10.42 / 10.54 | - / - | 16.28 / 16.56 | - / - |
| SRP record, last | 18 | 12.23 / 10.78 | - / - | 17.77 / 17.33 | - / - |
| an ENTITY_AVAILABLE behind a full adp ring | 20 | 3.78 / 3.78 | - / - | 5.74 / 5.67 | - / - |

save-held, every receive channel at its refill rate with its bursts:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ADP record, every channel at its refill rate, the longest | 20 | 2.78 / 2.72 | 2.29 / 2.28 | 4.65 / 4.61 | 4.25 / 4.42 |
| ACMP record, every channel at its refill rate, the longest | 20 | 4.33 / 4.25 | 3.68 / 3.64 | 8.18 / 7.46 | 6.96 / 7.70 |
| AECP record, every channel at its refill rate, the longest | 20 | 5.52 / 5.48 | 5.01 / 5.03 | 10.56 / 10.34 | 9.04 / 9.63 |
| MAAP record, every channel at its refill rate, the longest | 20 | 2.97 / 2.75 | 2.50 / 2.55 | 5.14 / 5.09 | 4.62 / 4.82 |
| SRP record, every channel at its refill rate, the longest | 18 | 8.49 / 8.02 | 7.11 / 7.05 | 14.53 / 14.32 | 12.74 / 13.59 |

save-starved, the same and a grandmaster change as every pass starts:

| Row | Bound, ms | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|---:|
| ADP record, every channel at its refill rate, the longest | 20 | 2.86 / 2.81 | 2.37 / 2.60 | 4.74 / 4.70 | 4.34 / 4.63 |
| ACMP record, every channel at its refill rate, the longest | 20 | 4.48 / 4.42 | 3.82 / 4.04 | 8.39 / 7.65 | 6.98 / 7.91 |
| AECP record, every channel at its refill rate, the longest | 20 | 6.13 / 6.06 | 5.64 / 5.65 | 11.23 / 10.99 | 9.67 / 10.38 |
| MAAP record, every channel at its refill rate, the longest | 20 | 2.92 / 2.87 | 2.68 / 2.59 | 5.27 / 5.22 | 4.73 / 4.94 |
| SRP record, every channel at its refill rate, the longest | 18 | 8.65 / 8.61 | 8.00 / 7.94 | 15.08 / 14.90 | 13.59 / 14.26 |

The share is 2.0 ms. Passes over it, of the work passes run, and the longest in ms, arm A / arm B:

| Groups | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|
| The four backlog windows | 0 of 1315, 1.14 / 0 of 1272, 1.11 | 0 of 1318, 1.04 / 0 of 1273, 1.03 | 0 of 1355, 1.63 / 0 of 1311, 1.85 | 0 of 1362, 1.53 / 0 of 1312, 1.81 |
| A save's windows from idle | 0 of 12644, 1.16 / 0 of 8798, 1.12 | 0 of 12640, 1.13 / 0 of 8796, 1.12 | 0 of 22645, 1.90 / 0 of 11936, 1.86 | 0 of 22731, 1.77 / 0 of 11937, 1.81 |
| Aged windows at the limit | 0 of 25748, 1.15 / 0 of 22572, 1.12 | 0 of 25715, 1.13 / 0 of 22195, 1.12 | 0 of 29414, 1.90 / 0 of 19133, 1.87 | 0 of 30654, 1.78 / 0 of 18234, 1.82 |
| Aged windows one short of it | 0 of 23328, 1.28 / 0 of 20074, 1.20 | 0 of 0, 0.00 / 0 of 0, 0.00 | 0 of 28096, 1.90 / 0 of 17786, 1.87 | 0 of 0, 0.00 / 0 of 0, 0.00 |
| save-held | 0 of 3426, 1.13 / 0 of 3429, 1.13 | 0 of 3439, 1.11 / 0 of 3433, 1.12 | 0 of 8623, 1.66 / 0 of 8638, 1.65 | 0 of 8678, 1.57 / 0 of 8665, 1.61 |
| save-starved | 0 of 42843, 0.97 / 0 of 42843, 0.97 | 0 of 43204, 0.97 / 0 of 41993, 0.97 | 0 of 57407, 1.69 / 0 of 58001, 1.67 | 0 of 58295, 1.60 / 0 of 52030, 1.64 |
| save-second | 0 of 81422, 0.96 / 0 of 81198, 0.97 | 0 of 81075, 0.97 / 0 of 78972, 0.96 | 0 of 129900, 1.31 / 0 of 0, 0.00 | 0 of 0, 0.00 / 0 of 0, 0.00 |
| Every group run | 0 of 199801, 1.28 / 0 of 180796, 1.20 | 0 of 168001, 1.13 / 0 of 157272, 1.12 | 0 of 286852, 1.90 / 0 of 117430, 1.87 | 0 of 122348, 1.78 / 0 of 92803, 1.82 |

Saves, ms from the change to durable against the stated worst case, arm A / arm B (steps; longest gap between flash steps, ms):

| Group | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|
| save | 2018.4 of 4,070 (102; 10.95) / 2018.5 of 4,070 (102; 10.988) | 2018.4 of 4,070 (102; 10.946) / 2018.5 of 4,070 (102; 10.843) | 4697.3 of 12,110 (370; 11.3) / 4698.2 of 12,110 (370; 11.367) | 4698.2 of 12,110 (370; 11.322) / 4697.3 of 12,110 (370; 11.28) |
| save-held | 2018.2 of 4,070 (102; 14.206) / 2018.3 of 4,070 (102; 14.275) | 2018.2 of 4,070 (102; 13.966) / 2018.3 of 4,070 (102; 13.935) | 4696.9 of 12,110 (370; 18.923) / 4730.9 of 12,110 (370; 18.217) | 4707.9 of 12,110 (370; 17.255) / 4696.9 of 12,110 (370; 18.348) |
| save-starved | 4048.1 of 4,070 (102; 31.043) / 4048.2 of 4,070 (102; 31.119) | 4048.1 of 4,070 (102; 30.893) / 4048.2 of 4,070 (102; 30.959) | 12087.0 of 12,110 (370; 31.092) / 12087.9 of 12,110 (370; 31.1) | 12087.9 of 12,110 (370; 31.115) / 12086.7 of 12,110 (370; 31.106) |
| save-second | 6029.8 of 6,070 (102; 30.948) / 6029.9 of 6,070 (102; 30.937) | 6029.9 of 6,070 (102; 30.895) / 6029.8 of 6,070 (102; 30.927) | 22110.1 of 22,150 (370; 31.041) / - | - / - |

Aged windows: the least margin and its row, the aged steps among their records (count, the longest aged pass, CPU cycles (ms), and the kinds), per age, arm A / arm B:

| Age | 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---|---:|---:|---:|---:|
| 2 | 6.077 (11.923, program-aged2-7); 24 aged in 24, longest 90,231 (0.902), issue/read-back / 6.380 (11.620, program-aged2-7); 24 aged in 24, longest 83,253 (0.833), issue/read-back | 6.776 (11.224, blank-aged2-7); 24 aged in 24, longest 89,359 (0.894), issue/read-back / 6.798 (11.202, blank-aged2-0); 24 aged in 24, longest 83,413 (0.834), issue/read-back | 0.335 (17.665, verify-aged2-4); 24 aged in 24, longest 85,164 (0.852), issue/read-back / 0.713 (17.287, verify-aged2-4); 24 aged in 24, longest 83,661 (0.837), issue/read-back | 2.318 (15.682, verify-aged2-7); 24 aged in 24, longest 85,683 (0.857), issue/read-back / 1.693 (16.307, verify-aged2-7); 24 aged in 24, longest 84,117 (0.841), issue/read-back |
| 1 | 5.771 (12.229, blank-aged1-7); 0 aged in 24 / 7.218 (10.782, blank-aged1-5); 0 aged in 24 | - / - | 0.235 (17.765, verify-aged1-7); 14 aged in 24, longest 84,053 (0.841), issue/read-back / 0.674 (17.326, verify-aged1-7); 13 aged in 24, longest 83,311 (0.833), issue/read-back | - / - |

Passes that carry the store's step, every group: count, the longest pass and the longest step, CPU cycles (ms), arm A / arm B:

| 1x1/1if | 1x1/1if, with both drafts | 8x8/2if | 8x8/2if, with both drafts |
|---:|---:|---:|---:|
| 30478: 128,083 (1.281); 96,212 (0.962) / 26876: 120,051 (1.201); 95,990 (0.960) | 19050: 113,084 (1.131); 96,078 (0.961) / 19050: 112,416 (1.124); 96,030 (0.960) | 40519: 130,212 (1.302); 95,999 (0.960) / 35688: 126,891 (1.269); 95,746 (0.957) | 25123: 125,743 (1.257); 95,873 (0.959) / 25120: 127,428 (1.274); 96,034 (0.960) |

A window opened from idle still takes no aged step among its records at this head: its longest drain, from its opening to the end of the pass that releases its last record, is 17.559 ms (8x8/2if, arm A, `backlog-adp@program-2`), 2.441 ms short of the two ticks before its third centisecond.

### The queued notices at stated costs, and the first notice

A stated cost is an upper bound: a notice's, a round's cold start's and a pass given whole's are each the most measured over every instance plus 5 %, rounded up to 5 us, and the CPU budget harness fails a round or a pass over its stated cost (#665); a refused attempt's, `AECP_ATTEMPT_US` (34 us), is held by the round check and restated only at 8x8/1if, 25 us, with its cold start ([#894's round 3 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6878014227), item 1; [THE SHAPES and 8x8/1if](#the-shapes-and-8x81if)).
THE RETRY's round is admitted at `AECP_ROUND_COLD_US` once and `AECP_NOTICE_US` a notice, the line over every round measured: 85 and 255 us at 1x1/1if, 185 and 365 us at 8x8/2if, and 165 and 255 us at 8x8/1if (`aecp_mbx.h`; the cold start and a refused attempt stated for each shape in THE SHAPES, `ctrl_loop.h`).
The cold start at 8x8/2if is the one exception to the 5 %, by the [maintainer-delegated decision of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6842347916). It is 185 us, 2.7 % over the most measured, 180.16 us: a round of no notice beside two refused attempts in the `answering-every-port` arm, on the image that merged `dev-soft-core` `0fb66211`, where it was 165 us.
The decision's reason was the loop search's, before THE TIERS retired it: 185 us was the most THE RETRY's search held the first notice to 22 ms at (`AECP_QUEUED_FIRST_MS`), and at 186 us its binding pass, a build of one carrying a round's cold start, five refused attempts and a notice beside THE SHARE's margin, was over THE SHARE, which it filled exactly at 185: 185 + 5 x 34 + 1,215 + 365 + 65 = 2,000 us. Under THE TIERS the 8x8/2if first queued notice is a tier row, 21.11 ms by every source at this head (20.93 at #894's), stated 22 ms and reported (#890); the decision and its 185 us stand.
The exception expires at the 8x8/2if flip: [#890](https://github.com/kebag-logic/milan-fpga/issues/890) closes only with a measured cold start of at most 176.1 us, or on a new owner decision.
[`round_grade.py`](../../tb/verilator/ctrl_service_budget/round_grade.py) holds every round, its `round_of` span, to those costs and `AECP_ATTEMPT_US` a refused attempt, its notices and attempts counted from the calls inside it.
A pass given whole to an aged step, a build of both of an interface's MRPDUs or a build of one is stated at 975, 1,010 and 735 us at 1x1/1if (430 before #894's round 7, below), and 1,030, 1,995 and 1,215 us at 8x8/2if (`ctrl_loop.h`; [`whole_grade.py`](../../tb/verilator/ctrl_service_budget/whole_grade.py) holds each). At 1x1/1if the two builds were restated by the rule on the image that merged `dev-soft-core` `0fb66211`, whose heaviest were 96,033 and 40,700 CPU cycles (900 and 405 us before; the build of one restated since, [below](#the-contingent-moves-908) and [below](#the-final-passs-restatements)). The build of both is SRP's declarations of every stream after a link comes up, the `srp` group's: 96,033 CPU cycles at 1x1/1if on that image (85,420 before THE TIERS and 90,543 under them, whose check of tier 1 before a pass given whole it carries) and 189,591 at 8x8/2if.
At those costs a round's own pass carries seven notices at 1x1/1if and four at 8x8/2if.

Before the tiers, a search of the loop's choices (`ctrl_retry_search.py`) held these queues to bounds derived from the loop's constants, 22 ms at 1x1/1if and 62 ms at 8x8/2if. Under THE TIERS ([below](#the-tiers)) a round waits behind tier 1 and SRP's records, so that derivation no longer describes the loop, and the search is retired: the queued notices are tier rows, solved by every source at the built design's slice ([`rows_tiers.py`](../../tb/verilator/ctrl_service_budget/rows_tiers.py)).

| Bound | 1x1/1if | 8x8/2if |
|---|---:|---:|
| the first notice of a queue, from its port's answer (`AECP_QUEUED_FIRST_MS`) | 14.72 ms by every source at this head, held to 20 (14.69 with AECP's REBOOT merged on #894's head, #871; 14.66 at #894's head; 14.60 at `12180198`'s 1,200 us slice) | 21.11 ms by every source at this head, stated 22 (20.93 at #894's head; 20.25 at `12180198`) |
| every notice queued behind it (`AECP_QUEUED_MS`) | 136.65 ms by every source at this head, held to 140 (134.74, held to 135, with AECP's REBOOT merged on #894's head, #871; 127.21, held to 130, at #894's head; 91.59, held to 125, at `12180198`'s 1,200 us slice) | 857.77 ms by every source at this head, stated 62, ceiling 70 (806.60 at #894's head; 647.23 at `12180198`) |

At 1x1/1if the first notice's bound is decision D's 20 ms ([decision](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6759183115)), and the last's is 130 ms at this head (`AECP_QUEUED_MS`), the queued rule's figure for its row of 127.43 ms at the slice rule's 950 us on the composed train with #977, its walk at 35 us, as for its row once the owner's decision of 2026-11-20 restated its notice path ([#665](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-7044585511), ruling item 4; [below](#the-notice-path-restated-on-the-srp-cut-665)), under the owner's 140 ms, which it was at SRP's Talker declarations' composition ([#895's ruling of 2026-11-15 on round 7B's stop](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6892130675), item 1), [#894's amendment](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6862465874)'s 130 ms on #894's head (135 ms with AECP's REBOOT merged on it, #871) and decision D's 125 before it; at 8x8/2if the stated figures stand, the 22 ms the [maintainer's decision of 2026-11-08](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6718341163) allows and the ceiling of [2026-11-07](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6707464945), its rows by every source reported, not held, by the [owner's decision of 2026-11-12](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6814835849), owed to #872 ([FR_NFR.md 3.4.1](../reference/FR_NFR.md#341-control-service-budget-and-normative-timing)).

### The polls by source

Every ordinary pass runs every module's poll, and the response-time method of round 21 charged each ordinary pass the polls' heaviest measured instance, 800 us at 8x8/2if and 365 us at 1x1/1if.
That instance was not a poll's: of its 75,836 CPU cycles (`notice-burst-2`, 8x8/2if), 22,473 are the firmware's seven polls and about 53,000 the `answering-every-port` fixture's own poll after them, which marks every notice the model holds once, as a test's stimulus.
The polls are split by source (#665, the [round 22 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6724377734), item 1): a pass's polls less its heavy items are its base, which every ordinary pass runs and is charged, and each heavy item is its own function that its module enters only once its source has posted it, charged by its own arrival bound.
The firmware already runs each item as its own function, which does its work only once its source has posted it (ACMP's poll and AECP's `transmit` are entered every pass and return at once when nothing is owed, so an instance of those is a call that committed a frame of its channel), so this changes no code: at 8x8/2if the image's `rom` held 122,868 bytes in the `answering-every-port` arm at round 24's head, 12 bytes under the granule past which the ledgered 57.5 tiles ([section 5](#5-fit)) would not hold, and a loop that dispatched the items itself would not fit there. The retained receive's retry rule (round 25, item 1) adds about 104 bytes of code, so `struct srp_mbx` now ends with its two frame buffers, which put every other field within a load's reach of the adapter's address: the arm held 122,556 bytes then, 324 under the granule (`answering-later` 122,400, `answering-ports` 122,416, arm A 122,248). The merge of `dev-soft-core` `1d6bf555` added 8 bytes to the image (ENTITY's `available_index`), which put the arm 4 bytes over; the arm's AVB and counters readers now share its path reader, which answers as they did, 16 bytes less.
[`poll_grade.py`](../../tb/verilator/ctrl_service_budget/poll_grade.py) holds each pass's base and each item to its stated cost, the most measured over every group plus 5 %, rounded up to 5 us, and its two plants run a heavy item in the base and a heavier item ([the harness's controls](../../tb/verilator/ctrl_service_budget/README.md#controls-and-self-test)).
The base's stated figure is a share of the time budget and no deadline (#1315): it is at most the largest base at which every held row still holds, 230 us at 1x1/1if and 365 us at 8x8/1if ([`base_bound.py`](../../tb/verilator/ctrl_service_budget/base_bound.py)).
At 8x8/2if, whose rows are reported (#872), it is the highest of eight link layouts, 36,181 cycles, plus 5 %: 380 us. It was 345 us, from one layout, and three of the eight are over that.
With it the tx row there is 108.18 ms, so `CTRL_LOOP_TX_MS` states 109 ms at two interfaces. A withdrawn Talker's hold-off counts that figure in whole centiseconds and keeps its 2,970 cs.
A change is judged apart from it, over eight link layouts ([`link_layouts.py`](../../tb/verilator/ctrl_service_budget/link_layouts.py)).

| Item | Function | Source, and its arrival bound in a window of W | 1x1/1if, us, at the head (round 22's) | 8x8/2if, us, at the head (round 22's) |
|---|---|---|---:|---:|
| the base | a pass's polls, from ADP's poll's entry to SRP's delivery's return, less the items inside | every ordinary pass | 205 (155) | 325 (280) |
| withdraw | `srp_mbx.c` `reset_interface`, in the poll that sees the link level change | a link change, one an interface (R5's) | 90 | 245 |
| rebuild | `open_interface`, one interface a poll | a link change, one an interface (R5's) | 290 | 690 (630) |
| walk | lwSRP's `mrp_attr_visit`, from a stale interface's snapshot | a centisecond of lwSRP's timers (`tick_ms`) or a build's declarations (THE TRANSMIT, a JoinTime a participant: IEEE 802.1Q-2018 10.7.4.1), one an interface an ordinary pass | 35 (20) | 60 |
| reclaim | lwSRP's `mrp_reclaim`, two participants an interface | an SRP record or a build | 25 | 35 |
| retained | `apply_receive` of a record its participant refused for storage, one waiting at a time | an SRP record (`mailbox.yaml` `rate`), retried only once the pool or an attribute changed since its refusal, at most once a centisecond, until it expires | 285 (250) | 365 (395) |
| mrpdu | `build_mrpdu` of an MRPDU a build left owed (A3) | two a build | 735 (405) | 1,215 |
| acmp | ACMP's poll, a call that committed an ACMP frame (A3) | ACMP's and ADP's records (`mailbox.yaml` `rate`) and ACMP's TMR_NO_RESP (Milan v1.2 5.5.2.3, Table 5.26) | 55 (65) | 70 (185) |
| aecp | AECP's `transmit`, a call that committed an AECP frame | AECP's records (`mailbox.yaml` `rate`) and the registrations' probes (Milan v1.2 5.4.5.3) | 210 (225) | 275 (340) |

Each figure in parentheses was round 22's, the most measured over every group of arm A and the `answering-every-port` arm, 3,645,481 and 2,129,314 polls sections at 1x1/1if and 8x8/2if, plus 5 % (the heaviest base was `notice-burst-5`'s at both points, 14,507 and 26,627 CPU cycles). Each head figure is `poll_grade.STATED_US`, restated by the same rule as later rounds measured (the #32 table and #810's merge below).
No group stages a retained record or an MRPDU its ring refused, so those two have no measured line: a retained record's retry is the apply an SRP record's handler makes, stated at the SRP record's cost, and an owed MRPDU is a part of a build of one, stated at that pass's cost (`CTRL_LOOP_BUILD_ONE_PASS_US`).
An ordinary pass runs each item at most once, or once an interface (the withdrawal and the walk) and twice an interface (lwSRP's reclaim), so in a window of a few ordinary passes each item's arrival bound is nearly that count a pass: the split takes the charge off the passes, not off the window.
By the response-time method, with the base and each item at its stated cost and arrival bound, R4, R5 and R6 did not fit at either point, nor at the 32x32/2if model point: THE RETRY's firm rounds beside records, SRP's own burst and the other channels' records dominate them (#665, round 22). The flip check now holds those rows to decision D's tier bounds at each point's flip ([below](#the-long-window-load)).

### The long-window load

Since #977 ([its ruling of 2026-11-23](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7091882145), item 1, option (a)) a peer's Talker registrations are a term of their own at the points that measure them, 1x1/1if and 8x8/1if (`load_grade.REGISTRATION_US`): every input's Talker in each of three MRPDUs a 1.5 x JoinTime (IEEE 802.1Q-2018 10.7.11; Milan v1.2 Table 4.3's least JoinTime, 180 ms), each a kind replacement (35.2.6) that registers anew, at a Talker's share of its record's apply past the unit and of THE SETTLE after it, 135 us at 8x8/1if and 120 at 1x1/1if. They are measured over the CPU budget harness's registering groups, in both arms that run them, on round 6's image. That image has tsn-c-stack `175cf9e0` (THE SETTLE's cut, from `f71c8870`: an ACMP entry's completion walks only its marked sinks and builds the saved record and the reported view only where they changed), the join timer's fix, and the hot list relearned on it (the registrar walk at 120 and 35 us, `poll_grade.py`, since no registering record walks its sinks). At 8x8/1if THE SETTLE is at most 4,111 cycles a sink, and a Talker all in at most 12,712 (5,444 and 13,877 on round 3's image, 150 us). At 1x1/1if a Talker is at most 11,150 cycles, the answering-ports arm's (115 us on round 5's image, 10,826). 8x8/1if's load is then 0.757 against its 0.76 ([the owner's decision of 2026-11-25](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7160202807), raised from 0.75, and 0.77 since [its decision of 2026-11-27](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7213594113): the record's own share past the unit, 90 to 95 us a Talker, holds the load at 0.753 whatever THE SETTLE costs; 0.744 without the term); 1x1/1if's load is 0.518 at the pin (0.515 at the donor's costs) against its 0.70.
**The alone records** ([#977's ruling of 2026-11-27 on the alone records](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7216582862)). A record THE DRAIN takes alone, its charge past the slice (at 8x8/1if the swap's and the JoinIn of both kinds, 18 values, 2,625 us), is held by neither its charge nor the slice, and the slice statement stays. Each shape states that pass instead, from the pass's start to the record's end, by the rule over every group of every arm and at most 1,935 us (`CTRL_LOOP_ALONE_US`; item 1): 1,840 us at 8x8/1if (174,819 cycles on `e62e1936`'s images, 171,622 since), and 925 us at 1x1/1if (87,826 cycles, backlog-adp's aged window), under its 950 us slice. `slice_grade.py` holds a pass of one SRP record to the larger of the two and a pass of more to the slice. The rows by every source open on the larger, with THE SETTLE of that record a term beside it (`rows_grade.ROW_COSTS`; item 3): 105 us at 1x1/1if, and 425 us at 8x8/1if, the ruling's 415 restated by the rule for the 40,049 cycles measured in the swap. At 8x8/1if the polls' base is 350 us and the walk 150 us (33,137 and 14,270 cycles in the swap on `e62e1936`'s images; item 2). A finer split of the delivery was not taken, since one binding change or one loss completion alone already exceeds 300 us. A pass that carries a record alone makes no binding change, and the next delivery of a pass that took no SRP record owes it (item 4; `ctrl_app_srp.c`, `deliver`; test D6, its plant, and the `srp-register-both-owed` group). The rows are then 79.49 ms for THE TRANSMIT at 8x8/1if (79.48 at the ruling's 415 us SETTLE), against its figure `CTRL_LOOP_TX_MS`, 80 ms, the cap, approved by [the owner's decision of 2026-11-27](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7217388999) (item 5; every product image is byte-identical whether the figure is 77 or 80 ms, and the hold-off stays 8 cs). At 1x1/1if they are 29.51 ms for ACMP (30), 48.08 for txL (49) and 133.91 for the last queued notice (135). The registration cost restated by the rule over every registering group on the relearned images is 190 us at 8x8/1if (17,921 cycles a Talker, the JoinIn of both kinds) and 185 at 1x1/1if (17,578). The deliveries each registering record defers are a term of their own (above). The window is the delivery bound's own: the record's pass and the 2 x n_sinks deliveries after it. The baseline is the median polls base of the ordinary passes in the 50 ms after the window, since those passes carry none of the deferred work, while a median taken before the record also counts the base work of what came before it. Each record is taken from its own tagged receive commit on SRP's channel, 44 records at each point over both arms, and a transmit probe, whose input is another record's commit, is not one; a record with no such commit, more than one, or one on another channel would be refused. Over that baseline, a sink's share of a record's delivering passes is at most 15,104 cycles at 8x8/1if (the answering-ports arm's swap, 135,935 cycles over an after-median of 12,089), 160 us by the rule, and 18,778 at 1x1/1if (the answering-ports arm's JoinIn of both kinds with a change owed), 200 us. That is the gate's floor (`DELIVERY_MEASURED`). Beside it, and not graded, are the same figures over the median of the 50 ms and of the 500 ms before the record (`DELIVERY_BESIDE`): 11,573 and 13,642 cycles at 8x8/1if, 125 and 145 us, and 18,076 and 18,765 at 1x1/1if, 190 and 200 us. With both terms the loads are 0.782 at 8x8/1if (0.766 without the deliveries, 0.779 and 0.781 at the two before-record costs), against the ceiling of 0.80 (#1315), and 0.533 at 1x1/1if, against the same. The JoinIn of both kinds takes the longest pass at 8x8/1if, 193,036 cycles, 3.5 % under THE SHARE's 200,000. The 8x8/1if load is held by the flip check against its ceiling (`flip_grade.FLIP`), and `load_grade.py` refuses the load without the deliveries term, at half its rate, at no cost, or under its measured floor (`load_deliveries.py`). The load is not a schedulability verdict and counts no pass's base. The rows by every source charge every counted pass its stated base, and that is where a base's growth shows: the 8x8/1if base at 300 instead of 350 us leaves the load as it is, and the tx row at 77.89 instead of 79.49 ms.
A row's bound counts every source's arrivals in its window. At or above a load of 1.0, the work the sources bring in a long window is more than the CPU does in it, so no order of the work and no window length bounds a row. [`load_grade.py`](../../tb/verilator/ctrl_service_budget/load_grade.py) computes that load at 1x1/1if, 8x8/2if, 8x8/1if and 32x32/2if. It holds 1x1/1if to 0.80 (#1315), which leaves room for the rows: for merge, at this tree's TSN stack pin and with tsn-c-stack #32, each column held and named in what the gate finds (#665, the round 28 ruling, item 1). 8x8/2if and 8x8/1if are held to the same 0.80 by the flip check, [`flip_grade.py`](../../tb/verilator/ctrl_service_budget/flip_grade.py), read at this tree's TSN stack pin and apart from the merge gates (the [round 27 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6788828284), items 4 and 6): the split placement's flip at 8x8/2if must pass it; at this head its load is within the ceiling and its rows by every source are not (#872). 32x32/2if is reported, not held: the more-compute image, #872 (decision D, [issuecomment-6759183115](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6759183115); the [round 26 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6779973927), item 6), with the compute its load with tsn-c-stack #32 would need for 0.70: every stated cost is CPU time at the split CPU's clock, so that is its load over 0.70. The round 24 ruling held 8x8/2if and 32x32/2if (item 2).

**The ceiling** (#1315). It is 0.80 at 1x1/1if, 8x8/2if and 8x8/1if. It was 0.70, and 0.79 at 8x8/1if. The ceiling says how much of a long window all sources together may take. How long one frame may wait is held by the rows, each with its own bound, and none of those moved. A load is rounded to two digits before it is compared: 0.803, the load at 8x8/2if, passes, and 0.805 does not. At this head the load is 0.534 at 1x1/1if, 0.785 at 8x8/1if and 0.803 at 8x8/2if, a pass's own cost not counted. 32x32/2if is reported and has no ceiling: 0.70 is the target its compute is worked out for (#872).

```sh
python3 -B tb/verilator/ctrl_service_budget/load_grade.py --check
python3 -B tb/verilator/ctrl_service_budget/flip_grade.py --check
python3 -B tb/verilator/ctrl_service_budget/flip_grade.py --check --point 1x1/1if
```

Decision D's tier bounds bind each point's flip, not this merge (the round 28 ruling, item 4), and the flip check holds them: since #894 the rows by every source of the built design, THE TIERS ([`rows_tiers.py`](../../tb/verilator/ctrl_service_budget/rows_tiers.py), `rows_tiers.BUILT`, [below](#the-tiers)); before it, and still with `flip_grade.py --design as-built` for comparison, [`rows_grade.py`](../../tb/verilator/ctrl_service_budget/rows_grade.py)'s, at 1x1/1if and at 8x8/2if, R4 at tier 1's 20 ms, R5 and R6 at SRP's 90 ms, the first queued notice at 20 ms and the last at 125 ms. Under THE TIERS the built design's last queued notice at 1x1/1if is held to 140 ms at this head (`AECP_QUEUED_MS`, [above](#the-queued-notices-at-stated-costs-and-the-first-notice); the amendment's 130 ms on #894's head); decision D's 125 ms stays the as-built model's, and 8x8/2if's. R4 (the AECP channel's last record of its burst beside the composed burst, every notice queued), R5 (SRP's last record of its burst, a link change on every interface) and R6 (SRP's last record of the composed burst, every notice queued) are round 22's method: the smallest window W in which the record's own work and every source's arrival bound, each at its stated cost at this tree's pin, fit, with what precedes the record THE DRAIN as `ctrl_loop.h` states it and the grandmaster event bounded by its 802.1AS-2011 intervals, as the load's term is. The queued notices are `aecp_mbx.h`'s stated bounds, `AECP_QUEUED_FIRST_MS` and `AECP_QUEUED_MS`, which the loop search (`ctrl_retry_search.py`, retired by #894) held the loop to. The flip at 1x1/1if must pass the check at that point; 8x8/2if's flip waits on #890. With the built design it passes at 1x1/1if ([THE TIERS](#the-tiers)); before #894, at 1x1/1if, R4 was 73.02 ms by every source, 53.02 over tier 1's 20 ms, its largest terms SRP's records ahead of AECP's (16.50 ms, THE DRAIN's channel first), the other channels' records (10.96 ms) and the retained retries (9.00 ms): a finding, since the flip at 1x1/1if could not pass with THE DRAIN as built. R5 was 37.19 ms and R6 32.69 ms, within SRP's 90; the first queued notice was held at 20 ms, its bound, and the last at 22 ms, within 125. At 8x8/2if R4 was 489.97 ms, R5 162.96 and R6 149.57 ms, and the first queued notice was stated at 22 ms against tier 1's 20.

**The rules the rows hold** (#665: two findings on round 28's head, which charged SRP's retained retry once a pass and counted SRP's records ahead of R4's over W less AECP's whole burst, so its 1x1/1if R4 was 73.02 ms). SRP's retained retry is at most one a centisecond (`srp_mbx.c`: the poll spends `retry_spent`, the centisecond's consumer gives it back), so a window of W ms holds one before its first centisecond and one after each of the floor(W / 10) + 1 it holds, and no more than its passes (`rows_grade.retained_retries`). SRP's records are THE DRAIN's first, so every one that arrives before R4's record is taken precedes it: they are counted over W less that record's own work alone (`srp_window`). A record lwSRP's pool refuses for storage is retained, and while it waits no other SRP record is taken, each such record up to `SRP_RX_RETRY_MS` (1,000 ms): SRP's storage rule, not the CPU's service. So SRP's own rows, R5 and R6, are solved with no record of theirs refused for storage, and count neither that hold nor the retry; R4's record is AECP's, which no SRP record holds, and a refusal of SRP's costs it the retries, which it counts (`RETAINED_ROWS`). With the hold counted, each of the 31 SRP records ahead of R5's or R6's, refused in turn, would hold it 1,000 ms, no W under 2,000 ms. The fabric's datapath change records, COUNTERS_CHANGED, AVB_INFO_CHANGED, AS_PATH_CHANGED and AMAP_LIVE_WRITE, are not counted (`EXCLUDED`, held against the contract's event types): no group stages them, so no cost of theirs is stated, and the method charges stated costs alone; the notices they mark are counted, in THE RETRY's rounds and the counters' holdoff among the timers, and their own dispatch is #894's to stage. `rows_grade.rule_findings` holds each rule against the tree at each point's windows (`rule_windows`): six under, at and over the rows' bounds, each on SRP's 2 ms refill grid; each solved row's W at the point, off it; and a microsecond either side of R4's 20 ms bound plus R4's own record, the window at which the refill at 20 ms is the first R4's record no longer precedes. The flip self-test plants the earlier rules, each refused by name and each moving R4 the way it would, and SRP's arrivals counted over W less two records of AECP (#665: a finding on round 29's head, which no window on the grid saw): an error of one record, which moved no row at #810's head `084cf7a8` (1x1/1if's R4 stayed 74.83 ms) and which a rule finding refuses: on round 29's costs at the window a microsecond past 20 ms plus R4's record, 41 SRP records ahead there against the rule's 42, and on #810's head's at R5's own W at 1x1/1if, 38.25 ms, 50 SRP records ahead against the rule's 51. At #810's head's 1x1/1if R4, 74.83 ms, W less one record and W less two both held 37 refills of SRP's (74.625 and 74.42 ms over 2 ms). An independent re-derivation, every count written apart from `rows_grade.py` and the headers' constants read from a compiled probe of them, gives the same W at both points to the hundredth. On round 28's costs the corrected rules give 1x1/1if's R4 59.19 ms; counted with one retry fewer, none before the window's first centisecond, it is 58.18 ms with SRP's arrivals over W less R4's record and 58.94 ms with them over the whole W. On round 29's costs it was 66.12 ms, and 65.86 ms with one retry fewer, either window; on #810's head's it was 74.83 ms, and 74.55 ms with one retry fewer, either window.

Each term is a source's arrival rate, a contract rate (`sw/mailbox/mailbox.yaml`) or a protocol timer, times its stated cost. The gate reads each timer from the tree, so a changed constant changes the load, and it fails a term with no source in its term list. A pass's own cost, its events' fixed part and its polls' base, is no source; the gate reports it beside the load. The one exception, since [the manager's decision on #977's deferred deliveries](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7229657853), is the work a registering record defers into the polls' base of the passes after it: its binding changes and loss completions, one a delivery under the delivery bound. That work has a source, the record, at the registration rate, so it is a term of its own, `deliveries`, stated against the ordinary passes after the delivery window, which carry none of that work.

| Term | Source and its rate | Clause |
|---|---|---|
| `rec.aecp`, `rec.acmp`, `rec.adp`, `rec.maap` | one record a refill of the channel's limiter, the same at every shape | `mailbox.yaml` `rate` |
| `srp` | SRP's records, one a refill, and its retries of a record its participant refused for storage, at most one a centisecond: see below | `mailbox.yaml` `rate` and `tick_ms`; `srp_mbx.c` |
| `item.reclaim` | two participants a record or a build | lwSRP's `mrp_reclaim` |
| `item.aecp` | by what each source sends ([round 25 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6751196896), item 2): an AECP record's response to one recipient, or a command's response with its notice to the registered controllers, at most 16 an AVB interface, the larger once a record; a registration's probe, its own frame, once its retry | Milan v1.2 5.4.5.1, 5.4.5.3 (`aecp.c`: `fan_out`, 250 ms) |
| `notices` | each descriptor's COUNTERS_CHANGED notice once a `holdoff_ms`, in THE RETRY's rounds, a round's own at `AECP_ROUND_COLD_US` + `AECP_NOTICE_US` (`aecp_mbx.h`, held by `round_grade.py`) | Milan v1.2 5.4.5.2, Table 5.22 (`mailbox.yaml` `counters_changed`) |
| `item.acmp` | one an ACMP record, one an ADP record and one a sink's TMR_NO_RESP | Milan v1.2 5.6.4.1; 5.5.2.3, Table 5.26 (`ACMP_TMR_NO_RESP_MS`, 200 ms) |
| `ticks` | a TICK a centisecond, its consumers at the larger of their measured and stated (`CTRL_LOOP_TICK_US`) cost | `mailbox.yaml` `tick_ms` |
| `item.walk` | one an interface a centisecond, and one a build's declaration | lwSRP's timers; THE TRANSMIT |
| `builds`, `item.mrpdu` | THE TRANSMIT: one a JoinTime a participant; at most two owed MRPDUs a build | IEEE 802.1Q-2018 10.7.4.1, Table 10-7; Milan v1.2 Table 4.3 (`SRP_JOIN_CS`, 200 ms then; 190 ms at 19 cs since #908's contingent moves) |
| `steps` | one aged step each `CTRL_LOOP_STEP_AGE` + 1 centiseconds | THE STEP (`ctrl_loop.h`) |
| `timers` | each slot at its own expiry rate: ADP's advertise timer, its delay re-armed by an ADP record and each bound sink's discovery aging; each sink's TMR_NO_RESP; MAAP's probe; each registration's probe retry and each descriptor's COUNTERS_CHANGED | Milan v1.2 5.6.3.5.9, Table 5.50 (`ADP_ADVERTISE_MS`), 5.6.3.5.3, IEEE 1722.1-2021 6.2.2.5 (2 s); Milan v1.2 5.5.2.3, Table 5.26; IEEE 1722-2016 B.3.4.2, Table B.8 (`MAAP_PROBE_BASE_MS` less `MAAP_PROBE_VARIATION_MS`); Milan v1.2 5.4.5.3, 5.4.5.2, Table 5.22 (`holdoff_ms`) |
| `gm` | the grandmaster event, coalesced: at most one an interface an Announce, a peer delay exchange and an announce receipt timeout | IEEE 802.1AS-2011 10.7.2.2 (1 s), 11.5.2.2 (1 s), 10.7.3.2 (3 intervals) |
| `registrations` | a peer's Talker registrations, V a record, three records a 1.5 x JoinTime, each at `REGISTRATION_US` (1x1/1if and 8x8/1if) | IEEE 802.1Q-2018 10.7.11; Milan v1.2 Table 4.3 |
| `deliveries` | the binding changes and loss completions each such record defers, V a record at the same rate, each at `DELIVERY_US`: a sink's share of a record's delivering passes' base over the median of the ordinary passes after them (1x1/1if and 8x8/1if) | IEEE 802.1Q-2018 10.7.11; `ctrl_app_srp.c` `deliver` |

Not terms: a LINK change has no arrival rate (R5's definition counts one an interface); THE RETRY's rounds otherwise drain a queue a datapath reset leaves, at most `AECP_NOTICES_MOST`, a burst and not a rate; AVB_INFO_CHANGED, AS_PATH_CHANGED and AMAP_LIVE_WRITE are coalesced events with no contract rate (`mailbox.yaml`).

AECP's owed frame was charged once a record and once a probe at a notice's fan-out to 32 recipients (340 us at 8x8/2if). By what each source sends, each kind read from the AECP frames its transmit committed in the traced legs: a notice, the heaviest transmit that fanned one out, 32 recipients at 8x8/2if and 16 at 1x1/1if; a response, the heaviest single-frame answer; a probe, which no group stages (a registration's first probe falls 30 to 60 s after it, past every group's window), at a response's cost, since it is one frame through the same send, a header only. A record's command can change something and owe its notice with its response, so a record is charged the larger; the probes, 32 a 250 ms at two interfaces, are charged their own frame. COUNTERS_CHANGED notices have a contract rate, so they are now a term too, which they were not.

**The three per-pass terms, from their sources** (the round 24 ruling, item 5). The response-time method of rounds 21 to 23 charged three terms a pass:

- One event a timer slot each ordinary pass becomes each slot's own expiry rate: the sinks that can be due in a window, at their timers.
- One grandmaster event an interface a pass becomes its message intervals.
- A retained SRP record retried once for each SRP record becomes the retry's own rule, bounded by its source (the [round 25 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6751196896), item 1). Round 24's rule tried a retained record once a poll, and the loop never sleeps while records wait, so every pass retried it: 0.56 of the CPU at 8x8/2if. Now SRP's poll retries a refused record only once what the refusal depends on changed since it, and then at most once a centisecond, a TICK dispatched since the last retry (`srp_mbx.c`, the poll and `apply_receive`). lwSRP refuses a receive only where an allocation fails (`mrp_mad.c`, `get_or_create_attr` and `map_reserve` under `rx_on_attr`), and which allocations a replay asks for follows from the receive filter's answers and the attributes' existence, values and states. While a receive waits no binding changes (`srp_mbx_bind`) and no declaration or Domain is made (`transmit`), so the filter's inputs hold; an attribute is freed only by a block returned (`ctrl_pool_returned`, `ctrl_pool.h`) and created only by one taken, which leaves no more room; its state changes are the ones lwSRP reports (`moved`, marked per interface), and its value changes only by a receive or a declaration, with no other SRP record taken meanwhile. So a retry with neither the pool's returns nor a reported change since the refusal meets the same refusal, and none is made; the 1 s give-up and "no other SRP record meanwhile" are unchanged. The retries then come at the TICK's rate whatever the records', and SRP's channel brings both: its records' rate and one retry a centisecond. The gate reads the rule's lines from the tree (`RETRY_RULE`), and a tree that retries with nothing changed, or every pass a change allows, leaves the term with no source.

**Two columns of stated costs** (the round 25 ruling, item 3). The ACMP core walks every sink after every entry (`finish()` and `admit()`, the TSN stack), which is most of ACMP's record, its owed frame, its timer slot's expiries and the ADP record, and grows with the sinks. [tsn-c-stack #32](https://github.com/kebag-logic/tsn-c-stack/issues/32) walks only the sinks an entry changed. It reached this branch through that repository's review and the pin move to `715589c` (PR #892, which brings tsn-c-stack PRs 28, 29, 33 and 34, #32's being 34, and the ACMP adapter's kept command and its redelivery), which this branch merges. The gate states two columns: `STATED_US` at the pin, and `STATED_US_DONOR` with #32, measured before the merge with #32 applied at the old pin in a scratch build; at this head the pin carries #32 (its `src/` and `include/` equal the donor's `9043b926`), so both columns are measured on the same legs, each kept the larger of that measurement and its own committed costs. In the second column each cost whose work runs the core's completion walk (an ACMP record, an ADP record, ACMP's timer slot, ACMP's owed frame and the polls' base, through SRP's delivery) is its measurement with #32; every other cost is the larger of that measurement and the first column's. **The gate grades the second column, the load the pin move owes**, and reports the first beside it. Both are measured on arm A's groups but the save groups, at 32x32/2if on the 32x32 simulation shape ([section 14](#the-costs-at-32x322if-measured)). With #32 the 8x8/2if `answering-every-port` arm does not fit its ledger ([section 5](#5-fit)), so the costs only that arm stages, a notice's among them, are the first column's.

The costs #32 moves, stated, us (pin, then with #32):

| Cost | 1x1/1if | 8x8/2if | 32x32/2if |
|---|---:|---:|---:|
| an ACMP record (`record.acmp`) | 280, 265 | 440, 305 | 980, 425 |
| an ADP record (`record.adp`) | 105, 100 | 240, 125 | 735, 270 |
| ACMP's timer slot (`event.ACMP`) | 185, 170 | 350, 210 | 845, 330 |
| ACMP's owed frame (`item.acmp`) | 55, 55 at the head (120, 125 at round 30) | 70, 70 at the head (185, 165 at round 30) | 665, 105 |
| the polls' base (`base`) | 205, 205 | 325, 325 | 590, 570 |

ACMP's owed frame and the polls' base are `poll_grade.py`'s stated costs in the first column at 1x1/1if and 8x8/2if. With #32, a TICK event measured 75 us at 8x8/2if (30 at the pin), and every other cost moved by 10 us or less. On the merge of the pin move both columns are measured on the same legs (the pin carries #32), and the ACMP adapter's redelivery of a kept command and the records behind it, which a poll that sends an owed frame now runs (`acmp_mbx.c`), raises ACMP's owed frame: 11,359 CPU cycles at its heaviest at 1x1/1if (`backlog-owed`; the pin move measured 10,974), so `poll_grade.py` stated it 120 us there (65 before) and the second column 120 (35); at 8x8/2if 15,477 cycles, under `poll_grade.py`'s 185 us, and 165 us with #32 (40). On the merge of `dev-soft-core` `0fb66211` (round 30), the polls' base was 205 us at 1x1/1if and 325 at 8x8/2if in both columns (19,159 and 30,659 cycles at their heaviest), as at the head, and ACMP's owed frame with #32 125 us at 1x1/1if (11,552 cycles; 55 us at the head, since #894's one-row edit cut, [below](#the-one-row-edit)).

**Two cuts, AECP's owed frame and SRP's record** (the [round 26 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6779973927), items 2 and 3), each found by tracing the 8x8/2if image's committed PCs (`BUDGET_TRACE_FROM`, `BUDGET_TRACE_AFTER`): the split CPU commits an instruction that uses the result of the one before about 5 cycles after it, a window or CSR access in about 14 and a data miss in 50 to 80, so the cost of a path is its dependent chains and its calls.

- A notice to the registered controllers took 805 cycles a recipient at 8x8/2if: the mailbox driver's record (`mbx_tx_begin` and `mbx_tx_commit`, 45 %), the loop's index arithmetic (a divide, a modulo, a multiply-add and `used()` a recipient) and three put helpers' calls a recipient (27 %). The notice is now built once and each recipient's frame only addressed (IEEE 1722.1-2021 7.5.2 and 9.3; Milan v1.2 5.4.5.1 sets the recipients): its destination MAC, its interface's source MAC, its `controller_entity_id` and its `sequence_id` stored byte by byte from the registration (`aecp.c`, `address`), the walk stepping through each interface's used registrations by their mask (`fan_out`). A recipient takes 639 cycles. Rewriting the driver's record path as well (a record repeating the one moving, or one record function shared) never moved it, 630 to 654 cycles, so it is unchanged. The heaviest notice measured: 270 us at 8x8/2if (340 before) and 210 at 1x1/1if (225).
- An SRP record's StreamID and MAC comparisons, in the receive filter, the indications and the registrar walk, went through `memcmp`, 184 cycles for most calls of an equality test (the adapter's 19 calls 4,808 cycles in the heaviest 8x8/2if record at `3a1d14c2`'s image): its alignment checks and the byte loop that orders a difference. They now go through `same` (`srp_mbx.c`), which stops at the first byte that differs, from the last: one talker's StreamIDs differ in their unique ID, the last two bytes (IEEE 802.1Q-2018 35.2.2.8.2). From the first byte it was dearer than `memcmp`, since the sources' StreamIDs share their first six bytes. A pool block's link is read and written as the pointer it holds (`ctrl_pool.c`, through [`plat/ctrl_cc.h`](../../sw/firmware/ctrl/plat/ctrl_cc.h)'s `ctrl_cc_ptr_load` and `ctrl_cc_ptr_store`, `memcpy` where the compiler takes no GNU attribute), not through two `memcpy` calls. The heaviest SRP record measured: 365 us at 8x8/2if (405 before), in the `answering-every-port` arm (34,361 cycles; arm A's heaviest with #32 is 350 us), and 250 at 1x1/1if (250 before: the arm's record, 23,645 cycles, states the same). Its retained retry is stated at the same cost. By where each instruction's code lives (the image's link map), lwSRP's code is 19,511 of that record's 34,361 cycles and this tree's 14,850: SRP's adapter 7,725 (the receive filter, the indications, the registrar walk's callback and `same`), the copies, fills and compares lwSRP and the adapter call (`ctrl_mem.c`, 5,509, of which `memcmp` through lwSRP's attribute compare 1,891) and the pool 1,518.

Each cut has a planted defect that restores the old cost, run by the harness on the group that stages it: `notice-fan-out-as-it-was` (the old fan-out, with the lost frame's report the fan port gives since round 28) on `aecp-fanout`, which must print `STATED` there, held to `poll_grade.py`'s AECP item; and `srp-compared-by-memcmp` on `notice-every-2` in the `answering-every-port` arm. Each SRP record's own apply (`apply_receive` outside the polls) is held to its retained retry's stated cost, since the retry repeats that apply (`poll_grade.RECORD`). The SRP cut's control is held to this image's own unplanted record of the same group instead (the [round 29 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6828629878), item 2): the run measures the group on the planted build and on this tree's unplanted image, and the control is caught only where the planted heaviest SRP record apply is more than 5 % dearer, the 5 % a stated cost carries over its measurement ([the harness README](../../tb/verilator/ctrl_service_budget/README.md#controls-and-self-test), `poll_items.REFERENCE_CONTROLS`). A stated cost is the larger of a new measurement and the committed table's, so an image that makes the record cheaper leaves 365 us above both the cut and its reversal; no stated cost is lowered.

The costs at 1x1/1if and 8x8/2if are measured on the gate's own legs (round 26), every group of arm A and of the `answering-every-port` arm (the harness traces each pass's parts, `poll_items.PART_SPANS`), with #32's on arm A's groups but the save windows. Every cost but the three the cuts move, an SRP record, its retained retry and a notice, is the larger of that measurement and the committed table's, and in the second column the larger of its measurement, the committed second column's and, for a cost the walk does not move, the first column's. 32x32/2if is not measured again: its row is round 25's.

**A centisecond's consumers** measured 510 us at 8x8/2if (48,549 cycles, `notice-every-1` in the `answering-every-port` arm, against 440, 41,816 cycles, in the same group at `3a1d14c2`). Every centisecond over 30,000 cycles there holds four of lwSRP's periodic-transmission timers, both participants of both interfaces. `3a1d14c2`'s image, rebuilt byte for byte and run on this harness, gives 41,816 again, so the change is this image's: its pass runs fewer instructions (13,633 against 14,292) and more cycles in lwSRP's `mrp_mad` (+2,983) and `ctrl_mem`'s copies and compares (+3,339), code the cuts do not change. No data symbol moved; 362 of the image's 448 functions moved, by -188 to +312 B (the first after the fan-out by 168). The heaviest 8x8/2if work pass moved the same way: 193,609 cycles in `backlog` against 185,989 for `3a1d14c2`'s image there, a different pass (45,938 instructions against 44,148), since the cuts move what coincides in a pass. A measured worst case moves by up to 7,620 cycles with the image, more than the data layout's 6,490 (round 16, [issuecomment-6634982529](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6634982529)); the table states the larger, so `ticks` rises 0.007.

**Every row's response, and the baseline** (the round 27 ruling, item 1; #882). The harness's `get_avb_info` row sent GET_AS_PATH (`0x0028`) on AVB_INTERFACE 9, which no image has, and timed its NO_SUCH_DESCRIPTOR as GET_AVB_INFO. Now it sends GET_AVB_INFO (`0x0027`) on AVB_INTERFACE 0 with its four-byte command (IEEE 1722.1-2021 7.4.40.1), and every row that ends at a response states its command or message type and its status, which the grader holds the row's own response to ([`answers.py`](../../tb/verilator/ctrl_service_budget/answers.py)); a row that measures a refusal is named as one. Arm A's datapath leaves the face block's window unanswered, so there GET_AVB_INFO and GET_COUNTERS answer ENTITY_MISBEHAVING once the window read's bound has passed, each a named refusal; in arm B (`answering-ports`), whose observation ports answer, both answer SUCCESS, and its `aecp` group is one of the gate's legs at both points. PROBE_TX (TALKER_DEST_MAC_FAIL, no stream destination yet), GET_TX_CONNECTION (NOT_SUPPORTED, Milan v1.2 5.5.4.4) and the unknown command (NOT_IMPLEMENTED) are the other refusal rows. On the unchanged firmware, each of round 26's legs rebuilt byte-identical to its build, the `aecp` group run again in arm A, arm B and with tsn-c-stack #32, and every other group's recorded log graded again under these checks: no row is refused, the legs' tallies are round 26's, the group's heaviest AECP record is 21,201 cycles at 8x8/2if (arm B) and 15,838 at 1x1/1if, under the AECP record's stated 265 and 205 us, and **no stated cost moves**, so the load is round 26's.

**One cut of SRP's record, measured and not committed** (item 2: the baseline's gap, 0.019, is under 0.03). This tree's share of the heaviest record, its adapter's comparisons and `ctrl_mem.c`'s compare, was cut on a scratch image: the record path's StreamID and MAC comparisons with their last byte compared where they are called, `same` only on a match; a sink's capture only where its kind was or is one; and `memcmp` four bytes a turn where the two alignments differ. On the same groups at 8x8/2if the heaviest SRP record went from 34,361 to 33,741 cycles in the `answering-every-port` arm (`notice-every-3`; `notice-every-1` 34,269 to 33,248) and from 33,260 to 33,251 in arm A (`backlog-owed`), so its stated cost would fall from 365 to 355 us: 8x8/2if about 0.713 with tsn-c-stack #32 and 0.809 at the pin, over 0.70 either way. Closing 8x8/2if takes the heaviest record to 31,428 cycles. The cut also added 152 B at the pin and 160 B with tsn-c-stack #32, which took arm A's image with tsn-c-stack #32 over the 8x8/2if ledger then (122,936 B in 122,880), so the graded column's leg would not have built. It takes about as much from the second heaviest record of those groups (`notice-every-3` 23,475 to 22,458) as from the heaviest, so the heaviest's excess, some 11,000 cycles, is not in what it reaches. The same scratch image moved the heaviest work pass of the same groups by -15,987 to +2,056 cycles. The tree keeps the baseline's firmware.

**A failed record move, reported for its own record** (the round 28 ruling, item 2). The record mover holds ERR until its next accepted start (`hal/mbx_dma.h`), and the commit waited on it for every record, so after one failed move a record the word loop wrote was refused too, on every channel, until another move cleared the flag; and in a notice's fan-out, whose commit of recipient n is made by recipient n + 1's `mbx_tx_begin`, recipient n's failed move was reported against n + 1: n was counted sent, its sequence_id spent, and never sent again, and `fan_end` discarded the last frame's result. A TX record now holds whether the mover carries it, and its commit judges that move and no other (`mbx.c`); a record whose move failed is not committed and is reported for itself: `mbx_tx_commit` is false, and `mbx_tx_begin`, which commits the record before its own, is `MBX_STATUS_LOST` and starts nothing (`mbx.h`). The AECP fan port reports it for its frame (`AECP_FAN_LOST`, from the next `fan` or from `fan_end`, which keeps no completion for a lost last frame), and the notice resumes at that recipient at the sequence_id it did not have (IEEE 1722.1-2021 7.5.2; `aecp.c`, `fan_out`). The image grew by 112 to 120 B: arm A 122,440 B at 8x8/2if (122,328 before) and 107,232 B at 1x1/1if (107,112), the `answering-every-port` arm 122,748 B at 8x8/2if (122,636), each within its ledger; with tsn-c-stack #32 arm A's 8x8/2if image was 122,896 B, 58 RAMB36 against the 57.5 then ledgered for 8x8, two interfaces, so that column's 8x8/2if leg did not build at round 28's head. At this branch's merge of the pin move, which carries #32, arm A's 8x8/2if image was 123,112 B and the `answering-every-port` arm's 123,420 B, and the size fixture's entry ledgered 58.0 (59.0 at the head, [section 5](#5-fit)), whose `rom` held 124,928 B ([section 3](#3-named-refusals), [section 5](#5-fit)).

**A refusal is not a loss, and a notice's completion waits for its whole walk** (#665: two findings on round 28's head). `AECP_FAN_REFUSED` means the frame before the refused one was delivered and `AECP_FAN_LOST` that it was not, and only a loss resumes the notice at the frame before (`aecp.c`, `fan_out`): a ring with no room for a frame resumes at that frame's own recipient, and a completion queue with no room leaves the notice owed past its last recipient, so no recipient is sent it twice at one sequence_id (IEEE 1722.1-2021 7.5.2; Milan v1.2 5.4.5.1). No test told the two apart; `Core.ARefusedFrameIsSentToItsRecipientAndNoOneElseAgain` now refuses both of the planted defects that take a refusal for a loss (`fan-end-refused-taken-as-lost`, `refused-mid-fan-after-a-taken-frame-taken-as-lost`). And `fan_end` kept the notice's completion at the end of every walk, so a walk that broke at a recipient, lost or refused there, kept one while its notice was still owed, and a counter notice's holdoff could start from the partial walk's departure (Milan v1.2 5.4.5.2). It now keeps one only for a walk that reached its last recipient (`whole`, `aecp_mbx.c`; the contract in `aecp.h`), and the resumed walk's end keeps the notice's one: driver test T6 and the core test's completion count hold it, each refusing a plant that restores the old rule (`mover-fan-end-keeps-a-completion-for-a-walk-left-owed`, `notice-completion-kept-for-a-walk-left-owed`). Driver test T7 holds the adapter to the refusal's meaning (#665: a suggestion on round 29's head): a whole walk's `fan_end` with the completion queue full is `AECP_FAN_REFUSED` only once its last frame is committed, and the notice resumed past its last recipient sends no frame and keeps its one completion; the plant that checks the queue before the commit (`mover-fan-end-refuses-before-the-last-frame-is-committed`) is refused by it.

**Portable C** (item 5). The AECP response buffer is aligned by C11's `_Alignas(64)`, and the firmware's two GNU attributes, `noinline` for SRP's `same`, `reclaim` and `build_mrpdu` and `may_alias` for the pool's link, sit behind `CTRL_CC_GNU` in [`plat/ctrl_cc.h`](../../sw/firmware/ctrl/plat/ctrl_cc.h), with a portable fallback (no `noinline`, `memcpy` for the link). The change alone builds 8x8/2if arm A's three images byte-identical to round 27's and replays its `control` group byte for byte, so it moves no cost.

**The re-grade on the composed image** (#665: the merge of the pin move). Each leg ran at `2cc852fa` on a fresh build: every group of arm A and of the `answering-every-port` arm at 1x1/1if and 8x8/2if, and arm B's `aecp` group at both points; the pin carries tsn-c-stack #32 here, so the same legs measure both columns. 0 refusals; 7 misses of 996 probe instances (4 of 136 paths) at 8x8/2if and of 945 (4 of 87) at 1x1/1if: round 28's six egress-held instances and the ACMP command behind the owed input, which the adapter's redelivery now answers, at 62.57 and 62.14 ms (unanswered before), the three rows tsn-c-stack #26 holds; the arm 0 of 736 and 0 of 280; arm B 0 of 39 and 0 of 25; no work pass over the share (274,456 at 8x8/2if, 169,480 at 1x1/1if). Every save is durable within its stated worst case (8x8/2if `save-second` 22,110 ms of 22,150, `save-starved` 12,089 of 12,110; 1x1/1if 6,030 of 6,070 and 4,048 of 4,070). By the gate's rule, each cost the larger of this measurement and the committed table's: at 1x1/1if an SRP record and its retained retry 250 to 260 us and a centisecond's consumers 125 to 130, in both columns, and ACMP's owed frame 65 to 120 (above); at 8x8/2if AECP's timer slot 95 to 100, in both columns, and with #32 ACMP's owed frame 40 to 165 and the polls' base 245 to 285. Three of the four cost controls are refused on this image against their stated costs: `notice-fan-out-as-it-was` (an AECP item of 31,747 cycles against its stated 27,000), `polls-rebuild-in-the-base` (a polls base of 70,031 against 28,000) and `polls-rebuild-twice` (a rebuild item of 100,273 against 63,000). `srp-compared-by-memcmp` escaped its stated cost here: the old comparisons give `notice-every-2` an SRP record of 35,908 cycles, under the 36,500 its stated 365 us allows, where this image's unplanted record there is 32,866 (on round 28's image the plant's 37,494 was refused); the image made the record some 1,500 cycles cheaper and the table rule keeps round 26's stated cost. So it is held to this image's own unplanted record instead (the [round 29 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6828629878), item 2; `poll_items.REFERENCE_CONTROLS`), with no stated cost lowered: one run measures the group on the planted build and on the unplanted image, and the plant must make the heaviest SRP record more than 5 % dearer. On round 29's composed image, at round 30's `ef913ca4`, whose firmware is round 29's, it is caught: 35,908 cycles planted against 32,866 unplanted, 9.3 % dearer (`CONTROL srp-compared-by-memcmp caught`). At the merge of the pin move's round 4 head the 8x8 size fixture with two interfaces planned 58.5 RAMB36 against its 58.0, which refused its 8x8/2if builds; the ruling on that STOP ledgered it at 58.5 (59.0 at the head, [section 5](#5-fit)), and round 30 re-graded the composed image (next).

**The re-grade on the merge of `dev-soft-core` `0fb66211`** (round 30, #665). At 8x8/2if each leg ran on a fresh build at `6c284a97`, whose image states a round's cold start at 185 us: every group of arm A and of the `answering-every-port` arm, and arm B's `aecp` group. At 1x1/1if they ran at `da1869a3`, whose image is `6c284a97`'s byte for byte (its ELF and its `objcopy -O binary` identical, and a sample group's log identical on a fresh build), and are graded on that build. The harness had first to follow KLJ3: its flash device takes writes only in the flash map's journal, 640 KiB at `0xe40000`, and a save's container is the stage less KLJ3's 10-byte record header. 0 refusals; 7 misses of 996 probe instances (4 of 136 paths) at 8x8/2if and of 945 (4 of 87) at 1x1/1if, round 29's seven, the owed rows at 62.68 to 65.05 ms and 61.95 to 63.59 ms; the arm 0 of 736 and 0 of 280; arm B 0 of 39 and 0 of 25; no work pass over the share (257,719 at 8x8/2if, 166,045 at 1x1/1if). Every save is durable within its stated worst case (8x8/2if `save-second` 22,829.6 ms of 22,870, `save-starved` 12,447.0 of 12,470; 1x1/1if 6,030.3 of 6,070 and 4,048.8 of 4,070). The merge moves measured costs: `KL_mbx` answers a register read a cycle later (`3ba76ae7`), KLJ3 changes the store, and the hot list loses `nvm_any`; they are not separated. Three firmware-stated costs were under their measurement, and the [ruling on the third STOP](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6842347916) restates them: `CTRL_LOOP_BUILD_PASS_US` 900 to 1,010 us and `CTRL_LOOP_BUILD_ONE_PASS_US` 405 to 430 at 1x1/1if (96,033 and 40,700 cycles), by the rule, and `AECP_ROUND_COLD_US` 165 to 185 at 8x8/2if, the margin exception above (the dearest round, of no notice beside two refused attempts, implies 180.16 us). Every other cost is the larger of this measurement and the committed table's: `poll_grade.py`'s polls' base 155 to 205 us at 1x1/1if and 280 to 325 at 8x8/2if, its walk 20 to 35 at 1x1/1if and its rebuild 630 to 690 at 8x8/2if; at 1x1/1if an SRP record and its retained retry 260 to 280, a centisecond's consumers 130 to 150, AECP's timer slot 60 to 65, a TICK 40 to 45 and a grandmaster event 35 to 40, and with #32 ACMP's owed frame 120 to 125; at 8x8/2if AECP's timer slot 100 to 110, and a TICK 40 to 85 at the pin and 75 to 85 with #32. Every round and every pass given whole on the fresh 8x8/2if build is within its stated cost. The four cost controls are caught on it (`6c284a97`): `notice-fan-out-as-it-was` an AECP item of 31,933 cycles against its 27,000, `polls-rebuild-in-the-base` a polls base of 74,295 against 28,000 (32,500 restated), `polls-rebuild-twice` a rebuild item of 109,171 against 63,000 (69,000 restated), and `srp-compared-by-memcmp` 34,551 cycles planted against 30,989 unplanted, 11.5 % dearer.

**SRP's Talker declarations, measured** (#895). Each leg ran on a clean clone of this branch's firmware as it stands at its head: every group of arm A and of the `answering-every-port` arm, the `valid-destinations` arm's two groups (a probe declares each source and the probe window's end withdraws it; a range MAAP loses to a peer's ANNOUNCE withdraws it) and arm B's `aecp` group, at both points. 0 refusals; arm A's 7 misses of 945 probe instances (4 of 87 paths) at 1x1/1if and of 996 (4 of 136) at 8x8/2if are the merge's seven, the rows tsn-c-stack #26 holds; the `answering-every-port` arm 0 of 280 and 0 of 736; no work pass over the share (the heaviest 173,458 cycles, `notice-every-5` at 8x8/2if); no pass over its stated cost. The composition hands each interface's DA gate to SRP every pass (`ctrl_app_srp.c`), within the polls' base, whose most is 15,078 CPU cycles at 1x1/1if and 27,578 at 8x8/2if, 422 under `poll_grade.py`'s 155 and 280 us each; a centisecond's consumers count each held source down, at most 9,618 cycles at 1x1/1if and 19,439 at 8x8/2if, under the 130 and 510 us stated. By the gate's rule, each cost the larger of this measurement and the committed table's; against #810's round 29 tables that moves MAAP's record 90 to 115 us at 1x1/1if and 130 to 150 at 8x8/2if, a range lost to a peer's ANNOUNCE, which restarts the core, in both columns; AECP's timer slot at 1x1/1if 60 to 65 and a TICK at 8x8/2if 40 to 45 at the pin; with tsn-c-stack #32 the polls' base 155 to 160 and 285 to 290, and at 1x1/1if ACMP's owed frame 120 to 125 and the registrar walk 20 to 25 (its most 1,987 cycles, 13 under `poll_grade.py`'s 20 us). The load moves by 0.001 to 0.003 at both points and no row of the flip check changes its verdict.

**The hot layout holds those margins** (#895). A withdrawal whose Leave lwSRP refuses is kept declared and owed, one instruction more in `declare_sources`, which the hot list places ([`plat/litex_vexii/ctrl_split_hot.txt`](../../sw/firmware/ctrl/plat/litex_vexii/ctrl_split_hot.txt)) just before the registrar walk's `mrp_attr_visit`, `registrations` and `same`. Grown alone, it moved every later function by 4 B, and that image's legs failed two stated costs at 1x1/1if by their own graders: the walk at 2,015 CPU cycles against `poll_grade.py`'s 2,000, and a pass's polls' base at 16,141 against 15,500 (`notice-burst-5`, the growth spread over `maap_mbx:poll`, `aecp_mbx:poll` and `srp_mbx:poll`). `moved`, the hot function before `declare_sources`, is one instruction shorter with the same value, so every function after `declare_sources` keeps its address of the legs before, at both points, and the legs above measured that image: no cost moves, in either column. These margins, 422 and 13 cycles at 1x1/1if, are a layout's, not the code's alone.

At the merge of `dev-soft-core` `0fb66211`, round 30's legs (`load_grade.py --check` and `flip_grade.py --check`; the stated costs and their sources are the gate's two columns, with `poll_grade.STATED_US`'s and `ctrl_loop.h`'s where a column states none):

| Point | Load at the pin | Load with tsn-c-stack #32 (owed to the pin move) | Ceiling | Compute for 0.70 | Its three largest terms with tsn-c-stack #32 | A pass's own cost, us |
|---|---:|---:|---:|---:|---|---:|
| 1x1/1if | 0.501 | 0.499 | 0.70, both columns | 1.00x | `srp` 0.168, `rec.acmp` 0.053, `ticks` 0.048 | 230 |
| 8x8/2if | **0.822** | 0.770 | the flip check, 0.70 at the pin | 1.10x (1.17x at the pin) | `srp` 0.219, `item.acmp` 0.063, `item.aecp` 0.062 | 355 |
| 32x32/2if | 2.151 | 1.660 | reported: the more-compute image, #872 | 2.37x | `srp` 0.519, `item.mrpdu` 0.299, `builds` 0.150 | 590 |

There the load gate held 1x1/1if in both columns: at the pin 0.501, 0.199 under its ceiling, and with tsn-c-stack #32 0.499, 0.201 under it (round 29: 0.486 and 0.483; the merge's polls' base, an SRP record's 280 us and a centisecond's 150 move it; round 28: 0.463 and 0.450). The flip check held 8x8/2if at the pin, 0.822, **0.122 over**, and failed there; with tsn-c-stack #32 it was 0.770, **0.070 over** (0.767 at round 29's head; 0.719 at round 28's, before the redelivery), the pin move's own figure. Each of these alone closes the latter (`load_grade.load` at 0.70, each other cost held):

- an SRP record, at whose cost its retry is stated, from 365 to 248 us (-32.1 %); or SRP's refill from 2 to 2.92 ms, its burst of 32 unchanged and its sustained rate 500 to 342 records a second;
- AECP's refill from 5 to 14.54 ms (16 a burst; 200 to 69 records a second); a notice's cost alone cannot;
- ACMP's refill from 5 to 19.76 ms (16 a burst; 200 to 51 a second); an ACMP record's cost alone cannot;
- ADP's or MAAP's refill alone cannot;
- or 1.10x the compute.

#32 takes ACMP's records, its owed frame and its timer slot's expiries from 0.186 to 0.140 at 8x8/2if there (0.093 before the redelivery, whose owed frame is 165 us there with #32 against 40), and from 0.637 to 0.186 at 32x32/2if. **32x32/2if was 0.960 over** there (0.984 at the head), reported: there SRP's channel (0.519, an SRP record 865 us) and THE TRANSMIT's builds (a build of both of an interface's MRPDUs 10,810 us) with their owed MRPDUs, stated at a build of one's cost (7,485 us), together 0.449, lead it, and #32 moves neither.

### THE TIERS

#894 builds the [round 23 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6732443213)'s two tiers in the control loop (`ctrl_loop.h`, THE TIERS), the design #894's round 1 found to fit every row at 1x1/1if, as its ruling decided it:

- **Tier 1**, the response channels and a queue's first notice: AECP's records first, past `CTRL_LOOP_RX_PER_PASS` while the pass has spent at most `CTRL_LOOP_DRAIN_US`; then, only once AECP's take left no record it would take, every other tier-1 channel's (ACMP's, ADP's and MAAP's), each its due, then what the pass has left, one a channel in turn (`ctrl_loop.h`, `Loop.L25`).
- **Tier 2**, only once tier 1's takes left none: SRP's records in a slice ending `CTRL_LOOP_SLICE_US` after the pass started, stated for each shape ([THE SHAPES](#the-shapes-and-8x81if)): the slice rule's choice at 1x1/1if, 950 us at this head ([below](#the-notice-path-restated-on-the-srp-cut-665); 900 us at SRP's Talker declarations' composition and 950 us at #894's), 1,475 us at 8x8/1if and 1,300 us at two interfaces; THE TRANSMIT's build and THE RETRY's rounds each a slice of a pass given whole, after a pass that served tier 1, the rounds only once SRP's records are served too. A build a slice cannot hold makes `CTRL_LOOP_BUILD_MOST` MRPDUs and resumes at the next participant with the same frames (`Srp.ABuildResumedAcrossSlicesSendsTheFramesOfTheBuildMadeWhole` compares them); a round resumes at its next notice. THE STEP's aged pass stands as built.
- **AECP's owed-notice queue**: a command's notice owed in the queue does not hold its next record (`aecp_ready`), under the ruling's conditions: per-controller order FIFO with each recipient's sequence_id one on per notice, each response before the notices it causes, the queue bounded (`AECP_MBX_OWED_SLOTS`, the AECP burst at 1x1/1if) and AECP not ready while it is full; `Queued.*` in `test_aecp.cpp` and `tests/features/aecp_owed_notices.feature` cover two controllers' back-to-back commands. 8x8/2if's sram has no room for the queue's slots ([section 5](#5-fit)), so AECP keeps its rule before the queue there.

The three coalesced datapath events, AVB_INFO_CHANGED, AS_PATH_CHANGED and AMAP_LIVE_WRITE, are each charged at their sinks' measured cost, the take and every sink's work, the most the CPU budget harness's `datapath-events` group measured on the images under THE TIERS, plus 5 % and rounded up to 5 us (`rows_tiers.DATAPATH_US`): at the merge of #810's `084cf7a8`, 35, 35 and 25 us at 1x1/1if (at most 31.96, 29.06 and 23.33 us measured) and 40, 40 and 25 us at 8x8/2if (36.57, 34.43 and 23.02); before it 35, 30 and 25 us (29.66, 26.10 and 20.74) and 35, 35 and 25 us (33.13, 30.32 and 20.73). With the map table's direct index ([below](#the-direct-index)) the group measures 30.55, 31.57 and 25.51 us at 1x1/1if, so AMAP_LIVE_WRITE is 30 us there (25.32 at round 8's head already), and 35.76, 32.79 and 22.65 us at 8x8/2if, within its 40, 40 and 25. With GET_AS_PATH read through the face (#897), on the merge of `894-tiers` `234bc149`, it measured 30.53, 29.18 and 24.24 us at 1x1/1if, and 38.64, 34.56 and 23.88 us at 8x8/2if, where AVB_INFO_CHANGED and AMAP_LIVE_WRITE are over the 40 and 25 stated at that reported point ([below](#get_as_path-through-the-face)). Before they were measured, the rows charged each at `event.AECP`'s cost, 60 and 95 us. Every other cost is the load gate's, measured again on the image under THE TIERS by round 28's tools over every leg, each the larger of that measurement and the committed table's: an AECP record at 1x1/1if is 235 us (205), its turn now committing the response and queueing the notice (245 with GET_AS_PATH's read, [below](#get_as_path-through-the-face)), and seven more rose by 5 to 10 us (`load_grade.py`, `poll_grade.py`). At the merge of #810's `084cf7a8` each cost is the larger of the two lineages' tables, so #810's measurements on the merge of `dev-soft-core` `0fb66211` raise at 1x1/1if (`load_grade.py`) an SRP record to 280 us (250), a pass's polls' base to 205 (155), ACMP's poll item to 125 (35), a retained retry to 280 (250), the walk to 35 (20), a centisecond to 150 (125), and an MRPDU's build to 430 us and both an interface's to 1,010 (405 and 955); the table's first row below is at those costs; each later row names its own.

The slice at 1x1/1if was first the one with the largest least relative margin over the five rows there, on the 50 us grid of the tier model's first sweep: 1,200 us, 0.2673, the last queued notice binding at 91.59 of 125 ms. [#894's slice ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6845846512) sets it to 800 us and gives the rule a sixth row, THE TRANSMIT's MRPDU with every AECP notice the largest legal one (txL), so `rows_tiers.slice_choice` ranks the six. The tree may take the rule's choice instead of 800 us within 650 to 1,100 us, once every row holds there by every source (`rows_tiers.ruled`), and it does: with the join timer at 19 cs and the pace at 6 ms ([below](#the-contingent-moves-908)) every row held and the rule picked 900 us, txL binding, and at the costs restated under the SET_CONFIGURATION cut it picks 950 us ([below](#the-final-passs-restatements)). This branch built the rule's 950 us on its own costs first ([#895's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6886630886), item 1; [below](#the-rules-slice-built-895)) and takes #894's at its merge ([below](#the-composition-with-894s-set_configuration-cut-895)). A 900 us slice, as #894's 950 us, holds one MRPDU's build and not both (1,010 us, `CTRL_LOOP_BUILD_PASS_US`), so a build resumes in the next slice at both points (`CTRL_LOOP_BUILD_MOST`). A one-interface image takes that slice at every shape, 8x8/1if's too, though there it cannot hold one MRPDU's build: 92,421 to 95,074 CPU cycles on the CPU budget harness's `8x8-1if` point at the merge of #810's `084cf7a8` (95,230 to 97,960 before it, and 99,268 to 101,881 before #904), over the slice and over `CTRL_LOOP_BUILD_ONE_PASS_US`, which stated 1x1/1if's 430 us for every one-interface shape then (735 us now). A per-point slice and per-shape build costs there are not built (#894): `ctrl_loop.h` states its constants by the interface count alone, which `rows_grade.py` reads that way, and no image builder names the shape to the loop. One slice at both points could not be taken: an MRPDU's build at 8x8/2if is 1,215 us (`CTRL_LOOP_BUILD_ONE_PASS_US`) and cannot be divided. The rulings choose no slice at 8x8/2if, whose rows miss at every slice, and it keeps 1,300 us. The rows by every source at this head (`flip_grade.py --check --point 1x1/1if` and `--point 8x8/2if`; `rows_tiers.py`, the built design):

| Point | Slice | R4 (20 ms) | R5 (90 ms) | R6 (90 ms) | First queued notice (20 ms) | Last queued notice (125 ms; 135 at 1x1/1if) |
|---|---:|---:|---:|---:|---:|---:|
| 1x1/1if | 900 us | 13.40 | 76.10 | 73.61 | 14.73 | 136.99, within 140 (over 125; [below](#get_as_path-on-srps-talker-declarations-897)) |
| 8x8/2if | 1,300 us | 45.06 | 209.00 | 198.71 | 21.11 | 857.77 |

The 1x1/1if row is the head's with AECP's REBOOT merged (#871), its costs restated by the rule over every 1x1/1if leg; at #894's head `41ca9f87` it was 13.10, 74.07, 69.86, 14.66 and 127.21 ms, within 130.
At the 800 us slice and the merged costs they were 12.80, 74.80, 69.91, 14.44 and **137.79** ms at 1x1/1if, the last queued notice over its 125 ms, waiting for SRP's records in each pass's slice at their merged cost (its largest term, 26.88 ms); before the merge of #810's `084cf7a8`, 12.26, 57.73, 55.99, 14.20 and 102.71 ms at 1x1/1if, and 42.47, 187.97, 178.28, 20.25 and 647.23 ms at 8x8/2if.

An MRPDU a join, periodic or LeaveAll timer owes now waits for tier 1's records: by every source 34.20 ms at 1x1/1if at the rule's 900 us slice with GET_AS_PATH's read composed (34.00 at #901's merge, [below](#get_as_path-on-srps-talker-declarations-897)) and 104.25 ms at 8x8/2if (the tx row of `rows_tiers.py`, at the head's costs, [below](#the-bound-and-the-slice-at-140-ms-895); 34.05 at 950 us after the one cut, 33.69 at the rule's 950 us before #894's SET_CONFIGURATION cut and 94.99 at 8x8/2if then, [above](#the-rules-slice-built-895); 33.64 at 1x1/1if at the 900 us slice and 89.98 at 8x8/2if before MAAP's timer slot there was restated, 33.39 at 1x1/1if at the composed tables, 33.20 and 89.15 ms at those of their merge with THE TIERS, and 33.01 at 1x1/1if at #894's round 11's own, [below](#the-one-row-edit); 29.78 and 97.06 ms at the costs of the merge of #810's `084cf7a8`, and 28.00 and 89.01 ms before it), which `CTRL_LOOP_TX_MS` states as 35 and 105 ms (109 since #1315; 34 at 1x1/1if before GET_AS_PATH's composition, 30 before SRP's Talker declarations' merge with THE TIERS and #894's round 11; 99 at two interfaces since #894's tx row there reached 98.49 ms, and 105 since this branch's reached 104.25, [below](#the-transmits-figure-at-two-interfaces-895); `rows_tiers.tx_statements` holding each interface count's figure at or over its row and the self-tests planting each under it). That is over the 20 ms the loop before the tiers held it to by construction. [#894's ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6840564634), item 1, gives it tier 2's 90 ms where the MRP timer budget holds there, and otherwise the tightest value that does. The budget holds to 240 ms less the armed join time (`CTRL_LOOP_TX_BOUND_MS`, derived from `CTRL_LOOP_JOIN_CS`): lwSRP arms the join timer as an MRPDU is committed, so the join time plus the lateness must stay within Milan Table 4.3's 240 ms. At the 200 ms default that is 40 ms, and 90 ms would give 290; with the join timer at 19 cs, 190 ms ([below](#the-contingent-moves-908)), it is 50 ms, and with the fabric's `T_egress` counted, 49 ms ([the egress ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867990126), item 1; [below](#egress-counted)). The periodic and LeaveAll timers restart at their expiry. The row is held to that bound at 1x1/1if, and at compile time (`CTRL_LOOP_TX_MS`); at 8x8/2if it is reported.

Each tier-1 channel's last record of its burst is a row too (item 2; [`tier1_rows.py`](../../tb/verilator/ctrl_service_budget/tier1_rows.py)). At the ruling's 20 ms the built design held none of the new channel rows by every source at 1x1/1if: ACMP 27.26 ms, ADP 24.86 and MAAP 24.98, each waiting under AECP-first for every AECP record arriving in its window, and R4L 37.47 ms, AECP's burst with every notice the largest legal one, 550 B, waiting in the response buffer behind 128 B slots and holding AECP to a record a pass. The ruling's design grid ([`tier_grid.py`](../../tb/verilator/ctrl_service_budget/tier_grid.py)) held no design either: 440 candidates solved, 132 refused by their own rules, and none held every tier-1 row under 22.77 ms (R4L aside), so the lane stopped for the owner (#894).

The [ruling of 2026-11-13 on the owner's questions](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6844175391) ([confirmed by the owner](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6844947317)), option A, holds ACMP's, ADP's and MAAP's last record at 30 ms by every source, 15 % of ACMP's 200 ms command timeout; neither ADP nor MAAP has a response deadline ([FR_NFR.md](../reference/FR_NFR.md) 3.4.1). AECP's rows, R4, R4L and the first queued notice, stay at 20 ms. The largest legal notice is counted in R4L only. Under THE PACE R4L's commands are paced edits, and its bound is 238 ms at the commit, IEEE 1722.1-2021 9.3.2.6's 240 ms response time at the wire less `T_ingress` and `T_egress` ([#894's ruling of 2026-11-13 on round 5](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6848507008); [the egress ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867990126), item 1); R4 and the first queued notice keep 20 ms.

The built design is the option's, then at the slice ruling's 800 us (900 us at this head, [below](#the-bound-and-the-slice-at-140-ms-895); 950 us at #894's, [below](#the-final-passs-restatements)): AECP first, and owed-notice slots of 552 B (`AECP_OWED_BYTES`), each holding the largest legal AECPDU, so every legal command's notice is queued and R4L is AECP's burst taken as R4's is. At 1x1/1if, by every source (`flip_grade.py --check --point 1x1/1if`, ms, each against its bound), at the merge of #810's `084cf7a8` and, below it, before:

| Head | R4 (20) | R4L (240, paced; 238 with `T_ingress` and `T_egress`; 221 with #1121's `T_egress`) | ACMP (30) | ADP (30) | MAAP (30) | First queued notice (20) | R5 (90) | R6 (90) | Last queued notice (125; 130 by the amendment) | MRPDU (40; 50 at 19 cs; 49 with `T_egress`; 52 at 18 cs, #1121) | MRPDU, largest legal notices (40; 50 at 19 cs; 49 with `T_egress`; 52 at 18 cs, #1121) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| The merge | 12.80 | 188.26 | 28.69 | 26.98 | 27.10 | 14.44 | 74.80 | 69.91 | **137.79** | 29.80 | **47.25** |
| Before it | 12.26 | 187.91 | 26.81 | 24.41 | 24.53 | 14.20 | 57.73 | 55.99 | 102.71 | 28.00 | 39.61 |
| #908's lever a | 12.67 | 188.19 | 28.20 | 26.61 | 26.73 | 14.40 | 73.50 | 68.72 | **135.64** | 29.34 | **46.58** |
| The contingent moves: 19 cs, a 6 ms pace, 900 us | 12.82 | 158.34 | 28.35 | 26.76 | 26.88 | 14.50 | 65.95 | 59.60 | 117.19 | 29.49, within both | 49.70, within 50, **over 40** |
| And a build of one at 725 us; the last at 130 ms | 12.82 | 158.34 | 28.35 | 26.76 | 26.88 | 14.50 | 72.71 | 68.62 | 125.84, within 130, **over 125** | 29.78, within both | 49.99, within 50, **over 40** |
| Egress counted, the pace counted by whole ms, the map work bounded: a 7 ms pace ([below](#egress-counted)) | 12.82 | 173.37, within 238 | 28.35 | 26.76 | 26.88 | 14.50 | 72.71 | 68.62 | 125.84, within 130, **over 125** | 29.78, within 49 | 47.98, within 49, **over 40** |
| The direct index, AMAP_LIVE_WRITE at 30 us: an 8 ms pace ([below](#the-direct-index)) | 12.85 | 188.39, within 238 | 28.44 | 26.83 | 26.95 | 14.51 | 72.91 | 68.80 | 126.46, within 130, **over 125** | 29.86, within 49 | 48.09, within 49, **over 40** |
| The one-row edit's record cut, the edits a class of their own, a TICK at 50 us and ACMP's owed frame at 55: an 8 ms pace ([below](#the-one-row-edit)) | 12.93 | 188.41, within 238 | 28.64 | 27.01 | 27.13 | 14.56 | 73.39 | 69.24 | 127.22, within 130, **over 125** | 33.01, within 49 | 48.23, within 49, **over 40** |
| SRP's Talker declarations' MAAP record, 115 us, at the 8 ms pace ([below](#srps-talker-declarations-on-the-tiers)) | 12.90 | 188.44, within 238 | 28.66 | 27.05 | 27.15 | 14.57 | 73.19 | 69.07 | 126.78, within 130, **over 125** | 33.01, within 49 | **49.20** |
| And AECP's timer slot and the TICK re-measured on the merge: a 9 ms pace ([below](#srps-talker-declarations-on-the-tiers)) | 12.96 | 203.48, within 238 | 28.85 | 27.20 | 27.29 | 14.59 | 73.46 | 69.35 | 127.08, within 130, **over 125** | 33.20, within 49 | 47.86, within 49, **over 40** |
| SRP's Talker declarations composed with #894's round 11: a 9 ms pace ([below](#srps-talker-declarations-on-the-tiers)) | 13.03 | 203.49, within 238 | 29.03 | 27.36 | 27.46 | 14.62 | 73.88 | 69.73 | 127.73, within 130, **over 125** | 33.39, within 49 | 47.97, within 49, **over 40** |
| And the polls' base and a pass's events' fixed part measured again on that composition: the 9 ms pace ([below](#the-composition-measured-again-895)) | 13.11 | 203.53, within 238 | 29.29 | 27.56 | 27.65 | 14.65 | 74.47 | 72.53 | **134.94, over 130** | 33.64, within 49 | 48.32, within 49, **over 40** |
| And the slice rule's 950 us built: the 9 ms pace ([below](#the-rules-slice-built-895)) | 13.16 | 203.58, within 238 | 29.34 | 27.61 | 27.70 | 14.70 | 74.52 | 72.58 | 127.83, within 130, **over 125** | 33.69, within 49 | 48.37, within 49, **over 40** |
| SET_CONFIGURATION's record cut and paced, the paced class at 300 us: an 8 ms pace ([below](#set_configurations-record)) | 13.01 | 188.41, within 238 | 28.80 | 27.17 | 27.29 | 14.59 | 73.80 | 69.60 | 127.86, within 130, **over 125** | 33.21, within 49 | 48.23, within 49, **over 40** |
| The final pass's restatements, AECP's timer slot at 70 us, a LINK at 155, a build of one at 735 and a TICK at 55, the SRP drain at the load gate's record cost: an 8 ms pace ([below](#the-final-passs-restatements)) | 13.05 | 188.43, within 238 | 28.90 | 27.25 | 27.37 | 14.61 | 74.02 | 69.81 | **132.71, over 130** | 33.33, within 49 | 48.38, within 49, **over 40** |
| On #894's head: the slice rule's choice there, 950 us ([below](#the-final-passs-restatements)), an 8 ms pace | 13.10 | 188.48, within 238 | 28.95 | 27.30 | 27.42 | 14.66 | 74.07 | 69.86 | 127.21, within 130, **over 125** | 33.38, within 49 | 48.43, within 49, **over 40** |
| On #894's head with GET_AS_PATH read through the face (#897), an ordinary AECP record at 245 us and the paced class at 305: an 8 ms pace, the slice rule's 950 us ([below](#get_as_path-through-the-face)) | 13.25 | 188.48, within 238 | 29.14 | 27.49 | 27.61 | 14.67 | 74.32 | 72.41 | 127.52, within 130, **over 125** | 33.57, within 49 | 48.61, within 49, **over 40** |
| On #894's head with AECP's REBOOT merged (#871), its image's hot code moved: SRP's record and the drain's unit at 285 us, AECP's ordinary record at 240, the paced class at 305 and a pass's events' fixed part at 40, the last queued notice's bound at the 135 ms its row rules; 950 us and an 8 ms pace still the rules' choices | 13.23 | 188.51, within 238 | 29.22 | 27.53 | 27.65 | 14.69 | 74.81 | 72.88 | 134.74, within 135, **over 125** | 33.66, within 49 | 48.75, within 49, **over 40** |
| SRP's Talker declarations composed with #894's SET_CONFIGURATION cut, each cost the side's that moved it: the 9 ms pace ([below](#the-rules-slice-built-895)) | 13.25 | 203.59, within 238 | 29.51 | 27.78 | 27.88 | 14.75 | 74.98 | 73.04 | **134.74, over 130** | 33.88, within 49 | 48.40, within 49, **over 40** |
| And measured again after the one cut, the polls' base at 225 us: the 9 ms pace ([below](#the-composition-with-894s-set_configuration-cut-895)) | 13.30 | 203.62, within 238 | 29.68 | 27.91 | 28.01 | 14.77 | 75.89 | 73.41 | **135.43, over 130** | 34.05, within 49 | 48.63, within 49, **over 40** |
| The last queued notice's bound at its row's 140 ms and the slice rule's 900 us: the 9 ms pace ([below](#the-bound-and-the-slice-at-140-ms-895)) | 13.25 | 203.57, within 238 | 29.63 | 27.86 | 27.96 | 14.72 | 75.84 | 73.36 | 136.65, within 140, **over 125** | 34.00, within 49 | 48.58, within 49, **over 40** |
| On #901's merge `70f4056f` with GET_AS_PATH read through the face, an ordinary AECP record at 245 us and the paced class at 305, each the side's that moved it: the 9 ms pace, the slice rule's 900 us ([below](#get_as_path-on-srps-talker-declarations-897)) | 13.40 | 203.57, within 238 | 29.82 | 28.05 | 28.15 | 14.73 | 76.10 | 73.61 | 136.99, within 140, **over 125** | 34.20, within 49 | 48.77, within 49, **over 40** |
| One join time, 18 cs, and `T_egress` at each rate, the image's 8 ms (#1121): the 9 ms pace ([below](#one-join-time-and-t_egress-at-each-rate-1121)) | 13.51 | 203.59, within 221 | 29.51 | 27.90 | 27.99 | 14.83 | 74.68 | 72.80 | 133.91, within 135, **over 125** | 33.89, within 52 | 48.08, within 52, **over 40** |

So at the merged costs, the join timer at 20 cs and the 800 us slice, the flip check refused 1x1/1if: the last queued notice and txL were over their bounds, and `tier_grid.py` held no design (420 candidates solved, 126 refused by their own rules, none holding every row and the load). After the contingent moves ([below](#the-contingent-moves-908)) it held every row, and `tier_grid.py` held 6 of the 420, choosing the built design at 900 us.

The largest legal notice's costs are measured: the CPU budget harness's `aecp-largest-notice` group sends REMOVE_AUDIO_MAPPINGS and ADD_AUDIO_MAPPINGS of 63 mappings, a control_data_length of 524, from a registered controller, so each response and each notice is 550 B and each notice goes to 15 controllers (31 on the 8x8 shape).

- **The notice.** The heaviest AECP poll item that commits it is 34,359 CPU cycles at 1x1/1if (61,935 on the 8x8 shape) at the merge of #810's `084cf7a8`, 33,815 (61,578) before it, and each notice went out in one poll. So its stated cost is 365 us (655 us), 360 (650) before the merge, not the 665 us stated before (`poll_grade.STATED_US`, `aecp_long`; `rows_tiers.LONG_NOTICE_US` reads it). At that cost alone every row held at every slice from 550 to 1,300 us, and the six rows' rule picked 800 us, txL binding at 33.37 ms.
- **The command, before #904.** Its record handler (`aecp_mbx.c`, `frame`) was 742,470 CPU cycles for the ADD and 539,214 for the REMOVE at 1x1/1if (959,647 and 740,401 on the 8x8 shape), its pass 792,042 cycles against THE SHARE's 200,000, and `aecp_maps.c` 703,686 of it: the pairwise duplicate and conflict checks and a scan of the map for each mapping. At that cost R4L and txL missed at every slice, and the lane stopped for the owner (#894).
- **The command, under #904.** Each mapping is decoded once and each check is one pass ([#904](https://github.com/kebag-logic/milan-fpga/issues/904); `aecp_maps.c`): the record was 89,126 cycles for the REMOVE and 82,318 for the ADD at 1x1/1if at the merge of #810's `084cf7a8` (87,372 and 81,038 before it), stated at 940 us (`rows_tiers.LONG_RECORD_US`; 920 before), its longest pass 147,381 cycles, within THE SHARE. On the 8x8 shape the output port's stream observation, six datapath window reads a mapping as before, was most of the record: 144,293 cycles at the merge (147,843 before it), stated at 1,555 us, its pass 242,517, over THE SHARE. With its work bounded for refused edits too ([#894's egress ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867990126), item 3: a slot a key, the table ending at a mapping its port's geometry refuses) and the group's maximum-length collision and conflict edits added, all refused BAD_ARGUMENTS, the record was 92,766 cycles for the REMOVE and 86,504 for the ADD at 1x1/1if and 23,014 to 79,281 for the refused edits, each pass within THE SHARE (the collision's 96,142), stated at 975 us; on the 8x8 shape 142,634, the 1,555 us kept. With each key at its position in the key domain ([#894's ruling of 2026-11-14](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6870437042), item 1; [below](#the-direct-index)) the REMOVE was 91,625 cycles, the ADD 83,716 and the refused edits 23,883 to 75,892, 965 us by the rule, so the 975 us stayed; on the 8x8 shape 156,716, so its stated record became 1,650 us. At #895's head the largest legal command's record was 87,895 cycles at 1x1/1if (925 us by the rule) and 146,678 at 8x8/2if (1,545 us), within the 975 and 1,650 us stated (`record_classes.py`); with each edit's commit to the datapath's map store at #923's head it is 92,714 and 132,751 cycles, 975 and 1,395 us, within them ([below](#the-map-edits-commit-923)).
- **THE PACE.** Every checked edit holds AECP's next record in its ring until `AECP_PACE_MS` after it (`aecp_mbx.h`), so R4L and txL take at most one a pace ([`paced_rows.py`](../../tb/verilator/ctrl_service_budget/paced_rows.py)). The pace was 8 ms, the smallest that held txL before the merge of #810's `084cf7a8`: txL was 39.61 ms there, and R4L, its sixteen commands fifteen paces apart, 187.91 ms within the 240 ms response time its bound then was ([#894's pace ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6848507008)), 238 ms with the fabric's allowances ([below](#egress-counted)). At the merged costs no pace up to the ruling's 13 ms held txL: 47.96 ms at 7 ms, 47.25 at 8 and 9, 45.67 at 10, and 43.57 from 11 to 13, where R4L passes 240 ms from 12 (248.26). With ACMP's item itemised (#908, below) none did either: 47.29 at 7, 46.58 at 8, 44.51 at 9 and 10, and 42.96 from 11 to 13. So within 40 ms `paced_rows.choice` found none. With the join timer at 19 cs and txL's bound at 50 ms it found 6 ms, txL 49.99 ms and R4L 158.34 ([below](#the-contingent-moves-908)); with `T_egress` counted and the 975 us record it found 7 ms, txL 47.98 ms and R4L 173.37 ([below](#egress-counted)); with AMAP_LIVE_WRITE re-measured at 30 us it found 8 ms, txL 48.09 ms and R4L 188.39 ([below](#the-direct-index)); on #894's own head it finds 8 ms, txL 48.43 ms and R4L 188.48; with SRP's Talker declarations' MAAP record and the costs re-measured on their merge it found 9 ms, txL 47.86 ms and R4L 203.48 ([below](#srps-talker-declarations-on-the-tiers)), and on this branch's composition with the SET_CONFIGURATION cut it finds 9 ms ([below](#the-composition-with-894s-set_configuration-cut-895)), which `aecp_mbx.h` states. The load is 0.517 at the pin and 0.696 with every command the largest legal one on that composition, within 0.70 (`tier_grid.py`; 0.516 and 0.695 on #894's head, 0.513 and 0.692 at the direct index's costs, 0.685 at 940 us, 0.499 and 0.671 before a build of one was restated, 0.508 and 0.680 before ACMP's item was itemised, 0.470 and 0.637 before the merge).

At 8x8/2if the size fixture's image, at the merge of #810's `084cf7a8`, was 125,200 B of rom (125,792 B at #894's head, 126,608 at this branch's, [section 5](#5-fit)), 59.0 RAMB36, and the platform's 60.0: the ledger names both there, the fixture's at the 59.0 of the fallback of #894's [ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6844175391), item 2, and the platform's within its cap of 60.5 ([section 5](#5-fit)). The owed-notice queue is compiled out where `AECP_MBX_OWED_SLOTS` is 0. At 1x1/1if the size fixture's image is 111,024 B of rom and 55,152 B of sram on #894's head (112,424 and 55,200 at this branch's), 41.0 RAMB36, its 552 B slots included, since SET_CONFIGURATION's cut ([below](#set_configurations-record)); 110,800 B after the one-row edit's cut ([below](#the-one-row-edit)), and 110,576 B and 40.5 RAMB36 before it.

### The polls' base and ACMP's item ([#908](https://github.com/kebag-logic/milan-fpga/issues/908))

#810's last re-measure raised several stated costs of the control loop at 1x1/1if without attributing them, two of them the polls' base, 155 to 205 us, and ACMP's owed frame, 35 to 120 us (125 with tsn-c-stack #32), and at those costs the last queued notice and txL were over their bounds (above).

**ACMP's item, itemised** (#908, lever a).
Since THE KEPT COMMAND's redelivery (`acmp_mbx.c`), the poll that sends an owed frame also offers the kept record to the core and hands the records behind it to their handler, and the item was the whole poll.
On this branch's head before the levers, `backlog-owed`, the one group that stages owed ACMP frames, measured that poll at 12,259 CPU cycles at 1x1/1if, over its stated 12,000, and at 15,558 at 8x8/2if.
Each of those offers is an ACMP record's (`acmp_rx`), which the testbench now traces, so the item is the send alone and the offers are their own (`poll_grade.py`):

- **The item**, the poll less the offers nested in it: at most 4,744 and 6,134 cycles at lever (a)'s head, stated at 50 and 65 us then (55 and 70 at the head, `poll_grade.STATED_US`).
- **A declined offer** is held to its own cost wherever it runs: at most 1,589 and 1,550 cycles at lever (a)'s head, 20 us at both points. An offer is declined exactly when the next offer is the kept record's re-offer, since a declined record is kept and no later record is taken while it is.
- **An accepted offer** is its command's handling, once a command, which the rows charge at the record's arrival. The kept record's accepted re-offer is held to the ACMP record's stated cost (at most 6,209 and 8,196 cycles at lever (a)'s head).

The declined offers are at most two a sent owed frame and one, in any window: each re-offer follows its own send, and a command is first declined only once the one kept before it was accepted, which takes a send.
The harness holds that bound over each log, and refuses a planted redelivery after every poll by it (`acmp-redelivered-every-poll`).
The rows and the load charge the declines so (`rows_grade.acmp_items`, `item.acmp_declined`), and the flip check refuses a model that counts them once a send.
At 32x32/2if the item stays the whole poll, as measured there.

At these costs, by every source at 1x1/1if, txL was 46.58 ms at the 8 ms pace and the last queued notice 135.64 ms (47.25 and 137.79 before), and the load was 0.499 at the pin. 8x8/1if's load, derived from 8x8/2if's stated costs at one interface's constants and counts, was 0.696 (0.727 before).

**The polls' base, attributed** (#908, lever b).
The base's heaviest leg is `acmp-cmd`: its pass that hands an ACMP binding to SRP (`srp_mbx_bind`) and marks the store reproduces each image's stated base, 14,287 CPU cycles on #810's `2cc852fa` (155 us by the rule) and 19,159 on `da1869a3` (205 us).
On this branch's head before the cut, `ccb47e39`, that pass is 18,881 cycles, and each of the three candidates measured alone on it gives:

| Candidate | The pass, cycles | Its share |
|---|---:|---:|
| The two-cycle register read (`KL_mbx`, `dev-soft-core` `3ba76ae7`), undone: one cycle again | 18,879 | 2 cycles |
| The hot list without `nvm_any`, undone: `nvm_any` out of line in its old place | 18,678 | 203 cycles |
| KLJ3 and the rest of the merge | | the other ~4,400 |

- **The register read** costs a cycle a mailbox read: 8.02 cycles on average against 7.03, and the pass reads about twelve.
- **The hot list's share** is the code layout's.
- **The rest is the data cache's.** The pass commits the same instructions at `2cc852fa` and `da1869a3` (2,034 and 1,991) and 8 more fetch refills.
  - The store's own functions grew 1,440 cycles: `nvm_mark`, `nvm_publish`, the new `nvm_open_set` and `ctrl_app_aecp_store_words`.
  - The rest is SRP's bind on unchanged instruction counts: the sink's copy (`forward`) by 1,100 cycles on 131 instructions, `deliver` by 863 on 367, `srp_mbx_bind` by 523, `snapshot` by 399.
- **The mechanism** is where the data cache ([section 9](#9-the-cpus-data-cache): 8 KiB, direct-mapped, 64-byte lines) puts the store's state. KLJ3 grew it, `nvm_store.c`'s `nvm`, from 296 to 552 B. On both images after the merge its nine lines fall on the sets of SRP's state's first nine: sets 68 to 76 at `da1869a3`, 84 to 92 at `ccb47e39`. At `2cc852fa` they shared three. At lever c's head those lines held what every pass's polls read beside the store's status: SRP's interface and its fields ahead of its two frame buffers, its first 300 B at one interface.

**The cut, tried** (#908, lever c).
Since the growth is the data cache's, the cut tried was where the cache puts the store's state: addresses alone, so no behaviour changes.
On `acmp-cmd`, the heaviest leg, and on the groups each placement moved:

| Placement | Heaviest base, cycles | What else it moved |
|---|---:|---|
| None (the head lever c measured) | 18,881 (200 us) | |
| SRP's state, then the store's, first in `.bss` | 14,514 (155 us) | THE RETRY's rounds over their stated cost: of two notices up to 69,678 cycles against 59,500, of one up to 37,788 against 34,000; AECP's item up to 21,530 against 21,000 |
| The store's state alone first | 14,545 (155 us) | AECP's item up to 21,634 against 21,000, where lever c's head's most was 17,913 |
| No object moved; the store's per-pass fields last in its state | 17,878 (190 us) | |

- **Moving the store's state first moves AECP's data, and the conflict goes with it.** The loop schedules THE RETRY by `AECP_ROUND_COLD_US` and `AECP_NOTICE_US` (`aecp_mbx.c`), so restating them would change what a pass admits, a behaviour change. At an AECP item of 230 us the last queued notice was 125.87 ms then, even at a base of 155 us.
- **Moving only the store's fields** keeps every other address, but the bind still finds the store's dirty set on SRP's lines.
- None of the three is taken. The first was committed and is reverted.

So after the cuts the rows at 1x1/1if were lever (a)'s: txL 46.58 ms at the 8 ms pace and over 40 at every pace to 13 ms (42.96 at 11), and the last queued notice 135.64 ms, both over their bounds.

### The contingent moves ([#908](https://github.com/kebag-logic/milan-fpga/issues/908))

[#894's contingent ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6858269025) applies to the rows the cuts leave, each bound moving only if its own row fails after them:

- **txL** was over 40 ms at every pace that holds R4L within 240 ms, so the join timer is armed at 19 cs, 190 ms, within Milan v1.2 Table 4.3's 180 to 240 ms (`CTRL_LOOP_JOIN_CS`, `ctrl_loop.h`; `srp_mbx.c`'s `SRP_JOIN_CS` configures lwSRP with it, so no donor changes), and THE TRANSMIT's MRPDU bound was 240 ms less it, 50 ms, derived in the code (`CTRL_LOOP_TX_BOUND_MS`; 49 ms since `T_egress` is counted, [below](#egress-counted), and 52 ms at 18 cs since #1121, [below](#one-join-time-and-t_egress-at-each-rate-1121)). The pace stayed the smallest that held, then 6 ms (`AECP_PACE_MS`; 9 ms at the head).
- **The slice** then followed the slice ruling's rule, since every row held by every source: 900 us at 1x1/1if (`CTRL_LOOP_SLICE_US`; 950 us on #894's head since [#894's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6888782796), and 900 at this branch's, [below](#the-bound-and-the-slice-at-140-ms-895)), txL binding.
- **A build of one MRPDU**, restated. A 900 us slice held one MRPDU's build, so the `srp` group's build after its Listener Ready made its declarations in the first MRPDU's pass: 68,951 CPU cycles at 1x1/1if, over the 430 us stated (`whole_grade.py` refuses that group at this branch's start, `ccb47e39`, too). By the rule it was 725 us (`CTRL_LOOP_BUILD_ONE_PASS_US`; 735 us since the SET_CONFIGURATION cut, [below](#the-final-passs-restatements)), and an owed MRPDU, stated at a build of one's cost, with it (`poll_grade.STATED_US`). At 8x8/2if the same build measured 147,613 cycles, 1,550 us by the rule, over the 1,300 us slice it must fit (`ctrl_loop.c`), so 8x8/2if's 1,215 us stands, refuted, reported with its rows.
- **The last queued notice** was then 125.84 ms at 900 us, over decision D's 125 ms at every slice that holds the other rows, so by [the amendment](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6862465874) to the ruling's item 2 its bound at 1x1/1if was, on #894's head, that row rounded up to the next 5 ms, 130 ms (`AECP_QUEUED_MS`, `aecp_mbx.h`; [`queued_bound.py`](../../tb/verilator/ctrl_service_budget/queued_bound.py) derives it, and the flip check refuses any other statement). txL was then 49.99 of 50 ms.

Every row at 1x1/1if held (the table [above](#the-tiers)), the load was 0.513, and each image was within its cap. #908 stays open until the last queued notice is within 125 ms and txL within 40 ms with the join timer at 20 cs, when the original bounds return.

### Egress counted

[#894's egress ruling of 2026-11-13](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867990126) counts the fabric's allowances ([FR_NFR.md 3.4.1](../reference/FR_NFR.md#341-control-service-budget-and-normative-timing)) in the bounds a wire deadline sets, and its other items follow:

- **The bounds** (item 1). `ctrl_loop.h` states `CTRL_LOOP_T_INGRESS_MS` and `CTRL_LOOP_T_EGRESS_MS`, 1 ms each (`T_egress` at each rate since #1121, [below](#one-join-time-and-t_egress-at-each-rate-1121)). THE TRANSMIT's MRPDU bound is 240 ms less the armed 190 ms and `T_egress`, 49 ms (`CTRL_LOOP_TX_BOUND_MS`), and R4L's paced bound 240 ms less both, 238 ms (`paced_rows.PACED_BOUNDS`), each derived. The harness holds a join interval commit to commit to 181.0 to 239.0 ms, Table 4.3's range less `T_egress` at each end (`join_grade.py`); the bench capture holds the wire to 180.0 to 240.0 ms.
- **The pace's count** (item 2). The gate compares whole milliseconds, so a window of w ms holds ceil((w + 1) / P) edits, not 1 + floor(w / P) (`paced_rows.edits`, held to a simulation of the gate, `gate_most`, with the earlier rule planted).
- **The map commands** (item 3): above.
- **The join grader** (item 4). A timer's run-out is resolved by the builds after it, wherever they come (`mrpdu_grade.resolve`): released, empty, late past THE TRANSMIT's 49 ms, absent, or unresolved where the run ends first. Late and absent fail a run. Re-graded, round 7's 14 published legs give 57 intervals, 185.65 to 190.03 ms, none late, absent or unresolved; the earlier grader, which looked 100 ms past a run-out and dropped a run-out whose first build sent nothing, found 52.
- **The pace.** At those bounds and the 975 us record, 6 ms put txL at 53.86 ms; 7 ms was the smallest that held, txL 47.98 ms and R4L 173.37 ms (`AECP_PACE_MS`). The slice rule still gave 900 us and the last queued notice's rule 130 ms. With the direct index the pace is 8 ms ([below](#the-direct-index)).

Every row at 1x1/1if held, the load was 0.513 at the pin and 0.509 with tsn-c-stack #32, and each image was within its cap.

### The direct index

[#894's ruling of 2026-11-14](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6870437042) makes the map-edit table a direct index, so the #904 work bound holds at every geometry the builder accepts:

- **The index** (item 1). A key's slot is its position in the port's key domain: its stream or cluster times the most channels a key's stream or cluster has, plus its channel (`aecp_maps.c`, `place`). The domain is the build's shape, read from the image's descriptors (`aecp_shape.py`, `key_domain`; `AECP_ENTITY_KEY_*`): every STREAM_OUTPUT and the channels of each format it advertises at an output port, each cluster of a STREAM_PORT_INPUT and its channels at an input port. A static assertion holds the table's declared slots to every position `place` forms, the most streams or clusters times the most channels (`MAP_DOMAIN`), so a table that would overflow is refused at compile time: the AECP campaign's `map-table-each-direction-alone` plants one of each direction's own product, 16 slots at 1x1/1if, where an input key's index reaches 56. The port's geometry refuses a mapping first, as before, and a key outside the domain takes the same turn, BAD_ARGUMENTS before its port is read; no product state reaches it, since a format is set only where the integrator calls it supported and a cluster's channels are fixed. The definition test passes unchanged.
- **The table's size.** Apart from that bound, the table has at least the 256 slots it held before (`MAP_FLOOR`), a layout choice, not the domain's ([#909](https://github.com/kebag-logic/milan-fpga/issues/909)). With the domain's 64 at 1x1/1if, the edit's stack frame moved 192 B and the largest legal command's record rose then from 91,625 CPU cycles to 98,720 by the 8 KiB direct-mapped data cache alone. Restated, that would be 1,040 us, which would move the pace to 9 ms and the 1x1/1if load with every command the largest legal one to 0.705, over 0.70, so `tier_grid.py` would hold no design. At 256 slots the record was then 91,625 cycles, 965 us by the rule, and the 975 us stayed. On the 8x8 shape the record was 156,716 cycles with the table at 256 slots (146,010 at the domain's 72, 142,634 at round 8's head), most of the rise in the memory copies after the edit, the same code's data cache again, so 8x8/2if's stated record became 1,650 us. At the head the record is 87,895 cycles at 1x1/1if and 146,678 at 8x8/2if, within the 975 and 1,650 us stated (`record_classes.py`).
- **The datapath events and the pace** (item 4). Measured again, AMAP_LIVE_WRITE's take and sinks were 25.51 us at 1x1/1if, 30 us by the rule, over the 25 stated (it was 25.32 at round 8's head), so `DATAPATH_US` states 30. Then txL was 49.69 ms at 7 ms, and 8 ms was the smallest pace that held: txL 48.09 ms within 49 and R4L 188.39 within 238 (`AECP_PACE_MS`; 48.43 and 188.48 at the head). Every 1x1/1if row held by every source, the slice rule still gave 900 us (least margin +0.019), the last queued notice's rule 130 ms, and `tier_grid.py` held 18 of its 420 designs, choosing the built one. 8x8/2if's reported rows were then, at 8 ms and 1,650 us: R4L 195.74 ms within 238, txL 446.92 ms over 49 as before.
- **The controls** (item 2). `Core.EveryAcceptedMapKeyIsItsOwn` adds and removes every key a port accepts, in commands of 63 mappings, each key held as its own. The work arm runs it at every checked-in configuration and at two wider geometries the builder accepts, 16 talkers of 4 channels and 16 of up to 32 (`aecp_arms.py`, `KEY_GEOMETRIES`), each edit within 2 (n + R). `Core.EveryKeyOfTheDomainIsItsOwn` fills the whole domain and `Core.MapKeysOutsideTheDomainAreRefusedAtTheirTurn` holds its edge. The 8, 16, 32 and 63 counting controls and the quadratic plants stay, and new plants of colliding indices and a domain one channel wide are caught.
- **The images.** Every image's rom was then the same as round 8's or 8 B smaller, and sram and tiles were unchanged (each image at the head: [section 5](#5-fit)).

### The one-row edit

The full arm A at 1x1/1if on `7398ec0a` ([#894's measurement](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6878200592)) found the AECP record over its statement in `aecp-fanout`, a group no pass had run since round 4: a REMOVE_AUDIO_MAPPINGS of one row 27,851 CPU cycles (295 us by the rule) and its ADD 22,932 (245), against `record.aecp`'s 235 us. [#894's round 11](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6878230332) cut it first and, [as amended](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6878532871), took the edits as a class of their own where the cut left the REMOVE over:

- **Where the cycles went.** A committed-PC trace of each record, its lines read from a `-g` build of the same code, split the REMOVE: 4,321 commits, 10,397 cycles of short pipeline stalls, 10,349 of instruction-fetch stalls (143 refills of 64 B, nearly all distinct lines) and 2,784 of data stalls. #904's one-pass check (`1b70cedd`) added 1,643 commits to the record before it: `look`'s copy of each row and the REMOVE pass's copy of each kept row were each a call of `memcpy` of 8 B, about 120 cycles, and the edit cleared 960 B of its table whatever its size. The commits after it add no commits but 2,495 cycles, lines cached before that are cold at the later layouts.
- **The cut** (`aecp_maps.c`). A mapping is copied a coordinate at a time and a row's words are composed in registers, so no edit calls `memcpy` but for its response's rows; the edit clears only the slots `place` forms and each mapping's link, marks and occurrences at its turn in the table, 64 B and 3 B a mapping at 1x1/1if; a REMOVE looks up only the rows of its port's map from the first equal to a held mapping to one past the last, which its FOUND pass holds, keeping those before in place and moving those after down; and the descriptor and page are echoed a byte at a time. The direct index, the 2 (n + R) work bound, every refusal and its precedence stand, and the definition test passes unchanged. `Core.MapEditWorkReadsOnlyWhatItCleared` starts each of the work arm's edits from the table an earlier one left, and `Core.MapCommandsEchoTheirDescriptorAndPage` holds the echo; the AECP campaign plants each new path (twelve rows, each caught by name). At 1x1/1if the REMOVE was 22,728 cycles, 240 us by the rule, 348 over the 22,380 that 235 allows, the ADD 20,595, within, and the largest legal command's 86,978 (915 us; 975 kept); on the 8x8 shape the largest legal command's was 145,770 (1,535 us; 1,650 kept). The cut moved every other record of the run by the layout alone: a variant that also wrote the response's rows from the table was 112 B longer and raised every other record of the group by 300 to 400 cycles.
- **The edits a class of their own** ([`edit_rows.py`](../../tb/verilator/ctrl_service_budget/edit_rows.py)). Every checked edit is paced, so of the k AECP records a row counts in a window of w ms at most `min(k, ceil((w + 1) / P))` are edits (all k unpaced); each was then charged a one-row edit's record, `EDIT_RECORD_US`, 260 us at 1x1/1if (24,360 cycles, a REMOVE of one output row in the answering-ports arm; arm A's input REMOVE was 240) and 325 us at 8x8/2if (30,563), and every other record `record.aecp`'s 235 and 265 us. At the head `EDIT_RECORD_US` is the paced class's record, its dearest member's, 300 and 595 us, since SET_CONFIGURATION joined the class ([below](#set_configurations-record)). The largest legal command stays the R4L and txL rows' (`LONG_ROWS`). Every 1x1/1if row held by every source at that cut: ACMP 28.64 ms, the last queued notice 127.22 and txL 48.23 (at this branch's, [below](#the-composition-measured-again-895)). A flat 295 us would put ACMP at 33.21, the last notice at 135.37 and txL at 53.07 over their bounds.
- **The pass's records by class** ([`record_classes.py`](../../tb/verilator/ctrl_service_budget/record_classes.py)). A final pass holds each AECP record to its class's statement by the rule, an edit as an edit only where the next record follows it by more than the pace less 1 ms, and refuses a pass whose arm A legs at 1x1/1if did not run every group of the arm. Its planted controls run in the harness self-test, and round 11's final pass, every group of arm A at 1x1/1if beside round 9's legs at every other point and the answering-ports arm's `aecp-fanout` at both, is held to it.
- **The TICK.** One TICK at `7398ec0a` was 4,617 cycles, in `backlog-adp@program-0`, AECP's sink sending an owed frame inside it (every other at most 3,241); under the cut the same TICK is 3,242, the frame sent outside it. A TICK at 1x1/1if was then stated at 50 us, the larger kept (`load_grade.STATED_US`, both columns), which moved no row by more than 0.06 ms; it is 55 us since the SRP drain's record cost moved ([below](#the-final-passs-restatements)). The cut's full arm A has a TICK of 4,612 cycles, in another group, the same coincidence: 50 us by the rule, within.
- **ACMP's owed frame.** Under the cut its send in `backlog-owed` is 4,890 cycles (4,723 at `7398ec0a`), 55 us by the rule, over the 50 stated, the code after the map edit's moved by the cut; it is stated at 55 us at 1x1/1if (`poll_grade.STATED_US`, `load_grade.STATED_US_DONOR`). The tx row then took a seventeenth pass, 33.01 ms within its 49 (33.38 ms at #894's head's 950 us slice, 34.00 at this branch's 900 us), and `CTRL_LOOP_TX_MS`, THE TRANSMIT's stated figure, was 34 ms (`ctrl_loop.h`), a figure only a static assertion read on #894's image, every image of which was byte-identical to the one measured. In this branch a withdrawn Talker's hold-off reads it too (`SRP_REDECLARE_CS`, `srp_mbx.c`), and it is 105 ms at two interfaces ([below](#the-transmits-figure-at-two-interfaces-895)). On the 8x8 shape's legs every statement was checked the same way, and two are raised there: a pass's events' fixed part to 35 us (2,859 cycles in `notice-every-0`, 2,093 at round 9's head) and ACMP's owed frame to 70 (6,193 cycles, already 6,239 at round 9's head), so 8x8/2if's reported rows are those of the table above and its load 0.794.
- **Not the formal measurement.** In the answering-ports arm, labelled and never the formal measurement but for its `aecp` group and the edits ([the harness](../../tb/verilator/ctrl_service_budget/README.md)), `aecp-fanout`'s SET_CONFIGURATION, which arm A's fixture refuses, was 33,724 cycles at 1x1/1if under the cut (355 us by the rule; 33,692 at `7398ec0a`, 33,533 at `12180198`) and 78,332 on the 8x8 shape (825 us); no stated cost covered it, and [SET_CONFIGURATION's record](#set_configurations-record) below is its cut.
- **The images.** The cut added code to every image, its rom by alignment 224 B in each 1x1 image (the 1x1/1if size fixture 110,576 to 110,800 B, taking its next granule, 41.0 RAMB36, within 56) and 208 B in each 8x8 image (the 8x8/2if platform 130,496 to 130,704 B of 131,072, 60.0 RAMB36; the 8x8/1if platform at 56.0). Sram is unchanged.

### SET_CONFIGURATION's record

The answering-ports arm's SET_CONFIGURATION, on a path the product reaches since its ports answer as that arm's do, was over every stated cost: [#894's ruling of 2026-11-14](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6883864236) cut it once, with no fast path past the running check, and paced it where the cut left it over the ordinary 235 us:

- **Where the cycles went** (a committed-PC trace of the record and the passes after it, on `9606b3a9`'s image, at both points). At 1x1/1if the record's 33,724 cycles were 6,322 commits, 16,131 of short stalls, 8,823 of fetch stalls and 2,448 of data stalls: its change's publication 8,376 (the face writing and looking up every stream entry of the configuration, 4,294 of it), the running check of each of the four streams 6,618, the command's scans of every descriptor 6,198, and the record's handling around them. On the 8x8 shape's 78,332 the publication was 27,666 (every stream entry 19,905) and the running checks of its 18 streams 22,704. In this arm the stream port is the harness's, which answers without a window read, so the running check's six GSI reads a stream in the face are not in the measured record; the product's are.
- **The completion.** In this arm the accepted command never waits: the face's commit is acknowledged inside the port, the record answers SUCCESS (on the 8x8 shape the pass's poll sends it), and no later poll or TICK does any of its work. The pass's poll fans out its notice to the registered controllers (20,211 cycles at 1x1/1if, AECP's notice item), and the window's only TICK comes before the command (2,159 cycles at 1x1/1if, 25 us by the rule; 2,404 on the 8x8 shape, 30 us), within `event.TICK`'s 50 and 40 us then (55 at 1x1/1if since). The wait's completion after a late acknowledgement, which republishes an owed interface whole, is staged by no arm.
- **The cut** (`aecp_commands.c`, `aecp_face.c`). The running check observes every stream of the configuration in force, first, as before, but briefly: bound and running are all it uses, so the face reads one GSI word a stream, selector 0, whose answer proves the window answers, where it read six. An input bound or an output streaming still answers STREAM_IS_RUNNING, a SET naming the index in force included, and an observation the window does not answer still ENTITY_MISBEHAVING (Milan v1.2 5.4.2.5; IEEE 1722.1-2021 7.4.7). The change names whether the configuration index moved, and the face writes the configuration's stream entries only then: a SET naming the index in force, the first of which sets its override, commits the settings alone. Statuses, their order and the notify rule are unchanged. At 1x1/1if the record was 28,509 cycles at the cut, 300 us by the rule, still over 235, and 55,377 on the 8x8 shape (585 us); on the final image 28,376 and 56,474 cycles (below).
- **Paced** (`aecp_commands.c`; THE PACE, `aecp_mbx.h`). An accepted SET_CONFIGURATION stamps the pace as a checked edit does, so it holds AECP's next record for `AECP_PACE_MS` and shares the edits' count, at most `ceil((w + 1) / P)` paced records in a window of w ms. The paced class's record is the dearer of its members' by the rule (`edit_rows.PACED`): at 1x1/1if a one-row edit's 260 us and an accepted SET_CONFIGURATION's 300 (28,376 cycles on the final image), so 300 (305 once the answering-ports arm's `path` port reads the window, [below](#get_as_path-through-the-face)); on the 8x8 shape 325 and 595 (56,474), so 595. At its record every 1x1/1if row held by every source: ACMP 28.80 ms, the last queued notice 127.86 and txL 48.23; the pace stayed 8 ms by its rule, and the slice rule chose the built design ([the final pass](#the-final-passs-restatements) then restated four costs). A planted control that charges an accepted SET_CONFIGURATION as ordinary, out of the pace, is refused by name in the tier model (`edit_rows.controls`) and in the pass check.
- **The tests and plants.** `Core.TheRunningCheckObservesEveryStreamBriefly`, `Core.AConfigurationChangeNamesWhetherItsIndexMoved`, `Face.TheRunningCheckReadsOneWindowWordAStream`, `Face.OnlyAMovedConfigurationIndexWritesTheStreamEntries` and `Mailbox.AnAcceptedConfigurationHoldsTheNextRecordForThePace` hold each path, and the AECP campaign plants thirteen defects in them, each caught by name (`aecp_configuration_mutants.py`).
- **The pass's records.** `record_classes.py` holds the answering-ports arm's `aecp-fanout` SET_CONFIGURATION and SET_STREAM_INFO records by class (SET_STREAM_INFO's 19,925 cycles on round 12's legs, 210 us by the rule, an ordinary record), and refuses a pass whose answering-ports leg at 1x1/1if ran no accepted SET_CONFIGURATION or no SET_STREAM_INFO there. It names a record by the first response committed before the next record starts, so a record that answers nothing is never named by a later one's.
- **The images.** The cut and the stamp add 216 B of rom to each image but the 1x1/1if size fixture, 224 B there (111,024 B, 41.0 RAMB36, on #894's head); the 8x8/2if platform there holds 130,920 B of 131,072, 60.0 RAMB36, 152 B spare, and the 8x8/1if platform 129,624 B, 56.0 (this branch's: [section 5](#5-fit)). Sram is unchanged.

### The SRP drain's record cost

`ctrl_loop.h` stated `CTRL_LOOP_SRP_UNIT_US`, the SRP record cost the slice keeps for each record it starts (`ctrl_loop.c`: a record starts only while the slice has that much left), at 250 us at one interface, where the load gate states an SRP record at 280 us: a 280 us record could start with 250 us left ([#894](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6886633874), from [#895](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6886630886), item 8). It is now the load gate's `record.srp` at each point, the dearer of the two columns', 280 us at one interface and 365 at two, and `load_grade.py --check` refuses any other figure by name, with a planted control at each point. `Loop.L23TheDrainIsTierTwoInASlice` reads the constant, so it holds the limit at 280. Only the one-interface images change, in `ctrl_loop.o`, at equal sizes; every two-interface image is byte-identical, so the 8x8/2if legs stand, and every one-interface leg was measured again.

### The final pass's restatements

On #894's head (`07ed787e`): the figures are that image's. This branch's head's are [below](#the-bound-and-the-slice-at-140-ms-895).

Every stated table was compared by the rule, at the final firmware, against the full arm A, the whole answering-every-port arm and the answering-ports leg at 1x1/1if, each figure named by its leg, and against the 8x8 legs at 8x8/2if (the survey at `9606b3a9` read arm A alone at 1x1/1if). Four 1x1/1if costs were over their statements, the first three the same work as at `9606b3a9`, moved by the SET_CONFIGURATION cut's code:

- AECP's timer slot, 6,206 cycles in six of the answering-every-port arm's sixteen groups (5,329 and 5,753 at `9606b3a9`; that arm's `notice-every-0`, the one group of it measured at `9606b3a9`, is under 5,500): 70 us, both columns.
- A LINK, 14,715 cycles in arm A's `fixture` group (13,956 at `9606b3a9`): 155 us (`rows_grade.ROW_COSTS`).
- A build of one, the `srp` group's after its Listener Ready, 69,635 cycles (68,972 at `9606b3a9`): 735 us (`CTRL_LOOP_BUILD_ONE_PASS_US`, which only a static assertion reads, so every image is byte-identical), and an owed MRPDU with it.
- A TICK, once the SRP drain's record cost is the load gate's ([above](#the-srp-drains-record-cost)), 4,784 cycles in arm A's `backlog-adp@program-0` (4,692 before it): 55 us, both columns.

With them **the last queued notice at 1x1/1if was 132.71 ms, over its 130 ms**, at the design then built (900 us, tier 1 aecp-first, tier 2 srp-first, AECP queue): it took 70 passes, two more, and its largest term was SRP's 26.32 ms. The slice rule (`tier_grid.py`) held 10 of 420 candidates and chose 950 us, tier 1 aecp-first, tier 2 srp-first, AECP queue, cap 2. Without the build of one's and the TICK's restatements every row held, the last queued notice at 127.98 ms; either alone put it over (132.64 and 132.65 ms). Every other 1x1/1if row held by every source, the load was 0.516 and 0.512, and the pace stayed 8 ms. [#894's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6888782796) takes the rule's choice: the built slice at one interface is the slice rule's within 650 to 1,100 us, 950 us on #894's head, which its `ctrl_loop.h` states and the model's self-test holds; the 130 ms bound stays. At 950 us every 1x1/1if row holds by every source (the table [above](#the-tiers)): R4 13.10 ms, the last queued notice 127.21, ACMP 28.95 and txL 48.43; the load is 0.516 and 0.512, the pace stays 8 ms, and the slice rule chooses the built design. `CTRL_LOOP_BUILD_MOST` stays 1, a 950 us slice being shorter than a build of both of an interface's MRPDUs (1,010 us). Only the one-interface images changed, `ctrl_loop.o` at equal sizes; every one-interface leg was measured again on them, and every stated table holds there by the rule but for the class lines. A SET_CONFIGURATION cannot complete late on the product port: the datapath takes a commit on its crossing's pulse with no backpressure and acknowledges it within the contract's 64 cycles (2 polls on the split composition, `sim_split.cpp`), which the firmware outwaits, so no interface is ever owed and no change waits. That holds while the datapath's clock runs and is out of reset, which in the product is whenever the mailbox's is: `cd_milan` is a clock output of the PLL that makes `cd_sys` (`milan_soc.py`, `pll.create_clkout`), and each output's domain takes the PLL's lock as its reset, so both are held in reset until the PLL locks and enter it when it loses lock, each released through its own synchronizer. A datapath clock or reset of its own would reopen the late path.

### SRP's Talker declarations on THE TIERS

At round 5's head `62298ab5`, superseded by the subsections below: the figures are that image's.

[The ruling of 2026-11-14 on #895's composition with THE TIERS](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6876349305) settles what the merge moves:

- **The costs** (item 2). The composed tables are #894's with one cost #895's, MAAP's record, a range lost to a peer's ANNOUNCE that restarts the core: 115 us at 1x1/1if and 150 at 8x8/2if, against #894's 90 and 130. Measured again on the merge, every group of arm A, the `answering-every-port` arm, the `valid-destinations` arm and arm B's `aecp` group, AECP's timer slot is 6,805 CPU cycles at 1x1/1if (75 us by the rule; 65 stated) and the TICK 4,385 (50; 45), and at 8x8/2if AECP's timer slot 10,824 (115; 105), the TICK 4,948 (55; 40), a pass's events' fixed part 2,882 (35; 30) and MAAP's record 14,361 (155; 150), so `load_grade.py` states them, in both columns (with tsn-c-stack #32 the 8x8/2if TICK keeps its 85). The same AECP group on #894's own image is 6,188 cycles: the pass that holds the dearest slot runs 4,321 instructions against 4,234 and refills the instruction cache 119 times against 106, the code's placement the merge moves, the instruction side of what [#909](https://github.com/kebag-logic/milan-fpga/issues/909) records for data, not traced to a function and not chased. The dearest TICK at 1x1/1if carries AECP's work, which #894's does not: the event's composition moved. An AECP record measured 28,173 cycles in `aecp-fanout` (300 us; 235 stated), and 27,851 on #894's own image, so it is #894's to check ([#894](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6876349104)), and it stays 235 us until #894 restates it. #894's round 11 cut the edit and took the edits as a class of their own ([above](#the-one-row-edit)): at round 6's `bf0844f1` a paced edit was at most 245 us by the rule and every other record 220 ([below](#the-composition-measured-again-895)); at this head the dearest edit is 255 us, the paced class's dearest record 300 and the ordinary class's 225 ([the record classes graded](#the-record-classes-graded-895)).
- **The pace** (item 1). At those costs and the 8 ms pace the tx row at 1x1/1if is 33.20 ms and txL 49.46, over its 49 ms (at #894's costs with #895's MAAP record alone, 33.01 and 49.20). The tx row does not depend on the pace. By #894's rule the pace is the smallest whole ms that holds txL within 49 ms and R4L within 238 at 1x1/1if (`paced_rows.choice`), 9 ms at round 5's head `62298ab5` (and 9 at this head), and `aecp_mbx.h` states it (`AECP_PACE_MS`): txL 47.86 ms and R4L 203.48 there (47.60 and 203.44 with #894's AECP timer slot and TICK). At round 5's head every 1x1/1if row held by every source: the last queued notice 127.08 ms within 130 and ACMP's last record 28.85 within 30. The slice rule still gave 900 us there (least margin +0.0225; at 9 ms and #894's two costs it gave 950), the last queued notice's rule 130 ms, and `tier_grid.py` held 18 of its 420 designs, choosing the built one; the load was 0.515 at the pin, 0.511 with tsn-c-stack #32, and 0.694 with every command the largest legal one, each within 0.70. 8x8/2if's reported rows at 9 ms: R4L 210.90 ms within 238, txL 399.09 ms over 49 as before.
- **THE TRANSMIT's figure** (item 1). `CTRL_LOOP_TX_MS` states the built design's tx row by every source rounded up to the ms, and `rows_tiers.tx_statements` refuses a figure under it: at 1x1/1if the row was 33.20 ms at round 5's head (33.69 at round 7A's `4c9757ee`, [below](#the-rules-slice-built-895); 34.00 at this head), so the figure is 34 ms (30 before), within `CTRL_LOOP_TX_BOUND_MS`'s 49 (`ctrl_loop.c` holds it there at compile time); at 8x8/2if the row was 89.15 ms (94.99 at `4c9757ee`; 104.25 at this head), under the 98 stated, which stands (reported, not held). A withdrawn Talker's hold-off adds a JoinTime and that figure to two LeaveAllTime periods in whole centiseconds (`SRP_REDECLARE_CS`, `srp_mbx.c`), so it was 2,023 cs at one interface (2,022 before) and 2,029 at two (2,030 since, [below](#the-transmits-figure-at-two-interfaces-895)), still no sooner than the 2,000 cs IEEE 802.1Q-2018 35.2.2.8 asks between a Leave and a changed FirstValue; the Talker tests read their horizon from the same headers.
- **The ROM** (item 4). At round 5's head the platform's 8x8/2if image planned 60.5 RAMB36, 184 B of `rom` past 60.0, and its entry is 60.5, the owner's cap, with 1,864 B left then (1,656 at round 6's `bf0844f1`, [below](#the-composition-measured-again-895); 1,368 at this head) and a debt of 4.5 RAMB36 owed to S14; the size fixture and both of the harness's 8x8/2if arms are within #894's 59.0, and every other point within 56 ([section 5](#5-fit)). The pace and THE TRANSMIT restatements leave every image's linked ROM and SRAM sizes unchanged.
- **#894's round 11** (the merge of `9606b3a9`; [above](#the-one-row-edit)). Each cost is the one of the side that moved it from the merge base `7398ec0a`, the larger where both did: ACMP's owed frame #894's, 55 us at 1x1/1if and 70 at 8x8/2if; AECP's timer slot, the 8x8/2if TICK and MAAP's record #895's; the TICK at 1x1/1if and a pass's events' fixed part at 8x8/2if, raised on both sides, 50 and 35 us; the edits a class of their own at 260 and 325 us. At those tables the pace by #894's rule stays 9 ms (txL 49.58 ms at 8), txL 47.97 ms and R4L 203.49, and every 1x1/1if row holds by every source: R4 13.03 ms, ACMP 29.03, the last queued notice 127.73 within 130, tx 33.39, which `CTRL_LOOP_TX_MS`'s 34 ms states. The load is 0.517 at the pin, 0.513 with tsn-c-stack #32 and 0.696 with every command the largest legal one. But the slice rule takes 950 us there, least margin +0.0200 with txL binding, against the built 900 us's +0.0175 with the last queued notice binding, so `tier_grid.py` chooses 950 us and `rows_tiers.py --selftest` refuses the merged tables ("the built design's slice not the rule's"). The merge moves #894's cut into this image, so its costs are measured again on it ([below](#the-composition-measured-again-895)).

So at round 5's head every 1x1/1if row held by every source, the load was within 0.70 in both columns, `tier_grid.py` held the built design, and each image was within its entry; on the merge of #894's round 11, and with its costs measured again ([below](#the-composition-measured-again-895)), the slice rule leaves the built design. 8x8/2if's rows are reported, as before.

### The composition measured again (#895)

At round 6's head `bf0844f1`, superseded by the subsections below: the figures are that image's.

The merge of #894's round 11 moves #894's one-row edit's cut into this image, so the CPU budget harness ran again at 1x1/1if on the merge's image `df0bc467`: every group of arm A, of the `answering-every-port` and `valid-destinations` arms, and arm B's `aecp`, `aecp-largest-notice` and `aecp-fanout`. Every stated cost the rows read is held to those legs by the rule (but the paced record class, of which that survey read no record, and arm B's SET_STREAM_INFO, which it left out of the ordinary class: [the record classes graded](#the-record-classes-graded-895)), the most measured plus 5 % and rounded up to 5 us ([a review of #901](https://github.com/kebag-logic/milan-fpga/pull/901#issuecomment-6881281833)): `load_grade.py`'s two columns, `poll_grade.STATED_US`, `whole_grade.stated_us` (`ctrl_loop.h`'s passes given whole), `rows_grade.ROW_COSTS`, `rows_tiers.DATAPATH_US`, `LONG_NOTICE_US` and `LONG_RECORD_US`, and `edit_rows.EDIT_RECORD_US`, each against round 1's parsers and the harness's own heaviest (`poll_grade.held`, `whole_grade.held`, `record_classes.py`).

- **Two costs were under their rule figure, and each is restated in both columns**; every other is within it.
  - **The polls' base at 1x1/1if**: 20,282 CPU cycles in `acmp-cmd`, 215 us by the rule against the 205 stated (`poll_grade.STATED_US`, `load_grade.STATED_US_DONOR`; 20,456 at round 5's head). On #894's own image `9606b3a9` the same group's heaviest base is 18,843 cycles, 200 us. Its pass at round 6's `bf0844f1` runs 79 instructions more with 4 instruction refills fewer, so the 1,439 cycles are code. They fall in the polls: MAAP's 407 and SRP's delivery's 378, which carry the Talker's declarations and each source's stream_id (#905), and ACMP's, ADP's and AECP's 320, 198 and 161. The base over 205 is SRP's Talker declarations'.
  - **A pass's events' fixed part at 1x1/1if**: 3,041 cycles in the `answering-every-port` arm's `notice-burst-0`, 35 us against the 30 stated (`load_grade.py`, both columns; 2,623 at round 5's head), not traced: the cut moves the code's placement ([#909](https://github.com/kebag-logic/milan-fpga/issues/909)).
- **AMAP_LIVE_WRITE at 8x8/2if.** The `datapath-events` group on this image at 8x8/2if measures its take and sinks at 2,367 cycles, 23.67 us, within the 23.80 us that 25 us holds by the rule, so 25 stands (`eventcost.py`, the measure #894 states `DATAPATH_US` by, [#894](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6872978311); 2,426 at round 5's head). AVB_INFO_CHANGED and AS_PATH_CHANGED are 3,575 and 3,421 cycles there, within their 40 us.
- **AECP's records by class** (`record_classes.py` on these legs): a paced edit at most 23,306 cycles (245 us, within `EDIT_RECORD_US`'s 260), the largest legal command's 86,762 (915 us, within 975), and every other record 20,525 (220 us, within the 235 stated). Arm B's SET_CONFIGURATION, 33,304 cycles (350 us), is reported and not held, as #894 records ([above](#the-one-row-edit)).
- **The rows at the restated tables** (`flip_grade.py --check --point 1x1/1if`, by every source, ms): R4 13.11, R5 74.47, R6 72.53, the first queued notice 14.65, R4L 203.53, ACMP 29.29, ADP 27.56, MAAP 27.65, tx 33.64 and txL 48.32 are each within their bounds. **The last queued notice is 134.94 ms, over its 130**, at the built 900 us slice, so the check fails. The fixed part alone puts it at 132.72 ms, and with it the base at 210 us at 133.91. The pace by #894's rule stays 9 ms (txL 49.94 at 8), and the last queued notice is over 130 at every pace from 7 to 13 ms (135.04 to 134.81). `CTRL_LOOP_TX_MS`'s 34 ms still states the tx row. The load is 0.517 at the pin, 0.513 with tsn-c-stack #32 and 0.696 with every command the largest legal one, each within 0.70.
- **The slice rule takes 950 us** (`rows_tiers.slice_choice` and `ruled`, least margin +0.0129, txL binding), not the built 900. `tier_grid.py` holds 12 of its 420 designs and chooses 950 us (AECP first, SRP first, the AECP queue, cap 2), and `rows_tiers.py --selftest` refuses the tree ("the built design's slice not the rule's"). At 950 us every 1x1/1if row holds by every source: R4 13.16 ms, R5 74.52, R6 72.58, the first queued notice 14.70, the last 127.83, R4L 203.58, ACMP 29.34, ADP 27.61, MAAP 27.70, tx 33.69 and txL 48.37, at the same 9 ms pace.
- **The ROM.** #894's cut adds 208 to 224 B of `rom` to every image and no `sram` ([section 5](#5-fit)). The platform's 8x8/2if image plans 60.5 RAMB36 with 1,656 B left, the size fixture and the harness's two 8x8/2if arms 59.0 with 656, 348 and 488 B, and every other point is within 56.

So at those tables the 900 us design's last queued notice at 1x1/1if was over its bound by every source, and the slice rule left it: a stop of the ruling of 2026-11-14 on #895's composition, which [#895's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6886630886) answers by building the rule's slice ([below](#the-rules-slice-built-895)). 8x8/2if's rows were reported at its tables then: R4 42.85 ms, R4L 210.91, tx 89.98 under the 98 stated, txL 399.86, and the load 0.798 at the pin and 0.756 with tsn-c-stack #32.

### The rule's slice built (#895)

At round 7A's head `4c9757ee`, superseded by the subsections below: the figures are that image's.

[#895's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6886630886) makes the built 1x1/1if slice the slice rule's choice at the tree's restated tables within 650 to 1,100 us, a rule and not a number (item 1): `ctrl_loop.h` states it, 950 us (`CTRL_LOOP_SLICE_US`; 900 before), and the harness self-test holds the figure, `rows_tiers.py`'s tree control refusing the 900 us header and `selftest_round.py` the stated length. The last queued notice keeps its 130 ms (item 2). A 950 us slice holds one MRPDU's build, as 900 did (`CTRL_LOOP_BUILD_MOST`), and every image's linked ROM and SRAM sizes are those of the 900 us head.

- **The image measured again.** The CPU budget harness ran every group of every arm on the image with the 950 us slice, at both points: arm A, the `answering-every-port` and `valid-destinations` arms, and arm B's `aecp`, `aecp-largest-notice` and `aecp-fanout`. Every stated table the rows read was held to those legs by the rule, as [above](#the-composition-measured-again-895), with the same two record-class exceptions.
  - **At 1x1/1if** every cost equals its measurement at the 900 us slice, cycle for cycle, and none is under its rule figure.
  - **At 8x8/2if**, whose legs ran first in this composition, one is under: MAAP's timer slot, 21,120 cycles in arm A's `save` group, 225 us by the rule against 215, restated in both columns (`load_grade.py`; 19,993 at #895's merge with the tiers). AMAP_LIVE_WRITE stays within its 25 us (2,367 cycles), and every other cost is within its figure.
- **The rows** (`flip_grade.py --check --point 1x1/1if`, by every source, ms): R4 13.16, R5 74.52, R6 72.58, the first queued notice 14.70, the last 127.83 within 130, R4L 203.58, ACMP 29.34, ADP 27.61, MAAP 27.70, tx 33.69 and txL 48.37. Every row holds, and `CTRL_LOOP_TX_MS`'s 34 ms states the tx row.
- **The rule chooses the same slice again** on the rebuilt image's tables: `rows_tiers.slice_choice` and `ruled` give 950 us (least margin +0.0129, txL binding). `tier_grid.py` holds 12 of its 420 designs and chooses the built one, and `rows_tiers.py --selftest` refuses none of its planted controls.
- **The pace** by #894's rule stays 9 ms (txL 49.99 ms at 8). The load is 0.517 at the pin, 0.513 with tsn-c-stack #32 and 0.696 with every command the largest legal one.
- **The joins.** Every join interval the legs measure is within 181 to 239 ms: 1,109 in 231 group runs, 182.679 to 190.642 ms.
- **8x8/2if is reported:** R4 42.87 ms, R4L 210.93, tx 94.99 under the 98 stated, txL 399.88, and the load 0.798 at the pin and 0.756 with tsn-c-stack #32. In arm B's `aecp-largest-notice`, which no earlier pass ran at that point, two of its 138 work passes are over the per-pass share, the longest 223,684 cycles (2.237 ms): the share at 8x8/2if is the flip's under #890, as [below](#what-is-left) (the round 28 ruling, item 3).

So at round 7A's head (`4c9757ee`) every 1x1/1if row held by every source at the built slice, which was the slice rule's choice, the load was within 0.70 in both columns, and each image was within its entry; composed with #894's SET_CONFIGURATION cut that no longer holds ([below](#the-composition-with-894s-set_configuration-cut-895)). 8x8/2if's rows are reported, as before.

### The composition with #894's SET_CONFIGURATION cut (#895)

At round 7B's head `0c93071e`, superseded by the subsections below: the figures are that image's.

The merge of #902's `234bc149` brings #894's SET_CONFIGURATION cut, its slice at the rule's 950 us, which this branch takes for its own ([#894's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6888782796), item 2), and `CTRL_LOOP_SRP_UNIT_US` at the load gate's 280 us. Each cost is the side's that moved it from the merge base `9606b3a9`, the larger where both did: AECP's timer slot at 1x1/1if this branch's 75 us against #894's 70, a TICK there #894's 55, a build of one and an owed MRPDU #894's 735. The pace by #894's rule stays 9 ms there (txL 52.09 ms at 8).

- **At the composed tables no slice the rule may take holds every row.** At 950 us the last queued notice at 1x1/1if is 134.74 ms, over its 130, and it is over at every slice from 650 to 1,100 us. The slice rule's largest least margin is at 1,200 us (+0.0004), outside that range, so `rows_tiers.ruled` falls back to 800 us. Every row holds at 950 us once a pass's polls' base and its events' fixed part come to 240 us together (205 and 35), and not at 245.
- **The polls' base, attributed.** The heaviest base in `acmp-cmd` is 20,453 cycles on the merge's image (215 us by the rule) and 19,074 on #894's own `234bc149` (205). The 1,379 cycles fall in AECP's poll (+625) and its delivery (+840), whose code this branch does not change. MAAP's poll and SRP's delivery, which carry the Talker's declarations, are 6 and 290 cycles cheaper. The pass runs 82 instructions more with 17 instruction refills fewer, so it is the code's placement ([#909](https://github.com/kebag-logic/milan-fpga/issues/909)).
- **The cut** ([#895's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6886630886), item 3), one, behaviour-neutral. `srp_mbx_gate`, the Talker's per-pass check, returns at once on the gate and base its last call left (`gate_seen`, `gate_base`, `srp_mbx.h`). Only init and the entry write what it reads, so such a call would change nothing. The Talker plants hold it: `talker-gate-repeat-ignores-its-base` is caught by name at one interface and two.
- **Measured again on the cut's image**, every group of arm A, the `answering-every-port` and `valid-destinations` arms and arm B's three groups at 1x1/1if:
  - `acmp-cmd`'s base is 19,736 cycles, 717 fewer.
  - `save-held`'s base is 21,094 cycles (19,793 at round 7A's head), with 262 instructions fewer and 49 more instruction refills in its pass. It is the placement again, and 225 us by the rule.
  - So the polls' base is restated 215 to 225 us in both tables. Every other cost is within its figure, and a pass's events' fixed part measures 2,449 cycles, within its 35.
- **The rows at the final tables** (`flip_grade.py --check --point 1x1/1if`, by every source, ms, at 950 us): R4 13.30, R5 75.89, R6 73.41, the first queued notice 14.77, R4L 203.62, ACMP 29.68, ADP 27.91, MAAP 28.01, txL 48.63 and tx 34.05 are within their bounds. The last queued notice is 135.43, over its 130, and tx is over the 34 ms `CTRL_LOOP_TX_MS` states.
  - No slice from 650 to 1,100 us holds every row: at 950 us the least margin is -0.0418. At 1,200 us txL is 49.21, over its 49.
  - `tier_grid.py` holds none of its 420 designs. `rows_tiers.ruled` falls back to 800 us.
  - The pace by the rule is 9 ms (txL 52.34 at 8). The load is 0.517 at the pin and 0.514 with tsn-c-stack #32.
  - Every join interval is within 181 to 239 ms: 359 on the cut's image, 188.102 to 190.121 ms.
- **The ROM** at the cut's head is within every entry. The platform's 8x8/2if image is 131,752 B at 60.5 RAMB36 (1,368 B left). The size fixture and the harness's two 8x8/2if arms are at 59.0, with 368, 60 and 200 B left. Every other point is within 56.

So after the ruling's one cut no slice within 650 to 1,100 us held every 1x1/1if row at the 130 ms bound: the stop of [#895's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6886630886), for the maintainer, which [#895's ruling of 2026-11-15 on that stop](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6892130675) answers ([below](#the-bound-and-the-slice-at-140-ms-895)). The 8x8/2if legs were not run on the cut's image, so its rows were the composed tables' then.

### The bound and the slice at 140 ms (#895)

[#895's ruling of 2026-11-15 on round 7B's stop](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6892130675) moves the last queued notice's bound to its row in #895 alone, and lets the slice rule choose again there:

- **The bound** (item 1). `queued_bound.py` rules the built design's row rounded up to the next 5 ms, never over 140 ms. The row was 135.43 ms at 950 us, 10.43 over decision D's 125, 5.43 over #894's amended 130 and 4.57 within 140, so `AECP_QUEUED_MS` at one interface is 140 ms (`aecp_mbx.h`). #894's head keeps 130, and #908 stays open.
- **The slice** (item 4). At the 140 ms bound the slice rule takes 900 us (least margin +0.0086, txL binding; 950 us +0.0076, 1,000 us +0.0065), and `rows_tiers.ruled` agrees. The loop is built there (`CTRL_LOOP_SLICE_US`), and at 900 us the row is 136.65 ms, which rules the same 140. A 900 us slice holds one MRPDU's build, as 950 did.
- **THE TRANSMIT's figure** (item 3). By the rule `CTRL_LOOP_TX_MS` is the built design's tx row rounded up to the ms: 34.00 ms at 1x1/1if at 900 us, so it stays 34 (the 35 of 950 us is not taken), and `SRP_REDECLARE_CS` stays 2,023 cs at one interface. At 8x8/2if see below.
- **The sync.** The merge of #902's `b6f5c638` changes no image of this branch: every image `ledger.sh` links has its loadable bytes and objects identical to those at round 7B's cut head, 552 of 552 by sha256, and #894 shows its own images identical to `234bc149`'s. The bound and the slice change only the one-interface images, in `ctrl_loop.o` and the ELF. Every two-interface image is identical.
- **Measured again on the rebuilt image,** every group of arm A, the `answering-every-port` and `valid-destinations` arms and arm B's three groups at 1x1/1if, and the same at 8x8/2if.
  - At 1x1/1if every cost equals its measurement on the cut's image but for event counts. The polls' base is 21,094 cycles in `save-held`, 225 us, and a pass's events' fixed part 2,715 cycles, within its 35. No stated cost the survey measured is under its rule figure, so the bound and the slice settle after the one rebuild; that survey read no paced record and left arm B's SET_STREAM_INFO out of the ordinary class, which [the record classes graded](#the-record-classes-graded-895) answers, no statement moving.
  - At 8x8/2if, reported: four costs were under their rule figures, each restated in its tables (`b69388c7`): the polls' base, 32,705 cycles in the `answering-every-port` arm's `notice-every-4`, 345 us against 325; a notice longer than `AECP_FAN_BYTES`, 66,481 cycles in arm B's `aecp-largest-notice`, 700 against 655; a pass's events' fixed part, 3,437 cycles in `acmp-noresp`, 40 against 35; and AMAP_LIVE_WRITE's take and sinks, 2,465 cycles, 30 against 25 (2,367 at round 6's head). Every other cost is within its figure, and both legs that failed on the first two regrade rc 0 at the restated tables. Two passes of the `answering-every-port` arm (at most 2.018 ms) and two of arm B's `aecp-largest-notice` (at most 2.337 ms) are over the per-pass share, which is #890's at that point. Its joins are within 181 to 239 ms, 750 from 185.605 to 190.228 ms.
- **The rows** (`flip_grade.py --check --point 1x1/1if`, by every source, ms, with each margin): R4 13.25 (6.75), R5 75.84 (14.16), R6 73.36 (16.64), the first queued notice 14.72 (5.28), the last 136.65 (3.35 of 140), R4L 203.57 (34.43), ACMP 29.63 (0.37), ADP 27.86 (2.14), MAAP 27.96 (2.04), tx 34.00 (15.00) and txL 48.58 (0.42). Every row holds by every source.
  - `tier_grid.py` holds 6 of its 420 designs and chooses the built one. The pace by #894's rule is 9 ms (txL 49.99 at 8).
  - The load is 0.517 at the pin and 0.514 with tsn-c-stack #32, and 0.696 with every command the largest legal one.
  - Every join interval is within 181 to 239 ms: 359 at 1x1/1if, 188.102 to 190.121 ms.
- **The 140 ms limit.** A pass's own cost at 1x1/1if, a pass's events' fixed part and its polls' base, is 260 us. The last queued notice holds 140 ms up to 278 us, and at 279 us it is 141.36 ms and txL 49.02 ms, each over its bound. These 18 us are the bounds' headroom, not the flip check's: `CTRL_LOOP_TX_MS` states the tx row, 34.00 ms, rounded up with no slack, so any rise in a pass's own cost restates it by the rule (the flip check refuses the statement from a 226 us base, the tx row 34.02), with no wire change at one interface until it passes 40 ms. The placement that moves the base by a thousand cycles a group is #909's.
- **The ROM** is round 7B's cut head's to the byte in size: the platform's 8x8/2if image at 60.5 RAMB36 with 1,368 B left, the size fixture and the harness's two 8x8/2if arms at 59.0 with 368, 60 and 200 B, every other point within 56.

- **THE TRANSMIT's figure at 8x8/2if.** With 8x8/2if's costs restated, its tx row is 104.25 ms, over the 99 `CTRL_LOOP_TX_MS` stated there then, and `rows_tiers.tx_statements` holds each interface count's figure at or over its row. By the rule the figure would be 105 ms, and `SRP_REDECLARE_CS` at two interfaces, two LeaveAllTime periods, a JoinTime and (`CTRL_LOOP_TX_MS` + 9) / 10, would move from 2,029 to 2,030 cs: a withdrawn Talker's changed destination declared 10 ms later at 8x8/2if, a wire-visible change. So the figure was not restated in that round; it was the maintainer's under [the ruling](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6892130675), and is 105 ms by the next ([below](#the-transmits-figure-at-two-interfaces-895)).

So at this head every 1x1/1if row holds by every source at the built slice, the slice rule's 900 us, with the last queued notice's bound at its row's 140 ms; the load is within 0.70 in both columns, and each image is within its entry. 8x8/2if's THE TRANSMIT figure waited for the maintainer, and is 105 ms ([below](#the-transmits-figure-at-two-interfaces-895)). 8x8/2if is reported: R4 45.06 ms, R4L 211.08, tx 104.25, txL 466.85, and the load 0.798 at the pin and 0.756 with tsn-c-stack #32.

### THE TRANSMIT's figure at two interfaces (#895)

[#895's ruling of 2026-11-15 on round 8's stop](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6895331865) takes the rule's figure at 8x8/2if:

- **The figure** (item 1). `CTRL_LOOP_TX_MS` at two interfaces is the built design's tx row by every source rounded up to the ms, 105 ms for its 104.25 at the restated costs ([above](#the-bound-and-the-slice-at-140-ms-895)), so `rows_tiers.tx_statements` holds both interface counts' figures at or over their rows. #894's head keeps 99.
- **The hold-off follows it** (items 1 and 2). `SRP_REDECLARE_CS` (`srp_mbx.c`) is two LeaveAllTime periods, a JoinTime and (`CTRL_LOOP_TX_MS` + 9) / 10, the latest the Leave departs after its request: 2,030 cs at two interfaces, 2,029 at 99 ms, and 2,023 at one, unchanged. IEEE 802.1Q-2018 35.2.2.8 sets only the least, 2,000 cs, so the terms above it must follow the tx row, and a withdrawn Talker's changed destination is declared 10 ms later at two interfaces, on the safe side. Since #951 the two periods are the nominal longest a LeaveAll is drawn to (10.7.4.3), 3,000 cs, and the hold-off is 3,030, 3,027 and 3,023 cs ([below](#the-re-declare-hold-off-over-two-nominal-longest-leaveall-periods-951)).
- **Refused** (item 3): a statement under its row, and a second source for the hold-off's term.
- **The term held** ([R835-4's review of #901](https://github.com/kebag-logic/milan-fpga/pull/901#issuecomment-6900107977)). `Talker.ChangedDestinationWaitsTwoLeaveAllTimePeriodsAfterTheLatestLeave` (`srp_talker.cpp`; renamed `Talker.ChangedDestinationWaitsTwoLongestLeaveAllPeriodsAfterTheLatestLeave` by #951, which holds two nominal longest LeaveAll periods, 30,000 ms) requests the Leave on a centisecond and holds the loop a JoinTime and `CTRL_LOOP_TX_MS` after it, the latest the Leave can leave, and requires the changed destination no sooner than two LeaveAllTime periods after the Leave on the wire: 20,005 ms at two interfaces and 20,006 at one. The Talker campaign plants the hold-off without THE TRANSMIT's term (19,895 and 19,966 ms), with it rounded down (19,995 and 19,996) and without the JoinTime's either, each caught by name at 1x1/1if and at 8x8/2if.
- **The images** (item 5). By sha256 of every image `ledger.sh` links, each ELF's loadable bytes and every linked object (552 files), no one-interface image changes. At each of the six two-interface images, the platform's and the size fixture's at 1x1 and 8x8 and the CPU budget harness's two 8x8/2if arms, only `srp_mbx.o` and the ELF differ, each in the one instruction that loads the hold-off, `li a3,2029` to `li a3,2030`; every other instruction and every other section byte is equal (`objdump -d` and `objdump -s`). So every leg measured on the image before carries.
- **The sync.** The merge of #902's `41ca9f87` (#894's round 20: section 13's history in the past, comments and `rows_grade.py`'s docstring) changes no image: 552 of 552 identical to those of the image the legs measured.
- **Measured again** at two interfaces: `srp_talker.cpp` at 8x8/2if (11 tests) and at 1x1/1if (11), the composition's `SrpGate` at 8x8/2if (7) and the SRP and ACMP arm at two interfaces (76) pass.
- **The rows** are those [above](#the-bound-and-the-slice-at-140-ms-895): every 1x1/1if row holds by every source, and `rows_tiers.tx_statements` holds both interface counts' figures (`rows_tiers.py --selftest` refuses 1,033 of its 1,033 planted controls). A pass's own cost at 1x1/1if, 260 us, has 18 us to the 279 us at which the last queued notice, 141.36 ms, and txL, 49.02, pass their bounds.
- **The memory ledger.** `ctrl_plat` at 8x8 with one interface is 18,240 B since the one cut, 64 B over the 18,176 the ledger recorded, which `plat_ledger.py` refused from that cut on; the ledger records it ([section 3](#3-named-refusals)), and `plat_ledger.py` passes at every point.

### The record classes graded (#895)

[R836-4's review of #901](https://github.com/kebag-logic/milan-fpga/pull/901#issuecomment-6899966960) found the cost survey of rounds 6 to 9 short on two of AECP's record classes. Its `EDIT_RECORD_US` row looked for a class `record_classes.py` never names, so the paced class read no record and printed "not staged". And it called `record_classes.held` without the record's command, so arm B's `aecp-fanout` SET_STREAM_INFO, which the formal measurement holds only with its command, was left out of the ordinary class. Both are answered on round 8's legs, which carry to this head ([above](#the-transmits-figure-at-two-interfaces-895)):

- **#895's head's class grader over every held leg** (`record_classes.py` over arm A, the `answering-every-port` and `valid-destinations` arms and arm B, at both points, in one pass) gives RESULT PASS. The dearest record of each class, by the rule, against its statement:

  | Point | Class | Dearest record | CPU cycles | By the rule | Stated |
  |---|---|---|---:|---:|---:|
  | 1x1/1if | paced (`EDIT_RECORD_US`) | arm B's accepted SET_CONFIGURATION | 28,288 | 300 us | 300 us |
  | 1x1/1if | ordinary (`record.aecp`) | `answering-every-port`, `notice-burst-0` | 21,187 | 225 us | 235 us |
  | 1x1/1if | long (`LONG_RECORD_US`) | arm B, `aecp-largest-notice` | 86,698 | 915 us | 975 us |
  | 8x8/2if | paced | arm B's accepted SET_CONFIGURATION | 55,365 | 585 us | 595 us |
  | 8x8/2if | ordinary | `answering-every-port`, `notice-every-7` | 18,904 | 200 us | 265 us |
  | 8x8/2if | long | arm B, `aecp-largest-notice` | 126,152 | 1,325 us | 1,650 us |

  Arm B's SET_STREAM_INFO is 20,363 cycles at 1x1/1if (215 us) and at most 17,511 at 8x8/2if (185 us), each held in the ordinary class and within it. 8x8/1if is reported by class and never held (`record_classes.held`), and this branch has no leg there.
- **No statement moves.** Every class's dearest record is within its statement by the rule, the paced class at 1x1/1if at its 300 us exactly, so the rows, the load, the pace and the slice stand.
- **The survey corrected** reads the paced class under its key, gives `held` the record's command and counts `record.aecp` like every other statement. At each point it holds 63 statements: 57 measured, each within by the rule, and 6 derived and not staged (the probe's item; the polls' owed MRPDU, and in the donor column the owed MRPDU and a build of both MRPDUs; and the pass given whole's build). The rows also read `aecp_mbx.h`'s round costs, which each leg's round check holds, and `CTRL_LOOP_TICK_US`, a floor under the centisecond the survey holds.
- **Planted on the same path.** An accepted SET_CONFIGURATION raised over the paced record (40,000 cycles at 1x1/1if, 60,000 at 8x8/2if), and a SET_STREAM_INFO raised over the ordinary record (30,000 at each point), each in a copy of arm B's leg. The class grader over every leg refuses each, naming the record, and the corrected survey refuses each (UNDER 1). Round 8's survey passed all four: the two defects, each now caught.

### GET_AS_PATH through the face

At round 6's head `b15da60a`, on #894's tiers `234bc149`, superseded by the subsection below: the figures are that image's.

With #897 a GET_AS_PATH is read through its AVB interface's GSI window, kind 2: the count, then each entry, each word a bounded window read (`aecp_face.c`, `path`; `mbx_win_read`, `MBX_WIN_GSI_WAIT_CYCLES`). Before it, the size fixture's and the platform's `path` port answered false at once. The shipped datapath serves at most eight entries (`KL_gptp_engine.sv` clamps the pathTrace count to 8; `milan_datapath.sv`, `asp_*`), so a read is at most nine words. On the merge of `894-tiers` `234bc149` (#902's round 13) it enters three terms of the rows, measured over every one-interface leg (the full arm A, the whole `answering-every-port` arm and the answering-ports leg at 1x1/1if) and the 8x8 legs:

- **A GET_AS_PATH command's record** (`record.aecp`, an ordinary record, which `record_classes.py` names). The answering-ports arm's `path` port reads what the face's reads, the count and then each entry through the interface's window, each word to the contract's whole bound since the test SoC never answers, and answers eight entries ([`arm_path.py`](../../tb/verilator/ctrl_service_budget/arm_path.py)); the `aecp` group sends GET_AS_PATH on AVB_INTERFACE 0, the one each image holds, at every interface (`answers.AS_PATH`), so every pass times the record of a GET_AS_PATH the product answers. It is 16,208 CPU cycles at 1x1/1if, 175 us by the rule, within the 245 us of an ordinary record (235 before the restatements below), and 16,397 and 15,966 at 8x8/2if (175 and 170), within 265; the response carries the eight entries, a control_data_length of 80. The nine answers' two data words each (18 reads), which a read with no answer does not fetch, at the most a mailbox read took (60 cycles), would put it at about 17,290 cycles, 185 us. Refused ENTITY_MISBEHAVING in arm A once the count's read has passed its bound, it is 10,948 cycles at 1x1/1if and 11,328 at 8x8/2if. `record_classes.py` holds that answered read: it refuses a pass whose answering-ports leg at 1x1/1if answered no GET_AS_PATH SUCCESS with its eight entries (a control_data_length of 80, 16 and 8 an entry, IEEE 1722.1-2021 7.4.41.2), any GET_AS_PATH that arm answers SUCCESS at another length, and a GET_AS_PATH over `record.aecp`, each a planted control, and the harness self-test refuses a build whose answering-ports arm does not carry `arm_path.py`'s port (`record_classes.port_findings`), which restoring the earlier port that read nothing and answered no entries plants.
- **AS_PATH_CHANGED's take and sinks** (`rows_tiers.DATAPATH_US`, 35 us). The sink marks the notice and reads nothing. Arm A's `datapath-events` group measures 30.53, 29.18 and 24.24 us for AVB_INFO_CHANGED, AS_PATH_CHANGED and AMAP_LIVE_WRITE at 1x1/1if, within 35, 35 and 30. At 8x8/2if, a point reported and not held, it measures 38.64, 34.56 and 23.88 us (37.40, 33.67 and 23.19 at `234bc149`, the same work, its fetches moved by the read's code), so AVB_INFO_CHANGED and AMAP_LIVE_WRITE are 45 and 30 us by the rule there, over the 40 and 25 stated; they are not restated here, since this pass compared the stated tables at 1x1/1if only (with them the reported last queued notice would be 836.57 ms and txL 469.52).
- **Its notice in THE RETRY's rounds** (`AECP_ROUND_COLD_US` + n x `AECP_NOTICE_US` + k x `AECP_ATTEMPT_US`: 85, 255 and 34 us). The test SoC never answers a window, so in every arm each attempt reads the count to its timeout and fails, a refused attempt, and no round is over its stated cost (`round_grade.py`). The answered notice is measured in a scratch copy of the `answering-every-port` arm whose `path` reads the count and eight entries, each word to the contract's whole bound, and answers the eight once the arm's ports answer (never committed): the round that builds it is 28,098 CPU cycles in `notice-every-0`, one notice, against the 34,000 it is admitted at, and 65,576 in `notice-burst-0`, three notices, against 85,000, the eight entry reads 3,103 cycles of each; in both groups no round, notice or pass is over its bound.

**The restatements.** Over those legs every stated table holds by the rule but two class lines, each the same work with its fetches moved by the read's code, restated by the rule ([#897's ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/897#issuecomment-6890824581), item 4):

- **An ordinary AECP record at 1x1/1if, 245 us** (235), both columns (`load_grade.py`): the `answering-every-port` arm's SET_NAME is 23,051 CPU cycles in each of its sixteen groups (22,236 at `234bc149`). That arm's image is the composed firmware's with the arm's own ports unchanged: 156 of its 407 uniquely named functions sit 4 to 868 B later, 107 of them, from `srp` on, 332 B.
- **The paced class at 1x1/1if, 305 us** (300; `edit_rows.PACED`): the answering-ports arm's accepted SET_CONFIGURATION is 28,752 cycles (28,376 at `234bc149`). The composed firmware with the arm's earlier `path` port, which answered at once, gives 28,357; the reading port's code puts every function after the arm's ports 304 B later.

At those costs every 1x1/1if row holds by every source at the built design (950 us, tier 1 aecp-first, tier 2 srp-first, AECP queue, cap 2; `flip_grade.py --check --point 1x1/1if`, the table [above](#the-tiers)): R4 13.25, R4L 188.48, ACMP 29.14, ADP 27.49, MAAP 27.61, the first queued notice 14.67, R5 74.32, R6 72.41, the last queued notice 127.52 of 130, tx 33.57 and txL 48.61 of 49 ms. The load is 0.518 at the pin and 0.514 with tsn-c-stack #32, the pace stays 8 ms by its rule, and the slice rule holds 6 of 420 candidates and chooses the built design (least margin +0.0080). Every image is byte-identical to the one measured, since the restatements are the model's: no header states either cost.

### GET_AS_PATH on SRP's Talker declarations (#897)

The merge of `dev-soft-core` `70f4056f` (#902's tiers and #901, SRP's Talker declarations, #895) composes GET_AS_PATH's read with them. Each cost is the one of the side that moved it from their merge base `234bc149`, the larger where both did, as [#895's ruling of 2026-11-14 on its composition](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6876349305), item 2, composed #895 with the tiers: an ordinary AECP record at 1x1/1if #897's 245 us and the paced class #897's 305, every other #895's (`load_grade.py`, `edit_rows.py`; the costs this branch restated [above](#get_as_path-through-the-face)).

- **The rows at those tables** (`flip_grade.py --check --point 1x1/1if`, by every source, ms, at the built design: the slice rule's 900 us, tier 1 aecp-first, tier 2 srp-first, AECP queue, cap 2): R4 13.40, R4L 203.57, ACMP 29.82, ADP 28.05, MAAP 28.15, the first queued notice 14.73, R5 76.10, R6 73.61, the last queued notice 136.99 within its 140 (`AECP_QUEUED_MS`), tx 34.20 and txL 48.77 within 49. The load is 0.519 at the pin and 0.516 with tsn-c-stack #32 (`load_grade.py --check`), the pace by #894's rule stays 9 ms, and the slice rule holds 6 of its 420 designs and chooses the built one (`tier_grid.py`, least margin +0.0047). 8x8/2if's rows and load are #895's: no cost there moves.
- **THE TRANSMIT's figure.** At those tables the tx row at 1x1/1if is 34.20 ms, over the 34 `CTRL_LOOP_TX_MS` stated there at the merge, which `rows_tiers.tx_statements` refuses; by [#895's ruling of 2026-11-15 on round 8's stop](https://github.com/kebag-logic/milan-fpga/issues/895#issuecomment-6895331865), item 1, the figure is the built design's tx row by every source rounded up to the ms, so it is 35 (`ctrl_loop.h`), and the self-tests plant 34 under it. A withdrawn Talker's hold-off adds `(CTRL_LOOP_TX_MS + 9) / 10` centiseconds (`srp_mbx.c`, `SRP_REDECLARE_CS`), 4 at both 34 and 35, so it stays 2,023 cs at one interface, and every image is byte-identical to the merge's at either figure.
- **Measured again on the composed image.** The CPU budget harness ran every group of every arm at both points on the merge's image: arm A (96 groups at 1x1/1if, 94 at 8x8/2if), the `answering-every-port` arm (16), the `valid-destinations` arm (2) and arm B's `aecp`, `aecp-fanout` and `aecp-largest-notice`. Every leg exits 0 with no refusal; the only budget misses are the seven held-egress `backlog-owed` paths at each point (tsn-c-stack #26), and at 8x8/2if two of arm B's `aecp-largest-notice` passes are over THE SHARE (the longest 234,473 cycles), #894's reported 8x8 condition. Every join interval is within 181 to 239 ms: 359 at 1x1/1if, 188.156 to 190.104 ms, and 750 at 8x8/2if, 185.525 to 190.193 ms.
  - **Every stated 1x1/1if cost holds by the rule** over those legs, each figure named by its leg: the nearest are AECP's timer slot (7,005 cycles, 75 us of 75), a grandmaster event (40 of 40), AVB_INFO_CHANGED (35 of 35) and AMAP_LIVE_WRITE (30 of 30), and the only lines over an ordinary statement are two class lines each held by its class, the largest legal notice (360 us of `LONG_NOTICE_US`'s 365) and the accepted SET_CONFIGURATION (295 us of the paced class's 305). No cost is restated, so the rows above stand.
  - **The record classes** (`record_classes.py` over every leg at both points, in one pass): RESULT PASS. The dearest of each class by the rule: at 1x1/1if the long record 910 us of 975, the ordinary 220 of 245 (the `answering-every-port` arm's SET_NAME, 20,722 cycles, 23,051 on #894's tiers alone) and the paced 295 of 305 (arm B's accepted SET_CONFIGURATION, 27,889 cycles, 28,752 there); at 8x8/2if 1,335 of 1,650, 200 of 265 and 580 of 595. The stated costs stay the larger of the two lineages', 245 and 305.
  - **GET_AS_PATH's answered read**, held as an ordinary record: 16,500 CPU cycles at 1x1/1if, 175 us by the rule, and 14,521 and 14,318 at 8x8/2if (155 us), each response SUCCESS with its eight entries, a control_data_length of 80; refused ENTITY_MISBEHAVING in arm A, 11,308 cycles at 1x1/1if.
  - **8x8/2if, reported:** AMAP_LIVE_WRITE's take and sinks measure 28.82 us in arm A's `datapath-events`, 35 by the rule, over the 30 stated there; AVB_INFO_CHANGED and AS_PATH_CHANGED measure 36.44 and 37.75 us, within their 40. They are not restated: this pass holds 1x1/1if's tables, and a restated 8x8/2if cost moves that point's tx row and so `CTRL_LOOP_TX_MS` at two interfaces, which a withdrawn Talker's hold-off adds. For #894's 8x8 lane and #890.
- **The harness's images.** At 1x1/1if each arm plans 41.5 RAMB36: arm A, the size fixture, 112,744 B of `rom`, arm B 113,232, the `answering-every-port` arm 113,068 and the `valid-destinations` arm 112,872. At 8x8/2if arm A is the fixture's 126,928 B, 59.0, and the three arms on it with their test ports need 127,416, 127,252 and 127,096 B, 59.5, past the 126,976 B that 59.0 holds, so the size fixture's entry is 59.5, raised to the next half tile as named debt owed to S14 by [the owner's decision of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6892332745) ([section 3](#3-named-refusals), [section 5](#5-fit)).

So on the composed image every 1x1/1if row holds by every source at the built 900 us, the last queued notice 136.99 ms within its 140, the load is within 0.70 in both columns, the pace stays 9 ms and the slice rule's choice the built design; every image is within its entry, the size fixture's raised to 59.5.

### THE SHAPES and 8x8/1if

[#894's ruling on its round 7](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867393730), item (b), makes 8x8/1if the flip's other point and says where its slice is stated. [Its round 2 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6871343905) keys an SRP record's cost, the polls' costs and the notice count on the shape too, and derives the MRPDU row's budget from its bound. [Its round 3 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6878014227) keys THE RETRY's round costs, a round's cold start and a refused attempt's, on the shape as well.

The source comments name these three by their subject, with the item they rest on: the shape ruling (round 7's), the held-egress ruling (round 2's) and the retry-cost ruling (round 3's); the map-keying ruling, [#894's ruling of 2026-11-14](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6870437042); and the ledger ruling, [#894's ledger ruling of 2026-11-15](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6892938049), items 2 and 4, on the held-egress ledger and 8x8/1if's ADP record.

**Where the shape is stated.** The image builder already holds the static shape: the interface count it compiles the mailbox contract at (`MBX_N_IF`), and the configuration. From the configuration, `srp_entity.py` writes the talker sources and listener sinks ADP advertises (`CTRL_SRP_SOURCES`, `CTRL_SRP_SINKS`) into the shape header that `srp_arms.prepared` force-includes into every unit an image compiles, the AEM descriptors that bear AECP's change notices (`CTRL_AEM_STREAM_INPUTS`, `CTRL_AEM_STREAM_OUTPUTS`, `CTRL_AEM_AVB_INTERFACES`, `CTRL_AEM_CLOCK_DOMAINS`, the builder's own descriptor counts), and the key domain of an AUDIO_MAP edit that sizes the map edits' direct index (`AECP_ENTITY_KEY_STREAMS`, `_STREAM_CHANNELS`, `_CLUSTERS`, `_CLUSTER_CHANNELS`: `aecp_shape.key_domain` of the image's own descriptors; [#894's round 9 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6870437042), item 1). The shape header is that domain's single source in every unit an image compiles ([the round 2 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6871343905), item (c)): `aecp_entity_gen.h` states it only under `#ifndef CTRL_SRP_ENTITY_H`, for a host arm given no shape header, by the same derivation, and `shape_costs.py` holds both (its plants: the shape header not stating it, `aecp_entity_gen.h` stating it beside the shape header, and the two differing). `ctrl_loop.h` lists tier 2's slice, THE TRANSMIT's builds, an SRP record's stated cost, `CTRL_LOOP_SRP_UNIT_US`, and THE RETRY's round costs, `CTRL_LOOP_RETRY_COLD_US` and `CTRL_LOOP_RETRY_ATTEMPT_US`, for each shape (`CTRL_LOOP_SHAPE`), and a shape not listed fails the build in the words of its `#error`:

| Shape (interfaces, sources, sinks) | Point | Slice, us | Build of both, us | Build of one, us | SRP record, us | THE RETRY's cold start, us | A refused attempt, us | The last queued notice's bound, ms | THE TRANSMIT's MRPDU, ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| (1, 2, 2) | 1x1/1if | 900 | 1,010 | 735 | 280 | 85 | 34 | 140 | 34 |
| (1, 9, 9) | 8x8/1if | 1,475 | 1,795 | 1,475 | 365 | 165 | 25 | 130 | 70 |
| (2, 2, 2) | 1x1/2if | 1,300 | 1,995 | 1,215 | 365 | 185 | 34 | 62 | 105 |
| (2, 9, 9) | 8x8/2if | 1,300 | 1,995 | 1,215 | 365 | 185 | 34 | 62 | 105 |

- **Unchanged:** every 1x1 image and every 8x8/2if image is byte-identical to `8a3791e4`'s, with #902 merged in to its head `5b264bf2`'s and `7398ec0a`'s, and after round 3's keying to `184d47ca`'s, so 1x1/1if's rows carry over. Both two-interface shapes keep the costs measured at 8x8/2if.
- **No shape header:** a compile given none composes no SRP and builds no image (the host arms). It takes the shipping configuration's streams and descriptors, as the tracked contract is at one interface, and `shape_costs.py` holds both defaults to `srp_entity.py`'s output.
- **The arty configurations** advertise 5 and 5, and 1 and 2, streams. They are shapes the table doesn't list, so `srp_arms.all_shapes` holds the SRP builds at them refused in the `#error`'s words, where it built them before.
- **How the readers key:** the CPU budget harness grades a run at the shape of its own build, a pass's polls included (`poll_grade.STATED_US`, by shape). The model and the flip check read a point's costs at the shape the builder states for its configuration and interfaces ([`shape_costs.py`](../../tb/verilator/ctrl_service_budget/shape_costs.py)), which also refuses a listed shape whose polls are not stated. THE RETRY's rounds are held at the shape of the build too (`round_grade.stated_us`, each cost as `aecp_mbx.h` and `aecp.h` derive it through the table), and `rows_grade.py` and `load_grade.py` read `AECP_ROUND_COLD_US` at a point's shape the same way. `rows_grade.py` reads the builds so too, and nothing else of it changes: it reads `AECP_NOTICES_MOST` with no shape header, the shipping 1x1's 12, which is 1x1/1if's own, and its points are 1x1/1if and 8x8/2if.

**The notices a reset leaves pending** (`AECP_NOTICES_MOST`, `aecp.h`). Each pending notice is kept in its descriptor's event (`aecp_config.events`), so none is dropped at any count: the constant is what a round may take and what the bound on queued notices counts. It was 12 at every one-interface image, the 1x1's, while the 8x8's descriptors hold 40: 18 streams with two each, one AVB interface with three and one clock domain with one. At one interface it is now the image's own descriptors', from the shape header: 12 at 1x1/1if, 40 at 8x8/1if. At two it stays 40, which no two-interface shape's descriptors pass.
- `aecp_mbx.c` fails the build where a shape's descriptors hold more than it (a `_Static_assert`).
- `shape_costs.py` evaluates it at each point through the shape header and holds it to the notices the descriptors hold, counted apart from `aecp.h` by the harness's own reading (`notice_window.KINDS`); at one interface exactly. Its plants: the earlier rule's 12, an AVB interface's notices counted as two, two interfaces' most under the 8x8's, and the default not the shipping configuration's.
- The host suite holds every notice the descriptors hold kept at once and each built and sent once (`Mailbox.EveryNoticeTheDescriptorsHoldIsKeptAndSentOnce`), at the shipping configuration and at the 8x8 configuration at one interface (`aecp_arms.all_arms`). The AECP plant campaign's `notice-dropped-with-its-descriptors-next`, a built notice that takes its descriptor's other kept notices with it, fails it by its words.
- The load's descriptors with counters at 8x8/1if are the shape header's 20, where `load_grade.py` typed 18.

**8x8/1if's slice and builds, measured on its built image.**
- **The build of one.** The `srp` group's build after its Listener Ready is 140,273 CPU cycles at both the 900 us and the 1,475 us slice, the heaviest over every group. By the rule it is 1,475 us, which is the slice, within the ruling's 1,600 us.
- **The build of both.** Its slice holds one build (`CTRL_LOOP_BUILD_MOST` 1), so no pass builds both. The two builds of one transmit opportunity are 140,273 and 30,613 cycles in consecutive slices, so the build of both is stated at that sum plus 5 %, 1,795 us.
- **The window for 1,795 us.** It must stay over the slice, or the loop would build both in one slice, a behaviour change. It must stay under two builds of one, or the load's and the rows' dearer-of-two would count half the builds the design makes. `shape_costs.py` holds both.
- **1x1/1if by the same rule:** its pair is 99,546 cycles, 1,050 us, over its stated 1,010, which a single pass measured at an earlier slice. 1x1/1if does not move (the ruling), and its rows take the build of one either way.

**8x8/1if's SRP record and polls** (the round 2 ruling, items (b)(ii) and (b)(iii)): each the most measured over every group of arm A, the `answering-every-port` arm and the `answering-ports` arm's `aecp-largest-notice`, on the built image at 1,475 us on the tree that merges #902's `5b264bf2`, plus 5 %, rounded up to 5 us. They replace round 1's provisional figures, from arm A and `aecp-largest-notice` alone before #902, given in brackets where they moved.
- **An SRP record,** `CTRL_LOOP_SRP_UNIT_US`: on #665's final head with its cuts it is 375 us at 8x8/1if, the load gate's `record.srp` there restated to that point's own heaviest record, 35,547 CPU cycles in `srp-talker-held`, the unit following its record on the image that carries it ([#665's ruling of 2026-11-18, re-ruled](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6972255348), item 2b). Since the merge of #902's `234bc149` until then it was the load gate's `record.srp` at 8x8/1if, 8x8/2if's 365 us, whose records 8x8/1if takes (`load_grade.NEAREST`), as #894's drain ruling ([issuecomment-6886633874](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6886633874)) holds it at the other points, and `load_grade.py` refuses any other figure; the measured record stays the retained retry's cost. Before it: the heaviest `srp_mbx:receive`, 32,421 cycles (`backlog-adp@verify-aged2-6`), so 345 us, where one interface stated 250. At 345 us the longest slice of SRP's records is 146,052 cycles (`backlog-adp@blank-aged2-1`) against 147,500; under 250 the last record a slice started overran it, up to 156,198 (1,562 us). At 1x1/1if the heaviest record measured 26,086 cycles in `save-starved`, over its 250 us, with its longest slice of SRP's records 76,072 cycles against 90,000; its image is held byte-identical (item (b)(ii)), so its unit is left for a decision.
- **A registration,** `CTRL_LOOP_SRP_REG_US`, in its own chain after the table, which `shape_costs.py` does not read (#977, [its ruling of 2026-11-23](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7091882145), item 4): what THE DRAIN charges a record for each Talker value it can register past the unit, a Talker value's share of its record's apply past the unit, the dearest over the registering groups (`register_window.py`) plus 5 %, rounded up to 5 us: 125 us at 8x8/1if (a record replacing every input's Talker, 143,047 CPU cycles, 105,547 past the unit over nine values) and 110 us at 1x1/1if (a record of the burst registering both inputs' Talkers, 48,672 cycles, 20,172 past the unit over two, measured over every harness arm at #977's round-2 head `f7d07720`; 100 us on the 46,654 cycles measured before); 0 at the two-interface shapes, which charge the unit. Beside it, `CTRL_LOOP_SETTLE_ALONE` (both one-interface shapes) and `CTRL_LOOP_DECLARE_ALONE` (8x8/1if) put ACMP's completion of a record's sinks and a build's re-declarations in slices of their own. `poll_grade.py` holds each SRP record's apply to the charge its own frame's Talker values make, counted from the frame's bytes as the firmware counts them.
- **The polls** (`poll_grade.STATED_US` at (1, 9, 9)), against one interface's statement: the base 21,995 cycles, 235 us (205; round 1 240); the walk 4,701, 50 us (35; round 1 55), 4,905 and 55 us on the image that merges #902's `234bc149`; the rebuild 55,813, 590 us (290); the withdrawal 10,317, 110 us (90); the reclaim 2,604, 30 us (25); ACMP's item 6,813, 75 us (50) and a declined offer 2,542, 30 us (20); a notice 13,297, 140 us (210), the heaviest in the `answering-every-port` arm, 13,572 and 145 us on that image; a long one 30,097, 320 us (365; round 1 315); a retained record's retry at the SRP record's 345 us, which an SRP record's own apply, up to 32,043 cycles, is held to.
- **8x8/1if's own ADP record** ([#894's ledger ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6892938049), item 4): its nearest point supplies a cost only while 8x8/1if's measurement is within it. On the image that merges #902's `234bc149` an ADP record measured 12,210 cycles (arm A's `backlog-adp-refill`), 130 us by the rule, over the 125 us 8x8/2if's tsn-c-stack#32 column states, so 8x8/1if states its own 130 us (`load_grade.OWN`, held by `--check` against its measurement, with planted controls); its pin column's 240 us still supplies it there, and 8x8/2if's table is untouched. The load is then 0.711 at the pin and 0.673 with tsn-c-stack#32.
- **The load** at 8x8/1if takes those polls and its own ADP record, and its other records and events stay 8x8/2if's: 0.711 at the pin and 0.673 with tsn-c-stack#32 before #901's composition (0.718 and 0.677 on it, below; `load_grade.py --check`), within 0.75, with THE RETRY's cold start at its shape's 165 us. The round-3 load record, before the own ADP record: 0.711 and 0.671 (0.709 and 0.670 at round 2's 85 us; 0.710 and 0.670 at round 1's polls).
- **Round 5's measurement,** on its image (`a15345f7`'s, historical), held each of them at the statements above, the walk and the notice item as restated there: the heaviest SRP record was 32,047 cycles, 340 us by the rule, within 365. Round 3's, on its own image, held each of them with none restated, its heaviest SRP record 32,421 cycles again. On the image with the Listener copies (`46cf2a7d`'s, below) the heaviest SRP record is 32,936 cycles, 350 us by the rule, within 365.

**The gate at 8x8/1if** is the contract-rate run on the built image: every group of arm A, the `answering-every-port` arm (the queued notices) and the `answering-ports` arm's `aecp`, `aecp-fanout` and `aecp-largest-notice` (the largest legal command, the paced R4L row as measured). Before #901's composition (below, where the composed image's measurement is): round 5's measurement, on the image the tree that merges #902's `234bc149` builds (`a15345f7`), which `d539f162` carried byte-identical (every image's ELF and loadable bytes, by sha256), THE RETRY at 165 and 25 us, 114 groups and 1,717 instances, every leg exiting 0 with no STATED line and no refusal. Round 3's, on its image (`d8629751`, on the tree that merges #902's `7398ec0a`, 112 groups and 1,680 instances), is history, its figure in brackets where it differs:

| Row (the ruling's bound, ms) | Worst measured, ms | Instance |
|---|---:|---|
| AECP (20) | 4.860 (4.693) | `notice-every-6`, `held.aecp` |
| ACMP (30) | 7.231 (6.813) | `notice-burst-7`, `held.acmp` |
| ADP (30) | 6.014 (5.897), and an ENTITY_AVAILABLE 4.629 (4.413) | `notice-burst-7`; `backlog-adp@program-aged2-7` |
| MAAP (30) | 6.255 (6.020) | `notice-every-4`, `held.maap` |
| SRP (90) | 10.474 (10.284) | `notice-every-7`, `held.srp` |
| MRPDU (49) | 4.114 (3.578) | `save-starved`, a periodic timer's |
| AECP's notices (20) | 2.168 (0.624) | `aecp-fanout`, a SET_SAMPLING_RATE's |
| The first queued notice (20) | 2.812 (2.259) | `notice-burst-2`, of 40 queued |
| The last queued notice (130) | 26.636 (26.195) | `notice-burst-4`, of 40 queued |
| The largest legal command, the paced R4L row (238) | 2.547 (2.442) | `aecp-largest-notice`, a refused edit (`refused.conflict_last`) |

- **Every row the CPU decides is within its bound,** and the long-window load is 0.711 at the pin and 0.673 with tsn-c-stack#32, within 0.75. The second-hart trigger is a row the CPU decides over its bound or the load over 0.75 (the round 2 ruling, item (a)), so it is not met.
- **Join intervals:** 352 in 113 groups, 187.397 ms (`notice-burst-0`) to 190.147 ms (`acmp-cmd`) (round 3: 346 in 111 groups, 186.687 to 190.705), within the harness's commit-side gate, 181.0 to 239.0 ms ([the egress ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867990126), item 1). At round 3, of the MRP timers' 2,311 run-outs, 1,332 were released and 979 empty; none was late, absent or unresolved.
- **Slices:** the longest of SRP's records 142,809 cycles (`backlog-adp@blank-aged2-5`), of THE TRANSMIT's build 138,906 (the `srp` group's build of one) and of THE RETRY's round 92,744 (`notice-burst-3`), each within the stated 147,500 (round 3: 146,052, 137,924 and 89,462).
- **THE RETRY's rounds:** 2,453,084 (round 3: 2,455,411), every one within its shape's 165 + 255 n + 25 k us, so no leg prints a STATED line and every leg exits 0, the `answering-every-port` arm's included (it exited 1 on 1,654 rounds at round 2's costs). At round 3 the closest was 89.9 % of its statement, a round of no notice beside two refused attempts.
- **The platform image** is 56.0 RAMB36, within its cap, before and after rounds 2 and 3, and at the head (`plat_ledger.py`, 56 of 56).
- **The MRPDU row's harness budget** is THE TRANSMIT's bound, `CTRL_LOOP_TX_BOUND_MS` as `ctrl_loop.h` derives it with `T_egress`, 49 ms then and 52 ms since #1121 (`mrpdu_grade.BUDGET_MS`, read once with the run-out resolution's `LATE_MS`; item (b)(i)), where it was T_svc's 20 ms. The self-test holds a row at the bound within it and one 1 ms over it a miss, and its plants hold the row one over the bound and at the earlier 20 ms. The `transmit-aged` control, an MRPDU owed held 300 passes, puts every group's timer-driven MRPDU over it at 8x8/1if (66.505 to 67.015 ms, 8 of 8 groups), on round 2's image and again on round 3's, and on the head's (66.976 to 67.606 ms, 8 of 8 groups).
- **The rows the egress decides stay recorded misses** (item (a)), in the form 1x1/1if has them: `backlog-owed`'s seven rows, set by the scenario's 60 ms egress hold ([What is left](#what-is-left)), the ledger's names and figures below. They miss the same way at 1x1/1if (61.82 to 63.64 ms at `8a3791e4`) and at 8x8/2if. "No budget miss" at 8x8/1if is none beyond them; a new or larger miss fails the leg: [`egress_ledger.py`](../../tb/verilator/ctrl_service_budget/egress_ledger.py) holds each row to its ledger figure below, a measured instance over it by as little as one bus cycle failing whatever its name, and fails every other miss. No other row missed its budget.
- **The ledger, restated by rule** ([#894's ledger ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6892938049), items 2 and 3). Each figure is the scenario's 60 ms hold plus the service behind it at the merged image's measurement plus 5 %, rounded up to 0.01 ms; `egress_ledger.py` reads the hold from `scenario.py` and derives each figure (`figure`, `LEDGER`), and its self-test holds the table below to it and the derivation to the rule. The ledger first held round 1's figures (`93afe385`: 63.24, 63.47, 63.69, 63.91, 64.20, 62.18, 61.83 ms). Round 3's measurement at `716a8ae7` was under them; on the image that merges #902's `234bc149` four rows were over (`owed_behind1`, `owed_behind2`, `service.acmp.last`, `service.aecp.last`, by 0.004 to 0.049 ms) and every row 0.154 to 0.222 ms over round 3's.
- **The growth is #902's merged code's.** `backlog-owed` run alone on the bare merge of `234bc149` (`647d5c4a`), before this lane's commits after it, gives all seven rows identical to the head's to the microsecond; what grew is the service behind the hold, the owed ACMP frames and the records behind them, as #902 restated ACMP's owed frame on the same move of the code after the map edit. The rows stay recorded misses: a new or larger miss still fails the leg, and a later restatement needs a ruling, only for growth reproduced at a ruled upstream head (item 3).
- **Restated by ruling on the composition with #901** ([#894's ruling of 2026-11-16](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6914952893), item 1). On the image that merges dev-soft-core `70f4056f` six rows grew, by 0.31 to 0.44 ms over the merged image's, the service behind the hold with ACMP's owed frame at 80 us against 75: growth reproduced at a ruled upstream head, #901 merged. Each figure derives from the larger of the two measurements (`MEASURED`), so the six take the rule's figures at the composed measurement, 63.86, 64.10, 64.36, 64.61, 64.86 and 62.62 ms, and `service.aecp.last`, which shrank to 61.753, keeps its 61.94. The rows remain owed to the stack issue.
- **Restated by ruling on the Listener copies** ([#894's ruling of 2026-11-17](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6934688411)). On the image whose SRP adapter copies a Listener's change where lwSRP reports it ([#930](https://github.com/kebag-logic/milan-fpga/issues/930), `46cf2a7d`), `service.aecp.last` measured 62.04905 ms, over its 61.94 by 0.10905 ms, and the other six rows 0.22 to 0.37 ms under theirs. It grew by phase, not cost: the cheaper SRP records open the composed window 290 us earlier, so the hold releases 237.5 us past a millisecond instead of 527.5, no AECP frame is queued at the release, and the first pass after it sends ACMP's owed frame before AECP's. Its figure moves to the rule's 62.16 ms at that measurement; the other six keep theirs, which their composed measurements derive. `egress_ledger.py` states the three measurements (`MERGED`, `COMPOSED`, `LISTENED`) and derives each figure from the largest.
- **Restated by ruling on the lwSRP pin's merge with the flip train** ([#992's ruling of 2026-11-24](https://github.com/kebag-logic/milan-fpga/pull/992#issuecomment-7146658362), item 1, by #894's ledger rule, item 3: growth reproduced at a ruled upstream head). Two measurements join the three, `backlog-owed` at 8x8/1if, arm A, each image the point's ledger image, and each head's share is stated apart:
  - **The flip train's** (#988, dev-soft-core `2509db68`; `TRAIN`). Every row grew by 0.75 to 1.50 ms over the earlier lwSRP pin point `402834ac`'s, which were within their figures, so 5 of 7 rows were over them (by 0.037 to 0.911 ms) on the train's own image, before this merge. That growth is recorded debt, not accepted as final: its per-row, per-PR cost or phase attribution is [#1005](https://github.com/kebag-logic/milan-fpga/issues/1005). Its measurement sets `service.aecp.last`'s figure, 63.23 ms at 63.07053.
  - **The lwSRP `d1bb4f4e` pin's merge's** (#992, `507bce7f`; `PINNED`), whose image differs from the train's only in lwSRP's `mrp_mad.o` (`.text` +60 B): +0.08568 to +0.09425 ms on six rows against the train's (`owed_behind1` and `owed_behind2` +0.08647, `service.acmp.last` +0.09425, the other three +0.08568), and -0.22290 ms on `service.aecp.last`. Its measurement sets the six rows' figures, 64.31, 64.51, 64.71, 64.91, 65.11 and 63.29 ms.
  - Each figure was then the rule's at the largest of the five measurements (`MEASURED`), as `egress_ledger.py` derives it. The rows remain owed to the stack issue, and a new or larger miss still fails the leg.
- **Restated by ruling on the lab composition** (the owner-delegated ruling of 2026-11-29 for the lab image that composes #1032 with #891 and #981, ruling (A), recorded on [#1032](https://github.com/kebag-logic/milan-fpga/issues/1032)). At `da25ef15` (`LAB`), measured over all 123 groups, the only rows past their figures are `backlog-owed`'s, each within 0.3 ms of its `287bf06f` measurement, with no owner bound missed and both load ceilings held (0.70 at 1x1/1if, 0.79 at 8x8/1if). The growth is #891's code layout: its `aecp_rx` is 24 B smaller, and the code after it moves. It is recorded on [#1005](https://github.com/kebag-logic/milan-fpga/issues/1005). Each figure is the rule's at the largest of the six measurements, every row the lab image's.

| Row the egress decides (at 8x8/1if) | Measured at 716a8ae7, ms | Measured on #902's 234bc149 merged, ms | Measured on dev-soft-core 70f4056f composed, ms | Measured with the Listener copies (#930) 46cf2a7d, ms | Measured on the flip train (#988) 2509db68, ms | Measured on the lwSRP d1bb4f4e pin merged (#992) 507bce7f, ms | Measured on the lab composition (#1032, #891, #981) da25ef15, ms | Ledger, ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `backlog.owed.if0` | 63.083 | 63.23710 | 63.67337 | 63.51129 | 64.01426 | 64.09994 | 64.27676 | 64.50 |
| `backlog.owed_behind0.if0` | 63.305 | 63.45889 | 63.90106 | 63.74479 | 64.20677 | 64.29245 | 64.52379 | 64.75 |
| `backlog.owed_behind1.if0` | 63.526 | 63.73898 | 64.14858 | 64.02681 | 64.39672 | 64.48319 | 64.75580 | 65.00 |
| `backlog.owed_behind2.if0` | 63.747 | 63.95746 | 64.38819 | 64.24822 | 64.58746 | 64.67393 | 64.98152 | 65.24 |
| `backlog.owed_behind3.if0` | 63.969 | 64.19076 | 64.62511 | 64.48987 | 64.77829 | 64.86397 | 65.20645 | 65.47 |
| `backlog-owed.service.acmp.last.if0` | 62.025 | 62.18386 | 62.49045 | 62.40080 | 63.03567 | 63.12992 | 63.16902 | 63.33 |
| `backlog-owed.service.aecp.last.if0` | 61.680 | 61.84625 | 61.75319 | 62.04905 | 63.07053 | 62.84763 | 63.20388 | 63.37 |

**THE RETRY's round costs at 8x8/1if** ([the round 3 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6878014227), item 1). Round 2's measurement held 1,654 of THE RETRY's rounds in the `answering-every-port` arm over their stated cost (`round_grade.py`), every one a round of no notice beside 1, 2 or 4 refused attempts: up to 12,547, 19,326 and 23,343 cycles against 11,900, 15,300 and 22,100. A round's cold start, `AECP_ROUND_COLD_US` (`aecp_mbx.h`), was keyed on `MBX_N_IF`, so 8x8/1if took the 1x1's 85 us; a refused attempt's, `AECP_ATTEMPT_US` (`aecp.h`), was one 34 us at every shape. A stated cost under its measurement is the defect ([the round 2 ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6871343905), item (b)(ii)). Both are now stated for each shape in THE SHAPES (`CTRL_LOOP_RETRY_COLD_US`, `CTRL_LOOP_RETRY_ATTEMPT_US`, the table above), and the two AECP names are those names, never the interface count's.
- **The measurement.** Round 2's rounds at 8x8/1if, the dearest at each count of refused attempts with notices charged at `AECP_NOTICE_US`: 2,206 cycles with none, 12,547 with one, 19,326 with two and 23,343 with four, every port. The rule is #665's definition of the attempt, what a round of `AECP_ROUND_PORTS` refusals costs past its cold start, a refusal, and of the cold start, what any round implies at it: the line that holds every round and a round of every port refused at its cost, and of those the one with the least cold start. It runs through the rounds of two and of four refused attempts, 15,309 cycles once and 2,008.5 a refused attempt (153.09 and 20.09 us); plus 5 %, rounded up to 5 us, 165 and 25 us. The other arms' rounds were within the earlier 85 + 34 k us, which lies under that line for every k up to the four ports. The 125 us round 2 reported was the cold start implied at the 34 us attempt; measuring the attempt too gives this line.
- **The image.** In both 8x8/1if images exactly two instructions move: the core's charge of a refused attempt (`aecp.c`, `scan`) and the adapter's cold start (`aecp_mbx.c`, `retry`). The charge is an immediate of the core and a shape's interface count is the mailbox contract's, so the core reads the shape's table from `ctrl_loop.h`, a header of constants and declarations whose functions it calls none of; an attempt cost set at run time, as a notice's is, would move every image. Every 1x1 and 8x8/2if image is byte-identical to `184d47ca`'s.
- **The checks.** `shape_costs.py` holds each AECP name to the table's at every point (`retry_findings`); its plants put the cold start back on the interface count, a refused attempt back at one figure for every shape, and a shape's block back on the interface count, and each fails with the point named. The harness self-test holds a round at 8x8/1if to its shape's costs apart from the interface count's, and its two mutants grade the costs, and the round, at the interface count.
- **Measured again** on round 3's image (the gate above, in brackets): every round within its statement, and the same dearest rounds give the same line, 165 and 25 us. The queued notices moved with a round's dearer cold start, the last 23.730 to 26.195 ms of its 130. On round 5's image (`a15345f7`'s, historical) every one of its 2,453,084 rounds was within its statement and the last queued notice was 26.636 ms; on the image with the Listener copies (`46cf2a7d`'s) every one of its 2,403,014 rounds is within its statement and the last queued notice is 25.625 ms.

**The AECP records by class at 8x8/1if** (`record_classes.py`, which holds 8x8/1if's legs at 8x8/1if's own statements since the merge of #902's `234bc149`, where it reported them at 1x1/1if's): the paced class is the dearer of a one-row edit's record, a REMOVE of one output row in the answering-ports arm, and an accepted SET_CONFIGURATION's there (`edit_rows.PACED`, whose point is read by the shape): on the composed image 31,449 and 65,169 cycles, 335 and 685 us by the rule (30,277 and 60,027, 320 and 635 us, before #901's composition); the largest legal command's record is 162,969 cycles, 1,715 us (143,648, 1,510 us, before it; `rows_tiers.LONG_RECORD_US`); on the image whose AECP bridge answers a declaring STREAM_OUTPUT's Talker address and Listener flags it is 163,520 cycles, 1,720 us (152,504, 1,605 us, at its base `0839453f`; #943); every other record is within 8x8/2if's `record.aecp`, 265 us, whose records 8x8/1if takes. A pass is held complete, arm A's every group and arm B's accepted SET_CONFIGURATION and SET_STREAM_INFO, at each of 1x1/1if and 8x8/1if it runs any leg at, as #902 held 1x1/1if, so a pass of 8x8/1if's legs alone runs and one that carries a 1x1/1if leg is held complete there too.

**A declaring STREAM_OUTPUT's records** (#943; [`declaring_outputs.py`](../../tb/verilator/ctrl_service_budget/declaring_outputs.py)): the CPU budget harness's `declaring-outputs` arm, whose face reports every STREAM_OUTPUT declaring, so the AECP bridge completes each whole observation of one, counts the completions each AECP record runs; `record_classes.py` holds every record that ran one at its class's statement, and refuses a pass with no such leg at 1x1/1if or 8x8/1if. At 1x1/1if the dearest is an accepted SET_STREAM_INFO's, 23,330 cycles, 245 us by the rule, within `record.aecp`'s 245 (arm B's, which runs no completion, 21,409); at 8x8/1if 20,707 cycles, 220 of 265. Its records that run none, each counted 0, are arm B's commands on another image's placement, reported and not held: the paced one-row REMOVE 30,226 cycles, 320 us, at 1x1/1if (arm B's 29,422, 310 us) and the largest legal command's 167,522 cycles, 1,760 us, at 8x8/1if (arm B's 163,520, 1,720 us), which no completion runs in.

**The composition with #895's Talker declarations at 8x8/1if** (#901, merged into dev-soft-core as `70f4056f`). 1x1/1if takes #901's figures: its slice 900 us, `AECP_QUEUED_MS` 140 ms, its polls' base 225 us and its records' and events' restatements. 8x8/1if keeps its own, each stated for its shape (the table above), never one shape's figure applied to the other:
- **The last queued notice's bound** at 8x8/1if is its own 130 ms (`CTRL_LOOP_QUEUED_MS`, which `AECP_QUEUED_MS` is), which the CPU budget harness holds its measured queues to; keyed on the interface count it would have taken 1x1/1if's 140.
- **THE TRANSMIT's figure** there, `CTRL_LOOP_TX_MS`, is its own tx row by every source rounded up: 80 ms, the cap, for the 79.49 ms of its row opened on a record's pass alone with its SETTLE and its polls' base and walk restated (79.48 at the ruling's 415 us SETTLE; [#977's ruling of 2026-11-27 on the alone records](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7216582862), item 5, approved by [the owner's decision of 2026-11-27](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7217388999); the hold-off stays 8 cs), 77 ms for the 76.86 ms with #977's walk at 120 us again (78 ms for the 77.37 ms of its round 2's 190 us walk, `poll_grade.py`), 77 ms for the 76.81 ms of #665's final head with its cuts ([#665's ruling of 2026-11-18, re-ruled](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6972255348), item 2a; at most 80 ms, so a withdrawn Talker's hold-off stays 8 cs past its JoinTime), and before them 75 ms for 74.26 at the head's costs, its polls as restated with `srp-talker-held` (the Listener copies, below). It was 70 ms for 69.84 at the costs restated on the composed image (68 ms for 67.84 at the merge's statements, the same hold-off), where the interface count gave it 1x1/1if's 34.
  - #901 makes it a term of a withdrawn Talker's hold-off (`SRP_REDECLARE_CS`, the latest the Leave departs after its request), so the hold-off follows 8x8/1if's own row: 2,027 cs there (2,026 at 70 ms), 2,023 at 1x1/1if and 2,030 at two interfaces. Each keeps 802.1Q-2018 35.2.2.8's two LeaveAllTime periods, 2,000 cs, after the Leave's latest departure: at 8x8/1if 20,005.74 ms remain after a JoinTime and 74.26 ms. Since #951 they are two nominal longest LeaveAll periods, 3,000 cs, so 3,027 cs there, 3,023 at 1x1/1if and 3,030 at two interfaces ([below](#the-re-declare-hold-off-over-two-nominal-longest-leaveall-periods-951)).
  - `flip_grade.py --check` holds the figure at 8x8/1if to that row (`tx_held`, `rows_tiers.tx_statements` at 8x8/1if's own polls, notices and builds), apart from that point's reported rows, and its self-test refuses the figure planted at 60, 69 and 76 ms by name. A 70 ms figure is refused against the head's tx row, 76.86 ms.
  - `ctrl_loop.c` holds 1x1/1if alone to THE TRANSMIT's bound, keyed on its shape: 8x8/1if's rows by every source are reported, as 8x8/2if's are.
- **The pace,** one figure at every shape on both sides, is #901's 9 ms, and 8x8/1if's records and events stay 8x8/2if's (`load_grade.NEAREST`), at #901's restatements there.
- **Measured on the composed image** (`d1c9023b`; every image at its head byte-identical to it, until #930's Listener copies below, since the restatements below are the graders' and the hold-off's term rounds the same): every group of arm A, the `answering-every-port` arm, the `answering-ports` arm's `aecp`, `aecp-fanout` and `aecp-largest-notice`, and the `valid-destinations` arm, 116 groups and 1,736 instances, every leg exiting 0 at the restated statements; the transmit-aged control caught in 8 of 8 groups (71.517 to 71.971 ms). The worst rows: AECP 4.719, ACMP 7.611, ADP 6.973 (an ENTITY_AVAILABLE 5.099), MAAP 6.143, SRP 9.929, MRPDU 2.296, AECP's notices 3.132, the first queued notice 2.649 and the last 25.646 (of 130), the largest legal command 3.599 ms; SRP's Talker declaration rows, a JoinTime's wait each, at most 189.688 ms against their 220. Joins 383 in 115 groups, 186.613 to 190.363 ms; slices SRP 119,542, build 91,604 and round 92,686 cycles, of 147,500; THE RETRY's 2,303,370 rounds none over its statement; two passes of `aecp-largest-notice` over THE SHARE (223,194 cycles), reported.
- **Restated by the rule** on it: the polls' base 250 us (23,756 cycles, `save-held` and `save-starved`), ACMP's owed frame 80 (7,450, `backlog-owed`), 8x8/1if's own MAAP record 175 (16,323, a range lost to a peer's ANNOUNCE in the `valid-destinations` arm, over 8x8/2if's 155), and the record classes above. The load is 0.718 at the pin and 0.677 with tsn-c-stack#32, within 0.75, and THE TRANSMIT's figure followed its row on that image, 69.84 ms, to 70 ms, the hold-off's term the same (historical; 75 ms for 74.26 at the head's costs, above).
- **The rows the egress decides** were over their ledger figures at six of seven, by 0.190 to 0.273 ms (`backlog.owed.if0` 63.673 against 63.40 ms; `service.aecp.last` within, 61.753 against 61.94). The measured image (`d1c9023b`'s, historical) differed from the bare composition's only in the hold-off's one instruction (`li a3,2023` to `li a3,2026`), so the growth is the composed code's, and [#894's ruling of 2026-11-16](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6914952893), item 1, moved the six to the rule's figures at this measurement, 63.86, 64.10, 64.36, 64.61, 64.86 and 62.62 ms (the ledger table above); they stay recorded misses.
- **The builds stay 1,475, 1,795 and 1,475 us.** Since #901 a Talker declares only while its destination is valid, which the fixture's sources are only in the `valid-destinations` arm: arm A's `srp` group builds its Listener Ready with no Talker declaration (42,796 cycles, against 138,906 before the composition), and that arm declares Talkers with no Listener (91,604). No group now composes both, the build those statements were measured on, and a statement over its measurement is not the defect, so none is restated down; a group that does is owed.
- **#918's three stated-cost lines** (its 8x8-1if harness point, builds during link-up over one interface's 1,010 and 735 us) do not arise here: 8x8/1if's builds are its shape's, and no leg prints a STATED line on a pass given whole (the heaviest build of one 91,604 cycles, of 147,500).
- **Its rows by every source on that image** (historical; reported, owed to #872): R4 20.96, R5 129.34, R6 126.84, the first queued notice 18.75, the last 347.75, R4L 208.27, ACMP 49.64, ADP 49.44, MAAP 52.53, tx 69.84 and txL 148.97 ms; R4 was over its 20 ms. With every AECP command the largest legal one the load was 1.017.

**The Listener copies at both points** ([#930](https://github.com/kebag-logic/milan-fpga/issues/930); [#894's ruling of 2026-11-16](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6918853411)). `srp-talker-held` (the `valid-destinations` arm) declares every Talker beside a Listener Ready for each source's stream. Each such record walked the whole registrar, so SRP's record measured 42,663 CPU cycles at 8x8/1if and 27,170 at 1x1/1if, which put the load at 0.783 and 1x1/1if's last queued notice by every source at 157.09 ms. The SRP adapter now copies a Listener's change where lwSRP reports it ([section 11](#the-three-changes), the walk cut).
- **The record** is now 32,936 cycles at 8x8/1if and 23,503 at 1x1/1if, so `record.srp` and the SRP unit are 365 us (8x8/2if's, `load_grade.NEAREST`) and 280 us. The retained retry is 345 and 280 us, for an apply of 32,618 and 23,144 cycles. Each is the cut's own measurement by the rule, held at its point's figure from before the group. 8x8/1if's reclaim is 40 us, for 3,446 cycles.
- **Measured on `46cf2a7d`'s image**, which the head carries byte-identical at 1x1/1if and 8x8/2if (at 8x8/1if, below): every group of arm A, the `answering-every-port`, `answering-ports` and `valid-destinations` arms at both points, and the transmit-aged control at 8x8/1if, caught in 8 of 8 groups. That is 29 legs, every one exiting 0 with no STATED line: 117 groups and 1,762 instances at 8x8/1if, and 118 and 1,290 at 1x1/1if.
- **The head's 8x8/1if image** (`32a9242f`'s, THE TRANSMIT's figure restated to 75 ms, above) differs from `46cf2a7d`'s in one instruction, the hold-off's immediate (`li a3,2026` to `li a3,2027`, `SRP_REDECLARE_CS`), every section's other bytes the same. The legs it reaches were measured again on it: `srp-talker-held`, `srp-talker` and `srp-talker-loss` (the `valid-destinations` arm) and the transmit-aged control, each exiting 0 with no STATED line, every group's simulation log byte-identical to its measurement on `46cf2a7d`'s image and every graded row the same, and the control caught in 8 of 8 groups again (71.564 to 72.119 ms). Each group ends before a hold-off it arms runs out, 20.27 s after the withdrawal, so no measured row moves.
- **Every row the CPU decides is within its bound.** At 8x8/1if: AECP 5.144, ACMP 7.555, ADP 7.000, MAAP 6.275, SRP 10.869, MRPDU 3.109 ms; the queued notices' last 25.625 of 130 ms. At 1x1/1if: SRP 11.401 ms and the queued notices' last 27.279 of 140 ms. The joins are 186.895 to 191.012 ms, and the slices are within their statements.
- **The load** at 8x8/1if is 0.735 at the pin. 1x1/1if's last queued notice by every source is 136.65 ms (`flip_grade.py`), and its load 0.517.
- **The rows the egress decides:** `service.aecp.last` grew by phase past its figure, and its figure moves by ruling (above). 1x1/1if's seven are each about 0.19 ms under the figures its own earlier measurement derives.
- **Its rows by every source** (reported, owed to #872): R4 21.39, R5 136.64, the last queued notice 387.95, tx 74.26 and txL 159.82 ms, at the polls restated with `srp-talker-held`; THE TRANSMIT's figure follows the tx row to 75 ms (above).

**Reported, not held, owed to [#872](https://github.com/kebag-logic/milan-fpga/issues/872):**
- **The rows by every source,** as the head derives them in the tree (`rows_tiers.py`'s model at 8x8/1if: `rows_tiers.point_inputs` takes 8x8/1if's own polls, round costs and paced class, the 40 notices a reset leaves and the largest legal command measured there, its record 1,715 us and its notice 320 us, with the records' and events' costs 8x8/2if's at the pin, `load_grade.NEAREST`): R4 21.39, R5 136.64, R6 132.93, the first queued notice 18.98, the last 387.95, R4L 208.55, ACMP 52.76, ADP 52.64, MAAP 53.91, tx 74.26 and txL 159.82 ms. The first queued notice and R4L are within their bounds and the others over, R4 among them, owed to #872; THE TRANSMIT's figure is held to the tx row (above).
- **At `af2c4d7a`'s image and statements** (historical), with the largest legal command's record then 143,648 cycles, 1,510 us: R4 19.82, R5 126.36, R6 118.28, the first queued notice 17.83, the last 325.90, R4L 192.81, ACMP 48.37, ADP 48.33, MAAP 49.03, tx 67.24 and txL 134.96 ms; R4, the first queued notice and R4L were within their bounds then.
- **Round-3 reported rows, owed to #872,** with the largest legal command's record then 154,850 cycles, 1,630 us: R4 18.64, R5 113.95, R6 108.80, the first queued notice 17.07, the last 274.91, R4L 192.91, ACMP 45.56, ADP 44.85, MAAP 46.26, tx 58.61 and txL 147.06 ms (round 2's, at the 85 us cold start: R4 18.56 and the last 266.70 ms). At round 1's 12 notices the last was 235.77 ms.
- **The load with every AECP command the largest legal one:** 1.034 at the head's statements (0.969 at `af2c4d7a`'s; round 3: 0.993; 0.991 at the 85 us cold start).
- **The passes over THE SHARE:** at 8x8/1if only, `aecp-largest-notice`'s: two passes on the image with the Listener copies, the longest 222,434 cycles (round 10's measurement of `46cf2a7d`'s image; historical: one of 202,546 cycles at `af2c4d7a`'s, round 3 two, 213,816, round 1 209,290), which the ruling on round 6 already reports.

### A burst of names and a change in flight (#920)

The rehearsal of the flip's bench gate on the test machine found that after a burst of about 35 SET_NAMEs, every one answered SUCCESS, a 10 s wait and a cold power cut, the last five names came back as their defaults ([#665](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6899519003)).
Milan v1.2 5.3.13 requires the names saved in non-volatile memory and restored after a power cycle.
The [ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6899740728), item 1, set the target: at 1x1/1if and 8x8/1if, under the contract's held load, every acknowledged change durable within 5 s of its response, a burst marking every name and a change marked during a save in flight included.

**The cause: a lost mark, not the step rate.**
The AECP owner queued its saved-state marks in `uint32_t pending[8]` (`aecp_nvm.h`), 256 ids, a size from layout 2's 8-bit record_id.
Layout 3 ([#823](https://github.com/kebag-logic/milan-fpga/issues/823), `nvm_layout3.h`) puts the NAME block after every other block, at id 222, so name ordinal k is id 222 + k, and every name from ordinal 34 on has an id of 256 or more.
`mark()` then set a bit past the array and `aecp_nvm_poll()`, which scans its 8 words, never delivered it: the store never saw the change, so it opened no window and wrote nothing, however long the wait.
At 1x1/1if the names table holds 39 names, and ordinals 34 to 38 are AUDIO_CLUSTER 22, 23 and 24, CONTROL 0 and CLOCK_DOMAIN 0, the five the rehearsal lost.
At 8x8 it is 73 of 107 names, and their bits land in the word after the array and in `struct ctrl_plat`'s next member, the ACMP persistence wrapper's pointer and group.
Three receipts show it before any change:

- `Nvm.EveryAcknowledgedNameSurvivesTheRealStorePowerCycle`, at the base: 34 of the 39 marks reach the store, and names 34 to 38 come back as their defaults after the real store's save and a power cycle, with nothing in flight and no time limit involved;
- the budget harness's `save-burst` at the base, 1x1/1if, the burst paced as the rehearsal's controller sent it (below): one save, the other 34 names durable 1,489 to 2,338 ms after their responses, names 34 to 38 never durable and missing from the authoritative container at the cut;
- the board, on the rehearsal's image, running the same scenario: the store's bits read over the console (PP_STAT, which the split drives from the store) went dirty, then pending, and from about 2 s after the burst to the cut 10 s later read backed, nothing dirty, nothing pending, no stale claim, no alarm and verdict OK; the same five names came back as their defaults.

The step rate does not explain it: in the rehearsal's own capture AUDIO_CLUSTER 24 and 23 were answered 574 and 577 ms into an 878 ms burst and lost, while the clusters answered after them were saved.
A failed attempt would leave the claim stale or the alarm set, and the flash part's erase and program time cannot pick names by id.

**The mark, fixed as that defect.**
`pending` holds one bit per id of layout 3's space, `AECP_NVM_WORDS`, 36 words, and `pending_count` the bits set, so a poll with nothing pending tests no word; a static assert holds every id of the shape inside the array.

**The ruling's three mechanisms** (`nvm_store.c`), and nothing else:

- **A change marked during a running capture joins it.**
  On its first walk the capture takes a record it has yet to reach, as before, and at any walk a record no capture holds: at the end of a walk, a changed record no capture holds (`nvm_joined_behind`) has it walk again from the first record, taking only such records, so it takes each record once and ends.
  A change to a record the capture has taken is the next save's.
- **The next save starts at the first idle step after the save in flight.**
  A change the save in flight cannot take sets `next_now`, and the idle step after that save starts the capture without a window; a first change keeps DR2a's 1,000 ms window, and a failed attempt DR2c's 1,000 ms back-off.
- **More than one step a centisecond, only in passes that took no input and have the step's time left, one step a pass.**
  While a save is in flight, or a change it left waits, `nvm_store_step` takes a step in every pass the loop calls it in when `NVM_STEP_US` is left, owed by a centisecond or not.
  The loop calls it once a pass and only in a pass that took no input (THE STEP, `ctrl_loop.h`), and on the split image `mbx_hal_wait()` returns at once, so the loop passes again at once and a save advances a step in each such pass.
  A step not owed that finds no room owes nothing, so the age does not run on it; the age limit, the tiers and the pace are as they were.

The step's length, the two-slot sequence, the blank check, the verify and the format are unchanged.

**The harness's two groups** ([the harness README](../../tb/verilator/ctrl_service_budget/README.md)).
`save-burst` sets every name the image's table holds and reads each back, the entity's two names first and the rest from the last ordinal down, its frames 1.3 ms apart while the AECP channel's bucket holds a token and 250 ms later where it would not, the rehearsal controller's pace and timeout, with every other receive channel at its refill rate with its bursts until the cut 10 s after the last frame; its journal at the cut must hold every name in its authoritative slot.
`save-flight` sets the entity's name under the same load and at the first save's erase sets it again.
Each save's container is read off the log, and each name is timed from its SET_NAME's response to the verify of the first save that holds it.

| Group | 1x1/1if, the base | 1x1/1if | 8x8/1if, the base | 8x8/1if |
|---|---|---|---|---|
| `save-burst`: names, frames, the burst | 39, 78, 850 ms | 39, 78, 850 ms | 107, 214, 2,777 ms | 107, 214, 2,777 ms |
| `save-burst`: the latest name from its response to durable | never (names 34 to 38) | 1,107.8 ms (258.9 to 1,107.8) | none timed: the CPU traps | 1,370.3 ms (342.7 to 1,370.3) |
| `save-burst`: saves, the cut | 1; names 34 to 38 missing | 1; every name at the cut (sequence 1) | none graded: 8 load faults in `deliver` | 6; every name at the cut (sequence 6) |
| `save-flight`: from its response to durable | 2,020.4 ms | 165.0 ms | 7,049.8 ms | 663.1 ms |
| `save-flight`: steps from the first save's verify to the next erase (its capture and seal's) | 36 (19) | 19 (19) | 59 (59) | 59 (59) |

The fix's columns are measured on `d66b4045`, this branch merged with `dev-soft-core` `70f4056f` (#901, SRP's Talker declarations, #895); on this branch before that merge they were 1,101.7, 158.5, 1,367.5 and 657.7 ms, with the same saves and steps.
At the base, 8x8/1if's burst made the CPU trap: in the harness's fixture image `pending[9]` and `pending[10]` are the AECP bridge's `app` and `aecp` pointers, and the names of ordinals 66 to 106, which the descending burst marks first, set bits in them; `deliver` took a load access fault 0.28 s after the first SET_NAME, eight times.
With the fix at 1x1/1if the burst's 850 ms ends inside its first change's 1,000 ms window, so one save takes every name, 73.1 ms from its erase to durable, and the change in flight's save erases 19 steps after the first's verify, its capture and seal's.
At 8x8/1if every name of the burst is durable within 1.4 s of its response, the saves chained a capture and seal apart, each 307.8 to 322.0 ms from its erase to durable, and the change in flight within 0.7 s; at the base the change in flight took 7.0 s there, at a step a centisecond.
Each group's every pass is within the share and each channel's longest record within its bound: no budget miss, and none of `save-burst`'s and `save-flight`'s 2,916 and 3,131 work passes at 1x1/1if, or 3,316 and 3,006 at 8x8/1if, over the share.
At 8x8/1if these groups print stated-cost lines, as every group there does on this base: one interface takes 1x1/1if's statements at every shape, and 8x8/1if's own are [#914](https://github.com/kebag-logic/milan-fpga/issues/914)'s per-shape statements, so these lines are recorded as such ([the ruling on this branch's timing STOP](https://github.com/kebag-logic/milan-fpga/issues/920#issuecomment-6910219988)).
Over every group at 8x8/1if on the merge they are the polls base, 90 lines in 78 groups, the most 25,015 cycles (`save-starved`) against the 22,500 one interface states, in the pass that delivers a name, of which this change's mark takes 731 cycles (measured in `save-flight` before the merge); an ACMP item, 7,277 against 5,500; and a declined ACMP offer, 2,338 against 2,000, both in `backlog-owed`.
Before the merge the build of one MRPDU and its slice were over one interface's statements there too (`ctrl_loop.h` records the build at 1,019 us); on the merge the longest build is 44,249 cycles, within the 900 us slice.

**A save's windows, staged again.**
A save in flight now takes a step in every pass that takes nothing, so its phases are short: at 1x1/1if a save alone is durable 1,081.8 ms after its change, where it took 2,018.6 ms at the base, its window's 1,000 ms included, and 1,308.8 ms at 8x8/1if.
`save_window.py` opens each phase's windows 2 ms into the phase, eight phases 0.125 ms apart across a read-back's pass in the blank check and the verify and 0.25 ms apart across a page's issue and its wait in the program phase, the SET_NAME 1.5 s into the window's wait for MAAP so the save's erase follows the window's set-up, and the verify 2 ms after the last page (`IDLE_MS`); `grade.save_phase` refuses a window outside its phase.
The aged windows are staged as before: their flood holds every step to the age limit.

Every window opened inside its phase at 1x1/1if and at 8x8/1if (`grade.save_phase` refused none), and in each every row the CPU decides is within its budget.
The 48 aged windows at each point, opened with the step's age at its limit or one short of it, hold 15 and 17 aged steps among their records, the least margin 8.826 ms at 1x1/1if (`backlog-adp@blank-aged2-5`, SRP's last record at 11.174 ms) and 9.506 ms at 8x8/1if (`backlog-adp@program-aged2-5`, at 10.494 ms).
Over every group a pass that carries the store's step is at most 1.016 ms at 1x1/1if and 1.156 ms at 8x8/1if, within the 2.0 ms share, and a step at most 0.788 ms at both, within `NVM_STEP_US`.

**A change's worst case, restated.**
Under input that leaves no pass empty the store still steps once every three ticks, so the stated worst cases are the starved ones, at KLJ3's containers: 3,444 B at 1x1/1if, 102 steps for a SET_NAME of the entity, and 13,584 B at 8x8 with one interface or two, 382 steps.

| Worst case, ms, on a flash with no busy time | 1x1/1if | 8x8 |
|---|---:|---:|
| A SET_NAME of the entity, no save in flight | 4,070 | 12,470 |
| The same marked just after another's save in flight took its record | 6,070 | 22,870 |
| A burst marking every name, no save in flight (39 and 107 records) | 5,180 | 15,620 |
| On the product part at its datasheet maximum, the first two (tSE 3 s, tPP 5 ms; 14 and 54 pages) | 7,140; 12,210 | 15,740; 29,410 |

The in-flight figure no longer takes the change's own window where that is longer, since its save waits for none; at these containers that window was never the longer.
This page's records before KLJ3 give 12,110 and 22,150 ms at 8x8/2if, at KLJ2's 13,256-byte container and 370 steps, and 15,370 and 28,670 ms on the product part at its 52 pages; at KLJ3's 13,584 bytes they are the figures above.
The starved worst cases and the product part's stay above 10 s at 8x8, stated and not gated (the ruling, item 1); the append-only design (#823) closes them.

Ms from the change to durable against its stated worst case, measured at both points on the merge `d66b4045` (steps; longest gap between flash steps, ms):

| Group | 1x1/1if | 8x8/1if |
|---|---:|---:|
| `save` | 1,081.8 of 4,070 (102; 26.002) | 1,308.8 of 12,470 (382; 104.302) |
| `save-held` | 1,097.2 of 4,070 (102; 17.213) | 1,356.1 of 12,470 (382; 33.735) |
| `save-starved` | 4,049.1 of 4,070 (102; 31.292) | 12,448.1 of 12,470 (382; 33.736) |
| `save-second` | 6,030.3 of 6,070 (102; 30.865) | 22,829.6 of 22,870 (382; 31.383) |

Under input that leaves no pass empty, `save-starved` and `save-second`, a save still takes a step every three ticks and stays just inside its stated worst case; where a pass is empty it takes a step a pass.
A save alone's longest gap between flash steps is its blank check, whose read-backs the grade merges into one read: 27 steps at 1x1/1if and 107 at 8x8/1if, a step a pass.

**The images.**
On this branch's own base the marks over layout 3's space and the store's join and step a pass add 296 to 304 B of `rom` to an image, 304 B to each of the platform's, and 64 to 144 B of `sram`; `struct ctrl_plat` grows 64 B at one interface and 128 B at two.
Merged with `dev-soft-core` `70f4056f` they add 296 to 304 B of `rom` to every image over that tree's, and `ctrl_plat` is 17,664, 19,200, 18,304 and 20,480 B ([section 3](#3-named-refusals)).
On this branch alone the target platform's 8x8 image with two interfaces held 131,224 B of `rom`, past the 131,072 B its 60.0 RAMB36 held; merged with SRP's Talker declarations (#895), which took the entry to 60.5, the owner's cap, it holds 132,040 B there, debt owed to S14 ([section 3](#3-named-refusals)).

### The next page in the step that finds the last one ended (#1418)

A binding made while another save runs is durable within 950 ms at 8x8/1if and 450 ms at 1x1/1if in the harness ([#1009](https://github.com/kebag-logic/milan-fpga/issues/1009)).
The store asked the flash once a pass whether a page had ended, and issued the next page in the pass after the one that heard it had.
So every page cost a pass more than its poll.

**The change.**
The step whose poll finds a page ended issues the next page (`nvm_page_done`, `nvm_store.c`).
`NVM_P_PROGRAM` only starts the first page, a page still busy issues nothing, and a poll that fails or a page past its 50 ms ends the attempt as before.
The step from the last page to the verify and the one from the erase to the blank check stay apart: each comes once a save, so joining them saves one pass of about 0.3 ms.

**The longest step** is now that poll and the issue together, CPU cycles, the store's and its flash port's own, in `save-bind-in-capture`:

| Step | 1x1/1if | 8x8/1if |
|---|---:|---:|
| Page program issue alone, before | 77,280 | 77,725 |
| Poll and the next page's issue | 79,154 | 79,630 |
| The longest pass that carries it | 95,683 | 105,550 |

Both are within the 1.0 ms of `NVM_STEP_US`, which stays, and the pass within its 2.0 ms share.
On a flash master that answers slowly a step can hold two calls of the port, so its bound rose from one call's 2,213 us to the poll's and one call's, 3,899 us: a pass then lasts at most 4.9 ms, where it was 3.2 ms, within the service budget of 20 ms ([the service bound](../../sw/firmware/ctrl_nvm/README.md#the-service-bound)).

**A save's steps.**
With no flash busy time the program phase takes one step a page and one more, where it took two a page.
Under input that leaves no pass empty the worst cases above become these, 89 steps for a SET_NAME of the entity at 1x1/1if and 343 at 8x8 (`save_window.steps`, `bound_ms`).
The 8x8 container is 14,240 bytes, 56 pages, with one interface or two, since [#584](https://github.com/kebag-logic/milan-fpga/issues/584); #920's figures above are at the 13,584 bytes before it, and at 14,240 its count would be 398 steps, not 382:

| Worst case, ms, on a flash with no busy time | 1x1/1if | 8x8 |
|---|---:|---:|
| A SET_NAME of the entity, no save in flight | 3,680 | 11,300 |
| The same marked just after another's save in flight took its record | 5,290 | 20,530 |
| A burst marking every name, no save in flight (39 and 115 records) | 4,790 | 14,690 |
| On the product part at its datasheet maximum, the first two (tSE 3 s, tPP 5 ms; 14 and 56 pages) | 6,750; 11,430 | 14,580; 27,090 |

**Measured** on the budget harness, ms, each against its bound.
The binds run with the part's erase of 120 ms and page of 0.5 ms modelled, the SET_NAMEs on a flash with no busy time:

| Group | 1x1/1if | 8x8/1if |
|---|---:|---:|
| `save-bind-in-capture`, before | 395.0 of 450 | 930.5 of 950 |
| `save-bind-in-capture`, the latest of the arrivals in flight | 392.9 of 450 | 907.8 of 950 |
| `save-bind`, an idle store | 302.6 of 800 | 558.0 of 800 |
| `save` (steps) | 1,074.7 of 3,680 (89) | 1,311.0 of 11,300 (343) |
| `save-held` | 1,082.4 of 3,680 (89) | 1,352.4 of 11,300 (343) |
| `save-starved` | 3,658.4 of 3,680 (89) | 11,277.0 of 11,300 (343) |
| `save-second` | 5,250.4 of 5,290 (89) | 20,489.7 of 20,530 (343) |

At 8x8/1if the base of this change, `783f5e858f`, takes 571.2 ms for `save-bind` and 1,324.5 ms for `save`, so the change alone is 13.2 and 13.5 ms.
The 550.5 and 1,298.8 ms the store's README gave before were older than that base.

**The page question against the pass.**
With the page modelled at 450, 500 and 550 us, `save-bind-in-capture` at 8x8/1if is durable after 895.3, 907.8 and 926.8 ms.
Where a poll falls against the page's end still decides whether that page takes one more: at 550 us every page does, and 926.8 ms holds the limit by 23 ms however the pass falls.
Calculated from its recording, with the erase and the pages kept as they are, a firmware share of the pass 10 % longer gives 940 ms, the flash link's 312 ms of read-backs unchanged.
A whole pass 10 % longer, the link's time included, gives 971 ms, over the 950 ms: that is the rest of the save, its read-backs first, not the page question.

### The map edits' commit (#923)

Each accepted ADD or REMOVE_AUDIO_MAPPINGS commits the mappings that change the map to the datapath's map store through the `EDIT` window before the core's map moves ([#923](https://github.com/kebag-logic/milan-fpga/issues/923); `aecp_maps.c`, `aecp_face.c`). A transaction of n records is 2n + 3 beats. The CPU budget harness answers each beat at the contract's bound with every beat accepted (`split_soc.slowest_edit`), so each edit's record is measured with the longest wait the contract allows. Measured at `16ba667d` and at #923's head, on the same legs, in CPU cycles:

| Point | Class | Record (arm) | `16ba667d` | #923's head | By the rule | Stated |
|---|---|---|---:|---:|---:|---:|
| 1x1/1if | paced | a REMOVE of one output row (arm B, `aecp-fanout`) | 23,877 | 27,866 | 295 us | 300 us; the member 295 |
| 1x1/1if | paced | a REMOVE of one input row (arm A, `aecp-fanout`) | 21,543 | 26,177 | 275 us | 300 us |
| 1x1/1if | long | arm B, `aecp-largest-notice` | 86,698 | 92,714 | 975 us | 975 us |
| 1x1/1if | long | arm A, `aecp-largest-notice` | 86,556 | 92,489 | 975 us | 975 us |
| 8x8/2if | paced | a REMOVE of one output row (arm B, `aecp-fanout`) | 28,627 | 33,481 | 355 us | 595 us; the member 355 |
| 8x8/2if | paced | arm B's accepted SET_CONFIGURATION | | 55,928 | 590 us | 595 us |
| 8x8/2if | long | arm B, `aecp-largest-notice` | 126,152 | 132,751 | 1,395 us | 1,650 us |

- **No statement the tier model reads moves.** `LONG_RECORD_US` stays 975 and 1,650 us and `EDIT_RECORD_US` 300 and 595 us, so `rows_tiers.py` prints the same table at `16ba667d` and at the head: every row, the load, the pace and the slice stand (`load_grade.py --check` and `flip_grade.py --check --point 1x1/1if` pass). The paced members' statements follow the measurement: the one-row edit is 295 us at 1x1/1if (260 before) and 355 us at 8x8/2if (325 before) (`edit_rows.PACED`).
- **THE SHARE** at 8x8/2if: 2 of 140 work passes of `aecp-largest-notice` are over 2 ms, the longest 240,969 cycles (2 of 140 at `16ba667d`, 233,702). At 8x8/1if, reported and not held, 2 of 107, the longest 228,776 (2 of 106, 223,194), where the largest legal command's record is 169,021 cycles (162,969). Every edit group of arm A and arm B at 1x1/1if has no pass over it.
- **At two interfaces** the harness answered no edit before this head: its verdicts, one constant slice an interface, formed a block of constants that no event runs in the simulation, so each read 0 and each edit answered NOT_SUPPORTED with no notice. They are now a constant on the port, the same 1 that one interface reads.

### The largest legal record on the composed flip train (#665)

On the composed flip train ([#665's ruling of 2026-11-17](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6950343235), as [amended](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6959600243)), with #923's commit and the train's other members on it, the largest legal command's record was 95,482 CPU cycles at 1x1/1if, 1,005 us by the rule, past `LONG_RECORD_US`'s 975 us. It is arm A's `aecp-largest-notice` REMOVE_AUDIO_MAPPINGS of 63 mappings at an input port.
Its committed PCs, traced and split by function, put 16,135 of its 22,202 instructions in `aecp_maps.c`:

- the command's own loops, 6,649;
- `legal`, 5,418 (86 a mapping);
- `wire_be32`, 2,772: four calls a mapping, two decoding its words and two reading its stream's format through `wire_be64` (819 more);
- `mark`, 477.

Two changes take work out of every mapping of every edit, whatever the mappings (`aecp_maps.c`). No check, result or response moves:

- **The format by its three bytes.** Each mapping's stream format is checked by the three bytes its channel count reads (`format_channels`, which is `channels(wire_be64(p))` for every byte pattern), not by the whole 64-bit word.
- **The geometry once an edit.** What `legal` reads of the port (its streams' descriptor type, its cluster count and its first cluster's index) is read once for all of an edit's mappings (`struct geometry`), not once a mapping. `valid`, the restore path, reads it at each call as `legal` did.

| Arm A's `aecp-largest-notice`, 1x1/1if, the record | CPU cycles | Committed instructions | By the rule |
|---|---:|---:|---:|
| before the changes | 95,482 | 22,202 | 1,005 us |
| with them, the rest of the code where it was | 84,389 | 18,577 | 890 us |

By function, `legal` goes from 16,127 cycles to 11,469, `wire_be32` from 7,721 to 3,941 and `wire_be64` from 2,036 to none; `aecp_map_command` and `aecp_find` are unchanged.
No statement moves: `LONG_RECORD_US` stays 975, 1,650 and 1,715 us. The train measures the record again at every point at the head the changes ship with, its hot list relearned on them ([section 11](#11-the-firmwares-work-on-the-record-paths)).

### The re-declare hold-off over two nominal longest LeaveAll periods (#951)

[#665's ruling of 2026-11-19](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-7007273447), item 2. IEEE 802.1Q-2018 10.7.4.3 draws each LeaveAll period, nominally, below 1.5 times LeaveAllTime, so a withdrawn Talker's changed destination now waits two of those nominal longest periods, 30 s. Milan v1.2 Table 4.3 also tolerates a leavealltimer up to 15.5 s. The hold-off does not cover that tolerance: two periods at its upper edge reach 31 s, past the ruling's nominal 30 s.

- **The constant.** `SRP_REDECLARE_CS` (`srp_mbx.c`) is twice `SRP_LEAVEALL_LONGEST_CS`, plus the JoinTime and (`CTRL_LOOP_TX_MS` + 9) / 10 as before (#956 counts both terms inside the two periods, below). `SRP_LEAVEALL_LONGEST_CS` is 1.5 times `SRP_LEAVEALL_CS`, the LeaveAllTime `create_participants` configures, 1000 cs. The hold-off is 3,023 cs at 1x1/1if, 3,027 at 8x8/1if and 3,030 at two interfaces; it was 2,023, 2,027 and 2,030. A compile-time check refuses a hold-off past `held_cs`'s 16 bits, and adds no code. No figure, bound or statement moves.
- **The images.** Twenty images were linked at base and head: the target platform's four, the size fixture's four and the CPU budget harness's twelve. In each, `srp_mbx.o` is the only linked input that differs. The hold-off no longer fits an `addi` immediate, so `li a3,2023` becomes `lui a3,0x1; addi a3,a3,-1073`, 4 bytes more in `declare_sources`. The code the map places after it moves 4 bytes. `.rodata` moves 0 or 8 bytes, by its alignment: 0 in 13 of the 20 images, the platform's four among them, and 8 in 7. Sram does not move. Each image was linked again with its relocations kept, and its loadable bytes equal the built image's. Listed with every address field named by its relocation's symbol, each head image differs from its base in that instruction alone.
- **The rows.** No code path changes: the listings above differ in the hold-off's own encoding alone. The code does move: `declare_sources` is on the hot list, so the hot code after it fetches 4 bytes later. The legs were measured on both images at 1x1/1if and 8x8/1if: the `valid-destinations` arm's three groups, `srp-talker`, `srp-talker-loss` and `srp-talker-held`, the legs the hold-off reaches, and arm A's `srp`, `backlog-owed`, `datapath-events` and `aecp`, with `aecp-largest-notice` at 1x1/1if.
  - Every leg exits 0 on both images, with no STATED line and no pass over the share.
  - No probe changes its verdict, of 156 (50 and 16 at 1x1/1if, 45 and 45 at 8x8/1if). Each image has arm A's seven `backlog-owed` misses ([tsn-c-stack #26](https://github.com/kebag-logic/tsn-c-stack/issues/26)) and no other.
  - In arm A the largest difference is 0.171 ms, on a 20 ms row: `backlog-owed.service.srp.last`, 7.150 ms on the base image and 7.321 on the head's, at 1x1/1if. A group whose passes fall the same way runs the same instructions on both images: `srp` runs 860,482 at 1x1/1if.
  - In the `valid-destinations` arm at 8x8/1if a row that waits on a timer's phase moves further: `srp.talker_loss` 184.154 to 177.088 ms, of 220, and `srp-talker-held`'s MRPDU join row 1.663 to 3.392 ms, of 49. The passes cost the same, their medians within 0.4 %. From its withdrawals on, each group's loop falls out of step with the base's by about one pass a centisecond, ahead in `srp-talker` and behind in `srp-talker-loss`. A control image was built for `srp-talker-loss`, in scratch only: the base's value, with one `nop` after its store, so that it has the head's placement. It gives `srp.talker_loss` 176.954 ms, and every declaration row of the group equals the head's to the microsecond; its `srp-talker` follows the head's too. So the rows follow the code's placement, not the hold-off's value.
  - `flip_grade.py --check`, at either point, `load_grade.py --check` and `shape_costs.py --check` read the same tables and print the same output on both trees.
  - No group runs a hold-off to its end on either image, so no measured row includes one.
  - **This is a sample, not the formal measurement.** It omits most of arm A's groups, the `answering-every-port` and `answering-ports` arms, and 8x8/2if, so it shows no row it did not measure carrying to the head's placement. The complete timing validation is pending at the flip train's final head, where the train measures every row at every point again on that head's images.

### The notice path restated on the SRP cut (#665)

On the SRP cut's head ([#665's ruling of 2026-11-20](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-7029526172), item 3) the full re-measure at 1x1/1if put two AECP records over their statements by the code's placement alone, so by the usual rule the last queued notice and ACMP's row were over their bounds there. The owner decided that the ruling's item 4 applies at 1x1/1if ([decision](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-7044585511)): the notice path is restated from its measurement on that head, a narrow exception to statements never being lowered. Every figure is the rule's: the cycles times 1.05, over 100, rounded up to 5 us.

| 1x1/1if | Measured on the cut's head, CPU cycles | Stated |
|---|---:|---:|
| the AECP notice item (`poll_grade.ONE`, `load_grade` both columns) | 14,084, `declaring-outputs`' `aecp-fanout` | 150 us (210) |
| a notice longer than `AECP_FAN_BYTES` | 29,652, arm A's `aecp-largest-notice` | 315 us (365) |
| a one-row edit (`edit_rows.PACED`) | 29,993 | 315 us (310) |
| an AECP record, a SET_STREAM_INFO | 23,726, `declaring-outputs`' `aecp-fanout` | 250 us (245) |
| ADP's record, the donor column | 9,585, `answering-ports`' `backlog-adp-refill` | 105 us (100) |
| a centisecond | 15,976, `valid-destinations`' `srp-talker-held` | 170 us (150) |

- **The slice follows.** At these statements the slice rule ([#894's slice ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6845846512), `rows_tiers.ruled`) takes 950 us, not 900, so the tree states it (`CTRL_LOOP_SLICE_US`). The last queued notice's row is then 127.31 ms, and the queued rule (`queued_bound.py`) states `CTRL_LOOP_QUEUED_MS` at 130 ms. The owner's 140 ms bound does not move. 950 us still holds one MRPDU's build, not both (`CTRL_LOOP_BUILD_PASS_US`, 1,010 us).
- **The rows** at 1x1/1if by every source, at the built design and the cut's measured costs (`flip_grade.py --check --point 1x1/1if`, ms): R4 13.26, R5 73.88, R6 69.75, the first queued notice 14.69, the last 127.31 of 130, R4L 203.48, ACMP 29.06, ADP 27.51, MAAP 27.61, tx 33.44 and txL 47.88 of 49. THE TRANSMIT's figure stays 35 ms, over its row's 34, since a statement is not lowered.
- **The controls** keep their anchors on the rows, not on the statements. THE TRANSMIT's figure is planted one under its row rounded up to the ms (`rows_tiers.tx_rounded`), since one under a statement that stands over its row is not under the row. 1x1/1if and 8x8/1if now state the same 130 ms, so the control that keys the last queued notice's bound on the interface count plants the interface count's shape 5 ms apart in its own table, and the check must still name the point that falls back.
- **The images.** The slice is a constant in the loop's code, so the 1x1/1if images change: each in five immediates, 900 us and the figures derived from it, its sections, symbols and data equal. The 8x8 images do not change, and no statement 8x8/1if reads moves.
- **Measured again.** 1x1/1if was measured again in full on the images that carry the slice: every arm and group, 64 parts.
  - No statement is exceeded, 0 of 68.
  - The costs are the cut's head's cycle for cycle, but for two the slice's scheduling moves: the centisecond, 15,672 CPU cycles (15,976), and ACMP's event, 13,859 (13,781).
  - The AECP records by class hold: SET_STREAM_INFO 23,726 cycles at its 250 us, the paced map edit 29,993 at its 315.
  - Across 241 groups no command is refused and no work pass of 388,313 is over the share. The only misses are the seven held-egress rows' ([tsn-c-stack #26](https://github.com/kebag-logic/tsn-c-stack/issues/26)), as before.

### A waiting SET_STREAM_FORMAT's running check made again (#950)

[#950](https://github.com/kebag-logic/milan-fpga/issues/950) makes a waiting SET_STREAM_FORMAT's running check again once the platform applied it (`aecp_again`, `aecp_poll`), before the change is done again. That code runs only at a waiting command's end, which no group of the harness reaches, but it moves AECP's code: `aecp_poll` 20 B more and `aecp_again` 40 B, every image's hot code after `aecp_poll` 20 B later and its cold code 60 B later.
Measured again in full on its images (`c7cfba76`): every arm and group, 64 parts a point, at 1x1/1if and 8x8/1if.
At 1x1/1if one AECP record is over its statement by the code's placement alone, and is raised by the usual rule in both columns of `load_grade`:

| 1x1/1if | Measured at #950's head, CPU cycles | Stated |
|---|---:|---:|
| an AECP record, a SET_STREAM_INFO | 23,858, `declaring-outputs`' `aecp-fanout` | 255 us (250) |

- **The placement.** The paced map edit and this record move apart with the change's shape. Each shape was measured on the two groups that hold them: the paced map edit 29,960 to 30,224 CPU cycles (29,993 on the train's head, 30,000 the most its 315 us holds) and this record 23,380 to 23,858 (23,726; 23,809 the most 250 us holds). The shape kept, the simplest, is the only one measured that keeps the map edit within 315 us. A trace of the dearest map edit runs the same instructions at the same addresses on the train's head and on a shape whose hot code does not move, 231 cycles apart: what the fetch L1 holds when the record starts follows the cold code's placement.
- **No other statement moves past its own.** At 1x1/1if 0 of 69 statements are exceeded, the largest legal notice 29,941 cycles within its 315 us, and the AECP records by class hold at the raised record (the map edit 29,960 at its 315, the largest legal command 91,737 at its 975). Across 241 groups no command is refused and no work pass of 384,551 is over the share; the only misses are the seven held-egress rows' ([tsn-c-stack #26](https://github.com/kebag-logic/tsn-c-stack/issues/26)), in arm A and the `answering-ports` arm, as before.
- **The rows** at 1x1/1if by every source at the raised record (`flip_grade.py --check --point 1x1/1if`, ms): R4 13.33, R5 73.99, R6 69.85, the first queued notice 14.69, the last 127.43 of 130, R4L 203.48, ACMP 29.15 of 30, ADP 27.60, MAAP 27.69, THE TRANSMIT's 33.53 and 47.98 of 49; the load 0.512 of 0.70. The slice rule still takes 950 us and the queued rule 130 ms.
- **At 8x8/1if** no statement is exceeded, 0 of 69, and none is restated: the largest legal notice 29,472 cycles within its 320 us, the AECP item 13,576 within its 145 and the SRP record 34,755 within its 375 (13,414 and 34,803 on the train's head, whose images the base's are). The AECP records by class hold: the largest legal command 163,397 cycles at its 1720 us, the paced SET_CONFIGURATION 56,473 within 685. Across 240 groups no command is refused; the only misses are the seven held-egress rows', and the only passes over the share the largest legal command's, two in each of the two arms that run it, the longest 2.229 and 2.279 ms of 661,621 (2.221 and 2.271 on the train's head), as before. The load stays 0.744 of 0.75 and THE TRANSMIT's row 76.81 of 77 ms; the rows by every source are reported, not held, as before.

### The hold-off's terms inside its two periods (#956), and a Listener registration's notice (#957)

The owner's decision of 2026-11-21 on #956: a withdrawn Talker's changed destination is declared within two nominal longest LeaveAll periods of its Leave's request, its JoinTime and THE TRANSMIT's terms counted inside them, not added after them as #951 had it; the flip bench's re-check measured #951's at 30.26 s at 8x8/1if. The same lane adds #957, the STREAM_OUTPUT notice of a Listener registration change (Milan v1.2 5.4.5.2, Table 5.22).

- **The constant.** `SRP_REDECLARE_CS` (`srp_mbx.c`) is twice `SRP_LEAVEALL_LONGEST_CS` less the JoinTime and (`CTRL_LOOP_TX_MS` + 9) / 10: 2,977 cs at 1x1/1if, 2,973 at 8x8/1if and 2,970 at two interfaces (#951: 3,023, 3,027 and 3,030). Since #1121 it also takes off `CTRL_LOOP_T_EGRESS_MS`, inside the same rounding, with a JoinTime 1 cs shorter, which leaves the three figures as they are. The count still starts at the Leave's request. On the model's wire, with the request on a centisecond, the changed destination is declared 29,770 ms after it at 1x1/1if (29,700 at 8x8/2if), and with the loop held a JoinTime and THE TRANSMIT's figure from the tick that ends the count it leaves at 29,995 ms at both, under the 30,000 the two periods give (`srp_talker.cpp`). `declare_sources` keeps its size: 2,977 needs the same `lui` and `addi` as 3,023. That held first only where lwSRP's join timer was idle as the count ended. With it running, at withdrawals 270 to 340 ms into a second of the participants' periodic MRPDUs at 1x1/1if, 310 to 380 at 8x8/1if and 340 to 410 at 8x8/2if, the held loop's changed destination waited for the next periodic MRPDU, 30.6 to 30.7 s after the request (the sliced build, below). At every phase, each centisecond of a second, with the loop held or serviced and the join timer idle or running, it now leaves no sooner than the count's end and, held, at 29,995 ms at 1x1/1if and 8x8/2if and 29,997 at 8x8/1if (`EveryPhase/TalkerPhase.*`, and `Talker.ChangedDestinationReachesTheWireWithinTwoLongestLeaveAllPeriodsWithTheJoinTimerRunning` at 340 ms, run at all three).
- **The record.** lwSRP indicates every Listener registration's start and end, Ignore at the end, and every change of a registered Listener's declaration, so `listener` records each change of the declaration it copies, while the source's DA gate is open on the interface, in `noticed`, the record a Talker declaration's change is (#936), and the composition and AECP take it the same way. MAAP opens a source's gate on its own interface only, and behind a closed gate the face shows neither flag, so a Listener on another interface, or behind a closed gate, records nothing. A reset of the interface destroys its participants and their registrations with no indication, so `reset_interface` clears each source's declaration with `listener_present`: the record agrees with the answer, no Listener, and the first registration after it is recorded whatever it declares, the destroyed one's declaration included (`Talker.ListenerRegistrationAfterAResetIsNoticed`, `AppOutputs.ListenerRegistrationAfterALinkResetIsItsStreamOutputsNotice`).
- **The sliced build.** THE TRANSMIT builds an interface's two MRPDUs in two slices at every point (`CTRL_LOOP_BUILD_MOST` 1). The pass the count's end owes declares the changed destination and builds the MSRP MRPDU, which lwSRP's join timer holds when a periodic MRPDU left in the JoinTime before it; the timer's end, among the centiseconds a held loop dispatches before the build's second slice, set the interface's due again. That due was set already, and the second slice's end cleared it, so the declaration waited for the next periodic MRPDU. The pause now takes the interface's due, the build waiting for its next slice is THE TRANSMIT's due and the poll's owed (`tx_owed`, the due and `tx_resume` read whole in one load), and what came due since its first slice is owed again once the build ends: a pass, as after a build made whole, and none when nothing came due, what its own sends moved included; a frame the ring refuses in the second slice stays the poll's with its interface due (A3), as in a build made whole (`Srp.ABuildPausedBetweenSlicesStaysOwedAndKeepsWhatCameDue`; plants `build-paused-*` and `build-resumed-drops-what-came-due` in `srp_transmit_mutants.py`, `talker-resume-*` in `srp_talker_mutants.py`).
- **The rom it fits in.** The target platform's 8x8 image at one interface, a product image, had 56 bytes of its 34 RAMB36 of `rom` left at the flip train's head (139,208 of 139,264 B; `plat_ledger.py`). A comparison of what the output shows at each copy, with a record and a delivery loop of its own, added 296 bytes at 8x8/1if and put the CPU budget harness's `declaring-outputs` image there over its 32 RAMB36; a second form, 152 bytes, put the platform's image over its ledgered 58 RAMB36. This one adds 40 bytes, all in `listener` (128 to 168 B at 8x8/1if, 132 to 172 at 1x1): 139,248 B, 16 left. The corrections that follow review add 4 bytes in `reset_interface` for the clear, and `transmit_aged` and the poll keep their sizes, reading `tx_owed` in one load (reading the two bytes apart took 16 more, and that form put the image over its 58 RAMB36, 139,280 B). In `transmit` the kept due took 12 more and filled the rom, 139,264 B; at one interface the build's interface is now 0 at compile time, as it always was there, so `transmit` is 112 bytes smaller there with the kept due and the refused slice's due: 139,136 B, 128 left. No budget moved. Each source's declaration is held beside the interface's other per-source byte arrays, so `struct ctrl_plat` keeps its ledgered size at every point (`ctrl_memory_ledger.py`, `PLAT_*`).
- **The images.** At base and head: the target platform's four, the size fixture's four and the CPU budget harness's twelve. At 1x1 `srp_mbx.o` alone differs. At 8x8 the declarations' array moves the interface's later fields 8 bytes, so `ctrl_app_aecp.o`, `ctrl_app_srp.o` and `ctrl_plat.o` (the fixture's `ctrl_aecp_image.o`) differ in those offsets alone, no function's size with them. `plat_ledger.py` passes at every point. The release (all-fabric) image is byte-identical but for LiteX's generation times and the CPU netlist's per-run name. The corrections, `0d80f0ed` (its images `8845364d`'s) against `b4a1dde2`: in each of the target platform's and the size fixture's images `srp_mbx.o` alone differs, `transmit` 116 bytes smaller at 1x1/1if and 112 at 8x8/1if, 40 larger at 1x1/2if and 36 at 8x8/2if, and `reset_interface` 4 larger at 8x8, the same at 1x1. `plat_ledger.py` passes at every point, `rom` 126,360, 128,112, 139,136 and 140,864 B, and the CPU budget harness's images, every arm at its three points, link within their budgets. The release image is again byte-identical but for those and LiteX's per-run order of the CPU ISA string's extensions, which the same revision exported again also changes.

- **The rows.** Measured base against head on the legs the change's code runs in and those its placement may move, at 1x1/1if and 8x8/1if: arm A's `srp`, `backlog-owed`, `aecp` and `datapath-events` (and `aecp-largest-notice` at 1x1/1if), the `valid-destinations` arm's `srp-talker-held`, a Listener Ready for every source, so `listener` records each, and `srp-talker-loss`, and the `declaring-outputs` arm's `aecp-outputs`, whose output 0's Listener Ready is now its own notice. No probe changes its verdict, each side has arm A's seven `backlog-owed` misses and no other, and no pass is over the share. Every stated cost measured is within by the rule but one, restated: 8x8/1if's own MAAP record measures 17,259 cycles in `srp-talker-loss` (16,176 on the base in the same group), 185 us by the rule over its 180, so `load_grade.OWN` states 185. `flip_grade.py --check` and `load_grade.py --check` still pass at 8x8/1if: its load 0.744 of 0.75, and THE TRANSMIT's row by every source 76.86 ms of its 77 (76.81 at 180). The record runs none of the change's code: the 8 bytes each 8x8 interface's SRP state grew move the data after it, and at 1x1, where nothing grew, it measures the same on both. The SRP record's apply, where `listener` runs, grows most: `record.srp` 23,456 to 24,266 cycles at 1x1/1if, 255 of its 285 us. `centisecond` measures 16,064 there, 170 of its 170 us (15,672 on the base in the same group). The `declaring-outputs` arm now expects output 0's Listener notice to every registration after the declared Talker's (`declaring_outputs.order_findings`, three planted orders refused). This is a sample, not the formal measurement: the other groups and arms were not run.
- **The rows after the corrections.** The same legs, round 1's head runs (images `0d80f0ed`'s) against `b4a1dde2`'s, at 1x1/1if and 8x8/1if, with the formal measurement's options. No probe changes its verdict, 71 and 95 paired, each side has arm A's seven `backlog-owed` misses and no other, and no pass is over the share. Every stated cost measured is within by the rule, 66 at 1x1/1if and 66 at 8x8/1if; at its statement, as before, only `item.acmp_declined` at both points, and at 8x8/1if `record.srp`, 35,507 cycles in `srp-talker-held`, 375 of its 375 us (35,273 before, also 375). THE TRANSMIT's passes: no pass makes both MRPDUs (each slice holds one), a build of one is at most 52,531 CPU cycles at 1x1/1if (53,168 before; 735 us stated) and 126,644 in `srp-talker-held` at 8x8/1if (125,209 before; 1,475 us stated), no MRPDU a timer owes is late, and the join timers' MRPDUs are 187.2 to 190.6 ms apart. 1x1/1if's centisecond measures 14,213 cycles, 150 of its 170 us (16,064 before, 170 of 170), and 8x8/1if's own MAAP record 17,014 cycles in `srp-talker-loss`, 180 of its 185 us (17,259 before, 185). No statement or bound changes, so `flip_grade.py --check` at both points, `load_grade.py --check` and `shape_costs.py --check` pass as before, THE TRANSMIT's row by every source 76.86 ms of its 77 at 8x8/1if. This is a sample, not the formal measurement.

### The post-flip composition train, measured in full (#665)

The seven post-flip lab-fix PRs composed on `dev-soft-core` `854bd723` (#956, #957, #950, #954, #948, #584, #969, #973, #972; images at `c2b2ba1a`) were measured over every arm and every group at 1x1/1if and 8x8/1if: arm A, `answering-ports`, `answering-every-port`, `answering-later`, `shutdown-entry`, `valid-destinations`, `talker-notices` and `declaring-outputs`, each built as `run.py` builds it and run with `--record-budget-findings --record-share-findings`. They were graded by the statements' survey, `record_classes.py` and `kept_grade.py`.

- **The two answering-ports statements the #958 sync found exceeded hold on the composed images, and neither is raised.** At 1x1/1if the paced class is 28,733 CPU cycles, 305 us by the rule, within `edit_rows.PACED`'s 315 (an accepted SET_CONFIGURATION in `answering-ports`' `aecp-fanout`; the one-row edit is below it). At 8x8/1if the largest legal command's record is 85,310 cycles, 900 us, within `rows_tiers.LONG_RECORD_US`'s 1,720 (arm A's `aecp-largest-notice`; 85,968 reported in `declaring-outputs`). With #584's AUDIO_CLUSTER on every 8x8 STREAM_PORT_INPUT the input map can change at 8x8, so `long_notice.py` edits the input map there as at 1x1, where it edited the output map before. A scratch probe of the output map's 63-mapping edit on the same image measured 136,201 cycles at 8x8/1if, 1,435 us, within 1,720. At 1x1/1if the same probe measured 176,099 cycles, 1,850 us, past the 975 that the input map's edit states; the harness has never measured the output map at 1x1/1if (#894).
- **One statement is raised by the rule** (`record_classes.rule`, by #665's ruling of 2026-11-23 on the #958 sync's STOP, every owner bound still held): at 8x8/1if a notice longer than `AECP_FAN_BYTES`, `poll_grade.EIGHT_ONE`'s `aecp_long`, 320 to 325 us, 30,948 cycles in `declaring-outputs`' `aecp-largest-notice` (arm A's 30,912). At 1x1/1if no statement is exceeded.
- **The owner bounds at the raised statement:** the load 0.512 of 0.70 at 1x1/1if and 0.744 of 0.75 at 8x8/1if; at 1x1/1if the last queued notice 127.43 of 130 ms, ACMP 29.15 of 30, txL 47.98 of 49; at 8x8/1if THE TRANSMIT's row 76.86 of 77 ms. No work pass is over THE SHARE but `srp-bound`'s, which #969's ruling owes to #977. The only budget misses are the seven held-egress rows', in arm A and `answering-ports` at each point, as before.
- **#969's conditions hold at both points under the owner's amendment** ([2026-11-23](https://github.com/kebag-logic/milan-fpga/issues/969#issuecomment-7116192252), amending the ruling of 2026-11-22 that owes the kept Talkers' records to #977 while they hold). Two of the conditions as first stated broke at 8x8/1if, and the composition could restate neither. In arm A the kept Talker Failed's record is 142,582 cycles against the bound record's 142,137, over by 445 (0.31 %). At #969's head they were 142,909 and 153,208, so the bound path is the one that got about 11,000 cycles cheaper on the composed image. In `answering-ports`, `srp-bound`'s build of one MRPDU is a pass of 171,645 cycles, past `CTRL_LOOP_BUILD_ONE_PASS_US`'s 147,500 (1,475 us, tier 2's slice at that shape). The amendment holds kept <= bound within the measurement rule's 5 % on the same image, so the kept Failed record's limit is 149,243 cycles and its margin 6,661. It also owes the bound path's build of one and its passes over THE SHARE to #977 with the rest of the registration cost, neither restated. `kept_grade.py` re-graded the same legs' logs, with no simulation run again, and passes in all four, 0 findings: at 8x8/1if 5 owed in arm A and 6 in `answering-ports`, at 1x1/1if 4 in each. `run.py --regrade` of both groups at each leg exits 0, with srp-bound's build of one printed OWED as a pass and as THE TRANSMIT's slice. Only the build of one's slice is owed: a pass `srp-bound` gives whole to THE TRANSMIT's build (both MRPDUs) over the slice stays a failure, and none arises at either point. The kept path stays inside: 0 passes over THE SHARE at either point, and its heaviest build of one is 86,018 cycles at 8x8/1if (`answering-ports`; 81,655 in arm A). At 1x1/1if the kept Failed record is 36,631 against the bound record's 38,739 in arm A.

### One join time and T_egress at each rate (#1121)

The firmware does not know its link's rate, 1 Gb/s on a shipping AX7101 image and 100 Mb/s on an MII one ([LINK_RATE_FLOOR.md](../limitations/LINK_RATE_FLOOR.md)), so every rate-dependent bound must hold at every rate (#1121's rulings of 2026-12-24). At 19 cs THE TRANSMIT's bound left `T_egress` 1 ms, which holds at neither rate.

- **The join time.** `CTRL_LOOP_JOIN_CS` is 18, 180 ms, the least of Milan v1.2 Table 4.3's 180 to 240 ms, at the 1 cs resolution IEEE 802.1Q-2018 10.7.11 allows, one value at every rate. Both texts bound the timer's value at the participant, not MRPDUs on the wire ([FR_NFR.md 3.4.1](../reference/FR_NFR.md#341-control-service-budget-and-normative-timing)): a single interval on the wire may be under 180 ms, and no participant has more than three in any 270 ms.
- **`T_egress`** is a bound at each rate, derived from the hardware's constants by [`egress_bound.py`](../../tb/verilator/ctrl_service_budget/egress_bound.py) ([FR_NFR.md 3.4.1](../reference/FR_NFR.md#341-control-service-budget-and-normative-timing) states its terms), from a record's commit to its frame's last octet on the line. The SRP ring is sent first, so an SRP record's is 7.749 ms at 100 Mb/s and 5.222 ms at 1 Gb/s, stated 8 and 6 ms (`CTRL_LOOP_T_EGRESS_100_MS`, `CTRL_LOOP_T_EGRESS_1000_MS`). Any other channel's record also waits for every other ring and for the SRP records committed meanwhile: 17.854 and 9.865 ms, stated 18 and 10 ms (`CTRL_LOOP_T_EGRESS_OTHER_100_MS`, `CTRL_LOOP_T_EGRESS_OTHER_1000_MS`). The image takes the slowest rate's, 8 and 18 ms. They count the frames already in the control path's frame FIFO (#1115), the one in the packer or the crossing, the record being read and the whole SRP ring, the hardware's worst case; the firmware's two SRP frames a pass would bound them tighter and is not used. They rest on the shortest record the mailbox driver sends, 25 bytes (`MBX_TX_LEAST_BYTES`): at the contract's 14 bytes an SRP record's would be 11.72 ms at 100 Mb/s, and txL would not hold.
- **The bounds.** THE TRANSMIT's is 240 ms less 180 and 8, 52 ms, and R4L's 240 ms less 1 and an AECP record's 18, 221 ms, each derived. 180 + 52 + 8 is 240 ms with no margin. R4L's row is held at 1x1/1if, 203.59 ms, with 17.41 ms of room. At 8x8 it is the model's figure, reported and not held: 209.68 ms at 8x8/1if and 211.20 at 8x8/2if, 11.32 and 9.80 ms under. The tier model marks the channel rows at both 8x8 shapes as lower bounds, since the other tier-1 channels' caps are together longer than a pass's tier-1 time. That does not reach R4L: a pass takes AECP's records first, so a cut in the others' take puts no pass ahead of AECP's, and R4L counts their caps whole. The harness has no group that sends the whole paced burst. Its `aecp-largest-notice` group sends the largest legal commands one a refill period with no other load; from commit to answer the longest took 3.784 ms at 1x1/1if, 2.939 at 8x8/1if and 3.209 at 8x8/2if, where the model gives the burst's last command alone 8.59, 14.68 and 16.12 ms. The 8x8/2if image plans 63.0 RAMB36, past its ledgered 62.5, with or without this change, so that figure is from a build with the budget raised for the measurement alone. At 1 Gb/s alone the bounds would be 54 and 229 ms.
- **The pace** stays 9 ms. At 1x1/1if alone 8 ms would do: txL is 49.65 ms within 52, and 7 ms gives 53.20. But every edit more in a window also lengthens THE TRANSMIT's row at 8x8/1if. At 8 ms it is 84.12 ms, over the 80 ms `CTRL_LOOP_TX_MS` states there, the owner's cap ([above](#the-shapes-and-8x81if)). So the pace is the smallest that holds 1x1/1if's rows and that figure (`paced_rows.choice`). At 9 ms the row is 79.49 ms at 8x8/1if and 104.69 at 8x8/2if, as before (108.18 since #1315), and at 1x1/1if txL is 48.08 ms within 52 and R4L 203.59 within 221. Every 1x1/1if row holds by every source at both rates (above).
- **The slice** at 1x1/1if stays the slice rule's choice, 950 us, least margin 0.0081, the last queued notice binding (133.91 ms of 135). With txL's bound at 52 ms it no longer binds, and over the whole grid the largest margin would be at 1,200 us, outside the 650 to 1,100 us the rulings give the rule. So `rows_tiers.slice_choice` searches that range alone; before, it searched the whole grid and `ruled` checked the range afterwards, which came to the same choice while txL's bound was 49 ms.
- **The hold-off** of a withdrawn Talker counts a JoinTime, 1 cs less now, and `T_egress`, 1 cs more once rounded with THE TRANSMIT's figure, so that the new declaration's last octet is on the wire within 30 s of the Leave's request: `SRP_REDECLARE_CS` stays 2,977 cs at 1x1/1if, 2,973 at 8x8/1if and 2,970 at two interfaces.
- **The join grader** holds every join interval, commit to commit, at each rate to at most 240 ms less that rate's `T_egress`, 232.0 ms at 100 Mb/s and 234.0 at 1 Gb/s; the lower edge is the count, at most three commits of a participant in any 270 ms, and a static check that the loop arms at least 18 cs (`join_grade.py`). The run-outs' builds are held to the 52 ms (`mrpdu_grade.LATE_MS`).

### What is left

- The owner kept 8x8 in the Mark II split's scope, approved T_svc = 20 ms ([decision](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6495692075)) and put the split CPU on `sys` at 100 MHz ([decision](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6514866239)).
- **With the CPU on `sys` at 100 MHz** every row the CPU decides and every pass fitted at both points by round 30's legs (below), a save in progress, both links changing at once and every receive channel held at its refill rate through a whole save, with no pass empty or not, included, a save's windows opened with the step's age at its limit, so an aged step among their records, included, and every channel's burst composed under input that leaves no pass empty included, with arm A's least margin an AECP record's, by round 30's legs on the image that merged `dev-soft-core` `0fb66211`: at most 8.162 ms at 8x8/2if (11.838 ms, group `backlog-adp@program-aged2-7`, instance `service.aecp.last.if1`, the last released under the composed load, a save's program window opened at the age limit) and at most 9.992 ms at 1x1/1if (10.008 ms, group `backlog-adp@verify-aged2-5`, instance `service.aecp.last.if0`, a save's verify window opened at the age limit), each the least of the windows opened at the age limit, which the re-grade prints. At #894's head, #894's round 13's legs, on images byte-identical to that head's, gave arm A at 1x1/1if 0 refusals and 0 of 140,032 passes over THE SHARE, the seven held-egress rows recorded misses, and exited 1 at 8x8/2if only on #910's build of one. At this branch's head, round 8's legs, on images identical by sha256 to this head's at one interface and differing at two only in the hold-off's one instruction ([section 13](#the-transmits-figure-at-two-interfaces-895)), give arm A 0 refusals and 0 of 130,341 passes over THE SHARE at 1x1/1if and 0 of 218,322 at 8x8/2if, the seven held-egress rows recorded misses at each point. Round 30 did not re-derive arm A's least over all its rows, nor the `answering-every-port` arm's least at either point: its re-grades print no table of rows. Round 29's legs, on the composed image before that merge, gave 6.246 ms in the `answering-every-port` arm (13.754 ms, `notice-burst-2`) and 8.973 ms in arm A at 8x8/2if, and 9.080 ms in the arm (10.920 ms, `notice-burst-4`) and 11.006 ms in arm A at 1x1/1if (round 28's were 4.018, 6.515, 8.349 and 10.434 ms and round 26's 2.228, 6.532, 8.027 and 10.306 ms; [above](#the-retrys-age-limit-the-transmit-the-ticks-cap-and-every-pass-class) the earlier heads' record, with `notice_window.py`'s `answering-later` arm, which round 26 does not run).
- The TSN stack's and lwSRP's changes reach this branch only through those repositories' reviews, then a pin move: the TSN stack's at `715589c` is merged here (PR #892), its hot-list runtime entry removed from both lists; lwSRP's with `ctrl_arms.LWSRP_REV`.
- The three rows no CPU lever moves are unchanged: the 60 ms egress hold, `ACMP_OWED_MAX`, and the command behind the owed input. They stay with [tsn-c-stack #26](https://github.com/kebag-logic/tsn-c-stack/issues/26).
- The block-RAM ledger, 124 against 121.5 ([the area plan](MARK_II_AREA_PLAN.md)), is commissioned separately.
- **A save's progress** is bounded whatever the input: a step not run for more than two centiseconds is the next pass's alone, so a save advances at least one step every three ticks. A SET_NAME of the entity is durable at most 11,300 ms after it at 8x8/2if (343 steps of KLJ3's 14,240-byte container) and 3,680 ms at 1x1 with no save in flight, and 20,530 ms and 5,290 ms when marked just after another's save in flight took its first record, on a flash with no busy time (`save_window.bound_ms`, the harness README; 10,580 and 19,090 ms at KLJ2's 13,256 bytes by the same count); on the product's flash part at its datasheet maximum, 14,580 and 27,090 ms at 8x8 and 6,750 and 11,430 ms at 1x1, at KLJ3's 56 and 14 pages ([#1418](#the-next-page-in-the-step-that-finds-the-last-one-ended-1418); 15,370 and 28,670 ms at 8x8/2if by the 2026-11-04 record, at KLJ2's 52 pages, [above](#aged-windows-a-change-while-a-save-is-in-flight-and-the-retry)). Since #920 a save in flight also takes a step in every pass that takes nothing, so wherever the input leaves passes empty it is far faster than its worst case, and a change marked during a capture joins it. The contract's buckets bound the records' rate, and with every receive channel at its refill rate with its bursts the step is never held off to the limit (`save-held`, durable as fast as alone); the event sources are coalesced but not rated, and a grandmaster change as every pass starts holds every step to it (`save-starved`, `save-second`). Such input before a window can open it at the age limit, and it then takes one aged step among its records; a window opened from idle takes none, since its longest drain, 17.559 ms by the 2026-11-05 record (`65a56d02`, [above](#the-retrys-age-limit-the-transmit-the-ticks-cap-and-every-pass-class)), is shorter than the two ticks before its third centisecond. #823's 0.5 s is the append-only design's writer's, through this same step; this image does not meet it.
- **THE TIERS** ([above](#the-tiers)) replace the three bounds the loop held by construction before them, a change-notice retry's, THE TRANSMIT's (`CTRL_LOOP_TX_MS`) and SRP's (`CTRL_LOOP_SRP_MS`), each now a row by every source (THE TRANSMIT's at 240 ms less the armed join time and `T_egress`, 49 ms at 19 cs: #894's contingent ruling and [the egress ruling](https://github.com/kebag-logic/milan-fpga/issues/894#issuecomment-6867990126), item 1). The three bullets below record the loop before them.
- **A change-notice retry** was taken only in a pass that took no input and dispatched no centisecond, after an aged step or an aged build, or, once held 4 ms past its time, in a pass of its own (THE RETRY in `ctrl_loop.h`), so no pass of a burst held one. Before THE TIERS a notice whose port answered was committed within 18 ms of the answer under any input, inside its 20 ms (`aecp.h`): 12.30 to 13.51 ms at both points under input that left no pass empty ([above](#the-retrys-age-limit-the-transmit-the-ticks-cap-and-every-pass-class)). Under them the first queued notice is a tier row: 14.72 ms within 20 at 1x1/1if, and 21.11 ms at 8x8/2if, stated 22 and reported, at this head (14.66 and 20.93 at #894's; [the table above](#the-queued-notices-at-stated-costs-and-the-first-notice)). Each notice owed ahead of it costs it its own round and the pass that sends it.
- **SRP's MRPDU build was a pass class of its own** (THE TRANSMIT in `ctrl_loop.h`), taken only in a pass that took no record, at most one event and no centisecond, or once held past its age in a pass of its own, within `CTRL_LOOP_TX_MS`, 44 ms before THE TIERS, so every participant's MRPDU was sent within the 200 ms JoinTime (under THE TIERS the tx row, 34.00 ms within 49 at 1x1/1if and 104.25 at two interfaces at this head, which `CTRL_LOOP_TX_MS` states as 34 and 105 ms; 33.38 ms, 34 and 99 at #894's head). A pass that dispatches a centisecond takes one record of a channel (THE TICK's cap).
- **SRP's 18 ms, `CTRL_LOOP_SRP_MS` (removed under THE TIERS), was THE SHARE's nine passes, and the composed burst's 32 SRP records at 8x8/2if took sixteen:** that row fitted by the measured cost of its passes, which held no build except in a pass that took no record at all, not by the constants ([above](#the-retrys-age-limit-the-transmit-the-ticks-cap-and-every-pass-class)).
- **The margins in round 30's measurements** (round 30's legs, every group of arm A and of the `answering-every-port` arm, on the image that merged `dev-soft-core` `0fb66211`): arm A's least AECP-record margins in its windows opened at the age limit above, 8.162 ms at 8x8/2if and 9.992 ms at 1x1/1if; on the share, the heaviest work pass is 183,244 cycles at 8x8/2if (`notice-burst-2`, the `answering-every-port` arm), 16,756 under it, and 166,127 at 1x1/1if (`notice-every-6`, the same arm), 33,873 under (round 29's image: 186,522 and 168,216; round 28's: 192,237 and 160,618). Round 26's image gave 193,609 cycles at 8x8/2if, 99 cycles short of the 6,490 the round 16 ruling asks of every pass class ([issuecomment-6634982529](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6634982529), item 2): the margin there moves with the image, so the round 28 ruling (item 3) defers it to the 8x8/2if flip under #890, whose owner decision of 2026-11-11 sets that point's flip ceiling to 0.75; 1x1/1if keeps it. The classes at the struct-ends layout were not measured again. A change that grows the hot code ahead of SRP's drain, or adds fields to the loop's or a module's structs, must measure them again.
- **The base of a pass's polls has 3 % left at 8x8/1if** (#1180). It is 33,939 CPU cycles in `srp-register-burst` with the global pointer set, 33,808 before, of the 35,000 its stated 350 us hold. The next change that moves the firmware's code measures this figure first.
- The platform image's four hot-list entries that name the size fixture's callbacks place nothing there, and its own callbacks are not on the list.
- **The long-window load is within its 0.80 ceiling at each held point** (#1315): at this head 0.534 at 1x1/1if, 0.785 at 8x8/1if and 0.803 at 8x8/2if at the pin, and 0.531, 0.745 and 0.762 in the column with tsn-c-stack #32. 32x32/2if is reported, not held: the more-compute image, #872, 1.711 with #32 (2.202 at the pin), 2.44x the compute for 0.70. At #898's merge `cb96336d`, under the ceiling of 0.70 then in force, 8x8/2if was over it, 0.798 at the pin and 0.756 with #32, and 1x1/1if within it, 0.519 and 0.516 (0.517 and 0.514 at #901's merge `70f4056f`, before GET_AS_PATH's restatements, [below](#get_as_path-on-srps-talker-declarations-897); 0.517 and 0.513 at 1x1/1if before #895's merge of #894's SET_CONFIGURATION cut, 0.796, 0.754, 0.515 and 0.511 before its merge of #894's edit cut, and 0.792, 0.752, 0.513 and 0.509 before SRP's Talker declarations' merge with the tiers), which the load gate holds for merge in both columns (the round 27 ruling, item 4; the round 28 ruling, item 1). 32x32/2if was then 1.684 with #32 (2.175 at the pin), 2.41x the compute for 0.70 (1.660, 2.151 and 2.37x at round 30) ([above](#the-long-window-load)). SRP's retained retry is bounded by its source, at most once a centisecond and only once the pool or an attribute changed, AECP's owed frame is charged by what each source sends, and a notice is built once and addressed per recipient. Decision D's tier bounds bind each point's flip and the flip check holds them: at 1x1/1if, before #894's tiers, R4 by every source was 74.83 ms against tier 1's 20 ms, a finding for the flip and #894's, and R5, R6 and the queued notices fit; under the tiers every 1x1/1if row holds by every source at the slice rule's 950 us, the last queued notice's bound at its row's 130 ms, R4 13.26 ms, on the SRP cut's head with its notice path restated ([above](#the-notice-path-restated-on-the-srp-cut-665)); at the slice rule's 900 us and 140 ms before it, R4 13.40 ms (13.25 at #901's merge) ([THE TIERS](#the-tiers), [the bound and the slice](#the-bound-and-the-slice-at-140-ms-895)); at 8x8/2if every solved row and the first queued notice miss, with #890 and #894 ([above](#the-long-window-load)).
- The routed split image is lane S9's. [Section 14](#14-the-32x32-estimate) carries these figures to Mark II's shape.

## 14. The 32x32 estimate

Mark II's shape is 32x32: 16x16 logical streams, each redundant on both networks, on one TDM8 bus ([owner, 2026-10-31](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545621753)).
The rows' table below is a derivation from this branch's measurements at 1x1/1if and 8x8/2if, marked as an estimate, against T_svc = 20 ms and each family's ceiling. The per-item costs are measured on a 32x32/2if simulation shape (#859); the one-CPU table is measured; the gPTP share is an assumption, labelled as one.

### The estimate

Each row's 8x8/2if measurement, with the CPU on `sys` at 100 MHz, is carried to 64 streams three ways, and the rings and buckets stay the contract's, so a window holds the same records:

- **U** is the assigned derivation: four times the 8x8/2if figure, every cycle taken to grow with the streams.
- **L** is the measured growth: the line through 1x1/1if (2 streams) and 8x8/2if (16), to 64.
- **S** is the streams' own growth: the 8x8/2if figure plus the slope from 1x1/1if to 8x8/1if, which holds the interfaces at one. Its slope uses arm A at both ends, since the 8x8/1if point ran in arm A only: section 13's arm A 1x1/1if figures (the last AECP record's 10.01 ms), not the 1x1/1if column below, which is the worst of the arms. The 8x8/1if point is a labelled scratch arm, not on this branch.

Worst of the arms measured at this head (2026-11-05, the code head `65a56d02`), over the four backlog windows, ms, over the bound in bold with the excess (estimates in the last three columns):

| Row | Bound, ms | 1x1/1if | 8x8/1if | 8x8/2if | U: 4 x 8x8/2if | L: the line, 1x1/1if to 8x8/2if | S: the streams alone |
|---|---:|---:|---:|---:|---:|---:|---:|
| ACMP record, first | 20 | 0.82 | 1.18 | 1.35 | 5.4 | 3.1 | 2.6 |
| ADP record, first | 20 | 0.86 | 1.22 | 1.39 | 5.6 | 3.2 | 2.6 |
| MAAP record, first | 20 | 0.84 | 1.21 | 1.37 | 5.5 | 3.2 | 2.6 |
| AECP record, first | 20 | 0.86 | 1.22 | 1.38 | 5.5 | 3.2 | 2.6 |
| SRP record, first | 18 | 3.05 | 4.76 | 5.49 | **21.9** (+3.9) | 13.8 | 11.4 |
| ACMP record, last | 20 | 5.19 | 7.81 | 8.90 | **35.6** (+15.6) | **21.6** (+1.6) | 18.0 |
| ADP record, last | 20 | 3.70 | 5.66 | 6.77 | **27.1** (+7.1) | 17.3 | 13.6 |
| MAAP record, last | 20 | 3.74 | 4.89 | 5.49 | **21.9** (+1.9) | 11.5 | 9.8 |
| AECP record, last | 20 | 10.27 | 13.17 | 15.28 | **61.1** (+41.1) | **32.5** (+12.5) | **26.1** (+6.1) |
| SRP record, last | 18 | 10.81 | 14.93 | 16.45 | **65.8** (+47.8) | **35.8** (+17.8) | **30.6** (+12.6) |
| An ACMP command behind a full ACMP ring | 20 | 3.78 | 5.88 | 7.11 | **28.4** (+8.4) | 18.5 | 14.3 |
| An ENTITY_AVAILABLE behind a full ADP ring | 20 | 2.94 | 3.82 | 5.49 | **22.0** (+2.0) | 14.2 | 8.5 |
| An event behind 15 others | 20 | 0.97 | 1.33 | 1.51 | 6.0 | 3.4 | 2.8 |
| The longest work pass | 2 | 1.14 | 1.59 | 1.85 | **7.4** (+5.4) | **4.3** (+2.3) | **3.4** (+1.4) |

The rows that would not fit, and by how much:

- **AECP record, last, under S, L and U:** over by 6.1, 12.5 and 41.1 ms.
- **SRP record, last, under S, L and U:** over by 12.6, 17.8 and 47.8 ms.
- **The longest work pass, under S, L and U:** 3.4, 4.3 and 7.4 ms, over the 2.0 ms share by 1.4, 2.3 and 5.4 ms.
- **ACMP record, last, under L and U:** over by 1.6 and 15.6 ms.
- **Under U alone:** SRP record, first by 3.9 ms, ADP record, last by 7.1 ms, MAAP record, last by 1.9 ms, an ACMP command behind a full ACMP ring by 8.4 ms, an ENTITY_AVAILABLE behind a full ADP ring by 2.0 ms.

So the last AECP and SRP records and the per-pass share miss whichever way the growth is read, the last ACMP record under two of the three readings, and the rest of U's misses depend on how much of each row grows with the streams.
Against `5e2651d5`'s estimate the longest pass is lower (1.85 ms at 8x8/2if against 1.99) and the other channels' last records are later (ACMP 8.90 ms against 8.54, ADP 6.77 against 6.07): THE TICK's cap gives a pass that dispatches a centisecond one record of a channel ([section 13](#the-retrys-age-limit-the-transmit-the-ticks-cap-and-every-pass-class)), so those records wait a pass more for each such pass.
The last SRP record waits for its channel's 32 records at two a pass, so its row is about sixteen passes, and every pass carries the polls' per-stream cost: an idle pass takes about 8,700 CPU cycles at 1x1/1if and 15,400 at 8x8/2if, where the loop calls THE TRANSMIT's and THE RETRY's clients in every pass that takes nothing (the commonest shortest pass of the four backlog windows' idle runs, arm A).
The derivation has limits a measurement would not: 8x8/2if already holds its streams per interface, so a 32x32 interface holds twice its streams where the entity holds four times, which makes U an upper reading for the per-interface work (SRP); nothing here knows the cost of 64-stream tables that were never linked, and the Block RAM they need binds first ([the area plan](MARK_II_AREA_PLAN.md)).

### The costs at 32x32/2if, measured

The round 22 model carried each cost to 32x32/2if by L, the line through 1x1/1if and 8x8/2if. The round 24 ruling asks for measured costs ([issuecomment-6734415848](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6734415848), item 3).
Lane S15 (#859) built a 32x32/2if simulation shape: 32 talker and 32 listener streams on two interfaces, no saved state, run by this harness's `--point 32x32`. S15's own harness runs `dev-soft-core`'s firmware and grades rows and passes; it carries neither `poll_grade.py` nor the traced handlers that cut a pass into its items.
So each cost here is this branch's image at `a30c9986` on S15's shape, the shape merged with this branch's harness in a scratch clone and traced as at the other two points (arm A's groups, every save group owed to #823 there, and the `answering-every-port` arm). The other two columns are `a30c9986`'s, at 1x1/1if and 8x8/2if, arm A's groups but the save groups and the `answering-every-port` arm; for the records, the events and a centisecond's consumers the load gate states the larger of these, round 21's measurement over every group of arm A and the same groups' measurement on the image whose SRP retry is bounded by its source (the round 25 ruling, item 1), and at 32x32/2if the larger of this table's and that image's. Its second column, with tsn-c-stack #32, is [section 13](#the-long-window-load)'s.
Each figure is the most measured plus 5 %, rounded up to 5 us, at sys, 100 MHz. L's error is its projection less the measured cost, over the measured cost:

| Cost | 1x1/1if, us | 8x8/2if, us | 32x32/2if measured, us | L at 32x32/2if, us | L error | 8x8/2if over 1x1/1if | 32x32/2if over 1x1/1if |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| the polls' base (`base`) | 150 | 290 | 590 | 770 | +31% | 1.93 | 3.93 |
| a pass given whole to a build of both MRPDUs (`build`) | 895 | 1,990 | 10,810 | 5,744 | -47% | 2.22 | 12.08 |
| a pass given whole to a build of one (`build_one`) | 400 | 1,025 | 7,485 | 3,168 | -58% | 2.56 | 18.71 |
| a centisecond's consumers (`centisecond`) | 125 | 380 | 950 | 1,254 | +32% | 3.04 | 7.60 |
| ACMP's timer slot (TMR_NO_RESP) (`event.ACMP`) | 180 | 340 | 845 | 889 | +5% | 1.89 | 4.69 |
| ADP's timer slot (`event.ADP`) | 105 | 105 | 100 | 105 | +5% | 1.00 | 0.95 |
| AECP's timer slot (`event.AECP`) | 60 | 95 | 55 | 215 | +291% | 1.58 | 0.92 |
| a grandmaster event (`event.GM`) | 35 | 320 | 25 | 1,297 | +5089% | 9.14 | 0.71 |
| a LINK event (`event.LINK`) | 155 | 340 | 1,560 | 974 | -38% | 2.19 | 10.06 |
| MAAP's timer slot (`event.MAAP`) | 160 | 215 | 295 | 404 | +37% | 1.34 | 1.84 |
| a TICK event (`event.TICK`) | 40 | 30 | 30 | -4 | -114% | 0.75 | 0.75 |
| a pass's events, none taken (`events_none`) | 25 | 25 | 20 | 25 | +25% | 1.00 | 0.80 |
| ACMP's owed frame (`item.acmp`) | 65 | 175 | 665 | 552 | -17% | 2.69 | 10.23 |
| AECP's owed frame (`item.aecp`) | 225 | 340 | 345 | 734 | +113% | 1.51 | 1.53 |
| an interface's rebuild (`item.rebuild`) | 295 | 635 | 3,300 | 1,801 | -45% | 2.15 | 11.19 |
| lwSRP's reclaim (`item.reclaim`) | 25 | 40 | 100 | 91 | -9% | 1.60 | 4.00 |
| a registrar's walk (`item.walk`) | 20 | 50 | 135 | 153 | +13% | 2.50 | 6.75 |
| an interface's withdrawal (`item.withdraw`) | 90 | 245 | 1,385 | 776 | -44% | 2.72 | 15.39 |
| an ACMP record (`record.acmp`) | 280 | 435 | 980 | 966 | -1% | 1.55 | 3.50 |
| an ADP record (`record.adp`) | 105 | 235 | 735 | 681 | -7% | 2.24 | 7.00 |
| an AECP record (`record.aecp`) | 205 | 260 | 205 | 449 | +119% | 1.27 | 1.00 |
| a MAAP record (`record.maap`) | 85 | 120 | 205 | 240 | +17% | 1.41 | 2.41 |
| an SRP record (`record.srp`) | 245 | 390 | 860 | 887 | +3% | 1.59 | 3.51 |

L is within 10 % for the SRP, ACMP and ADP records, ACMP's and ADP's timer slots and lwSRP's reclaim, and off by more elsewhere. It under-projects every cost that walks every attribute: the builds by about half, a link change's withdrawal and rebuild by 45 %. AECP's record and its owed frame do not grow from 8x8/2if to 32x32/2if (260 to 205 us, 340 to 345 us), so L, which carries their growth from 1x1/1if on, over-projects them by about double.
No group stages a retained record's retry or an owed MRPDU at any point, so those two have no measured line here either. The load counts them at an SRP record's cost and at a build of one's (`load_grade.py`).
Grown more than 25 % from 1x1/1if to 8x8/2if: every record, each of ACMP's, MAAP's and AECP's timer slots, a centisecond's consumers, the polls' base, a grandmaster event, a LINK event, the builds and every heavy item of the polls. Not grown: ADP's timer slot, a TICK and a pass's events with none taken. The builds, the withdrawal, the rebuild and the walk grow with the attributes an interface declares or registers. The ACMP and ADP records, ACMP's slot and its owed frame grow with the sinks: the ACMP core walks every sink after every entry. The SRP record grows with the attributes its MRPDU carries and its participants hold.

### One CPU, measured

The owner's lever order names one CPU, no second hart, as lever 4 ([#640](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545540394)).
As built, the split placement has one hart already: `MilanSoC` gives its only CPU, `cpu_count` 1, the split options under `--ctrl-mailbox`, and the harness measures that one hart with the protocol firmware, its boot path and the saved-state store on it.
So the estimate's 3,948 LUTs of split CPU are added to an image that still counts the all-fabric CPU's 3,249, and lever 4's saving removes a second hart the code does not build.
What the lever can still ask is whether the firmware fits the SoC core as it ships: cacheless, without the split CPU's caches or RV32M.
Measured on `sys` at 100 MHz at `c954b8a9`, before THE STEP, the four backlog groups, arm A, the image rebuilt for each CPU (bold over the bound; the cacheless RV32I arm is a labelled scratch arm, not on this branch):

| Row | Bound, ms | Split CPU, 1x1 | Cacheless RV32IM, 1x1 | Cacheless RV32I, 1x1 | Split CPU, 8x8 | Cacheless RV32IM, 8x8 | Cacheless RV32I, 8x8 |
|---|---:|---:|---:|---:|---:|---:|---:|
| ACMP record, first | 20 | 0.75 | 1.56 | 1.58 | 1.30 | 2.90 | 2.93 |
| ADP record, first | 20 | 0.79 | 1.60 | 1.62 | 1.34 | 2.94 | 2.98 |
| MAAP record, first | 20 | 0.77 | 1.58 | 1.60 | 1.33 | 2.92 | 2.96 |
| AECP record, first | 20 | 0.78 | 1.59 | 1.61 | 1.34 | 2.93 | 2.97 |
| SRP record, first | 18 | 2.79 | 5.44 | 5.63 | 5.35 | 11.37 | 11.72 |
| ACMP record, last | 20 | 5.16 | 9.98 | 10.45 | 7.76 | 16.08 | 16.09 |
| ADP record, last | 20 | 3.65 | 7.14 | 7.78 | 5.81 | 11.70 | 11.77 |
| MAAP record, last | 20 | 3.68 | 7.18 | 7.81 | 5.80 | 11.71 | 11.75 |
| AECP record, last | 20 | 9.67 | 17.34 | 19.76 | 14.41 | **26.83** | **28.51** |
| SRP record, last | 18 | 9.95 | 17.98 | **21.63** | 15.88 | **30.26** | **34.52** |
| An ACMP command behind a full ACMP ring | 20 | 3.45 | 6.87 | 7.06 | 6.51 | 14.29 | 14.42 |
| An ENTITY_AVAILABLE behind a full ADP ring | 20 | 2.73 | 5.50 | 5.94 | 3.53 | 8.75 | 7.78 |
| An event behind 15 others | 20 | 0.88 | 1.82 | 1.84 | 1.44 | 3.16 | 3.20 |
| Passes over the 2.0 ms share, longest ms | 2 | 0 of 1277, 1.07 | **3 of 1267, 2.14** | **3 of 1270, 2.35** | 0 of 1319, 1.97 | **62 of 1314, 3.61** | **64 of 1315, 3.85** |

The cacheless core does not fit 8x8: the last AECP and SRP records miss, and about 60 passes a run are over the share.
At 1x1 the RV32IM arm fits every row, the last SRP record by 0.02 ms, with three passes over the share; RV32I misses the last SRP record too.
Against those, the split CPU on `sys` costs 5 tiles of Block RAM (9.5 against 4.5) and about 300 LUTs (3,543 against 3,249) more than the shipping core, and at the head that measured these arms its image planned 56.5 tiles where RV32I's planned 57.0; at this head it plans 57.0 ([section 5](#5-fit)).
The quiet work load, work-pass cycles over elapsed cycles from `settled` to `composed`, is 1.14 % at 1x1/1if and 2.80 % at 8x8/2if on the split CPU, 6.22 % and 6.55 % on the two cacheless arms at 8x8/2if: load is not what binds, the burst is.
The estimate carries that quiet load to 5.9 to 11.2 % at 32x32.

### gPTP's share, an assumption

The move of gPTP to firmware (step F6 here) waits for measurements (#884).

The protocol processor goes at the switch-over and gPTP moves to firmware at lane F6 ([owner, 2026-10-31](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6545457321)); the fabric keeps the timestamps on both ports.
None of this is measured, because no gPTP firmware is linked here.
The assumption, from Milan v1.2's intervals (Sync 125 ms, Announce and Pdelay 1 s) and the message set of IEEE 802.1AS-2011 with its Corrigenda 1 and 2:

| Quantity | Assumed | Basis |
|---|---:|---|
| Frames a second | 46 | 23 a port, two ports: Sync and Follow_Up 16, Announce 1, Pdelay 6 (requester and responder) |
| Servo runs a second | 16 | One per Sync, each port |
| CPU cycles a frame or servo run | 40,000 (20,000 to 100,000) | About twice a measured ACMP record; the surveyed stack [uses soft double math](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6551164172) |
| Sustained load | 2.48 % (1.24 to 6.2) | 62 units a second, a frame or a servo run each, x 40,000 cycles at 100 MHz |

Each unit, a frame or a servo run, is 0.4 ms at 40,000 cycles (0.2 to 1.0 ms over the range).
What that adds, from the same units (2026-11-02; the round before gave 1.6 ms on a row and 0.8 ms on a pass, from the frames alone):

| Addition | Units | ms | Mean or bound | Basis |
|---|---:|---:|---|---|
| To a row, mean | 1.1 | 0.45 (0.22 to 1.1) | Mean | 62 units a second over the row's bound, 18 ms for SRP |
| To a row, bound | 20 | 8.0 (4.0 to 20.0) | Bound | All that can fall in one 18 ms: on each port one Sync, its Follow_Up and the servo run they start (Sync is 125 ms), one Announce, and one Pdelay exchange each way, three frames each (Pdelay is 1 s) |
| To a pass, bound | 4 | 1.6 (0.8 to 4.0) | Bound | Two records a channel a pass (`CTRL_LOOP_RX_PER_PASS`), each a Follow_Up starting its servo run |

At 8x8/2if the last SRP record takes 17.77 ms against 18 at its worst, in a save's verify window opened one short of the age limit, arm A ([section 13](#the-retrys-age-limit-the-transmit-the-ticks-cap-and-every-pass-class)): the mean, 0.45 ms, puts it 0.21 ms over, and the bottom of its range, 0.22 ms, leaves it 0.01 ms under; the top, 62 x 0.018 x 1.0 ms = 1.116 ms, puts it 0.88 ms over, and the bound 7.77 ms over. At `5e2651d5`, 17.90 ms, the mean put it 0.35 ms over.
The longest pass, 1.90 ms, takes 3.50 ms under the pass's bound, 1.50 ms over the 2.0 ms share; so gPTP's records, when F6 links them, need their own room in the pass, which these figures do not give them.
So the sustained share is small, and the bursts are what it touches: the longest 32x32 pass becomes 5.0 ms under S and 9.0 ms under U.
A Pdelay response waits for the pass running when its request arrives, then its own, and Milan v1.2 4.2.6.2.6 allows 15 ms of turnaround: 10.0 ms under S fits, 18.0 ms under U does not.

**What would measure it:** F6's stack linked into this harness's image behind the HAL, the mailbox channel it takes in the contract, and a stimulus of these frames on both ports at their intervals, graded here for each frame's cost, the servo's, the pass and the Pdelay turnaround, at 8x8/2if first and at 32x32 when that shape exists.

### What the estimate leaves to the owner

These are not decided here.

- **The last AECP and SRP records and the per-pass share at 32x32.** The levers are the rings and buckets the contract admits, the two records a pass of the owner's D4(b), the 2.0 ms share itself, and the firmware's per-stream polls; which of them is the owner's.
- **Which CPU lever 4 means.** The split placement already has one hart. The cacheless core would save about 300 LUTs and 5 tiles, and does not fit 8x8.
- **The CPU clock past 100 MHz, or a second hart,** if the firmware's levers do not close 32x32. Each runs against the area target.
