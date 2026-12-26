`default_nettype none
module boxw #(parameter int W = 4) (input wire clk, input wire [W-1:0] i, output reg [W-1:0] o);
  always @(posedge clk) o <= i + 1'b1;
endmodule
`default_nettype wire
