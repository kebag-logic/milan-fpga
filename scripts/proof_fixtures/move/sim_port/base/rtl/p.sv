`default_nettype none
module p(input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b,
         input wire chk,
         output wire [3:0] y, output wire [3:0] z);
  logic [3:0] r;
  logic [3:0] s;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a ^ b;
  assign s = r + 4'd3;
`ifndef SYNTHESIS
  always @(posedge clk) if (chk && r == 4'd15) $fatal(1, "r wrapped");
`endif
  box u_box(.clk(clk), .i(s), .o(z));
  assign y = s;
endmodule
`default_nettype wire
