`default_nettype none
// A top that reads its own line number.
module l (
  output wire [31:0] n
);
  assign n = `__LINE__;
endmodule
`default_nettype wire
