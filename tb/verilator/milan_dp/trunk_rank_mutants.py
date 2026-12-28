#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Plant one trunk-ranking defect at a time in milan_datapath.sv copies (#1106).

Each row rebuilds the gptp leg on a copy with one change at one TX trunk
merge and requires its named check to fail. Rank rows prove the elaborated
HI_SRC_P check bites; swap rows prove the per-cycle connection check bites (an
input bundle swapped with the parameter unchanged flips the priority at that
merge). The clean control must pass first; a build failure or an unrelated
crash is not a kill. SRC is never edited. Opt-in: each row is a full gptp-leg
build and run, so run it in the CI image as the leg itself is run.
"""

import argparse
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE / "../../.."
SRC = REPO / "hdl/milan/milan_datapath.sv"
ROWS = (
    ("rank_ctl_tx_mux", "ctl_tx_mux", "rank", ("#1106 ctl_tx_mux", "ranks the higher class first")),
    ("swap_ctl_tx_mux", "ctl_tx_mux", "swap", ("#1106 ctl_tx_mux ", " carries ")),
    ("rank_crf_dp_mux", "crf_dp_mux", "rank", ("#1106 crf_dp_mux", "ranks the higher class first")),
    ("swap_crf_dp_mux", "crf_dp_mux", "swap", ("#1106 crf_dp_mux ", " carries ")),
    ("rank_gptp_ctl_mux", "gptp_ctl_mux", "rank", ("#1106 gptp_ctl_mux", "ranks the higher class first")),
    ("swap_gptp_ctl_mux", "gptp_ctl_mux", "swap", ("#1106 gptp_ctl_mux ", " carries ")),
    ("rank_adp_tx_mux", "adp_tx_mux", "rank", ("#1106 adp_tx_mux", "ranks the higher class first")),
    ("swap_adp_tx_mux", "adp_tx_mux", "swap", ("#1106 adp_tx_mux ", " carries ")),
)


def instance(source: str, mux: str) -> str:
    """Return the complete arbiter instance named by mux."""
    anchor = f") {mux} ("
    assert source.count(anchor) == 1, anchor
    lines = source.splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines)
              if line.rstrip("\r\n").endswith(anchor)]
    assert len(starts) == 1 and "adp_tx_arbiter #(" in lines[starts[0]]
    start = starts[0]
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].strip() == ");"), None)
    assert end is not None, mux
    return "".join(lines[start:end + 1])


def mutate(source: str, mux: str, kind: str) -> str:
    """Return source with one rank or bundle-swap change in one instance."""
    block = instance(source, mux)
    if kind == "rank":
        zero = ".HI_SRC_P(1'b0)"
        one = ".HI_SRC_P(1'b1)"
        counts = (block.count(zero), block.count(one))
        assert counts in ((1, 0), (0, 1)), mux
        new = block.replace(zero, one) if counts[0] else block.replace(one, zero)
    else:
        assert kind == "swap"
        data, adp = ".s_data_t", ".s_adp_t"
        placeholder = ".s_swap_t"
        assert block.count(data) == block.count(adp) == 5
        assert placeholder not in block
        new = block.replace(data, placeholder).replace(adp, data).replace(placeholder, adp)
        assert new.count(data) == new.count(adp) == 5
    return source.replace(block, new, 1)


def variant(work: Path, name: str, source: Path,
            expected: tuple[str, str] | None) -> tuple[int, int | None, str | None]:
    """Build and run one variant, returning build status, run status, and FAIL."""
    mdir = work / f"{name}.obj"
    with (work / f"{name}.build.log").open("w") as log:
        built = subprocess.run(
            ["make", "--no-print-directory", "-C", str(HERE), "build-gptp",
             f"DP_SRC={source}", f"GPTP_MDIR={mdir}"], cwd=HERE,
            stdout=log, stderr=subprocess.STDOUT, check=False)
    if built.returncode:
        return built.returncode, None, None
    run_log = work / f"{name}.run.log"
    with run_log.open("w") as log:
        ran = subprocess.run([str(mdir / "Vmilan_dp_gptp")], cwd=HERE,
                             stdout=log, stderr=subprocess.STDOUT, check=False)
    fail = None
    if expected is not None:
        fail = next((line for line in run_log.read_text().splitlines()
                     if line.startswith("FAIL") and all(s in line for s in expected)), None)
    return 0, ran.returncode, fail


def main() -> int:
    """Run the clean control, then require each selected mutant to be killed."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=HERE / "obj_trunk_mut")
    parser.add_argument("--only", action="append", choices=[row[0] for row in ROWS])
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    source = SRC.read_text()
    build_rc, run_rc, _ = variant(work, "control", SRC, None)
    if build_rc or run_rc:
        print("control FAILED")
        return 2
    selected = [row for row in ROWS if not args.only or row[0] in args.only]
    killed = 0
    for name, mux, kind, expected in selected:
        mutant = work / f"{name}.sv"
        mutant.write_text(mutate(source, mux, kind))
        build_rc, run_rc, fail = variant(work, name, mutant, expected)
        if build_rc:
            print(f"{name} BUILD-FAIL")
            continue
        if run_rc != 0 and fail is not None:
            print(f"{name} KILLED: {fail}")
            killed += 1
        else:
            print(f"{name} SURVIVED rc={run_rc}")
    print(f"{killed}/{len(selected)} killed")
    return 0 if killed == len(selected) else 1


if __name__ == "__main__":
    raise SystemExit(main())
