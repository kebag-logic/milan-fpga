#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""linkreset_export.py - the #1032 parameters the split SoC's export hands milan_datapath, for the linkreset leg.

The linkreset and speedswitch builds (this directory's Makefile) elaborate milan_datapath as the AX7101's split
export does under the deferred GMII/MII live switch (#1058), which no shipping or lab image builds:
the export is the builder's with --experimental-mii-live-switch, asked for here explicitly. The parameters the speed
switch depends on are taken from the builder's own statement of that export (endstation_builder.datapath_params and
reboot_mac_statement, which builder gates 1f and 1h hold to milan_soc.py), so the leg cannot drift from that build:
the gPTP plane's two latency pairs, its switch, and the REBOOT drain's bounds at the MAC's slowest rate.

Usage: linkreset_export.py CONFIG --params    the Verilator -G flags
       linkreset_export.py CONFIG --defines   the harness's -D flags, the pairs sim_link_reset.cpp expects
A config whose export states no switch or no 100 Mb/s pair is refused (exit 2): the leg exists to run the switch.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "sw/builder"))
import endstation_builder as eb  # noqa: E402

#: The export's parameters the leg takes, by the names milan_datapath declares.
PARAMS = ("GPTP_INGRESS_LAT_NS_P", "GPTP_EGRESS_LAT_NS_P", "GPTP_MII_SWITCH_P", "GPTP_INGRESS_LAT_MII_NS_P",
          "GPTP_EGRESS_LAT_MII_NS_P", "REBOOT_MAC_MIN_MBPS_P", "REBOOT_MAC_TX_OCTETS_P")
#: The harness's expectations of each pair (sim_link_reset.cpp speed_switch), from the same statement.
DEFINES = (("SPEEDSWITCH_GMII_INGRESS_NS", "GPTP_INGRESS_LAT_NS_P"),
           ("SPEEDSWITCH_GMII_EGRESS_NS", "GPTP_EGRESS_LAT_NS_P"),
           ("SPEEDSWITCH_MII_INGRESS_NS", "GPTP_INGRESS_LAT_MII_NS_P"),
           ("SPEEDSWITCH_MII_EGRESS_NS", "GPTP_EGRESS_LAT_MII_NS_P"))


def export(config: Path) -> dict[str, int]:
    """The export's parameters PARAMS names, for `config`; refused unless it switches with a 100 Mb/s pair."""
    cfg = eb.load_config(str(config), mii_live_switch=True)
    stated = {**eb.datapath_params(cfg), **eb.reboot_mac_statement(cfg)}
    missing = [name for name in PARAMS if not stated.get(name)]
    if missing:
        raise eb.ConfigError(f"{config.name}: the export states no or a zero {', '.join(missing)}: the "
                             f"linkreset leg runs the AX7101's switch at both speeds")
    return {name: int(stated[name]) for name in PARAMS}


def main() -> int:
    """Print the flags the Makefile asks for."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("config", type=Path)
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--params", action="store_true", help="the Verilator -G flags")
    which.add_argument("--defines", action="store_true", help="the harness's -D flags")
    args = ap.parse_args()
    try:
        stated = export(args.config)
    except eb.ConfigError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    if args.params:
        print(" ".join(f"-G{name}={value}" for name, value in stated.items()))
    else:
        print(" ".join(f"-D{define}={stated[name]}u" for define, name in DEFINES))
    return 0


if __name__ == "__main__":
    sys.exit(main())
