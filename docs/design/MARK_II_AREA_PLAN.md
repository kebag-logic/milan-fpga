# Mark II area plan

This page plans [#640](https://github.com/kebag-logic/milan-fpga/issues/640): Mark II under 20,000 LUTs.
The owner decided that target and its means on 2026-10-31.

The Mark II sections come first and govern.
The Mark I sections after them are measurement history.

The move of gPTP to firmware (step F6 here) waits for measurements (#884).

Each figure is marked as a measurement or an estimate.
This page changes documentation only.

## Contents

- **[Summary](#summary)** -- Target, basis, estimates and the binding Block RAM.
- **[Target](#target)** -- Mark II ceiling, shape, timing and the shipping image.
- **[Mark II measured basis](#mark-ii-measured-basis)** -- The 2026-10-31 route and its rows.
- **[Mark II levers](#mark-ii-levers)** -- Owner order, 32x32 additions, about 21.75k.
- **[LiteX removal stages](#litex-removal-stages)** -- Three stages and every LiteX block's fate.
- **[Mark II Block RAM ledger](#mark-ii-block-ram-ledger)** -- An estimate over the ceiling.
- **[Mark II decisions](#mark-ii-decisions)** -- Owner and manager rulings, 2026-10-31 and 2026-11-02.
- **[Mark II lane sequence](#mark-ii-lane-sequence)** -- Ordered lanes with savings and evidence.
- **[Open owner decisions](#open-owner-decisions)** -- Questions that wait for the owner.
- **[Mark I plan history](#mark-i-plan-history)** -- Why the sections below are history.
- **[Baseline recorded on dev 5603c353](#baseline-recorded-on-dev-5603c353)** -- The committed endpoint records and their measured source revision.
- **[Baseline at dev e6172750](#baseline-at-dev-e6172750)** -- Historical measurements and hierarchy from the original plan.
- **[Inventory](#inventory)** -- Historical hierarchy functions, clauses, construction and implementation choices.
- **[Levers](#levers)** -- Twelve levers, each with its saving and basis, risk, verification cost and protocol-visible effect.
- **[Ledger](#ledger)** -- Disjoint split removal references, measured replacement cost, the integrated split route and cumulative estimates.
- **[Lane sequence](#lane-sequence)** -- The ordered lanes to 2026-12-15, each with its LUT target, repository, verification, risks and dependencies.
- **[What holds throughout](#what-holds-throughout)** -- The suites and counts, ATDECC as the only source of state, the second port, the gate's re-record and timing.
- **[Recorded decisions](#recorded-decisions)** -- The accepted rulings and the later default-split decisions that supersede the initial plan.
- **[Method and receipts](#method-and-receipts)** -- The recipe, how a head the gate does not describe is mapped, the core pricing, and every run's exit status and log digest.

## Summary

- **Target:** under 20,000 LUTs at 32x32.
  Below 20,000 is a ceiling, not the goal ([D10](#mark-ii-decisions)).
- **Measured basis:** 52,008 LUTs, 87.5 tiles, 13 DSP.
  Placed and routed at the 1x1 shipping shape, 2026-10-31.
- **Measured split route:** 29,377 LUTs at the 1x1 shipping shape ([M8a-2](#m8a-2-the-integrated-split-route)).
  It meets the timing floor: +0.274 ns at the recipe's directive.
  Its firmware maps 57.5 tiles at the largest shape, owed to lane S14.
- **Start estimate:** about 31.0k LUTs once the processor leaves.
  The owner's 34.2k counted the CPU twice ([lever 4](#lever-4-accounting)).
- **The six owner levers** then reach about 21.0k centrally.
  Lever 4 saves nothing: it was that double count.
- **The 32x32 shape adds** a second port and shared engines.
  That adds about 2.75k LUTs (estimate).
- **LiteX stages 2 and 3** and small trims recover some.
  The central estimate lands near 21.75k, above the ceiling.
- **Block RAM binds first.** The 32x32 estimate is 144.5 tiles.
  The usable ceiling is 121.5 tiles.
- **No fabric fallback.** The processor and fabric gPTP are deleted.
  Each goes at its own switch-over ([split](../ARCHITECTURE_HW_SW_SPLIT.md#transition-and-deletion)).

## Target

| Item | Value |
|---|---|
| [NFR-RES-01](../reference/FR_NFR.md#35-resource-reliability-and-the-rest), Mark II | Fewer than 20,000 LUTs on `xc7a100t` (about 31.5 % of 63,400) at 32x32, as few as possible |
| Shape | 32x32: 16x16 logical streams, each redundant on both networks, one TDM8 bus |
| Block RAM | The routed image fits the device's Block RAM with the 13.5-tile reserve intact |
| Timing | The build's timing gate at every signoff corner |
| Gate comparison | Since [#818](https://github.com/kebag-logic/milan-fpga/issues/818), the best of the three placement directives meets the +0.030 ns WNS and 0 ns WHS floors at every signoff corner; a fall of more than 0.25 ns from the +0.166 ns record is a warning |
| Talker latency | Target: below 65 µs for every talker stream, as short as possible ([NFR-LAT-03](../reference/FR_NFR.md#31-performance--real-time)); derived as met with one base format at 16 reservations per port; not met with mixed formats, whose derived bounds the [owner accepted](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6558021030); not met by some cases with [fewer reservations](MARK_II_STREAM_ENGINES.md#fewer-reservations-on-a-port), where no maximum is derived and 143.347 µs is reached, not a limit |
| Save | Durable within 0.5 s worst case at 32x32 (NFR-REL-03) |
| Function | Every suite, campaign and compliance check passes; gPTP qualification passes on software |
| Gate | The resource gate's baseline is re-recorded by the change that reaches the target |
| Start | Right after the current release tasks: the merge train and the qualification pre-run |
| All-fabric image until the switch-over | Held at its recorded figures by the resource gate (#638); no other LUT bound |

The [owner kept the 60 percent target](https://github.com/kebag-logic/milan-fpga/issues/234#issuecomment-5967924270) on 2026-10-03.
This redesign was to meet it.

The [2026-10-31 target](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545523624) replaces it as the Mark II goal.
The all-fabric image measured 52,008 LUTs, 82.03 percent, on 2026-10-31.

The [resource policy](AREA_BUDGET.md#the-resource-gate) remains unchanged.

## Mark II measured basis

**Measurement, 2026-10-31.**
The routed build `build_ax7101_asl_e240b77bbd`: AX7101, shipping 1x1 TDM8.

Its source is the qualification-image commit `40b77bbd`, not on dev.
Vivado 2026.1 build 6511674 placed and routed it.

| Item | Value |
|---|---|
| Directives | `AreaOptimized_high` synthesis, `ExploreArea` optimization, `AltSpreadLogic_high` placement, `AggressiveExplore` physical optimization and routing |
| Route status | 103,262 of 103,262 routable nets routed, none with an error |
| Signoff timing | WNS +0.129 ns at the slow corners, WHS +0.036 ns at the fast corners; all four corners meet |
| Slice LUTs | 52,008 (82.03 %): 48,172 logic, 3,836 memory |
| Registers | 54,104 |
| Slices | 15,800 of 15,850 (99.68 %) |
| Block RAM | 87.5 tiles: 74 RAMB36 and 27 RAMB18 |
| DSP | 13 |

The figures come from the post-placement utilization reports.
Routing does not change them.

| Report | SHA-256 |
|---|---|
| `alinx_ax7101_utilization_place.rpt` | `d9561a05dee55ef0c0f8f9350bfe27ea63b215639afdf708f2f4f00aba70356e` |
| `alinx_ax7101_utilization_hierarchical_place.rpt` | `ec345a49f14e03038c428bb23029872639085de825038b8a99539e0fee08f42d` |
| `alinx_ax7101_route_status.rpt` | `22ed0c58b84876ae9ac2253b8291a1d760aa95f3f9d1d78112679dc5e8e42378` |
| `alinx_ax7101_signoff_all_timing.rpt` | `3632d97a686d8ace0a874bfa49af79a71089538eccfa3bef51e3e8afe4a37cef` |

The reports stay outside the repository.
These hierarchical rows are read from them:

| Instance (placed) | LUT | FF | RAMB36 | RAMB18 | DSP | Mark II disposition |
|---|---:|---:|---:|---:|---:|---|
| `alinx_ax7101` (whole image) | 52,008 | 54,104 | 74 | 27 | 13 | - |
| `(alinx_ax7101)`, the LiteX top's own logic | 5,119 | 6,283 | 47 | 10 | 0 | The switch-over and LiteX stages 1 to 3; its 47 RAMB36 are 29 generated FIFOs and 18 BIOS ROM and SRAM ([#640](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545523624)) |
| `VexiiRiscvLitex_*`, the SoC CPU | 3,249 | 4,737 | 2 | 5 | 0 | Replaced by the split CPU, the one hart ([lever 4](#lever-4-accounting)) |
| `KL_gptp_gmii_launch` | 192 | 317 | 0 | 0 | 0 | Kept, one per port |
| `KL_mac_rmon_events` | 51 | 78 | 0 | 0 | 0 | Kept |
| `milan_datapath` | 43,425 | 42,689 | 25 | 12 | 13 | Rows below |
| `milan_datapath/pp_shadow` | 24,354 | 19,439 | 16 | 3 | 8 | Removed ([D11](#mark-ii-decisions)) |
| `milan_datapath/g_maap.maap_engine` | 481 | 339 | 0 | 0 | 0 | Removed; MAAP is firmware |
| `milan_datapath/g_gptp_plane.u_gptp_shadow` | 5,194 | 4,874 | 3 | 1 | 4 | Removed by lever 6; its timestamp return (`u_txret` 218, `u_txticket` 32) stays |
| `milan_datapath/csr` | 3,014 | 2,105 | 0 | 2 | 0 | Lever 3: information and diagnostics only |
| `milan_datapath/g_mmcm_servo.mmcm_servo` | 1,281 | 1,014 | 0 | 0 | 0 | Lever 5 |
| Crossbar and stream endpoints, eight rows | 3,289 | 5,161 | 6 | 4 | 0 | Replaced by the [shared engines](MARK_II_STREAM_ENGINES.md#shared-engines) |
| Diagnostics, four rows | 2,204 | 2,352 | 0 | 1 | 0 | Kept by D2 |
| `milan_datapath/g_rx_filter.rx_filter` | 506 | 1,570 | 0 | 0 | 0 | Kept, one per port |
| `(milan_datapath)`, own logic | 1,066 | 3,208 | 0 | 0 | 0 | Shrinks with the per-stream registers |
| Other datapath rows, by difference | 2,036 | - | - | - | - | Media clock, CRF, PTP time and arbiters; kept |

The eight crossbar and endpoint rows are these instances.
`chan_map_capture` 835, `chan_map_render` 143, `aaf_capture` 77, `tdm_render` 499.

The rest: `render_queue` 368, `aaf_packetizer` 627, `aaf_rx_depkt` 265, `avtp_rx_parser` 475.
Their sum is 3,289, the owner's "about 3.3k".

The four diagnostic rows are `aaf_latency_tap_bank` 671 and `talker_diag` 285.
They also include `avtp_rx_monitor` 721 and `aaf_clock_meter` 527.

The report warns that cross-hierarchy LUT combining makes sums inexact.
So the last row is a difference, not reported.

## Mark II levers

The [owner's estimate](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545523624) starts from the basis above.
It is estimated from measured parts, not one routed image.

```
52,008  placed 1x1 image (measured)
-24,354 pp_shadow (measured row)
-   481 MAAP (measured row)
+ 3,948 split CPU with 16 KiB instruction cache (measured, #640)
+ 3,102 packet mailboxes (measured, MAILBOX_SPLIT.md)
=34,223 the owner's 34.2k (estimate)
- 3,249 SoC CPU, already in the 52,008 (measured row)
=30,974 about 31.0k LUTs, CPU counted once (derived)
```

### Lever 4 accounting

The basis already holds the SoC CPU, 3,249 LUTs.
`MilanSoC` under `--ctrl-mailbox` has always built one hart.

The split CPU replaces it; no second hart exists.
The owner's chain counted both CPUs ([#665](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6569635407)).

| Figure | LUT | Kind | Source |
|---|---:|---|---|
| SoC CPU in the basis | 3,249 | Measured | Basis hierarchical placement report, row `VexiiRiscvLitex_f5f08b170311db53220574624f819159` |
| Split CPU, 16 KiB instruction cache, behind the clock crossing | 3,948 | Measured | Out-of-context netlist, [#665 S2b round 12](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6569635407); 3,543 on `sys` without the crossing |
| The one CPU's net change | +699 | Derived | 3,948 - 3,249 |
| Start, CPU counted once | 30,974 | Derived | 34,223 - 3,249 |
| After levers 1 to 3, central | 27,224 | Derived | 30,974 - 1,000 - 1,000 - 1,750 |
| After lever 4 | 27,224 | Derived | Lever 4 saves 0 |
| The owner's chain after lever 4, crediting the 3,249 | 27,224 | Derived | 34,223 - 3,750 - 3,249 |

After lever 4 both chains reach 27,224 LUTs.
Lever 4 only removed the double count.

Its middle figure, 3.55k, overstated that by 0.3k.
So totals from lever 4 on rise about 0.3k.

### Lever order

The [owner's lever order](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545540394), least risky first.
Each saving is the middle of its estimate.

Running totals start from 30,974, CPU counted once.
They are derived, not the owner's figures.

| # | Lever | Risk | Why | Saving | Running total |
|---|---|---|---|---:|---:|
| 1 | Drop DDR3, on-chip main memory | Low | Approved (D4). The firmware is already in Block RAM. Also removes the ZQCS timing path | ~1.0k | ~30.0k |
| 2 | Slimmer LiteX bus and CSR banks | Low to medium | Structural change in the SoC generator, covered by the LiteX simulations. Touches the #814 cuts | ~1.0k | ~29.0k |
| 3 | `milan_csr` reduced to information and diagnostics | Medium | Many suites, the host tools and the firmware read it. Needs a consumer census first | ~1.75k | ~27.2k |
| 4 | One CPU (no second hart) | High | S2b round 11 already missed the 8x8 service bounds at 50 MHz. One core adds boot, capture and NVM duties to the protocol load | 0, an [accounting correction](#lever-4-accounting); the owner's table had ~3.55k | ~27.2k |
| 5 | MMCM servo in firmware | High | Media-clock lock is hard real time. Firmware jitter reaches CRF lock and audio | ~1.0k | ~26.2k |
| 6 | gPTP to software, hardware timestamps kept | Very high | 802.1AS deadlines, GM recovery and fast reaction. The whole gPTP qualification must be re-run | ~5.2k | ~21.0k |

Lever 6 is decided ([D13](#mark-ii-decisions)).
A routed image measures each lever before the next.

The ranges then give 19.8k to 22.4k.
That estimate is for the 1x1 shape.

The 32x32 shape then adds and recovers these estimates:

| Step | Central | Range | Basis (estimate) |
|---|---:|---|---|
| Owner levers 1 to 6 | ~21.0k | 19.8k to 22.4k | The owner's ranges from 30,974; lever 4 saves 0 |
| Lever 6 keeps the timestamp return | +0.25k | +0.25k | Measured rows `u_txret` 218 and `u_txticket` 32 stay; lever 6 nets 4,944 of 5,194 |
| Second port: MAC, filter, timestamp unit | +1.75k | +1.25k to +2.25k | TCAM 494 and timestamp units 442 placed; MAC core not yet measured |
| Shared engines beyond today's 3,289 | +1.0k | +0.5k to +1.75k | Stagger scheduler, two shapers, merge and context arbitration |
| LiteX stages 2 and 3 beyond levers 1 and 2 | -1.75k | -1.0k to -2.5k | Rest of the 5,119-LUT LiteX top, less replacement cores |
| Retained tables, widths and FIFO trims (L3, L4) | -0.5k | -0.2k to -0.8k | Earlier L3 estimate; M2 measured 34 |
| **32x32 estimate** | **~21.75k** | **18.5k to 25.45k** | Sum |

Centrally, the image misses the ceiling by about 1.75k.
It needs the ranges' top end or new levers.

Candidate further levers, all unmeasured:

- A smaller control core (D5, L11b), very high risk.
- Fewer mailbox rings at 3,102 LUTs measured.
- Diagnostics shared across both ports, still kept by D2.

## LiteX removal stages

The [owner removed LiteX in three stages](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545999204).
A routed-image measurement follows each stage.

| Stage | Change | Removes | Credited as |
|---|---|---|---|
| 1 | Drop DDR3 and the BIOS ROM; main memory on chip (D4); our boot loader copies the firmware image from QSPI flash into Block RAM ([D18](#mark-ii-decisions)); the image has its own flash slot ([D21](#mark-ii-decisions)); masters attach to the SoC bus ([stage 1](#stage-1-boot-and-bus)) | LiteDRAM controller and PHY. The BIOS ROM and SRAM, 18 RAMB36 measured, already left at the switch-over (M8a-1, [Mark I ledger](#firmware-and-block-ram-ledger)) | Lever 1, ~1.0k LUTs |
| 2 | Replace LiteEth and LiteSPI with proven open-source cores on AXI-Stream and AXI4-Lite | LiteEth MAC and LiteSPI, inside the 5,119-LUT LiteX top | Part of the -1.75k above; the second port needs the new MAC |
| 3 | A plain SystemVerilog top replaces the SoC generator | Wishbone and CSR-bank glue; the FIFOs of stage 3 blocks. The 29 generated FIFO RAMB36 leave earlier, each with its block ([census](#litex-block-census)) | Lever 2, ~1.0k, and the rest of the -1.75k |

Stage 1's Change cell keeps the owner's words.
The [census](#litex-block-census) places the BIOS at the switch-over.

The switch-over removes the BIOS and its ROM and SRAM.
Until stage 3, `ctrl_memory`'s banks hold both regions.

Stage 1 drops DDR3 and fills `rom` from flash ([D18](#mark-ii-decisions)).

Stage 2 candidates follow the owner's criteria:

- the 1G GMII MAC from verilog-ethernet, MIT-licensed;
- that is the sibling of the `verilog-axis` submodule;
- a QSPI controller chosen by a survey;
- a licence compatible with CERN-OHL-W;
- the core's own testbench or CI;
- use on 7-series silicon.

Each core enters as a pinned donor submodule.
Its PR needs two reviews.

The QSPI core must meet the 0.5 s bound.
The [save-path derivation](MARK_II_STREAM_ENGINES.md#the-05-s-save-path) states that budget.

Stage 3's top puts the CPU on fixed AXI4-Lite.
It also holds clocking, reset, constraints and the boot loader.

The LiteX simulation gates are rewritten on the new top.
The gPTP timestamps already sit at the GMII level.

So they carry over to the new MAC unchanged.
Both ports stay timestamped for redundancy.

### Stage 1 boot and bus

Stage 1's loader copies the firmware image from QSPI flash.
It copies it into Block RAM, then starts it ([D18](#mark-ii-decisions)).

The image gets its own flash slot ([D21](#mark-ii-decisions)).
Its range is free, erase-aligned, never reserved or used.

The bitstream and AEM slots keep their offsets and budgets.
No image goes in the bitstream slot's tail.

The stage 1 lane states the slot's offset and budget.
They go in `FLASHBOOT_LAYOUT` and the generated layout page.

Until then, [QSPI_FLASHBOOT.md](../integration/QSPI_FLASHBOOT.md#layout-baremetal---shipping-ax7101) describes the shipping layout.

Masters use the SoC bus, never the CPU's DMA port.
The [stage 1 silicon probe](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6556743957) measured the DMA route hanging.

Through that port, 3 reads were issued and none answered.
Its cause is not established.

With the masters on the SoC bus, the entity advertised.
All 33 descriptors read back byte-identical.

Both are measurements, not a diagnosis.

The processor's three masters leave at the switch-over.
Any later master also attaches to the SoC bus.

### LiteX block census

[D19](#mark-ii-decisions) removes every LiteX block, beyond DDR3 and the BIOS.
Each block below names its stage and its fate.

Rows follow the basis build's module tree and CSR map.
LUT figures are the basis's placed rows.

The switch-over's split build adds the last two rows.
Every tree node and CSR register maps to one row.

The LiteX top is one flat row, 5,119 LUTs.
Its blocks have no placed row of their own.

No fate below is a LiteX block.

| Block today | Placed row, LUT | Stage | Fate |
|---|---|---|---|
| CPU wrapper `VexiiRiscvLitex_*`: the VexiiRiscv core and its LiteX-side bridges | `VexiiRiscvLitex_*` 3,249, of which `vexiis_0_logic_core` 1,150 | 3 | Replaced: the VexiiRiscv core stays, generated without LiteX, in the first-party top ([D15](#mark-ii-decisions)) |
| Interrupt controller: LiteX's IRQ handler, the UART and timer event managers, the core's PLIC and CLINT | `peripheral_plic_intc_thread_logic` 34; `peripheral_clint_thread_core` 55 and `peripheral_clint_time_cc_driver` 3 | 3 | Removed, nothing in its place: the firmware enables no interrupt and polls |
| Clock and reset generation `_CRG`: system PLL, audio PLL and MMCM, clock buffers, reset synchronizers | LiteX top | 3 | Replaced by the first-party top's clocking and reset ([D15](#mark-ii-decisions)) |
| `_CRG`'s 200 MHz `idelay` clock and the `IDELAYCTRL`, built while DDR3 or Ethernet is; that clock is also the audio MMCM's `PSCLK` and the media-clock servo's `ps_clk_i` | LiteX top | 3 | Replaced by the first-party top's clocking ([D15](#mark-ii-decisions)), which keeps today's 200 MHz `PSCLK` for the audio MMCM and the servo. Stage 1 removes neither: Ethernet still builds both. All 32 `IDELAYE2` in the basis are DDR3's, and GMII uses none, so the top builds an `IDELAYCTRL` only if the stage 2 MAC uses an `IDELAYE2` |
| `ctrl` (`SoCController`): reset, scratch, bus errors | LiteX top | 3 | Removed, nothing in its place: no firmware reads it; reboot is `KL_reboot_ctrl`'s configuration reload |
| Identifier `identifier_mem` | LiteX top | 3 | Removed, nothing in its place: `milan_csr`'s VERSION identifies the image |
| `timer0` (`Timer`) | LiteX top | 3 | Replaced by a first-party free-running counter on the system clock; its one reader is the flash driver's elapsed time |
| UART (`RS232PHY`, 16-byte FIFOs) | LiteX top | 3 | Replaced by a small first-party UART, transmit and receive only, no RTS/CTS, with a polled receive buffer, 32 bytes under the S2b share ([D20](#mark-ii-decisions), [console UART](#console-uart)) |
| SPI flash (`LiteSPI`: crossbar, memory map, master, PHY with `STARTUPE2`) | LiteX top | 2 | Replaced by a pinned donor QSPI core chosen by survey ([D15](#mark-ii-decisions)); the [core survey](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6551164172) found no AXI core with both 7-series use and an active maintainer |
| Ethernet MAC and PHY interface (`LiteEthMACCore`, `LiteEthPHYGMII` with its clocking and PHY reset, the TX FIFO `tx_sf`, the crossings `mac_tx_cdc` and `mac_rx_cdc`, and their CSRs) | LiteX top | 2 | Replaced by a pinned donor GMII MAC ([D15](#mark-ii-decisions)); the survey proposes verilog-ethernet's `eth_mac_1g` and `gmii_phy_if`, with verilog-axis FIFOs. The PHY reset pin gets a first-party driver that keeps both its uses: the power-on pulse, and `KL_reboot_ctrl`'s hold before a reload ([reboot](REBOOT_RESET.md#1-the-decision)), crossed with the approved CDC primitives |
| MDIO (`LiteEthPHYMDIO`), a bit-bang register pair | LiteX top | 2 | Replaced by a first-party MDIO pin register; the firmware keeps the protocol |
| `MilanMAC`'s first-party parts: `KL_gptp_gmii_launch`, `KL_mac_rmon_events`, the `ICAPE2` reload port | 192 and 51; the port in the LiteX top | 3 | Kept, first-party; they move into the top |
| `MilanMAC`'s `link_status` CSR: the link, speed and duplex the firmware publishes from MDIO, which `milan_csr`'s MAC_STATUS reads (REQ-MAC-03); the 2-flop crossing of link and duplex | LiteX top | 3 | Replaced by a first-party register the firmware writes, feeding the same three datapath inputs; its crossing uses the approved CDC primitives |
| `MilanMAC`'s `loopback` CSR and its TX-to-RX mux | LiteX top | 3 | Removed, nothing in its place: nothing in the repository writes it, and at its reset value 0 the datapath reaches the MAC |
| SoC bus and CSR interconnect: Wishbone interconnect, AXI-Lite and Wishbone adapters, `csr_bridge`, `csr_bankarray`, `csr_interconnect`; the CPU's peripheral bridge and its crossing | `peripheral_toAxiLite4_logic_bridge` 227 and `ioBus_to_peripheral_bus_cc` 166; the rest in the LiteX top | 3 | Replaced by the first-party top's fixed AXI4-Lite interconnect ([D15](#mark-ii-decisions)) |
| `milan_axil_cdc`, the CPU-to-`milan_csr` crossing | LiteX top | 3 | Replaced by a first-party AXI4-Lite crossing built from the approved CDC primitives |
| The processor's memory paths: the CPU DMA port, `dma_bus`, three adapters, FSMs and crossings, and the `ppmem` observer | `dma_bridge_read_bridge` 105, `dma_bridge_write_bridge` 176 and `dma_filter_down_to_unified_mBus_cc` 104; the rest in the LiteX top | Switch-over, lane 1 | Removed, nothing in its place: the masters leave with the processor |
| DDR3: `ddrphy`, `sdram`, `litedramaxi2native_0` and the staged refresher; the CPU's memory port, its clock crossing, ready stage and width adapter; `_CRG`'s two 400 MHz `sys4x` clocks | `mem_toAxi4_logic_bridge` 225 and `unified_mBus_to_mem_toAxi4_up_widthAdapter` 136; the rest in the LiteX top | 1 | Removed, nothing in its place: main memory is on chip (D4) |
| BIOS ROM `rom`, 128 KiB, and the BIOS it holds | With `sram`, 18 RAMB36 ([#640](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545523624)) | Switch-over, lane 1 | Removed at the switch-over: the split build runs no BIOS and builds no integrated ROM ([split memory](SPLIT_CONTROL_MEMORY.md)). `ctrl_memory`'s `rom` banks hold the region and the reset entry until stage 3, then first-party Block RAM (the `ctrl_memory` row). From stage 1 the boot loader fills `rom` from the flash copy ([D18](#mark-ii-decisions)) |
| BIOS SRAM `sram`, 8 KiB | In those 18 RAMB36 | Switch-over, lane 1 | Removed at the switch-over: the split build builds no integrated SRAM. `ctrl_memory`'s `sram` banks hold the region until stage 3, then first-party Block RAM (the `ctrl_memory` row) |
| LEDs or GPIO; the `user_led0` pin | None built | - | No LiteX LED or GPIO block exists; `user_led0` is the datapath's identify output, a pin the top keeps |
| Split build: the firmware's memory `ctrl_memory`, LiteX `wishbone.SRAM` banks for `rom` and `sram`, their `wishbone.Decoder` and the error answer past the last bank | Not in the basis; 35.0 tiles mapped at 1x1 ([fit](SPLIT_CONTROL_MEMORY.md#5-fit)) | 3 | Replaced by first-party Block RAM in the top: main memory on chip (D4), which the boot loader fills ([D18](#mark-ii-decisions)). From stage 1, `rom` is filled from the flash copy, not the configuration image |
| Split build: `ctrl_mbx`'s LiteX parts, its `EventManager`, the CSR bank holding it and its millisecond tick | Not in the basis | 3 | The event manager and CSR bank are removed, nothing in their place: the firmware polls `KL_mbx`'s own status and reads no `ctrl_mbx` CSR. A first-party counter in the top replaces the tick |

The 29 generated FIFO RAMB36 belong to rows above.
Each leaves with the block that owns it.

### Console UART

[D20](#mark-ii-decisions) replaces the UART with a first-party one.
It has transmit and receive only, and no RTS/CTS.

Receive is polled, since no interrupt controller remains.
The firmware drains the whole receive buffer once per pass.

| Item | Value | Kind | Source |
|---|---|---|---|
| Line | 115,200 baud, 8 data bits, no parity, 1 stop bit: 10 bits a character | Basis build | `--uart-baudrate 115200` |
| Character time | 86.806 µs | Derived | 10 / 115,200 s |
| Console loss, LiteX UART with a 16-byte receive FIFO, polled, interrupts off, no BIOS | A 22-character line lost characters on 17 of 300 sends; a 14-character line lost none of 300 | Measured | [Stage 1 silicon probe](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6556743957) |
| What that loss shows | 16 characters fill that FIFO in 1.389 ms. A 14-character line never fills it, so the losses need the polled loop away for longer | Derived | 16 x 86.806 µs |
| Worst-case gap between two console polls | 2.0 ms: one pass, and every work pass fits the per-pass share | Bound, if the share holds | The share, 18 ms / 9 passes ([#665](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6514866239)), under T_svc = 20 ms ([#665](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6495692075)); both are #665's S2b work, [PR #810](https://github.com/kebag-logic/milan-fpga/pull/810), merged into dev-soft-core on 2026-11-13, not into dev |
| Characters that complete within that gap | 24 | Derived | 23 character times are 1.997 ms; 24 are 2.083 ms |
| Receive buffer | 32 bytes, the next power of two | Chosen, under the share | At least 24 |
| What 32 bytes hold | No gap shorter than 2.778 ms loses a character; a line of up to 32 characters fits whole at any gap | Derived | 32 x 86.806 µs |
| Under dev's T_svc = 10 ms | Dev states no per-pass share. Taking 10 ms as the gap, 116 characters complete, so the buffer would be 128 bytes, holding 11.111 ms | Derived | [FR_NFR.md 3.4.1](../reference/FR_NFR.md#341-control-service-budget-and-normative-timing); 115 character times are 9.983 ms, 116 are 10.069 ms |
| At 32x32 | The longest pass is estimated 1.7 to 5.9 ms over the share, so the 32-byte bound does not hold there | Estimate | [#665](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6569635407) |
| Beyond that bound | A pass over the share already breaks a service bound; console characters lost then are accepted | Rule | D20; console input ranks below the protocol work |

The share and the 20 ms budget come from S2b.
That #665 work, [PR #810](https://github.com/kebag-logic/milan-fpga/pull/810), merged into dev-soft-core on 2026-11-13.
Dev does not carry it.

Dev's requirements page, section 3.4.1, still proposes T_svc = 10 ms.
This line's [FR_NFR.md](../reference/FR_NFR.md#341-control-service-budget-and-normative-timing) states the approved 20 ms.
Taking 10 ms as the gap gives 128 bytes.

So 32 bytes holds only while passes fit the share.
If the share changes, derive the buffer again.

At 32x32, #665 estimates passes over the share.
There the loss rule applies, not the 32-byte bound.

Console input ranks below the protocol work.
Its handling never stretches a service bound.

Losing console characters beyond the stated bound is accepted.
Until stage 3, LiteX's 16-byte buffer stays: the measured case.

## Mark II Block RAM ledger

Today's image uses 87.5 tiles, measured above.
The LiteX top holds 47 RAMB36 of them.

Of those, 29 are generated FIFOs, 18 BIOS memory.
All 47 are gone once LiteX stage 3 ends.

The [stream-engine ledger](MARK_II_STREAM_ENGINES.md#block-ram-ledger-at-32x32) estimates the 32x32 image.

| Part | Tiles (estimate) | Basis |
|---|---:|---|
| Fabric at 32x32 | 27.0 | Stream engines, two ports, mailboxes, CSR and CPU; the render buffer sized for 192 kHz |
| Firmware memory at 64 streams | 113.0 | Linear from the measured M8a-1 two-interface points |
| No whole-image save staging | -11.5 | Append-only save path |
| gPTP daemon allowance | 16.0 | Not measured |
| **Total** | **144.5** | 23 tiles over the usable 121.5 |

Firmware memory, not LUTs, binds first at 32x32.
Measure its reductions before any lane relies on them.

## Mark II decisions

| Decision | Recorded outcome | Plan consequence |
|---|---|---|
| D10, target | [Owner, 2026-10-31 16:39](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545523624): below 20,000 LUTs at 32x32, whatever it takes | Replaces NFR-RES-01's 60 percent as the Mark II goal |
| D11, processor | [Owner, 16:33](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6545457321): removed; ADP, ACMP, MAAP, SRP, AECP and saved state are firmware only | No retained-fabric option; deleted at the switch-over; supersedes D9's all-fabric option |
| D12, shape | [Owner, 16:47](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545621753): 32x32, 16x16 logical streams, each redundant | Shared stream engines and a second port |
| D13, gPTP | [Owner, 16:51](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545655255) and [17:04](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545820658): `flexptpd`, its source and licence confirmed before adoption; timestamps in fabric on both ports. Not decided: the [core survey](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6551164172) proposes `kebag-logic/flexPTP` (MIT, a fork of `epagris/flexPTP`), branch `gptp` at `d116d3d` | Lever 6 taken; #665 F6; the surveyed fork serves one port per image, so one instance per port is [open decision 3](#open-owner-decisions) |
| D14, talker latency | [Owner, 17:04](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545820658): as fast as possible, ideally below 65 µs; [owner, 2026-11-01](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6558021030): 65 µs is a target | NFR-LAT-03; met with one base format at 16 reservations per port; exceeded by mixed formats, whose derived bounds are accepted and published; exceeded by some cases with [fewer reservations](MARK_II_STREAM_ENGINES.md#fewer-reservations-on-a-port), where no maximum is derived and 143.347 µs is reached, not a limit; no connection is refused because of these figures |
| D15, LiteX | [Owner, 17:21](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545999204): removed in three stages; as low as possible | The stages above, each measured |
| D16, lever order | [Owner, 16:40](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6545540394): least risky first, each measured before the next | The lane order below, except lever 2 after lever 3: a reading for the owner to confirm ([open decision 2](#open-owner-decisions)) |
| D17, save | [Owner, #823, 17:14](https://github.com/kebag-logic/milan-fpga/issues/823#issuecomment-6545924397): at most 0.5 s worst case at 32x32 | NFR-REL-03; append-only save path |
| D18, stage 1 boot | [Owner, 2026-11-02 07:21](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6575277828): the boot loader copies the firmware from QSPI flash into Block RAM, as planned | LiteX stage 1's boot loader; the image sits in its own flash slot (D21) |
| D19, LiteX blocks | [Owner, 2026-11-02 07:21](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6575277828): every LiteX peripheral is removed, not only DDR3 and the BIOS | The [block census](#litex-block-census): no LiteX block remains |
| D20, console UART | [Owner, 2026-11-02 07:22](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6575277828): the UART is a simple protocol and needs no RTS/CTS; a small first-party UART, transmit and receive only, replaces it | The [console UART](#console-uart): a polled receive buffer, 32 bytes under the S2b share |
| D21, firmware flash slot | [Manager, 2026-11-02](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6575277828): the firmware image gets its own flash slot, sized for the image, in a free erase-aligned range that is neither reserved (`journal`, `user`) nor used; the bitstream and AEM slots keep their offsets and budgets; the image does not go in the bitstream slot's tail, since that would tie its offset to the bitstream's size, which changes from build to build | The [stage 1](#stage-1-boot-and-bus) lane adds the slot to `FLASHBOOT_LAYOUT` and the generated layout page, and states its offset and budget there |

## Mark II lane sequence

Work starts after the merge train and the qualification pre-run.
Release fixes keep priority.

Each lane needs its own settled public scope and review.
Measurements queue serially; no heavy builds overlap.

| Order | Lane | Scope | Depends on | Saving, central (estimate) | Evidence |
|---:|---|---|---|---:|---|
| 0 | Charter | This plan, the requirements, the split and the stream-engine design | Owner approval of the requirement text | 0 | Documentation gates |
| 1 | Switch-over | F0 to F5 integrated; F1 on the append-only format of #823; processor and MAAP deleted | Bench qualification of the firmware | Basis to ~31.0k | Routed image; suites; bench; NFR-REL-03 |
| 2 | LiteX stage 1, lever 1 | Drop DDR3 (lane 1 already drops the BIOS memory); a boot loader filling `rom` from the firmware's QSPI flash copy (D18); the firmware's own flash slot (D21); masters on the SoC bus | Lane 1 | ~1.0k | Routed image; boot and persistence on the bench |
| 3 | Lever 3 | `milan_csr` consumer census, then reduction | Lane 1 | ~1.75k | CSR, host-tool and firmware suites |
| 4 | LiteX stage 2 | New MAC and QSPI cores as pinned donors | Survey; two reviews per core | Part of -1.75k | Core testbenches; save bound on the bench |
| 5 | LiteX stage 3, lever 2 | Plain SystemVerilog top | Lanes 2 and 4 | ~1.0k plus the rest of -1.75k | Rewritten simulation gates; routed image |
| 6 | Shared engines and second port | 32x32 datapath per the stream-engine design | Lane 4; #823 builder shapes | +2.75k | Talker latency taps on all talker streams, measured against the 65 µs target; cable pulls; the [open design items](MARK_II_STREAM_ENGINES.md#open-design-items) |
| 7 | Lever 4 | One CPU, no second hart; the split already builds one | Lanes 1 and 6; service bounds at 32x32 | 0 ([accounting](#lever-4-accounting)) | Service hooks at four times the 8x8 load |
| 8 | Lever 5 | MMCM servo in firmware | Lane 7 | ~1.0k | CRF lock and audio soak |
| 9 | Lever 6, F6 | `flexptpd` on the core, serving both ports; fabric engine deleted | Lane 7; open decision 3; the source and licence confirmed | ~5.2k | Whole gPTP qualification re-run |
| 10 | Close-out | Route at 32x32, timing, Block RAM, gate re-record | All above | No assumed saving | NFR-RES-01, NFR-LAT-03, NFR-REL-03 on the bench |

Dependencies put lanes 4 and 6 before lever 4.
The second port needs the new MAC.

Levers 4 to 6 keep the owner's least-risky-first order.
Each starts only after the previous routed measurement.

Lane 5 takes lever 2 after lever 3's lane 3.
That departs from D16; open decision 2 gives the reason.

## Open owner decisions

These Mark II questions wait for the owner.
No lane may assume an answer.

1. **Lever 5 against media ownership.**
   - Lever 5 moves the MMCM servo loop into firmware.
   - [NFR-SCOUT-02](../reference/FR_NFR.md#34-fabric-scale-out-and-future-ports) keeps media fabric-owned.
   - NFR-SCOUT-03 keeps audio deadlines on fabric handshakes.
   - The owner decides: amend those rows, or drop lever 5.
2. **Lever 2 through LiteX stage 3.**
   - D16 orders the levers 1, 2, 3.
   - Stage 3 replaces the bus and CSR banks.
   - Lever 2 would only slim them first.
   - So this plan credits lever 2 through stage 3.
   - Lever 2 then lands after lever 3.
   - That is a proposal, pending the owner's approval.
3. **`flexptpd` on two ports, and its source.**
   - The owner chose `flexptpd` on 2026-10-31.
   - The [core survey](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6551164172) proposes `kebag-logic/flexPTP`.
   - Its surveyed revision is branch `gptp` at `d116d3d`.
   - It keeps one global core state: one port per image.
   - Redundancy needs gPTP on both ports (#665 F6). One instance per port is one way.
   - The owner decides how, and confirms source and licence.

## Mark I plan history

Below is the Mark I plan against 38,040 LUTs.
They are measurement and decision history.

The Mark II sections supersede their target and lane order.
Levers L2, L6, L8 and L10 carry 2026-10-31 notes.

## Baseline recorded on dev `5603c353`

Source: [`pp_resource_baseline.json`](../../syn/ooc/pp_resource_baseline.json), all three `record` objects.
Each `measured` note identifies `a5ca6e5110d515bf5f894f87b94f9bf6f6836bbb`.
That is [#645](https://github.com/kebag-logic/milan-fpga/issues/645)/[#647](https://github.com/kebag-logic/milan-fpga/issues/647)'s measured merge of dev `6aa25dec`.
It uses processor `2ad2f845dd583f8310075fa2380cb60a04fd091a`.
Dev `5603c353137e90c1fa95429f6d00ef7a2298d9ee` carries those records unchanged.
This names the stored baseline, not a measurement of `5603c353`.
No new Vivado measurement was made for Rounds 1b-1d.

| Endpoint | LUT | FF | Slice | RAMB36 | RAMB18 | BRAM tiles | DSP | WNS / WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `route-1x1` | 50,267 | 54,413 | 15,779 | 74 | 27 | 87.5 | 14 | +0.299 / +0.031 |
| `ooc-1x1` | 23,179 | 19,779 | -- | 16 | 3 | 17.5 | 8 | -3.562 / +0.159 |
| `ooc-8x8` | 30,135 | 27,380 | -- | 21 | 5 | 23.5 | 8 | -2.278 / +0.159 |

The resource records omit LUTRAM; it is not zero.
The historical inventory below retains its separately measured LUTRAM column.
Standalone timing has unconstrained I/O and proves no integrated fit.
The 8x8 row is a scaling reference, not shipping acceptance.
The route leaves 71 slices and 47.5 physical BRAM tiles.
The 121.5-tile policy ceiling leaves 34 tiles of usable allowance.

[The source receipt](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-08-issues-645-and-647)
records the completed route and all four signoff corners.
Its source checkpoint is `alinx_ax7101_route.dcp` from that measurement.
The route log SHA-256 is
`94c0471debaa23a0fd20d9050298173facb997735ffa8bbf451f68cbd82de0ac`
(829,160 bytes).
The record's input SHA-256 values bind the measurement inputs:

| Endpoint | Input SHA-256 |
|---|---|
| `route-1x1` | `95a6cc95786fa743da28e2aa603d3a6af08200c86bf4bb7c452aeba7ec072c4c` |
| `ooc-1x1` | `2dd522bd12b3480a8817cf2bb3dd969ac7be6f3d80be70d13fe32ce5576011a5` |
| `ooc-8x8` | `5604984543f875b19f344900a8b183adf81281c02ba42517ff894502f7a07f0c` |

The recipe uses Vivado 2026.1 build 6511674, `xc7a100t-fgg484-2`.
Directives: `AreaOptimized_high`, `ExploreArea`, `ExtraPostPlacementOpt`, `AggressiveExplore`.
It uses the default seed, one synthesis worker, 32 general threads.
The standalone wrapper clock is 20 ns.
The historical route below predates this synthesis-worker recipe identity.
Its deltas therefore inform planning, not a comparable gate verdict.

### Current processor inventory

These are the source-scope references of [#696](https://github.com/kebag-logic/milan-fpga/issues/696)'s [first-draw re-baseline of 2026-10-10](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-10-issue-696-first-draw), the gate's record until [#708](https://github.com/kebag-logic/milan-fpga/issues/708) [adopted processor `2cbed0a9`](../findings/234_PP_SHADOW_AREA_BASELINE.md#re-baseline-of-2026-10-16-processor-2cbed0a9).
It measured lane head `bee1b0d7`, after its merge of dev `e8454e27`, with processor `2ad2f845`.
Against the baseline above, only the route figures changed; both standalone endpoints keep every figure.
The levers and the ledger keep the baseline's route figures.
The routed hierarchy is rebuilt and can absorb neighbouring logic.
Use standalone scopes to estimate removable source functionality.
Parent rows include descendants; never add both to a saving.
The [historical inventory](#inventory) supplies functions, clauses and construction.

| Scope relative to wrapper | Route LUT | OOC 1x1 LUT | OOC 8x8 LUT | Split disposition |
|---|---:|---:|---:|---|
| `wrapper` | 22,993 | 23,179 | 30,135 | Replaced after every control function qualifies |
| `u_pp` | 22,442 | 22,517 | 28,938 | Control functions move; retained fabric interfaces are reconnected |
| `u_pp/u_aecp` | 7,874 | 6,150 | 7,298 | F5; includes the following five children |
| `u_pp/u_aecp/u_d3` | 1,817 | 1,703 | 2,297 | F1/F5 saved-state ownership |
| `u_pp/u_aecp/u_dyn` | 1,289 | 134 | 497 | F5; fabric media state stays authoritative |
| `u_pp/u_aecp/u_store` | 980 | 1,026 | 1,119 | F5 validated image and names |
| `u_pp/u_aecp/u_ucpu` | 1,720 | 1,553 | 1,651 | F5; no second M10 credit |
| `u_pp/u_aecp/u_resp` | 338 | 432 | 416 | F5 response serving |
| `u_pp/u_notify` | 2,210 | 2,125 | 2,114 | F5 registry, notification and counter serving |
| `u_pp/u_srp` | 3,638 | 3,868 | 7,312 | F4; media admission enforcement remains in fabric |
| `u_pp/u_srp/u_encoder` | 1,351 | 1,479 | 1,466 | Included in SRP |
| `u_pp/u_srp/u_decoder` | 579 | 588 | 922 | Included in SRP |
| `u_pp/u_listener` | 1,452 | 1,560 | 1,681 | F3 ACMP listener |
| `u_pp/u_talker` | 624 | 823 | 1,472 | F3 ACMP talker |
| `u_pp/u_adp` | 386 | 523 | 696 | F0/F3 advertisement and discovery |
| `u_pp/u_originator` | 684 | 697 | 682 | F3/F5 originated transactions |
| `u_pp/u_nvm_shadow` | 792 | 808 | 780 | F1/F3 binding persistence |
| `u_pp/u_nvm_port` | 513 | 526 | 524 | F1 store and flash service |
| `u_nvm` | 487 | 581 | 1,116 | F1 replaces container backend |
| `u_pp/u_timer` | 881 | 906 | 1,631 | Hard deadlines remain fabric events; no saving credited |
| `u_pp/u_dispatch` | 670 | 887 | 908 | Replaced routing; no separate credit |
| `u_pp/u_trace` | 31 | 37 | 28 | Equivalent diagnostics retained; no credit |

The [#232](https://github.com/kebag-logic/milan-fpga/issues/232) registry, [#230](https://github.com/kebag-logic/milan-fpga/issues/230) SRP storage and [#639](https://github.com/kebag-logic/milan-fpga/issues/639) rings/listener changes
are already included; their savings cannot be subtracted again.
[#686](https://github.com/kebag-logic/milan-fpga/issues/686) also changed MAAP, before [#645](https://github.com/kebag-logic/milan-fpga/issues/645)/[#647](https://github.com/kebag-logic/milan-fpga/issues/647) refreshed the record.
[#696](https://github.com/kebag-logic/milan-fpga/issues/696) changed MAAP again before the current record.

## Baseline at dev `e6172750`

**Historical measurement, 2026-10-05.**
The tables in this section are not the Round 1b baseline.


### What changed since the gate's record

At `e6172750`, the gate's record described dev `54643724`.
The [budget](AREA_BUDGET.md#the-resource-gate) now holds a later record.
Since then dev changed one shipping-image input functionally: [`KL_crf_rx.sv`](../../hdl/ieee1722/crf/KL_crf_rx.sv) now scores a locked CRF input's unbind as one MEDIA_UNLOCKED ([#653](https://github.com/kebag-logic/milan-fpga/issues/653)).
[`KL_nvm_backend.sv`](../../hdl/milan/KL_nvm_backend.sv) gained a named constant with no logic, [`milan_datapath.sv`](../../hdl/milan/milan_datapath.sv) a comment, the builder a generation-time refusal ([#652](https://github.com/kebag-logic/milan-fpga/issues/652)), and [`syn/ooc/pp_baseline.py`](../../syn/ooc/pp_baseline.py) the `--integrated-clock` option.
No routed checkpoint of this tree existed on the host: the checkpoints there were processor-lane scratch parents and the in-flight second pin adoption.
So the shipping image was routed again here with the [#234 recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md), and `KL_pp_shadow` was synthesized out of context at 1x1.

### The routed shipping image

| Measurement | LUT | LUTRAM | FF | Slice | RAMB36 | RAMB18 | BRAM tiles | DSP | CARRY4 | WNS ns | WHS ns |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Gate record, dev `54643724` | 50,767 | - | 59,634 | 15,832 | 79 | 27 | 92.5 | 14 | 3,506 | +0.193 | +0.024 |
| This head, dev `e6172750` | 50,702 | 2,228 | 59,677 | 15,828 | 79 | 27 | 92.5 | 14 | 3,506 | +0.244 | +0.036 |
| This head minus the record | -65 | - | +43 | -4 | 0 | 0 | 0 | 0 | 0 | +0.051 | +0.012 |
| This head, percent of `xc7a100t` | 79.97 | - | 47.06 | 99.86 | 58.52 | 10.00 | 68.52 | 5.83 | - | - | - |

Against the gate's record the route exits 0 (`pp_resource_gate.py check --endpoint route-1x1`): 65 fewer LUTs, 43 more FFs and 4 fewer slices, block RAM and DSP unchanged, every routable net routed (106,639 of 106,639, none with a routing error).
All four signoff corners meet the [build gate](../integration/BUILDING.md#5-gates-before-a-build-is-good): the worst setup slack is +0.244 ns at the slow corners and the worst hold slack +0.036 ns at the fast corners.
The wrapper moved by +147 LUTs although no wrapper source changed: optimization moving with an unrelated change, which the gate prints without gating ([budget](AREA_BUDGET.md#the-resource-gate)).
The critical path starts at `u_pp/u_rx_validator/hdr_ctlr_eid_r_reg[11]` and ends at `u_pp/u_tx_arbiter`: 39 logic levels and 19.443 ns, 73 percent of it routing, inside the processor.
At `e6172750`, 22 slices were free.
Placement was the binding limit at that checkpoint.

### The routed hierarchy

The rebuilt hierarchy after cross-boundary optimization: its names describe placement, not source ownership, as the [#649 map](../findings/649_RESOURCE_MAP_AND_SENSITIVITY.md#the-map) explains.
LUT counts a LUT site that holds cells of two children once in each, so a parent can be smaller than the sum of its children.
Every row below is read from the map, which ties the image's totals to the route's own reports.
BRAM is in tiles, a RAMB36 counting one and a RAMB18 half.

| Scope | Block | LUT | LUTRAM | FF | RAMB36 | RAMB18 | BRAM tiles | DSP | LUT % of image |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| (image) | Whole image | 50,702 | 2,228 | 59,677 | 79 | 27 | 92.5 | 14 | 100.00 |
| `@own` | SoC: the LiteX top's own logic | 4,833 | 294 | 6,072 | 47 | 10 | 52 | 0 | 9.53 |
| `VexiiRiscvLitex_*` | SoC: the control hart | 3,522 | 122 | 4,736 | 2 | 5 | 4.5 | 0 | 6.95 |
| `KL_gptp_gmii_launch` | SoC: gPTP GMII launch | 186 | 0 | 317 | 0 | 0 | 0 | 0 | 0.37 |
| `KL_mac_rmon_events` | SoC: MAC event counters | 49 | 0 | 78 | 0 | 0 | 0 | 0 | 0.10 |
| `milan_datapath` | The datapath (non-CPU stack) | 42,138 | 1,812 | 48,474 | 30 | 12 | 36 | 14 | 83.11 |
| `milan_datapath/pp_shadow` | The protocol processor wrapper | 24,051 | 1,108 | 24,263 | 21 | 3 | 22.5 | 8 | 47.44 |
| `milan_datapath/pp_shadow/u_pp` | Processor top | 23,480 | 1,108 | 23,433 | 20 | 2 | 21 | 4 | 46.31 |
| `milan_datapath/pp_shadow/u_pp/u_srp` | SRP | 4,219 | 180 | 6,264 | 0 | 1 | 0.5 | 2 | 8.32 |
| `milan_datapath/pp_shadow/u_pp/u_srp/u_encoder` | SRP encoder | 1,320 | 168 | 1,062 | 0 | 0 | 0 | 0 | 2.60 |
| `milan_datapath/pp_shadow/u_pp/u_srp/@own` | SRP glue and timer FIFOs | 862 | 0 | 2,792 | 0 | 0 | 0 | 0 | 1.70 |
| `milan_datapath/pp_shadow/u_pp/u_srp/u_talker` | SRP talker FSMs | 612 | 0 | 672 | 0 | 0 | 0 | 0 | 1.21 |
| `milan_datapath/pp_shadow/u_pp/u_srp/u_decoder` | SRP decoder | 584 | 0 | 630 | 0 | 1 | 0.5 | 0 | 1.15 |
| `milan_datapath/pp_shadow/u_pp/u_srp/u_listener` | SRP listener FSMs | 419 | 0 | 667 | 0 | 0 | 0 | 0 | 0.83 |
| `milan_datapath/pp_shadow/u_pp/u_srp/u_admission` | SRP admission | 223 | 0 | 207 | 0 | 0 | 0 | 2 | 0.44 |
| `milan_datapath/pp_shadow/u_pp/u_aecp` | AECP engine | 7,451 | 218 | 3,500 | 6 | 0 | 6 | 1 | 14.70 |
| `milan_datapath/pp_shadow/u_pp/u_aecp/@own` | AECP dispatch and framing | 1,798 | 0 | 1,099 | 1 | 0 | 1 | 0 | 3.55 |
| `milan_datapath/pp_shadow/u_pp/u_aecp/u_ucpu` | AECP micro-coded engine | 1,720 | 132 | 495 | 3 | 0 | 3 | 0 | 3.39 |
| `milan_datapath/pp_shadow/u_pp/u_aecp/u_d3` | AECP saved-state writer | 1,405 | 0 | 485 | 0 | 0 | 0 | 0 | 2.77 |
| `milan_datapath/pp_shadow/u_pp/u_aecp/u_dyn` | AECP dynamic state | 1,265 | 0 | 467 | 0 | 0 | 0 | 0 | 2.49 |
| `milan_datapath/pp_shadow/u_pp/u_aecp/u_store` | AECP descriptor store | 974 | 86 | 694 | 2 | 0 | 2 | 1 | 1.92 |
| `milan_datapath/pp_shadow/u_pp/u_aecp/u_resp` | AECP response buffer | 334 | 0 | 260 | 0 | 0 | 0 | 0 | 0.66 |
| `milan_datapath/pp_shadow/u_pp/u_notify` | Notification, registry, lock | 3,118 | 96 | 3,299 | 0 | 0 | 0 | 0 | 6.15 |
| `milan_datapath/pp_shadow/u_pp/u_listener` | ACMP listener | 1,414 | 0 | 1,110 | 5 | 0 | 5 | 0 | 2.79 |
| `milan_datapath/pp_shadow/u_pp/u_talker` | ACMP talker | 689 | 56 | 517 | 0 | 0 | 0 | 0 | 1.36 |
| `milan_datapath/pp_shadow/u_pp/u_adp` | ADP | 442 | 48 | 471 | 0 | 0 | 0 | 1 | 0.87 |
| `milan_datapath/pp_shadow/u_pp/u_originator` | Originator | 721 | 20 | 885 | 0 | 0 | 0 | 0 | 1.42 |
| `milan_datapath/pp_shadow/u_pp/u_timer` | Timer service | 884 | 0 | 179 | 1 | 0 | 1 | 0 | 1.74 |
| `milan_datapath/pp_shadow/u_pp/u_dispatch` | Dispatch queues | 775 | 392 | 635 | 0 | 0 | 0 | 0 | 1.53 |
| `milan_datapath/pp_shadow/u_pp/u_nvm_shadow` | ACMP binding store | 790 | 98 | 1,118 | 0 | 0 | 0 | 0 | 1.56 |
| `milan_datapath/pp_shadow/u_pp/u_nvm_port` | NVM port | 439 | 0 | 127 | 0 | 0 | 0 | 0 | 0.87 |
| `milan_datapath/pp_shadow/u_pp/u_rx_validator` | RX validator | 543 | 0 | 751 | 0 | 1 | 0.5 | 0 | 1.07 |
| `milan_datapath/pp_shadow/u_pp/u_tx_slots` | TX slots | 341 | 0 | 135 | 1 | 0 | 1 | 0 | 0.67 |
| `milan_datapath/pp_shadow/u_pp/u_tx_arbiter` | TX arbiter | 200 | 0 | 182 | 0 | 0 | 0 | 0 | 0.39 |
| `milan_datapath/pp_shadow/u_pp/@own` | Processor top's own logic | 419 | 0 | 3,084 | 0 | 0 | 0 | 0 | 0.83 |
| `milan_datapath/pp_shadow/u_nvm` | Saved-state backend | 504 | 0 | 476 | 0 | 0 | 0 | 4 | 0.99 |
| `milan_datapath/g_gptp_plane.u_gptp_shadow` | gPTP plane | 4,999 | 508 | 5,899 | 3 | 3 | 4.5 | 4 | 9.86 |
| `milan_datapath/g_gptp_plane.u_gptp_shadow/u_engine` | gPTP engine | 3,804 | 464 | 3,638 | 1 | 1 | 1.5 | 4 | 7.50 |
| `milan_datapath/g_gptp_plane.u_gptp_shadow/u_engine/u_ucpu` | gPTP micro-coded engine | 2,083 | 132 | 728 | 1 | 1 | 1.5 | 4 | 4.11 |
| `milan_datapath/csr` | CSR plane | 2,907 | 0 | 2,141 | 0 | 2 | 1 | 0 | 5.73 |
| `milan_datapath/chan_map_capture` | Channel map, capture | 1,076 | 0 | 1,321 | 1 | 0 | 1 | 0 | 2.12 |
| `milan_datapath/g_mmcm_servo.mmcm_servo` | Media-clock servo | 899 | 0 | 814 | 0 | 0 | 0 | 0 | 1.77 |
| `milan_datapath/avtp_rx_monitor` | Stream Input counters | 942 | 0 | 1,353 | 0 | 1 | 0.5 | 0 | 1.86 |
| `milan_datapath/aaf_latency_tap_bank` | Latency taps (diagnostic) | 672 | 0 | 620 | 0 | 0 | 0 | 0 | 1.33 |
| `milan_datapath/aaf_packetizer` | AAF packetizer | 650 | 0 | 1,331 | 1 | 1 | 1.5 | 0 | 1.28 |
| `milan_datapath/@own` | Datapath's own logic | 562 | 0 | 2,850 | 0 | 0 | 0 | 0 | 1.11 |
| `milan_datapath/g_rx_filter.rx_filter` | RX address filter | 513 | 0 | 1,570 | 0 | 0 | 0 | 0 | 1.01 |
| `milan_datapath/avtp_rx_parser` | AVTP stream parser | 474 | 0 | 706 | 0 | 0 | 0 | 0 | 0.93 |
| `milan_datapath/g_tdm_render_live.g_master.chan_tdm_render` | TDM render lane | 499 | 0 | 623 | 3 | 0 | 3 | 0 | 0.98 |
| `milan_datapath/g_aaf_meter.aaf_clock_meter` | AAF clock meter | 488 | 32 | 630 | 0 | 0 | 0 | 0 | 0.96 |
| `milan_datapath/g_maap.maap_engine` | MAAP | 519 | 0 | 267 | 0 | 0 | 0 | 0 | 1.02 |
| `milan_datapath/render_setpoint` | Render set-point | 356 | 128 | 137 | 0 | 0 | 0 | 0 | 0.70 |
| `milan_datapath/media_grid_align` | Media grid align | 370 | 0 | 107 | 0 | 0 | 0 | 0 | 0.73 |
| `milan_datapath/crf_tx` | CRF talker | 313 | 0 | 311 | 0 | 0 | 0 | 1 | 0.62 |
| `milan_datapath/crf_rx` | CRF listener | 241 | 0 | 542 | 0 | 1 | 0.5 | 0 | 0.48 |
| `milan_datapath/talker_diag` | Stream Output counters | 136 | 0 | 359 | 0 | 0 | 0 | 0 | 0.27 |

### `KL_pp_shadow` at 1x1, out of context

The standalone synthesis attributes the wrapper in source terms, at the build's 20 ns clock ([recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md#standalone-measurements)).

| Sub-block | Instances | LUT | LUTRAM | FF | RAMB36 | RAMB18 | DSP |
|---|---|---:|---:|---:|---:|---:|---:|
| Wrapper total | `wrapper` | 24,332 | 1,242 | 25,345 | 21 | 3 | 8 |
| SRP | `u_pp/u_srp` | 4,573 | 186 | 6,439 | 0 | 1 | 2 |
| SRP talker FSMs | `u_pp/u_srp/u_talker` | 662 | 0 | 714 | 0 | 0 | 0 |
| SRP listener FSMs | `u_pp/u_srp/u_listener` | 420 | 0 | 667 | 0 | 0 | 0 |
| SRP encoder | `u_pp/u_srp/u_encoder` | 1,461 | 174 | 1,086 | 0 | 0 | 0 |
| SRP decoder | `u_pp/u_srp/u_decoder` | 589 | 0 | 630 | 0 | 1 | 0 |
| SRP admission | `u_pp/u_srp/u_admission` | 337 | 0 | 271 | 0 | 0 | 2 |
| ADP | `u_pp/u_adp` | 628 | 48 | 479 | 0 | 0 | 1 |
| ACMP talker | `u_pp/u_talker` | 894 | 56 | 551 | 0 | 0 | 0 |
| ACMP listener | `u_pp/u_listener`, `u_pp/u_lsn_admit` | 1,441 | 0 | 1,111 | 5 | 0 | 0 |
| AECP engine, total | `u_pp/u_aecp` | 5,598 | 220 | 3,500 | 6 | 0 | 1 |
| AECP dispatch and framing (own logic) | `u_pp/u_aecp/@own` | 1,416 | 0 | 1,098 | 1 | 0 | 0 |
| AECP micro-coded engine | `u_pp/u_aecp/u_ucpu` | 1,608 | 132 | 495 | 3 | 0 | 0 |
| AECP saved-state writer | `u_pp/u_aecp/u_d3` | 1,066 | 0 | 485 | 0 | 0 | 0 |
| AECP dynamic state | `u_pp/u_aecp/u_dyn` | 152 | 0 | 468 | 0 | 0 | 0 |
| AECP descriptor store | `u_pp/u_aecp/u_store` | 1,030 | 88 | 694 | 2 | 0 | 1 |
| AECP response buffer | `u_pp/u_aecp/u_resp` | 346 | 0 | 260 | 0 | 0 | 0 |
| Notification, registry and lock | `u_pp/u_notify` | 3,175 | 96 | 3,299 | 0 | 0 | 0 |
| Originator | `u_pp/u_originator` | 782 | 20 | 885 | 0 | 0 | 0 |
| Timer service | `u_pp/u_timer` | 910 | 0 | 179 | 1 | 0 | 0 |
| Dispatch queues | `u_pp/u_dispatch` | 896 | 516 | 815 | 0 | 0 | 0 |
| RX validator | `u_pp/u_rx_validator` | 538 | 0 | 789 | 0 | 1 | 0 |
| NVM port | `u_pp/u_nvm_port` | 452 | 0 | 127 | 0 | 0 | 0 |
| NVM manager arbiter | `u_pp/u_nvm_arb` | 13 | 0 | 4 | 0 | 0 | 0 |
| ACMP binding store | `u_pp/u_nvm_shadow` | 815 | 100 | 1,118 | 0 | 0 | 0 |
| Saved-state backend (wrapper) | `u_nvm` | 592 | 0 | 476 | 0 | 0 | 4 |
| Packet storage: RX pools | `u_pp/g_rx_pool[*].u_rx_slots` | 252 | 0 | 206 | 5 | 0 | 0 |
| Packet storage: TX slots | `u_pp/u_tx_slots` | 347 | 0 | 138 | 1 | 0 | 0 |
| TX arbiter | `u_pp/u_tx_arbiter` | 208 | 0 | 187 | 0 | 0 | 0 |
| Trace ring (diagnostic) | `u_pp/u_trace` | 37 | 0 | 18 | 1 | 0 | 0 |
| Processor top's own logic | `u_pp/@own` | 432 | 0 | 3,170 | 0 | 0 | 0 |
| Control-frame FIFO (wrapper) | `ctl_fifo` | 79 | 0 | 33 | 1 | 1 | 0 |

The run equals the gate's `ooc-1x1` record in every gated figure (`check --endpoint ooc-1x1` exits 0 with no movement): no wrapper input changed since dev `54643724`, and its sub-blocks match the [#234](https://github.com/kebag-logic/milan-fpga/issues/234) page's combination C.
The historical routed wrapper was 0.988 of it (24,051 LUTs).
Round 1b does not reuse that ratio as a calibration.
The two hierarchies attribute differently: the AECP dynamic-state store is 152 LUTs here and 1,265 in the routed hierarchy, which places other AECP logic under its name.

### After the second pin adoption

The second pin adoption ([#661](https://github.com/kebag-logic/milan-fpga/issues/661)) moves the processor to `ead80360`, which carries [#232](https://github.com/kebag-logic/milan-fpga/issues/232), [#230](https://github.com/kebag-logic/milan-fpga/issues/230) and [#639](https://github.com/kebag-logic/milan-fpga/issues/639).
Its lane published its measured image on 2026-10-05 ([REVIEW READY](https://github.com/kebag-logic/milan-fpga/issues/661#issuecomment-5990292142), head `42f65447`, on dev `506d91db`, which already carries [#653](https://github.com/kebag-logic/milan-fpga/issues/653)).
That evidence was under review when the original plan was written.
The later adopted records are in the current baseline above.

| Endpoint | LUT | FF | Slice | RAMB36 | WNS / WHS ns | Against the gate's record |
|---|---:|---:|---:|---:|---:|---|
| Route, second pin ([#661](https://github.com/kebag-logic/milan-fpga/issues/661)) | 50,318 | 54,214 | 15,789 | 74 | +0.108 / +0.036 | -449 LUT, -5,420 FF, -43 slices, -5 RAMB36 |
| Route, this head | 50,702 | 59,677 | 15,828 | 79 | +0.244 / +0.036 | -65 LUT, +43 FF, -4 slices |
| Standalone 1x1, second pin ([#661](https://github.com/kebag-logic/milan-fpga/issues/661)) | 23,178 | 19,776 | - | - | - | -1,154 LUT, -5,569 FF |
| Standalone 8x8, second pin ([#661](https://github.com/kebag-logic/milan-fpga/issues/661)) | 29,853 | 27,370 | - | - | - | -1,703 LUT, -6,567 FF |

So the adoption moves the route by -384 LUTs against this head and leaves 61 slices free.
The three area lanes' own routes, each measured against one base route with the C8, P2-P1 and C10 parent patches, explain most of it:

| Change | Base route LUT / FF | Head route LUT / FF | LUT change | FF change | Other |
|---|---:|---:|---:|---:|---|
| Processor `main` before the area lanes, with the parent patches, against the gate's record | 50,767 / 59,634 | 51,434 / 59,691 | +667 | +57 | C7, C8, P1, P2, [#143](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/143), C10 |
| [#232](https://github.com/kebag-logic/milan-fpga/issues/232), notification registry in distributed RAM (processor PR [#153](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/153)) | 51,434 / 59,691 | 50,671 / 57,660 | -763 | -2,031 | `u_notify` -927 LUT |
| [#230](https://github.com/kebag-logic/milan-fpga/issues/230), SRP timer FIFOs and walk storage (processor PR [#154](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/154)) | 51,434 / 59,691 | 51,005 / 57,262 | -429 | -2,429 | `u_srp` 4,340 to 3,711 LUT |
| [#639](https://github.com/kebag-logic/milan-fpga/issues/639), timer-arm rings and listener records (processor PR [#155](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/155)) | 51,434 / 59,691 | 51,152 / 58,598 | -282 | -1,093 | RAMB36 79 to 74 |
| The three added, as a projection | | 49,960 / 54,138 | -807 against the record | | |

The measured adoption is 358 LUTs and 76 FFs above that projection: the lanes' deltas do not add exactly, and processor PRs [#152](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/152) (tests) and [#157](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/157) (one GET_DYNAMIC_INFO classifier hunk) were in none of those routes.
The original ledger started from 50,318.
The [current ledger](#ledger) starts from the committed 50,267 record.

## Inventory

**Historical source inventory at `e6172750`.**
The clauses and implementation choices remain reference material.
Current measured processor costs appear in the current baseline above.
The split changes ownership as recorded in L2; standards stay binding.

Every hierarchy of the routed image above 500 LUTs, in the rebuilt hierarchy's names; the image itself is left out, and a parent whose only large child is that child shares its row.
"Set by the standard" is the part of the cost a Milan or IEEE clause fixes: a state machine's existence, a field's width, a count's minimum.
"Implementation choice" is the part this design chose: how state is stored, how many copies of the logic exist, how wide an internal path is.
Clauses are IEEE 1722.1-2021, IEEE 1722-2016, IEEE 802.1Q-2018, IEEE 802.1AS-2011 and Milan v1.2.

**Protocol processor**

| Hierarchy | LUT | FF | Protocol function and clause | How it is built | Set by the standard | Implementation choice |
|---|---:|---:|---|---|---|---|
| `milan_datapath` | 42,138 | 48,474 | the whole fabric endpoint below the SoC: the protocol processor, the gPTP plane, AVTP/AAF/CRF media, the CSR plane | one module with the blocks below and its own per-stream registers | see the blocks | see the blocks |
| `milan_datapath/pp_shadow` | 24,051 | 24,263 | The ATDECC entity: ADP, ACMP, AECP, SRP, the saved-state backend (1722.1 clauses 6 to 9; Milan v1.2 Sections 4.2.7 and 5) | `KL_pp_shadow` around `protocol_processor_top`, the NVM backend and the control-frame FIFO | the protocols and their state | one engine per protocol, contexts per stream |
| `.../pp_shadow/u_pp` | 23,480 | 23,433 | `protocol_processor_top`: every engine below, the packet engine and the timer-arm queues | one engine per protocol around a shared RX parser, TX slot pool and timer service | the protocols | one engine per protocol; its own logic holds the timer-arm queues in flip-flops at this head ([#639](https://github.com/kebag-logic/milan-fpga/issues/639) moves them to distributed RAM) |
| `.../u_pp/u_aecp` | 7,451 | 3,500 | AECP AEM commands and responses (1722.1 clauses 7.4 and 9; Milan v1.2 Section 5.4) | a dispatch cone, the micro-coded engine, the dynamic-state store, the descriptor store over DRAM, the saved-state writer and the response-buffer DMA | the served command set, the response formats, the dynamic state Milan lets a controller set | the dispatch decode in logic, dynamic state in flip-flops |
| `.../u_aecp/@own` | 1,798 | 1,099 | command dispatch and AECPDU framing | a pop-time opcode decode feeding the microcode address, operand staging and the TX slot writer | the opcode set and PDU layout | the decode as a logic cone rather than a dispatch ROM |
| `.../u_aecp/u_ucpu` | 1,720 | 495 | executes every AEM command's microprogram | four-stage pipeline, 16 x 64 operand file in distributed RAM, 2,048 x 48 microcode in three RAMB36 | none | the engine itself: it is the time-multiplexed form L1 extends |
| `.../u_aecp/u_d3` | 1,405 | 485 | saving and restoring the non-binding dynamic state (Milan v1.2 Sections 5.3.5.1, 5.3.7.1, 5.3.8.1, 5.3.11.1) | a hardwired record writer per group with debounce, framing and restore transaction | which values survive power loss | a second record manager beside the binding manager, hardwired |
| `.../u_aecp/u_dyn` | 1,265 | 467 | the settable dynamic state (Milan v1.2 Sections 5.3.5, 5.3.7, 5.3.8, 5.3.11, 5.3.12) | flip-flop fields behind a read multiplexer addressed by field | the set of values and their widths | flip-flops rather than a RAM table |
| `.../u_aecp/u_store` | 974 | 694 | READ_DESCRIPTOR and the name table (1722.1 Section 7.4.5; Milan v1.2 Section 5.3.13) | index map in distributed RAM, line and names in block RAM, a DRAM read master | the descriptors and names served | the image in DRAM, the index in distributed RAM |
| `.../u_pp/u_notify` | 3,118 | 3,299 | registered controllers, the entity lock and unsolicited notifications (Milan v1.2 Sections 5.3.4.1, 5.3.4.2, 5.4.5; 1722.1 Sections 7.4.2, 7.4.37, 7.4.38) | at this head, a 16 x 128-bit registry in flip-flops with 16 parallel identity compares, pending-class vectors per controller, throttle stamps ([#232](https://github.com/kebag-logic/milan-fpga/issues/232) moves the registry to distributed RAM) | at least 16 controllers, each with its own sequence ID; 60 s lock | parallel compares and flop storage |
| `.../u_pp/u_listener` | 1,414 | 1,110 | the ACMP listener state machine (Milan v1.2 Section 5.5.3; 1722.1 clause 8) | already one event-at-a-time executor over per-sink records, a ROM transition matrix and hardwired action primitives, records in five RAMB36 at this head ([#639](https://github.com/kebag-logic/milan-fpga/issues/639) moves them to distributed RAM) | the state machine and the ACMPDU | hardwired actions and a 376-bit record |
| `.../u_pp/u_talker` | 689 | 517 | the stateless ACMP talker responder and the destination-MAC gate (Milan v1.2 Sections 5.5.2.7, 5.5.4) | response logic and one gate per source | the four responses | per-source gate replication |
| `.../u_pp/u_timer` | 884 | 179 | every protocol timer: MRP, ACMP and AECP timeouts, ADP valid time, the lock | prescalers, a millisecond timebase, a 61-slot deadline RAM swept one slot per cycle | the timers and their values | per-slot armed flip-flops and wide modular compares |
| `.../u_pp/u_dispatch` | 775 | 635 | per-protocol command queues between the parser and the engines | four queues of wide transaction records in distributed RAM (depths 4, 4, 4, 2) | none | one queue per protocol |
| `.../u_pp/u_nvm_shadow` | 790 | 1,118 | saving and restoring each sink's binding (Milan v1.2 Sections 5.3.8.1, 5.5.3) | capture of the listener's record writes, a preload face, a record serializer | which binding fields survive power loss | a hardwired manager of its own |
| `.../u_pp/u_originator` | 721 | 885 | entity-initiated commands: ACMP PROBE_TX, AECP CONTROLLER_AVAILABLE, their retries and timeouts | an in-flight table matched on key and sequence ID | sequence IDs, one retry, the timeouts | a separate table and matcher |
| `.../u_pp/u_rx_validator` | 543 | 751 | the shared receive front end: address and EtherType gates, subtype demux, common-header extraction, the MRP bypass | a beat-wise parser | the address, EtherType and header rules | one parser for every protocol, already shared |
| `.../u_pp/u_srp` | 4,219 | 6,264 | the MSRP and MVRP participant (802.1Q-2018 clauses 10, 11, 35; Milan v1.2 Section 4.2.7) | stream FSMs per context, a vector decoder, an encoder with pending tables, admission, VLAN and Domain | one applicant and registrar per declared attribute, the exact three-field match, the MRP timers | every context evaluated in parallel every cycle |
| `.../u_srp/u_encoder` | 1,320 | 1,062 | MRPDU vector encoding, one MRPDU per application per join tick (802.1Q-2018 Sections 10.8, 35.2.2) | two pending tables in distributed RAM, run detection, three- and four-packed coding | the PDU format and the aggregation rule | table storage and parallel run compares |
| `.../u_srp/@own` | 862 | 2,792 | SRP glue: the event merge, the service port and the timer-arm FIFOs | at this head the two FIFOs are one flop array ([#230](https://github.com/kebag-logic/milan-fpga/issues/230) moves them to distributed RAM) | none | the FIFO storage |
| `.../u_srp/u_talker` | 612 | 672 | the talker-side applicant and registrar per source (802.1Q-2018 Tables 10-3, 10-4; Milan v1.2 Section 4.2.7.2.2) | one FSM pair per context, evaluated in parallel | the state machines | parallel evaluation per context |
| `.../u_srp/u_decoder` | 584 | 630 | MRPDU vector decoding and its malformed-PDU tolerance (802.1Q-2018 Section 10.8.1.2; Milan v1.2 Section 4.2.7.1) | a byte-serial walker emitting one value per cycle | the PDU grammar | none of note |
| `.../pp_shadow/u_nvm` | 504 | 476 | the saved-state backend ([#70](https://github.com/kebag-logic/milan-fpga/issues/70)) | record framing and the KLJ2 container over the NVM port | which state is saved | a fabric backend |

**The rest of the datapath**

| Hierarchy | LUT | FF | Protocol function and clause | How it is built | Set by the standard | Implementation choice |
|---|---:|---:|---|---|---|---|
| `milan_datapath/g_gptp_plane.u_gptp_shadow` | 4,999 | 5,899 | gPTP (802.1AS-2011; Milan v1.2 Section 4.2.6), the product's time owner | a receive tap and FIFO, a byte-serial engine (parser, micro-coded handlers, TX slot, timer), egress timestamp return, the publication bank | the state machines, message formats, servo inputs | its own micro-coded engine, a 64-bit ALU |
| `.../g_gptp_plane.u_gptp_shadow/u_engine` | 3,804 | 3,638 | the gPTP engine (`KL_gptp_engine`, gPTP processor submodule) | parser, micro-coded handlers, TX slot, an 8-slot timer and the engine's state regions | as above | as above |
| `.../u_engine/u_ucpu` | 2,083 | 728 | the gPTP handlers | a superset of the AECP engine with 64-bit arithmetic | none | a second engine beside the AECP one |
| `.../u_engine/@own` | 852 | 2,158 | the engine's state regions | flip-flops and distributed RAM behind the engine's state port | the per-port state | storage form |
| `.../g_gptp_plane.u_gptp_shadow/@own` | 614 | 985 | the plane's integration: byte serializer, gear-up, publication | width converters and registers | none | the width conversion |
| `milan_datapath/csr` | 2,907 | 2,141 | the CSR plane (REQ-CSR-01, REQ-CSR-02) | inert RW words in a block RAM shadow; a live read multiplexer over every status face; snapshot registers | nothing in Milan; the register map is this product's ABI | the read multiplexer's shape |
| `milan_datapath/chan_map_capture` | 1,076 | 1,321 | talker channel mapping (Milan v1.2 Section 5.3.9) | a map RAM and one source multiplexer per pair slot | the mapping semantics | per-slot multiplexers |
| `milan_datapath/g_mmcm_servo.mmcm_servo` and its own logic | 899 | 814 | the media-clock actuator for CRF and AAF following (Milan v1.2 Section 7; 1722-2016 clause 10) | servo arithmetic and an MMCM reconfiguration port driver | the following behaviour | dedicated arithmetic |
| `milan_datapath/avtp_rx_monitor` | 942 | 1,353 | the Stream Input counters (Milan v1.2 Section 5.3.8, Table 5.6) | per-stream counters and their event logic in flip-flops | twelve 32-bit counters per stream input | flip-flop counters |
| `milan_datapath/aaf_latency_tap_bank` and its `g_ltap.aaf_latency_taps` | 672 | 620 | diagnostic stage-latency taps (no protocol function) | per-stage timestamp chains | none | the whole block (L6) |
| `milan_datapath/aaf_packetizer` | 650 | 1,331 | AAF talker framing (1722-2016 clause 7; Milan v1.2 Section 6) | a framer with pair injection | the PDU format | none of note |
| `milan_datapath/@own` | 562 | 2,850 | the datapath's own registers and glue | per-stream registers outside the blocks | none | registers kept at the top |
| `milan_datapath/g_maap.maap_engine` | 519 | 267 | MAAP, dynamic stream destination addresses (1722-2016 Annex B) | one hardwired state machine with its timers, random draw and PDU builder | probe, defend and announce, the address range | a dedicated engine (L2 would move it) |
| `milan_datapath/g_rx_filter.rx_filter` and its `mac_cam` | 513 | 1,570 | receive address filtering (REQ-MAC-02) | a ternary CAM in flip-flops | REQ-MAC-02 (a MUST) | the CAM in flip-flops |

**The SoC side**

| Hierarchy | LUT | FF | Function | How it is built | Set by the standard | Implementation choice |
|---|---:|---:|---|---|---|---|
| `@own` (the LiteX top) | 4,833 | 6,072 | DDR3 controller and PHY, the SoC bus and CSR banks, the management MAC, UART, SPI flash, the BIOS ROM and SRAM, generated FIFOs | one flat generated module | nothing in Milan | DDR3 main memory (L11a), the FIFO storage (L3) |
| `VexiiRiscvLitex_*` | 3,522 | 4,736 | the control hart (NFR-SCOUT-01: one hart; in the split placement RV32IM, 16 KiB two-way instruction cache, 8 KiB data cache) | the VexiiRiscv core and its bus bridges | nothing in Milan | the core choice (L11b) |
| `VexiiRiscvLitex_*/vexiis_0_logic_core` and its own logic | 1,148 | 1,041 | the RV32I pipeline itself | an in-order pipeline with its register file | nothing in Milan | the core |
| `VexiiRiscvLitex_*/@own` | 696 | 1,807 | the netlist's own glue: bus adapters, clock-domain FIFOs, the interrupt and timer blocks | generated interconnect | nothing in Milan | replaced with the core in L11b |

## Levers

The [ledger](#ledger) owns the current numerical estimates.
Historical measurements support estimates; none proves a redesigned image fits.
Every lane measures its actual delta before adopting a saving.
All implemented paths must preserve wire semantics and normative ordering.
D1/D3 permit bounded internal latency changes with reviewed equivalence evidence.

### L1 Shared sequencing in retained fabric control

ACMP/ADP sequencing and SRP L1b are superseded by F0-F5.
M3 retains only the AECP/notification/record-manager residual for fabric AECP.
Its estimate is 2,600 LUTs (1,500-3,600), zero in the default image.
The ledger derives it from current standalone scopes, less engine overhead.

**Risk: high.** Shared sequencing changes contention and internal latency.
Each response path needs a deterministic bound under maximum fan-out.
**Verification:** processor suites and campaigns at their recorded counts;
PDU/port-transaction differential checks; parent consumers, `pp_shadow`,
`nvm_cosim`, `milan_dp`, capture bounds and bench compliance.
Cycle-pinned tests are retargeted under review, never removed.
The interface index remains in all contexts.

### L2 Default control split

F0-F5 transfers ADP, ACMP, MAAP, SRP and AECP control ownership.
F1 supplies flash validation, boot apply and transactional write-back.
The [split contract](../ARCHITECTURE_HW_SW_SPLIT.md) keeps one owner per function.
The [mailbox contract](MAILBOX_SPLIT.md) provides filtered packet mailboxes and events.
The earlier CSR-only interface proposal is superseded.

**Saving:** estimated 14,000 LUTs, range 11,500-16,000.
The ledger shows disjoint removal references and all cost allowances.
The measured mailbox skeleton costs 3,102 LUTs and six BRAM tiles.
F0-F4 code is present at the assigned dev revision.
Presence does not establish integrated, bench-qualified operation.
The [SoC wiring](../../sw/litex/milan_soc.py) builds the split datapath when `--ctrl-mailbox` is given.
At `CTRL_SPLIT_P = 1`, [`milan_datapath.sv`](../../hdl/milan/milan_datapath.sv) builds neither `KL_pp_shadow` nor `KL_maap`, and `KL_mbx_cdc` joins it to the mailbox (#665).
Since the flip (#665 S13) the AX7101 default build is split; the all-fabric build keeps `KL_pp_shadow` until the full qualification.

**What leaves after qualification:** the selected protocol engines, their
private tables, notification and descriptor serving, and fabric NVM serialization.
The complete flip removes `KL_pp_shadow` from the default build.
Equivalent settings, counters, diagnostics and media controls must remain accessible.
Framing, timestamps, ingress filtering, hard-deadline event timers, gPTP,
AVTP/AAF/CRF, media admission and physical audio stay in fabric.
A software protocol owner must not become a software media path.

**Risk: high.** Target service time, ring backlog, flash interference,
firmware capacity and F5 qualification remain implementation obligations.
The [owner's memory decision](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6081706413) replaces the earlier approximately 128 KB budget.
F5's limit is now 224 KB, including AECP.
The [ruling](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6101485877) binds it: up to 56 RAMB36 as mapped.
The [memory ledger](#firmware-and-block-ram-ledger) includes the measured preflight and packing risk.
Measure linked code, data, stack, static pools and saved-state staging.
The current ROM parameter does not establish Mark II capacity.

**Verification:** F0 mailbox tests on both adapters, filter mutation campaigns,
F1 store tests, F2-F5 unit and differential protocol suites,
RV32 execution and the [service hooks](../reference/FR_NFR.md#342-control-service-test-hooks).
Prove each path's service bound, min(T_svc = 20 ms, its ceiling), under bounded ingress, SRP churn,
full rings, all recipients, flash activity and delayed events.
Prove wire deadlines separately; mailbox commit is insufficient evidence.
Retain all-fabric suites and compare reused stimuli at unchanged counts.
Bench acceptance covers every stream, counters and audio soak.
Unqualified functions remain all-fabric until their acceptance passes.

**2026-10-31, [D11](#mark-ii-decisions):** the processor is then deleted.
No fabric placement survives the switch-over; nothing is maintained twice.

### L3 RAM-friendly retained tables

M2 covers retained SoC FIFOs, identified below after D4.
**Saving:** 200 LUTs (100-400), reduced from the original 800.
M2 measured 34 LUTs post-synthesis and no extra tile ([M2 intermediate measurement](#m2-intermediate-measurement)).
The old inventory included processor tables removed by L2.
gPTP belongs to M7; media context tables belong to M6.
The historical RAM census motivates this target.
[#639](https://github.com/kebag-logic/milan-fpga/issues/639) illustrates storage tradeoffs, not these FIFOs' measured savings.
Budget up to two extra tiles, subject to measured primitive counts.

[The SoC wiring](../../sw/litex/milan_soc.py) names the surviving scope:

| Retained object | Purpose after D4 | M2 treatment |
|---|---|---|
| `MilanMAC.tx_sf` payload and parameter FIFOs | Gapless complete-frame transmission | Already synchronous block-RAM storage; no credit for its earlier conversion |
| `MilanMAC.mac_tx_cdc`, `MilanMAC.mac_rx_cdc` | MAC/datapath crossings at distinct clocks | Inspect residual storage and control; retain buffering and paired reset |
| `milan_axil_cdc` AW/W/B/AR/R FIFOs | CPU-to-datapath CSR crossing at distinct clocks | Inspect shallow storage and control; preserve AXI-Lite ordering and coherent snapshots |

D4 removes DDR3, not the MAC or CSR crossings.
The estimate is an aggregate target for this surviving scope.
It is not a measured per-FIFO saving.
Preserve widths, depths, throughput, reset behavior and clock-domain contracts.
The implemented conversion and its LUT saving still need proof.
Already inferred block RAM supplies no second conversion credit.

Exclude LiteDRAM bank-machine, command, read and write queues.
Exclude `memory_port_cdc*` and CPU-internal bridge FIFOs under M8.
Exclude `descmem_*`, `respmem_*` and `nvmmem_*` crossings under L2/M8.
Their retained-AECP variants remain those lanes' responsibility.
Mailbox rings belong to L2.
Media/gPTP tables belong to M6/M7.
Reconcile the actual post-D4 export before assigning any M2 saving.

**Risk: medium.** Same-cycle reads may prevent block RAM inference.
**Verification:** per-array lockstep and negative controls, owning suites,
both shapes, primitive mapping and integrated route.
Read latency changes require D3's deterministic bounds.

### L4 Entity-derived widths

Wire IDs, addresses, sequence numbers and counters retain standard widths.
Only implementation indices can narrow from the generated entity shape.
The historical 200-LUT estimate is included in M3's residual.
It receives zero default-split credit.
[#233](https://github.com/kebag-logic/milan-fpga/issues/233) already found shipping stream geometry fully derived.

**Risk: low. Verification:** boundary indices, all supported shapes,
refusals and owning suites; unchanged wire bytes.

### L5 Remaining specialization items

VLAN reference widths, descriptor lines and queue depths need measurement.
The original 30-100 LUT estimate remains reference material only.
SRP's work leaves with F4; AECP residue belongs to M3.
Neither adds another default-split credit.
Depth reductions require burst/backpressure evidence and protocol capacity.
GET_DYNAMIC_INFO still requires its 524-byte response capacity.

**Risk: low to medium. Verification:** owning SRP, notification,
dispatch and AECP suites, including worst-case backlog.

### L6 Diagnostics retained

D2 rejects diagnostic pruning from the shipping image.
The earlier 700-LUT opportunity is dropped, with zero saving.
Latency taps, probe information and equivalent control diagnostics remain.
Milan counter producers were never optional diagnostic prunes.
The split's integration allowance includes retained control observability.

**Verification:** diagnostic readback, counter coherence and builder presence checks.
No implementation lane is opened to disable them.

**2026-10-31:** the [measured basis](#mark-ii-measured-basis) keeps 2,204 diagnostic LUTs.
They stay by D2, read through `milan_csr`.

### L7 SRP shared evaluator

F4 replaces M4 and L1b/L7 in the default plan.
The historical 450-LUT estimate is not an additional saving.
A supported fabric SRP implementation may revisit it separately.

**Risk: medium.** Serialized event handling changes internal latency.
**Verification:** SRP suites/campaigns at both shapes, event stalls,
MRP timers and bench protocol checks under D3.

### L8 CSR read path

M5 restructures the existing live-status read mux and snapshots.
**Saving:** 600 LUTs (400-1,000), from the historical 2,907-LUT block
and [#649](https://github.com/kebag-logic/milan-fpga/issues/649)'s 2,893 fixed plus 211-per-stream OOC model.
New split-interface logic is charged to L2, not saved again here.
M5 saved 121 LUTs routed and 127 post-synthesis in its scope ([M5 intermediate measurement](#m5-intermediate-measurement)).

**Risk: medium.** Snapshot coherence and AXI-Lite latency must hold.
**Verification:** CSR, `tcam_csr`, `milan_dp`, firmware host tests,
register-map checks and boot readback in both placements.
Register addresses, widths and reset values remain unchanged by M5.

**2026-10-31, lever 3:** `milan_csr` keeps only information and diagnostics.
The owner estimates 1.75k LUTs saved, after a census.

### L9 Media context tables

M6 owns listener/talker counters, channel-map capture and the render stage (the set-point, since #632 the presentation stage).
**Saving:** 600 LUTs (400-900), from the historical routed inventory
and [#649](https://github.com/kebag-logic/milan-fpga/issues/649)'s per-stream OOC marginals of 208, 317 and 205.
These datapath functions remain fabric-owned in the split.

**Risk: medium.** Read-modify-write hazards can break coherent counters.
**Verification:** `avtp_rxmon`, `tkdiag`, `chmap_capture`, `render_queue`,
`milan_dp`, GET_COUNTERS, wrap/reset and concurrent update cases.
No M2 table credit overlaps these arrays.
M6 measured 418 LUTs post-synthesis and no extra tile ([M6 intermediate measurement](#m6-intermediate-measurement)).

### L10 Fabric gPTP

M7 moves eligible gPTP tables into block RAM or narrows indices.
**Saving:** 500 LUTs (300-700), based on 464 historical LUTRAM LUTs.
M7 measured 107-253 LUTs and one freed tile ([M7 intermediate measurement](#m7-intermediate-measurement)).
Dual-read operand files remain where required.
M10 shares gPTP and AECP execution only in retained-fabric AECP builds.
Its estimated 1,200 LUTs (900-1,500) has zero default-image credit.
F5 already removes the AECP engine in the split.

**Risk:** medium for tables; high for shared execution and turnaround.
**Verification:** gPTP processor suites, `gptp_plane`, `gptp_shadow`,
`gptp_txts`, `milan_dp_gptp`, timestamp/CDC checks and [#117](https://github.com/kebag-logic/milan-fpga/issues/117) bench evidence.
M10 additionally proves arbitration and worst-case gPTP turnaround.
Audio and gPTP deadlines remain independent of firmware service.

**2026-10-31, [D13](#mark-ii-decisions):** the fabric gPTP engine leaves, 5,194 LUTs.
Both ports keep timestamps; M7 and M10 earn nothing more.

The gPTP deadline rule above holds only until F6.
F6 then states each path's firmware service bound.

### L11 The SoC side

D4 approves on-chip main memory instead of DDR3.
M8a sizes [#70](https://github.com/kebag-logic/milan-fpga/issues/70)/F1 staging to the selected shape's container.
**Saving:** 1,000 LUTs (400-1,500), repriced in Round 1c.
The [historical census](../findings/649_RESOURCE_MAP_AND_SENSITIVITY.md#the-soc-tops-own-logic) reports pre-packing LUT cells.
Its controller has 823; its PHY has 873.
The 1,696 cells do not identify packed LUT sites.
Another 3,231 anonymous LUT cells have no assigned owner.
Their DDR share is unknown and receives zero credit.

The estimate uses explicit packing and replacement assumptions:

| Case | Named cells retained as LUT sites | Replacement debit, LUT | Net calculation | Rounded saving |
|---|---:|---:|---|---:|
| Conservative | 50 percent | 400 | `1,696 * 0.50 - 400 = 448` | 400 |
| Central | 75 percent | 250 | `1,696 * 0.75 - 250 = 1,022` | 1,000 |
| Optimistic | 100 percent | 100 | `1,696 - 100 = 1,596` | 1,500 |

Each result rounds down to the preceding hundred LUTs.
The packing shares bracket paired and unpaired named cells.
Replacement allowances cover on-chip decode, arbitration and storage control.
These are planning assumptions, not measured conversion ratios or bounds.
Shared sites or larger replacement logic can erase that saving.
Anonymous DDR logic could instead increase the measured saving.
M8a must replace these assumptions with a routed delta.
M0s and M9 retain independent primitive and memory-capacity checks.
M8a replaces the existing CPU memory allocation within the owner's 224 KB, up to 56 RAMB36 as mapped.
It must reconcile that reuse against the [memory ledger](#firmware-and-block-ram-ledger).
The lane owns its memory-map migration and both placement contracts.

D5 conditionally approves a smaller cacheless RV32I control hart.
**Saving:** 1,700 LUTs (1,300-2,200).
This includes 300-600 retained bridge LUTs.
The original same-part `AreaOptimized_high` OOC pricing was:

| Core/netlist | LUT | FF | BRAM tiles |
|---|---:|---:|---:|
| Shipping VexiiRiscv netlist, including bus bridges | 3,066 | 5,017 | 4.5 |
| VexRiscv Min | 843 | 791 | 1 |
| PicoRV32 minimal | 1,051 | 549 | 0 |

These are isolated netlists, not integrated replacement measurements.
**Risk: high.** CPU service and on-chip capacity can invalidate estimates.
Prove 8x8 capture <= 24.5 ms with [`check_nvm_capture.py`](../../scripts/check_nvm_capture.py).
Keep boot timing and recheck service under filtered SRP churn.
A smaller core failing those conditions is reverted.

**Verification:** firmware host tests, `nvm_cosim` and `nvm_capture_cpu`.
Also run builder/deploy gates and target service hooks.
Repeat bench boot and persistence checks.
The all-fabric option still needs its response and staging memory.
Neither 8x8 nor F5 memory fit is established.

### L12 Functional prunes excluded

RX filtering, loopback, media-clock servo, CRF and rendering remain.
Milan's 16-controller minimum remains in either placement.
MAAP's protocol remains required; F2 relocates its implementation.
No protocol surface is removed to achieve area savings.

## Ledger

### M0s step-1 intermediate status

The [step-1 assignment](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6086604096) first requires integrated F0-F4 placement.
Inspection at assigned base `7c1b52be` fails that prerequisite.
The [mailbox adapter](../../sw/litex/milan_soc.py) holds packet and event inputs idle.
Its outgoing packet stream has no datapath consumer.
The [datapath](../../hdl/milan/milan_datapath.sv) still instantiates the wrapper unconditionally.
The [MAAP firmware contract](../../sw/firmware/ctrl/maap/README.md) leaves placement integration outstanding.
Firmware presence therefore earns no engine-removal credit.

| Intermediate checkpoint | LUT / FF / slices | RAMB36 / RAMB18 | WNS / WHS | Disposition |
|---|---|---|---|---|
| M0s step 1, F0-F4 with fabric AECP | Not measured | Not measured | Not measured | STOP: parent integration must connect the datapath |

No route was started; no new resource figure is claimed.
At that base the last accepted gate record was #645/#647's 50,267 LUTs and 74/27 RAM primitives.
[#696](https://github.com/kebag-logic/milan-fpga/issues/696) then re-recorded it twice, to 50,013 LUTs with 74/27 unchanged.
[#708](https://github.com/kebag-logic/milan-fpga/issues/708) then re-recorded it at processor `2cbed0a9`, to 49,613 LUTs and 74/25.
[#771](https://github.com/kebag-logic/milan-fpga/issues/771) then re-recorded it at processor `93fb0b2d` and FPGA-gPTP `55680bff`, under an [owner exception](https://github.com/kebag-logic/milan-fpga/issues/771#issuecomment-6333175429), to 50,759 LUTs and 74/25.
[#632](https://github.com/kebag-logic/milan-fpga/issues/632) then re-recorded it for the media clock phase alignment, under two owner exceptions ([block RAM](https://github.com/kebag-logic/milan-fpga/issues/632#issuecomment-6309313685); [LUT, FF and slices](https://github.com/kebag-logic/milan-fpga/pull/770#issuecomment-6357449062)), to 51,259 LUTs, 15,835 slices and 74/27.
[#799](https://github.com/kebag-logic/milan-fpga/issues/799) then re-recorded it at processor `f65c8ff7`, under an [owner decision](https://github.com/kebag-logic/milan-fpga/issues/799#issuecomment-6460917634), to 52,012 LUTs, 15,780 slices and 74/27.
[#845](https://github.com/kebag-logic/milan-fpga/issues/845) then re-recorded it at processor `92100657`, under a [maintainer decision](https://github.com/kebag-logic/milan-fpga/issues/845#issuecomment-6689114981), to 52,529 LUTs, 15,835 slices and 74/27.
[#843](https://github.com/kebag-logic/milan-fpga/issues/843) then re-recorded it at FPGA-gPTP `1616fc8f`, under the same decision, to 53,221 LUTs, 15,834 slices and 74/27.
[#851](https://github.com/kebag-logic/milan-fpga/issues/851) then re-recorded it at processor `044cb25f` on that pin, the first image with all four lab fixes, to 53,428 LUTs, 15,829 slices and 74/27.
[#854](https://github.com/kebag-logic/milan-fpga/issues/854) has since re-recorded it for the all-fabric tap's control-frame drop count, now at 53,534 LUTs, 15,820 slices and 74/27; that record is the comparison anchor, and the ledger keeps the baseline figures.
These are stored figures, not measurements of this lane.
The partial memory ledger still requires actual allocation and reconciliation.
Neither the 50-tile firmware estimate nor complete-wrapper reclamation proves fit.
The 121.5-tile ceiling and 10 percent reserve remain binding.

Step 2 supplies [selected-placement measurement support](../testing/PP_SHADOW_BASELINE_RECIPE.md#selected-placement-measurements).
It names `all-fabric`, `f0-f4` and `full-split` explicitly.
Split runs check retained engines before implementation and after routing.
The gate refuses mismatched placement or incomplete population evidence.
Whole-image comparisons retain the existing tool/flow identity and policy.
Both all-fabric standalone references remain independent and unchanged.
The acceptance schema, thresholds and records are unchanged.
Only M9 re-records acceptance.

The parent integration lane must connect ingress, egress and events.
It must select F0-F4 firmware and remove the corresponding engines.
Media controls, counters and saved-state ownership must remain connected.
Then repeat this prerequisite check and route the selected image.
That route must replace this missing measurement with actual figures.

### M2 intermediate measurement

[Lane M2](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6095827337) changes the storage of the [L3](#l3-ram-friendly-retained-tables) crossings.
Each MAC crossing keeps its 72-bit payload in one RAMB36.
Its `first` and `last` flags move to LUTRAM, freeing a RAMB18.
The CSR W and R FIFOs take those two RAMB18s.
AW and AR stay in LUTRAM; B's storage was already trimmed.
Depths, widths, read latency, clock domains and resets are unchanged.

Both routes follow the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md#integrated-measurements) with the gate's flow identity:

| Measurement | LUT | FF | Slices | RAMB36 / RAMB18 | WNS / WHS, ns |
|---|---:|---:|---:|---:|---|
| Base route at dev `e8454e27` | 50,267 | 54,413 | 15,779 | 74 / 27 | +0.299 / +0.031 |
| M2 route at `4177835c` | 50,139 | 54,354 | 15,771 | 74 / 27 | +0.306 / +0.019 |
| Routed delta | -128 | -59 | -8 | 0 / 0 | +0.007 / -0.012 |
| Post-synthesis delta, same runs | -34 | -61 | - | 0 / 0 | - |

The base route equals #645/#647's `route-1x1` record, the gate record at dev `e8454e27`, in every gated figure; [#696](https://github.com/kebag-logic/milan-fpga/issues/696)'s 50,013-LUT re-record has since replaced it.
Against that record, the M2 route passes with no failing endpoint; it also passes against #696's record.
The changed arrays account for 44 LUTRAM sites: eleven RAM32M fewer.
Post-synthesis, the netlist also gains 10 logic LUTs in the CPU's AXI-Lite bridge.
The other routed logic movement lies in untouched blocks, mostly the wrapper.
That movement is not a reproducible saving.

The reproducible saving is 34 LUTs, below the 200 (100-400) estimate.
The changed arrays' whole LUTRAM footprint was 72 sites.
M2 adds no block-RAM tile; its +2 ledger allowance is unused.
The cumulative tables keep the planning figure until the week-4 re-measure.
M2 does not re-record the gate under D7.

### M7 intermediate measurement

[Lane M7](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6097272538) changes the storage of five fabric gPTP plane tables.
Their function, widths, depths and read latency are unchanged.

| Table | Before | After, routed |
|---|---|---|
| Tap frame FIFO, 256 beats | 74 bits with eight `tkeep` bits: RAMB36 + RAMB18 | 69 bits with the highest lane: one RAMB36 |
| Transmit frame FIFO, 256 beats | 73 bits with eight `tkeep` bits: RAMB36 + RAMB18 | 69 bits with the lane count: one RAMB36 |
| Egress ledger type, sequence and tag, 8 x 21 | Flip-flops read through LUT multiplexers | 4 RAM32M + 1 RAM32X1D, one read port at the head |
| Egress result queue, 8 x 89 | Flip-flops read through LUT multiplexers | 16 RAM32M + 1 RAM32X1D, read at the head |
| Engine timer deadlines, 8 x 32 | Flip-flops read through a LUT multiplexer | 5 RAM32M + 2 RAM32X1D, read at the sweep slot |

The engine's message bank stays in distributed RAM.
A block-RAM bank on the two freed RAMB18 was routed first, at `ba350298`.
Its read result must merge with the state port's register.
That merge fans out into three micro-CPU consumers.
Placed, the engine level gained 165 logic LUTs for 86 LUTRAM sites freed.
The remaining tables were not converted: `rf_r` reads three ports at once, `ann_ctx_r` is written with the bank, `scratch_r` would need the bank's output merge, `evq_pd_ctx_r` is read 144 bits whole, and `evq_r` and the TX slot already sit at their primitive's depth.
`tsf_r` (32 x 64, one write, one read) could take the two freed RAMB18 for at most 44 LUTRAM sites, at the cost of a one-cycle lag on its debug output; that option is left to a manager decision.

Both routes follow the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md#integrated-measurements) with the gate's flow identity:

| Measurement | LUT | FF | Slices | RAMB36 / RAMB18 | WNS / WHS, ns |
|---|---:|---:|---:|---:|---|
| Base route at dev `e8454e27` | 50,267 | 54,413 | 15,779 | 74 / 27 | +0.299 / +0.031 |
| Block-RAM bank route at `ba350298` | 50,339 | 53,156 | 15,775 | 74 / 27 | +0.091 / +0.014 |
| M7 route at `49e1ce48` | 49,898 | 53,220 | 15,773 | 74 / 25 | +0.122 / +0.019 |
| Routed delta, M7 against base | -369 | -1,193 | -6 | 0 / -2 | -0.177 / -0.012 |

The base route equals the `route-1x1` record at dev `e8454e27` in every gated figure; [#696](https://github.com/kebag-logic/milan-fpga/issues/696) has since replaced that record.
Against the dev `e8454e27` record, the M7 route passes with no failing endpoint.
Its worst setup path lies in the SoC's write buffer, outside the plane.

| Scope | Routed LUT delta | Post-synthesis LUT delta | Out of context |
|---|---:|---:|---:|
| gPTP plane | -229 | -253 | -107 |
| Untouched processor wrapper | -414 | -449 | - |
| Rest of the image | +274 | +358 | - |

The untouched blocks move more than the plane does.
So the image delta is mapping movement, not a reproducible saving.
The plane figures range from 107 to 253 LUTs.
Against the 500 (300-700) estimate, the saving is below range.
The reproducible gains are 1,149 plane FFs and one block-RAM tile.
The cumulative tables keep the planning figure until the week-4 re-measure.
The gate record stays unchanged under D7.

### Default split saving basis

All savings below are estimates of the integrated 1x1 image.
The baseline's standalone rows avoid cross-boundary routed attribution.
The following rows are disjoint; AECP already includes its children.
Only the full qualified split receives the complete credit.

| Removed function | OOC 1x1 LUT basis | Ownership after flip |
|---|---:|---|
| ADP | 523 | F0/F3 |
| ACMP listener and listener admission | 1,561 | F3 |
| ACMP talker | 823 | F3 |
| Originator | 697 | F3/F5 |
| ACMP binding store | 808 | F1/F3 |
| SRP | 3,868 | F4; fabric admission cost reserved below |
| AECP, including microcode, descriptor and D3 stores | 6,150 | F5/F1 |
| Notification | 2,125 | F5; hardware counter producers stay |
| NVM port and arbiter | 542 | F1 |
| Wrapper NVM backend | 581 | F1 |
| **Disjoint wrapper subtotal** | **17,678** | Does not credit remaining wrapper logic |
| Parent MAAP | **429** | F2; measured [#686](https://github.com/kebag-logic/milan-fpga/issues/686) route reference |
| **Gross reference** | **18,107** | Mixed measurement contexts, not a routed delta |

MAAP's 429-LUT reference is recorded in [AREA_BUDGET](AREA_BUDGET.md#the-resource-gate).
It predates [#645](https://github.com/kebag-logic/milan-fpga/issues/645)/[#647](https://github.com/kebag-logic/milan-fpga/issues/647); its uncertainty is included below.
Processor MAAP is excluded; shipping uses parent MAAP.
Removing source instances does not guarantee their attributed routed saving.
AECP measures 8,084 routed and 6,150 standalone.
Its dynamic child measures 1,440 routed and 134 standalone.
The larger routed figures are deliberately not removal credits.

| Added or retained cost | Central LUT debit | Basis |
|---|---:|---|
| Packet mailboxes and Wishbone adapter | 3,102 | [Measured F3 round-3 skeleton](MAILBOX_SPLIT.md#measured-area): 2,946 FF, 1 RAMB36 + 10 RAMB18, no DSP, +0.402 ns WNS at 100 MHz |
| Remaining integration and retained interfaces | 1,000 | Estimate, 500-2,000: ingress/egress CDC, media settings/licences, admission enforcement, coherent counter/status faces and retained diagnostics |
| Mapping allowance | 0 | Estimate +/- 1,500 for source attribution, changed CPU region decode and integrated optimization |

The allowance includes SRP admission: 345 LUTs standalone.
It also includes the owner's 200-400-LUT control-register estimate.
Those are not independently subtracted elsewhere.
Mailbox timers, filter, rings and arbitration already cost 3,102.
No second cost is added for those same blocks.
Shared timers, trace, pools and dispatch receive no saving credit.
The remaining 5,501 wrapper LUTs receive no removal credit.
That residual includes processor MAAP, absent from shipping.
It is not a guaranteed reserve or an additional saving.

Central arithmetic: `18,107 - 3,102 - 1,000 = 14,005`.
Round down to **14,000 LUTs saved**.
Conservative arithmetic: `18,107 - 3,102 - 2,000 - 1,500 = 11,505`.
Optimistic arithmetic: `18,107 - 3,102 - 500 + 1,500 = 16,005`.
Use **11,500-16,000** as the rounded planning range.
The old 6,800-7,300 estimate covered fewer functions.
It assumed cheaper mailboxes.
It is superseded, not added to this estimate.

Credited source rows release 6.5 BRAM tiles before replacement.
The mailbox needs six; net credit is 0.5 tiles.
The wrapper's full 17.5 tiles require proven removal.
F5 needs an image, state and firmware memory census.
M8 must fit within the unchanged 121.5-tile ceiling.
The full route, primitive counts and service timing remain unmeasured.

### Firmware and block RAM ledger

The [owner decision](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6081706413) allocates about 50 RAMB36 tiles to firmware.
The [F5 ruling](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6081705916) sets its linked-image limit at 224 KB, AECP included.
This supersedes the approximately 128 KB figure.
The device still reserves 13.5 of its 135 tiles.
The usable ceiling remains 121.5 tiles.
The [ruling on M8a's STOP](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6101485877) binds the owner's 224 KB: up to 56 RAMB36 as mapped.
Because M8a is split-placement only, its ledger takes the conditional release below.

The [F5 sizing preflight](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6081556432) used dev `5603c353`.
It linked existing protocol code with the F1 store retained.
It contained neither AECP nor its descriptor image.

| Preflight shape | Linked span, bytes | Status |
|---|---:|---|
| Shipping 1x1, one interface | 94,688 | Size fixture; AECP absent |
| Largest supported shape, two interfaces | 147,360 | Size fixture; AECP absent |

The largest fixture has 56,948 text and 3,458 rodata bytes.
Data is zero; BSS is 78,744 bytes, including static pools.
Its stack reservation is 8,192 bytes.
Those sections total 147,342 bytes; link alignment adds 18.
Do not add the pools to BSS again.
These are measured link spans, not an irreducible minimum.
They establish neither F5 completion nor mapped RAMB36 counts.

The 50-tile figure uses approximately 4.5 KB per RAMB36.
That is raw capacity; mapping can expose less usable storage.
224 KiB is 56 tiles at 4 KiB usable each; the ruling makes that the limit.
[M8a-1](SPLIT_CONTROL_MEMORY.md#5-fit) reports the usable bytes and allocated primitives.

This ledger first withholds the wrapper's remaining 11 tiles.
It credits only the same removed scopes as L2's LUT basis.
RAMB18 counts as half a tile; deltas carry their signs.
The firmware row replaces CPU memory, so replacement storage counts once.

| Item | RAMB36 delta | RAMB18 delta | Tile delta | Image tiles after |
|---|---:|---:|---:|---:|
| Recorded route at `a5ca6e51` | 74 | 27 | 87.5 | 87.5 |
| L2 credited removals: AECP and SRP storage | -6 | -1 | -6.5 | 81 |
| Measured mailbox replacement | +1 | +10 | +6 | 87 |
| M8a-1: BIOS ROM and SRAM not built in the split, measured at `e8454e27` | -18 | 0 | -18 | 69 |
| M8a-1: firmware allocation as mapped, 8x8 with two interfaces | +53 | +2 | +54 | 123 |
| M2 maximum additional allocation | +2 | 0 | +2 | 125 |
| Conditional release of remaining wrapper storage, split only | -10 | -2 | -11 | 114 |
| S2c: the split CPU's 4 KiB instruction cache, split only, out of context | +1 | +1 | +1.5 | 115.5 |
| S2b: the split CPU's 8 KiB data cache and its coherent fabric, split only, out of context | +3 | +5 | +5.5 | 121 |
| S2b: the split CPU's instruction cache from 4 KiB direct-mapped to 16 KiB two-way, split only, out of context | +3 | 0 | +3 | 124 |

The base and wrapper counts come from the [route record](../../syn/ooc/pp_resource_baseline.json).
The [mailbox measurement](MAILBOX_SPLIT.md#measured-area) supplies its debit.
The [earlier SoC census](../findings/649_RESOURCE_MAP_AND_SENSITIVITY.md#the-soc-tops-own-logic) reported BIOS ROM/SRAM at 18 RAMB36 and one RAMB18.
M8a-1 measured 16 + 2 RAMB36 and no RAMB18 at `e8454e27`.
The census's RAMB18 is the 49-byte identifier memory, which stays.
The split builds neither BIOS memory, so no boot memory is retained outside the allocation.
The allocation contains the stack, pools, shape-sized staging, descriptor image and alignment.
Its 54 tiles are Vivado's mapping of the 8x8 two-interface image's banks, linked at `8ab2b539`.
Vivado trims constant ROM bit columns and puts one sparse 512-word ROM bank, with the region's bank decode and read multiplexer, in 169 LUT cells.
With every bank in block RAM, the same banks take 55 tiles.
No separate smaller-core RAM saving is credited.

Arithmetic in tiles: `87.5 - 6.5 + 6 - 18 + 54 + 2 = 125`.
The conditional release subtracts eleven once, giving 114.
With every bank in block RAM: `126`, and 115 after the release.
The split CPU's instruction cache then adds 1.5 ([#665 S2c](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6421463860)): 115.5, or 116.5 with every bank in block RAM.
It is the CPU's own memory, outside the firmware allocation, measured out of context on the product split CPU netlist ([split control memory](SPLIT_CONTROL_MEMORY.md#7-the-cpus-instruction-cache)).
The split CPU's RV32M ([#665 S2b round 3](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6445197853)) adds no tile; out of context it adds 399 LUTs, 243 FFs and 4 DSP48E1 slices to that netlist ([split control memory](SPLIT_CONTROL_MEMORY.md#8-the-cpus-multiply-and-divide)), a split-only debit the LUT estimates do not yet carry.
Its data cache ([#665 S2b round 4](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6460942408)) then adds 5.5: 121, or 122 with every bank in block RAM.
Two RAMB36 are the cache's bank; the rest is the coherent fabric the DMA port makes the generator build: a second CPU-to-bus crossing and the hub ([split control memory](SPLIT_CONTROL_MEMORY.md#9-the-cpus-data-cache)).
Out of context it also adds 1,063 LUTs and 1,888 FFs to that netlist, a split-only debit the LUT estimates do not yet carry either.
Its instruction cache then grows to 16 KiB two-way ([#665 S2b round 8](https://github.com/kebag-logic/milan-fpga/issues/665#issuecomment-6492443864)) and adds 3: 124, or 125 with every bank in block RAM.
The cache's data takes four RAMB36 where the 4 KiB cache took one; its tags stay in the core's RAMB18 ([split control memory](SPLIT_CONTROL_MEMORY.md#13-the-larger-fetch-l1-and-the-record-mover)).
It is CPU memory outside the 224 KB firmware allocation, so the images' plans do not change with it.
The split placement's record mover on the mailbox host port uses no block RAM; its logic is a split-only debit the LUT estimates do not yet carry.
These memory entries grant no additional LUT saving.
The LUT estimates remain 31,667 central and 27,567-35,867 across the range.
They depend on fitting the credited RAM conversions within the ledger.

Before the conditional release, with M2's unused +2 allowance, the total is 3.5 tiles over 121.5.
The split takes the release: 114 tiles leaves 7.5 below that ceiling.
With every bank in block RAM, 115 leaves 6.5.
With the split CPU's instruction cache, 115.5 leaves 6.0, and 116.5 leaves 5.0.
With its data cache too, 121 leaves 0.5, and 122 is 0.5 over the ceiling.
With the 16 KiB two-way instruction cache, 124 is 2.5 over, and 125 is 3.5 over.
All but 122, 124 and 125 leave the separate 13.5-tile reserve untouched; those take 0.5, 2.5 and 3.5 of it.
None of these numbers proves integrated fit; M8a-2's route does.
Unpriced M6 RAM conversions and integration buffers consume that allowance.
Each lane must debit them before accepting its LUT saving.
M7's measured route frees one tile instead: 74 RAMB36 and 25 RAMB18.
The table above keeps the recorded 87.5 tiles until M9 re-records.
Keeping the BIOS ROM and SRAM would add 18: 143 and 132.
Both exceed the ceiling, which is why the split builds neither.

**What gives way for the ruled 56-tile firmware allocation:** the remaining wrapper storage.
These disjoint scopes are outside the six AECP tiles and SRP half-tile:

| Released fabric scope, relative to wrapper | RAMB36 | RAMB18 | Tiles |
|---|---:|---:|---:|
| `u_pp/g_rx_pool[0,1,2,4,5].u_rx_slots`, five separate pools | 5 | 0 | 5 |
| `u_pp/u_mrp_strip` | 1 | 0 | 1 |
| `u_pp/u_tx_slots` | 1 | 0 | 1 |
| `u_pp/u_timer` | 1 | 0 | 1 |
| `u_pp/u_trace` | 1 | 0 | 1 |
| `u_pp/u_rx_validator` | 0 | 1 | 0.5 |
| `ctl_fifo` | 1 | 1 | 1.5 |
| Total | 10 | 2 | 11 |

Full-split integration must remove these stores before claiming their capacity.
Debit every replacement event, queue or diagnostic store separately.
Equivalent observability remains required by D2.
The measured mailbox already supplies its own queues and timers.
Do not credit its storage or these released stores twice.
At 56 firmware tiles, the conditional total becomes 116 tiles.
It leaves 5.5 below the ceiling, before other unpriced debits.
With the split CPU's instruction cache it is 117.5, 4.0 below.
With its data cache too it is 123, 1.5 over.
With the 16 KiB two-way instruction cache it is 126, 4.5 over.
M2's measured MAC/CSR FIFO conversion adds no tile, so deferring it frees none.
Beyond that allowance, defer new M6/M7 block-RAM conversions first.
Keep their existing storage and reprice the associated LUT savings.
No media buffer, diagnostic function or protocol capacity is pruned.
If these trades still exceed 121.5, the manager must commission further redesign.

Partial placement retains AECP's six tiles and any still-used wrapper stores.
At the measured 54 firmware tiles, its pre-release total is `125 + 6 = 131`.
That is 9.5 tiles over the ceiling, before extra fabric-AECP staging.
M0s must substitute measured firmware use and actual retained storage.
A partial route cannot borrow the full split's reclamation credits.
The all-fabric option needs its own complete memory reconciliation.

**Checkpoint evidence:** both M0s routes, the default flip and M9 report this ledger.
Record linked text, rodata, data, BSS, stack and static pools.
Count pools once; report alignment, descriptor images and staging separately.
Cover shipping and largest supported shapes, at one and two interfaces.
Report allocated RAMB36/RAMB18, usable bytes and unused firmware capacity.
Name the five largest BSS consumers and a reduction option each.
F5 implements no reductions outside AECP's own footprint.
Publish whole-image LUT, FF, RAMB36/RAMB18 and timing at each routed checkpoint.
Reconcile removals, replacement debits and actual firmware allocation against 121.5.
The default flip requires firmware resident in block RAM and the reserve intact.
Missing measurements or an exceeded ceiling cannot qualify the flip.

### M8a-2: the integrated split route

[#870](https://github.com/kebag-logic/milan-fpga/issues/870) (#665 S9) routed the complete split for the first time.
The image is the shipping 1x1 config at `control.placement: split`, built by the builder's split recipe.
It builds no DDR3, main RAM or processor memory bridge (decision D4, [split control memory](SPLIT_CONTROL_MEMORY.md#4-boot-console-and-diagnostics)).
Its control firmware is the target platform's image, linked against the export's own CSR map.
The route follows the [M0s recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md#selected-placement-measurements) at `full-split`, with the gate's tool and flow identity.
Its census holds the mailbox and gPTP, and none of the wrapper and the five fabric protocol engines.
The first route, exported at `5d6d2835`, missed the timing floor.
#870's second round (the ruling, issuecomment-6779934014) cut two mailbox paths for timing only.
The register read is decoded from an offset registered at its request ([bus adapters](MAILBOX_SPLIT.md#bus-adapters-and-the-hard-core)).
The receive ring write port and the published head are registered ([rings](MAILBOX_SPLIT.md#rings-records-and-events)).
That round routed the image again from one new synthesis checkpoint, exported at `3ba76ae7`, and still missed the floor.
The third round (the ruling, issuecomment-6788700325) cut three more, for timing only: the receive ring port's address and word are registered without the write decision, the receive verdict acts a mailbox clock after it is taken ([the ingress filter](MAILBOX_SPLIT.md#the-ingress-filter)), and the register read multiplexer is the AND-OR of one-hot selects ([bus adapters](MAILBOX_SPLIT.md#bus-adapters-and-the-hard-core)).
It routed the image from one more synthesis checkpoint, exported at `a2690e68`.
No later commit of #870 changes that netlist.
A host reset cut the recipe route's session in placement, after it had written that checkpoint, so all three directives were placed and routed from the checkpoint, the recipe's among them.
Every routable net is routed in every directive of every round, none with an error.
At the recipe's directive: 66,578 of 66,578, then 66,913 of 66,913, then 67,358 of 67,358 (67,354 and 67,333 at the other two directives in round 3).

| Measurement | LUT | LUTRAM | FF | Slice | RAMB36 | RAMB18 | BRAM tiles | DSP | CARRY4 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Gate record, all-fabric `route-1x1` | 52,012 | - | 53,707 | 15,780 | 74 | 27 | 87.5 | 13 | 3,631 |
| Split route, first round, the recipe's `ExtraPostPlacementOpt` | 29,277 | 1,035 | 39,060 | 12,767 | 56 | 32 | 72 | 5 | 2,290 |
| Split route, second round, the same directive | 29,302 | 1,034 | 39,229 | 12,899 | 56 | 32 | 72 | 5 | 2,295 |
| Split route, third round, the same directive | 29,377 | 1,034 | 39,235 | 12,671 | 56 | 32 | 72 | 5 | 2,295 |
| Third round minus the record | -22,635 | - | -14,472 | -3,109 | -18 | +5 | -15.5 | -8 | -1,336 |
| Third round, percent of `xc7a100t` | 46.34 | 5.44 | 30.94 | 79.94 | 41.48 | 11.85 | 53.33 | 2.08 | - |

Against the first round the second round's cuts cost 25 LUTs, 169 FFs and 132 slices.
They are the registered read offset with its own copy of the window decodes, and the registered ring write port.
The published heads and the read-back's registered address make up the rest.
Against the second round the third round's cuts cost 75 LUTs and 6 FFs, and 228 slices fewer: the four verdict registers and the wider state, and the read multiplexer's selects.

**Timing, every signoff corner, by placement directive** ([#818](https://github.com/kebag-logic/milan-fpga/issues/818)'s three, each round's own synthesis checkpoint and the default seed):

| Placement directive | Round | Slow corners WNS / WHS, ns | Fast corners WNS / WHS, ns | Setup endpoints below 0 | LUT | FF | Slice |
|---|---|---|---|---:|---:|---:|---:|
| `ExtraPostPlacementOpt`, the recipe's | first | -0.078 / +0.065 | +1.687 / +0.030 | 11 | 29,277 | 39,060 | 12,767 |
| `ExtraTimingOpt` | first | +0.002 / +0.102 | +1.636 / +0.036 | 0 | 29,314 | 39,059 | 13,634 |
| `AltSpreadLogic_high` | first | -0.061 / +0.102 | +1.636 / +0.036 | 8 | 29,297 | 39,063 | 13,638 |
| `ExtraPostPlacementOpt`, the recipe's | second | +0.000 / +0.057 | +1.660 / +0.019 | 0 | 29,302 | 39,229 | 12,899 |
| `ExtraTimingOpt` | second | **+0.021** / +0.102 | +1.636 / +0.036 | 0 | 29,359 | 39,232 | 13,679 |
| `AltSpreadLogic_high` | second | -0.003 / +0.102 | +1.636 / +0.036 | 4 | 29,361 | 39,239 | 13,684 |
| `ExtraPostPlacementOpt`, the recipe's | third | **+0.274** / +0.102 | +1.636 / **+0.036** | 0 | 29,377 | 39,235 | 12,671 |
| `ExtraTimingOpt` | third | +0.089 / +0.064 | +1.641 / +0.036 | 0 | 29,462 | 39,235 | 13,584 |
| `AltSpreadLogic_high` | third | +0.153 / +0.082 | +1.641 / +0.036 | 0 | 29,455 | 39,235 | 13,581 |

The slow corners are 0 C and 85 C, and so are the fast; each pair reads the same.
The second round's best, `ExtraTimingOpt`, met timing by 0.021 ns, 0.009 ns under the gate's +0.030 ns floor, and that round stopped for a decision.
Every path below +0.030 ns, in all three directives, was inside `KL_mbx` at the 100 MHz bus clock, `milansoc_crg_clkout0`:
- from the receive block's picked channel, `u_rx/channel_r`, through the free space and the drain decision to the reset pins of the ring write port's address and data registers (+0.021 ns over 17 logic levels), and through the frame's verdict to the reset of its term fields (+0.025 ns over 21) and to RX_DROP's enable (-0.003 ns over 22);
- the register read multiplexer from the registered offset, `rd_off_r`, to `reg_rdata_r` (+0.000 ns over 19 levels, 74 percent of its delay routing), the generated if-chain built as a priority multiplexer.

The third round meets the gate at every directive, and the recipe's is the best.
`ExtraPostPlacementOpt` meets timing by 0.274 ns at the slow corners, and its hold slack is +0.036 ns at the fast; both are at or above the round's +0.030 ns floor, on the same directive and the one checkpoint.
So the split route meets the [target](#target)'s timing gate (#870, acceptance 1).
No path from or to the receive block, `KL_mbx/u_rx`, is among the bus clock's setup paths the route's timing report lists in any directive: the 10 worst within the bus clock, and the 10 worst into it from the Ethernet receive clock under their datapath-only bound.
Both slow signoff corners' reports list 5 of each, and none is in `u_rx` either.
The worst paths left:
- `ExtraPostPlacementOpt`: the design's worst is +0.274 ns at the 125 MHz receive clock, `eth_clocks0_rx`, from the MAC's transmit state into `KL_gptp_gmii_launch` (6 levels); at the bus clock the worst is the read multiplexer, `rd_off_r` to `reg_rdata_r`, +0.516 ns over 15 levels;
- `ExtraTimingOpt`: `KL_mbx/tx_head_r` to the transmit merge's `u_tx/left_r` enables, +0.089 ns over 14 levels;
- `AltSpreadLogic_high`: the read multiplexer, +0.153 ns over 15 levels.

The fast corners' worst hold slack is +0.036 ns in every directive of the third round, a 50 MHz datapath path into the gPTP plane's event queue or the TDM render's FIFO.
The 50 MHz datapath clock, `milansoc_crg_clkout1`, has +1.242 to +1.385 ns at the slow corners in every directive of all three rounds.

The resource gate judges a selected split route alone, at the recipe's directive (`check --endpoint route-1x1 --placement full-split --shipping-selection`).
In the first two rounds it exits 1, a material regression, naming two figures: WNS below the floor at the slow corners, and RAMB18 grown by 5, from 27 to 32.
In the third it names RAMB18 alone, and still exits 1; its WNS, +0.274 ns, and its WHS, +0.036 ns, pass.
It read the export's gateware directory, whose integrated script it identifies, with the recipe directive's own reports from the checkpoint's route.
Every other figure is below the record, and it recommends a re-baseline, which only M9 takes.

The LUT bar is met with room, and so is the timing gate (above).
The third round's image is 8,663 LUTs below NFR-RES-01's 38,040 and 8,282 below D8's 37,659.
Against the gate's all-fabric record it is 22,635 LUTs, 14,472 FFs and 15.5 tiles smaller.
The [cumulative estimates](#cumulative-default-image-estimates)' row 1, the complete split alone, put the image at 36,267 LUTs (34,267 to 38,767).
The route, which also drops DDR3 (M8a), is 6,890 below that central figure.
M9 (#640) re-records acceptance; this checkpoint records no baseline.

**Block RAM, by owner, in the route** (the second and third rounds' map the same, owner by owner):

| Owner | RAMB36 | RAMB18 | Tiles |
|---|---:|---:|---:|
| Control firmware `rom`, four banks | 25 | 1 | 25.5 |
| Control firmware `sram`, two banks | 12 | 0 | 12 |
| Mailbox (`KL_mbx`) | 1 | 10 | 6 |
| Datapath (`milan_datapath`) | 10 | 10 | 15 |
| CPU (VexiiRiscv, with its instruction cache) | 3 | 5 | 5.5 |
| LiteX FIFOs (`storage_*`) | 5 | 5 | 7.5 |
| Identifier memory (`mem`) | 0 | 1 | 0.5 |
| **Image** | **56** | **32** | **72** |

The firmware takes 37.5 tiles of its 56-tile allocation at the shipping point, as mapped out of context below.
The rest of the image takes 34.5 tiles.

**The firmware ledger at the four points.**
Each image is the target platform's, linked at `5d6d2835` against its shape's split export.
The 8x8 two-interface image is the ledgered point `platform-8x8-two-interfaces` ([split control memory](SPLIT_CONTROL_MEMORY.md#5-fit)).
Sections are in bytes; BSS includes the pool, the staging buffer and the descriptor image's values, each counted once.

| Point | `.text` | `.rodata` | `.data` | `.bss` | Of which lwSRP's pool | Of which staging | Descriptor image, rom / BSS | Stack | Alignment |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1x1, one interface (shipping) | 96,456 | 12,990 | 112 | 38,860 | 9,920 | 3,344 | 7,512 / 4,527 | 8,192 | 6 |
| 1x1, two interfaces | 98,096 | 12,990 | 112 | 50,276 | 19,840 | 3,344 | 7,512 / 4,527 | 8,192 | 14 |
| 8x8, one interface | 96,544 | 26,254 | 504 | 79,044 | 24,032 | 13,264 | 19,520 / 11,753 | 8,192 | 22 |
| 8x8, two interfaces (largest) | 98,288 | 26,254 | 504 | 105,228 | 48,064 | 13,264 | 19,520 / 11,753 | 8,192 | 14 |

| Point | `rom` / `sram` need, B | Planned RAMB36 | As mapped RAMB36 / RAMB18 | As mapped tiles | Usable bytes | Unused in the banks, B | Left of 56 tiles |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1x1, one interface (shipping) | 109,560 / 47,168 | 39.0 | 37 / 1 | 37.5 | 159,744 | 3,016 | 18.5 |
| 1x1, two interfaces | 111,200 / 58,592 | 42.0 | 40 / 2 | 41.0 | 172,032 | 2,240 | 15.0 |
| 8x8, one interface | 123,304 / 87,760 | 52.0 | 50 / 2 | 51.0 | 212,992 | 1,928 | 5.0 |
| 8x8, two interfaces (largest) | 125,048 / 113,936 | 59.0 | 57 / 1 | 57.5 | 241,664 | 2,680 | **-1.5, owed to lane S14** |

"Usable bytes" are the bytes the planned banks hold; "unused" is that less the need.
Mapped out of context by `ctrl_memory_ooc.py`, Vivado 2026.1, `xc7a100t-fgg484-2`, `AreaOptimized_high`.
At the shipping point the route maps the banks exactly so: 25 / 1 and 12 / 0.
Vivado trims constant ROM bit columns, so every point maps below its plan.
The largest point is 1.5 tiles over the allocation as mapped, and 3.0 as planned.
It is ledgered at 59.0, owed to lane S14 (#665, ruling 6505997821), and at 59.5 since #936 by the owner's decision of 2026-11-15 to keep block RAM loose; every other point fits.

**The five largest BSS consumers**, at the largest point, each with a reduction option (none measured):

| Object | Bytes, largest / shipping | Reduction option |
|---|---:|---|
| `arena`, lwSRP's pool | 48,064 / 9,920 | Size the pool to the shape's declared streams and attributes; the pool is lwSRP's, so the change goes upstream |
| `nvm_stage`, F1's staging buffer | 13,264 / 3,344 | Write the container to flash a record at a time through a one-record stage, a change to F1's sealed write |
| `values`, the descriptor image's values | 11,753 / 4,527 | Hold only the fields a command can change, and read the rest from the constant image |
| `ctrl_plat.app`, the application | 10,064 / 8,880 | Size its per-sink SRP requests (`ACMP_MAX_SINKS`) to the shape's declared sinks |
| `ctrl_plat.srp`, SRP | 5,896 / 4,824 | Build an owed frame again when it is retried, rather than keep a second whole-frame buffer |

At the shipping point AECP (`ctrl_plat.aecp`, 3,352 B) replaces `nvm_stage` in the five.
Its option: size its notification registrations by the image's interfaces, not a fixed two.
F5 implements no reduction outside AECP's own footprint.

**Reconciliation against 121.5 tiles.**
The routed image takes 72 tiles, 49.5 below the ceiling.
With the largest point's 57.5 firmware tiles in place of the shipping 37.5, the same image would take 92.
The ledger's conditional total above, 115.5, is 23.5 above that.
Owner by owner, against the all-fabric endpoint's route at this head (74 / 27, 87.5 tiles):

| Item | RAMB36 | RAMB18 | Tiles | In the ledger above |
|---|---:|---:|---:|---|
| BIOS ROM and SRAM, not built | -18 | 0 | -18 | Yes, M8a-1 |
| The wrapper's storage | -16 | -3 | -17.5 | Yes, L2's 6.5 and the conditional release's 11 |
| The mailbox | +1 | +10 | +6 | Yes |
| The split control block in the datapath (`ctrl_split`) | +1 | +1 | +1.5 | No |
| The CPU, with the split's instruction cache | +1 | 0 | +1 | Yes, 1.5 out of context |
| DDR3: LiteDRAM's port buffers and the CPU memory bus's crossing to it | -16 | -2 | -17 | No: D4, first measured here |
| The processor memory bridges' crossings (`milannic`, three masters) | -8 | -2 | -9 | No: D4, first measured here |
| The firmware, shipping point as mapped | +37 | +1 | +37.5 | Yes, as 54 at the largest point |
| **The split image** | **56** | **32** | **72** | |

The ledger's 115.5 never credited the 26 tiles of DDR3 and bridge buffers, and carried M2's 2 unused.
Less those, less half a tile of the cache's estimate, and plus the firmware's 3.5 over 54 and the split block's 1.5, it is the 92 above.
The RAMB18 the gate names, +5, is the mailbox's ten, the split block's and the firmware's one each, less the wrapper's three and the DDR3 and bridge buffers' two each.
These leave the 13.5-tile reserve untouched.
The largest image's own 8x8 datapath is not routed here.

**The bound-talker term (#665 S10, decision D7 (a)):**

| Measurement | LUT | FF | Basis |
|---|---:|---:|---|
| Out of context, one interface, first round | 285 | 87 | [Measured area](MAILBOX_SPLIT.md#measured-area): the head against the term tied off, mailbox RTL of `1d6bf555` |
| Out of context, two interfaces, first round | 682 | 159 | The same, at `gen_mailbox.py --variant-interfaces 2` |
| Out of context, one interface, second round | 474 | 89 | The same recipe on the mailbox RTL of the timing cuts |
| Out of context, two interfaces, second round | 707 | 154 | The same, two interfaces |
| Out of context, one interface, third round | 349 | 93 | The same recipe on the mailbox RTL of the third round's cuts |
| Out of context, two interfaces, third round | 754 | 151 | The same, two interfaces |
| In the route, one interface, third round | 86 of storage, logic not separable | 90 | 64 SRLs and 22 LUTRAMs in `KL_mbx/u_rx`, as out of context; its FFs are `u_rx`'s 1,290 against 1,200 tied off out of context |
| D7 close-out | accepted as measured | | Closed by D7 (a): no recovery and no contract change. At one interface the term is now 49 LUTs over its 300 LUT target and within its 120 FF target. D7's trigger for (b), the route within 300 LUTs of the M9 bar, is not met: the route is 8,663 below it |

The second round's term at one interface is 189 LUTs above the first round's.
The cuts add the read side's bound-talker decode in `KL_mbx` and, in `KL_mbx_rx`, the read address registered at the request: six FFs.
The rest is the recipe's spread between two builds ([Measured area](MAILBOX_SPLIT.md#measured-area)); at two interfaces the term moved by 25 LUTs.
The routed mailbox is 5,270 LUTs and 8,733 FFs, against 5,624 and 8,829 out of context.
In the first round it was 4,372 and 8,563, because synthesis had merged part of its register read path with the bus bridge.
The second round's registered offset keeps the read multiplexer inside `KL_mbx`, so the whole image moved by 25 LUTs while the mailbox gained 898.
The term's read-back is off the host read path now: it is read from an address registered at the request, a cycle before the multiplexer samples it.
The third round's term at one interface is 125 LUTs below the second round's.
`KL_mbx_rx`'s share of the difference rose from 308 to 351 LUTs and `KL_mbx`'s own fell from +233 to -51: the AND-OR multiplexer answers the bound-talker words through two selects of its 114, not a priority chain.
`KL_mbx_wb`, which neither build changes, differs by 59 LUTs between them.
The routed mailbox is 5,368 LUTs and 8,739 FFs, against 5,675 and 8,826 out of context.

**The all-fabric endpoint is unchanged.**
Its export at the third round's head `a2690e68` equals the base `1d6bf555`'s, file for file: 21 files each at the 1x1 and 8x8 shapes, apart from the run's timestamps, the checkout and output paths, and LiteX's comment-only hierarchy tree.
The all-fabric image reads none of the mailbox's sources, and none of the 124 sources its export reads changed in the second or third round.
The builder's all-fabric outputs of the five shipped configs are byte for byte the base's, 50 files, and an all-fabric build writes no image manifest.
Its route at the first round's head `ad2ed0e3`, whose inputs the second and third rounds leave unchanged, by the same recipe at the default selection, is 52,272 LUTs, 54,108 FFs, 15,843 slices, 74 / 27 block RAM and 13 DSPs.
WNS is +0.245 ns at the slow corners and WHS +0.027 ns at the fast; the floors are met.
The gate passes it against `route-1x1` (exit 0): +260 LUTs and +401 FFs are within tolerance, and block RAM and DSP are unchanged.
The export is the base's, so those deltas are not #870's.

### Remaining levers without overlap

| Lane | Default saving, central (range) | Basis and overlap exclusion |
|---|---:|---|
| M2 / L3 | 200 (100-400) | Retained MAC and CSR FIFOs listed in L3; excludes DDR3, CPU/protocol-memory bridges and M6/M7 tables |
| M3 / L1a, L4, L5 | 0 | AECP/notification residual applies only where fabric AECP remains; ACMP/ADP work is replaced by F0-F5 |
| M5 / L8 | 600 (400-1,000) | Historical 2,907-LUT CSR read path; optimize existing status mux only, not split-interface growth |
| M6 / L9 | 600 (400-900) | Historical monitor, counter, channel-map and set-point contexts; retained media functions |
| M7 / L10a | 500 (300-700) | Historical gPTP plane tables; no overlap with M2 or M10 |
| M8a / L11a | 1,000 (400-1,500) | 1,696 named pre-packing cells, explicit packing/replacement assumptions in L11; 3,231 anonymous cells receive no credit |
| M8b / L11b | 1,700 (1,300-2,200) | Core OOC comparison in L11; conditional on capture, boot and split service under load |
| M10 / L10b | 0 | F5 removes fabric AECP's engine; sharing it cannot save twice |

M3 remains a priced fabric-AECP lane.
Its estimate is 2,600 LUTs (1,500-3,600).
Its basis uses these shares:

| Scope | LUT basis | Share |
|---|---:|---:|
| Notification | 2,125 | 60 percent |
| D3 and dynamic state | 1,703 + 134 | 70 percent |
| AECP own logic | 1,302 | 50 percent |
| AECP dispatch queue | 421 | 40 percent |

That displaces about 3,380 LUTs.
Engine and arbitration overhead costs about 1,000 LUTs.
Residual width work adds approximately 200 LUTs.
That brings the saving near 2,600.
This is a prototype target for retained fabric AECP only.
M10 remains planned there at 1,200 LUTs (900-1,500).
The routed AECP engine bounds sharing: 1,727 LUTs.
M3 must preserve that engine for M10 to remove.
If M3 consumes it, reprice M10 to zero.
Neither lane receives credit in the default-split total.

### M6 intermediate measurement

[Lane M6](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6098405082) changes two of the four [L9](#l9-media-context-tables) blocks.
The listener monitor keeps its PDU bundles in one 4-entry LUT-RAM ring.
The two waiting bundles and the one in service share it.
GET_COUNTERS reads one counter table by sink and column.
The column selects inside that LUT-RAM read, not in a word multiplexer.
Channel-map capture resolves every channel through one flat source table.
Its commit skid keeps descriptors; a LUT-RAM bank holds each beat once.
Render set-point already used distributed RAM and is unchanged.
Talker counters stay in flops: every context updates at the interval tick.
Values, ordering, latency, resets and capacity are unchanged.
Lockstep legs compare both blocks with their dev `e8454e27` modules every cycle.

Both routes follow the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md#integrated-measurements) with the gate's flow identity:

| Measurement | LUT | FF | Slices | RAMB36 / RAMB18 | WNS / WHS, ns |
|---|---:|---:|---:|---:|---|
| Base route at dev `e8454e27` | 50,267 | 54,413 | 15,779 | 74 / 27 | +0.299 / +0.031 |
| M6 route at `930340145` | 49,561 | 53,455 | 15,791 | 74 / 27 | +0.141 / +0.018 |
| Routed delta | -706 | -958 | +12 | 0 / 0 | -0.158 / -0.013 |
| Post-synthesis delta, same runs | -524 | -957 | - | 0 / 0 | - |

Against #645/#647's record, the M6 route passes with no failing endpoint; it also passes against #696's record.
Its worst setup path lies in the unchanged protocol processor.
Only the changed blocks are credited:

| Block | Routed LUT | Post-synthesis LUT | FF |
|---|---:|---:|---:|
| Listener monitor | 966 -> 754 | 993 -> 818 | 1,353 -> 691 |
| Channel-map capture | 1,069 -> 813 | 1,107 -> 864 | 1,360 -> 1,183 |
| Talker counters, RTL unchanged | 195 -> 161 | 197 -> 165 | 359 -> 359 |
| Render set-point, RTL unchanged | 383 -> 381 | 399 -> 399 | 137 -> 137 |

Unchanged blocks also moved, by up to hundreds of LUTs.
The protocol processor lost 358 post-synthesis and 333 routed.
The gPTP shadow moved about 700 between its own levels.
That movement is not a reproducible saving.

The reproducible saving is 418 LUTs post-synthesis, 468 routed.
Out of context, the changed modules save 552 LUTs at 1x1.
All three lie low in the 600 (400-900) estimate.
M6 adds no block-RAM tile; both blocks keep theirs.
The cumulative tables keep the planning figure until the week-4 re-measure.
M6 does not re-record the gate under D7.

### Cumulative default-image estimates

Each row assumes every preceding row has landed and qualified.
Ranges describe all-low or all-high savings, not statistical confidence.

| Order | Lane | Saving | Central image | Conservative image | Optimistic image |
|---:|---|---:|---:|---:|---:|
| 0 | Recorded baseline | -- | 50,267 | 50,267 | 50,267 |
| 1 | F0-F5, complete qualified flip / L2 | 14,000 | 36,267 | 38,767 | 34,267 |
| 2 | M2 | 200 | 36,067 | 38,667 | 33,867 |
| 3 | M5 | 600 | 35,467 | 38,267 | 32,867 |
| 4 | M6 | 600 | 34,867 | 37,867 | 31,967 |
| 5 | M7 | 500 | 34,367 | 37,567 | 31,267 |
| 6 | M8a | 1,000 | 33,367 | 37,167 | 29,767 |
| 7 | M8b, conditional | 1,700 | 31,667 | 35,867 | 27,567 |
| 8 | M3 and M10 | 0 | 31,667 | 35,867 | 27,567 |
| 9 | M9 | No assumed saving | Measure | Measure | Measure |

Central headroom below 38,040 is 6,373 LUTs.
That is 16.75 percent.
The conservative estimate leaves 2,173, or 5.71 percent.
Both exceed D8's 1 percent planning margin.
Without M8b, the conservative image is 37,167.
It still clears the margin.
Timing cannot be inferred from these LUT calculations.

### No-split and partial-flip estimates

All scenarios retain required function, diagnostics and D7 policy.
Each assumes its credited levers qualify independently, including conditional M8b.
M3 must preserve a separate AECP engine for M10.
Their combined central credit is 3,800 LUTs.
The range is 2,400-5,100.
They receive no credit in the complete split.

**No split:** apply M2/M5/M6/M7/M8a/M8b first.
Those levers alone leave 45,667 LUTs centrally.
Adding M3 and M10 gives **41,867 LUTs**.
No F-lane removal or mailbox replacement is counted here.

**Partial flip:** F0-F4 qualify; F5 remains unqualified.
AECP, notification, originator and their NVM path remain in fabric.
That retains 10,095 LUTs from the full-split basis:
`6,150 + 2,125 + 697 + 542 + 581 = 10,095`.
F1/F3 owns moved binding persistence; fabric retains AECP persistence.
Each field still has one owner; integration must prove arbitration.
The ACMP binding store's 808-LUT removal is conditional on this.

The disjoint removal basis is **8,012 LUTs**:
`523 + 1,561 + 823 + 808 + 3,868 + 429 = 8,012`.
Debit the complete 3,102-LUT mailbox.
Do not assume fewer rings.
Use the complete split's integration and mapping allowances unchanged.
Retained shared timers, pools and dispatch receive no removal credit.

| Partial split case | Calculation | Estimated split saving |
|---|---|---:|
| Conservative | `8,012 - 3,102 - 2,000 - 1,500` | 1,410 |
| Central | `8,012 - 3,102 - 1,000` | 3,910 |
| Optimistic | `8,012 - 3,102 - 500 + 1,500` | 5,910 |

The remaining lanes are M2/M5/M6/M7/M8a/M8b.
Their central saving totals 4,600 LUTs.
Conservative savings total 2,900; optimistic savings total 6,700.
The partial scenario also credits M3/M10's retained-AECP work.
Thus: `50,267 - 3,910 - 4,600 - 3,800 = 37,957`.
Neither this arithmetic nor its range establishes measured savings.
M0s must verify retained ownership, integration cost and timing.

Positive headroom meets the stated LUT bar; negative headroom misses.
The two bars remain distinct; timing qualification remains mandatory.

| Placement | Case | Estimated image LUT | Headroom to 38,040 | Headroom to 37,659 |
|---|---|---:|---:|---:|
| Full split | Conservative | 35,867 | +2,173 | +1,792 |
| Full split | Central | 31,667 | +6,373 | +5,992 |
| Full split | Optimistic | 27,567 | +10,473 | +10,092 |
| No split, including M3/M10 | Conservative | 44,967 | -6,927 | -7,308 |
| No split, including M3/M10 | Central | 41,867 | -3,827 | -4,208 |
| No split, including M3/M10 | Optimistic | 38,467 | -427 | -808 |
| Partial, F5 unqualified | Conservative | 43,557 | -5,517 | -5,898 |
| Partial, F5 unqualified | Central | 37,957 | +83 | -298 |
| Partial, F5 unqualified | Optimistic | 32,557 | +5,483 | +5,102 |

The full split clears both bars in all three estimates.
The no-split cases all miss both bars, including M3/M10.
Partial central clears 38,040 but misses 37,659.
Its conservative case misses both; its optimistic case clears both.
Without M8b, partial central rises to 39,657.
It misses both bars.

No-split needs 3,827 further LUTs centrally for [NFR-RES-01](../reference/FR_NFR.md#35-resource-reliability-and-the-rest).
D8 requires 4,208 further LUTs.
Conservative gaps are tabled above.
The partial central case needs 298 further LUTs for D8.
Its conservative case needs 5,898 to clear both bars.
Qualifying F5 supplies the priced route to the full-split scenario.
When switching scenarios, remove M3/M10 credit to avoid overlap.
If F5 cannot qualify, the manager must commission additional redesign.
The week-4 ruling names its measured target and revised schedule.
No additional lever has earned credit in these fallback totals.
A D8 margin exception alone cannot cure an [NFR-RES-01](../reference/FR_NFR.md#35-resource-reliability-and-the-rest) miss.
It also needs an explicit ruling; no exception is assumed.

### M5 intermediate measurement

[Lane M5](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6098404907) restructures the [L8](#l8-csr-read-path) read path of [`milan_csr`](../../hdl/common/csr/milan_csr.sv).
The 0x800 window becomes one range of the live read tree, so stage 1 holds one word.
Stage 2 becomes an OR of that word and the shadow block RAM's word.
The window's SNAP count words load raw; a two-bit kind per word applies zero or POISON on read.
Addresses, widths, reset values, access semantics, snapshot coherence and read latency are unchanged.
A read-path lockstep against the frozen dev `e8454e27` block checks this at both shipping shapes.

Both routes follow the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md#integrated-measurements) with the gate's flow identity:

| Measurement | LUT | FF | Slices | RAMB36 / RAMB18 | WNS / WHS, ns |
|---|---:|---:|---:|---:|---|
| Base route at dev `e8454e27` | 50,267 | 54,413 | 15,779 | 74 / 27 | +0.299 / +0.031 |
| M5 route at `1abe18eb` | 49,577 | 54,226 | 15,791 | 74 / 27 | +0.097 / +0.036 |
| Routed delta | -690 | -187 | +12 | 0 / 0 | -0.202 / +0.005 |
| Post-synthesis delta, same runs | -428 | -181 | - | 0 / 0 | - |
| `csr` scope, routed | 3,037 -> 2,916 | 2,143 -> 2,110 | - | 0 / 2 both | - |
| `csr` scope, post-synthesis | 3,130 -> 3,003 | 2,143 -> 2,110 | - | 0 / 2 both | - |

The base route equals #645/#647's `route-1x1` record, the gate record at dev `e8454e27`, in every gated figure; [#696](https://github.com/kebag-logic/milan-fpga/issues/696)'s 50,013-LUT re-record has since replaced it.
Against that record, the M5 route passes with no failing endpoint; it also passes against #696's record.
Its worst setup path lies in the CPU's DMA write bridge, which M5 does not change.
Paths into and out of `csr` keep at least 1.35 ns setup slack at base and 2.55 ns at M5.
The movement outside `csr` lies in untouched blocks, mostly the processor wrapper.
That movement is not a reproducible saving.

Out of context, `milan_csr` alone loses 440 LUTs at 1x1 and 179 at 8x8.
In a wrapper tying what `milan_datapath` ties, it loses 155 and 199.
The reproducible saving is about 125 LUTs and 33 flip-flops, below the 600 (400-1,000) estimate.
What remains is the live read mux over about 3,000 live status bits that the register map fixes.
[#649](https://github.com/kebag-logic/milan-fpga/issues/649) measured 211 LUTs per stream inside the datapath synthesis; that scope was not re-measured here.
Out of context the base block grows about 12 per stream alone and about 62 in the integration proxy (M5: about 49 and 56).
M5 adds no block RAM, LUTRAM or DSP.
The cumulative tables keep the planning figure until the week-4 re-measure.
With the measured savings of M2 (34), M5 (121) and M6 (418) in place of their central figures, the partial-central scenario becomes about 38,784, 744 over 38,040, pending the week-4 re-measure (D8).
M5 does not re-record the gate under D7.

## Lane sequence

All parent lanes start from the third adoption, processor `2ad2f845`.
The earlier [#661](https://github.com/kebag-logic/milan-fpga/issues/661) dependency is satisfied on dev `5603c353`.
Weeks count from 2026-10-12; 2026-12-15 is week 10.
This is a schedule estimate, conditional on split qualification.
Each implementation needs its own settled public scope and review.
Independent lanes may proceed concurrently in isolated worktrees.
Measurements queue serially; no Vivado overlaps another heavy build.

| Order / window | Lane | Scope and files | Dependency | Estimated default saving | Required evidence and risk |
|---|---|---|---|---:|---|
| 0, complete | M0 | Adopted processor pin and current three-endpoint record | [#661](https://github.com/kebag-logic/milan-fpga/issues/661), [#682](https://github.com/kebag-logic/milan-fpga/issues/682), [#686](https://github.com/kebag-logic/milan-fpga/issues/686), [#645](https://github.com/kebag-logic/milan-fpga/issues/645)/[#647](https://github.com/kebag-logic/milan-fpga/issues/647) present at assigned dev | Already in 50,267 | Reuse committed record; do not subtract old lane deltas |
| 0s, now through week 3 | M0s | Manager resource bench: split-aware recipe and gate coverage, then two selected-placement routes | First: integrated F0-F4 with fabric AECP; second: F5 merged; both before week 4 and default flip | No assumed saving | Reviewed measurement support; whole-image metrics, memory-ledger reconciliation, timing and D7 comparison; preserve all-fabric references |
| 1, weeks 1-6 | F0-F5 / L2 | [`sw/firmware/ctrl/`](../../sw/firmware/ctrl/), [`sw/firmware/ctrl_nvm/`](../../sw/firmware/ctrl_nvm/), mailbox contract and parent integration; complete F5 and connect the datapath | Approved [#664](https://github.com/kebag-logic/milan-fpga/issues/664) text; F0-F4 foundations present; both M0s measurements, firmware in block RAM within the ledger, and F2-F5 suites/bench before default flip | 14,000 (11,500-16,000) | Highest risk: exact ownership, full service/wire bounds, all streams/counters and soak; no full credit for a partial flip |
| 2, weeks 1-4 | M2 | MAC packet/CDC and CSR AW/W/B/AR/R FIFOs listed in [L3](#l3-ram-friendly-retained-tables); [SoC wiring](../../sw/litex/milan_soc.py) | Adopted pin; confirm post-D4 FIFO survival; settled split interface allocation; measure final split | 200 (100-400) | RAM inference and per-array lockstep; primitive growth still judged by gate |
| 3, weeks 2-6 | M5 | Existing read mux and snapshots in [`hdl/common/csr/milan_csr.sv`](../../hdl/common/csr/milan_csr.sv) | Adopted pin; preserve both placement faces | 600 (400-1,000) | CSR coherence, AXI-Lite timing and firmware readback |
| 4, weeks 2-6 | M6 | AVTP counter contexts, channel-map capture and render set-point under [`hdl/ieee1722/`](../../hdl/ieee1722/) | Adopted pin; fabric media ownership fixed by [#664](https://github.com/kebag-logic/milan-fpga/issues/664) | 600 (400-900) | Update/read/reset hazards, GET_COUNTERS and full datapath |
| 5, weeks 3-6 | M7 | gPTP engine state tables and parent shadow wrapper | Adopted pin; gPTP remains fabric; excludes M2 arrays | 500 (300-700) | gPTP suites, CDC/timestamps and turnaround |
| 6, weeks 2-8 | M8a/M8b | SoC memory/core selection, firmware layout and [#70](https://github.com/kebag-logic/milan-fpga/issues/70)/F1 staging | D4 approved; D5 conditional; reconcile the ruled 56-tile firmware allocation and measured linked storage; prove split service before accepting core | 2,700 (1,700-3,700) | Memory capacity, boot, 8x8 capture <= 24.5 ms, SRP churn; revert core if bounds fail |
| 7, decision at week 4; weeks 4-8 | M3 | Retained fabric AECP dispatch, notification, D3 and entity widths in processor | D1/D3 approved; ACMP/ADP portion replaced; schedule residual only for a selected fabric-AECP image | **0**; fabric-only opportunity 2,600 (1,500-3,600) | PDU/port equivalence and complete processor/consumer bank; no F5 overlap |
| 8, weeks 6-9 | M10 | One gPTP/AECP engine across processor integration | D6 planned; requires fabric AECP remaining and M3 preserving a separate removable engine | **0**; fabric-only opportunity 1,200 (900-1,500) | Sharing turnaround proof; removed AECP cannot be saved twice |
| 9, weeks 9-10 | M9 | Final pin adoption, integrated route, timing closure and resource-gate re-record; budget/ledger update | M0s coverage accepted; selected F2-F5 functions qualified; actual M-lane deltas known; required review complete | No assumed saving | <= 38,040 LUT with timing; aim <= 37,659; all suites/campaigns and physical acceptance |

M1 is dropped by D2; M4 is replaced by F4.
M3/M10's listed order is for any retained fabric-AECP work.
They do not block a fully qualified split.
Their zero default contribution follows from F5's ownership change.
The manager assigns those implementation lanes against their chosen placement.

The [Round 1c decision](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6081534590) schedules M0s before the flip.
The manager's resource bench owns its tooling and measurements.
[The split program](https://github.com/kebag-logic/milan-fpga/issues/665) lands behind build switches; the AX7101 default is split since the flip (S13).
M0s selects split placement explicitly.

M0s runs two steps, both before the week-4 checkpoint:

1. Now: prepare reviewed split-aware measurement support and its controls.
   Route integrated F0-F4 with AECP still in fabric.
   Firmware presence alone does not satisfy the integration prerequisite.
2. After F5 merges: route the complete selected split.
   Finish this measurement before week 4 and any default flip.

The schedule therefore requires F5 integration by week 3.
Qualification may continue through week 6; measurement precedes qualification.
A delayed F5 merge makes M0s's second measurement late.
Report that missed checkpoint explicitly; do not claim full-split evidence.
The planned default flip waits for both measurements and qualification.
Both M0s routes reconcile RAMB36 use against the [memory ledger](#firmware-and-block-ram-ledger).
The flip reports its own routed LUT, FF and RAMB36 use.
Its firmware resides in block RAM, with the 10 percent reserve intact.

At week 4, replace estimates with M0s's routed figures.
Reprice M3/M10 against the measured remaining fabric ownership.
A missed service bound retains the affected function in fabric.
Publish that placement's residual area gap and revised schedule.
Never omit functions or change acceptance to force the target.

D7 uses M0s figures for each selected-placement comparison.
Compare whole-image resources against the last accepted gate record.
Later lanes also publish their delta from matching M0s placement.
This separates integration cost from subsequent lane savings.
Missing or incomparable measurements cannot produce a pass.
Intermediate measurements enter this ledger; only M9 re-records acceptance.

The all-fabric [recipe](../../syn/ooc/pp_baseline.py) still requires its wrapper.
The selected split recipe checks its own engine population.
M0s supplies split-aware recipe and gate coverage for review.
It precedes both split routes, the checkpoint and default flip.
Name each measured placement and retain comparable whole-image metrics.
Preserve tool/flow identities, route completion, primitive counts and timing.
Retain the all-fabric shipping endpoint and standalone 1x1/8x8 references.
Later lanes record selected routes and both standalone references.
M9 consumes M0s coverage for final qualification and re-recording.
M0s changes measurement support only; acceptance schema and policy stay fixed.

## What holds throughout

- **Equivalent function and tests.** Retain all-fabric suites/campaign counts.
  Reuse protocol stimuli through firmware differential tests.
  Preserve boundary, malformed-input, ordering, reset and backpressure checks.
  Use the pinned revision's inventories rather than historical count totals.
  D1 permits reviewed retargeting of cycle checks, never their deletion.
- **ATDECC state authority.** ATDECC remains the control-state authority.
  Each selected placement has one authoritative protocol owner.

  Firmware owns protocol state, and gPTP after F6.
  Fabric owns media and the timestamps of both ports.

  Snapshot publication and saved-state restore create no competing owner.
- **Future interfaces.** Keep interface indices in contexts and mailboxes.
  Mark II adopts Section 8 redundancy at 32x32 (D12).
  The current one-port release stays non-redundant.
- **D7 resource policy.** Intermediate lanes publish measured deltas here.
  Use M0s figures against the last accepted resource record.
  Publish subsequent lane deltas separately; growth stays visible.
  M9 re-records at the LUT target with timing met.
  The BRAM reserve, tolerances and floors are unchanged.
  RAM conversions may exceed zero primitive-growth tolerances before M9.
  Report that regression for explicit disposition.
  It authorizes neither a pass nor raised thresholds.
- **Bounded timing.** D3 requires deterministic internal service bounds.
  Normative deadlines retain margin and ordering remains independent.
  The 20 ms project budget cannot replace a wire deadline.
  Fast connect, restart under one second and capture bounds remain.
- **Interfaces.** This planning stage changes no port, register or parameter.
  Future split integration and D4 own their approved interface migrations.
  Each needs an explicit implementation contract and compatibility evidence.
  M5/M6 do not silently alter the existing register ABI.
- **Release proof.** Validate the exact integrated route at shipping clocks.
  Run the required build gates, suites and campaigns after adoption.
  Qualify placement on the bench before changing defaults.
  P3/[#396](https://github.com/kebag-logic/milan-fpga/issues/396) then runs on the qualified redesigned image.

## Recorded decisions

Round 1b followed the [assignment](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6080904058).
Round 1c followed its [measurement and review ruling](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6081534590).
Round 1d follows the [firmware-memory assignment](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6081895732).
It incorporates the [owner's 224 KB decision](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-6081706413).
Later decisions below supersede earlier alternatives explicitly.
They authorize future implementation lanes, not RTL changes here.

| Decision | Recorded outcome | Plan consequence |
|---|---|---|
| D1, equivalence | [Manager ruling](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5990755268): PDU and port-transaction equivalence, every suite and campaign at its count | Retarget cycle-pinned checks under review; never delete them |
| D2, diagnostics | [Owner decision](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5991591637): diagnostics stay | Drop L6/M1's 700-LUT credit; retain equivalent diagnostics across placements |
| D3, internal latency | [Manager ruling](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5990755268): deterministic tested bounds per response path | Preserve normative margin, fast connect, restart under one second and saved-state capture |
| D4, main memory | [Owner decision](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5991591637): replace DDR3 with on-chip memory | M8 sizes staging to each shape's container and plans the memory-map migration |
| D5, control core | [Owner decision](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5991591637): smaller cacheless RV32I, conditionally | Prove 8x8 capture <= 24.5 ms and boot timing; revert otherwise |
| D6, engine sharing | Initially deferred by the manager; then [owner made M10 planned](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5991591637) | Retain M10 for fabric AECP; the later split removes its default-image credit |
| D7, re-record | [Manager ruling](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5990755268): intermediate measurements enter this ledger | Gate against the last record; M9 re-records at the target |
| D8, margin | [Manager ruling](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5990755268): 38,040 LUT with timing is the bar | Aim at least 1 percent below it: <= 37,659 LUT; 5 percent was planning guidance |
| D9, placement | Initially excluded by the [owner](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5991591637); subsequently made the [Mark II default](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5991745829) | L2/F0-F5 replaces ACMP/ADP M3 work and M4; all-fabric stays supported until D11 deletes it at the switch-over |

The placement decisions progressed as follows:

1. [Milestone 13](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5991605450) initially held the slow path separately.
2. [Build-selectable placement](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5991626132) initially proposed a CSR boundary.
3. [Packet mailboxes](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5991695093) superseded that CSR proposal, with ingress filtering and firmware restore.
4. [Portable interface](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5991737927) added ADP and GM-change events: memory-mapped block RAM rings, doorbell, interrupt, 32-bit accesses, no DMA, host bus adapters, portable C/HAL and one YAML contract.
5. [Default split](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5991745829) retained easy per-function build selection and the all-fabric option.
6. [Before-release integration](https://github.com/kebag-logic/milan-fpga/issues/640#issuecomment-5993114362) brought ADP, ACMP, MAAP, SRP via lwSRP, AECP and saved-state handling into milestone 12. Milestone 13 retains the hard-core port.

The last decision replaces M3's ACMP/ADP portion and M4 with F0-F5.
M2, M5, M6, M7 and M8 remain area lanes.
Functions change shipping placement only after suites and bench qualification.
Unqualified functions retain fabric ownership.
The [#396](https://github.com/kebag-logic/milan-fpga/issues/396) release campaigns then run on the qualified split image.

The [approved #664 text](https://github.com/kebag-logic/milan-fpga/issues/664#issuecomment-6015500032) is now merged.
[Product ownership](../../REQUIREMENTS.md#1-product-ownership) and [NFR-SCOUT-02/03](../reference/FR_NFR.md#34-fabric-scale-out-and-future-ports) govern implementation.
The project service budget is 10 ms, separately from normative deadlines.
Its approval supersedes the register's retained proposal wording.
F2-F5 acceptance preceded the shipping default flip (#665 S13).
Since it, split images read VERSION major 3; all-fabric keeps major 2.
See the [version landing contract](../ARCHITECTURE_HW_SW_SPLIT.md#7-version-and-default-flip).

## Method and receipts

The receipts below are the original 2026-10-05 measurements.
Rounds 1b and 1c use committed records without new synthesis.
Current recipe provenance is in the current baseline above.

**Tools and recipe.** Vivado 2026.1 build 6511674 for `xc7a100t-fgg484-2`, the [#234 recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md) unchanged: the shipping `endstation_ax7101_1x1_tdm8` export without `--build`, [`pp_baseline.py`](../../syn/ooc/pp_baseline.py) for the integrated script, `AreaOptimized_high` synthesis, `ExploreArea` optimization, `ExtraPostPlacementOpt` placement, `AggressiveExplore` physical optimization and routing, 32 threads, the default seed; the standalone wrapper with `--integrated-clock` (20 ns).
Each historical Vivado run held the shared lock.
Future runs must also exclude competing heavy builds.

**Historical mapping at `e6172750`.** The gate then described dev `54643724`.
The [mapper](../../syn/resmap/resmap_map.py) required a matching recorded endpoint.
The map was therefore tied to a scratch copy of [`syn/ooc/pp_resource_baseline.json`](../../syn/ooc/pp_resource_baseline.json) into which this route was recorded with `pp_resource_gate.py record --write --baseline <copy>`; the tracked baseline is unchanged.
A Mark II lane maps its own route the same way.
The map reads one routed checkpoint, so the record is of that one route, marked `--shipping-selection` rather than judged as a route set (#818):

```sh
cp syn/ooc/pp_resource_baseline.json "$WORK/scratch_baseline.json"
python3 syn/ooc/pp_resource_gate.py record "$WORK/ax7101/gateware" --endpoint route-1x1 --shipping-selection \
  --baseline "$WORK/scratch_baseline.json" --write
mkdir "$WORK/route-map" && (cd "$WORK/route-map" && flock /tmp/milan-vivado.lock vivado -mode batch \
  -source "$REPO/syn/resmap/route_map.tcl" -nojournal -log route_map.log \
  -tclargs "$WORK/ax7101/gateware/alinx_ax7101_route.dcp")
python3 syn/resmap/resmap_map.py map "$WORK/route-map" --baseline "$WORK/scratch_baseline.json" \
  --endpoint route-1x1 --out "$WORK/route-map/out"
```

**The core pricing (L11b).** Three cacheless RV32I cores synthesized out of context with `AreaOptimized_high` for the same part: the shipping VexiiRiscv netlist the export reads, LiteX's VexRiscv `Min` netlist, and PicoRV32 with LiteX's `minimal` parameters. Each is the core alone, with whatever bus bridges its netlist contains; the figures are in [L11](#l11-the-soc-side).

### Reproduce L11b core pricing

This recipe reproduces the three historical area-only syntheses.
It is documentation; Round 1c executes no Vivado run.
Use Vivado 2026.1 build 6511674.
Match the named source bytes.
Set these environment variables to absolute paths:

| Variable | Meaning |
|---|---|
| `WORK` | Fresh scratch output directory, outside the repository |
| `CPU_VEXII_DIR` | VexiiRiscv package's `verilog` directory |
| `CPU_VEXMIN_DIR` | VexRiscv package's `verilog` directory |
| `CPU_PICO_DIR` | PicoRV32 package's `verilog` directory |

The retained sources have these sizes and SHA-256 digests:

| Source | Bytes | SHA-256 |
|---|---:|---|
| `Ram_1w_1rs_Generic.v` | 1,580 | `c319d54c5a0bbe20a72ab9b394a3a1e57ef34866ae2478c5caed50e064a72523` |
| `Ram_1w_1ra_Generic.v` | 1,068 | `c8361e5fd0bc23be5f91cb2b63a091ab41bcdd857cc1c97f6e7e4ef8b6f61626` |
| `VexiiRiscvLitex_f5f08b170311db53220574624f819159.v` | 1,575,730 | `c208df0b7fafcaab190dba3f1734f2a38acd54645b33a834b0e59282e6a7813d` |
| `VexRiscv_Min.v` | 198,950 | `758874a989724fe2b92a5413b43265c9a5129638fee9d7358fcd6724992b598f` |
| `picorv32.v` | 94,657 | `0836050971b3c6cdd28ac3b1e5719a67fb645161912bef1e472e63995ceb0622` |

Check the digests before reproduction; regeneration may change the netlist.
Export the variables above and put Vivado on `PATH`.
Create this Tcl in the scratch directory:

```sh
bash -c 'cat > "$WORK/price_core.tcl"' <<'TCL'
set_param general.maxThreads 8
set name [lindex $argv 0]
set options {}
switch -- $name {
  vexii {
    set root $::env(CPU_VEXII_DIR)
    read_verilog [file join $root Ram_1w_1rs_Generic.v]
    read_verilog [file join $root Ram_1w_1ra_Generic.v]
    set top VexiiRiscvLitex_f5f08b170311db53220574624f819159
    read_verilog [file join $root ${top}.v]
  }
  vexmin {
    set top VexRiscv
    read_verilog [file join $::env(CPU_VEXMIN_DIR) VexRiscv_Min.v]
  }
  pico {
    set top picorv32
    read_verilog [file join $::env(CPU_PICO_DIR) picorv32.v]
    foreach {parameter value} {
      ENABLE_COUNTERS 0 ENABLE_COUNTERS64 0 ENABLE_REGS_16_31 1
      ENABLE_REGS_DUALPORT 1 LATCHED_MEM_RDATA 0 TWO_STAGE_SHIFT 0
      TWO_CYCLE_COMPARE 0 TWO_CYCLE_ALU 0 CATCH_MISALIGN 0
      CATCH_ILLINSN 1 ENABLE_PCPI 0 ENABLE_MUL 0 ENABLE_DIV 0
      ENABLE_FAST_MUL 0 ENABLE_IRQ 1 ENABLE_IRQ_QREGS 1
      ENABLE_IRQ_TIMER 0 ENABLE_TRACE 0
    } {
      lappend options -generic ${parameter}=${value}
    }
  }
  default { error "Unknown core: $name" }
}
synth_design -mode out_of_context -directive AreaOptimized_high \
  -part xc7a100t-fgg484-2 -top $top {*}$options
report_utilization -file ${name}_util.rpt
report_utilization -hierarchical -hierarchical_depth 4 \
  -hierarchical_min_primitive_count 0 -file ${name}_hier.rpt
puts "PRICED $name"
TCL
```

Run sequentially under one lock, without another heavy build:

```sh
flock /tmp/milan-vivado.lock bash -c '
  set -eu
  for core in vexii vexmin pico; do
    mkdir "$WORK/$core"
    cd "$WORK/$core"
    rc=0
    vivado -mode batch -source "$WORK/price_core.tcl" -nojournal \
      -log "$core.log" -tclargs "$core" > "$core.stdout" 2>&1 || rc=$?
    echo "$rc" > "$core.rc"
    test "$rc" -eq 0 || exit "$rc"
  done
'
```

No XDC or clock constraint was supplied in these syntheses.
Synthesis-worker settings were defaults; general threads were eight.
These match the retained Tcl, including every PicoRV32 override.
The reports should show 3,066 / 843 / 1,051 LUTs.
Read FF and BRAM against the [L11 table](#l11-the-soc-side).
A changed source digest makes this a different pricing experiment.
Neither result establishes integrated replacement cost or timing acceptance.

| Run | rc | Minutes | Log | Log SHA-256, first 16 | Log bytes |
|---|---:|---:|---|---|---:|
| Shipping export, [`milan_soc.py`](../../sw/litex/milan_soc.py) without `--build` | 0 | about 2 | `ax7101-elaboration.log` | `437f11cf5ddd1ce4` | 60,087 |
| Integrated route, 1x1 | 0 | 52.5 | `baseline.log` | `16cbfa00cca1f514` | 816,503 |
| Standalone synthesis, 1x1, 20 ns | 0 | 21.0 | `baseline.log` | `96910f8fcb64bf1c` | 248,489 |
| Route map, [`route_map.tcl`](../../syn/resmap/route_map.tcl) | 0 | 0.5 | `route_map.log` | `0881e5e4dcd735f2` | 6,929 |
| Map tie, `resmap_map.py map` (175 blocks, every tie held) | 0 | - | `resmap.log` | `2e789a95f2c5064e` | 107 |
| Gate, `check --endpoint route-1x1` against the record | 0 | - | `gate_route_vs_record.log` | `b82def0b753d4fd6` | 1,051 |
| Gate, `check --endpoint ooc-1x1` against the record | 0 | - | `gate_ooc_vs_record.log` | `b2469c8f91130e4b` | 371 |
| Core pricing, the shipping VexiiRiscv netlist | 0 | about 1 | `vexii.log` | `f933a1b83daf101d` | 103,103 |
| Core pricing, VexRiscv `Min` | 0 | about 1 | `vexmin.log` | `75ee4a4f8a55d345` | 32,238 |
| Core pricing, PicoRV32 `minimal` | 0 | about 1 | `pico.log` | `fdbb010a293c3750` | 36,210 |

The route waited 75 minutes for the lock and ran its synthesis with the lane's memory limit reached; no process was killed.
No log contains a `Synth 8-4445` diagnostic: the one match in the route's and the standalone run's logs is the echoed command that promotes it to an error, and the other logs have none.
The routed checkpoint `alinx_ax7101_route.dcp` hashes to `ac7a716819091b49` (110,137,721 bytes) and the image manifest `baseline_images.json` to `1fab9d504ab04761`.

Reports, checkpoints and full digests stay outside the repository with the measurement directories; the lane's handoff lists them.
