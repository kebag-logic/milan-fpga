`default_nettype none
module p(input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b,
         output wire [3:0] y, output wire [3:0] z);
  logic [3:0] s;
  logic [3:0] t;
  logic [3:0] r;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a ^ b;
`ifdef SYNTHESIS
  assign t = a + 4'd1;
`else
  assign t = a + 4'd2;
`endif
  assign s = r + 4'd3;
  box u_box(.clk(clk), .i(s), .o(z));
  assign y = s ^ t;
endmodule
`default_nettype wire
