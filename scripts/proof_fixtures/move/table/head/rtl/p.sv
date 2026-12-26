`default_nettype none
module p(input wire clk, input wire [2:0] a, output logic [3:0] y);
  logic [3:0] t;
  c u_c(.a(a), .t(t));
  always_ff @(posedge clk) y <= t;
endmodule
`default_nettype wire
