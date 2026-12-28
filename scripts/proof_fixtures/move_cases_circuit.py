# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Fixture cases of scripts/move_proof.sh that the circuit decides: the solver, the preconditions, the map.

Each case plants one difference (or none) between the base's parent and the head's parent plus child.
The text of each purpose is the line the self-test prints and the README's table shows.
"""

from __future__ import annotations

from move_fixture_spec import (BOX, OK_BASE, OK_BASE_FILES, OK_CHILD, OK_HEAD, OK_MAP, REG_CHILD, SPARE_REGISTER, Case,
                               child, ok_head)

CASES: list[Case] = []

# ---- the correct move, its control, and the split of the converted text ------------------------------

CASES.append(Case("ok", "a correct move: a register and its sum into the child; an untouched instance reads the "
                  "child's output", OK_BASE_FILES, ok_head(), (0, "PROVEN:"), OK_MAP))

# An untouched file in the style of third_party/verilog-axis, its `resetall lines around the module.
AX_BOX = "`resetall\n`timescale 1ns / 1ps\n`default_nettype none\n" + BOX + "`resetall\n"
CASES.append(Case("resetall", "an untouched file in the style of the vendored AXI files, `resetall and `timescale "
                  "around its module",
                  {"box.sv": AX_BOX, "p.sv": OK_BASE}, {"box.sv": AX_BOX, "p.sv": OK_HEAD, "c.sv": OK_CHILD},
                  (0, "PROVEN:"), OK_MAP))

CELL_BOX = "`celldefine\n" + BOX + "`endcelldefine\n"
CASES.append(Case("directive", "an untouched module inside `celldefine, which sv-elab reads as an empty black box "
                  "that no identity matched: the black-box count refuses it", {"box.sv": CELL_BOX, "p.sv": OK_BASE},
                  {"box.sv": CELL_BOX, "p.sv": OK_HEAD, "c.sv": OK_CHILD}, (2, "=A:blackbox"), OK_MAP))

CASES.append(Case("ok_control", "the correct move with the author's control: the sum off by one in the mutant",
                  OK_BASE_FILES, ok_head(), (0, "control: the solver refuses the mutant"), OK_MAP,
                  mutant=OK_CHILD.replace("assign s = r + 4'd3;", "assign s = r + 4'd2;")))
CASES.append(Case("control_equivalent", "a mutant the solver proves equal (a reworded comment) fails the control",
                  OK_BASE_FILES, ok_head(), (2, "control: the solver proved the mutant"), OK_MAP,
                  mutant=OK_CHILD.replace("  logic [3:0] r;", "  logic [3:0] r; // the same register")))
CASES.append(Case("control_broken", "a mutant that does not elaborate is a stopped control, never a passed one",
                  OK_BASE_FILES, ok_head(), (2, "control: the run on the mutant stopped"), OK_MAP,
                  mutant=OK_CHILD.replace("assign s = r + 4'd3;", "assign s = r + ;")))
CASES.append(Case("control_two_lines", "a mutant must differ from the child in exactly one line",
                  OK_BASE_FILES, ok_head(), (2, "control: the mutant must differ from the child in exactly one line"),
                  OK_MAP, mutant=OK_CHILD.replace("assign s = r + 4'd3;", "assign s = r + 4'd2;")
                  .replace("r <= a ^ b;", "r <= a | b;")))

# ---- a difference visible only from power-up -------------------------------------------------------

FLAG_BASE = """module p(input wire clk, input wire ev, input wire [3:0] a, output wire [3:0] y);
  localparam logic [3:0] IDLE_C = 4'd0;
  logic seen;
  always_ff @(posedge clk) if (ev) seen <= 1'b1;
  assign y = seen ? a : IDLE_C;
endmodule
"""
FLAG_HEAD = """module p(input wire clk, input wire ev, input wire [3:0] a, output wire [3:0] y);
  localparam logic [3:0] IDLE_C = 4'd0;
  c u_c(.clk(clk), .ev(ev), .a(a), .y(y));
endmodule
"""


def flag_child(idle: str) -> str:
    """The child of the no-reset flag, its idle constant given as a SystemVerilog literal."""
    return child(f"""module c(
  input  wire       clk,
  input  wire       ev,
  input  wire [3:0] a,
  output logic [3:0] y
);
  localparam logic [3:0] IDLE_C = {idle};
  logic seen;
  always_ff @(posedge clk) if (ev) seen <= 1'b1;
  assign y = seen ? a : IDLE_C;
endmodule
""")


CASES.append(Case("h1b", "a no-reset flag; the output differs only before the first event (0 against 7), so only "
                  "induction could prove it; refused on exactly the 3 differing bits",
                  {"p.sv": FLAG_BASE}, {"p.sv": FLAG_HEAD, "c.sv": flag_child("4'd7")}, (1, "3 of"),
                  "seen  u_c.seen\n"))
CASES.append(Case("h1b_ok", "the same move with the child's constant unchanged is proven",
                  {"p.sv": FLAG_BASE}, {"p.sv": FLAG_HEAD, "c.sv": flag_child("4'd0")}, (0, "PROVEN:"),
                  "seen  u_c.seen\n"))

H1BOK_BASE = """module p(input wire clk, input wire ev, input wire [3:0] a, output wire [3:0] y);
  logic seen;
  always_ff @(posedge clk) if (ev) seen <= 1'b1;
  assign y = seen ? a : 4'd0;
endmodule
"""
H1BOK_HEAD = """module p(input wire clk, input wire ev, input wire [3:0] a, output wire [3:0] y);
  logic seen;
  c u_c(.clk(clk), .ev(ev), .seen(seen));
  assign y = seen ? a : 4'd0;
endmodule
"""
H1BOK_CHILD = child("""module c(
  input  wire  clk,
  input  wire  ev,
  output logic seen
);
  always_ff @(posedge clk) if (ev) seen <= 1'b1;
endmodule
""")
CASES.append(Case("h1bok", "a correct move whose child output is a register; proven only with opt_clean after the "
                  "hide line", {"p.sv": H1BOK_BASE}, {"p.sv": H1BOK_HEAD, "c.sv": H1BOK_CHILD}, (0, "PROVEN:"), ""))
CASES.append(Case("h1b_parent", "the parent's own output line changes as well (0 against 7): the solver finds the 3 "
                  "differing bits", {"p.sv": H1BOK_BASE},
                  {"p.sv": H1BOK_HEAD.replace("4'd0;", "4'd7;"), "c.sv": H1BOK_CHILD}, (1, "3 of"), ""))

INV_BASE = """module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  localparam logic [3:0] MASK_C = 4'h0;
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
  assign y = r ^ MASK_C;
endmodule
"""
INV_HEAD = """module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  localparam logic [3:0] MASK_C = 4'h0;
  c u_c(.clk(clk), .a(a), .y(y));
endmodule
"""
INV_CHILD = child("""module c(
  input  wire       clk,
  input  wire [3:0] a,
  output logic [3:0] y
);
  localparam logic [3:0] MASK_C = 4'hf;
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
  assign y = r ^ MASK_C;
endmodule
""")
CASES.append(Case("h1", "the output is the inverted register; not proven", {"p.sv": INV_BASE},
                  {"p.sv": INV_HEAD, "c.sv": INV_CHILD}, (1, "NOT PROVEN:"), "r  u_c.r\n"))

# ---- x and z: an undefined or released value is a difference in either direction -------------------

X_BASE = """module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  logic [3:0] a_m;
  assign a_m = {2'b00, a[1:0]};
  logic [3:0] r;
  always_ff @(posedge clk) r <= a_m;
  assign y = r;
endmodule
"""


def x_head(upper: str) -> str:
    """The parent of the x case, the child's two upper input bits tied to the given literal."""
    return f"""module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  logic [3:0] r;
  c u_c(.clk(clk), .a_m({{{upper}, a[1:0]}}), .r(r));
  assign y = r;
endmodule
"""


X_CHILD = child("""module c(
  input  wire       clk,
  input  wire [3:0] a_m,
  output logic [3:0] r
);
  always_ff @(posedge clk) r <= a_m;
endmodule
""")
CASES.append(Case("h2", "two child input bits tied to x where the base had 0; the solver models x, so they are "
                  "unproven", {"p.sv": X_BASE}, {"p.sv": x_head("2'bxx"), "c.sv": X_CHILD}, (1, "NOT PROVEN:"), ""))
CASES.append(Case("z_input", "the same two bits tied to high impedance, which sv-elab reads as x: unproven like h2",
                  {"p.sv": X_BASE}, {"p.sv": x_head("2'bzz"), "c.sv": X_CHILD}, (1, "NOT PROVEN:"), ""))
CASES.append(Case("z_constant", "the flag's idle output released (4'bzzzz) where the base drives 0: sv-elab makes "
                  "a tri-state buffer, which the preconditions refuse", {"p.sv": FLAG_BASE},
                  {"p.sv": FLAG_HEAD, "c.sv": flag_child("4'bzzzz")}, (2, "t:$tribuf"), "seen  u_c.seen\n"))

Z_IDLE = "  localparam logic [3:0] IDLE = 4'bzzzz;\n"
Z_SUM = ("assign s = r + 4'd3;", "assign s = rst_n ? r + 4'd3 : IDLE;")
Z_BASE = OK_BASE.replace("  logic [3:0] s;\n", Z_IDLE + "  logic [3:0] s;\n").replace(*Z_SUM)
Z_HEAD = OK_HEAD.replace("  logic [3:0] s;\n", Z_IDLE + "  logic [3:0] s;\n")
Z_CHILD = OK_CHILD.replace("  logic [3:0] r;\n", Z_IDLE.replace("zzzz", "0000") + "  logic [3:0] r;\n").replace(*Z_SUM)
CASES.append(Case("z_parent", "the base's parent releases its output in reset and the child drives 0: the base is "
                  "refused as tri-state", OK_BASE_FILES | {"p.sv": Z_BASE}, ok_head(Z_HEAD, Z_CHILD),
                  (2, "netlist, base: ERROR: Assertion failed: selection is not empty: t:$tribuf"), OK_MAP))

X_RESET_BASE = OK_BASE.replace("  logic [3:0] s;\n", "  localparam logic [3:0] IDLE_C = 4'bxxxx;\n  logic [3:0] s;\n"
                               ).replace("r <= '0;", "r <= IDLE_C;")
X_RESET_HEAD = OK_HEAD.replace("  logic [3:0] s;\n", "  localparam logic [3:0] IDLE_C = 4'bxxxx;\n  logic [3:0] s;\n")
X_RESET_CHILD = OK_CHILD.replace("  logic [3:0] r;\n", "  localparam logic [3:0] IDLE_C = 4'b0000;\n  logic [3:0] r;\n"
                                 ).replace("r <= '0;", "r <= IDLE_C;")
CASES.append(Case("x_reset", "the base resets its register to x and the child to 0: proven one way, so the reverse "
                  "solve (the head as the reference) leaves the register unproven",
                  OK_BASE_FILES | {"p.sv": X_RESET_BASE}, ok_head(X_RESET_HEAD, X_RESET_CHILD),
                  (1, "verdict: reverse:"), OK_MAP))

X_OFF_BASE = OK_BASE.replace("  logic [3:0] s;\n", "  localparam logic [3:0] OFF_C = 4'bxxxx;\n  logic [3:0] s;\n"
                             ).replace("assign s = r + 4'd3;", "assign s = rst_n ? r + 4'd3 : OFF_C;")
X_OFF_HEAD = OK_HEAD.replace("  logic [3:0] s;\n", "  localparam logic [3:0] OFF_C = 4'bxxxx;\n  logic [3:0] s;\n")
X_OFF_CHILD = OK_CHILD.replace("  logic [3:0] r;\n", "  localparam logic [3:0] OFF_C = 4'd0;\n  logic [3:0] r;\n"
                               ).replace("assign s = r + 4'd3;", "assign s = rst_n ? r + 4'd3 : OFF_C;")
CASES.append(Case("x_refine", "the base's sum is x in reset and the child's is 0: a refinement synthesis may make, "
                  "but not the same circuit; the reverse solve refuses it",
                  OK_BASE_FILES | {"p.sv": X_OFF_BASE}, ok_head(X_OFF_HEAD, X_OFF_CHILD),
                  (1, "verdict: reverse:"), OK_MAP))

# ---- a second driver, a loop -----------------------------------------------------------------------

DRV_BASE = """module p(input wire clk, input wire [3:0] a, input wire b, output wire [3:0] y);
  logic [3:0] r;
  wire bb;
  assign bb = b;
  always_ff @(posedge clk) r <= a;
  assign y = bb ? r : 4'd0;
endmodule
"""


def drv_head(extra: str) -> str:
    """The parent of the driver cases with one more line after the instance."""
    return f"""module p(input wire clk, input wire [3:0] a, input wire b, output wire [3:0] y);
  logic [3:0] r;
  wire bb;
  assign bb = b;
  c u_c(.clk(clk), .a(a), .r(r));
  {extra}
  assign y = bb ? r : 4'd0;
endmodule
"""


CASES.append(Case("h3", "a constant driven onto the top input b; the simulator's lint already refuses it "
                  "(ASSIGNIN)", {"p.sv": DRV_BASE}, {"p.sv": drv_head("assign b = 1'b1;"), "c.sv": REG_CHILD},
                  (2, "lint: head: the shape fails the simulator's lint"), ""))
CASES.append(Case("h3b", "a second constant driver on an internal net; check -assert refuses",
                  {"p.sv": DRV_BASE}, {"p.sv": drv_head("assign bb = 1'b1;"), "c.sv": REG_CHILD},
                  (2, "check -assert"), ""))

LOOP_BASE = """module p(input wire clk, input wire [3:0] a, input wire b, input wire k, output wire [3:0] y);
  logic [3:0] r;
  logic lk;
  always_ff @(posedge clk) r <= a;
  assign lk = 1'b0;
  assign y = b ? r : (r ^ {4{lk}});
endmodule
"""
LOOP_HEAD = """module p(input wire clk, input wire [3:0] a, input wire b, input wire k, output wire [3:0] y);
  logic [3:0] r;
  logic lk;
  logic lk_c;
  c u_c(.clk(clk), .a(a), .r(r), .lk(lk_c));
  wire l;
  assign l = b ? l : ~l;
  assign lk = (l & k) | lk_c;
  assign y = b ? r : (r ^ {4{lk}});
endmodule
"""
LOOP_CHILD = child("""module c(
  input  wire       clk,
  input  wire [3:0] a,
  output logic [3:0] r,
  output logic      lk
);
  always_ff @(posedge clk) r <= a;
  assign lk = 1'b0;
endmodule
""")
CASES.append(Case("h4", "a combinational loop with no solution exactly where the head differs; check -assert "
                  "refuses", {"p.sv": LOOP_BASE}, {"p.sv": LOOP_HEAD, "c.sv": LOOP_CHILD},
                  (2, "check -assert"), ""))

# ---- unpaired and unused instances -----------------------------------------------------------------

MON = """(* keep *) module mon(input wire clk, input wire [3:0] d);
  (* keep *) reg [3:0] q;
  always @(posedge clk) q <= d;
endmodule
"""
MON_BASE = """module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
  (* keep *) mon u_mon(.clk(clk), .d(r));
  assign y = r;
endmodule
"""
MON_HEAD = """module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  logic [3:0] r;
  c u_c(.clk(clk), .a(a), .r(r));
  mon u_mon2(.clk(clk), .d(~r));
  assign y = r;
endmodule
"""
MON_CHILD = child("""module c(
  input  wire       clk,
  input  wire [3:0] a,
  output logic [3:0] r
);
  always_ff @(posedge clk) r <= a;
  (* keep *) mon u_mon(.clk(clk), .d(r));
endmodule
""")
CASES.append(Case("h5", "the output-less monitor moves into the child and a second one with an inverted input "
                  "appears in the parent, which no port shows: an instance the head adds besides the child is refused",
                  {"mon.sv": MON, "p.sv": MON_BASE}, {"mon.sv": MON, "p.sv": MON_HEAD, "c.sv": MON_CHILD},
                  (2, "identity: head: the instances the head adds"), "u_mon  u_c.u_mon\n"))

#: The same monitor without a register: no state for the tool to count.
MON_STATELESS = """(* keep *) module mon(input wire clk, input wire [3:0] d);
  (* keep *) wire [3:0] n = d ^ {4{clk}};
endmodule
"""
CASES.append(Case("h5_stateless", "h5 with a monitor that holds no state, so the state count says nothing of it",
                  {"mon.sv": MON_STATELESS, "p.sv": MON_BASE},
                  {"mon.sv": MON_STATELESS, "p.sv": MON_HEAD, "c.sv": MON_CHILD},
                  (2, "identity: head: the instances the head adds"), "u_mon  u_c.u_mon\n"))

SYNC = """module sync(input wire clk, input wire d, output reg q);
  always @(posedge clk) q <= d;
endmodule
"""


def unused_case(child_name: str) -> tuple[str, str, str]:
    """Base parent, head parent and child of an untouched instance whose output nothing reads."""
    base = """module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  logic [3:0] r;
  wire unused_q;
  wire d0;
  always_ff @(posedge clk) r <= a;
  assign d0 = r[0];
  sync u_s(.clk(clk), .d(d0), .q(unused_q));
  assign y = r;
endmodule
"""
    head = f"""module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  logic [3:0] r;
  wire unused_q;
  wire d0;
  wire d0_c;
  {child_name} u_c(.clk(clk), .a(a), .r(r), .d0(d0_c));
  assign d0 = ~d0_c;
  sync u_s(.clk(clk), .d(d0), .q(unused_q));
  assign y = r;
endmodule
"""
    kid = child(f"""module {child_name}(
  input  wire       clk,
  input  wire [3:0] a,
  output logic [3:0] r,
  output wire       d0
);
  always_ff @(posedge clk) r <= a;
  assign d0 = r[0];
endmodule
""")
    return base, head, kid


KBASE, KHEAD, KCHILD = unused_case("kchild")
CASES.append(Case("h5c", "an untouched instance whose output nothing reads gets an inverted input; without the "
                  "keep line both copies are cleaned away and it is proven; with it, 1 cell is unproven",
                  {"sync.sv": SYNC, "p.sv": KBASE}, {"sync.sv": SYNC, "p.sv": KHEAD, "kchild.sv": KCHILD},
                  (1, "1 of"), "", args="--child kchild"))
CBASE, CHEAD, CCHILD = unused_case("c")
CASES.append(Case("h5b", "the child is named c and an untouched module sync; only the instance's own module is "
                  "flattened, so sync stays a black box and the fault is still found",
                  {"sync.sv": SYNC, "p.sv": CBASE}, {"sync.sv": SYNC, "p.sv": CHEAD, "c.sv": CCHILD},
                  (1, "1 of"), ""))

MOVED_BASE = """module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  logic [3:0] r;
  wire unused_q;
  wire d0;
  assign d0 = r[0];
  always_ff @(posedge clk) r <= a;
  sync u_s(.clk(clk), .d(d0), .q(unused_q));
  assign y = r;
endmodule
"""
MOVED_HEAD = """module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  logic [3:0] r;
  wire unused_q;
  wire d0;
  assign d0 = r[0];
  c u_c(.clk(clk), .a(a), .d0(~d0), .r(r), .unused_q(unused_q));
  assign y = r;
endmodule
"""
MOVED_CHILD = child("""module c(
  input  wire       clk,
  input  wire [3:0] a,
  input  wire       d0,
  output logic [3:0] r,
  output wire       unused_q
);
  always_ff @(posedge clk) r <= a;
  sync u_s(.clk(clk), .d(d0), .q(unused_q));
endmodule
""")
CASES.append(Case("h5c_moved", "the unused untouched instance moved into the child and renamed back by the map; "
                  "its kept register still finds the inverted input", {"sync.sv": SYNC, "p.sv": MOVED_BASE},
                  {"sync.sv": SYNC, "p.sv": MOVED_HEAD, "c.sv": MOVED_CHILD}, (1, "1 of"), "u_s  u_c.u_s\n"))

# ---- the map ---------------------------------------------------------------------------------------

SWAP_BASE = """module p(input wire clk, input wire [3:0] a, output wire [3:0] y, output wire [3:0] z);
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
  assign y = r; assign z = ~r;
endmodule
"""
SWAP_HEAD = """module p(input wire clk, input wire [3:0] a, output wire [3:0] y, output wire [3:0] z);
  c u_c(.clk(clk), .a(a), .y(z), .z(y));
endmodule
"""
SWAP_CHILD = child("""module c(
  input  wire       clk,
  input  wire [3:0] a,
  output logic [3:0] y,
  output logic [3:0] z
);
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
  assign y = r; assign z = ~r;
endmodule
""")
SWAP_BASE_FILES = {"p.sv": SWAP_BASE}
SWAP_HEAD_FILES = {"p.sv": SWAP_HEAD, "c.sv": SWAP_CHILD}
CASES.append(Case("h6", "the instance swaps two outputs and three map rows would swap them back; a row whose child "
                  "path is not inside the instance is refused", SWAP_BASE_FILES, SWAP_HEAD_FILES,
                  (2, "is not inside u_c"),
                  "tmp_y  y\ny  z\nz  tmp_y\n"))
CASES.append(Case("h6_nomap", "the same swap with an honest map is not proven", SWAP_BASE_FILES, SWAP_HEAD_FILES,
                  (1, "NOT PROVEN:"), "r  u_c.r\n"))

for name, purpose, expect, map_text in (
        ("map_outside", "a map row whose child path is outside the instance", (2, "is not inside u_c"),
         "r  u_box.o\n"),
        ("map_under", "a map row whose parent name is inside the instance", (2, "is inside u_c"), "u_c.q  u_c.r\n"),
        ("map_command", "a map row that carries a second command", (2, "not a name"), "r  u_c.r;delete\n"),
        ("map_columns", "a map row with a third column", (2, "a row is two names"), "r  u_c.r  x\n"),
        ("map_comment", "a map row with a trailing comment, as scripts/proof_name_map.py reads one, is proven",
         (0, "PROVEN:"), "r  u_c.r  # the register\n"),
        ("map_duplicate", "a name twice in the map", (2, "appears twice"), "r  u_c.r\nr  u_c.s\n"),
        ("map_port", "a map row whose parent name is a top port", (2, "map, head"), "y  u_c.r\n"),
        ("map_missing", "a map row whose child path does not exist", (2, "map, head"), "r  u_c.nothing\n"),
        ("map_none", "the correct move without its map: reported, not required to fail", (1, "NOT PROVEN:"), "")):
    CASES.append(Case(name, purpose, OK_BASE_FILES, ok_head(), expect, map_text))

# ---- memories --------------------------------------------------------------------------------------

RAM2_BASE = """module p(input wire clk, input wire we, input wire [1:0] wa, input wire [3:0] wd,
         input wire [1:0] ra, input wire [1:0] rb, output logic [3:0] y, output logic [3:0] z);
  localparam logic [3:0] V0_C = 4'd1;
  logic [3:0] mem [0:3];
  initial begin mem[0] = V0_C; mem[1] = 4'd2; mem[2] = 4'd3; mem[3] = 4'd4; end
  always_ff @(posedge clk) if (we) mem[wa] <= wd;
  assign y = mem[ra];
  assign z = mem[rb];
endmodule
"""
RAM2_HEAD = """module p(input wire clk, input wire we, input wire [1:0] wa, input wire [3:0] wd,
         input wire [1:0] ra, input wire [1:0] rb, output logic [3:0] y, output logic [3:0] z);
  localparam logic [3:0] V0_C = 4'd1;
  c #(.V0_C(4'd9)) u_c(.clk(clk), .we(we), .wa(wa), .wd(wd), .ra(ra), .rb(rb), .y(y), .z(z));
endmodule
"""
RAM2_CHILD = child("""module c #(
  parameter logic [3:0] V0_C
) (
  input  wire       clk,
  input  wire       we,
  input  wire [1:0] wa,
  input  wire [3:0] wd,
  input  wire [1:0] ra,
  input  wire [1:0] rb,
  output logic [3:0] y,
  output logic [3:0] z
);
  logic [3:0] mem [0:3];
  initial begin mem[0] = V0_C; mem[1] = 4'd2; mem[2] = 4'd3; mem[3] = 4'd4; end
  always_ff @(posedge clk) if (we) mem[wa] <= wd;
  assign y = mem[ra];
  assign z = mem[rb];
endmodule
""")
CASES.append(Case("h7", "a two-read-port RAM with initial contents, word 0 from a parameter (1 against 9): a "
                  "memory with contents is refused right after flattening",
                  {"p.sv": RAM2_BASE}, {"p.sv": RAM2_HEAD, "c.sv": RAM2_CHILD}, (2, "t:$meminit"),
                  "mem[0]  u_c.mem[0]\nmem[1]  u_c.mem[1]\nmem[2]  u_c.mem[2]\nmem[3]  u_c.mem[3]\n"))

INIT_BASE = """module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  localparam logic [3:0] V0_C = 4'd1;
  logic [3:0] r = V0_C;
  always_ff @(posedge clk) r <= a;
  assign y = r;
endmodule
"""
INIT_HEAD = """module p(input wire clk, input wire [3:0] a, output wire [3:0] y);
  localparam logic [3:0] V0_C = 4'd1;
  c #(.V0_C(4'd9)) u_c(.clk(clk), .a(a), .y(y));
endmodule
"""
INIT_CHILD = child("""module c #(
  parameter logic [3:0] V0_C
) (
  input  wire       clk,
  input  wire [3:0] a,
  output wire [3:0] y
);
  logic [3:0] r = V0_C;
  always_ff @(posedge clk) r <= a;
  assign y = r;
endmodule
""")
CASES.append(Case("h7_reg", "a register whose declared power-up value comes from a parameter (1 against 9); the "
                  "init line refuses a register with an init value",
                  {"p.sv": INIT_BASE}, {"p.sv": INIT_HEAD, "c.sv": INIT_CHILD}, (2, "a:init"),
                  "r  u_c.r\n"))

RAM1_BASE = """module p(input wire clk, input wire we, input wire [1:0] wa, input wire [3:0] wd,
         input wire [1:0] ra, output logic [3:0] y);
  logic [3:0] mem [0:3];
  always_ff @(posedge clk) if (we) mem[wa] <= wd;
  always_ff @(posedge clk) y <= mem[ra];
endmodule
"""
RAM1_HEAD = """module p(input wire clk, input wire we, input wire [1:0] wa, input wire [3:0] wd,
         input wire [1:0] ra, output logic [3:0] y);
  c u_c(.clk(clk), .we(we), .wa(wa), .wd(wd), .ra(ra), .y(y));
endmodule
"""
RAM1_CHILD = child("""module c(
  input  wire       clk,
  input  wire       we,
  input  wire [1:0] wa,
  input  wire [3:0] wd,
  input  wire [1:0] ra,
  output logic [3:0] y
);
  logic [3:0] mem [0:3];
  always_ff @(posedge clk) if (we) mem[wa] <= wd;
  always_ff @(posedge clk) y <= mem[ra];
endmodule
""")
CASES.append(Case("memory", "a one-port RAM kept as a memory cell moves; the map renames it and the tool sets its "
                  "MEMID", {"p.sv": RAM1_BASE}, {"p.sv": RAM1_HEAD, "c.sv": RAM1_CHILD}, (0, "PROVEN:"),
                  "mem  u_c.mem\n"))
RAM1_INIT = "  initial mem[0] = V0_C;\n"
RAM1_WRITE = "  always_ff @(posedge clk) if (we) mem[wa] <= wd;\n"
CASES.append(Case("memory_init", "the same RAM with an initial word from a parameter (1 against 9): the memory is "
                  "shared by name, so only the check right after flattening sees its contents, and refuses them",
                  {"p.sv": RAM1_BASE.replace(RAM1_WRITE, RAM1_WRITE + RAM1_INIT)
                   .replace("  logic [3:0] mem [0:3];\n",
                            "  localparam logic [3:0] V0_C = 4'd1;\n  logic [3:0] mem [0:3];\n")},
                  {"p.sv": RAM1_HEAD.replace("  c u_c(", "  c #(.V0_C(4'd9)) u_c("),
                   "c.sv": RAM1_CHILD.replace(RAM1_WRITE, RAM1_WRITE + RAM1_INIT)
                   .replace("module c(\n", "module c #(\n  parameter logic [3:0] V0_C\n) (\n")},
                  (2, "t:$meminit"), "mem  u_c.mem\n"))
CASES.append(Case("suffix_paired", "an untouched instance whose name ends in _gate, the suffix Yosys gives a cell it "
                  "cannot pair", {"box.sv": BOX, "p.sv": OK_BASE.replace("u_box", "u_box_gate")},
                  ok_head(OK_HEAD.replace("u_box", "u_box_gate")), (0, "PROVEN:"), OK_MAP))
CASES.append(Case("suffix_unpaired", "the RAM without its map row, under a name that ends in _gate: still seen as "
                  "unpaired", {"p.sv": RAM1_BASE.replace("mem", "mem_gate")},
                  {"p.sv": RAM1_HEAD, "c.sv": RAM1_CHILD.replace("mem", "mem_gate")}, (2, "_gate_gate"),
                  "# the row of mem_gate is missing\n"))
CASES.append(Case("memory_nomap", "the same RAM without its map row: the memory cell is unpaired and named",
                  {"p.sv": RAM1_BASE}, {"p.sv": RAM1_HEAD, "c.sv": RAM1_CHILD}, (2, "pairing, proof"), ""))


def marked(text: str) -> str:
    """The RAM with the attribute pair.ys marks cells with, and a read the output does not depend on."""
    return text.replace("  logic [3:0] mem", "  (* own_suffix = 1 *) logic [3:0] mem").replace(
        "y <= mem[ra];", "y <= wd | (mem[ra] & 4'b0000);")


CASES.append(Case("memory_nomap_marked", "the RAM without its map row, written inverted in the child; the sources set "
                  "the attribute the pairing marks cells with, and no output shows the difference",
                  {"p.sv": marked(RAM1_BASE)},
                  {"p.sv": RAM1_HEAD, "c.sv": marked(RAM1_CHILD).replace("mem[wa] <= wd", "mem[wa] <= ~wd")},
                  (2, "pairing, proof"), ""))
CASES.append(Case("box_state", "the correct move, but an untouched module in the parent's file gains a register "
                  "nobody reads, which the clean-up before the identity check would drop",
                  {"p.sv": OK_BASE + BOX},
                  {"p.sv": OK_HEAD + BOX.replace("endmodule", SPARE_REGISTER.replace("<= a", "<= i") + "endmodule"),
                   "c.sv": OK_CHILD},
                  (2, "state: the head holds 12 bits of registers and memories, the base 8"), OK_MAP))

TABLE_LINES = """  localparam logic [3:0] TBL [0:7] = '{4'd3, 4'd9, 4'd1, 4'd14, 4'd7, 4'd0, 4'd12, 4'd5};
  assign t = TBL[a];
"""
TABLE_BASE = f"""module p(input wire clk, input wire [2:0] a, output logic [3:0] y);
  logic [3:0] t;
{TABLE_LINES}  always_ff @(posedge clk) y <= t;
endmodule
"""
TABLE_HEAD = """module p(input wire clk, input wire [2:0] a, output logic [3:0] y);
  logic [3:0] t;
  c u_c(.a(a), .t(t));
  always_ff @(posedge clk) y <= t;
endmodule
"""
TABLE_CHILD = child(f"""module c(
  input  wire [2:0] a,
  output wire [3:0] t
);
{TABLE_LINES}endmodule
""")
CASES.append(Case("table", "a constant table moves: it stays a mux the solver reads bit by bit, so it is proven; a "
                  "memory pass that made it a ROM would hide it from the solver",
                  {"p.sv": TABLE_BASE}, {"p.sv": TABLE_HEAD, "c.sv": TABLE_CHILD}, (0, "PROVEN:"), ""))

# ---- clocks, assumptions, nothing to compare -------------------------------------------------------

CLK_BASE = """module p(input wire clk, input wire clk_b, input wire [3:0] a, output wire [3:0] y, output wire [3:0] z);
  logic [3:0] r;
  logic [3:0] q;
  always_ff @(posedge clk) r <= a;
  always_ff @(posedge clk_b) q <= a;
  assign y = r;
  assign z = q;
endmodule
"""


def clk_head(clock: str, kept_clock: str) -> str:
    """The parent of the clock cases, the child and the untouched register q on the given clocks."""
    return f"""module p(input wire clk, input wire clk_b, input wire [3:0] a, output wire [3:0] y, output wire [3:0] z);
  logic [3:0] r;
  logic [3:0] q;
  c u_c(.clk({clock}), .a(a), .r(r));
  always_ff @(posedge {kept_clock}) q <= a;
  assign y = r;
  assign z = q;
endmodule
"""


CASES.append(Case("clock", "the child and an untouched register trade clocks: clocks are data, so the difference "
                  "is seen",
                  {"p.sv": CLK_BASE}, {"p.sv": clk_head("clk_b", "clk"), "c.sv": REG_CHILD}, (1, "NOT PROVEN:"), ""))
CASES.append(Case("clock_ok", "the child on its own clock is proven",
                  {"p.sv": CLK_BASE}, {"p.sv": clk_head("clk", "clk_b"), "c.sv": REG_CHILD}, (0, "PROVEN:"), ""))

ASSUME_BASE = """module p(input wire clk, input wire [3:0] a, input wire b, output wire [3:0] y);
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
  assign y = b ? r : 4'd0;
endmodule
"""
ASSUME_HEAD = """module p(input wire clk, input wire [3:0] a, input wire b, output wire [3:0] y);
  c u_c(.clk(clk), .a(a), .b(1'b1), .y(y));
  always @* assume (b);
endmodule
"""
ASSUME_CHILD = child("""module c(
  input  wire       clk,
  input  wire [3:0] a,
  input  wire       b,
  output wire [3:0] y
);
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
  assign y = b ? r : 4'd0;
endmodule
""")
CASES.append(Case("h9", "an immediate assume in the head's parent, which could narrow the proof: sv-elab makes "
                  "it a check cell, which the netlist checks refuse", {"p.sv": ASSUME_BASE},
                  {"p.sv": ASSUME_HEAD, "c.sv": ASSUME_CHILD}, (2, "t:$check"),
                  "r  u_c.r\n"))

NOTHING_BASE = """module p(input wire [3:0] a);
endmodule
"""
NOTHING_HEAD = """module p(input wire [3:0] a);
  c u_c(.a(a));
endmodule
"""
NOTHING_CHILD = child("""module c(
  input  wire [3:0] a
);
endmodule
""")
CASES.append(Case("nothing", "a parent with no output, no state and no net, so nothing to compare: refused, never "
                  "proven",
                  {"p.sv": NOTHING_BASE}, {"p.sv": NOTHING_HEAD, "c.sv": NOTHING_CHILD},
                  (2, "less than the minimum number 1"), ""))

# ---- what the solver does not model: an inout port, a power-up value on a memory's read register -------

INOUT_BOX = BOX.replace("input wire [3:0] i", "inout wire [3:0] i")
INOUT_BASE = OK_BASE.replace("  box u_box(.clk(clk), .i(s), .o(z));\n",
                             "  wire [3:0] s_n;\n  assign s_n = s + 4'd1;\n  box u_box(.clk(clk), .i(s_n), .o(z));\n")
INOUT_HEAD = OK_HEAD.replace("  box u_box(.clk(clk), .i(s), .o(z));\n",
                             "  wire [3:0] s_m;\n  assign s_m = s + 4'd2;\n  box u_box(.clk(clk), .i(s_m), .o(z));\n")
CASES.append(Case("inout_box", "an untouched instance reads its input through an inout port, and the head drives "
                  "it with another sum: the pairing joins an inout and compares nothing there, so an inout port "
                  "anywhere below the top is not proven", {"box.sv": INOUT_BOX, "p.sv": INOUT_BASE},
                  {"box.sv": INOUT_BOX, "p.sv": INOUT_HEAD, "c.sv": OK_CHILD}, (1, "NOT PROVEN: inout ports"),
                  OK_MAP))

RAM1_READ = "  always_ff @(posedge clk) y <= mem[ra];\n"


def ram1_read_init(text: str, value: str) -> str:
    """The one-port RAM with a power-up value on its read register y."""
    return text.replace("output logic [3:0] y", f"output logic [3:0] y = {value}")


CASES.append(Case("memory_read_init", "the one-port RAM with the same power-up value (1) on its read register on "
                  "both sides: memory_dff would fold it into the memory cell, so the check runs right after "
                  "flattening and refuses it",
                  {"p.sv": ram1_read_init(RAM1_BASE, "4'd1")},
                  {"p.sv": RAM1_HEAD, "c.sv": ram1_read_init(RAM1_CHILD, "4'd1")}, (2, "w:* a:init %i"),
                  "mem  u_c.mem\n"))
CASES.append(Case("memory_read_init_differs", "the same with another power-up value in the head (1 against 9): "
                  "refused by the same check, not by an assertion inside Yosys",
                  {"p.sv": ram1_read_init(RAM1_BASE, "4'd1")},
                  {"p.sv": RAM1_HEAD, "c.sv": ram1_read_init(RAM1_CHILD, "4'd9")}, (2, "w:* a:init %i"),
                  "mem  u_c.mem\n"))

# ---- the ports of the top, and a memory with two read ports ------------------------------------------

CASES.append(Case("top_port_added", "the head's parent gains an output port: the pairing matches every port of "
                  "one side to the other's and refuses the new one; a black box's ports are equal by identity",
                  OK_BASE_FILES,
                  ok_head(OK_HEAD.replace("output wire [3:0] z);", "output wire [3:0] z, output wire [3:0] w);")
                          .replace("  assign y = s;\n", "  assign y = s;\n  assign w = s;\n")),
                  (2, "Can't match gate port `w_gate' to a gold port"), OK_MAP))
CASES.append(Case("top_port_dropped", "the head's parent drops its input a and ties a net of that name to b, so r "
                  "takes b ^ b: the pairing joins the net to the base's port and compares nothing there, and only "
                  "the compare of the ports refuses it", OK_BASE_FILES,
                  ok_head(OK_HEAD.replace("input wire [3:0] a, ", "")
                          .replace("  logic [3:0] s;\n", "  logic [3:0] s;\n  wire [3:0] a = b;\n")),
                  (2, "stubs: head: the ports of the top or of a black box differ"), OK_MAP))

RAM2_BASE = """module p(input wire clk, input wire we, input wire [1:0] wa, input wire [3:0] wd, input wire [1:0] ra,
         input wire [1:0] rb, input wire [3:0] a, output logic [3:0] y, output logic [3:0] z, output wire [3:0] w);
  logic [3:0] mem [0:3];
  logic [3:0] r;
  always_ff @(posedge clk) if (we) mem[wa] <= wd;
  always_ff @(posedge clk) y <= mem[ra];
  always_ff @(posedge clk) z <= mem[rb];
  always_ff @(posedge clk) r <= a;
  assign w = r;
endmodule
"""
RAM2_READS = "  always_ff @(posedge clk) y <= mem[ra];\n  always_ff @(posedge clk) z <= mem[rb];\n"
RAM2_HEAD = (RAM2_BASE.replace("  logic [3:0] r;\n", "").replace("  assign w = r;\n", "")
             .replace("  always_ff @(posedge clk) r <= a;\n", "  c u_c(.clk(clk), .a(a), .w(w));\n")
             .replace(RAM2_READS, "".join(reversed(RAM2_READS.splitlines(keepends=True)))))
RAM2_CHILD = child("""module c(
  input  wire       clk,
  input  wire [3:0] a,
  output wire [3:0] w
);
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
  assign w = r;
endmodule
""")
CASES.append(Case("memory_read_order", "a RAM with two read ports stays in the parent, its read lines in the other "
                  "order: the sides number its ports differently, so it becomes registers before the pairing, and "
                  "the move is proven", {"p.sv": RAM2_BASE}, {"p.sv": RAM2_HEAD, "c.sv": RAM2_CHILD},
                  (0, "PROVEN:"), "r  u_c.r\n"))
