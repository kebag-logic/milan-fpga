`default_nettype none
`resetall
`timescale 1ns / 1ps
`default_nettype none
module box(input wire clk, input wire [3:0] i, output reg [3:0] o);
  always @(posedge clk) o <= i + 4'd1;
endmodule
`resetall
`default_nettype wire
