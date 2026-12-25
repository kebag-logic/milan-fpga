`default_nettype none
module \q"m (input wire \z"1 , input wire j, input wire i, input wire \a"1 ,
             output wire o);
  assign o = \z"1 ? j : (i ^ \a"1 );
endmodule
module box #(parameter bit K = 1'b0) (input wire a, input wire b, input wire c, output wire o);
  if (K) begin : g
    \q"m u_q (.\z"1 (c), .j(a | b), .i(a & b), .\a"1 (c), .o(o));
  end else begin : g
    \q"m u_q (.\z"1 (c), .j(a & b), .i(a | b), .\a"1 (c), .o(o));
  end
endmodule
`default_nettype wire
