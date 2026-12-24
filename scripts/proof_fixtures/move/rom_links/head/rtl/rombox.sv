`default_nettype none
module rombox(input wire [3:0] i, output wire [3:0] o);
  reg [3:0] t [0:0];
  reg [3:0] u [0:0];
  initial $readmemh("a.hex", t);
  initial $readmemh("b.hex", u);
  assign o = i ^ t[0] ^ (u[0] << 1);
endmodule
`default_nettype wire
