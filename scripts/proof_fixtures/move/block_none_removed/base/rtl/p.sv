`default_nettype none
module p #(parameter int S = 0)
        (input wire clk, input wire [3:0] a, input wire [3:0] b, output wire [3:0] y, output wire [3:0] z);
  logic [3:0] s;
  if (S == 0) begin : g_here
    logic [3:0] r;
    always_ff @(posedge clk) r <= a ^ b;
    assign s = r + 4'd3;
  end else begin : g_there
    assign s = b;
  end
  box u_box(.clk(clk), .i(s), .o(z));
  box u_spare(.clk(clk), .i(b), .o());
  assign y = s;
endmodule
`default_nettype wire
