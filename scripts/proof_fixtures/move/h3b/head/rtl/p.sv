`default_nettype none
module p(input wire clk, input wire [3:0] a, input wire b, output wire [3:0] y);
  logic [3:0] r;
  wire bb;
  assign bb = b;
  c u_c(.clk(clk), .a(a), .r(r));
  assign bb = 1'b1;
  assign y = bb ? r : 4'd0;
endmodule
`default_nettype wire
