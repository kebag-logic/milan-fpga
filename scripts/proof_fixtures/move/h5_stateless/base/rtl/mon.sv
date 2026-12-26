`default_nettype none
(* keep *) module mon(input wire clk, input wire [3:0] d);
  (* keep *) wire [3:0] n = d ^ {4{clk}};
endmodule
`default_nettype wire
