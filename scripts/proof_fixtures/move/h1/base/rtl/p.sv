`default_nettype none
module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  localparam logic [3:0] MASK_C = 4'h0;
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
  assign y = r ^ MASK_C;
endmodule
`default_nettype wire
