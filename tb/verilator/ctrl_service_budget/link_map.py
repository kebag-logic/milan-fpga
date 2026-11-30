# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""link_map.py - what the linked split image holds, read off the image itself, for build.py.

symbols() lists the ELF's text symbols with the pinned RV32 toolchain's nm, so a probe or a timer callback is found
by name, and writes the image's functions beside it (functions.json). code_modules() reads the link map (ctrl_app.map)
and names the source module of every linked text input section, for the testbench's per-module cycle counts. Input:
the image's ELF or its link map; output: the tables build.py writes into build.json and the testbench's config
header. build.py imports both and calls them by its own names, so selftest.py's build checks replace them there
(build.symbols), and ctrl_service_hooks/hooks_build.py reads them through build.py.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def symbols(elf: Path) -> dict[str, int]:
    """The linked image's text symbols: every global one, each defined once, and each static one no other shares."""
    sys.path.insert(0, str(ROOT / 'sw/firmware/gtest'))
    import fw_rv32
    cc = fw_rv32.compiler()
    if cc is None:
        raise RuntimeError('the pinned RV32 compiler is required')
    listing = subprocess.check_output([cc.removesuffix('gcc') + 'nm', '-S', str(elf)], text=True)
    table: dict[str, int] = {}
    functions = []
    for line in listing.splitlines():
        fields = line.split()
        if len(fields) == 4 and fields[2] in 'tT':
            functions.append([fields[3], int(fields[0], 16), int(fields[1], 16)])
            if fields[2] == 'T':
                if fields[3] in table:
                    raise RuntimeError(f'global text symbol {fields[3]} is defined twice')
                table[fields[3]] = int(fields[0], 16)
    (elf.parent / 'functions.json').write_text(json.dumps(sorted(functions, key=lambda f: f[1])) + '\n')
    # a static function a timer calls back, or a probe starts at, has its name once
    names = [f[0] for f in functions]
    table.update({name: start for name, start, _ in functions if name not in table and names.count(name) == 1})
    return table


def code_modules(mapfile: Path) -> tuple[list[str], list[tuple[int, int, int]]]:
    """Each linked text input section and the source module it came from, off the link map.

    A module is the object's source stem (ctrl_srp_image.py names objects
    <index>-<stem>.o); a runtime archive member is rt_<member>.
    """
    text = mapfile.read_text()
    body = text[text.index('Linker script and memory map'):]
    # One input section: its name, then (on the same line or the next) address, size, object.
    rows = re.findall(r'^ \.text(?:\.\S+)?\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+(\S+)$', body, re.M)
    names: list[str] = []
    spans = []
    for start, size, path in rows:
        if not int(size, 16):
            continue
        stem = Path(path).name
        match = re.fullmatch(r'\d+-(.+)\.o', stem)
        member = re.fullmatch(r'lib\w+\.a\((\w+)\.o\)', stem)
        label = match.group(1) if match else f'rt_{member.group(1)}' if member else Path(stem).stem
        if label not in names:
            names.append(label)
        spans.append((int(start, 16), int(start, 16) + int(size, 16), names.index(label)))
    spans.sort()
    for (_, end, _), (start, _, _) in zip(spans, spans[1:]):
        if start < end:
            raise RuntimeError('overlapping text sections in the link map')
    return names, spans
