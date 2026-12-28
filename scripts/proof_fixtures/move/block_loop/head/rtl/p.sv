`default_nettype none
module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  for (genvar k = 0; k < 2; k++) begin : g_lane
    c u_c(.clk(clk), .a(a[2*k +: 2]), .r(y[2*k +: 2]));
  end
endmodule
`default_nettype wire
