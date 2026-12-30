#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Defects that the bench must catch: each is planted in a copy of the sources, and the limit it names must break.
Then records of a run that the table must refuse.

    mutants.py [--jobs N] [--only NAME ...]    exit 0 when every defect breaks its limit and every record is refused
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
    """A defect: its edits, each a file and the text that another replaces there, and the limit that must break."""
    name: str
    run: tuple[str, ...]
    figure: str
    edits: tuple[tuple[str, str, str], ...]


#: a frame's fields in the microcode: domain and flags with half of the correction, then its other half and 4 octets
FIELDS = '    else:\n        p.emit("BFLD", ra=0, fmt=FMT_Q)\n        p.emit("BFLD", ra=0, fmt=FMT_Q)\n'
FOLLOW_UP_RATE = '(802.1AS-2011 10.2.8.2.1 i), 11.4.4.3.6)\n    p.emit("BFLD", ra=0, fmt=FMT_D)'
ANSWER_FOLLOW_UP = "    e_hdr(p, 0xA, RA, 0x7F, 54)\n"
ANSWER_TO = '    e_ts_fields(p, RTS0)\n    p.emit("RDST", rd=RB, imm=RG_SCR | S_RQCID, fmt=FMT_Q)\n'
DROP = "if (pev_valid_w && (evq_full_w || ann_reject_w))\n        ev_drop_r <= ev_drop_r + 16'd1;"
DEPARTURE = "assign res_ns_w = res_ok_w ? (cap_phc_r - net_ns_w) : 64'd0;"


def corrected(message: int) -> str:
    """FIELDS with 255 ns in the correction of one type of message."""
    return (f'    elif mtype == {message}:\n        p.emit("BFLD", ra=0, fmt=FMT_Q)\n'
            '        p.emit("MOVE", rd=RT, ra=0, imm=255 << 16)\n        p.emit("BFLD", ra=RT, fmt=FMT_D)\n'
            '        p.emit("BFLD", ra=0, fmt=FMT_D)\n' + FIELDS)


def late_arrival(message: int) -> tuple[tuple[str, str, str], ...]:
    """The arrival stamp of one type of message 16 ns late."""
    return ((SHADOW, "        FW_HEAD1: fw_S <= ", f"        FW_HEAD1: begin if (rx_tdata_i[51:48] == 4'd{message}) "
             "ts_arr_r <= ts_arr_r + 64'd16; fw_S <= "),
            (SHADOW, ": ((shed_r | ~accept_w) ? FW_SKIP : FW_BODY);",
             ": ((shed_r | ~accept_w) ? FW_SKIP : FW_BODY); end"))


PLANTS = (
    # ---- the plane's stamps and servo ----
    Plant("ingress-late", figures.SLAVE, "stamp.ingress.most", ((SHADOW,
          "assign ts_arr_corr_w = phc_ns_i - (", "assign ts_arr_corr_w = phc_ns_i + 64'd200 - ("),)),
    Plant("sync-arrival-late", figures.SLAVE, "stamp.arrival.most", late_arrival(0)),
    Plant("answer-arrival-late", figures.SLAVE, "stamp.arrival.most", late_arrival(3)),
    Plant("request-departure-early", figures.SLAVE, "stamp.request.least", ((TXRET, DEPARTURE,
          "assign res_ns_w = res_ok_w ? (cap_phc_r - net_ns_w - (cap_type_r == 4'd2 ? 64'd32 : 64'd0)) : 64'd0;"),)),
    Plant("egress-raw", figures.SLAVE, "stamp.egress.most", ((TXRET, DEPARTURE,
          "assign res_ns_w = res_ok_w ? cap_phc_r : 64'd0;"),)),
    Plant("sync-departure-late", figures.MASTER, "stamp.egress.most", ((TXRET, DEPARTURE,
          "assign res_ns_w = res_ok_w ? (cap_phc_r - net_ns_w + (cap_type_r == 4'd0 ? 64'd16 : 64'd0)) : 64'd0;"),)),
    Plant("rate-lost", figures.SLAVE, "lock", ((SHADOW,
          "else if (adj_we_w) phc_adj_o <= $signed(adj_val_w);", "else phc_adj_o <= phc_adj_o;"),)),
    Plant("step-turned", figures.SLAVE, "lock", ((ENGINE,
          "                phc_step_o    <= st_wdata_w;", "                phc_step_o    <= -st_wdata_w;"),)),
    Plant("gain-doubled", figures.SLAVE, "rate.width", ((UCODE,
          'RUNTIME["gain_m"] = round((1 << 24) * 64 * 8 / clk_hz)',
          'RUNTIME["gain_m"] = 2 * round((1 << 24) * 64 * 8 / clk_hz)'),)),
    Plant("step-in-lock", figures.SLAVE, "clock.steps", ((SUITE + "station.h",
          "if (d.phc_step_o)", "if (d.phc_step_o || bench.now() == 4500 * kMs)"),)),
    # ---- the plane's messages ----
    Plant("answer-late", figures.SLAVE, "turnaround.most", ((SUITE + "bench.h",
          "gmii_.insert(gmii_.end(), wire_.launch_shift, kIdle);",
          "gmii_.insert(gmii_.end(), type_of(frame) == kPdelayResp ? 12 * kMs / kEthPeriod : 0, kIdle);"),)),
    Plant("sync-slow", figures.MASTER, "sync.interval.most", ((UCODE,
          'p.emit("MOVE", rd=RT, ra=0, imm=125)', 'p.emit("MOVE", rd=RT, ra=0, imm=130)'),)),
    Plant("sync-correction", figures.MASTER, "lock", ((UCODE, FIELDS, corrected(0x8)),)),
    Plant("answer-correction", figures.MASTER, "lock", ((UCODE, FIELDS, corrected(0xA)),)),
    Plant("sync-rate", figures.MASTER, "sync.rate_error", ((UCODE, FOLLOW_UP_RATE, FOLLOW_UP_RATE.replace(
          'p.emit("BFLD", ra=0', 'p.emit("MOVE", rd=RT, ra=0, imm=0x7F0000)\n    p.emit("BFLD", ra=RT')),)),
    Plant("correction-ignored", figures.BETTER, "new.lock", ((UCODE,
          'p.emit("ALU", rd=RB, ra=RB, rb=0, cnd=ALU_SAR, imm=16)', 'p.emit("MOVE", rd=RB, ra=0, imm=0)'),)),
    Plant("answer-sequence-zero", figures.SLAVE, "messages.foreign", ((UCODE,
          ANSWER_FOLLOW_UP, ANSWER_FOLLOW_UP.replace("RA", "0")),)),
    Plant("answer-sequence-odd", figures.SLAVE, "messages.missing", ((UCODE,
          ANSWER_FOLLOW_UP, '    p.emit("ALU", rd=RA, ra=RA, rb=0, cnd=ALU_OR, imm=1)\n' + ANSWER_FOLLOW_UP),)),
    Plant("answer-to-another", figures.SLAVE, "messages.foreign", ((UCODE,
          "    e_hdr(p, 0x3, RA, 0x7F, 54)\n" + ANSWER_TO,
          "    e_hdr(p, 0x3, RA, 0x7F, 54)\n" + ANSWER_TO.replace("S_RQCID", "S_CID")),)),
    Plant("answer-twice", figures.SLAVE, "messages.double", ((SUITE + "bench.h",
          "		if (last)\n",
          "		if (last && type_of(leaving_) == kPdelayRespFollowUp)\n			launch(leaving_);\n		if (last)\n"),)),
    Plant("drop-uncounted", figures.FLOOD, "messages.missing", ((ENGINE, DROP, DROP.replace("evq_full_w || ", "")),)),
    # as many drops as lost requests, but every other request is lost without a count and the next one counts twice
    Plant("drop-masked", figures.FLOOD, "messages.missing", ((ENGINE, DROP,
          DROP.replace("16'd1", "(pev_seq_w[0] ? 16'd2 : 16'd0)")),)),
    # ---- what the plane publishes ----
    Plant("tu-short", figures.BETTER, "tu.length", (
          (SUITE + "sim_main.cpp", "s.bench.at(event, [&s] { s.change", "s.bench.at(event + 99 * kMs, [&s] { s.change"),
          (SUITE + "station.h", "bool(d.tu_o)}", "d.tu_o && bench.now() < 6350 * kMs}"))),
    Plant("link-ignored", figures.LINK, "capable.off", ((SUITE + "tb_gptp_ab.sv",
          ".port_enabled_i(link_i & link_est_w)", ".port_enabled_i(1'b1)"),)),
    Plant("capable-in-between", figures.LINK, "capable.off", ((SUITE + "station.h", "bool(d.flags_o >> 2 & 1)",
          "(d.flags_o >> 2 & 1) || (bench.now() > 6200 * kMs && bench.now() < 7000 * kMs)"),)),
    Plant("sync-loss-late", figures.SILENT, "tu.on", ((UCODE, "SYNC_RTO_MS_C = 375 ", "SYNC_RTO_MS_C = 5000 "),)),
    # ---- the control on the peer: its Sync carries a time 300 ppm fast, past the 200 ppm that the plane follows ----
    Plant("peer-off-rate", figures.SLAVE, "lock", ((SUITE + "station.h",
          "gm.clock.at(left), oscillator_.rate()", "gm.clock.at(left) + left / kNs * 300e-6L, oscillator_.rate()"),)),
)

#: What a good record may be changed to, none of which is a record of that run any more.
FORGED: tuple[tuple[str, Callable[[str], str]], ...] = (
    ("empty", lambda record: ""),
    ("one-figure", lambda record: "FIGURE lock 3 s\n"),
    ("other-microcode", lambda record: record.replace(record.split()[2], "0" * 64)),
    ("other-arguments", lambda record: record.replace("seconds=", "seed=2 seconds=", 1)),
    ("no-end", lambda record: record[:record.index("END ")]),
    ("ended-early", lambda record: record.replace("END 0.6", "END 0.5")),
    ("figure-lost", lambda record: "".join(line for line in record.splitlines(True) if "offset.rms" not in line)),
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
    for file, old, new in defect.edits:
        path = tree / file
        text = path.read_text(encoding="utf-8")
        if text.count(old) != 1:
            raise PlantRefused(f"{defect.name}: its place is {text.count(old)} times in {file}")
        path.write_text(text.replace(old, new), encoding="utf-8")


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
    run = list(defect.run)
    got = figures.read(figures.simulate(run, suite), run, suite).figures[defect.figure]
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


def forgeries(report: Callable[[str], None]) -> int:
    """Each forged record in the place of a good one; the number that the table would take."""
    run = ["slave", "seconds=-5.5"]
    good = figures.simulate(run)
    taken = 0
    with mutant_stage.directory("gptp_ab-") as stage:
        path = figures.receipt(Path(stage), run)
        path.write_text(good)
        figures.kept(Path(stage), run)
        for name, forge in FORGED:
            path.write_text(forge(good))
            try:
                figures.kept(Path(stage), run)
                words, taken = "taken", taken + 1
            except SystemExit as refusal:
                words = str(refusal).split(": ", 1)[1]
            report(f"  [{'FAIL' if words == 'taken' else ' ok '}] record {name}: {words}")
    report(f"gptp_ab: {len(FORGED) - taken} of {len(FORGED)} forged records refused")
    return taken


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
    missed = campaign(chosen, arguments.jobs, print)
    if arguments.only is None:
        missed += forgeries(print)
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
