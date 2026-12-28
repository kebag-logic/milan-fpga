// A bench file that no gate top reads, with a check only a simulator runs.
module bench (
  input wire       clk,
  input wire [3:0] r
);
  initial $display("bench");
  always @(posedge clk) if (r == 4'd15) $display("wrap");
endmodule
