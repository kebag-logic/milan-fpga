`default_nettype none
module kchild(
  input  wire       clk,
  input  wire [3:0] a,
  output logic [3:0] r,
  output wire       d0
);
  always_ff @(posedge clk) r <= a;
  assign d0 = r[0];
endmodule
`default_nettype wire
