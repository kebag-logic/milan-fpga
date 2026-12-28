`default_nettype none
module box(input wire clk, input wire [3:0] i, output reg [3:0] o);
  always @(posedge clk) o <= i + 4'd1;
endmodule
// synopsys translate_off
`default_nettype wire
