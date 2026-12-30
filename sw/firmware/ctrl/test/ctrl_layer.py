# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""ctrl_layer.py - the hardware abstraction layer's include rules (#1098, CHI-P04 and CHI-P06).

The control firmware reaches its hardware only through the layer (hal/README.md): the headers in hal/, the mailbox
bus port mbx/mbx_hal.h, and the saved-state media port the store declares (ctrl_nvm/nvm_flash.h). A back end
implements the ports: plat/litex_vexii/ on the soft-core SoC, and host/, the fabric's C model the host tests run on.
Everything else in the tree is above the layer.

This module reads every #include of the tree outside test/ and host/ (the host tests' equipment) and resolves it to
a kind of header, then holds the rule of the place the including file sits in:

  above     a standard C header, a header above the layer or of the layer, a header of the pinned stacks, or a
            shape header the builder writes from the configuration: never an SoC header, the SoC's bus map, a back
            end's header or a port header the back end supplies (CHI-P06);
  layer     a standard C header, another header of the layer, the compiler header plat/ctrl_cc.h, or a port header
            the back end supplies;
  back end  a port's implementation in plat/litex_vexii/: a standard C header, the layer, the SoC's generated
            headers or its own back end's headers, and nothing above the layer, so no port can call back into a
            protocol core (CHI-P04). The image's entry, ctrl_plat_main.c, is the composition root: it fills the
            boot's environment from the bus map and calls the boot, so it is not read.

What the check cannot read it refuses: an include in any form but the plain one (a macro's, one split over lines,
one with a comment inside), an included file of the tree with another suffix, and a tree without a file of one of
the places.
"""
from __future__ import annotations

import re
from pathlib import Path

#: The check names a finding carries: the rule above the layer and in it, and the ports' rule.
ABOVE_CHECK = "Portable.NoPlatformHeaderAboveTheLayer"
PORT_CHECK = "Portable.NoPortReachesAboveTheLayer"

#: The layer: its directory, and the port headers that live beside their users.
LAYER_DIR = "hal"
LAYER_FILES = frozenset({"mbx/mbx_hal.h"})
#: The saved-state media port, which the store declares in its own tree.
NVM_LAYER = frozenset({"nvm_flash.h"})
#: The soft-core back end, and every back end's directory.
BACK_END = "plat/litex_vexii"
BACK_ENDS = (BACK_END, "host")
#: The soft-core image's entry, the composition root.
ENTRY = f"{BACK_END}/ctrl_plat_main.c"
#: The files read, by suffix.
READ = frozenset({".c", ".h", ".S"})
#: The directories not read: the host tests' equipment and the fabric's model they link.
NOT_READ = ("test", "host")
#: The compiler header, which the layer's record mover uses as the mailbox driver does.
COMPILER_HEADER = "plat/ctrl_cc.h"

#: The port headers a back end supplies on the include path, which only the layer includes.
PORT_SUPPLIED = frozenset({"ctrl_plat_uart_port.h", "ctrl_plat_cpu_port.h"})
#: The shape headers the builder writes from the configuration, which every target compiles alike, and the saved-
#: state shape a target generates (ctrl_nvm/nvm_shape.h), which predates the layer and is read where the store's
#: shape is.
SHAPES = frozenset({"adp_entity_gen.h", "aecp_entity_gen.h", "srp_entity_gen.h", "ctrl_plat_policy_gen.h",
                    "nvm_shape_gen.h"})
#: The SoC's bus map, which ctrl_plat_gen.py writes from the SoC's csr.csv and the image's entry alone reads.
BUS_MAP = frozenset({"ctrl_plat_map_gen.h"})
#: The C standard headers the tree includes.
STANDARD = frozenset({"stdbool.h", "stddef.h", "stdint.h", "stdarg.h", "string.h", "assert.h", "stdio.h"})
#: The one include from above the layer into a back end, and why it is not a port: THE HOST PLATFORM's shape
#: figures (#983), constants that ctrl_loop.h takes in place of THE SHAPES only under that platform's own guard,
#: which no image of this repository defines.
ALLOWED = frozenset({("loop/ctrl_loop.h", "host/ctrl_loop_host.h")})

#: What each place may include, by kind of header (resolve()).
MAY_INCLUDE = {
    "above": frozenset({"standard", "above", "layer", "stack", "shape"}),
    "layer": frozenset({"standard", "layer", "port"}),
    "back end": frozenset({"standard", "layer", "soc", "own"}),
}
#: The words a refused kind is reported in.
WHY = {
    "soc": "an SoC header",
    "map": "the SoC's bus map, which only the image's entry reads",
    "back end": "a back end's header",
    "port": "a port header the back end supplies, which only the layer includes",
    "above": "a header above the layer",
    "stack": "a header of a protocol stack, above the layer",
    "shape": "a shape header of the configuration, above the layer",
    "own": "a header of the soft-core back end",
    "unread": "a form of include, or a file, this check does not read",
    "unknown": "no header of the firmware, its stacks or the builder's shapes",
}

INCLUDE = re.compile(r'^\s*#\s*include\s*([<"])([^>"]+)[>"]')
#: Any include, whatever its form: one INCLUDE does not match is refused.
ANY_INCLUDE = re.compile(r"#\s*include")


def includes(path: Path) -> list[tuple[int, str, str]]:
    """Each #include of a file: its line, its delimiter ('<' or '"') and the name it gives; an include of
    another form has no delimiter, and its line for a name."""
    found = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        match = INCLUDE.match(line)
        if match:
            found.append((number, match.group(1), match.group(2)))
        elif ANY_INCLUDE.search(line):
            found.append((number, "", line.strip()))
    return found


def place(rel: str) -> str:
    """Where a file of the tree sits: 'layer', 'back end' or 'above'."""
    if rel.startswith(LAYER_DIR + "/") or rel in LAYER_FILES:
        return "layer"
    if any(rel.startswith(d + "/") for d in BACK_ENDS):
        return "back end"
    return "above"


def beside(including: str, name: str) -> str | None:
    """The tree's path a quoted include names beside its including file, with '.' and '..' taken as the compiler
    takes them, or None where the name leaves the tree."""
    parts: list[str] = []
    for part in (Path(including).parent / name).parts:
        if part == "..":
            if not parts:
                return None
            parts.pop()
        elif part != ".":
            parts.append(part)
    return "/".join(parts)


class Tree:
    """The firmware tree an include resolves in, with the stacks' and the store's include directories."""

    def __init__(self, src: Path, others: tuple[Path, ...]) -> None:
        """`src` the control firmware's tree; `others` the include directories of the stacks and the store."""
        self.src = src
        self.others = others
        self.by_name: dict[str, list[str]] = {}
        for path in sorted(src.rglob("*.h")):
            rel = path.relative_to(src).as_posix()
            if rel.split("/", 1)[0] != "test":
                self.by_name.setdefault(path.name, []).append(rel)

    def resolve(self, including: str, delimiter: str, name: str) -> tuple[str, str]:
        """The kind of header one include names, and the tree's file it resolves to ('' for none). A quoted name
        is looked for beside the including file first, as the compiler does, then by its name in the tree."""
        if not delimiter:
            return "unread", ""
        if name in STANDARD and delimiter == "<":
            return "standard", ""
        if delimiter == "<":
            return "soc", ""
        rel = beside(including, name)
        if rel is not None and (self.src / rel).is_file():
            return (self.kind_of(rel) if Path(rel).suffix in READ else "unread"), rel
        if name in PORT_SUPPLIED:
            return "port", ""
        if name in SHAPES:
            return "shape", ""
        if name in BUS_MAP:
            return "map", ""
        rels = self.by_name.get(name, [])
        if rels:
            kinds = {self.kind_of(rel) for rel in rels}
            return ("layer" if "layer" in kinds else "above" if "above" in kinds else kinds.pop()), rels[0]
        if any((d / name).is_file() for d in self.others):
            return ("layer" if name in NVM_LAYER else "stack"), ""
        return "unknown", ""

    @staticmethod
    def kind_of(rel: str) -> str:
        """The kind of a header of the tree: its place, or 'own' for the soft-core back end's."""
        if rel.startswith(BACK_END + "/"):
            return "own"
        return place(rel)


def judge(tree: Tree, rel: str, delimiter: str, name: str) -> str | None:
    """Why one include breaks the rule of its file's place, or None."""
    kind, target = tree.resolve(rel, delimiter, name)
    where = place(rel)
    if kind in MAY_INCLUDE[where] or (rel, target) in ALLOWED:
        return None
    if where == "layer" and target == COMPILER_HEADER:
        return None
    if where == "above" and kind == "own":
        kind = "back end"
    return WHY[kind] + (f" ({target})" if target else "")


def findings(src: Path, others: tuple[Path, ...]) -> list[str]:
    """Every include of the tree that breaks its rule, one [FAIL] line each, named by its check."""
    tree = Tree(src, others)
    found = []
    places = {"above": ABOVE_CHECK, "layer": ABOVE_CHECK, "back end": PORT_CHECK}
    unseen = dict(places)
    for path in sorted(p for p in src.rglob("*") if p.suffix in READ and p.is_file()):
        rel = path.relative_to(src).as_posix()
        if rel.split("/", 1)[0] in NOT_READ or rel == ENTRY:
            continue
        check = places[place(rel)]
        unseen.pop(place(rel), None)
        for number, delimiter, name in includes(path):
            why = judge(tree, rel, delimiter, name)
            if why is not None:
                found.append(f"  [FAIL] {check}: {rel}:{number} includes {name}: {why}")
    found += [f"  [FAIL] {check}: the tree holds no file of the place '{where}'" for where, check in unseen.items()]
    return found
