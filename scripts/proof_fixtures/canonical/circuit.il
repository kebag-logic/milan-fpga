# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
# The netlist scripts/move_proof_selftest.sh renumbers and changes to test canonical_names.py (canonical_arms),
# as sv-elab wrote it from this source, its file header and counter line left out:
#   module leaf(input wire [3:0] i, output wire [3:0] o);
#     assign o = i + 4'd1;
#   endmodule
#   module circuit(input wire clk, input wire we, input wire [1:0] s, input wire [3:0] d, output wire [3:0] y, output wire [3:0] z);
#     reg [3:0] ram [0:3];
#     reg [3:0] rom [0:3];
#     initial begin rom[0] = 4'd3; rom[1] = 4'd9; rom[2] = 4'd5; rom[3] = 4'd12; end
#     always @(posedge clk) if (we) ram[s] <= d;
#     wire [3:0] m, n;
#     leaf u_m(.i((d + 4'd5) - (d ^ 4'd6)), .o(m));
#     leaf u_n(.i(rom[s]), .o(n));
#     assign y = m;
#     assign z = n & ram[s];
#   endmodule
module \leaf$circuit.u_n
  attribute \hdlname "o"
  wire width 4 output 2 \o
  attribute \hdlname "i"
  wire width 4 input 1 \i
  cell $add $0
    parameter \Y_WIDTH 4
    parameter \B_WIDTH 4
    parameter \B_SIGNED 0
    parameter \A_WIDTH 4
    parameter \A_SIGNED 0
    connect \Y \o
    connect \B 4'0001
    connect \A \i
  end
end
module \leaf$circuit.u_m
  attribute \hdlname "o"
  wire width 4 output 2 \o
  attribute \hdlname "i"
  wire width 4 input 1 \i
  cell $add $0
    parameter \Y_WIDTH 4
    parameter \B_WIDTH 4
    parameter \B_SIGNED 0
    parameter \A_WIDTH 4
    parameter \A_SIGNED 0
    connect \Y \o
    connect \B 4'0001
    connect \A \i
  end
end
attribute \top 1
module \circuit
  attribute \hdlname "z"
  wire width 4 output 3 \z
  attribute \hdlname "y"
  wire width 4 output 2 \y
  attribute \hdlname "we"
  wire input 4 \we
  attribute \hdlname "s"
  wire width 2 input 5 \s
  attribute \hdlname "n"
  wire width 4 \n
  attribute \hdlname "m"
  wire width 4 \m
  attribute \hdlname "d"
  wire width 4 input 6 \d
  attribute \hdlname "clk"
  wire input 1 \clk
  wire width 4 $9y
  wire width 4 $8y
  wire width 4 $6y
  wire $5
  wire width 4 $14
  wire width 4 $11
  wire width 4 $10y
  attribute \hdlname "rom"
  memory width 4 size 4 \rom
  attribute \hdlname "ram"
  memory width 4 size 4 \ram
  attribute \hdlname "u_n"
  cell \leaf$circuit.u_n \u_n
    connect \o \n
    connect \i $11
  end
  attribute \hdlname "u_m"
  cell \leaf$circuit.u_m \u_m
    connect \o \m
    connect \i $10y
  end
  cell $mux $procmux$1
    parameter \WIDTH 1
    connect \Y $5
    connect \S \we
    connect \B 1'1
    connect \A 1'0
  end
  cell $not $auto$opt_expr.cc:702:replace_const_cells$3
    parameter \Y_WIDTH 2
    parameter \A_WIDTH 2
    parameter \A_SIGNED 0
    connect \Y $9y [2:1]
    connect \A \d [2:1]
  end
  cell $add $8
    parameter \Y_WIDTH 4
    parameter \B_WIDTH 4
    parameter \B_SIGNED 0
    parameter \A_WIDTH 4
    parameter \A_SIGNED 0
    connect \Y $8y
    connect \B 4'0101
    connect \A \d
  end
  cell $memwr_v2 $7
    parameter \WIDTH 4
    parameter \PRIORITY_MASK 0'x
    parameter \PORTID 0
    parameter \MEMID "\\ram"
    parameter \CLK_POLARITY 1
    parameter \CLK_ENABLE 1
    parameter \ABITS 2
    connect \EN $6y
    connect \DATA \d
    connect \CLK \clk
    connect \ADDR \s
  end
  cell $mux $6
    parameter \WIDTH 4
    connect \Y $6y
    connect \S $5
    connect \B 4'1111
    connect \A 4'0000
  end
  cell $meminit_v2 $3
    parameter \WORDS 1
    parameter \WIDTH 4
    parameter \PRIORITY 3
    parameter \MEMID "\\rom"
    parameter \ABITS 32
    connect \EN 4'1111
    connect \DATA 4'1100
    connect \ADDR 3
  end
  cell $meminit_v2 $2
    parameter \WORDS 1
    parameter \WIDTH 4
    parameter \PRIORITY 2
    parameter \MEMID "\\rom"
    parameter \ABITS 32
    connect \EN 4'1111
    connect \DATA 4'0101
    connect \ADDR 2
  end
  cell $and $16
    parameter \Y_WIDTH 4
    parameter \B_WIDTH 4
    parameter \B_SIGNED 0
    parameter \A_WIDTH 4
    parameter \A_SIGNED 0
    connect \Y \z
    connect \B $14
    connect \A \n
  end
  cell $memrd_v2 $15
    parameter \WIDTH 4
    parameter \TRANSPARENCY_MASK 0'x
    parameter \SRST_VALUE 4'x
    parameter \MEMID "\\ram"
    parameter \INIT_VALUE 4'x
    parameter \COLLISION_X_MASK 0'x
    parameter \CLK_POLARITY 0
    parameter \CLK_ENABLE 0
    parameter \CE_OVER_SRST 0
    parameter \ARST_VALUE 4'x
    parameter \ABITS 2
    connect \SRST 1'0
    connect \EN 1'1
    connect \DATA $14
    connect \CLK 1'x
    connect \ARST 1'0
    connect \ADDR \s
  end
  cell $memrd_v2 $12
    parameter \WIDTH 4
    parameter \TRANSPARENCY_MASK 0'x
    parameter \SRST_VALUE 4'x
    parameter \MEMID "\\rom"
    parameter \INIT_VALUE 4'x
    parameter \COLLISION_X_MASK 0'x
    parameter \CLK_POLARITY 0
    parameter \CLK_ENABLE 0
    parameter \CE_OVER_SRST 0
    parameter \ARST_VALUE 4'x
    parameter \ABITS 2
    connect \SRST 1'0
    connect \EN 1'1
    connect \DATA $11
    connect \CLK 1'x
    connect \ARST 1'0
    connect \ADDR \s
  end
  cell $sub $10
    parameter \Y_WIDTH 4
    parameter \B_WIDTH 4
    parameter \B_SIGNED 0
    parameter \A_WIDTH 4
    parameter \A_SIGNED 0
    connect \Y $10y
    connect \B { \d [3] $9y [2:1] \d [0] }
    connect \A $8y
  end
  cell $meminit_v2 $1
    parameter \WORDS 1
    parameter \WIDTH 4
    parameter \PRIORITY 1
    parameter \MEMID "\\rom"
    parameter \ABITS 32
    connect \EN 4'1111
    connect \DATA 4'1001
    connect \ADDR 1
  end
  cell $meminit_v2 $0
    parameter \WORDS 1
    parameter \WIDTH 4
    parameter \PRIORITY 0
    parameter \MEMID "\\rom"
    parameter \ABITS 32
    connect \EN 4'1111
    connect \DATA 4'0011
    connect \ADDR 0
  end
  connect { $9y [3] $9y [0] } { \d [3] \d [0] }
  connect \y \m
end
