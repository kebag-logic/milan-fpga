`default_nettype none
module box #(parameter logic [3:0] K = 4'd1)
          (input wire clk, input wire [1:0] s, input wire [2:0] c, input wire [3:0] d, output wire [3:0] o);
  logic [3:0] q0, q1, q2;
  always_ff @(posedge clk) begin
    if (c[0]) q0[s] <= 1'b0; else q0 <= d + K;
    if (c[1]) q1[s] <= 1'b0; else q1 <= q0;
    if (c[2]) q2[s] <= 1'b0; else q2 <= q1;
  end
  assign o = q2;
endmodule
`default_nettype wire
