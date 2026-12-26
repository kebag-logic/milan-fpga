`default_nettype none
module c(
  input  wire       clk,
  input  wire       rst_n,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output logic [3:0] s
);
  localparam logic [3:0] IDLE = 4'b0000;
  logic [3:0] r;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a ^ b;
  assign s = rst_n ? r + 4'd3 : IDLE;
endmodule
`default_nettype wire
