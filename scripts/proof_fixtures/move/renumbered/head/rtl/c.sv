`default_nettype none
module c(
  input  wire       clk,
  input  wire [2:0] c,
  input  wire [3:0] d,
  output wire [3:0] y
);
  logic [3:0] r;
  always_ff @(posedge clk) if (|c) r <= d;
  assign y = r;
endmodule
`default_nettype wire
