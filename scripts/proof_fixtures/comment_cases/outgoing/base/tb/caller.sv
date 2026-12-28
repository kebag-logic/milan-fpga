`define ENABLE
`include "part.svh"
module bench;
`ifdef ENABLE
initial $display("enabled");
`endif
endmodule
