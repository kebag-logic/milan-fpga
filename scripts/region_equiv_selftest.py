#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Self-test of scripts/region_equiv.py: a real move is proven, and every planted defect is refused.

The fixture (scripts/proof_fixtures/region_equiv/) is the counter-change
arbiter of hdl/milan/milan_datapath.sv, inline in a small parent (parent.sv)
and moved unchanged into KL_ctr_change_arb (moved.sv), beside an untouched child
read as a black box (fixture_stamp). Each arm writes one variant of the moved
side and runs the tool on it as a user would, in its own process, and requires
both the exit status and the words that say why:

  proven               the move as it is: proven, and the tool's own planted
                       defect refused (exit 0);
  logic                a round-robin step off by one; two inputs swapped in the
                       parent's port map; a black box's reset tied to the clock
                       (exit 1, naming the signals);
  clocks               a moved register on the falling edge; the child clocked
                       by a data input; an asynchronous reset made synchronous
                       (exit 1: the logic alone would prove the first two);
  black boxes          the untouched child's body changed (exit 2), also when
                       it is named as a second or as the only --child (exit 2);
                       its parameter overridden (exit 1); an attributed or
                       escaped-name black box whose body changed (exit 2);
  ports                an output demoted to an internal wire (exit 1);
  name map             an empty map, a partial one, one that renames a port
                       (exit 2);
  refusals             an initialised variable, a memory, a geometry the
                       parent's elaboration guard rejects, an instance of the
                       wrong type (exit 2).

The first trial's lesson is kept as its own arm: the proven move, compared with
no renames at all, is not proven.

The arms that need sv2v and Yosys are SKIPs without them; the record, map and
verdict arms always run.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import proof_name_map  # noqa: E402
import region_equiv  # noqa: E402
import region_structure  # noqa: E402
from proof_selftest import Arms  # noqa: E402

FIXTURES = HERE / "proof_fixtures" / "region_equiv"
TOOL = HERE / "region_equiv.py"

RR_STEP = "pp_ctr_rr_r <= PP_CTR_RR_W_C'(32'(pp_ctr_evt_index_w) + 1);"
WIRING = ".ctr_avb_dirty_w(ctr_avb_dirty_w), .ctr_ckd_dirty_w(ctr_ckd_dirty_w),"
STAMP = "u_stamp (.axis_clk(axis_clk), .axis_resetn(axis_resetn),"
QUEUE = "always_ff @(posedge axis_clk or negedge axis_resetn) begin : pp_ctr_event_queue"
CHILD_CLOCK = "    .axis_clk(axis_clk), .axis_resetn(axis_resetn),\n    .pp_ctr_sin_dirty_w"
RR_DECL = "logic [PP_CTR_RR_W_C-1:0] pp_ctr_rr_r;"
VALID_OUT = "  assign evt_valid_o = pp_ctr_evt_valid_w;"
MEMORY = """  logic [15:0] seen_r [0:3];
  always_ff @(posedge axis_clk) begin : seen_write
    seen_r[pp_ctr_rr_r[1:0]] <= pp_ctr_evt_index_w;
  end : seen_write
  assign evt_valid_o = pp_ctr_evt_valid_w && (seen_r[2'd0] != 16'hffff);"""
STAMP_PORT = "  output wire [15:0]                 evt_index_o,\n  output wire [7:0]                  stamp_o\n);"
STAMP_WIRE = "  output wire [15:0]                 evt_index_o\n);\n  wire [7:0] stamp_o;"


@dataclass(frozen=True)
class Variant:
    """One run of the tool: an edit of moved.sv, the exit it must give and words its output must hold."""

    name: str
    old: str = ""
    new: str = ""
    status: int = 0
    words: tuple[str, ...] = ()
    args: tuple[str, ...] = ()
    map_text: str | None = None
    clock_map: str | None = None
    child: str = "KL_ctr_change_arb"


#: The untouched child's body changed, which only a body comparison sees.
STAMP_BODY = ("stamp_o + STEP;", "stamp_o + STEP + 8'd1;")

VARIANTS = (
    Variant("proven", words=("PROVEN", "planted defect refused")),
    Variant("off-by-one round-robin step", RR_STEP, RR_STEP.replace("+ 1", "+ 2"), 1, ("pp_ctr_rr_r",)),
    Variant("parent wiring swapped", WIRING,
            ".ctr_avb_dirty_w(ctr_ckd_dirty_w), .ctr_ckd_dirty_w(ctr_avb_dirty_w),", 1,
            ("pp_ctr_avb_pend_n", "pp_ctr_ckd_pend_n")),
    Variant("black-box input miswired", STAMP, STAMP.replace("axis_resetn(axis_resetn)", "axis_resetn(axis_clk)"),
            1, ("u_stamp.axis_resetn",)),
    Variant("moved register on the falling edge", QUEUE, QUEUE.replace("posedge axis_clk", "negedge axis_clk"), 1,
            ("CLK_POLARITY 1 -> 0", "pp_ctr_rr_r")),
    Variant("child clocked by a data input", CHILD_CLOCK, CHILD_CLOCK.replace("(axis_clk)", "(ctr_ckd_dirty_w)"), 2,
            ("unsupported: multiple clocks", "ctr_ckd_dirty_w[0]")),
    Variant("child clocked by a data input, under a clock map", CHILD_CLOCK,
            CHILD_CLOCK.replace("(axis_clk)", "(ctr_ckd_dirty_w)"), 1,
            ("clock axis_clk[0] -> ctr_ckd_dirty_w[0]", "pp_ctr_rr_r"),
            clock_map="axis_clk axis_clk\nctr_ckd_dirty_w ctr_ckd_dirty_w\n"),
    Variant("asynchronous reset made synchronous", QUEUE, QUEUE.replace(" or negedge axis_resetn", ""), 1,
            ("type $adff -> $dff", "pp_ctr_rr_r")),
    Variant("black-box body changed", *STAMP_BODY, 2, ("module fixture_stamp",)),
    Variant("black-box body changed, the black box also given as a second --child", *STAMP_BODY, 2,
            ("one move per run: --child is given 2 times",), args=("--child", "fixture_stamp")),
    Variant("black-box body changed, the black box given as the moved child", *STAMP_BODY, 2,
            ("--child fixture_stamp names a module the parent already has",), args=("--instance", "u_stamp"),
            child="fixture_stamp"),
    Variant("black-box parameter overridden", "fixture_stamp u_stamp (", "fixture_stamp #(.STEP(8'd3)) u_stamp (",
            1, ("instance u_stamp", "STEP")),
    Variant("output demoted to a wire", STAMP_PORT, STAMP_WIRE, 1, ("top port stamp_o",)),
    Variant("empty name map", status=2, words=("omits pp_ctr_rr_r",), map_text="# no rows\n"),
    Variant("partial name map", status=2, words=("omits pp_ctr_rr_r",),
            map_text="pp_ctr_rr_n u_ctr_arb.pp_ctr_rr_n\n"),
    Variant("name map renames a port", status=2, words=("evt_valid_o is a top port",),
            map_text="evt_valid_o u_ctr_arb.evt_valid_o\n"),
    Variant("initialised variable refused", RR_DECL, RR_DECL.replace(";", " = '0;"), 2, ("pp_ctr_rr_r",)),
    Variant("memory refused", VALID_OUT, MEMORY, 2, ("E2",)),
    Variant("geometry the guard rejects", status=2, words=("PP_CTR_SIN_N_C above 16",),
            args=("--chparam", "PP_CTR_SIN_N_C=20")),
    Variant("instance of the wrong type", status=2, words=("not a KL_ctr_change_arb",),
            args=("--instance", "u_stamp")),
)


def record(directory: Path, source: Path) -> Path:
    """A one-source `run.sh --emit` record for the fixture parent."""
    path = directory / f"{source.stem}.record"
    path.write_text(f"top=parent\nsrc={source}\n")
    return path


def run_variant(directory: Path, variant: Variant) -> tuple[int, str]:
    """Write one variant of the moved side, run the tool on it; its exit status and output."""
    work = directory / variant.name.replace(" ", "_")
    work.mkdir()
    moved = (FIXTURES / "moved.sv").read_text()
    if variant.old and variant.old not in moved:
        return -1, f"fixture text not found: {variant.old}"
    source = work / "moved.sv"
    source.write_text(moved.replace(variant.old, variant.new, 1) if variant.old else moved)
    argv = [sys.executable, str(TOOL), "--gold", str(record(work, FIXTURES / "parent.sv")),
            "--gate", str(record(work, source)), "--child", variant.child, "--instance", "u_ctr_arb",
            "--work", str(work / "work"), *variant.args]
    return run_tool(argv, work, variant)


def run_tool(argv: list[str], work: Path, variant: Variant | Case) -> tuple[int, str]:
    """Add the variant's reviewed maps to the command, run it; its exit status and output."""
    for option, text, name in (("--map", variant.map_text, "reviewed.map"),
                               ("--clock-map", variant.clock_map, "clocks.map")):
        if text is not None:
            (work / name).write_text(text)
            argv += [option, str(work / name)]
    result = subprocess.run(argv, capture_output=True, text=True, check=False)
    return result.returncode, result.stdout + result.stderr


def trial_arm(arms: Arms, work: Path) -> None:
    """The first trial again: the proven move, with no renames, pairs no moved register, so it is not proven."""
    plain = region_structure.check(region_structure.load(work / "gold.flat.json", "parent", {}),
                                   region_structure.load(work / "gate.flat.json", "parent", {}))
    arms.check("without renames the moved registers have no partner, so the move is not proven",
               any("u_ctr_arb.pp_ctr_rr_r" in finding for finding in plain.findings), "\n".join(plain.findings))


#: A move of logic with no register: the planted defect falls back from a
#: flip-flop's Q to the first inverted cell output inside the child.
COMB_PARENT = """module parent (input logic [3:0] a, input logic [3:0] b, output logic [3:0] y);
  assign y = (a ^ b) + 4'd1;
endmodule
"""
COMB_CHILD = """module comb_child (input logic [3:0] a, input logic [3:0] b, output logic [3:0] y);
  assign y = (a ^ b) + 4'd1;
endmodule
"""
COMB_TOP = """module parent (input logic [3:0] a, input logic [3:0] b, output logic [3:0] y);
  comb_child u_comb (.a(a), .b(b), .y(y));
endmodule
"""
COMB_MOVED = COMB_CHILD + COMB_TOP


def comb_pair(ports: str, parent_body: str, moved_body: str, modules: str = "") -> tuple[str, str]:
    """The combinational move with more ports, the same on both sides, and more logic in each top."""
    head = f"module parent (input logic [3:0] a, input logic [3:0] b, {ports} output logic [3:0] y);\n"
    parent = f"{modules}{head}  assign y = (a ^ b) + 4'd1;\n{parent_body}endmodule\n"
    moved = f"{modules}{COMB_CHILD}{head}  comb_child u_comb (.a(a), .b(b), .y(y));\n{moved_body}endmodule\n"
    return parent, moved


def box_pair(box: str, old: str, new: str, instance: str) -> tuple[str, str]:
    """Both tops instantiate the black box; the candidate's copy of its body has old replaced by new."""
    changed = box.replace(old, new)
    assert changed != box or old == new, old
    return (comb_pair("output logic z,", instance, "", box)[0],
            comb_pair("output logic z,", "", instance, changed)[1])


@dataclass(frozen=True)
class Case:
    """One run of the tool on its own parent and candidate texts, with u_comb as the moved child."""

    name: str
    texts: tuple[str, str]
    status: int
    words: tuple[str, ...]
    map_text: str | None = None
    clock_map: str | None = None


TWO_CLOCKS = comb_pair("output logic q, output logic r, output logic z,",
                       "  always @(posedge a[2]) q <= b[0];\n  always @(posedge a[3]) r <= b[0];\n"
                       "  assign z = q ^ r;\n",
                       "  always @(posedge a[2]) q <= b[0];\n  always @(posedge a[3]) r <= b[0];\n"
                       "  assign z = 1'b0;\n")
INTERNAL_CLOCK = "  logic q, r;\n  always @(posedge a[2]) q <= b[0];\n  always @(posedge a[3]) r <= b[1];\n" \
                 "  assign s = q ^ r;\n"
AND_CHAIN = " & ".join(f"c[{index}]" for index in range(26))
BOX = "module box #(parameter W = 1) (input wire [W-1:0] i, output wire o);\n  assign o = i[W-1];\nendmodule\n"
NARROW_BOX = "module nbox #(parameter W = 8) (input wire [W-1:0] i, output wire o);\n  assign o = i[W-1];\nendmodule\n"
WIDE_BOX = "module wbox #(parameter W = 1) (input wire i, output wire [W-1:0] o);\n  assign o = {W{i}};\nendmodule\n"
ATTRIBUTED_BOX = ('(* keep_hierarchy = "yes" *) module box #(parameter W=1)\n'
                  "  (input wire [W-1:0] i, output wire o);\n  assign o=i[W-1];\nendmodule\n")
ESCAPED_BOX = "module \\box.foo (input wire [3:0] i, output wire o);\n  assign o = i[3];\nendmodule\n"
BOX_USE = "  box #(.W(4)) u (.i(a), .o(z));\n"
ESCAPED_USE = "  \\box.foo  u (.i(a), .o(z));\n"
MAP_CHILD = COMB_CHILD.replace("  assign y = (a ^ b) + 4'd1;\n", "  logic [3:0] old, alt;\n"
                               "  assign old = ~(a ^ b);\n  assign alt = ~old;\n  assign y = alt + 4'd1;\n")
MAP_PARENT = COMB_PARENT.replace("  assign y = (a ^ b) + 4'd1;\n",
                                 "  logic [3:0] old;\n  assign old = a ^ b;\n  assign y = old + 4'd1;\n")

#: Cases that once proved although the hardware changed; each must now be refused or not proven.
#: The unchanged attributed box is the positive control of the two body checks before it.
CASES = (
    Case("two independent clocks", TWO_CLOCKS, 2, ("unsupported: multiple clocks", "a[2]", "a[3]")),
    Case("two independent clocks under a clock map", TWO_CLOCKS, 1, ("NOT PROVEN", "z"),
         clock_map="a[2] a[2]\na[3] a[3]\n"),
    Case("a first edge seen through two registers", comb_pair(
        "output logic q, output logic z,", "  always @(posedge a[2]) q <= 1'b0;\n  always @(posedge a[2]) z <= q;\n",
        "  always @(posedge a[2]) q <= 1'b0;\n  always @(posedge a[2]) z <= 1'b0;\n"), 1, ("NOT PROVEN", "z[0] (D)")),
    Case("a register clocked by another register", comb_pair(
        "output logic s, output logic z,", INTERNAL_CLOCK + "  always @(posedge q) z <= a[1];\n",
        INTERNAL_CLOCK + "  always @(posedge r) z <= a[1];\n"), 2, ("unsupported clock", "register")),
    Case("a clock under 26 AND gates", comb_pair(
        "input logic [25:0] c, output logic z,", f"  wire g = a[0] & {AND_CHAIN};\n  always @(posedge g) z <= a[1];\n",
        f"  wire g = b[0] & {AND_CHAIN};\n  always @(posedge g) z <= a[1];\n"), 2, ("unsupported clock",)),
    Case("a clock alias replaced by a second register", comb_pair(
        "output logic z,", "  logic q, qa;\n  always @(posedge a[2]) q <= b[0];\n  assign qa = q;\n"
        "  always @(posedge qa) z <= a[1];\n",
        "  logic q, qa;\n  always @(posedge a[2]) q <= b[0];\n  always @(posedge a[2]) qa <= b[0];\n"
        "  always @(posedge qa) z <= a[1];\n"), 2, ("unsupported clock",)),
    Case("a high input bit of a widened black box changed", comb_pair(
        "output logic z,", "  box #(.W(4)) u (.i(a), .o(z));\n", "  box #(.W(4)) u (.i(a ^ 4'd8), .o(z));\n", BOX),
        1, ("NOT PROVEN", "u.i[3]")),
    Case("an input bit of a narrowed black box changed", comb_pair(
        "output logic z,", "  nbox #(.W(2)) u (.i(a[1:0]), .o(z));\n",
        "  nbox #(.W(2)) u (.i(a[1:0] ^ 2'd2), .o(z));\n", NARROW_BOX), 1, ("NOT PROVEN", "u.i[1]")),
    Case("a high output bit of a widened black box used differently", comb_pair(
        "output logic z,", "  logic [3:0] w4;\n  wbox #(.W(4)) v (.i(a[0]), .o(w4));\n  assign z = w4[3];\n",
        "  logic [3:0] w4;\n  wbox #(.W(4)) v (.i(a[0]), .o(w4));\n  assign z = ~w4[3];\n", WIDE_BOX),
        1, ("NOT PROVEN", "z")),
    Case("an attributed black box whose body changed",
         box_pair(ATTRIBUTED_BOX, "o=i", "o=~i", BOX_USE), 2, ("module box differs between the two sides",)),
    Case("a black box with an escaped name whose body changed",
         box_pair(ESCAPED_BOX, "o = i", "o = ~i", ESCAPED_USE), 2, ("module box.foo differs between the two sides",)),
    Case("an attributed black box left unchanged",
         box_pair(ATTRIBUTED_BOX, "o=i", "o=i", BOX_USE), 0, ("PROVEN", "planted defect refused")),
    Case("a reviewed map that sends a derived name to another signal",
         (MAP_PARENT, MAP_CHILD + COMB_TOP), 2,
         ("pairs old with u_comb.alt, but the move derives u_comb.old",), map_text="old u_comb.alt\n"),
)


def run_case(directory: Path, case: Case) -> tuple[int, str]:
    """Write one case's two sides and run the tool on them; its exit status and output."""
    work = directory / case.name.replace(" ", "_").replace(",", "")
    work.mkdir()
    for name, text in zip(("parent", "moved"), case.texts):
        (work / f"{name}.sv").write_text(text)
    argv = [sys.executable, str(TOOL), "--gold", str(record(work, work / "parent.sv")),
            "--gate", str(record(work, work / "moved.sv")), "--child", "comb_child", "--instance", "u_comb",
            "--work", str(work / "work")]
    return run_tool(argv, work, case)


def stateless_arm(arms: Arms, scratch: Path) -> None:
    """A combinational move is proven, and its planted defect, on a cell that is not a register, refused."""
    work = scratch / "stateless"
    work.mkdir()
    for name, text in (("parent", COMB_PARENT), ("moved", COMB_MOVED)):
        (work / f"{name}.sv").write_text(text)
    argv = [sys.executable, str(TOOL), "--gold", str(record(work, work / "parent.sv")),
            "--gate", str(record(work, work / "moved.sv")), "--child", "comb_child", "--instance", "u_comb",
            "--work", str(work / "work")]
    result = subprocess.run(argv, capture_output=True, text=True, check=False)
    output = result.stdout + result.stderr
    arms.check("a move with no register is proven, its defect planted on an output of a moved cell",
               result.returncode == 0 and "planted defect refused (output Y[0] of $" in output
               and "u_comb." in output and "unproven y[" in output, f"exit {result.returncode}\n{output}")


def tool_arms(arms: Arms) -> None:
    """Every variant and case through the tool, eight at a time."""
    if not arms.needs("equivalence runs", "sv2v", "yosys"):
        return
    with tempfile.TemporaryDirectory(prefix="region_equiv_selftest.") as scratch:
        with ThreadPoolExecutor(max_workers=8) as pool:
            jobs = [pool.submit(run_variant, Path(scratch), v) for v in VARIANTS]
            jobs += [pool.submit(run_case, Path(scratch), c) for c in CASES]
            results = [job.result() for job in jobs]
        for variant, (status, output) in zip(VARIANTS + CASES, results):
            ok = status == variant.status and all(word in output for word in variant.words)
            arms.check(f"{variant.name}: exit {variant.status}, names {', '.join(variant.words)}", ok,
                       f"exit {status}\n{output}")
        trial_arm(arms, Path(scratch) / "proven" / "work")
        stateless_arm(arms, Path(scratch))


PROVEN_STATUS = "Found 4 $equiv cells in equiv:\n  Of those cells 4 are proven and 0 are unproven.\n"
UNPROVEN_STATUS = ("Found 4 $equiv cells in equiv:\n  Of those cells 3 are proven and 1 are unproven.\n"
                   "  Unproven $equiv $auto$x: {cell}\n")
ASSERT_LOG = "ERROR: Found 1 unproven $equiv cells in 'equiv_status -assert'.\n"


def verdict_arms(arms: Arms) -> None:
    """The verdict reader, on equiv_status texts a run could print."""
    cases = (
        ("all cells proven", 0, PROVEN_STATUS, "", "proven"),
        ("an unproven cell", 1, UNPROVEN_STATUS.format(cell="\\a_gold \\a_gate"), ASSERT_LOG, "not proven"),
        ("a cell in an unknown spelling", 1, UNPROVEN_STATUS.format(cell="{ \\a_gold }"), ASSERT_LOG, "not proven"),
        ("a truncated status", 0, "Found 4 $equiv cells in equiv:\n", "", "inconclusive"),
        ("no cell at all", 0, "Found 0 $equiv cells in equiv:\n  Of those cells 0 are proven and 0 are unproven.\n",
         "", "inconclusive"),
        ("a crash after the status", 1, UNPROVEN_STATUS.format(cell="\\a_gold \\a_gate"), "", "inconclusive"),
        ("a listed cell with a clean exit", 0, UNPROVEN_STATUS.format(cell="\\a_gold \\a_gate"), "",
         "inconclusive"),
    )
    for name, code, status, log, outcome in cases:
        verdict = region_equiv.read_verdict(code, status, log)
        arms.check(f"verdict: {name} is {outcome}", verdict.outcome == outcome, str(verdict))
    odd = region_equiv.read_verdict(1, UNPROVEN_STATUS.format(cell="{ \\a_gold }"), ASSERT_LOG)
    arms.check("verdict: a cell in an unknown spelling is reported whole", odd.unproven == ["{ \\a_gold }"],
               str(odd))
    named = region_equiv.read_verdict(1, UNPROVEN_STATUS.format(cell="\\a_gold [3] \\a_gate [3]"), ASSERT_LOG)
    arms.check("verdict: one bit of a vector is named with its index", named.unproven == ["a[3]"], str(named))


def map_arms(arms: Arms) -> None:
    """The record, the name map and its checks, without any tool."""
    side = region_equiv.parse_record("top=t\ndefine=X\nderived=/a.sv\nsrc=/a.sv\nsrc=/b.sv\n", "gold")
    arms.check("record: derived and src lines merge, duplicates dropped", side.sources == ("/a.sv", "/b.sv"))
    try:
        region_equiv.parse_record("src=/a.sv\n", "gold")
        arms.check("record without top= is refused", False, "accepted")
    except region_equiv.Refused:
        arms.check("record without top= is refused", True)
    rows = proof_name_map.by_prefix({"a_r", "b_w"}, {"u.a_r", "u.c_r", "a_r_x"}, "u")
    arms.check("prefix map pairs only names the parent had", rows == [proof_name_map.Row("a_r", "u.a_r")])
    text = proof_name_map.render(rows, "fixture")
    arms.check("map renders and reads back unchanged", proof_name_map.parse(text) == rows)
    for bad, why in (("a_r\n", "one column"), ("a_r u.a_r\na_r u.b_r\n", "mapped twice"), ("a-r u.a_r\n", "bad name"),
                     ("a_r u.a_r\nb_r u.a_r\n", "one destination twice")):
        try:
            proof_name_map.parse(bad)
            arms.check(f"malformed map refused ({why})", False, "accepted")
        except ValueError:
            arms.check(f"malformed map refused ({why})", True)
    names = proof_name_map.Names({"a_r", "p_o", "x_w"}, {"u.a_r", "u.p_o", "v.x_w"}, {"p_o"}, "u")
    problems = proof_name_map.findings([proof_name_map.Row("p_o", "u.p_o"), proof_name_map.Row("x_w", "v.x_w")],
                                       [proof_name_map.Row("a_r", "u.a_r")], names)
    expected = ("omits a_r", "p_o is a top port", "v.x_w is not inside u")
    arms.check("reviewed map: a dropped row, a port and a name outside the instance are each refused",
               all(any(word in problem for problem in problems) for word in expected), "\n".join(problems))
    unread = region_structure.inventory_refusals("module a;\nendmodule\n", "\n2 modules:\n  a\n  b\n", "gate")
    twice = region_structure.inventory_refusals("module a;\nendmodule\nmodule a;\nendmodule\n", "  a\n", "gate")
    arms.check("module inventory: a module Yosys read but the text reader did not, and one defined twice, "
               "are refused", any("module b is in the design" in r for r in unread)
               and any("module a is defined more than once" in r for r in twice), f"{unread} {twice}")
    try:
        region_equiv.check_kept("module a;\nendmodule\n", ("a", "b"), "gate")
        arms.check("a kept module missing from the sv2v output is refused", False, "accepted")
    except region_equiv.Refused:
        arms.check("a kept module missing from the sv2v output is refused", True)
    located = [f'$display("Error [elaboration] /{tree}/x.sv:{line}:5 - m.g");'
               for tree, line in (("one", 3), ("two", 9))]
    arms.check("module text: only the location of an sv2v message is ignored",
               region_structure.comparable(located[0]) == region_structure.comparable(located[1])
               and region_structure.comparable("x + 1") != region_structure.comparable("x + 2"))


def selftest(require_tools: bool = False) -> int:
    """Run every arm; 0 when all pass."""
    arms = Arms("region_equiv", require_tools)
    map_arms(arms)
    verdict_arms(arms)
    tool_arms(arms)
    return arms.report()


if __name__ == "__main__":
    sys.exit(selftest("--require-tools" in sys.argv[1:]))
