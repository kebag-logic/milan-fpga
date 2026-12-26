`default_nettype none
module p(input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b,
         output wire [3:0] y, output wire [3:0] z);
  logic [3:0] r;
  logic [3:0] s;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a ^ b;
  assign s = r + 4'd3;
  box u_box(.clk(clk), .i(s), .o(z));
  /* verilator lint_off UNUSEDSIGNAL */
  logic [3:0] spare;
  always_ff @(posedge clk) spare <= a;
  /* verilator lint_on UNUSEDSIGNAL */
  assign y = s;
endmodule
`default_nettype wire
