`default_nettype none
module p(input wire clk, input wire clk_b, input wire [3:0] a, output wire [3:0] y);
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
  assign y = r;
endmodule
`default_nettype wire
