`default_nettype none
module box #(parameter logic K = 1'b1)
          (input wire clk, input wire [3:0] a, input wire [3:0] b, output wire [3:0] o, output wire [3:0] t);
  logic [3:0] q0, q1, q2;
  always_ff @(posedge clk) begin
    if (a[0]) q0[b[1:0]] <= 1'b0; else q0 <= a + 4'd1;
    if (a[1]) q1[b[1:0]] <= 1'b0; else q1 <= q0;
    if (a[2]) q2[b[1:0]] <= 1'b0; else q2 <= q1;
  end
  assign o = q2;
  assign t = a ^ b;
  always_ff @(posedge clk) assert (a != b);
  always_ff @(posedge clk) assert (a != b);
endmodule
`default_nettype wire
