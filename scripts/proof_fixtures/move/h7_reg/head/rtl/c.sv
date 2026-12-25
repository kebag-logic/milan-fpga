`default_nettype none
module c #(
  parameter logic [3:0] V0_C
) (
  input  wire       clk,
  input  wire [3:0] a,
  output wire [3:0] y
);
  logic [3:0] r = V0_C;
  always_ff @(posedge clk) r <= a;
  assign y = r;
endmodule
`default_nettype wire
