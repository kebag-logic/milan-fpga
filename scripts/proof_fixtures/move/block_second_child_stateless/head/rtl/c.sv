`default_nettype none
module c(
  input  wire       clk,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output logic [3:0] s
);
  logic [3:0] r;
  assign r = a ^ b ^ {4{clk}};
  assign s = r + 4'd3;
endmodule
`default_nettype wire
