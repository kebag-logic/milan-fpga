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

                ONLY A PROVEN-EMPTY MAC RESYNCHRONISES IT. Three inputs:
                  - recovery_i: the MAC's transmit side is in reset (the
                    link guard's reset, automatic or LINK_CTRL[1]'s) or a
                    flushed frame's suffix is being discarded. The gate is
                    CLOSED on these clocks.
                  - drop_i: the MAC port destroys what it takes on this
                    clock. It is recovery_i ORed with the reset of the
                    crossing into the MAC, which releases two clocks after
                    the guard's reset falls. No admission is counted on
                    these clocks, and the gate stays closed on the clock
                    after them, so the first lower beat comes on the clock
                    after the crossing's release.
                  - forget_i: every frame the MAC held is gone (the guard's
                    reset with its eth-side reset, inside every episode with
                    the guard on). Only then are the counts cleared.
                Ends are counted on every clock but forget_i's.

                THE QUARANTINE. A reset (reinit_i) that ends with no forget_i
                in it held the sys side alone: LINK_CTRL[1] with the guard
                off. The counted frames it destroyed never end, and the eth
                side may send old frames again, so no end after it is
                evidence. From its end the gate is closed for the lower
                classes, with to_evt_o raised once and stuck_o high, until
                the next forget_i: any episode with the guard on
                (LINK_CTRL[2] = 0, then LINK_CTRL[1]).

                A FRAME LOST WITHOUT A RESET (the MAC's loopback diverts it).
                The gate cannot tell whose end it sees. After a lower frame
                is lost, the next frame end, of any class, that finds zero
                counted ahead opens it, and each lost frame leaves the count
                one high: every later lower frame holds the gate that many
                ends beyond its own, until a guard-on reset.

                ITS TIMER NEVER OPENS IT. A lower frame normally leaves in
                less than TO_CYC_P clocks: all the line time the MAC can owe
                ahead of it plus its own, at the slowest rate the MAC runs.
                Closed for TO_CYC_P clocks with no end of its own, the gate
                raises to_evt_o once (the datapath's sticky abort bit) and
                stuck_o while it stays closed, and stays closed for the lower
                classes alone: outside the quarantine an end that comes late
                still opens it, and so does the next forget. The timer then
                stops gPTP and control loudly, never class A, and never lets
                a second lower frame into the MAC by itself.

                The counts saturate: an end with nothing counted (a late end
                after a forget) never wraps them. CNT_MAX_P is above the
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
  //! the MAC's transmit side is in reset or a flushed frame's suffix is
  //! being discarded: the gate is closed on this clock
  input  wire  recovery_i,
  //! the MAC port destroys what it takes on this clock: recovery_i ORed with
  //! the reset of the crossing into the MAC, which rises only under
  //! recovery_i. Nothing it takes is counted; the gate opens a clock after it
  input  wire  drop_i,
  //! every frame the MAC held is gone: the counts are cleared
  input  wire  forget_i,
  //! the link guard's reset level (the MAC's sys side is in reset). A reset
  //! that ends with no forget_i in it held the sys side alone: the gate is
  //! closed from its end until the next forget_i
  input  wire  reinit_i,
  //! the MAC holds no lower frame the datapath handed it, and takes whole
  //! what it is handed
  output wire  open_o,
  //! pulse: a lower frame has held the gate TO_CYC_P clocks without its end,
  //! or the quarantine starts
  output logic to_evt_o,
  //! the gate is held closed past TO_CYC_P clocks, until an end or a forget,
  //! or by the quarantine, until a forget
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
  logic               rec_r;        //! drop_i a clock ago
  logic               rst_r;        //! reinit_i a clock ago
  logic               seen_r;       //! forget_i seen in the reset now asserted
  logic               quar_r;       //! a reset ended without one: closed until the next
  logic [2:0]         txend_sync_r;
  wire                txend_w  = txend_sync_r[2] ^ txend_sync_r[1];
  //! a frame the MAC port admitted whole: what it takes under drop_i is gone
  wire                took_w   = mac_took_i && !drop_i;
  //! frames ahead of one admitted now: an end this clock is the oldest's
  wire [CNT_W_C-1:0]  ahead_w  = (txend_w && cnt_r != '0) ? cnt_r - 1'b1 : cnt_r;
  //! the lower frame's own end: the gate opens on this clock's edge
  wire                left_w   = lo_r && txend_w && ahead_r == '0;

  assign open_o  = !lo_r && !recovery_i && !rec_r && !quar_r;
  assign stuck_o = (to_r == TO_W_C'(TO_CYC_P)) || quar_r;

  always_ff @(posedge clk_i) begin : account
    if (!rst_n) begin
      txend_sync_r <= '0;
      cnt_r        <= '0;
      lo_r         <= 1'b0;
      ahead_r      <= '0;
      to_r         <= '0;
      rec_r        <= 1'b0;
      rst_r        <= 1'b0;
      seen_r       <= 1'b0;
      quar_r       <= 1'b0;
      to_evt_o     <= 1'b0;
    end else begin
      txend_sync_r <= {txend_sync_r[1:0], mac_txend_tgl_i};
      rec_r        <= drop_i;
      rst_r        <= reinit_i;
      to_evt_o     <= 1'b0;
      if (forget_i) begin
        cnt_r   <= '0;
        lo_r    <= 1'b0;
        ahead_r <= '0;
        to_r    <= '0;
        seen_r  <= 1'b1;
        quar_r  <= 1'b0;
      end else begin
        if (took_w && !txend_w && cnt_r != CNT_W_C'(CNT_MAX_P)) cnt_r <= cnt_r + 1'b1;
        else if (txend_w && !took_w && cnt_r != '0)             cnt_r <= cnt_r - 1'b1;
        if (took_w && mac_took_lo_i) begin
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
        //! THE QUARANTINE. A reset that ends with no forget_i in it held the
        //! sys side alone: the eth side may replay old frames, whose ends are
        //! not the counted frames', and the counted frames it destroyed never
        //! end. No end is evidence after it, so the gate stays closed, and
        //! reports it, until the next forget_i
        if (!reinit_i) seen_r <= 1'b0;
        if (rst_r && !reinit_i && !seen_r) begin
          quar_r   <= 1'b1;
          to_evt_o <= 1'b1;
        end
      end
    end
  end : account

endmodule

`default_nettype wire
