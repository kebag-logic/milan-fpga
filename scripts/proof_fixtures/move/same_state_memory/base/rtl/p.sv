`default_nettype none
module p(input wire clk, input wire [3:0] a, input wire [3:0] b, output wire [3:0] y);
  logic [3:0] ram [4];
  always_ff @(posedge clk) ram[b[1:0]] <= a;
  assign y = ram[b[3:2]];
endmodule
`default_nettype wire
