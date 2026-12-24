`default_nettype none
module p(input wire clk, input wire [3:0] a);
  logic [3:0] r;
  c u_c(.clk(clk), .a(a), .r(r));
endmodule
`default_nettype wire
