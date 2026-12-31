#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Write two copies of KL_chan_maps.sv that its width guards must refuse.

The module computes how many bits it stores for an output map's owner and
cluster from the shape's own tables, so no shape can trip those guards. Each
copy here stores one bit less than its tables need.

Build-time artifacts, written on every make and never tracked.
"""

from pathlib import Path

HERE = Path(__file__).resolve().parent
CHAN_MAPS = HERE.parents[2] / "hdl/milan/map/KL_chan_maps.sv"

#: (the copy's directory, the width as the module computes it)
WIDTHS = (
    ("short_owner", "? 1 : $clog2(AMAP_OUT_OWNERS_C);"),
    ("short_cluster", "= $clog2(amap_out_clusters_max());"),
)


def main() -> None:
    """Write each copy, once its width is found exactly once in the source."""
    source = CHAN_MAPS.read_text()
    for name, width in WIDTHS:
        if source.count(width) != 1:
            raise SystemExit(f"{name}: {source.count(width)} lines have {width}")
        out = HERE / "obj_refusals" / name / CHAN_MAPS.name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(source.replace(width, width.replace(");", ") - 1;")))
        print(f"one bit too few: obj_refusals/{name}/{CHAN_MAPS.name}")


if __name__ == "__main__":
    main()
