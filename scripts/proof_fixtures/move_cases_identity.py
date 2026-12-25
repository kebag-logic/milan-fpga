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
