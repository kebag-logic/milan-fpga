/*
 * SPDX-FileCopyrightText: 2025 Oguz Kahraman <oguz.kahraman@kebag-logic.com>
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * credit_based_shaper: decides when one queue may start a frame (IEEE 802.1Q-2018 8.6.8.2).
 *
 * The queue has a credit in bytes and may start while the credit is 0 or more.
 *   sending           the credit falls with sendSlope = idleSlope - link rate, counted by the byte; not below loCredit
 *   still on the wire the credit stays
 *   waiting           the credit grows with idleSlope, also when the queue has the grant but the MAC is not ready;
 *                     not above hiCredit
 *   empty             a credit above 0 is lost, one below 0 grows back to 0
 * With shaped_i = 0 the queue may always start, and its credit and its debt to the wire stay 0.
 *
 * On the wire  A frame leaves this module faster than the wire carries it. wire_debt_r holds the bytes that the wire
 *              has still to send, with preamble, FCS, gap and padding. Without it the queue would earn credit while
 *              its own frame is still being sent, and get more than idleSlope.
 * Slopes       One serial divider computes both from the configuration, over and over, in a pass of 100 clocks. A new
 *              idle_slope_bps_i or link rate changes them about 200 clocks later at most. A new limit counts at once.
 *
 * Credit, slopes and debt have 16 bits after the binary point (FP_DECIMAL_POINT).
 * The product does not build this module today (docs/design/CSR_REGISTER_NOTES.md, 0x400).
 * The bench cbs compares the registers with a model on every clock. Change the timing here and there together.
 */

`include "ethernet_packet_pkg.sv"
import ethernet_packet_pkg::*;

`default_nettype none

module credit_based_shaper #(
  parameter int CLK_FREQ_HZ = 100_000_000  //! frequency of clk, Hz
)(
  input  wire        clk,  //! clock of all ports
  input  wire        resetn,  //! synchronous reset, active low

  //! configuration, may change at any time
  input  wire        shaped_i,              //! 1: shaped; 0: strict priority only
  input  wire [31:0] idle_slope_bps_i,          //! idleSlope, bit/s
  input  wire signed [31:0] hi_credit_bytes_i,    //! upper limit of the credit, bytes
  input  wire signed [31:0] lo_credit_bytes_i,    //! lower limit of the credit, bytes, negative

  //! the queue in this clock
  input  wire        queue_has_data_i,      //! it has a frame to send
  input  wire        is_transmitting_i,     //! it passes a beat on
  input  wire        is_1g_i,               //! link rate: 1 for 1 Gb/s, 0 for 100 Mb/s
  input  wire        is_granted_i,          //! it has the grant; not used
  input  wire [15:0] bytes_sent_i,          //! bytes in the beat
  input  wire        tlast_i,               //! the beat is the frame's last

  output wire        allow_transmit_o       //! it may start a frame
);

  (* use_dsp = "yes" *) logic signed [47:0] credit;

  logic signed [47:0] hi_credit_q16;
  logic signed [47:0] lo_credit_q16;

  //! the slopes in use: bytes a clock, and bytes of credit for a byte sent
  logic signed [47:0] idle_slope_per_cycle_r;
  logic signed [47:0] send_slope_per_byte_r;

  // ---- slopes ------------------------------------------------------------------------------------------------------
  //   idle_slope_per_cycle_r = idleSlope / 8 / CLK_FREQ_HZ
  //   send_slope_per_byte_r  = (idleSlope - link rate) / link rate
  //
  //   eng_cnt 0         take the configuration
  //           1, 50     load a division
  //           2..49     idle slope, one bit a clock
  //           51..98    send slope
  //           99        both results into use, on the same clock
  //
  // The divider works on the magnitude and rounds to the nearest. Cutting off would make every byte sent a little too
  // cheap. After reset the slopes are 0 until the first pass ends.
  localparam logic [30:0] SLOPE_DEN1 = 31'(CLK_FREQ_HZ * BYTE_TO_BIT);

  logic [6:0]         eng_cnt;
  logic signed [47:0] eng_idle_s; //! idleSlope of this pass
  logic               eng_is1g_s; //! link rate of this pass
  logic               eng_sign;   //! the result is negative
  logic [47:0]        eng_num;    //! dividend, shifted out at the top
  logic [30:0]        eng_rem;    //! remainder so far
  logic [47:0]        eng_quo;    //! quotient so far
  logic signed [47:0] eng_q1;     //! first result, waits for the second
  logic [30:0]        eng_den;    //! divisor. Its width limits CLK_FREQ_HZ to 268 MHz

  // ---- bytes on the wire -------------------------------------------------------------------------------------------
  //! bytes the wire carries in a clock, at each rate
  localparam logic [31:0] WIRE_DRAIN_1G_Q16_C =
      32'(((64'd125_000_000 << 17) / 64'(CLK_FREQ_HZ) + 64'd1) >> 1);
  localparam logic [31:0] WIRE_DRAIN_100M_Q16_C =
      32'(((64'd12_500_000 << 17) / 64'(CLK_FREQ_HZ) + 64'd1) >> 1);
  //! preamble and start delimiter 8, FCS 4, gap between frames 12
  localparam logic [15:0] WIRE_OVERHEAD_BYTES_C = 16'd24;
  //! the MAC pads a shorter frame to this length, without its FCS
  localparam logic [15:0] MIN_FRAME_BYTES_C = 16'd60;

  //! the inputs, one clock later
  logic signed [47:0] send_delta;
  logic signed [47:0] credit_add_idle;
  logic is_transmitting;
  logic queue_has_data;
  logic is_granted;
  logic shaped;
  logic [15:0] frame_cnt_r;   //! bytes of the frame in the beats before
  logic [23:0] debt_add_r;    //! what the beat adds to the debt
  logic        is_1g_r;
  logic [47:0] wire_debt_r;

  wire wire_transmit_w = (wire_debt_r != 48'd0);

  //! length of the frame up to this beat, and its padding if it ends here
  wire [15:0] frame_len_w = frame_cnt_r + bytes_sent_i;
  wire [15:0] frame_pad_w = (frame_len_w < MIN_FRAME_BYTES_C)
                            ? (MIN_FRAME_BYTES_C - frame_len_w) : 16'd0;
  wire [15:0] debt_add_bytes_w =
      bytes_sent_i + (tlast_i ? (WIRE_OVERHEAD_BYTES_C + frame_pad_w) : 16'd0);

  always_comb begin : clamp_calc
    hi_credit_q16 = 48'(signed'(hi_credit_bytes_i)) <<< FP_DECIMAL_POINT;
    lo_credit_q16 = 48'(signed'(lo_credit_bytes_i)) <<< FP_DECIMAL_POINT;
  end

  wire signed [47:0] eng_link  = eng_is1g_s ? 48'sd1_000_000_000 : 48'sd100_000_000;
  wire signed [47:0] eng_ss    = eng_idle_s - eng_link;
  wire signed [47:0] eng_ldval = (eng_cnt == 7'd1) ? 48'(eng_idle_s <<< FP_DECIMAL_POINT)
                                                   : 48'(eng_ss     <<< FP_DECIMAL_POINT);
  wire               eng_ldsign = eng_ldval[47];
  wire        [47:0] eng_ldmag  = eng_ldsign ? (~eng_ldval + 48'd1) : eng_ldval;
  wire        [31:0] eng_trial  = {eng_rem, eng_num[47]};
  wire               eng_ge     = (eng_trial >= {1'b0, eng_den});
  wire        [31:0] eng_diff   = eng_trial - {1'b0, eng_den};
  //! round up when the remainder is half the divisor or more
  wire               eng_round  = ({eng_rem, 1'b0} >= {1'b0, eng_den});
  wire        [47:0] eng_quo_r  = eng_quo + {47'd0, eng_round};
  wire signed [47:0] eng_quo_s  = eng_sign ? -$signed(eng_quo_r) : $signed(eng_quo_r);

  always_ff @(posedge clk) begin : slope_engine
    if (!resetn) begin
      eng_cnt    <= '0;
      eng_idle_s <= '0;
      eng_is1g_s <= 1'b0;
      eng_sign   <= 1'b0;
      eng_num    <= '0;
      eng_rem    <= '0;
      eng_quo    <= '0;
      eng_q1     <= '0;
      eng_den    <= 31'd1;
      idle_slope_per_cycle_r <= '0;
      send_slope_per_byte_r  <= '0;
    end else begin
      eng_cnt <= (eng_cnt == 7'd99) ? 7'd0 : (eng_cnt + 7'd1);
      if (eng_cnt == 7'd0) begin
        eng_idle_s <= 48'(signed'(idle_slope_bps_i));
        eng_is1g_s <= is_1g_i;
      end else if (eng_cnt == 7'd1 || eng_cnt == 7'd50) begin
        if (eng_cnt == 7'd50) eng_q1 <= eng_quo_s;
        eng_sign <= eng_ldsign;
        eng_num  <= eng_ldmag;
        eng_rem  <= '0;
        eng_quo  <= '0;
        eng_den  <= (eng_cnt == 7'd1) ? SLOPE_DEN1
                    : (eng_is1g_s ? 31'd1_000_000_000 : 31'd100_000_000);
      end else if (eng_cnt == 7'd99) begin
        idle_slope_per_cycle_r <= eng_q1;
        send_slope_per_byte_r  <= eng_quo_s;
      end else begin
        eng_rem <= eng_ge ? eng_diff[30:0] : eng_trial[30:0];
        eng_quo <= {eng_quo[46:0], eng_ge};
        eng_num <= {eng_num[46:0], 1'b0};
      end
    end
  end

  // Straight from the credit register, so that the decision is not a clock late. A beat still needs two clocks to
  // reach the credit: one for the registers at the input, one for the credit. It is counted once in any case.
  assign allow_transmit_o = shaped ? (credit >= 0) : 1'b1;

  always_ff @(posedge clk) begin : stage1_pipe
    if(!resetn)begin
      send_delta      <= 'd0;
      credit_add_idle <= 'd0;
      is_transmitting <= 'd0;
      queue_has_data  <= 'd0;
      is_granted      <= 'd0;
      shaped          <= 'd0;
    end
    else begin
      send_delta      <= send_slope_per_byte_r * $signed(bytes_sent_i);
      credit_add_idle <= idle_slope_per_cycle_r;
      is_transmitting <= is_transmitting_i;
      queue_has_data  <= queue_has_data_i;
      is_granted      <= is_granted_i;
      shaped          <= shaped_i;
    end
  end

  always_ff @(posedge clk) begin : debt_stage1
    if (!resetn) begin
      frame_cnt_r <= '0;
      debt_add_r  <= '0;
      is_1g_r     <= 1'b0;
    end
    else begin
      if (is_transmitting_i)
        frame_cnt_r <= tlast_i ? 16'd0 : frame_len_w;
      debt_add_r <= is_transmitting_i ? {debt_add_bytes_w[7:0], 16'b0}
                                      : 24'd0;
      is_1g_r    <= is_1g_i;
    end
  end : debt_stage1

  wire [31:0] wire_drain_q16_w = is_1g_r ? WIRE_DRAIN_1G_Q16_C
                                         : WIRE_DRAIN_100M_Q16_C;
  logic signed [49:0] debt_nx_c;
  always_comb begin : debt_next
    debt_nx_c = $signed({2'b00, wire_debt_r})
              + $signed({26'd0, debt_add_r})
              - $signed({18'd0, wire_drain_q16_w});
  end : debt_next

  always_ff @(posedge clk) begin : debt_update
    if (!resetn)
      wire_debt_r <= '0;
    else if (!shaped)
      wire_debt_r <= '0;
    else if (debt_nx_c < 0)
      wire_debt_r <= '0;
    else if (debt_nx_c > $signed({2'b00, {48{1'b1}}}))
      wire_debt_r <= '1;
    else
      wire_debt_r <= debt_nx_c[47:0];
  end : debt_update

  always_ff @(posedge clk) begin : credit_update_logic
    if(!resetn)begin
      credit <= '0;
    end
    else if(!shaped) begin
      credit <= '0;
    end
    else begin
      if(is_transmitting) begin
        if(credit + send_delta < lo_credit_q16)
          credit <= lo_credit_q16;
        else
          credit <= credit + send_delta;
      end
      // on the wire: neither grow nor lose
      else if (wire_transmit_w) begin
        credit <= credit;
      end
      else if (!queue_has_data && credit >= 0) begin
        credit <= '0;
      end
      else if (!queue_has_data)begin
        if(credit < 0)begin
          credit <= (credit + credit_add_idle >= 0) ? 'd0 : credit + credit_add_idle;
        end
        else begin
          credit <= 'd0;
        end
      end
      // Waiting. This also brings the credit down when software lowers hiCredit.
      else begin
        credit <= (credit + credit_add_idle > hi_credit_q16) ?
                  hi_credit_q16 : credit + credit_add_idle;
      end
    end
  end

endmodule

`default_nettype wire
