`default_nettype none
module c(
  input  wire  clk,
  input  wire  ev,
  output logic seen
);
  always_ff @(posedge clk) if (ev) seen <= 1'b1;
endmodule
`default_nettype wire
