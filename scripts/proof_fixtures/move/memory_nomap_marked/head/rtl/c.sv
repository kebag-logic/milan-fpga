`default_nettype none
module c(
  input  wire       clk,
  input  wire       we,
  input  wire [1:0] wa,
  input  wire [3:0] wd,
  input  wire [1:0] ra,
  output logic [3:0] y
);
  (* own_suffix = 1 *) logic [3:0] mem [0:3];
  always_ff @(posedge clk) if (we) mem[wa] <= ~wd;
  always_ff @(posedge clk) y <= wd | (mem[ra] & 4'b0000);
endmodule
`default_nettype wire
