`default_nettype none
module p(input wire clk, input wire we, input wire [1:0] wa, input wire [3:0] wd,
         input wire [1:0] ra, input wire [1:0] rb, output logic [3:0] y, output logic [3:0] z);
  localparam logic [3:0] V0_C = 4'd1;
  c #(.V0_C(4'd9)) u_c(.clk(clk), .we(we), .wa(wa), .wd(wd), .ra(ra), .rb(rb), .y(y), .z(z));
endmodule
`default_nettype wire
