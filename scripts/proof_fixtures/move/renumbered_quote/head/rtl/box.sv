`default_nettype none
module inner #(parameter logic K = 1'b1)
            (input wire \clk" , input wire [3:0] a, input wire [3:0] b, output wire [3:0] o, output wire [3:0] t);
  logic [3:0] \q" , \r" ;
  if (K) begin : g
    always_ff @(posedge \clk" ) \q" <= a + b;
    always_ff @(posedge \clk" ) \r" <= a - b;
  end else begin : g
    always_ff @(posedge \clk" ) \q" <= a - b;
    always_ff @(posedge \clk" ) \r" <= a + b;
  end
  assign o = \q" ^ 4'd1;
  assign t = \r" ^ 4'd1;
endmodule
module box #(parameter logic K = 1'b1)
          (input wire clk, input wire [3:0] a, input wire [3:0] b, output wire [3:0] o, output wire [3:0] t);
  inner #(.K(K)) u(.\clk" (clk), .a(a), .b(b), .o(o), .t(t));
endmodule
`default_nettype wire
