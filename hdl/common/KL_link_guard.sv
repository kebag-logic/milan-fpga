/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_link_guard: resets the Ethernet MAC when a clock of the PHY has stopped, and lets it go when both run again.
 *
 * Why: one side of the MAC runs on clocks that come from the PHY (GMII: both from RXC; MII: TX_CLK and RX_CLK). When
 * the link drops, they stop or jump, and the FIFOs between this side and the system side get out of step. The MAC then
 * sends nothing more until both sides have been reset together.
 *
 * How it sees a clock: each one drives a bit that changes on every cycle (rx_tgl_i, tx_tgl_i). If the bit stays the
 * same for DEAD_CYC_C cycles of clk_i, the clock has stopped. These two bits must have no reset, or the guard would
 * stop them with its own and never let go.
 *
 *   RUN_S      Nothing is held. A stopped clock, a rising man_reinit_i or mode_hold_i starts an episode.
 *   HOLD_S     Both resets are on, until both clocks run and mode_hold_i is 0.
 *   SETTLE_S   Both clocks must go on for SETTLE_CYC_C cycles. Half-way eth_rst_o ends, at the end reinit_o. If a clock
 *              stops, it is HOLD_S again.
 *
 * The Ethernet side starts first, so the system side finds it ready, with all FIFO pointers at 0.
 *
 * A clock that has not run since the reset does not count as stopped, so a build without a PHY stays in RUN_S.
 * With dis_i only mode_hold_i starts an episode, and that one runs to its end. In the cycle after it the other causes
 * count once more, and both resets are on for that cycle. At any other time man_reinit_i resets the system side alone.
 * docs/litex/CLOCK_DOMAINS.md has the resets of the whole design.
 */

`default_nettype none

module KL_link_guard #(
  //! cycles of clk_i without a change after which a clock has stopped: 82 us at 50 MHz. The slowest Ethernet clock,
  //! 2.5 MHz at 10 Mb/s, changes its bit every 400 ns
  parameter int unsigned DEAD_CYC_C   = 4096,
  //! cycles of clk_i for which both clocks must run before the MAC starts: 42 ms at 50 MHz. The PHY's clocks are not
  //! steady while it sets up a link. milan_soc.py relies on a long time here: the resets of its FIFOs end some cycles
  //! apart
  parameter int unsigned SETTLE_CYC_C = 2097152
) (
  //! always runs. Not 62.5 MHz or a whole fraction of it: at 1 Gb/s each look at a bit would find the same value
  input  wire        clk_i,
  input  wire        rst_n,          //! synchronous reset, active low

  // ---- from the Ethernet clocks, not synchronous to clk_i ----
  input  wire        rx_tgl_i,       //! changes on every cycle of the receive clock
  input  wire        tx_tgl_i,       //! changes on every cycle of the transmit clock
  input  wire        act_tgl_i,      //! changes with every received frame

  // ---- control ----
  input  wire        dis_i,          //! LINK_CTRL[2]: 1 switches the guard off
  input  wire        freeze_i,       //! LINK_CTRL[3]: 1 hides both clocks: one that has run counts as stopped (a test)
  input  wire        mode_hold_i,    //! 1 while the MAC changes its clock: keep both resets on
  output wire        mode_grant_o,   //! both resets are on, the MAC may change its clock
  input  wire        man_reinit_i,   //! LINK_CTRL[1], or KL_gptp_txret asks for a reset

  // ---- resets and state ----
  output wire        reinit_o,       //! resets the MAC's system side
  output wire        eth_rst_o,      //! resets the MAC's Ethernet side; ends before reinit_o
  //! 0: the receive clock has stopped. A sign of the link without MDIO or software; also 1 before that clock ever ran
  output wire        link_est_o,
  output wire [31:0] stat_o,         //! register LINKG_STAT

  // ---- episodes ----
  //! KL_gptp_txret drops its frames by a reset and must know that this has happened (#360). The two resets do not tell:
  //! man_reinit_i also drives reinit_o, and dis_i can end both in the middle of an episode
  output logic       epi_start_o,    //! pulse: an episode starts, both resets are on
  output logic       epi_done_o,     //! pulse: it ran to the end; not when dis_i or rst_n ended it
  output wire        epi_busy_o      //! 1: an episode runs
);

  // ---- synchronizers ----
  logic [2:0] rx_sync_r, tx_sync_r, act_sync_r;
  logic       man_reinit_r;

  always_ff @(posedge clk_i) begin : sync_ffs
    rx_sync_r    <= {rx_sync_r[1:0],  rx_tgl_i};
    tx_sync_r    <= {tx_sync_r[1:0],  tx_tgl_i};
    act_sync_r   <= {act_sync_r[1:0], act_tgl_i};
    man_reinit_r <= man_reinit_i;
  end : sync_ffs

  wire rx_trans_w  = (rx_sync_r[2]  ^ rx_sync_r[1])  && !freeze_i;
  wire tx_trans_w  = (tx_sync_r[2]  ^ tx_sync_r[1])  && !freeze_i;
  wire act_trans_w = (act_sync_r[2] ^ act_sync_r[1]);

  //! A request runs a whole episode, as the level resets the system side only. The Ethernet side needs it too: the
  //! FIFOs can get out of step while both clocks run, by a short bounce or a new configuration. An edge during an
  //! episode starts no other
  wire man_edge_w  = man_reinit_i && !man_reinit_r;

  // ---- does each clock run? ----
  localparam int unsigned DEADW_C = $clog2(DEAD_CYC_C + 1);

  //! *_dead_r counts the cycles without a change; *_armed_r: the clock has run since the reset
  logic [DEADW_C-1:0] rx_dead_r, tx_dead_r;
  logic               rx_alive_r, tx_alive_r;
  logic               rx_armed_r, tx_armed_r;

  always_ff @(posedge clk_i) begin : liveness
    if (!rst_n) begin
      rx_dead_r  <= '0;
      tx_dead_r  <= '0;
      rx_alive_r <= 1'b1;
      tx_alive_r <= 1'b1;
      rx_armed_r <= 1'b0;
      tx_armed_r <= 1'b0;
    end
    else begin
      if (rx_trans_w) rx_armed_r <= 1'b1;
      if (tx_trans_w) tx_armed_r <= 1'b1;

      if (rx_trans_w)                             rx_dead_r <= '0;
      else if (rx_dead_r != DEADW_C'(DEAD_CYC_C)) rx_dead_r <= rx_dead_r + 1'b1;
      rx_alive_r <= !rx_armed_r || (rx_dead_r != DEADW_C'(DEAD_CYC_C)) || rx_trans_w;

      if (tx_trans_w)                             tx_dead_r <= '0;
      else if (tx_dead_r != DEADW_C'(DEAD_CYC_C)) tx_dead_r <= tx_dead_r + 1'b1;
      tx_alive_r <= !tx_armed_r || (tx_dead_r != DEADW_C'(DEAD_CYC_C)) || tx_trans_w;
    end
  end : liveness

  //! cycles since the last frame. After 2^27 - 1, 2.7 s at 50 MHz, act_recent_w falls. For LINKG_STAT only
  logic [26:0] act_age_r;
  wire         act_recent_w = (act_age_r != '1);

  always_ff @(posedge clk_i) begin : act_age
    if (!rst_n)           act_age_r <= '1;
    else if (act_trans_w) act_age_r <= '0;
    else if (!act_recent_w) ;
    else                  act_age_r <= act_age_r + 1'b1;
  end : act_age

  // ---- the episode ----
  typedef enum logic [1:0] {
    RUN_S,       //! no episode
    HOLD_S,      //! waits for both clocks and for the end of mode_hold_i
    SETTLE_S     //! both clocks run, but not for long enough yet
  } state_t;

  localparam int unsigned SETW_C = $clog2(SETTLE_CYC_C + 1);
  //! here eth_rst_o ends: each side then has half of the time
  localparam int unsigned ETH_REL_CYC_C = SETTLE_CYC_C / 2;

  state_t             state_r;
  logic [SETW_C-1:0]  settle_r;
  logic [15:0]        bounce_cnt_r;
  logic               guard_rst_r;
  logic               eth_rst_r;
  logic               bounced_r;   //! this episode is in bounce_cnt_r

  //! dis_i must not cut an episode short in which the MAC changes its clock
  logic mode_episode_r;
  always_ff @(posedge clk_i) begin : mode_episode
    if (!rst_n) mode_episode_r <= 1'b0;
    else if (mode_hold_i) mode_episode_r <= 1'b1;
    else if (state_r == RUN_S) mode_episode_r <= 1'b0;
  end : mode_episode

  assign mode_grant_o = mode_hold_i && state_r == HOLD_S && eth_rst_r;

  wire both_alive_w = rx_alive_r && tx_alive_r;

  always_ff @(posedge clk_i) begin : guard_fsm
    if (!rst_n) begin
      state_r      <= RUN_S;
      settle_r     <= '0;
      bounce_cnt_r <= '0;
      guard_rst_r  <= 1'b0;
      eth_rst_r    <= 1'b0;
      bounced_r    <= 1'b0;
      epi_start_o  <= 1'b0;
      epi_done_o   <= 1'b0;
    end
    else if (dis_i && !mode_hold_i && !mode_episode_r) begin
      state_r     <= RUN_S;
      guard_rst_r <= 1'b0;
      eth_rst_r   <= 1'b0;
      bounced_r   <= 1'b0;
      // no epi_done_o: the resets end here without their full time
      epi_start_o <= 1'b0;
      epi_done_o  <= 1'b0;
    end
    else begin
      epi_start_o <= 1'b0;
      epi_done_o  <= 1'b0;
      unique case (state_r)
        RUN_S : begin
          guard_rst_r <= 1'b0;
          eth_rst_r   <= 1'b0;
          if (!both_alive_w || man_edge_w || mode_hold_i) begin
            state_r      <= HOLD_S;
            guard_rst_r  <= 1'b1;
            eth_rst_r    <= 1'b1;
            epi_start_o  <= 1'b1;
            // bounce_cnt_r counts stopped clocks, not requests
            if (!both_alive_w) begin
              bounced_r    <= 1'b1;
              bounce_cnt_r <= (&bounce_cnt_r) ? bounce_cnt_r
                                              : bounce_cnt_r + 16'd1;
            end
            else begin
              bounced_r    <= 1'b0;
            end
          end
        end

        HOLD_S : begin
          guard_rst_r <= 1'b1;
          eth_rst_r   <= 1'b1;
          // a clock that stops in a requested episode counts too, once
          if (!both_alive_w && !bounced_r) begin
            bounced_r    <= 1'b1;
            bounce_cnt_r <= (&bounce_cnt_r) ? bounce_cnt_r
                                            : bounce_cnt_r + 16'd1;
          end
          if (both_alive_w && !mode_hold_i) begin
            state_r  <= SETTLE_S;
            settle_r <= '0;
          end
        end

        SETTLE_S : begin
          guard_rst_r <= 1'b1;
          if (!both_alive_w || mode_hold_i) begin
            state_r   <= HOLD_S;
            eth_rst_r <= 1'b1;
          end
          else if (settle_r == SETW_C'(SETTLE_CYC_C)) begin
            state_r     <= RUN_S;
            guard_rst_r <= 1'b0;
            bounced_r   <= 1'b0;
            epi_done_o  <= 1'b1;
          end
          else begin
            settle_r <= settle_r + 1'b1;
            if (settle_r == SETW_C'(ETH_REL_CYC_C)) eth_rst_r <= 1'b0;
          end
        end

        default : state_r <= RUN_S;
      endcase
    end
  end : guard_fsm

  assign reinit_o   = guard_rst_r || man_reinit_i;
  assign eth_rst_o  = eth_rst_r;
  assign link_est_o = rx_alive_r;
  assign epi_busy_o = (state_r != RUN_S);

  assign stat_o = {bounce_cnt_r,                       // [31:16]
                   6'b0,                               // [15:10]
                   freeze_i, dis_i,                    // [9:8]
                   act_recent_w,                       // [7]
                   guard_rst_r,                        // [6]
                   2'(state_r),                        // [5:4]
                   1'b0, eth_rst_r,                    // [3:2]
                   tx_alive_r, rx_alive_r};            // [1:0]

endmodule

`default_nettype wire
