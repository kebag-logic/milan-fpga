`default_nettype none
module c #(
  parameter int SRC_C
) (
  input  wire       clk,
  input  wire [7:0] a,
  output wire [7:0] y
);
  logic [7:0] r;
  always_ff @(posedge clk) r <= a - 8'(SRC_C);
  assign y = r;
endmodule
`default_nettype wire
