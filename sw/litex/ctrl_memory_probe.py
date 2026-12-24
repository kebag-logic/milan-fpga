# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The memory test's firmware probe, shared by its suites and build-only capture."""

from pathlib import Path
import subprocess

import ctrl_memory

PLAT = Path(__file__).resolve().parents[1] / "firmware/ctrl/plat/litex_vexii"

PROBE = """\
int counter = 7;
unsigned char nvm_stage[3454];
int main(void) { return counter + nvm_stage[counter]; }
"""


def loaded(words: list[int], at: int, register: int) -> int | None:
    """The address the reset entry's pair at word `at`, auipc and addi, puts into `register`; None for no such pair."""
    if words[at] & 0xFFF != 0x17 | register << 7 or words[at + 1] & 0xFFFFF != 0x13 | register << 7 | register << 15:
        return None
    low = words[at + 1] >> 20
    return 4 * at + (words[at] & 0xFFFFF000) + low - ((low & 0x800) << 1)


def reset_pointers(words: list[int]) -> tuple[int | None, int | None]:
    """sp and gp as the reset entry's first four words set them."""
    return loaded(words, 0, 2), loaded(words, 2, 3)


def link(cc: str, tmp: Path, script: str) -> Path:
    """The probe linked by `script` behind the reset entry."""
    (tmp / "regions.ld").write_text(ctrl_memory.regions_ld())
    (tmp / "probe.c").write_text(PROBE)
    (tmp / "split.ld").write_text(script)
    flags = ["-march=rv32i", "-mabi=ilp32"]
    subprocess.run([cc, *flags, "-ffreestanding", "-Os", "-c", str(tmp / "probe.c"), "-o", str(tmp / "probe.o")],
                   check=True)
    subprocess.run([cc, *flags, "-c", str(PLAT / "ctrl_split_start.S"), "-o", str(tmp / "start.o")], check=True)
    elf_path = tmp / "probe.elf"
    subprocess.run([cc, *flags, "-nostdlib", "-static", "-no-pie", "-Wl,--gc-sections,--build-id=none",
                    "-T", str(tmp / "split.ld"), f"-L{tmp}", str(tmp / "start.o"), str(tmp / "probe.o"),
                    "-o", str(elf_path)], check=True)
    return elf_path
