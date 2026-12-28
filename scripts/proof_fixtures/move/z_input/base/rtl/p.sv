`default_nettype none
module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  logic [3:0] a_m;
  assign a_m = {2'b00, a[1:0]};
  logic [3:0] r;
  always_ff @(posedge clk) r <= a_m;
  assign y = r;
endmodule
`default_nettype wire
