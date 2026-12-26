`default_nettype none
module c(
  input  wire       clk,
  input  wire [3:0] a,
  output wire [3:0] w
);
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
  assign w = r;
endmodule
`default_nettype wire
