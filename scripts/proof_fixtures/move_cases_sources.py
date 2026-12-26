# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Fixture cases of scripts/move_proof.sh about what the netlists are read from: records, sources, images, shapes.

The commits and the record, the reader and its one text rule (vendor pragmas), the lint, the images the gate
binds, and the shapes. Several cases differ only where the claim does not reach (builds without SYNTHESIS, a
check only a simulator runs); they are PROVEN, and their purpose says why.
"""

from __future__ import annotations

from pathlib import Path

from move_fixture_spec import (BOX, OK_BASE, OK_BASE_FILES, OK_CHILD, OK_HEAD, OK_MAP, REG_CHILD, WIRE, Case,
                               child, ok_head, spare_register)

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
                  {"p.sv": PD_BASE}, {"p.sv": pd_head(".W(4)"), "c.sv": pd_child(TWO_PARAMS)},
                  (2, "lint: head: the shape fails the simulator's lint"), ""))
CASES.append(Case("pd_ok", "the same child with every override given is proven",
                  {"p.sv": PD_BASE}, {"p.sv": pd_head(".W(4), .TDM_P(TDM_P)"), "c.sv": pd_child(TWO_PARAMS)},
                  (0, "PROVEN:"), ""))
CASES.append(Case("pd_default", "a child parameter with a default, and the parent passes the same value: the "
                  "netlists are equal", {"p.sv": PD_BASE},
                  {"p.sv": pd_head(".W(4), .TDM_P(TDM_P)"), "c.sv": pd_child(TWO_PARAMS + " = 1'b0")},
                  (0, "PROVEN:"), ""))
CASES.append(Case("pdsplit", "the default, written on its own line, left to apply: every row elaborates the real "
                  "shape, so the default is what the solver compares", {"p.sv": PD_BASE},
                  {"p.sv": pd_head(".W(4)"), "c.sv": pd_child(TWO_PARAMS + "\n      = 1'b0")}, (0, "PROVEN:"), ""))

# ---- module files, records, ports ------------------------------------------------------------------

BOX_AGAIN = """module box(input wire clk, input wire [3:0] i, output wire [3:0] o);
  not n0 (o[0], i[0]);
  not n1 (o[1], i[1]);
  not n2 (o[2], i[2]);
  not n3 (o[3], i[3]);
endmodule
"""
CASES.append(Case("wdir", "two untouched files define the same module: the reader refuses",
                  OK_BASE_FILES | {"box2.sv": BOX_AGAIN}, ok_head() | {"box2.sv": BOX_AGAIN},
                  (2, "elaboration: base:"), OK_MAP))
CASES.append(Case("second_module", "the child's file also defines a module the base defines elsewhere: the reader "
                  "refuses", OK_BASE_FILES, ok_head(kid=OK_CHILD.replace(WIRE, BOX_AGAIN + WIRE)),
                  (2, "elaboration: head:"), OK_MAP))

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
CASES.append(Case("stub", "an untouched instance moves into the child one bit wider; the port reads the low four "
                  "bits, which are equal, but a move adds no state", {"boxw.sv": BOXW, "p.sv": STUB_BASE},
                  {"boxw.sv": BOXW, "p.sv": STUB_HEAD, "c.sv": STUB_CHILD},
                  (2, "state: the head holds 5 bits of registers and memories, the base 4"), "u_box  u_c.u_box\n"))

CASES.append(Case("wrong_instance", "--instance names an untouched instance, not the child's", OK_BASE_FILES,
                  ok_head(), (2, "identity: head: the instances the head adds"), "r  u_box.r\n",
                  args="--instance u_box"))
CASES.append(Case("two_sources", "the head's record adds a second new source", OK_BASE_FILES,
                  ok_head() | {"extra.sv": "module extra(input wire a);\nendmodule\n"},
                  (2, "record: the head's record must add exactly one source"), OK_MAP))
CASES.append(Case("two_changed", "two existing sources change", OK_BASE_FILES,
                  ok_head() | {"box.sv": BOX.replace("4'd1", "4'd2")},
                  (2, "record: a move modifies the parent's file, adds the child's"), OK_MAP))

# ---- what the lint and the reader decide -----------------------------------------------------------

CASES.append(Case("parent_hunks", "the parent gains a wire nothing drives or reads: the lint refuses the new warning",
                  OK_BASE_FILES, ok_head(OK_HEAD.replace("  assign y = s;\n", "  assign y = s;\n  wire spare;\n")),
                  (2, "lint: the head's lint says a net lost its driver or its reader"), OK_MAP))
CASES.append(Case("attribute", "a keep attribute on the new instance line, which cannot change what the circuit "
                  "computes", OK_BASE_FILES, ok_head(OK_HEAD.replace("  c u_c(", "  (* keep *) c u_c(")),
                  (0, "PROVEN:"), OK_MAP))
CASES.append(Case("nettype", "the child does not start with `default_nettype none; the reader carries the directive "
                  "across files as Vivado does, and the netlists are equal", OK_BASE_FILES,
                  ok_head(kid=OK_CHILD.removeprefix("`default_nettype none\n")), (0, "PROVEN:"), OK_MAP))
CASES.append(Case("removed_changed", "a moved line reaches the child with other white space", OK_BASE_FILES,
                  ok_head(kid=OK_CHILD.replace("r <= a ^ b;", "r <= a ^  b;")), (0, "PROVEN:"), OK_MAP))

# Simulation-only code. PROVEN is a claim about builds with SYNTHESIS defined, and never about a check or a
# print a simulator runs, so each case below that differs only there is PROVEN; the cases that change the
# synthesis view, or leave a print or a check in it, are not.
CHECK = """`ifndef SYNTHESIS
  always @(posedge clk) if (r == 4'd15) $fatal(1, "r wrapped");
`endif
"""
SUM = "  assign s = r + 4'd3;\n"
SIM_BASE = OK_BASE.replace(SUM, SUM + CHECK)
SIM_CHILD = OK_CHILD.replace(SUM, SUM + CHECK)
SIM_BASE_FILES = OK_BASE_FILES | {"p.sv": SIM_BASE}
CASES.append(Case("sim_moved", "a simulation-only check moved verbatim with the logic: it differs in no build with "
                  "SYNTHESIS", SIM_BASE_FILES, ok_head(kid=SIM_CHILD),
                  (0, "PROVEN:"), OK_MAP))
CASES.append(Case("sim_commented", "the moved check kept verbatim inside a new block comment, so it never runs in "
                  "simulation: it differs only without SYNTHESIS", SIM_BASE_FILES,
                  ok_head(kid=SIM_CHILD.replace(CHECK, "/*\n" + CHECK + "*/\n")),
                  (0, "PROVEN:"), OK_MAP))
CASES.append(Case("sim_ifdef", "the moved check wrapped in a new `ifdef SYNTHESIS: it differs only without SYNTHESIS",
                  SIM_BASE_FILES, ok_head(kid=SIM_CHILD.replace(CHECK, "`ifdef SYNTHESIS\n" + CHECK + "`endif\n")),
                  (0, "PROVEN:"), OK_MAP))
CASES.append(Case("sim_genoff", "the moved check inside a new generate branch that is never on: it differs only "
                  "without SYNTHESIS",
                  SIM_BASE_FILES,
                  ok_head(kid=SIM_CHILD.replace(CHECK, "  if (1'b0) begin : g_off\n" + CHECK + "  end\n")),
                  (0, "PROVEN:"), OK_MAP))
SIM_ONLY_BOX = "`ifdef SYNTHESIS\n" + SUM + "`else\n  box u_sim(.clk(clk), .i(r), .o(s));\n`endif\n"
CASES.append(Case("sim_behaviour", "in the child the moved sum is synthesis-only and another circuit drives it in "
                  "simulation: outside the claim", OK_BASE_FILES, ok_head(kid=OK_CHILD.replace(SUM, SIM_ONLY_BOX)),
                  (0, "PROVEN:"), OK_MAP))
INSTANCE = "  c u_c(.clk(clk), .rst_n(rst_n), .a(a), .b(b), .s(s));\n"
SIM_ONLY_INSTANCE = "`ifdef SYNTHESIS\n" + INSTANCE + "`else\n  box u_sim(.clk(clk), .i(a), .o(s));\n`endif\n"
CASES.append(Case("sim_parent", "in the parent the instance is synthesis-only and another circuit drives its output "
                  "in simulation: outside the claim", OK_BASE_FILES,
                  ok_head(OK_HEAD.replace(INSTANCE, SIM_ONLY_INSTANCE)),
                  (0, "PROVEN:"), OK_MAP))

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
CASES.append(Case("sim_port", "the moved check reads a top input, which the head ties to 0 through a new child port: "
                  "only a simulator runs the check",
                  OK_BASE_FILES | {"p.sv": CHK_BASE}, ok_head(CHK_HEAD, CHK_CHILD),
                  (0, "PROVEN:"), OK_MAP))
LIMIT_CHECK = PORT_CHECK.replace("chk && r == 4'd15", "r > LIMIT")
LIMIT_BASE = OK_BASE.replace("  logic [3:0] r;\n", "  localparam logic [3:0] LIMIT = 4'd15;\n  logic [3:0] r;\n") \
    .replace(SUM, SUM + LIMIT_CHECK)
LIMIT_HEAD = OK_HEAD.replace("  logic [3:0] s;\n", "  localparam logic [3:0] LIMIT = 4'd15;\n  logic [3:0] s;\n") \
    .replace("  c u_c(", "  c #(.LIMIT(4'd14)) u_c(")
LIMIT_CHILD = OK_CHILD.replace("module c(\n", "module c #(\n  parameter logic [3:0] LIMIT\n) (\n") \
    .replace(SUM, SUM + LIMIT_CHECK)
CASES.append(Case("sim_param", "the moved check compares with a parent constant, which the head passes changed "
                  "through a new child parameter: only a simulator runs the check",
                  OK_BASE_FILES | {"p.sv": LIMIT_BASE},
                  ok_head(LIMIT_HEAD, LIMIT_CHILD), (0, "PROVEN:"), OK_MAP))
PRINT = "  always @(posedge clk) if (r == 4'd15) $display(\"r wrapped\");\n"
CASES.append(Case("sim_print", "a moved print outside any conditional: a print cell in the netlist, which the checks "
                  "refuse",
                  OK_BASE_FILES | {"p.sv": OK_BASE.replace(SUM, SUM + PRINT)},
                  ok_head(kid=OK_CHILD.replace(SUM, SUM + PRINT)),
                  (2, "t:$print"), OK_MAP))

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
                  "gets the rest, so with SYNTHESIS the child's output t has no driver: the lint refuses",
                  {"box.sv": BOX, "p.sv": CTX_BASE}, {"box.sv": BOX, "p.sv": CTX_HEAD, "c.sv": CTX_CHILD},
                  (2, "lint: the head's lint says a net lost its driver or its reader"), OK_MAP))

# A plain line moved out of a conditional the parent keeps: in the head it is live in simulation too.
FROM_BASE = OK_BASE.replace(SUM, "`ifdef SYNTHESIS\n" + SUM + "`endif\n")
FROM_HEAD = OK_HEAD.replace("  logic [3:0] s;\n", "  logic [3:0] s;\n`ifdef SYNTHESIS\n`endif\n")
CASES.append(Case("moved_from_conditional", "a plain line moves out of an `ifdef SYNTHESIS that stays in the parent, "
                  "so only the head drives s in simulation: outside the claim", OK_BASE_FILES | {"p.sv": FROM_BASE},
                  ok_head(FROM_HEAD), (0, "PROVEN:"), OK_MAP))
CASES.append(Case("new_generate", "the moved sum inside a new generate branch that is always on: the same netlist",
                  OK_BASE_FILES,
                  ok_head(kid=OK_CHILD.replace(SUM, "  if (1'b1) begin : g_on\n" + SUM + "  end\n")),
                  (0, "PROVEN:"), OK_MAP))

TRACE = "`ifdef KL_TRACE\n  always @(posedge clk) $display(\"r=%0d\", r);\n`endif\n"
CASES.append(Case("moved_macro", "a moved print under a macro no build defines: not in the netlist, and prints are "
                  "never claimed",
                  OK_BASE_FILES | {"p.sv": OK_BASE.replace(SUM, SUM + TRACE)},
                  ok_head(kid=OK_CHILD.replace(SUM, SUM + TRACE)),
                  (0, "PROVEN:"), OK_MAP))

# The parent's headers: the same on both sides, each closing what it opens. Here one opens an `ifdef
# SYNTHESIS before the moved lines and another closes it after them, so they are synthesis-only in the
# base and live in simulation in the head; the parent's own text holds no conditional.
DECLARE_S = "  logic [3:0] s;\n"
SPAN_BASE = OK_BASE.replace(DECLARE_S, DECLARE_S + "`include \"open.svh\"\n") \
    .replace(SUM, SUM + "`include \"close.svh\"\n")
SPAN_HEAD = OK_HEAD.replace(DECLARE_S, DECLARE_S + "`include \"open.svh\"\n`include \"close.svh\"\n")
SPAN_FILES = {"open.svh": "`ifdef SYNTHESIS\n", "close.svh": "`endif\n"}
SPAN_RECORD = {"base/record.extra": "incdir=@ROOT@/rtl\n", "head/record.extra": "incdir=@ROOT@/rtl\n"}
CASES.append(Case("header_spans", "an `ifdef SYNTHESIS opened by one header the parent includes and closed by "
                  "another, around the moved lines: they differ only without SYNTHESIS",
                  OK_BASE_FILES | SPAN_FILES | {"p.sv": SPAN_BASE},
                  ok_head(SPAN_HEAD) | SPAN_FILES, (0, "PROVEN:"), OK_MAP,
                  extra=SPAN_RECORD))

# Vendor pragmas: a vendor tool that reads the SystemVerilog obeys them, and the proof's readers do not. The
# one text rule refuses the strings in every changed file; an unpaired pair is the reader's own error.
ALWAYS = "  always_ff @(posedge clk or negedge rst_n)\n    if (!rst_n) r <= '0; else r <= a ^ b;\n"


def hidden(off: str, on: str, text: str) -> str:
    """The text between an off and an on comment line."""
    return f"  // {off}\n{text}  // {on}\n"


CASES.append(Case("pragma_off", "new child lines put the moved register between translate_off and translate_on, "
                  "so the bitstream flow would build the head without it", OK_BASE_FILES,
                  ok_head(kid=OK_CHILD.replace(ALWAYS, hidden("synopsys translate_off", "synopsys translate_on",
                                                              ALWAYS))),
                  (2, "holds 'translate_'"), OK_MAP))
CASES.append(Case("pragma_synthesis", "the same with Vivado's own spelling, synthesis translate_off", OK_BASE_FILES,
                  ok_head(kid=OK_CHILD.replace(ALWAYS, hidden("synthesis translate_off", "synthesis translate_on",
                                                              ALWAYS))),
                  (2, "holds 'translate_'"), OK_MAP))
HIDDEN_SUM = hidden("synopsys translate_off", "synopsys translate_on", SUM)
UNHIDDEN_SUM = hidden("synopsys translate_off", "synopsys translate_on",
                      "  // synopsys translate_on\n" + SUM + "  // synopsys translate_off\n")
CASES.append(Case("pragma_moved", "the base hides the sum between a pragma pair; the child moves the pair verbatim "
                  "and adds a closing and an opening line inside it, so the sum is no longer hidden",
                  OK_BASE_FILES | {"p.sv": OK_BASE.replace(SUM, HIDDEN_SUM)},
                  ok_head(kid=OK_CHILD.replace(SUM, UNHIDDEN_SUM)), (2, "holds 'translate_'"), OK_MAP))
# A translate_off left open at the end of one untouched file and closed at the start of another sorted
# after the child's: the switch runs across files in a vendor tool, so in the head it hides the child too.
ACROSS = {"box.sv": BOX + "// synopsys translate_off\n",
          "d.sv": "// synopsys translate_on\nmodule d(input wire a);\nendmodule\n"}
CASES.append(Case("pragma_across", "an untouched file ends in translate_off and a later one starts with translate_on; "
                  "the reader refuses the unpaired directive", OK_BASE_FILES | ACROSS, ok_head() | ACROSS,
                  (2, "elaboration: base:"), OK_MAP))
CASES.append(Case("pragma_comment", "the new instance line ends in a synthesis comment that holds none of the four "
                  "strings and cannot change what the circuit computes", OK_BASE_FILES,
                  ok_head(OK_HEAD.replace(INSTANCE, INSTANCE.replace(";\n", ";  // synthesis syn_noprune\n"))),
                  (0, "PROVEN:"), OK_MAP))

# ---- images ----------------------------------------------------------------------------------------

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
# The fixture gate writes an image a line "// image NAME TEXT" of rtl/p.sv names, as a generator that reads
# the RTL would: so the head's parent, the one file a move may change, changes the head's image.
NEW_IMAGE = "// image rom.hex 2\n"


def rom_case(name: str, purpose: str, rom_path: str, head_image_line: str, expect: tuple[int, str]) -> Case:
    """A move beside an untouched module that reads the given path; the head's parent may change the image."""
    rombox = ROMBOX.replace('"rom.hex"', f'"{rom_path}"')
    return Case(name, purpose, {"rombox.sv": rombox, "p.sv": ROM_BASE},
                {"rombox.sv": rombox, "p.sv": head_image_line + ROM_HEAD, "c.sv": REG_CHILD}, expect, "",
                extra={"base/roms/rom.hex": "1\n", "head/roms/rom.hex": "1\n"})


CASES.append(rom_case("rom_differs", "an untouched module reads a ROM image the head's gate writes differently: the "
                      "instance's netlist changes, so it is flattened, and the memory with contents is refused",
                      "rom.hex", NEW_IMAGE, (2, "t:$meminit")))
CASES.append(rom_case("rom_same", "the same move with the same image is proven", "rom.hex", "", (0, "PROVEN:")))
CASES.append(rom_case("rom_outside", "an image read from outside the checkout lands in the netlist like any other, "
                      "where identity compares it", "/dev/null", "", (0, "PROVEN:")))

# A difference two levels down: the image read by the rombox inside an untouched outer instance. Identity
# compares what Yosys writes for the outer instance with everything below it, so the change unmatches it.
OUTER = """module outer(input wire [3:0] i, output wire [3:0] o);
  rombox u_in(.i(i), .o(o));
endmodule
"""
CASES.append(Case("identity_deep", "the head's gate changes the image of a module two levels below an untouched "
                  "instance: its netlist with everything below it differs, so it is flattened and refused",
                  {"rombox.sv": ROMBOX, "outer.sv": OUTER, "p.sv": ROM_BASE.replace("rombox u_rom", "outer u_rom")},
                  {"rombox.sv": ROMBOX, "outer.sv": OUTER, "c.sv": REG_CHILD,
                   "p.sv": NEW_IMAGE + ROM_HEAD.replace("rombox u_rom", "outer u_rom")},
                  (2, "t:$meminit"), "", extra={"base/roms/rom.hex": "1\n", "head/roms/rom.hex": "1\n"}))

# The images the gate binds on the top, by images.bind: each must be a plain file with contents, and no two
# may read the same contents, or a swap of the two parameters could not be seen.
IMAGE_PARENT = 'module p #(parameter A_HEX = "a.hex", parameter B_HEX = "b.hex")'
BIND = "p A_HEX a.hex\np B_HEX b.hex\n"


def image_case(name: str, purpose: str, roms_list: str, expect: tuple[int, str]) -> Case:
    """The correct move with two image parameters on the top, the images staged by roms_list."""
    base = OK_BASE.replace("module p(", IMAGE_PARENT + " (")
    head = OK_HEAD.replace("module p(", IMAGE_PARENT + " (")
    extra = {f"{side}/{path}": text for side in ("base", "head")
             for path, text in (("roms/one.hex", "1\n"), ("roms/two.hex", "2\n"), ("roms/images.bind", BIND),
                                ("roms.list", roms_list))}
    return Case(name, purpose, OK_BASE_FILES | {"p.sv": base}, ok_head(head), expect, OK_MAP, extra=extra)


STAGE_BIND = "copy images.bind images.bind\n"
CASES.append(image_case("images_ok", "two bound images with different contents are proven",
                        STAGE_BIND + "copy one.hex a.hex\ncopy two.hex b.hex\n", (0, "PROVEN:")))
CASES.append(image_case("images_twins", "two bound images with the same contents, so a swap could not be seen",
                        STAGE_BIND + "copy one.hex a.hex\ncopy one.hex b.hex\n",
                        (2, "two image parameters of p read the same contents")))
CASES.append(image_case("images_link", "a bound image that is a symbolic link",
                        STAGE_BIND + "copy one.hex a.hex\nlink a.hex b.hex\n",
                        (2, "images: the image b.hex of B_HEX is missing, empty or a link")))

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
        ("shape_mismatch", "--header one --param N_P=8", (2, "lint: base: the shape fails the simulator's lint"),
         "a header and a parameter that no build pairs; the design's own guard, an error in the lint"),
        ("shape_header_only", "--header eight", (2, "lint: base: the shape fails the simulator's lint"),
         "the second header at the default parameters"),
        ("param_twice", "--header eight --param N_P=8 --param N_P=8", (2, "--param N_P is given twice"),
         "a parameter given twice: the verdict line must name the shape that was proven")):
    CASES.append(Case(name, purpose, SHAPE_BASE_FILES, SHAPE_HEAD_FILES, expect, "", args=args, extra=SHAPE_EXTRA))

# The head's gate, which a move may modify, selects the header directory eight where the base's selects one.
GATE_SCRIPT = (Path(__file__).resolve().parent / "move" / "gate.sh").read_text()
RECORD_LINE = 'sed "s#@ROOT@#$root#g" "$root/record.extra"'
assert RECORD_LINE in GATE_SCRIPT, "gate.sh no longer prints record.extra as this case expects"
CASES.append(Case("record_header", "the head's gate selects another header directory than the base's; a header "
                  "option must not hide that, because the records are compared before any header is put in",
                  SHAPE_BASE_FILES, SHAPE_HEAD_FILES,
                  (2, "record: the head's record has other include directories"), "", args="--header one",
                  extra=SHAPE_EXTRA,
                  head_gate=GATE_SCRIPT.replace(RECORD_LINE, RECORD_LINE.replace('#g"', '#g; s#/one\\$#/eight#"'))))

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
                  "record's own header, is refused at the record stage", SHAPE_BASE_FILES, SHAPE_HEAD_FILES,
                  (2, "record: the head's record has other include directories"), "",
                  mutant=SHAPE_CHILD.replace("a + 8'(SRC_C)", "a - 8'(SRC_C)"),
                  extra=SHAPE_EXTRA | TABLES | {"head/record.extra": "incdir=@ROOT@/configs/generated/eight\n"}))

# ---- a change that keeps the design: no child, no map; the head reads the base's sources -------------

SAME_COMMENT = OK_BASE.replace("  assign s = r + 4'd3;\n", "  // the sum the box reads\n  assign s = r + 4'd3;\n")
SAME_TRACE = OK_BASE.replace("  assign y = s;\n",
                             "  assign y = s;\n`ifdef FIXTURE_TRACE\n  initial $display(\"r %d\", r);\n`endif\n")
CASES.append(Case("same_comment", "a comment-only change, without a child or a map: the head reads the base's "
                  "sources and the netlists are compared as for a move", OK_BASE_FILES,
                  {"box.sv": BOX, "p.sv": SAME_COMMENT}, (0, "PROVEN:")))
CASES.append(Case("same_code", "the same without a move, but a code character changed: not proven",
                  OK_BASE_FILES, {"box.sv": BOX, "p.sv": OK_BASE.replace("r + 4'd3", "r + 4'd2")},
                  (1, "NOT PROVEN:")))
CASES.append(Case("same_hidden_code", "code under a macro the record does not set changes: no build of this row "
                  "reads it, so the netlists are equal and the proof says so for this row alone; the claim line "
                  "names the record's defines", {"box.sv": BOX, "p.sv": SAME_TRACE},
                  {"box.sv": BOX, "p.sv": SAME_TRACE.replace('"r %d"', '"r = %d"')}, (0, "the record's defines")))
CASES.append(Case("same_unread", "a comment in a file the row does not read: the proof would say nothing about it, "
                  "so it is refused", OK_BASE_FILES, OK_BASE_FILES,
                  (2, "inputs: tb/bench.sv changed, but this row does not read it"),
                  extra={"base/tb/bench.sv": "// a bench\nmodule bench; endmodule\n",
                         "head/tb/bench.sv": "// a bench no top reads\nmodule bench; endmodule\n"}))
CASES.append(Case("same_state", "a change that keeps the design adds a register nobody reads, hidden from the lint",
                  OK_BASE_FILES, {"box.sv": BOX, "p.sv": spare_register(OK_BASE)},
                  (2, "state: the head holds 12 bits of registers and memories, the base 8: a move adds none")))
STATE_RAM = """module p(input wire clk, input wire [3:0] a, input wire [3:0] b, output wire [3:0] y);
  logic [3:0] ram [4];
  always_ff @(posedge clk) ram[b[1:0]] <= a;
  assign y = ram[b[3:2]];
endmodule
"""
CASES.append(Case("same_state_memory", "a change that keeps the design doubles a memory's words, the new ones unused",
                  {"p.sv": STATE_RAM},
                  {"p.sv": STATE_RAM.replace("[4]", "[8]").replace("ram[b", "ram[3'b0 | b")},
                  (2, "state: the head holds 32 bits of registers and memories, the base 16: a move adds none")))
CASES.append(Case("same_added_file", "a change that keeps the design adds no file", OK_BASE_FILES,
                  {"box.sv": BOX, "p.sv": OK_BASE, "x.sv": "module x; endmodule\n"}, (2, "may only modify files")))

# ---- inputs: what the readers take must be committed --------------------------------------------------

K_GUARDED = "`ifndef K_SVH\n`define K_SVH\n`define KA 4'd1\n`define KB 4'd{kb}\n`endif\n"
K_BASE = '`include "k.svh"\n' + OK_BASE.replace("r + 4'd3", "r + `KA")
K_CHILD = '`include "k.svh"\n' + OK_CHILD.replace("r + 4'd3", "r + `KB")
K_TRACKED = {f"{side}/inc/k.svh": K_GUARDED.format(kb=2) for side in ("base", "head")}
K_STALE = K_GUARDED.format(kb=1)
CASES.append(Case("include_order", "the base adds KA (1) and the child KB (2), from the committed inc/k.svh; a stale "
                  "rtl/k.svh that git ignores, with KB 1, sits beside the sources. The simulator takes inc/k.svh, and "
                  "sv-elab, which would take the file beside the including one, reads a copy without it",
                  {"box.sv": BOX, "p.sv": K_BASE}, ok_head(kid=K_CHILD), (1, "NOT PROVEN:"), OK_MAP,
                  extra=K_TRACKED | {"late/rtl/k.svh": K_STALE} | {
                      f"{side}/{name}": text for side in ("base", "head")
                      for name, text in (("record.extra", "incdir=@ROOT@/inc\n"), (".gitignore", "rtl/k.svh\n"))}))
CASES.append(Case("ignored_row_header", "the same sums, and a stale k.svh that git ignores in the row's header "
                  "directory, which comes first: the readers take it, so the dependency list names a file that "
                  "is not committed", {"box.sv": BOX, "p.sv": K_BASE}, ok_head(kid=K_CHILD),
                  (2, "configs/generated/eight/k.svh, which is not committed"), OK_MAP, args="--header eight",
                  extra=K_TRACKED | {f"{side}/{name}": text for side in ("base", "head") for name, text in (
                      ("record.extra", "incdir=@ROOT@/configs/generated/one\nincdir=@ROOT@/inc\n"),
                      (".gitignore", "configs/generated/*/*\n"))} | {"late/configs/generated/eight/k.svh": K_STALE}))
K_LISTED = {f"{side}/record.extra": "incdir=@ROOT@/inc\n" for side in ("base", "head")}
K_TWIN = {f"{side}/rtl/k.svh": K_GUARDED.format(kb=2) for side in ("base", "head")}
CASES.append(Case("twin_header", "two committed headers of one name, inc/k.svh and rtl/k.svh; the head changes KA in "
                  "inc/k.svh, the one the simulator takes and the list names, and not in rtl/k.svh, the one sv-elab "
                  "would take from the checkout", {"box.sv": BOX, "p.sv": K_BASE}, {"box.sv": BOX, "p.sv": K_BASE},
                  (1, "NOT PROVEN:"), extra=K_TRACKED | K_TWIN | K_LISTED | {
                      "head/inc/k.svh": K_GUARDED.format(kb=2).replace("KA 4'd1", "KA 4'd7")}))
K_OUTSIDE = K_BASE.replace('"k.svh"', '"../../outside/k.svh"')
CASES.append(Case("outside_header", "a comment change in a source that includes a header outside both checkouts, which "
                  "another repository tracks", {"box.sv": BOX, "p.sv": K_OUTSIDE},
                  {"box.sv": BOX, "p.sv": K_OUTSIDE.replace("  assign s", "  // the sum\n  assign s")},
                  (2, "k.svh, which is not a plain path inside the checkout"),
                  extra={"outside/k.svh": K_GUARDED.format(kb=2)} | {
                      f"{side}/record.extra": "incdir=@ROOT@/rtl\n" for side in ("base", "head")}))
