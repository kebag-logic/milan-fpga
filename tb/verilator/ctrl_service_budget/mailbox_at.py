#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Run ctrl_srp_image.py unchanged, its mailbox at another bus address.

The fixture's image addresses the mailbox at ctrl_build.py's placeholder (-DCTRL_MBX_BASE in RV32_FLAGS and
SPLIT_RV32_FLAGS). The product's window puts it at milan_soc.CTRL_MBX_BASE, inside the window, so a build
with the product's glue (chi_glue) links its image there: this replaces that one flag, in ctrl_build and in
ctrl_srp_image, which compiles with them, and changes nothing else.

The first argument is the address; the second the directory build.py's variant_fixture wrote, or `-` for the
fixture's own (fixture_variant.py); the rest are ctrl_srp_image.py's own arguments.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FLAG = '-DCTRL_MBX_BASE='


def placed(flags: tuple[str, ...], address: int) -> tuple[str, ...]:
    """`flags` with its one CTRL_MBX_BASE definition at `address`; refused unless it has exactly one."""
    if sum(flag.startswith(FLAG) for flag in flags) != 1:
        raise SystemExit(f'mailbox_at.py: the flags define CTRL_MBX_BASE {sum(f.startswith(FLAG) for f in flags)} '
                         'times, not once')
    return tuple(f'{FLAG}0x{address:08x}u' if flag.startswith(FLAG) else flag for flag in flags)


if __name__ == '__main__':
    sys.path[:0] = [str(ROOT / 'sw/firmware/ctrl/test'), str(ROOT / 'sw/firmware/gtest')]
    import ctrl_build
    import ctrl_srp_image
    address = int(sys.argv[1], 0)
    for module in (ctrl_build, ctrl_srp_image):
        for name in ('RV32_FLAGS', 'SPLIT_RV32_FLAGS'):
            setattr(module, name, placed(getattr(module, name), address))
    if sys.argv[2] != '-':
        ctrl_srp_image.HERE = Path(sys.argv[2])
    sys.argv = [str(ROOT / 'sw/firmware/ctrl/test/ctrl_srp_image.py'), *sys.argv[3:]]
    raise SystemExit(ctrl_srp_image.main())
