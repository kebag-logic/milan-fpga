# The end-station reset on an AECP REBOOT

Issue [#787](https://github.com/kebag-logic/milan-fpga/issues/787) records this decision and implements it.
A controller's REBOOT of ENTITY 0 (IEEE 1722.1-2021 7.4.43) is the soft reset of the
[#396](https://github.com/kebag-logic/milan-fpga/issues/396) release gate: 50 of its 200 power cycles.
The [owner decision of 2026-10-26](https://github.com/kebag-logic/milan-fpga/issues/396#issuecomment-6409128703)
chose REBOOT for them and excluded a JTAG warm reload.
The protocol processor answers the command and raises `reboot_req_o` (processor issue #203).
This page decides what the end station then does, and states what that reset touches and what it leaves.

IEEE 1722.1-2021 7.4.43 says the command "is used to power cycle an ATDECC Entity".
The design therefore picks the reset closest to a power cycle that a running device can perform on itself.

## Contents

- **[1. The decision](#1-the-decision)** -- A configuration reload from flash through ICAPE2 IPROG, after the saved state drains and with the PHY held in reset.
- **[2. What each candidate resets](#2-what-each-candidate-resets)** -- The PHY, the GMII clocking and MMCMs, the gPTP timestamping path, the journal and the boot path, under a fabric and CPU soft reset, under the chosen reload and under a power cut.
- **[3. The sequence and its bound](#3-the-sequence-and-its-bound)** -- The four phases of `KL_reboot_ctrl`, the egress wait that lets the last frames reach the wire, the IPROG words on the ICAPE2 bus and the stated bound from the request to the reload.
- **[4. A journal write in progress](#4-a-journal-write-in-progress)** -- Why a commit in flight completes, why one that cannot is abandoned exactly where a power cut would leave it, and how long the reload waits for the flash.
- **[5. Why the JTAG-reload defect cannot recur](#5-why-the-jtag-reload-defect-cannot-recur)** -- What a JTAG reload leaves unreset, what the chosen reset adds, and the bench check that decides.
- **[6. After the reset](#6-after-the-reset)** -- The four #396 power-area checks, and where each is graded.
- **[7. Evidence](#7-evidence)** -- The suites, the planted mutants and the routed image.
- **[8. The split placement](#8-the-split-placement)** -- The firmware's AECP owner answers the REBOOT as the processor does: no frame taken from the SUCCESS, nothing after ENTITY_DEPARTING, then the platform's reset port starts the same reset while the saved-state store runs on.

## 1. The decision

**(b), a configuration reload from flash through ICAPE2 IPROG.**
The [assignment's ruling](https://github.com/kebag-logic/milan-fpga/issues/787#issuecomment-6493879824) preferred it, and the evidence below supports it.

The reload re-runs the configuration a power-on runs: the configuration logic reads the bitstream from the QSPI flash at
offset 0, where every profile keeps it ([BUILDING.md section 4](../integration/BUILDING.md#4-after-the-build-load-console-and-bench-roles)).
Global set/reset returns every register to its configured initial value.
Every block RAM and LUT RAM receives its bitstream contents again, and every MMCM and PLL is reconfigured and relocks.
So the fabric, the CPU and its ROM, the gPTP timestamping path and the clocking all start as from a cold boot.

Two things a power cut does are not done by IPROG, and the design adds them:

1. **The PHY is held in reset first.** IPROG does not reset the PHY.
   [`KL_reboot_ctrl`](../../hdl/milan/KL_reboot_ctrl.sv) raises `o_reboot_phy_hold`, and the SoC
   sets the LiteEth PHY reset from it, the `milan_mac_phy_crg_reset` CSR storage that drives the PHY's reset pin
   ([`sw/litex/milan_soc.py`](../../sw/litex/milan_soc.py), `MilanMAC`).
   The link drops, and the PHY renegotiates after the reload as after a cut.
2. **The saved state drains first.** A power cut cannot wait; a REBOOT can.
   The reset waits, within a bound, until everything accepted is in a journal slot or nobody is left to put it there
   (section 4).

A REBOOT also owes the network its farewell, which a cut does not send: the SUCCESS response, the notification to
the other registered controllers and, where the entity advertises, ENTITY_DEPARTING (Milan v1.2 5.6.3.3,
5.6.3.5.8 and 5.6.3.5.11, Table 5.51; IEEE 1722.1-2021 6.2.4.1.3 and 6.2.5.2.2). The processor raises its request
once the last of them has left its own transmit face, while that frame is still inside the SoC's MAC. So the PHY
hold also waits, within a bound, until every frame given to the MAC has reached its PHY (the egress wait below).

The rejected alternative is **(a), a fabric and CPU soft reset** without reconfiguration.
Section 2 shows it leaves the clocking, the memories and the PHY in their running state.
That is the class of state a power cut clears and a soft reset cannot be shown to clear.

## 2. What each candidate resets

| Item | (a) fabric and CPU soft reset | (b) IPROG with the PHY hold (chosen) | Power cut (the reference) |
|---|---|---|---|
| PHY (the RTL8211E on the GMII port) | Not reset. LiteEth's start-up pulse is 256 `sys` clocks (2.56 us at 100 MHz, `LiteEthPHYHWReset`), and nothing else drives the reset pin | Held in reset through `milan_mac_phy_crg_reset` for at least 3,500 ms before the reload; the link drops and renegotiates | Unpowered; the link drops and renegotiates |
| GMII/RGMII clocking and MMCMs | Not reset: the PLL reset is the board's reset button alone (`milan_soc.py`, `pll.reset.eq(~rst_n)`), so the MMCMs stay locked and the eth clocks keep their phase | Every MMCM and PLL is reconfigured and relocks; the eth clocks restart from the PHY after renegotiation | Same as (b) |
| gPTP timestamping path (the PHC, the plane, `KL_gptp_gmii_launch` and its 125:50 MHz crossing) | Registers with a reset return to it; memories, reset-less flops and the clock phase relation keep their running values | Every flop, memory and crossing starts from the bitstream, against freshly locked clocks and a freshly negotiated link | Same as (b) |
| The persistence journal (the A/B slots) | Whatever the reset interrupts | Drained first (section 4); a commit in flight completes, one that cannot is abandoned at a command boundary | Torn wherever the cut lands; the A/B contract keeps the other slot ([SAVED_STATE_FASTCONNECT.md 7](SAVED_STATE_FASTCONNECT.md#7-durability-the-ab-contract)) |
| The saved-state image in DRAM | Kept, with its validity | Not relied on: the DDR3 keeps power, but the boot path re-trains it and reloads the window from a validated slot | Lost |
| The boot path | The core restarts from its reset vector with the fabric configuration retained, the restart [#366](https://github.com/kebag-logic/milan-fpga/issues/366) records after a flash ([BUILDING.md section 4](../integration/BUILDING.md#4-after-the-build-load-console-and-bench-roles)) | The full power-on path: bitstream, BIOS, SDRAM training and memtest, AEM copy and CRC, `nvm_boot()`, restore walk, entity enable | Same as (b) |
| QSPI flash | Not affected | Keeps power; the reload waits until the writer is done with it (section 4) | Unpowered |
| `BOOTSTS` | Unchanged | `status_0` records the IPROG attempt and `status_1` the previous configuration | A fresh single configuration |

The last row is the one visible difference of (b) at the device: a `BOOTSTS` read after a REBOOT shows IPROG set,
which [BUILDING.md section 4](../integration/BUILDING.md#4-after-the-build-load-console-and-bench-roles) reads as a fault only after a first boot that no REBOOT preceded.

## 3. The sequence and its bound

[`KL_reboot_ctrl`](../../hdl/milan/KL_reboot_ctrl.sv) is vendor-neutral and lives in `milan_datapath`.
It counts the datapath's millisecond tick and runs four phases on the processor's held request:

| Phase | Ends when | Bound |
|---|---|---|
| DRAIN | `nvm_backed = 0`, or `nvm_dirty = 0` and `nvm_pend = 0`; otherwise at the deadline | at most `REBOOT_DRAIN_MS_P` = 10,000 ms + 1 tick |
| EGRESS | ends on a tick once no frame is held in the control frame FIFO ahead of the MAC port, none is half taken at the port and none it handed over is still in the MAC, and the path has stayed so since the previous tick: a whole quiet millisecond after the last frame left the MAC's PHY interface; otherwise at the deadline | at most `T_EGRESS_MS_C` + 1 tick, derived from the MAC's statement and the FIFO's depth: 4 ms on the AX7101, 32 ms on the Arty, 48 ms at the datapath's default |
| HOLD | `o_reboot_phy_hold` rises at its start and stays up; the phase ends on the first tick after `REBOOT_HOLD_MS_P` on which `nvm_owed = 0`, the writer owes the flash nothing more (section 4); otherwise at the limit | more than `REBOOT_HOLD_MS_P` = 3,500 ms; at most `REBOOT_HOLD_MAX_MS_P` = 12,000 ms + 1 tick |
| IPROG | eight clocks of ICAPE2 words, CSIB low | 8 clocks; then HOLD again, by the same rule, so the words repeat while the device still runs |

**The bound.** From `reboot_req_o` to the clock ICAPE2 takes the IPROG command word: at most
`REBOOT_DRAIN_MS_P` + `T_EGRESS_MS_C` + `REBOOT_HOLD_MAX_MS_P` + 3 ms + 8 clocks. That is 22,007 ms and 8 clocks on the
AX7101, 22,035 ms on the Arty and 22,051 ms at the datapath's default statement. The hold passes its 3,500 ms only
when the writer still owes the flash work by then, which takes a flash that is slow, has failed or cannot be asked, or a
change accepted after the alarm. When it owes none, `REBOOT_HOLD_MS_P` takes the limit's place: 13,507 ms, 13,535 ms and 13,551 ms.
When the saved state is already durable, the usual case on the bench, it is at most
`T_EGRESS_MS_C` + 3,502 ms and 8 clocks, 3,506 ms on the AX7101; the egress wait itself usually ends on its quiet tick,
one to two milliseconds after the last frame left. The configuration load and the boot that follow are the power-on
path's.

### The egress wait

**Why it exists.** On silicon, a REBOOT of an advertising entity sent its SUCCESS response and its notification, and
then nothing: no ENTITY_DEPARTING ([#787](https://github.com/kebag-logic/milan-fpga/issues/787#issuecomment-6518083444)).
The PHY hold rose two clocks after the request. The processor raises `reboot_req_o` once the DEPARTING's last byte has
left its own transmit face, but the frame still had to cross the `KL_pp_shadow` packer's last beat, the SoC's
`mac_tx_cdc` and store-and-forward `tx_sf`, the LiteEth core's own crossing and pipeline, and the PHY stage. The PHY
reset dropped it there. `tb/verilator/pp_shadow` section `[RB]` reproduces it at the head before the fix: graded at a
MAC model's wire-side output, the DEPARTING never leaves.

**What it observes.** `KL_reboot_ctrl` keeps an account from reset, because a frame in the MAC when the request rises
was handed over before it. The datapath's own MAC port counts a frame in on its last beat. Ahead of the port, the
control frame FIFO (#1115) stores each control frame whole before the port sees its first beat, and while it holds a
frame or part of one it raises `path_busy_i`, which keeps the path from counting as empty. The MAC counts a frame out:
`MilanMAC` flips a reset-less toggle, `ethtxend_tgl`, on the last octet of every frame at LiteEth's `phy.sink`, the
stream the PHY's transmit register stage consumes and the seam `KL_gptp_gmii_launch` already observes. The toggle
reaches the datapath as `i_ethtxend_tgl` and is synchronised there like the link guard's three toggles. The wait ends
on a tick once no frame is held ahead of the port, none is half taken at it and none is in the MAC, and the path has
stayed so on every clock
since the previous tick: a whole quiet millisecond after the last frame, which covers the PHY's own transmit path.
Everything is parent code; LiteEth is used as pinned.

**What it does not stop.** The MAC port is not gated: no gate may sit between the MAC-boundary arbiter and the MAC
handshake, which is the gPTP plane's direct path (#187, builder gate 1b). It does not need one. Every frame the REBOOT
owes the network, the response, the notifications and ENTITY_DEPARTING, was handed to the MAC before the request, so
the account holds it from the moment the request rose. Frames other sources start later, a stream's next PDU, a MAAP
probe or a gPTP message, are counted like any other and waited for while the path still empties. One that starts
after the wait has ended is lost with the PHY reset and the reload, as at a cut; traffic that never leaves a quiet
millisecond ends the wait at its bound.

**The bound, derived.** A MAC that never finishes, with a stopped transmit clock for example, ends the wait at
`T_EGRESS_MS_C`: the time to send `REBOOT_MAC_TX_OCTETS_P` at `REBOOT_MAC_MIN_MBPS_P`, rounded up to whole
milliseconds, plus the quiet millisecond. The MAC states both through `milan_datapath`'s parameters.
`_mac_tx_egress_octets` in `sw/litex/milan_soc.py` computes the octets from the depths the FIFOs are built with, so
the bound cannot drift from the build. The builder states the same two values by evaluating those definitions out of
the SoC (`reboot_mac_statement` in `sw/builder/endstation_builder.py`). Builder gate 23m requires every config's
Instance to bind exactly what it states, and gate 1f holds the FIFOs to the named depths and the toggle to its seam. It counts every beat of `mac_tx_cdc` (17), `tx_sf` (513) and the core's
crossing and stages (34) at 8 octets. It adds, for every frame those beats can belong to (61: one per beat outside
`tx_sf`, its 8 frame slots and 2 more inside it), padding to 60 octets, the FCS, the preamble and start delimiter,
and the gap: 84 octets. Last comes one maximum envelope frame on the line, 2,020 octets. The total is 11,656 octets
(IEEE 802.3-2022 3.2.1, 3.2.2, Table 4-2).
The datapath adds what its control frame FIFO can still owe, `REBOOT_PATH_OCTETS_C`, from its own depths (#1115).
A frame is at least one beat, so its 256 beats hold at most 256 frames. The datapath states 8 octets and the gasket's gap for each beat (`PATH_TX_OCTETS_P`) and the 256 frames (`PATH_FRAMES_P`).
`KL_reboot_ctrl` adds the 84-octet framing for each frame, from the same constant it uses for the MAC.
The gap is `CTL_IFG_GAP_CYCLES_P` clocks in octet times at the slowest rate, rounded up: at 50 MHz, 1,280 at 1 Gb/s, 128 at 100 Mb/s and 13 at 10 Mb/s.
The gap runs while the MAC sends, so adding it over-counts.
`LiteEthPHYGMII` runs at 1 Gb/s only, so the AX7101's bound is 4 ms (351,232 octets from the FIFO).
The deferred GMII/MII live switch (#1032, #1058, `milan_gmii_mii.py`), built only with `--experimental-mii-live-switch`, states 100 Mb/s, and its bound is 7 ms.
`LiteEthPHYMII` runs at 10 or 100 Mb/s, so the Arty's is 32 ms.
A MAC that states nothing gets the datapath's default, 32,768 octets at 10 Mb/s, and at the default 100 MHz clock 48 ms.

**What can lengthen it, and nothing can shorten it.** A frame the MAC takes and never sends leaves the count high, and
the wait then runs to its bound: the MAC's internal loopback, or a reset of one side of the MAC only. The count
saturates and cannot wrap, so it can only make the wait longer. While the link guard holds both the MAC's `sys` side
and its eth side in reset, every frame the MAC held is gone, and the count is cleared.

**The words.** The 7-series IPROG sequence through ICAPE2, as configuration words:

| Clock | Word | Meaning | On the ICAPE2 `I` bus |
|---:|---|---|---|
| 0 | `0xFFFF_FFFF` | dummy word | `0xFFFF_FFFF` |
| 1 | `0xAA99_5566` | sync word | `0x5599_AA66` |
| 2 | `0x2000_0000` | type-1 NOOP | `0x0400_0000` |
| 3 | `0x3002_0001` | type-1 write, one word, to WBSTAR (register `0b10000`) | `0x0C40_0080` |
| 4 | `0x0000_0000` | the warm-boot start address: the bitstream at flash offset 0 | `0x0000_0000` |
| 5 | `0x3000_8001` | type-1 write, one word, to CMD (register `0b00100`) | `0x0C00_0180` |
| 6 | `0x0000_000F` | IPROG (command `0b01111`) | `0x0000_00F0` |
| 7 | `0x2000_0000` | type-1 NOOP | `0x0400_0000` |

The ICAPE2 data bus takes every byte with its bit order reversed, so the module drives the right-hand column.
The 7-series configuration user guide is not in the local standards set, so the words are cited from the tree's own
pinned sources instead: the type-1 header, the register and the command encodings are the pinned LiteX ICAP core's
(`litex/soc/cores/icap.py` at the `sw/litex/litex_pins.txt` revision: `ICAP_SYNC`, `ICAP_NOOP`, `ICAP_WRITE`,
`ICAPRegisters.WBSTAR` and `.CMD`, `ICAPCMDs.IPROG`, and the per-byte bit reversal at its instance).
The vendor's own ICAPE2 simulation model reverses each byte the same way (`bit_revers8`).
Writing WBSTAR explicitly, rather than relying on its power-on value as the LiteX reload does, pins the reload to the
offset-0 bitstream whatever an earlier configuration left there.

The SoC attaches the two ends and adds no logic of its own. `MilanMAC` instantiates `ICAPE2` with `ICAP_WIDTH = X32`,
clocked by the datapath clock the words are generated in (50 MHz on the AX7101, inside the primitive's 100 MHz), with
`RDWRB` tied to write.
The PHY hold crosses into `sys` through a `MultiReg` and sets the PHY reset's CSR storage.
A CPU write to that CSR in the same cycle can clear it for that one cycle, and the hold sets it again on the next.
No firmware writes it.
While the PHY is held its receive clock stops, so [`KL_link_guard`](../../hdl/common/KL_link_guard.sv) declares the
clock dead and holds the MAC's resets, as for any link loss ([clock-domain guide](../litex/CLOCK_DOMAINS.md#resets)).
The guard's toggles are reset-less observers outside the hold, so it cannot deadlock on it, and the reload follows
before anything waits for the recovery.

**The contract change is one documented reset-control bit, `o_reboot_phy_hold`, the ICAPE2 port that carries the
fixed IPROG words to the primitive, and the MAC's frame-end toggle `i_ethtxend_tgl` with the two parameters by which
the MAC states its transmit side.** No processor port beyond #203's `reboot_req_o` is added, and in the all-fabric
build no CSR and no register field; section 8 names the split's two. The [integration contract](../integration/INTEGRATION_GUIDE.md) lists the group. Leaving the outputs open and
the toggle tied 0 is safe with `MAC_GATE_P` = 0: a REBOOT then only takes the entity off the network until the next
reset, as the processor documents, and its egress wait runs to its bound. With `MAC_GATE_P` = 1, the default, the
toggle must come from the MAC: without it one gPTP or control frame leaves and no other (#1118).

## 4. A journal write in progress

The firmware owns the flash; the fabric holds the record image in DRAM behind `KL_nvm_backend`
([SAVED_STATE_FASTCONNECT.md 8](SAVED_STATE_FASTCONNECT.md#8-where-the-image-lives-in-fabric-and-what-it-costs)).
A commit is an erase of the non-authoritative slot, its page programs and a read-back.

**A commit in flight completes.** The drain waits while a live writer (`nvm_backed = 1`) still has committable work
(`nvm_dirty`) or accepted work not yet committable (`nvm_pend`). A capture under commit keeps `nvm_dirty` set until its
acknowledgement, so the drain ends after the read-back of the last commit that matters, with the flash idle.
A change a controller made just before the REBOOT is therefore kept: the producer's 500 ms debounce, the writer's
1,000 ms debounce and T-NVM-COMMIT-TIMEOUT's 8,000 ms all fit inside the 10,000 ms drain
([SAVED_STATE_FASTCONNECT.md 9.4](SAVED_STATE_FASTCONNECT.md#94-the-deadlines)).

**The drain does not wait for a loss.** With no live writer (never backed, held by an unread slot, or revoked by a
lapsed deadline, a reported flash failure or the manager alarm), the state is already reported as not saved, so the
drain ends at once. A writer that heartbeats but never commits is stopped by the deadline. The writer may go on saving
after either.

**The reload waits for the writer.** A NOR flash busy with an erase or a program does not return array data, so a
reload then would read no bitstream. The HOLD phase therefore lasts 3,500 ms, longer than the media's worst-case
64 KiB sector erase (tSE(max) 3,000 ms), and then until the writer owes the flash nothing more, `nvm_owed = 0` (#1210).
The rule is the same in both builds. Each says what is owed in its own way:

| Build | `nvm_owed` is 1 | A failed attempt's retry |
|---|---|---|
| all-fabric | while a capture is open, from its ARM to its ACK, its RELEASE or a new image (`KL_nvm_backend`). The firmware sends the RELEASE of a failed write only once the flash answers idle | is not waited for: the capture closes between two attempts, so the reload may come before the retry, and that change is lost |
| split | `F_NVM.OWED`: the store's writer runs, and it is in a save or holds a change it has not given up; or the flash answers busy | is waited for, up to the limit: a change stays owed until a slot holds it or its third attempt has failed |

A writer that is held or off owes nothing, nor does a change given up, so such a device reloads after 3,500 ms if its flash
answers idle. In the split build a flash whose status cannot be read counts as busy, so it holds the reload to the limit.
In the split build nothing new is accepted after the SUCCESS, so `nvm_owed` falls once and does not rise again before the
reload, as long as the flash goes on answering: one whose status can no longer be read counts as busy, and `nvm_owed` rises
for it. A change accepted after the alarm, for which the drain does not wait, is saved during the hold if the flash works.

**Two saves fit in the split's hold.** A change that comes while a save runs, to a record the save already holds, needs a
second save. No third one follows, since nothing is accepted after the SUCCESS. While a save runs the platform gives the
store a step in every pass, not one a centisecond. The sum for the largest container, 14,240 B in 56 pages at 8x8:

| Part of one save | One name changed (two records) | Every record changed (172) |
|---|---:|---:|
| the sector erase, tSE(max) | 3,000 ms | 3,000 ms |
| 56 page programs, tPP(max) 5 ms | 280 ms | 280 ms |
| 398 steps (343 since #1418), one more for each further record ([the count](SPLIT_CONTROL_MEMORY.md#a-saves-worst-case-and-one-build-a-pass-either-way)), and a pass more after each of the 57 waits, at 2 ms a pass | 455 passes, 910 ms | 625 passes, 1,250 ms |
| one save | 4,190 ms | 4,530 ms |
| **two saves** | **8,380 ms** | **9,060 ms** |

The sum stays at the 398 steps a save took before [#1418](SPLIT_CONTROL_MEMORY.md#the-next-page-in-the-step-that-finds-the-last-one-ended-1418),
which took one from every page after the first, so it is an upper bound.
The margin to the 12,000 ms is 2,940 ms, so a good flash loses no change, at any shape. The 2 ms a pass is itself an
allowance: in the CPU simulation of section 8 such a pass takes 0.8 ms at 1x1, and the loop's heaviest pass with a step
took 1.156 ms at 8x8 ([the measurement](SPLIT_CONTROL_MEMORY.md#a-burst-of-names-and-a-change-in-flight-920)). On the host
models, with a pass every 2 ms, two saves of one changed name ended 8,019 ms after the reset port at 8x8 before #1418.
At a step a centisecond they took 13,869 ms.

**The hold has a limit, 12,000 ms, and the reload then comes even with a write open.** A REBOOT always ends in a
reload. Three cases reach the limit: a flash that never answers idle, one whose status cannot be read, and, after the
alarm, one that fails and is slow. At the data sheet's longest erase the third attempt at a change may not fit: three
erases of 3,000 ms, two waits of 1,000 ms before a retry and the store's steps come to more than 12,000 ms with the
change's own window. In all of them the flash is at fault, and a change may be lost. A write cut there leaves the slot
as a power cut would, and the A/B contract keeps the authoritative one.

An erase the operator starts on the console (`milan_nvm wipe`) opens no capture. The hold covers it by its 3,500 ms only.

## 5. Why the JTAG-reload defect cannot recur

A JTAG reload is excluded because it is known to leave TX timestamps wrong (this issue, and the #396 owner decision).
The tree records no root cause for that defect: the [FPGA design reference](../fpga/FPGA_DESIGN.md) at the base of #787 carries no note on it.
So the argument is by difference, and the bench check below decides it.

A JTAG reload and the chosen reload reconfigure the FPGA the same way: global set/reset, memory initialization and the
MMCMs relocking. What a JTAG reload does not do, and a power cut does, is outside the FPGA:

- **The PHY is not reset and the link need not drop.** During any reconfiguration the FPGA releases its pins (high
  impedance, pulled up where the configuration enables that), so nothing holds the PHY's reset pin. The PHY keeps its negotiated state and its receive
  clock, and the link partner may never see a link-down, so its gPTP port keeps its measured neighbour delay and rate
  ratio from before the reload.
- **The image may not be the flash image.** A JTAG load writes a bitstream from the host into the configuration memory;
  [QSPI_FLASHBOOT.md](../integration/QSPI_FLASHBOOT.md) warns that a different build needs its own descriptor image.

The chosen reset removes both. The PHY is held in reset for at least 3,500 ms before the reload, so the link drops at both ends
and the partner's gPTP port is disabled while it is down, so its peer-delay state machine starts again as after a
cut (IEEE 802.1AS-2011 11.2.15; 11.2.2 determines asCapable through that mechanism). The image is the one
the flash holds at offset 0, the one a power-on loads. What remains different from a cut is power to the PHY, the
flash and the DDR3; a defect that lived there would be one a JTAG reload and a REBOOT share with no other reset.

**The bench decides.** The #396 `power` area grades, after every soft reset, that asCapable returns and that both ends'
measured link delay, the reference peer's computed from the DUT's Pdelay_Resp transmit timestamp and the DUT's own from
its Pdelay_Req transmit timestamp (802.1AS-2011 11.2.15, 10.2.4.7), stays within a tolerance of its pre-reset value.
A wrong TX timestamp moves one of them.

## 6. After the reset

| #396 power-area check | Clause | Where it is graded |
|---|---|---|
| the eight Milan state items are restored | issue #70's inventory, Milan v1.2 5.3.8.2/5.3.8.3 | `power.state-restored`, every cycle |
| ADP re-advertises within its valid time | Milan v1.2 5.6.2 (valid_time 10, 20 s), 5.6.1 | `power.adp-valid-time`, from T0, the host-timestamped REBOOT command |
| gPTP locks again with correct TX timestamps | IEEE 802.1AS-2011 11.2.2, 11.2.15 | `power.gptp-relock`, every soft reset |
| bound streams rebind inside #75's bound | Milan v1.2 5.5.1.4, 5.5.2.6; #75 | `power.automatic-restore-bound` and `power.rebind-bound` |

The soft reset itself is graded by `power.reboot-reset`: the REBOOT is answered SUCCESS, ENTITY_DEPARTING leaves after
the response (Milan v1.2 5.6.3.3, the SHUTDOWN event), and the DUT's link drops within 11 s of T0, the drain and
egress bounds rounded up. The egress wait is what puts ENTITY_DEPARTING on the wire before the link drops. Before the
reload the device has already left the network: ENTITY_DEPARTING tells every controller, and the processor serves no
command after the response. The ADP budget is 20 s from T0. The reset spends about 3,503 ms of it on a durable state,
and the rest is the power-on path's configuration and boot, as for a cut. A hold that waits for a slow or failing flash
takes its time from the same 20 s, and at its limit the reset alone can pass them.

The [UART smoke](../integration/BAREMETAL_FIRMWARE.md#uart-commands) grades the console a REBOOT leaves behind with
`--after-reboot`: one BIOS pass, then the gPTP lock and the measured peer delay it grades after a flash.

## 7. Evidence

| Evidence | What it proves |
|---|---|
| [`tb/verilator/reboot_ctrl`](../../tb/verilator/reboot_ctrl/README.md) | every drain exit; the egress account (frames in the MAC at the request, a frame in progress held back across ticks, a take on the clock of an end, a flush, a stray end, a frame between two ticks, a frame stored ahead of the port); every bound against the documented and derived values at three tick phases and at three statements, one with the path ahead of the port, with the stated bound from the request to the IPROG word; the eight words bit-reversed, the PHY hold held through and after them, the retry, a one-clock request, resets during the hold and the words; the hold until the writer owes nothing, a second need and a live writer's included, and its limit; 40 planted mutants, each caught by its named check |
| [`tb/verilator/pp_shadow`](../../tb/verilator/pp_shadow/README.md) section `[RB]` | the real wiring from an AECP REBOOT on the MAC RX port, graded at a MAC model's wire-side output: the hold after the processor's request, SUCCESS, the notification and ENTITY_DEPARTING whole and in order before the PHY hold, the hold more than a tick and at most two after the last frame, the words after the hold and their retry; without advertising, no DEPARTING and the hold after the last frame the port started; with a dead transmit clock, the hold at the egress bound; a refused REBOOT resets nothing; no cycle of the rest of the run holds the PHY or drops CSIB; with a capture open, the reload only after its RELEASE. `make reboot-mutant` plants eight arms, each caught by its named check: the request ignored, an early request, the PHY hold on the request alone, an egress wait that ignores the MAC FIFO, ignores the control frame FIFO ahead of the port or has no bound, the toggle unwired, and the open capture unwired |
| `sw/builder/test_builder.py` gates 1f and 23m | the FIFOs built from the named depths, the statement from `_mac_tx_egress_octets` and the PHY table, the toggle reset-less in `eth_tx` on `phy.sink`'s last octet, the no-MAC stub's zero toggle, nine cuts each refused by name; every config's Instance binding exactly the builder's evaluated statement |
| [`sw/firmware/nvm_hosttest/test_reboot_hold.py`](../../sw/firmware/nvm_hosttest/README.md#a-reboots-reload-finds-the-flash-idle) | the all-fabric firmware against this rule: with the REBOOT at every 250 ms after a change, inside its save too, with a good, a failing, two slow and a dead flash and the alarm down and up, the flash is idle at the reload, and only the dead one reaches the limit; four planted defects |
| The shipping route | the resource gate on `route-1x1`, `ooc-1x1` and `ooc-8x8` ([SUBMODULES.md](../reference/SUBMODULES.md), the #787 adoption record) |
| The bench | the #396 `power` area's 50 soft resets on the shipping image, the manager's step after merge |

## 8. The split placement

In the split (`CTRL_SPLIT_P` = 1, #665) the processor is not built, and the firmware's AECP owner answers the REBOOT ([#871](https://github.com/kebag-logic/milan-fpga/issues/871)).
The reset is sections 1 to 4's, unchanged: `KL_reboot_ctrl`'s drain, egress wait, PHY hold and IPROG.
The request's source differs, and the firmware keeps the processor's window from the SUCCESS to the request (REQ-FWX-001; the processor's `06_aecp_engine.md` section 6.11).

**The command.** [`sw/firmware/ctrl/aecp`](../../sw/firmware/ctrl/aecp/README.md) judges IEEE 1722.1-2021 7.4.43 in the processor's order.
A command shorter than Figure 7-68's four bytes is BAD_ARGUMENTS, another type NOT_SUPPORTED and another ENTITY index NO_SUCH_DESCRIPTOR.
Another controller's lock is ENTITY_LOCKED (7.4.43.2), and a change the platform has not applied ENTITY_MISBEHAVING, as for every change.
Otherwise the answer is SUCCESS, notified to every other registered controller (7.5.2; Milan v1.2 5.4.5.2).
A composition without a reset port answers NOT_IMPLEMENTED, as before.

**No frame is taken from the SUCCESS.** The processor's top discards every frame that starts on `rx_*` from the SUCCESS, so no ADP, ACMP or AECP command reaches an engine.
In the split every channel's take is behind the platform's gate on `aecp_reboot_accepted`, which is true from the SUCCESS.
So no ADP, ACMP, AECP, MAAP or SRP frame is taken: each stays in its ring, and the mailbox drops whole one that then finds no room (`RX_DROP`).

**The order.** The [platform](../../sw/firmware/ctrl/plat/README.md) waits until the SUCCESS and its notifications have left the mailbox (`aecp_reboot_due`).
A notification the owed-notice queue holds (#894) leaves from AECP's poll, after every notice owed before it, and the REBOOT is due only once that queue is empty and each of its frames has completed.
From the SUCCESS THE RETRY's round, like the poll, starts no probe or notification.
From then it no longer services the loop, so no channel starts another transmission.
Once every other channel's ring has drained, ADP shuts down, so each advertising interface sends ENTITY_DEPARTING (Milan v1.2 5.6.3.3).
Nothing follows it until the reset, as the processor's transmit gate closes every lane but ADP's from its last ENTITY_DEPARTING.
A frame committed before it has already left, so none follows it on the wire either.
Once ADP's ring has drained too, the platform writes 1 to the reset port.
From the mailbox to the control frame FIFO the path is cut-through (`KL_mbx_cdc`'s 16-byte FIFO, `KL_ctrl_split`'s packer, `ctl_tx_mux`), and the FIFO stores each frame whole before the MAC port sees it (#1115).
So a frame that has left the mailbox is already held in the FIFO, or half taken at the MAC port, when the request arrives, and the egress wait holds the PHY until it has left.

**Its record.** The CPU budget harness's answering-ports arm, whose image has a reset port as the platform's does, measures each REBOOT record in its `aecp-reboot` group ([`reboot_group.py`](../../tb/verilator/ctrl_service_budget/reboot_group.py)).
At 1x1/1if the accepted REBOOT, its notice owed to every registration, is 11,467 CPU cycles, 125 us by the rule (the cycles at the CPU clock, plus 5 %, rounded up to 5 us), and the dearest refusal, ENTITY_LOCKED, 10,511 cycles, 115 us.
Each is an ordinary AECP record, within `record.aecp`'s 240 us, and `record_classes.py` holds it so and refuses a pass without an accepted and a refused one.
At 8x8/2if, reported, they are 95 and 115 us, within 265.

**The port.** `milan_soc.CtrlReboot` is one CSR bit, `ctrl_reboot_req`, in its own bank below the mailbox's record mover's (`n_locs - 4`; the mover's bank, #894's, is `n_locs - 3`).
A `MultiReg` crosses it into the datapath's clock, onto `milan_datapath`'s `i_reboot_req`.
The split branch drives `reboot_ctrl.reboot_req_i` from that input alone, which the split census holds (`G_CARRIED`).
A later write of 0 cancels nothing. The split adds this one CSR bit and one datapath input, and to the mailbox one status bit, `F_NVM.OWED` (contract 2.5, #1210).

**The journal.** From the loop's last pass the platform services the saved-state store, a step in every pass while a save runs and else one a centisecond, and its F_NVM, and, once every other ring has drained, ADP's poll until the port fires.
So a write in progress completes, and the drain sees it complete.
No frame or event is taken, so nothing new becomes dirty.
A store whose writer is held, or that abandoned a change since reset, reads not backed, so the drain ends at once.
The store runs on through the hold, and `F_NVM.OWED` keeps the reload back until its last write or retry is done, as section 4 states.
A CPU that stops leaves the bit as it was, so the hold ends at 3,500 ms or at its limit.

**The bound.** The firmware stage has no bound while a mailbox ring is held.
It waits for the SUCCESS, its notifications and every ring to drain, so a datapath that never takes a frame holds the reset port back.
The processor documents the same of its MAC: "A MAC that never takes a frame holds the request back" (section 6.11).
Section 3's bound to the IPROG word starts at the port.

**One measurement.** In the CPU simulation's REBOOT scenario (the shipping shape, no ring held, a save running), the reset port rose 88,130 bus cycles after the REBOOT command's last byte reached the mailbox.
That is 88,130 CPU cycles, 0.881 ms with the split CPU at 100 MHz on the bus clock.
The SUCCESS left at 0.142 ms, its notification at 0.250 ms and ENTITY_DEPARTING at 0.813 ms.
These are that scenario's figures, not a bound.
The write in progress at the REBOOT then kept the drain 81.7 ms, on a flash model that erases in 20 ms and programs a page in 0.5 ms (841.7 ms at a step a centisecond).

| Evidence | What it proves |
|---|---|
| `sw/firmware/ctrl/test/test_aecp.cpp`, `Core.Reboot*` | each route, the index judged before the lock, the notification, the acceptance at the SUCCESS before any poll hands its frames over, no command after it, nor a probe or notification started by the poll or by THE RETRY's round, the reset due only once every frame has completed, and NOT_IMPLEMENTED without a port; fifteen planted defects in `aecp_reboot_mutants.py`, which `aecp_mutants.py` plants |
| `sw/firmware/ctrl/test/test_plat_boot.cpp`, B11 to B23 | the order on the mailbox model, held and full rings included; each refusal in service; the reset and the boot after it; a REBOOT during a journal write; nothing taken or sent after the port; a frame on each of the ADP, ACMP, AECP, MAAP and SRP channels left in its ring after the SUCCESS and while its SUCCESS cannot be handed over, and a MAAP, an SRP and a second AECP frame queued with the REBOOT left in their rings in the pass that takes it; no ACMP, AECP, MAAP or SRP transmission after ENTITY_DEPARTING, which waits while the ACMP, MAAP or SRP ring holds a frame (AECP's holds only the REBOOT's own frames, which `aecp_reboot_due` waits for). AECP's check after the DEPARTING has no defect of its own, because AECP starts no frame after its SUCCESS. Its three layers each carry one: the loop's stop (`plat-reboot-transmits-after-the-departing`, on the ACMP, MAAP and SRP checks), the receive gate (`plat-reboot-takes-aecp-frames-after-the-success`) and AECP's own silence (`reboot-serves-after-its-success`, `reboot-probes-after-its-success` and `reboot-retries-after-its-success` in `aecp_reboot_mutants.py`, which `aecp_mutants.py` plants); twenty-two planted defects in `plat_mutants.py`, one per channel for the gate and one per ring for the wait |
| [`tb/verilator/ctrl_reboot`](../../tb/verilator/ctrl_reboot/README.md) | the same on the split CPU, its flash kept across the reset: the #396 power-area checks, the order at the mailbox with an AEM command and a BIND_RX in the window, the refusals, a REBOOT inside a journal write, `F_NVM.OWED` up in it and low at the reload, and a cut one, with five planted images and nine grader controls, each caught by its own words |
| [`tb/verilator/ctrl_service_budget`](../../tb/verilator/ctrl_service_budget/README.md#reboot), `aecp-reboot` | each REBOOT record, accepted and refused, at 1x1/1if and 8x8/2if, held as an ordinary AECP record by `record_classes.py`, which refuses a pass without either, with three planted controls |
| `sw/mailbox/census_split.py`, `G_CARRIED` | the split's request net driven by `i_reboot_req` alone, with two planted edits |
