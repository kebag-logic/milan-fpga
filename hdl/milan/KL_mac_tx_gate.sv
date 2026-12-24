/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
//---------------------------------------------------------------------------//
/*
------------------------------------------------------------------------------
  File        : KL_mac_tx_gate.sv
  Description : THE MAC'S LOWER-FRAME GATE (#1118, #1115 G).

                THE CONTRACT. At most one lower-class (gPTP or control)
                frame is inside the MAC at any time. So a class A PDU waits
                behind at most one lower frame, the one-frame interference a
                non-preemptive strict-priority port has (IEEE 802.1Q-2022
                8.6.8.1), never behind a MAC filled with lower frames. A
                lower frame that starts behind class A delays no class A
                frame, so it is allowed: class A frames in the MAC never
                close the gate. Counting them would also let admitted class
                A, timed to arrive as the gate opens, keep it shut, and a
                lower frame would have no bound.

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
                An admission and an end on the same clock leave the count as
                it was; the end is the oldest frame's.

                ONLY A PROVEN-EMPTY MAC RESYNCHRONISES IT. recovery_i is high
                while the MAC's transmit side is being emptied: the link
                guard holds it in reset (every link-guard reset episode,
                whose eth-side reset only ever runs inside it), or a flushed
                frame's suffix is being discarded. Through it the counts are
                cleared, nothing is counted and the gate is CLOSED; it opens
                on the clock after recovery_i falls, when the MAC holds
                nothing. So no lower frame is granted on the clock a recovery
                starts or ends, and a frame the MAC port takes inside one,
                which the reset destroys, is never counted.

                ITS TIMER NEVER OPENS IT. A lower frame normally leaves in
                less than TO_CYC_P clocks: all the line time the MAC can owe
                ahead of it plus its own, at the slowest rate the MAC runs.
                Closed for TO_CYC_P clocks with no end of its own, the gate
                raises to_evt_o once (the datapath's sticky abort bit) and
                stuck_o while it stays closed, and stays closed for the lower
                classes alone: an end that comes late still opens it, and so
                does the next recovery. A lost frame then stops gPTP and
                control loudly, never class A, and never lets a second lower
                frame into the MAC.

                The counts saturate: an end with nothing counted (a late end
                after a recovery) never wraps them. CNT_MAX_P is above the
                frames the MAC can hold, so the top is never reached. Out of
                reset the counts are 0 and the gate open. Nothing here has a
                firmware enable: the gate is autonomous.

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
  //! the clocks a lower frame may hold the gate before the fault is raised.
  //! The datapath states it from its clock, the line time its MAC can owe
  //! and the slowest rate the MAC runs (milan_datapath.sv, MAC_GATE_TO_CYC_C)
  parameter int unsigned TO_CYC_P  = 131_072,
  //! the most frames the count holds, above the frames the MAC can hold
  //! (milan_datapath.sv, MAC_GATE_CNT_MAX_C)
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
  //! the MAC's transmit side is being emptied; it holds nothing once this
  //! falls (the link guard's reset, a flushed frame's discard)
  input  wire  recovery_i,
  //! the MAC holds no lower frame the datapath handed it, and is not in a
  //! recovery
  output wire  open_o,
  //! pulse: a lower frame has held the gate TO_CYC_P clocks without its end
  output logic to_evt_o,
  //! the gate is held closed past TO_CYC_P clocks, until an end or recovery
  output wire  stuck_o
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
  logic [TO_W_C-1:0]  to_r;         //! clocks the gate has been closed, to TO_CYC_P
  logic               rec_r;        //! recovery_i a clock ago
  logic [2:0]         txend_sync_r;
  wire                txend_w  = txend_sync_r[2] ^ txend_sync_r[1];
  //! frames ahead of one admitted now: an end this clock is the oldest's
  wire [CNT_W_C-1:0]  ahead_w  = (txend_w && cnt_r != '0) ? cnt_r - 1'b1 : cnt_r;
  //! the lower frame's own end: the gate opens on this clock's edge
  wire                left_w   = lo_r && txend_w && ahead_r == '0;

  assign open_o  = !lo_r && !recovery_i && !rec_r;
  assign stuck_o = (to_r == TO_W_C'(TO_CYC_P));

  always_ff @(posedge clk_i) begin : account
    if (!rst_n) begin
      txend_sync_r <= '0;
      cnt_r        <= '0;
      lo_r         <= 1'b0;
      ahead_r      <= '0;
      to_r         <= '0;
      rec_r        <= 1'b0;
      to_evt_o     <= 1'b0;
    end else begin
      txend_sync_r <= {txend_sync_r[1:0], mac_txend_tgl_i};
      rec_r        <= recovery_i;
      to_evt_o     <= 1'b0;
      if (recovery_i) begin
        cnt_r   <= '0;
        lo_r    <= 1'b0;
        ahead_r <= '0;
        to_r    <= '0;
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
        //! the closure's clocks, to TO_CYC_P: the clock that reaches it
        //! without the frame's end raises the fault, once
        if (!lo_r || left_w) begin
          to_r <= '0;
        end else if (!stuck_o) begin
          to_r     <= to_r + 1'b1;
          to_evt_o <= (to_r == TO_W_C'(TO_CYC_P - 1));
        end
      end
    end
  end : account

endmodule

`default_nettype wire
