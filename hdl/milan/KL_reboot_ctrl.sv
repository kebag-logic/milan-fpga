// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_reboot_ctrl: the end-station reset on an AECP REBOOT (#787). It turns the
// processor's held reboot_req_i into a configuration reload from flash, the
// configuration a power-on runs (IEEE 1722.1-2021 7.4.43).
//
// Four phases, one millisecond counter. A deadline ends its phase on the tick
// past it, so never before the deadline and at most one tick after it:
//   DRAIN   the saved state settles: no live writer, or nothing accepted is
//           outside a slot; at most T_DRAIN_MS_P + 1 tick.
//   EGRESS  the frames already given to the MAC reach the PHY, and the path
//           stays quiet for a whole millisecond; at most T_EGRESS_MS_C +
//           1 tick, quiet or not.
//   HOLD    phy_hold_o rises and stays up; T_HOLD_MS_P, at least the media's
//           worst-case sector erase, and longer while the writer still needs
//           the flash (nvm_owed_i), at most T_HOLD_MAX_MS_P; 1 tick more.
//   IPROG   eight words on the ICAPE2 X32 port, one per clock, the bits of
//           every byte reversed; again after every further HOLD.
// The egress account runs from reset: the port's last beat counts a frame in,
// a flip of mac_txend_tgl_i counts it out, path_busy_i is the store ahead of
// the port, and mac_flush_i clears the count. An error in it can only make
// the wait longer, never shorter. The port is not stopped (#187).
// THE BOUND, from reboot_req_i to the IPROG word: at most T_DRAIN_MS_P +
// T_EGRESS_MS_C + T_HOLD_MAX_MS_P + 3 ms + 8 clocks, and with T_HOLD_MS_P
// in its place when nvm_owed_i is low by then.
// Vendor-neutral: the SoC instantiates ICAPE2 on icap_csib_o / icap_i_o with
// RDWRB tied to write, and drives the PHY reset from phy_hold_o.
//
// Why each phase is there, and every bound: docs/design/REBOOT_RESET.md.
// Spec refs: IEEE 1722.1-2021 7.4.43; Milan v1.2 5.6.3.3, 5.6.3.5.8,
// 5.6.3.5.11; IEEE 802.3-2022 3.2.1, 3.2.2, 4.4.2 (Table 4-2);
// docs/design/SAVED_STATE_FASTCONNECT.md sections 7, 9.2 and 9.4.

`default_nettype none

module KL_reboot_ctrl #(
  //! the longest the saved state may take to settle, in milliseconds: the
  //! producer debounce (500 ms) and the writer debounce (1,000 ms) before a
  //! commit, plus T-NVM-COMMIT-TIMEOUT (8,000 ms) for the commit itself
  //! (SAVED_STATE_FASTCONNECT.md 9.4), rounded up
  parameter int unsigned T_DRAIN_MS_P = 10_000,
  //! how long the PHY is held in reset before each IPROG, in milliseconds:
  //! the media's worst-case 64 KiB sector erase, tSE(max) 3,000 ms
  //! (SAVED_STATE_FASTCONNECT.md 9.4), plus the margin the writer's own
  //! erase wait carries; far above the PHY's minimum reset pulse
  parameter int unsigned T_HOLD_MS_P  = 3_500,
  //! the longest that hold waits for nvm_owed_i, in milliseconds: above the
  //! two saves the writer can still owe a good flash (REBOOT_RESET.md
  //! section 4). A flash still busy then is at fault, and the reload comes
  parameter int unsigned T_HOLD_MAX_MS_P = 12_000,
  //! the most octets of line time the MAC can still owe when the egress
  //! wait starts: every buffer from the MAC port to the PHY interface, each
  //! frame those buffers can hold with its preamble, start delimiter,
  //! padding, FCS and inter-frame gap, and one maximum frame already being
  //! sent. The SoC states it from the depths its FIFOs are built with
  //! (sw/litex/milan_soc.py, _mac_tx_egress_octets)
  parameter int unsigned MAC_TX_OCTETS_P = 32_768,
  //! the most octets the datapath's own path ahead of the MAC port can
  //! still owe when the egress wait starts, without the envelope: the bytes
  //! its store holds and the gap its gasket inserts after each frame. The
  //! datapath states it from its own depths (milan_datapath.sv,
  //! REBOOT_PATH_OCTETS_C); 0 where nothing is stored
  parameter int unsigned PATH_TX_OCTETS_P = 0,
  //! the most frames that store can hold; each adds the envelope above
  parameter int unsigned PATH_FRAMES_P    = 0,
  //! the slowest line rate that MAC runs at, in Mbps
  parameter int unsigned MAC_MIN_MBPS_P  = 10
) (
  input  wire        clk_i,          //! the datapath clock (axis_clk)
  input  wire        rst_n,          //! synchronous active-low reset
  input  wire        ms_tick_i,      //! one-cycle pulse per millisecond

  //! the processor's REBOOT request: a level, held until reset (#203). Any
  //! cycle it reads 1 starts the reset; nothing later can cancel it
  input  wire        reboot_req_i,
  //! KL_nvm_backend's published status (SAVED_STATE_FASTCONNECT.md 9.1)
  input  wire        nvm_backed_i,   //! a writer answered within its deadline
  input  wire        nvm_dirty_i,    //! committable image work no slot holds
  input  wire        nvm_pend_i,     //! accepted work not yet committable
  //! the writer still needs the flash: the reload, which reads it, waits
  input  wire        nvm_owed_i,

  //! the datapath's MAC port: a beat is taken
  input  wire        mac_tx_beat_i,
  input  wire        mac_tx_frame_i, //! ...and it is a frame's last
  //! ASYNCHRONOUS: the MAC flips it on the last octet of every frame it
  //! hands its PHY. Frames end at least 84 octet times apart (IEEE 802.3
  //! minFrameSize, preamble, start delimiter and gap), 672 ns at 1 Gb/s
  input  wire        mac_txend_tgl_i,
  //! the link guard holds the MAC's whole transmit side in reset
  input  wire        mac_flush_i,
  //! the datapath holds a frame, or part of one, ahead of its MAC port
  input  wire        path_busy_i,

  //! hold the PHY in reset: rises when the egress wait ends, held until reset
  output logic       phy_hold_o,
  //! ICAPE2 CSIB, active low: 0 for exactly the eight IPROG clocks
  output logic       icap_csib_o,
  //! ICAPE2 I[31:0]: the IPROG word of this clock, bits of each byte
  //! reversed; the dummy word whenever icap_csib_o is 1
  output logic [31:0] icap_i_o
);

  typedef enum logic [2:0] {
    S_IDLE   = 3'd0,
    S_DRAIN  = 3'd1,
    S_EGRESS = 3'd2,
    S_HOLD   = 3'd3,
    S_IPROG  = 3'd4
  } state_e;

  //! octets of line time a frame occupies beyond the bytes the MAC buffers:
  //! padding up to minFrameSize less its FCS (60), the FCS (4), preamble and
  //! start delimiter (8) and interPacketGap (12) (IEEE 802.3-2022 3.2.1,
  //! 3.2.2, Table 4-2)
  localparam int unsigned FRAME_OVERHEAD_OCTETS_C = 60 + 4 + 8 + 12;
  //! THE EGRESS BOUND, derived: the time to send MAC_TX_OCTETS_P and the
  //! path's octets with their envelopes at MAC_MIN_MBPS_P, rounded up to
  //! whole milliseconds (a Mb/s is 1,000 bits per millisecond), plus the
  //! quiet millisecond the wait ends on
  localparam int unsigned BITS_PER_MS_C  = MAC_MIN_MBPS_P * 1000;
  localparam int unsigned PATH_OWED_C    = PATH_TX_OCTETS_P
                                           + PATH_FRAMES_P * FRAME_OVERHEAD_OCTETS_C;
  localparam int unsigned T_SEND_MS_C    = ((MAC_TX_OCTETS_P + PATH_OWED_C) * 8
                                            + BITS_PER_MS_C - 1)
                                           / BITS_PER_MS_C;
  localparam int unsigned T_EGRESS_MS_C  = T_SEND_MS_C + 1;
  //! every frame occupies at least FRAME_OVERHEAD_OCTETS_C of line time, so
  //! the MAC can never owe more frames than this; the count saturates there
  localparam int unsigned FLY_MAX_C      = MAC_TX_OCTETS_P / FRAME_OVERHEAD_OCTETS_C + 1;
  localparam int unsigned FLY_W_C        = $clog2(FLY_MAX_C + 1);

  //! the millisecond counter covers the longest of the three waits
  localparam int unsigned T_DH_MS_C  = (T_DRAIN_MS_P > T_HOLD_MAX_MS_P) ? T_DRAIN_MS_P : T_HOLD_MAX_MS_P;
  localparam int unsigned T_MAX_MS_C = (T_DH_MS_C > T_EGRESS_MS_C) ? T_DH_MS_C : T_EGRESS_MS_C;
  localparam int unsigned MS_W_C     = $clog2(T_MAX_MS_C + 1);

  if (T_HOLD_MS_P < 1 || T_DRAIN_MS_P < 1 || T_HOLD_MAX_MS_P < T_HOLD_MS_P) begin : g_refuse_waits
    $error("KL_reboot_ctrl: T_DRAIN_MS_P=%0d and T_HOLD_MS_P=%0d must both be at least 1 ms, and T_HOLD_MAX_MS_P=%0d at least T_HOLD_MS_P.",
           T_DRAIN_MS_P, T_HOLD_MS_P, T_HOLD_MAX_MS_P);
  end
  //! one maximum frame on the line is the least any MAC can owe: an
  //! envelope frame (maxEnvelopeFrameSize 2,000 octets) with its preamble,
  //! start delimiter and gap (IEEE 802.3-2022 Table 4-2)
  if (MAC_MIN_MBPS_P < 1 || MAC_TX_OCTETS_P < 2_020) begin : g_refuse_egress
    $error("KL_reboot_ctrl: MAC_MIN_MBPS_P=%0d must be at least 1 and MAC_TX_OCTETS_P=%0d at least one maximum frame on the line (2,020 octets).",
           MAC_MIN_MBPS_P, MAC_TX_OCTETS_P);
  end

  //! the IPROG sequence of the 7-series configuration interface, written as
  //! the configuration words (type-1 packet headers: write = 0x3000_0000 |
  //! register << 13 | word count; WBSTAR is register 0b10000, CMD 0b00100,
  //! IPROG is command 0b01111)
  function automatic logic [31:0] iprog_word_f(input logic [2:0] idx);
    case (idx)
      3'd0:    iprog_word_f = 32'hFFFF_FFFF;  // dummy word
      3'd1:    iprog_word_f = 32'hAA99_5566;  // sync word
      3'd2:    iprog_word_f = 32'h2000_0000;  // type-1 NOOP
      3'd3:    iprog_word_f = 32'h3002_0001;  // type-1 write, 1 word, WBSTAR
      3'd4:    iprog_word_f = 32'h0000_0000;  // WBSTAR: the bitstream at flash offset 0
      3'd5:    iprog_word_f = 32'h3000_8001;  // type-1 write, 1 word, CMD
      3'd6:    iprog_word_f = 32'h0000_000F;  // IPROG
      default: iprog_word_f = 32'h2000_0000;  // type-1 NOOP
    endcase
  endfunction

  //! ICAPE2 takes each byte with its bits reversed (D0 is the MSB of a byte)
  function automatic logic [31:0] byte_swap_bits_f(input logic [31:0] w);
    for (int b = 0; b < 4; b++)
      for (int i = 0; i < 8; i++)
        byte_swap_bits_f[8*b + i] = w[8*b + 7 - i];
  endfunction

  state_e             state_r;
  logic [MS_W_C-1:0]  ms_r;
  logic [2:0]         idx_r;
  logic               hold_r;
  logic               quiet_r;    //! the egress path has been empty since the last tick
  logic               in_frame_r; //! the port has taken a frame's first beat, not its last
  logic [FLY_W_C-1:0] fly_r;      //! frames handed to the MAC and not yet at its PHY
  logic [2:0]         txend_sync_r;
  logic               drained_w, idle_w, txend_w, took_w;
  logic               drain_exp_w, egress_exp_w, hold_exp_w;

  //! durable, or nobody left to make it durable (SAVED_STATE_FASTCONNECT.md
  //! 9.3: backed 1 with dirty 0 and pend 0 is the durable row)
  assign drained_w    = ~nvm_backed_i | (~nvm_dirty_i & ~nvm_pend_i);
  //! a frame's last octet reached the PHY: one edge of the synchronised toggle
  assign txend_w      = txend_sync_r[2] ^ txend_sync_r[1];
  //! the port handed the MAC a whole frame
  assign took_w       = mac_tx_beat_i & mac_tx_frame_i;
  //! nothing on its way to the PHY: none stored ahead of the port, no
  //! frame half taken, none in the MAC
  assign idle_w       = ~path_busy_i & ~in_frame_r & (fly_r == '0);
  //! a wait expires on the tick past its bound, so it never ends early
  assign drain_exp_w  = ms_tick_i & (ms_r == MS_W_C'(T_DRAIN_MS_P));
  assign egress_exp_w = ms_tick_i & (ms_r == MS_W_C'(T_EGRESS_MS_C));
  assign hold_exp_w   = ms_tick_i & (((ms_r >= MS_W_C'(T_HOLD_MS_P)) & ~nvm_owed_i)
                                     | (ms_r == MS_W_C'(T_HOLD_MAX_MS_P)));

  always_ff @(posedge clk_i) begin : egress_account
    if (!rst_n) begin
      txend_sync_r <= '0;
      in_frame_r   <= 1'b0;
      fly_r        <= '0;
    end else begin
      txend_sync_r <= {txend_sync_r[1:0], mac_txend_tgl_i};
      if (mac_tx_beat_i) in_frame_r <= ~mac_tx_frame_i;
      //! saturating both ways: a count above the truth only lengthens the
      //! wait to its bound, and an edge with nothing counted (the first
      //! clocks after a reset) must not wrap it
      if (mac_flush_i)
        fly_r <= '0;
      else if (took_w && !txend_w && fly_r != FLY_W_C'(FLY_MAX_C))
        fly_r <= fly_r + 1'b1;
      else if (txend_w && !took_w && fly_r != '0)
        fly_r <= fly_r - 1'b1;
    end
  end : egress_account

  always_ff @(posedge clk_i) begin : seq
    if (!rst_n) begin
      state_r <= S_IDLE;
      ms_r    <= '0;
      idx_r   <= '0;
      hold_r  <= 1'b0;
      quiet_r <= 1'b0;
    end else begin
      case (state_r)
        S_IDLE: begin
          ms_r <= '0;
          if (reboot_req_i) state_r <= S_DRAIN;
        end
        S_DRAIN: begin
          if (drained_w || drain_exp_w) begin
            state_r <= S_EGRESS;
            ms_r    <= '0;
            quiet_r <= 1'b0;
          end else if (ms_tick_i) begin
            ms_r <= ms_r + 1'b1;
          end
        end
        S_EGRESS: begin
          //! empty at the last tick, on every clock since, and at this one
          if ((ms_tick_i && quiet_r && idle_w) || egress_exp_w) begin
            state_r <= S_HOLD;
            ms_r    <= '0;
            hold_r  <= 1'b1;
          end else if (ms_tick_i) begin
            ms_r    <= ms_r + 1'b1;
            quiet_r <= idle_w;
          end else if (!idle_w) begin
            quiet_r <= 1'b0;
          end
        end
        S_HOLD: begin
          if (hold_exp_w) begin
            state_r <= S_IPROG;
            ms_r    <= '0;
          end else if (ms_tick_i) begin
            ms_r <= ms_r + 1'b1;
          end
        end
        S_IPROG: begin  // one word per clock, then hold again
          idx_r <= idx_r + 1'b1;
          if (idx_r == 3'd7) state_r <= S_HOLD;
        end
        //! no other encoding is reachable; the held request restarts the
        //! sequence, and hold_r stays as it is
        default: state_r <= S_IDLE;
      endcase
    end
  end : seq

  assign phy_hold_o    = hold_r;
  assign icap_csib_o   = (state_r != S_IPROG);
  //! idx_r rests at 0 outside S_IPROG, whose word is the dummy word
  assign icap_i_o      = byte_swap_bits_f(iprog_word_f(idx_r));

endmodule : KL_reboot_ctrl

`default_nettype wire
