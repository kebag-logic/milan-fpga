`default_nettype none
module c #(
  parameter int unsigned W,
  parameter bit TDM_P
      = 1'b0
) (
  input  wire [3:0] a,
  output wire [3:0] y
);
  assign y = TDM_P ? ~a : a;
endmodule
`default_nettype wire
