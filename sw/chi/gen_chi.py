#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""gen_chi.py - the control host interface contract's generator and its gate.

ONE SOURCE, FOUR OUTPUTS. ``sw/chi/chi.yaml`` is the contract of the window a
control CPU maps to reach the fabric (#1095). This script writes:

  hdl/milan/chi/KL_chi_pkg.sv          every constant and per-block table
  sw/firmware/ctrl/chi/chi_contract.h  the C header
  docs/reference/CHI_CONTRACT.md       the reference page
  hdl/milan/chi/KL_chi_top.sv          the wrapper (#1096): KL_chi_core beside
                                       the mailbox, its ports taken from both
                                       port lists (chi_top.py says why)

THREE CHECKS, BECAUSE THEY CATCH DIFFERENT THINGS (chi_check.py has them).

  --check       Regenerates every output in memory and compares its bytes
                with the tracked file, so a hand edit, a changed line ending
                or a YAML change nobody regenerated fails by name. It also
                compares the window with the soft-core SoC as it is mapped
                today (sw/litex/milan_soc.py): the CSR block at the origin
                with the SoC's size, and the mailbox at the SoC's distance.
  --crosscheck  Reads the tracked outputs back by name: every constant carries
                the contract's value in the package, the header and the page,
                every table lists the blocks in directory order from entry 0
                by the identifiers each language declares, the page's prose
                states the addresses and rules the contract holds, its tables
                keep their columns, and every feature bit's source is a
                parameter of the wrapper. This sees a mismatch between
                outputs, whatever produced it.
  --selftest    Proves the checks can fail (chi_selftest.py has the arms).

The selected modes run in this order: --write, --check and --crosscheck,
--selftest. With no mode, --check runs. --contract and --root point the same
modes at another contract or tree; the self-test uses them to run this command
on a scratch tree (the mailbox contract, the CSR RTL and KL_chi_core are always
this repository's).

Usage:
    python3 sw/chi/gen_chi.py --write
    python3 sw/chi/gen_chi.py --check --crosscheck
    python3 sw/chi/gen_chi.py --selftest

Exit 0 = clean; 1 = drift, a mismatch, or a self-test arm that did not bite;
2 = the contract itself is refused (any rule, a YAML syntax error included),
the wrapper cannot be derived from the two port lists (chi_top.TopError), or
the command line is not understood.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from chi_check import gate, write_all  # noqa: E402
from chi_model import CONTRACT, REPO, ContractError, load  # noqa: E402
from chi_selftest import selftest  # noqa: E402
from chi_top import TopError  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    """Parse the command line and run the selected modes in order; the worst exit code wins."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--write", action="store_true", help="write every output")
    ap.add_argument("--check", action="store_true", help="fail when a tracked output drifted or an address moved")
    ap.add_argument("--crosscheck", action="store_true", help="compare the tracked outputs name by name")
    ap.add_argument("--selftest", action="store_true", help="prove the checks can fail")
    ap.add_argument("--contract", type=Path, default=CONTRACT, help="the contract to read (default: %(default)s)")
    ap.add_argument("--root", type=Path, default=REPO,
                    help="the tree whose outputs are written and checked and whose SoC map and block references are "
                         "read (default: this repository)")
    args = ap.parse_args(argv)
    drift = args.check or not (args.write or args.crosscheck or args.selftest)
    try:
        contract = load(args.contract, root=args.root)
        if args.write:
            write_all(contract, args.root)
        code = gate(contract, args.root, drift=drift, cross=args.crosscheck) if drift or args.crosscheck else 0
        if args.selftest:
            code = max(code, selftest(contract))
    except (ContractError, TopError) as exc:
        print(f"REFUSED: {exc}")
        return 2
    return code


if __name__ == "__main__":
    sys.exit(main())
