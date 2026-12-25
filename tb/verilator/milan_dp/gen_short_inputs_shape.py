#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Write the shape header gen_guard_aaf_sink_rows must refuse.

The arty_4x4 entity with its last listener left out: 3 AAF inputs and the CRF
input beside 4 talkers. Its 4 STREAM_INPUT rows equal the datapath's 4
streams, so the sink count alone looks like a shape with no CRF input, and
the datapath would read the CRF input's row as a fourth audio stream. Only
the count of AAF inputs tells the two apart.

Build-time artifact, written on every make and never tracked:
obj_refusals/gen/adp_shape_defaults.svh.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "sw" / "builder"))

import endstation_builder as eb  # noqa: E402


def main() -> None:
    """Write the header, once the entity is proved to be the ambiguous one."""
    cfg = eb.load_config(str(ROOT / "configs" / "endstation_arty_4x4.yaml"))
    cfg["listeners"].pop()
    text = eb.emit_adp_shape_svh(cfg, eb.emit_aem_overlay(cfg))
    for line in ("ADP_LISTENER_SINK_C = 4;", "ADP_STRIN_NFMT_C  = 3;"):
        assert line in text, f"not the ambiguous shape: no {line}"
    # Spelled whole: scripts/shape_consumer_inventory.py reads this literal to
    # prove the generated header has a named writer.
    out = HERE / "obj_refusals/gen/adp_shape_defaults.svh"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    print("short-inputs shape: 3 AAF inputs and a CRF input beside 4 talkers")


if __name__ == "__main__":
    main()
