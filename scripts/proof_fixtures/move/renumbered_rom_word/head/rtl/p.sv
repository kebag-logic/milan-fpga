`default_nettype none
module p(input wire clk, input wire [1:0] s, input wire [2:0] c, input wire [3:0] d,
         output wire [3:0] o, output wire [3:0] y);
  box #(.K(4'd9)) u_box(.clk(clk), .s(s), .c(c), .d(d), .o(o));
  c u_c(.clk(clk), .c(c), .d(d), .y(y));
endmodule
`default_nettype wire
