`default_nettype none
module box(input wire clk, input wire [3:0] i, output wire [3:0] o);
  not n0 (o[0], i[0]);
  not n1 (o[1], i[1]);
  not n2 (o[2], i[2]);
  not n3 (o[3], i[3]);
endmodule
`default_nettype wire
