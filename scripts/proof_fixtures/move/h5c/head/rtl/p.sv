`default_nettype none
module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  logic [3:0] r;
  wire unused_q;
  wire d0;
  wire d0_c;
  kchild u_c(.clk(clk), .a(a), .r(r), .d0(d0_c));
  assign d0 = ~d0_c;
  sync u_s(.clk(clk), .d(d0), .q(unused_q));
  assign y = r;
endmodule
`default_nettype wire
