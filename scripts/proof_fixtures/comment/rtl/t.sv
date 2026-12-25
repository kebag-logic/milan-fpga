`default_nettype none
// A top with code under a macro no known build sets, so neither view reads that code.
module t (
  input  wire [3:0] a,
  output wire [3:0] y
);
`ifdef FIXTURE_TRACE
  assign y = a + 4'd1;
`else
  assign y = a;
`endif
endmodule
`default_nettype wire
