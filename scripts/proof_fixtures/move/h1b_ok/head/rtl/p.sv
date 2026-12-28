`default_nettype none
module p(input wire clk, input wire ev, input wire [3:0] a, output wire [3:0] y);
  localparam logic [3:0] IDLE_C = 4'd0;
  c u_c(.clk(clk), .ev(ev), .a(a), .y(y));
endmodule
`default_nettype wire
