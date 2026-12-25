`default_nettype none
module p(input wire clk, input wire [3:0] a, input wire b, input wire k, output wire [3:0] y);
  logic [3:0] r;
  logic lk;
  logic lk_c;
  c u_c(.clk(clk), .a(a), .r(r), .lk(lk_c));
  wire l;
  assign l = b ? l : ~l;
  assign lk = (l & k) | lk_c;
  assign y = b ? r : (r ^ {4{lk}});
endmodule
`default_nettype wire
