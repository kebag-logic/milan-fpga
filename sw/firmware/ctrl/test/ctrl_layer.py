# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""ctrl_layer.py - the hardware abstraction layer's include rules (#1098, CHI-P04 and CHI-P06).

The control firmware reaches its hardware only through the layer (hal/README.md). ctrl_boundary.py calls this module
with what the compiler read in every recorded compile (ctrl_capture.py), so no rule here depends on how a line of
source is written: a digraph, a macro, a split line, angle brackets and a header the build forces in are all one
file read by another.

THE PLACES. Each file of the control firmware and of the saved-state store, outside their tests, has one:

  above     everything not named below: it may read the C standard headers, headers above the layer or of the layer,
            the protocol stacks' and the shape headers the builder writes from the configuration (CHI-P06);
  layer     hal/, mbx/mbx_hal.h and the store's nvm_flash.h: standard headers, the layer, and a back end's port header;
  back end  every directory under plat/, and the store's plat/: standard headers, the layer, the SoC's generated
            headers and its own directory's, so that no port can call back into a protocol core (CHI-P04).

A back end's entry, plat/<back end>/ctrl_plat_main.c, is the composition root: it fills the boot's environment from
the bus map and calls the boot, so it is not judged. plat/ctrl_cc.h, the compiler header, is every place's.

THE RULES, each finding named "layer:":

  read       what a file's own #include line reads, by the compiler's record of the compile;
  asked      expanded include requests in the recorded preprocessing (-E -dI), including a header whose guard
             the compile has met before; the same defines and flags as the compile apply;
  first      what a build's command line has a file read first (-include): nothing but THE FORCED HEADERS;
  through    what a file above the layer or in it reads through a back end's header: nothing but THE DOORS;
  compiled   a file of a place no recorded compile reads (THE UNREAD aside): nothing is known of it, so it is refused;
  assembler  an assembler's own .include or .incbin, which the compiler does not report.
"""
from __future__ import annotations

import re
import subprocess
import tempfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ctrl_boundary import Places
    from ctrl_capture import Deps

#: The trees judged, from a checkout root: the control firmware's and the saved-state store's.
TREES = ("sw/firmware/ctrl", "sw/firmware/ctrl_nvm")
#: The files judged, by suffix.
SOURCES = frozenset({".c", ".h", ".S"})
#: The tests' equipment in both trees, which is not judged: the host's model of the fabric, and the tests.
EQUIPMENT = ("ctrl/test/", "ctrl/host/", "ctrl_nvm/test/", "ctrl_nvm/host/")
#: Public protocol headers, relative to a checkout root. Other vendor trees are unknown.
STACK_HEADERS = ("third_party/tsn-c-stack/include/",
                 "third_party/lwSRP/src/include/shish_lan/")
#: The legacy SRP allocation and clock interfaces.
STACK_PORTS = frozenset({"third_party/lwSRP/src/ports/alloc.h",
                         "third_party/lwSRP/src/ports/timer.h"})
#: The layer beside its directory: the port headers that live with their users.
LAYER = frozenset({"ctrl/mbx/mbx_hal.h", "ctrl_nvm/nvm_flash.h"})
#: The compiler header.
COMPILER = "ctrl/plat/ctrl_cc.h"
#: The mailbox contract, which gen_mailbox.py writes; the two-interface tests and images read a variant of it.
CONTRACT = "ctrl/mbx/mbx_contract.h"
#: The file of a back end's directory that is its image's entry.
ENTRY = "ctrl_plat_main.c"
#: How the name of a port header ends: the header a back end supplies on the include path for a port of the layer.
PORT_SUFFIX = "_port.h"
#: The bus map, which ctrl_plat_gen.py writes from the SoC's csr.csv.
BUS_MAP = "ctrl_plat_map_gen.h"
#: The shape headers the builder writes from the configuration.
SHAPES = frozenset({"adp_entity_gen.h", "aecp_entity_gen.h", "srp_entity_gen.h", "ctrl_plat_policy_gen.h",
                    "nvm_shape_gen.h"})
#: The C standard headers the firmware may read.
STANDARD = frozenset({"assert.h", "stdarg.h", "stdbool.h", "stddef.h", "stdint.h", "stdio.h", "string.h"})

#: What each place may read, by the kind of the file read (Layer.kind).
MAY_READ = {
    "above": frozenset({"standard", "compiler", "above", "layer", "stack", "shape"}),
    "layer": frozenset({"standard", "compiler", "layer", "port"}),
    "back end": frozenset({"standard", "compiler", "layer", "soc", "own"}),
}
#: The words a refused kind is reported in.
WHY = {
    "above": "a header above the layer",
    "back end": "a back end's header",
    "equipment": "the tests' equipment",
    "layer": "a header of the layer",
    "map": "the SoC's bus map, which only an image's entry reads",
    "port": "a port header a back end supplies, which only the layer reads",
    "shape": "a shape header of the configuration, above the layer",
    "soc": "an SoC header",
    "stack": "a header of a protocol stack, above the layer",
    "unknown": "no header of the firmware, its stacks, the C standard's list or the builder's",
}

#: THE FORCED HEADERS: what a build has a file read before its first line, and why.
#: By the file: the mailbox window's bus address, for the two units that make its accesses in place, and the host
#: tests' windows, which stand in for it.
FORCED = frozenset({(unit, header) for unit in ("ctrl/mbx/mbx.c", "ctrl/plat/litex_vexii/mbx_plat_mmio.c")
                    for header in ("ctrl_mbx_port.h", "mmio_window.h", "mmio_dma.h")})
#: For every file: the SRP shape, which the builders give each unit of an image alike (srp_arms.prepared), and the
#: two-interface variant of the mailbox contract, which a host arm puts before the checkout's own.
FORCED_ALL = frozenset({"srp_entity_gen.h", "mbx_contract.h"})
#: THE DOORS: a back end's header that a file above it reads through the layer, and each file it brings along.
DOORS = frozenset({("ctrl_plat_cpu_port.h", "soc.h")})
#: The one read from above the layer into the tests' equipment: THE HOST PLATFORM's shape figures (#983), which
#: ctrl_loop.h takes in place of THE SHAPES under that platform's own guard. No image defines the guard.
#: And the flash port's of the saved-state shape, for the journal's place and size, outside which it writes nothing.
ALLOWED = frozenset({("ctrl/loop/ctrl_loop.h", "ctrl/host/ctrl_loop_host.h"),
                     ("ctrl_nvm/plat/nvm_flash_litespi.c", "ctrl_nvm/nvm_shape.h")})
#: THE UNREAD: a header no recorded build reads, with what it may ask for beside the C standard headers. The generated
#: host interface contract, constants alone, is the benches' and the bus map generator's. The store's own shape header
#: hands on the SoC's; every builder here writes its own from the configuration instead.
UNREAD = {"ctrl/chi/chi_contract.h": frozenset(), "ctrl_nvm/plat/nvm_shape_gen.h": frozenset({"generated/soc.h"})}

#: The verbs of the rules read and asked in a finding.
READS, ASKS = " reads ", " asks for "
#: An assembler's own include, which no compiler reports.
ASSEMBLER_READS = re.compile(r"\.(?:include|incbin)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Compile:
    """One compiled source: its path, what the compile read (its dependency list), and what the compiler reads and
    searches on its own."""

    source: str
    deps: Deps
    implementation: tuple[str, ...]
    search: tuple[str, ...] = ()


@lru_cache(maxsize=None)
def asked(text: str, assembler: bool) -> tuple[str, ...]:
    """Every name a file's #include lines ask for, by the compiler: preprocessed alone with an empty directory for its
    include path, no name is found, and -MG lists each as it is written. What such a pass lacks, a macro its build
    gives or another header defines, is an error that ends no list; a pass that fails without one is no answer."""
    words = ["gcc", "-nostdinc", "-I.", "-M", "-MG", "-MT", "file", "-w", "-x",
             "assembler-with-cpp" if assembler else "c", "-"]
    with tempfile.TemporaryDirectory(prefix="ctrl-layer-") as empty:
        made = subprocess.run(words, cwd=empty, input=text, capture_output=True, text=True, check=False)
    if made.returncode and not made.stdout.startswith("file:"):
        raise ValueError(f"the compiler does not list what a file asks for: {made.stderr[:200]}")
    return tuple(word for word in made.stdout.replace("\\\n", " ").split()[1:] if word != "-")


@dataclass
class Layer:
    """The trees judged, in every checkout root (a control's copy before the checkout)."""

    places: Places
    files: dict[str, Path] = field(default_factory=dict)
    known: dict[str, str] = field(default_factory=dict)
    kinds: dict[tuple[str, str, tuple[str, ...]], str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Every file judged, by its name from sw/firmware; a control's copy stands before the checkout's own."""
        for root in self.places.roots:
            for tree in TREES:
                for path in (root / tree).rglob("*"):
                    rel = path.relative_to(root / "sw/firmware").as_posix()
                    if path.suffix in SOURCES and path.is_file():
                        self.files.setdefault(rel, path)

    def rel(self, path: str) -> str:
        """A file's name from sw/firmware, or "" for none of the trees', worked out once."""
        if path not in self.known:
            self.known[path] = self.located(path)
        return self.known[path]

    def located(self, path: str) -> str:
        """rel, worked out. A builder's copy of a tree outside every root (a two-interface image's) is known by its
        path's end, and its variant of the mailbox contract by name, wherever the generator wrote it."""
        root, inside = self.places.located(path)
        if root is not None:
            inside = inside.removeprefix("sw/firmware/")
            return inside if inside in self.files else ""
        parts = path.split("/")
        if parts[-1] == Path(CONTRACT).name:
            return CONTRACT
        tails = ("/".join((tree.rsplit("/", 1)[1], *parts[at:])) for at in range(1, len(parts)) for tree in TREES)
        return next((tail for tail in tails if tail in self.files), "")

    @staticmethod
    def place(rel: str) -> str:
        """The place of a file of the trees (THE PLACES), or "entry" or "equipment"."""
        tree, *inside = rel.split("/")
        if rel.startswith(EQUIPMENT):
            return "equipment"
        if back_end(rel):
            return "entry" if inside[-1] == ENTRY else "back end"
        return "layer" if inside[0] == "hal" or rel in LAYER else "above"

    def kind(self, path: str, includer: str, implementation: tuple[str, ...]) -> str:
        """The kind of a file read, for the file that reads it, worked out once for each back end's directory."""
        key = (path, back_end(includer), implementation)
        if key not in self.kinds:
            self.kinds[key] = self.classify(*key)
        return self.kinds[key]

    def classify(self, path: str, reader: str, implementation: tuple[str, ...]) -> str:
        """kind, worked out: a back end's header is "own" to its own directory, `reader`."""
        name, rel = Path(path).name, self.rel(path)
        if self.places.kind(path, implementation) == "implementation":
            return "standard" if name in STANDARD else "unknown"
        if Path(path).parent.name == "generated":
            return "soc"
        if rel == COMPILER:
            return "compiler"
        if rel and self.place(rel) in ("above", "layer", "equipment"):
            return self.place(rel)
        if rel and back_end(rel) == reader:
            return "own"
        if name in SHAPES:
            return "shape"
        if name == BUS_MAP:
            return "map"
        if name.endswith(PORT_SUFFIX) and back_end(rel):
            return "port"
        if rel:
            return "back end"
        root, inside = self.places.located(path)
        if root is not None and (inside.startswith(STACK_HEADERS) or inside in STACK_PORTS):
            return "stack"
        return "unknown"

    def refused(self, includer: str, path: str, implementation: tuple[str, ...]) -> str:
        """Why the file `includer` of the trees may not read `path`, or ""."""
        kind = self.kind(path, includer, implementation)
        where = self.place(includer)
        if where not in MAY_READ or kind in MAY_READ[where] or (includer, self.rel(path)) in ALLOWED:
            return ""
        return WHY[kind]


def back_end(rel: str) -> str:
    """The back end's directory a file of the trees lies in, or "": every directory under plat/, and the store's own
    plat/, whose one back end is the soft core's flash port."""
    parts = rel.split("/")
    if parts[:2] == ["ctrl_nvm", "plat"]:
        return "ctrl_nvm/plat"
    return "/".join(parts[:3]) if parts[:2] == ["ctrl", "plat"] and len(parts) > 3 else ""


def chains(made: Compile) -> Iterator[tuple[str, ...]]:
    """Each file a compile's own #include lines read, at the end of the files that lead to it from the source."""
    stack = [made.source]
    for depth, index in made.deps.tree:
        del stack[depth:]
        stack.append(made.source if index < 0 else made.deps.files[index])
        yield tuple(stack)


def named(layer: Layer, path: str) -> str:
    """A file read, as a finding names it: from sw/firmware, an SoC's header with its directory, or by its name."""
    parts = Path(path).parts
    return layer.rel(path) or "/".join(parts[-2:] if parts[-2] == "generated" else parts[-1:])


#: The compiler's line markers and expanded include requests (-E -dI).
MARKER = re.compile(r'^# \d+ "([^"]+)"')
INCLUDE = re.compile(r'^#include ([<"])([^>"]+)[>"]')


def requested(layer: Layer, made: Compile) -> Iterator[str]:
    """Judge direct requests and assembler reads under the recorded compile's flags and macro state.

    -dI prints even a request satisfied by a guard; line markers name its reader. This is a mistake detector,
    not a defence against deliberately hidden input. Unknown capture formats fail closed.
    """
    if not made.deps.preprocessed:
        yield f"{layer.rel(made.source) or Path(made.source).name} has no recorded preprocessed input"
        return
    reader = made.source
    for line in made.deps.preprocessed.splitlines():
        if marker := MARKER.match(line):
            reader = str((Path(made.deps.cwd) / marker[1]).resolve())
            continue
        rel = layer.rel(reader)
        if not rel or layer.place(rel) not in MAY_READ:
            continue
        if made.source.endswith(".S") and ASSEMBLER_READS.search(line):
            yield f"{rel} has the assembler read a file, which no compiler reports"
        if include := INCLUDE.match(line):
            other = request_file(made, reader, include[2], include[1] == '"')
            if other and (why := layer.refused(rel, other, made.implementation)):
                yield f"{rel}{ASKS}{named(layer, other)}: {why}"


def request_file(made: Compile, reader: str, name: str, quoted: bool) -> str:
    """Use a recorded edge; guarded repeats search beside a quoted reader before the compile's include path."""
    edges = [path for parent, path in made.deps.edges(made.source)
             if parent == reader and (path == name or path.endswith("/" + name))]
    if len(set(edges)) == 1:
        return edges[0]
    folders = (str(Path(reader).parent), *made.search) if quoted else made.search
    for folder in folders:
        path = str((Path(folder) / name).resolve())
        if path in made.deps.files:
            return path
    return ""


def of_compile(layer: Layer, made: Compile) -> Iterator[str]:
    """The findings of one compile: the rules read, through and first."""
    own = made.implementation
    yield from requested(layer, made)
    lines = set()
    for chain in chains(made):
        lines.add(chain[-1])
        rels = [layer.rel(path) for path in chain]
        if rels[-2] and (why := layer.refused(rels[-2], chain[-1], own)):
            yield f"{rels[-2]}{READS}{named(layer, chain[-1])}: {why}"
        judged = [at for at, rel in enumerate(rels) if rel and layer.place(rel) in ("above", "layer")]
        door = judged[-1] + 1 if judged else len(chain)
        if door < len(chain) - 1 and layer.kind(chain[door], "", own) in ("port", "shape", "back end") and \
                layer.kind(chain[-1], "", own) in ("soc", "map", "back end", "port", "unknown") and \
                (Path(chain[door]).name, Path(chain[-1]).name) not in DOORS:
            yield (f"{rels[door - 1]} reads {named(layer, chain[-1])} through {Path(chain[door]).name}, "
                   "which is no door of the layer's list")
    source = layer.rel(made.source)
    if source and layer.place(source) in MAY_READ:
        for path in made.deps.files:
            name = Path(path).name
            if path not in lines and layer.places.kind(path, own) != "implementation" and \
                    name not in FORCED_ALL and (source, name) not in FORCED:
                yield f"{source} is made to read {named(layer, path)} first, by the build's command line"


#: Files of the trees read by at least one recorded compile.
Beside = set[str]


def beside(places: Places, compiles: Iterable[Compile]) -> Beside:
    """The known files, for the rule that refuses uncompiled source."""
    layer = Layer(places)
    return {rel for made in compiles for path in (made.source, *made.deps.files) if (rel := layer.rel(path))}


def of_files(layer: Layer, read: Beside) -> Iterator[str]:
    """Refuse uncompiled files, except the named standalone headers with their limited include list."""
    for rel, path in sorted(layer.files.items()):
        if layer.place(rel) not in MAY_READ:
            continue
        if rel not in read:
            names = asked(path.read_text(encoding="utf-8"), path.suffix == ".S")
            if not (rel in UNREAD and (STANDARD | UNREAD[rel]).issuperset(names)):
                yield f"{rel} is read by no recorded compile, so nothing is known of what it includes"


def findings(places: Places, judged: Iterable[Compile], read: Beside | None) -> list[str]:
    """Every distinct finding in the judged compiles, and optionally the uncompiled files."""
    layer = Layer(places)
    found = {line for made in judged for line in of_compile(layer, made)}
    if read is not None:
        found.update(of_files(layer, read))
    return [f"layer: {line}" for line in sorted(found)
            if ASKS not in line or line.replace(ASKS, READS) not in found]
