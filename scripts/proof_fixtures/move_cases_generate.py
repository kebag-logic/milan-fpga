# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Fixture cases of scripts/move_proof.sh whose child stands inside a generate block of the parent.

The parent builds the moved logic only when its parameter S is 0. A shape with S=1 has another block, and no
child: the caller must say so with --expect-child no. The tool refuses a child that is missing without that
statement, and one that is there against it.
"""

from __future__ import annotations

from move_fixture_spec import BOX, Case, child, spare_register

CASES: list[Case] = []

PORTS = """module p #(parameter int S = 0)
        (input wire clk, input wire [3:0] a, input wire [3:0] b, output wire [3:0] y, output wire [3:0] z);
  logic [3:0] s;
"""
REGISTER = """    logic [3:0] r;
    always_ff @(posedge clk) r <= a ^ b;
    assign s = r + 4'd3;
"""
INSTANCE = "    c u_c(.clk(clk), .a(a), .b(b), .s(s));\n"
OTHER_BLOCK = """  end else begin : g_there
    assign s = b;
  end
"""
REST = """  box u_box(.clk(clk), .i(s), .o(z));
  assign y = s;
endmodule
"""
BLOCK = "  if (S == 0) begin : g_here\n"
BASE = {"box.sv": BOX, "p.sv": PORTS + BLOCK + REGISTER + OTHER_BLOCK + REST}
CHILD = child("""module c(
  input  wire       clk,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output logic [3:0] s
);
  logic [3:0] r;
  always_ff @(posedge clk) r <= a ^ b;
  assign s = r + 4'd3;
endmodule
""")
MAP = "# the move of g_here.r into the child of the same block\ng_here.r  g_here.u_c.r\n"
PATH = "--instance g_here.u_c"
NONE_HERE = PATH + " --param S=1 --expect-child no"
#: The control: the child adds 4 where the parent added 3.
MUTANT = CHILD.replace("4'd3", "4'd4")

#: Lanes in a generate loop, the logic of lane 0 moved into a child.
LANES = """module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  for (genvar k = 0; k < 2; k++) begin : g_lane
%s  end
endmodule
"""
LANE_REGISTER = "    logic [1:0] r;\n    always_ff @(posedge clk) r <= a[2*k +: 2];\n    assign y[2*k +: 2] = r;\n"
LANE_CHILD = child("""module c(
  input  wire       clk,
  input  wire [1:0] a,
  output logic [1:0] r
);
  always_ff @(posedge clk) r <= a;
endmodule
""")
LANE_INSTANCE = "    c u_c(.clk(clk), .a(a[2*k +: 2]), .r(y[2*k +: 2]));\n"


def head(instance: str = INSTANCE, other: str = OTHER_BLOCK, rest: str = REST, kid: str = CHILD) -> dict[str, str]:
    """The head of the correct move, with one part of it replaced."""
    return {"box.sv": BOX, "p.sv": PORTS + BLOCK + instance + other + rest, "c.sv": kid}


def spare_box(text: str) -> str:
    """The parent's text with one more instance, whose output nothing reads."""
    return text.replace("  assign y", "  box u_spare(.clk(clk), .i(b), .o());\n  assign y")


def generated(name: str, purpose: str, files: dict[str, str], expect: tuple[int, str], args: str = PATH,
              mutant: str | None = None) -> None:
    """Add one case on the common base, with the common map."""
    CASES.append(Case(name, purpose, BASE, files, expect, MAP, args=args, mutant=mutant))


generated("block_child", "a correct move into a child inside a generate block, named by its path, with its control",
          head(), (0, "parameters none; a move, g_here.u_c of c in the top"), mutant=MUTANT)
generated("block_child_fault", "the same move with another constant in the child (5 for 3)",
          head(kid=CHILD.replace("4'd3", "4'd5")), (1, "NOT PROVEN:"))
generated("block_none", "the shape without the block, stated by the caller: the top keeps its circuit, no child",
          head(), (0, "parameters S=1; a kept design, no g_here.u_c in this shape, as the caller states"), NONE_HERE)
generated("block_none_fault", "the shape without the child, stated, but the block it builds instead has changed",
          head(other=OTHER_BLOCK.replace("s = b", "s = b ^ 4'd1")), (1, "NOT PROVEN:"), NONE_HERE)
generated("block_none_unnamed", "the shape without the block, not stated: a missing child is never taken as right",
          head(), (2, "the instances the head adds in p must be g_here.u_c of c alone; it adds: none; "
                      "it removes: none"),
          PATH + " --param S=1")
generated("block_child_denied", "the caller states a shape without the child, and the child is there",
          head(), (2, "--expect-child no, so the head must keep the instances of p; it adds: c$p.g_here.u_c"),
          PATH + " --expect-child no")
generated("block_none_monitor", "the shape without the child, stated, but the head adds an instance no port shows",
          head(rest=spare_box(REST)),
          (2, "--expect-child no, so the head must keep the instances of p; it adds: box$p.u_spare"), NONE_HERE)
#: A module without state, and an instance of it whose output nothing reads, both in the head's parent file alone.
STATELESS = REST.replace("  assign y", "  inv u_spare(.i(b), .o());\n  assign y") + (
    "module inv(input wire [3:0] i, output wire [3:0] o);\n  assign o = ~i;\nendmodule\n")
generated("block_none_monitor_stateless", "the same with an instance that holds no state, so the state count says "
          "nothing of it", head(rest=STATELESS),
          (2, "--expect-child no, so the head must keep the instances of p; it adds: inv$p.u_spare"), NONE_HERE)
CASES.append(Case("block_none_removed", "the shape without the child, stated, but the head drops an instance no port "
                  "shows",
                  {"box.sv": BOX, "p.sv": PORTS + BLOCK + REGISTER + OTHER_BLOCK + spare_box(REST)}, head(),
                  (2, "keep the instances of p; it adds: none; it removes: box$p.u_spare"), MAP, args=NONE_HERE))
generated("block_child_state", "the correct move, but the head adds a register nobody reads, hidden from lint",
          head(rest=spare_register(REST)),
          (2, "state: the head holds 12 bits of registers and memories, the base 8"))
generated("block_none_state", "the shape without the child, stated, but the head adds a register nobody reads",
          head(rest=spare_register(REST)),
          (2, "state: the head holds 8 bits of registers and memories, the base 4"), NONE_HERE)
generated("block_second_child", "the head builds the child twice, once outside the block",
          head(rest=REST.replace("  assign y", "  c u_c(.clk(clk), .a(a), .b(b), .s());\n  assign y")),
          (2, "the instances the head adds in p must be g_here.u_c of c alone"))


def stateless(text: str) -> str:
    """The same logic without its register."""
    return text.replace("always_ff @(posedge clk) r <= a ^ b;", "assign r = a ^ b ^ {4{clk}};")


CASES.append(Case("block_second_child_stateless", "the same with a child that holds no state, so the state count says "
                  "nothing of the second one",
                  {"box.sv": BOX, "p.sv": stateless(BASE["p.sv"])},
                  head(rest=REST.replace("  assign y", "  c u_c(.clk(clk), .a(a), .b(b), .s());\n  assign y"),
                       kid=stateless(CHILD)),
                  (2, "the instances the head adds in p must be g_here.u_c of c alone; it adds: c$p.g_here.u_c "
                      "c$p.u_c"),
                  MAP, args=PATH))
CASES.append(Case("block_wrong_path", "the path names another block than the one the child is in", BASE, head(),
                  (2, "the instances the head adds in p must be g_there.u_c of c alone; it adds: c$p.g_here.u_c"),
                  MAP.replace("g_here.u_c.r", "g_there.u_c.r"), args="--instance g_there.u_c"))
generated("block_none_control", "a mutant given for a shape stated to have no child, which would never read it", head(),
          (2, "--mutant needs a shape that holds the child"), NONE_HERE, MUTANT)
generated("block_statement", "a statement that is neither yes nor no", head(), (2, "is neither yes nor no"),
          PATH + " --expect-child maybe")
CASES.append(Case("block_loop", "a correct move of each lane of a generate loop: an instance with an index is refused",
                  {"p.sv": LANES % LANE_REGISTER}, {"p.sv": LANES % LANE_INSTANCE, "c.sv": LANE_CHILD},
                  (2, "has a generate index: a child inside a generate loop cannot be proven"),
                  "g_lane[0].r  g_lane[0].u_c.r\n", args="--instance g_lane[0].u_c"))

#: The block without a name of its own: the language calls it genblk1, and that name works as any other.
UNNAMED = "  if (S == 0) begin\n"
CASES.append(Case("block_default_name", "a correct move into a child inside a block without a name, by the default one",
                  {"box.sv": BOX, "p.sv": PORTS + UNNAMED + REGISTER + OTHER_BLOCK + REST},
                  {"box.sv": BOX, "p.sv": PORTS + UNNAMED + INSTANCE + OTHER_BLOCK + REST, "c.sv": CHILD},
                  (0, "a move, genblk1.u_c of c in the top"), MAP.replace("g_here.", "genblk1."),
                  args="--instance genblk1.u_c"))

#: An untouched instance in each lane of a generate loop, and a register beside it whose lines the head rewords.
LANE_BOXES = """module p(input wire clk, input wire [7:0] a, input wire [3:0] b,
         output wire [7:0] y, output wire [3:0] z);
  logic [3:0] r;
  for (genvar k = 0; k < 2; k++) begin : g_lane
    box u_box(.clk(clk), .i(a[4*k +: 4]), .o(y[4*k +: 4]));
  end
  always_ff @(posedge clk) r <= b;
  assign z = r;
endmodule
"""
CASES.append(Case("loop_neighbour", "a change that keeps the design beside untouched instances in a generate loop: "
                  "their names hold an index, which the tool does not hand Yosys",
                  {"box.sv": BOX, "p.sv": LANE_BOXES},
                  {"box.sv": BOX, "p.sv": LANE_BOXES.replace("r <= b;", "begin r <= b; end")},
                  (2, "a module name the tool cannot hand Yosys: box$p.g_lane[0].u_box")))

#: The tables of the driver's arms. The shape without the child comes first, so the control must wait for the second.
TABLES = {
    "table.blocks": "# the shape without the block, then the one with it\nshape-there - 600 S=1\nshape-here - 600\n",
    "table.reversed": "# the same rows, the one with the block first\nshape-here - 600\nshape-there - 600 S=1\n",
}
CASES.append(Case("block_shapes", "the driver's fixture of the two shapes, with a control (move_proof_selftest.sh)",
                  BASE, head(), (0, "PROVEN:"), MAP, args=PATH, mutant=MUTANT, extra=TABLES))
