`default_nettype none
module c(
  input  wire       clk,
  input  wire       ev,
  input  wire [3:0] a,
  output logic [3:0] y
);
  localparam logic [3:0] IDLE_C = 4'bzzzz;
  logic seen;
  always_ff @(posedge clk) if (ev) seen <= 1'b1;
  assign y = seen ? a : IDLE_C;
endmodule
`default_nettype wire
