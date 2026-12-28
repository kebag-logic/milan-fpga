# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Fixture cases of scripts/move_proof.sh where the reader numbers an untouched instance in another order.

The reader numbers its internal names with one counter, instance by instance, the last one first. A child
that stands after the untouched instance moves the counter by the muxes that left the parent, and names sort
as text, $procmux$10 before $procmux$4: the untouched netlist is the same and its text is not.
"""

from __future__ import annotations

from move_fixture_spec import Case, child

CASES: list[Case] = []

#: Three registers with a dynamic bit write, so three muxes the reader names, and a constant of the parent's.
RENUMBERED_BOX = """module box #(parameter logic [3:0] K = 4'd1)
          (input wire clk, input wire [1:0] s, input wire [2:0] c, input wire [3:0] d, output wire [3:0] o);
  logic [3:0] q0, q1, q2;
  always_ff @(posedge clk) begin
    if (c[0]) q0[s] <= 1'b0; else q0 <= d + K;
    if (c[1]) q1[s] <= 1'b0; else q1 <= q0;
    if (c[2]) q2[s] <= 1'b0; else q2 <= q1;
  end
  assign o = q2;
endmodule
"""
#: The same registers, and a table with contents, word 1 from the parent.
RENUMBERED_ROM_BOX = RENUMBERED_BOX.replace("d + K;", "d + rom[s];").replace("  logic [3:0] q0, q1, q2;\n", """\
  logic [3:0] q0, q1, q2;
  logic [3:0] rom [0:3];
  initial begin
    rom[0] = 4'd3;
    rom[1] = K;
    rom[2] = 4'd5;
    rom[3] = 4'd12;
  end
""")
PORTS = """module p(input wire clk, input wire [1:0] s, input wire [2:0] c, input wire [3:0] d,
         output wire [3:0] o, output wire [3:0] y);
"""
MOVED = """  logic [3:0] r;
  always_ff @(posedge clk) if (|c) r <= d;
  assign y = r;
"""
BOX_LINE = "  box #(.K(4'd1)) u_box(.clk(clk), .s(s), .c(c), .d(d), .o(o));\n"
BASE = PORTS + BOX_LINE + MOVED + "endmodule\n"
HEAD = PORTS + BOX_LINE + "  c u_c(.clk(clk), .c(c), .d(d), .y(y));\nendmodule\n"
CHILD = child("""module c(
  input  wire       clk,
  input  wire [2:0] c,
  input  wire [3:0] d,
  output wire [3:0] y
);
""" + MOVED + "endmodule\n")
#: What the parent of a faulty head passes to the untouched instance instead.
OTHER_K = ("4'd1", "4'd9")


def renumbered(name: str, purpose: str, box: str, parent: str, expect: tuple[int, str]) -> None:
    """Add the correct move of r behind one box, with the head's parent as given."""
    CASES.append(Case(name, purpose, {"box.sv": box, "p.sv": BASE}, {"box.sv": box, "p.sv": parent, "c.sv": CHILD},
                      expect, "r  u_c.r\n"))


renumbered("renumbered", "a correct move behind which the reader numbers an untouched instance in another order: the "
           "same under canonical names, so it stays a black box", RENUMBERED_BOX, HEAD,
           (0, "the same after renaming its internal names: box$p.u_box"))
renumbered("renumbered_rom", "the same move with a table with contents in that instance: flattened, it would be "
           "refused", RENUMBERED_ROM_BOX, HEAD, (0, "the same after renaming its internal names: box$p.u_box"))
renumbered("renumbered_constant", "the renumbered instance also gets another constant (9 for 1): it differs under "
           "canonical names, is flattened and not proven", RENUMBERED_BOX, HEAD.replace(*OTHER_K), (1, "NOT PROVEN:"))
renumbered("renumbered_rom_word", "the renumbered instance also gets another table word (9 for 1): it differs under "
           "canonical names, is flattened, and its contents are refused", RENUMBERED_ROM_BOX, HEAD.replace(*OTHER_K),
           (2, "t:$meminit"))

#: A box whose escaped names hold a `"`, the start of a string in the netlist format. K chooses which of the two
#: registers takes the sum and which the difference, so another K exchanges an adder and a subtractor.
QUOTED_BOX = """module inner #(parameter logic K = 1'b1)
            (input wire \\clk" , input wire [3:0] a, input wire [3:0] b, output wire [3:0] o, output wire [3:0] t);
  logic [3:0] \\q" , \\r" ;
  if (K) begin : g
    always_ff @(posedge \\clk" ) \\q" <= a + b;
    always_ff @(posedge \\clk" ) \\r" <= a - b;
  end else begin : g
    always_ff @(posedge \\clk" ) \\q" <= a - b;
    always_ff @(posedge \\clk" ) \\r" <= a + b;
  end
  assign o = \\q" ^ 4'd1;
  assign t = \\r" ^ 4'd1;
endmodule
module box #(parameter logic K = 1'b1)
          (input wire clk, input wire [3:0] a, input wire [3:0] b, output wire [3:0] o, output wire [3:0] t);
  inner #(.K(K)) u(.\\clk" (clk), .a(a), .b(b), .o(o), .t(t));
endmodule
"""
#: Three registers the reader renumbers, and one assertion twice: two cells nothing tells apart.
TWIN_BOX = """module box #(parameter logic K = 1'b1)
          (input wire clk, input wire [3:0] a, input wire [3:0] b, output wire [3:0] o, output wire [3:0] t);
  logic [3:0] q0, q1, q2;
  always_ff @(posedge clk) begin
    if (a[0]) q0[b[1:0]] <= 1'b0; else q0 <= a + 4'd1;
    if (a[1]) q1[b[1:0]] <= 1'b0; else q1 <= q0;
    if (a[2]) q2[b[1:0]] <= 1'b0; else q2 <= q1;
  end
  assign o = q2;
  assign t = a ^ b;
  always_ff @(posedge clk) assert (a != b);
  always_ff @(posedge clk) assert (a != b);
endmodule
"""
TWO_INPUTS = """module p(input wire clk, input wire [3:0] a, input wire [3:0] b,
         output wire [3:0] o, output wire [3:0] t, output wire [3:0] y);
  box #(.K(1'b1)) u_box(.clk(clk), .a(a), .b(b), .o(o), .t(t));
"""
MOVED_AB = """  logic [3:0] r;
  always_ff @(posedge clk) if (|b) r <= a;
  assign y = r;
"""
HEAD_AB = TWO_INPUTS + "  c u_c(.clk(clk), .a(a), .b(b), .y(y));\nendmodule\n"
CHILD_AB = child("""module c(
  input  wire       clk,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output wire [3:0] y
);
""" + MOVED_AB + "endmodule\n")


def two_inputs(name: str, purpose: str, box: str, parent: str, expect: tuple[int, str]) -> None:
    """Add the correct move of r behind one box that takes a and b, with the head's parent as given."""
    CASES.append(Case(name, purpose, {"box.sv": box, "p.sv": TWO_INPUTS + MOVED_AB + "endmodule\n"},
                      {"box.sv": box, "p.sv": parent, "c.sv": CHILD_AB}, expect, "r  u_c.r\n"))


two_inputs("renumbered_quote", "an adder and a subtractor change places in an untouched file, inside an instance whose "
           "names hold a double quote: no use of an internal name may be taken for a string", QUOTED_BOX,
           HEAD_AB.replace("K(1'b1)", "K(1'b0)"), (1, "NOT PROVEN:"))
two_inputs("renumbered_twins", "the correct move behind an instance with two cells nothing tells apart: it is "
           "flattened, the report says why, and its assertions are refused", TWIN_BOX, HEAD_AB,
           (2, "flattened, its internal names cannot be told apart: box$p.u_box"))

#: A module and ports with a `"` in their names. The two instances exchange the AND and the OR of the box's inputs.
QUOTED_MODULE = """module \\q"m (input wire \\z"1 , input wire j, input wire i, input wire \\a"1 ,
             output wire o);
  assign o = \\z"1 ? j : (i ^ \\a"1 );
endmodule
module box #(parameter bit K = 1'b0) (input wire a, input wire b, input wire c, output wire o);
  if (K) begin : g
    \\q"m u_q (.\\z"1 (c), .j(a | b), .i(a & b), .\\a"1 (c), .o(o));
  end else begin : g
    \\q"m u_q (.\\z"1 (c), .j(a & b), .i(a | b), .\\a"1 (c), .o(o));
  end
endmodule
"""
QUOTED_PARENT = """module p(input wire a, input wire b, input wire c, output wire o);
  box #(.K(1'b0)) u_box(.a(a), .b(b), .c(c), .o(o));
endmodule
"""
CASES.append(Case("quoted_module", "no move: another parameter exchanges the two inputs of an instance whose module "
                  "and ports have a double quote in their names", {"box.sv": QUOTED_MODULE, "p.sv": QUOTED_PARENT},
                  {"box.sv": QUOTED_MODULE, "p.sv": QUOTED_PARENT.replace("1'b0", "1'b1")}, (1, "NOT PROVEN:")))
