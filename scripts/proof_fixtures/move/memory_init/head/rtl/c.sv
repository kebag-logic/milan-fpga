`default_nettype none
module c #(
  parameter logic [3:0] V0_C
) (
  input  wire       clk,
  input  wire       we,
  input  wire [1:0] wa,
  input  wire [3:0] wd,
  input  wire [1:0] ra,
  output logic [3:0] y
);
  logic [3:0] mem [0:3];
  always_ff @(posedge clk) if (we) mem[wa] <= wd;
  initial mem[0] = V0_C;
  always_ff @(posedge clk) y <= mem[ra];
endmodule
`default_nettype wire
