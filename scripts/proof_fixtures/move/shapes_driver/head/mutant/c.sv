`default_nettype none
module c #(parameter int S = 0) (
  input  wire       clk,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output logic [3:0] s
);
  logic [3:0] r;
  logic [3:0] e;
  always_ff @(posedge clk) r <= a ^ b;
  if (1) begin : g_more0
    logic [3:0] q;
    always_ff @(posedge clk) q <= a | b;
  end
  for (genvar k = 0; k < S; k++) begin : g_more
    logic [3:0] q;
    always_ff @(posedge clk) q <= a & b;
    assign e = q;
  end
  if (S == 0) begin : g_few
    assign e = b;
  end
  assign s = r - e + g_more0.q;
endmodule
`default_nettype wire
