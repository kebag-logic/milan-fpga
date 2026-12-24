`default_nettype none
module p(input wire clk, input wire [3:0] a);
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
endmodule
`default_nettype wire
