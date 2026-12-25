// A header whose macro state depends on one the files that include it never test.
`ifndef EXTERNAL
`undef PICK
`else
`define PICK
`endif
