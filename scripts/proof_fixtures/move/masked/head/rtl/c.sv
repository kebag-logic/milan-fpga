`default_nettype none
module c(input wire chk,
  input  wire       clk,
  input  wire       rst_n,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output logic [3:0] s
);
  logic [3:0] r;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a ^ b;
  /* // */ always @(posedge clk) if (chk) $display("event");
  assign s = r + 4'd3;
endmodule
`default_nettype wire
