// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_mac_tx_gate: the MAC's lower-frame gate (#1118, #1115 G). At most one
// lower-class frame (gPTP or control) is inside the MAC at any time, so a
// class A PDU waits behind at most one, the interference of non-preemptive
// strict priority (IEEE 802.1Q-2022 8.6.8.1).
//
// Clock and reset: clk_i; rst_n, synchronous, active low. Out of reset the
// counts are 0 and the gate is open. mac_txend_tgl_i is asynchronous.
// It counts the frames the MAC has taken and not sent. A lower frame closes
// the gate when it is admitted, and its own end opens it: it holds the gate
// until it has LEFT the MAC. Class A frames never close the gate.
// recovery_i and drop_i: closed on their clocks, and on the one after drop_i.
// forget_i: every frame the MAC held is gone. Only it clears the counts.
// THE QUARANTINE: a reset (reinit_i) with no forget_i in it leaves no end that
// can be trusted, so the gate is closed from its end until the next forget_i.
// THE TIMER NEVER OPENS THE GATE. After TO_CYC_P clocks without the frame's
// end it raises to_evt_o once, and stuck_o while the gate stays closed.
// The counts saturate and never wrap. No firmware enable: it is autonomous.
// It never cuts a frame: the arbiter reads open_o at a first beat only.
//
// How each rule follows, and what a lost frame does: doc/KL_mac_tx_gate.md.
// Spec refs: IEEE 802.1Q-2022 8.6.8.1; IEEE 802.3-2022 3.2.1, 4.4.2 (Table
// 4-2); docs/fpga/FPGA_DESIGN.md 1.2.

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
