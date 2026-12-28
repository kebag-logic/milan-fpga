`default_nettype none
module p(input wire clk, input wire [7:0] a, input wire [3:0] b,
         output wire [7:0] y, output wire [3:0] z);
  logic [3:0] r;
  for (genvar k = 0; k < 2; k++) begin : g_lane
    box u_box(.clk(clk), .i(a[4*k +: 4]), .o(y[4*k +: 4]));
  end
  always_ff @(posedge clk) begin r <= b; end
  assign z = r;
endmodule
`default_nettype wire
