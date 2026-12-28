/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
/*
 * KL_gptp_gmii_launch: watches what the MAC sends and reports each gPTP frame that leaves, in order. KL_gptp_txret
 * computes the time from the report.
 *
 * It reads phy.sink, the stream into the PHY's output registers, one register before the pads, and drives nothing. The
 * pads are not read: their flip-flops are locked into the I/O blocks (IOB), and another load would break that. A point
 * earlier in the datapath is no use either: the queues of the MAC lie in between, and their delay is not constant.
 *
 * A report has
 *   oidx        the number of the frame, counted here. The other side expects the numbers one after the other and gives
 *               each report to its oldest entry.
 *   gen         the generation last received; 0 until the first one came
 *   type, seq   from the frame, to check the match
 *   delta       transmit clocks from the first octet after the start-of-frame delimiter (IEEE 802.1AS-2020 11.3.9) to
 *               the last octet of sequenceId
 *   abort       no time can be computed: the frame ended early, or delta is not what a whole frame gives
 *
 * After a barrier the other side does not know which number comes next. It sends a new generation, and the answer from
 * here is an echo: a report without a frame that gives the next number.
 *
 * On MII an octet takes two clocks, low nibble first (IEEE 802.3 22.2.3), and transfers with the second.
 */

`default_nettype none

module KL_gptp_gmii_launch #(
    //! index of frame octet 0, the first after the start-of-frame delimiter; the preamble starts at 0
    parameter int unsigned REF_OCTET_P        = 8,
    //! index of the octet with messageType
    parameter int unsigned TYPE_OCTET_P       = 22,
    //! indices of the octets of sequenceId, high then low
    parameter int unsigned TAG_OCTET_HI_P     = 52,
    parameter int unsigned TAG_OCTET_LO_P     = 53,
    //! transmit clocks for one octet: 1 on GMII, 2 on MII
    parameter int unsigned ETH_CYC_PER_OCTET_P = 1,
    //! delta of a whole frame
    parameter int unsigned TXTS_DELTA_EXP_P = 45,
    //! 1: the MAC runs GMII or MII by the speed of the link (#1032) and mii_i says which; with MII the expected delta
    //! doubles. 0: the two parameters above hold, and mii_i is not read
    parameter bit          MII_SWITCH_P     = 1'b0,
    parameter int unsigned TXTS_DELTA_W_P   = 8,
    parameter int unsigned TXTS_OIDX_W_P    = 12,
    parameter int unsigned TXTS_GEN_W_P     = 4,
    //! transmit-clock cycles without `valid` that end a frame. The legal gap between frames is longer, so a shorter
    //! hole is one inside a frame: the frame stays open. A hole in the part that delta measures shows in delta
    parameter int unsigned GAP_CLOSE_CYC_P  = 4
) (
    // ---- transmit domain (the MAC's eth_tx clock and its reset) ----------
    input  wire eth_clk_i,   //! the MAC transmit clock the pads launch on
    input  wire eth_rst_n,   //! synchronous active-low reset, `eth_clk_i`; the one that clears the MAC's transmit side
    //! the bus runs MII, in this clock's domain; it changes only while the MAC holds this domain in reset
    input  wire mii_i,
    //! `phy.sink`, only read
    input  wire       gmii_tvalid_i,
    input  wire       gmii_tready_i,
    input  wire [7:0] gmii_tdata_i,

    // ---- fabric domain (the plane's axis_clk) ----------------------------
    input  wire dp_clk_i,    //! the plane's clock, which is the PHC's
    input  wire dp_rst_n,    //! synchronous active-low reset, `dp_clk_i`

    //! ---- a report: one clock ----
    output wire                      rec_valid_o,
    output wire                      rec_kind_o,    //! 0 = frame, 1 = echo
    output wire [TXTS_OIDX_W_P-1:0]  rec_oidx_o,   //! observer position
    output wire  [TXTS_GEN_W_P-1:0]  rec_gen_o,    //! adopted generation
    output wire                [3:0] rec_type_o,   //! messageType, a nibble
    output wire               [15:0] rec_seq_o,    //! the frame's sequenceId
    output wire [TXTS_DELTA_W_P-1:0] rec_delta_o,  //! measured cycle distance
    output wire                      rec_abort_o,  //! no measurement here

    //! ---- a new generation ----
    //! The other side repeats the request until the echo comes. Only the echo says that the generation was taken;
    //! seal_ack_o does not
    input  wire                    seal_req_i,
    input  wire [TXTS_GEN_W_P-1:0] seal_gen_i,
    output wire                    seal_ack_o,

    //! reports lost because the crossing and both places of the queue were taken. That cannot happen at the smallest
    //! gap between frames; if it did, the number would skip and the other side raise a barrier
    output logic [15:0] dbg_overrun_o
);

  //! destination address of gPTP, first octet on the left (IEEE 802.1AS-2020 11.3.4, Table 11-3)
  localparam logic [47:0] DA_GPTP_C  = 48'h01_80_C2_00_00_0E;
  localparam logic [15:0] ET_GPTP_C  = 16'h88F7;
  localparam logic  [7:0] PREAMBLE_C = 8'h55;
  localparam logic  [7:0] SFD_C      = 8'hD5;

  //! the index stops after the last octet of sequenceId; nothing after it is read
  localparam int unsigned IDX_W_C = $clog2(TAG_OCTET_LO_P + 2);
  localparam logic [IDX_W_C-1:0] IDX_MAX_C = IDX_W_C'(TAG_OCTET_LO_P + 1);
  localparam int unsigned GAP_W_C = $clog2(GAP_CLOSE_CYC_P + 1);
  localparam int unsigned REC_W_C = 1 + TXTS_OIDX_W_P + TXTS_GEN_W_P + 4 + 16
                                  + TXTS_DELTA_W_P + 1;
  localparam logic [TXTS_DELTA_W_P-1:0] DELTA_MAX_C = '1;
  logic [TXTS_DELTA_W_P-1:0] delta_exp_w;
  assign delta_exp_w = (MII_SWITCH_P && mii_i) ? TXTS_DELTA_W_P'(2 * TXTS_DELTA_EXP_P)
                                               : TXTS_DELTA_W_P'(TXTS_DELTA_EXP_P);
  //! the largest delta expected, which the counter has to hold
  localparam int unsigned DELTA_EXP_MAX_C = MII_SWITCH_P ? 2 * TXTS_DELTA_EXP_P : TXTS_DELTA_EXP_P;

  // ---- elaboration contract ---------------------------------------------
  //! one format string each: $error takes every later argument as a value
  if (TXTS_DELTA_EXP_P != (TAG_OCTET_LO_P - REF_OCTET_P) * ETH_CYC_PER_OCTET_P)
  begin : g_refuse_delta
    $error("KL_gptp_gmii_launch: TXTS_DELTA_EXP_P=%0d is not (TAG_OCTET_LO_P-REF_OCTET_P)*ETH_CYC_PER_OCTET_P=%0d. The expected cycle distance IS the octet distance in clocks on a whole frame; a literal that does not derive from the two indices would let a fragmented frame produce a plausible timestamp.",
           TXTS_DELTA_EXP_P, (TAG_OCTET_LO_P - REF_OCTET_P) * ETH_CYC_PER_OCTET_P);
  end else if (DELTA_EXP_MAX_C >= (1 << TXTS_DELTA_W_P) - 1)
  begin : g_refuse_delta_width
    $error("KL_gptp_gmii_launch: TXTS_DELTA_W_P=%0d cannot carry the largest expected distance in force, %0d clocks (TXTS_DELTA_EXP_P=%0d, doubled under MII where MII_SWITCH_P=%0d), below its saturation value, so a saturated count would be indistinguishable from the expected one.",
           TXTS_DELTA_W_P, DELTA_EXP_MAX_C, TXTS_DELTA_EXP_P, MII_SWITCH_P);
  end else if (MII_SWITCH_P && ETH_CYC_PER_OCTET_P != 1)
  begin : g_refuse_switch
    $error("KL_gptp_gmii_launch: MII_SWITCH_P switches a GMII bus (ETH_CYC_PER_OCTET_P=1) to MII and back; ETH_CYC_PER_OCTET_P=%0d is a fixed MII shape already.",
           ETH_CYC_PER_OCTET_P);
  end else if (GAP_CLOSE_CYC_P < 1 || GAP_CLOSE_CYC_P > 11)
  begin : g_refuse_gap
    $error("KL_gptp_gmii_launch: GAP_CLOSE_CYC_P=%0d is outside 1..11. At or above the twelve-octet legal inter-frame gap a real frame boundary would be read as a fragment inside one frame.",
           GAP_CLOSE_CYC_P);
  end

  // ---- declared before their first reader, because Vivado asks for that ----
  logic                      inf_r;    //! a frame is open
  logic [IDX_W_C-1:0]        idx_r;    //! index of the last octet
  logic [GAP_W_C-1:0]        gap_r;    //! clocks without an octet in it
  logic                      cand_r;   //! it looks like gPTP so far
  logic                      mine_r;   //! it is gPTP
  logic                      ref_r;    //! frame octet 0 has left
  logic                      done_r;   //! sequenceId is read
  logic [TXTS_DELTA_W_P-1:0] delta_r;
  logic                [3:0] type_r;
  logic               [15:0] seq_r;
  logic [TXTS_OIDX_W_P-1:0]  oidx_r;
  logic  [TXTS_GEN_W_P-1:0]  gen_r;
  logic                      emit_pend_r;
  logic                      echo_pend_r;
  logic                      send_r, busy_r;
  logic [REC_W_C-1:0]        src_in_r;
  logic                      q0_v_r, q1_v_r;
  logic [REC_W_C-1:0]        q0_r, q1_r;
  logic                      ovr_pulse_r;

  logic                      src_rcv_w;
  logic                      ovr_dest_w;
  logic [REC_W_C-1:0]        rec_dest_w;
  logic                      seal_dest_req_w;
  logic [TXTS_GEN_W_P-1:0]   seal_gen_dest_w;
  //! Generation 0 is not taken. It can come after a reset of the other side, which clears its request and its data
  //! together. An echo with 0 would be refused there; the true generation is repeated until its echo comes.
  logic seal_take_w;
  assign seal_take_w = seal_dest_req_w & (seal_gen_dest_w != '0);

  // ---- transmit clock: is it gPTP, and how long did it take ----
  //! the index of the octet in this clock
  logic [IDX_W_C-1:0] nidx_w;
  assign nidx_w = (!inf_r) ? IDX_W_C'(0)
                           : ((idx_r == IDX_MAX_C) ? IDX_MAX_C
                                                   : idx_r + IDX_W_C'(1));

  //! the octet of the destination address for this index
  logic [2:0] da_j_w;
  logic [7:0] da_oct_w;
  assign da_j_w = 3'(nidx_w - IDX_W_C'(REF_OCTET_P));
  always_comb begin : da_octet
    unique case (da_j_w)
      3'd0:    da_oct_w = DA_GPTP_C[47:40];
      3'd1:    da_oct_w = DA_GPTP_C[39:32];
      3'd2:    da_oct_w = DA_GPTP_C[31:24];
      3'd3:    da_oct_w = DA_GPTP_C[23:16];
      3'd4:    da_oct_w = DA_GPTP_C[15:8];
      default: da_oct_w = DA_GPTP_C[7:0];
    endcase
  end : da_octet

  //! is this octet what a gPTP frame has here? Preamble, delimiter, address and EtherType are checked, all else passes
  logic chk_w;
  always_comb begin : attribution_check
    chk_w = 1'b1;
    if (nidx_w < IDX_W_C'(REF_OCTET_P - 1))
      chk_w = (gmii_tdata_i == PREAMBLE_C);
    else if (nidx_w == IDX_W_C'(REF_OCTET_P - 1))
      chk_w = (gmii_tdata_i == SFD_C);
    else if (nidx_w < IDX_W_C'(REF_OCTET_P + 6))
      chk_w = (gmii_tdata_i == da_oct_w);
    else if (nidx_w == IDX_W_C'(REF_OCTET_P + 12))
      chk_w = (gmii_tdata_i == ET_GPTP_C[15:8]);
    else if (nidx_w == IDX_W_C'(REF_OCTET_P + 13))
      chk_w = (gmii_tdata_i == ET_GPTP_C[7:0]);
  end : attribution_check

  //! the second octet of the EtherType, the last one that is checked
  logic att_done_w;
  assign att_done_w = (nidx_w == IDX_W_C'(REF_OCTET_P + 13));
  logic cand_w;
  assign cand_w = (inf_r ? cand_r : 1'b1) & chk_w;

  //! the hole is long enough to be the gap between two frames
  logic close_w;
  assign close_w = inf_r & ~gmii_tvalid_i &
                   (gap_r == GAP_W_C'(GAP_CLOSE_CYC_P - 1));

  logic frame_push_w;   //! sequenceId was complete in the clock before
  logic abort_push_w;   //! the frame ended before it
  assign frame_push_w = emit_pend_r;
  assign abort_push_w = close_w & mine_r & ~done_r;

  logic [REC_W_C-1:0] frame_rec_w;
  assign frame_rec_w = {1'b0,                       //! kind: frame
                        oidx_r, gen_r, type_r, seq_r, delta_r,
                        (delta_r != delta_exp_w)};
  logic [REC_W_C-1:0] abort_rec_w;
  assign abort_rec_w = {1'b0,                       //! kind: frame
                        oidx_r, gen_r, type_r, seq_r, delta_r, 1'b1};
  logic [REC_W_C-1:0] echo_rec_w;
  assign echo_rec_w  = {1'b1,                       //! kind: echo
                        oidx_r, gen_r, 4'd0, 16'd0,
                        TXTS_DELTA_W_P'(0), 1'b0};

  always_ff @(posedge eth_clk_i) begin : observe
    if (!eth_rst_n) begin
      inf_r       <= 1'b0;
      idx_r       <= IDX_W_C'(0);
      gap_r       <= GAP_W_C'(0);
      cand_r      <= 1'b0;
      mine_r      <= 1'b0;
      ref_r       <= 1'b0;
      done_r      <= 1'b0;
      delta_r     <= '0;
      type_r      <= 4'd0;
      seq_r       <= 16'd0;
      oidx_r      <= '0;
      emit_pend_r <= 1'b0;
      //! no generation yet; the other side refuses reports with 0
      gen_r       <= '0;
    end else begin
      emit_pend_r <= 1'b0;

      //! clocks, not octets, so that a hole between the two octets shows
      if (inf_r && ref_r && !done_r && (delta_r != DELTA_MAX_C))
        delta_r <= delta_r + TXTS_DELTA_W_P'(1);

      if (gmii_tvalid_i) begin
        gap_r <= GAP_W_C'(0);
        //! an octet counts when it transfers: on MII it stands for two clocks and ready is 1 in the second (#829). On
        //! GMII ready is always 1 after the reset.
        if (gmii_tready_i) begin
          inf_r <= 1'b1;
          idx_r <= nidx_w;
          if (!inf_r) begin
            //! a new frame
            mine_r  <= 1'b0;
            ref_r   <= 1'b0;
            done_r  <= 1'b0;
            delta_r <= '0;
            type_r  <= 4'd0;
            seq_r   <= 16'd0;
          end
          cand_r <= cand_w;
          if ((nidx_w == IDX_W_C'(REF_OCTET_P)) && cand_w) begin
            ref_r   <= 1'b1;
            delta_r <= '0;
          end
          if (att_done_w) mine_r <= cand_w;
          if (nidx_w == IDX_W_C'(TYPE_OCTET_P))   type_r      <= gmii_tdata_i[3:0];
          if (nidx_w == IDX_W_C'(TAG_OCTET_HI_P)) seq_r[15:8] <= gmii_tdata_i;
          if ((nidx_w == IDX_W_C'(TAG_OCTET_LO_P)) && mine_r && !done_r) begin
            seq_r[7:0]  <= gmii_tdata_i;
            done_r      <= 1'b1;
            //! the report is made in the next clock, when delta_r is complete
            emit_pend_r <= 1'b1;
          end
        end
      end else begin
        if (inf_r && (gap_r != GAP_W_C'(GAP_CLOSE_CYC_P)))
          gap_r <= gap_r + GAP_W_C'(1);
        if (close_w) begin
          inf_r  <= 1'b0;
          cand_r <= 1'b0;
          mine_r <= 1'b0;
          ref_r  <= 1'b0;
          done_r <= 1'b0;
          idx_r  <= IDX_W_C'(0);
          gap_r  <= GAP_W_C'(0);
        end
      end

      //! every gPTP frame takes one number, also one without a time
      if (frame_push_w || abort_push_w) oidx_r <= oidx_r + TXTS_OIDX_W_P'(1);
      if (seal_take_w)                  gen_r  <= seal_gen_dest_w;
    end
  end : observe

  // ---- reports across to the other clock, through a queue of two ----
  //! The echo goes through the same queue, so that the other side sees it in order with the frames.
  logic               push_w;
  logic               push_echo_w;
  logic [REC_W_C-1:0] push_rec_w;
  always_comb begin : record_select
    push_w      = 1'b1;
    push_echo_w = 1'b0;
    push_rec_w  = frame_rec_w;
    if (frame_push_w)      push_rec_w  = frame_rec_w;
    else if (abort_push_w) push_rec_w  = abort_rec_w;
    else if (echo_pend_r) begin
      push_rec_w  = echo_rec_w;
      push_echo_w = 1'b1;
    end
    else                   push_w      = 1'b0;
  end : record_select

  //! nothing is before it: straight to the crossing
  logic start_w;
  assign start_w = push_w & ~busy_r & ~send_r & ~q0_v_r;
  //! the crossing is free for a report from the queue
  logic drain_w;
  assign drain_w = ~push_w & ~busy_r & ~send_r & q0_v_r;
  //! the new report has found a place
  logic push_ok_w;
  assign push_ok_w = start_w | (push_w & ~start_w & (~q0_v_r | ~q1_v_r));

  always_ff @(posedge eth_clk_i) begin : record_out
    if (!eth_rst_n) begin
      send_r      <= 1'b0;
      busy_r      <= 1'b0;
      src_in_r    <= '0;
      q0_v_r      <= 1'b0;
      q1_v_r      <= 1'b0;
      q0_r        <= '0;
      q1_r        <= '0;
      echo_pend_r <= 1'b0;
      ovr_pulse_r <= 1'b0;
    end else begin
      ovr_pulse_r <= 1'b0;

      if (src_rcv_w) begin
        send_r <= 1'b0;
        busy_r <= 1'b0;
      end

      if (start_w) begin
        send_r   <= 1'b1;
        busy_r   <= 1'b1;
        src_in_r <= push_rec_w;
      end else if (drain_w) begin
        send_r   <= 1'b1;
        busy_r   <= 1'b1;
        src_in_r <= q0_r;
        q0_v_r   <= q1_v_r;
        q0_r     <= q1_r;
        q1_v_r   <= 1'b0;
      end else if (push_w) begin
        if (!q0_v_r) begin
          q0_v_r <= 1'b1;
          q0_r   <= push_rec_w;
        end else if (!q1_v_r) begin
          q1_v_r <= 1'b1;
          q1_r   <= push_rec_w;
        end else begin
          ovr_pulse_r <= 1'b1;
        end
      end

      //! an echo is owed until it has a place; a newer generation asks for a new one, since the old one is of no use
      if (seal_take_w)                  echo_pend_r <= 1'b1;
      else if (push_echo_w & push_ok_w) echo_pend_r <= 1'b0;
    end
  end : record_out

  cdc_pulse #(.DEST_SYNC_FF(2)) u_overrun_cdc (
      .src_clk    (eth_clk_i),
      .src_rst_n  (eth_rst_n),
      .src_pulse  (ovr_pulse_r),
      .dest_clk   (dp_clk_i),
      .dest_rst_n (dp_rst_n),
      .dest_pulse (ovr_dest_w)
  );

  always_ff @(posedge dp_clk_i) begin : overrun_count
    if (!dp_rst_n)       dbg_overrun_o <= 16'd0;
    else if (ovr_dest_w) dbg_overrun_o <= dbg_overrun_o + 16'd1;
  end : overrun_count

  cdc_handshake #(.WIDTH(REC_W_C), .DEST_SYNC_FF(2), .SRC_SYNC_FF(2))
  u_rec_cdc (
      .src_clk    (eth_clk_i),
      .src_rst_n  (eth_rst_n),
      .src_in     (src_in_r),
      .src_send   (send_r),
      .src_rcv    (src_rcv_w),
      .dest_clk   (dp_clk_i),
      .dest_rst_n (dp_rst_n),
      .dest_out   (rec_dest_w),
      .dest_req   (rec_valid_o)
  );

  assign {rec_kind_o, rec_oidx_o, rec_gen_o, rec_type_o, rec_seq_o,
          rec_delta_o, rec_abort_o} = rec_dest_w;

  // ---- the generation, from the other clock ----
  cdc_handshake #(.WIDTH(TXTS_GEN_W_P), .DEST_SYNC_FF(2), .SRC_SYNC_FF(2))
  u_seal_cdc (
      .src_clk    (dp_clk_i),
      .src_rst_n  (dp_rst_n),
      .src_in     (seal_gen_i),
      .src_send   (seal_req_i),
      .src_rcv    (seal_ack_o),
      .dest_clk   (eth_clk_i),
      .dest_rst_n (eth_rst_n),
      .dest_out   (seal_gen_dest_w),
      .dest_req   (seal_dest_req_w)
  );

endmodule : KL_gptp_gmii_launch

`default_nettype wire
