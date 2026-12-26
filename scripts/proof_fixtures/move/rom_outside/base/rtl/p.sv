`default_nettype none
module p(input wire clk, input wire [3:0] a, output wire [3:0] y, output wire [3:0] z);
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
  rombox u_rom(.i(r), .o(z));
  assign y = r;
endmodule
`default_nettype wire
