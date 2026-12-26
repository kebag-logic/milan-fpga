`default_nettype none
module p(input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b,
         output wire [3:0] y, output wire [3:0] z);
  localparam logic [3:0] IDLE_C = 4'bxxxx;
  logic [3:0] s;
  c u_c(.clk(clk), .rst_n(rst_n), .a(a), .b(b), .s(s));
  box u_box(.clk(clk), .i(s), .o(z));
  assign y = s;
endmodule
`default_nettype wire
