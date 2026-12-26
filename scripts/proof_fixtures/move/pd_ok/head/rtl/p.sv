`default_nettype none
module p(input wire [3:0] a, output wire [3:0] y);
  localparam bit TDM_P = 1'b0;
  c #(.W(4), .TDM_P(TDM_P)) u_c(.a(a), .y(y));
endmodule
`default_nettype wire
