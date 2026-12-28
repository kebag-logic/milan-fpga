`default_nettype none
module p(input wire clk, input wire [3:0] a, input wire b, input wire k, output wire [3:0] y);
  logic [3:0] r;
  logic lk;
  always_ff @(posedge clk) r <= a;
  assign lk = 1'b0;
  assign y = b ? r : (r ^ {4{lk}});
endmodule
`default_nettype wire
