# Verilator verification harnesses

Runnable, self-checking [Verilator](https://verilator.org) harnesses for the
Milan TSN NIC, with one manual measurement exception described below.
The directory listing defines the inventory; prose counts become stale.

The basic harnesses require `verilator >= 5.050` (the CI pin), a C++17
compiler and the three submodules the suites read, initialised in one
command: `git submodule update --init third_party/verilog-axis protocol-processor gptp-processor`.
Some suites also require Yosys, sv2v or the pinned packet generator.
No Xilinx tools are needed, because the suites target the pure-RTL blocks (no
XPM/DSP primitives are instantiated). Which suite reads which is in
[Section 0 of `docs/testing/TESTING.md`](../../docs/testing/TESTING.md#0-prerequisites),
and it is not a Makefile grep: `pp_shadow` takes its whole source list from
`milan_dp`, so it reads both processor submodules without naming either.

Each exits `0` on pass and nonzero on failure. `scripts/run_all_suites.sh`
runs every default suite. The separate `--physical-gptp` selection runs
`milan_dp_gptp`, preserving its physical clocks and longer deadline.
The `rtl` workflow shards the default suites; its physical job runs nightly
and on manual dispatch. The `docs` workflow owns docs, matrix and builder gates.
See [`docs/testing/TESTING.md`](../../docs/testing/TESTING.md) for verdict handling.

Ethernet gPTP TX flags have independent root assertions (#422).
`gptp_plane` checks every emitted Sync, Follow_Up and Pdelay_Req.
`gptp_shadow` requires and checks all five Ethernet message types.
The two product-on `milan_dp` harnesses check every captured type.
Both require all five types after peer Announce expires.
Peer Pdelay answers continue through that transition.
The option-off NxN harness has no gPTP transmitter.
`tsn_fuzz` grades every emitted flag word against both oracles:
the pinned generator model and separately written root literals.
Its complete TX log survives campaign resets.
RX flag variants retain dispatch and pairing checks.
Malformed framing, identity, domain and sequence controls remain active.

Authority: Milan v1.2 4.2.6; IEEE 802.1AS-2011 with Cor1/Cor2,
11.4.1 through 11.4.2.3 and Table 11-4.
Sync and Pdelay_Resp transmit `0x0200`.
Follow_Up, Pdelay_Req and Pdelay_Resp_Follow_Up transmit `0x0000`.
Announce uses a separate flag table.
Reserved bits and twoStepFlag remain ignored on reception.

| Harness | DUT | What it proves | Run |
|---------|-----|----------------|-----|
| [`cbs/`](cbs) | `credit_based_shaper.sv` | 802.1Qav credit math (runtime config): bit-exact vs a cycle-accurate fixed-point replica, bounded vs an ideal continuous model, and the accrual/drain/reset/recovery, strict-priority bypass, back-pressure accrual and live-reconfig behaviours (87 k checks). | `cd cbs && make` |
| [`shaper_core/`](shaper_core) | `traffic_shaping_core.sv` | Multi-queue arbiter (`REQ-VER-02`): grant exclusivity, tlast-held grants, 802.1Q order (the higher queue index wins -- all 15 pairs), unshaped bypass, credit depletion -- vs an independent arbiter model. Plus **FQTSS** (802.1Q-2018 clause 34): Section 34.3.1 bandwidth availability over the package slope tables, and the MEASURED port share between a shaped SR class and unshaped best effort, its non-vacuity twin with CBS off, and gPTP's worst service gap under a saturating class A (1.5 M checks). | `cd shaper_core && make` |
| [`cls/`](cls) | `traffic_class_map.sv` | 802.1Q classification (`REQ-VER-03`): PCP→regen→TC→queue, untagged default priority, legacy EtherType fallback, reserved-DMAC validation of the gPTP fast path (`REQ-CLS-07`, with its spoof negatives), and the **DMAC-keyed control fast path** (`REQ-CLS-10`): the whole q2 protocol table, the gPTP/MSRP split at the shared `01-80-C2-00-00-0E`, AECP on the unicast arm, and four negatives — a tagged `0x22F0` still on the SR classes, an address with no table row (including the Bridge Group Address RSTP will use), a forged `0x22F0` to a foreign multicast, and `CLS_CTRL[2]=0` restoring VERSION `0x0011`. All vs a reference over 200 k random configs × 9 destination MACs. | `cd cls && make` |
| [`ptp/`](ptp) | `timestamp_counter.sv` | PTP hardware clock: nominal rate, adjfine (fractional carry), settime, adjtime, gettime snapshot, disable — vs a 128-bit accumulator model (201 k checks). | `cd ptp && make` |
| [`ptp_sync/`](ptp_sync) | `ptp_csr_sync.sv` | CSR↔PHC CDC: settime/adjtime command-pulse ↔ payload alignment, one pulse per command, rate-config passthrough, gettime snapshot return path. | `cd ptp_sync && make` |
| [`gptp_tsu/`](gptp_tsu/README.md) | `KL_gptp_tsu.sv` beside `KL_gptp_txret.sv` and `KL_gptp_gmii_launch.sv` | The gPTP timestamp unit for a gPTP in firmware (#884): each time equal to the fabric plane's, to the nanosecond, at GMII and MII, and inside the plane's error limits against the true time, also near a reset; 57 planted defects. | `cd gptp_tsu && make` |
| [`ptp_ts/`](ptp_ts) | `ptp_ts_top.sv`, then `axis_mux_rr_2in_1out.sv` with its bound SVA checker (`tb/common/sva/`) at TDATA_WIDTH 8 and 64 | The timestamp record pipeline's interference suite, then the round-robin mux on its own: an independent scoreboard, 21 non-vacuity witness pairs graded against the harness's port counts (15 equality checks, 2 floors, 4 presence checks), and a detection campaign in which every property fails on a defect written against it ([assertion guide](../../docs/testing/ASSERTIONS.md)). | `cd ptp_ts && make` |
| [`clkvalid/`](clkvalid) | `KL_ptp_clock_validity.sv` | The AVTP **`tu`** verdict every talker stamps. Product mode consumes the fabric owner's sync/asCapable/GM publication, detects discontinuity and applies the Milan holdover; verification-only option OFF is ownerless, holds `tu=1`, reports sync/asCapable zero and ignores every retired write. `CLKV_TUCNT` counts Milan Table 5.4 observation intervals. Both compressed behavioural timing and the shipping divider are covered. | `cd clkvalid && make` |
| [`clock_hold/`](clock_hold/README.md) | `KL_media_clock_hold.sv` with both clock meters, the servo, the render queue and `KL_ptp_clock_validity.sv` | What a listener's audio clock and sound do while the talker's PTP time and ours differ (#1335): nineteen rows, each for a followed AAF and a followed CRF stream. `make mutants` proves the checks. |
| [`csr/`](csr) | `milan_csr.sv` | AXI4-Lite CSR: reset values, RO/RW/W1C, IRQ mask+event, hardware-set-beats-W1C, PTP command strobes + TOD-valid snapshot, stats snapshot, output wiring (check count printed at run time). | `cd csr && make` |
| [`csr_page/`](csr_page/README.md) | `milan_csr.sv` and its child modules | The [register page](../../docs/reference/REGISTER_MAP.md) against the compiled block: every reset value and every X, bit by bit, in both control placements, every read table, and planted defects that a reader of the RTL text gets wrong. | `cd csr_page && make` |
| [`adp_tx/`](adp_tx) | `adp_tx_arbiter.sv` | 2-input AXIS packet arbiter of every TX-trunk merge: no frame interleave, per-source in-order byte-exact delivery, back-pressure integrity, lock supervision, and strict priority at both values of `HI_SRC_P` (#1106: the higher source wins every contested boundary, a frame in flight is never cut, the lower source keeps its bound under 75% load, a higher run behind the IFG gasket holds the lower source off for its length); `sim_trunk.cpp` grades the gPTP and control bounds on the trunk from `ctl_tx_mux` down, the control lane's frame FIFO and gasket between, cascaded as the product ranks them (`trunk_wrap.sv`), at 1 Gb/s and 100 Mb/s, against a MAC with ten frame slots and 513 beats of payload behind the MAC's lower-frame gate (#1118), with every watchdog graded quiet, an adversary that releases class A as the gate opens, both shapes' class A bursts behind a maximum lower frame, and the longest an MRPDU and another channel's record wait from commit to last octet, each held to its `T_egress` (#1121); `sim_fifo.cpp` grades the frame FIFO, `KL_ctl_tx_fifo`, alone, `sim_gate.cpp` the gate, `KL_mac_tx_gate.sv`, and `sim_torn.cpp` a gPTP frame torn as the guard's reset starts, on both MAC paths (`torn_wrap.sv`, #1137); `mutants.py` restores round robin and sixty other defects, each refused by name in every harness that grades it. | `cd adp_tx && make` |
| [`classifier/`](classifier) | `traffic_classifier.sv` | Full classifier after the `xpm_fifo_axis`→`axis_fifo` (Forencich) swap — proves it now Verilates; lossless in-order byte-exact passthrough, `tdest` correct+stable per frame under back-pressure, the DEI drop-eligibility sideband on `tuser[0]` (`REQ-CLS-05`, untagged negative), reserved-DMAC gating (`REQ-CLS-07`), the DMAC-keyed control fast path through the real parser (`REQ-CLS-10` — the q2 protocol table at line rate, the gPTP/MSRP split at one address, a tagged `0x22F0` staying on the SR classes, proof that `eth_type` is the **inner** type and not the TPID, and the no-row/`CLS_CTRL[2]=0` negatives) and a zero-idle line-rate burst with a stale-by-one-frame negative (`REQ-CLS-06`). Needs `third_party/verilog-axis`. | `cd classifier && make` |
| [`queues/`](queues) | `traffic_queues.sv` | Per-queue buffering after the `axis_switch` IP + `xpm_fifo_axis` → Forencich `axis_demux`/`axis_fifo`/`axis_arb_mux` swap (T1.3): per-queue `tdest` routing, grant suppression (no drain w/o grant), `queue_has_data`, byte-exact per-queue delivery (11 checks). | `cd queues && make` |
| [`tcam/`](tcam) | `tcam.sv` | Ternary CAM dest-MAC database (`REQ-MAC-02`): exact + wildcard/range match, priority among overlaps, multi-hit vector, add/remove/update entries, clean miss (19 checks). | `cd tcam && make` |
| [`rx_filter/`](rx_filter) | `rx_mac_filter.sv` | RX dest-MAC filter (`REQ-MAC-02`): TCAM whitelist/blacklist, ternary range accept, mask exclusion, cut-through byte-exact forwarding, plus the 802.3 station address filter — promisc, exact-match unicast, broadcast, allmulti, the 64-bucket multicast hash against an independent reference fold, and the precedence between all three layers. | `cd rx_filter && make` |
| [`cdc/`](cdc) | `cdc_pulse.sv` + `cdc_handshake.sv` | Open CDC primitives that replaced `xpm_cdc_*` (T1.4): across two *independent* clocks — every source pulse yields one dest pulse; each value crosses byte-exact with req/ack (16 checks). | `cd cdc && make` |
| [`mac_rmon/`](mac_rmon) | `KL_mac_rmon_events.sv` (two shapes: a MAC that checks FCS/preamble/bad-frame, and one that checks none) | The block that turns MAC-boundary facts into the `ethernet_events` pulse vector — the RMON "decorative ABI" fix. Per-frame derivation at the AXIS boundary across an asynchronous clock ratio (exactly one 1-cycle destination pulse per frame; mid-frame beats and a backpressured `tlast` count for nothing), good-vs-bad RX frames mutually exclusive, MAC error counters turned into pulses with a counter RESET (link-guard reinit) deliberately emitting none, and — the honesty half — `cap_o` tracking the parameters rather than the wish: the four MAC-internal lanes are never claimed, an unattached boundary reports cap 0 **and** stays silent, and the no-checks shape drops the three optional lanes from the mask (2 × 28 checks). | `cd mac_rmon && make` |
| [`map_query/`](map_query/README.md) | `KL_map_query.sv` | The GET_AUDIO_MAP answer face at its own ports, at four shapes, one with several pages, unequal ports and a static port each way, against a reference model on every clock: number_of_maps, every page's count and records, what makes an entry a mapping, the walk's length and a request change on the accepting edge, the map restore's hold, and random traffic; 29 planted mutants, each caught by its own check | `cd map_query && make` |
| [`map_records/`](map_records/README.md) | `KL_map_records.sv` | The saved channel maps at the module's own ports, at four shapes, one with unequal ports and a static port each way, between a record memory and an edit server: random saved sets, every defect a record can have, every way the memory can fail, when a change is written and what a change during a write does, random power cycles and a record torn by one; 85 planted mutants, each caught by its own check | `cd map_records && make` |
| [`datapath/`](datapath) | `traffic_controller_802_1q.sv` | **End-to-end** de-Xilinx'd 802.1Q TX datapath (T1.5): classifier → Forencich per-queue FIFOs → CBS shaper. VLAN frames in → byte-exact egress, PCP→queue routing (exact `tdest`), all 4 queues, strict-priority + CBS modes, burst (15 checks). | `cd datapath && make` |
| [`milan_dp/`](milan_dp) | `milan_datapath.sv` | Whole-wrapper integration: CSR identity/version, classifier programming, byte-exact memory/MAC paths, NxN routing and protocol-processor publication. The #447 render lane has its own suite directory, `milan_dp_render/`, built from this suite's exported source list and elaboration flags. The gmstep leg and its controls run in `milan_dp_gm_steps/`, through this suite's recipe. Product-on gPTP checks cover BMCA/sync/pdelay, coherent GM/parent/path publication, CLOCK_DOMAIN counters/notifications and AAF/CRF `tu`; verification-only option OFF proves zero-owner, zero-publication, write-inert fail-safe behavior. Pruned and generated NxN shapes elaborate and retain their structural-zero contracts. The gptp leg holds each TX-trunk merge input to its producer every cycle (#1106); the opt-in `trunk_rank_mutants.py` plants four rank flips and four input-bundle swaps in the CI image and needs each refused by name. | `cd milan_dp && make` |
| [`milan_dp_render/`](milan_dp_render) | `milan_datapath.sv` at the shipping AX7101 1x1 TDM8 parameters (`KL_tdm_render_master` live) | **#447, the shipping TDM8 master render lane**: the `tdm8render` leg drives a dynamic AUDIO_MAP command through the real ACMP/AECP path and decodes `tdm_bclk_o`/`tdm_fsync_o`/`tdm_dout_o` with a pin-only receiver, grading identity, slot position, padding, the render epoch over resets and bind losses, the graceful-flush frame boundary and the commit-to-pin terms at INTERNAL and under a live CRF selection; `tdm8render-multi` grades the stream-qualified epoch mask and the nonphysical in-range cluster key on a generated two-stream shape. The decoder is a dsp_a receiver (fsync sampled on the bclk rise, slot 0's MSB on the rise after the one that read it high, #452) and the leg runs a NEGATIVE-CONTROL decoder beside it on the same three pins, attributing the pulse to the rise where fsync reads low again: that reading must reproduce no injected media event and must be exactly one bit late. Its `[LAW]` phase (#643) grades the #386 render law at INTERNAL only once the aligner reports settled, on a fresh stream at each of eighteen feed phases against an observed media tick, and grades it at the render stage's own reference, the PDU end, only where it is gradable: a phase with a PDU end within the measured 9-cycle ambiguity window of a pop is reported NOT GRADABLE, neither passed nor failed, and every standing phase must be gradable, its margin a check of its own. The explicit `tdm8render-law-boundary` target scans +/-40 cycles across that boundary and prints every window's walk. A stream already running through an aligner pull-in is not graded there; that is the open design gap #647. Its default target also runs the leg-side defect arms; the full mutation campaign is the explicit `tdm8render-mutants` target, because a per-mutant rebuild does not fit a shard's wall clock. | `cd milan_dp_render && make` |
| [`milan_dp_gm_steps/`](milan_dp_gm_steps) | `milan_datapath.sv`, through `milan_dp`'s gmstep recipe | **#387, #602 and #621, the GM step leg and its five acceptance controls**, split out of `milan_dp` for wall clock. The clean leg runs every phase once: the 1.5 s GM change under CRF selection, then the #621 +10 ms and -10 ms steps under CRF and INTERNAL selection, then the CRF restart, slew and coincident phases. The controls run the leg without the #621 phase, which holds none of their named checks; the explicit `gmstep-mutants` target runs the whole inventory on the whole leg. | `cd milan_dp_gm_steps && make` |
| [`milan_dp_gptp/`](milan_dp_gptp) | `milan_datapath.sv` | One-stream, eight-channel TDM8 integration at 50 MHz with independent peer events, diagnostic audio, loss/recovery/reset, backpressure and accounting controls. Selected separately for nightly/manual execution; the boundary excludes MAC/PHY timing and hardware compliance. | `cd milan_dp_gptp && make` |
| [`gptp_ab/`](gptp_ab/README.md) | `KL_gptp_shadow.sv` with the PHC, the launch observer and the link guard | How well the fabric gPTP plane keeps time against a modelled peer (#884), as figures with limits: offset, lock time, turnaround, stamps, flood, a change or loss of the grandmaster, a lost link. | `cd gptp_ab && make` |
| [`avtp_stream/`](avtp_stream) | `avtp_stream_parser.sv` | IEEE 1722 AVTP stream-header monitor (the S1 AVTP-engine foundation): stream-id / presentation-time / subtype / `tv` extraction against a programmable stream-match table, accept + reject cases, untagged and VLAN-tagged frames (21 checks). | `cd avtp_stream && make` |
| [`avtp_parser/`](avtp_parser) | `avtp_stream_parser.sv` + `KL_stream_table.sv`, at **five shapes** (`N_STREAMS` = 1 / 4 / 8, `BIG_ENDIAN=1`, and the table+parser pairing at N=8) | The listener **accept verdict** and, above all, its **reject leg**: `stream_id` byte order as lifted off the wire, the VLAN-tagged vs untagged offset with both mis-offset negatives, the subtype/`sv` gate swept, every table entry reachable at each N (entries 4..7 exist only at N=8), the compare's failure modes — byte-reversed arm, transposed `SID_LO`/`SID_HI`, one-bit-off, armed-but-disabled — each asserted as the exact `0x8B4` APRB signature (*PARSED climbs, MATCHED does not, the latch shows the wire value*), frame-stream integrity (one verdict per frame, back-to-back with no gap, backpressure, the 56-byte header floor), 600 randomised frames per shape against an independent model, and TRAP-1: any entry-0 window write detaches the ACMP alias for good (~10 660 checks). | `cd avtp_parser && make` |
| [`controller_rate/`](controller_rate) | `traffic_controller_802_1q.sv` | **Gating regression** for the CBS interference TX-wedge ([`docs/findings/CBS_DATAPATH_BUG.md`](../../docs/findings/CBS_DATAPATH_BUG.md)): back-to-back frames landing in *different* queues must each come out byte-exact — catches classifier `tdest` mis-timing / parse-FSM desync. | `cd controller_rate && make` |
| [`aes3/`](aes3) | `KL_aes3_tx.sv` + `KL_aes3_rx.sv` | Item-4 **AES3 / S-PDIF** biphase-mark ser/des: one encoder drives one line into FOUR receivers (24/20/16-bit words, professional and consumer channel-status dialects), so every difference observed is the parameter under test. Cold acquisition with **no external bit clock** — the unit interval is measured off the wire, X/Y/Z preambles are found by their illegal 3-UI run, and `locked_o` waits for `LOCK_BLOCKS_P` clean 192-frame blocks with **no pair emitted before it**; then sample-exact pairs in order, 20/16-bit truncation exactly where the standard says, channel status round-tripped and re-read in both dialects (the mismatch flag included), `V=1` counted without gagging the pair, a **real injected biphase violation** (two extra transitions on the line) dropping lock and self-re-locking, and transmitter underrun keeping the line legal while confessing the repeat (50 checks). | `cd aes3 && make` |
| [`tdm/`](tdm) | `KL_tdm_capture.sv` + `KL_tdm_capture_master.sv` + `KL_aaf_packetizer.sv` | Item-4 TDM front-end family: TDM16 slave deserializer slot alignment under BOTH documented frame-sync modes (1-bclk pulse + data delay 1, 50%-duty long fsync + delay 0, armed edge detection), then capture → packetizer with TCTX-chans pair-slot partitioning - a 234-byte 8-channel AAF PDU and a 90-byte stereo PDU byte-exact vs hand-built references (1722-2016 7.3.3/7.3.4/7.3.5), two epochs (seq/ts chains). The MASTER shapes grade the bus the fabric GENERATES against a codec model that samples fsync on the bclk RISING edge and takes slot 0's MSB on the next one (dsp_a, a McASP at `RDATDLY = 1`): one fsync per frame, exactly one bclk wide, and - since #452 - never changing on a rising edge, because it launches on the fall beside `dout`. Negative controls: a reversed slot→pair map, a data line held at 0, and a codec that attributes the pulse to the rise where fsync reads LOW again (the reading the old bus allowed), which must slip exactly one bit and must NOT verify. | `cd tdm && make` |
| [`nvm_backend/`](nvm_backend) | `KL_nvm_backend.sv` | The saved-state backing store as a MODULE, on bytes: region decode against an image the harness builds independently and meets at a CRC-32, the memory face, the bounds refusals, the section 9 status machine, and the parts of the snapshot-ownership contract that are module properties (the reset row, the contract tag, the open vector and what opens and closes a record, the checked window load, the accepted-load term that refuses an ARM, the capture identity an acknowledgement must quote, the separate pending bit, the starved-write bound, what a REBOOT waits for). 599 checks at 8x8 and 244 at 1x1, plus twelve negative controls that must each go RED. It carries no `-Wno-*` at all. | `cd nvm_backend && make` |
| [`nvm_cosim/`](nvm_cosim) | `KL_nvm_backend.sv` + the shipping writer in `sw/firmware/milan_baremetal/milan_baremetal.c`, compiled for the host, against the REAL donor producer path | The same contract's ORDERINGS, which need the firmware in the loop: the acknowledgement race of #418, the ERASE-error counterexample, the one-pulse re-arm failure of #420, the capture hold, the checked window load, the identity an acknowledgement quotes and the writer's restart. 465 checks over 89 case runs at both shapes; every one of the 40 mutants the contract page names must be killed by the ONE check the page names for it, a 2-bit identity must alias, a capture whose identity wraps to 0 must be acknowledged like any other at that same 2-bit minimum, and a pre-contract backend and writer must reproduce the three historical defects. | `cd nvm_cosim && make` |
| [`mbx/`](mbx) | `KL_mbx.sv` and its leaves, behind `KL_mbx_wb.sv` and behind `KL_mbx_axil.sv` | The packet mailbox of #665 (behind the SoC's default-off `--ctrl-mailbox`): the same checks through both bus adapters (registers, the ingress filter, drops, the rate limiter, the TX merge, timers, coalesced events, the interrupt), and the control-plane firmware run on the RTL and on its host model with identical wire output. The default `make` also plants four RTL defects and `make mutants` every arm of `mutants.py`, each caught by the check it names. | `cd mbx && make` |
| [`ctr_change_arb/`](ctr_change_arb/README.md) | `KL_ctr_change_arb.sv` | The GET_COUNTERS change arbiter at its own ports, at five shapes, one with unequal counts, against a reference model on every clock: each kind of source, a burst in round-robin order, no starvation, absorbed re-pulses, reset, and random pulses against the N-clock bound; 17 planted mutants, each caught by its own check | `cd ctr_change_arb && make` |
| [`counter_query/`](counter_query/README.md) | `KL_counter_query.sv` | The GET_COUNTERS answer face at its own ports, at five shapes, one with more inputs than outputs, against a reference model on every clock: every word of every row and hole, the read ports, the beat's four-clock timing and a selector change on the accepting edge, and random traffic against the wait contract; 20 planted mutants, each caught by its own check | `cd counter_query && make` |
| [`stream_query/`](stream_query/README.md) | `KL_stream_query.sv` | The GET_STREAM_INFO, GET_AVB_INFO and GET_AS_PATH answer face at its own ports, at five shapes, one with more inputs than outputs and one with no CRF row, against a reference model on every clock: every row's flags and fields, both snapshots, the SET_STREAM_FORMAT verdict, the beat's four-clock timing and a request change on the accepting edge, and random traffic; 29 planted mutants, each caught by its own check | `cd stream_query && make` |
| [`reboot_ctrl/`](reboot_ctrl/README.md) | `KL_reboot_ctrl.sv` | The end-station reset on an AECP REBOOT (#787): the saved-state drain and its 10,000 ms deadline, the egress wait for every frame given to the MAC and its derived bound, the 3,500 ms PHY hold, longer while the writer still needs the flash and 12,000 ms at most, the eight IPROG words on the ICAPE2 port and their retry, graded against the documented values; 38 planted mutants, the request ignored first | `cd reboot_ctrl && make` |

```sh
# From the repository root, run both parts of the discovered inventory.
scripts/run_all_suites.sh /tmp/default-suite-logs
scripts/run_all_suites.sh /tmp/physical-suite-logs --physical-gptp
```

The [`nvm_capture_cpu`](nvm_capture_cpu/README.md) directory is outside local and hosted sweeps.
It is an environment-dependent measurement without a suite Makefile.
It requires the product LiteX tree and matching CPU netlist.
The pinned RV32 SDK is also required.
Its README contains commands, substitutions and the measurement receipt.
The compiler-free `scripts/check_nvm_capture.py` gate runs in hosted CI.
It checks generated capture counts and clocks against measured inputs.

### Suites without a row above (yet)

The directory listing includes the manual measurement exception described above.
These regression suites have no prose row here:

[`aaf/`](aaf) · [`aaf_audio_loop/`](aaf_audio_loop) · [`aaf_latency_taps/`](aaf_latency_taps) · [`avtp_rxmon/`](avtp_rxmon) · [`chmap_capture/`](chmap_capture) · [`chmap_render/`](chmap_render) · [`crf_rx/`](crf_rx) · [`crf_tx/`](crf_tx) · [`eth_tx_reset/`](eth_tx_reset) · [`i2spb/`](i2spb) · [`ifg/`](ifg) · [`lat_history_ring/`](lat_history_ring) · [`link_guard/`](link_guard) · [`maap/`](maap) · [`mmcm_servo/`](mmcm_servo) · [`mmcm_servo_autorepair/`](mmcm_servo_autorepair) · [`pcmlpf/`](pcmlpf) · [`tcam_csr/`](tcam_csr) · [`tdm_render/`](tdm_render) · [`tsn_fuzz/`](tsn_fuzz)

Rather than guess at what each proves, use the two authoritative sources: the
suite's own `README.md` where it has one, and
[`docs/traceability/MODULE_MATRIX.md`](../../docs/traceability/MODULE_MATRIX.md),
which is **generated** from the RTL tree and the TB Makefiles and lists, per
module, every testbench that compiles it.

> **2026-08-13 — thirteen suites were DELETED with the RTL they tested.**
> `aecp`, `aempatch`, `acmp`, `acmp_lstn`, `persist`, `adp`, `adp_advertise`,
> `adp_parser`, `lwsrp`, `lwsrp_ctx`, `lwsrp_rx`, `lwsrp_tx` and
> `lwsrp_switchpdu` covered this repository's own AECP/AEM, ACMP, ADP and
> lwSRP engines, all of which are gone: the protocol-processor submodule is
> the control plane now. The `csr` suite lost its `obj_live` leg (it wired the
> 0x800 window to those engines' context tables) and `tsn_fuzz` lost its
> `aecp`/`acmp`/`adp`/`legacy` campaigns, keeping only `aaf`. That is a real
> and large coverage loss on IEEE 1722.1: this repository no longer has any
> 1722.1 RTL of its own to test, and the processor's own campaigns live with
> the submodule.

Full sweep on 2026-07-27: **56/56 PASS, 2 062 281 checks, 0 failures**
(`scripts/run_all_suites.sh`, Verilator v5.050). The same tree immediately
before that round measured **55/55, 2 062 053** — so the whole delta is the new
that suite's checks, and a per-suite diff of the two sweeps shows one
differing row. (The example named `adp_parser`, a suite deleted 2026-08-13
with the RTL it tested; the tool-version trap it illustrates is unchanged.)

> **Those two totals are UNDER-COUNTS, kept as written because the delta
> argument above still holds.** On 2026-07-28 the aggregator was found to
> recognise only one of the **five** summary shapes this tree emits, so **29 of
> 57 suite logs contributed exactly zero** and two more were counted only in
> part. It also read `N checks: P PASS, F FAIL` as `P` rather than `N` — right
> only while those suites had no failures, i.e. an accounting check that could
> not fail. Corrected by `scripts/suite_tally.py`, which additionally **fails
> the sweep** on a log with no tally or with a tally in an unknown shape.
> Any figure quoted from before that date is low by roughly 1.8 %. That is part of how the round's
`axi_stream_if` `TDATA_WIDTH_P` 32 → 64 default change was shown to move no
elaboration (the other part being `syn/yosys/run.sh`, cell-for-cell identical
across all 47 tops).

## Conventions

* `cbs_ver_wrap.sv` / (CSR uses flat ports) expose internal DUT state to the C++
  harness via cross-module references so the *arithmetic/registers* are checked,
  not just the top-level outputs.
* Reference models (`cbs/cbs_ref_model.h`) and BFMs (`csr/sim_main.cpp`) are
  independent re-implementations of the spec — a DUT/model mismatch fails the run.
* When you extend a DUT, extend its harness in the same commit. The CSR harness
  is the executable form of [`docs/reference/REGISTER_MAP.md`](../../docs/reference/REGISTER_MAP.md).

## Notes

* The XPM/vendor IP is **gone**: `hdl/` uses Forencich open cores and is
  XPM-free across FIFOs, switch/mux, and CDC. `traffic_classifier`,
  `traffic_queues`, `traffic_controller_802_1q` and `ptp_ts_top` all Verilate.
* Device portability is proven separately by the open Yosys synthesis check in
  [`syn/yosys/`](../../syn/yosys) (generic + Lattice ECP5).
