<!-- SPDX-License-Identifier: CERN-OHL-W-2.0 -->
# pp_shadow — milan_datapath with the protocol processor AS the control plane

`make` builds and runs every default leg described below.
Exit zero means success; each executable reports its current results.
Verilator warnings stop the build.
The suite carries no `-Wno-*` flags, including `-Wno-fatal`.

## Contents

- **[Run it](#run-it)** -- Default builds, generated fixtures, and independent expectations.
- **[Pending from live writes](#pending-from-live-writes)** -- Real programs expose the unsaved interval.
- **[The reset on an AECP REBOOT (#787)](#the-reset-on-an-aecp-reboot-787)** -- Section `[RB]`: a REBOOT on the wire, its frames graded at a MAC model's wire-side output, then the PHY hold and the IPROG words at the datapath ports.
- **[Control frames lost to a full FIFO (#854)](#control-frames-lost-to-a-full-fifo-854)** -- Section `[DR]`: bursts past the tap's FIFO, the frames lost equal to `PP_DIAG[15:8]`, refused frames and runts not counted, frames with a wrong FCS neither handed out nor counted, a frame longer than the FIFO counted, saturation at 255, and ten planted arms in two builds.
- **[The premise inverted (2026-08-13)](#the-premise-inverted-2026-08-13)** -- This suite used to prove the processor transmitted NOTHING; with the legacy plane deleted its TX is the wire, so every discipline check was turned around
- **[What it proves](#what-it-proves)** -- The class-D fabric face, the byte-exact ADPDU rebuilt from the 0x600 CSR group, the ACMP answer, and clean interleaving with MAAP through the shared control arbiter
- **[The AECP answer, and the memory behind it](#the-aecp-answer-and-the-memory-behind-it)** -- What the µCPU actually answers, why every check decodes the response frame instead of a counter, and how the harness backs the nine descriptor-memory ports with a real AEMI image
- **[The blanket PINMISSING waivers came out (2026-08-13)](#the-blanket-pinmissing-waivers-came-out-2026-08-13)** -- Why a tree-wide missing-pin waiver is an undriven input in disguise, what the six findings it was hiding turned out to be, and the two files now waived by name
- **[What is no longer here](#what-is-no-longer-here)** -- The drain-mode and absolute-silence sections, and the parity-against-the-shipping-planes argument, all of which lost their subject when those planes were deleted
- **[Two traps this suite exists to not fall into](#two-traps-this-suite-exists-to-not-fall-into)** -- The tvalid-only monitor tap (gh #65) and the false green a silently-skipped build produces
- **[Time compression — and why this suite carries the control-plane coverage](#time-compression--and-why-this-suite-carries-the-control-plane-coverage)** -- Why the timer prescalers are compressed for simulation, and why this is now the only suite exercising 1722.1/SRP behaviour end to end
- **[Note on group B's frame (corrected 2026-08-12)](#note-on-group-bs-frame-corrected-2026-08-12)** -- A correction to the frame this group injects, kept as a record of what the earlier version measured and why it was wrong
- **[Processor recovery regressions (#606 and #608)](#processor-recovery-regressions-606-and-608)** -- Acquisition and CRF withdrawal checks.

## Run it

```sh
make -C tb/verilator/pp_shadow
make -C tb/verilator/pp_shadow run-vid73
make -C tb/verilator/pp_shadow clean
```

The default target runs these builds of `sim_main.cpp`:

| Target | Executable | Input and independent expectation |
|---|---|---|
| `run-base` | `obj_dir/Vpp_shadow_sim` | Tracked `arty_current` headers; VID 2 and one Stream Output |
| `run-vid73` | `obj_vid73/Vpp_vid73` | `fixtures/vid73.yaml`; expected startup VID 73 |
| `run-crf` | `obj_crf/Vpp_crf` | `fixtures/crf_on.yaml`; expected Stream Output count 2 |
| `run-pending` | `obj_pending/Vpp_pending` | `fixtures/pending.yaml`; both map directions accept edits |

Each fixture generates headers through `tb/common/gen_declaration_fixture.py`.
Headers live under the corresponding `obj_*/fixture/gen` directory.
The VID fixture changes emitter input after shipping validation.
Shipping configurations still require VID 2.
The CRF fixture enables an additional declared Stream Output.
Recipe constants supply expectations independently of generated header values.

Each target also generates the required listener and microcode ROMs.
`clean` removes all build directories and those ROMs.

## Pending from live writes

Issue #502 ports K10/K12 into the shipping datapath.
The original evidence is `500-design-evidence` at `a21b165a`.
Its durability predicate runs from the first live storage change.
Real SET_NAME and ADD/REMOVE_AUDIO_MAPPINGS programs supply the events.
The observer reads name RAM, map storage and published status.
It never drives internal state or derives expectations from triggers.
Observation starts before the first command byte enters the DUT.
Boot and control-face preloads establish the baseline beforehand.

```sh
make -C tb/verilator/pp_shadow
make -C tb/verilator/pp_shadow pending-mutant
```

The default run includes a dynamic-output fixture.
`run-pending` runs that fixture alone.
Both input and output maps use their real parent owners.
GET_NAME and GET_AUDIO_MAP independently confirm the accepted values.
All eight name lanes change in K10.
Each boot clears the #658 power-on maps through the CSR window.
So K12 ADD starts with an empty map and durable status.
REMOVE and duplicate controls each preload a mapping through CSRs.
Each then starts separately with durable status.
The duplicate must succeed, preserve the map and leave pending clear.
REMOVE must empty the map and raise pending immediately.
Duplicate records offer phase 5 without writing or marking changes.
The parent accepts each held record once.

The control-face writer establishes the initial durable status.
Each boot then starts the restore walk before the enable, as `nvm_boot()` does.
Since processor pin `d352bbaa` AECP is held until the D3 walk's terminal.
Nothing answers behind the backend's window here, so each walk ends DEFAULTS
on its per-wait deadlines, and the boot grades that terminal.
Each test then observes live writes through command completion.
Pending must rise on the first accepting edge.
The later group mark must occur and identify its group.
An accepted snapshot acknowledgement must preserve the pending source.
From processor pin `ead80360` the D3 writer also saves names (lane P1).
The parent keeps a name's pending sticky until reset (lane 3 not adopted).
Since #637 the parent's map writer holds a map change pending until its record
write, after a 500 ms first-dirty window. These checks run inside that window.
These tests make no flash persistence or restoration claim.
`tb/verilator/milan_dp`'s `[MAPREC]` section grades the map records' write and
restore across a planted power cycle.

Controls exercise unchanged names and zero-record map commands.
The default static output refuses edits before record validation.
Dynamic input/output controls refuse an out-of-range stream at record validation.
Both refusal paths require pending to stay clear.
Two-record controls refuse after the first record claims a key.
The second record conflicts with that claim in each direction.
Each starts durable and requires status 7 without storage changes.
Both pending status bits must remain clear through the abort.
Refusal status and map-count diagnostics include their case names.
Reset separates the groups and restores the clean baseline.
A permanently asserted pending bit fails that baseline.

The mutation target first requires a clean control pass.
It copies only the parent shadow into temporary storage.
Restoring the late-mark trigger must fail both K10 and K12.
A build failure cannot count as a killed mutant.
No processor source is edited.

## The reset on an AECP REBOOT (#787)

Section `[RB]` runs last on every full leg, because an accepted REBOOT ends the processor's service until reset.
It grades the frames where they leave a model of the SoC's MAC, not at the datapath's port: on silicon a REBOOT's
ENTITY_DEPARTING reached the port and never the wire, because the PHY hold rose while the MAC still held it.
The model is `MilanMAC`'s shape. A frame may leave 8 clocks after its last beat entered, store and forward; frames
leave in order with their preamble, padding, FCS and gap, at 4 clocks per octet in `[RB]`. The model flips
`i_ethtxend_tgl` on each frame's last octet, as `MilanMAC`'s toggle does at `phy.sink`, and keeps it across resets.
Three clocks after `o_reboot_phy_hold` rises the PHY is in reset: a frame on the wire is cut, and every frame still
queued is lost; a frame offered after that is counted apart, as one offered to a MAC whose PHY was already held.

Four REBOOTs of ENTITY 0, each after a reset and the boot walk; this harness has no flash writer (`nvm_backed` 0):

- **Advertising**, with a second controller registered and KL_maap probing. A REBOOT of ENTITY 1 first is answered
  NO_SUCH_DESCRIPTOR and must raise no request, hold no PHY and send no word. The REBOOT of ENTITY 0 is answered
  SUCCESS at cdl 16. At the port, `reboot_req_o` rises after the response's last byte, and ENTITY_DEPARTING leaves
  the port before the PHY hold: the request can rise while it is still stored in the control frame FIFO (#1115).
  The reset controller starts on that request, not before, and the PHY hold follows it. On the wire, the response, the notification to the other controller and
  ENTITY_DEPARTING leave whole and in that order before the PHY hold. The hold cuts no frame and leaves none in the
  MAC, and rises more than one millisecond and at most two ticks and eight clocks after the last frame, inside the
  48 ms egress bound of `milan_datapath`'s default MAC statement and its control frame FIFO. KL_maap's probes are counted like any other frame.
  After more than 3,500 harness milliseconds, and at most one tick more, `o_icap_csib` is low for exactly eight clocks; `o_icap_i` carries the eight IPROG words,
  bit-reversed per byte; they repeat after another hold, and the hold stays up to the end.
- **Not advertising** (Milan v1.2 Table 5.51): no ENTITY_DEPARTING at the port or on the wire; the response and the
  notification leave whole and in order before the hold, and the hold waits for the last frame the port started.
- **A dead transmit clock**: the response reaches the port, which can be after the request (#1115); nothing reaches
  the wire, and the hold still rises more than 48 ms and at most one tick
  and four clocks after the request, at the egress bound.
- **An open capture** (#1210): the firmware may be writing the flash, which the reload reads. The writer's face loads a
  one-byte image and arms a capture before the REBOOT. No IPROG word comes 20 ms after the hold's 3,500 ms; the
  capture's RELEASE lets the words go on the next tick, and the PHY hold stays up throughout.

Every REBOOT, the refused one too, is answered exactly once at the port, and an accepted one's answer ends before the
PHY hold rises (#1163).
No cycle of the run before the REBOOT holds the PHY or drops CSIB.
The waits are the shipping ones; the harness millisecond is the datapath tick's, `PP_MS_CYCLES` clocks.
The drain's other exits and the egress account's corners are [`reboot_ctrl`](../reboot_ctrl/README.md)'s.

```sh
make -C tb/verilator/pp_shadow build-base exec-base SIM_ARGS=--reboot-only
make -C tb/verilator/pp_shadow reboot-mutant
```

`reboot-mutant` builds the base leg and runs `[RB]` alone. The clean control must pass. Each arm then plants one
defect in a private copy of `milan_datapath.sv` or `KL_reboot_ctrl.sv` and must fail its named check:

| Arm | Plant | Named check |
|---|---|---|
| `request-ignored` | KL_reboot_ctrl never sees the request | RB advertising: the PHY hold rises |
| `early-request` | the request at the processor's acceptance, before the response has left | RB advertising: the reset controller starts on the processor's request, not before |
| `hold-on-the-request-alone` | the PHY hold on the request, the shape silicon ran | RB advertising: ENTITY_DEPARTING leaves after the notification, before the PHY hold |
| `egress-ignores-the-mac-fifo` | the wait ends once the port is idle | the same |
| `path-ahead-of-the-port-unwired` | the wait ignores the control frame FIFO ahead of the port (#1115) | the same |
| `egress-without-a-bound` | a MAC that never finishes keeps the hold off | RB dead transmit clock: the PHY hold still rises |
| `txend-unwired` | the frame-end toggle is not connected | RB advertising: ...and at most two ticks and eight clocks after it |
| `capture-unwired` | the hold does not see the backend's open capture | RB open capture: no IPROG word 20 ms after the hold's 3,500 ms |

## Control frames lost to a full FIFO (#854)

Section `[DR]` grades `PP_DIAG[15:8]`, the count of control frames the tap loses to a full FIFO, or because they
are longer than the FIFO. The tap cannot backpressure the MAC, and its FIFO (`FRAME_FIFO`, `DROP_WHEN_FULL`,
`DROP_OVERSIZE_FRAME`) holds `tready` high and drops a whole frame it has no room for, or one longer than its whole
depth, so the count is read from the FIFO's own overflow indication, not the handshake. The harness counts every
frame the serializer hands to the processor at the serializer's own byte stream (`drops_probes.vlt`) and grades the
count against the frames offered less the frames handed out:

- **A burst**: 100 back-to-back 64-byte ADP frames, then eight of 16 bytes kept at their second beat, at eight bytes
  a cycle into a 4,096-byte FIFO that drains eight bytes every nine cycles (one byte a cycle into the processor, one
  cycle to pop each word). The serializer into the processor has no ready, so it is never stalled; the burst outruns
  it. Frames are lost, the count equals them, every frame handed out is whole and in order, and the FIFO holds 4,096
  bytes of the burst before it loses one.
- **Refused frames**: the FIFO is filled with 100 frames of 64 bytes, then 100 IPv4 frames each behind a 16-byte
  ADP frame. Refused frames meet the full FIFO (its overflow strobes outnumber the kept frames lost) and are not
  counted: the kept frames lost equal the count.
- **Runts**: the same shape with an 8-byte, one-beat runt behind each 16-byte frame. In the suite's builds
  `rx_mac_filter` ahead of the tap drops every runt, so the FIFO overflows once per kept frame lost. In the base leg
  built with the filter pruned (`RXFILT=0`, which sets `RXFILT_P = 0`, the builder's `--no-rx-mac-filter`), runts
  reach the tap and meet the full FIFO (its overflow strobes outnumber the kept frames lost). In both builds runts
  are not counted: the kept frames lost equal the count.
- **Frames with a wrong FCS** (#1035): the MAC marks such a frame at its last beat. One alone is not handed out, and the
  good one behind it is. Bad frames that meet the full FIFO are not counted: the good frames lost equal the count.
- **A frame longer than the FIFO**: into the empty FIFO, a 4,096-byte ADP frame (512 words, the FIFO's depth) is
  kept and handed out whole, and not counted. A 4,097-byte one is dropped by the FIFO although it is empty: one
  overflow strobe, the count moves by one, and the 64-byte frame behind it is handed out.
- **Saturation**: 400 more frames take the frames lost past 255, and the count reads 255 and holds there.

```sh
make -C tb/verilator/pp_shadow build-base exec-base SIM_ARGS=--drops-only
make -C tb/verilator/pp_shadow build-base exec-base RXFILT=0 BUILD_DIR=obj_rxfilt0 SIM_ARGS=--drops-only
make -C tb/verilator/pp_shadow drops-mutant
```

The `RXFILT=0` build is not a default leg. `drops-mutant` builds it, beside the base leg, and runs `[DR]` alone in
each. Both clean controls must pass. Each arm then plants one defect in a private copy of `KL_pp_shadow.sv` or
`milan_datapath.sv`, is built in its leg, and must fail its named check:

| Arm | Leg | Plant | Named check |
|---|---|---|---|
| `count-removed` | base | the drop count never moves | DR a burst past the FIFO loses frames and counts them |
| `count-from-tready` | base | the count read from the FIFO's tready, the construction #854 reported | the same |
| `counts-refused` | base | every FIFO overflow counted, a refused frame's too | DR ...and are not counted: the kept frames lost equal the count |
| `misses-second-beat` | base | a frame kept at its second beat not counted | DR the burst's lost frames equal the drop count |
| `wraps` | base | the count wraps instead of saturating at 255 | DR the count saturates at 255 |
| `diag-tied-off` | base | the count never reaches `PP_DIAG[15:8]` | DR a burst past the FIFO loses frames and counts them |
| `misses-oversize` | base | a frame over 512 words ends uncounted, so a frame lost for being longer than the FIFO is not counted | DR the frame longer than the FIFO is counted |
| `counts-bad-fcs` | base | a frame with a wrong FCS the full FIFO turns away counted (#1035) | DR ...and frames with a wrong FCS are not counted: the good frames lost equal the count |
| `takes-bad-fcs` | base | a frame with a wrong FCS handed to the processor (#1035) | DR a control frame with a wrong FCS is not handed out, the good one behind it is |
| `counts-runts` | `RXFILT=0` | a runt the full FIFO turns away counted | DR ...and runts are not counted: the kept frames lost equal the count |

## The premise inverted (2026-08-13)

This suite used to be the *shadow* half of a parity contract: the processor was
elaborated beside a live legacy 1722.1/SRP plane with `tx_drain_i = 1`, and its
safety property was that the MAC TX port stayed **silent** no matter how hard
the processor wanted to transmit. `milan_dp` proved the OFF side.

**There is no OFF side any more.** The legacy ADP advertiser, ACMP
talker/listener, AECP/AEM engine and lwSRP applicant are deleted from this
repository. `milan_datapath` instantiates `KL_pp_shadow` unconditionally, ties
`tx_drain_i` to 0, and merges the processor's packed TX with MAAP's through
`ctl_tx_mux`. So the property is the exact opposite of what it was: **the
processor's frames MUST reach the MAC**, and a silent wire is now the failure.

The name is kept because the wrapper's name is kept; the suite is a
**substitution harness**.

## What it proves

| # | Check group | What it establishes |
|---|---|---|
| A | presence + CSR window | `PP_STAT[31:24]` is a constant `0x5B` tag, so a structural zero can never be read as "present and idle"; `TXARB_DIAG` decodes with its `0xA7` tag and its lanes 7:4 read the documented structural zero |
| P | **the saved-state verdict does not lie** | with `restore_go` driven pre-enable, `PP_STAT` must NOT read as a successful restore on a build whose NVM device face is a blank-flash responder. Graded through the decoder software already has (`done && !fail && !alarm`), so the fix had to land in an encoding existing readers understand, plus `[6] nvm_backed = 0` and `[7] nvm_blank = 1` for the three-way distinction. Before `0x0045` this read `0x5B00_0004`, byte-identical to a genuine restore of every sink |
| B | RX classify → FIFO → serializer → validator | an ADP `ENTITY_DISCOVER` is accepted end to end; the counter only moves when the **processor** took a whole frame |
| C | the classifier rejects non-control traffic | 8 IPv4 frames leave `rx_frames` flat. This is the check that protects the board — see the rate note below |
| D | **substitution** | the processor is run until *it* transmits (`tx_frames > 0`) and frames must **egress** at the MAC boundary over the same window. Catches a build that left `tx_drain_i` asserted or never connected the `ctl_tx_mux` leg — with the legacy plane gone, a drained processor answers nothing at all |
| E | side port over the CSR bridge | the snapshot window answers with the processor's own magic `0x4B4C5050` "KLPP" — generated inside `protocol_processor_top`, so it is proof the fabric is alive and clocked, not that the bridge returns a plausible constant |
| F | **the ADPDU, decoded byte-exact** | the `ENTITY_AVAILABLE` that egresses is rebuilt from the `0x600` CSR identity group (entity_id, entity_model_id, capabilities, the RO `0x618`/`0x61C` shape words, the gPTP pair) and compared **octet for octet**; `available_index` is graded separately for strict growth |
| G | the **class-D fabric face** is reachable *and live* | `adp_next_avail_index_o` reads 0 before the first advertisement and has advanced after it |
| H | the **MAAP adapter refuses safely** | with no claimed block, every request is still accepted **and answered** (`ok = 0`), the DA gate stays shut, the plane keeps serving — and the refusal is visible on the wire as `TALKER_DEST_MAC_FAILED(3)` |
| I | the **MAAP adapter grants** | with `KL_maap` in ANNOUNCE the request returns `ok = 1` with `base + source_index` (checked against `MAAP_STAT0`), `acmp_declaring_o` goes HIGH, and the first `PROBE_TX` after the acquisition bound is answered **SUCCESS** naming `{station MAC, uid}` and the granted `stream_dest_mac` |
| L | **the device ANSWERS AECP** | `READ_DESCRIPTOR` returns `SUCCESS` with `configuration_index`/`reserved`/the descriptor **byte-exact against the image**; a locate miss returns `NO_SUCH_DESCRIPTOR`, graded once for an index beyond a present type's count (L3, `AUDIO_UNIT[7]`) and once for a type the image does not carry (L3t, `STREAM_PORT_OUTPUT`), and a bad configuration index `BAD_ARGUMENTS`, all with the IEEE Section 7.4.5 4-byte `{type, index}` stub; `GET_COUNTERS` and `GET_AUDIO_MAP` are answered from this repository's own faces (the Table 7-157 mux; the render map RAM under the 0x001C index law, cross-read through `CHMAP_LOOP`); an unimplemented opcode returns a conformant `NOT_IMPLEMENTED` **echo**; `IDENTIFY_NOTIFICATION` sent as a command returns `BAD_ARGUMENTS`; and the two cases the standard allows to be ignored are ignored *without wedging* |
| M | **no descriptor memory** | with the memory model withdrawn, the failed header probe exposes zero configurations and `READ_DESCRIPTOR` degrades to a well-formed `BAD_ARGUMENTS` rather than hanging the µCPU; the store serves again once memory returns |
| K | **the shared control lane** | both legs of `ctl_tx_mux` transmitted, every frame is well formed, and no TX-trunk arbiter aborted or stalled. AECP responses are in that census, so a response that was well formed in isolation but corrupted by the shared lane fails here |
| J | global anti-wedge invariant | `accepted == answered` over every cycle simulated, and **no `RELEASE_DA` is reachable in this shape**: `milan_datapath` ties `cfg_src_en_i` to all-ones, so no talker source can leave the configuration. Graded rather than assumed, because the owed-release law (a release booked per source and retried until the face ACCEPTS it, ahead of any `ALLOC_DA`) is proven in `protocol-processor/tb/acmp_talker` section L. Wire `cfg_src_en_i` to anything live and this check goes red, which is the reminder to bring that path under test here too |
| T | **a registered Listener, as a controller reads it** | an MSRP Listener declaration for source 0's stream is injected on the MAC RX port and registered by the processor's own SRP engine, which must publish the IEEE 802.1Q Section 35.2.2.7.4 code on snapshot word 13 (1 Asking Failed, 3 Ready Failed, 2 Ready, 0 once the Listener leaves). For each, ACMP `GET_TX_STATE` must carry `REGISTERING_FAILED` (0x0040) for Asking Failed only (Milan v1.2 Section 5.5.4.3, answered inside the processor: protocol-processor #46), and AECP `GET_STREAM_INFO` on `STREAM_OUTPUT` 0, whose flags this repository gathers, must carry `REGISTERING_FAILED` for Asking Failed only and `flags_ex` `REGISTERING` while any Listener is registered. `LWSRP_STATUS[3:0]` (`0x694`) is GRADED per arm: `[1:0]` carries the registered four-pack, `[2]` listener registered is 1 for any registered Listener, Asking Failed included, and `[3]` listener ready is 1 for Ready and Ready Failed only (#471, #472). The image carries a `STREAM_OUTPUT[0]` for this group, because the image is the existence authority `GET_STREAM_INFO` answers from. It runs after J and before M2, so K's census never sees the stream a Ready Listener starts and M2's reset wipes what it leaves |
| U | **a registered Talker attribute, as a bound sink reads it** | `STREAM_INPUT` 0 is bound over ACMP the way a controller does it (`BIND_RX`, then the talker that answers the listener's probe), because a sink reports a Talker registration only once it is armed and settled on the exact {stream_id, DA, VID}; since processor `92100657` (processor #212) a value the port registered before the settle is applied at the settle. A Talker Advertise and then a Talker Failed are declared for that stream on the MAC RX port, and `ACMPL_STATE` (`0x6A4`) is graded per arm against the processor's `tk_reg_state` codes (0 none, 1 Advertise, 2 Failed): `[6]` TalkerAdvertise registered is 1 for Advertise only, `[7]` TalkerFailed registered is 1 for Failed only, and `ACMPL_TUID[23:16]` carries the MSRP failure code for Failed only (#472). The armed, unregistered baseline is graded first, so no arm passes on a stuck bit. It runs after R and before M2, whose reset wipes both the bind and the registration |
| GSI | **an input's stream fields only while settled** (#790) | Milan v1.2 5.4.2.10.1, Table 5.9: a Stream Input's stream_id, stream_dest_mac and stream_vlan_id, and STREAM_ID_VALID, STREAM_DEST_MAC_VALID and STREAM_VLAN_ID_VALID, are valid if, and only if, it is settled (probing_status PROBING_COMPLETED). `milan_datapath` folds those words from the processor's binding view, which keeps a stream's identity from settle to unbind, so the processor gates them on its committed status (processor #206). After U's binding is released, sink 0 is bound over real ACMP to a stream no Talker attribute names, and a solicited `GET_STREAM_INFO` on `STREAM_INPUT` 0 is graded in four named cases: bound and probing before the first answer (all three flags clear, the three fields zero); settled (the flags set, the talker's stream_id, destination MAC and VLAN); back in PROBING_PASSIVE after TMR_NO_TK (10 s from the settle, Milan v1.2 5.5.3.5.18 and 5.5.3.5.36: no Talker registered, the talker never discovered), while `ACMPL_STATE` (`0x6A4`) still reads the sink bound with the settled stream's VLAN in the binding view (clear and zero); and unbound after UNBIND_RX (clear and zero, the binding view cleared). It runs after U and before M2, whose reset wipes it |
| R | **the sampling rate, as a controller sets it** | against AUDIO_UNIT[0] as the shipping image of this shape lists it (`endstation_arty_current.yaml`: 48000, 96000, 192000; current 48000), a `SET_SAMPLING_RATE` of 44100 must answer `BAD_ARGUMENTS` carrying the CURRENT 48000 at cdl 20, `GET_SAMPLING_RATE` must still read 48000, and a second controller registered for unsolicited notifications must hear nothing; a `SET_SAMPLING_RATE` of the listed 96000 must answer `SUCCESS` carrying 96000, read back, and reach the second controller as exactly one unsolicited response (protocol-processor #51: the processor used to store, answer and announce any rate). The fabric's half is graded too: no port of `KL_pp_shadow` carries a sampling rate and `KL_media_nco` is elaborated at 48 kHz, so the toggle count of `media_lrclk_o` over a fixed window must not move after either SET. It runs after T and before M2, whose reset wipes what it leaves; the image carries `AUDIO_UNIT[0]` for it, and `AUDIO_UNIT[7]` is now L3's index miss, and L3t asks for an absent type beside it |

### Group F — why a decode and not a count

A frame census cannot tell an `ENTITY_AVAILABLE` from a runt, and it cannot tell
a correctly assembled ADPDU from one whose `talker_stream_sources` came from a
boot script frozen at another shape. The whole 82-octet frame is rebuilt from
the CSRs and compared. That comparison doubles as the **sharpest corruption
detector for the shared lane**: one MAAP beat spliced into the ADPDU and the
compare fails at a named octet offset.

The **wire-vs-CSR shape law** (`ADPDU talker_stream_sources == 0x618` and its
three siblings) used to live in `milan_dp`. It moved here, because the
advertiser is the processor's now and its cadence is out of reach at
`milan_dp`'s real-time millisecond — see "Time compression" below. `milan_dp`
keeps the other half of that law, the one about elaboration rather than about a
plane: the count and the capability bit must agree.

### Group K — what "interleave cleanly" is graded as

`ctl_tx_mux` merges the processor's packed TX with `KL_maap`'s
PROBE/ANNOUNCE PDUs. The graded facts are:

* **both legs transmitted** — an interleave test in which only one source ever
  sends proves nothing, so the census must show processor PDUs *and* MAAP PDUs;
* **every frame is well formed** — for each AVTP control PDU the declared
  `control_data_length` must account for the frame's actual length
  (`14 + 12 + cdl`, padded to 60). A beat spliced in from the other leg makes
  the length disagree;
* **no partial `tkeep` before `tlast`** — a mid-frame short beat is a
  truncation;
* **every MAAP PDU carries `KL_maap`'s own DA** `91:E0:F0:00:FF:00`;
* **`A_TXARB_DIAG` `0x784` is clean** on the two muxes in the path — an *abort*
  is the watchdog injecting a close beat into a stalled frame, i.e. a runt on
  the wire, and a *stall* is the same event one level down.

The lane map is LSB-first `0 ctl_tx, 1 aaf_final, 2 crf_dp, 3 adp_tx`
(the MAC boundary), and bits 7:4 are a documented structural zero — the cascade
collapsed from eight muxes to four when the legacy plane's five control legs
were deleted. Anything decoding `0x784` by the old numbering reads the wrong
mux.

## The AECP answer, and the memory behind it

"This device does not answer AECP" was true of the first substitution build and
is **dead as a premise**. `KL_aecp_engine` pops the dispatch queue's AECP head,
runs `KL_aecp_ucpu` against `KL_aecp_desc_store` and emits a byte-exact AECPDU:

* `0x0004 READ_DESCRIPTOR` is answered for real;
* `0x0029 GET_COUNTERS` is answered for real, the values coming from this
  repository's Table 7-157 mux over `KL_avtp_rx_monitor_ctx`;
* `0x002B GET_AUDIO_MAP` is answered for real on both `STREAM_PORT_INPUT` and
  `STREAM_PORT_OUTPUT`. Geometry and records come from this repository's
  7.4.44 answer block over the render crossbar's map RAM (the same flops
  `CHMAP_LOOP` 0x914 reads). Group L provisions the map through the CSR
  `0x900` window, reads it back through `CHMAP_SNAP`/`CHMAP_LOOP`, then fetches
  it over the wire: two independent readers of one store. A page past
  `number_of_maps` is `BAD_ARGUMENTS` (7.4.44.1), an index past the image is
  `NO_SUCH_DESCRIPTOR` (the store rules existence), and any descriptor type
  other than the two Stream Port types keeps the `NOT_IMPLEMENTED` echo;
* `0x0026 IDENTIFY_NOTIFICATION` *sent as a command* is `BAD_ARGUMENTS` — IEEE
  1722.1 Section 7.4.39.2's opcode-specific rule beats Section 9.3.5.3.3's fallback;
* an opcode or message type outside the processor's current served inventory
  gets a conformant `NOT_IMPLEMENTED` **echo**: the command comes back with
  `message_type + 1`, its own payload copied through and its own length
  declared. Never silence, never a malformed frame;
* a command whose `target_entity_id` is not ours, and any AECP **response**
  arriving as input, are freed **without a reply**.

Every check in group L **decodes the response frame**. A counter that moved
cannot tell a conformant AECPDU from a runt, and this is precisely where the
difference bites: a controller enumerates by `READ_DESCRIPTOR` and gives up at
the first malformed answer.

**The image lives in the integrator's memory, so the harness has to be it.**
The entity model is far too large to spend block RAM on, so `milan_datapath`
grew nine top-level ports (`o_desc_mem_req_valid`, `i_desc_mem_req_ready`,
`o_desc_mem_req_addr`, `o_desc_mem_req_beats`, `i_desc_mem_rsp_valid`,
`o_desc_mem_rsp_ready`, `i_desc_mem_rsp_data`, `i_desc_mem_rsp_last`,
`i_desc_mem_rsp_err`) and the store fetches from `PP_DESC_BASE_P`
(`0x2000_0000`). `sim_main.cpp` builds a real `AEMI` image — header with magic,
layout version and the checksum that must make the eight header words sum to
`0xFFFFFFFF`, a six-entry index map, an `ENTITY` descriptor, **two**
`CONFIGURATION` descriptors, a `STREAM_INPUT`, a `STREAM_PORT_INPUT` whose
Table 7-23 body declares the elaborated shape's 2 clusters with `number_of_maps`
0 (the Section 7.2.13 dynamic-mapping convention), a `STREAM_OUTPUT` and an
`AUDIO_UNIT` whose Table 7-5 body carries the shipping rate list - and serves it
one outstanding burst at a time.

Two details are deliberate. The image is assembled **in the harness**, not
shelled out to `gen_desc_image.py`: an image produced by the tool the DUT trusts
and then compared against itself proves only that the tool is self-consistent.
And `CONFIGURATION` carries two descriptors so that index 1 can only be answered
correctly if the store applies `elem_off + index × elem_stride` — a store that
ignored the index would return index 0's bytes and fail the compare.

**Leaving `i_desc_mem_req_ready` at 0 is not neutral**, which is why group M
drives it low *on purpose* and says so. It is the store's documented degrade
path: the watchdog abandons the burst and `READ_DESCRIPTOR` comes back well
formed but empty-handed. `milan_dp` backs no memory on any leg and therefore
lives permanently on that path — its `[AECP]` check records exactly that, and
the status there is `BAD_ARGUMENTS` rather than `NO_SUCH_DESCRIPTOR` because an
unvalidated image reports `configurations_count = 0` and the µprogram
range-checks the configuration index before it ever locates.

Milan 5.4.2.1 `ACQUIRE_ENTITY` is graded on the wire. The suite requires a
`NOT_SUPPORTED` response, never `SUCCESS`, with the IEEE 1722.1 7.4.1 body and
an all-zero `owner_id`. The generic `NOT_IMPLEMENTED` echo fails this check.

## The blanket PINMISSING waivers came out (2026-08-13)

`waivers.vlt` used to carry `lint_off -rule PINMISSING -file "*/hdl/*"` and
`lint_off -rule PINMISSING -file "*/protocol-processor/hdl/*"`. Both are
**deleted**, and so are the eleven per-file `PINMISSING` entries that sat
alongside them. A missing pin is an undriven input dressed as style debt, and a
blanket waiver for it is exactly what lets a port added upstream arrive
unnoticed — which is how a nine-port descriptor-memory hole could have built
clean while the suite exited 0.

Removing them surfaced 22 findings, all of one kind: `interface axi_stream_if`
declares an `(input bit clk, input bit rst_n)` pair that nothing in the
interface body ever references, so all 28 instantiations in `hdl/` leave it
unconnected. Four files in this build contain such an instantiation —
`milan_datapath.sv` (8), `ptp_ts_top.sv` (9),
`traffic_controller_802_1q.sv` (2) and `traffic_classifier.sv` (1).

What replaces the blanket is **eight waivers scoped to the file *and* the
message**:

```
lint_off -rule PINMISSING -file "*milan_datapath.sv" -match "*missing pin: 'clk'*"
lint_off -rule PINMISSING -file "*milan_datapath.sv" -match "*missing pin: 'rst_n'*"
…and the same pair for the other three files
```

`-match` is the point, not decoration. A bare `-file "*milan_datapath.sv"`
would also silence a real missing pin in the one file most likely to grow one:
that file instantiates `KL_pp_shadow`, and the nine `desc_mem_*` ports are the
newest pins on that instantiation. Pinning each waiver to the two port *names* of
the vestigial interface pair means a missing `desc_mem_req_ready` — or any other
omitted pin, in any file including these four — still stops the build.
**Verified**: an instantiation omitting `desc_mem_req_ready` raises `PINMISSING`
with this exact waiver file in place. (`-match` must follow a `-file` in
Verilator 5.050; on its own it is a syntax error.)

An unconnected *interface* port that the interface never reads cannot tie a live
input to zero. The real fix — deleting the vestigial pair from
`axi_stream_if.sv` — is a 28-call-site edit in RTL this suite does not own, and
`scripts/lint_rtl.py` is that campaign's gate.

## What is no longer here

**The package-collision preflight is gone.** The Makefile used to refuse to
build while this repository and the protocol-processor both declared
`adp_pkg` / `acmp_pkg`, because under `-Wno-fatal` Verilator rates a duplicate
package as a *warning*, exits 0 and silently keeps the FIRST declaration —
compiling the processor's engines against the consumer's constants with no error
anywhere. That was a real trap and it was fixed at the source (the processor
namespaced its copies to `pp_adp_pkg` / `pp_acmp_pkg` / `KL_pp_acmp_listener`).
It is now **unreachable in the other direction too**:
`hdl/ieee17221/adp/adp_pkg.sv` and `hdl/ieee17221/acmp/acmp_pkg.sv` are
**deleted**, so the consumer side of the collision set is permanently empty and
the guard can never fire again. A guard that cannot fire is not a guard, it is a
line nobody re-reads — so it is deleted rather than left in place looking
vigilant. The `waivers.vlt` entries that named `adp_pkg.sv` went with it.

**`-GPP_PLANE_P=1` is gone** — there is no parameter; the plane is
unconditional.

**`ucode.hex` is no longer missing.** The Makefile generated `ltn_rom.hex` and
not the AECP µcode image, so Verilated `$readmem` printed
`%Warning: ucode.hex:0: $readmem file not found` and **carried on with an
all-zero ROM**: the µCPU ran a microcode image of nothing while the suite exited
0. On a suite that carries no `-Wno-*`, one warning is a failure of its own
posture — and group L cannot mean anything without the real image. There is now
a `ucode.hex` rule alongside `ltn_rom.hex`, and both are `clean` targets.

**`-GPP_SRC_EN_P` / `-DPP_SRC_EN` are gone.** `KL_pp_shadow`'s
`SRC_EN_MASK_P` is deleted and `milan_datapath` drives `cfg_src_en_i` from the
**entity shape** (`{ACMP_SRC_C{1'b1}}` — every declared `STREAM_OUTPUT`
enabled and no other index). Groups H and I need the talker half awake and it is
awake on every build of every shape, so the "no source enabled" arm has nothing
left to select.

**`PP_SRCS` is gone from this Makefile.** `milan_dp`'s `SRCS` now *begins* with
the protocol-processor sources plus `KL_pp_shadow` / `KL_pp_maap_shim`, because
the processor is part of the datapath. Naming those files a second time on one
`verilator` command line is a duplicate module definition, and with warnings
fatal here that is a build failure — so the source list comes wholly from
`$(MAKE) -s -C ../milan_dp print-srcs`.

## Two traps this suite exists to not fall into

**Lane order.** Frames are injected LITTLE-LANE (`tdata[7:0]` = first wire
byte). That is the silicon convention of the RX tap: `KL_maap.sv` reads it so
(its function `lane`) and tests the EtherType at lanes 4/5. The `vlan_frame()` helper in
`milan_dp/sim_main.cpp` packs the **other** way for the TX classifier path —
copying it here would feed the processor byte-swapped frames and every accept
check in group B would read a silent zero.

**Rate.** `protocol_processor_top` eats a 1 byte/clk stream, which at 100 MHz is
100 MB/s against gigabit's 125 MB/s. A serializer fed from the raw tap cannot
keep up with line rate and would corrupt frames by lagging rather than by
dropping them — so the tap is classified first and only control frames reach
the FIFO. Group C is what keeps that filter honest.

## Time compression — and why this suite carries the control-plane coverage

`-GPP_TIM_DIV_US_P=1 -GPP_TIM_DIV_MS_P=100` gives 1 ms = 100 clk (the
`tb/pp_top` ratio). The ADP advertise cadence is *seconds* of real time; at
silicon rates group D would need ~10⁹ cycles to see a single attempt. Both
values feed the gateware only, and the C++ side is told the ratio by `-D` so
the two cannot drift into disagreeing about what a millisecond is.

**ONE GRID.** `KL_maap` keeps its *own* millisecond (`CLK_FREQ_HZ_P/1000`
cycles) and its Annex B claim walk is four PROBEs ~550 ms apart, 1.6·10⁸ cycles at a
real 100 MHz, which no harness can run, so `addr_valid_o` would never assert and
group I would be unreachable. `-GMAAP_CLK_HZ_P=100000` makes one MAAP
millisecond 100 clk, **the same** compressed millisecond the processor uses.
Two planes on two different compressed scales would be a harness measuring its
own arithmetic. `MAAP_CLK_HZ_P` defaults to `MILAN_CLK_FREQ_HZ`, so silicon and
`milan_dp` are untouched.

That default is exactly why the control-plane coverage lives here.
`milan_dp` elaborates KL_maap and the processor's timer service at silicon
rates, so on those legs no source can ever hold a destination address
(measured: still PROBING after 40,000,000 cycles), no ADPDU is ever emitted, and
no Talker Advertise is ever declared. Everything that depends on those —
the `SUCCESS` `PROBE_TX` answer, the DA gate, the ADPDU decode, MSRP/MVRP on the
wire — is graded **here**, on the compressed grid, and `milan_dp` records the
gap in the sections that used to carry it.

## Note on group B's frame (corrected 2026-08-12)

`build_adp_discover()` used to put the message type in wire byte 16 and leave
byte 15 at 0 — but byte 15 is sv/version/**message_type** and byte 16 is
valid_time + `control_data_length[10:8]`, so the frame declared msg_type 0 with
`control_data_length` 512 against a 68-byte payload and the processor's V1
length rule discarded it every time. Group B stayed green throughout, because
`rx_frames_o` counts frames the **wrapper** handed to the processor, not frames
the processor **accepted**. What exposed it was group G: a level that only moves
when the ADP engine actually transmits cannot be satisfied by a frame the ADP
engine never took.

## Processor recovery regressions (#606 and #608)

Group H allows one 100 ms retry round plus a bounded sweep.
It still requires accepted requests, refusals, closed gates and command service.
A probe during an attempted round need not cause another allocation.
The bound adds 1,088 clocks per enabled source.
That covers the 1,024-clock accept guard and walker overhead.

Group I counts grants from MAAP enable, including ANNOUNCE polling.
Each response belongs to its previously accepted request's source.
Every enabled source must receive exactly one base-plus-index grant.
After the acquisition bound, its first probe must succeed.
The response must name its SID, destination and configured VID.
No additional allocation may be needed by that probe.

This promotes #606's first-probe reproduction into the full parent datapath.
Startup refusal and late block availability remain the stimulus sequence.
The real MAAP engine replaces the analysis harness's block-valid input.
The real shim and processor remain connected through production wiring.
The CRF fixture checks both AAF source 0 and CRF source 1.

The CRF_STOP group runs in the default CRF fixture.
It injects Listener Ready and Leave through MAC RX.
It counts complete tagged CRF frames at MAC TX.
It reads the actual Table 5.4 STREAM_STOP context for source 1.
Ordinary withdrawal, the own-expiry race and reconnect must each stop once.
No CRF frame may complete beyond one PDU period after withdrawal.
One already-started PDU may finish within that bound.
The two-second protocol hold must remain silent without another stop.

The race uses the actual own LeaveAll deadline plus one millisecond.
It never waits for LV as a stimulus condition.
Timer expiry must retain IN before the accepted transmit action.
That follows the #608 decision and Milan 4.2.7.2.2.
Genuine LV + rLv behavior remains the processor's unchanged contract.
Two setup probes isolate this regression from the old allocation defect.

Read-only probes expose the timer, registrar and accepted request index.
The harness never forces internal state.
Audio and axis clocks coincide in this suite.
One CRF period is therefore 512 * 96 = 49,152 clocks.
Protocol time remains compressed to 100 clocks per millisecond.
These checks prove ordering and a cycle bound, not physical latency.

Focused replay commands:

```sh
make -C tb/verilator/pp_shadow run-crf SIM_ARGS=--first-probe-only
make -C tb/verilator/pp_shadow run-crf SIM_ARGS=--crf-stop-only
```

Both regressions fail at processor `16be6768`.
Both pass at processor `c951a9ff`.
The old-pin comparison uses a separate scratch export.
The first probe returns status 3 at the old pin.
The old expiry race continues CRF without counting a stop.
Bench re-measurement follows on the next image.
