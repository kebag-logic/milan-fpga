`default_nettype none
module c #(
  parameter logic [3:0] LIMIT
) (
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
`ifndef SYNTHESIS
  always @(posedge clk) if (r > LIMIT) $fatal(1, "r wrapped");
`endif
endmodule
`default_nettype wire
