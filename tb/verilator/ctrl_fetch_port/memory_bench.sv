// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The program memory alone (#1409): milan_soc.CtrlMemory with a read-only image, its bus and its fetch port driven
// here. The image is a formula of the word's index, which this bench computes again.
//
//   M1  each address gives its own word, without error, two cycles later: every word in order, then jumps between banks
//   M2  each address past the last bank gives error, two cycles later, up to the top of the decoded window
//   M3  the bus reads one word while the fetch port reads another, and both are right
`include "expect.svh"

module bench;
`include "checks.svh"

  localparam int LATENCY_C = 2;
  localparam int JUMPS_C = 20000;
  localparam int TOTAL_C = WINDOW_WORDS_C + JUMPS_C;

  bit clk = 0, rst = 1;
  always #5 clk = ~clk;

  logic [ADDRESS_BITS_C-1:0] fetch_address = '0;
  logic [31:0] fetch_data;
  logic fetch_error;
  logic bus_cyc = 0;
  logic [31:0] bus_adr = '0;
  logic [31:0] bus_dat_r;
  logic bus_ack, bus_err;

  dut dut (.sys_clk(clk), .sys_rst(rst), .fetch_address, .fetch_data, .fetch_error,
           .bus_cyc, .bus_stb(bus_cyc), .bus_we(1'b0), .bus_sel(4'hf), .bus_dat_w(32'd0), .bus_cti(3'd0),
           .bus_bte(2'd0), .bus_adr(bus_adr[29:0]), .bus_dat_r, .bus_ack, .bus_err);

  function automatic logic [31:0] image_word(input int index);
    return 32'(index) * 32'h9E37_79B1 + 32'h0102_0304;
  endfunction

  int good_words = 0, bad_words = 0, good_errors = 0, bad_errors = 0;

  // The address of step n: a walk over the window, then jumps that change the bank at almost every cycle.
  function automatic logic [ADDRESS_BITS_C-1:0] address_at(input int step);
    if (step < WINDOW_WORDS_C) return ADDRESS_BITS_C'(step);
    return ADDRESS_BITS_C'((step * 7919) % WORDS_C);
  endfunction

  task automatic judge_fetch(input int address);
    if (address < WORDS_C) begin
      if (fetch_data === image_word(address) && fetch_error === 1'b0) good_words++;
      else begin
        bad_words++;
        wrong($sformatf("fetch of word %0d: %08x, error %b", address, fetch_data, fetch_error));
      end
    end else if (fetch_error === 1'b1) good_errors++;
    else begin
      bad_errors++;
      wrong($sformatf("fetch of word %0d, past the last bank: no error", address));
    end
  endtask

  int both_ports = 0, good_reads = 0, bad_reads = 0;
  bit fetching = 0;

  initial begin : fetch_port
    repeat (4) @(posedge clk);
    rst <= 0;
    @(posedge clk);
    fetching <= 1;
    for (int step = 0; step < TOTAL_C + LATENCY_C; step++) begin
      if (step < TOTAL_C) fetch_address <= address_at(step);
      @(posedge clk);
      // this edge ends the cycle in which the address of `step` stood on the port
      if (step >= LATENCY_C) judge_fetch(int'(address_at(step - LATENCY_C)));
    end
    fetching <= 0;
    repeat (4) @(posedge clk);
    verdict("M1", bad_words == 0 && good_words == WORDS_C + JUMPS_C);
    verdict("M2", bad_errors == 0 && good_errors == WINDOW_WORDS_C - WORDS_C);
    verdict("M3", bad_reads == 0 && good_reads == both_ports && both_ports > TOTAL_C / 4);
    $display("  %0d words, %0d errors, %0d bus reads beside them", good_words, good_errors, good_reads);
    $display("END");
    $finish;
  end

  initial begin : bus_port
    wait (fetching);
    for (int read = 0; fetching; read++) begin
      automatic int word = (read * 4093 + WORDS_C / 2) % WORDS_C;
      bus_adr <= 32'(word);
      bus_cyc <= 1;
      do @(posedge clk); while (!(bus_ack || bus_err));
      if (fetching && word != int'(fetch_address)) begin
        both_ports++;
        if (bus_ack && !bus_err && bus_dat_r === image_word(word)) good_reads++;
        else begin
          bad_reads++;
          wrong($sformatf("bus read of word %0d: %08x", word, bus_dat_r));
        end
      end
      bus_cyc <= 0;
      @(posedge clk);
    end
  end
endmodule
