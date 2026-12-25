`default_nettype none
module c(
  input  wire       clk,
  input  wire       rst_n,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output logic [3:0] s
);
  logic [3:0] r;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a ^ b;
  assign s = r + 4'd3;
endmodule
module box(input wire clk, input wire [3:0] i, output wire [3:0] o);
  not n0 (o[0], i[0]);
  not n1 (o[1], i[1]);
  not n2 (o[2], i[2]);
  not n3 (o[3], i[3]);
endmodule
`default_nettype wire
