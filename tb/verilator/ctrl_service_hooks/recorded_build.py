# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The build of the control-plane timing hooks with nothing compiled, for its self-test (#899): the commands it would
run, what is wrong with the flash map they take, and the two ways to lose it that the self-test must catch.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import hooks_build

EXPORT = hooks_build.export


def commands_of(out: Path) -> list[list[str]]:
    """hooks_build.build's own steps with nothing compiled: each command it would run, in order."""
    commands = []

    def step(argv: list[str], log: Path, cwd: Path | None = None) -> None:
        """Record one command, and write the two files the build reads from an export."""
        del log, cwd
        commands.append(argv)
        if argv[2] == '-c':
            exported = Path(argv[5])
            exported.mkdir(parents=True)
            (exported / 'soc.json').write_text('{}')
            (exported / 'csr.csv').write_text('')

    def compiled(where: Path, spec: dict, table: dict[str, int]) -> None:
        """The native model the build takes the digest of."""
        del spec, table
        (where / 'native').mkdir()
        (where / 'native/Vsim').write_bytes(b'')

    archives = (out / 'libc.a', out / 'libcompiler_rt.a')
    for path in archives:
        path.write_bytes(b'')
    entries = ('ctrl_loop_service', 'main', *hooks_build.s2build.ENTRY_SYMBOLS)
    with (patch.multiple(hooks_build.boot, run=step, runtime=lambda where: archives),
          patch.multiple(hooks_build.s2build, flash_map=lambda generated, shape: generated,
                         symbols=lambda elf: dict.fromkeys(entries, 0)),
          patch.multiple(hooks_build, verilate=compiled, digests=lambda where, spec: {}),
          patch.dict(sys.modules, boot_soc=SimpleNamespace(PLATFORM_LEDGERED={}))):
        hooks_build.build(out, '1x1', 'idle', 'sys', None)
    return commands


def flash_map_findings() -> list[str]:
    """Why a build's links and exports do not take the split SoC's flash map; none when both links and both exports
    take it, and the image's linker refuses the same command without it."""
    with tempfile.TemporaryDirectory() as scratch:
        out = Path(scratch)
        commands, wanted = commands_of(out), str(out / 'split-soc/flash-map')
        links = [argv for argv in commands if argv[2].endswith('ctrl_plat_image.py')]
        exports = [json.loads(argv[6]) for argv in commands if argv[2] == '-c']
        found = [f'a link without it: {argv}' for argv in links
                 if '--flash-map' not in argv or argv[argv.index('--flash-map') + 1] != wanted]
        found += [f'an export without it: {e}' for e in exports if e.get('flash_map') != wanted]
        if len(links) != 2 or len(exports) != 2:
            found.append(f'{len(links)} links and {len(exports)} exports')
        if found:
            return found
        at = links[0].index('--flash-map')
        bare = subprocess.run(links[0][:at] + links[0][at + 2:], capture_output=True, text=True, check=False)
        if bare.returncode != 2 or 'REFUSED: no --flash-map' not in bare.stderr:
            found.append(f'the linker takes a command without it: {bare.returncode}: {bare.stderr}')
        return found


def link_without_map(out: Path, name: str, point: tuple[str, int], maps: object, archives: tuple[Path, Path],
                     source: Path | None = None) -> Path:
    """The platform image's link without the flash map."""
    del source
    hooks_build.boot.run([sys.executable, '-B', str(hooks_build.boot.FIRMWARE_TEST / 'ctrl_plat_image.py'), '--config',
                          point[0], '--interfaces', str(point[1]), '--csr-csv', str(maps.csr_csv), '--libc',
                          str(archives[0])], out / f'{name}.log')
    return out / name / 'ctrl_app.elf'


def export_without_map(out: Path, name: str, selection: dict) -> dict:
    """An export that is not told the flash map."""
    return EXPORT(out, name, {k: v for k, v in selection.items() if k != 'flash_map'})
