`default_nettype none
module c(
  input  wire       clk,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output wire [3:0] y
);
  logic [3:0] r;
  always_ff @(posedge clk) if (|b) r <= a;
  assign y = r;
endmodule
`default_nettype wire
