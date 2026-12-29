# Submodule integration map

Gitlinks define accepted revisions.

Detached submodule heads are normal.

Dirty submodules invalidate local evidence.

![Verified submodule boundaries](../diagrams/submodule_boundaries.svg)

## Contents

- **[Pinned dependencies](#pinned-dependencies)** -- Identify every imported repository.
- **[Initialize safely](#initialize-safely)** -- Populate exact recorded revisions.
- **[Respect ownership](#respect-ownership)** -- Separate donor and root responsibilities.
- **[Known documentation conflicts](#known-documentation-conflicts)** -- Avoid stale donor claims.

## Pinned dependencies

<!-- submodule-pins:start -->
| Path | Pin | Purpose | Root integration |
|---|---|---|---|
| `external` | `efeb541ae5fe1e078332d8462dca2fc2d9cb8db5` | Historical Ethernet MAC RTL | No active product consumer |
| `gptp-processor` | `488cca09541604d1f6420e868c34625e8a8ac73f` | Fabric gPTP engine | `KL_gptp_shadow.sv` |
| `protocol-processor` | `801ef2283ec793e35a2590fc6593c90313a64041` | ADP, ACMP, AECP, and SRP | `KL_pp_shadow.sv` |
| `third_party/lwSRP` | `e27b34c9231abaa862bdb73f807238b330aa4c51` | Bare-metal MRP, MSRP and MVRP | `sw/firmware/ctrl/srp/srp_mbx.c` |
| `third_party/tsn-c-stack` | `d53dc07ef606bc7216c19cbc52f3db12808ed465` | Portable ADP, ACMP and MAAP cores | `sw/firmware/ctrl` mailbox adapters |
| `third_party/verilog-axis` | `48ff7a7e2ef782cf778d47910cf85835c64b1bce` | AXI-Stream primitives | Multiple RTL consumers |
<!-- submodule-pins:end -->

Issue #508 adopted these processor changes.

| Processor issues | Merged PR | Adopted behavior |
|---|---|---|
| [92](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/92), [93](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/93) | [109](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/109) | Saved-binding restore, bounded walk, listener boot hold |
| [94](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/94) | [110](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/110) | Descriptor-memory guard; no external port change |
| [43](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/43), [49](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/49) | [111](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/111) | Processor-owned input probing, ACMP status and failure fields |
| [112](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/112) | [114](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/114) | Admission grants wait for the current declaration's evaluation |
| [116](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/116) | [117](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/117) | Parent-gate fixes; no behavior or external port change |
| [113](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/113) | [115](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/115) | Latency-only GET_STREAM_INFO notification; no external port change |

PR 117 merged as `265d6762`.

PR 115 then merged as `990f9652`.

Issue #567 adopted processor pin `0922e434`.

| Merged processor PR | Adopted change |
|---|---|
| [118](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/118) | October MVU waiver and unsupported-command response tests |
| [119](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/119) | Complete integration parameter inventory and its checker |

That adoption left processor HDL and ROM generators unchanged.

The repository tool recorded ROM digest rows for `0922e434`.

Their digests match the `990f9652` rows.

Issue #502 adopted processor pin `870ff88a`.

- PR 121 exports each accepted live name write.
- `KL_pp_shadow` connects that pulse to saved-state pending.
- The parent's actual-write enable supplies the map trigger.
- Later marks retain their command-completion meaning.

Issue #580 adopted processor pin `16be6768`.

- [Processor PR 124](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/124) rejects body/key type and index mismatches.
- [Processor PR 126](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/126) documents descriptor ownership.
- [Processor #122](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/122#issuecomment-5853884588) retains Milan 5.3.3.8's cluster minimum.
- The 8x8 input pools violated that minimum until parent [#584](https://github.com/kebag-logic/milan-fpga/issues/584).
- Since #584 each 8x8 input port owns one cluster.
- The model lint therefore needs no waiver.
- All five configurations retain identical AEM images and builder outputs.

Issues #606 and #608 adopted processor pin `c951a9ff`.

- [Processor PR 129](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/129) retries refused destination allocation every 100 ms.
- Every enabled source acquires independently of its first probe.
- [Processor PR 130](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/130) defers own LeaveAll aging until transmit acceptance.
- Listener withdrawal before that action still clears IN.
- Existing LV withdrawal semantics remain unchanged.
- Parent regressions exercise MAAP acquisition and CRF STREAM_STOP.
- Bench re-measurement follows on the next image.

Issue #70 lane 2 adopted processor pin `b2db3a97`.

- [Processor PR 132](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/132) adds the scalar-record D3 writer (`d352bbaa`).
- It holds AECP until the D3 restore's terminal.
- `KL_pp_shadow` connects the combined restore status and the D3 pending.
- [Processor PR 133](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/133) restarts the leavealltimer on a received LeaveAll.
- Its talker licence waits for the stream VID's MVRP join.
- It changes no port or parameter of the processor top.
- The ROM generators' outputs match the `c951a9ff` rows.

Issue #635 adopts processor pin `631eeb34`.

| Processor lane | Merged PR | `main` after merge |
|---|---|---|
| C3, ADP | [136](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/136) | `0451d83d` |
| C2, MAAP | [135](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/135) | `d5f73bac` |
| C4, ACMP | [137](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/137) | `3f3ea56b` |
| C5b, AECP dispatch and responses | [138](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/138) | `16ea10ac` |
| C5a, AECP deadlines and hazards | [140](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/140) | `03c842a7` |
| C6, notifications and Identify | [139](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/139) | `2ebd4fe8` |
| P141, clock sources for #629 | [142](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/142) | `631eeb34` |

- `ltn_rom.hex` matches the `b2db3a97` row.
- The `ucode.hex` digest changes.

The parent can observe these processor changes.

| Processor change | Parent position |
|---|---|
| C6 adds input `identify_button_i` and parameter `EN_IDENTIFY_NOTIF_P`, default 0 | `KL_pp_shadow` ties both to 0 until a board button exists |
| C6 draws that input in processor diagram 21 | The parent keeps no copy of that diagram |
| C5a answers an AECP command still running 100 ms after reception | No top port or parameter; its kill ports stay inside the processor, and the three scoreboard kill tie-offs left the processor top |
| C5a answers a non-AEM command whose response memory fails NOT_IMPLEMENTED, with the command echoed ([processor PR 140](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/140); Milan v1.2 Section 5.4.3.3, Table 5.19) | No top port or parameter; GET_MILAN_INFO is such a command, and at `b2db3a97` the same fault answered ENTITY_MISBEHAVING |
| C5a serializes AECP and ACMP work by hazard class | No top port or parameter |
| C5b accepts `DESC_LINE_BYTES_P` from 576 to 1008, in steps of 8 | The parent binds 576, the floor |
| C3 carries a SET_CONFIGURATION index in the ADPDU | The parent image declares one configuration; the wire is unchanged while `ADP_IDX0` is 0 |
| C2 fixes the internal MAAP engine | The parent ties `cfg_maap_internal_i` to 0, so it stays inactive |
| P141 grades SET/GET_CLOCK_SOURCE over ten sources | [Media-clock following](../design/MEDIA_CLOCK_FOLLOWING.md#protocol-processor-changes) records it as landed |

Issue #661 adopts processor pin `ead80360`.

| Processor lane | Merged PR | `main` after merge |
|---|---|---|
| C8, descriptor model lint | [144](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/144) | `88969246` |
| #143, campaign jobs | [146](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/146) | `c74711d4` |
| P2, NVM port deadline | [145](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/145) | `ddb3119d` |
| C7, counters face | [147](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/147) | `f4167536` |
| P1, persistence beyond BINDING | [150](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/150) | `c4cb84ff` |
| C10, Yosys tops and declarations | [149](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/149) | `5c71928a` |
| #85, ADP matrix walk | [152](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/152) | `83999eba` |
| #232, notification registry RAM | [153](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/153) | `c050d971` |
| #230, SRP area | [154](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/154) | `07b1469d` |
| #81 and #84, scoreboard faces | [157](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/157) | `b0a74196` |
| #639, arm queues and listener records | [155](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/155) | `ead80360` |

- `ltn_rom.hex` and `ucode.hex` match the `631eeb34` rows.
- The top gains one parameter and no port.

The parent can observe these processor changes.

| Processor change | Parent position |
|---|---|
| P2 adds parameter `NVM_MEM_TMO_CYC_P`, default `CLK_HZ_P` (1,000 ms) | `KL_pp_shadow` keeps the default |
| P2 answers a silent NVM device at that deadline: err, cause DEADLINE | Three failed attempts raise `nvm_alarm`; the [D3 contract](../design/SAVED_STATE_MATERIALIZATION.md) is amended (W13, section 8.8, section 15 item 4) |
| P1 adds the name stage; the channel maps are the parent's ([processor #83 ruling](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/83#issuecomment-5967611704)) | The D3 contract is amended; the map writer, restore and roll-back are #637's |
| P1 keeps `pend_i`'s sticky live-name term | A parent lane transfers names to `d3_unflushed_o` |
| C8 lints the descriptor model inside `build()` by default | Both image emitters run it; the 8x8 configuration's #584 waiver is removed since its input ports own clusters; the parent's duplicate L6/L10 checker is retired |
| C10 names six modules as Yosys tops and declares before use | `processor_yosys_tops.budget` is empty and the xvlog ratchet banks the fix |
| #232 drops the `pd_ix_w` use-before-declaration | The xvlog ratchet banks it |
| #85 resets `available_index` to 0 after ENTITY_DEPARTING (IEEE 1722.1-2021 Section 6.2.2.15) | The [register map](REGISTER_MAP.md) `0x644` note says so |
| #157 serializes GET_DYNAMIC_INFO against an in-flight ACMP stream step | No top port or parameter |
| #230, #232 and #639 move storage into distributed RAM | No top port or parameter; the [resource gate](../design/AREA_BUDGET.md#the-resource-gate) is re-baselined |
| C7 documents the integrator-owned `ctr_*` counters face | `milan_datapath` already meets it |
| #143 adds `--jobs` to the processor's mutation campaigns | No parent change |

Issue #682 adopts processor pin `2ad2f845`.

| Processor lane | Merged PR | Parent-visible result |
|---|---|---|
| #148, counter notification spacing | [159](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/159) | The spacing stamp follows each waiting job through grant; the parent harness completes frames crossing an observation boundary |
| C11, interface documentation | [156](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/156) | Documents the landed byte interfaces, TX backpressure and complete FCS-good RX frames |
| #134, SRP registrar expiry | [160](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/160) | Expiry precedes reception on a simultaneous event; Lv and LeaveAll finish MT, while New and Join renew IN |
| #158, mid-round DEREGISTER | [161](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/161) | A held DEREGISTER waits for the round boundary, preserving subsequent controllers' notifications |
| #22, declaration order | [162](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/162) | Existing declarations precede use; the parent analysis budget has zero processor findings |
| #42, Domain notifications | [164](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/164) | Tests Domain and link-edge notification triggers; the parent still owns the mapping words |

The processor top is byte-identical to the previous pin.

No port, parameter or register changes require parent adaptation.

Both processor ROM digests match the `ead80360` rows.

Counter spacing is measured at grant.

Later MAC stalls remain a wire-gap limitation.

The held DEREGISTER retains its contents but can arrive later.

After merge, the manager repeats #608 withdrawal cycles.

The manager also reads #658's default map.

This adoption checks the resource baseline and capture receipt.

Issue #708 adopts processor pin `2cbed0a9`.

The range also carries processor PRs 165 and 166.
The issue's list does not name them.

| Processor issue | Merged PR | Parent-visible result |
|---|---|---|
| #69, AVB interface count | [165](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/165) | The top gains parameter `N_AVB_IF_P`, default 1, and input `rx_if_index_i`, default 0; `KL_pp_shadow` keeps both defaults, so one interface changes no cell |
| #163, transmit-arbiter cone | [166](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/166) | The withdraw mask is registered, so a cancellation reaches the arbiter one clock later; no port, parameter or register change |
| #167, coincident cancellations | [169](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/169) | A probe cancellation that coincides with a TIME_LIMITED drain is sent on the next idle cycle rather than dropped; no port, parameter or register change |
| #168, ACMP response fields | [171](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/171) | UNBIND_RX_RESPONSE carries zero talker identifiers (Milan v1.2 Table 5.36), status survives retries (5.5.3.5.30 step 2), lock refusals are 16 (IEEE 1722.1-2021 Table 8-3), an invalid DISCONNECT_TX source is TALKER_UNKNOWN_ID (Milan v1.2 5.5.4.2, Table 5.44), and the processor serves the full 16-bit received VLAN in STREAM_INPUT GET_STREAM_INFO selector 6 and in GET_RX_STATE_RESPONSE; the [firmware ACMP walk](../design/MAILBOX_SPLIT.md#differences-from-the-processor) now compares raw bytes |
| #170, saved names | [172](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/172) | Tests and documentation only; the parent's test-evidence readers classify the processor's new name-state mutation driver |

Both processor ROM digests match the `2ad2f845` rows.

The [resource gate](../design/AREA_BUDGET.md#the-resource-gate) is re-baselined at this pin.

Its shipping route keeps +0.215 ns WNS.

The processor now serves STREAM_INPUT GET_STREAM_INFO selector 6's `stream_vlan_id`.

A settled input reports all 16 received bits.

An unsettled input reports 0.

GET_RX_STATE_RESPONSE also carries the full 16 bits.

The parent's selector-6 input VLAN halfword is no longer used.

The parent's `acmp_bound_vlan_o` keeps 12 bits per sink.

Issue #771 adopts processor pin `93fb0b2d` and gPTP pin `55680bff`.

| Processor issue | Merged PR | Parent-visible result |
|---|---|---|
| #72, traceability | [173](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/173) | Tests and documentation only; the parent's gates that read processor files count three more files |
| #151, elaboration guards | [175](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/175) | Every guard is a `$fatal`, so a violating parameter stops Verilator, sv2v with Yosys, and xvlog; the parent's test-evidence readers classify the guard bench and its campaign |
| #73, AECP command model | [174](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/174) | `protocol-processor/hdl/aecp/ucode/aecp_commands.json` and `aecp_fields.json` generate F06.14 and the microcode's dispatch data; the test-evidence readers classify the command campaign |
| #178 and #179, SET_CONFIGURATION | [180](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/180) | An unchanged configuration index pushes no notification (Milan v1.2 Section 5.4.5.2); a missing index answers NO_SUCH_DESCRIPTOR (IEEE 1722.1-2021 Table 7-141) |
| #177, GET_AVB_INFO | [182](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/182) | A descriptor other than AVB_INTERFACE answers NOT_IMPLEMENTED with the command echoed, where it answered NOT_SUPPORTED |
| #176, SET_STREAM_INFO body | [183](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/183) | The IEEE 1722.1-2013 48-byte body (cdl 60) is accepted beside the 2021 body and answered in the 2021 form; any other length is BAD_ARGUMENTS; the milan_dp #67 rows expect SUCCESS |
| #181, notification-router cut | [187](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/187) | The notification queue's occupancy is a register, and the event router's scan reads registers only; no port, parameter or cycle change |
| #184, MSRP Domain re-declaration | [191](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/191) | JoinIn only while a peer Domain is registered, JoinMt otherwise (IEEE 802.1Q-2018 Section 10.7.6.3) |
| #190, per-source TSpec | [194](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/194) | `cfg_tspec_max_frame_i` widens to `[N_STREAM_OUT_P*16-1:0]`, one MaxFrameSize per source; `KL_pp_shadow` drove every slot with its one 16-bit value at this adoption, so every declaration was unchanged; since #774 it takes one value per source and the CRF slot declares its own |
| #185 and #186, CONTROL and UNLOCK | [196](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/196) | READ_DESCRIPTOR CONTROL serves the IDENTIFY control's current value; both unlock notifications carry flags UNLOCK |
| #188 and #189, Listener registration | [195](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/195) | A rebind keeps the owed Listener Leave; GET_RX_STATE REGISTERING_FAILED follows the registered type on every change |
| #192, started/stopped notification | [197](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/197) | Every started/stopped change of a Stream Input pushes GET_STREAM_INFO to every registered controller, a START/STOP_STREAMING requester included (Milan v1.2 Section 5.4.5.1); the milan_dp G9 rows expect it |
| milan-fpga #632, SET_STREAM_INFO change gate | [199](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/199) | The notification compare reads the stored offset once a controller set it, the integrator's factory word before |
| #193, one Listener declaration per StreamID | [198](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/198) | Sinks settled on one `stream_id` share one declaring applicant (IEEE 802.1Q-2018 Section 10.7.7 and the Section 35.2.6 NOTE); no port, parameter or register change |

| gPTP issue | Merged PR | Parent-visible result |
|---|---|---|
| #640 M7, timer deadlines | [78](https://github.com/Mister-M-alt/FPGA-gPTP/pull/78) | None in this adoption: the merge's tree is the previous pin's |
| #82, boot grandmaster | [83](https://github.com/Mister-M-alt/FPGA-gPTP/pull/83) | From reset release the engine publishes thisClock as grandmaster and `{thisClock}` as the path (IEEE 802.1AS-2011 Section 10.3.12.1.4 b) and i), with Cor1-2013); `0x624`/`0x628` and GET_AVB_INFO read thisClock before any peer, and that first identity arms the Milan v1.2 Annex B.1.1 holdover |
| #84, the grandmaster role is synchronised | [86](https://github.com/Mister-M-alt/FPGA-gPTP/pull/86) | While this station is grandmaster, sync-ok is set, so `tu` reads 0 once the holdover a grandmaster change arms has run |
| #85, pathTrace | [86](https://github.com/Mister-M-alt/FPGA-gPTP/pull/86) | The published path is the received pathSequence with thisClock appended (IEEE 802.1AS-2011 Section 10.3.10.2.1 d)): up to seven received entries, each count gains one entry and each GET_AS_PATH response eight bytes. The eight-identity publication bounds the append: at eight or more received entries the path is the first eight received entries, the count stays 8 and thisClock is not appended (widening it would be a port change) |

The [resource gate](../design/AREA_BUDGET.md#the-resource-gate) is re-baselined under an [owner exception](https://github.com/kebag-logic/milan-fpga/issues/771#issuecomment-6333175429).

This adoption adds 770 LUTs to dev's shipping route. Its tolerance is 500 LUTs.

Mark II ([#640](https://github.com/kebag-logic/milan-fpga/issues/640)) addresses that growth.

Its shipping route keeps +0.291 ns WNS.

The processor top changes one port, the TSpec width.

The gPTP engine's ports and parameters are unchanged.

`ucode.hex` and `gptp_ucode.hex` change; `ltn_rom.hex` does not.

Issue #780 adopts processor pin `ed211803`.

FPGA-gPTP stays at `55680bff`.

| Processor issue | Merged PR | Parent-visible result |
|---|---|---|
| #200, GET_AVB_INFO status | [201](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/201) | A descriptor other than AVB_INTERFACE answers NOT_SUPPORTED (IEEE 1722.1-2021 Table 7-141 status 11, the command is implemented but its target is not supported) with the command echoed at its own length, where #177 answered NOT_IMPLEMENTED (status 1); an absent AVB_INTERFACE index still answers NO_SUCH_DESCRIPTOR and a command under cdl 16 BAD_ARGUMENTS |

The engine change is one dispatch constant.

No port, parameter or register changes.

`ucode.hex` and `ltn_rom.hex` are unchanged; both digests match the `93fb0b2d` rows.

No parent test, model or document expected status 1 here.

Issue #799 adopts processor pin `f65c8ff7`.

FPGA-gPTP stays at `55680bff`.

| Processor issue | Merged PR | Parent-visible result |
|---|---|---|
| #202, Stream ID after a MAAP conflict | [204](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/204) | After a MAAP conflict a declared source moves to a new Stream ID with the same upper 48 bits at its next grant, and declares it at once: IEEE 802.1Q-2018 Section 35.2.2.8 asks for two LeaveAllTime periods only before the same StreamID returns with another FirstValue, and Milan v1.2 Table 5.3 lets the PAAD use another Stream ID. The top gains the output `src_stream_id_o`, each source's current ID; `KL_pp_shadow` passes it out, and `milan_datapath` stamps it on the AAF and CRF frames (IEEE 1722-2016 Section 4.4.4.8) and answers an output's GET_STREAM_INFO stream_id with it (IEEE 1722.1-2021 Section 7.4.16.2). A TCTX unique ID no longer reaches the wire. The milan_dp `sidmove` and `sidmove8` legs drive a real conflict |
| #205, GET_TX_STATE refusal | [207](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/207) | A GET_TX_STATE whose talker_unique_id names no valid source answers TALKER_UNKNOWN_ID with the command's listener_entity_id and listener_unique_id (Milan v1.2 Section 5.5.4.3 step 1, Table 5.46); SUCCESS keeps both 0 (Table 5.47) |
| #206, GET_STREAM_INFO while not settled | [208](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/208) | An input that is not settled reports stream_id, stream_dest_mac and stream_vlan_id as 0 with STREAM_ID_VALID, STREAM_DEST_MAC_VALID and STREAM_VLAN_ID_VALID clear (Milan v1.2 Section 5.4.2.10.1, Table 5.9): the processor gates the parent's selectors 0, 2 and 4 on its committed probing status. This closes #790; milan_dp `[GSI]` G11 and the `pp_shadow` `[GSI]` group grade its four cases, and `make gsi-mutants` plants the pass-through |

The top adds one output, `src_stream_id_o`; no parameter or register changes.

The parent's mailbox contract moves to 2.4.
Each source's current Stream ID gets a publication entry.

`KL_mbx` gains `pub_src_sid_o`, which the split datapath reads.
The split firmware's writer is #665's work.

The [publication census](../../sw/mailbox/publication_census.py) maps both stamps to `SRC_SID_LO`.

`ucode.hex` and `ltn_rom.hex` are unchanged; both digests match the `ed211803` rows.

STRMW talker SID words (`0x814`, `0x818`) keep a source's first ID.

The torture plan no longer expects a two-LeaveAll wait.

The [resource gate](../design/AREA_BUDGET.md#the-resource-gate) measured this adoption against the eleventh record.

| Endpoint | LUT | FF | Gate |
|---|---|---|---|
| `route-1x1` | +753 (+1.47 %) | +499 | refused: LUT tolerance 500 |
| `ooc-1x1` | +518 | +404 | refused: tolerances 250 and 250 |
| `ooc-8x8` | +1,689 | +1,562 | refused: tolerances 316 and 339 |

The [owner accepted](https://github.com/kebag-logic/milan-fpga/issues/799#issuecomment-6460917634) this growth on 2026-10-28.
The twelfth record is measured at `8b76de69`.

The mailbox change moved no figure.

Almost all growth is the processor's #202 logic.

The route keeps +0.440 ns WNS.

Slices fall by 55; block RAM and DSP hold.

Issue #803 adopts gPTP pin `f97c1803`.

The processor stays at `f65c8ff7`.

| gPTP issue | Merged PR | Parent-visible result |
|---|---|---|
| #89, Sync receipt timeout | [92](https://github.com/Mister-M-alt/FPGA-gPTP/pull/92) | A grandmaster whose Sync stops for 375 ms is aged while gmPresent holds (IEEE 802.1AS-2011 Section 10.3.11, Figure 10-13 with Cor1-2013); with no other peer this station becomes grandmaster at that timeout, and the Milan v1.2 Annex B.1.1 holdover arms; a priority1 255 grandmaster stays elected, and its timeout clears sync only |
| #90, lost responses | [92](https://github.com/Mister-M-alt/FPGA-gPTP/pull/92) | asCapable clears at the fifth consecutive lost Pdelay response, where it cleared at the fourth (Figure 11-8 RESET) |
| #91, duplicate responses | [92](https://github.com/Mister-M-alt/FPGA-gPTP/pull/92) | A second Pdelay_Resp for the outstanding request resets the exchange, and that interval counts as a lost response (Figure 11-8) |
| #88, Announce qualification | [93](https://github.com/Mister-M-alt/FPGA-gPTP/pull/93) | Only Section 10.3.10.2.1 a) to c) disqualify: a path count other than stepsRemoved+1 and a path head other than the grandmaster are accepted; d) copies the path as received, its head included, and appends thisClock, so an empty path trace TLV gives `{thisClock}` |
| #87, no path trace TLV | [93](https://github.com/Mister-M-alt/FPGA-gPTP/pull/93) | An Announce without the TLV writes no pathTrace, so the previous one stays: `{thisClock}` after reset or mastership, otherwise the last path copied, across a grandmaster change too |

The engine's one port change is `pub_path_o`.

It carries eight entries from entry 0.

It carried seven, after the grandmaster.

`KL_gptp_shadow` publishes all eight entries.

`milan_datapath` serves GET_AS_PATH entry 0 from that head.

Its clause is IEEE 1722.1-2021 7.4.41.2.

Entry 0 was the grandmaster identity.

It is now the received head or thisClock.

The AS_PATH notification compares entry 0, count and entries.

`milan_csr` keeps its seven-entry AS_PATH face.

Only its port comments change.

No top-level port, parameter or register changes.

`KL_gptp_shadow.pub_path_o` widens with the engine's: eight entries from entry 0.

Its test wrapper `gptp_shadow_wrap` adds `pub_path_head_o`.

`gptp_ucode.hex` changes; its ledger row matches the donor's tracked image.

The physical gPTP leg spans one more Pdelay interval.

It runs 17.992742740 simulated seconds.

Its nightly suite deadline rises to 6900 seconds.

Its job's timeout rises to 145 minutes.

Route-1x1 is 211 LUTs under the twelfth resource record.

Its tolerance is 500 LUTs, so the gate passes.

That record has dev `e78472ff`'s synthesis inputs.

This adoption adds 53 FFs and 54 slices.

Sixteen of 15,850 slices remain.

Its shipping route meets timing at +0.303 ns WNS.

Issue #806 adopts gPTP pin `135afd04`.

The processor stays at `f65c8ff7`.

| gPTP issue | Merged PR | Parent-visible result |
|---|---|---|
| #94, portEnabled | [95](https://github.com/Mister-M-alt/FPGA-gPTP/pull/95) | The engine takes portEnabled (IEEE 802.1AS-2011 Section 10.2.4.11) as `port_enabled_i`. While it is low the port starts no gPTP frame, withdraws a frame whose first byte is unaccepted and completes no Pdelay exchange. Each edge after the first sample since reset clears asCapable at once and ends the Milan v1.2 Section 4.2.6.2.5 Pdelay_Req cease, one retained across a warm reset included (Figure 11-8 NOT_ENABLED, with Cor1-2013 and Cor2-2015); a rise sends one Pdelay_Req at once. The 5-minute countdown exit is unchanged |

The engine's one port change is `port_enabled_i`.

`KL_gptp_shadow` adds the same input.

`milan_datapath` drives it from `eff_link_w`.

That is the PHY link and `LINK_CTRL[0]`.

The link guard's estimate is its third term.

The three plane test wrappers tie it enabled.

No top-level port, parameter or register changes.

`gptp_ucode.hex` changes; its ledger row matches the donor's tracked image.

The `milan_dp` gptp leg grades each term.

It also grades both cease exits.

Route-1x1 is 175 LUTs under the twelfth resource record.

Against dev's route it adds 36 LUTs and 28 FFs.

Slices fall by 11; 27 of 15,850 remain.

Every corner meets the build floor.

The slow corners meet it at +0.032 ns WNS.

That is 0.408 ns under the record.

The record holds +0.440 ns.

The tolerance is 0.25 ns.

Before #818 the gate refused that fall.

Under #818 the fall prints a WARNING and passes.

The slowest path is the SoC's bridge-to-flash path.

Timing recovery is ruled under #814/#818.

The best directive meets the build floor at every corner.

Both standalone endpoints equal the record in every figure.

Issue #787 adopts processor pin `a9e84b66`.

It is the merge commit of processor PR #209.

That PR carries processor issue #203.

It merged during the lane's second round.

Its tree, `b0f66acb`, is the reviewed head `013ee63f`'s.

The lane pinned `1be824fc`, then `013ee63f`.

Since `013ee63f`, every started frame leaves before the request.

That holds with or without an ENTITY_DEPARTING.

The top's ports and parameters match across all three pins.

FPGA-gPTP stays at `135afd04`.

| Processor issue | Merged PR | Parent-visible result |
|---|---|---|
| #203, AECP REBOOT | #209, merge commit `a9e84b66` | REBOOT of ENTITY 0 answers SUCCESS (IEEE 1722.1-2021 7.4.43, Figure 7-68) and notifies the other registered controllers (7.5.2). Where advertising, ENTITY_DEPARTING follows (Milan v1.2 5.6.3.3). Once every frame it started has left, the top holds the new output `reboot_req_o` and serves no further command. Another descriptor type answers NOT_SUPPORTED, a non-zero index NO_SUCH_DESCRIPTOR, a cdl below 16 BAD_ARGUMENTS and another controller's lock ENTITY_LOCKED |

The top adds one output, `reboot_req_o`.

No parameter or register changes.

`KL_pp_shadow` passes it to `milan_datapath`.

`KL_reboot_ctrl` resets the end station on it.

The request rises once frames leave the processor.

They may still be inside the MAC then.

So `KL_reboot_ctrl` first waits for the MAC to empty.

Only then does it hold the PHY in reset.

The [reset design](../design/REBOOT_RESET.md) records that decision.

`ucode.hex` changes; the ledger records its row.

`ltn_rom.hex` is unchanged.

The behave SERVED table lists REBOOT at cdl 16.

`a9e84b66` carries `1be824fc`'s two ROM images, byte for byte.

The route below was measured at `1be824fc` with FPGA-gPTP `f97c1803`.

Route-1x1 uses 51,828 LUTs, 184 under the record.

It adds 92 FFs and 13 slices.

57 of 15,850 slices remain.

WNS is +0.107 ns, over its floor.

Before #818 the gate refused its 0.333 ns fall.

The worst path is the SoC's SDRAM port arbitration.

That path lies outside this change.

Both standalone endpoints pass the gate.

`ooc-1x1` moves -53 LUTs and +7 FFs.

`ooc-8x8` moves +104 LUTs and +16 FFs.

The re-pin route carries the #814 cuts.

Its best directive has WNS +0.365 ns.

It uses 52,021 LUTs; 63 slices remain.

The #818 gate passes it.

Issue #845 adopts processor pin `92100657`.

It is the merge commit of processor PR #213.

That PR carries processor issue #212.

Its tree is the reviewed head `6162885f`'s.

FPGA-gPTP stays at `135afd04`.

| Processor issue | Merged PR | Parent-visible result |
|---|---|---|
| #212, a Talker registered before the settle | #213, merge commit `92100657` | A Stream Input that settles on a Talker Advertise or Talker Failed the port already registered applies it at the settle (Milan v1.2 5.3.8.5; 5.5.3.5.18 step 4; IEEE 802.1Q-2022 10.7, 10.7.8). It declares Listener Ready, or Asking Failed, within one T-MRP-JOIN, and its SRP state, GET_RX_STATE and GET_STREAM_INFO read at the settle. Before, it waited for the talker's next declaration. A link down or up now ends every Talker registration, a settled input's too (Table 10-4: Flush! at LINK_DOWN, Begin! at LINK_UP), and a registered settled input leaves the settled state (Milan v1.2 5.5.3.5.48) |

The listener keeps one port Talker registrar per Stream Input.

So the pre-settle path holds `N_STREAM_IN_P` Talker values.

| Case, shipping image (`N_STREAM_IN_P` = 2: the AAF input and the CRF input) | Result |
|---|---|
| The input settles on a value the port registered while one of its two registrars was free, still registered | applied at the settle |
| The value arrived while both registrars held other values | not held: the first settle waits for the talker's next declaration, at the latest its re-join after the next LeaveAll (`leavealltimer` default 10 to 15 s, Milan v1.2 Table 4.3) |
| A re-bind of an input to the stream it was bound to | keeps its registration while it lasts, whatever the port holds |
| A link down or up, an input with no settled registration | ends every Talker registration. The input waits for its talker's next declaration |
| A link down or up, a registered settled input | ends its registration and reports it as a registration that timed out: `TK_ATTR_UNREGISTERED`, its Listener declaration withdrawn. It leaves the settled state (Milan v1.2 5.5.3.5.48). STREAM_ID_VALID, STREAM_DEST_MAC_VALID and STREAM_VLAN_ID_VALID clear (Milan v1.2 5.4.2.10.1, Table 5.9). `probing_status` becomes PROBING_ACTIVE when its talker is discovered, and the input probes it after a random delay of 0 to 1 s. It becomes PROBING_PASSIVE otherwise, and the input waits for discovery (Milan v1.2 Table 5.5). The talker's next declaration alone does not return it: it must probe and settle again, and a value the port registered meanwhile applies at that settle |

A port receives every Talker declaration of its VLAN.

With more than two Talker values, most power-on settles wait.

The top's ports and parameters are unchanged.

`KL_pp_shadow` and `milan_datapath` are unchanged.

`ucode.hex` and `ltn_rom.hex` are unchanged; both digests match the `a9e84b66` rows.

The shipping route was measured at lane commit `a29a7411`.

Later commits change no synthesis input.

It ran one placement directive under the recipe below.

| Recipe | Value |
|---|---|
| Configuration | `configs/endstation_ax7101_1x1_tdm8.yaml`, `N_STREAM_IN_P` 2 |
| Directives | synthesis AreaOptimized_high, opt ExploreArea, placement ExtraPostPlacementOpt |
| Tool | Vivado 2026.1, at most 32 threads |

| Figure | dev `cc204c6f`, same recipe | This adoption | Change |
|---|---:|---:|---:|
| Slice LUT | 51,994 | 52,497 | +503 |
| Slice register | 54,101 | 54,579 | +478 |
| Slice, of 15,850 | 15,841 | 15,780 | -61 |
| Block RAM tile | 87.5 | 87.5 | 0 |
| DSP | 13 | 13 | 0 |
| WNS, slow corners | +0.236 ns | +0.198 ns | -0.038 ns |
| WHS, worst corner | +0.036 ns | +0.015 ns | -0.021 ns |

Every corner meets the [build floor](../integration/BUILDING.md#5-gates-before-a-build-is-good).

It asks +0.03 ns WNS and 0 ns WHS.

The worst setup path is in the SoC's SDRAM controller.

It lies outside the processor and the datapath.

Placement leaves 70 of 15,850 slices free.

The resource gate refused this growth.

The [area budget](../design/AREA_BUDGET.md) requires an owner decision for shipping-image growth.

The [maintainer decision of 2026-11-06](https://github.com/kebag-logic/milan-fpga/issues/845#issuecomment-6689114981) accepts it.

That decision re-baselines the budget.

It covers both mandatory lab-fix pins, this one and #843's.

Every lab fix is routed together before the release build.

The gate's thirteenth record holds this adoption.

The gate ran in its own form at lane commit `b16f0175`.

That is the [recipe](../testing/PP_SHADOW_BASELINE_RECIPE.md#resource-gate)'s three directives and 1x1 synthesis.

`ooc-8x8` ran at `bf6c5a67`, out of context only.

Later commits change no synthesis input.

| Endpoint | Exit, twelfth record | Refused | Passed |
|---|---:|---|---|
| `route-1x1`, ExtraTimingOpt selected | 1 | 52,529 LUTs (+517 of +500), 54,582 FFs (+875 of +600) | 15,835 slices (+55 of +80), RAMB36, RAMB18, DSP, WNS +0.373 ns, WHS +0.012 ns |
| `ooc-1x1` | 1 | 24,996 LUTs (+650 of +250), 20,934 FFs (+530 of +250) | RAMB36, RAMB18, DSP |
| `ooc-8x8` | 1 | 36,864 LUTs (+2,708 of +316), 32,036 FFs (+2,254 of +339) | RAMB36, RAMB18, DSP |

Against that record, `check` exits 0 on every endpoint.

| Directive | WNS / WHS, worst corner | LUT | FF | Slice | Free |
|---|---|---:|---:|---:|---:|
| ExtraTimingOpt, selected | +0.373 / +0.012 ns | 52,529 | 54,582 | 15,835 | 15 |
| ExtraPostPlacementOpt | +0.198 / +0.015 ns | 52,497 | 54,579 | 15,780 | 70 |
| AltSpreadLogic_high | +0.047 / +0.018 ns | 52,554 | 54,580 | 15,835 | 15 |

All three route without error.

Each meets the build floor at every corner.

The [build gate](../integration/BUILDING.md#5-gates-before-a-build-is-good) builds from the selected directive.

That directive leaves 15 slices, not the 70 above.

The deltas are from records at processor `f65c8ff7`.

So they include dev's own movement since then.

Issue #843 adopts gPTP pin `1616fc8f`.

The processor stays at `92100657`.

| gPTP issue | Merged PR | Parent-visible result |
|---|---|---|
| #98, Follow_Up TLV walk | [99](https://github.com/Mister-M-alt/FPGA-gPTP/pull/99) | The parser walks a Follow_Up's TLV chain within messageLength to the Follow_Up information TLV, so a TLV of another type ahead of it is passed over (IEEE 802.1AS-2011 Section 11.4.1); a malformed chain is refused |
| #100, Follow_Up TLV values, announce receipt timeout, stricter readings | [101](https://github.com/Mister-M-alt/FPGA-gPTP/pull/101) | As grandmaster the Follow_Up information TLV carries gmTimeBaseIndicator, lastGmPhaseChange and scaledLastGmFreqChange (Sections 10.2.8.2.1 i) to l), 10.2.9, 11.4.4.3). The announce receipt timeout is announceReceiptTimeout times the interval the received Announce carries (Section 10.3.9.1). An Announce at the timeout instant ages the port first. A Pdelay response later than the Milan v1.2 Section 4.2.6.2.6 bound counts as lost. clockAccuracy is a generator option, `--clock-accuracy` (Section 8.6.2.3) |

No engine port or parameter changes.

No top-level port, parameter or register changes.

The builder passes each config's clockAccuracy to the generator.

The AX7101 configs state `0x22`, the Arty configs `0xFE`.

`0x22` is the maintainer's 2026-11-05 decision.

The Arty's oscillator is not characterised.

So its configs state unknown (8.6.2.3 b).

An omitted key is `0xFE` too.

The AX7101 hash-derived model ids move; the Arty's stay.

`gptp_ucode.hex` changes; its ledger row matches the donor's tracked image.

The `milan_dp` gptp leg grades `0x22` on the wire.

Its gptp-lat leg runs the Arty image and grades `0xFE`.

The shipping route is the first with both lab-fix pins.

It was measured at lane commit `a6d7cdf3`, the dev merge.

Later commits change no synthesis input.

It ran the recipe's three directives, as did dev `1eb5289d`:

| Directive | Dev WNS / WHS, worst corner | Dev LUT | Dev slice | This pin WNS / WHS, worst corner | LUT | FF | Slice | Free |
|---|---|---:|---:|---|---:|---:|---:|---:|
| AltSpreadLogic_high, selected | +0.121 / +0.025 ns | 52,968 | 15,817 | +0.242 / +0.012 ns | 53,221 | 54,754 | 15,834 | 16 |
| ExtraPostPlacementOpt | +0.122 / +0.036 ns | 52,845 | 15,841 | +0.062 / +0.024 ns | 53,166 | 54,757 | 15,846 | 4 |
| ExtraTimingOpt, dev's selection | +0.234 / +0.033 ns | 52,973 | 15,817 | +0.058 / +0.031 ns | 53,234 | 54,755 | 15,834 | 16 |

Each set's best directive, against dev's:

| Figure | Dev `1eb5289d`, ExtraTimingOpt | This pin, AltSpreadLogic_high | Change |
|---|---:|---:|---:|
| LUT | 52,973 | 53,221 | +248 |
| FF | 54,595 | 54,754 | +159 |
| Slice of 15,850 | 15,817 | 15,834 | +17 |
| RAMB36 / RAMB18 | 74 / 27 | 74 / 27 | 0 |
| DSP | 13 | 15 | +2 |
| WNS / WHS, slow corners | +0.234 / +0.061 ns | +0.242 / +0.071 ns | +0.008 / +0.010 ns |
| WNS / WHS, fast corners | +1.553 / +0.033 ns | +1.383 / +0.012 ns | -0.170 / -0.021 ns |

Every route completes with no routing error.

Every directive meets the build floor at every corner.

The worst setup path is the SoC's SDRAM controller.

On each directive the engine adds 469 to 475 LUTs.

It also adds 166 FFs and two DSPs.

Against the thirteenth record the gate refused this route.

LUTs grew by 692, over the 500 tolerance.

DSPs grew by two, over a tolerance of 0.

The [maintainer decision of 2026-11-06](https://github.com/kebag-logic/milan-fpga/issues/843#issuecomment-6689115541) accepts that growth.

The gate's fourteenth record holds this route.

Against it, `check` and `check-baseline` exit 0.

The standalone records stay #845's.

Their top, `KL_pp_shadow`, holds no gPTP logic.
Issue #851 adopts processor pin `044cb25f`.

It is the merge commit of processor PR #215.

That PR carries processor issue #214.

Its tree is the reviewed head `7feeccea`'s.

It lands on dev `0a75aa77`, which carries #843's FPGA-gPTP `1616fc8f`.

| Processor issue | Merged PR | Parent-visible result |
|---|---|---|
| #214, one vector per value per MRPDU | #215, merge commit `044cb25f` | Each MRPDU the port sends carries each attribute value at most once: every MSRP Domain, Talker Advertise, Talker Failed and Listener value, and every MVRP VID. IEEE 802.1Q-2022 10.7.7 keeps one Applicant per value, and a value inside two VectorAttributes of one MRPDU is two events for its state machine (10.7.5.13 c), 10.8.2.10.1). Before, a value handed over twice in one transmission window went out twice: the Domain after a received LeaveAll with a `periodic!` in the window, and MVRP VID 2 after boot |

The encoder now holds one pending entry per value.

| Value | Identity in the pending table |
|---|---|
| Talker Advertise, Talker Failed, Listener | the AttributeType and the StreamID, FirstValue's first eight octets (802.1Q-2022 35.2.2.8.1 a), 35.2.2.8.2). MSRP allows no FirstValue change for an existing StreamID (35.2.2.8), so a second Talker value of one StreamID carries the newer FirstValue |
| Domain | the whole value: SRclassID, SRclassPriority, SRclassVID (35.2.2.9.1) |
| MVRP VID | the VID (11.2.3.1.7) |

A second message rewrites that entry in place.

The entry keeps its place, so push order stands.

| Pending | Pushed | The MRPDU carries | Clause |
|---|---|---|---|
| any | New or Lv | the pushed message | a new declaration or a withdrawal (802.1Q-2022 Table 10-3: New!, Lv!) |
| New | JoinIn or JoinMt | New | only New gives the peer's Registrar its new indication (10.7.6.12) |
| JoinIn, JoinMt, In, Mt or Lv | JoinIn or JoinMt | the pushed message | sJ with the newer Registrar reading (10.7.6.3) |
| New, JoinIn, JoinMt or Lv | In or Mt | the pending message | an s carries only the Registrar state (10.7.6.5) |
| In or Mt | In or Mt | the pushed message | the newer Registrar reading (10.7.6.5) |

In one window, `periodic!` and LeaveAll re-joins send one join.

The encoder searches its table before it takes a push.

| Case, shipping image (`N_STREAM_IN_P` = `N_STREAM_OUT_P` = 2) | Result |
|---|---|
| A push while its application holds pending entries | waits one clock per pending entry while the table is searched through its own read port, then rewrites the matching entry or appends. Every producer already holds its push until it is taken |
| A Domain re-join handed over on a `tx!` clock, at most two Domain entries pending | rides that MRPDU: the drain starts five clocks after the `tx!` (processor docs 10, Section 3) |
| The same re-join with a third Domain entry pending | rides the next MRPDU, one joinTime later: 200 ms by default (Milan v1.2 4.2.7.1.1, Table 4.3) |
| A push that a drain start overtakes | rides the next MRPDU, as before |
| A full table | holds every push until it drains, as before |

The top's ports and parameters are unchanged.

`KL_pp_shadow` and `milan_datapath` are unchanged.

Only `KL_srp_encoder.sv` changes in processor HDL.

`ucode.hex` and `ltn_rom.hex` are unchanged; both digests match the `92100657` rows.

The `milan_dp` crflic leg grades the rule on the wire.

No DUT MRPDU may carry one value twice.

That holds for MSRP and for MVRP.

A planted encoder that never merges fails it, in `make -C tb/verilator/milan_dp crflic-mutants`.

The shipping route was measured at lane commit `e44a4d20`.

That commit merges dev `0a75aa77`.

It is the first image with all four lab fixes.

Later commits change no synthesis input.

It ran the recipe's three directives, one at a time.

| Recipe | Value |
|---|---|
| Configuration | `configs/endstation_ax7101_1x1_tdm8.yaml`, `N_STREAM_IN_P` 2, `N_STREAM_OUT_P` 2 |
| Directives | synthesis AreaOptimized_high, opt ExploreArea; three placement directives from one synthesis checkpoint |
| Tool | Vivado 2026.1, `synth.maxThreads` 1, `general.maxThreads` 32 |

| Directive | WNS / WHS, worst corner | LUT | FF | Slice | Free |
|---|---|---:|---:|---:|---:|
| AltSpreadLogic_high, selected | +0.210 / +0.036 ns | 53,428 | 54,837 | 15,829 | 21 |
| ExtraPostPlacementOpt | +0.112 / +0.036 ns | 53,383 | 54,837 | 15,848 | 2 |
| ExtraTimingOpt | +0.018 / +0.036 ns | 53,402 | 54,838 | 15,829 | 21 |

Every route completes with no routing error.

The best directive fits.

It meets the [build floor](../integration/BUILDING.md#5-gates-before-a-build-is-good) at every corner.

ExtraTimingOpt misses the WNS floor at its slow corners.

The [build gate](../integration/BUILDING.md#5-gates-before-a-build-is-good) builds from the selected directive.

Dev `0a75aa77` is #843's record.

From it, only this pin moves a synthesis input.

| Figure | Dev `0a75aa77`, AltSpreadLogic_high | This adoption, AltSpreadLogic_high | Change |
|---|---:|---:|---:|
| LUT | 53,221 | 53,428 | +207 |
| FF | 54,754 | 54,837 | +83 |
| Slice of 15,850 | 15,834 | 15,829 | -5 |
| RAMB36 / RAMB18 | 74 / 27 | 74 / 27 | 0 |
| DSP | 15 | 15 | 0 |
| WNS / WHS, worst corner | +0.242 / +0.012 ns | +0.210 / +0.036 ns | -0.032 / +0.024 ns |

On dev `1eb5289d` the share was +77 LUTs.

It added 134 FFs and 14 slices there.

Both of those routes selected ExtraTimingOpt.

The encoder grows by 118 LUTs and 99 FFs here.

The worst setup path lies in the processor's AECP block.

It starts at the microcode CPU.

It ends at the D3 debounce counter's reset.

It has 37 logic levels, on the 20 ns clock.

That path is outside the encoder this pin changes.

Against #843's record the resource gate passed all three endpoints.

The gate's fifteenth record re-records all three at `e44a4d20`.

So the record measures the merged tree.

Against it, `check` and `check-baseline` exit 0.

| Sub-block, not gated, against #843's record | `route-1x1` | `ooc-1x1` | `ooc-8x8` |
|---|---|---|---|
| `u_pp/u_srp/u_encoder` | +118 LUTs, +99 FFs | +78 LUTs, +75 FFs | +105 LUTs, +71 FFs |
| the wrapper | +247 LUTs, +105 FFs | +203 LUTs, +76 FFs | +184 LUTs, +80 FFs |

The [area budget](../design/AREA_BUDGET.md) gives the figures.

Issue #883 moves the processor gitlink to `801ef228`.

It fast-forwards `044cb25f` on the donor's `main`.

The FPGA-gPTP pin stays `1616fc8f`.

FPGA-gPTP PR #103 rides with the next adoption.

| Donor issue | Merged PR | Parent-visible result |
|---|---|---|
| Processor #216, MRP Applicant and MVRP LeaveAll | [218](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/218), merge commit `45f03e04` | A new declaration sends New on two `tx!` opportunities, then the Join its Registrar gives: JoinIn with it IN, JoinMt otherwise (IEEE 802.1Q-2018 Table 10-3, 10.7.6.3). Before, the Domain and each VID sent one New, and a VID sent JoinIn with its Registrar MT (#860). MVRP's LeaveAll state machine now runs with nothing declared and sends the LeaveAll-only MVRPDU (10.7.9, Table 10-5); before, MVRP fell silent once it declared nothing (#857) |
| Processor #217, ENTITY `available_index` from ADP | [219](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/pull/219), merge commit `801ef228` | READ_DESCRIPTOR(ENTITY) carries the available_index of the last ENTITY_AVAILABLE sent, 0 after ENTITY_DEPARTING (IEEE 1722.1-2021 Table 7-2, 6.2.2.15); before, the AEM image's constant 0 (#858) |

The top's ports, parameters and register map are unchanged.

`KL_pp_shadow` and `milan_datapath` are unchanged.

`ucode.hex` changes; its new ledger row is recorded.

`ltn_rom.hex` matches the `044cb25f` row.

The `milan_dp` crflic leg grades #860 and #857.

Its notify leg grades #858 against the wire.

At the old pins, both legs fail those checks.

| Leg, AX7101 1x1 | At `801ef228`, `1616fc8f` | At `044cb25f`, `1616fc8f`, the same harness |
|---|---|---|
| crflic: `[MRPAPP]`, `[MVRPLA]` | 458 checks, 0 failures | 7 failures: one New and then JoinIn for the Domain and VID 2, 185 VID JoinIns with no registration, and no MVRP LeaveAll once nothing is declared |
| notify: `[AIDX]` | 535 checks, 0 failures | 4 failures: READ_DESCRIPTOR(ENTITY) reads 0 against the wire's 31, 32, 33 and 1 |

`crflic-mutants` plants five processor arms for them.

`gsi-mutants` plants four for #858.

Each is the processor's own arm.

Since #216 one control needed both layers planted.

The #851 encoder arm alone no longer doubles a value.

Each Applicant now decides one message per `tx!`.

So the control's intake also takes every push twice.

The shipping route was measured at lane commit `a89802c8`.

Dev `46c971fa` is #854's record, measured at `7a19f62b`.

No synthesis input differs between those two commits.

| Directive | WNS / WHS, worst corner | LUT | FF | Slice | Free |
|---|---|---:|---:|---:|---:|
| ExtraPostPlacementOpt, selected | +0.334 / +0.017 ns | 53,461 | 54,971 | 15,849 | 1 |
| ExtraTimingOpt | +0.218 / +0.036 ns | 53,474 | 54,974 | 15,850 | 0 |
| AltSpreadLogic_high | +0.162 / +0.039 ns | 53,494 | 54,976 | 15,850 | 0 |

Every route completes with no routing error.

Every directive meets the build floor at every corner.

| Figure | Dev `46c971fa`, ExtraPostPlacementOpt | This adoption, ExtraPostPlacementOpt | Change |
|---|---:|---:|---:|
| LUT | 53,534 | 53,461 | -73 |
| FF | 54,850 | 54,971 | +121 |
| Slice of 15,850 | 15,820 | 15,849 | +29 |
| RAMB36 / RAMB18 | 74 / 27 | 74 / 27 | 0 |
| DSP | 15 | 15 | 0 |
| WNS / WHS, worst corner | +0.166 / +0.032 ns | +0.334 / +0.017 ns | +0.168 / -0.015 ns |

Placement leaves one slice free.

The worst setup path is the SoC's SDRAM controller.

Against #854's record the resource gate passed all three endpoints.

The gate's seventeenth record re-records all three at `a89802c8`.

Against it, `check` and `check-baseline` exit 0.

| Endpoint, against #854's record | LUT | FF |
|---|---:|---:|
| `route-1x1` | -73 | +121 |
| `ooc-1x1` | +214 | +64 |
| `ooc-8x8` | +218 | +66 |

The [area budget](../design/AREA_BUDGET.md) gives the figures.

Issue #994 moves the gPTP gitlink to `1213ac5b`.

It fast-forwards `1616fc8f` on the donor's `main`.

The processor stays at `801ef228`.

| gPTP issue | Merged PR | Parent-visible result |
|---|---|---|
| #102, the engine mutation arm at once | [103](https://github.com/Mister-M-alt/FPGA-gPTP/pull/103) | Test infrastructure only: the engine suite's mutants run concurrently. No `hdl/` or `syn/` change |
| #104, the engine builds' ccache | [105](https://github.com/Mister-M-alt/FPGA-gPTP/pull/105) | Test infrastructure only: the engine suite and its mutants compile through ccache. No `hdl/` or `syn/` change |
| #106, a new master's first Announce at once | [108](https://github.com/Mister-M-alt/FPGA-gPTP/pull/108) | The handler that takes the grandmaster role sends the first Announce and arms the 1 s cadence from it (IEEE 802.1AS-2011 Figure 10-15). Before, it armed a 2 ms beat, and an Announce at the receipt-timeout instant re-elected its grandmaster first, so the aged port's mastership never reached the wire. The role, asCapable and transmit-credit gates stay. The ROM shrinks by two words, to 1,013 of 1,024 |
| #107, each mastership on this oscillator | [108](https://github.com/Mister-M-alt/FPGA-gPTP/pull/108) | Taking the role always writes rate 0, so the time base runs on its LocalClock (IEEE 802.1AS-2020 10.1.2.1, 10.2.4.14). Before, the write applied only during a slew, so a mastership kept the slave's last trim, which a phase transient can wind to the +200 ppm rail. scaledLastGmFreqChange is the negated slave estimate, 0 when no slave rate was written since reset or the last mastership (10.2.8.2.1 l), 11.4.4.3.9) |

No engine port or parameter changes.

No top-level port, parameter or register changes.

The generator's options are unchanged, so the builder is too.

`gptp_ucode.hex` changes; its new ledger row matches the donor's tracked image.

The donor's reviewed head `331e27de` has the merged tree, `7b579e33`.

The release images were routed at lane commit `973f2f20`.

That commit is the gitlink move.

Later commits change no synthesis input.

The base is `300da99b`, whose image inputs were routed at `c2b2ba1a`.

Both use the release recipe: the split image, one interface.

Directives run in the recipe's order.

An image meeting the floor on the first directive ships.

Otherwise all three are routed.

The best worst-corner WNS ships (#818).

At 1x1 the first missed, as on the base.

So all three were routed there.

| Image, directive | WNS / WHS, worst corner | LUT | FF | Slice | BRAM tiles | DSP |
|---|---|---:|---:|---:|---:|---:|
| 8x8/1if base, ExtraPostPlacementOpt | +0.105 / +0.036 ns | 46,621 | 53,338 | 15,570 | 98.5 | 13 |
| 8x8/1if, ExtraPostPlacementOpt, selected | +0.066 / +0.036 ns | 46,246 | 53,381 | 15,622 | 98.5 | 13 |
| 1x1/1if base, ExtraTimingOpt | +0.384 / +0.036 ns | 32,680 | 42,805 | 14,297 | 80.5 | 13 |
| 1x1/1if, ExtraPostPlacementOpt, misses the floor | +0.007 / +0.036 ns | 32,555 | 42,803 | 13,598 | 80.5 | 13 |
| 1x1/1if, ExtraTimingOpt, selected | +0.170 / +0.024 ns | 32,639 | 42,805 | 14,147 | 80.5 | 13 |
| 1x1/1if, AltSpreadLogic_high | +0.072 / +0.024 ns | 32,633 | 42,803 | 14,142 | 80.5 | 13 |

Every route completes with no routing error.

No route has a failing endpoint.

Each selected image meets the build floor at every corner.

The 8x8/1if image is 375 LUTs smaller.

It has 43 more FFs and 52 more slices.

The 1x1/1if image is 41 LUTs smaller.

It has equal FFs and 150 fewer slices.

BRAM and DSP are equal at both shapes.

The donor measured +455 LUTs at 8x8/1if.

Its base was an older parent.

The [owner accepted that growth](https://github.com/Mister-M-alt/FPGA-gPTP/pull/108#issuecomment-7121892317) as a recorded exception.

On this base the growth does not appear.

The 8x8 worst setup path is `KL_mbx` read data.

At 1x1 it ends at the SoC's UART FIFO.

Its worst hold path is in `chan_map_render`.

None is in the gPTP plane.

The [`gptp_shadow` suite](../../tb/verilator/gptp_shadow/README.md) grades both changes on the platform.

It runs the real engine, PHC and slice transport.

Phase 19 takes four masterships from slaves at +-100 ppm.

Each runs at rate 0 and steps no phase.

The real counter then advances exactly 8 ns a clock.

Phase 20 sends an Announce in the deadline's own millisecond.

The master Announce's last beat precedes its re-election clock.

Phase 21 withholds the transmit credit at the instant.

The ticket reserve withholds it, with the plane unsealed.

The seal withholds it too, behind its fence.

The withheld Announce leaves one announce interval later.

Its campaign plants four defects; each fails by name.

Two are the donor defects; one drops the credit gate.

The fourth stalls the harness lane across the race.

[Issue #997](https://github.com/kebag-logic/milan-fpga/issues/997) tracks a takeover anomaly the donor review found.

A -100 ppm takeover left two GET_COUNTERS windows unanswered.

It reproduces at both pins.

This adoption did not cause it.

Issue #1013 moves the gPTP gitlink to `3ce71b76`.

It fast-forwards `1213ac5b` on the donor's `main`.

The processor stays at `801ef228`.

| gPTP issue | Merged PR | Parent-visible result |
|---|---|---|
| #109, a negative link delay is a good exchange | [110](https://github.com/Mister-M-alt/FPGA-gPTP/pull/110) | A negative computed link delay of any magnitude keeps asCapable (802.1AS-2011 11.2.2 b) and Figure 11-8 clear it only above 800 ns; Milan v1.2 4.2.6.2.7 sets a minimum tolerance). Before, a delay below -80 ns lost it. The Sync path uses the delay signed (802.1AS-2011 11.2.13.2.1 f)), floored at -800 ns, and publishes that value. 801 ns still clears asCapable. The ROM is word-neutral, 1,013 of 1,024. `NPD_LO_C` is retired |

No engine port or parameter changes.

No top-level port, parameter or register changes.

The generator's options are unchanged, so the builder is too.

`gptp_ucode.hex` changes; its new ledger row matches the donor's image.

The donor's next merge, PR 112, is not adopted.

It changes only the engine's test runner.

Its two Python files exceed two of this tree's ratchets.

A later pin adopts it, once they fit.

The public bank's clamp to 0 is unchanged.

The published and used delays differ by design.

`gptp_plane` grades the engine's signed word to the nanosecond.

Its `link_delay.py` plants eight defects; each fails by name.

`gptp_shadow` phase 22 grades the real transport.

Its campaign plants the clamp's removal, which fails by name.

The `milan_dp` gPTP legs grade the CSR and GET_AVB_INFO.

The release images were routed at the merge `d0483d08`.

Its gPTP gitlink was `3009f9a2`, PR 112's merge.

Its `hdl/` and `syn/` trees equal `3ce71b76`'s.

So the routes stand for this pin.

Its base is `dev-soft-core` at `c34e7d8b`, routed alike.

Both use the release recipe: the split image, one interface.

The head and base differ only in ROM contents.

| Image, directive | WNS / WHS, worst corner | LUT | FF | Slice | RAMB36 / tiles | DSP |
|---|---|---:|---:|---:|---:|---:|
| 1x1/1if base, ExtraPostPlacementOpt | +0.178 / +0.021 ns | 32,582 | 42,803 | 13,590 | 63 / 80.5 | 13 |
| 1x1/1if, ExtraPostPlacementOpt, selected | +0.178 / +0.021 ns | 32,582 | 42,803 | 13,590 | 63 / 80.5 | 13 |
| 8x8/1if base, ExtraPostPlacementOpt, misses the floor | +0.008 / +0.036 ns | 45,920 | 53,383 | 15,603 | 82 / 98.5 | 13 |
| 8x8/1if base, ExtraTimingOpt | +0.283 / +0.036 ns | 45,810 | 53,378 | 15,600 | 82 / 98.5 | 13 |
| 8x8/1if, ExtraPostPlacementOpt, misses the floor | +0.008 / +0.036 ns | 45,920 | 53,383 | 15,603 | 82 / 98.5 | 13 |
| 8x8/1if, ExtraTimingOpt, selected | +0.283 / +0.036 ns | 45,810 | 53,378 | 15,600 | 82 / 98.5 | 13 |
| 8x8/1if, AltSpreadLogic_high, no base pair | +0.146 / +0.036 ns | 45,814 | 53,381 | 15,594 | 82 / 98.5 | 13 |

Three routes have a base pair at the same directive.

Each equals its pair in every figure.

The head's AltSpreadLogic_high route has no base pair.

At 8x8 the first directive misses, as on the base.

So all three were routed, and ExtraTimingOpt ships (#818).

Each selected image meets the build floor at every corner.

No route has a failing endpoint or routing error.

Every image passes the split image identity gate.

PR #1036 moves the gPTP gitlink to `da2c4146`.

It fast-forwards `3ce71b76` on the donor's `main`.

It adopts PRs 112, 114 and 115 on the way.

`da2c4146` merges PR 117, the fix for [FPGA-gPTP #116](https://github.com/Mister-M-alt/FPGA-gPTP/issues/116).

Its tree equals the reviewed head `e03e02e1`'s.

The processor stays at `801ef228`.

| gPTP change | Merged PR or commit | Parent-visible result |
|---|---|---|
| The engine suite's four passes run at once | [112](https://github.com/Mister-M-alt/FPGA-gPTP/pull/112) | None. The engine's test runner only |
| The runner fits the test ratchets (gPTP #113) | [114](https://github.com/Mister-M-alt/FPGA-gPTP/pull/114) | None. Its test moves to `tb/`, and its functions are documented |
| Bench names leave the donor's documents | [115](https://github.com/Mister-M-alt/FPGA-gPTP/pull/115) | None. Documents only |
| #116, a 67- or 68-octet Announce holds the Announce context | [117](https://github.com/Mister-M-alt/FPGA-gPTP/pull/117): `f368ca7`, `ec22901`, `e5684935`; round 2 `0386fcf` to `e03e02e1`, tests and comments only | Every captured frame's end arms the context's release. Before, such an Announce reserved the context, and the parser refused it. No event followed, so nothing released it. Every later Announce was dropped until reset, so BMCA never adopted a better master (802.1AS-2011 10.3.10.2.1, 10.3.11) |

Only `gptp-processor/hdl/top/KL_gptp_engine.sv` changes in `hdl/`.

Its release condition loses one term; the rest is comments.

`syn/` is unchanged.

No engine port or parameter changes.

No top-level port, parameter or register changes.

The generator's options are unchanged, so the builder is too.

`gptp_ucode.hex` is unchanged.

Its new ledger row repeats `3ce71b76`'s digest.

The ingress tap drops one-octet frames.
This covers the exception tracked in [gPTP #118](https://github.com/Mister-M-alt/FPGA-gPTP/issues/118).

At `3ce71b76`, 104 cases lost subsequent Announce frames.
Each contained a 67- or 68-octet Announce.

All 104 now pass.
The other 104 continue to pass.

The ROM ledger records current and earlier pins.

The boundary diagram follows the current pin.

OOC synthesis requires ledger rows for the pin of record.
Rows must match that exact pin.

The parent wrapper's parameter bindings match the documented inventory.

Run the inventory checker from the parent checkout:

```sh
python3 protocol-processor/scripts/check-integrator-params.py
```

The [datapath suite](../../tb/verilator/milan_dp/README.md#the-508-get_stream_info-seam-the-gsi-section-of-obj_notify) records notification coverage.

`traffic_queues.sv` is one representative consumer.

Other consumers exist throughout root RTL.

The pin checker reads Git index entries.

It does not trust checked-out heads.

Issue #665 adopts stack pin `715589c1`.

| Stack PR | Parent-visible result |
|---|---|
| [19](https://github.com/kebag-logic/tsn-c-stack/pull/19) | ADP discovery rejects frames shorter than 82 bytes, unsupported versions and control-data lengths other than 56 |
| [20](https://github.com/kebag-logic/tsn-c-stack/pull/20) | Standalone entity generation; the parent retains its existing descriptor generator |
| [25](https://github.com/kebag-logic/tsn-c-stack/pull/25) | Valid talker destinations declare after a fresh probe or with a registered Listener |
| [29](https://github.com/kebag-logic/tsn-c-stack/pull/29) (issue 27) | `wire_put_be` packs its value in two 32-bit halves, so the split platform calls no `__lshrdi3` |
| [30](https://github.com/kebag-logic/tsn-c-stack/pull/30) | The stack's one-line message rule exempts the merge of 29; no source change |
| [28](https://github.com/kebag-logic/tsn-c-stack/pull/28) (issue 26) | A command behind the full owed set is declined, not dropped; the ACMP adapter keeps it and offers it again after an accepting poll |
| [33](https://github.com/kebag-logic/tsn-c-stack/pull/33) (issue 31) | The owed-release mask is sized from `ACMP_MAX_SINKS`; one word at the firmware's 16 sinks |
| [34](https://github.com/kebag-logic/tsn-c-stack/pull/34) (issue 32) | Each ACMP entry walks only the sinks it changed |
| [36](https://github.com/kebag-logic/tsn-c-stack/pull/36) | ADP's grandmaster-change tests prove a fresh draw in WAITING; tests and documents only, no source change |

Issue #1013 adopts stack pin `a795471c`.

| Stack PR | Parent-visible result |
|---|---|
| [38](https://github.com/kebag-logic/tsn-c-stack/pull/38) (issue 37) | An ENTITY_DISCOVER whose control_data_length is above 56 is read by its first 56 octets after entity_id (IEEE 1722.1-2021 6.2.2.6 and 6.2.7.1.3; Milan v1.2 5.6.3.1). Below 56 it is discarded and counted, as before |

Only `src/adp.c` changes, by one comparison.

The `adp` channel keeps frames of at most 128 octets.

Parent tests accept 57 to 2047.

They refuse 0 and 55.

Parent adapter tests exercise every ADP refusal and valid discovery.

Issue #970 adopts stack pin `c3bff8f3`, the merge of PR #40.

| Stack PR | Parent-visible result |
|---|---|
| [40](https://github.com/kebag-logic/tsn-c-stack/pull/40) (issue 39) | ADP takes one fresh clock sample at each transition out of DOWN: the startup draw and each qualified LINK_UP (Milan v1.2 5.6.3.5.2, 5.6.3.5.3), none at a duplicate or disabled LINK_UP. The seed sums the MAC address and the sample (IEEE 1722.1-2021 6.2.4.2.2) and mixes in the entity ID, the interface and the earlier state. The parent's seed port returns the platform's microsecond clock. |

The mailbox publishes the stack declaration predicate as `DA_GATE`.

Issue #977 moves the pin to `5a07d9b7`.

| Stack PR | Parent-visible result |
|---|---|
| [41](https://github.com/kebag-logic/tsn-c-stack/pull/41), merged as `5a07d9b7` (#977) | An entry's completion walks only its marked sinks, loading each mark word once, and builds the saved binding record and the reported view only where a sink's own fields changed; the calls, their order and their arguments are unchanged (ACMP-13). Tests hold each field of the record's comparison, sink 32's publication and admission, and the view's STREAMING_WAIT |

That commit merges tsn-c-stack PR #41 into `main`.

Its tree is that of branch `977-settle` `0f72ca69`.

The branch held two commits on `main` `a795471c`.

It then merged `main` `c3bff8f3`, PR 40's merge.

Two commits after that added tests only.

Its cut shortens ACMP's completion of each sink.

It adds margin under the [8x8/1if load ceiling](https://github.com/kebag-logic/milan-fpga/issues/977#issuecomment-7213594113).

The next pin is `d53dc07e`, `main` after PR 64's merge.

| Stack PR | Parent-visible result |
|---|---|
| [48](https://github.com/kebag-logic/tsn-c-stack/pull/48) | After a link loss MAAP probes the range it held again, instead of drawing a new one (IEEE 1722-2016 Table B.7). A conflict, a release or a new begin forgets that range |
| [49](https://github.com/kebag-logic/tsn-c-stack/pull/49) | ADP gains `adp_enable_after_link_up`. The parent does not call it |
| [50](https://github.com/kebag-logic/tsn-c-stack/pull/50) | ACMP calls its persist port before it offers a BIND_RX or UNBIND_RX response (Milan v1.2 5.5.3.5.3) |
| [60](https://github.com/kebag-logic/tsn-c-stack/pull/60), [62](https://github.com/kebag-logic/tsn-c-stack/pull/62) | ACMP compares a saved binding record only for a sink whose binding an entry can have changed. The persist calls stay the same |
| [64](https://github.com/kebag-logic/tsn-c-stack/pull/64) | One call serves at most two due ACMP timers of an interface, the longest overdue first (ACMP-15). The others follow in the next passes. A probe that finds all eight owed frames taken is held until one leaves, and no longer dropped; the one that waited longest goes first. The counter `probes_lost` is gone |
| [66](https://github.com/kebag-logic/tsn-c-stack/pull/66) | MAAP takes a PDU from the all-zero source address as a peer's (IEEE 1722-2016 B.3.6.4). Before, it discarded it |

PRs 44, 45, 57 and 58 change no core source.

A binding counts as saved when the persist port returns.

The parent's port only marks the record.
The store writes it later.

Issue #1012 tracks that departure.

Issue #1105 moves the gPTP gitlink to `20a12f58`.

It fast-forwards `da2c4146` on the donor's `main`.

`20a12f58` merges PRs #121, #123 and #124 for [FPGA-gPTP #120](https://github.com/Mister-M-alt/FPGA-gPTP/issues/120).

PR #124 keeps the donor within this repository's docs gates.

PR #119 adds a development note to the donor's README.

The processor stays at `801ef228`.

| gPTP issue | Merged PR | Parent-visible result |
|---|---|---|
| #120, a link delay below -150 ns clears asCapable | [#121](https://github.com/Mister-M-alt/FPGA-gPTP/pull/121), [#123](https://github.com/Mister-M-alt/FPGA-gPTP/pull/123) and [#124](https://github.com/Mister-M-alt/FPGA-gPTP/pull/124) | A computed link delay below -150 ns is a bad exchange: asCapable clears at that exchange, its Follow_Up is not used, and two good exchanges requalify the port. Milan v1.2 4.2.6.2.7 requires -80 to 0 ns to keep asCapable, so the lower bound leaves 70 ns of margin. It supersedes #109's rule that a negative delay of any magnitude is good. The engine's word stays floored at -800 ns, and the public bank still reads 0 |

Only `gptp-processor/hdl/ucode/gen_gptp_ucode.py` changes in `hdl/`.

Its verdict gains a four-word lower test.

No engine port or parameter changes.

No top-level port, parameter or register changes.

The generator's options are unchanged, so the builder is too.

`gptp_ucode.hex` changes; its new ledger row matches the donor's image.

`gptp_plane` phase 6 grades -150 ns kept and -151 ns cleared.

`gptp_shadow` phase 22 and the `milan_dp` leg grade the public faces.

The next move takes the gPTP gitlink to `488cca09`.

It fast-forwards `20a12f58` on the donor's `main`.

`488cca09` merges PRs #125 and #127.

PR #125 adds the donor's `make parent-idiom`, for developers only.

| gPTP issue | Merged PR | Parent-visible result |
|---|---|---|
| #126, a neighbor's clock step cleared asCapable | [#127](https://github.com/Mister-M-alt/FPGA-gPTP/pull/127) | A measured neighborRateRatio more than 488 ppm from 1 is refused: two sound clocks and this clock's trim stay within 400 ppm. That is the engine's policy, not the standard's. The exchange counts as a lost response, the last good ratio and delay stay, and asCapable stands. A ratio that stays outside clears asCapable at the fifth exchange. At equal rates a step below about 0.49 ms per second of window passes unseen; a rate difference moves that figure. A step near a multiple of 2^34 ns passes too. First contact, a step of our own clock and a stale window skip the test |

`gen_gptp_ucode.py` changes; `KL_gptp_ucpu.sv` changes one comment.

No engine port or parameter changes.

No top-level port, parameter or register changes.

`gptp_ucode.hex` changes; its new ledger row matches the donor's image.

The donor's engine suite grades it, with nine planted defects.

A rate window kept across our step loses one answer.

`gptp_plane`'s step bench has a new case for that.

`milan_dp`'s peer keeps a steady clock for its bad delays.

A new case there steps that clock.

## Initialize safely

Firmware and root gates use these five submodules.

```sh
git submodule update --init \
  third_party/verilog-axis \
  protocol-processor \
  gptp-processor \
  third_party/lwSRP \
  third_party/tsn-c-stack
```

lwSRP uses the HTTPS URL recorded in `.gitmodules`.
The repository is public; anonymous HTTPS fetch needs no credentials.

The pin is lwSRP `main` `e27b34c9`.

It is the squash merge of lwSRP PR #22.

It holds PR #12, #15, #18 and #21.

Its compiled sources match the earlier pin `73007b48`.

The merge adds comments and an unbuilt restore arm.

The [SRP adapter](../../sw/firmware/ctrl/srp/README.md) documents compilation and ownership.

lwSRP is licensed under Apache-2.0.
Its pinned `LICENSE` and `NOTICE` retain dependency terms.

tsn-c-stack uses HTTPS and needs no credentials.

The pin is tsn-c-stack `main` `d53dc07e`, PR 64's merge.

The previous pin, `5a07d9b7`, PR 41's merge on `main`, is its ancestor.

The current pin includes #19's `src/adp.c` discovery refusals.

PR 38 relaxes #19's length refusal above 56 octets.

It holds the ADP, ACMP and MAAP cores.

The [control firmware](../../sw/firmware/ctrl/README.md) uses its public headers.

tsn-c-stack is licensed under [MIT](https://github.com/kebag-logic/tsn-c-stack/blob/d53dc07ef606bc7216c19cbc52f3db12808ed465/LICENSE).

The unused external import uses SSH.

Initialize it only when needed.

```sh
git submodule update --init external
```

Compare every populated checkout revision.

```sh
git submodule status --recursive
```

- A leading space confirms the recorded revision.
- A leading dash means uninitialized content.
- A leading plus means revision mismatch.
- A leading `U` means unresolved content.

Revision agreement does not prove cleanliness.

```sh
git submodule foreach --quiet --recursive 'git status --short'
```

The cleanliness command must print nothing.

## Respect ownership

- Change donor behavior inside its repository.
- Land donor tests before changing pins.
- Move pins only after donor evidence.
- Run root integration after every pin.
- Root tests never replace donor suites.
- Root wrappers own adaptation logic.
- Root documentation owns integration behavior.

| Repository | Donor gate | Root gate |
|---|---|---|
| `protocol-processor` | `protocol-processor/scripts/run_suites.sh` | `make -C tb/verilator/pp_shadow` |
| `gptp-processor` | `make -C gptp-processor` | `make -C tb/verilator/gptp_shadow` |
| `third_party/verilog-axis` | Upstream evidence | `make -C tb/verilator/queues` |
| `third_party/lwSRP` | cgreen and behave | `python3 sw/firmware/ctrl/test/test_ctrl_firmware.py --require-rv32 --self-test --jobs 4` |
| `third_party/tsn-c-stack` | [Quality workflow](https://github.com/kebag-logic/tsn-c-stack/blob/d53dc07ef606bc7216c19cbc52f3db12808ed465/.github/workflows/quality.yml) | `python3 sw/firmware/ctrl/test/test_ctrl_firmware.py --require-rv32 --self-test --jobs 4` |
| `external` | Upstream evidence | Not applicable; no active product consumer |

## Known documentation conflicts

The reviewed gPTP guides match root ownership.

The pinned engine exports `phc_slew_active_o` for policy correction.

The parent carries it to the CRF servo (#545).

Window overlap preserves lock until measured correction completes.

- [Manager guide](https://github.com/Mister-M-alt/FPGA-gPTP/blob/488cca09541604d1f6420e868c34625e8a8ac73f/docs/MANAGER.md)
- [Integration guide](https://github.com/Mister-M-alt/FPGA-gPTP/blob/488cca09541604d1f6420e868c34625e8a8ac73f/docs/INTEGRATION.md)
- [HDL guide](https://github.com/Mister-M-alt/FPGA-gPTP/blob/488cca09541604d1f6420e868c34625e8a8ac73f/docs/HDL_DEVELOPER.md)
- [Test guide](https://github.com/Mister-M-alt/FPGA-gPTP/blob/488cca09541604d1f6420e868c34625e8a8ac73f/docs/TEST_DEVELOPER.md)

Processor PR 156 resolves both former RX-interface contradictions.

The current guide describes byte-wide RX without a ready input.

Its historical word-stream contract remains linked from the donor documentation.

The integrator supplies complete, FCS-good frames.

Root RTL remains the authority for parent runtime wiring.

Historical audit exceptions remain open disclosures.
PR13/PR6 branch continuity is UNKNOWN.

PR13/PR9 retain the negative-merge baseline.
Parent integration does not clear these donor audit findings.
