`default_nettype none
module p(input wire clk, input wire [3:0] a, output wire [3:0] z);
  localparam int W_C = 4;
  c #(.W_C(5)) u_c(.clk(clk), .a(a), .z(z));
endmodule
`default_nettype wire
