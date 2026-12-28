`default_nettype none
module p(input wire clk, input wire ev, input wire [3:0] a, output wire [3:0] y);
  logic seen;
  c u_c(.clk(clk), .ev(ev), .seen(seen));
  assign y = seen ? a : 4'd7;
endmodule
`default_nettype wire
