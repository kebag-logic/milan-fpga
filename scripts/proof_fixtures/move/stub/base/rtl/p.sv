`default_nettype none
module p(input wire clk, input wire [3:0] a, output wire [3:0] z);
  localparam int W_C = 4;
  boxw #(.W(W_C)) u_box(.clk(clk), .i(a), .o(z));
endmodule
`default_nettype wire
