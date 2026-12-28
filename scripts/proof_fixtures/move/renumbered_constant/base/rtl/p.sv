`default_nettype none
module p(input wire clk, input wire [1:0] s, input wire [2:0] c, input wire [3:0] d,
         output wire [3:0] o, output wire [3:0] y);
  box #(.K(4'd1)) u_box(.clk(clk), .s(s), .c(c), .d(d), .o(o));
  logic [3:0] r;
  always_ff @(posedge clk) if (|c) r <= d;
  assign y = r;
endmodule
`default_nettype wire
