`default_nettype none
module p(input wire clk, input wire [3:0] a, input wire [3:0] b,
         output wire [3:0] o, output wire [3:0] t, output wire [3:0] y);
  box #(.K(1'b1)) u_box(.clk(clk), .a(a), .b(b), .o(o), .t(t));
  logic [3:0] r;
  always_ff @(posedge clk) if (|b) r <= a;
  assign y = r;
endmodule
`default_nettype wire
