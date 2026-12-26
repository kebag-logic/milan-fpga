`default_nettype none
module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
  (* keep *) mon u_mon(.clk(clk), .d(r));
  assign y = r;
endmodule
`default_nettype wire
