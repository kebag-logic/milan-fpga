#!/usr/bin/env python3
"""probe_soc_wiring.py - does any in-tree simulation notice the speed switch skipped in the PRODUCT's wiring?

What it does: plants one defect at a time into a disposable copy of the reviewed tree (never the review clone),
runs the gates that could see it, and prints each gate's exit status. A defect every gate passes is one no
test names.

Inputs:  --repo  a disposable copy of the reviewed tree (the planted file is restored after each defect)
         --python the interpreter that imports the pinned LiteX stack
Outputs: one line per (defect, gate) on stdout; exit 0 always (the verdict is read from the lines).

Run:     python3 -I probe_soc_wiring.py --repo <copy> --python <litex python>
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

#: (name, file, the source as it is, the defect)
DEFECTS = (
    ("mac-mode-never-driven", "sw/litex/milan_soc.py",
     "                self.mii_mode.eq(self.mode.mii),\n", ""),
    ("datapath-link-not-gated-by-the-mode", "sw/litex/milan_soc.py",
     "            link_up_src = self.mode.link_up_o\n", ""),
    ("mode-reset-not-reaching-the-phy-stage", "sw/litex/milan_soc.py",
     "ext_reset=self.eth_rst | self.mode_rst)", "ext_reset=self.eth_rst)"),
    ("observer-mode-never-synchronised", "sw/litex/milan_soc.py",
     "            self.specials += MultiReg(self.mii_mode, obs_mii, odomain=\"maceth_tx\")\n",
     "            pass\n"),
    ("plane-shape-never-follows-the-speed", "hdl/milan/milan_datapath.sv",
     "    else if (i_link_up) gptp_mii_r <= (speed_sync != 2'd2);\n",
     "    else if (i_link_up) gptp_mii_r <= 1'b0;\n"),
)


def gates(python: str) -> tuple[tuple[str, list[str], str], ...]:
    """Each gate that reads the planted files without a full SoC build: (name, argv, working directory)."""
    return (
        ("gen_mac_tx_model --check", [python, "sw/litex/gen_mac_tx_model.py", "--check"], "."),
        ("test_milan_gmii_mii", [python, "test_milan_gmii_mii.py"], "sw/litex"),
        ("check_gptp_docs", ["python3", "scripts/check_gptp_docs.py"], "."),
        ("lint_rtl --pragmas", ["python3", "scripts/lint_rtl.py", "--pragmas"], "."),
    )


def main() -> int:
    """Plant each defect, run each gate, restore the file."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--python", required=True)
    args = parser.parse_args()
    repo = args.repo.resolve()
    if not (repo / "sw/litex/milan_soc.py").is_file():
        parser.error(f"{repo} is not a copy of the tree")
    for name, rel, old, new in DEFECTS:
        target = repo / rel
        pristine = target.read_text(encoding="utf-8")
        if pristine.count(old) != 1:
            print(f"REFUSED {name}: its source text occurs {pristine.count(old)} times in {rel}")
            continue
        target.write_text(pristine.replace(old, new), encoding="utf-8")
        try:
            for gate, argv, cwd in gates(args.python):
                done = subprocess.run(argv, cwd=repo / cwd, capture_output=True, text=True, timeout=900, check=False)
                tail = (done.stdout + done.stderr).strip().splitlines()[-1:] or [""]
                print(f"{name:42s} | {gate:26s} | rc={done.returncode} | {tail[0][:90]}")
        finally:
            target.write_text(pristine, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
