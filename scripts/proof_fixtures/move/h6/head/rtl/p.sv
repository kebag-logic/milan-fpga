`default_nettype none
module p(input wire clk, input wire [3:0] a, output wire [3:0] y, output wire [3:0] z);
  c u_c(.clk(clk), .a(a), .y(z), .z(y));
endmodule
`default_nettype wire
