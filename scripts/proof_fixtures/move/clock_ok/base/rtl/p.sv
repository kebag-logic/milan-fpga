`default_nettype none
module p(input wire clk, input wire clk_b, input wire [3:0] a, output wire [3:0] y, output wire [3:0] z);
  logic [3:0] r;
  logic [3:0] q;
  always_ff @(posedge clk) r <= a;
  always_ff @(posedge clk_b) q <= a;
  assign y = r;
  assign z = q;
endmodule
`default_nettype wire
