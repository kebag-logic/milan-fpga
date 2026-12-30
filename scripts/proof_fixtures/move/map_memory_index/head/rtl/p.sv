`default_nettype none
module p(
  input  wire       clk,
  input  wire       we,
  input  wire [1:0] wa,
  input  wire [3:0] wd,
  input  wire [1:0] ra,
  output logic [3:0] y,
  output logic [3:0] z
);
  c u_c(.clk(clk), .we(we), .wa(wa), .wd(wd), .ra(ra), .y(y), .z(z));
endmodule
`default_nettype wire
