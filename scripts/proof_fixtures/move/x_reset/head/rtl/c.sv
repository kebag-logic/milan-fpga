`default_nettype none
module c(
  input  wire       clk,
  input  wire       rst_n,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output logic [3:0] s
);
  localparam logic [3:0] IDLE_C = 4'b0000;
  logic [3:0] r;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= IDLE_C; else r <= a ^ b;
  assign s = r + 4'd3;
endmodule
`default_nettype wire
