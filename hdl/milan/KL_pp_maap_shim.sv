/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 *
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */

/*
 * KL_pp_maap_shim: gives each talker source of the processor its address out of the one block that KL_maap claims.
 *
 * KL_maap (IEEE 1722 Annex B) claims a base address and a count, and shows them valid while it announces the claim. The
 * processor asks for one source at a time. The shim grants base + s. The CRF framer uses that default unless CRFT_DMAC
 * overrides it.
 *
 *   allocate   granted if the block is valid and s is below the count. Otherwise ok = 0: no address yet, not an error.
 *              The answer comes in the next clock and never waits for the block, because the processor's talker would
 *              serve no other source meanwhile.
 *   release    answered and frees nothing: KL_maap keeps the whole block.
 *   conflict   when the block is lost or changes, every source is told, one after the other.
 *
 * Without an allocator the block is never valid and every request gets ok = 0.
 * The reasons are in docs/design/MAAP_FABRIC.md, "The block ⇄ per-source bridge".
 */

`default_nettype none

module KL_pp_maap_shim #(
    //! talker sources of the processor
    parameter int unsigned N_SRC_P = 8,
    //! width of a source index: at least 1 bit, also with one source. Do not override
    localparam int unsigned SRC_W_C = (N_SRC_P > 32'd1) ? $clog2(N_SRC_P)
                                                        : 32'd1
) (
    input  wire                clk_i,            //! core clock
    input  wire                rst_n,            //! active-low reset

    //! ---- block face (KL_maap) --------------------------------------------
    input  wire [47:0]         blk_addr_i,       //! base address of the block
    input  wire                blk_valid_i,      //! 1: the block is claimed
    input  wire [7:0]          blk_count_i,      //! addresses in the block

    //! ---- per-source request face (protocol_processor_top) ----------------
    input  wire                req_valid_i,      //! ALLOC/RELEASE offered, held until ready
    output logic               req_ready_o,      //! the request is taken
    input  wire                req_release_i,    //! 0 = ALLOC_DA, 1 = RELEASE_DA
    input  wire [SRC_W_C-1:0]  req_src_i,        //! source index of the request
    output logic               rsp_valid_o,      //! exactly one response per accepted request
    output logic               rsp_ok_o,         //! ALLOC_DA granted; no meaning after RELEASE_DA
    output logic [47:0]        rsp_da_o,         //! the address, 0 without a grant
    output logic               conflict_valid_o, //! per-source conflict, held until acked
    output logic [SRC_W_C-1:0] conflict_src_o,   //! the source being told
    input  wire                conflict_ack_i    //! the processor takes the event in this clock
);

  // ---- the answer ----
  //! as wide as the count, to compare the two
  logic [7:0] src8_w;
  assign src8_w = 8'(req_src_i);

  logic in_block_w;
  assign in_block_w = blk_valid_i && (src8_w < blk_count_i);

  //! only the low 16 bits are added, so an address never leaves the prefix of the MAAP pool
  logic [15:0] off_w;
  logic [47:0] da_w;
  assign off_w = blk_addr_i[15:0] + 16'(req_src_i);
  assign da_w  = {blk_addr_i[47:16], off_w};

  //! one request at a time: the next is taken when the answer is out
  assign req_ready_o = ~rsp_valid_o;

  logic        rsp_valid_r, rsp_ok_r;
  logic [47:0] rsp_da_r;
  assign rsp_valid_o = rsp_valid_r;
  assign rsp_ok_o    = rsp_ok_r;
  assign rsp_da_o    = rsp_da_r;

  //! a release frees nothing, so it is never granted
  logic grant_w;
  assign grant_w = ~req_release_i & in_block_w;

  always_ff @(posedge clk_i or negedge rst_n) begin : rsp_path
    if (!rst_n) begin
      rsp_valid_r <= 1'b0;
      rsp_ok_r    <= 1'b0;
      rsp_da_r    <= 48'd0;
    end else begin
      //! the answer stands for one clock
      rsp_valid_r <= 1'b0;
      if (req_valid_i & req_ready_o) begin
        rsp_valid_r <= 1'b1;
        rsp_ok_r    <= grant_w;
        rsp_da_r    <= grant_w ? da_w : 48'd0;
      end
    end
  end : rsp_path

  // ---- the conflicts ----
  logic        blk_valid_r;
  logic [47:0] blk_addr_r;
  logic [7:0]  blk_count_r;

  //! The block that addresses were granted from is lost, has moved or has another size. A block that only becomes valid
  //! takes nobody's address away. KL_maap's conflicts_o would not do: it stops at 255, and it does not count a block
  //! that is switched off or made smaller.
  logic moved_w;
  assign moved_w = blk_valid_r
                   && (!blk_valid_i
                       || (blk_addr_i  != blk_addr_r)
                       || (blk_count_i != blk_count_r));

  //! the sources that are still to be told
  logic [N_SRC_P-1:0] confl_pend_r;
  assign conflict_valid_o = |confl_pend_r;

  //! lowest pending source first (descending sweep, last write wins)
  always_comb begin : confl_pick
    conflict_src_o = '0;
    for (int unsigned i = N_SRC_P; i > 0; i--) begin
      if (confl_pend_r[i-1]) conflict_src_o = SRC_W_C'(i - 1);
    end
  end : confl_pick

  always_ff @(posedge clk_i or negedge rst_n) begin : confl_path
    if (!rst_n) begin
      blk_valid_r  <= 1'b0;
      blk_addr_r   <= 48'd0;
      blk_count_r  <= 8'd0;
      confl_pend_r <= '0;
    end else begin
      blk_valid_r <= blk_valid_i;
      blk_addr_r  <= blk_addr_i;
      blk_count_r <= blk_count_i;
      //! Every source again, also those already told of the change before. All sources, because the count is a
      //! register: a source past the new count may still hold an address.
      if (moved_w) begin
        confl_pend_r <= '1;
      end else if (conflict_valid_o & conflict_ack_i) begin
        confl_pend_r[conflict_src_o] <= 1'b0;
      end
    end
  end : confl_path

endmodule

`default_nettype wire
