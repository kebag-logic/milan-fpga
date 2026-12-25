`default_nettype none
module p(input wire clk, input wire we, input wire [1:0] wa, input wire [3:0] wd, input wire [1:0] ra,
         input wire [1:0] rb, input wire [3:0] a, output logic [3:0] y, output logic [3:0] z, output wire [3:0] w);
  logic [3:0] mem [0:3];
  logic [3:0] r;
  always_ff @(posedge clk) if (we) mem[wa] <= wd;
  always_ff @(posedge clk) y <= mem[ra];
  always_ff @(posedge clk) z <= mem[rb];
  always_ff @(posedge clk) r <= a;
  assign w = r;
endmodule
`default_nettype wire
