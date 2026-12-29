# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Fixture cases of scripts/move_proof.sh whose child holds a register that only some shapes build.

The register r is in every shape. The register q stands in a generate loop of S rounds, so the shape with S=0 has
none. Its row in the map names the shape it is for, and the tool refuses the row when it names the wrong one.
"""

from __future__ import annotations

from move_fixture_spec import BOX, Case, child

CASES: list[Case] = []

PORTS = """module p #(parameter int S = 0)
        (input wire clk, input wire [3:0] a, input wire [3:0] b, output wire [3:0] y, output wire [3:0] z);
  logic [3:0] s;
"""
#: The logic that moves. The loop's round gives q an index, g_more[0].q, which Yosys could read as a set of characters.
LOGIC = """  logic [3:0] r;
  logic [3:0] e;
  always_ff @(posedge clk) r <= a ^ b;
  for (genvar k = 0; k < S; k++) begin : g_more
    logic [3:0] q;
    always_ff @(posedge clk) q <= a & b;
    assign e = q;
  end
  if (S == 0) begin : g_few
    assign e = b;
  end
  assign s = r + e;
"""
REST = """  box u_box(.clk(clk), .i(s), .o(z));
  assign y = s;
endmodule
"""
BASE = {"box.sv": BOX, "p.sv": PORTS + LOGIC + REST}
HEAD = {"box.sv": BOX, "p.sv": PORTS + "  c #(.S(S)) u_c(.clk(clk), .a(a), .b(b), .s(s));\n" + REST,
        "c.sv": child("""module c #(parameter int S = 0) (
  input  wire       clk,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output logic [3:0] s
);
""" + LOGIC + "endmodule\n")}
#: The control: the child subtracts where the parent added.
MUTANT = HEAD["c.sv"].replace("r + e", "r - e")
FEW, MORE = "--shape shape-few", "--param S=1 --shape shape-more"


#: The moved register that only the shape with S=1 has.
Q_ROW = "g_more[0].q  u_c.g_more[0].q"


def shape_map(column: str) -> str:
    """The map of the move, with this third column in q's row."""
    return f"# q is there only in the shape with a round of the loop\nr  u_c.r\n{Q_ROW}  {column}\n"


RIGHT = "only:*-more"
for name, purpose, expect, column, args in (
        ("shapes_more", "a map row for the shapes it names, in one of them: used, so the move is proven",
         (0, "PROVEN:"), RIGHT, MORE),
        ("shapes_few", "the same map in a shape the row does not name, which lacks the register: proven",
         (0, "PROVEN:"), RIGHT, FEW),
        ("shapes_list", "a row that names two patterns, the second of them this shape's", (0, "PROVEN:"),
         "only:gate-*,shape-more", MORE),
        ("shapes_hidden", "the row names the wrong shape, and this one has the register: refused, not left unpaired",
         (2, "map, head"), "only:shape-few", MORE),
        ("shapes_absent", "the row names a shape that lacks the register", (2, "map, head"), "only:shape-few", FEW),
        ("shapes_unsaid", "a map whose rows name shapes, and a run that does not say its own",
         (2, "the row names its shapes, so the run needs --shape"), RIGHT, "--param S=1"),
        ("shapes_empty", "a row that names no shape after only:", (2, "a row is two names"), "only:", MORE),
        ("shapes_wildcard", "a pattern with another wildcard than *", (2, "a row is two names"),
         "only:shape-[m]ore", MORE)):
    CASES.append(Case(name, purpose, BASE, HEAD, expect, shape_map(column), args=args))

#: The table and the maps of the driver's arms.
DRIVER_FILES = {
    "table.shapes": "# the shape without the register, then the one with it\nshape-few - 600\nshape-more - 600 S=1\n",
    "map.unused": shape_map("only:*-more,shape-mroe"),
    "map.swapped": shape_map("only:shape-few"),
}
CASES.append(Case("shapes_driver", "the driver's fixture of the two shapes, with a control (move_proof_selftest.sh)",
                  BASE, HEAD, (0, "PROVEN:"), shape_map(RIGHT), args=FEW, mutant=MUTANT, extra=DRIVER_FILES))
CASES.append(Case("shapes_kept", "--shape on a change that keeps the design, which has no map",
                  BASE, {**BASE, "p.sv": BASE["p.sv"].replace("a ^ b", "b ^ a")},
                  (2, "--shape is about a move's map"), args=FEW))
