# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""What a fixture case of scripts/move_proof.sh is, and the texts many cases share.

A case is two small checkouts (base and head), a name map, an optional control (the author's mutant
of the child) and what the tool must answer: an exit status and a text its output contains.
make_move_fixtures.py writes every case of move_cases_circuit.py, move_cases_generate.py, move_cases_identity.py,
move_cases_shapes.py, move_cases_sources.py and move_cases_reviews.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field

NONE = "`default_nettype none\n"
WIRE = "`default_nettype wire\n"

#: The files of a checkout that are a child module: every other file the writer wraps in NONE and WIRE.
CHILD_FILES = ("c.sv", "kchild.sv")


@dataclass(frozen=True)
class Case:
    """One fixture: two checkouts under rtl/, what the tool must answer, and the extras it reads."""

    name: str
    purpose: str
    base: dict[str, str]
    head: dict[str, str]
    expect: tuple[int, str]
    map_text: str | None = None
    mutant: str | None = None
    args: str = ""
    extra: dict[str, str] = field(default_factory=dict)
    #: True when the files are written as given, a reviewer's case: no `default_nettype lines are added.
    raw: bool = False
    #: The head's own gate script, for a case whose move changes the record in the gate, as a move may.
    head_gate: str | None = None


def child(text: str) -> str:
    """A child file as the tree writes one: `default_nettype none first, wire last."""
    return NONE + text + WIRE


# ---- an untouched module and the correct move most cases change one thing of -----------------------

BOX = """module box(input wire clk, input wire [3:0] i, output reg [3:0] o);
  always @(posedge clk) o <= i + 4'd1;
endmodule
"""

OK_BASE = """module p(input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b,
         output wire [3:0] y, output wire [3:0] z);
  logic [3:0] r;
  logic [3:0] s;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a ^ b;
  assign s = r + 4'd3;
  box u_box(.clk(clk), .i(s), .o(z));
  assign y = s;
endmodule
"""
OK_HEAD = """module p(input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b,
         output wire [3:0] y, output wire [3:0] z);
  logic [3:0] s;
  c u_c(.clk(clk), .rst_n(rst_n), .a(a), .b(b), .s(s));
  box u_box(.clk(clk), .i(s), .o(z));
  assign y = s;
endmodule
"""
OK_CHILD = child("""module c(
  input  wire       clk,
  input  wire       rst_n,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output logic [3:0] s
);
  logic [3:0] r;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a ^ b;
  assign s = r + 4'd3;
endmodule
""")
OK_MAP = "# the move of p's register r into u_c\nr  u_c.r\n"
OK_BASE_FILES = {"box.sv": BOX, "p.sv": OK_BASE}


def ok_head(parent: str = OK_HEAD, kid: str = OK_CHILD) -> dict[str, str]:
    """The head checkout of the correct move, with the parent or the child replaced."""
    return {"box.sv": BOX, "p.sv": parent, "c.sv": kid}


#: A register nothing reads, which a comment hides from the lint.
SPARE_REGISTER = """  /* verilator lint_off UNUSEDSIGNAL */
  logic [3:0] spare;
  always_ff @(posedge clk) spare <= a;
  /* verilator lint_on UNUSEDSIGNAL */
"""


def spare_register(parent: str) -> str:
    """The parent with one more register, which nothing reads."""
    return parent.replace("  assign y", SPARE_REGISTER + "  assign y")


# ---- a child with one register and nothing else ------------------------------------------------------

REG_CHILD = child("""module c(
  input  wire       clk,
  input  wire [3:0] a,
  output logic [3:0] r
);
  always_ff @(posedge clk) r <= a;
endmodule
""")
