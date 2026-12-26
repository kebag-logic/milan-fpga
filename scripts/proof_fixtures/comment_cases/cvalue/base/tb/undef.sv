// A bench file that clears a macro before the header that tests it.
`undef EXTERNAL
`include "deps.svh"
`ifdef PICK
module undef_pick; initial $display("picked"); endmodule
`endif
