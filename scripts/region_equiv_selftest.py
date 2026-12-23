#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Self-test of scripts/region_equiv.py: a real move is proven, and every planted defect is refused.

The fixture (scripts/proof_fixtures/region_equiv/) is the counter-change
arbiter of hdl/milan/milan_datapath.sv, inline in a small parent (parent.sv)
and moved unchanged into KL_ctr_change_arb (moved.sv). Each arm writes one
variant of the moved side and runs the tool on it as a user would, in its own
process. The variants:

  proven            the move as it is: proven, and the tool's own planted
                    defect refused (exit 0);
  no name map       the same move with an empty map: NOT PROVEN (exit 1), the
                    lesson of the first trial: a moved register cannot be paired
                    with its old name unless the map renames it;
  off-by-one        the round-robin pointer steps by two: exit 1, naming
                    pp_ctr_rr_r;
  parent wiring     two inputs swapped in the parent's instance port map:
                    exit 1, so the proof covers the wiring, not only the text;
  black-box wiring  the untouched child's reset tied to the clock: exit 1, the
                    inputs of every black box are compared;
  initialiser       a moved register declared with an initial value: refused
                    before any proof (exit 2);
  memory            a memory added to the moved logic: refused, level E2's job
                    (exit 2).

The arms that need sv2v and Yosys are SKIPs without them; the record and
name-map arms always run.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import proof_name_map  # noqa: E402
import region_equiv  # noqa: E402
from proof_selftest import Arms  # noqa: E402

FIXTURES = HERE / "proof_fixtures" / "region_equiv"
TOOL = HERE / "region_equiv.py"

#: The round-robin step after a stream-input event, and the same line planted off by one.
RR_STEP = "pp_ctr_rr_r <= PP_CTR_RR_W_C'(32'(pp_ctr_evt_index_w) + 1);"
RR_STEP_PLANTED = "pp_ctr_rr_r <= PP_CTR_RR_W_C'(32'(pp_ctr_evt_index_w) + 2);"
WIRING = ".ctr_avb_dirty_w(ctr_avb_dirty_w), .ctr_ckd_dirty_w(ctr_ckd_dirty_w),"
WIRING_PLANTED = ".ctr_avb_dirty_w(ctr_ckd_dirty_w), .ctr_ckd_dirty_w(ctr_avb_dirty_w),"
STAMP = "u_stamp (.axis_clk(axis_clk), .axis_resetn(axis_resetn),"
STAMP_PLANTED = "u_stamp (.axis_clk(axis_clk), .axis_resetn(axis_clk),"
RR_DECL = "logic [PP_CTR_RR_W_C-1:0] pp_ctr_rr_r;"
RR_DECL_PLANTED = "logic [PP_CTR_RR_W_C-1:0] pp_ctr_rr_r = '0;"
MEMORY_PLANTED = """  logic [15:0] seen_r [0:3];
  always_ff @(posedge axis_clk) begin : seen_write
    seen_r[pp_ctr_rr_r[1:0]] <= pp_ctr_evt_index_w;
  end : seen_write
  assign evt_valid_o = pp_ctr_evt_valid_w && (seen_r[2'd0] != 16'hffff);"""
VALID_OUT = "  assign evt_valid_o = pp_ctr_evt_valid_w;"

#: Each arm: (name, text to replace in moved.sv, its replacement, expected exit, a word the output must hold).
VARIANTS = (
    ("proven", "", "", 0, "PROVEN"),
    ("no name map", "", "", 1, "NOT PROVEN"),
    ("off-by-one round-robin step", RR_STEP, RR_STEP_PLANTED, 1, "pp_ctr_rr_r"),
    ("parent wiring swapped", WIRING, WIRING_PLANTED, 1, "NOT PROVEN"),
    ("black-box input miswired", STAMP, STAMP_PLANTED, 1, "u_stamp.axis_resetn"),
    ("initialised variable refused", RR_DECL, RR_DECL_PLANTED, 2, "pp_ctr_rr_r"),
    ("memory refused", VALID_OUT, MEMORY_PLANTED, 2, "E2"),
)


def record(directory: Path, source: Path) -> Path:
    """A one-source `run.sh --emit` record for the fixture parent."""
    path = directory / f"{source.stem}.record"
    path.write_text(f"top=parent\nsrc={source}\n")
    return path


def run_variant(directory: Path, variant: tuple[str, str, str, int, str]) -> tuple[int, str]:
    """Write one variant of the moved side, run the tool on it; its exit status and output."""
    name, old, new, _, _ = variant
    work = directory / name.replace(" ", "_")
    work.mkdir()
    moved = (FIXTURES / "moved.sv").read_text()
    if old and old not in moved:
        return -1, f"fixture text not found: {old}"
    source = work / "moved.sv"
    source.write_text(moved.replace(old, new, 1) if old else moved)
    argv = [sys.executable, str(TOOL), "--gold", str(record(work, FIXTURES / "parent.sv")),
            "--gate", str(record(work, source)), "--child", "KL_ctr_change_arb", "--instance", "u_ctr_arb",
            "--work", str(work / "work")]
    if name == "no name map":
        (work / "empty.map").write_text("# no rows\n")
        argv += ["--map", str(work / "empty.map")]
    result = subprocess.run(argv, capture_output=True, text=True, check=False)
    return result.returncode, result.stdout + result.stderr


def tool_arms(arms: Arms) -> None:
    """Every variant through the tool, four at a time."""
    if not arms.needs("equivalence runs", "sv2v", "yosys"):
        return
    with tempfile.TemporaryDirectory(prefix="region_equiv_selftest.") as scratch:
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda v: run_variant(Path(scratch), v), VARIANTS))
    for (name, _, _, expected, word), (status, output) in zip(VARIANTS, results):
        ok = status == expected and word in output
        arms.check(f"{name}: exit {expected}, names {word}", ok, f"exit {status}\n{output}")


def parse_arms(arms: Arms) -> None:
    """The record and the name map, without any tool."""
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
    for bad, why in (("a_r\n", "one column"), ("a_r u.a_r\na_r u.b_r\n", "mapped twice"), ("a-r u.a_r\n", "bad name")):
        try:
            proof_name_map.parse(bad)
            arms.check(f"malformed map refused ({why})", False, "accepted")
        except ValueError:
            arms.check(f"malformed map refused ({why})", True)
    try:
        region_equiv.kept_text("module a;\nendmodule\n", ("a", "b"), "gate")
        arms.check("a kept module missing from the sv2v output is refused", False, "accepted")
    except region_equiv.Refused:
        arms.check("a kept module missing from the sv2v output is refused", True)


def selftest(require_tools: bool = False) -> int:
    """Run every arm; 0 when all pass."""
    arms = Arms("region_equiv", require_tools)
    parse_arms(arms)
    tool_arms(arms)
    return arms.report()


if __name__ == "__main__":
    sys.exit(selftest("--require-tools" in sys.argv[1:]))
