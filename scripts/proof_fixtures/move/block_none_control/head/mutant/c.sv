`default_nettype none
module c(
  input  wire       clk,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output logic [3:0] s
);
  logic [3:0] r;
  always_ff @(posedge clk) r <= a ^ b;
  assign s = r + 4'd4;
endmodule
`default_nettype wire
