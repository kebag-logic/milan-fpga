#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Write the two shape headers milan_datapath's row guards must refuse.

Each is the arty_4x4 entity with the last audio stream of one direction left
out. The CRF row of that direction then moves up to row 3, and the direction
still has 4 rows, the datapath's 4 streams. The row count alone looks like a
shape with no CRF row, and the datapath would serve the CRF row as a fourth
audio stream. Only the count of AAF rows tells the two apart.

Build-time artifacts, written on every make and never tracked.
"""

import sys
import tempfile
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "sw" / "builder"))

import endstation_builder as eb  # noqa: E402

#: (the direction one stream short, its header, the lines that make it
#: ambiguous). The headers are spelled whole: scripts/shape_consumer_inventory.py
#: reads these literals to prove each generated header has a named writer.
SHAPES = (
    ("listeners", "obj_refusals/short_inputs/gen/adp_shape_defaults.svh",
     ("ADP_LISTENER_SINK_C = 4;", "ADP_STRIN_NFMT_C  = 3;")),
    ("talkers", "obj_refusals/short_outputs/gen/adp_shape_defaults.svh",
     ("ADP_TALKER_SRC_C    = 4;", "ADP_STROUT_NFMT_C = 3;")),
)


def shape_header(direction: str) -> str:
    """The builder's shape header for arty_4x4 without `direction`'s last stream."""
    doc = yaml.safe_load((ROOT / "configs/endstation_arty_4x4.yaml").read_text())
    doc["streams"][direction].pop()
    with tempfile.TemporaryDirectory() as work:
        config = Path(work) / "endstation_uneven.yaml"
        config.write_text(yaml.safe_dump(doc, sort_keys=False))
        cfg = eb.load_config(str(config))
    return eb.emit_adp_shape_svh(cfg, eb.emit_aem_overlay(cfg))


def main() -> None:
    """Write each header, once its entity is proved to be an ambiguous one."""
    for direction, header, facts in SHAPES:
        text = shape_header(direction)
        for line in facts:
            if line not in text:
                raise SystemExit(f"{direction}: not the ambiguous shape, no {line}")
        out = HERE / header
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
        print(f"uneven shape: arty_4x4 with 3 {direction}, {header}")


if __name__ == "__main__":
    main()
