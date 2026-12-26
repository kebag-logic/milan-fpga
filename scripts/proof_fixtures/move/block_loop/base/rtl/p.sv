`default_nettype none
module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  for (genvar k = 0; k < 2; k++) begin : g_lane
    logic [1:0] r;
    always_ff @(posedge clk) r <= a[2*k +: 2];
    assign y[2*k +: 2] = r;
  end
endmodule
`default_nettype wire
