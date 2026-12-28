`default_nettype none
module c(
  input  wire       clk,
  input  wire [3:0] a_m,
  output logic [3:0] r
);
  always_ff @(posedge clk) r <= a_m;
endmodule
`default_nettype wire
