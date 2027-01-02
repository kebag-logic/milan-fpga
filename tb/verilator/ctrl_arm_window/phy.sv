// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//! The KSZ9031RNX as the image sees it: its management registers, its two clocks, and frames on the receive side.
//!
//! The clock starter has a test of its own with a PHY that refuses, delays and lies (test_milan_ksz9031_starter.py).
//! This one behaves. The bench stops each of its two clocks on its own: `rxc_stopped` the receive clock, and
//! `clk125_stopped` the 125 MHz output, which runs only while bit 1 of MMD register 2.0 is set.

`default_nettype none

module phy #(parameter logic [4:0] ADDRESS_P = 5'd2) (
  input  wire        mdc,
  inout  wire        mdio,
  output logic       clk125,
  output logic       rxc,
  output logic       rx_ctl,
  output logic [3:0] rxd
);
  bit rxc_stopped = 1'b0, clk125_stopped = 1'b0;
  bit link_up = 1'b1, link_lost = 1'b0;    //! the link now, and a loss that register 1 has not told yet
  int starts = 0;                          //! negotiations asked for: one each time the starter sets the PHY up

  // ---- management, IEEE 802.3 clause 22: 32 ones, start, operation, two addresses, turnaround, 16 bits ----
  logic [15:0] register [32];
  logic [15:0] mmd [logic [20:0]];
  logic [15:0] mmd_register = '0;
  logic [31:0] shift = '0;
  logic [15:0] answer = '0;
  int ones = 0, at = -1;
  bit reading = 1'b0, for_me = 1'b0;       //! the frame's operation and address, known after its 14th bit
  bit drives = 1'b0, level = 1'b1;

  assign mdio = drives ? level : 1'bz;

  initial begin
    foreach (register[n]) register[n] = '0;
    register[0] = 16'h1140; register[2] = 16'h0022; register[3] = 16'h1622; register[4] = 16'h01E1;
    register[9] = 16'h0300; register[1] = 16'h7949; register[31] = 16'h0048;
    mmd[{5'd2, 16'h00}] = 16'h0009; mmd[{5'd2, 16'h04}] = 16'h0077; mmd[{5'd2, 16'h05}] = 16'h7777;
    mmd[{5'd2, 16'h06}] = 16'h7777; mmd[{5'd2, 16'h08}] = 16'h3DEF; mmd[{5'd7, 16'h3C}] = 16'h0006;
  end

  function automatic void take(input logic [4:0] to, input logic [15:0] value);
    if (to == 5'd14 && register[13][15:14] == 2'b01) mmd[{register[13][4:0], mmd_register}] = value;
    else if (to == 5'd14) mmd_register = value;
    else register[to] = value;
    if (to == 5'd0 && value[12] && value[9]) begin
      starts = starts + 1;
      register[0][9] = 1'b0;               // the request to negotiate clears itself
    end
  endfunction

  //! The link in this mode, bits 6 to 3 of register 31, or none with 0.
  function automatic void link(input logic [6:3] mode);
    if (link_up && mode == '0) link_lost = 1'b1;
    link_up = mode != '0;
    if (link_up) register[31] = {9'h0, mode, 3'h0};
  endfunction

  always @(posedge mdc) begin
    if (at < 0) begin
      if (mdio === 1'b1) ones = ones + 1;
      else begin if (ones >= 32) at = 1; ones = 0; shift = '0; end
    end
    else begin
      shift = {shift[30:0], mdio}; at = at + 1;
      if (at == 14) begin
        reading = shift[11:10] == 2'b10;
        for_me = shift[9:5] == ADDRESS_P;
        answer = (shift[4:0] == 5'd14 && register[13][15:14] == 2'b01) ? mmd[{register[13][4:0], mmd_register}]
                                                                      : register[shift[4:0]];
        if (reading && for_me && shift[4:0] == 5'd1) begin     // negotiation complete, and link up; a loss is told once
          answer = answer | {10'h0, link_up, 2'h0, link_up && !link_lost, 2'h0};
          link_lost = 1'b0;
        end
      end
      drives = reading && for_me && at >= 15 && at < 32;      // a 0 in the turnaround, then the 16 bits
      level = at >= 16 && at < 32 && answer[31 - at];
      if (at == 32) begin
        if (!reading && for_me) take(shift[22:18], shift[15:0]);
        at = -1;
      end
    end
  end

  // ---- the two clocks ----
  initial begin clk125 = 1'b0; rxc = 1'b0; end
  always #4 clk125 = !clk125 && !clk125_stopped && mmd[{5'd2, 16'h00}][1];

  // ---- receive: an octet each clock, its low half first, and the clock 2 ns after its data ----
  logic [7:0] frame [2048];
  int left = 0, next = 0;
  initial begin rx_ctl = 1'b0; rxd = '0; end
  always begin
    if (rxc_stopped) begin @(negedge rxc_stopped); #1; end   // stopped only between two octets
    rx_ctl = left != 0; rxd = left != 0 ? frame[next][3:0] : 4'hD;
    #2 rxc = 1'b1;
    #2 rxd = left != 0 ? frame[next][7:4] : 4'hD;
    #2 rxc = 1'b0;
    if (left != 0) begin left = left - 1; next = next + 1; end
    #2;
  end

  //! Send `length` octets of `body` with preamble and checksum. Returns when the frame has begun.
  task automatic send(input logic [7:0] body [], input int length);
    logic [31:0] crc = 32'hFFFF_FFFF;
    wait (left == 0);
    repeat (12) @(negedge rxc);
    for (int n = 0; n < 8; n++) frame[n] = n == 7 ? 8'hD5 : 8'h55;
    for (int n = 0; n < length; n++) begin
      frame[8 + n] = body[n];
      for (int b = 0; b < 8; b++) crc = {1'b0, crc[31:1]} ^ (crc[0] ^ body[n][b] ? 32'hEDB8_8320 : 32'h0);
    end
    for (int n = 0; n < 4; n++) frame[8 + length + n] = ~crc[8 * n +: 8];
    next = 0; left = length + 12;
  endtask
endmodule

`default_nettype wire
