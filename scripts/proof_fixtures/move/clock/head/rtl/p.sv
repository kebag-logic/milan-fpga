`default_nettype none
module p(input wire clk, input wire clk_b, input wire [3:0] a, output wire [3:0] y);
  logic [3:0] r;
  c u_c(.clk(clk_b), .a(a), .r(r));
  assign y = r;
endmodule
`default_nettype wire
