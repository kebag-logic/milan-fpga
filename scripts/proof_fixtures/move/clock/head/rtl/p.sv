`default_nettype none
module p(input wire clk, input wire clk_b, input wire [3:0] a, output wire [3:0] y, output wire [3:0] z);
  logic [3:0] r;
  logic [3:0] q;
  c u_c(.clk(clk_b), .a(a), .r(r));
  always_ff @(posedge clk) q <= a;
  assign y = r;
  assign z = q;
endmodule
`default_nettype wire
