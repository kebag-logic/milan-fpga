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
  if (1'b1) begin : g_on
  assign s = r + 4'd3;
  end
endmodule
`default_nettype wire
