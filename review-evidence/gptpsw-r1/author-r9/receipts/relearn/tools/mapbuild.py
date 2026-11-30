#!/usr/bin/env python3
"""mapbuild.py CLONE OUT POINT VARIANT GPTP: the CPU budget harness's build (build.build, as run.py builds by default:
CPU regions cover, the split placement's L1, no XIP; gPTP in the image when GPTP is 1) up to and including the SoC
plan (split_soc.build, which links the stand-in and mapped images), without the native model: the link maps the
hot-list filter reads (each image as itself and as the SoC plan's stand-in and mapped images). The steps are
build.build's own, in its order, so each map is the one a full build links."""
import subprocess
import sys
import time
from pathlib import Path

clone, out, point, variant, gptp = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3], \
    sys.argv[4], sys.argv[5] == '1'
sys.path.insert(0, str(clone / 'tb/verilator/ctrl_service_budget'))
import build as builder  # noqa: E402
import run  # noqa: E402
import split_soc  # noqa: E402

assert builder.ROOT == clone, (builder.ROOT, clone)
head = subprocess.run(['git', '-C', str(clone), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
shape, n_if = run.POINTS[point]
core = builder.Core('cover', 'split', False, gptp=gptp) if hasattr(builder.Core(), 'gptp') else builder.Core('cover', 'split', False)
print(f'MAPBUILD {point} {variant} gptp={int(gptp)} at {head} start {time.strftime("%H:%M:%S")}', flush=True)
out.mkdir(parents=True, exist_ok=True)
flash = builder.flash_map(out / split_soc.FLASH_MAP, shape)
elf = builder.firmware(out, shape, n_if, 'none', variant, builder.ImageArgs(flash, gptp) if hasattr(builder, 'ImageArgs') else flash)
with split_soc.ledgered_plan(builder.ledgered_point(shape, n_if, *([True] if gptp else []))):
    split_soc.build(out, shape, elf, n_if, core)
maps = sorted(out.rglob('ctrl_app.map'))
print(f'MAPS {len(maps)}: ' + ' '.join(str(m.relative_to(out)) for m in maps) + f' end {time.strftime("%H:%M:%S")}',
      flush=True)
