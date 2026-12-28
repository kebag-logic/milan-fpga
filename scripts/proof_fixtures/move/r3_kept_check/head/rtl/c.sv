`default_nettype none
module c(
  input  wire       clk,
  input  wire       rst_n,
  input  wire [3:0] a,
  input  wire [3:0] b,
  input  wire       sel,
  output logic [3:0] s
);
  logic [3:0] r;
  logic [3:0] q;
  logic [3:0] cnt;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a - b;
  always_ff @(posedge clk) q <= r;
  assign s = sel ? r + 4'd3 : q;
  always_ff @(posedge clk) cnt <= cnt + 4'd1;
endmodule
`default_nettype wire
