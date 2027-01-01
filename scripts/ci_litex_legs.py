#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Run the standalone LiteX simulations in measured legs and judge their union (#737).

``scripts/run_litex_sims.sh`` owns the pinned inventory (``--list``), runs a
named subset (``--only``) and writes one verdict row per member it ran
(``verdicts.tsv``). Only the measured seconds, the leg partition derived from
them and the union proof live here. Run one after another the members took
18 to 25 minutes hosted after the setup and a builder leg in the same job,
which sat within a minute of that job's 45-minute limit (#737).
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import sys

from ci_case_receipts import canonical, source_identity, validate_inventory

ROOT = Path(__file__).resolve().parents[1]
RUNNER = "scripts/run_litex_sims.sh"
VERDICTS = "verdicts.tsv"
#: Each member's hosted wall clock, in seconds, run in a LiteX leg on a worker
#: of its own: the figures the legs are derived from. They are each member's
#: largest verdict row over the hosted runs with the legs apart, 41583428850,
#: 41678609075 (attempts 1 and 3) and 41705989293 (attempts 1 and 2), but for
#: the members with a note of their own, most of them local estimates.
#: They were run 41583428850's own rows until the three control CPU
#: simulations joined (#1230): cut by those, one leg would hold 909 seconds at
#: the largest figures, 17 under LEG_BUDGET, so the largest became the ones the
#: legs are cut by (#737). Measured inside the old whole
#: aggregate, after a builder leg in the same job, members cost otherwise
#: (test_ctrl_memory 113 there, 280 alone), so those figures are not used
#: (#737). A member the inventory holds and this table lacks is refused, so a
#: new simulation cannot join a leg unmeasured.
SECONDS = {
    "test_cpu_memory_port_cdc": 72,
    #: measured locally on two CPUs without a compiler cache (86 s) x the #998 factor 1.41, a stand-in until its
    #: first hosted verdict row
    "test_ctrl_arm_window": 121,
    #: #1230: measured locally on two CPUs in the LiteX worker's environment (75, 73 and 22 s), the first two with
    #: their CPU netlist new and the generator compiled before (GENERATORS), x the #998 factor 1.41, stand-ins until
    #: their first hosted verdict rows
    "test_ctrl_chi_window": 106,
    "test_ctrl_region_decode": 103,
    #: #1409: measured locally on two CPUs (42 s), its CPU netlist new and the generator compiled before, x the same
    #: factor, a stand-in until its first hosted verdict row
    "test_ctrl_fetch_port": 60,
    "test_nvm_split_target": 32,
    #: #1308: measured locally (64 s) x the same factor, a stand-in until its first hosted verdict row
    "test_ctrl_crossing": 90,
    #: #1171: its largest verdict row over the eight hosted runs of 2026-12-29 from 52512094384, which holds it, to
    #: 52568493977
    "test_ctrl_ledger": 278,
    "test_ctrl_memory": 284,
    "test_gmii_rx_capture": 0,
    "test_gptp_tx_timestamp": 477,
    #: #1421: measured locally on two CPUs (8.8 s) x the same factor, a stand-in until its first hosted verdict row
    "test_milan_arm_image": 13,
    #: #1032: measured locally (4.3 s), a stand-in until its first hosted leg's verdict row
    "test_milan_gmii_mii": 5,
    #: measured locally (15, 5.9, 20 and 13 s) x the #998 factor 1.41, stand-ins until their first hosted verdict rows
    "test_milan_jtag_bridge": 21,
    "test_milan_jtag_image": 9,
    "test_milan_ksz9031_starter": 29,
    #: #1292: measured locally (11 s) x the same factor, a stand-in until its first hosted verdict row
    "test_milan_phy_port": 16,
    "test_milan_rgmii_ksz9031": 18,
    "test_pp_boot_bus_freeze": 25,
    "test_pp_mem_bridge": 15,
    "test_retained_cdc_storage": 336,
    "test_soc_timing_cuts": 510,
    #: #1421: measured locally on two CPUs (46 s) x the same factor, a stand-in until its first hosted verdict row
    "test_zynq_image_rx": 65,
}
#: Each member's largest hosted seconds. Every bound and projection uses these;
#: docs/testing/CI_WORKFLOWS.md states the rule a later hosted measurement
#: follows (#737): one above its figure in SECONDS goes here, and the legs stay
#: as they are while each fits LEG_BUDGET.
LARGEST = {**SECONDS}
#: The members that generate a CPU, and whether their figure holds the compile of the CPU generator. No setup step
#: compiles it (scripts/ci_scala_deps.py), so the first of them in a leg does, for the others too: locally on two
#: CPUs test_ctrl_region_decode took 363 s to its netlist when it compiled, and 73 s in all after another had. So one
#: whose figure leaves the compile out joins a leg with one whose figure holds it (#1230).
GENERATORS = {
    "test_ctrl_ledger": True,
    "test_ctrl_memory": True,
    "test_ctrl_chi_window": False,
    "test_ctrl_region_decode": False,
    "test_ctrl_fetch_port": False,
}
LEGS = 3
#: A LiteX worker's own limit: its job's 45 minutes. The bound is this limit,
#: not the workflow's 30 minutes, which #737 acceptance 1 keeps open (#737).
JOB_LIMIT = 2700
#: Stated headroom a LiteX worker keeps under JOB_LIMIT for hosted variance (#737).
HEADROOM = 600
#: The largest elaborate worker span outside its gate steps and Verilator
#: build over the cited hosted runs: worker 1, run 41705989293 attempt 2 (#737).
SETUP = 739
#: The largest cold Verilator source build over the cited hosted runs: worker
#: 3, run 41678609075 attempt 1 (#737).
COLD_VERILATOR = 431
#: The largest LiteX runner self-test over the cited hosted runs, its leg step
#: less its verdict rows: worker 2, run 41705989293 attempt 2 (#737).
SELFTEST = 4
#: The simulation seconds one leg may hold at LARGEST, so that a cold LiteX
#: worker at every component's largest stays HEADROOM inside JOB_LIMIT. Runner
#: queueing is not in it (#737).
LEG_BUDGET = JOB_LIMIT - HEADROOM - SETUP - COLD_VERILATOR - SELFTEST
SCHEMA = 1


def inventory(root: Path = ROOT) -> list[str]:
    """Read the runner anew; receipts cannot define their own universe."""
    result = subprocess.run(["bash", RUNNER, "--list"], cwd=root, check=True, capture_output=True, text=True)
    paths = result.stdout.split()
    if any(not path.startswith("sw/litex/") or not path.endswith(".py") for path in paths):
        raise ValueError("unexpected LiteX runner inventory line")
    names = [path.removeprefix("sw/litex/").removesuffix(".py") for path in paths]
    validate_inventory(names)
    return names


def partition(names: list[str], seconds: dict[str, int] | None = None, legs: int = LEGS,
              largest: dict[str, int] | None = None) -> list[list[str]]:
    """The member with the most seconds first, onto the least-loaded leg it may join; each leg then in inventory order.

    The legs come from `seconds`; each must hold at most LEG_BUDGET at `largest`. A member whose figure leaves out
    the CPU generator's compile may join only a leg that holds the compile already (GENERATORS)."""
    seconds = SECONDS if seconds is None else seconds
    largest = LARGEST if largest is None else largest
    validate_inventory(names)
    unmeasured = [name for name in names if name not in seconds or name not in largest]
    if unmeasured:
        raise ValueError("no measured seconds for " + ", ".join(unmeasured)
                         + "; measure it hosted and add it to SECONDS and LARGEST in scripts/ci_litex_legs.py")
    stale = sorted((set(seconds) | set(largest)) - set(names))
    if stale:
        raise ValueError("measured seconds for a member outside the inventory: " + ", ".join(stale))
    unsound = [name for name in names if type(seconds[name]) is not int or type(largest[name]) is not int
               or not 0 <= seconds[name] <= largest[name]]
    if unsound:
        raise ValueError("seconds that are not whole, below zero or above the member's largest: " + ", ".join(unsound))
    if legs < 1 or legs > len(names):
        raise ValueError("leg count must be between one and the inventory size")
    loads = [0] * legs
    owner = {}
    for name in sorted(names, key=lambda name: (-seconds[name], names.index(name))):
        compiled = {owner[other] for other in owner if GENERATORS.get(other)}
        open_legs = range(legs) if GENERATORS.get(name, True) else sorted(compiled)
        if not open_legs:
            raise ValueError(f"no leg holds the CPU generator's compile when {name} is placed, and its measured "
                             "seconds leave the compile out; measure it with the compile")
        leg = min(open_legs, key=loads.__getitem__)
        owner[name] = leg
        loads[leg] += seconds[name]
    held = max(sum(largest[name] for name in names if owner[name] == leg) for leg in range(legs))
    if held > LEG_BUDGET:
        raise ValueError(f"a LiteX leg holds {held} measured seconds at its largest, above its {LEG_BUDGET}; "
                         "re-derive the legs or add a leg")
    return [[name for name in names if owner[name] == leg] for leg in range(legs)]


def outdir(command: list[str]) -> Path:
    """The template's undivided aggregate command, and the log directory it names."""
    if len(command) != 2 or command[0] != RUNNER or command[1].startswith("-"):
        raise ValueError("a LiteX leg runs `" + RUNNER + " <logdir>` as its template step does")
    return Path(command[1])


def run(leg: int, receipt: Path, command: list[str]) -> int:
    """Run one leg's selection through the runner and bind its verdict rows to the source."""
    logs = outdir(command)
    names = inventory()
    legs = partition(names)
    if not 0 <= leg < len(legs):
        raise ValueError("unknown LiteX leg")
    head, tree = source_identity(ROOT)
    # A table left by an earlier run is not this leg's evidence.
    table = ROOT / logs / VERDICTS
    table.unlink(missing_ok=True)
    rc = subprocess.run([*command, "--only", ",".join(legs[leg])], cwd=ROOT, check=False).returncode
    if source_identity(ROOT) != (head, tree):
        raise ValueError("source identity changed during the LiteX leg")
    rows = []
    if table.exists():
        for line in table.read_text().splitlines():
            simulation, verdict, seconds = line.split("\t")
            rows.append({"simulation": simulation, "verdict": verdict, "seconds": int(seconds)})
    receipt.parent.mkdir(parents=True, exist_ok=True)
    with receipt.open("xb") as stream:
        stream.write(canonical({"schema": SCHEMA, "head": head, "tree": tree, "leg": leg, "legs": len(legs),
                                "inventory": names, "selected": legs[leg], "exit": rc,
                                "results": rows}) + b"\n")
    return rc


def union(receipts: list[dict], head: str, tree: str, names: list[str] | None = None) -> dict:
    """Every simulation exactly once, in its measured leg, each a pass."""
    names = inventory() if names is None else names
    legs = partition(names)
    seen: list[int] = []
    ran: dict[str, list[int]] = {name: [] for name in names}
    observed = {}
    for receipt in receipts:
        if (set(receipt) != {"schema", "head", "tree", "leg", "legs", "inventory", "selected", "exit", "results"}
                or receipt["schema"] != SCHEMA or receipt["legs"] != len(legs)):
            raise ValueError("LiteX leg receipt schema differs")
        if (receipt["head"], receipt["tree"]) != (head, tree):
            raise ValueError("LiteX leg source identity differs from the run")
        leg = receipt["leg"]
        if type(leg) is not int or not 0 <= leg < len(legs) or leg in seen:
            raise ValueError("unknown or duplicated LiteX leg")
        seen.append(leg)
        if receipt["inventory"] != names:
            raise ValueError(f"LiteX leg {leg}: inventory differs from the runner")
        if receipt["selected"] != legs[leg]:
            raise ValueError(f"LiteX leg {leg}: selection differs from its measured leg")
        rows = receipt["results"]
        if not isinstance(rows, list) or any(
                not isinstance(row, dict) or set(row) != {"simulation", "verdict", "seconds"}
                or not isinstance(row["simulation"], str) or type(row["seconds"]) is not int for row in rows):
            raise ValueError(f"LiteX leg {leg}: verdict rows differ from schema")
        for row in rows:
            if row["simulation"] not in ran:
                raise ValueError(f"LiteX leg {leg} ran {row['simulation']}, which is not in the inventory")
            ran[row["simulation"]].append(leg)
            if row["verdict"] != "PASS":
                raise ValueError(f"{row['simulation']}: {row['verdict']} in LiteX leg {leg}")
            observed[row["simulation"]] = {"simulation": row["simulation"], "verdict": row["verdict"]}
        executed = [row["simulation"] for row in rows]
        if executed != legs[leg]:
            missing = [name for name in legs[leg] if name not in executed]
            raise ValueError(f"LiteX leg {leg} did not run its selection exactly once: "
                             + (", ".join(missing) or "order or extra simulations"))
        if type(receipt["exit"]) is not int or receipt["exit"] != 0:
            raise ValueError(f"LiteX leg {leg}: the runner exited {receipt['exit']}")
    absent = [name for name, owners in ran.items() if not owners]
    repeated = [name for name, owners in ran.items() if len(owners) > 1]
    if absent:
        raise ValueError("LiteX simulations ran in no leg: " + ", ".join(absent))
    # Defence in depth: the per-leg selection check above already refuses a simulation run twice, so this
    # branch is reached only if that check is weakened (#737).
    if repeated:
        raise ValueError("LiteX simulations ran in more than one leg: " + ", ".join(repeated))
    if sorted(seen) != list(range(len(legs))):
        raise ValueError("missing LiteX leg")
    return {"suite": "litex", "head": head, "tree": tree, "inventory": names,
            "legs": [{"shard": f"{leg}/{len(legs)}", "cases": cases} for leg, cases in enumerate(legs)],
            "union": "pass",
            "verdicts_sha256": hashlib.sha256(canonical([observed[name] for name in names])).hexdigest()}


def parse(argv: list[str]) -> tuple[argparse.Namespace, list[str]]:
    """Own options before the first `--`; the runner command, unparsed, after it."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    execute = sub.add_parser("run")
    execute.add_argument("leg", choices=[*map(str, range(LEGS))])
    execute.add_argument("--receipt", required=True, type=Path)
    check = sub.add_parser("union")
    check.add_argument("--head", required=True)
    check.add_argument("--tree", required=True)
    check.add_argument("--output", type=Path)
    check.add_argument("receipts", nargs="+", type=Path)
    sub.add_parser("legs")
    split = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:split])
    command = argv[split + 1:]
    if (args.operation == "run") != bool(command):
        parser.error("a leg needs its runner command after `--`, and only a leg takes one")
    return args, command


def main() -> int:
    """Run one leg, print the measured partition, or verify a union."""
    args, command = parse(sys.argv[1:])
    try:
        if args.operation == "run":
            return run(int(args.leg), args.receipt, command)
        if args.operation == "legs":
            for leg, members in enumerate(partition(inventory())):
                print(f"{leg}/{LEGS} {sum(SECONDS[name] for name in members)}s, at its largest "
                      f"{sum(LARGEST[name] for name in members)}s " + shlex.join(members))
            return 0
        result = union([json.loads(path.read_text()) for path in args.receipts], args.head, args.tree)
        if args.output:
            args.output.write_bytes(canonical(result) + b"\n")
        print(f"litex: {len(result['inventory'])} simulations exactly once, each a pass")
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        print(f"LiteX legs refused: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
