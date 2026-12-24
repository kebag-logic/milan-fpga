`default_nettype none
module c(
  input  wire       clk,
  input  wire [3:0] a,
  output logic [3:0] r
);
  always_ff @(posedge clk) r <= a;
  (* keep *) mon u_mon(.clk(clk), .d(r));
endmodule
`default_nettype wire
