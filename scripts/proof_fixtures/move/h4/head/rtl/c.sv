`default_nettype none
module c(
  input  wire       clk,
  input  wire [3:0] a,
  output logic [3:0] r,
  output logic      lk
);
  always_ff @(posedge clk) r <= a;
  assign lk = 1'b0;
endmodule
`default_nettype wire
