`default_nettype none
module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  localparam logic [3:0] V0_C = 4'd1;
  logic [3:0] r = V0_C;
  always_ff @(posedge clk) r <= a;
  assign y = r;
endmodule
`default_nettype wire
