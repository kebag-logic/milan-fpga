`default_nettype none
module p #(parameter int N_P = 1) (input wire clk, input wire [7:0] a, output wire [7:0] y);
  `include "shape.svh"
  if (SRC_C != N_P) begin : g_shape_guard
    $error("SRC_C=%0d is not N_P (%0d)", SRC_C, N_P);
  end
  logic [7:0] r;
  always_ff @(posedge clk) r <= a + 8'(SRC_C);
  assign y = r;
endmodule
`default_nettype wire
