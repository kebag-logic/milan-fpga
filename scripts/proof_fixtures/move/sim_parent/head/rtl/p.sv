`default_nettype none
module p(input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b,
         output wire [3:0] y, output wire [3:0] z);
  logic [3:0] s;
`ifdef SYNTHESIS
  c u_c(.clk(clk), .rst_n(rst_n), .a(a), .b(b), .s(s));
`else
  box u_sim(.clk(clk), .i(a), .o(s));
`endif
  box u_box(.clk(clk), .i(s), .o(z));
  assign y = s;
endmodule
`default_nettype wire
