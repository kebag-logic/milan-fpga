/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
/*
 * KL_mbx_ring: the memory of one mailbox ring, in block RAM, with one write port and one read port.
 *
 * Two ports are enough, because each ring has one writer and one reader. The fabric writes the receive rings and the
 * event ring, and the host reads them; a transmit ring goes the other way. The module knows nothing of head and tail.
 *
 * The memory has no reset, because block RAM cannot be cleared in one cycle. After a reset it holds the old words.
 * They do no harm: a reader that stays between tail and head reads only words that were written since.
 */

`default_nettype none

module KL_mbx_ring #(
  parameter int unsigned WORDS_P = 256   //! ring size in 32-bit words, a power of two
) (
  input  wire                         clk_i,      //! the mailbox clock
  input  wire                         rst_n,      //! synchronous active-low reset (read register only)

  input  wire                         wr_en_i,    //! write one word this cycle
  input  wire  [$clog2(WORDS_P)-1:0]  wr_addr_i,  //! word index written
  input  wire  [31:0]                 wr_data_i,  //! word written

  input  wire                         rd_en_i,    //! read one word; it appears on rd_data_o next cycle
  input  wire  [$clog2(WORDS_P)-1:0]  rd_addr_i,  //! word index read
  output logic [31:0]                 rd_data_o   //! word read, one cycle after rd_en_i
);

  // The users take the low bits of a counter as the index, so the size must be a power of two. A record's header alone
  // needs two words.
  if (WORDS_P < 2 || (WORDS_P & (WORDS_P - 1)) != 0) begin : g_bad_words
    $error("KL_mbx_ring: WORDS_P=%0d is not a power of two of at least 2", WORDS_P);
  end : g_bad_words

  logic [31:0] mem_r [WORDS_P];

  always_ff @(posedge clk_i) begin : write_port
    if (wr_en_i) mem_r[wr_addr_i] <= wr_data_i;
  end : write_port

  always_ff @(posedge clk_i) begin : read_port
    if (!rst_n) rd_data_o <= '0;
    else if (rd_en_i) rd_data_o <= mem_r[rd_addr_i];
  end : read_port

endmodule : KL_mbx_ring

`default_nettype wire
