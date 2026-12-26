`default_nettype none
module c #(
  parameter logic [3:0] V0_C
) (
  input  wire       clk,
  input  wire       we,
  input  wire [1:0] wa,
  input  wire [3:0] wd,
  input  wire [1:0] ra,
  input  wire [1:0] rb,
  output logic [3:0] y,
  output logic [3:0] z
);
  logic [3:0] mem [0:3];
  initial begin mem[0] = V0_C; mem[1] = 4'd2; mem[2] = 4'd3; mem[3] = 4'd4; end
  always_ff @(posedge clk) if (we) mem[wa] <= wd;
  assign y = mem[ra];
  assign z = mem[rb];
endmodule
`default_nettype wire
