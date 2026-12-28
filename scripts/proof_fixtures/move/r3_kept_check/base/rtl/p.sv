`default_nettype none
module p(input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b, input wire sel,
         output wire [3:0] y, output wire [3:0] z, output wire [3:0] w);
  logic [3:0] r;
  logic [3:0] q;
  logic [3:0] s;
  logic [3:0] cnt;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a - b;
  always_ff @(posedge clk) q <= r;
  assign s = sel ? r + 4'd3 : q;
  always_ff @(posedge clk) cnt <= cnt + 4'd1;
  box u_box(.clk(clk), .i(s), .o(z));
  box u_box2(.clk(clk), .i(a), .o(w));
  assign y = s;
`ifndef SYNTHESIS
  always @(posedge clk) if (cnt == 4'd9) $fatal(1, "cnt reached nine");
`endif
endmodule
`default_nettype wire
