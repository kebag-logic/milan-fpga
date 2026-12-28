`default_nettype none
module outer(input wire [3:0] i, output wire [3:0] o);
  rombox u_in(.i(i), .o(o));
endmodule
`default_nettype wire
