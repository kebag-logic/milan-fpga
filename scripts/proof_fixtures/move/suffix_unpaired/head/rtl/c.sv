`default_nettype none
module c(
  input  wire       clk,
  input  wire       we,
  input  wire [1:0] wa,
  input  wire [3:0] wd,
  input  wire [1:0] ra,
  output logic [3:0] y
);
  logic [3:0] mem_gate [0:3];
  always_ff @(posedge clk) if (we) mem_gate[wa] <= wd;
  always_ff @(posedge clk) y <= mem_gate[ra];
endmodule
`default_nettype wire
