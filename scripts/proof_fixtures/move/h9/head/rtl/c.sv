`default_nettype none
module c(
  input  wire       clk,
  input  wire [3:0] a,
  input  wire       b,
  output wire [3:0] y
);
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
  assign y = b ? r : 4'd0;
endmodule
`default_nettype wire
