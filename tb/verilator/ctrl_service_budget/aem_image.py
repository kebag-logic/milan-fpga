# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""aem_image.py - a descriptor and an audio map edit read off the image's own AEM table (aecp_entity_gen.h).

The groups ask the entity for what its image holds, never for a value restated here: descriptor_value() returns a
descriptor's bytes by its descriptor_type and index (IEEE 1722.1-2021 7.2), and map_edit() an ADD/REMOVE_AUDIO_MAPPINGS
payload of a STREAM_PORT's last default row (7.4.45.1). Input: a build's record (build.json, its 'elf'), beside which
ctrl_srp_image.py writes the generated header; output: the bytes a group's frames carry. scenario.py imports both, and
the notice, output and long-notice groups read them through it (scenario.descriptor_value, scenario.map_edit).
"""
from __future__ import annotations

import re
from pathlib import Path

import frames as f


def descriptor_value(build: dict, kind: int, index: int) -> bytes:
    """A descriptor's bytes in the image's AEM table, from its descriptor_type (aecp_image.c)."""
    header = Path(build['elf']).with_name('aecp_entity_gen.h').read_text()
    body = header[header.index('aecp_entity_image[] = {'):]
    body = body[:body.index('};')]
    image = bytes(int(v, 0) for v in re.findall(r'0x[0-9a-fA-F]+|\b\d+\b', body.split('{', 1)[1]))
    offset, count = int.from_bytes(image[12:16], 'big'), int.from_bytes(image[8:10], 'big')
    for row in range(count):
        e = image[offset + 16 * row:offset + 16 * row + 16]
        rtype, number, length = (int.from_bytes(e[k:k + 2], 'big') for k in (2, 4, 6))
        base, stride = int.from_bytes(e[8:12], 'big'), int.from_bytes(e[14:16], 'big')
        for n in range(number):
            value = image[base + n * stride:base + n * stride + length]
            if rtype == kind and int.from_bytes(value[2:4], 'big') == index:
                return value
    raise KeyError(f'no descriptor {kind}:{index} in the image')


def map_edit(build: dict, port_type: int, copies: int = 1) -> bytes | None:
    """An ADD/REMOVE_AUDIO_MAPPINGS payload (IEEE 1722.1-2021 7.4.45.1) for the STREAM_PORT 0 of that type: `copies`
    of its map's last default row (the live map starts with its defaults, aecp.c), or None where the map has none."""
    header = Path(build['elf']).with_name('aecp_entity_gen.h').read_text()
    maps = re.findall(r'\{(\d+),(\d+),(\d+),\d+,\(rows\)\+\d+,\d+,(\d+),aecp_map_defaults\+(\d+),(\d+)\}', header)
    _, _, _, capacity, first, number = next(m for m in maps if m[:3] == (str(port_type), '0', '0'))
    if not int(capacity) or not int(number):
        return None
    defaults = header[header.index('aecp_map_defaults[] = {'):]
    rows = re.findall(r'\{(\d+),(\d+),(\d+),(\d+)\}', defaults[:defaults.index('};')])
    mapping = b''.join(f.be(int(v), 2) for v in rows[int(first) + int(number) - 1])
    return f.be(port_type, 2) + f.be(0, 2) + f.be(copies, 2) + f.be(0, 2) + mapping * copies
