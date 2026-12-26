`default_nettype none
(* keep *) module mon(input wire clk, input wire [3:0] d);
  (* keep *) reg [3:0] q;
  always @(posedge clk) q <= d;
endmodule
`default_nettype wire
