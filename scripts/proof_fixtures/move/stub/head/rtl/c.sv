`default_nettype none
module c #(
  parameter int W_C
) (
  input  wire       clk,
  input  wire [3:0] a,
  output wire [3:0] z
);
  boxw #(.W(W_C)) u_box(.clk(clk), .i(a), .o(z));
endmodule
`default_nettype wire
