`default_nettype none
module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  logic [3:0] a_m;
  assign a_m = {2'b00, a[1:0]};
  logic [3:0] r;
  c u_c(.clk(clk), .a_m({2'bxx, a[1:0]}), .r(r));
  assign y = r;
endmodule
`default_nettype wire
