`default_nettype none
module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  localparam logic [3:0] MASK_C = 4'h0;
  c u_c(.clk(clk), .a(a), .y(y));
endmodule
`default_nettype wire
