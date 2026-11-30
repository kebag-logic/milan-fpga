#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""ctrl_memory.py - the split placement's control-firmware memory (#640 M8a).

In the split placement (`milan_soc.py --ctrl-mailbox`) the control firmware
owns the CPU's reset entry and runs from block RAM; the BIOS ROM and SRAM are
not built. This file is the one statement of that memory map. The SoC reads it
(`add_ctrl_memory`), the firmware link reads it (`regions.ld` for
`sw/firmware/ctrl/plat/ctrl_split.ld`) and so does the fit evidence:

- two regions at the CPU's own origins: `rom` at the reset address holds the
  load image (.text, .rodata and the initial values of .data), and `sram`
  holds .data, .bss and the stack. Each region spans the whole budget, so the
  CPU netlist, which is generated from the region list, does not depend on the
  image;
- the populated part of each region is sized from the linked image, in
  power-of-two banks of whole RAMB18 granules (2,048 bytes: 512 32-bit
  words), largest first. Each bank maps to whole block RAMs with no rounding,
  so a region wastes less than one granule;
- the allocation is held to the owner's 224 KB: 56 RAMB36 at 4,096 usable
  bytes each, a RAMB18 counting half (#640 ruling 6101485877). LEDGERED
  names the images allowed past it (#665): a measurement asks for its point
  by name, and the SoC build plans an image at the entry whose symbols it
  carries (`own_point`, #923), every other image at the budget.

Every refusal names its check: `reset entry`, `memory map`, `memory-map
overlap`, `allocation over budget` and `staging buffer`. RULES lists each
rule a check enforces, as docs/design/SPLIT_CONTROL_MEMORY.md section 3 does,
and a refusal names its rule too; test_ctrl_memory.py requires every rule to
have an arm that fails when the rule is removed.

    python3 sw/litex/ctrl_memory.py regions <directory>
    python3 sw/litex/ctrl_memory.py plan <elf> [--stage-bytes N] [--ledgered-point NAME]
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"

#: One RAMB36: 1,024 32-bit words. Its parity bits are not byte-addressable.
TILE_BYTES = 4096
#: One RAMB18: 512 32-bit words, the smallest bank.
GRANULE_BYTES = 2048
#: The owner's 224 KB as RAMB36 at 4,096 usable bytes (#640 ruling 6101485877).
BUDGET_TILES = 56
BUDGET_BYTES = BUDGET_TILES * TILE_BYTES
#: The F1 store's staging buffer (sw/firmware/ctrl_nvm/nvm_store.c).
STAGE_SYMBOL = "nvm_stage"

_PT_LOAD = 1
_SHT_SYMTAB = 2
_SHT_NOBITS = 8
_SHF_WRITE = 0x1
_SHF_ALLOC = 0x2
_EM_RISCV = 243


@dataclass(frozen=True)
class Rule:
    """One documented refusal: the check that names it and what it refuses."""

    check: str
    refuses: str


#: Every refusal rule, keyed by rule, in the order of SPLIT_CONTROL_MEMORY.md
#: section 3, whose table test_ctrl_memory.py requires to equal this one.
RULES: dict[str, Rule] = {
    "entry address": Rule("reset entry", "An image entering anywhere but `rom`'s first byte"),
    "entry bytes": Rule("reset entry", "An image with no initial bytes at the reset address"),
    "cpu origins": Rule("reset entry", "A CPU whose reset address or `sram` origin is not this map's"),
    "elf class": Rule("memory map", "A file that is not a little-endian ELF32 file"),
    "elf machine": Rule("memory map", "An ELF32 file for a machine other than RISC-V"),
    "elf truncated": Rule("memory map", "A header, table, name or load segment running past the end of the file"),
    "outside regions": Rule("memory map", "A section outside both regions"),
    "loads outside rom": Rule("memory map", "Initial bytes loading outside `rom`, the only region the bitstream "
                                            "initialises"),
    "load coverage": Rule("memory map", "A section with initial bytes that the load segments' file bytes, which "
                                        "program `rom`, do not all carry"),
    "nobits in rom": Rule("memory map", "A NOBITS section in `rom`, which the firmware cannot write"),
    "writable in rom": Rule("memory map", "A writable section with initial bytes running in `rom`, which drops "
                                          "its writes"),
    "regions": Rule("memory-map overlap", "The two regions sharing an address"),
    "addresses": Rule("memory-map overlap", "Two sections sharing an address"),
    "initial bytes": Rule("memory-map overlap", "Two sections sharing a load address"),
    "budget": Rule("allocation over budget", "Banks totalling more than 56 RAMB36, a RAMB18 counting half, or "
                                             "more than a ledgered point's tiles; that point's override on any "
                                             "other image"),
    "stage symbol": Rule("staging buffer", "An image with no `nvm_stage`"),
    "stage size": Rule("staging buffer", "An `nvm_stage` that is not the selected shape's stage: its KLJ3 "
                                         "container plus one record header"),
}


class Refusal(ValueError):
    """An image or a map the split placement cannot hold, named by its check and rule."""

    def __init__(self, rule: str, detail: str) -> None:
        """Keep the check's and the rule's names apart from the detail, for callers that test them."""
        self.rule = rule
        self.check = RULES[rule].check
        super().__init__(f"{self.check}: {detail}")


@dataclass(frozen=True)
class Region:
    """One window of the CPU's address map, in bytes."""

    name: str
    origin: int
    size: int

    @property
    def end(self) -> int:
        """The first address past the region."""
        return self.origin + self.size

    def holds(self, start: int, end: int) -> bool:
        """Whether [start, end) lies inside the region."""
        return self.origin <= start and end <= self.end


#: The VexiiRiscv origins LiteX gives `rom` (the reset address) and `sram`.
ROM = Region("rom", 0x0000_0000, BUDGET_BYTES)
RAM = Region("sram", 0x1000_0000, BUDGET_BYTES)


def decode_pieces(origin: int, size: int) -> tuple[tuple[int, int], ...]:
    """[origin, origin + size) as the fewest aligned power-of-two pieces, lowest first (#791).

    The pinned VexiiRiscv generator splits each region it is handed into
    aligned power-of-two terms (SpinalHDL AddressMapping.terms), one mask
    compare each. A region based at 0 is the exception: it is taken whole, as
    the one term (address & ~(size - 1)) == 0, so `rom`, 224 KiB at 0, became
    (address & 0xfffc8000) == 0, which leaves out every address with bit 15
    set, while `sram`, 224 KiB at 0x1000_0000, was already exact. Each piece
    here is an aligned power of two, which one mask compare decodes exactly,
    at 0 as anywhere else, and together the pieces are exactly
    [origin, origin + size). So handing the generator the pieces makes every
    region exact without depending on how it decomposes a region. 224 KiB at 0
    is 128 KiB at 0, 64 KiB at 0x20000 and 32 KiB at 0x30000.
    """
    if origin < 0 or size <= 0:
        raise ValueError(f"no region of {size} bytes at {origin:#x}")
    pieces = []
    while size:
        fits = 1 << (size.bit_length() - 1)               # the largest power of two within size
        piece = min(fits, origin & -origin) if origin else fits   # and that origin is a multiple of
        pieces.append((origin, piece))
        origin, size = origin + piece, size - piece
    return tuple(pieces)


def cpu_regions(regions: list[tuple]) -> list[tuple]:
    """The region list the split CPU's generator is handed (#791): each (origin, size, mode, bus) row
    of LiteX's list as its decode_pieces, each in the row's mode and on its bus. A row that is
    already an aligned power of two is one piece, the row itself."""
    return [(start, piece, mode, bus) for origin, size, mode, bus in regions
            for start, piece in decode_pieces(origin, size)]


@dataclass(frozen=True)
class Section:
    """One allocated section of a linked image."""

    name: str
    vma: int
    lma: int
    size: int
    loaded: bool       # it has initial bytes in the file (not NOBITS)
    writable: bool     # SHF_WRITE: the firmware writes it


@dataclass(frozen=True)
class Image:
    """What the split placement reads from a linked ELF."""

    entry: int
    sections: tuple[Section, ...]
    symbols: Mapping[str, tuple[int, int]]     # name -> (value, size)
    segments: tuple[tuple[int, bytes], ...]    # (physical address, initial bytes)


@dataclass(frozen=True)
class Plan:
    """The banks each region is built from, in bytes, largest first."""

    rom_bytes: int
    ram_bytes: int
    rom_banks: tuple[int, ...]
    ram_banks: tuple[int, ...]
    budget: float = BUDGET_TILES        # what the plan was held to
    ledgered: str | None = None         # the LEDGERED point it was planned as, if any

    @property
    def tiles(self) -> float:
        """The allocation in RAMB36 equivalents, a RAMB18 counting half."""
        return (sum(self.rom_banks) + sum(self.ram_banks)) / TILE_BYTES

    def summary(self) -> dict[str, object]:
        """The plan as the fit evidence and the build log print it."""
        def region(need: int, banks: tuple[int, ...]) -> dict[str, object]:
            """One region's need, banks and the block RAMs they map to."""
            return {"bytes": need, "banks": list(banks),
                    "RAMB36": sum(b // TILE_BYTES for b in banks),
                    "RAMB18": sum(b == GRANULE_BYTES for b in banks)}
        held = {} if self.ledgered is None else {"ledgered": self.ledgered, "ledgered_tiles": self.budget}
        return {"rom": region(self.rom_bytes, self.rom_banks),
                "sram": region(self.ram_bytes, self.ram_banks),
                "tiles": self.tiles, "budget_tiles": BUDGET_TILES, **held}


@dataclass(frozen=True)
class Ledgered:
    """A point the owner let plan past the budget, until the lane it is owed to recovers it."""

    point: str                              # the point, as the ledger names it
    symbols: tuple[tuple[str, int], ...]    # (symbol, size): what makes an image that point
    tiles: float                            # what it may plan
    owed: str                               # the lane that recovers the tiles, and the ruling


#: The only images `plan` may let past BUDGET_TILES. A measurement names its point (`plan --ledgered-point`,
#: ctrl_srp_image.py, ctrl_plat_image.py); the product SoC build (milan_soc.add_ctrl_memory) and the platform image's
#: link without --ledgered-point plan an image at the entry whose symbols it carries (`own_point`, #923's ruling of
#: 2026-11-16, kept for the composed train by #665's ruling of 2026-11-17), so every unledgered image is still held
#: to 56 RAMB36; the measurement harness names the size fixture's for that point only (its image and SoC plan,
#: tb/verilator/ctrl_service_budget/build.py, LEDGERED_POINTS). An image is the point when it carries every listed
#: symbol at its listed size: the 8x8 shape's staging buffer, and the image's own object. The size fixture's is its
#: per-interface table (ctrl_aecp_image.c, `uint64_t image_allocation[MBX_N_IF]`). The target platform's is its one
#: static object (plat/ctrl_plat.h, `struct ctrl_plat ctrl_plat`, sized by MBX_N_IF and the shape's streams) at its
#: size in that image, so a change to that struct refuses the override until the size is measured again here. Each
#: is owed to hybrid XIP work (#665 decision D3) in docs/design/SPLIT_CONTROL_MEMORY.md section 5; every other point
#: stays within 56. Each entry is its image's measured tiles, under the owner's rule of 2026-11-15 that the control
#: memory's ROM may overflow as debt owed to the cold-code-to-flash work (S14), which supersedes the 60.5 cap of
#: 2026-11-12 until that work lands (#923's ruling of 2026-11-16), and refuses its image half a tile past. The size
#: fixture's is refused at 61.0, its entry at 60.5 with the largest legal record's cut on the composed train (#665),
#: 60.0 with the map edits' commit through the EDIT window (#923) composed
#: on GET_AS_PATH's read and SRP's Talker declarations, 59.5 with those alone (#897), 59.0 before them, the cap #894's
#: ruling of 2026-11-13 raised the owner's 58.5 to for the composed image; its 8x8 one-interface image is refused at
#: 58.0, its entry at 57.5 on the post-flip composition train (#956, #957, #950, #954, #948, #584, #969, #973, #972),
#: 57.0 with each 8x8 STREAM_PORT_INPUT's AUDIO_CLUSTER (#584). The target platform's 8x8 two-interface image is
#: refused at 65.0, its entry at 64.5 on the post-flip composition train, 64.0 with each 8x8 STREAM_PORT_INPUT's
#: AUDIO_CLUSTER (#584), 63.5 with the Talkers SRP keeps for StreamIDs no binding holds (#969) on the composed flip
#: train, 63.0 with each AAF Stream Input's current format written into its receive-monitor
#: context (#946), 62.5 with the StreamIDs held with their latest Talker
#: kind (#925) composed on the flip train's other changes, 62.0 with the map edits' commit (#923) before them:
#: 60.5, the owner's decision's cap (#665), which #895's ruling of 2026-11-14 ledgers for the image with SRP's Talker
#: declarations on the tiers, #897's ruling of 2026-11-15 takes for the image with GET_AS_PATH's read on them and the
#: owner's decision of 2026-11-15 for AECP's REBOOT on them (#871), 61.0 with the PHY poll (#919), and 61.5 measured
#: on the composed flip train before the commit (#665). Its 8x8 one-interface image, a product image, is refused at
#: 60.0, its entry at 59.5 on the post-flip composition train, 59.0 with each 8x8 STREAM_PORT_INPUT's AUDIO_CLUSTER
#: (#584), 58.5 by the same rule with a waiting SET_STREAM_FORMAT's check made again and the source port's
#: Asking Failed (#950, #954), and by the same rule with the Talkers SRP keeps (#969): 56.5 with #895's declarations
#: and the PHY poll (#919), 57.0 on the composed train before the commit, 57.5 with it, 58.0 with the largest legal
#: record's cut and the hot list relearned on it (#665). The platform's image is linked at
#: every point with the override its point takes, against this ledger, by tb/verilator/ctrl_split_boot/plat_ledger.py,
#: so a stale ctrl_plat size or a plan past its tiles is refused where it happens.
#: The gPTP-in-firmware images (#884's ruling of 2026-11-21, item 4: the memory at 8x8 and above accepted as debt
#: with a ledger entry; fit and timing gate) come first, so `own_point` names them before the size fixture's entry,
#: whose symbols two of them also carry. Those two are the size fixture's image built --with-gptp, known by the gPTP
#: adapter's one static object (gptp/gptp_mbx.h, `struct gptp_mbx image_gptp`, sized by MBX_N_IF) at its size in
#: that image; the third is the target platform's 8x8 one-interface image built --with-gptp (ctrl_plat_image.py,
#: CTRL_PLAT_GPTP), the image of an SoC built --sw-gptp, known by its ctrl_plat, the adapter one of its members.
LEDGERED: dict[str, Ledgered] = {
    "8x8-one-interface-gptp": Ledgered("8x8, one interface, gPTP in firmware",
                                       ((STAGE_SYMBOL, 14_250), ("image_allocation", 8), ("image_gptp", 1_104)),
                                       62.0, "#884's ruling of 2026-11-21, item 4: the gPTP ports' 3.0 RAMB36 (about "
                                             "12 KB of rom, 1 KB of sram) over the 59.0 this image plans without "
                                             "them (3.0 over 56.0 before dev-soft-core-optimisation 287bf06f), "
                                             "accepted as debt owed to the cold-code-to-flash work (S14) or a "
                                             "second hart's own memory; fit and timing gate"),
    "8x8-two-interfaces-gptp": Ledgered("8x8, two interfaces, gPTP in firmware",
                                        ((STAGE_SYMBOL, 14_250), ("image_allocation", 16), ("image_gptp", 2_152)),
                                        66.5, "#884's ruling of 2026-11-21, item 4: the two gPTP ports' 4.0 RAMB36 "
                                              "over the 62.5 of the size fixture's 8x8 two-interface entry (3.5 "
                                              "over 60.5 before dev-soft-core-optimisation 287bf06f), "
                                              "accepted as debt owed to the cold-code-to-flash work (S14) or a "
                                              "second hart's own memory; fit and timing gate"),
    "platform-8x8-two-interfaces-gptp": Ledgered("target platform's 8x8, two interfaces, gPTP in firmware",
                                                 ((STAGE_SYMBOL, 14_250), ("ctrl_plat", 24_256)), 69.0,
                                                 "#884's ruling of 2026-11-21, item 4, at the shapes that ship two "
                                                 "interfaces (#962, design (a)): the two gPTP ports' 3.5 RAMB36 over "
                                                 "the 65.5 of the platform's 8x8 two-interface entry, 160,536 B of "
                                                 "rom and 120,016 B of sram, ctrl_plat at its measured 24,256 B, "
                                                 "accepted as debt owed to the cold-code-to-flash work (S14) or a "
                                                 "second hart's own memory; fit and timing gate"),
    "platform-8x8-one-interface-gptp": Ledgered("target platform's 8x8, one interface, gPTP in firmware",
                                                ((STAGE_SYMBOL, 14_250), ("ctrl_plat", 20_480)), 64.5,
                                                "#884's ruling of 2026-11-21, item 4: the gPTP port's 3.5 RAMB36 "
                                                "(12,656 B of rom, 1,232 B of sram) over the 61.0 of the platform's "
                                                "8x8 one-interface entry, 160,544 B of rom and 101,456 B of sram, "
                                                "ctrl_plat at its measured 20,480 B (with THE ADMISSION's fields), "
                                                "accepted as debt owed to the cold-code-to-flash work (S14) or a "
                                                "second hart's own memory; fit and timing gate"),
    "8x8-one-interface": Ledgered("8x8, one interface", ((STAGE_SYMBOL, 14_250), ("image_allocation", 8)),
                                  59.0, "lane S14, the hybrid XIP (#665 decision D3: cold code to flash); 57.0 since "
                                        "#584 gave each 8x8 STREAM_PORT_INPUT an AUDIO_CLUSTER (Milan v1.2 5.3.3.8): "
                                        "131,368 B of rom and 98,672 B of sram, its arms up to 132,152 B of rom "
                                        "(declaring-outputs), past the 56 it held within, by the "
                                        "owner's rule of 2026-11-15 (#923's ruling of 2026-11-16): ROM debt of one "
                                        "RAMB36 owed to the hybrid XIP lane's issue; 57.5 on the post-flip composition "
                                        "train (#956, #957, "
                                        "#950, #954, #948, #584, #969, #973, #972): its declaring-outputs arm "
                                        "plans 133,128 B of rom and 98,848 B of sram at 57.5, the other arms and "
                                        "plants 57.0, by the same rule: ROM debt of 1.5 RAMB36 owed to the hybrid XIP "
                                        "lane's issue; 58.0 "
                                        "with #977's drain charge, sink index and lwSRP's end-station options "
                                        "composed on that train: every arm plans 136,168 to 136,952 B of rom "
                                        "within 137,216 and 98,880 to 98,944 B of sram at 58.0, by the same "
                                        "rule: ROM debt of 2.0 RAMB36 owed to the hybrid XIP lane's issue; 58.5 with "
                                        "#977's last-octet sets "
                                        "of the kept list and the held table and their copies, which #969's rule "
                                        "of a kept record within the bound one needs: its arms plan 136,846 to "
                                        "137,630 B of rom and 98,944 to 98,952 B of sram, answering-ports and "
                                        "declaring-outputs past the 137,216 B 58.0 holds, by the same rule: ROM "
                                        "debt of 2.5 RAMB36 owed to the hybrid XIP lane's issue; 59.0 with contract "
                                        "2.5 (#884: the gptp channel's table entries, the TIMESTAMP event and the "
                                        "face's gPTP answer port) on dev-soft-core-optimisation 287bf06f, its "
                                        "declaring-outputs arm 139,312 B of rom, 48 B past the 139,264 B 58.5 holds "
                                        "(139,136 B at 287bf06f), by the same rule (as #884's ruling of 2026-11-29, "
                                        "item 2, applies it): ROM debt of 3.0 RAMB36 owed to the hybrid XIP lane's "
                                        "issue"),
    "8x8-two-interfaces": Ledgered("8x8, two interfaces", ((STAGE_SYMBOL, 14_250), ("image_allocation", 16)),
                                   62.5, "lane S14, the hybrid XIP (#665 decision D3, rulings 6412739248 and "
                                         "6425357821); 58.0 since a TX record's commit judges its own move, "
                                         "+112 to 120 B an image, with tsn-c-stack 715589c; 58.5, the cap of the "
                                         "owner's decision of 2026-11-12, since the KLJ3 stage's sram takes a 56th "
                                         "granule: ROM debt owed to the hybrid XIP work (#665 decision D3) on top "
                                         "of the 58.0 allowance, one half tile, 528 B of sram past 55 granules "
                                         "(#665); 59.0 with the control loop's tiers composed on it (#894), the "
                                         "fallback of #894's ruling of 2026-11-13 on the tier-1 rows, item 2: the "
                                         "cap raised to 59.0 as debt owed to the hybrid XIP lane's issue, no hold; "
                                         "SRP's Talker "
                                         "declarations plan within it (#895); 59.5 with GET_AS_PATH's read "
                                         "composed on them (#897): the CPU budget harness's arms on it, the size "
                                         "fixture with their test ports, need 127,096 to 127,416 B of rom, past "
                                         "the 126,976 B 59.0 holds, so the entry is raised to the next half tile "
                                         "as named debt owed to the hybrid XIP lane's issue by the owner's decision of "
                                         "2026-11-15 "
                                         "(#665): an image past its entry raises it; 60.0 with the map edits' "
                                         "commit through the EDIT window composed on them (#923): every arm's "
                                         "fixture needs 129,920 to 130,424 B of rom, past the 129,024 B 59.5 "
                                         "holds, by the owner's rule of 2026-11-15 (#923's ruling of 2026-11-16, "
                                         "#665's of 2026-11-17): ROM debt of 4.0 RAMB36 owed to the hybrid XIP lane's "
                                         "issue; 60.5 with "
                                         "the largest legal record's cut on that train (#665): the harness's "
                                         "answering-ports arm needs 131,128 B of rom, 56 B past the 131,072 B "
                                         "60.0 holds, by the same rule (#665's ruling of 2026-11-17, amended): "
                                         "ROM debt of 4.5 RAMB36 owed to the hybrid XIP lane's issue; 61.5 with each "
                                         "8x8 STREAM_PORT_INPUT's AUDIO_CLUSTER (#584): the fixture needs 132,880 B of "
                                         "rom and 116,064 B of sram, its arms up to 133,696 B and 116,080 B "
                                         "(declaring-outputs; answering-ports and the saved-state harness's guard "
                                         "probe also past 61.0), the stage 14,250 B, by the same rule: ROM debt of "
                                         "5.5 RAMB36 owed to the hybrid XIP lane's issue; 62.0 with #977's drain "
                                         "charge, sink index, "
                                         "lwSRP's end-station options and the kept list's and held table's "
                                         "last-octet sets composed on the post-flip train: its arms plan 136,386 "
                                         "to 137,206 B of rom within 137,216 and 116,536 to 116,544 B of sram, by "
                                         "the same rule: ROM debt of 6.0 RAMB36 owed to the hybrid XIP lane's issue; "
                                         "62.5 with #977's pin "
                                         "of tsn-c-stack f71c8870 (its ACMP completion cut, 512 B of rom an "
                                         "image) and the hot list relearned on it: its arms plan 136,912 to "
                                         "137,728 B of rom and 116,544 to 116,608 B of sram, answering-ports, "
                                         "answering-every-port and declaring-outputs past the 137,216 B 62.0 "
                                         "holds, by the same rule: ROM debt of 6.5 RAMB36 owed to the hybrid XIP "
                                         "lane's issue"),
    "platform-8x8-two-interfaces": Ledgered("target platform's 8x8, two interfaces",
                                            ((STAGE_SYMBOL, 14_250), ("ctrl_plat", 22_080)), 65.5,
                                            "lane S14, the hybrid XIP (#665 decision D3: the boot and the CSR "
                                            "policy are cold code; ruling 6505997821, amending 6425357821 for this "
                                            "image); 60.0, capped at 60.5, by the owner's decision of 2026-11-12 "
                                            "for the flip: ROM debt of 4.0 RAMB36 owed to the hybrid XIP work "
                                            "(#665 decision D3); ctrl_plat 64 B more with SRP's Talker "
                                            "declarations (#895); 60.5, the cap, with SRP's Talker "
                                            "declarations composed on the control loop's tiers, 184 B of rom past "
                                            "60.0, by #895's ruling of 2026-11-14, item 4, and with GET_AS_PATH's "
                                            "read through the face composed on them, 992 B of rom past 60.0, "
                                            "as #897's ruling of 2026-11-15, item 1, takes it: ROM debt of 4.5 "
                                            "RAMB36 owed to the hybrid XIP work, the cap fully used; 60.5 with "
                                            "AECP's REBOOT composed on the tiers (#871), by the owner's decision "
                                            "of 2026-11-15; 61.0 with the PHY "
                                            "poll and its 1000BASE-T-only advertisement on that image (#919, "
                                            "#840), 652 B of rom past 60.5 and ctrl_plat 64 B more, by the "
                                            "owner's rule of 2026-11-15 (#923's ruling of 2026-11-16): ROM debt "
                                            "of 5.0 RAMB36 owed to the hybrid XIP lane's issue; the "
                                            "saved-state store's name marks over layout 3's id space and its step "
                                            "a pass (#920), 296 B more rom; 61.5 measured on the composed flip train "
                                            "before the commit below (#665), 135,720 B of rom; and 62.0 with "
                                            "the map edits' commit through the EDIT window (#923) on that train, "
                                            "137,888 B of "
                                            "rom, 672 B past the 137,216 B 61.5 holds, ctrl_plat at its measured "
                                            "20,672 B, by the owner's rule of 2026-11-15 (#923's ruling of "
                                            "2026-11-16, #665's of 2026-11-17): ROM debt of 6.0 RAMB36 owed to "
                                            "S14; ctrl_plat 64 B more with each binding's latest Talker kind and "
                                            "832 B more with the StreamIDs held with it (#925), its sram a 57th "
                                            "granule, 61.0 at #925's head; and 62.5 with them on the composed "
                                            "train, 138,560 B of rom and 115,440 B of sram, 752 B past the 56 "
                                            "granules 62.0 held, ctrl_plat at its measured 21,504 B, by the same "
                                            "rule: debt of 6.5 RAMB36 owed to the hybrid XIP lane's issue; ctrl_plat "
                                            "64 B more with SRP's "
                                            "record of the STREAM_OUTPUT notices (#936) on that train, 21,568 B, "
                                            "and with the largest legal record's cut and the hot list relearned "
                                            "on it (#665) its rom 139,048 B, within the 62.5; and 63.0 with each "
                                            "AAF Stream Input's current format written into its receive-monitor "
                                            "context (#946) on that train, 140,008 B of rom and 115,504 B of sram, "
                                            "744 B past the 139,264 B of rom 62.5 holds beside them, ctrl_plat "
                                            "unchanged at 21,568 B, by the same rule: debt of 7.0 RAMB36 owed to "
                                            "S14; 64.0 with each 8x8 STREAM_PORT_INPUT's AUDIO_CLUSTER (#584), "
                                            "142,120 B of rom and 117,312 B of sram against 140,784 B and "
                                            "115,504 B at its base, ctrl_plat unchanged, by the same rule: debt of "
                                            "8.0 RAMB36 owed to the hybrid XIP lane's issue; and 63.5 with the Talkers "
                                            "SRP keeps for "
                                            "StreamIDs no binding holds (#969) on the flip train, 141,720 B of "
                                            "rom, 408 B past the "
                                            "141,312 B of rom 63.0 holds beside 115,760 B of sram, ctrl_plat at "
                                            "its measured 21,824 B, by the same rule: debt of 7.5 RAMB36 owed to "
                                            "S14; and 64.5 on the post-flip composition train (#956, #957, #950, "
                                            "#954, #948, #584, #969, #973, #972), 143,368 B of rom and 117,632 B "
                                            "of sram, ctrl_plat at its measured 21,888 B, by the same rule: debt "
                                            "of 8.5 RAMB36 owed to the hybrid XIP lane's issue; still 64.5 with #977's "
                                            "drain charge and "
                                            "sink index composed on that train, 145,048 B of rom and 117,696 B of "
                                            "sram, ctrl_plat at its measured 21,952 B; and 65.0 with the kept "
                                            "list's and held table's last-octet sets (#977), 145,736 B of rom, "
                                            "328 B past the 145,408 B 64.5 holds beside 117,760 B of sram, "
                                            "ctrl_plat at its measured 22,016 B, by the same rule: debt of 9.0 "
                                            "RAMB36 owed to the hybrid XIP lane's issue; and 65.5 with contract 2.5 "
                                            "(#884: the gptp channel's table entries, the TIMESTAMP event and the "
                                            "face's gPTP answer port) on dev-soft-core-optimisation 287bf06f, "
                                            "147,512 B of rom and 117,824 B of sram, ctrl_plat at its measured "
                                            "22,080 B (64 B more), by the same rule (#884's ruling of 2026-11-29, "
                                            "item 2): debt of 9.5 RAMB36 owed to the hybrid XIP lane's issue, fit "
                                            "and timing owed at the next 8x8/2if route; #1002 moves this entry to "
                                            "the same figure, and whichever merges second re-measures it, the two "
                                            "moves not stacking"),
    "platform-8x8-one-interface": Ledgered("target platform's 8x8, one interface",
                                           ((STAGE_SYMBOL, 14_250), ("ctrl_plat", 19_264)), 61.0,
                                           "lane S14, the hybrid XIP (#665 decision D3: cold code to flash); 56.5, "
                                           "a product image, with SRP's Talker declarations (#895) and the PHY "
                                           "poll and its 1000BASE-T-only advertisement (#919, #840), 1,132 B of "
                                           "rom past 56.0, by the owner's rule of 2026-11-15 (#923's ruling of "
                                           "2026-11-16): ROM debt of half a tile owed to "
                                           "S14; 57.0 measured on the composed flip train before the commit below "
                                           "(#665), 134,136 B of rom; and 57.5 with "
                                           "the map edits' commit through the EDIT window (#923) on that train, "
                                           "136,304 B of rom, 1,136 B past the 135,168 B 57.0 holds, ctrl_plat "
                                           "at its measured 18,496 B, by the same rule (#923's ruling of "
                                           "2026-11-16, #665's of 2026-11-17): ROM debt of 1.5 RAMB36 owed to "
                                           "S14; still 57.5 with the StreamIDs held with their latest Talker "
                                           "kind (#925) on that train, 136,984 B of rom and 98,096 B of sram, "
                                           "ctrl_plat at its measured 18,944 B; 58.0 with the largest legal "
                                           "record's cut and the hot list relearned on it on that train with "
                                           "#936 (#665), 137,472 B of rom, 256 B past the 137,216 B 57.5 holds, "
                                           "by the same rule: ROM debt of 2.0 RAMB36 owed to the hybrid XIP lane's "
                                           "issue; still 58.0 "
                                           "with each AAF Stream Input's current format written (#946), "
                                           "138,432 B of rom, ctrl_plat unchanged; 58.5 with a waiting "
                                           "SET_STREAM_FORMAT's running check made again (#950) and ACMP's "
                                           "source port's Listener Asking Failed (#954), 139,304 B of rom, 40 B "
                                           "past the 139,264 B 58.0 holds, ctrl_plat unchanged, by the same rule: "
                                           "ROM debt of 2.5 RAMB36 owed to the hybrid XIP lane's issue; 59.0 with each "
                                           "8x8 STREAM_PORT_INPUT's AUDIO_CLUSTER (#584), 140,544 B of rom and 99,904 "
                                           "B of sram against 139,208 B and 98,160 B at its base, the stage 14,250 B, "
                                           "ctrl_plat unchanged, by the same rule: ROM debt of 3.0 RAMB36 owed to "
                                           "S14; and 58.5 with the Talkers SRP keeps for StreamIDs no binding "
                                           "holds (#969) on the flip train, 140,136 B of rom, 872 B past the "
                                           "139,264 B 58.0 holds, and 98,288 B of sram, ctrl_plat at its "
                                           "measured 19,072 B, by the same rule: ROM debt of 2.5 RAMB36 owed to "
                                           "S14; and 59.5 on the post-flip composition train (#956, #957, #950, "
                                           "#954, #948, #584, #969, #973, #972), 141,616 B of rom and 100,096 B "
                                           "of sram, ctrl_plat at its measured 19,136 B, by the same rule: ROM "
                                           "debt of 3.5 RAMB36 owed to the hybrid XIP lane's issue; and 60.5 with "
                                           "#977's drain charge, "
                                           "sink index and lwSRP's end-station options composed on that train, "
                                           "145,448 B of rom, 1,064 B past the 144,384 B 59.5 holds, and 100,160 "
                                           "B of sram, ctrl_plat at its measured 19,200 B, by the same rule: ROM "
                                           "debt of 4.5 RAMB36 owed to the hybrid XIP lane's issue; still 60.5 with "
                                           "the kept list's and "
                                           "held table's last-octet sets (#977), 146,128 B of rom and 100,224 B "
                                           "of sram, ctrl_plat at its measured 19,264 B; and 61.0 with #977's "
                                           "delivery bound (one binding change or loss completion a delivery, "
                                           "none in a pass that carries a record alone) and the hot list "
                                           "relearned on it, 147,712 B of rom, 256 B past the 147,456 B 60.5 "
                                           "holds, and 100,224 B of sram, ctrl_plat at its measured 19,264 B, by "
                                           "the same rule: ROM debt of 5.0 RAMB36 owed to the hybrid XIP lane's "
                                           "issue; still 61.0 with contract 2.5 (#884) on dev-soft-core-optimisation "
                                           "287bf06f, 147,888 B of rom and 100,224 B of sram, ctrl_plat unchanged"),
}


def own_point(image: Image) -> str | None:
    """The LEDGERED point whose every symbol `image` carries at its listed size, or None: the entry the product SoC
    build plans it at (add_ctrl_memory, #923's ruling of 2026-11-16), every other image staying at the budget."""
    return next((name for name, point in LEDGERED.items()
                 if all(image.symbols.get(symbol, (0, None))[1] == size for symbol, size in point.symbols)), None)


def ledgered_tiles(image: Image, name: str) -> float:
    """The tiles LEDGERED[name] may plan, refused for any image that is not its point."""
    point = LEDGERED.get(name)
    if point is None:
        raise Refusal("budget", f"no ledgered point is named {name!r}; the ledger holds {sorted(LEDGERED)}")
    carried = {symbol: image.symbols.get(symbol, (0, None))[1] for symbol, _ in point.symbols}
    if carried != dict(point.symbols):
        raise Refusal("budget", f"the override {name!r} is for the {point.point} image alone, the one "
                      f"carrying {dict(point.symbols)}; this image carries {carried}")
    return point.tiles


def banks(need: int) -> tuple[int, ...]:
    """`need` bytes as power-of-two banks of whole granules, largest first."""
    granules = -(-need // GRANULE_BYTES)
    return tuple(GRANULE_BYTES << bit for bit in reversed(range(granules.bit_length()))
                 if granules >> bit & 1)


def _unpack(path: Path, data: bytes, layout: str, offset: int, what: str) -> tuple[int, ...]:
    """`struct.unpack_from`, refused by name when the field runs past the end of the file."""
    if offset + struct.calcsize(layout) > len(data):
        raise Refusal("elf truncated", f"{path}: the {what} at byte {offset} runs past the end "
                      f"of the {len(data)}-byte file")
    return struct.unpack_from(layout, data, offset)


def _string(path: Path, data: bytes, offset: int) -> str:
    """The NUL-terminated string at `offset`."""
    end = data.find(b"\0", offset)
    if end < 0:
        raise Refusal("elf truncated", f"{path}: the name at byte {offset} runs past the end "
                      f"of the {len(data)}-byte file")
    return data[offset:end].decode()


def read_elf(path: Path) -> Image:
    """The entry, allocated sections, symbols and load bytes of a little-endian RV32 ELF."""
    data = path.read_bytes()
    if data[:6] != b"\x7fELF\x01\x01":
        raise Refusal("elf class", f"{path} is not a little-endian ELF32 file")
    (_, machine, _, entry, phoff, shoff, _, _, phentsize, phnum, shentsize, shnum,
     shstrndx) = _unpack(path, data, "<HHIIIIIHHHHHH", 16, "ELF header")
    if machine != _EM_RISCV:
        raise Refusal("elf machine", f"{path} is not a RISC-V image")
    headers = [_unpack(path, data, "<10I", shoff + i * shentsize, f"section header {i}")
               for i in range(shnum)]
    programs = [_unpack(path, data, "<8I", phoff + i * phentsize, f"program header {i}")
                for i in range(phnum)]
    loads = [p for p in programs if p[0] == _PT_LOAD]
    for _, offset, _, _, filesz, _, _, _ in loads:
        if offset + filesz > len(data):
            raise Refusal("elf truncated", f"{path}: the {filesz} initial bytes at byte {offset} "
                          f"run past the end of the {len(data)}-byte file")
    names = headers[shstrndx][4]

    def lma(vma: int) -> int:
        """The load address of `vma`, through the segment that holds it."""
        for _, _, vaddr, paddr, _, memsz, _, _ in loads:
            if vaddr <= vma < vaddr + memsz:
                return paddr + vma - vaddr
        return vma

    sections, symbols = [], {}
    for name, kind, flags, addr, offset, size, link, _, _, entsize in headers:
        if flags & _SHF_ALLOC and size:
            sections.append(Section(_string(path, data, names + name), addr, lma(addr), size,
                                    kind != _SHT_NOBITS, bool(flags & _SHF_WRITE)))
        if kind == _SHT_SYMTAB:
            strings = headers[link][4]
            for at in range(offset, offset + size, entsize):
                st_name, value, st_size = _unpack(path, data, "<III", at, "symbol")
                if st_name:
                    symbols[_string(path, data, strings + st_name)] = (value, st_size)
    segments = tuple((p[3], data[p[1]:p[1] + p[4]]) for p in loads if p[4])
    return Image(entry, tuple(sections), symbols, segments)


def _carried(segments: tuple[tuple[int, bytes], ...], start: int, end: int) -> bool:
    """Whether the load segments' file bytes, which `rom_words` programs, cover [start, end)."""
    at = start
    for addr, data in sorted(segments, key=lambda segment: segment[0]):
        if addr <= at < addr + len(data):
            at = addr + len(data)
    return at >= end


def _overlap(rule: str, spans: list[tuple[int, int, str]]) -> None:
    """Refuse the first two of `spans` ([start, end) and name) that share an address."""
    spans = sorted(spans)
    for (start, end, name), (other, _, second) in zip(spans, spans[1:]):
        if other < end:
            raise Refusal(rule, f"{second} at 0x{other:08x} lies inside {name} "
                          f"[0x{start:08x}, 0x{end:08x}) ({rule})")


def check_map(image: Image, rom: Region = ROM, ram: Region = RAM) -> None:
    """The reset entry, every section inside its region, and no two sharing an address."""
    _overlap("regions", [(r.origin, r.end, r.name) for r in (rom, ram)])
    if image.entry != rom.origin:
        raise Refusal("entry address", f"the image enters at 0x{image.entry:08x}, not at the "
                      f"CPU's reset address 0x{rom.origin:08x}, the start of {rom.name}")
    if not any(s.loaded and s.vma <= image.entry < s.vma + s.size for s in image.sections):
        raise Refusal("entry bytes", f"no initial bytes at the reset address 0x{image.entry:08x}")
    if not _carried(image.segments, image.entry, image.entry + 4):
        raise Refusal("entry bytes", f"no load segment carries the first word at the reset address "
                      f"0x{image.entry:08x}, so {rom.name} would hold none there")
    for s in image.sections:
        home = next((r for r in (rom, ram) if r.holds(s.vma, s.vma + s.size)), None)
        if home is None:
            raise Refusal("outside regions", f"{s.name} [0x{s.vma:08x}, 0x{s.vma + s.size:08x}) "
                          f"is outside {rom.name} and {ram.name}")
        if s.loaded and not rom.holds(s.lma, s.lma + s.size):
            raise Refusal("loads outside rom", f"{s.name}'s initial bytes load at 0x{s.lma:08x}, "
                          f"outside {rom.name}, the only region the bitstream initialises")
        if s.loaded and not _carried(image.segments, s.lma, s.lma + s.size):
            raise Refusal("load coverage", f"{s.name}'s {s.size} initial bytes at 0x{s.lma:08x} are not all "
                          f"in the load segments' file bytes, the only bytes that program {rom.name}")
        if not s.loaded and home is rom:
            raise Refusal("nobits in rom", f"{s.name} reserves {rom.name}, which the firmware cannot write")
        if s.writable and home is rom:
            raise Refusal("writable in rom", f"{s.name} is writable and runs at 0x{s.vma:08x} in "
                          f"{rom.name}, which drops writes; it runs in {ram.name}, loaded from {rom.name}")
    _overlap("addresses", [(s.vma, s.vma + s.size, s.name) for s in image.sections])
    _overlap("initial bytes", [(s.lma, s.lma + s.size, s.name) for s in image.sections if s.loaded])


def plan(image: Image, rom: Region = ROM, ram: Region = RAM,
         budget: float = BUDGET_TILES, ledgered: str | None = None) -> Plan:
    """The banks the image needs, refused when its map is wrong or it exceeds the budget.

    `ledgered` names a LEDGERED point; its tiles replace the budget, and any
    image that is not that point is refused.
    """
    check_map(image, rom, ram)
    if ledgered is not None:
        budget = ledgered_tiles(image, ledgered)
    rom_end = max((s.lma + s.size for s in image.sections if s.loaded), default=rom.origin)
    ram_end = max((s.vma + s.size for s in image.sections if ram.holds(s.vma, s.vma + s.size)),
                  default=ram.origin)
    need = Plan(rom_end - rom.origin, ram_end - ram.origin,
                banks(rom_end - rom.origin), banks(ram_end - ram.origin), budget, ledgered)
    if need.tiles > budget:
        held = "" if ledgered is None else f" ledgered for {LEDGERED[ledgered].point}"
        raise Refusal("budget",
                      f"{need.tiles:g} RAMB36 ({rom.name} {need.rom_bytes} bytes in "
                      f"{sum(need.rom_banks)}, {ram.name} {need.ram_bytes} bytes in "
                      f"{sum(need.ram_banks)}) exceeds the {budget:g}-RAMB36 budget{held}")
    return need


def rom_words(image: Image, rom: Region = ROM) -> list[int]:
    """The initial contents of `rom` as little-endian 32-bit words."""
    end = max((addr + len(data) for addr, data in image.segments), default=rom.origin)
    contents = bytearray(end - rom.origin + -(end - rom.origin) % 4)
    for addr, data in image.segments:
        contents[addr - rom.origin:addr - rom.origin + len(data)] = data
    return list(struct.unpack(f"<{len(contents) // 4}I", contents))


def stage_bytes(shape: object) -> int:
    """The F1 store's stage for `shape`: its container plus one record header.

    The container is `scripts/nvm_klj3.py`'s own, the split placement's KLJ3
    over the shape's layout 3 record inventory (#823), so this reads the
    derivation the store's host tests grade against `nvm_shape.h`
    (NVM_STAGE_BYTES) rather than restating it.
    """
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    from nvm_klj3 import stage_bytes as klj3_stage
    return klj3_stage(shape)


def check_stage(image: Image, stage: int, shape: str) -> None:
    """Refuse an image whose staging buffer was built for another shape."""
    if STAGE_SYMBOL not in image.symbols:
        raise Refusal("stage symbol", f"the image has no {STAGE_SYMBOL}")
    size = image.symbols[STAGE_SYMBOL][1]
    if size != stage:
        raise Refusal("stage size", f"{STAGE_SYMBOL} is {size} bytes; the {shape} "
                      f"shape stages {stage}")


def regions_ld(rom: Region = ROM, ram: Region = RAM) -> str:
    """The MEMORY block `ctrl_split.ld` includes as regions.ld."""
    return ("MEMORY\n{\n"
            f"\t{rom.name} (rx) : ORIGIN = 0x{rom.origin:08x}, LENGTH = 0x{rom.size:08x}\n"
            f"\t{ram.name} (rwx) : ORIGIN = 0x{ram.origin:08x}, LENGTH = 0x{ram.size:08x}\n"
            "}\n")


def main(argv: list[str] | None = None) -> int:
    """Write regions.ld, or check one linked image and print its plan."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="command", required=True)
    regions = sub.add_parser("regions", help="write regions.ld into a directory")
    regions.add_argument("directory", type=Path)
    planned = sub.add_parser("plan", help="check a linked image and print its banks")
    planned.add_argument("elf", type=Path)
    planned.add_argument("--stage-bytes", type=int, help="the selected shape's staging buffer")
    planned.add_argument("--ledgered-point", choices=sorted(LEDGERED),
                         help="plan a ledgered point's image to its ledgered tiles; any other image is refused")
    args = ap.parse_args(argv)
    if args.command == "regions":
        (args.directory / "regions.ld").write_text(regions_ld())
        return 0
    try:
        image = read_elf(args.elf)
        if args.stage_bytes is not None:
            check_stage(image, args.stage_bytes, "requested")
        print(json.dumps(plan(image, ledgered=args.ledgered_point).summary(), indent=2))
    except Refusal as exc:
        print(f"REFUSED {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
