`default_nettype none
// The comment-proof fixture: a gate top with simulator lint lines, a documented port and plain comments.
`include "defs.svh"
module p (
  input  wire       clk,
  input  wire [3:0] a,
  //! the registered sum, documented for the port list
  output logic [3:0] y
);
  // a plain comment that a pull request may reword
  /* a block comment */
  // verilator lint_off WIDTH
  // a plain comment after the lint line
  logic [3:0] r /* verilator public_flat_rd */;
  // verilator lint_on WIDTH
  // the last plain comment
  always_ff @(posedge clk) r <= a + 4'd1;
  assign y = r;
`ifndef SYNTHESIS
  always @(posedge clk) if (r == 4'd15) $display("wrap");
`endif
endmodule
`default_nettype wire
