`default_nettype none
module c(
  input  wire [2:0] a,
  output wire [3:0] t
);
  localparam logic [3:0] TBL [0:7] = '{4'd3, 4'd9, 4'd1, 4'd14, 4'd7, 4'd0, 4'd12, 4'd5};
  assign t = TBL[a];
endmodule
`default_nettype wire
