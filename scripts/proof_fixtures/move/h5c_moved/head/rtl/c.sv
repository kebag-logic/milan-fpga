`default_nettype none
module c(
  input  wire       clk,
  input  wire [3:0] a,
  input  wire       d0,
  output logic [3:0] r,
  output wire       unused_q
);
  always_ff @(posedge clk) r <= a;
  sync u_s(.clk(clk), .d(d0), .q(unused_q));
endmodule
`default_nettype wire
