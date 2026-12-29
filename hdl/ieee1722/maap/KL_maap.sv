/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_maap: claims a block of multicast addresses for the talkers and defends it (MAAP, IEEE 1722-2016 Annex B).
 *
 * The pool is 91:E0:F0:00:00:00 plus an offset below 0xFE00. addr_o is the first address of the block, count_i its
 * size. The address is ours only while addr_valid_o is 1.
 *
 * States (Table B.7; its INITIAL is IDLE here, its DEFEND is ANNOUNCE):
 *   IDLE      enable_i draws an offset, or takes seed_offset_i once if it fits the pool -> PROBE
 *   PROBE     four PROBEs, the first at once, then every 517 to 581 ms -> ANNOUNCE
 *   ANNOUNCE  an ANNOUNCE at once, then every 30.5 to 31.5 s; the address is valid
 * enable_i = 0 ends the claim from any state. The return of the link draws a new offset and probes again.
 *
 * A received range counts only if it shares an address with ours. Then:
 *   received   in PROBE                       in ANNOUNCE
 *   PROBE      new offset, unless our MAC     DEFEND with the shared range, to the
 *              is the lower one               station that probed
 *   DEFEND     new offset                     new offset, unless our MAC is the lower one
 *   ANNOUNCE   new offset                     new offset, unless our MAC is the lower one
 *
 * Limits: a received frame with a VLAN tag is not read. One DEFEND can wait; a PROBE that comes while one waits or is
 * being sent gets no answer.
 *
 * Reasons and the clauses: docs/design/MAAP_FABRIC.md. How the parts work: doc/KL_maap/KL_maap.md.
 */

`default_nettype none

module KL_maap #(
  parameter int unsigned CLK_FREQ_HZ_P = 50_000_000  //! frequency of clk_i in Hz, for the timers
)(
  input  wire         clk_i,             //! the one clock
  input  wire         rst_n,             //! active low, synchronous

  input  wire         enable_i,          //! 1 = claim a block and hold it
  input  wire         port_operational_i, //! 1 = the link is up; a rise starts a new claim
  input  wire [7:0]   count_i,           //! addresses in the block
  input  wire [31:0]  realtime_ns_i,     //! local time, for the seed of the generator
  input  wire [47:0]  station_mac_i,     //! our MAC, [47:40] first on the wire
  input  wire [15:0]  seed_offset_i,     //! an offset to try first
  input  wire         seed_valid_i,      //! 1 = use it, once after each enable

  //! received frames, only watched; the first byte is in [7:0]
  input  wire [63:0]  rx_tdata_i,
  input  wire [7:0]   rx_tkeep_i,
  input  wire         rx_tvalid_i,
  input  wire         rx_tready_i,
  input  wire         rx_tlast_i,
  input  wire         rx_tuser_i,       //! with the last beat: the frame is bad (wrong FCS or too short)

  //! frames to send, 60 bytes each
  output logic [63:0] m_axis_tdata,
  output logic [7:0]  m_axis_tkeep,
  output logic        m_axis_tvalid,
  output logic        m_axis_tlast,
  input  wire         m_axis_tready,

  //! the claim
  output logic [47:0] addr_o,            //! first address of the block
  output logic        addr_valid_o,      //! 1 = it is ours

  //! status
  output logic [1:0]  state_o,           //! 0 IDLE, 1 PROBE, 2 ANNOUNCE
  output logic [15:0] offset_o,          //! the last offset taken
  output logic [7:0]  conflicts_o,       //! new offsets after a conflict; stops at 255
  output logic [7:0]  defends_o          //! DEFENDs sent; stops at 255
);

  // ---- Annex B constants ---------------------------------------------------
  localparam logic [31:0] POOL_BASE_HI_C = 32'h91E0_F000;  //! bytes 0..3
  localparam logic [15:0] POOL_SIZE_C    = 16'hFE00;
  localparam logic [47:0] MAAP_DST_C     = 48'h91E0_F000_FF00;  //! Table B.10
  localparam logic [7:0]  CDL_C          = 8'd16;    //! B.2.1, every frame
  localparam logic [1:0]  MSG_PROBE_C    = 2'd1;     //! Table B.1
  localparam logic [1:0]  MSG_DEFEND_C   = 2'd2;
  localparam logic [1:0]  MSG_ANNOUNCE_C = 2'd3;
  //! one, and MAAP_PROBE_RETRANSMITS = 3 more (Table B.8)
  localparam int unsigned PROBE_SENDS_C  = 4;
  //! The timers count N ms: N = 518 + 0 to 63 for a PROBE (B.3.4.2: over 500, below 600 ms), N = 30488 + 0 to 1023
  //! for an ANNOUNCE (B.3.4.1: over 30, below 32 s). The first ms may be cut, and a frame being sent delays the next.
  localparam int unsigned PROBE_MIN_MS_C    = 518;
  localparam int unsigned ANNOUNCE_MIN_MS_C = 30488;

  typedef enum logic [1:0] { IDLE_S, PROBE_S, ANNOUNCE_S } mstate_t;
  mstate_t state_r;
  assign state_o = state_r;

  // ---- 1 ms and the random generator ----
  localparam int unsigned TICK_DIV_C = CLK_FREQ_HZ_P / 1000;
  logic [$clog2(TICK_DIV_C)-1:0] tickdiv_r;
  logic         tick_ms_w;
  assign tick_ms_w = (tickdiv_r == '0);

  //! The generator (B.3.6.1) steps in every cycle. The first enable seeds it with our MAC plus the time, since software
  //! sets the MAC after the reset. It would stay at 0, so a seed of 0 is replaced.
  logic [31:0]  lfsr_r;
  logic         rng_seeded_r;           //! it has its seed
  function automatic [31:0] lfsr_step(input [31:0] s);
    lfsr_step = {s[30:0], s[31] ^ s[21] ^ s[1] ^ s[0]};
  endfunction
  wire  [31:0]  lfsr_next_w = lfsr_step(lfsr_r);
  wire  [31:0]  mac_seed_w  = station_mac_i[31:0] + realtime_ns_i;
  wire  [31:0]  enable_seed_w = (mac_seed_w == 32'h0) ? 32'hACE1 : mac_seed_w;
  //! the first draw takes the state after the seed, as the firmware does (#696)
  wire  [31:0]  seed_next_w = lfsr_step(enable_seed_w);

  //! The first draw must differ between stations with near MACs that start together (#696). So each of its bits is the
  //! parity of the state under one row of these tables. Two seeds that are 2**i apart give blocks of up to 8 addresses
  //! that do not meet, and different PROBE times; the page has the proof and its one exception.
  localparam logic [16*32-1:0] OFFSET_FOLD_C = {  //! rows 15..0
    32'h0100_0410, 32'h0002_0104, 32'h0210_0008, 32'h0004_4800,
    32'h1000_0084, 32'h0820_0000, 32'h0011_1000, 32'h2000_8001,
    32'h8080_8000, 32'h8008_0040, 32'h4800_2000, 32'h0400_0220,
    32'h1008_0002, 32'h0810_0040, 32'h1040_0000, 32'h0000_0081
  };
  localparam logic [6*32-1:0] PROBE_FOLD_C = {  //! rows 5..0
    32'h1011_2104, 32'h804A_4200, 32'h4900_8050,
    32'h0284_1420, 32'h0000_0409, 32'h2420_0880
  };
  function automatic [15:0] offset_fold(input [31:0] s);
    for (int i = 0; i < 16; i++) offset_fold[i] = ^(s & OFFSET_FOLD_C[32*i +: 32]);
  endfunction
  function automatic [5:0] probe_fold(input [31:0] s);
    for (int i = 0; i < 6; i++) probe_fold[i] = ^(s & PROBE_FOLD_C[32*i +: 32]);
  endfunction

  // ---- the claim ----
  logic [15:0]  offset_r;
  logic [2:0]   probe_left_r;            //! PROBEs still to send, 4 to 1
  logic [15:0]  timer_ms_r;              //! ms to the next PROBE or ANNOUNCE
  logic         seed_used_r;
  logic         port_operational_r;
  wire port_operational_p = port_operational_i && !port_operational_r;
  assign offset_o = offset_r;
  assign addr_o   = {POOL_BASE_HI_C, offset_r};
  assign addr_valid_o = (state_r == ANNOUNCE_S);

  //! An offset whose block fits the pool. Not every offset is equally likely, which B.3.6.1 asks for.
  function automatic [15:0] rand_offset(input [15:0] rnd, input [7:0] cnt);
    logic [15:0] o;
    o = (rnd >= POOL_SIZE_C) ? 16'(rnd - POOL_SIZE_C) : rnd;
    if (o > 16'(POOL_SIZE_C - 16'(cnt))) o = 16'(POOL_SIZE_C - 16'(cnt));
    rand_offset = o;
  endfunction

  wire [15:0] probe_iv_w    = 16'(PROBE_MIN_MS_C)    + {10'd0, probe_fold(lfsr_next_w)};
  wire [15:0] announce_iv_w = 16'(ANNOUNCE_MIN_MS_C) + {6'd0, lfsr_r[9:0]};

  // ---- receive ----
  //! Bytes of the frame: 6 to 11 source MAC, 12 to 13 EtherType, 14 subtype, 15[3:0] message type, 26 to 33 requested
  //! range, 34 to 41 conflict range (start 6 bytes, count 2). A DEFEND is judged by its conflict range, the others by
  //! the requested one (B.2.5 to B.2.8). The second is one beat after the first, in the same lanes.
  wire in_acc_w = rx_tvalid_i && rx_tready_i;

  logic [2:0]   rbeat_r;
  logic         is_maap_r;
  logic [3:0]   rx_msg_r;
  logic [47:0]  rx_src_r;                //! source MAC
  logic         rx_pool_r;               //! the first 4 bytes of the range are the pool's
  logic [15:0]  rx_start_r;              //! its offset
  logic [15:0]  rx_cnt_r;                //! its count
  logic         rx_done_p;               //! one cycle: a whole MAAP frame was read
  logic         rx_bytes_valid_r;        //! no byte was missing so far
  wire [7:0] rx_required_keep_w = (rbeat_r < 3'd5) ? 8'hFF
                                   : (rbeat_r == 3'd5) ? 8'h03 : 8'h00;
  wire rx_beat_complete_w = ((rx_tkeep_i & rx_required_keep_w) == rx_required_keep_w);

  //! byte j of a beat
  function automatic [7:0] lane(input [63:0] w, input [2:0] j);
    lane = w[8*j +: 8];
  endfunction

  wire       rx_defend_w = (rx_msg_r == {2'b00, MSG_DEFEND_C});
  wire [2:0] start_beat_w = rx_defend_w ? 3'd4 : 3'd3;
  wire [2:0] cnt_beat_w   = rx_defend_w ? 3'd5 : 3'd4;

  // ---- the shared range (Table B.7, note b) ----
  //! the ends are the first address after a range, so ranges side by side share nothing; nor does an empty one
  wire [16:0] our_end_w = {1'b0, offset_r}   + {9'd0, count_i};
  wire [16:0] req_end_w = {1'b0, rx_start_r} + {1'b0, rx_cnt_r};
  wire        conflict_w = rx_pool_r && (rx_cnt_r != 16'd0) && (count_i != 8'd0)
                           && ({1'b0, rx_start_r} < our_end_w)
                           && ({1'b0, offset_r} < req_end_w);
  //! a DEFEND waits to be sent
  logic defend_pending_r;
  //! the shared range, for the DEFEND (B.2.7, B.2.8)
  wire [15:0] conf_start_w = (rx_start_r > offset_r) ? rx_start_r : offset_r;
  wire [16:0] conf_end_w   = (req_end_w < our_end_w) ? req_end_w : our_end_w;
  wire [15:0] conf_cnt_w   = 16'(conf_end_w - {1'b0, conf_start_w});

  //! compare_MAC (B.3.6.4) compares the MACs from their last byte on; 1 = ours is lower and we keep the block (note d)
  function automatic [47:0] octet_rev(input [47:0] m);
    octet_rev = {m[7:0], m[15:8], m[23:16], m[31:24], m[39:32], m[47:40]};
  endfunction
  wire mac_lower_w = octet_rev(station_mac_i) < octet_rev(rx_src_r);

  // ---- send ----
  //! What an event can change is kept in registers for the frame being sent, so a new offset or the next received frame
  //! cannot change it. Only station_mac_i is read during the frame.
  logic        tx_busy_r;
  logic [1:0]  tx_msg_r;
  logic [47:0] tx_dst_r;                 //! DEFEND: the station that probed
  logic [15:0] tx_off_r;                 //! PROBE, ANNOUNCE: our offset
  logic [7:0]  tx_own_cnt_r;             //! PROBE, ANNOUNCE: our count
  logic [15:0] tx_defend_off_r;          //! DEFEND: the range that was asked for
  logic [15:0] tx_cnt_r;                 //! DEFEND: its count
  logic [15:0] tx_conf_start_r, tx_conf_cnt_r;
  logic [2:0]  tx_beat_r;

  function automatic [63:0] tx_beat(input [2:0] b);
    logic [7:0] f [0:63];
    logic [15:0] requested_start, requested_count;
    requested_start = (tx_msg_r == MSG_DEFEND_C) ? tx_defend_off_r : tx_off_r;
    requested_count = (tx_msg_r == MSG_DEFEND_C) ? tx_cnt_r : {8'd0, tx_own_cnt_r};
    for (int i = 0; i < 64; i++) f[i] = 8'h00;
    {f[0],f[1],f[2],f[3],f[4],f[5]} = (tx_msg_r == MSG_DEFEND_C) ? tx_dst_r
                                                                  : MAAP_DST_C;
    {f[6],f[7],f[8],f[9],f[10],f[11]} = station_mac_i;
    f[12] = 8'h22; f[13] = 8'hF0;
    f[14] = 8'hFE;                                   // MAAP
    f[15] = {6'h0, tx_msg_r};                        // message type
    f[16] = 8'h08;                                   // maap_version 1
    f[17] = CDL_C;                                   // control_data_length
    // stream_id bytes 18..25 = 0
    {f[26],f[27],f[28],f[29]} = POOL_BASE_HI_C;      // requested_start
    f[30] = requested_start[15:8]; f[31] = requested_start[7:0];
    f[32] = requested_count[15:8]; f[33] = requested_count[7:0];
    if (tx_msg_r == MSG_DEFEND_C) begin              // conflict_start, conflict_count
      {f[34],f[35],f[36],f[37]} = POOL_BASE_HI_C;
      f[38] = tx_conf_start_r[15:8]; f[39] = tx_conf_start_r[7:0];
      f[40] = tx_conf_cnt_r[15:8];   f[41] = tx_conf_cnt_r[7:0];
    end
    tx_beat = {f[{b,3'd7}], f[{b,3'd6}], f[{b,3'd5}], f[{b,3'd4}],
               f[{b,3'd3}], f[{b,3'd2}], f[{b,3'd1}], f[{b,3'd0}]};
  endfunction

  assign m_axis_tdata  = tx_beat(tx_beat_r);
  assign m_axis_tvalid = tx_busy_r;
  assign m_axis_tlast  = tx_busy_r && (tx_beat_r == 3'd7);
  assign m_axis_tkeep  = (tx_beat_r == 3'd7) ? 8'h0F : 8'hFF;

  // ---- what a received frame does (Table B.7) ----
  wire rx_hit_w = rx_done_p && (state_r != IDLE_S) && conflict_w;
  //! take a new offset
  wire restart_w = rx_hit_w &&
                   (((rx_msg_r == {2'b00, MSG_PROBE_C}) && (state_r == PROBE_S) && !mac_lower_w) ||
                    ((rx_msg_r == {2'b00, MSG_DEFEND_C}) &&
                     ((state_r != ANNOUNCE_S) || !mac_lower_w)) ||
                    ((rx_msg_r == {2'b00, MSG_ANNOUNCE_C}) &&
                     ((state_r == PROBE_S) || !mac_lower_w)));
  wire probe_hit_w = rx_hit_w && (rx_msg_r == {2'b00, MSG_PROBE_C})
                     && (state_r == ANNOUNCE_S);
  wire defend_w = defend_pending_r
                  && (state_r == ANNOUNCE_S) && !tx_busy_r;
  //! not while a DEFEND waits or is being sent: it uses the same registers
  wire save_probe_w = probe_hit_w && !defend_pending_r
                     && !(tx_busy_r && tx_msg_r == MSG_DEFEND_C);

  // ---- the state machine ----
  //! the block of seed_offset_i is in the pool (Table B.9)
  wire [16:0] seed_end_w = {1'b0, seed_offset_i} + {9'd0, count_i};
  wire seed_in_pool_w = (seed_offset_i < POOL_SIZE_C)
                         && (seed_end_w <= {1'b0, POOL_SIZE_C});
  //! the offset at enable: the given one if it is usable (note a), else a random one
  wire [15:0] new_off_w = seed_valid_i && !seed_used_r && seed_in_pool_w
                          ? seed_offset_i : rand_offset(rng_seeded_r ? lfsr_next_w[15:0]
                                                                    : offset_fold(seed_next_w), count_i);

  always_ff @(posedge clk_i) begin : maap_sm
    if (!rst_n) begin
      state_r      <= IDLE_S;
      offset_r     <= '0;
      probe_left_r <= '0;
      timer_ms_r   <= '0;
      tickdiv_r    <= '0;
      lfsr_r       <= 32'hACE1;
      rng_seeded_r <= 1'b0;
      seed_used_r  <= 1'b0;
      port_operational_r <= 1'b0;
      conflicts_o  <= '0;
      defends_o    <= '0;
      tx_busy_r    <= 1'b0;
      tx_msg_r     <= '0;
      tx_dst_r     <= '0;
      tx_off_r     <= '0;
      tx_own_cnt_r <= '0;
      tx_defend_off_r <= '0;
      tx_cnt_r     <= '0;
      tx_conf_start_r <= '0;
      tx_conf_cnt_r   <= '0;
      tx_beat_r    <= '0;
      defend_pending_r <= 1'b0;
      rbeat_r      <= '0;
      is_maap_r    <= 1'b0;
      rx_msg_r     <= '0;
      rx_src_r     <= '0;
      rx_pool_r    <= 1'b0;
      rx_start_r   <= '0;
      rx_cnt_r     <= '0;
      rx_done_p    <= 1'b0;
      rx_bytes_valid_r <= 1'b0;
    end
    else begin
      rx_done_p <= 1'b0;
      port_operational_r <= port_operational_i;

      lfsr_r    <= lfsr_next_w;
      if (enable_i && !rng_seeded_r) begin
        lfsr_r       <= enable_seed_w;
        rng_seeded_r <= 1'b1;
      end
      tickdiv_r <= (tickdiv_r == '0) ? ($bits(tickdiv_r))'(TICK_DIV_C - 1)
                                     : tickdiv_r - 1'b1;
      if (tick_ms_w && timer_ms_r != '0) timer_ms_r <= timer_ms_r - 16'd1;

      // send
      if (tx_busy_r && m_axis_tready) begin
        tx_beat_r <= tx_beat_r + 3'd1;
        if (tx_beat_r == 3'd7) begin
          tx_busy_r <= 1'b0;
          tx_beat_r <= '0;
        end
      end

      // receive
      if (in_acc_w) begin
        rx_bytes_valid_r <= rx_beat_complete_w && ((rbeat_r == '0) || rx_bytes_valid_r);
        rbeat_r <= (rbeat_r == 3'd7) ? 3'd7 : rbeat_r + 3'd1;
        if (rbeat_r == 3'd0)
          rx_src_r[47:32] <= {lane(rx_tdata_i, 3'd6), lane(rx_tdata_i, 3'd7)};
        if (rbeat_r == 3'd1) begin
          rx_src_r[31:0] <= {lane(rx_tdata_i, 3'd0), lane(rx_tdata_i, 3'd1),
                             lane(rx_tdata_i, 3'd2), lane(rx_tdata_i, 3'd3)};
          is_maap_r <= (lane(rx_tdata_i, 3'd4) == 8'h22) &&
                       (lane(rx_tdata_i, 3'd5) == 8'hF0) &&
                       (lane(rx_tdata_i, 3'd6) == 8'hFE);
          rx_msg_r  <= lane(rx_tdata_i, 3'd7) & 8'h0F;
        end
        if (rbeat_r == start_beat_w) begin
          rx_pool_r  <= {lane(rx_tdata_i, 3'd2), lane(rx_tdata_i, 3'd3),
                         lane(rx_tdata_i, 3'd4), lane(rx_tdata_i, 3'd5)}
                        == POOL_BASE_HI_C;
          rx_start_r <= {lane(rx_tdata_i, 3'd6), lane(rx_tdata_i, 3'd7)};
        end
        if (rbeat_r == cnt_beat_w)
          rx_cnt_r <= {lane(rx_tdata_i, 3'd0), lane(rx_tdata_i, 3'd1)};
        if (rx_tlast_i) begin
          rbeat_r   <= '0;
          rx_done_p <= is_maap_r && !rx_tuser_i && (rbeat_r >= 3'd5) && enable_i
                       && rx_bytes_valid_r && rx_beat_complete_w;
          is_maap_r <= 1'b0;
        end
      end

      //! a DEFEND that waits ends with the claim it belongs to
      if (!enable_i || restart_w || port_operational_p)
        defend_pending_r <= 1'b0;
      else begin
        if (defend_w) defend_pending_r <= 1'b0;
        if (save_probe_w) begin
          defend_pending_r <= 1'b1;
          tx_dst_r        <= rx_src_r;
          tx_defend_off_r <= rx_start_r;
          tx_cnt_r        <= rx_cnt_r;
          tx_conf_start_r <= conf_start_w;
          tx_conf_cnt_r   <= conf_cnt_w;
        end
      end

      //! One step a cycle, the first that applies: disable, new offset, DEFEND, the timer's frame. The timer stays at 0
      //! until its frame can go.
      case (state_r)
        IDLE_S : begin
          if (!enable_i) seed_used_r <= 1'b0;   //! seed_offset_i may be used again
          if (enable_i) begin                   //! Begin!, ReserveAddress!
            offset_r     <= new_off_w;
            seed_used_r  <= 1'b1;
            probe_left_r <= 3'(PROBE_SENDS_C);
            timer_ms_r   <= '0;                 //! sProbe at once
            state_r      <= PROBE_S;
          end
        end

        PROBE_S, ANNOUNCE_S : begin
          if (!enable_i) state_r <= IDLE_S;
          else if (restart_w || port_operational_p) begin //! Restart!
            offset_r     <= rand_offset(lfsr_r[15:0], count_i);
            probe_left_r <= 3'(PROBE_SENDS_C);
            timer_ms_r   <= '0;                 //! sProbe at once
            state_r      <= PROBE_S;
            if (restart_w)
              conflicts_o  <= (&conflicts_o) ? conflicts_o : conflicts_o + 8'd1;
          end
          else if (defend_w) begin              //! sDefend
            tx_msg_r        <= MSG_DEFEND_C;
            tx_busy_r       <= 1'b1;
            defends_o <= (&defends_o) ? defends_o : defends_o + 8'd1;
          end
          else if (timer_ms_r == '0 && !tx_busy_r) begin
            tx_busy_r <= 1'b1;
            tx_off_r  <= offset_r;
            tx_own_cnt_r <= count_i;
            if (state_r == ANNOUNCE_S) begin    //! sAnnounce
              tx_msg_r   <= MSG_ANNOUNCE_C;
              timer_ms_r <= announce_iv_w;
            end
            else begin                          //! sProbe
              tx_msg_r <= MSG_PROBE_C;
              if (probe_left_r <= 3'd1) begin
                //! probeCount!
                state_r    <= ANNOUNCE_S;
                timer_ms_r <= '0;
              end
              else begin                        //! the next PROBE
                probe_left_r <= probe_left_r - 3'd1;
                timer_ms_r   <= probe_iv_w;
              end
            end
          end
        end

        // verilator coverage_off
        default : begin
          state_r <= IDLE_S;
        end
        // verilator coverage_on
      endcase
    end
  end : maap_sm

endmodule

`default_nettype wire
