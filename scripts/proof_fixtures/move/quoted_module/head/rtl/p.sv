`default_nettype none
module p(input wire a, input wire b, input wire c, output wire o);
  box #(.K(1'b1)) u_box(.a(a), .b(b), .c(c), .o(o));
endmodule
`default_nettype wire
