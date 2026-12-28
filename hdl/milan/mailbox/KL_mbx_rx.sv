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
  output logic                              err_p_o           //! one-cycle pulse: RX_DROP, RATE_DROP or FILTER_MISMATCH moved
);

  localparam int unsigned NT_C = MBX_N_CH_C * MBX_MAX_TERMS_C;   //! accept terms, flattened
  localparam int unsigned NM_C = MBX_N_CH_C * MBX_MAX_TUPLES_C;  //! match tuples, flattened
  localparam int unsigned QD_C = 4;                              //! word queue depth
  localparam int unsigned TW_C = $clog2(NT_C);                   //! term index width
  localparam int unsigned NB_C = MBX_N_BOUND_C;                  //! bound-talker entries per interface
  localparam int unsigned NE_C = MBX_N_IF_C * NB_C;              //! bound-talker entries, every interface
  localparam int unsigned KW_C = (NE_C > 1) ? $clog2(NE_C) : 1;  //! entry index width
  localparam int unsigned RD_C = 2 * NE_C;                       //! read-back memory depth: 2 words per entry
  localparam int unsigned RW_C = $clog2(RD_C);                   //! read-back memory address width

  //! The first byte of the field that the eq_bound terms read. They all read the same one, so one compare is enough.
  function automatic int unsigned bound_offset_f();
    int unsigned off;
    off = 0;
    for (int j = int'(NT_C) - 1; j >= 0; j--) begin
      if (MBX_TERM_TEST_TBL_C[j] == MBX_TEST_EQ_BOUND_C) off = MBX_TERM_OFFSET_TBL_C[j];
    end
    return off;
  endfunction : bound_offset_f

  function automatic bit bound_offsets_agree_f();
    bit agree;
    agree = 1'b1;
    for (int j = 0; j < int'(NT_C); j++) begin
      if (MBX_TERM_TEST_TBL_C[j] == MBX_TEST_EQ_BOUND_C && MBX_TERM_OFFSET_TBL_C[j] != bound_offset_f())
        agree = 1'b0;
    end
    return agree;
  endfunction : bound_offsets_agree_f

  localparam int unsigned BO_C = bound_offset_f();               //! the eq_bound field's first byte

  // One compare serves one field, and bnd_entry_i has five bits.
  if (!bound_offsets_agree_f() || NB_C > 32) begin : g_bad_bound
    $error("KL_mbx_rx: the eq_bound terms read different fields, or %0d bound-talker entries exceed 32", NB_C);
  end : g_bad_bound

  typedef enum logic [2:0] {RECV_S, FIN_S, VRD_S, HDR0_S, HDR1_S} state_t;

  state_t                  st_r;
  logic [10:0]             cnt_r;          //! bytes of the frame taken so far; stays at 2047
  logic [31:0]             wacc_r;         //! the bytes of the word that is not complete yet
  logic [1:0]              lane_r;         //! the place of the next byte in it
  logic [8:0]              widx_r;         //! words of the frame complete so far
  logic [47:0]             dst_r;          //! destination MAC
  logic [7:0]              b12_r;          //! EtherType high byte
  logic [7:0]              b13_r;          //! EtherType low byte
  logic [7:0]              sub_r;          //! AVTP subtype, wire byte 14
  logic                    cls_done_r;     //! the channel is known, or that there is none
  logic                    hit_r;          //! a tuple matched, and its channel is open
  logic                    mis_r;          //! no tuple matched, but one has this EtherType
  logic [15:0]             mismatch_r;     //! FILTER_MISMATCH
  logic [MBX_CH_W_C-1:0]   ch_r;           //! the channel of the tuple that matched
  logic [3:0]              msg_r;          //! message_type, the low nibble of wire byte 15
  logic [MBX_IF_W_C-1:0]   if_r;           //! interface of the frame
  logic [31:0]             arrival_ms_r;   //! NOW_MS at the last byte
  logic                    overflow_r;     //! a word did not fit the free ring space
  logic                    oversize_r;     //! a word lay past max_frame_bytes
  logic [NT_C-1:0]         eqown_r;        //! the bytes of the term's field so far equal OWN_EID
  logic [NT_C-1:0]         eqzero_r;       //! the bytes of the term's field so far are 0
  logic [63:0]             field_r [NT_C]; //! the term's field, first byte on top

  // The queue holds the frame's words until the channel is known. Four words are bytes 0 to 15, and byte 15 decides.
  logic [31:0]             q_data_r [QD_C];
  logic [8:0]              q_idx_r  [QD_C];
  logic [1:0]              q_rd_r;
  logic [1:0]              q_wr_r;
  logic [2:0]              q_cnt_r;

  logic [15:0]             head_r      [MBX_N_CH_C];   //! words committed: the head the core is given
  logic [15:0]             wr_head_r   [MBX_N_CH_C];   //! head_r, plus the held record's words while one is held
  logic                    held_r      [MBX_N_CH_C];   //! a record waits past head_r for the next refill
  logic [15:0]             head_pub_r  [MBX_N_CH_C];   //! head_r a cycle later: the head the core sees
  logic [15:0]             drop_r      [MBX_N_CH_C];
  logic [15:0]             rate_drop_r [MBX_N_CH_C];
  logic [15:0]             pass_r      [MBX_N_CH_C];
  logic [7:0]              tokens_r    [MBX_N_CH_C];
  logic [15:0]             refill_r    [MBX_N_CH_C];

  logic take_w;
  assign rx_ready_o = (st_r == RECV_S) && (q_cnt_r < 3'(QD_C));
  assign take_w     = rx_valid_i && rx_ready_o;

  // ---- the own MAC of the interface that the frame came from; an index without an interface has none ----
  logic [47:0] own_mac_w;
  logic        own_if_w;
  always_comb begin : own_mac
    own_mac_w = '0;
    own_if_w  = 1'b0;
    for (int i = 0; i < int'(MBX_N_IF_C); i++) begin
      if (int'(if_r) == i) begin
        own_mac_w = own_mac_i[48*i +: 48];
        own_if_w  = 1'b1;
      end
    end
  end : own_mac

  // ---- the bound-talker tables: entry e of interface i is number i * NB_C + e ----
  // The host writes an identity as two words. The compare needs it as bytes, so the copier copies it.
  logic [NE_C-1:0] en_r;        //! BOUND_EN
  logic [NE_C-1:0] vlo_r;       //! BOUND_EID_LO written since the reset (else it reads 0)
  logic [NE_C-1:0] vhi_r;       //! BOUND_EID_HI written since the reset (else it reads 0)
  logic [NE_C-1:0] owed_r;      //! the entry was enabled, or changed while it was, and no copy begun since has ended
  logic            cp_busy_r;   //! the copier is copying entry cp_k_r
  logic [KW_C-1:0] cp_k_r;      //! the entry the copier copies, or looks at for an owed copy
  logic [2:0]      cp_b_r;      //! the copier's next step
  logic [NB_C-1:0] match_r;     //! entry e of the frame's interface: live since the first identity byte, and equal so far

  // what the host addresses
  logic [KW_C-1:0] hk_w;        //! its entry
  logic            hhi_w;       //! it is BOUND_EID_HI
  logic            heid_w;      //! it is a BOUND_EID word
  logic            howe_w;      //! this write makes a copy due: BOUND_EN set, or a word while enabled
  assign hk_w   = KW_C'(int'(bnd_if_i) * int'(NB_C) + int'(bnd_entry_i));
  assign hhi_w  = (bnd_reg_i == 2'd1);
  assign heid_w = (bnd_reg_i != 2'd2);
  assign howe_w = bnd_we_i && (heid_w ? en_r[hk_w] : bnd_wdata_i[MBX_BOUND_EN_EN_LSB_C]);

  logic       cmp_w;            //! identity byte cmp_b_w of the frame is taken this cycle
  logic [2:0] cmp_b_w;          //! the identity byte cnt_r is, when it is one
  logic       cp_step_w;        //! the copier takes one step this cycle
  assign cmp_b_w   = 3'(cnt_r - 11'(BO_C));
  assign cmp_w     = take_w && (32'(cnt_r) - BO_C < 32'd8);

  // A read gives KL_mbx the word one cycle after the request (#870). The host has it with the ACK, one cycle later.
  logic            hrd_r;       //! the host read a table register last cycle: the memory's port is its
  logic [KW_C-1:0] hrk_r;       //! that register's entry
  logic            hrhi_r;      //! it is BOUND_EID_HI
  always_ff @(posedge clk_i) begin : host_read
    if (!rst_n) begin
      hrd_r  <= 1'b0;
      hrk_r  <= '0;
      hrhi_r <= 1'b0;
    end else begin
      hrd_r <= bnd_req_i && !bnd_we_i;
      if (bnd_req_i && !bnd_we_i) begin
        hrk_r  <= hk_w;
        hrhi_r <= hhi_w;
      end
    end
  end : host_read
  // the memory has one read port, and the host goes first
  assign cp_step_w = cp_busy_r && !bnd_req_i && !hrd_r;

  // The memory of the identities, as the host wrote them: word 2k is entry k's BOUND_EID_LO, 2k + 1 its BOUND_EID_HI.
  // It is distributed RAM and keeps its contents through a reset, so a flag for each word says if it was written since.
  logic [31:0]     rb_mem_r [RD_C];
  logic [RW_C-1:0] rb_wa_w;     //! the host's word written this cycle
  logic [RW_C-1:0] rb_a_w;      //! the word read, for the host (asked last cycle) or for the copier
  logic [31:0]     rb_q_w;
  logic            rb_vld_w;    //! the word read was written since the reset
  assign rb_wa_w = RW_C'(2 * int'(hk_w) + int'(hhi_w));
  assign rb_a_w  = hrd_r ? RW_C'(2 * int'(hrk_r) + int'(hrhi_r)) : RW_C'(2 * int'(cp_k_r) + int'(cp_b_r[2]));
  always_ff @(posedge clk_i) begin : rb_write
    if (bnd_we_i && heid_w) rb_mem_r[rb_wa_w] <= bnd_wdata_i;
  end : rb_write
  assign rb_q_w = rb_mem_r[rb_a_w];
  always_comb begin : rb_valid
    rb_vld_w = 1'b0;
    for (int k = 0; k < int'(NE_C); k++) begin
      if (rb_a_w == RW_C'(2 * k)) rb_vld_w = vlo_r[k];
      if (rb_a_w == RW_C'(2 * k + 1)) rb_vld_w = vhi_r[k];
    end
  end : rb_valid

  assign bnd_eid_o     = rb_q_w;
  assign bnd_eid_vld_o = rb_vld_w;
  assign bnd_en_o      = en_r[hrk_r];

  // Each entry has its identity again in a shift register, byte b of the wire at place b. The copier starts with the
  // last byte, the lowest of BOUND_EID_LO. A word that was not written since the reset is copied as 0.
  logic [7:0]      c_d_w;       //! the byte the copier shifts in
  logic [NE_C-1:0] c_sh_w;      //! the copier shifts entry k
  logic [7:0]      c_tap_w [NE_C];
  always_comb begin : copy_byte
    c_d_w = rb_vld_w ? rb_q_w[8 * int'(cp_b_r[1:0]) +: 8] : 8'd0;
    for (int k = 0; k < int'(NE_C); k++) begin
      c_sh_w[k] = cp_step_w && int'(cp_k_r) == k;
    end
  end : copy_byte
  for (genvar k = 0; k < int'(NE_C); k++) begin : g_cmp
    logic [7:0] sr_r [8];
    always_ff @(posedge clk_i) begin : shift
      if (c_sh_w[k]) begin
        sr_r[0] <= c_d_w;
        for (int b = 1; b < 8; b++) sr_r[b] <= sr_r[b - 1];
      end
    end : shift
    assign c_tap_w[k] = sr_r[cmp_b_w];
  end : g_cmp

  // ---- the compare: one byte of the frame with that byte of each entry of its interface ----
  logic                  fok_w;   //! the frame's interface index has a table
  logic [MBX_IF_W_C-1:0] fif_w;   //! that table's interface, 0 when none
  logic [NB_C-1:0]       live_w;  //! entry e of that interface is enabled and copied
  logic [NB_C-1:0]       eq_w;    //! entry e's identity byte cmp_b_w equals the byte taken
  assign {fok_w, fif_w} = (int'(if_r) < int'(MBX_N_IF_C)) ? {1'b1, if_r} : '0;
  always_comb begin : bound_table
    for (int e = 0; e < int'(NB_C); e++) begin
      live_w[e] = fok_w && en_r[int'(fif_w) * int'(NB_C) + e] && !owed_r[int'(fif_w) * int'(NB_C) + e];
      eq_w[e]   = rx_data_i == c_tap_w[int'(fif_w) * int'(NB_C) + e];
    end
  end : bound_table

  logic bound_hit_w;            //! a live entry equals the whole field
  assign bound_hit_w = |(match_r & live_w);

  always_ff @(posedge clk_i) begin : bound_state
    if (!rst_n) begin
      en_r      <= '0;
      vlo_r     <= '0;
      vhi_r     <= '0;
      owed_r    <= '0;
      cp_busy_r <= 1'b0;
      cp_k_r    <= '0;
      cp_b_r    <= '0;
      match_r   <= '0;
    end else begin
      // the copier: it looks at one entry a cycle and copies an owed one in eight steps
      if (!cp_busy_r) begin
        if (owed_r[cp_k_r]) cp_busy_r <= 1'b1;
        else cp_k_r <= (32'(cp_k_r) == NE_C - 1) ? '0 : cp_k_r + KW_C'(1);
      end else if (cp_step_w) begin
        cp_b_r <= cp_b_r + 3'd1;
        if (cp_b_r == 3'd7) begin
          cp_busy_r      <= 1'b0;
          owed_r[cp_k_r] <= 1'b0;
        end
      end
      if (bnd_we_i) begin
        unique case (bnd_reg_i)
          2'd2:    en_r[hk_w] <= bnd_wdata_i[MBX_BOUND_EN_EN_LSB_C];
          2'd1:    vhi_r[hk_w] <= 1'b1;
          default: vlo_r[hk_w] <= 1'b1;
        endcase
      end
      if (howe_w) begin
        owed_r[hk_w] <= 1'b1;
        // the entry changed under the copy: start again
        if (cp_busy_r && hk_w == cp_k_r) cp_b_r <= '0;
      end
      // From the first identity byte to the verdict, an entry that is not live in one cycle loses the frame. So a frame
      // never matches an identity that was written meanwhile.
      for (int e = 0; e < int'(NB_C); e++) begin
        if (cmp_w) match_r[e] <= live_w[e] && eq_w[e] && (cnt_r == 11'(BO_C) || match_r[e]);
        else match_r[e] <= match_r[e] && live_w[e];
      end
    end
  end : bound_state

  // ---- the channel: decided at byte 15, or at byte 14 if the frame ends there (message type 0 then) ----
  logic                  cls_at_w;    //! the byte offered now decides the channel, when taken
  logic                  cls_hit_w;   //! a tuple matches
  logic [MBX_CH_W_C-1:0] cls_ch_w;    //! its channel
  logic                  ctrl_et_w;   //! the EtherType is one some tuple names
  assign cls_at_w = (cnt_r == 11'(MBX_MSG_TYPE_BYTE_C)) || (rx_last_i && cnt_r == 11'(MBX_SUBTYPE_BYTE_C));
  always_comb begin : classify
    logic [15:0] ethertype;
    logic [7:0]  subtype;
    logic [3:0]  msg;
    ethertype = {b12_r, b13_r};
    subtype   = (cnt_r == 11'(MBX_SUBTYPE_BYTE_C)) ? rx_data_i : sub_r;
    msg       = (cnt_r == 11'(MBX_MSG_TYPE_BYTE_C)) ? rx_data_i[3:0] : 4'd0;
    cls_hit_w = 1'b0;
    cls_ch_w  = '0;
    ctrl_et_w = 1'b0;
    for (int j = 0; j < int'(NM_C); j++) begin
      logic dst_ok;
      dst_ok = (MBX_TUPLE_DST_TBL_C[j] == MBX_DST_MAC_C
                && dst_r == {16'(MBX_TUPLE_DST_HI_TBL_C[j]), MBX_TUPLE_DST_LO_TBL_C[j]})
               || (MBX_TUPLE_DST_TBL_C[j] == MBX_DST_OWN_C && own_if_w && dst_r == own_mac_w);
      if (MBX_TUPLE_DST_TBL_C[j] != MBX_DST_NONE_C && ethertype == 16'(MBX_TUPLE_ETHERTYPE_TBL_C[j]))
        ctrl_et_w = 1'b1;
      if (!cls_hit_w && dst_ok && ethertype == 16'(MBX_TUPLE_ETHERTYPE_TBL_C[j])
          && (MBX_TUPLE_HAS_SUBTYPE_TBL_C[j] == 0 || subtype == 8'(MBX_TUPLE_SUBTYPE_TBL_C[j]))
          && MBX_TUPLE_MSG_MASK_TBL_C[j][{1'b0, msg}]) begin
        cls_hit_w = 1'b1;
        cls_ch_w  = MBX_CH_W_C'(j / int'(MBX_MAX_TUPLES_C));
      end
    end
  end : classify

  // ---- the free space of the channel's ring ----
  // It counts from the write head, so a held record is never overwritten. A tail past the head is an error of the core
  // and leaves no space.
  logic [15:0] ring_words_w;
  logic [15:0] used_w;          //! words stored and not yet read, the held record included
  logic [15:0] cused_w;         //! words committed and not yet read
  logic [15:0] free_w;
  logic [9:0]  max_words_w;
  logic [15:0] tail_w;
  always_comb begin : space
    ring_words_w = 16'(MBX_CH_RX_WORDS_TBL_C[ch_r]);
    tail_w       = rx_tail_words_i[16*ch_r +: 16];
    used_w       = wr_head_r[ch_r] - tail_w;
    cused_w      = head_r[ch_r] - tail_w;
    free_w       = (used_w > ring_words_w || cused_w > ring_words_w) ? 16'd0 : ring_words_w - used_w;
    max_words_w  = 10'((MBX_CH_MAX_FRAME_BYTES_TBL_C[ch_r] + 3) / 4);
  end : space

  // ---- the terms: does one of the channel's tests pass? ----
  logic rule_pass_w;
  always_comb begin : verdict
    rule_pass_w = 1'b0;
    for (int t = 0; t < int'(MBX_MAX_TERMS_C); t++) begin
      logic [TW_C-1:0] j;
      logic        field_ok;
      logic        overlap;
      logic [48:0] own_end;
      logic [48:0] req_end;
      j        = TW_C'(int'(ch_r) * int'(MBX_MAX_TERMS_C) + t);
      field_ok = 32'(cnt_r) >= MBX_TERM_OFFSET_TBL_C[j] + MBX_TERM_FIELD_BYTES_C;
      own_end  = {1'b0, maap_base_i} + 49'(maap_count_i) - 49'd1;
      req_end  = {1'b0, field_r[j][63:16]} + 49'(field_r[j][15:0]) - 49'd1;
      overlap  = (field_r[j][15:0] != 16'd0) && (maap_count_i != 16'd0)
                 && ({1'b0, field_r[j][63:16]} <= own_end) && ({1'b0, maap_base_i} <= req_end);
      if (MBX_TERM_MASK_TBL_C[j][{1'b0, msg_r}]) begin
        unique case (MBX_TERM_TEST_TBL_C[j])
          MBX_TEST_ANY_C:           rule_pass_w = 1'b1;
          MBX_TEST_EQ_OWN_C:        if (field_ok && eqown_r[j]) rule_pass_w = 1'b1;
          MBX_TEST_EQ_ZERO_C:       if (field_ok && eqzero_r[j]) rule_pass_w = 1'b1;
          MBX_TEST_RANGE_OVERLAP_C: if (field_ok && overlap) rule_pass_w = 1'b1;
          MBX_TEST_EQ_BOUND_C:      if (field_ok && bound_hit_w) rule_pass_w = 1'b1;
          default: ;
        endcase
      end
    end
  end : verdict

  // ---- from the queue to the ring, one word a cycle, once the channel is known ----
  // Two words stay free in front of the frame, for the header.
  logic        drain_w;
  logic        drain_fits_w;
  logic [15:0] drain_slot_w;
  assign drain_w      = cls_done_r && (q_cnt_r != 3'd0) && (st_r == RECV_S || st_r == FIN_S);
  assign drain_fits_w = (32'(q_idx_r[q_rd_r]) + 32'd2 < 32'(free_w))
                        && (10'(q_idx_r[q_rd_r]) < max_words_w);
  assign drain_slot_w = wr_head_r[ch_r] + 16'd2 + 16'(q_idx_r[q_rd_r]);

  // ---- the ring's write port, registered (#870) ----
  // Only the enable depends on drain_fits_w. The address and the word change also when nothing is written: that keeps
  // the long path away from their registers.
  logic                     wen_w;     //! a ring word is written next cycle
  logic [MBX_RING_AW_C-1:0] waddr_w;   //! its index inside the ring
  logic [31:0]              wdata_w;   //! the word
  always_comb begin : ring_write
    wen_w = (drain_w && hit_r && !overflow_r && !oversize_r && drain_fits_w)
            || st_r == HDR0_S || st_r == HDR1_S;
    unique case (st_r)
      HDR0_S: begin
        waddr_w = MBX_RING_AW_C'(wr_head_r[ch_r] & (ring_words_w - 16'd1));
        wdata_w = (32'(cnt_r) << MBX_RXREC_W0_LEN_LSB_C)
                | (32'(if_r) << MBX_RXREC_W0_IF_LSB_C)
                | (32'(MBX_RX_KIND_C) << MBX_RXREC_W0_KIND_LSB_C);
      end
      HDR1_S: begin
        waddr_w = MBX_RING_AW_C'((wr_head_r[ch_r] + 16'd1) & (ring_words_w - 16'd1));
        wdata_w = arrival_ms_r << MBX_RXREC_W1_ARRIVAL_MS_LSB_C;
      end
      default: begin
        waddr_w = MBX_RING_AW_C'(drain_slot_w & (ring_words_w - 16'd1));
        wdata_w = q_data_r[q_rd_r];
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
      wr_en_o   <= wen_w;
      wr_ch_o   <= ch_r;
      wr_addr_o <= waddr_w;
      wr_data_o <= wdata_w;
    end
  end : ring_write_reg

  // ---- the verdict: taken when the queue is empty, and acting one cycle later (#870) ----
  // A frame without a token is stored too, if its channel holds no other (#917). HDR1 commits it if its
  // channel has a token by then, and holds it otherwise. The next refill commits the held one, before any later frame.
  logic fin_ready_w;    //! the verdict is taken this cycle
  logic bad_w;          //! the frame is too long, or there was no space for it
  logic act_w;          //! the verdict taken last cycle acts this cycle (VRD_S)
  logic vd_drop_r;      //! the verdict: RX_DROP
  logic vd_rate_r;      //! the verdict: RATE_DROP
  logic vd_acc_r;       //! the verdict: stored, header writes follow
  logic vd_mis_r;       //! the verdict: FILTER_MISMATCH
  logic accept_w;       //! the frame is stored: header writes follow
  logic tok_now_w;      //! the frame's channel has a token, or gets one this cycle
  logic commit_w;       //! the frame's record is complete and goes to the core
  logic hold_w;         //! the frame's record is complete and waits for a token
  logic drop_w;         //! RX_DROP moves this cycle
  logic rate_w;         //! RATE_DROP moves this cycle
  logic mis_w;          //! FILTER_MISMATCH moves this cycle
  logic refill_w [MBX_N_CH_C];   //! this tick ends channel c's refill period
  assign fin_ready_w = (st_r == FIN_S) && (q_cnt_r == 3'd0) && cls_done_r;
  assign bad_w       = overflow_r || oversize_r || (32'(cnt_r) > MBX_CH_MAX_FRAME_BYTES_TBL_C[ch_r]);
  always_ff @(posedge clk_i) begin : verdict_reg
    if (!rst_n) begin
      vd_drop_r <= 1'b0;
      vd_rate_r <= 1'b0;
      vd_acc_r  <= 1'b0;
      vd_mis_r  <= 1'b0;
    end else if (fin_ready_w) begin
      vd_drop_r <= hit_r && rule_pass_w && bad_w;
      vd_rate_r <= hit_r && rule_pass_w && !bad_w && (tokens_r[ch_r] == 8'd0) && held_r[ch_r];
      vd_acc_r  <= hit_r && rule_pass_w && !bad_w && ((tokens_r[ch_r] != 8'd0) || !held_r[ch_r]);
      vd_mis_r  <= mis_r;
    end
  end : verdict_reg
  assign act_w       = (st_r == VRD_S);
  assign drop_w      = act_w && vd_drop_r;
  assign rate_w      = act_w && vd_rate_r;
  assign accept_w    = act_w && vd_acc_r;
  assign mis_w       = act_w && vd_mis_r;
  assign tok_now_w   = (tokens_r[ch_r] != 8'd0) || refill_w[ch_r];
  assign commit_w    = (st_r == HDR1_S) && tok_now_w;
  assign hold_w      = (st_r == HDR1_S) && !tok_now_w;
  assign err_p_o     = drop_w || rate_w || mis_w;

  // ---- the frame ----
  logic [31:0] word_w;
  assign word_w = wacc_r | (32'(rx_data_i) << (5'd8 * 5'(lane_r)));

  always_ff @(posedge clk_i) begin : frame_fsm
    if (!rst_n) begin
      st_r         <= RECV_S;
      cnt_r        <= '0;
      wacc_r       <= '0;
      lane_r       <= '0;
      widx_r       <= '0;
      dst_r        <= '0;
      b12_r        <= '0;
      b13_r        <= '0;
      sub_r        <= '0;
      cls_done_r   <= 1'b0;
      hit_r        <= 1'b0;
      mis_r        <= 1'b0;
      ch_r         <= '0;
      msg_r        <= '0;
      if_r         <= '0;
      arrival_ms_r <= '0;
      overflow_r   <= 1'b0;
      oversize_r   <= 1'b0;
      eqown_r      <= '1;
      eqzero_r     <= '1;
      q_rd_r       <= '0;
      q_wr_r       <= '0;
      q_cnt_r      <= '0;
      for (int j = 0; j < int'(NT_C); j++) field_r[j] <= '0;
      for (int k = 0; k < int'(QD_C); k++) begin
        q_data_r[k] <= '0;
        q_idx_r[k]  <= '0;
      end
    end else begin
      if (drain_w) begin
        q_rd_r <= q_rd_r + 2'd1;
        if (hit_r && !drain_fits_w) begin
          if (10'(q_idx_r[q_rd_r]) >= max_words_w) oversize_r <= 1'b1;
          else overflow_r <= 1'b1;
        end
      end
      if (take_w) begin
        if (cnt_r == 11'd0) if_r <= rx_if_i;
        if (cnt_r != 11'h7FF) cnt_r <= cnt_r + 11'd1;
        // before MBX_DST_BYTE_C the difference wraps, so it is not below 6
        if (32'(cnt_r) - MBX_DST_BYTE_C < 32'd6)    dst_r <= {dst_r[39:0], rx_data_i};
        if (cnt_r == 11'(MBX_ETHERTYPE_BYTE_C))     b12_r <= rx_data_i;
        if (cnt_r == 11'(MBX_ETHERTYPE_BYTE_C + 1)) b13_r <= rx_data_i;
        if (cnt_r == 11'(MBX_SUBTYPE_BYTE_C))       sub_r <= rx_data_i;
        if (cnt_r == 11'(MBX_MSG_TYPE_BYTE_C))      msg_r <= rx_data_i[3:0];
        if (cls_at_w) begin
          cls_done_r <= 1'b1;
          hit_r      <= cls_hit_w && open_i[cls_ch_w];
          ch_r       <= cls_ch_w;
          mis_r      <= ctrl_et_w && !cls_hit_w;
        end
        for (int j = 0; j < int'(NT_C); j++) begin
          if (32'(cnt_r) >= MBX_TERM_OFFSET_TBL_C[j]
              && 32'(cnt_r) < MBX_TERM_OFFSET_TBL_C[j] + MBX_TERM_FIELD_BYTES_C) begin
            if (rx_data_i != own_eid_i[8 * (7 - (32'(cnt_r) - MBX_TERM_OFFSET_TBL_C[j])) +: 8])
              eqown_r[j] <= 1'b0;
            if (rx_data_i != 8'd0) eqzero_r[j] <= 1'b0;
            field_r[j] <= {field_r[j][55:0], rx_data_i};
          end
        end
        if (lane_r == 2'd3 || rx_last_i) begin
          q_data_r[q_wr_r] <= word_w;
          q_idx_r[q_wr_r]  <= widx_r;
          q_wr_r           <= q_wr_r + 2'd1;
          widx_r           <= widx_r + 9'd1;
          wacc_r           <= '0;
          lane_r           <= '0;
        end else begin
          wacc_r <= word_w;
          lane_r <= lane_r + 2'd1;
        end
        if (rx_last_i) begin
          st_r         <= FIN_S;
          arrival_ms_r <= now_ms_i;
          // too short for a subtype: no channel, no counter
          if (cnt_r < 11'(MBX_SUBTYPE_BYTE_C)) begin
            cls_done_r <= 1'b1;
            hit_r      <= 1'b0;
          end
        end
      end
      q_cnt_r <= q_cnt_r + 3'(take_w && (lane_r == 2'd3 || rx_last_i)) - 3'(drain_w);
      if (fin_ready_w) st_r <= VRD_S;
      if (act_w) st_r <= accept_w ? HDR0_S : RECV_S;
      if (st_r == HDR0_S) st_r <= HDR1_S;
      if (st_r == HDR1_S) st_r <= RECV_S;
      if ((act_w && !accept_w) || st_r == HDR1_S) begin
        cnt_r      <= '0;
        wacc_r     <= '0;
        lane_r     <= '0;
        widx_r     <= '0;
        cls_done_r <= 1'b0;
        hit_r      <= 1'b0;
        mis_r      <= 1'b0;
        msg_r      <= '0;
        overflow_r <= 1'b0;
        oversize_r <= 1'b0;
        eqown_r    <= '1;
        eqzero_r   <= '1;
        for (int j = 0; j < int'(NT_C); j++) field_r[j] <= '0;
      end
    end
  end : frame_fsm

  // ---- the heads, counters and token buckets of the channels ----
  // A channel holds a record only while its bucket is empty, so commit_w and rel_w never meet in one channel.
  logic [7:0]  tokens_nx_w [MBX_N_CH_C];   //! the bucket after this cycle's refill and commits
  logic        rel_w       [MBX_N_CH_C];   //! channel c's held record is committed this cycle
  always_comb begin : refills
    for (int c = 0; c < int'(MBX_N_CH_C); c++) begin
      refill_w[c] = ms_tick_p_i && (32'(refill_r[c]) + 32'd1 >= MBX_CH_RATE_REFILL_MS_TBL_C[c]);
    end
  end : refills
  always_comb begin : buckets
    for (int c = 0; c < int'(MBX_N_CH_C); c++) begin
      logic [8:0] tokens;
      rel_w[c]    = refill_w[c] && held_r[c];
      tokens = {1'b0, tokens_r[c]};
      if (refill_w[c] && tokens < 9'(MBX_CH_RATE_BURST_TBL_C[c])) tokens = tokens + 9'd1;
      if ((commit_w && ch_r == MBX_CH_W_C'(c)) || rel_w[c]) tokens = tokens - 9'd1;
      tokens_nx_w[c] = tokens[7:0];
    end
  end : buckets

  always_ff @(posedge clk_i) begin : channel_state
    if (!rst_n) begin
      mismatch_r <= '0;
      for (int c = 0; c < int'(MBX_N_CH_C); c++) begin
        head_r[c]      <= '0;
        wr_head_r[c]   <= '0;
        held_r[c]      <= 1'b0;
        head_pub_r[c]  <= '0;
        drop_r[c]      <= '0;
        rate_drop_r[c] <= '0;
        pass_r[c]      <= '0;
        tokens_r[c]    <= 8'(MBX_CH_RATE_BURST_TBL_C[c]);
        refill_r[c]    <= '0;
      end
    end else begin
      if (mis_w && mismatch_r != 16'hFFFF) mismatch_r <= mismatch_r + 16'd1;
      for (int c = 0; c < int'(MBX_N_CH_C); c++) begin
        if (refill_w[c]) refill_r[c] <= '0;
        else if (ms_tick_p_i) refill_r[c] <= refill_r[c] + 16'd1;
        // one cycle after the commit, when the last header word is in the ring
        head_pub_r[c] <= head_r[c];
        if ((commit_w || hold_w) && ch_r == MBX_CH_W_C'(c)) wr_head_r[c] <= wr_head_r[c] + 16'd2 + 16'(widx_r);
        if (commit_w && ch_r == MBX_CH_W_C'(c)) begin
          head_r[c] <= wr_head_r[c] + 16'd2 + 16'(widx_r);
          pass_r[c] <= pass_r[c] + 16'd1;
        end else if (rel_w[c]) begin
          head_r[c] <= wr_head_r[c];
          pass_r[c] <= pass_r[c] + 16'd1;
        end
        if (hold_w && ch_r == MBX_CH_W_C'(c)) held_r[c] <= 1'b1;
        else if (rel_w[c]) held_r[c] <= 1'b0;
        tokens_r[c] <= tokens_nx_w[c];
        if (drop_w && ch_r == MBX_CH_W_C'(c) && drop_r[c] != 16'hFFFF) drop_r[c] <= drop_r[c] + 16'd1;
        if (rate_w && ch_r == MBX_CH_W_C'(c) && rate_drop_r[c] != 16'hFFFF)
          rate_drop_r[c] <= rate_drop_r[c] + 16'd1;
      end
    end
  end : channel_state

  always_comb begin : publish
    for (int c = 0; c < int'(MBX_N_CH_C); c++) begin
      rx_head_words_o[16*c +: 16] = head_pub_r[c];
      rx_drop_cnt_o[16*c +: 16]   = drop_r[c];
      rate_drop_cnt_o[16*c +: 16] = rate_drop_r[c];
      rx_pass_cnt_o[16*c +: 16]   = pass_r[c];
    end
    mismatch_cnt_o = mismatch_r;
  end : publish

endmodule : KL_mbx_rx

`default_nettype wire
