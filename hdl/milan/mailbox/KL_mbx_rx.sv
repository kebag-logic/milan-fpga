/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
/*
 * KL_mbx_rx: the receive side of the packet mailbox. It takes a frame byte by byte, finds its channel, and writes it
 * into that channel's receive ring.
 *
 * The page hdl/milan/mailbox/doc/KL_mbx_rx.md shows a frame's way through the module. The rules are in
 * docs/design/MAILBOX_SPLIT.md, "The ingress filter" and "The held frame"; the numbers are in sw/mailbox/mailbox.yaml.
 *
 * The words that the code uses:
 *   tuple      destination, EtherType, subtype and message type. It picks the channel.
 *   term       a test of one field of the frame, such as "is this my entity_id". One of the channel's terms must pass.
 *   verdict    what happens to the frame, taken after its last byte.
 *   head       the ring's first word that is not committed. The core reads up to it.
 *   held       a stored frame behind the head that waits for the channel's next token (#917). One for each channel.
 *   owed       an entry of the bound-talker table that the copier has yet to copy. It matches no frame until then.
 *
 * Two rules protect the ring:
 *   - The words of a frame are written before its verdict, but only into space that the core has released. So a frame
 *     that is dropped later has overwritten nothing that the core still needs.
 *   - The core is shown a new head only when the whole record, the header included, is in the ring.
 *
 * "(#870)" marks a register that is there for timing only.
 */

`default_nettype none

module KL_mbx_rx
  import KL_mbx_pkg::*;
(
  input  wire                               clk_i,            //! the mailbox clock
  input  wire                               rst_n,            //! synchronous active-low reset
  input  wire                               ms_tick_p_i,      //! one-cycle pulse per elapsed millisecond (token refill)
  input  wire  [31:0]                       now_ms_i,         //! NOW_MS, stamped into ARRIVAL_MS

  input  wire  [63:0]                       own_eid_i,        //! OWN_EID, the eq_own operand
  input  wire  [MBX_N_IF_C*48-1:0]          own_mac_i,        //! OWN_MAC per interface, an `own` tuple's destination
  input  wire                               bnd_req_i,        //! the host addresses a bound-talker register this cycle
  input  wire                               bnd_we_i,         //! and writes it, all four strobes
  input  wire  [MBX_IF_W_C-1:0]             bnd_if_i,         //! the register's interface
  input  wire  [4:0]                        bnd_entry_i,      //! its entry (bound_talkers is at most 32)
  input  wire  [1:0]                        bnd_reg_i,        //! 0 BOUND_EID_LO, 1 BOUND_EID_HI, 2 BOUND_EN
  input  wire  [31:0]                       bnd_wdata_i,      //! the write data
  output logic [31:0]                       bnd_eid_o,        //! the BOUND_EID word read last cycle, as stored
  output logic                              bnd_eid_vld_o,    //! that word was written since the reset (else it reads 0)
  output logic                              bnd_en_o,         //! the BOUND_EN of the entry read last cycle
  input  wire  [MBX_N_CH_C-1:0]             open_i,           //! FILTER_EN.OPEN, bit c opens channel c
  input  wire  [47:0]                       maap_base_i,      //! MAAP_BASE, first address of this entity's range
  input  wire  [15:0]                       maap_count_i,     //! MAAP_COUNT, addresses in the range (0 = none)

  input  wire                               rx_valid_i,       //! a frame byte is offered
  output logic                              rx_ready_o,       //! the byte is taken this cycle
  input  wire  [7:0]                        rx_data_i,        //! the byte, wire order
  input  wire                               rx_last_i,        //! the byte is the frame's last (FCS already stripped)
  input  wire  [MBX_IF_W_C-1:0]             rx_if_i,          //! interface the frame arrived on, held for the frame

  output logic                              wr_en_o,          //! write one receive ring word, registered
  output logic [MBX_CH_W_C-1:0]             wr_ch_o,          //! the ring's channel, registered
  output logic [MBX_RING_AW_C-1:0]          wr_addr_o,        //! word index inside that ring, registered
  output logic [31:0]                       wr_data_o,        //! the word, registered

  input  wire  [MBX_N_CH_C*16-1:0]          rx_tail_words_i,  //! RX_TAIL per channel, words consumed by the core
  output logic [MBX_N_CH_C*16-1:0]          rx_head_words_o,  //! RX_HEAD per channel, words committed and in the ring
  output logic [MBX_N_CH_C*16-1:0]          rx_drop_cnt_o,    //! RX_DROP per channel, saturating
  output logic [MBX_N_CH_C*16-1:0]          rate_drop_cnt_o,  //! RATE_DROP per channel, saturating
  output logic [MBX_N_CH_C*16-1:0]          rx_pass_cnt_o,    //! RX_PASS per channel, modulo 2^16
  output logic [15:0]                       mismatch_cnt_o,   //! FILTER_MISMATCH, saturating
  output logic                              err_p_o           //! one-cycle pulse: a drop or a mismatch, also when its counter is full
);

  localparam int unsigned TERMS_C         = MBX_N_CH_C * MBX_MAX_TERMS_C;  //! accept terms, flattened
  localparam int unsigned TUPLES_C        = MBX_N_CH_C * MBX_MAX_TUPLES_C;  //! match tuples, flattened
  localparam int unsigned QUEUE_DEPTH_C   = 4;                             //! word queue depth
  localparam int unsigned TERM_IDX_W_C    = $clog2(TERMS_C);               //! term index width
  localparam int unsigned BOUND_PER_IF_C  = MBX_N_BOUND_C;                 //! bound-talker entries per interface
  localparam int unsigned BOUND_ENTRIES_C = MBX_N_IF_C * BOUND_PER_IF_C;   //! bound-talker entries, every interface
  localparam int unsigned ENTRY_IDX_W_C   = (BOUND_ENTRIES_C > 1) ? $clog2(BOUND_ENTRIES_C) : 1;  //! entry index width
  localparam int unsigned EID_WORDS_C     = 2 * BOUND_ENTRIES_C;           //! read-back memory depth: 2 words per entry
  localparam int unsigned EID_ADDR_W_C    = $clog2(EID_WORDS_C);           //! read-back memory address width

  //! The first byte of the field that the eq_bound terms read. They all read the same one, so one compare is enough.
  function automatic int unsigned bound_offset_f();
    int unsigned off;
    off = 0;
    for (int j = int'(TERMS_C) - 1; j >= 0; j--) begin
      if (MBX_TERM_TEST_TBL_C[j] == MBX_TEST_EQ_BOUND_C) off = MBX_TERM_OFFSET_TBL_C[j];
    end
    return off;
  endfunction : bound_offset_f

  function automatic bit bound_offsets_agree_f();
    bit agree;
    agree = 1'b1;
    for (int j = 0; j < int'(TERMS_C); j++) begin
      if (MBX_TERM_TEST_TBL_C[j] == MBX_TEST_EQ_BOUND_C && MBX_TERM_OFFSET_TBL_C[j] != bound_offset_f())
        agree = 1'b0;
    end
    return agree;
  endfunction : bound_offsets_agree_f

  localparam int unsigned BOUND_OFFSET_C = bound_offset_f();  //! the eq_bound field's first byte

  // One compare serves one field, and bnd_entry_i has five bits.
  if (!bound_offsets_agree_f() || BOUND_PER_IF_C > 32) begin : g_bad_bound
    $error("KL_mbx_rx: the eq_bound terms read different fields, or %0d bound-talker entries exceed 32",
           BOUND_PER_IF_C);
  end : g_bad_bound

  typedef enum logic [2:0] {RECV_S, FIN_S, VRD_S, HDR0_S, HDR1_S} state_t;

  state_t                  st_r;
  logic [10:0]             frame_bytes_r;        //! bytes of the frame taken so far; stays at 2047
  logic [31:0]             word_part_r;          //! the bytes of the word that is not complete yet
  logic [1:0]              byte_lane_r;          //! the place of the next byte in it
  logic [8:0]              word_count_r;         //! words of the frame complete so far
  logic [47:0]             dst_mac_r;            //! destination MAC
  logic [7:0]              ethertype_hi_r;       //! EtherType high byte
  logic [7:0]              ethertype_lo_r;       //! EtherType low byte
  logic [7:0]              subtype_r;            //! AVTP subtype, wire byte 14
  logic                    channel_decided_r;    //! the channel is known, or that there is none
  logic                    to_open_channel_r;    //! a tuple matched, and its channel is open
  logic                    unmatched_control_r;  //! no tuple matched, but one has this EtherType
  logic [15:0]             mismatch_r;           //! FILTER_MISMATCH
  logic [MBX_CH_W_C-1:0]   channel_r;            //! the channel of the tuple that matched
  logic [3:0]              msg_type_r;           //! message_type, the low nibble of wire byte 15
  logic [MBX_IF_W_C-1:0]   frame_if_r;           //! interface of the frame
  logic [31:0]             arrival_ms_r;         //! NOW_MS at the last byte
  logic                    overflow_r;           //! a word did not fit the free ring space
  logic                    oversize_r;           //! a word lay past max_frame_bytes
  logic [TERMS_C-1:0]      own_so_far_r;         //! the bytes of the term's field so far equal OWN_EID
  logic [TERMS_C-1:0]      zero_so_far_r;        //! the bytes of the term's field so far are 0
  logic [63:0]             field_r [TERMS_C];    //! the term's field, first byte on top

  // The queue holds the frame's words until the channel is known. Four words are bytes 0 to 15, and byte 15 decides.
  logic [31:0]             q_data_r     [QUEUE_DEPTH_C];
  logic [8:0]              q_word_idx_r [QUEUE_DEPTH_C];
  logic [1:0]              q_rd_r;
  logic [1:0]              q_wr_r;
  logic [2:0]              q_cnt_r;

  logic [15:0]             head_r            [MBX_N_CH_C];  //! words committed: the head the core is given
  logic [15:0]             write_head_r      [MBX_N_CH_C];  //! head_r, plus the held record's words while one is held
  logic                    held_r            [MBX_N_CH_C];  //! a record waits past head_r for the next refill
  logic [15:0]             head_published_r  [MBX_N_CH_C];  //! head_r a cycle later: the head the core sees
  logic [15:0]             rx_drop_r         [MBX_N_CH_C];
  logic [15:0]             rate_drop_r       [MBX_N_CH_C];
  logic [15:0]             pass_r            [MBX_N_CH_C];
  logic [7:0]              tokens_r          [MBX_N_CH_C];
  logic [15:0]             since_refill_ms_r [MBX_N_CH_C];  //! milliseconds since the channel's last refill

  logic byte_taken_w;
  assign rx_ready_o   = (st_r == RECV_S) && (q_cnt_r < 3'(QUEUE_DEPTH_C));
  assign byte_taken_w = rx_valid_i && rx_ready_o;

  // ---- the own MAC of the interface that the frame came from; an index without an interface has none ----
  logic [47:0] own_mac_w;
  logic        frame_if_in_range_w;  //! frame_if_r is the index of an interface
  always_comb begin : own_mac
    own_mac_w           = '0;
    frame_if_in_range_w = 1'b0;
    for (int i = 0; i < int'(MBX_N_IF_C); i++) begin
      if (int'(frame_if_r) == i) begin
        own_mac_w           = own_mac_i[48*i +: 48];
        frame_if_in_range_w = 1'b1;
      end
    end
  end : own_mac

  // ---- the bound-talker tables: entry e of interface i is number i * BOUND_PER_IF_C + e ----
  // The host writes an identity as two words. The compare needs it as bytes, so the copier copies it.
  logic [BOUND_ENTRIES_C-1:0] bound_en_r;        //! BOUND_EN
  logic [BOUND_ENTRIES_C-1:0] eid_lo_written_r;  //! BOUND_EID_LO written since the reset (else it reads 0)
  logic [BOUND_ENTRIES_C-1:0] eid_hi_written_r;  //! BOUND_EID_HI written since the reset (else it reads 0)
  logic [BOUND_ENTRIES_C-1:0] copy_owed_r;       //! enabled, or changed while so, and no copy begun since has ended
  logic                       copy_busy_r;       //! the copier is copying entry copy_entry_r
  logic [ENTRY_IDX_W_C-1:0]   copy_entry_r;      //! the entry the copier copies, or looks at for an owed copy
  logic [2:0]                 copy_byte_r;       //! the copier's next step
  logic [BOUND_PER_IF_C-1:0]  entry_match_r;     //! the interface's entry e: live since identity byte 0, equal so far

  // what the host addresses
  logic [ENTRY_IDX_W_C-1:0] host_entry_w;          //! its entry
  logic                     host_reg_is_eid_hi_w;  //! it is BOUND_EID_HI
  logic                     host_reg_is_eid_w;     //! it is a BOUND_EID word
  logic                     host_owes_copy_w;      //! this write owes a copy: BOUND_EN set, or a word while enabled
  assign host_entry_w         = ENTRY_IDX_W_C'(int'(bnd_if_i) * int'(BOUND_PER_IF_C) + int'(bnd_entry_i));
  assign host_reg_is_eid_hi_w = (bnd_reg_i == 2'd1);
  assign host_reg_is_eid_w    = (bnd_reg_i != 2'd2);
  assign host_owes_copy_w     = bnd_we_i
                                && (host_reg_is_eid_w ? bound_en_r[host_entry_w] : bnd_wdata_i[MBX_BOUND_EN_EN_LSB_C]);

  logic       identity_taken_w;  //! identity byte identity_idx_w of the frame is taken this cycle
  logic [2:0] identity_idx_w;    //! the identity byte frame_bytes_r is, when it is one
  logic       copy_step_w;       //! the copier takes one step this cycle
  assign identity_idx_w   = 3'(frame_bytes_r - 11'(BOUND_OFFSET_C));
  assign identity_taken_w = byte_taken_w && (32'(frame_bytes_r) - BOUND_OFFSET_C < 32'd8);

  // A read gives KL_mbx the word one cycle after the request (#870). The host has it with the ACK, one cycle later.
  logic                     host_read_r;         //! the host read a table register last cycle: the memory's port is its
  logic [ENTRY_IDX_W_C-1:0] host_read_entry_r;   //! that register's entry
  logic                     host_read_was_hi_r;  //! it is BOUND_EID_HI
  always_ff @(posedge clk_i) begin : host_read
    if (!rst_n) begin
      host_read_r        <= 1'b0;
      host_read_entry_r  <= '0;
      host_read_was_hi_r <= 1'b0;
    end else begin
      host_read_r <= bnd_req_i && !bnd_we_i;
      if (bnd_req_i && !bnd_we_i) begin
        host_read_entry_r  <= host_entry_w;
        host_read_was_hi_r <= host_reg_is_eid_hi_w;
      end
    end
  end : host_read
  // the memory has one read port, and the host goes first
  assign copy_step_w = copy_busy_r && !bnd_req_i && !host_read_r;

  // The memory of the identities, as the host wrote them: word 2k is entry k's BOUND_EID_LO, 2k + 1 its BOUND_EID_HI.
  // It is distributed RAM and keeps its contents through a reset, so a flag for each word says if it was written since.
  logic [31:0]              eid_mem_r [EID_WORDS_C];
  logic [EID_ADDR_W_C-1:0]  eid_write_addr_w;  //! the host's word written this cycle
  logic [EID_ADDR_W_C-1:0]  eid_read_addr_w;   //! the word read, for the host (asked last cycle) or for the copier
  logic [31:0]              eid_word_w;
  logic                     eid_word_written_w;  //! the word read was written since the reset
  assign eid_write_addr_w = EID_ADDR_W_C'(2 * int'(host_entry_w) + int'(host_reg_is_eid_hi_w));
  assign eid_read_addr_w  = host_read_r ? EID_ADDR_W_C'(2 * int'(host_read_entry_r) + int'(host_read_was_hi_r))
                                        : EID_ADDR_W_C'(2 * int'(copy_entry_r) + int'(copy_byte_r[2]));
  always_ff @(posedge clk_i) begin : rb_write
    if (bnd_we_i && host_reg_is_eid_w) eid_mem_r[eid_write_addr_w] <= bnd_wdata_i;
  end : rb_write
  assign eid_word_w = eid_mem_r[eid_read_addr_w];
  always_comb begin : rb_valid
    eid_word_written_w = 1'b0;
    for (int k = 0; k < int'(BOUND_ENTRIES_C); k++) begin
      if (eid_read_addr_w == EID_ADDR_W_C'(2 * k)) eid_word_written_w = eid_lo_written_r[k];
      if (eid_read_addr_w == EID_ADDR_W_C'(2 * k + 1)) eid_word_written_w = eid_hi_written_r[k];
    end
  end : rb_valid

  assign bnd_eid_o     = eid_word_w;
  assign bnd_eid_vld_o = eid_word_written_w;
  assign bnd_en_o      = bound_en_r[host_read_entry_r];

  // Each entry has its identity again in a shift register, byte b of the wire at place b. The copier starts with the
  // last byte, the lowest of BOUND_EID_LO. A word that was not written since the reset is copied as 0.
  logic [7:0]                 copy_data_w;   //! the byte the copier shifts in
  logic [BOUND_ENTRIES_C-1:0] copy_shift_w;  //! the copier shifts entry k
  logic [7:0]                 entry_byte_w [BOUND_ENTRIES_C];
  always_comb begin : copy_byte
    copy_data_w = eid_word_written_w ? eid_word_w[8 * int'(copy_byte_r[1:0]) +: 8] : 8'd0;
    for (int k = 0; k < int'(BOUND_ENTRIES_C); k++) begin
      copy_shift_w[k] = copy_step_w && int'(copy_entry_r) == k;
    end
  end : copy_byte
  for (genvar k = 0; k < int'(BOUND_ENTRIES_C); k++) begin : g_cmp
    logic [7:0] identity_bytes_r [8];
    always_ff @(posedge clk_i) begin : shift
      if (copy_shift_w[k]) begin
        identity_bytes_r[0] <= copy_data_w;
        for (int b = 1; b < 8; b++) identity_bytes_r[b] <= identity_bytes_r[b - 1];
      end
    end : shift
    assign entry_byte_w[k] = identity_bytes_r[identity_idx_w];
  end : g_cmp

  // ---- the compare: one byte of the frame with that byte of each entry of its interface ----
  logic                      frame_has_table_w;   //! the frame's interface index has a table
  logic [MBX_IF_W_C-1:0]     table_if_w;          //! that table's interface, 0 when none
  logic [BOUND_PER_IF_C-1:0] entry_live_w;        //! entry e of that interface is enabled and copied
  logic [BOUND_PER_IF_C-1:0] entry_byte_equal_w;  //! entry e's identity byte identity_idx_w equals the byte taken
  assign {frame_has_table_w, table_if_w} = (int'(frame_if_r) < int'(MBX_N_IF_C)) ? {1'b1, frame_if_r} : '0;
  always_comb begin : bound_table
    for (int e = 0; e < int'(BOUND_PER_IF_C); e++) begin
      entry_live_w[e]       = frame_has_table_w && bound_en_r[int'(table_if_w) * int'(BOUND_PER_IF_C) + e]
                              && !copy_owed_r[int'(table_if_w) * int'(BOUND_PER_IF_C) + e];
      entry_byte_equal_w[e] = rx_data_i == entry_byte_w[int'(table_if_w) * int'(BOUND_PER_IF_C) + e];
    end
  end : bound_table

  logic bound_hit_w;  //! a live entry equals the whole field
  assign bound_hit_w = |(entry_match_r & entry_live_w);

  always_ff @(posedge clk_i) begin : bound_state
    if (!rst_n) begin
      bound_en_r       <= '0;
      eid_lo_written_r <= '0;
      eid_hi_written_r <= '0;
      copy_owed_r      <= '0;
      copy_busy_r      <= 1'b0;
      copy_entry_r     <= '0;
      copy_byte_r      <= '0;
      entry_match_r    <= '0;
    end else begin
      // the copier: it looks at one entry a cycle and copies an owed one in eight steps
      if (!copy_busy_r) begin
        if (copy_owed_r[copy_entry_r]) copy_busy_r <= 1'b1;
        else copy_entry_r <= (32'(copy_entry_r) == BOUND_ENTRIES_C - 1) ? '0 : copy_entry_r + ENTRY_IDX_W_C'(1);
      end else if (copy_step_w) begin
        copy_byte_r <= copy_byte_r + 3'd1;
        if (copy_byte_r == 3'd7) begin
          copy_busy_r               <= 1'b0;
          copy_owed_r[copy_entry_r] <= 1'b0;
        end
      end
      if (bnd_we_i) begin
        unique case (bnd_reg_i)
          2'd2:    bound_en_r[host_entry_w] <= bnd_wdata_i[MBX_BOUND_EN_EN_LSB_C];
          2'd1:    eid_hi_written_r[host_entry_w] <= 1'b1;
          default: eid_lo_written_r[host_entry_w] <= 1'b1;
        endcase
      end
      if (host_owes_copy_w) begin
        copy_owed_r[host_entry_w] <= 1'b1;
        // the entry changed under the copy: start again
        if (copy_busy_r && host_entry_w == copy_entry_r) copy_byte_r <= '0;
      end
      // From the first identity byte to the verdict, an entry that is not live in one cycle loses the frame. So a frame
      // never matches an identity that was written meanwhile.
      for (int e = 0; e < int'(BOUND_PER_IF_C); e++) begin
        if (identity_taken_w) entry_match_r[e] <= entry_live_w[e] && entry_byte_equal_w[e]
                                                   && (frame_bytes_r == 11'(BOUND_OFFSET_C) || entry_match_r[e]);
        else entry_match_r[e] <= entry_match_r[e] && entry_live_w[e];
      end
    end
  end : bound_state

  // ---- the channel: decided at byte 15, or at byte 14 if the frame ends there (message type 0 then) ----
  logic                  at_deciding_byte_w;   //! the byte offered now decides the channel, when taken
  logic                  tuple_hit_w;          //! a tuple matches
  logic [MBX_CH_W_C-1:0] tuple_channel_w;      //! its channel
  logic                  control_ethertype_w;  //! the EtherType is one some tuple names
  assign at_deciding_byte_w = (frame_bytes_r == 11'(MBX_MSG_TYPE_BYTE_C))
                              || (rx_last_i && frame_bytes_r == 11'(MBX_SUBTYPE_BYTE_C));
  always_comb begin : classify
    logic [15:0] ethertype;
    logic [7:0]  subtype;
    logic [3:0]  msg;
    ethertype           = {ethertype_hi_r, ethertype_lo_r};
    subtype             = (frame_bytes_r == 11'(MBX_SUBTYPE_BYTE_C)) ? rx_data_i : subtype_r;
    msg                 = (frame_bytes_r == 11'(MBX_MSG_TYPE_BYTE_C)) ? rx_data_i[3:0] : 4'd0;
    tuple_hit_w         = 1'b0;
    tuple_channel_w     = '0;
    control_ethertype_w = 1'b0;
    for (int j = 0; j < int'(TUPLES_C); j++) begin
      logic dst_ok;
      dst_ok = (MBX_TUPLE_DST_TBL_C[j] == MBX_DST_MAC_C
                && dst_mac_r == {16'(MBX_TUPLE_DST_HI_TBL_C[j]), MBX_TUPLE_DST_LO_TBL_C[j]})
               || (MBX_TUPLE_DST_TBL_C[j] == MBX_DST_OWN_C && frame_if_in_range_w && dst_mac_r == own_mac_w);
      if (MBX_TUPLE_DST_TBL_C[j] != MBX_DST_NONE_C && ethertype == 16'(MBX_TUPLE_ETHERTYPE_TBL_C[j]))
        control_ethertype_w = 1'b1;
      if (!tuple_hit_w && dst_ok && ethertype == 16'(MBX_TUPLE_ETHERTYPE_TBL_C[j])
          && (MBX_TUPLE_HAS_SUBTYPE_TBL_C[j] == 0 || subtype == 8'(MBX_TUPLE_SUBTYPE_TBL_C[j]))
          && MBX_TUPLE_MSG_MASK_TBL_C[j][{1'b0, msg}]) begin
        tuple_hit_w     = 1'b1;
        tuple_channel_w = MBX_CH_W_C'(j / int'(MBX_MAX_TUPLES_C));
      end
    end
  end : classify

  // ---- the room in the channel's ring, one cycle ahead (#1424) ----
  // It counts from the write head, so a held record is never overwritten. A tail past the head is an error of the core
  // and leaves no room. The write head moves only between two frames, so the register always has it. A tail that the
  // core writes counts one cycle later.
  logic [15:0] ring_words_w;
  logic [15:0] tail_w;
  logic [15:0] unread_words_w;   //! words committed and not yet read
  logic [15:0] frame_room_r;     //! free words behind the two of the header. More than the ring has: none
  logic        tail_in_range_r;  //! the tail is not past the head
  logic        room_known_r;     //! both are those of the frame's channel
  logic [9:0]  max_words_w;
  assign ring_words_w   = 16'(MBX_CH_RX_WORDS_TBL_C[channel_r]);
  assign tail_w         = rx_tail_words_i[16*channel_r +: 16];
  assign unread_words_w = head_r[channel_r] - tail_w;
  assign max_words_w    = 10'((MBX_CH_MAX_FRAME_BYTES_TBL_C[channel_r] + 3) / 4);
  always_ff @(posedge clk_i) begin : room
    frame_room_r    <= (ring_words_w - 16'd2) + tail_w - write_head_r[channel_r];
    tail_in_range_r <= unread_words_w <= ring_words_w;
    room_known_r    <= rst_n && channel_decided_r;
  end : room

  // ---- the range tests, one cycle ahead (#1316) ----
  // The arithmetic takes only the term's own field, so it need not wait for the channel. The field is complete one cycle
  // after the last byte, and the verdict comes a cycle later at the earliest: that byte's word must leave the queue first.
  logic [TERMS_C-1:0] overlap_r;  //! the term's field, an address and a count, overlaps MAAP_BASE and MAAP_COUNT
  always_ff @(posedge clk_i) begin : range_tests
    for (int j = 0; j < int'(TERMS_C); j++) begin
      logic [48:0] own_end;
      logic [48:0] req_end;
      own_end = {1'b0, maap_base_i} + 49'(maap_count_i) - 49'd1;
      req_end = {1'b0, field_r[j][63:16]} + 49'(field_r[j][15:0]) - 49'd1;
      overlap_r[j] <= rst_n && (MBX_TERM_TEST_TBL_C[j] == MBX_TEST_RANGE_OVERLAP_C)
                      && (field_r[j][15:0] != 16'd0) && (maap_count_i != 16'd0)
                      && ({1'b0, field_r[j][63:16]} <= own_end) && ({1'b0, maap_base_i} <= req_end);
    end
  end : range_tests

  // ---- the terms: does one of the channel's tests pass? ----
  logic rule_pass_w;
  always_comb begin : verdict
    rule_pass_w = 1'b0;
    for (int t = 0; t < int'(MBX_MAX_TERMS_C); t++) begin
      logic [TERM_IDX_W_C-1:0] j;
      logic        field_ok;
      j        = TERM_IDX_W_C'(int'(channel_r) * int'(MBX_MAX_TERMS_C) + t);
      field_ok = 32'(frame_bytes_r) >= MBX_TERM_OFFSET_TBL_C[j] + MBX_TERM_FIELD_BYTES_C;
      if (MBX_TERM_MASK_TBL_C[j][{1'b0, msg_type_r}]) begin
        unique case (MBX_TERM_TEST_TBL_C[j])
          MBX_TEST_ANY_C:           rule_pass_w = 1'b1;
          MBX_TEST_EQ_OWN_C:        if (field_ok && own_so_far_r[j]) rule_pass_w = 1'b1;
          MBX_TEST_EQ_ZERO_C:       if (field_ok && zero_so_far_r[j]) rule_pass_w = 1'b1;
          MBX_TEST_RANGE_OVERLAP_C: if (field_ok && overlap_r[j]) rule_pass_w = 1'b1;
          MBX_TEST_EQ_BOUND_C:      if (field_ok && bound_hit_w) rule_pass_w = 1'b1;
          default: ;
        endcase
      end
    end
  end : verdict

  // ---- from the queue to the ring, one word a cycle, once the channel's room is known ----
  logic        drain_w;
  logic        drain_fits_w;
  logic [15:0] drain_slot_w;
  assign drain_w      = room_known_r && (q_cnt_r != 3'd0) && (st_r == RECV_S || st_r == FIN_S);
  assign drain_fits_w = tail_in_range_r && (frame_room_r <= ring_words_w - 16'd2)
                        && (16'(q_word_idx_r[q_rd_r]) < frame_room_r)
                        && (10'(q_word_idx_r[q_rd_r]) < max_words_w);
  assign drain_slot_w = write_head_r[channel_r] + 16'd2 + 16'(q_word_idx_r[q_rd_r]);

  // ---- the ring's write port, registered (#870) ----
  // Only the enable depends on drain_fits_w. The address and the word change also when nothing is written: that keeps
  // the long path away from their registers.
  logic                     ring_we_w;    //! a ring word is written next cycle
  logic [MBX_RING_AW_C-1:0] ring_addr_w;  //! its index inside the ring
  logic [31:0]              ring_data_w;  //! the word
  always_comb begin : ring_write
    ring_we_w = (drain_w && to_open_channel_r && !overflow_r && !oversize_r && drain_fits_w)
                || st_r == HDR0_S || st_r == HDR1_S;
    unique case (st_r)
      HDR0_S: begin
        ring_addr_w = MBX_RING_AW_C'(write_head_r[channel_r] & (ring_words_w - 16'd1));
        ring_data_w = (32'(frame_bytes_r) << MBX_RXREC_W0_LEN_LSB_C)
                      | (32'(frame_if_r) << MBX_RXREC_W0_IF_LSB_C)
                      | (32'(MBX_RX_KIND_C) << MBX_RXREC_W0_KIND_LSB_C);
      end
      HDR1_S: begin
        ring_addr_w = MBX_RING_AW_C'((write_head_r[channel_r] + 16'd1) & (ring_words_w - 16'd1));
        ring_data_w = arrival_ms_r << MBX_RXREC_W1_ARRIVAL_MS_LSB_C;
      end
      default: begin
        ring_addr_w = MBX_RING_AW_C'(drain_slot_w & (ring_words_w - 16'd1));
        ring_data_w = q_data_r[q_rd_r];
      end
    endcase
  end : ring_write
  always_ff @(posedge clk_i) begin : ring_write_reg
    if (!rst_n) begin
      wr_en_o   <= 1'b0;
      wr_ch_o   <= '0;
      wr_addr_o <= '0;
      wr_data_o <= '0;
    end else begin
      wr_en_o   <= ring_we_w;
      wr_ch_o   <= channel_r;
      wr_addr_o <= ring_addr_w;
      wr_data_o <= ring_data_w;
    end
  end : ring_write_reg

  // ---- the verdict: taken when the queue is empty, and acting one cycle later (#870) ----
  // A frame without a token is stored too, if its channel holds no other (#917). HDR1 commits it if its
  // channel has a token by then, and holds it otherwise. The next refill commits the held one, before any later frame.
  logic take_verdict_w;         //! the verdict is taken this cycle
  logic does_not_fit_w;         //! the frame is too long, or there was no space for it
  logic verdict_acts_w;         //! the verdict taken last cycle acts this cycle (VRD_S)
  logic verdict_drop_r;         //! the verdict: RX_DROP
  logic verdict_rate_drop_r;    //! the verdict: RATE_DROP
  logic verdict_store_r;        //! the verdict: stored, header writes follow
  logic verdict_mismatch_r;     //! the verdict: FILTER_MISMATCH
  logic store_w;                //! the frame is stored: header writes follow
  logic token_now_w;            //! the frame's channel has a token, or gets one this cycle
  logic commit_w;               //! the frame's record is complete and goes to the core
  logic hold_w;                 //! the frame's record is complete and waits for a token
  logic count_rx_drop_w;        //! the frame counts in RX_DROP, which stops at FFFF
  logic count_rate_drop_w;      //! the frame counts in RATE_DROP, which stops at FFFF
  logic count_mismatch_w;       //! the frame counts in FILTER_MISMATCH, which stops at FFFF
  logic refill_w [MBX_N_CH_C];  //! this tick ends channel c's refill period
  assign take_verdict_w = (st_r == FIN_S) && (q_cnt_r == 3'd0) && channel_decided_r;
  assign does_not_fit_w = overflow_r || oversize_r || (32'(frame_bytes_r) > MBX_CH_MAX_FRAME_BYTES_TBL_C[channel_r]);
  always_ff @(posedge clk_i) begin : verdict_reg
    if (!rst_n) begin
      verdict_drop_r      <= 1'b0;
      verdict_rate_drop_r <= 1'b0;
      verdict_store_r     <= 1'b0;
      verdict_mismatch_r  <= 1'b0;
    end else if (take_verdict_w) begin
      verdict_drop_r      <= to_open_channel_r && rule_pass_w && does_not_fit_w;
      verdict_rate_drop_r <= to_open_channel_r && rule_pass_w && !does_not_fit_w
                             && (tokens_r[channel_r] == 8'd0) && held_r[channel_r];
      verdict_store_r     <= to_open_channel_r && rule_pass_w && !does_not_fit_w
                             && ((tokens_r[channel_r] != 8'd0) || !held_r[channel_r]);
      verdict_mismatch_r  <= unmatched_control_r;
    end
  end : verdict_reg
  assign verdict_acts_w    = (st_r == VRD_S);
  assign count_rx_drop_w   = verdict_acts_w && verdict_drop_r;
  assign count_rate_drop_w = verdict_acts_w && verdict_rate_drop_r;
  assign store_w           = verdict_acts_w && verdict_store_r;
  assign count_mismatch_w  = verdict_acts_w && verdict_mismatch_r;
  assign token_now_w       = (tokens_r[channel_r] != 8'd0) || refill_w[channel_r];
  assign commit_w          = (st_r == HDR1_S) && token_now_w;
  assign hold_w            = (st_r == HDR1_S) && !token_now_w;
  assign err_p_o           = count_rx_drop_w || count_rate_drop_w || count_mismatch_w;

  // ---- the frame ----
  logic [31:0] word_w;
  assign word_w = word_part_r | (32'(rx_data_i) << (5'd8 * 5'(byte_lane_r)));

  always_ff @(posedge clk_i) begin : frame_fsm
    if (!rst_n) begin
      st_r                <= RECV_S;
      frame_bytes_r       <= '0;
      word_part_r         <= '0;
      byte_lane_r         <= '0;
      word_count_r        <= '0;
      dst_mac_r           <= '0;
      ethertype_hi_r      <= '0;
      ethertype_lo_r      <= '0;
      subtype_r           <= '0;
      channel_decided_r   <= 1'b0;
      to_open_channel_r   <= 1'b0;
      unmatched_control_r <= 1'b0;
      channel_r           <= '0;
      msg_type_r          <= '0;
      frame_if_r          <= '0;
      arrival_ms_r        <= '0;
      overflow_r          <= 1'b0;
      oversize_r          <= 1'b0;
      own_so_far_r        <= '1;
      zero_so_far_r       <= '1;
      q_rd_r              <= '0;
      q_wr_r              <= '0;
      q_cnt_r             <= '0;
      for (int j = 0; j < int'(TERMS_C); j++) field_r[j] <= '0;
      for (int k = 0; k < int'(QUEUE_DEPTH_C); k++) begin
        q_data_r[k]     <= '0;
        q_word_idx_r[k] <= '0;
      end
    end else begin
      if (drain_w) begin
        q_rd_r <= q_rd_r + 2'd1;
        if (to_open_channel_r && !drain_fits_w) begin
          if (10'(q_word_idx_r[q_rd_r]) >= max_words_w) oversize_r <= 1'b1;
          else overflow_r <= 1'b1;
        end
      end
      if (byte_taken_w) begin
        if (frame_bytes_r == 11'd0) frame_if_r <= rx_if_i;
        if (frame_bytes_r != 11'h7FF) frame_bytes_r <= frame_bytes_r + 11'd1;
        // before MBX_DST_BYTE_C the difference wraps, so it is not below 6
        if (32'(frame_bytes_r) - MBX_DST_BYTE_C < 32'd6)    dst_mac_r <= {dst_mac_r[39:0], rx_data_i};
        if (frame_bytes_r == 11'(MBX_ETHERTYPE_BYTE_C))     ethertype_hi_r <= rx_data_i;
        if (frame_bytes_r == 11'(MBX_ETHERTYPE_BYTE_C + 1)) ethertype_lo_r <= rx_data_i;
        if (frame_bytes_r == 11'(MBX_SUBTYPE_BYTE_C))       subtype_r <= rx_data_i;
        if (frame_bytes_r == 11'(MBX_MSG_TYPE_BYTE_C))      msg_type_r <= rx_data_i[3:0];
        if (at_deciding_byte_w) begin
          channel_decided_r   <= 1'b1;
          to_open_channel_r   <= tuple_hit_w && open_i[tuple_channel_w];
          channel_r           <= tuple_channel_w;
          unmatched_control_r <= control_ethertype_w && !tuple_hit_w;
        end
        for (int j = 0; j < int'(TERMS_C); j++) begin
          if (32'(frame_bytes_r) >= MBX_TERM_OFFSET_TBL_C[j]
              && 32'(frame_bytes_r) < MBX_TERM_OFFSET_TBL_C[j] + MBX_TERM_FIELD_BYTES_C) begin
            if (rx_data_i != own_eid_i[8 * (7 - (32'(frame_bytes_r) - MBX_TERM_OFFSET_TBL_C[j])) +: 8])
              own_so_far_r[j] <= 1'b0;
            if (rx_data_i != 8'd0) zero_so_far_r[j] <= 1'b0;
            field_r[j] <= {field_r[j][55:0], rx_data_i};
          end
        end
        if (byte_lane_r == 2'd3 || rx_last_i) begin
          q_data_r[q_wr_r]     <= word_w;
          q_word_idx_r[q_wr_r] <= word_count_r;
          q_wr_r               <= q_wr_r + 2'd1;
          word_count_r         <= word_count_r + 9'd1;
          word_part_r          <= '0;
          byte_lane_r          <= '0;
        end else begin
          word_part_r <= word_w;
          byte_lane_r <= byte_lane_r + 2'd1;
        end
        if (rx_last_i) begin
          st_r         <= FIN_S;
          arrival_ms_r <= now_ms_i;
          // too short for a subtype: no channel, no counter
          if (frame_bytes_r < 11'(MBX_SUBTYPE_BYTE_C)) begin
            channel_decided_r <= 1'b1;
            to_open_channel_r <= 1'b0;
          end
        end
      end
      q_cnt_r <= q_cnt_r + 3'(byte_taken_w && (byte_lane_r == 2'd3 || rx_last_i)) - 3'(drain_w);
      if (take_verdict_w) st_r <= VRD_S;
      if (verdict_acts_w) st_r <= store_w ? HDR0_S : RECV_S;
      if (st_r == HDR0_S) st_r <= HDR1_S;
      if (st_r == HDR1_S) st_r <= RECV_S;
      if ((verdict_acts_w && !store_w) || st_r == HDR1_S) begin
        frame_bytes_r       <= '0;
        word_part_r         <= '0;
        byte_lane_r         <= '0;
        word_count_r        <= '0;
        channel_decided_r   <= 1'b0;
        to_open_channel_r   <= 1'b0;
        unmatched_control_r <= 1'b0;
        msg_type_r          <= '0;
        overflow_r          <= 1'b0;
        oversize_r          <= 1'b0;
        own_so_far_r        <= '1;
        zero_so_far_r       <= '1;
        for (int j = 0; j < int'(TERMS_C); j++) field_r[j] <= '0;
      end
    end
  end : frame_fsm

  // ---- the heads, counters and token buckets of the channels ----
  // A channel holds a record only while its bucket is empty, so commit_w and commit_held_w never meet in one channel.
  logic [7:0]  tokens_next_w [MBX_N_CH_C];  //! the bucket after this cycle's refill and commits
  logic        commit_held_w [MBX_N_CH_C];  //! channel c's held record is committed this cycle
  always_comb begin : refills
    for (int c = 0; c < int'(MBX_N_CH_C); c++) begin
      refill_w[c] = ms_tick_p_i && (32'(since_refill_ms_r[c]) + 32'd1 >= MBX_CH_RATE_REFILL_MS_TBL_C[c]);
    end
  end : refills
  always_comb begin : buckets
    for (int c = 0; c < int'(MBX_N_CH_C); c++) begin
      logic [8:0]      tokens;
      commit_held_w[c] = refill_w[c] && held_r[c];
      tokens = {1'b0, tokens_r[c]};
      if (refill_w[c] && tokens < 9'(MBX_CH_RATE_BURST_TBL_C[c])) tokens = tokens + 9'd1;
      if ((commit_w && channel_r == MBX_CH_W_C'(c)) || commit_held_w[c]) tokens = tokens - 9'd1;
      tokens_next_w[c] = tokens[7:0];
    end
  end : buckets

  always_ff @(posedge clk_i) begin : channel_state
    if (!rst_n) begin
      mismatch_r <= '0;
      for (int c = 0; c < int'(MBX_N_CH_C); c++) begin
        head_r[c]            <= '0;
        write_head_r[c]      <= '0;
        held_r[c]            <= 1'b0;
        head_published_r[c]  <= '0;
        rx_drop_r[c]         <= '0;
        rate_drop_r[c]       <= '0;
        pass_r[c]            <= '0;
        tokens_r[c]          <= 8'(MBX_CH_RATE_BURST_TBL_C[c]);
        since_refill_ms_r[c] <= '0;
      end
    end else begin
      if (count_mismatch_w && mismatch_r != 16'hFFFF) mismatch_r <= mismatch_r + 16'd1;
      for (int c = 0; c < int'(MBX_N_CH_C); c++) begin
        if (refill_w[c]) since_refill_ms_r[c] <= '0;
        else if (ms_tick_p_i) since_refill_ms_r[c] <= since_refill_ms_r[c] + 16'd1;
        // one cycle after the commit, when the last header word is in the ring
        head_published_r[c] <= head_r[c];
        if ((commit_w || hold_w) && channel_r == MBX_CH_W_C'(c))
          write_head_r[c] <= write_head_r[c] + 16'd2 + 16'(word_count_r);
        if (commit_w && channel_r == MBX_CH_W_C'(c)) begin
          head_r[c] <= write_head_r[c] + 16'd2 + 16'(word_count_r);
          pass_r[c] <= pass_r[c] + 16'd1;
        end else if (commit_held_w[c]) begin
          head_r[c] <= write_head_r[c];
          pass_r[c] <= pass_r[c] + 16'd1;
        end
        if (hold_w && channel_r == MBX_CH_W_C'(c)) held_r[c] <= 1'b1;
        else if (commit_held_w[c]) held_r[c] <= 1'b0;
        tokens_r[c] <= tokens_next_w[c];
        if (count_rx_drop_w && channel_r == MBX_CH_W_C'(c) && rx_drop_r[c] != 16'hFFFF)
          rx_drop_r[c] <= rx_drop_r[c] + 16'd1;
        if (count_rate_drop_w && channel_r == MBX_CH_W_C'(c) && rate_drop_r[c] != 16'hFFFF)
          rate_drop_r[c] <= rate_drop_r[c] + 16'd1;
      end
    end
  end : channel_state

  always_comb begin : publish
    for (int c = 0; c < int'(MBX_N_CH_C); c++) begin
      rx_head_words_o[16*c +: 16] = head_published_r[c];
      rx_drop_cnt_o[16*c +: 16]   = rx_drop_r[c];
      rate_drop_cnt_o[16*c +: 16] = rate_drop_r[c];
      rx_pass_cnt_o[16*c +: 16]   = pass_r[c];
    end
    mismatch_cnt_o = mismatch_r;
  end : publish

endmodule : KL_mbx_rx

`default_nettype wire
