/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
/*
 * KL_mbx_evt: the mailbox's timers, and the only writer of the event ring.
 *
 * The page hdl/milan/mailbox/doc/KL_mbx_evt.md lists the sources in their order and shows how a timer and the holdoff
 * work. The rules are in docs/design/MAILBOX_SPLIT.md, "Rings, records and events"; the records are in
 * sw/mailbox/mailbox.yaml.
 *
 * The words that the code uses:
 *   source    what a record is about: the link, the grandmaster, a timer, the tick, a face event or a counter change.
 *   choose    to find the source that posts next, and whether the ring has room for its record.
 *   post      to make the chosen source's record, in the cycle after the choice, and to write it into the ring.
 *   slot      one timer. The firmware arms it with a deadline and a tag.
 *   tag       the firmware's number for one arm. It comes back in the record, so the firmware can discard an old one.
 *   epoch     CTRCHG_HOLDOFF_MS milliseconds. A descriptor's counter change is posted at most once in each.
 *
 * Why the ring never overflows: a source holds at most one record that is not posted, however often it changes, and a
 * record is posted only into four free words. A source that has to wait posts its last state or its count later.
 */

`default_nettype none

module KL_mbx_evt
  import KL_mbx_pkg::*;
(
  input  wire                           clk_i,              //! the mailbox clock
  input  wire                           rst_n,              //! synchronous active-low reset
  input  wire                           ms_tick_p_i,        //! one-cycle pulse per elapsed millisecond
  input  wire  [31:0]                   now_ms_i,           //! NOW_MS
  input  wire                           tick_en_i,          //! TICK_CTL.EN: count and post centisecond ticks

  input  wire                           tmr_cmd_p_i,        //! one-cycle pulse: TMR_CMD was written
  input  wire  [7:0]                    tmr_slot_i,         //! TMR_CMD.SLOT
  input  wire  [15:0]                   tmr_tag_i,          //! TMR_CMD.TAG
  input  wire  [1:0]                    tmr_op_i,           //! TMR_CMD.OP
  input  wire  [31:0]                   tmr_deadline_ms_i,  //! TMR_DEADLINE, the arm's absolute deadline
  output logic                          tmr_bad_p_o,        //! one-cycle pulse: the command named no slot or no op

  input  wire  [MBX_N_IF_C-1:0]         link_up_i,          //! link level per interface
  input  wire  [MBX_N_IF_C-1:0]         gm_change_p_i,      //! one-cycle pulse per interface: a grandmaster change
  input  wire  [MBX_N_IF_C*64-1:0]      gm_id_i,            //! gptp_grandmaster_id per interface
  input  wire  [MBX_N_IF_C*8-1:0]       gptp_domain_i,      //! gptp_domain_number per interface

  input  wire  [MBX_N_IF_C-1:0]         ctr_chg_p_i,        //! one-cycle pulse per interface: a served descriptor's counters moved
  input  wire  [MBX_N_IF_C*16-1:0]      ctr_chg_type_i,     //! its descriptor_type, valid with ctr_chg_p_i
  input  wire  [MBX_N_IF_C*16-1:0]      ctr_chg_index_i,    //! its descriptor_index, valid with ctr_chg_p_i
  input  wire  [MBX_N_IF_C-1:0]         avb_chg_p_i,        //! one-cycle pulse per interface: a served GET_AVB_INFO word changed
  input  wire  [MBX_N_IF_C-1:0]         asp_chg_p_i,        //! one-cycle pulse per interface: the served AS_PATH sequence changed
  input  wire  [MBX_N_IF_C-1:0]         amap_wr_p_i,        //! one-cycle pulse per interface: an edit's commit changed the live map

  input  wire  [15:0]                   evt_tail_words_i,   //! EVT_TAIL, words the core consumed
  output logic [15:0]                   evt_head_words_o,   //! EVT_HEAD, words posted here

  output logic                          wr_en_o,            //! write one event ring word
  output logic [$clog2(MBX_EVT_WORDS_C)-1:0] wr_addr_o,     //! word index inside the event ring
  output logic [31:0]                   wr_data_o           //! the word
);

  localparam int unsigned NT_C = MBX_N_TIMERS_C;
  localparam int unsigned SW_C = (NT_C > 1) ? $clog2(NT_C) : 1;   //! scanner index width
  localparam int unsigned NP_C = MBX_CTRCHG_N_PEND_C;              //! counter-change pending bits per interface
  localparam int unsigned PW_C = $clog2(NP_C);                     //! a pending bit's index width

  // ---- the timers ----
  logic [NT_C-1:0] armed_r;        //! the slot waits for its deadline
  logic [NT_C-1:0] pend_r;         //! the slot expired and is not yet posted
  logic [15:0]     tag_r [NT_C];   //! the arm's tag
  logic [31:0]     dl_r  [NT_C];   //! the arm's deadline, in NOW_MS
  logic [SW_C-1:0] scan_r;         //! the slot whose deadline is looked at in this cycle

  logic            cmd_arms_w;   //! the operation on the command's port is an arm
  logic [NT_C-1:0] cmd_slot_w;   //! the slot that the command arms or cancels in this cycle
  always_comb begin : command
    cmd_arms_w = 32'(tmr_op_i) == MBX_TMR_OP_ARM_C;
    for (int s = 0; s < int'(NT_C); s++) begin
      cmd_slot_w[s] = tmr_cmd_p_i && 32'(tmr_slot_i) == 32'(s)
                      && (cmd_arms_w || 32'(tmr_op_i) == MBX_TMR_OP_CANCEL_C);
    end
    tmr_bad_p_o = tmr_cmd_p_i && !(32'(tmr_slot_i) < NT_C
                                   && (cmd_arms_w || 32'(tmr_op_i) == MBX_TMR_OP_CANCEL_C));
  end : command

  // The deadline passed if it is less than 2^31 ms behind NOW_MS, modulo 2^32: the sign of the difference. A comparison
  // of the lower 31 bits gives the borrow into that sign; its two halves side by side keep the carry chains short.
  logic [31:0] scan_dl_w;   //! the deadline of the slot that is looked at
  logic        above_w;     //! NOW_MS[30:16] is above the deadline's
  logic        equal_w;     //! NOW_MS[30:16] equals the deadline's
  logic        reached_w;   //! NOW_MS[15:0] is at or above the deadline's
  logic        due_w;       //! that deadline passed
  assign scan_dl_w = dl_r[scan_r];
  assign above_w   = now_ms_i[30:16] > scan_dl_w[30:16];
  assign equal_w   = now_ms_i[30:16] == scan_dl_w[30:16];
  assign reached_w = now_ms_i[15:0] >= scan_dl_w[15:0];
  assign due_w     = (above_w || (equal_w && reached_w)) ^ now_ms_i[31] ^ scan_dl_w[31];

  // ---- which source posts next: the first in this list that has something ----
  typedef enum logic [2:0] {SRC_LINK_S, SRC_GM_S, SRC_TIMER_S, SRC_TICK_S, SRC_AMAP_S, SRC_AVB_S, SRC_ASP_S,
                            SRC_CTR_S} src_t;

  logic [MBX_N_IF_C-1:0] posted_up_r;   //! the link level the last LINK record carried
  logic [MBX_N_IF_C-1:0] gm_pend_r;     //! a grandmaster change not yet posted
  logic [15:0]           head_r;        //! EVT_HEAD
  logic [15:0]           seq_r;         //! the next record's SEQ
  logic [1:0]            k_r;           //! record word being written
  logic                  busy_r;        //! a record is being written
  logic [31:0]           rec_r [4];     //! the record that is being written
  logic [7:0]            tick_div_r;    //! milliseconds counted toward the next tick
  logic [15:0]           tick_cnt_r;    //! ticks counted and not yet posted, saturating
  logic [15:0]           amap_cnt_r [MBX_N_IF_C];   //! live map writes not yet posted, saturating
  logic [15:0]           avb_cnt_r  [MBX_N_IF_C];   //! AVB_INFO changes not yet posted, saturating
  logic [15:0]           asp_cnt_r  [MBX_N_IF_C];   //! AS_PATH changes not yet posted, saturating
  logic [NP_C-1:0]       ctr_pend_r [MBX_N_IF_C];   //! descriptors whose counters moved, not yet posted
  logic [NP_C-1:0]       ctr_seen_r [MBX_N_IF_C];   //! descriptors posted in this holdoff epoch
  logic [15:0]           ctr_epoch_r;   //! NOW_MS milliseconds into the holdoff epoch

  //! the pending bit of a descriptor; ALL for one that has no bit of its own
  function automatic logic [NP_C-1:0] ctr_bit_f(input logic [15:0] dtype, input logic [15:0] index);
    logic [NP_C-1:0] b;
    b = '0;
    b[MBX_CTRCHG_ALL_BIT_C] = 1'b1;
    for (int f = 0; f < int'(MBX_CTRCHG_N_SRC_C); f++) begin
      if (32'(dtype) == MBX_CTRCHG_TYPE_TBL_C[f] && 32'(index) < MBX_CTRCHG_COUNT_TBL_C[f]) begin
        b = '0;
        b[PW_C'(MBX_CTRCHG_FIRST_TBL_C[f] + 32'(index))] = 1'b1;
      end
    end
    return b;
  endfunction : ctr_bit_f

  logic tick_p_w;   //! a tick completes this cycle
  assign tick_p_w = tick_en_i && ms_tick_p_i && (32'(tick_div_r) + 32'd1 >= MBX_TICK_MS_C);

  logic [MBX_N_IF_C-1:0] link_has_w;   //! interfaces with a link level not yet posted
  logic [MBX_N_IF_C-1:0] amap_has_w;   //! interfaces with live map writes not yet posted
  logic [MBX_N_IF_C-1:0] avb_has_w;    //! interfaces with AVB_INFO changes not yet posted
  logic [MBX_N_IF_C-1:0] asp_has_w;    //! interfaces with AS_PATH changes not yet posted
  logic [MBX_N_IF_C-1:0] ctr_has_w;    //! interfaces with a counter change that may post in this epoch
  logic [NP_C-1:0]       ctr_due_w [MBX_N_IF_C];   //! those counter changes
  logic [MBX_N_IF_C-1:0] src_has_w;    //! interfaces for which the chosen source has something
  logic                  any_w;        //! a source has something to post
  src_t                  src_w;        //! that source
  logic [MBX_IF_W_C-1:0] src_if_w;     //! its interface, 0 for a timer and the tick
  logic [SW_C-1:0]       src_slot_w;   //! the slot, if it is a timer
  logic [PW_C-1:0]       src_bit_w;    //! the pending bit, if it is a counter change
  always_comb begin : choose
    for (int i = 0; i < int'(MBX_N_IF_C); i++) begin
      link_has_w[i] = link_up_i[i] != posted_up_r[i];
      amap_has_w[i] = amap_cnt_r[i] != 16'd0;
      avb_has_w[i]  = avb_cnt_r[i] != 16'd0;
      asp_has_w[i]  = asp_cnt_r[i] != 16'd0;
      ctr_due_w[i]  = ctr_pend_r[i] & ~ctr_seen_r[i];
      ctr_has_w[i]  = |ctr_due_w[i];
    end
    any_w     = 1'b1;
    src_w     = SRC_LINK_S;
    src_has_w = '0;
    if (|link_has_w) src_has_w = link_has_w;
    else if (|gm_pend_r) begin
      src_w     = SRC_GM_S;
      src_has_w = gm_pend_r;
    end else if (|pend_r) src_w = SRC_TIMER_S;
    else if (tick_cnt_r != 16'd0) src_w = SRC_TICK_S;
    else if (|amap_has_w) begin
      src_w     = SRC_AMAP_S;
      src_has_w = amap_has_w;
    end else if (|avb_has_w) begin
      src_w     = SRC_AVB_S;
      src_has_w = avb_has_w;
    end else if (|asp_has_w) begin
      src_w     = SRC_ASP_S;
      src_has_w = asp_has_w;
    end else if (|ctr_has_w) begin
      src_w     = SRC_CTR_S;
      src_has_w = ctr_has_w;
    end else any_w = 1'b0;
    // the loops run down, so the lowest interface, slot and bit stay
    src_if_w   = '0;
    src_slot_w = '0;
    src_bit_w  = '0;
    for (int i = int'(MBX_N_IF_C) - 1; i >= 0; i--) begin
      if (src_has_w[i]) src_if_w = MBX_IF_W_C'(i);
      for (int b = int'(NP_C) - 1; b >= 0; b--) begin
        if (ctr_due_w[i][b]) src_bit_w = PW_C'(b);
      end
    end
    for (int s = int'(NT_C) - 1; s >= 0; s--) begin
      if (pend_r[s]) src_slot_w = SW_C'(s);
    end
  end : choose

  logic [15:0] used_w;   //! words posted and not released (a bad EVT_TAIL makes it exceed the ring)
  logic        room_w;   //! the ring has room for one more record: never while EVT_TAIL is out of range
  assign used_w = head_r - evt_tail_words_i;
  assign room_w = used_w <= 16'(MBX_EVT_WORDS_C - MBX_EV_WORDS_C);

  // ---- the choice in registers, and the post one cycle after it ----
  logic                  chosen_r;     //! the last cycle chose a source, with room for its record
  src_t                  src_r;        //! that source
  logic [MBX_IF_W_C-1:0] src_if_r;     //! its interface
  logic [SW_C-1:0]       src_slot_r;   //! its slot
  logic [PW_C-1:0]       src_bit_r;    //! its pending bit
  logic [15:0]           tail_r;       //! the EVT_TAIL that the room was measured with
  logic                  gone_w;       //! a timer command or TICK_CTL.EN took back what the source had
  logic                  start_w;      //! the record is taken in this cycle and written in the next four
  assign gone_w  = (src_r == SRC_TIMER_S && !pend_r[src_slot_r]) || (src_r == SRC_TICK_S && tick_cnt_r == 16'd0);
  assign start_w = chosen_r && !gone_w && tail_r == evt_tail_words_i;

  always_ff @(posedge clk_i) begin : choice
    if (!rst_n) begin
      chosen_r   <= 1'b0;
      src_r      <= SRC_LINK_S;
      src_if_r   <= '0;
      src_slot_r <= '0;
      src_bit_r  <= '0;
      tail_r     <= '0;
    end else begin
      chosen_r   <= any_w && room_w && !busy_r && !start_w;
      src_r      <= src_w;
      src_if_r   <= src_if_w;
      src_slot_r <= src_slot_w;
      src_bit_r  <= src_bit_w;
      tail_r     <= evt_tail_words_i;
    end
  end : choice

  // ---- the record of the source that was chosen ----
  logic [31:0] w0_w;
  logic [31:0] w1_w;
  logic [31:0] w2_w;
  logic [31:0] w3_w;
  always_comb begin : record
    logic [31:0] etype;
    logic [31:0] dtype;
    logic [31:0] dindex;
    etype = (src_r == SRC_LINK_S)  ? MBX_EV_TYPE_LINK_C
          : (src_r == SRC_GM_S)    ? MBX_EV_TYPE_GM_C
          : (src_r == SRC_TIMER_S) ? MBX_EV_TYPE_TIMER_C
          : (src_r == SRC_TICK_S)  ? MBX_EV_TYPE_TICK_C
          : (src_r == SRC_AMAP_S)  ? MBX_EV_TYPE_AMAP_LIVE_WRITE_C
          : (src_r == SRC_AVB_S)   ? MBX_EV_TYPE_AVB_INFO_CHANGED_C
          : (src_r == SRC_ASP_S)   ? MBX_EV_TYPE_AS_PATH_CHANGED_C : MBX_EV_TYPE_COUNTERS_CHANGED_C;
    // from the pending bit back to its descriptor; ALL has none
    dtype  = '0;
    dindex = '0;
    for (int f = 0; f < int'(MBX_CTRCHG_N_SRC_C); f++) begin
      if (32'(src_bit_r) >= MBX_CTRCHG_FIRST_TBL_C[f]
          && 32'(src_bit_r) < MBX_CTRCHG_FIRST_TBL_C[f] + MBX_CTRCHG_COUNT_TBL_C[f]) begin
        dtype  = MBX_CTRCHG_TYPE_TBL_C[f];
        dindex = 32'(src_bit_r) - MBX_CTRCHG_FIRST_TBL_C[f];
      end
    end
    w0_w = (etype << MBX_EVREC_W0_TYPE_LSB_C) | (32'(src_if_r) << MBX_EVREC_W0_IF_LSB_C)
         | (32'(seq_r) << MBX_EVREC_W0_SEQ_LSB_C);
    unique case (src_r)
      SRC_LINK_S: begin
        // the level that was chosen, also if the link has changed back since: that change is the next record
        w1_w = 32'(!posted_up_r[src_if_r]) << MBX_EV_LINK_W1_UP_LSB_C;
        w2_w = '0;
        w3_w = now_ms_i << MBX_EV_LINK_W3_NOW_MS_LSB_C;
      end
      SRC_GM_S: begin
        w1_w = gm_id_i[64*src_if_r +: 32] << MBX_EV_GM_W1_ID_LO_LSB_C;
        w2_w = gm_id_i[64*src_if_r + 32 +: 32] << MBX_EV_GM_W2_ID_HI_LSB_C;
        w3_w = 32'(gptp_domain_i[8*src_if_r +: 8]) << MBX_EV_GM_W3_DOMAIN_LSB_C;
      end
      SRC_TIMER_S: begin
        w1_w = (32'(tag_r[src_slot_r]) << MBX_EV_TIMER_W1_TAG_LSB_C)
             | (32'(src_slot_r) << MBX_EV_TIMER_W1_SLOT_LSB_C);
        w2_w = dl_r[src_slot_r] << MBX_EV_TIMER_W2_DEADLINE_MS_LSB_C;
        w3_w = now_ms_i << MBX_EV_TIMER_W3_NOW_MS_LSB_C;
      end
      SRC_TICK_S: begin
        w1_w = 32'(tick_cnt_r) << MBX_EV_TICK_W1_COUNT_LSB_C;
        w2_w = '0;
        w3_w = now_ms_i << MBX_EV_TICK_W3_NOW_MS_LSB_C;
      end
      SRC_AMAP_S: begin
        w1_w = 32'(amap_cnt_r[src_if_r]) << MBX_EV_AMAP_LIVE_WRITE_W1_COUNT_LSB_C;
        w2_w = '0;
        w3_w = now_ms_i << MBX_EV_AMAP_LIVE_WRITE_W3_NOW_MS_LSB_C;
      end
      SRC_AVB_S: begin
        w1_w = 32'(avb_cnt_r[src_if_r]) << MBX_EV_AVB_INFO_CHANGED_W1_COUNT_LSB_C;
        w2_w = '0;
        w3_w = now_ms_i << MBX_EV_AVB_INFO_CHANGED_W3_NOW_MS_LSB_C;
      end
      SRC_ASP_S: begin
        w1_w = 32'(asp_cnt_r[src_if_r]) << MBX_EV_AS_PATH_CHANGED_W1_COUNT_LSB_C;
        w2_w = '0;
        w3_w = now_ms_i << MBX_EV_AS_PATH_CHANGED_W3_NOW_MS_LSB_C;
      end
      default: begin
        w1_w = mbx_place_f(dtype, MBX_EV_COUNTERS_CHANGED_W1_TYPE_LSB_C, MBX_EV_COUNTERS_CHANGED_W1_TYPE_WIDTH_C)
             | mbx_place_f(dindex, MBX_EV_COUNTERS_CHANGED_W1_INDEX_LSB_C, MBX_EV_COUNTERS_CHANGED_W1_INDEX_WIDTH_C);
        w2_w = mbx_place_f(32'(32'(src_bit_r) == MBX_CTRCHG_ALL_BIT_C), MBX_EV_COUNTERS_CHANGED_W2_ALL_LSB_C,
                           MBX_EV_COUNTERS_CHANGED_W2_ALL_WIDTH_C);
        w3_w = now_ms_i << MBX_EV_COUNTERS_CHANGED_W3_NOW_MS_LSB_C;
      end
    endcase
  end : record

  always_ff @(posedge clk_i) begin : timers
    if (!rst_n) begin
      armed_r <= '0;
      pend_r  <= '0;
      scan_r  <= '0;
      for (int s = 0; s < int'(NT_C); s++) begin
        tag_r[s] <= '0;
        dl_r[s]  <= '0;
      end
    end else begin
      scan_r <= (32'(scan_r) == NT_C - 1) ? '0 : scan_r + SW_C'(1);
      if (armed_r[scan_r] && due_w) begin
        armed_r[scan_r] <= 1'b0;
        pend_r[scan_r]  <= 1'b1;
      end
      if (start_w && src_r == SRC_TIMER_S) pend_r[src_slot_r] <= 1'b0;
      // last, so a command wins for the slot's next state; a record made on this edge still posts, with its old tag
      for (int s = 0; s < int'(NT_C); s++) begin
        if (cmd_slot_w[s]) begin
          armed_r[s] <= cmd_arms_w;
          pend_r[s]  <= 1'b0;
          if (cmd_arms_w) begin
            tag_r[s] <= tmr_tag_i;
            dl_r[s]  <= tmr_deadline_ms_i;
          end
        end
      end
    end
  end : timers

  // ---- counter changes, at most one record for each descriptor in an epoch ----
  // a change in the posting cycle stays pending; a post in the epoch's last cycle counts in the next epoch
  logic            ctr_roll_w;   //! the holdoff epoch ends this cycle
  logic [NP_C-1:0] ctr_pend_n_w [MBX_N_IF_C];
  logic [NP_C-1:0] ctr_seen_n_w [MBX_N_IF_C];
  assign ctr_roll_w = ms_tick_p_i && (32'(ctr_epoch_r) + 32'd1 >= MBX_CTRCHG_HOLDOFF_MS_C);
  always_comb begin : ctr_next
    for (int i = 0; i < int'(MBX_N_IF_C); i++) begin
      ctr_pend_n_w[i] = ctr_pend_r[i];
      ctr_seen_n_w[i] = ctr_roll_w ? '0 : ctr_seen_r[i];
      if (start_w && src_r == SRC_CTR_S && src_if_r == MBX_IF_W_C'(i)) begin
        ctr_pend_n_w[i][src_bit_r] = 1'b0;
        ctr_seen_n_w[i][src_bit_r] = 1'b1;
      end
      if (ctr_chg_p_i[i])
        ctr_pend_n_w[i] = ctr_pend_n_w[i] | ctr_bit_f(ctr_chg_type_i[16*i +: 16], ctr_chg_index_i[16*i +: 16]);
    end
  end : ctr_next

  always_ff @(posedge clk_i) begin : poster
    if (!rst_n) begin
      posted_up_r <= '0;
      gm_pend_r   <= '0;
      head_r      <= '0;
      seq_r       <= '0;
      k_r         <= '0;
      busy_r      <= 1'b0;
      tick_div_r  <= '0;
      tick_cnt_r  <= '0;
      ctr_epoch_r <= '0;
      for (int k = 0; k < 4; k++) rec_r[k] <= '0;
      for (int i = 0; i < int'(MBX_N_IF_C); i++) begin
        amap_cnt_r[i] <= '0;
        avb_cnt_r[i]  <= '0;
        asp_cnt_r[i]  <= '0;
        ctr_pend_r[i] <= '0;
        ctr_seen_r[i] <= '0;
      end
    end else begin
      // a pulse in the posting cycle counts toward the next record
      for (int i = 0; i < int'(MBX_N_IF_C); i++) begin
        if (start_w && src_r == SRC_AMAP_S && src_if_r == MBX_IF_W_C'(i)) amap_cnt_r[i] <= 16'(amap_wr_p_i[i]);
        else if (amap_wr_p_i[i] && amap_cnt_r[i] != 16'hFFFF) amap_cnt_r[i] <= amap_cnt_r[i] + 16'd1;
        if (start_w && src_r == SRC_AVB_S && src_if_r == MBX_IF_W_C'(i)) avb_cnt_r[i] <= 16'(avb_chg_p_i[i]);
        else if (avb_chg_p_i[i] && avb_cnt_r[i] != 16'hFFFF) avb_cnt_r[i] <= avb_cnt_r[i] + 16'd1;
        if (start_w && src_r == SRC_ASP_S && src_if_r == MBX_IF_W_C'(i)) asp_cnt_r[i] <= 16'(asp_chg_p_i[i]);
        else if (asp_chg_p_i[i] && asp_cnt_r[i] != 16'hFFFF) asp_cnt_r[i] <= asp_cnt_r[i] + 16'd1;
        ctr_pend_r[i] <= ctr_pend_n_w[i];
        ctr_seen_r[i] <= ctr_seen_n_w[i];
      end
      if (ms_tick_p_i) ctr_epoch_r <= ctr_roll_w ? '0 : ctr_epoch_r + 16'd1;
      // the tick, the same way; while it is off, nothing is kept
      if (!tick_en_i) begin
        tick_div_r <= '0;
        tick_cnt_r <= '0;
      end else begin
        if (ms_tick_p_i) tick_div_r <= tick_p_w ? 8'd0 : tick_div_r + 8'd1;
        if (start_w && src_r == SRC_TICK_S) tick_cnt_r <= 16'(tick_p_w);
        else if (tick_p_w && tick_cnt_r != 16'hFFFF) tick_cnt_r <= tick_cnt_r + 16'd1;
      end
      for (int i = 0; i < int'(MBX_N_IF_C); i++) begin
        if (gm_change_p_i[i]) gm_pend_r[i] <= 1'b1;
        else if (start_w && src_r == SRC_GM_S && src_if_r == MBX_IF_W_C'(i)) gm_pend_r[i] <= 1'b0;
      end
      if (start_w) begin
        if (src_r == SRC_LINK_S) posted_up_r[src_if_r] <= !posted_up_r[src_if_r];
        rec_r[0] <= w0_w;
        rec_r[1] <= w1_w;
        rec_r[2] <= w2_w;
        rec_r[3] <= w3_w;
        k_r      <= '0;
        busy_r   <= 1'b1;
      end else if (busy_r) begin
        k_r <= k_r + 2'd1;
        if (k_r == 2'd3) begin
          busy_r <= 1'b0;
          head_r <= head_r + 16'(MBX_EV_WORDS_C);
          seq_r  <= seq_r + 16'd1;
        end
      end
    end
  end : poster

  assign wr_en_o          = busy_r;
  assign wr_addr_o        = $clog2(MBX_EVT_WORDS_C)'((head_r + 16'(k_r)) & (16'(MBX_EVT_WORDS_C) - 16'd1));
  assign wr_data_o        = rec_r[k_r];
  assign evt_head_words_o = head_r;

endmodule : KL_mbx_evt

`default_nettype wire
