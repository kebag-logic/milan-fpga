`default_nettype none
module p(input wire clk, input wire [3:0] a, input wire b, output wire [3:0] y);
  c u_c(.clk(clk), .a(a), .b(1'b1), .y(y));
  always @* assume (b);
endmodule
`default_nettype wire
