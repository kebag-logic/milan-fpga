`default_nettype none
module sync(input wire clk, input wire d, output reg q);
  always @(posedge clk) q <= d;
endmodule
`default_nettype wire
