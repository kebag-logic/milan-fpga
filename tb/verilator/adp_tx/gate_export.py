#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""gate_export.py - the figures a shipping image hands milan_datapath for its lower-frame gate (#1118).

The trunk bench (trunk_wrap.sv, sim_trunk.cpp) derives the gate's timeout and count top from the image's datapath
clock and its MAC's transmit statement, as milan_datapath derives them. The figures are the builder's own statement
of the export (endstation_builder.datapath_params and reboot_mac_statement, which builder gates 1f and 1h hold to
milan_soc.py), so the bench cannot drift from the image.

Usage: gate_export.py CONFIG    the Verilator -G flags, by milan_datapath's names
A config that states no MAC (a build without --full) is refused (exit 2).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "sw/builder"))
import endstation_builder as eb  # noqa: E402

#: The figures the gate is derived from, by the names milan_datapath declares.
PARAMS = ("MILAN_CLK_FREQ_HZ", "REBOOT_MAC_TX_OCTETS_P", "REBOOT_MAC_MIN_MBPS_P")


def export(config: Path) -> dict[str, int]:
    """PARAMS as the export of `config` states them; refused unless all are stated."""
    cfg = eb.load_config(str(config))
    stated = {**eb.datapath_params(cfg), **eb.reboot_mac_statement(cfg)}
    missing = [name for name in PARAMS if not stated.get(name)]
    if missing:
        raise SystemExit(f"gate_export: {config} states no {', '.join(missing)}")
    return {name: int(stated[name]) for name in PARAMS}


def main() -> int:
    """Print the named config's PARAMS as Verilator -G flags; 2 when the export refuses it."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    try:
        params = export(args.config)
    except SystemExit as refused:
        print(refused, file=sys.stderr)
        return 2
    print(" ".join(f"-G{name}={value}" for name, value in params.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
