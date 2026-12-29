# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Fixture cases of scripts/move_proof.sh whose child holds a register that only some shapes build.

The register r is in every shape. The register g_more[0].q stands in a generate loop of S rounds, so the shape with
S=0 has none. Its row in the map names the shape it is for, and the tool refuses the row when it names the wrong one.
The register g_more0.q, also in every shape, has the name that Yosys finds when it reads the index as a character set.
"""

from __future__ import annotations

from move_fixture_spec import BOX, Case, child

CASES: list[Case] = []

PORTS = """module p #(parameter int S = 0)
        (input wire clk, input wire [3:0] a, input wire [3:0] b, output wire [3:0] y, output wire [3:0] z);
  logic [3:0] s;
"""
#: The logic that moves.
LOGIC = """  logic [3:0] r;
  logic [3:0] e;
  always_ff @(posedge clk) r <= a ^ b;
  if (1) begin : g_more0
    logic [3:0] q;
    always_ff @(posedge clk) q <= a | b;
  end
  for (genvar k = 0; k < S; k++) begin : g_more
    logic [3:0] q;
    always_ff @(posedge clk) q <= a & b;
    assign e = q;
  end
  if (S == 0) begin : g_few
    assign e = b;
  end
  assign s = r + e + g_more0.q;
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


#: The moved register that only the shape with S=1 has, and the one with nearly its name, which both shapes have.
INDEX_ROW, PLAIN_ROW = "g_more[0].q  u_c.g_more[0].q", "g_more0.q  u_c.g_more0.q"


def shape_map(column: str, index_first: bool = True) -> str:
    """The map of the move, with this third column in the row of the loop's register, before or after the other's."""
    rows = [f"{INDEX_ROW}  {column}", PLAIN_ROW]
    if not index_first:
        rows.reverse()
    return "\n".join(["# the loop's register is there only in the shape with a round of it", "r  u_c.r", *rows, ""])


RIGHT = "only:*-more"
for name, purpose, expect, column, args in (
        ("shapes_more", "a map row for the shapes it names, in one of them: used, so the move is proven",
         (0, "PROVEN:"), RIGHT, MORE),
        ("shapes_few", "the same map in a shape the row does not name, which lacks the register: proven",
         (0, "PROVEN:"), RIGHT, FEW),
        ("shapes_list", "a row that names two patterns, the second of them this shape's", (0, "PROVEN:"),
         "only:gate-*,shape-more", MORE),
        ("shapes_first", "the same, with this shape's pattern before the other", (0, "PROVEN:"),
         "only:shape-more,gate-*", MORE),
        ("shapes_hidden", "the row names the wrong shape, and this one has the register: refused, not left unpaired",
         (2, "a map row for other shapes, or a wrong --shape, head"), "only:shape-few", MORE),
        ("shapes_absent", "the row names a shape that lacks the register", (2, "map, head"), "only:shape-few", FEW),
        ("shapes_unsaid", "a map whose rows name shapes, and a run that does not say its own",
         (2, "the row names its shapes, so the run needs --shape"), RIGHT, "--param S=1"),
        ("shapes_empty", "a row that names no shape after only:", (2, "a row is two names"), "only:", MORE),
        ("shapes_wildcard", "a pattern with another wildcard than *", (2, "a row is two names"),
         "only:shape-[m]ore", MORE),
        ("shapes_question", "a ? in a pattern, which the shell would match too", (2, "a row is two names"),
         "only:shape-mor?", MORE),
        ("shapes_letter", "a letter outside ASCII, which some locales count among a to z", (2, "a row is two names"),
         "only:shape-mor\u00e9", MORE)):
    CASES.append(Case(name, purpose, BASE, HEAD, expect, shape_map(column), args=args))
CASES.append(Case("shapes_no_parent", "a row for this shape whose parent name the base lacks, though the child has the "
                  "other name", BASE, HEAD, (2, "map names, base"), shape_map(RIGHT) + "nobody  u_c.e  only:*-more\n",
                  args=MORE))

#: The table and the maps of the driver's arms.
DRIVER_FILES = {
    "table.shapes": "# the shape without the register, then the one with it\nshape-few - 600\nshape-more - 600 S=1\n",
    "map.index_last": shape_map(RIGHT, index_first=False),
    "map.unused": shape_map("only:*-more,shape-mroe"),
    "map.unused_first": shape_map("only:shape-mroe,*-more"),
    "map.cut_short": shape_map("only:shape-mo"),
    "map.swapped": shape_map("only:shape-few"),
}
CASES.append(Case("shapes_driver", "the driver's fixture of the two shapes, with a control (move_proof_selftest.sh)",
                  BASE, HEAD, (0, "PROVEN:"), shape_map(RIGHT), args=FEW, mutant=MUTANT, extra=DRIVER_FILES))
CASES.append(Case("shapes_kept", "--shape on a change that keeps the design, which has no map",
                  BASE, {**BASE, "p.sv": BASE["p.sv"].replace("a ^ b", "b ^ a")},
                  (2, "--shape is about a move's map"), args=FEW))

# ---- the same two names on memories: the map sets each one's MEMID ----------------------------------

MEMORY_PORTS = """  input  wire       clk,
  input  wire       we,
  input  wire [1:0] wa,
  input  wire [3:0] wd,
  input  wire [1:0] ra,
  output logic [3:0] y,
  output logic [3:0] z
);
"""
#: Two memories with different write data, one of them in a loop's only round.
MEMORY_LOGIC = """  for (genvar k = 0; k < 1; k++) begin : g_row
    logic [3:0] mem [0:3];
    always_ff @(posedge clk) if (we) mem[wa] <= wd;
    always_ff @(posedge clk) y <= mem[ra];
  end
  if (1) begin : g_row0
    logic [3:0] mem [0:3];
    always_ff @(posedge clk) if (we) mem[wa] <= ~wd;
    always_ff @(posedge clk) z <= mem[ra];
  end
endmodule
"""
MEMORY_CALL = "  c u_c(.clk(clk), .we(we), .wa(wa), .wd(wd), .ra(ra), .y(y), .z(z));\nendmodule\n"
CASES.append(Case("map_memory_index", "two memories whose names differ by an index's brackets: each row sets the "
                  "MEMID of its own", {"p.sv": "module p(\n" + MEMORY_PORTS + MEMORY_LOGIC},
                  {"p.sv": "module p(\n" + MEMORY_PORTS + MEMORY_CALL,
                   "c.sv": child("module c(\n" + MEMORY_PORTS + MEMORY_LOGIC)},
                  (0, "PROVEN:"), "g_row0.mem  u_c.g_row0.mem\ng_row[0].mem  u_c.g_row[0].mem\n"))

#: The indexed memory only in the shape with S=1, and a row that names the other shape. A memory is a cell, no wire.
SHAPED_LOGIC = MEMORY_LOGIC.replace("k < 1;", "k < S;").replace("endmodule\n", """  if (S == 0) begin : g_none
    always_ff @(posedge clk) y <= wd;
  end
endmodule
""")
SHAPED, SHAPED_CALL = "module p #(parameter int S = 0) (\n", MEMORY_CALL.replace("c u_c(", "c #(.S(S)) u_c(")
CASES.append(Case("shapes_hidden_memory", "a row that names the wrong shape for a memory, which this shape has",
                  {"p.sv": SHAPED + MEMORY_PORTS + SHAPED_LOGIC},
                  {"p.sv": SHAPED + MEMORY_PORTS + SHAPED_CALL,
                   "c.sv": child(SHAPED.replace("module p", "module c") + MEMORY_PORTS + SHAPED_LOGIC)},
                  (2, "a map row for other shapes, or a wrong --shape, head"),
                  "g_row0.mem  u_c.g_row0.mem\ng_row[0].mem  u_c.g_row[0].mem  only:shape-few\n", args=MORE))
