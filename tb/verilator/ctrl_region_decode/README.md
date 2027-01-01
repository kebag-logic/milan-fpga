<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# Region-decode simulation (#791)

This simulation runs the split CPU the split SoC generates and probes the edges of its two control regions, `rom` and `sram`.
It is [#791](https://github.com/kebag-logic/milan-fpga/issues/791)'s test.
Each probe fetches or loads at the last word of a region, at each seam between the region's decode pieces, and one word past the region's end.
The run also reads the CPU netlist's own fetch, load and cache decode at every 32-bit address against the SoC's regions (`decode.py`).
The fix it tests is in the [split control memory](../../../docs/design/SPLIT_CONTROL_MEMORY.md#the-cpus-region-decode).

## Contents

- **[Run](#run)** -- The prerequisites, the command, the regrade and the self-test.
- **[The SoC and the probe](#the-soc-and-the-probe)** -- What is the shipping split SoC's, the three things that differ, and what the probe does.
- **[What is graded](#what-is-graded)** -- Each named check, the static decode check, and the planted decodes and edited logs with the checks each must fail.
- **[Limits](#limits)** -- What this simulation does not show.

## Run

Use the [CPU budget harness's prerequisites](../ctrl_service_budget/README.md#run-and-reproduce): the product LiteX tree, the pinned RV32 SDK, Verilator, and the offline CPU generator (`COURSIER_MODE=offline`, `SBT_OPTS=-Dsbt.offline=true`).
LiteX's simulation export also needs the tapcfg data, which [`platform_image_pins.txt`](../../../sw/litex/platform_image_pins.txt) pins.
Keep the build directory outside the checkout:

```sh
python3 -B tb/verilator/ctrl_region_decode/run.py --build-dir /tmp/region-decode
python3 -B tb/verilator/ctrl_region_decode/run.py --build-dir /tmp/region-decode --regrade
python3 -B tb/verilator/ctrl_region_decode/run.py --build-dir /tmp/region-decode-single-mask --mutant single-mask
python3 -B tb/verilator/ctrl_region_decode/run.py --build-dir /tmp/region-decode-self --self-test
python3 tb/verilator/ctrl_region_decode/decode.py "$NETLIST" "$REGIONS"
```

The run links the probe image, exports the test SoC, builds its native model, runs it, and saves its exit status beside its log (`sim.status`).
`--regrade` grades the log and the status a run left in the build directory.
`--mutant` builds one planted decode instead of the shipping one.
`--self-test` builds the shipping decode and the three planted decodes, each in its own directory under `--build-dir`.
The shipping decode must pass every check, and each planted decode must fail exactly the checks named for it, in a run that reached its end word.
It then grades edited copies of the shipping run's log, with no further build, and requires the same of each.
It reads three edited copies of that run's netlist, two of which `decode.py` must refuse.
Last, it exports the test SoC with the flash window cached and executable, which the export must refuse.
`decode.py` reads one netlist against one region list (a `soc.json`'s `memory_regions` followed by its `cpu_devices`), with no build.
Exit 0 is a pass, 1 a finding and 2 a refusal.
The directory has no Makefile, for the CPU budget harness's reason: the serial sweep discovers every Makefile, and registering a suite is a CI change.
The `elaborate` workflow runs it without `--self-test`, as [`test_ctrl_region_decode.py`](../../../sw/litex/test_ctrl_region_decode.py) in the LiteX aggregate (#1230).

## The SoC and the probe

[`region_soc.py`](region_soc.py) builds its SoC from the [CPU budget harness's](../ctrl_service_budget/split_soc.py) parts, imported read only.
It uses MilanSoC's own VexiiRiscv path with the DMA port and the split placement's instruction cache, the CPU at the Milan clock and the bus at the system clock.
Its firmware memory is `milan_soc.add_ctrl_memory`, which hands the generator the split regions as their pieces.
The split SoC's other CPU-visible regions are slaves that answer `err`.
They sit at the shipping split SoC's places, in its order: the flash window where LiteX's allocator puts it, then the control host interface window, the one slave `milan_soc.map_ctrl_chi` maps over the Milan CSR window and the mailbox ([#1097](https://github.com/kebag-logic/milan-fpga/issues/1097)).
The flash window is read-only and uncached, by the shipping SoC's own rule (`milan_soc.ctrl_uncached_flash`), and the export refuses any other.
So the generator is handed the region list of a split SoC without DDR3, as the Arty's split image is built.
Before #1097 the list named the CSR window and the mailbox apart, and then its single-mask netlist matched, line for line apart from its name, the CPU netlist of the split image that would not boot on the Arty ([#878](https://github.com/kebag-logic/milan-fpga/issues/878)), and its cover netlist was that bring-up's booting diagnostic's own.
The AX7101 split export also builds DDR3, so its CPU also has `main_ram` on its memory bus; `decode.py` reads that netlist on its own.

Three things differ from the shipping SoC, the first two so that the test reads the CPU's decode and nothing else:

- the plan gives each region banks that fill its whole power-of-two window: its decode pieces, then the window's rest. So the region's last word is memory, and so is the word past its end, which the SoC's bus decodes to the same slave. Only the CPU's own decode can refuse that access. The shipping plan populates only the image's need and answers `err` past it; [`test_ctrl_memory.py`](../../../sw/litex/test_ctrl_memory.py) grades that hole;
- the devices the firmware drives are absent: the probe uses `rom`, `sram` and the CPU's own CLINT;
- the CPU runs at the Milan clock, 50 MHz, and the bus at 100 MHz. With a clock of its own it has no fetch port on `rom` ([#1409](../ctrl_fetch_port/README.md)), so its fetches of `rom` stay on the bus. The shipping CPU runs at the bus clock, and so does the CPU budget harness's, which refuses any other.

[`probe.S`](probe.S) runs the table `run.py` writes (`probe_data.S`), one probe at a time, in machine mode.
Every word probed inside a region is `ret`: `rom`'s are in the image, and the probe stores `sram`'s first.
A fetch calls its address; a load reads it.
Before each probe the program stores the probe's table address to `sram`'s first word, which divides the log into one segment per probe.
A trap of any cause stores `mcause`, `mtval` and `mepc`, then resumes after the probe, so every probe runs.

The CPU has a data cache of 128 sets of one 64-byte line (`milan_soc.CTRL_LSU_L1`), so a load reaches memory only when its line is not cached.
The probed lines need no flush: they and the report word's line fall into two sets, the first and the last, and displace one another, so each graded load inside `rom` or `sram` refills its line.
A load the cache answers by itself fails its check, so a cache shape or a probe order that makes a graded load hit shows as a finding.

[`sim_main.cpp`](sim_main.cpp) drives only the clocks, the reset and the idle UART.
At each rising edge of the CPU's clock it prints the committed PC, each trap and its cause, each fetch command on the CPU's bus (an instruction-cache refill), each committed store, each data-cache refill command and the words that answer it, and each uncached data command.

## What is graded

[`run.py`](run.py) grades, for `rom` (0 to 0x3_8000) and `sram` (0x1000_0000 to 0x1003_8000):

| Check | Requires |
|---|---|
| a load at its last word reads its word from memory | the data cache refills its line, the word answers without `err` and is `ret`, the load returns it, and no trap |
| a fetch at its last word executes it | the word commits, and no trap |
| a load at each seam of its decode pieces | the same, at 0x1_fffc, 0x2_0000, 0x2_fffc and 0x3_0000 from the origin |
| a fetch at each seam of its decode pieces | the same, at those four words |
| a load one word past its end | a load access fault, cause 5, whose `mtval` is that address, and neither a refill of its line nor an uncached command for it on the bus |
| a fetch one word past its end | an instruction access fault, cause 1, whose `mtval` and `mepc` are that address, and no fetch command for its line on the bus |

One probe more loads the low word of the CLINT's time, 0xf001_bff8.
It must be one uncached read on the CPU's bus, with no refill and no trap, and the address must lie in a device the SoC gives the CPU.
No other probe of a shipping run passes the data cache by, so this one shows that the testbench sees an uncached command at all.

It also requires the probe to run every probe and store its end word, with the model's exit status 0.

**DECODE.** [`decode.py`](decode.py) reads the netlist's fault terms: `FetchL1Plugin_logic_ctrl_pmaPort_rsp_fault` for a fetch, and two for a word load.
`LsuPlugin_logic_onPma_cached_rsp_fault` decides what the data cache may refill, and `LsuPlugin_logic_onPma_io_rsp_fault` what may pass the cache by.
Both read the same address and a load traps only when both fault, so the load decode admits what either admits.
The uncached term admits every readable region, so that decode misses a cached term that admits a device or leaves out part of `rom` or `sram`; the cache decode reads the cached term alone.
It reads every assign they use, inlined.
The address appears only masked by constants, so each term reads only those mask bits; a region's membership reads only the bits from the lowest set bit of `origin | size` up.
Evaluating every combination of the union of those bits decides each term at all 2^32 addresses.
The fetch term must admit exactly the regions with `x` in their mode, the load terms exactly the regions with `r`, the CPU's own CLINT and PLIC included, and the cached term exactly those with `c`, which are `rom` and `sram`.
Stores are not graded.

**Planted decodes.** Each must fail exactly these checks:

| Mutant | What the generator is handed | Must fail |
|---|---|---|
| `single-mask` | the whole regions (`split_soc.CpuPatches` `as-built`), the decode of #791 | `rom`'s seam load and seam fetch (0x1_fffc and 0x2_fffc have bit 15 set), DECODE fetch, DECODE load and DECODE cache |
| `cover` | each region at its power-of-two cover, the boot harness's old workaround | the four past-the-end checks, DECODE fetch, DECODE load and DECODE cache |
| `device-cached` | the control host interface window as a cached region | DECODE cache |

Under `single-mask`, `rom`'s last word, 0x3_7ffc, has bit 15 clear and is admitted.
The netlist's `sram` terms are exact, as `decode.py` shows.

**Edited logs.** Each is the shipping run's log with one change, and must fail exactly these checks:

| Edit | What the log then says | Must fail |
|---|---|---|
| `no-refill` | no data-cache refill, as when the cache answers | the four in-region load checks |
| `refill-err` | every refilled word with `err` | the four in-region load checks |
| `refill-word` | every refilled word another | the four in-region load checks |
| `returned-word` | every load returns another word | the four in-region load checks |
| `no-store` | the store of `sram`'s last word never committed | `sram`'s last load |
| `refill-past-end` | a refill of the line past each region's end | the two past-the-end load checks |
| `uncached-past-end` | an uncached load of the word past each region's end | the two past-the-end load checks |
| `no-uncached` | no uncached command | the CLINT's load |

**Edited netlists.** Each is the shipping run's netlist, its cached term changed so that the cache may hold the first 64 KiB of the control host interface window, with the mask 0xffff_0000 written as a complement:

| Edit | The mask | `decode.py` must |
|---|---|---|
| `narrow-complement` | `~16'hffff` | refuse it: Verilog widens the 16 bits to the address's 32 before it complements them, and `decode.py` does not |
| `narrow-signal` | `~planted_mask`, a 16-bit signal of ones | refuse it, for the same reason |
| `wide-complement` | `~32'h0000ffff` | fail DECODE cache, and no other |

## Limits

- The test SoC's banks are not the shipping plan's: the CPU's decode is generated from the region list and does not depend on them.
- Stores, and transfers other than a word, are not graded.
- A load check reads the `err` of the word it loads, not of the rest of its line.
- No firmware of the product runs here; the [split boot simulation](../ctrl_split_boot/README.md) boots it on a CPU generated from the same `rom` and `sram` pieces (its region list places the mailbox where the boot SoC does).
