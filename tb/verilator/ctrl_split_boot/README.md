<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# Split boot simulation (#665 S3)

This simulation boots the split placement's platform image on the split CPU, from reset to its ready line.
It then compares the boot's CSR writes with `milan_baremetal.c`'s and answers the release grader's commands on the UART.
Its contract is S3's acceptance on [#665](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6493622258): a LiteX simulation boots the split SoC to the ready state, the UART banner and graded commands answer, and a register-write trace shows the CSR initialisation writes exactly what `milan_baremetal` writes for the same shape.

## Contents

- **[Run](#run)** -- The prerequisites, the command, and the regrade.
- **[The SoC and the testbench](#the-soc-and-the-testbench)** -- What is the CPU budget harness's, what this simulation adds, and what the testbench answers.
- **[The product's glue](#the-products-glue)** -- The same boot with the mailbox and the CSR window behind the soft-core SoC's control host interface window, and its figures.
- **[What is graded](#what-is-graded)** -- The model's own verdict, the boot, the trace, each UART duty, the smoke grader's own checks, and the controls of each.
- **[Results](#results)** -- The two shapes' boot times, traces and UART duties, and the grader's verdicts.
- **[A gate at every sync](#a-gate-at-every-sync)** -- The boot at both points before any leg at every sync, and why.
- **[The platform image against the ledger](#the-platform-image-against-the-ledger)** -- The platform image linked at every point and graded against the memory ledger, and its planted ledgers.
- **[Limits](#limits)** -- What a simulation without the datapath cannot show.

## Run

Use the [CPU budget harness's prerequisites](../ctrl_service_budget/README.md#run-and-reproduce): the product LiteX tree, the pinned RV32 SDK, Verilator, and the offline CPU generator (`COURSIER_MODE=offline`, `SBT_OPTS=-Dsbt.offline=true`).
Keep the build directory outside the checkout:

```sh
python3 -B tb/verilator/ctrl_split_boot/run.py --build-dir /tmp/split-boot-1x1
python3 -B tb/verilator/ctrl_split_boot/run.py --build-dir /tmp/split-boot-8x8 --shape endstation_ax7101_8x8
python3 -B tb/verilator/ctrl_split_boot/run.py --build-dir /tmp/split-boot-1x1 --regrade
python3 -B tb/verilator/ctrl_split_boot/run.py --build-dir /tmp/split-boot-1x1 --placement-controls
python3 -B tb/verilator/ctrl_split_boot/run.py --build-dir /tmp/split-boot-native --native-controls
python3 -B tb/verilator/ctrl_split_boot/run.py --build-dir /tmp/split-boot-plants --self-test
python3 -B tb/verilator/ctrl_split_boot/run.py --build-dir /tmp/split-boot-product --glue product
```

The run generates the shape's flash map with `ctrl_service_budget/build.flash_map` from the split SoC export.
Both platform links use that map, and both boot exports refuse any flash-device placement that differs from it.
The run builds the runtime archives, then links the platform image (`ctrl_plat_image.py`) twice.
The first link is against a provisional map, and the boot SoC's export with that image gives the SoC's own `csr.csv`.
The second link is against that `csr.csv`, and the run refuses it unless the second export's rows equal the first's: the map does not depend on the image.
Every export runs with `PYTHONHASHSEED` 0, which `run.py` sets itself, whatever the caller's: LiteX joins the CPU's ISA string from a set, so exports under other seeds can differ in the two `csr.csv` rows that hold it, `config_cpu_isa` and `config_cpu_human_name`.
It then builds the native model, runs it, and saves its exit status beside its log (`sim.status`).
`--regrade` grades the log and the status a run left in the build directory.
`--native-controls` grades the native controls, with no build ([What is graded](#what-is-graded)).
`--placement-controls` runs the placement controls on a finished run in the build directory, with one export for each that needs one.
`--glue product` builds the mailbox and the CSR window as the soft-core SoC does ([The product's glue](#the-products-glue)).
`--self-test` grades the native controls, then builds and runs each planted control in a planted copy of the firmware's tree, and requires each to be graded a finding of its own kind. It ends with the placement controls, on one of those builds.
Exit 0 is a pass, 1 a finding and 2 a refusal.

## The SoC and the testbench

[`boot_soc.py`](boot_soc.py) builds the CPU budget harness's test SoC ([`split_soc.py`](../ctrl_service_budget/split_soc.py), imported read only):

- the shipping VexiiRiscv with the split placement's instruction and data caches, on the bus clock, `sys`, 100 MHz, with no clock of its own and no crossing (`milan_soc.CTRL_CPU_CD`; #665, owner decision 2026-10-30);
- the flash window uncached and not executable, as the product's split CPU has it (`milan_soc.ctrl_uncached_flash`; #665): an export whose window is another is refused, `its flash window's regions are [...], not ['r']`;
- `milan_soc.add_ctrl_memory` built from the linked image;
- `KL_mbx` behind `KL_mbx_wb`, its datapath on pads, each face commit acknowledged at the contract's bound;
- LiteSPI, its PHY staged as MilanSoC stages it (`milan_soc.stage_spi_phy`, #814), and `timer0` where F1's port addresses them.

The CPU generator is given the shipping split region list, each region as its aligned power-of-two pieces ([#791](https://github.com/kebag-logic/milan-fpga/issues/791)), and that harness refuses a list that is not its own power-of-two cover.
The results below were measured when the harness still widened each region to its cover.
This SoC adds the three devices the platform reaches beyond the mailbox:

- the Milan CSR window, a Wishbone slave at `milan_soc.MILAN_CSR_BASE` named `milan_csr`, whose bus the testbench answers;
- the UART, MilanSoC's own `sim` UART;
- the PHY's MDIO bit-bang pair and link-status word (#919), named as the product's MilanMAC names them (`milan_mac_phy_mdio_w` and `_r`, LiteEth's `LiteEthPHYMDIO`, its input through the same two-register synchroniser; `milan_mac_link_status` at the split's reset value from `sw/litex/mac_link_status.py`, link down, 1000 Mb/s full duplex, #972), their pins on pads.

[`sim_main.cpp`](sim_main.cpp) drives the clocks and the flash as that harness's testbench does, with a blank flash.
The mailbox's datapath is idle with interface 0's link up.
The CSR window answers from a register file holding builder gate 35's seeded words, ID and VERSION as the datapath's reset values.
`TOD_RD_LO/HI` hold the simulated time of the last snapshot.
After the ready line the testbench types `milan_status`, then `milan_gettime`, waits one millisecond, and types `milan_gettime` again, as the smoke grader does.
The testbench is the PHY too ([`split_phy.hpp`](split_phy.hpp), which the [wire timing bench](../ctrl_wire_timing/README.md#the-phy-poll) shares): an IEEE 802.3 clause 22 peer at address 1, so the boot's probe misses once, 1000BASE-T full duplex negotiated, which launches bit k + 1 on MDC's rising edge k (22.3.4) and fails the run on a frame that is not a read driven then released or a write driven whole (22.2.4.5).
A write at its address sets the register, its restart and reset bits clearing themselves (#840's advertisement); it renegotiates at once, so its link is the script's alone.
After the commands it holds the link for two polls, latches a loss that has already recovered (BMSR's latched-low link status, 22.2.4.2.13), drops the link until a poll publishes it down and one more, then brings it back, latched, until a poll publishes it up.
A step of that script that waits past 300 ms says so and moves on, so a run whose firmware never publishes still completes and is graded.

## The product's glue

`--glue product` hooks the mailbox up as `milan_soc.add_ctrl_mailbox` does on the soft-core SoC (#1097), through the CPU budget harness's [`chi_glue`](../ctrl_service_budget/chi_glue.py):
`KL_chi_top` behind `milan_soc.CtrlMailbox`, the record mover's operands in `CtrlMailboxDma`'s bank, and `milan_soc.map_ctrl_chi`'s one slave over the whole 2 MiB window.
The CSR block's master, `milan_soc.CtrlChiCsr`'s AXI4-Lite bus, reaches the same register file through LiteX's `AXILite2Wishbone`, so every CSR access of the boot passes through the window.
The platform image is linked against that SoC's own `csr.csv`, which places the mailbox at `milan_soc.CTRL_MBX_BASE`.
Everything else, and the grading, is the default's.
The [window simulation](../ctrl_chi_window/README.md) probes the same glue register by register.

At this head, at the shipping shape, 1x1, with `--interfaces 1` and `--interfaces 2`, each run with either hookup, the two give:

| Interfaces | Hookup | Boot to ready | CPU cycles at 100 MHz | Trace | `milan_status` span / first byte / longest gap |
|---|---|---:|---:|---|---|
| 1 | discrete | 27.950 ms | 2,794,952 | 18 of 18 equal | 6.309 / 0.698 / 0.341 ms |
| 1 | product | 27.951 ms | 2,795,064 | 18 of 18 equal | 6.310 / 0.699 / 0.341 ms |
| 2 | discrete | 29.092 ms | 2,909,168 | 18 of 18 equal | 7.042 / 0.732 / 0.385 ms |
| 2 | product | 29.093 ms | 2,909,280 | 18 of 18 equal | 7.043 / 0.733 / 0.385 ms |

Through the window the boot is ready 112 CPU cycles later at both points, with the same 21 window writes before ready, the same PHY script, and the same grader verdicts.

## What is graded

[`run.py`](run.py) grades the testbench's log:

- **NATIVE**: the model's own verdict, which no observation before it discharges. Its saved exit status must be 0, and its checker's tally must have completed with no failure, read as the sweep reads a suite log (`scripts/suite_tally.py`). A regrade reads the same saved status, and a run that saved none is a finding.
- **BOOT**: the ready line, exactly one banner (the #396 plan counts boots by their banners), and the boot-to-ready time against the 20 s ADP valid time (Milan v1.2 5.6.2/5.6.3).
- **TRACE**: the window's writes before ready. The first fifteen must equal `configure_fabric()`'s for the same config, compiled on the host as builder gate 35 runs it on the same seeded file ([`plat_trace.py`](../../../sw/firmware/ctrl/test/plat_trace.py)). The next three must be MAAP's one-owner report. No write may set `ADP_CTRL[0]` or `PP_CTRL[0]`.
- **UART**: each command's span, its wait to the first response byte, and its longest gap between two response bytes, which bounds the loop pass that sends them. Each is compared with #397's 500 ms tick rule and the approved T_svc = 20 ms.
- **PHY** (#919): the published link word, `milan_mac_link_status`. Link down is published as the poll arms, before its first frame (#972): the split's word resets to link down, and a CPU reset alone keeps the word, so the arm writes it again; its time is reported. The boot's probe reads PHYID1 at each address below the PHY's once, each miss published link down, then the PHY's 1000BASE-T full duplex; a poll starts every `CTRL_PLAT_PHY_POLL_US` (`ctrl_plat_phy.h`, read by its derivation from `scripts/nvm_shape.py`), within the release's 250 ms publication bound; the loss latched between two polls is published down, then up, by the next poll; the sustained loss is published down; the link's return is published up by the first poll after it, within the release's 250 ms publication bound. Each frame, from its pins leaving 0 to their release, is within `CTRL_PLAT_PHY_STEP_US`, and MDC's shortest high and low times and period are at least IEEE 802.3 22.2.2.13's 160, 160 and 400 ns. The advertisement (#840, `ctrl_plat_phy.h` THE ADVERTISEMENT) is checked as writes:
  - at boot, register 9 with 1000BASE-T full duplex alone (0x0200), 4 without 10/100 (0x0001), then 0 restarting negotiation (0x1200);
  - after each of the script's two losses (a publication from link up to down), 9 and 4 again with no restart, the PHY still holding them;
  - no other write;
  - each group read back, registers 4 then 9.
- **Native controls** (`--native-controls`, and first in `--self-test`): a stand-in for the model prints a valid boot's observations, then ends in one of six ways. A pass must pass. A nonzero exit, a failed tally, a missing tally, and a failed tally with a nonzero exit must each be a NATIVE finding, on the run and on its regrade. A run whose saved status is gone must pass, and be a NATIVE finding on its regrade.
- **Controls** (`--self-test`): the SoC exported with `milan_soc.ctrl_uncached_flash` made a no-op, as `boot_soc.py` without its call, must be refused by the flash window's check (`PLANT flash-window-cached`); a CSR write skipped (the `LWSRP_VID` write, out of `ctrl_plat_csr.c`) must be a TRACE finding; the PHY's word never written to `milan_mac_link_status`, the loss a poll's first BMSR latched not published, the boot's advertisement never owed, and the arm's link-down publication removed (`phy-arm-unpublished`, #972; `ctrl_plat_phy.c`), must each be a PHY finding; a console that spins 2,000,000 turns, about 0.55 s, before its `milan_status` response must be a UART finding, its span past #397's tick rule. Each must be found in a run the model completes, with no NATIVE finding, so its observations are a whole run's: the two `milan_gettime` answers do not spin, and the run ends inside its 2 s limit.
- **Placement controls** (`--placement-controls` on a finished run, and last in `--self-test`): `split_soc.map_deviations` must find nothing on the true flash map, and must name a moved register, a register the SoC lacks, a moved window and a resized window. `boot_soc.build` must refuse, in its own words, an export given the map with `spiflash_master_cs` moved four bytes. Each planted defect of that refusal must then let the same map through: the refusal taken out of the build (`guard-removed`), and a `map_deviations` that finds nothing (`deviations-empty`). Last, the finished run's SoC exported under another hash seed must be refused as another map: the same rows in the same order, with the values of the ISA string's two rows changed and no other (`PLANT hash-seed-unpinned`). They need the product LiteX tree, as the boot does, and no hosted job runs them.
- **GRADER**: `baremetal_uart_smoke.py`'s own `grade()` on the three answers. The firmware's checks (`aem-image`, `phc-advances`) must pass. `fabric-enabled` must fail, the listed difference. The checks whose words are the stand-in register file's are printed and never counted.

## Results

The platform image at this head, at the shipping shape and the largest that fits 56 tiles, from the two `run.py` commands above.
Every figure is simulated time, the split CPU and its bus on `sys`, at 100 MHz; the native model completed each run (NATIVE exit status 0, its tally `checks: 1   failures: 0`):

| Shape | Boot to ready | CPU cycles at 100 MHz | Trace | `milan_status` span / first byte / longest gap | `milan_gettime` (worst) |
|---|---:|---:|---|---|---|
| 1x1, one interface | 27.940 ms | 2,794,027 | 18 of 18 equal | 5.323 / 0.641 / 0.297 ms | 0.395 / 0.234 / 0.141 ms |
| 8x8, one interface | 67.214 ms | 6,721,395 | 18 of 18 equal | 7.043 / 0.877 / 0.371 ms | 0.554 / 0.316 / 0.218 ms |

The PHY at this head (#919, with #840's advertisement and BMCR rule and #972's arm), both shapes:
- Link down published as the poll arms: at 2.637 ms at 1x1 and 4.437 ms at 8x8, before the first frame (27.096 and 66.163 ms) and ready (27.940 and 67.214 ms). The stand-in's word resets to link down, as the split's does since #972; at `dd163e41`, before #972, nothing was published before the first frame, and the word, then reset to link up, kept that until 27.3 ms at 1x1.
- 59 frames and 10 publications after the arm's. The longest frame is 14,538 CPU cycles (145.38 us) at 1x1 and 14,595 (145.95 us) at 8x8, against the stated 155 us.
- Seven polls, 125.015 to 125.398 ms apart before the loss at 1x1, 125.049 to 125.378 ms at 8x8.
- The latched loss's poll published `[0, 13]`, the loss's `[0, 0]`, and the return's `[13]`, 126.187 and 126.490 ms after it.
- The advertisement's seven writes: the boot's register 9 0x0200, 4 0x0001 and 0 0x1200, then 9 and 4 after each loss, each group read back.
- MDC at least 950 ns high, 1,120 ns low and 2,260 ns a period.

At `0f508a01`, round 2's #972 head, the boot reached ready in 27.978 and 67.228 ms; at `dd163e41`, before #972, in 27.952 and 67.223 ms.
At `55769f09`, before the advertisement and the merge of dev-soft-core `70f4056f`, the PHY gave 34 frames, the longest 14,537 CPU cycles at 1x1. The boot reached ready in 27.605 and 67.347 ms, and `milan_status` took 4.268 / 0.674 / 0.317 and 5.550 / 0.751 / 0.371 ms.
The PHY adds to the boot and the console: the arm's timed run (1,024 spin turns, about 0.28 ms) before ready, and a frame in an empty pass between two of the console's output passes, which lengthens its longest gap by a frame's 0.15 ms.
At `659d7687`, the head before the PHY, the same host gave 26.883 ms to ready at 1x1 and `milan_status` 3.027 / 0.486 / 0.133 ms.

The SoC reads the flash through the product's uncached window, as the split CPU does (#665, 2026-11-02).
At `c954b8a9`, the head before this change, this page recorded 24.660 and 64.271 ms to ready through a cached window, and the window alone moves them to 25.413 and 65.026 ms; the boot reads its slots' headers through it.
The window alone leaves every UART figure as it was.
At `4f58214f` the loop also read the store's clock as each pass starts and ran the store's owed step in a pass that took no input (THE STEP, `ctrl_loop.h`): 25.515 and 64.885 ms to ready, each longest gap 0.013 to 0.018 ms longer than that page's.
Before the PHY poll this page recorded the step's age limit and the record marked without walking the records (#665): the boot 25.477 and 64.584 ms to ready (2,547,656 and 6,458,406 CPU cycles), `milan_status` 2.600 / 0.467 / 0.119 and 4.161 / 0.544 / 0.196 ms, the 8x8 span 4.161 ms against 3.976 ms, and no verdict moved.

The boot's own figures before the CPU moved, with the platform image still built RV32I without the record mover or the word-wide primitives, and the CPU at 50 MHz, were measured after merging `dev-soft-core` `a68536fa` and giving both platform links and boot exports the generated map (#665, decision 6677095110).
The rows marked staged are the two `run.py` commands above, at `93c6e9a544`: `split_soc.add_devices` stages this SoC's LiteSPI PHY, as `MilanSoC.add_spi_flash` stages the product's (#814).
The rows marked none are the same tree with that one call removed, a control, at `1de390e104`.

| Shape | PHY stage | Boot to ready | CPU cycles at 50 MHz | Trace | `milan_status` span / first byte / longest gap | `milan_gettime` (worst) |
|---|---|---:|---:|---|---|---|
| 1x1, one interface | staged | 84.372 ms | 4,218,617 | 18 of 18 equal | 21.546 / 1.963 / 1.266 ms | 2.527 / 1.239 / 1.268 ms |
| 1x1, one interface | none | 84.362 ms | 4,218,076 | 18 of 18 equal | 21.547 / 1.963 / 1.267 ms | 2.526 / 1.239 / 1.267 ms |
| 8x8, one interface | staged | 184.622 ms | 9,231,088 | 18 of 18 equal | 40.224 / 2.856 / 2.207 ms | 4.053 / 2.132 / 1.858 ms |
| 8x8, one interface | none | 184.611 ms | 9,230,556 | 18 of 18 equal | 40.225 / 2.856 / 2.207 ms | 4.053 / 2.132 / 1.858 ms |

There the stage cost the boot 541 CPU cycles at 1x1 and 532 at 8x8, about 0.01 ms, and moved no UART figure by more than 0.001 ms, in either direction, and no verdict.
The prior measurements at `a68536fa`, on the stand-in flash addresses with the same PHY stage, reached ready at 84.393 and 184.658 ms.
Both boots at this head are within the 20 s ADP valid time.
Every UART duty is within 500 ms, and no response byte waits past T_svc on the one before it.
A response is sent at 16 bytes a pass, so a command's span is about 20 passes of the loop.
The 8x8 image with two interfaces plans 63.0 RAMB36 in the composed flip train (#665). The owner's [decision of 2026-11-12](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6824896581) ledgers 60.0 by name for the flip, capped at 60.5. The PHY poll and its advertisement (#919, #840) take the image past that cap, and on the composed train the map edits' commit through the `EDIT` window (#923) to 62.0 and the StreamIDs held with their latest Talker kind (#925), its `sram` a 57th granule, to 62.5, each AAF Stream Input's current format written into its receive-monitor context (#946) to 63.0, and the Talkers SRP keeps for StreamIDs no binding holds (#969) to 63.5. The owner's rule of 2026-11-15 ([#923's ruling](https://github.com/kebag-logic/milan-fpga/issues/923#issuecomment-6906679024)) ledgers each image at its measured tiles, owed to lane S14. The 8x8 image with one interface plans 58.5 with a waiting SET_STREAM_FORMAT's check made again and the source port's Asking Failed (#950, #954), and 58.5 with #969's kept Talkers, 58.0 with the largest legal record's cut and the hot list relearned on it, and with #946's writes, 57.5 before them, at its own entry, which the product SoC build plans by the image's symbols.
On the post-flip composition train (#956, #957, #950, #954, #948, #584, #969, #973, #972) the 8x8 images plan 64.5 and 59.5 RAMB36, each its measured tiles at its own entry by the same rule (64.0 and 59.0 with each 8x8 STREAM_PORT_INPUT's AUDIO_CLUSTER, #584).
At that point the simulation names the platform's override ([A gate at every sync](#a-gate-at-every-sync)).

The smoke grader's verdicts on the simulated UART:

| Check | Verdict | Reading |
|---|---|---|
| `aem-image` | PASS | the firmware's own CRC check of the AEM image |
| `phc-advances` | PASS | the firmware's snapshot read; the time is the testbench's |
| `fabric-enabled` | FAIL | **the listed difference**: the split never sets `ADP_CTRL[0]` or `PP_CTRL[0]`, so a split image fails this check on any board |
| `id-miln`, `version-gptp-publication` | PASS | not evidence: the testbench answers the datapath's reset values |
| `gptp-identities`, `gptp-path`, `gptp-pdelay`, `clkv-fabric-owner`, `gptp-locked` | PASS or FAIL | not evidence: the stand-in register file's words; they need the datapath and a gPTP peer |

## A gate at every sync

The boot runs at both of the lane's points, 1x1 with one interface and 8x8 with two, and at 8x8 with one, on every sync of the S2b branch onto its base (#665: the ruling on round 30's second STOP), before any harness leg starts:

```sh
python3 -B tb/verilator/ctrl_split_boot/run.py --build-dir /tmp/boot-1x1
python3 -B tb/verilator/ctrl_split_boot/run.py --build-dir /tmp/boot-8x8 --shape endstation_ax7101_8x8
python3 -B tb/verilator/ctrl_split_boot/run.py --build-dir /tmp/boot-8x8-if2 --shape endstation_ax7101_8x8 --interfaces 2
```

The merge of `dev-soft-core` `0fb66211` built and linked at every point and passed the firmware's own gates, but its firmware stopped at boot with "mailbox contract mismatch; entity disabled": the record mover still answered a CPU request the cycle after it, and the mailbox now answers a register read two cycles after (#870).
At 8x8 with two interfaces the platform image is the ledgered point: its link names `--ledgered-point platform-8x8-two-interfaces` and the boot SoC plans it to that override's tiles (`boot_soc.PLATFORM_LEDGERED`), and every other point takes no override.
At this branch's head each boot reaches ready, at 26.370 ms (1x1, one interface), 66.017 ms (8x8, one) and 68.371 ms (8x8, two), within the 20 s ADP valid time.

## The platform image against the ledger

[`plat_ledger.py`](plat_ledger.py) links six images, the platform's at the ledger's four points, 1x1 and 8x8 each with one and two interfaces, and the size fixture's at both 8x8 points (#1171), and grades each against `ctrl_memory.LEDGERED` ([SPLIT_CONTROL_MEMORY.md section 5](../../../docs/design/SPLIT_CONTROL_MEMORY.md#5-fit)).
Each shape's `csr.csv` and flash map are its split SoC export's, from the CPU budget harness's `build.flash_map`, and the runtime archives are this simulation's.
Each 8x8 image is linked with its own override, the platform's `platform-8x8-two-interfaces` and `platform-8x8-one-interface` (#923) and the fixture's `8x8-two-interfaces` and `8x8-one-interface`, and every 1x1 image with no override.
The fixture is linked against its shape's flash map, as the CPU budget harness links it, but without the harness's variant arms, which leave less room: 776 B of `rom` with one interface, and 936 B of `rom` and 224 B of `sram` with two.
Each image is graded on four checks, each apart, so that one finding does not hide another:

- `LINK`: the image's script, `ctrl_plat_image.py` or `ctrl_srp_image.py`, exits 0, and the image's plan with its point's override is accepted;
- `KEY`: the platform image's `ctrl_plat` is the size `ctrl_memory_ledger.py` records for its point, and at an override's point the image carries every symbol of that override at its listed size;
- `TILES`: the plan, read with no budget, is within its override's tiles, or the 56-RAMB36 budget;
- `LEDGER`: every override is linked at a point.

Each point also prints a `ROOM` line: the bytes `rom` and `sram` can grow before another granule, and the tiles left of its entry.

A stale `ctrl_plat` key refused that image by its key for three rounds of #665, and hid that its plan had passed the tiles its override then held.
So `--self-test` grades ten planted ledgers on the linked images, in its own process, and requires each to give exactly the findings it names: a stale key (`KEY`, `LINK`), a plan past its tiles (`TILES`, `LINK`), both at once (all three), a stale record in `ctrl_memory_ledger.py` (`KEY` at that point), the budget half a tile under the 1x1 two-interface plan (`TILES` there), the override not taken at the 8x8 image with two interfaces and at the one with one (`LINK`, `TILES`, `LEDGER`), and an override no point links, at a point's own `ctrl_plat` and at a size no image has (`LEDGER`), and the fixture's two-interface plan past its tiles (`TILES`, `LINK` there).

```sh
python3 tb/verilator/ctrl_split_boot/plat_ledger.py --build-dir /tmp/plat-ledger --self-test
```

Exit 0 when every point passes and every planted ledger is graded as it requires; 1 for a finding; 2 when a build step is refused.

## Limits

- The datapath is not built: the CSR window is a register file, so the trace shows what the firmware writes, not what a datapath does with it.
- The flash is blank, so the boot's saved-state terminal is BLANK. Valid, torn and wrong-version slots are lane S4's.
- The UART is LiteX's `sim` stream, with no baud rate: a span is CPU and loop time. At 115,200 baud the 305-byte status line takes about 26.5 ms on the wire.
- `fabric-enabled` and the #396 campaign's one BIOS pass per cold cut cannot hold on a split image. The owner's ruling (#665, 6505997821) accepts both as listed differences, and the graders' split mode is owed to the bench lane (S12).
