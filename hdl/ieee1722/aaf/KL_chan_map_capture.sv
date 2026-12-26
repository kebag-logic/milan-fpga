/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
------------------------------------------------------------------------------
  File        : KL_chan_map_capture.sv
  Author      : Kebag Logic

  Date        : 2026-07-23
  Description : Per-pair-slot TX source multiplexer (docs/fpga/FPGA_DESIGN.md
                section 2 capture family; the SW-defined end-station channel map).
                Sits between the several pair-stream sources and the shared
                KL_aaf_packetizer's pair-injection interface: for every one of
                the N_SLOTS_P TX pair slots (the prefix-sum slot space; talker
                t owns chans/2 consecutive slots - see the packetizer header)
                a small map RAM selects which audio source feeds that slot.

                8 talker streams x up to 8 channels = up to 32 stereo PAIR
                slots, so the map is 32 entries deep and the emitted
                pair_slot_o is the full 5-bit (0..31) space the packetizer now
                accepts (the pair_slot widening).

                MAP ENTRY (13 bits, ONE PER STREAM CHANNEL - 0x0027,
                USER 2026-08-06 "one cluster == one audio channel"):
                  {en[12], half[11], src[10:8], idxh[7:4], idx[3:0]}
                  en   - 1 = this channel carries its mono cluster;
                         0 = DIGITAL SILENCE. Either way the channel is
                         injected every media tick: Milan v1.2 5.3.9.1
                         lets a channel be "not mapped", 5.3.7.3 still
                         requires the Stream Output to be streaming.
                  half - WHICH half of the source pair is this channel's
                         mono cluster (0 = L/even, 1 = R/odd). With it,
                         ANY cluster lands on ANY channel: the old parity
                         and pair-slot vendor rules (2 and 3) do not exist
                         in this store - each channel is independent.
                  src - the source bucket:
                          0 ZERO    : digital silence (L=R=0)
                          1 I2S_IN  : the stereo I2S capture pair (idx unused)
                          2 TDM_IN  : TDM pair idx (0..N_TDM_P/2-1; slot pair
                                      idx carries TDM slots {2*idx, 2*idx+1})
                          3 RESERVED: no source; resolves to digital silence
                          4 TONE    : the pilot tone on BOTH channels
                          5 LOOP    : a RECEIVED AAF stream's channel pair -
                                      the rx -> talker LOOPBACK (below)
                        (6..7 reserved -> silence)
                  idx  - the within-source pair index (see src).
                  idxh - the within-source STREAM index. ONLY the LOOP bucket
                         reads it; every other bucket ignores it, which is why
                         it can sit above the legacy byte (see next para).

                SOURCE BUCKETS (wire-truth, free-running): the I2S pair is
                latched into a hold register the instant its pair_valid pulse
                arrives, so the tick-time walk always injects the freshest
                sample. The TDM bucket hands the walk whole FRAMES instead -
                see TDM FRAME HANDOFF. The tone bucket is the live
                tone_smp_i (both L/R). No CDC lives here - every source has
                already crossed into clk_i. The LOOP bucket is the other
                exception: it is a BURSTY source (a whole PDU of samples at
                wire speed), so it is QUEUED, not held - see LOOP QUEUE.

                TDM FRAME HANDOFF (#617). A TDM front end delivers one frame
                as N_TDM_P/2 pair strobes spread across the frame (the TDM8
                master strobes pair k at the end of slot 2k+1), and a walk
                reads the bucket slot by slot. A per-pair latest-sample hold
                therefore let one walk read some pairs of frame n and the
                rest of frame n-1: on the #451 bench 67.5% of the talker's AAF
                columns mixed two frames, pairs 1..3 one frame behind pair 0,
                cycling once per 1.958 s beat. IEEE 1722-2016 7.3.5 makes the
                channels of one sample event one instant, so the bucket hands
                the walk whole frames through three banks:
                  * STAGE tdm_stage_r: each pair strobe writes its own pair,
                    exactly as the old hold did.
                  * FRAME tdm_frame_r: the strobe of pair TDM_CLOSE_SLOT_P,
                    the frame's last to arrive (TDM_FRAME_PAIRS_P-1 on a TDM
                    bus, the I2S pair at slot 0 on the I2S blend), publishes
                    that pair and the staged ones in one edge - the newest
                    COMPLETE frame.
                  * WALK tdm_walk_r: loaded from FRAME in the media tick's own
                    cycle and held for the whole walk, so a frame closing
                    mid-walk waits for the next tick instead of tearing this
                    one. It takes the frame the tick takes: the newest closed
                    before the tick cycle, or - with none pending - one
                    closing on that cycle itself (loaded a cycle late).
                The frame's instant at the media interface (tdm_close_ns_i,
                #632) rides the FRAME and WALK banks beside it, so the AAF
                talkers' time base (tdm_walk_ns_o) is the instant of the
                frame the walk reads, by construction.
                The walk bank is required, not a convenience: at the 8x8
                shape a walk (866 cycles) outlasts the two TDM slots between
                a frame's last pair and the next frame's first (260 cycles at
                50 MHz), so a publish deferred to the walk's end would find
                the stage already overwritten.
                ONE CROSSING. The TDM frame and the packet grid now meet at
                one instant, a frame's close against the tick cycle, and the
                junction slip counters key on exactly that - the close
                against the snapshot - so they count the talker's own
                repeated and skipped frames. milan_datapath keys the grid
                aligner on the same close, with the tick one cycle late and
                a 256-cycle keep-off, so no settled CRF lock brings the close
                onto it - measured converging to +/-100 ppm and recorded
                converged to +/-150 ppm of relative rate, the TDM frame
                against the local axis clock. Acquisition can: an
                engagement landing on the crossing repeats and skips one
                frame, net zero, by column 57 within +/-50 ppm, later as the
                rate nears the 64 ppm pull; above nominal past about 67 ppm
                a raced engagement (below nominal there is no sharp limit:
                the pair only comes later), and past about 86 ppm an
                unpulled one's transient, is carried across and back, one
                repeat and one skip, both counted
                (docs/design/TIME_SYNC.md, The guarded crossing). #617 round
                2: keyed on the slot-0 strobe, a lock could sit on the
                crossing, repeating and skipping frames while the counters
                read static.
                LATENCY. A walk reads the newest frame complete at its tick,
                and no frame is complete before its last pair, so on a TDM
                bus pair p is published (TDM_FRAME_PAIRS_P-1-p) pair periods
                after it arrived: what atomicity costs. Reading at the tick rather than
                at the walk's first inject costs LB_PAIRS_C + 1 cycles more,
                the price of one crossing the aligner can guard. The slip
                RATE is unchanged; a beat now slips one whole frame, counted
                once, where it used to slip each pair at its own phase
                (docs/design/TIME_SYNC.md, Talker capture handoff). The
                render direction does not pass through this module.

                LOOP BUCKET (rx -> talker loopback). The other multi-channel
                sources are the board's physical capture front-ends, and the
                tone is by construction the SAME value on L and R, so a
                received AAF stream is a source of real, per-channel DISTINCT
                audio: this bucket makes any (rx stream, channel pair) a
                talker pair source.

                CORRECTED 0x0042 - this paragraph used to say the AX7101 has
                NO physical capture front end ("no pmoda -> i2s_sdout tied 0;
                the TDM slave pins are tied 0 on every SoC"). That was written
                before the item-4 TDM header existed and is now false twice
                over: the AX7101 routes a TDM8 bus on J11.3-J11.8 and the
                shipping shape drives it as a bus MASTER, which generates its
                own bclk/fsync and is therefore a real front end with or
                without a codec behind it. The claim about TDM SLAVE pins
                remains true and is a different statement. The practical
                consequence of the stale version was that the slot-indexed
                TDM bucket below looked pointless, so milan_datapath tied
                tdm_pair_valid_i to 1'b0 and every capture pair collapsed into
                the single-pair I2S hold - see that port's comment.

                It consumes the depacketizer payload AXIS exactly as
                KL_chan_map_render does (that de-interleave is the proven
                one and this is a deliberate mirror of it): 64-bit beats = 2
                consecutive S32BE samples in wire order, one AXIS frame per
                PDU, tuser = stream index. CLONE QUALIFIER: this tap never
                backpressures (no tready), so lb_tvalid_i must be the
                ACCEPTED-beat strobe (tvalid && tready) of the tapped link.

                De-interleave per IEEE 1722-2016 7.3.5: an AAF-PCM payload
                carries its sample events chronologically and, within one
                event, one sample per channel in channel order, so payload
                sample k belongs to wire channel k % channels_per_frame
                (7.3.3, the count the RX monitors report on lb_wire_chans_i;
                0 = pre-first-accept, treated as 2). The position counter
                advances by wrap-compare (no modulo hardware) and restarts at
                every tlast, so back-to-back PDUs of different streams /
                channel counts stay aligned. Channels beyond N_LB_CH_P are
                virtual: counted for the interleave, never queued.

                PAIRING, and why L/R cannot cross: a pair p of the entry is
                wire channels {2p, 2p+1} = {L, R} - the same pairing the
                packetizer applies on the way out (pair slot p of a talker
                emits its L into channel 2p and its R into 2p+1), so a pair
                that goes round the loop keeps its channel identity. The
                de-interleave assembles each sample EVENT's {L, R} by the
                samples' own channel parity, never by arrival order, so an
                odd-length beat boundary or a mid-frame stall cannot swap
                them. An event whose R channel does not exist on the wire
                (odd channels_per_frame: the dangling last channel, or the
                1-channel mono wire) commits {L, 24'd0}.

                LOOP QUEUE (paced sequence replay - the 0x0036 rework). The
                pre-queue bucket was a latest-sample hold, the same slip
                policy as the front-end buckets - CORRECT for once-per-sample
                sources, WRONG for a source that bursts a 6-sample PDU at
                wire speed: the walk read the block's last sample ~5 times
                and skipped the rest, a dup+skip stair on the 8 kHz PDU
                lattice (user audio capture 2026-08-09: 9895 glitches/s with
                8000 +/- 1000 Hz sidebands; tb/verilator/milan_dp [T68]
                measured 76 dup / 56 skip per 60 sent at the desk). That slip
                law is SUPERSEDED for this bucket by a per-pair elastic
                queue:

                  * STORAGE: LB_PAIRS_C x LB_QDEPTH_C x 48 b, one flat
                    single-write single-read array (512 x 48 at the 8x8 ship
                    shape fits one RAMB36; 64 x 48 at 1x1; the array takes
                    no reset - the per-pair pointers make unwritten words
                    unreachable). LB_QDEPTH_C = 16 = one class-A PDU (6 sample
                    events, Milan 6.3.5) + 10 events of arrival-jitter margin.
                  * PUSH: the de-interleave commits one complete {L, R}
                    sample event per pair as its samples arrive. A beat can
                    carry TWO commits (the 1-channel mono wire puts both of
                    its samples on pair 0; an odd-channel wire can close one
                    event and end another in the same beat), so commits pass
                    through a 4-deep skid that drains one push per cycle into
                    the array. Wire beats are >= 8 clk_i apart (64-bit beats
                    from the byte-serial MAC), so the skid cannot
                    sustainably overflow; if a harness drives faster anyway
                    the NEWEST commit is refused and counted on
                    lb_skip_cnt_o. A skid entry is a commit DESCRIPTOR (its
                    form and beat slot): both commits of a beat are
                    arrangements of that beat's {stash-or-0, smp0, smp1},
                    which a 4-slot beat bank holds once (#640 M6).
                  * POP: each media tick runs a PRE-WALK of LB_PAIRS_C + 1
                    cycles before the slot walk, popping exactly one event
                    per non-empty pair into the lb_hold_r bank; the slot walk
                    then reads the holds exactly as before. EVERY fed pair is
                    popped, mapped or not, so a remap never replays samples
                    that queued up while the pair was unmapped.
                  * PRIME: a pair starts popping only after its stream's
                    first complete PDU (the accepted tlast beat) - popping
                    mid-first-burst would re-open the premature-read the
                    queue exists to close. Priming is per stream, cleared
                    only by reset/flush.
                  * SLIP, HONEST AND BOUNDED: queue empty at a tick
                    (upstream slower) = the hold repeats the last event, ONE
                    dup, counted on lb_dup_cnt_o (primed AND fed pairs only,
                    so an idle pair counts nothing). Queue full at a push
                    (upstream faster) = the OLDEST event is dropped, ONE
                    skip, counted on lb_skip_cnt_o. Both counters saturate
                    at 16'hFFFF. With locked clocks both stay at ZERO - the
                    acceptance state ([T68] LB_SEQ_FIXED).
                  * FLUSH: lb_flush_i[s] (bind wipe / stream-table eviction)
                    empties stream s's pair queues, un-primes and un-feeds
                    them, kills its in-flight skid entries and assembly
                    stash, and zeroes its holds - no stale samples replay on
                    a rebind. loop_fed_r (the R5 capability rail) stays
                    sticky since reset: it answers "does the tap reach this
                    module at all", which a bind cycle does not change.
                  * RECENTRE (#645): nothing else moves a queue's fill, so a
                    stream that changed clocks keeps whatever phase the
                    change left it, up to a tick from an edge. lb_recentre_i
                    [s] (milan_datapath's settle recentre, once the media
                    plane has settled) arms stream s. The target is
                    LB_TARGET_C = (LB_QDEPTH_C + 6) / 2 = 11 at a class-A
                    PDU end: five events of the previous PDU still queued
                    when the next one's first event lands, so that event
                    pops 5 to 6 ticks after it lands. The sixteen-event
                    depth leaves about five ticks on either side, covering
                    the ruled arrival envelope of 0 to 60 us lateness.
                    As the stream's next PDU starts, the events its first
                    pair has left decide for all its pairs alike: short
                    of five, and the walks that start next hold each pair's
                    pop, one walk per missing event; more than five, and
                    the next walk drops each pair's excess events before
                    the pop, reaching the target. Deciding at the start
                    keeps a walk inside the PDU's own beats out of the count.
                    Held pops reach the target, or (a walk between the PDU's
                    first beat and its first event's landing) fall those few
                    cycles short of it. All
                    pairs act in the same walks, so they stay in lockstep
                    and no frame is emitted half re-centred. It is a
                    declared discontinuity, not a slip: neither counter
                    moves. An unprimed stream ignores the pulse, a flush
                    cancels it, and a pulse on the PDU's first beat arms
                    for the next PDU.

                MAPPED-BUT-UNFED (docs/testing/methodology.md R5): a loopback
                slot with no payload behind it emits 24'd0 - the same bytes a
                working, quiet slot emits. The map readback therefore carries
                a two-bit CAPABILITY MASK (see map_rd_data_o) so "not
                connected" and "connected and silent" are never the same
                reading. This matters more than it looks: the AX7101 routes
                no audio pins in either direction, so on that board EVERY
                talker's audio comes through this bucket and a lying zero
                here is a lying zero for the whole product.

                VERIFICATION (methodology levels / oracles):
                  L0 tb/verilator/chmap_capture - this module against the
                     clause-derived expectation, per-channel DISTINCT values
                     throughout (R4), with TWO negative controls: a
                     single-parity inversion (11 failures) and a full L/R
                     swap (17 failures, values perfectly transposed). The
                     queue law's own legs: paced in-order replay (oldest
                     first), empty-tick repeat counted, overflow drop-oldest
                     counted, flush-on-rebind, the mono degenerate wire, and
                     the all-32-pairs concurrent ramp; and the settle
                     recentre's ([LRC]): hold, drop and no-op at the next
                     PDU, lockstep across pairs, no counter moved, the
                     unprimed, flushed and same-beat cases. The media plane's own
                     settle drives it in tb/verilator/follow_ring.
                  L2 the same harness runs the pairs through the REAL
                     KL_aaf_packetizer and reads the emitted AVTPDU payload
                     bytes - the oracle is the frame on the AXIS port, not
                     an internal signal.
                  L3 tests/features/chmap_capture_identity.feature - the
                     clause itself (7.3.3 / 7.3.5 / 1722.1 7.2.19) restated
                     as an independent model, so a model/RTL divergence is a
                     disagreement rather than two copies of one mistake.
                  L1 the milan_datapath binding is NOT provable from inside
                     this file: the loopback pins are DEFAULTED, so an
                     unwired integration elaborates, synthesises and passes
                     every L0/L2 check while carrying no audio at all. That
                     is exactly what the capability mask exists to catch -
                     loop_mapped=1 with loop_fed=0 IS the unwired binding,
                     and it is the first thing the silicon procedure reads.
                     The paced-replay law at the datapath level is
                     tb/verilator/milan_dp [T68]: zero dup / zero skip /
                     zero alien against a paced ramp through the whole RX ->
                     loop -> TX path.
                  L1 the TDM frame handoff is tb/verilator/capture_coherence:
                     the real TDM8 master, media NCO, grid aligner, this
                     module and the packetizer at the 1x1 TDM8 shape, the
                     #451 pattern on the data pin, every AAF column one TDM
                     frame through INTERNAL drift sweeps and CRF locks, and
                     the per-pair hold (the pre-#617 law) as a mutant that
                     must fail.

                EMIT (media sample tick): on tick_i the engine first runs the
                LOOP pre-walk (pop one queued event per fed pair into
                lb_hold_r), then walks the slot map low-to-high; EVERY slot
                injects one pair (pair_valid_o one-cycle pulse + pair_slot_o
                + pair_l_o/pair_r_o) then idles GAP_CYC_P cycles before the
                next slot - the proven inject cadence the packetizer admits
                (one pair per cycle with a settle gap, mirroring the golden
                NxN TB's pair()). An unmapped slot injects silence rather
                than being skipped: it is the packetizer's per-sample slot
                coverage that decides whether a talker frames at all, and
                while this crossbar is armed it OWNS that coverage -
                milan_datapath muxes the KL_pair_zero_fill guard out of the
                path. Skipping therefore cost the WHOLE talker its stream,
                not one channel its audio (Milan v1.2 5.3.7.3). Six media
                ticks (6 samples/ch) fill one AVTPDU per talker on the shared
                6-sample cadence; a tick arriving mid-walk is queued one deep
                (never dropped).

                WALK BUDGET: the pre-walk costs LB_PAIRS_C + 1 cycles (one
                pop issue per pair, one data-return drain), then a slot costs
                one CM_STEP_S cycle plus the GAP_CYC_P+1 cycles CM_GAP_S
                takes to count GAP_CYC_P down to zero AND advance, so the
                walk is 1 + (LB_PAIRS_C + 1) + N_SLOTS_P *
                (GAP_CYC_P + 2 + 2 * INPUT_LOOPBACK_P)
                cycles including the CM_IDLE_S cycle that starts it, and it
                must fit inside one media tick. At the shipping 8x8 that is
                1 + 33 + 32*26 = 866 against MILAN_CLK_FREQ_HZ/48000 (2083
                at 100 MHz, 1041 at 50 MHz - the worst-case budget).
                Input loopback adds two synchronous-read cycles per slot:
                930 cycles with 32 legacy pre-walk pairs; 899 when the
                legacy bucket is disabled and has one pair. Covering
                the unmapped slots does not raise that ceiling - a fully
                mapped board already pays all 32, and the shipped 8x8 map is
                fully mapped - it only stops a sparsely mapped board from
                finishing early. tb/verilator/chmap_capture [A4] MEASURES
                the walk against the budget rather than restating it, with
                an all-unmapped map, which is now the worst case.

  Company     : Kebag Logic
  Project     : Milan AVTP
------------------------------------------------------------------------------
*/

//! Per-pair-slot TX source mux (NXN §2.1 capture family): a 32-slot map RAM
//! ({half, idxh, en, src, idx}) routes each packetizer pair slot to a source
//! bucket, with a per-half enable so one stream channel of a slot can be
//! mapped while its sibling stays silent
//! (I2S capture / TDM / tone / RX-stream loopback / silence; source 3 is a
//! reserved-zero ABI encoding);
//! free-running source holds (the TDM bucket frame-atomic: whole frames are
//! published at the frame's last pair and snapshotted at each walk's tick),
//! per-tick low-to-high slot walk emitting the
//! packetizer inject cadence (one pulse + GAP_CYC_P settle) on EVERY slot,
//! unmapped ones carrying PCM silence so an unmapped channel never costs its
//! talker the stream. The loopback bucket de-interleaves the depacketizer
//! payload clone
//! (IEEE 1722-2016 7.3.3/7.3.5) into per-(stream, channel pair) elastic
//! queues (depth 16 = one PDU + margin) popped one event per media tick -
//! paced in-order replay of a bursty source, dup-on-empty / drop-oldest-on-
//! full counted honestly, flushed on bind wipe. Single clock, no CDC.

`default_nettype none

module KL_chan_map_capture #(
  parameter int INPUT_LOOPBACK_P = 0,      //! 1: src 6 reads the input buffer, on two extended ports
  parameter int unsigned N_SLOTS_P = 32,   //! pair slots
  parameter int unsigned N_TDM_P   = 8,    //! TDM channels kept
  //! pairs in a TDM frame, 1 to N_TDM_P/2 (#617)
  parameter int unsigned TDM_FRAME_PAIRS_P = (N_TDM_P < 2) ? 1 : N_TDM_P / 2,
  //! the pair of the frame that arrives last: the last one on a TDM bus, pair 0 where the I2S pair takes
  //! its place (#632, close_slot() of KL_media_if_latency_pkg)
  parameter int unsigned TDM_CLOSE_SLOT_P = TDM_FRAME_PAIRS_P - 1,
  parameter int unsigned GAP_CYC_P = 24,   //! cycles between two pairs, for the packetizer
  parameter int unsigned N_LB_STREAMS_P = 8, //! LOOP: received streams kept; 1 without a listener
  parameter int unsigned N_LB_CH_P      = 8  //! LOOP: channels kept of each; 2 without a listener
)(
  input  wire         clk_i,             //! the only clock
  input  wire         rst_n,             //! synchronous reset, active low

  //! --- writing the map ------------------------------------------------------
  input  wire         map_wr_en_i,       //! one-cycle strobe
  input  wire [$clog2(2*N_SLOTS_P)-1:0] map_wr_addr_i, //! the channel: {slot, 0 left or 1 right}
  input  wire [12:0]  map_wr_data_i,     //! its entry
  //! --- reading the map -------------------------------------------------------
  input  wire         map_rd_en_i,       //! one-cycle strobe
  input  wire [$clog2(2*N_SLOTS_P)-1:0] map_rd_addr_i, //! the channel
  //! {loop_fed[14], loop_mapped[13], entry[12:0]}. loop_mapped: some channel uses LOOP. loop_fed: a
  //! payload has arrived since the reset. Mapped but not fed is a fault; without the two bits it would
  //! look like a quiet stream
  output logic [14:0] map_rd_data_o,
  output logic        map_rd_valid_o,    //! map_rd_data_o is the answer, one cycle after the strobe
  //! all entries side by side, for the answer to GET_AUDIO_MAP
  output logic [2*N_SLOTS_P*13-1:0] map_flat_o,

  //! --- the I2S pair -----------------------------------------------------------
  input  wire         i2s_pair_valid_i,  //! pulse: a new pair
  input  wire [23:0]  i2s_l_i,
  input  wire [23:0]  i2s_r_i,

  //! --- the TDM pairs, those of a frame in the order of their number -----------
  //! The benches read this port to see that it is driven at all: on a bus that is quiet, the registers
  //! behind it look the same with and without a feed
  input  wire         tdm_pair_valid_i /* verilator public_flat_rd */,  //! latch pulse
  input  wire [3:0]   tdm_pair_slot_i,   //! number of the pair in the frame
  input  wire [23:0]  tdm_l_i,
  input  wire [23:0]  tdm_r_i,
  //! with the last pair of a frame: the time at which the frame began at the media interface, gPTP ns,
  //! low 32 bits (#632). It goes with the frame to tdm_walk_ns_o
  input  wire [31:0]  tdm_close_ns_i = 32'd0,

  //! --- the test tone, for both halves -------------------------------------------
  input  wire [23:0]  tone_smp_i,

  //! --- LOOP: the payload of the received streams, from KL_aaf_rx_depacketizer --
  //! Only watched, so lb_tvalid_i must be the accepted beats of that link (tvalid and tready). Without a
  //! listener the defaults stay and LOOP is silent
  input  wire [63+24*(INPUT_LOOPBACK_P != 0):0] lb_tdata_i  = 64'd0, //! two samples, first octet in [7:0];
                                         //! [87:64], with INPUT_LOOPBACK_P: the input buffer's sample
  input  wire         lb_tvalid_i = 1'b0,
  input  wire         lb_tlast_i  = 1'b0, //! end of the PDU
  input  wire [3:0]   lb_tuser_i  = 4'd0, //! the received stream
  //! per stream: channels in its frames, 4 bits each; 0 means 2
  input  wire [N_LB_STREAMS_P*4-1:0] lb_wire_chans_i = '0,
  //! per stream, pulse: it was bound or unbound. Its queues are emptied, so that no old sample is sent
  input  wire [N_LB_STREAMS_P-1:0] lb_flush_i = '0,
  //! per stream, pulse: bring its queues back to the middle at the next PDU (#645)
  input  wire [N_LB_STREAMS_P-1:0] lb_recentre_i = '0,

  //! --- the media tick, once per sample: it starts a walk --------------------------
  input  wire         tick_i,

  //! --- the pairs, to KL_aaf_packetizer ---------------------------------------------
  output logic        pair_valid_o,      //! one-cycle pulse per pair
  output logic [4:0]  pair_slot_o,       //! its pair slot
  output logic [23:0] pair_l_o,
  output logic [23:0] pair_r_o,

  //! --- samples repeated and lost; both counts stop at 65535 ----------------------
  output logic [15:0] lb_dup_cnt_o,      //! LOOP: a queue was empty at a tick
  output logic [15:0] lb_skip_cnt_o,     //! LOOP: a queue was full
  output logic [15:0] tdm_dup_cnt_o,     //! TDM: a tick found no new frame
  output logic [15:0] tdm_skip_cnt_o,    //! TDM: a frame was replaced before a tick took it
  //! [31:0] tdm_close_ns_i of the frame in this walk. [39:32], with INPUT_LOOPBACK_P: the input buffer's
  //! {claim, read, address[5:0]}
  output logic [31+8*(INPUT_LOOPBACK_P != 0):0] tdm_walk_ns_o
);

  // ---------------------------------------------------------------------- //
  // Sizes                                                                   //
  // ---------------------------------------------------------------------- //
  localparam int unsigned SLOTW_C      = $clog2(N_SLOTS_P);
  localparam int unsigned N_TDM_PAIRS_C = (N_TDM_P < 2) ? 1 : N_TDM_P / 2;
  localparam int unsigned TDMPW_C      = (N_TDM_PAIRS_C <= 1) ? 1
                                                      : $clog2(N_TDM_PAIRS_C);
  //! LOOP: pairs per stream, pairs in all
  localparam int unsigned LB_PPS_C     = (N_LB_CH_P < 2) ? 1 : N_LB_CH_P / 2;
  localparam int unsigned LB_PAIRS_C   = N_LB_STREAMS_P * LB_PPS_C;
  localparam int unsigned LBPW_C       = (LB_PAIRS_C <= 1) ? 1
                                                      : $clog2(LB_PAIRS_C);
  //! a PDU's 6 samples and room for 10 more, against its late or early arrival
  localparam int unsigned LB_QDEPTH_C  = 16;
  localparam int unsigned LB_QPTRW_C   = $clog2(LB_QDEPTH_C);
  //! the fill after a PDU that a recentre aims at, the middle: then 5 samples are left when the next PDU's
  //! first one comes (#645)
  localparam int unsigned LB_TARGET_C  = (LB_QDEPTH_C + 6) / 2;
  //! that is, so many are left when a PDU begins
  localparam int unsigned LB_LEFT_C    = LB_TARGET_C - 6;
  //! width of the number of samples to repeat
  localparam int unsigned LB_HOLDW_C   = $clog2(LB_LEFT_C + 1);
  //! width of the number of samples to drop
  localparam int unsigned LB_DROPW_C   = $clog2(LB_QDEPTH_C - LB_LEFT_C + 1);
  //! {pair, place} can be a bit wider than this; that bit is then always 0
  localparam int unsigned LB_QAW_C     = $clog2(LB_PAIRS_C * LB_QDEPTH_C);
  localparam int unsigned LB_SKID_C    = 4;
  //! 0 to LB_PAIRS_C: the last one lets the last read arrive
  localparam int unsigned LB_POPW_C    = $clog2(LB_PAIRS_C + 1);

  //! src of a map entry
  localparam logic [2:0] SRC_ZERO_C = 3'd0, SRC_I2S_C = 3'd1, SRC_TDM_C = 3'd2,
                         SRC_TONE_C = 3'd4,
                         SRC_LOOP_C = 3'd5;

  // ---------------------------------------------------------------------- //
  // The map                                                                 //
  // ---------------------------------------------------------------------- //
  logic [12:0] map_r [2*N_SLOTS_P];

  for (genvar gmf = 0; gmf < 2*N_SLOTS_P; gmf++) begin : g_map_flat
    assign map_flat_o[gmf*13 +: 13] = map_r[gmf];
  end

  always_ff @(posedge clk_i) begin : map_write_port
    if (!rst_n) begin
      for (int s = 0; s < 2*N_SLOTS_P; s++) map_r[s] <= 13'h0000;
    end
    else if (map_wr_en_i) begin
      map_r[map_wr_addr_i] <= map_wr_data_i;
    end
  end : map_write_port

  //! some channel uses LOOP
  logic loop_mapped_w;
  always_comb begin : loop_mapped_scan
    loop_mapped_w = 1'b0;
    for (int s = 0; s < 2*N_SLOTS_P; s++) begin
      if (map_r[s][12] && (map_r[s][10:8] == SRC_LOOP_C)) loop_mapped_w = 1'b1;
    end
  end : loop_mapped_scan

  //! a payload has arrived since the reset. A flush does not clear it: it says that the listener is
  //! connected, not that a stream is there
  logic loop_fed_r;

  always_ff @(posedge clk_i) begin : map_read_port
    if (!rst_n) begin
      map_rd_data_o  <= 15'h0000;
      map_rd_valid_o <= 1'b0;
    end
    else begin
      map_rd_valid_o <= 1'b0;
      if (map_rd_en_i) begin
        map_rd_data_o  <= {loop_fed_r, loop_mapped_w,
                           map_r[map_rd_addr_i]};
        map_rd_valid_o <= 1'b1;
      end
    end
  end : map_read_port

  //! the last pair must be one that is kept
  if (TDM_FRAME_PAIRS_P < 1 || TDM_FRAME_PAIRS_P > N_TDM_PAIRS_C ||
      TDM_CLOSE_SLOT_P >= TDM_FRAME_PAIRS_P)
  begin : g_tdm_frame_guard
    $error("KL_chan_map_capture: TDM_FRAME_PAIRS_P=%0d must be 1..%0d (N_TDM_P/2) and TDM_CLOSE_SLOT_P=%0d below it. The strobe of a frame's closing pair closes it, so that pair must be one the TDM bucket keeps.",
           TDM_FRAME_PAIRS_P, N_TDM_PAIRS_C, TDM_CLOSE_SLOT_P);
  end : g_tdm_frame_guard

  // ---------------------------------------------------------------------- //
  // The I2S pair and the TDM frame                                          //
  // ---------------------------------------------------------------------- //
  logic [47:0] i2s_hold_r;               //! the newest I2S pair
  //! the frame that arrives
  logic [47:0] tdm_stage_r [N_TDM_PAIRS_C];
  //! the newest complete frame, and the time at which it began
  logic [47:0] tdm_frame_r [N_TDM_PAIRS_C] /* verilator public_flat_rd */;
  logic [31:0] tdm_frame_ns_r;

  wire [47:0] tdm_pair_w  = {tdm_l_i, tdm_r_i};
  wire        tdm_stage_w = tdm_pair_valid_i &&
                            (32'(tdm_pair_slot_i) < N_TDM_PAIRS_C);
  //! the last pair of a frame
  wire        tdm_close_w = tdm_pair_valid_i &&
                            (32'(tdm_pair_slot_i) == TDM_CLOSE_SLOT_P);

  always_ff @(posedge clk_i) begin : source_latch
    if (!rst_n) begin
      i2s_hold_r <= '0;
      for (int t = 0; t < N_TDM_PAIRS_C; t++) begin
        tdm_stage_r[t] <= '0;
        tdm_frame_r[t] <= '0;
      end
      tdm_frame_ns_r <= '0;
    end
    else begin
      if (i2s_pair_valid_i) i2s_hold_r <= {i2s_l_i, i2s_r_i};
      if (tdm_stage_w) tdm_stage_r[tdm_pair_slot_i[TDMPW_C-1:0]] <= tdm_pair_w;
      //! the last pair goes in directly, beside the ones before it
      if (tdm_close_w) begin
        for (int t = 0; t < N_TDM_PAIRS_C; t++)
          tdm_frame_r[t] <= (t == int'(TDM_CLOSE_SLOT_P)) ? tdm_pair_w
                                                          : tdm_stage_r[t];
        tdm_frame_ns_r <= tdm_close_ns_i;
      end
    end
  end : source_latch

  // ---------------------------------------------------------------------- //
  // LOOP, first part: two samples of a beat become pairs {left, right}      //
  // ---------------------------------------------------------------------- //
  //! The samples of a frame go through the channels in turn, starting again with every PDU (IEEE
  //! 1722-2016 7.3.5). A channel's number says whether it is left (even) or right (odd). A last left
  //! channel without a right one makes a pair with silence. KL_chan_map_render counts in the same way.
  //! Channels from N_LB_CH_P on are counted and not kept.
  logic [3:0]  lb_chpos_r;               //! channel of the beat's first sample

  //! channels of the stream; 0, before its first accepted PDU, means 2
  logic [3:0] lb_chans_raw_w;
  always_comb begin : lb_chans_lookup
    lb_chans_raw_w = 4'd0;
    for (int s = 0; s < N_LB_STREAMS_P; s++) begin
      if (32'(lb_tuser_i) == s) lb_chans_raw_w = lb_wire_chans_i[s*4 +: 4];
    end
  end : lb_chans_lookup
  wire [3:0] lb_chans_w = (lb_chans_raw_w == 4'd0) ? 4'd2 : lb_chans_raw_w;

  //! the next channel
  function automatic logic [3:0] lb_chwrap(input logic [3:0] ch,
                                           input logic [3:0] chans);
    lb_chwrap = ((4'(ch + 4'd1)) == chans) ? 4'd0 : 4'(ch + 4'd1);
  endfunction

  //! the queue of a stream's channel
  function automatic logic [LBPW_C-1:0] lb_addr(input logic [3:0] s,
                                                input logic [3:0] c);
    lb_addr = LBPW_C'(32'(s) * LB_PPS_C + (32'(c) >> 1));
  endfunction

  //! the two samples: 24 bits, the first octet on the wire is the highest; the fourth is empty
  wire [23:0] lb_smp0_w = {lb_tdata_i[7:0],   lb_tdata_i[15:8],
                           lb_tdata_i[23:16]};
  wire [23:0] lb_smp1_w = {lb_tdata_i[39:32], lb_tdata_i[47:40],
                           lb_tdata_i[55:48]};
  wire [3:0]  lb_ch0_w  = lb_chpos_r;
  wire [3:0]  lb_ch1_w  = lb_chwrap(lb_ch0_w, lb_chans_w);

  wire lb_ok_w = lb_tvalid_i && (32'(lb_tuser_i) < N_LB_STREAMS_P);
  wire lb_w0_w = lb_ok_w && (32'(lb_ch0_w) < N_LB_CH_P);
  wire lb_w1_w = lb_ok_w && (32'(lb_ch1_w) < N_LB_CH_P);

  //! ---- loopback indexing as PLAIN COMB WIRES (hazard-class hoist) --------
  //! Hazard class: an `automatic` function temporary computed and consumed
  //! INSIDE a clocked process, feeding a RAM write address / lane select /
  //! source index. Vivado has bound such temporaries against a re-timed copy
  //! of an advancing register while Verilator matched the RTL intent - the
  //! VERSION 0x0030 seeder hoist in KL_aecp_response_builder (w_odsd_v /
  //! w_odsd_t, the 0x002D silicon +1-key shift) is the precedent, and the
  //! t532 capture-side find (silicon 2026-08-09: fabric-side map writes and
  //! LOOP taps landing off-by-one against a byte-exact AECP store) is the
  //! same signature on THIS path. lb_addr()/lb_chwrap() are evaluated here
  //! at module scope; every clocked process below indexes ONLY through
  //! these wires, so nothing is left for synthesis to re-time against the
  //! position walk.
  wire [LBPW_C-1:0] lb_a0_w  = lb_addr(lb_tuser_i, lb_ch0_w);
  wire [LBPW_C-1:0] lb_a1_w  = lb_addr(lb_tuser_i, lb_ch1_w);
  wire [3:0]        lb_nxt_w = lb_tlast_i ? 4'd0
                                          : lb_chwrap(lb_ch1_w, lb_chans_w);

  //! a left sample that waits for its right one in the next beat. One is enough, as PDUs do not mix, and it
  //! never outlives its PDU
  logic        stash_vld_r;
  logic [23:0] stash_val_r;
  logic [3:0]  stash_strm_r;

  //! is it the frame's last channel?
  wire lb_last0_w = (32'(lb_ch0_w) == 32'(lb_chans_w) - 1);
  wire lb_last1_w = (32'(lb_ch1_w) == 32'(lb_chans_w) - 1);
  //! the first sample completes a pair: it is a right one, or a left one without a right
  wire cm0_v_w    = lb_w0_w && (lb_ch0_w[0] || lb_last0_w);
  wire [23:0] cm0_l_w = stash_vld_r ? stash_val_r : 24'd0;
  //! a pair is one of four combinations of the beat's {waiting left sample or 0, first, second}
  localparam logic [1:0] CF_STASH_SMP0_C = 2'd0,   //! {waiting, first}
                         CF_SMP0_ZERO_C  = 2'd1,   //! {first, 0}
                         CF_SMP0_SMP1_C  = 2'd2,   //! {first, second}
                         CF_SMP1_ZERO_C  = 2'd3;   //! {second, 0}
  wire [1:0] cm0_form_w = lb_ch0_w[0] ? CF_STASH_SMP0_C : CF_SMP0_ZERO_C;
  wire [LBPW_C-1:0] cm0_addr_w = lb_a0_w;
  //! the second sample goes with the first, or makes a pair with silence, or waits for the next beat
  wire lb_pair01_w = lb_w0_w && lb_w1_w && !lb_ch0_w[0] && !lb_last0_w;
  wire cm1_solo_v_w = !lb_pair01_w && lb_w1_w && !lb_ch1_w[0]
                      && (lb_last1_w || lb_tlast_i);
  wire cm1_v_w    = lb_pair01_w || cm1_solo_v_w;
  wire [1:0] cm1_form_w = lb_pair01_w ? CF_SMP0_SMP1_C : CF_SMP1_ZERO_C;
  wire [LBPW_C-1:0] cm1_addr_w = lb_pair01_w ? lb_a0_w : lb_a1_w;
  wire stash_open_w = !lb_pair01_w && lb_w1_w && !lb_ch1_w[0]
                      && !lb_last1_w && !lb_tlast_i;

  //! the waiting sample's stream is flushed
  logic stash_flush_w;
  always_comb begin : stash_flush_scan
    stash_flush_w = 1'b0;
    for (int s = 0; s < N_LB_STREAMS_P; s++) begin
      if (lb_flush_i[s] && (32'(stash_strm_r) == s)) stash_flush_w = 1'b1;
    end
  end : stash_flush_scan

  //! this beat's stream is flushed: its pairs must not enter the queue just emptied
  logic beat_flush_w;
  always_comb begin : beat_flush_scan
    beat_flush_w = 1'b0;
    for (int s = 0; s < N_LB_STREAMS_P; s++) begin
      if (lb_flush_i[s] && (32'(lb_tuser_i) == s)) beat_flush_w = 1'b1;
    end
  end : beat_flush_scan

  always_ff @(posedge clk_i) begin : loopback_deinterleave
    if (!rst_n) begin
      lb_chpos_r   <= 4'd0;
      loop_fed_r   <= 1'b0;
      stash_vld_r  <= 1'b0;
      stash_val_r  <= 24'd0;
      stash_strm_r <= 4'd0;
    end
    else begin
      //! any beat counts, also of a stream that is not kept
      if (lb_tvalid_i) loop_fed_r <= 1'b1;
      //! the channel moves on with every beat, also of a stream that is not kept
      if (lb_tvalid_i) begin
        lb_chpos_r  <= lb_nxt_w;
        stash_vld_r <= stash_open_w;
        if (stash_open_w) begin
          stash_val_r  <= lb_smp1_w;
          stash_strm_r <= lb_tuser_i;
        end
      end
      if (stash_flush_w) stash_vld_r <= 1'b0;
    end
  end : loopback_deinterleave

  // ---------------------------------------------------------------------- //
  // LOOP, second part: one queue for each pair of channels                  //
  // ---------------------------------------------------------------------- //
  logic [47:0] lb_q_r [LB_PAIRS_C * LB_QDEPTH_C]; //! all queues; read only what was written: no reset
  logic [LB_QPTRW_C-1:0] q_wr_r  [LB_PAIRS_C];
  logic [LB_QPTRW_C-1:0] q_rd_r  [LB_PAIRS_C];
  logic [LB_QPTRW_C:0]   q_cnt_r [LB_PAIRS_C];
  logic [LB_PAIRS_C-1:0] q_fed_r;                //! a sample has come since the last flush
  logic [LB_PAIRS_C-1:0] q_primed_r;             //! a whole PDU has come: samples may be taken
  logic [47:0] lb_hold_r [LB_PAIRS_C];           //! the sample that this walk sends
  //! the recentre: decided for a stream when a PDU begins, carried out for each pair by the next walks
  logic [N_LB_STREAMS_P-1:0] rc_arm_r;           //! asked for; waits for a PDU
  logic [N_LB_STREAMS_P-1:0] rc_dec_r;           //! decided; waits for a walk
  logic [LB_HOLDW_C-1:0]     rc_hold_r [N_LB_STREAMS_P]; //! too few: samples to repeat
  logic [LB_DROPW_C-1:0] rc_drop_r [N_LB_STREAMS_P]; //! too many: samples to drop
  logic [LB_HOLDW_C-1:0]     act_hold_r [LB_PAIRS_C]; //! still to repeat, one each walk
  logic [LB_DROPW_C-1:0] act_drop_r [N_LB_STREAMS_P]; //! to drop in this walk

  //! ---- before the queues ------------------------------------------------
  //! A beat can complete two pairs, and the memory takes one a cycle, so they wait here. An entry says which
  //! of the four combinations a pair is and of which beat; the beat itself is stored once.
  logic [1:0]        skid_form_r [LB_SKID_C];
  logic [1:0]        skid_beat_r [LB_SKID_C];
  logic [LBPW_C-1:0] skid_addr_r [LB_SKID_C];
  logic [3:0]        skid_strm_r [LB_SKID_C];
  logic [LB_SKID_C-1:0] skid_v_r;
  logic [1:0]        skid_wp_r, skid_rp_r;
  logic [2:0]        skid_cnt_r;
  //! the beats: {waiting left sample or 0, first, second}. No reset: a beat is read only through an entry
  //! written with it. A new beat never takes the place of one in use, for each has an entry and there
  //! are as many places as entries.
  logic [71:0]       beat_bank_r [LB_SKID_C];
  logic [1:0]        beat_wp_r;

  //! one entry leaves each cycle; one that a flush has struck out writes nothing
  wire skid_drain_w = (skid_cnt_r != 3'd0);
  wire push_ram_w   = skid_drain_w && skid_v_r[skid_rp_r];
  wire [LBPW_C-1:0] push_pair_w = skid_addr_r[skid_rp_r];
  wire [71:0]       head_beat_w = beat_bank_r[skid_beat_r[skid_rp_r]];
  logic [47:0]      push_data_w;
  always_comb begin : head_commit_word
    unique case (skid_form_r[skid_rp_r])
      CF_STASH_SMP0_C : push_data_w = {head_beat_w[71:48], head_beat_w[47:24]};
      CF_SMP0_ZERO_C  : push_data_w = {head_beat_w[47:24], 24'd0};
      CF_SMP0_SMP1_C  : push_data_w = {head_beat_w[47:24], head_beat_w[23:0]};
      default         : push_data_w = {head_beat_w[23:0],  24'd0};
    endcase
  end : head_commit_word

  //! Is there room for the beat's pairs? If not the new ones are lost and counted. That needs beats less
  //! than eight cycles apart, which a MAC does not make. Pairs lost to a flush are not counted.
  wire [2:0] skid_free_w = 3'(LB_SKID_C) - skid_cnt_r
                           + (skid_drain_w ? 3'd1 : 3'd0);
  wire skid_acc0_w = cm0_v_w && !beat_flush_w && (skid_free_w >= 3'd1);
  wire skid_acc1_w = cm1_v_w && !beat_flush_w
                     && (skid_free_w >= (cm0_v_w ? 3'd2 : 3'd1));
  wire skid_ovf0_w = cm0_v_w && !beat_flush_w && !skid_acc0_w;
  wire skid_ovf1_w = cm1_v_w && !beat_flush_w && !skid_acc1_w;
  //! the first place takes the first sample's pair, or else the second's
  wire enq0_v_w = cm0_v_w ? skid_acc0_w : skid_acc1_w;
  wire [1:0]        enq0_form_w = cm0_v_w ? cm0_form_w : cm1_form_w;
  wire [LBPW_C-1:0] enq0_addr_w = cm0_v_w ? cm0_addr_w : cm1_addr_w;
  wire enq1_v_w = cm0_v_w && skid_acc1_w;
  wire [1:0] skid_wp0_w = skid_wp_r;
  wire [1:0] skid_wp1_w = skid_wp_r + 2'd1;
  wire [1:0] skid_enq_n_w = 2'(enq0_v_w) + 2'(enq1_v_w);

  //! entries that a flush strikes out
  logic [LB_SKID_C-1:0] skid_kill_w;
  always_comb begin : skid_kill_scan
    skid_kill_w = '0;
    for (int k = 0; k < int'(LB_SKID_C); k++) begin
      for (int s = 0; s < N_LB_STREAMS_P; s++) begin
        if (skid_v_r[k] && lb_flush_i[s] && (32'(skid_strm_r[k]) == s))
          skid_kill_w[k] = 1'b1;
      end
    end
  end : skid_kill_scan

  // ---- the walk's states -------------------------------------------------- //
  typedef enum logic [1:0] {
    CM_IDLE_S,     //! waits for a media tick
    CM_POP_S,      //! takes one sample from every LOOP queue
    CM_STEP_S,     //! gives out the pair of a slot
    CM_GAP_S       //! waits GAP_CYC_P cycles
  } cstate_t;

  cstate_t                st_r;
  logic                   tick_pend_r;   //! a tick waits for its walk
  logic                   tick_late_r;   //! it came during the walk before
  logic [LB_POPW_C-1:0]   pop_idx_r;     //! the queue whose turn it is
  wire  [LBPW_C-1:0]      pop_pair_w = pop_idx_r[LBPW_C-1:0];
  wire pop_visit_w = (st_r == CM_POP_S) && (32'(pop_idx_r) < LB_PAIRS_C);
  //! A queue gives nothing before its stream's first whole PDU: taken earlier, the samples would run out
  //! while the PDU still arrives
  wire [LB_QPTRW_C:0] pop_cnt_w = q_cnt_r[pop_pair_w];
  //! a recentre repeats: nothing is taken, and no count moves
  wire pop_hold_w = pop_visit_w && (act_hold_r[pop_pair_w] != '0);
  wire pop_act_w = pop_visit_w && q_primed_r[pop_pair_w]
                   && (pop_cnt_w != '0) && !pop_hold_w;
  //! a recentre drops, but never the queue's last sample
  wire [LB_QPTRW_C:0] pop_drop_n_w =
      ((LB_QPTRW_C+1)'(act_drop_r[32'(pop_pair_w) / LB_PPS_C]) < pop_cnt_w)
          ? (LB_QPTRW_C+1)'(act_drop_r[32'(pop_pair_w) / LB_PPS_C]) : pop_cnt_w - 1'b1;
  //! empty at a tick: the last sample is repeated and counted
  wire pop_dup_w = pop_visit_w && q_primed_r[pop_pair_w]
                   && q_fed_r[pop_pair_w] && (pop_cnt_w == '0) && !pop_hold_w;
  //! where to read, and how many samples leave
  wire [LB_QPTRW_C-1:0] pop_rd_w = q_rd_r[pop_pair_w]
                                   + LB_QPTRW_C'(pop_drop_n_w);
  wire [LB_QPTRW_C:0]   pop_n_w  = (LB_QPTRW_C+1)'(1)
                                   + pop_drop_n_w;
  wire [LBPW_C+LB_QPTRW_C-1:0] pop_raddr_w  = {pop_pair_w, pop_rd_w};
  wire [LBPW_C+LB_QPTRW_C-1:0] push_waddr_w = {push_pair_w,
                                               q_wr_r[push_pair_w]};

  //! a sample arrives, counted after the one taken in the same cycle from the same queue
  wire push_same_w = push_ram_w && pop_act_w && (push_pair_w == pop_pair_w);
  wire [LB_QPTRW_C:0] push_pop_n_w = push_same_w ? pop_n_w : '0;
  wire [LB_QPTRW_C:0] push_cnt1_w = q_cnt_r[push_pair_w] - push_pop_n_w;
  wire push_drop_w = push_ram_w && (32'(push_cnt1_w) == LB_QDEPTH_C);
  wire [LB_QPTRW_C-1:0] push_rd1_w = q_rd_r[push_pair_w]
                                     + LB_QPTRW_C'(push_pop_n_w);

  //! a PDU of the stream has ended
  logic [LB_PAIRS_C-1:0] prime_set_w;
  always_comb begin : prime_set_scan
    prime_set_w = '0;
    for (int pp = 0; pp < int'(LB_PAIRS_C); pp++) begin
      if (lb_ok_w && lb_tlast_i && (32'(lb_tuser_i) == pp / int'(LB_PPS_C)))
        prime_set_w[pp] = 1'b1;
    end
  end : prime_set_scan

  logic [LB_PAIRS_C-1:0] flush_clr_w;
  always_comb begin : flush_clr_scan
    flush_clr_w = '0;
    for (int pp = 0; pp < int'(LB_PAIRS_C); pp++) begin
      for (int s = 0; s < N_LB_STREAMS_P; s++) begin
        if (lb_flush_i[s] && (s == pp / int'(LB_PPS_C)))
          flush_clr_w[pp] = 1'b1;
      end
    end
  end : flush_clr_scan

  //! The recentre is decided at a PDU's first beat, by what is left of the PDU before: a walk during the
  //! new one then cannot disturb the count. The stream's first pair decides for all its pairs, so they
  //! stay together.
  logic lb_sof_r;                                //! the next beat begins a PDU
  wire [LBPW_C-1:0]   rc_pair_w  = lb_addr(lb_tuser_i, 4'd0);
  wire [LB_QPTRW_C:0] rc_left_w  = q_cnt_r[rc_pair_w];
  wire rc_pdu_start_w = lb_ok_w && lb_sof_r;
  wire rc_short_w     = (32'(rc_left_w) < LB_LEFT_C);
  wire rc_over_w      = (32'(rc_left_w) > LB_LEFT_C);
  wire [LB_HOLDW_C-1:0] rc_hold_n_w = rc_short_w
                          ? LB_HOLDW_C'(LB_LEFT_C - 32'(rc_left_w)) : '0;
  wire [LB_DROPW_C-1:0] rc_drop_n_w = rc_over_w
                          ? LB_DROPW_C'(32'(rc_left_w) - LB_LEFT_C) : '0;
  //! all pairs of a stream act in the same walks
  wire walk_start_w = (st_r == CM_IDLE_S) && tick_pend_r;

  //! up to three samples can be lost in a cycle: one from a full queue, two before it
  wire [1:0] skip_inc_w = 2'(push_drop_w) + 2'(skid_ovf0_w)
                          + 2'(skid_ovf1_w);
  wire [16:0] skip_sum_w = 17'(lb_skip_cnt_o) + 17'(skip_inc_w);
  wire [16:0] dup_sum_w  = 17'(lb_dup_cnt_o) + 17'(pop_dup_w);

  always_ff @(posedge clk_i) begin : beat_bank_write
    if (enq0_v_w) beat_bank_r[beat_wp_r] <= {cm0_l_w, lb_smp0_w, lb_smp1_w};
  end : beat_bank_write

  //! a sample read from the memory arrives one cycle later
  logic [47:0]       q_rdata_r;
  logic              pop_ret_v_r;
  logic [LBPW_C-1:0] pop_ret_pair_r;

  always_ff @(posedge clk_i) begin : loop_queue_engine
    if (!rst_n) begin
      for (int pp = 0; pp < int'(LB_PAIRS_C); pp++) begin
        q_wr_r[pp]     <= '0;
        q_rd_r[pp]     <= '0;
        q_cnt_r[pp]    <= '0;
        lb_hold_r[pp]  <= 48'd0;
        act_hold_r[pp] <= '0;
      end
      for (int s = 0; s < N_LB_STREAMS_P; s++) begin
        rc_hold_r[s] <= '0;
        rc_drop_r[s] <= '0;
        act_drop_r[s] <= '0;
      end
      q_fed_r        <= '0;
      q_primed_r     <= '0;
      lb_sof_r       <= 1'b1;
      rc_arm_r       <= '0;
      rc_dec_r       <= '0;
      skid_v_r       <= '0;
      //! functionally invisible (a descriptor is read only once written):
      //! with the loopback feed tied off, these never-written arrays send
      //! Verilator 5.050's gate optimiser into an internal error
      //! (V3Gate.cpp:986) unless they take a reset
      for (int k = 0; k < int'(LB_SKID_C); k++) begin
        skid_form_r[k] <= '0;
        skid_beat_r[k] <= '0;
      end
      beat_wp_r      <= 2'd0;
      skid_wp_r      <= 2'd0;
      skid_rp_r      <= 2'd0;
      skid_cnt_r     <= 3'd0;
      q_rdata_r      <= 48'd0;
      pop_ret_v_r    <= 1'b0;
      pop_ret_pair_r <= '0;
      lb_dup_cnt_o   <= 16'd0;
      lb_skip_cnt_o  <= 16'd0;
    end
    else begin
      //! ---- up to two entries come, one leaves ----------------------------
      if (enq0_v_w) begin
        skid_form_r[skid_wp0_w] <= enq0_form_w;
        skid_beat_r[skid_wp0_w] <= beat_wp_r;
        skid_addr_r[skid_wp0_w] <= enq0_addr_w;
        skid_strm_r[skid_wp0_w] <= lb_tuser_i;
        beat_wp_r               <= beat_wp_r + 2'd1;
      end
      if (enq1_v_w) begin
        skid_form_r[skid_wp1_w] <= cm1_form_w;
        skid_beat_r[skid_wp1_w] <= beat_wp_r;
        skid_addr_r[skid_wp1_w] <= cm1_addr_w;
        skid_strm_r[skid_wp1_w] <= lb_tuser_i;
      end
      skid_wp_r  <= skid_wp_r + 2'(skid_enq_n_w);
      skid_rp_r  <= skid_rp_r + (skid_drain_w ? 2'd1 : 2'd0);
      skid_cnt_r <= skid_cnt_r + 3'(skid_enq_n_w)
                    - (skid_drain_w ? 3'd1 : 3'd0);
      //! first the one that leaves, then the flush, then the new ones, which may take the same place
      skid_v_r <= ((skid_v_r
                    & ~(skid_drain_w ? (LB_SKID_C)'(1) << skid_rp_r : '0)
                    & ~skid_kill_w)
                   | (enq0_v_w ? (LB_SKID_C)'(1) << skid_wp0_w : '0)
                   | (enq1_v_w ? (LB_SKID_C)'(1) << skid_wp1_w : '0));

      //! ---- the memory: one write, one read ---------------------------------
      if (push_ram_w) lb_q_r[LB_QAW_C'(push_waddr_w)] <= push_data_w;
      q_rdata_r      <= lb_q_r[LB_QAW_C'(pop_raddr_w)];
      pop_ret_v_r    <= pop_act_w && !flush_clr_w[pop_pair_w];
      pop_ret_pair_r <= pop_pair_w;

      //! ---- first a sample leaves, then one arrives --------------------------
      if (pop_act_w) begin
        q_rd_r[pop_pair_w]  <= pop_rd_w + 1'b1;
        q_cnt_r[pop_pair_w] <= pop_cnt_w - pop_n_w;
      end
      if (push_ram_w) begin
        q_wr_r[push_pair_w] <= q_wr_r[push_pair_w] + 1'b1;
        if (push_drop_w) q_rd_r[push_pair_w] <= push_rd1_w + 1'b1;
        q_cnt_r[push_pair_w] <= push_drop_w ? push_cnt1_w
                                            : push_cnt1_w + 1'b1;
        q_fed_r[push_pair_w] <= 1'b1;
      end
      q_primed_r <= (q_primed_r | prime_set_w) & ~flush_clr_w;

      //! ---- the recentre -----------------------------------------------------
      //! A pulse on a PDU's first beat waits for the next one. A stream without a whole PDU ignores it
      if (lb_tvalid_i) lb_sof_r <= lb_tlast_i;
      for (int s = 0; s < N_LB_STREAMS_P; s++) begin
        if (rc_arm_r[s] && rc_pdu_start_w && (32'(lb_tuser_i) == s)) begin
          rc_arm_r[s]  <= 1'b0;
          rc_dec_r[s]  <= 1'b1;
          rc_hold_r[s] <= rc_hold_n_w;
          rc_drop_r[s] <= rc_drop_n_w;
        end else if (walk_start_w) begin
          rc_dec_r[s]  <= 1'b0;
        end
        if (walk_start_w) act_drop_r[s] <= rc_dec_r[s] ? rc_drop_r[s] : '0;
        if (lb_recentre_i[s] && q_primed_r[s * LB_PPS_C]) rc_arm_r[s] <= 1'b1;
        if (lb_flush_i[s]) begin
          rc_arm_r[s] <= 1'b0;
          rc_dec_r[s] <= 1'b0;
          act_drop_r[s] <= '0;
        end
      end
      if (walk_start_w) begin
        for (int pp = 0; pp < int'(LB_PAIRS_C); pp++) begin
          if (rc_dec_r[pp / int'(LB_PPS_C)]) begin
            act_hold_r[pp] <= rc_hold_r[pp / int'(LB_PPS_C)];
          end
        end
      end
      if (pop_hold_w) act_hold_r[pop_pair_w] <= act_hold_r[pop_pair_w] - 1'b1;

      if (pop_ret_v_r) lb_hold_r[pop_ret_pair_r] <= q_rdata_r;

      lb_dup_cnt_o  <= dup_sum_w[16]  ? 16'hFFFF : dup_sum_w[15:0];
      lb_skip_cnt_o <= skip_sum_w[16] ? 16'hFFFF : skip_sum_w[15:0];

      //! ---- a flush, last so that it wins -------------------------------------
      for (int pp = 0; pp < int'(LB_PAIRS_C); pp++) begin
        if (flush_clr_w[pp]) begin
          q_wr_r[pp]    <= '0;
          q_rd_r[pp]    <= '0;
          q_cnt_r[pp]   <= '0;
          q_fed_r[pp]   <= 1'b0;
          lb_hold_r[pp] <= 48'd0;
          act_hold_r[pp] <= '0;
        end
      end
    end
  end : loop_queue_engine

  // ---------------------------------------------------------------------- //
  // TDM: the frame of a walk, and frames repeated or lost                    //
  // ---------------------------------------------------------------------- //
  logic [SLOTW_C-1:0] slot_r;            //! the slot whose turn it is

  //! the frame is taken in the cycle of the tick; for a tick that came during a walk, when its own begins
  wire tdm_snap_w = (st_r == CM_IDLE_S) && (tick_pend_r ? tick_late_r : tick_i);

  // ---------------------------------------------------------------------- //
  // TDM junction slip counters: a frequency-phase detector on the frame     //
  // bank's publishes (fsync grid) vs the walk's snapshots (media grid).     //
  // The frame marker is the frame close, the publish itself, and the        //
  // consume is the snapshot, so the pair counts the walk's own slips: a     //
  // snapshot finding no frame published since the last is a dup (the walk  //
  // repeats a frame), a publish landing on an unread one is a skip (no walk //
  // read that frame). Rate accounting only - which slots a walk maps does   //
  // not matter, so this stays honest for every map. Counts gate on          //
  // tdm_fed_r so a bench with no TDM feed reads 0/0 rather than a dup per   //
  // tick forever. Saturating like the LOOP counters; with aligned grids     //
  // both stay at ZERO - the #74 acceptance state. Until #617 the marker was //
  // the slot-0 write and the consume the tick: the same rate, at an instant //
  // three TDM8 pair periods from the one the walk crosses, so a lock parked //
  // on the walk's crossing repeated and skipped frames while the pair read  //
  // static.                                                                 //
  //                                                                         //
  // COINCIDENCE (#74 item 2). A snapshot and a close in the same cycle: the //
  // snapshot takes the frame published before, when there is one, and the  //
  // coincident close pends in its place - which is what the walk bank does  //
  // on that edge. The law until #74 item 2 cleared pend instead, dropping a //
  // marker uncounted. A free-running grid dithering across the tick then    //
  // counted about a dozen dups per real slip and read a skip-direction slip //
  // as dups with no skip; a loop locked with the marker on the tick         //
  // chattered thousands of dups per 0.2 s (PR #323 [R1]). Carried over, a   //
  // passage whose marker dithers between two adjacent cycles counts once,   //
  // in its direction (tb/verilator/media_grid_align [G9]); a wider dither   //
  // on the way through adds balanced dup/skip pairs. What keeps the LOCK    //
  // clean is the other half: milan_datapath hands KL_media_grid_align this  //
  // same close as its frame marker and the tick one cycle late, and the     //
  // aligner parks the lock a keep-off (256 cycles) either side of the       //
  // walk's crossing, so a lock never dithers across it and a real step      //
  // slip there counts exactly once ([G7]/[G8] grade the default keep-off).  //
  // ---------------------------------------------------------------------- //
  logic tdm_fed_r        /* verilator public_flat_rd */;
  logic tdm_frame_pend_r /* verilator public_flat_rd */;

  always_ff @(posedge clk_i) begin : tdm_slip_count
    if (!rst_n) begin
      tdm_fed_r        <= 1'b0;
      tdm_frame_pend_r <= 1'b0;
      tdm_dup_cnt_o    <= 16'd0;
      tdm_skip_cnt_o   <= 16'd0;
    end
    else begin
      unique case ({tdm_close_w, tdm_snap_w})
        2'b10: begin
          tdm_fed_r        <= 1'b1;
          tdm_frame_pend_r <= 1'b1;
          if (tdm_frame_pend_r && tdm_skip_cnt_o != 16'hFFFF)
            tdm_skip_cnt_o <= tdm_skip_cnt_o + 16'd1;
        end
        2'b01: begin
          tdm_frame_pend_r <= 1'b0;
          if (tdm_fed_r && !tdm_frame_pend_r && tdm_dup_cnt_o != 16'hFFFF)
            tdm_dup_cnt_o <= tdm_dup_cnt_o + 16'd1;
        end
        2'b11: begin
          tdm_fed_r        <= 1'b1;
          tdm_frame_pend_r <= tdm_frame_pend_r;
        end
        default: ;
      endcase
    end
  end : tdm_slip_count

  //! The walk's own copy, so that a frame completed during the walk does not mix with it. If no frame waits
  //! and one completes in the very cycle of the tick, that one is taken a cycle later, still long before
  //! the first slot. The counts above follow the same rule.
  logic [47:0] tdm_walk_r [N_TDM_PAIRS_C];
  logic        tdm_snap_late_r;          //! the frame comes a cycle later
  wire         tdm_snap_take_w = tdm_snap_w && tdm_close_w && !tdm_frame_pend_r;

  always_ff @(posedge clk_i) begin : tdm_walk_snapshot
    if (!rst_n) begin
      tdm_snap_late_r <= 1'b0;
      for (int t = 0; t < N_TDM_PAIRS_C; t++) tdm_walk_r[t] <= '0;
      tdm_walk_ns_o[31:0] <= '0;
    end
    else begin
      tdm_snap_late_r <= tdm_snap_take_w;
      //! the time goes with its frame (#632)
      if ((tdm_snap_w && !tdm_snap_take_w) || tdm_snap_late_r) begin
        for (int t = 0; t < N_TDM_PAIRS_C; t++) tdm_walk_r[t] <= tdm_frame_r[t];
        tdm_walk_ns_o[31:0] <= tdm_frame_ns_r;
      end
    end
  end : tdm_walk_snapshot

  // ---------------------------------------------------------------------- //
  // What the slot's two channels send                                       //
  // ---------------------------------------------------------------------- //
  wire [12:0] ent_l_w = map_r[{slot_r, 1'b0}];
  wire [12:0] ent_r_w = map_r[{slot_r, 1'b1}];

  //! Every sample a channel can send, in one table: 0 silence, 1 and 2 the I2S pair, 3 the tone, then the
  //! TDM pairs, then the LOOP pairs. A map entry becomes one row number, so a channel is one selection
  //! and not three behind each other.
  localparam int unsigned CAND_TDM_C  = 4;                     //! the first TDM row
  localparam int unsigned CAND_LOOP_C = CAND_TDM_C + 2 * N_TDM_PAIRS_C;
  localparam int unsigned N_CAND_C    = CAND_LOOP_C + 2 * LB_PAIRS_C;
  localparam int unsigned CANDW_C     = $clog2(N_CAND_C);
  logic [23:0] cand_w [N_CAND_C];
  always_comb begin : source_table
    cand_w[0] = 24'd0;
    {cand_w[1], cand_w[2]} = i2s_hold_r;
    cand_w[3] = tone_smp_i;
    for (int p = 0; p < int'(N_TDM_PAIRS_C); p++)
      {cand_w[CAND_TDM_C + 2*p], cand_w[CAND_TDM_C + 2*p + 1]} = tdm_walk_r[p];
    for (int q = 0; q < int'(LB_PAIRS_C); q++)
      {cand_w[CAND_LOOP_C + 2*q], cand_w[CAND_LOOP_C + 2*q + 1]} = lb_hold_r[q];
  end : source_table

  //! the row of a map entry; silence for an entry that is off, or names what this build does not have
  function automatic logic [CANDW_C-1:0] source_row(input logic [12:0] e);
    logic        half_f;
    logic [3:0]  idxh_f, idx_f;
    logic        lbok_f;
    begin
      half_f = e[11]; idxh_f = e[7:4]; idx_f = e[3:0];
      lbok_f = (32'(idxh_f) < N_LB_STREAMS_P) && (32'(idx_f) < LB_PPS_C);
      unique case (e[12] ? e[10:8] : 3'd0)
        SRC_I2S_C : source_row = CANDW_C'(1 + 32'(half_f));
        SRC_TDM_C : source_row = (32'(idx_f) < N_TDM_PAIRS_C)
                                 ? CANDW_C'(CAND_TDM_C + 2 * 32'(idx_f)
                                            + 32'(half_f))
                                 : '0;
        SRC_TONE_C: source_row = CANDW_C'(3);
        SRC_LOOP_C: source_row = lbok_f
                                 ? CANDW_C'(CAND_LOOP_C
                                            + 2 * (32'(idxh_f) * LB_PPS_C
                                                   + 32'(idx_f))
                                            + 32'(half_f))
                                 : '0;
        default   : source_row = '0;
      endcase
    end
  endfunction

  wire [CANDW_C-1:0] row_l_w = source_row(ent_l_w);
  wire [CANDW_C-1:0] row_r_w = source_row(ent_r_w);
  wire [23:0] out_l_w = (32'(row_l_w) < N_CAND_C) ? cand_w[row_l_w] : 24'd0;
  wire [23:0] out_r_w = (32'(row_r_w) < N_CAND_C) ? cand_w[row_r_w] : 24'd0;

  wire input_step_done_w;
  wire [23:0] input_pair_l_w, input_pair_r_w;
  //! With INPUT_LOOPBACK_P a slot has two more steps, one read of the input buffer for each half. The buffer
  //! is on the upper bits of lb_tdata_i and tdm_walk_ns_o, so that a build without it keeps its ports.
  if (INPUT_LOOPBACK_P != 0) begin : g_input_loopback
    wire [23:0] input_sample_i = lb_tdata_i[87:64];
    wire input_capture_o, input_read_o;
    wire [5:0] input_addr_o;
    assign tdm_walk_ns_o[39:32] = {input_capture_o, input_read_o, input_addr_o};
    typedef enum logic [1:0] { INPUT_REQ_S, INPUT_LEFT_S, INPUT_RIGHT_S } input_state_t;
    input_state_t input_state_r;
    logic [23:0] input_left_r, input_right_r;
    logic input_left_select_r, input_right_select_r;
    logic [5:0] input_right_addr_r;
    wire input_right_w = (input_state_r == INPUT_LEFT_S);
    assign input_step_done_w = (input_state_r == INPUT_RIGHT_S);
    assign input_pair_l_w = input_left_r;
    assign input_pair_r_w = input_right_select_r ? input_sample_i : input_right_r;
    assign input_capture_o = (st_r == CM_POP_S) && (pop_idx_r == '0);
    assign input_read_o = (st_r == CM_STEP_S) && !input_step_done_w;
    assign input_addr_o = input_right_w ? input_right_addr_r
        : {ent_l_w[6:4], ent_l_w[1:0], ent_l_w[11]};
    always_ff @(posedge clk_i) begin : input_pair_read
      if (!rst_n) begin
        input_state_r <= INPUT_REQ_S;
        input_left_r <= '0;
        input_right_r <= '0;
        input_right_addr_r <= '0;
        input_left_select_r <= 1'b0;
        input_right_select_r <= 1'b0;
      end else if (st_r == CM_STEP_S) begin
        case (input_state_r)
          INPUT_REQ_S: begin
            input_left_r <= out_l_w;
            input_right_r <= out_r_w;
            input_right_addr_r <= {ent_r_w[6:4], ent_r_w[1:0], ent_r_w[11]};
            input_left_select_r <= ent_l_w[12] && (ent_l_w[10:8] == 3'd6)
                                   && !ent_l_w[7] && (ent_l_w[3:2] == '0);
            input_right_select_r <= ent_r_w[12] && (ent_r_w[10:8] == 3'd6)
                                    && !ent_r_w[7] && (ent_r_w[3:2] == '0);
            input_state_r <= INPUT_LEFT_S;
          end
          INPUT_LEFT_S: begin
            if (input_left_select_r) input_left_r <= input_sample_i;
            input_state_r <= INPUT_RIGHT_S;
          end
          default: input_state_r <= INPUT_REQ_S;
        endcase
      end
    end : input_pair_read
  end else begin : g_no_input_loopback
    assign input_step_done_w = 1'b1;
    assign input_pair_l_w = '0;
    assign input_pair_r_w = '0;
  end

  logic [$clog2(GAP_CYC_P+1)-1:0] gap_r;
  wire  last_slot_w = (32'(slot_r) == N_SLOTS_P - 1);

  always_ff @(posedge clk_i) begin : emit_engine
    if (!rst_n) begin
      st_r         <= CM_IDLE_S;
      tick_pend_r  <= 1'b0;
      tick_late_r  <= 1'b0;
      slot_r       <= '0;
      pop_idx_r    <= '0;
      gap_r        <= '0;
      pair_valid_o <= 1'b0;
      pair_slot_o  <= '0;
      pair_l_o     <= '0;
      pair_r_o     <= '0;
    end
    else begin
      unique case (st_r)
        CM_IDLE_S : begin
          pair_valid_o <= 1'b0;
          if (tick_pend_r) begin
            tick_pend_r <= 1'b0;           //! a tick in this cycle sets it again below
            slot_r      <= '0;
            pop_idx_r   <= '0;
            st_r        <= CM_POP_S;
          end
        end

        //! one queue a cycle, and one cycle for the last sample to arrive
        CM_POP_S : begin
          if (32'(pop_idx_r) == LB_PAIRS_C) st_r <= CM_STEP_S;
          else                              pop_idx_r <= pop_idx_r + 1'b1;
        end

        //! every slot, also a silent one: a talker with a missing pair would send no frame at all, and
        //! Milan v1.2 5.3.7.3 wants a bound output to stream
        CM_STEP_S : begin
          pair_valid_o <= 1'b1;
          pair_slot_o  <= 5'(slot_r);
          pair_l_o     <= out_l_w;
          pair_r_o     <= out_r_w;
          gap_r        <= ($clog2(GAP_CYC_P+1))'(GAP_CYC_P);
          st_r         <= CM_GAP_S;
          if (INPUT_LOOPBACK_P != 0) begin
            if (input_step_done_w) begin
              pair_l_o <= input_pair_l_w;
              pair_r_o <= input_pair_r_w;
            end else begin
              pair_valid_o <= 1'b0;
              pair_slot_o <= pair_slot_o;
              pair_l_o <= pair_l_o;
              pair_r_o <= pair_r_o;
              gap_r <= gap_r;
              st_r <= CM_STEP_S;
            end
          end
        end
        CM_GAP_S : begin
          pair_valid_o <= 1'b0;
          if (gap_r == '0) begin
            if (last_slot_w) st_r <= CM_IDLE_S;
            else begin
              slot_r <= slot_r + 1'b1;
              st_r   <= CM_STEP_S;
            end
          end
          else gap_r <= gap_r - 1'b1;
        end

        default : st_r <= CM_IDLE_S;
      endcase

      //! after the case, so that a tick is never lost. A tick is late when a walk runs or another tick waits

      if (tick_i) begin
        tick_pend_r <= 1'b1;
        tick_late_r <= (st_r != CM_IDLE_S) || tick_pend_r;
      end
    end
  end : emit_engine


endmodule

`default_nettype wire
