<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# Interfaces of the control stack and of the FPGA

**Level:** developer and reviewer. You should know the [mailbox split](MAILBOX_SPLIT.md) and the [datapath's face](DATAPATH_FACE.md).

This page is the agreed design of the interfaces between the FPGA, the mailbox, the firmware and the protocol stack.
Section 6 lists the steps that lead there. Steps F1 to F3 are done; the other steps are planned.

`F:` is this repository, `S:` is [tsn-c-stack](../../third_party/tsn-c-stack), and `F:.../` is `F:sw/firmware/ctrl/`.
A line number is the line at commit `e84867d6b2` for `F:`, and at `79ed6ba` for `S:`, which is newer than this repository's pin until step S0. Later commits move the lines.

## Contents

- **[1. The whole on one page](#1-the-whole-on-one-page)** -- The six interfaces, who owns each, and what each must never carry.
- **[2. The C side](#2-the-c-side)** -- The clock, timer and seed that all four protocol cores share, and what stays separate.
- **[3. The HDL side](#3-the-hdl-side)** -- Where a module is wide, what the tools accept, and the generated struct types.
- **[4. The memory of the control processor](#4-the-memory-of-the-control-processor)** -- One key, and why everything stays in block RAM by default.
- **[5. What not to touch, and the limit of each step](#5-what-not-to-touch-and-the-limit-of-each-step)** -- The parts to leave alone, and the proof each step owes.
- **[6. The steps](#6-the-steps)** -- Small pull requests in their order.
- **[7. Decisions](#7-decisions)** -- What is decided, what is open, and what was not measured.

## 1. The whole on one page

The FPGA keeps every deadline of a sample and of a time stamp. The control processor does control work with a bound: it talks to controllers on the network. It is small and may be slow; no audio sample and no time stamp ever waits for it.

```mermaid
flowchart LR
  subgraph FPGA["FPGA: samples, time stamps, shaping"]
    PINS["1 audio pins<br/>I2S, TDM, DAC"] <--> MEDIA["media path<br/>AAF, CRF, media clock,<br/>audio buffers, shaping"]
    TIME["gPTP, PHC,<br/>time stamps"] --- MEDIA
    MEDIA <-- "1 MAC stream" --> MAC["MAC and PHY"]
    MAC --> FILT["ingress filter"] --> MBX
    MBX["mailbox<br/>frame rings, timers, events,<br/>published state, questions"] --> MAC
    MEDIA <-- "2 control face" --> MBX
    CHI["3 host window"] --- MBX
  end
  subgraph CPU["control processor: soft core now, another one later"]
    DEV["device code:<br/>loop, driver, store"] -- "5 each core's own header" --- STACK["tsn-c-stack<br/>ADP, ACMP, MAAP, AECP"]
    STACK -- "4 common port" --- DEV
  end
  CHI <--> DEV
  CPU <-- "6 memory" --> MEM["block RAM; DDR or a SoC's DDR<br/>only for what has no time limit"]
```

| # | Interface | Owner (one file) | Users | Must never carry |
|---|---|---|---|---|
| 1 | Audio pins and the MAC stream | the datapath's port list, `F:hdl/milan/milan_datapath.sv:246-285` | codec, PHY, MAC | anything that waits for software |
| 2 | Control face: published state, settings, four questions, events, control frames | the contract `F:sw/mailbox/mailbox.yaml` | datapath and mailbox | audio samples, AVTP stream frames, a second copy of a value |
| 3 | Host window: one bus slave, 32-bit accesses | the contract `F:sw/chi/chi.yaml` | the one control processor | a second way in |
| 4 | Common port: clock, timer, seed | new `S:include/tsn_port.h` (section 2) | all four protocol cores | a frame, a register address, any protocol meaning |
| 5 | Each core's own header: frames, refusal, media calls, saved state | `S:include/adp.h`, `maap.h`, `acmp.h`; AECP's `aecp.h` | the device code | another core's meaning |
| 6 | Control memory | the builder's key `control.memory` (section 4) | the control processor | outside the chip: code or data on a timed path |

## 2. The C side

Only what has one meaning in all four cores becomes common. One table and one life cycle for all cores would lose information (2.1).

### 2.1 What is the same, and what only looks the same

| Thing | Today | Common? | Why |
|---|---|---|---|
| Clock in milliseconds | ACMP and AECP read it (`S:include/acmp.h:315`, `F:sw/firmware/ctrl/aecp/aecp.h:184`); ADP and MAAP do not | **yes** | one meaning everywhere |
| Timer | ADP, MAAP: start with a delay, stop (`S:include/adp.h:154-155`, `S:include/maap.h:36-37`). ACMP, AECP: arm with a deadline (`acmp.h:318`, `aecp.h:186`) | **yes**, the deadline form | the fabric timer takes a deadline (`F:.../mbx/mbx.h:244`); the two delay adapters add the time themselves (`F:.../adp/adp_mbx.c:30`, `maap/maap_mbx.c:27`) |
| Seed | four names for one shape: `seed` (`adp.h:161`, `acmp.h:322`), `clock` (`maap.h:42`), `random` (`aecp.h:185`) | **the name only** | each core draws at its own moment from its own source (`S:src/adp.c:103`, `S:src/acmp.c:454-456`, `S:src/maap.c:193`, `F:.../aecp/aecp.c:106`). Each core keeps its own table, so its own source |
| Send | one identical line in ADP, MAAP, ACMP (`adp.h:150`, `maap.h:35`, `acmp.h:313`); AECP adds a cookie and a fan-out (`aecp.h:183`, `:226-227`) | no | only AECP needs a completion, and cookie 0 is a real one: a REBOOT waits for it (`aecp.c:270`, `:680`, `:383`) |
| Frame in, refusal | ACMP returns `bool` (`acmp.h:462`); the others take every frame | no | only ACMP declines. Its declined BIND_RX changes state (`S:src/acmp.c:1193-1197`) and must come back in order, before the expiries ([`S:PORTING.md:87-88`](https://github.com/kebag-logic/tsn-c-stack/blob/79ed6bab5d610848302df48c8bdd26bcfe10ea4e/docs/PORTING.md#L87-L88)) |
| Link | ADP reads a level and takes edges (`adp.h:159`, `:204`); MAAP takes edges (`maap.h:87`) | no | level and edge differ: a level read twice loses a short loss (`F:.../maap/maap_mbx.c:210-220`) |
| gPTP state | one identical line in ADP and ACMP (`adp.h:157`, `acmp.h:320`); AECP asks for more, and may be refused (`aecp.h:188`) | no | two cores, already the same text. The stack never runs gPTP |
| Saved state, media calls | ACMP `persist`, `publish`, `admit`, `srp` (`acmp.h:353`, `:328-336`, `:351`); MAAP `range` (`maap.h:40`); AECP `changed` and eight more (`aecp.h:187-235`) | no | each is one core's meaning: AECP's `changed` also drives what the datapath shows (`F:.../aecp/aecp_face.c:105-125`), ACMP's `persist` has its own rule (`PORTING.md:278`). One table for all would be a list, not an interface |
| Start order, composition | in the firmware (`F:.../app/ctrl_app.h:141-161`) | no; later option, 2.5 | the order has device meaning (`F:.../plat/ctrl_plat.c:487-507`) |

### 2.2 The common port

```c
// tsn_port.h - the three services every protocol core asks of a device.
struct tsn_port {
	void *ctx;   // given back unchanged in every call of this core's table
	// CLOCK. Milliseconds, never stepped, modulo 2^32.
	uint32_t (*now_ms)(void *ctx);
	// TIMER. One shot for each slot, at a deadline on that clock. Arming replaces
	// the slot's deadline; armed false cancels it. The expiry comes back later,
	// through the core's own timer entry, never from inside this call.
	// slot: the interface for ADP, ACMP and MAAP; always 0 for AECP.
	void (*timer)(void *ctx, unsigned slot, bool armed, uint32_t deadline_ms);
	// SEED. The core decides when it draws. The device decides the source,
	// for each core apart.
	uint32_t (*seed)(void *ctx);
};

struct adp_ports  { struct tsn_port port; /* send, gptp, link_up: as today */ };
struct maap_ports { struct tsn_port port; /* send, range: as today */ };
struct acmp_ports { struct tsn_port port; /* send, gptp, admit, publish: as today */ };
struct aecp_ports { struct tsn_port port; /* send with cookie, fan, and the rest: as today */ };
```

Four rules for the timer, all true in the code today:

- **Due** means `(uint32_t)(now - deadline) < 0x80000000`, as the fabric compares (`F:hdl/milan/mailbox/KL_mbx_evt.sv:304`). So a deadline and the gap between two services stay below 2^31 ms ([`S:PORTING.md:149`](https://github.com/kebag-logic/tsn-c-stack/blob/79ed6bab5d610848302df48c8bdd26bcfe10ea4e/docs/PORTING.md#L149)).
- **The device drops an old expiry when it takes it in**: one whose arm was replaced or cancelled by then (`PORTING.md:148`, `F:.../adp/adp_mbx.c:107-110`). An expiry already taken in is still delivered, even when a command of the same pass armed the slot again; ACMP then checks its own deadlines (`F:.../acmp/acmp_mbx.c:143-166`, `S:src/acmp.c:1267-1294`, test `F:.../test/test_acmp_mbx.cpp:1015-1044`).
- **One timer for each core and slot.** The firmware gives ADP slot `i`, ACMP `N+i`, MAAP `2N+i` and AECP `3N` of 16 (`F:.../app/ctrl_app.h:54-56`, `ctrl_app_aecp.h:9`, `F:.../mbx/mbx_contract.h:29`).
- **ADP and MAAP add their delay to `now_ms()` once, when they arm.** It is the sum their adapters make today. When a core is given its expiry, among its other inputs, stays the device's choice for that core (`F:.../acmp/acmp_mbx.c:200-209`).

Three rules hold for all four cores already, and stay: the caller owns all memory and a device copies a frame before `send` returns true (`PORTING.md:52-54`); every input is serialized and no callback re-enters a core (`PORTING.md:38`); `poll` returns true while output is still owed (`S:src/adp.c:374`, `acmp.c:1377`).

### 2.3 What a device supplies

The same stack runs on three devices. No file of the stack knows which one.

| | Soft core, AX7101 (the product) | Soft core, Zynq test board | Another platform, later |
|---|---|---|---|
| The stack: `S:src/`, `S:include/` | the same bytes | the same bytes | the same bytes |
| The port: clock, timer, seed, and each core's own table | the firmware's adapters over the mailbox (`F:.../adp/adp_mbx.c`, `maap/`, `acmp/`, `aecp/`, `mbx/mbx.c`) | **the same files** | one new port, written for it (`S:` issues 4 to 15) |
| `now_ms`, `timer`, `seed` | the fabric's counter and timer bank (`F:.../mbx/mbx.h:240`, `:244-245`); for ADP's seed the flash driver's microseconds (`F:.../plat/ctrl_plat.c:126-137`) | the same | that platform's clock and timers |
| Bus access below the port | three calls (`F:.../mbx/mbx_hal.h:40-48`), one file for a memory-mapped window (`F:.../plat/mbx_plat_mmio.c:4-12`) | the same file | the same three calls where the device has this FPGA |
| Differs by configuration only | memory kind, window base, clock, interface count (`F:.../mbx/mbx_contract.h:27`), sinks and sources (`S:include/acmp.h:157-160`) | the same keys, other values | build options |
| Board knowledge, outside the port | one table of values, `struct ctrl_plat_env` (`F:.../plat/ctrl_plat.h:105-119`): flash, UART, PHY bus, reset | the same table, other values | that platform's own |

Nothing in the code prevents the two soft cores from sharing the port files: the adapters reach hardware only through the three calls. One point is not checked: the PHY readout knows one PHY's vendor registers (`F:.../plat/ctrl_plat_phy.h:253`), and the test board's image is not merged yet.
**No `#ifdef` for a board in the stack.** There is none today: its only conditions are sizes and debug checks (`acmp.h:157-160`, `S:src/acmp.c:39`, `S:src/maap.c:6`). AECP brings one device macro, `CTRL_IDENTIFY_BUTTON` (`F:.../aecp/aecp.c:214`); step S5a turns it into configuration.

### 2.4 Where AECP fits

AECP's core is still in the firmware (`F:sw/firmware/ctrl/aecp/`). It already uses the clock and the deadline timer. It moves **whole, with its own header**: send with a cookie, `fan` and `fan_end`, the retry round with its time budget (`aecp.h:455-459`), the identify button and the reboot questions (`aecp.h:472-480`). Nothing of it is folded into a common entry.

The move is three steps. S4 puts the common port into AECP's table while it is still in the firmware (`random` becomes `seed`, the timer gets slot 0). S5a turns four build-time ties to the firmware into configuration. S5c is the pure move of the files; only this step is proven byte for byte.
The four callbacks that the integrator wires between AECP, ACMP and ADP stay callbacks (`acmp.h:345`, `aecp.h:198`, `acmp.h:355`, `aecp.h:202`).

### 2.5 A later option, not a step: one life cycle in the stack

One `tsn_stack` with `init`, `input`, `timer`, `poll`, holding the composition, would save a port to another platform from writing it again. It is not proposed now. It may come back when it can show that it loses none of these: ACMP's redelivery order (`PORTING.md:87-88`); the order of start, with ADP silent until the face has acknowledged (`F:.../plat/ctrl_plat.c:487-507`, `F:.../app/ctrl_app_aecp.c:334-353`); a START that is queued and dropped when its request has timed out (`ctrl_app_aecp.c:257-270`); change notices only after the response was accepted (`:286-297`); the retry budget. The right moment to judge is when such a port has written its own composition and the two can be compared.

**What can be deleted on the C side** is little: one of the two timer members in ADP and in MAAP, the names `clock` and `random`, and the two "now plus delay" lines in the firmware's adapters. The gain is for the next device: one clock, one timer service, one page that says so.

## 3. The HDL side

### 3.1 Where the width is

95 modules are in `hdl/` outside `gen/`. Nine have more than 60 ports. Seven of the nine:

| Module | Ports | Why it is wide | Cure |
|---|---:|---|---|
| `milan_csr` | 302 | about 125 ports of protocols that leave the fabric | deletion at the switch-over |
| `milan_datapath` | before F3 227, now 166 | 80 control face before F2 (19 since F3), 41 memory ports of the hardware processor | 3.4 |
| `KL_pp_shadow` | over 200 | the hardware protocol processor | deletion; do not touch |
| `KL_chi_top`, `KL_mbx_cdc`, `KL_mbx` | before F2 over 200, 158 and over 100; now 125, 28 and 36 | each carried the control face again, the middle one twice, once in each clock | 3.3; two of them are generated |
| `KL_chi_core` | 108 | host window | not in this plan |

A count of 231 for the datapath includes five `input` lines of functions (`F:hdl/milan/milan_datapath.sv:2700`, `:2796`, `:3077`, `:3144`, `:3151`). Before F3 the module had 226 ports, and 227 with the MAC's mark for a bad frame (#1035). One cause is worth curing: before F2 the control face was written out, signal by signal, on five module faces and in the SoC builder. It was 80 ports at the datapath, 72 and 82 on the two sides of the crossing, which the two byte streams pass by, and over 100 each at `KL_mbx` and `KL_chi_top`. F2 made it 11 struct ports on the mailbox side, and F3 the same on the datapath side. The media modules are not wide: the largest has 36 ports (`KL_chan_map_capture`).

### 3.2 What the three tools accept

One SystemVerilog interface exists (`F:hdl/common/axi_stream_if.sv:21`), used as a port by five modules. Before F2 no module had a struct as a port.
Four small files were run with Verilator 5.050 and 5.054, sv2v 0.0.12 and 0.0.13 with Yosys 0.66, and Vivado 2026.1 (out-of-context synthesis). CI uses the older Verilator and sv2v (`F:Containerfile.dev:80`, `F:.github/workflows/rtl.yml:9`).

| Construct | Verilator | sv2v + Yosys | Yosys alone | Vivado |
|---|---|---|---|---|
| Packed struct from a package as a port: through two levels; through a register as a plain vector with `$bits`; driven by a plain Verilog parent | yes | yes | no: stops at `import` | yes |
| Interface port below a flat wrapper | yes | yes | no | yes |
| Interface port on the top of a run | **no** | **no**: the module is not written | no | yes, ports renamed `win\.data[0]` |

The struct version behind a flat face is equal to a flat twin written by hand: Yosys proves all 33 comparison cells and refuses a planted one-bit defect. In Vivado both have 46 LUT and 178 flip-flops.

The same comparison works on the real `KL_mbx_cdc` as the top. With `bound` and `started` swapped in the hand-written pack list of the file before F1 (`F:hdl/milan/mailbox/KL_mbx_cdc.sv:235`), 64 of its comparison cells are not proven. But alone it is no proof: it steps both clocks together and does not see a clock or an edge. One register moved to the falling edge (`KL_mbx_cdc.sv:267`) loses every settings commit, because its pulse is over before the next rising edge (`:271-273`, `F:hdl/common/cdc_pulse.sv:32-34`), and the equivalence still proves every cell.
So the proof has a second part: **every state element has the same clock source and the same edge on both sides.** That comparison refuses the falling edge, and so does `split_cdc_check.py` since #1266.

Vivado names a struct pin `ans_o[data][0]`, so a struct must never be a pin of the FPGA.

### 3.3 Struct or interface

- **Use a packed struct** when all fields go one way, in one clock. A Verilog parent can drive it, and every tool sees a plain port.
- **Add no new interface.** It costs a flat wrapper wherever a tool takes the module as its top: each bench, each Yosys top ([`F:syn/yosys/README.md:36`](../../syn/yosys/README.md)), the SoC builder. The existing `axi_stream_if` stays in its five modules.
- **No struct** on an FPGA pin.

| Function | Carrier | Clock, reset | Decision |
|---|---|---|---|
| Audio in and out | flat pins | `clk_audio_i`, `clk_tdm_i` | no type: they are pins |
| Stream frames | flat AXI stream at the datapath; `axi_stream_if` where it is | `axis_clk`, `axis_resetn` | no change |
| Media clock, time stamps | `media_tick_p` with a 16-bit phase (`milan_datapath.sv:533-536`); `ptp_now_w`, 64 bits (`:1522`) | `axis_clk`; `gtx_clk`, which is `axis_clk` (`:2230`) | no type: two signals, one signal |
| gPTP transmit record | 8 ports (`:330-337`) | `axis_clk` | struct `gptp_txrec_t`, later (step F5) |
| Control registers | AXI4-Lite, 17 ports | `axis_clk` | no change; `milan_csr` waits (section 5) |
| Mailbox, control face | before F2 80 ports at the datapath, on five faces in all | `sys` on the mailbox side, `axis_clk` on the datapath side | **structs, generated** (below) |
| Memory | three ports of the hardware processor | `axis_clk` | deleted, not cleaned |

The types are written by the mailbox generator into the package it already writes (`F:hdl/milan/mailbox/KL_mbx_pkg.sv`). The contract stays the only source of the register fields, their widths and their bit positions. One table of the generator, `TYPES`, gives each one its name in a type and its place in the transfer. The two clock sides do **not** share request and answer types, because they speak two protocols.
Each step added the types it uses: F1 the payloads, F2 the types of the mailbox side, and F3 those of the datapath side:

| Kind | Types | Content |
|---|---|---|
| Payloads, the same on both sides | `mbx_pub_t`, `mbx_face_t`, and a question `mbx_<w>_q_t` for each window `w` of `ctr`, `amap`, `edit`, `gsi` | 12 published values (`milan_datapath.sv:392-403`), 16 settings (`:405-421`), the question fields (`:424-461`) |
| Datapath side, each window | `mbx_<w>_dp_req_t`, `mbx_<w>_dp_ans_t` | `req` with the question; data with `waiting` (`wait` in the old ports, a word SystemVerilog keeps for itself; `KL_mbx_cdc.sv:179-212`) |
| Mailbox side, each window | `mbx_<w>_sys_req_t`, `mbx_<w>_sys_ans_t` | request with a **tag**; answer pulse, tag, data (`:120-133`). A late answer fails the tag check (`F:hdl/milan/mailbox/KL_mbx.sv:630`) |
| Events | `mbx_evt_dp_t`, `mbx_evt_sys_t` | the same fields, each with its own qualifier, below |

So each side has 11 ports: publication, settings, four requests, four answers, events. Since F3 `KL_mbx_cdc` has 28 ports instead of 158: 4 clocks and resets, send and acknowledge, 11 and 11.

The fields of an event type are **not** valid together. The generator writes the qualifier beside each field:

- counter change, type and index: on the datapath side valid with a `valid` bit, one descriptor a cycle (`KL_mbx_cdc.sv:213`); on the mailbox side with a pulse (`:431-433`). The crossing sends type `ffff` with index 0 for its own ALL bit (`:401-403`). The mailbox keeps no bit for that descriptor, so it posts ALL, as it does for any other descriptor it does not serve;
- AVB, path and map-write: three independent pulses of one cycle, which may coincide (`:357`, `:434`);
- link: a level, always valid (`:221`). On the mailbox side it reads 0 after a reset until the first transfer, also while the datapath's link is up;
- grandmaster identity and domain: on the datapath side the current values, taken when a transfer starts (`:370-375`); on the mailbox side held one cycle before the pulse (`:435-446`).

Changes of one source inside one transfer post once (`:358-361`). That and every crossing primitive stay as they are.

Three more things the generator must keep. `KL_mbx` has every field once for each interface (`KL_mbx.sv:66`), so its ports are arrays of these types; the builder connects one interface (`F:sw/litex/milan_soc.py:3610-3612`). The mailbox's own READY bit stays outside `mbx_face_t` (`KL_mbx.sv:81`). The restore and NVM bits are the types `mbx_restore_t` and `mbx_nvm_t`, whose order is generated since F1. The builder had two hand lists of them (`milan_soc.py:3649-3650`); since F2 it passes the whole struct.

**Names.** A type is `<owner>_<function>_t` in `<owner>_pkg`, with `_dp_` or `_sys_` where the side matters; a field has the name of its register field in small letters, or another one from `TYPES` where that says too little: `CTR_REQ.TYPE` is `desc_type`. Each type has one comment line that says when it is valid. A type of one side also names its clock and reset. The existing suffixes stay ([`F:CONTRIBUTING.md:29`](../../CONTRIBUTING.md)).

### 3.4 The datapath's port list, before and after

| Group | Lines of `F:hdl/milan/milan_datapath.sv` before F3 | Before F3 | After F3 | After the switch-over |
|---|---|---:|---:|---:|
| Clocks and resets 6; registers, AXI4-Lite 17 | `:217-244` | 23 | 23 | 23 |
| Audio pins and test points 17; MAC stream 11, with the mark for a bad frame (#1035); MAC and PHY 28 | `:247-327` | 56 | 56 | 56 |
| gPTP transmit record and seal | `:330-342` | 11 | 11 | 11 (5 after F5) |
| MAC events, interrupt, identify 4; MMCM 12 | `:345-371` | 16 | 16 | 16 |
| Control frames, two byte streams | `:377-385` | 8 | 8 | 8 |
| Published state | `:392-403` | 12 | 1 `i_ctl_pub` | 1 |
| Settings | `:405-421` | 16 | 1 `i_ctl_face` | 1 |
| Four questions | `:424-463` | 34 | 8, a request and an answer each | 8 |
| Events | `:387-390`, `:467-472` | 10 | 1 `o_ctl_evt` | 1 |
| Memory ports of the hardware processor | `:165-213` | 41 | 41 | 0 |
| **Sum** | | **227** | **166** | **125** |

Inside the datapath no logic changes. The split branch reads the fields where it read the ports; there is no second set of wires with the old names between them, so a name has to be learned once. `CTRL_ENTRIES_P` (`:160`) is gone, because the widths come from the package; the shape guard at `:5994-5997` stays, against the package's widths.

Verilator shows a struct port to C++ as one vector. So the generator also writes `tb/common/mbx_dp_fields.hpp`, the place of each field, and a bench names a field, never a port or a bit. A field belongs to the port of its type, so it cannot be looked for in another.

The types are generated from the contract, so the face still has one description. F3 changes the datapath's boundary; that is decided for these 80 ports only.

## 4. The memory of the control processor

One key in the configuration, next to `control.placement`: `control.memory` = `block-ram`, `ddr` or `soc-ddr`.

```mermaid
flowchart LR
  CPU["control processor"] -- "peripheral bus" --> ROM["rom and sram, block RAM:<br/>ALL code and data by default"]
  CPU -- "memory bus, AXI4" --> SEL{"control.memory"}
  SEL -- "block-ram" --> NONE["bus and region absent"]
  SEL -- "ddr" --> DDR["adapter: DDR2, 3 or 4 controller"]
  SEL -- "soc-ddr" --> SOC["adapter: base, upper bound,<br/>a SoC's memory port"]
  DDR & SOC --> LIST["only sections on a proven list"]
```

- **The default is everything in block RAM.** That is what the split image does today: it has no memory outside the chip (`F:sw/litex/milan_soc.py:4157-4167`), and every section goes to `rom` or `sram` (`F:sw/firmware/ctrl/plat/ctrl_split.ld:321-345`). With `block-ram` the bus is absent, so every shipped image stays the same bit for bit.
- **One bus, three adapters.** The processor's own AXI4 memory bus; nothing else on it. No adapter for `block-ram`; the DDR controller's port for `ddr`; for `soc-ddr` a module that adds a base, refuses every address outside its range, and waits for "memory ready".
- **Outside the chip goes only what is proven to be off every timed path.** A section moves by name, on a list, and the builder proves three things on the linked image: no function that a service pass can reach, by call or by pointer, is outside; no constant, pool or stack that a pass reads is outside; and with a memory that never answers, every time budget still holds.
- **The hot list is not that proof.** It orders functions for the cache; its gate checks order and presence (`F:sw/firmware/ctrl/test/ctrl_hot.py:82-95`). `adp_timer_expired` is not on it, though a listed function calls it (`F:.../adp/adp_mbx.c:112`).
- **No candidate for the list is named today.** So M1, the key with `block-ram` alone, is the first step and is complete by itself. The next step starts when a shape needs it.

## 5. What not to touch, and the limit of each step

| Leave alone | Why |
|---|---|
| Every core's input, refusal, completion, saved state and media calls; the composition in the firmware | 2.1: each has its own meaning, and tests that hold it |
| Ports of the media modules (AAF, CRF, capture, render, TDM, I2S, servo); FPGA pins, MAC stream, MMCM and register bus at the datapath's top | at most 36 ports, own benches: a type around one vector adds a name and removes nothing. At the top the other side is the SoC builder or a primitive, and Vivado would rename a struct pin |
| The crossing logic of `KL_mbx_cdc`: its primitives, the reset of each side, `wait` read before `req` (`F:hdl/milan/mailbox/KL_mbx_cdc_window.sv:106-109`) | reviewed and counted by the crossing check. Only the hand packing is replaced |
| `KL_pp_shadow`, `KL_nvm_backend`, `KL_map_records`, `KL_maap`, the three memory ports | deleted at the switch-over. Cleaning them is paid twice |
| `milan_csr` | two tools read its blocks by name; the switch-over comes first |
| The register layout of `mailbox.yaml` and `chi.yaml` | no address and no bit moves. The package is generated again, with types added and no constant changed |
| lwSRP's own port layer; `rom`, `sram` and the hot list | another repository, small, works; the reason the time budgets hold |

| Step | One limit | Proof that behaviour is the same |
|---|---|---|
| F1 | no cell differs, counted as below, with `KL_mbx_cdc` as the top | The ports do not change, so Yosys compares every output bit of parent and head; then the same clock source and edge for every state element. Two planted defects must fail: the swap and the falling edge of 3.2. Then the crossing check, and the split bench of the datapath, whose settings checks catch a lost commit (`F:tb/verilator/milan_dp/sim_split.cpp:555-567`) |
| F2, F3 | the same | a flat wrapper with the parent's port names around each module whose ports change, and the modules once more as the builder joins them. Two parts and the two planted defects as in F1, but these steps compare the logic itself, as told below; F2's run for all interfaces of a module adds a third planted defect, two interfaces exchanged. The split bench again, in each step. `compare_cells.py` alone proves nothing here: its one top is `milan_datapath` with the control ports unused (`F:scripts/compare_cells.py:77`, `milan_datapath.sv:158`). A netlist comparison covers the datapath's body |
| S0 to S4, S5a | the AX7101's 8x8 image still fits its memory granules, measured there first (`F:tb/verilator/ctrl_split_boot/plat_ledger.py:67-72`). About 120 B of `rom` are free. A step that does not fit there is not taken | the stack's tests, mutants and coverage; the firmware's host tests and planted defects; the wire-timing bench of #879; the traces of S0 unchanged from S1 on |
| S5c, M1 | 0 bytes: every image identical | a byte comparison of every image before and after |

**How the cells of F1 to F3 are counted.** (1) Before mapping, all cells are equal by type and width. (2) After mapping, the flip-flops are equal by type. (3) The logic between them is judged by the equivalence run and by the clock and edge of each state element, not by a count.
The first limit was "0 cells, by cell type" after mapping. It was changed after F1's first number was seen, because that count is not a fixed number for one and the same logic. The parent of F1 alone gives 10,232 to 10,237 cells in nine runs. These differ only in 0 to 34 unused gates, which were added to the file and which the tool removes again. In the plain run the parent gives 10,233 and F1 10,237.

**What F2 and F3 compare.** The equivalence run of F1 is too slow for `KL_mbx`: its rings are memories, and the solver has to follow them. F2 and F3 use a stricter comparison instead. It cuts parent and head at every register and memory, pairs these by name, and compares what stands in front of each register bit, memory port and output: the same cells, with the same parameters, joined in the same way, down to the same registers and inputs. Clock, edge, enable, reset and start value belong to it. It refuses more than an equivalence run does, because two different circuits for one function also count as a difference. The type changes no logic, so nothing differs.

One limit, one verdict: a step over its limit is reworked, not explained. S0 is the one to watch: main's changes add code to all three cores and one 64-bit field to each MAAP instance (`S:include/maap.h:51`). Its size is not measured yet, and the ledger's size keys are measured with the granules (`plat_ledger.py:149-160`).

## 6. The steps

Each is one small pull request. `S` is tsn-c-stack, `F` is milan-fpga. The first three are useful alone and touch different files, so they can start together.

| # | Repo | What | Files | Risk | Needs |
|---|---|---|---|---|---|
| **1 = S0** | F | the pin of the stack, `5a07d9b7` to `79ed6ba`, alone. Main is ahead with two changes on paths the firmware runs: MAAP probes its held range again (`S:src/maap.c:236-241`), and ACMP calls persist before the response (`S:src/acmp.c:378-379`). ADP only gains an entry (`S:include/adp.h:196`) that a pin alone never calls: the firmware still calls `adp_set_enable` (`F:.../adp/adp_mbx.c:157`), so the start-up draw must be the same in the trace. Traces recorded before and after: link loss and return, the first draw, the calls of a BIND and an UNBIND | the submodule pin | medium: behaviour changes, on purpose | #879 merged |
| **2 = F1** | F | the generator writes the types; `KL_mbx_cdc` uses them inside, ports unchanged; one Yosys row with `KL_mbx_cdc` as top | `F:sw/mailbox/` generator, `KL_mbx_pkg.sv`, `KL_mbx_cdc.sv`, `syn/yosys/run.sh` | low | nothing |
| **3 = M1** | F | the key `control.memory`, `block-ram` only, with its refusals | `F:sw/builder/`, `sw/litex/ctrl_memory.py` | low | nothing |
| 4 = S1 | S, then pin in F | `tsn_port.h`; MAAP on it: deadline timer, `clock` becomes `seed` | `S:include/tsn_port.h`, `maap.h`, `src/maap.c`, tests, `PORTING.md`; `F:.../maap/maap_mbx.c` | low | S0 |
| 5 = S2 | S, then pin in F | ADP on it: deadline timer | `S:include/adp.h`, `src/adp.c`, tests; `F:.../adp/adp_mbx.c` | low | S1 |
| 6 = S3 | S, then pin in F | ACMP on it: three members move, nothing else | `S:include/acmp.h`, `src/acmp.c`; `F:.../acmp/acmp_mbx.c` | low | S2 |
| 7 = S4 | F | AECP's table takes the common port, in the firmware | `F:.../aecp/aecp.h`, `aecp.c`, `aecp_mbx.c`, `plat/ctrl_plat.c` | low | S1 |
| 8 = F2 | F | mailbox side on struct ports: `KL_mbx`, `KL_chi_top` (generators), sys side of `KL_mbx_cdc`, SoC builder | `F:sw/mailbox/`, `sw/chi/`, `KL_mbx_cdc.sv`, `sw/litex/milan_soc.py` | medium | F1 |
| 9 = F3 | F | datapath side: `milan_datapath` 227 to 166 ports, `KL_mbx_cdc` to 28 | `milan_datapath.sv` header, `KL_mbx_cdc.sv`, `sw/litex/milan_soc.py`, `sw/mailbox/census_*.py`, the split bench and its mutants, [`DATAPATH_FACE.md`](DATAPATH_FACE.md) | medium | F2 |
| 10 = S5a | F | AECP's four build-time ties and its one device macro become configuration | AECP's core files | low | S4 |
| 11 = S5c | S, then F | the pure move of AECP's core. In `F` one pull request: pin, deletion, boundary gate | AECP's core and its tests; `F:.../test/ctrl_boundary.py` | medium | S5a; the licence confirmed in writing; not before release 4.1.0 |
| later | F | more memory kinds (section 4); `gptp_txrec_t`, 8 ports to 2 (F5) | | high for `ddr` | a shape that needs it; F3 |

**The file lists are examples.** A step changes every user of what it changes, in the same pull request or pin change. Known today: the stack's example and fuzz harness (`S:examples/rv32/smoke.c:120`, `:266`, `:389`, `S:fuzz/fuzz_maap.c:259`); the hot list, which names the two cancel functions that S1 and S2 remove (`F:.../plat/ctrl_split.ld:155`, `:159`, `ctrl_split_hot.txt:175`, `:179`); for S4 the users of `random` and of the table's `ctx` (`F:.../app/ctrl_app_aecp.c:46`, `:314`, `F:.../aecp/aecp_face.c:327`, `:356`, `aecp_commands.c:94`, `aecp_maps.c:532`); for F3 the builder's list of datapath ports (`F:sw/litex/milan_soc.py:3216-3247`, `:3651`).

**Who owns a declaration, at every moment.** `tsn_port.h` belongs to the stack from S1 on. Each core's table belongs to that core's header. A stack change lands in `S` first; the firmware keeps its old pin until its own pull request changes the pin and the adapter together, so `F` builds at every commit.
AECP's declarations belong to the firmware until S5c and to the stack after it; S5c changes pin, deletion and gate in one pull request, so the boundary gate holds before and after. No step makes the stack call the firmware, so no step needs a bridge.

## 7. Decisions

Decided:

- The fabric gPTP plane owns gPTP today. gPTP moves to flexPTP on the control CPU when measurements show fewer FPGA resources and no loss of quality against the fabric plane; hardware timestamps and the PTP clock stay in the fabric ([#884](https://github.com/kebag-logic/milan-fpga/issues/884#issuecomment-8195246915)). The software gPTP switch of the host window (`SW_GPTP_P` of `KL_chi_top`) is for that move.
- With `block-ram` the memory bus is absent.
- The datapath's 80 control ports may become 19: eleven generated structs and the 8 ports of the two byte streams (F3).
- AECP's core goes under MIT when it moves (S5c); the device-side files keep their licence.

Still open:

| # | Decision | Recommendation | Cost of the other answer |
|---|---|---|---|
| 1 | May the stack change its three port tables once, in the small form of 2.2: three common members, and the deadline timer in ADP and MAAP (S1 to S3)? | Yes, one core for each pull request, before a port to another platform is written. | Such a port writes two timer forms. Nothing else is lost: this is a small question. |
| 2 | When is a binding "saved"? The stack's text says: written before `persist` returns, or the response is held ([`S:PORTING.md:278`](https://github.com/kebag-logic/tsn-c-stack/blob/79ed6bab5d610848302df48c8bdd26bcfe10ea4e/docs/PORTING.md#L278)). The firmware marks it and writes later (`F:.../app/ctrl_app_aecp.c:29-34`, `:286-290`, `F:.../plat/ctrl_plat.c:116-120`). | Decide it in a ticket of the store, not in an interface. Until then the firmware's README says which of the two it does. | Holding the response costs answer time, not measured. Leaving it open keeps two texts that disagree. |

### What was not measured

- The firmware bytes of S0 to S4. No power-loss test was made for decision 2. The port counts of the two generated modules after F2 are the generator's.
- The count of about 125 leaving ports of `milan_csr` is by name prefix.
