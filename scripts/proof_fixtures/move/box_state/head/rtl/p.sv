`default_nettype none
module p(input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b,
         output wire [3:0] y, output wire [3:0] z);
  logic [3:0] s;
  c u_c(.clk(clk), .rst_n(rst_n), .a(a), .b(b), .s(s));
  box u_box(.clk(clk), .i(s), .o(z));
  assign y = s;
endmodule
module box(input wire clk, input wire [3:0] i, output reg [3:0] o);
  always @(posedge clk) o <= i + 4'd1;
  /* verilator lint_off UNUSEDSIGNAL */
  logic [3:0] spare;
  always_ff @(posedge clk) spare <= i;
  /* verilator lint_on UNUSEDSIGNAL */
endmodule
`default_nettype wire
