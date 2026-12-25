/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
//---------------------------------------------------------------------------//
//  File        : adp_tx_arbiter.sv
//  Project     : Milan ADP  (MAC TX integration)
//
//  Description : Two-input AXI4-Stream *packet* arbiter that merges two
//                frame streams (`s_data`, `s_adp`) into one (`m`). It grants
//                at frame boundaries and locks the granted source until its
//                `tlast`, so **a frame is never interrupted mid-packet**: a
//                frame from either input starts only at the other's frame
//                boundary. milan_datapath uses it for every merge of the MAC
//                TX trunk; each instance states which class each input
//                carries and HI_SRC_P which of the two ranks first.
//
//                Arbitration is strict priority (IEEE 802.1Q-2022 8.6.8.1):
//                when both sources present a first beat at a frame boundary,
//                the source HI_SRC_P names is granted, every time. The other
//                source is granted only at a boundary where the higher one
//                presents nothing, so it waits for at most the frame in
//                flight plus whatever the higher source sends back to back.
//                The higher source's own bound is the frame in flight: no
//                frame is cut for it.
//
//  Latency     : combinational grant (no start-of-frame bubble); fully
//                back-pressure safe — `m.tready` is routed only to the granted
//                source, the other source sees `tready = 0`.
//
//  Robustness  : the lock is supervised. A granted source that goes silent
//                mid-frame (no beat for 2^TO_LOG2_P cycles with `tvalid` low)
//                would otherwise hold the grant FOREVER and every source
//                behind this mux is dead with it (four of these are cascaded
//                into the one MAC TX trunk; the 07-29 silicon wedge
//                class: all TX stops, RX perfect, no reset reaches the lock).
//                On that timeout the arbiter closes the open frame itself
//                (one injected zero-data `tlast` beat), releases the lock and
//                pulses `abort_evt_o`. HONEST BOUND: the MAC recomputes a
//                VALID CRC over the truncated bytes (with_preamble_crc=True),
//                so the closed frame egresses as a well-formed L2 runt with a
//                zeroed tail — one malformed-content frame per abort event
//                (an AVTP listener sees a sequence step), traded against a
//                permanently dead port. The same counter expiring with
//                `tvalid` HIGH means the stall is downstream — nothing to
//                release, so it only pulses `stall_evt_o`: the two pulses
//                are the H1-vs-H2 verdict the wedge forensics lacked. A
//                flush whose injected beat is itself refused for a further
//                whole window reports `stall_evt_o` too — the block is
//                below, and the abort verdict alone would misattribute it.
//                Under `recovery_i` (a reset the datapath holds the MAC in)
//                only the abort is timed: the stall verdict, an injected
//                beat's included, is paused, and an abandoned frame is still
//                closed inside the reset.
//---------------------------------------------------------------------------//

`default_nettype none

module adp_tx_arbiter #(
    parameter int DATA_WIDTH = 64,
    parameter int KEEP_WIDTH = DATA_WIDTH/8,
    parameter bit HI_SRC_P   = 0,          //! the source a contested frame boundary
                                           //! grants: 0 = s_data, 1 = s_adp
    parameter bit DRAIN_ABORT_P = 0,       //! upstream can resume an interrupted frame
    parameter int TO_LOG2_P  = 17          //! lock watchdog: 2^N cycles without
                                           //! an accepted beat (~2.6 ms at
                                           //! 50 MHz). A refused first beat
                                           //! may legally wait for the higher
                                           //! classes' bound, so each instance
                                           //! states its margin to that bound
)(
    input  wire                    clk_i,
    input  wire                    rst_n,
    input  wire                    recovery_i, //! deliberate MAC backpressure: only an abandoned frame is timed
    //! the lower source (the one HI_SRC_P does not name) may start a frame.
    //! Read only at a frame boundary, so a frame in flight is never cut
    //! (KL_mac_tx_gate at the MAC boundary, #1118); tie 1 where nothing gates
    input  wire                    lo_open_i,
    //! the lower source's frame closed at the output this clock: its last
    //! beat, or the watchdog's injected close, was accepted
    output wire                    lo_last_o,

    // ---- input 0 (ranks first when HI_SRC_P = 0) ----
    input  wire [DATA_WIDTH-1:0]   s_data_tdata,
    input  wire [KEEP_WIDTH-1:0]   s_data_tkeep,
    input  wire                    s_data_tvalid,
    input  wire                    s_data_tlast,
    output wire                    s_data_tready,

    // ---- input 1 (ranks first when HI_SRC_P = 1) ----
    input  wire [DATA_WIDTH-1:0]   s_adp_tdata,
    input  wire [KEEP_WIDTH-1:0]   s_adp_tkeep,
    input  wire                    s_adp_tvalid,
    input  wire                    s_adp_tlast,
    output wire                    s_adp_tready,

    // ---- output: towards the MAC ----
    output wire [DATA_WIDTH-1:0]   m_tdata,
    output wire [KEEP_WIDTH-1:0]   m_tkeep,
    output wire                    m_tvalid,
    output wire                    m_tlast,
    input  wire                    m_tready,

    // ---- lock supervision (A_TXARB_DIAG 0x784) ----
    output wire                    diag_locked_o,  //! live: a grant is held
    output logic                   abort_evt_o,    //! pulse: source went silent
                                                   //! mid-frame, frame closed +
                                                   //! lock released here
    output logic                   stall_evt_o     //! pulse: downstream refused
                                                   //! a presented beat for the
                                                   //! whole window (nothing to
                                                   //! release — the block is
                                                   //! BELOW this mux)
);

  // sel: 0 = datapath, 1 = adp
  logic locked_r;       //! a source is granted and being forwarded until tlast
  logic sel_r;          //! the granted source while locked
  logic flush_r;        //! closing an abandoned frame with an injected tlast
  logic [TO_LOG2_P:0] to_cnt_r;  //! cycles the held lock has made no progress

  // Combinational grant: while locked keep sel_r; else pick a valid source,
  // HI_SRC_P's when both are valid (strict priority). A closed lo_open_i
  // hides the lower source's first beat; a locked frame never reads it.
  logic [1:0] drain_r;
  wire lo_held_w  = !locked_r && !lo_open_i;
  wire data_valid = s_data_tvalid && !drain_r[0] && !(lo_held_w && HI_SRC_P);
  wire adp_valid  = s_adp_tvalid && !drain_r[1] && !(lo_held_w && !HI_SRC_P);
  logic gsel;           //! source selected this cycle
  logic active;         //! a source is selected (locked or a fresh grant)
  always_comb begin
    gsel   = sel_r;
    active = locked_r;
    if (!locked_r) begin
      active = data_valid | adp_valid;
      if (data_valid && adp_valid) gsel = HI_SRC_P;  // both -> the higher
      else if (adp_valid)             gsel = 1'b1;
      else                               gsel = 1'b0;
    end
  end

  // Output mux + per-source ready routing. While flushing, the injected beat
  // owns the bus: tvalid/tlast forced, keep forced full (the frame is already
  // lost to FCS — the beat exists only to close it), and neither source may
  // slip a beat in underneath.
  assign m_tvalid      = (active & (gsel ? adp_valid : data_valid)) | flush_r;
  assign m_tdata       = flush_r ? '0 : (gsel ? s_adp_tdata : s_data_tdata);
  assign m_tkeep       = flush_r ? {KEEP_WIDTH{1'b1}}
                                 : (gsel ? s_adp_tkeep : s_data_tkeep);
  assign m_tlast       = (gsel ? s_adp_tlast : s_data_tlast) | flush_r;
  assign s_data_tready = drain_r[0] | (active & ~gsel & m_tready & ~flush_r);
  assign s_adp_tready  = drain_r[1] | (active &  gsel & m_tready & ~flush_r);

  assign diag_locked_o = locked_r;
  assign lo_last_o     = m_tvalid & m_tready & m_tlast & (gsel != HI_SRC_P);

  wire beat_accepted = m_tvalid & m_tready;
  wire src_tvalid_w  = gsel ? s_adp_tvalid : s_data_tvalid;  //! the held source
  wire to_expired_w  = to_cnt_r[TO_LOG2_P];

  always_ff @(posedge clk_i) begin : lock_fsm
    if (!rst_n) begin
      locked_r <= 1'b0; sel_r <= 1'b0;
      flush_r  <= 1'b0; to_cnt_r <= '0; drain_r <= '0;
      abort_evt_o <= 1'b0; stall_evt_o <= 1'b0;
    end else begin
      abort_evt_o <= 1'b0;
      stall_evt_o <= 1'b0;

      // A watchdog close terminates the downstream packet. Only the producer's
      // accepted last beat ends its local drain. The other input remains usable.
      if (s_data_tvalid && s_data_tready && s_data_tlast) drain_r[0] <= 1'b0;
      if (s_adp_tvalid && s_adp_tready && s_adp_tlast) drain_r[1] <= 1'b0;

      // lock on the first ACCEPTED beat. Lock-at-presentation was tried
      // (2026-07-29, to pin the AXIS no-mutation-under-stall rule) and
      // WITHDRAWN the same day: under the control lane's 512-cycle IFG
      // gasket the first PRESENTER captured the mux for the whole stall
      // (convoy through the cascade), de-prioritizing the ACMP walker's
      // responses enough that its single-FSM front-end ate every other
      // inbound command (milan_dp nxn E3-unbind + TRAP-1, desk bisect).
      // Accept-locking decides the grant at stall END: strict priority over
      // whoever is present on the accepting cycle, so a higher source that
      // arrives during the stall takes that boundary (#1106).
      // KNOWN BOUNDED DEVIATION: gsel may re-evaluate while a presented
      // beat is stalled, mutating m_tdata/m_tlast under m_tvalid &&
      // !m_tready. Every in-tree consumer (gasket, this cascade, stream
      // CDC) latches only on the accepted cycle; the clean fix is a skid
      // register (~74 FF x 4 muxes), parked at 99.9% device occupancy.
      if (!locked_r && beat_accepted && !flush_r) begin
        locked_r <= 1'b1; sel_r <= gsel;
      end

      if (flush_r) begin
        // the injected close beat is on the bus; it leaves with m_tready
        if (m_tready) begin
          flush_r <= 1'b0; locked_r <= 1'b0;
        end
      end
      // normal release at end-of-frame (wins a same-cycle single-beat frame)
      else if (active && beat_accepted && m_tlast) locked_r <= 1'b0;

      // No-progress watchdog. It arms in TWO shapes: (a) a HELD LOCK making
      // no progress, and (b) a PRESENTED beat refused downstream before any
      // lock forms (accept-locking never locks a frame the downstream
      // refuses outright - without (b) a between-frames CDC-full wedge
      // would report nothing). The verdict at expiry: locked with tvalid
      // LOW = the granted source abandoned its frame (close + free);
      // everything else = the refusal is below this mux (report only -
      // releasing cannot help). The counter counts THROUGH a flush: an
      // injected beat itself refused for a further whole window is a
      // downstream stall and must say so. Under recovery_i the refusal is
      // deliberate, so only the abort's shape is timed: a source silent in
      // its own locked frame is closed even then (its close beat lands in a
      // MAC that is in reset, or in the boundary's discard), and a refusal,
      // the injected beat's included, is never reported as a stall.
      if ((!locked_r && !m_tvalid) || beat_accepted ||
          (recovery_i && !(locked_r && !flush_r && !src_tvalid_w))) to_cnt_r <= '0;
      else if (to_expired_w) begin
        to_cnt_r <= '0;
        if (locked_r && !flush_r && !src_tvalid_w) begin
          abort_evt_o <= 1'b1;
          flush_r     <= 1'b1;
          drain_r[sel_r] <= DRAIN_ABORT_P;
        end
        else stall_evt_o <= 1'b1;
      end
      else to_cnt_r <= to_cnt_r + 1'b1;
    end
  end

endmodule

`default_nettype wire
