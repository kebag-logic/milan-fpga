`default_nettype none
module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  localparam logic [3:0] V0_C = 4'd1;
  c #(.V0_C(4'd9)) u_c(.clk(clk), .a(a), .y(y));
endmodule
`default_nettype wire
