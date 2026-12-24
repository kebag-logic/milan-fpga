/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
//---------------------------------------------------------------------------//
/*
------------------------------------------------------------------------------
  File        : KL_mac_tx_gate.sv
  Description : THE MAC'S LOWER-FRAME GATE (#1118, #1115 G). It tells the
                MAC boundary's arbiter whether the MAC still holds a lower
                (gPTP or control) frame, so a lower frame starts only once the
                one before it has left the MAC. A class A PDU then finds at
                most one lower frame ahead of it at the MAC port or in the
                MAC, never a MAC filled with lower frames.

                Class A frames in the MAC do not close it. Counting them
                would let admitted class A, timed to arrive as the gate
                opens, keep it shut, and a lower frame would have no bound.

                THE POSITION. The MAC sends frames in the order it takes
                them. The gate counts the frames the MAC has taken and not
                sent: one up on each frame the MAC port admits (its last
                beat), one down on each flip of mac_txend_tgl_i, which the
                MAC makes on the last octet of every frame it hands its PHY.
                When a lower frame is admitted (mac_took_lo_i) the count is
                the number of frames ahead of it. Each later end counts that
                number down, and the end that finds it at 0 is the lower
                frame's own: the gate opens. So a lower frame holds the gate
                until it has LEFT the MAC, not until it starts on the line.

                IT FAILS OPEN. A gate stuck closed would stop gPTP and
                control for good; a gate stuck open is the behaviour without
                it. So:
                  - the counts saturate both ways: an end with nothing
                    counted (the first clocks after a reset, a late end after
                    a clear) never wraps them, it only opens the gate early;
                  - the gate stays closed at most TO_CYC_P clocks. The timer
                    runs while it is closed, and no frame end restarts it.
                    TO_CYC_P is above the longest a lower frame can take to
                    leave: all the line time the MAC can owe ahead of it plus
                    its own, at the slowest rate the MAC runs. So it expires
                    only when a frame was lost, the MAC dropped or never sent
                    it or its transmit clock stopped; it then clears both
                    counts and opens the gate (to_evt_o);
                  - mac_flush_i (the link guard holding the MAC's transmit
                    side in reset, or a flushed frame's discard) clears them.
                Out of reset the counts are 0 and the gate open. Nothing here
                has a firmware enable: the gate is autonomous.

                IT NEVER CUTS A FRAME. The arbiter applies open_o to a first
                beat only, in its unlocked grant (adp_tx_arbiter.sv, lo_open_i).

  Spec refs   : IEEE 802.1Q-2022 8.6.8.1 (strict priority); IEEE 802.3-2022
                3.2.1, 4.4.2 (Table 4-2); docs/fpga/FPGA_DESIGN.md 1.2
  Company     : Kebag Logic
  Project     : Milan AVB endstation
------------------------------------------------------------------------------
*/
//---------------------------------------------------------------------------//

`default_nettype none

module KL_mac_tx_gate #(
  //! the most clocks the gate stays closed. The datapath states it from its
  //! clock, the line time its MAC can owe and the slowest rate the MAC runs
  //! (milan_datapath.sv, MAC_GATE_TO_CYC_C)
  parameter int unsigned TO_CYC_P  = 131_072,
  //! the most frames the count holds, at least the frames the MAC's
  //! crossings and frame slots can hold. Saturation only opens the gate
  //! early
  parameter int unsigned CNT_MAX_P = 63
) (
  input  wire  clk_i,            //! the datapath clock (axis_clk)
  input  wire  rst_n,            //! synchronous active-low reset
  //! the MAC port admitted a frame's last beat
  input  wire  mac_took_i,
  //! that frame is a lower one (with mac_took_i)
  input  wire  mac_took_lo_i,
  //! ASYNCHRONOUS: the MAC flips it on the last octet of every frame it
  //! hands its PHY. Frames end at least 84 octet times apart (IEEE 802.3
  //! minFrameSize, preamble, start delimiter and gap), 672 ns at 1 Gb/s
  input  wire  mac_txend_tgl_i,
  //! every frame the MAC held is gone (its transmit side held in reset)
  input  wire  mac_flush_i,
  //! the MAC holds no lower frame the datapath handed it
  output wire  open_o,
  //! pulse: the gate was opened after TO_CYC_P clocks closed
  output logic to_evt_o
);

  localparam int unsigned CNT_W_C = $clog2(CNT_MAX_P + 1);
  localparam int unsigned TO_W_C  = $clog2(TO_CYC_P + 1);

  if (TO_CYC_P < 2 || CNT_MAX_P < 1) begin : g_refuse_shape
    $error("KL_mac_tx_gate: TO_CYC_P=%0d must be at least 2 and CNT_MAX_P=%0d at least 1.",
           TO_CYC_P, CNT_MAX_P);
  end

  logic [CNT_W_C-1:0] cnt_r;        //! frames handed to the MAC, not yet sent
  logic               lo_r;         //! a lower frame is in the MAC
  logic [CNT_W_C-1:0] ahead_r;      //! frames ahead of it, not yet sent
  logic [TO_W_C-1:0]  to_r;         //! clocks the gate has been closed
  logic [2:0]         txend_sync_r;
  wire                txend_w  = txend_sync_r[2] ^ txend_sync_r[1];
  wire                to_exp_w = (to_r == TO_W_C'(TO_CYC_P));
  //! frames ahead of one admitted now: an end this clock is the oldest's
  wire [CNT_W_C-1:0]  ahead_w  = (txend_w && cnt_r != '0) ? cnt_r - 1'b1 : cnt_r;

  assign open_o = !lo_r;

  always_ff @(posedge clk_i) begin : account
    if (!rst_n) begin
      txend_sync_r <= '0;
      cnt_r        <= '0;
      lo_r         <= 1'b0;
      ahead_r      <= '0;
      to_r         <= '0;
      to_evt_o     <= 1'b0;
    end else begin
      txend_sync_r <= {txend_sync_r[1:0], mac_txend_tgl_i};
      to_evt_o     <= 1'b0;
      if (mac_flush_i || to_exp_w) begin
        cnt_r    <= '0;
        lo_r     <= 1'b0;
        ahead_r  <= '0;
        to_evt_o <= to_exp_w && !mac_flush_i;
      end else begin
        if (mac_took_i && !txend_w && cnt_r != CNT_W_C'(CNT_MAX_P)) cnt_r <= cnt_r + 1'b1;
        else if (txend_w && !mac_took_i && cnt_r != '0)             cnt_r <= cnt_r - 1'b1;
        if (mac_took_i && mac_took_lo_i) begin
          lo_r    <= 1'b1;
          ahead_r <= ahead_w;
        end else if (lo_r && txend_w) begin
          if (ahead_r == '0) lo_r    <= 1'b0;
          else               ahead_r <= ahead_r - 1'b1;
        end
      end
      if (mac_flush_i || to_exp_w || !lo_r) to_r <= '0;
      else                                  to_r <= to_r + 1'b1;
    end
  end : account

endmodule

`default_nettype wire
