`default_nettype none
module c(
  input  wire       clk,
  input  wire [3:0] a,
  output logic [3:0] y,
  output logic [3:0] z
);
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
  assign y = r; assign z = ~r;
endmodule
`default_nettype wire
