// A bench file that sets a macro its header reads: the caller passes macro state in.
`define OFFSET +1
module caller_in;
`include "part_in.svh"
endmodule
