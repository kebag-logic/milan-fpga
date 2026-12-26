`default_nettype none
module p #(parameter int S = 0)
        (input wire clk, input wire [3:0] a, input wire [3:0] b, output wire [3:0] y, output wire [3:0] z);
  logic [3:0] s;
  if (S == 0) begin : g_here
    c u_c(.clk(clk), .a(a), .b(b), .s(s));
  end else begin : g_there
    assign s = b;
  end
  box u_box(.clk(clk), .i(s), .o(z));
  inv u_spare(.i(b), .o());
  assign y = s;
endmodule
module inv(input wire [3:0] i, output wire [3:0] o);
  assign o = ~i;
endmodule
`default_nettype wire
