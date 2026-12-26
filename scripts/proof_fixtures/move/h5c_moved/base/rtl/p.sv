`default_nettype none
module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  logic [3:0] r;
  wire unused_q;
  wire d0;
  assign d0 = r[0];
  always_ff @(posedge clk) r <= a;
  sync u_s(.clk(clk), .d(d0), .q(unused_q));
  assign y = r;
endmodule
`default_nettype wire
