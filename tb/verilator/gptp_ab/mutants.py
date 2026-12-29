#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Defects that the bench must catch: each is planted in a copy of the sources, and the limit it names must break.

    mutants.py [--jobs N] [--only NAME ...]    exit 0 when every planted defect breaks its limit
    mutants.py --list

`make mutants` runs `figures.py check` first, so the limits are known to hold on the clean sources.
"""

import argparse
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import figures

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import mutant_stage  # noqa: E402

PLANE = "hdl/ieee8021as/gptp_plane/"
SHADOW = PLANE + "KL_gptp_shadow.sv"
TXRET = PLANE + "KL_gptp_txret.sv"
ENGINE = "gptp-processor/hdl/top/KL_gptp_engine.sv"
UCODE = "gptp-processor/hdl/ucode/gen_gptp_ucode.py"
SUITE = "tb/verilator/gptp_ab/"


@dataclass(frozen=True)
class Plant:
    """A defect: the text it replaces in one file, and the limit (run and figure) that must break."""
    name: str
    file: str
    old: str
    new: str
    run: tuple[str, ...]
    figure: str


PLANTS = (
    Plant("ingress-late", SHADOW, "assign ts_arr_corr_w = phc_ns_i - (",
          "assign ts_arr_corr_w = phc_ns_i + 64'd200 - (", figures.SLAVE, "stamp.ingress.most"),
    Plant("egress-raw", TXRET, "assign res_ns_w = res_ok_w ? (cap_phc_r - net_ns_w) : 64'd0;",
          "assign res_ns_w = res_ok_w ? cap_phc_r : 64'd0;", figures.SLAVE, "stamp.egress.most"),
    Plant("rate-lost", SHADOW, "else if (adj_we_w) phc_adj_o <= $signed(adj_val_w);", "else phc_adj_o <= phc_adj_o;",
          figures.SLAVE, "lock"),
    Plant("step-turned", ENGINE, "                phc_step_o    <= st_wdata_w;",
          "                phc_step_o    <= -st_wdata_w;", figures.SLAVE, "lock"),
    Plant("gain-doubled", UCODE, 'RUNTIME["gain_m"] = round((1 << 24) * 64 * 8 / clk_hz)',
          'RUNTIME["gain_m"] = 2 * round((1 << 24) * 64 * 8 / clk_hz)', figures.SLAVE, "rate.width"),
    Plant("answer-late", SUITE + "bench.h", "gmii_.insert(gmii_.end(), wire_.launch_shift, kIdle);",
          "gmii_.insert(gmii_.end(), type_of(frame) == kPdelayResp ? 12 * kMs / kEthPeriod : 0, kIdle);",
          figures.SLAVE, "turnaround.most"),
    Plant("sync-slow", UCODE, 'p.emit("MOVE", rd=RT, ra=0, imm=125)', 'p.emit("MOVE", rd=RT, ra=0, imm=130)',
          figures.MASTER, "sync.interval.most"),
    Plant("drop-uncounted", ENGINE, "      if (pev_valid_w && (evq_full_w || ann_reject_w))\n        ev_drop_r",
          "      if (pev_valid_w && ann_reject_w)\n        ev_drop_r", figures.FLOOD, "frames.dropped_others"),
    Plant("link-ignored", SUITE + "tb_gptp_ab.sv", ".port_enabled_i(link_i & link_est_w)", ".port_enabled_i(1'b1)",
          figures.LINK, "capable.while_down"),
    # the control on the peer: its Sync carries a time 300 ppm fast, past the 200 ppm that the plane follows
    Plant("peer-off-rate", SUITE + "station.h", "frames_.follow_up(seq, gm, gm.clock.at(left), local_.rate())",
          "frames_.follow_up(seq, gm, gm.clock.at(left) + left / kNs * 300e-6L, local_.rate())", figures.SLAVE, "lock"),
)


class PlantRefused(Exception):
    """The defect cannot be planted: its place is not there once, or no limit judges it."""


def copy_sources(tree: Path) -> None:
    """The files that a build reads, into `tree`, at the places they have in the repository."""
    named = subprocess.run(["make", "-s", "print-inputs"], cwd=HERE, capture_output=True, text=True, check=True)
    gptp = Path(os.environ.get("GPTP_DIR", REPO / "gptp-processor")).resolve()
    axis = Path(os.environ.get("AXIS_DIR", REPO / "third_party/verilog-axis/rtl")).resolve()
    homes = ((gptp, Path("gptp-processor")), (axis, Path("third_party/verilog-axis/rtl")), (REPO, Path()))
    for name in named.stdout.split():
        source = (HERE / name).resolve()
        home, place = next((h, p) for h, p in homes if source.is_relative_to(h))
        target = tree / place / source.relative_to(home)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def plant(tree: Path, defect: Plant) -> None:
    """Put the defect into the copy."""
    path = tree / defect.file
    text = path.read_text(encoding="utf-8")
    if text.count(defect.old) != 1:
        raise PlantRefused(f"{defect.name}: its place is {text.count(defect.old)} times in {defect.file}")
    path.write_text(text.replace(defect.old, defect.new), encoding="utf-8")


def judged_by(defect: Plant) -> figures.Limit:
    """The limit that must break."""
    for limit in figures.LIMITS:
        if (limit.run, limit.figure) == (defect.run, defect.figure):
            return limit
    raise PlantRefused(f"{defect.name}: no limit on {defect.figure} of {' '.join(defect.run)}")


def attempt(tree: Path, defect: Plant, limit: figures.Limit) -> tuple[bool, str]:
    """Build a copy with the defect in `tree` and take the figure: caught or not, and what was seen."""
    copy_sources(tree)
    plant(tree, defect)
    suite = tree / SUITE
    clean = {key: value for key, value in os.environ.items() if key not in ("GPTP_DIR", "AXIS_DIR", "MAKEFLAGS")}
    built = subprocess.run(["make", "obj_dir/Vtb_gptp_ab_sim"], cwd=suite, env=clean, capture_output=True,
                           text=True, check=False)
    if built.returncode:
        return False, "does not build: " + built.stderr.strip()[-400:]
    got = figures.parse(figures.simulate(list(defect.run), suite))[defect.figure]
    return not limit.holds(got), f"{defect.figure} {got.value:g} {got.unit}, limits {limit.low:g} to {limit.high:g}"


def campaign(defects: tuple[Plant, ...], jobs: int, report: Callable[[str], None]) -> int:
    """Every defect in turn; the number that no limit caught."""
    judges = [judged_by(defect) for defect in defects]
    missed = 0
    with mutant_stage.directory("gptp_ab-") as stage, ThreadPoolExecutor(jobs) as pool:
        trees = [Path(stage) / defect.name for defect in defects]
        for defect, (caught, words) in zip(defects, pool.map(attempt, trees, defects, judges)):
            missed += not caught
            report(f"  [{' ok ' if caught else 'FAIL'}] {defect.name}: {words}")
    report(f"gptp_ab: {len(defects) - missed} of {len(defects)} planted defects caught")
    return missed


def main() -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--only", nargs="+", metavar="NAME")
    parser.add_argument("--list", action="store_true")
    arguments = parser.parse_args()
    names = [defect.name for defect in PLANTS]
    if unknown := set(arguments.only or ()) - set(names):
        parser.error(f"no such defect: {', '.join(sorted(unknown))}")
    if arguments.list:
        print("\n".join(names))
        return 0
    chosen = tuple(defect for defect in PLANTS if arguments.only is None or defect.name in arguments.only)
    return 1 if campaign(chosen, arguments.jobs, print) else 0


if __name__ == "__main__":
    sys.exit(main())
