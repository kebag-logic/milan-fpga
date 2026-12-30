`default_nettype none
module p #(parameter int S = 0)
        (input wire clk, input wire [3:0] a, input wire [3:0] b, output wire [3:0] y, output wire [3:0] z);
  logic [3:0] s;
  c #(.S(S)) u_c(.clk(clk), .a(a), .b(b), .s(s));
  box u_box(.clk(clk), .i(s), .o(z));
  assign y = s;
endmodule
`default_nettype wire
