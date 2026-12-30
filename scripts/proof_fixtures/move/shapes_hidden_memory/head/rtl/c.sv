`default_nettype none
module c #(parameter int S = 0) (
  input  wire       clk,
  input  wire       we,
  input  wire [1:0] wa,
  input  wire [3:0] wd,
  input  wire [1:0] ra,
  output logic [3:0] y,
  output logic [3:0] z
);
  for (genvar k = 0; k < S; k++) begin : g_row
    logic [3:0] mem [0:3];
    always_ff @(posedge clk) if (we) mem[wa] <= wd;
    always_ff @(posedge clk) y <= mem[ra];
  end
  if (1) begin : g_row0
    logic [3:0] mem [0:3];
    always_ff @(posedge clk) if (we) mem[wa] <= ~wd;
    always_ff @(posedge clk) z <= mem[ra];
  end
  if (S == 0) begin : g_none
    always_ff @(posedge clk) y <= wd;
  end
endmodule
`default_nettype wire
