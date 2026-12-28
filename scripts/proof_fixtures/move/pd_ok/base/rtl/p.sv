`default_nettype none
module p(input wire [3:0] a, output wire [3:0] y);
  localparam bit TDM_P = 1'b0;
  assign y = TDM_P ? ~a : a;
endmodule
`default_nettype wire
