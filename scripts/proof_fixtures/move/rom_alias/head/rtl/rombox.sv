`default_nettype none
module rombox(input wire [3:0] i, output wire [3:0] o);
  reg [3:0] t [0:0];
  initial $readmemh("modules/../rom.hex", t);
  assign o = i ^ t[0];
endmodule
`default_nettype wire
