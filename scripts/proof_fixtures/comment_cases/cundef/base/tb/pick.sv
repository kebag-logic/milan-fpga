// A bench file that tests a macro only its header sets.
`include "deps.svh"
`ifdef PICK
module pick; initial $display("a"); endmodule
`endif
