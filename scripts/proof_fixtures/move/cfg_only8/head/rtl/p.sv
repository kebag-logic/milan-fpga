`default_nettype none
module p #(parameter int N_P = 1) (input wire clk, input wire [7:0] a, output wire [7:0] y);
  `include "shape.svh"
  if (SRC_C != N_P) begin : g_shape_guard
    $error("SRC_C=%0d is not N_P (%0d)", SRC_C, N_P);
  end
  wire [7:0] y_c;
  c #(.SRC_C(SRC_C)) u_c(.clk(clk), .a(a), .y(y_c));
  if (SRC_C > 4) begin : g_big
    assign y = y_c + 8'd1;
  end else begin : g_small
    assign y = y_c;
  end
endmodule
`default_nettype wire
