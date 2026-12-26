`default_nettype none
module p(input wire clk, input wire ev, input wire [3:0] a, output wire [3:0] y);
  logic seen;
  always_ff @(posedge clk) if (ev) seen <= 1'b1;
  assign y = seen ? a : 4'd0;
endmodule
`default_nettype wire
