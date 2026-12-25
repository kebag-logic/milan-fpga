`default_nettype none
module p(input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b,
         output wire [3:0] y, output wire [3:0] z);
  logic [3:0] s;
  c u_c(.clk(clk), .rst_n(rst_n), .a(a), .b(b), .s(s));
  wire [3:0] s_m;
  assign s_m = s + 4'd2;
  box u_box(.clk(clk), .i(s_m), .o(z));
  assign y = s;
endmodule
`default_nettype wire
