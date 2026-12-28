// A bench file whose macro its header clears: the header passes macro state out to its caller.
`define ENABLE
`include "part_out.svh"
module caller_out;
`ifdef ENABLE
  initial $display("enabled");
`endif
endmodule
