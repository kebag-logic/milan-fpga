# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Fixture cases of scripts/move_proof.sh decided before the solver: records, sources, inputs and shapes.

Records and module files (stages 1 and 2), the source rules (stage 12) that keep a move to plain logic,
refusing the simulation-only code and vendor pragmas the solver cannot see, the other inputs a build reads
(stage 4), and the shapes of the lint (stage 0b).
"""

from __future__ import annotations

from move_fixture_spec import (BOX, OK_BASE, OK_BASE_FILES, OK_CHILD, OK_HEAD, OK_MAP, REG_CHILD, WIRE, Case,
                               child, ok_head)

CASES: list[Case] = []

# ---- parameters ------------------------------------------------------------------------------------

PD_BASE = """module p(input wire [3:0] a, output wire [3:0] y);
  localparam bit TDM_P = 1'b0;
  assign y = TDM_P ? ~a : a;
endmodule
"""


def pd_head(override: str) -> str:
    """The parent of the parameter cases, the child instance with the given overrides."""
    return f"""module p(input wire [3:0] a, output wire [3:0] y);
  localparam bit TDM_P = 1'b0;
  c #({override}) u_c(.a(a), .y(y));
endmodule
"""


def pd_child(header: str) -> str:
    """The child of the parameter cases with the given parameter list."""
    return child(f"""module c #(
{header}
) (
  input  wire [3:0] a,
  output wire [3:0] y
);
  assign y = TDM_P ? ~a : a;
endmodule
""")


TWO_PARAMS = "  parameter int unsigned W,\n  parameter bit TDM_P"
CASES.append(Case("pd", "a child parameter without a default and its override missing; the shape lint refuses",
                  {"p.sv": PD_BASE}, {"p.sv": pd_head(".W(4)"), "c.sv": pd_child(TWO_PARAMS)}, (2, "stage 0b"), ""))
CASES.append(Case("pd_ok", "the same child with every override given is proven",
                  {"p.sv": PD_BASE}, {"p.sv": pd_head(".W(4), .TDM_P(TDM_P)"), "c.sv": pd_child(TWO_PARAMS)},
                  (0, "PROVEN:"), ""))
CASES.append(Case("pd_default", "a child parameter with a default is refused (stage 12)",
                  {"p.sv": PD_BASE},
                  {"p.sv": pd_head(".W(4), .TDM_P(TDM_P)"), "c.sv": pd_child(TWO_PARAMS + " = 1'b0")},
                  (2, "stage 12: a new line of the child holds '='"), ""))
CASES.append(Case("pdsplit", "a parameter default written on its own line is refused too",
                  {"p.sv": PD_BASE}, {"p.sv": pd_head(".W(4)"), "c.sv": pd_child(TWO_PARAMS + "\n      = 1'b0")},
                  (2, "stage 12: a new line of the child holds '='"), ""))

# ---- module files, records, ports ------------------------------------------------------------------

BOX_AGAIN = """module box(input wire clk, input wire [3:0] i, output wire [3:0] o);
  not n0 (o[0], i[0]);
  not n1 (o[1], i[1]);
  not n2 (o[2], i[2]);
  not n3 (o[3], i[3]);
endmodule
"""
CASES.append(Case("wdir", "two untouched files define the same module; the split refuses a module defined twice",
                  OK_BASE_FILES | {"box2.sv": BOX_AGAIN}, ok_head() | {"box2.sv": BOX_AGAIN},
                  (2, "stage 2: base: module box is defined twice"), OK_MAP))
CASES.append(Case("second_module", "the child's file also defines a second module; the source rules refuse it",
                  OK_BASE_FILES, ok_head(kid=OK_CHILD.replace(WIRE, BOX_AGAIN + WIRE)),
                  (2, "stage 12: the child's file must declare one module"), OK_MAP))

BOXW = """module boxw #(parameter int W = 4) (input wire clk, input wire [W-1:0] i, output reg [W-1:0] o);
  always @(posedge clk) o <= i + 1'b1;
endmodule
"""
STUB_BASE = """module p(input wire clk, input wire [3:0] a, output wire [3:0] z);
  localparam int W_C = 4;
  boxw #(.W(W_C)) u_box(.clk(clk), .i(a), .o(z));
endmodule
"""
STUB_HEAD = """module p(input wire clk, input wire [3:0] a, output wire [3:0] z);
  localparam int W_C = 4;
  c #(.W_C(5)) u_c(.clk(clk), .a(a), .z(z));
endmodule
"""
STUB_CHILD = child("""module c #(
  parameter int W_C
) (
  input  wire       clk,
  input  wire [3:0] a,
  output wire [3:0] z
);
  boxw #(.W(W_C)) u_box(.clk(clk), .i(a), .o(z));
endmodule
""")
CASES.append(Case("stub", "an untouched instance moves into the child with another parameter value; its black box "
                  "differs", {"boxw.sv": BOXW, "p.sv": STUB_BASE},
                  {"boxw.sv": BOXW, "p.sv": STUB_HEAD, "c.sv": STUB_CHILD}, (2, "stage 7"), "u_box  u_c.u_box\n"))

CASES.append(Case("wrong_instance", "--instance names an untouched instance, not the child's", OK_BASE_FILES,
                  ok_head(), (2, "stage 3b scope"), "r  u_box.r\n", args="--instance u_box"))
CASES.append(Case("two_sources", "the head's record adds a second new source", OK_BASE_FILES,
                  ok_head() | {"extra.sv": "module extra(input wire a);\nendmodule\n"},
                  (2, "stage 1: the head's record must add exactly one source"), OK_MAP))
CASES.append(Case("two_changed", "two existing sources change", OK_BASE_FILES,
                  ok_head() | {"box.sv": BOX.replace("4'd1", "4'd2")},
                  (2, "stage 1: exactly one source must change"), OK_MAP))

# ---- the source rules ------------------------------------------------------------------------------

CASES.append(Case("parent_hunks", "the parent gains lines in two places", OK_BASE_FILES,
                  ok_head(OK_HEAD.replace("  assign y = s;\n", "  assign y = s;\n  wire spare;\n")),
                  (2, "stage 12: the parent's added lines must sit in one hunk"), OK_MAP))
CASES.append(Case("attribute", "a new line carries an attribute", OK_BASE_FILES,
                  ok_head(OK_HEAD.replace("  c u_c(", "  (* keep *) c u_c(")),
                  (2, "stage 12: a new line of the parent holds an attribute"), OK_MAP))
CASES.append(Case("nettype", "the child does not start with `default_nettype none", OK_BASE_FILES,
                  ok_head(kid=OK_CHILD.removeprefix("`default_nettype none\n")),
                  (2, "stage 12: the child's first line"), OK_MAP))
CASES.append(Case("removed_changed", "a removed line reaches the child changed", OK_BASE_FILES,
                  ok_head(kid=OK_CHILD.replace("r <= a ^ b;", "r <= a ^  b;")),
                  (2, "stage 12: a line removed from the parent is not in the child"), OK_MAP))

# Simulation-only code. The solver reads the synthesis view only, so a move is proven only when the region
# holds none: no directive, no conditional around a moved line, no system task, nothing a simulator alone
# runs. Each case below is refused at stage 12; the first is the plain move of a check, verbatim.
CHECK = """`ifndef SYNTHESIS
  always @(posedge clk) if (r == 4'd15) $fatal(1, "r wrapped");
`endif
"""
SUM = "  assign s = r + 4'd3;\n"
SIM_BASE = OK_BASE.replace(SUM, SUM + CHECK)
SIM_CHILD = OK_CHILD.replace(SUM, SUM + CHECK)
SIM_BASE_FILES = OK_BASE_FILES | {"p.sv": SIM_BASE}
CASES.append(Case("sim_moved", "a simulation-only check moved verbatim with the logic: the solver cannot see it, so "
                  "it is refused", SIM_BASE_FILES, ok_head(kid=SIM_CHILD),
                  (2, "stage 12: a moved line sits inside a conditional"), OK_MAP))
CASES.append(Case("sim_commented", "the moved check kept verbatim inside a new block comment, so it never runs in "
                  "simulation", SIM_BASE_FILES, ok_head(kid=SIM_CHILD.replace(CHECK, "/*\n" + CHECK + "*/\n")),
                  (2, "stage 12:"), OK_MAP))
CASES.append(Case("sim_ifdef", "the moved check wrapped in a new `ifdef SYNTHESIS, so it never runs in simulation",
                  SIM_BASE_FILES, ok_head(kid=SIM_CHILD.replace(CHECK, "`ifdef SYNTHESIS\n" + CHECK + "`endif\n")),
                  (2, "stage 12:"), OK_MAP))
CASES.append(Case("sim_genoff", "the moved check inside a new generate branch that is never on",
                  SIM_BASE_FILES,
                  ok_head(kid=SIM_CHILD.replace(CHECK, "  if (1'b0) begin : g_off\n" + CHECK + "  end\n")),
                  (2, "stage 12: a moved line sits inside a conditional"), OK_MAP))
SIM_ONLY_BOX = "`ifdef SYNTHESIS\n" + SUM + "`else\n  box u_sim(.clk(clk), .i(r), .o(s));\n`endif\n"
CASES.append(Case("sim_behaviour", "in the child the moved sum is synthesis-only and another circuit drives it in "
                  "simulation", OK_BASE_FILES, ok_head(kid=OK_CHILD.replace(SUM, SIM_ONLY_BOX)),
                  (2, "stage 12:"), OK_MAP))
INSTANCE = "  c u_c(.clk(clk), .rst_n(rst_n), .a(a), .b(b), .s(s));\n"
SIM_ONLY_INSTANCE = "`ifdef SYNTHESIS\n" + INSTANCE + "`else\n  box u_sim(.clk(clk), .i(a), .o(s));\n`endif\n"
CASES.append(Case("sim_parent", "in the parent the instance is synthesis-only and another circuit drives its output "
                  "in simulation", OK_BASE_FILES, ok_head(OK_HEAD.replace(INSTANCE, SIM_ONLY_INSTANCE)),
                  (2, "stage 12: a new line of the parent sits inside a conditional"), OK_MAP))

# The moved check reads a value only simulation uses, which the head ties off through a new port or
# parameter: no new line holds a directive or a system task, and the solver cannot see either value.
PORT_CHECK = """`ifndef SYNTHESIS
  always @(posedge clk) if (chk && r == 4'd15) $fatal(1, "r wrapped");
`endif
"""
PORTS = "output wire [3:0] y, output wire [3:0] z);"
CHK_BASE = OK_BASE.replace(PORTS, "input wire chk,\n         " + PORTS).replace(SUM, SUM + PORT_CHECK)
CHK_HEAD = OK_HEAD.replace(PORTS, "input wire chk,\n         " + PORTS).replace(".b(b),", ".b(b), .chk(1'b0),")
CHK_CHILD = OK_CHILD.replace("  input  wire [3:0] b,\n", "  input  wire [3:0] b,\n  input  wire       chk,\n") \
    .replace(SUM, SUM + PORT_CHECK)
CASES.append(Case("sim_port", "the moved check reads a top input, which the head ties to 0 through a new child port",
                  OK_BASE_FILES | {"p.sv": CHK_BASE}, ok_head(CHK_HEAD, CHK_CHILD),
                  (2, "stage 12: a moved line sits inside a conditional"), OK_MAP))
LIMIT_CHECK = PORT_CHECK.replace("chk && r == 4'd15", "r > LIMIT")
LIMIT_BASE = OK_BASE.replace("  logic [3:0] r;\n", "  localparam logic [3:0] LIMIT = 4'd15;\n  logic [3:0] r;\n") \
    .replace(SUM, SUM + LIMIT_CHECK)
LIMIT_HEAD = OK_HEAD.replace("  logic [3:0] s;\n", "  localparam logic [3:0] LIMIT = 4'd15;\n  logic [3:0] s;\n") \
    .replace("  c u_c(", "  c #(.LIMIT(4'd14)) u_c(")
LIMIT_CHILD = OK_CHILD.replace("module c(\n", "module c #(\n  parameter logic [3:0] LIMIT\n) (\n") \
    .replace(SUM, SUM + LIMIT_CHECK)
CASES.append(Case("sim_param", "the moved check compares with a parent constant, which the head passes changed "
                  "through a new child parameter", OK_BASE_FILES | {"p.sv": LIMIT_BASE},
                  ok_head(LIMIT_HEAD, LIMIT_CHILD), (2, "stage 12: a moved line sits inside a conditional"),
                  OK_MAP))
PRINT = "  always @(posedge clk) if (r == 4'd15) $display(\"r wrapped\");\n"
CASES.append(Case("sim_print", "a moved print outside any conditional: a system task only a simulator runs",
                  OK_BASE_FILES | {"p.sv": OK_BASE.replace(SUM, SUM + PRINT)},
                  ok_head(kid=OK_CHILD.replace(SUM, SUM + PRINT)),
                  (2, "stage 12: a moved line holds a system task or function: $display"), OK_MAP))

# The parent keeps the synthesis branch of a conditional and the child gets its simulation branch:
# no new line holds a directive, but an unchanged line of the parent left its conditional.
CTX_PORTS = """module p(input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b,
         output wire [3:0] y, output wire [3:0] z);
  logic [3:0] s;
  logic [3:0] t;
"""
CTX_BASE = CTX_PORTS + """  logic [3:0] r;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a ^ b;
`ifdef SYNTHESIS
  assign t = a + 4'd1;
`else
  assign t = a + 4'd2;
`endif
  assign s = r + 4'd3;
  box u_box(.clk(clk), .i(s), .o(z));
  assign y = s ^ t;
endmodule
"""
CTX_HEAD = CTX_PORTS + """  assign t = a + 4'd1;
  c u_c(.clk(clk), .rst_n(rst_n), .a(a), .b(b), .s(s), .t(t));
  box u_box(.clk(clk), .i(s), .o(z));
  assign y = s ^ t;
endmodule
"""
CTX_CHILD = child("""module c(
  input  wire       clk,
  input  wire       rst_n,
  input  wire [3:0] a,
  input  wire [3:0] b,
  output logic [3:0] s,
  output logic [3:0] t
);
  logic [3:0] r;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) r <= '0; else r <= a ^ b;
`ifdef SYNTHESIS
`else
  assign t = a + 4'd2;
`endif
  assign s = r + 4'd3;
endmodule
""")
CASES.append(Case("sim_context", "the parent keeps a conditional's synthesis line, now unconditional, and the child "
                  "gets the rest; both drive t in simulation", {"box.sv": BOX, "p.sv": CTX_BASE},
                  {"box.sv": BOX, "p.sv": CTX_HEAD, "c.sv": CTX_CHILD},
                  (2, "stage 12: a line removed from the parent is not in the child"), OK_MAP))

# A plain line moved out of a conditional the parent keeps: in the head it is live in simulation too.
FROM_BASE = OK_BASE.replace(SUM, "`ifdef SYNTHESIS\n" + SUM + "`endif\n")
FROM_HEAD = OK_HEAD.replace("  logic [3:0] s;\n", "  logic [3:0] s;\n`ifdef SYNTHESIS\n`endif\n")
CASES.append(Case("moved_from_conditional", "a plain line moves out of an `ifdef SYNTHESIS that stays in the parent, "
                  "so only the head drives s in simulation", OK_BASE_FILES | {"p.sv": FROM_BASE},
                  ok_head(FROM_HEAD), (2, "stage 12: a line removed from the parent is not in the child"), OK_MAP))
CASES.append(Case("new_generate", "the moved sum inside a new generate branch that is always on: a new line may "
                  "declare, connect and instantiate, never open a block", OK_BASE_FILES,
                  ok_head(kid=OK_CHILD.replace(SUM, "  if (1'b1) begin : g_on\n" + SUM + "  end\n")),
                  (2, "stage 12: a new line of the child holds a procedural or generate word"), OK_MAP))

TRACE = "`ifdef KL_TRACE\n  always @(posedge clk) $display(\"r=%0d\", r);\n`endif\n"
CASES.append(Case("moved_macro", "a moved conditional tests a macro other than SYNTHESIS, whose state at the "
                  "child's place in the source order no text rule can check",
                  OK_BASE_FILES | {"p.sv": OK_BASE.replace(SUM, SUM + TRACE)},
                  ok_head(kid=OK_CHILD.replace(SUM, SUM + TRACE)),
                  (2, "stage 12: a moved line sits inside a conditional"), OK_MAP))

# The parent's headers: the same on both sides, each closing what it opens. Here one opens an `ifdef
# SYNTHESIS before the moved lines and another closes it after them, so they are synthesis-only in the
# base and live in simulation in the head; the parent's own text holds no conditional.
DECLARE_S = "  logic [3:0] s;\n"
SPAN_BASE = OK_BASE.replace(DECLARE_S, DECLARE_S + "`include \"open.svh\"\n") \
    .replace(SUM, SUM + "`include \"close.svh\"\n")
SPAN_HEAD = OK_HEAD.replace(DECLARE_S, DECLARE_S + "`include \"open.svh\"\n`include \"close.svh\"\n")
SPAN_FILES = {"open.svh": "`ifdef SYNTHESIS\n", "close.svh": "`endif\n"}
SPAN_RECORD = {"base/record.extra": "incdir=@ROOT@/rtl\n", "head/record.extra": "incdir=@ROOT@/rtl\n"}
CASES.append(Case("header_spans", "a conditional opened by one header the parent includes and closed by another, "
                  "around the moved lines", OK_BASE_FILES | SPAN_FILES | {"p.sv": SPAN_BASE},
                  ok_head(SPAN_HEAD) | SPAN_FILES, (2, "which the parent includes, must close all it opens"), OK_MAP,
                  extra=SPAN_RECORD))

# Vendor pragmas: a vendor tool that reads the SystemVerilog obeys them, and sv2v drops every comment.
ALWAYS = "  always_ff @(posedge clk or negedge rst_n)\n    if (!rst_n) r <= '0; else r <= a ^ b;\n"


def hidden(off: str, on: str, text: str) -> str:
    """The text between an off and an on comment line."""
    return f"  // {off}\n{text}  // {on}\n"


CASES.append(Case("pragma_off", "new child lines put the moved register between translate_off and translate_on, "
                  "so the bitstream flow would build the head without it", OK_BASE_FILES,
                  ok_head(kid=OK_CHILD.replace(ALWAYS, hidden("synopsys translate_off", "synopsys translate_on",
                                                              ALWAYS))),
                  (2, "holds a translate pragma"), OK_MAP))
CASES.append(Case("pragma_synthesis", "the same with Vivado's own spelling, synthesis translate_off", OK_BASE_FILES,
                  ok_head(kid=OK_CHILD.replace(ALWAYS, hidden("synthesis translate_off", "synthesis translate_on",
                                                              ALWAYS))),
                  (2, "holds a translate pragma"), OK_MAP))
HIDDEN_SUM = hidden("synopsys translate_off", "synopsys translate_on", SUM)
UNHIDDEN_SUM = hidden("synopsys translate_off", "synopsys translate_on",
                      "  // synopsys translate_on\n" + SUM + "  // synopsys translate_off\n")
CASES.append(Case("pragma_moved", "the base hides the sum between a pragma pair; the child moves the pair verbatim "
                  "and adds a closing and an opening line inside it, so the sum is no longer hidden",
                  OK_BASE_FILES | {"p.sv": OK_BASE.replace(SUM, HIDDEN_SUM)},
                  ok_head(kid=OK_CHILD.replace(SUM, UNHIDDEN_SUM)), (2, "holds a translate pragma"), OK_MAP))
# A translate_off left open at the end of one untouched file and closed at the start of another sorted
# after the child's: the switch runs across files in a vendor tool, so in the head it hides the child too.
ACROSS = {"box.sv": BOX + "// synopsys translate_off\n",
          "d.sv": "// synopsys translate_on\nmodule d(input wire a);\nendmodule\n"}
CASES.append(Case("pragma_across", "an untouched file ends in translate_off and a later one starts with translate_on; "
                  "in the head the child's file sorts between them", OK_BASE_FILES | ACROSS, ok_head() | ACROSS,
                  (2, "holds a translate pragma"), OK_MAP))
CASES.append(Case("pragma_comment", "the new instance line ends in a synthesis pragma comment", OK_BASE_FILES,
                  ok_head(OK_HEAD.replace(INSTANCE, INSTANCE.replace(";\n", ";  // synthesis syn_noprune\n"))),
                  (2, "holds a vendor pragma"), OK_MAP))

# ---- other inputs ----------------------------------------------------------------------------------

ROMBOX = """module rombox(input wire [3:0] i, output wire [3:0] o);
  reg [3:0] t [0:0];
  initial $readmemh("rom.hex", t);
  assign o = i ^ t[0];
endmodule
"""
ROM_BASE = """module p(input wire clk, input wire [3:0] a, output wire [3:0] y, output wire [3:0] z);
  logic [3:0] r;
  always_ff @(posedge clk) r <= a;
  rombox u_rom(.i(r), .o(z));
  assign y = r;
endmodule
"""
ROM_HEAD = """module p(input wire clk, input wire [3:0] a, output wire [3:0] y, output wire [3:0] z);
  logic [3:0] r;
  c u_c(.clk(clk), .a(a), .r(r));
  rombox u_rom(.i(r), .o(z));
  assign y = r;
endmodule
"""


def rom_case(name: str, purpose: str, rom_path: str, images: tuple[str, str], expect: tuple[int, str]) -> Case:
    """A move beside an untouched module that reads the given path, with the base's and head's images."""
    rombox = ROMBOX.replace('"rom.hex"', f'"{rom_path}"')
    return Case(name, purpose, {"rombox.sv": rombox, "p.sv": ROM_BASE},
                {"rombox.sv": rombox, "p.sv": ROM_HEAD, "c.sv": REG_CHILD}, expect, "",
                extra={"base/roms/rom.hex": images[0], "head/roms/rom.hex": images[1]})


CASES.append(rom_case("rom_differs", "an untouched module reads a ROM image the head's gate generates differently; "
                      "the solver never sees it, the input compare does", "rom.hex", ("1\n", "2\n"),
                      (2, "stage 4: head: rom.hex differs")))
CASES.append(rom_case("rom_alias", "the same changed image read through a path that starts in the module "
                      "directory, modules/../rom.hex: every path is resolved before it is compared",
                      "modules/../rom.hex", ("1\n", "2\n"), (2, "stage 4: head: rom.hex differs")))
CASES.append(rom_case("rom_same", "the same move with the same image is proven", "rom.hex", ("1\n", "1\n"),
                      (0, "PROVEN:")))
CASES.append(rom_case("rom_outside", "an input read from outside the checkout is refused", "/dev/null",
                      ("1\n", "1\n"), (2, "outside its checkout")))

# The images the gate stages, by roms.list (see gate.sh), so no file in the tree has a strange name or is a link.
# Yosys lists a space in a name as "\ ": split at every space, "rom word.hex" would be the two zero images
# "rom\" and "word.hex", which both sides hold, and the changed image would never be compared.
SPACE_ROMS = "copy image.hex rom word.hex\ncopy zero.hex rom\\\ncopy zero.hex word.hex\n"
CASES.append(Case("rom_space", "an untouched module reads a changed image whose name holds a space; two zero "
                  "images named like its halves sit beside it on both sides",
                  {"rombox.sv": ROMBOX.replace('"rom.hex"', '"rom word.hex"'), "p.sv": ROM_BASE},
                  {"rombox.sv": ROMBOX.replace('"rom.hex"', '"rom word.hex"'), "p.sv": ROM_HEAD, "c.sv": REG_CHILD},
                  (2, "stage 4: base: Yosys lists a file name with an escaped character"), "",
                  extra={f"{side}/roms/{name}": text for side, image in (("base", "1\n"), ("head", "2\n"))
                         for name, text in (("image.hex", image), ("zero.hex", "0\n"))}
                  | {"base/roms.list": SPACE_ROMS, "head/roms.list": SPACE_ROMS}))

# Two names linked to two images, the links swapped in the head: the set of files read is the same.
ROMBOX2 = """module rombox(input wire [3:0] i, output wire [3:0] o);
  reg [3:0] t [0:0];
  reg [3:0] u [0:0];
  initial $readmemh("a.hex", t);
  initial $readmemh("b.hex", u);
  assign o = i ^ t[0] ^ (u[0] << 1);
endmodule
"""
LINK_IMAGES = "copy left.hex left.hex\ncopy right.hex right.hex\n"
LINK_EXTRA = {f"{side}/roms/{name}": text for side in ("base", "head")
              for name, text in (("left.hex", "1\n"), ("right.hex", "2\n"))}
CASES.append(Case("rom_links", "an untouched module reads two images through links that the head swaps",
                  {"rombox.sv": ROMBOX2, "p.sv": ROM_BASE}, {"rombox.sv": ROMBOX2, "p.sv": ROM_HEAD, "c.sv": REG_CHILD},
                  (2, "stage 4: base read a.hex through a symbolic link"), "",
                  extra=LINK_EXTRA | {"base/roms.list": LINK_IMAGES + "link left.hex a.hex\nlink right.hex b.hex\n",
                                      "head/roms.list": LINK_IMAGES + "link right.hex a.hex\nlink left.hex b.hex\n"}))

# ---- shapes ----------------------------------------------------------------------------------------

SHAPE_BASE = """module p #(parameter int N_P = 1) (input wire clk, input wire [7:0] a, output wire [7:0] y);
  `include "shape.svh"
  if (SRC_C != N_P) begin : g_shape_guard
    $error("SRC_C=%0d is not N_P (%0d)", SRC_C, N_P);
  end
  logic [7:0] r;
  always_ff @(posedge clk) r <= a + 8'(SRC_C);
  assign y = r;
endmodule
"""
SHAPE_HEAD = """module p #(parameter int N_P = 1) (input wire clk, input wire [7:0] a, output wire [7:0] y);
  `include "shape.svh"
  if (SRC_C != N_P) begin : g_shape_guard
    $error("SRC_C=%0d is not N_P (%0d)", SRC_C, N_P);
  end
  c #(.SRC_C(SRC_C)) u_c(.clk(clk), .a(a), .y(y));
endmodule
"""
SHAPE_CHILD = child("""module c #(
  parameter int SRC_C
) (
  input  wire       clk,
  input  wire [7:0] a,
  output wire [7:0] y
);
  logic [7:0] r;
  always_ff @(posedge clk) r <= a + 8'(SRC_C);
  assign y = r;
endmodule
""")
SHAPE_HEADERS = {f"{side}/configs/generated/{header}/shape.svh": f"localparam int SRC_C = {count};\n"
                 for side in ("base", "head") for header, count in (("one", 1), ("eight", 8))}
SHAPE_EXTRA = SHAPE_HEADERS | {"base/record.extra": "incdir=@ROOT@/configs/generated/one\n",
                               "head/record.extra": "incdir=@ROOT@/configs/generated/one\n"}
SHAPE_BASE_FILES = {"p.sv": SHAPE_BASE}
SHAPE_HEAD_FILES = {"p.sv": SHAPE_HEAD, "c.sv": SHAPE_CHILD}
for name, args, expect, purpose in (
        ("shape_default", "--header one", (0, "PROVEN:"), "the record's own header at the default parameters"),
        ("shape_real", "--header eight --param N_P=8", (0, "PROVEN:"), "a second header with its own parameter"),
        ("shape_mismatch", "--header one --param N_P=8", (2, "stage 0b"),
         "a header and a parameter that no build pairs; the design's own guard, made fatal by the lint"),
        ("shape_header_only", "--header eight", (2, "stage 0b"), "the second header at the default parameters"),
        ("param_twice", "--header eight --param N_P=8 --param N_P=8", (2, "--param N_P is given twice"),
         "a parameter given twice: the verdict line must name the shape that was proven")):
    CASES.append(Case(name, purpose, SHAPE_BASE_FILES, SHAPE_HEAD_FILES, expect, "", args=args, extra=SHAPE_EXTRA))

CASES.append(Case("record_header", "the head's record selects another header directory than the base's; a header "
                  "option must not hide that, because the records are compared before any header is put in",
                  SHAPE_BASE_FILES, SHAPE_HEAD_FILES,
                  (2, "stage 1: the head's record has other include directories"), "", args="--header one",
                  extra=SHAPE_EXTRA | {"head/record.extra": "incdir=@ROOT@/configs/generated/eight\n"}))

TABLES = {
    "table.proven": "# both headers with their own parameter\nshape-one one 600\nshape-eight eight 600 N_P=8\n",
    "table.record": "# the record's own header, as the gate rows use it\nshape-record - 600\n",
    "table.mismatch": "# a row no build makes, then a good one that must not run\n"
                      "shape-one one 600\nshape-bad one 600 N_P=8\nshape-eight eight 600 N_P=8\n",
    "table.nolf": "# the last row has no newline and must still run\nshape-one one 600\nshape-eight eight 600 N_P=8",
    "table.duplicate": "# one row name twice\nshape-one one 600\nshape-one eight 600 N_P=8\n",
    "table.malformed": "# a row without its timeout\nshape-one one\n",
}
CASES.append(Case("shapes", "the driver's fixture: the shape case with a control and its tables "
                  "(move_proof_selftest.sh)", SHAPE_BASE_FILES, SHAPE_HEAD_FILES, (0, "PROVEN:"), "",
                  mutant=SHAPE_CHILD.replace("a + 8'(SRC_C)", "a - 8'(SRC_C)"), extra=SHAPE_EXTRA | TABLES))
CASES.append(Case("shapes_record", "the driver's fixture of a changed record: the gate-style row, which uses the "
                  "record's own header, is refused at stage 1", SHAPE_BASE_FILES, SHAPE_HEAD_FILES,
                  (2, "stage 1: the head's record has other include directories"), "",
                  mutant=SHAPE_CHILD.replace("a + 8'(SRC_C)", "a - 8'(SRC_C)"),
                  extra=SHAPE_EXTRA | TABLES | {"head/record.extra": "incdir=@ROOT@/configs/generated/eight\n"}))
