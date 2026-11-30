# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The memory test's ledgered points (#665): each override's own image, the images it must refuse, the
planted ledgers that widen one, and the out-of-context mapper's override.

`ctrl_memory.LEDGERED` lets seven images plan past the 56-RAMB36 budget, each only as its own point, under #665's
documented memory exceptions and the owner's rule of 2026-11-15 (#923's ruling of 2026-11-16). Since #584 gave each
8x8 STREAM_PORT_INPUT an AUDIO_CLUSTER (its eight more descriptors and names, the stage 656 B longer at 14,250 B), the
size fixture's 8x8 images plan 57.0 with one interface, its own point since then, and 61.5 with two (its arms' most),
the platform's 64.0 with two and 59.0 with one; on the post-flip composition train (#956, #957, #950, #954, #948,
#584, #969, #973, #972) the size fixture's 57.5 with one (its declaring-outputs arm) and 61.5 with two, the platform's
64.5 with two and 59.5 with one; with #977's drain charge, sink index and lwSRP's end-station options composed on that
train the size fixture's 58.0 with one and 62.0 with two, the platform's 64.5 with two and 60.5 with one; with #977's
last-octet sets of the kept list and the held table the size fixture's 58.5 with one and the platform's 65.0 with two;
with #977's pin of tsn-c-stack f71c8870 the size fixture's 62.5 with two; with #977's delivery bound the platform's
61.0 with one; with contract 2.5 (#884) on dev-soft-core-optimisation 287bf06f the platform's 65.5 with two
(#884's ruling of 2026-11-29, 08:58, item 2) and the size fixture's 59.0 with one (its declaring-outputs arm, by the
same rule: the 12:48 ruling, item 5), and the gPTP images 62.0 and 66.5 (the size fixture's) and 64.5 (the
platform's, one interface); each half a tile past its entry refused;
before it: at 8x8 with two interfaces the size fixture's at 60.5 RAMB36 (59.0 before GET_AS_PATH's read composed
with SRP's Talker declarations, #897, 59.5 before the map edits' commit through the EDIT window, #923, 60.0 before the
largest legal record's cut, #665) and the target platform's at 63.5 (60.5, the
owner's decision's cap of 2026-11-12, with SRP's Talker declarations, #895, and AECP's REBOOT, #871, 61.0 with the PHY
poll and its advertisement, #919, 61.5 on the composed flip train, #665, 62.0 with the commit, #923, 62.5 with the
StreamIDs held with their latest Talker kind, #925, 63.0 with each AAF Stream Input's format written into its
receive-monitor context, #946, and 63.5 with the Talkers SRP keeps for StreamIDs no binding holds, #969), and the
target platform's 8x8 image with one interface, a product image, at 58.5 (56.5 with the PHY poll, 57.0 on the composed
train, 57.5 with the commit, 58.0 with the largest legal record's cut and the hot list relearned on it, 58.5 with a
waiting SET_STREAM_FORMAT's check made again and the source port's Asking Failed, #950, #954, and 58.5 with the
Talkers SRP keeps, #969); each is refused
half a tile past. A measurement names its point, and the product SoC build plans an image at the point whose symbols it
carries (`ctrl_memory.own_point`; #665's ruling of 2026-11-17 keeps it for the composed train). A `Case` here is what
the ledger reads of one image. test_ctrl_memory.py writes each as an ELF, through the `write` callable every function
here takes, and grades what these return.
syn/ooc/ctrl_memory_ooc.py maps the platform's point only through `--ledgered`, so the ledger can map it
(#665 S9); `mapper_arms` grades that override and plants three defects in it.
"""

from __future__ import annotations

import contextlib
import dataclasses
import importlib
import io
import json
import shutil
import sys
import types
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import NamedTuple

import ctrl_memory

STAGE_1X1, STAGE_8X8 = 3454, 14250
FIXTURE, PLATFORM, PRODUCT = "8x8-two-interfaces", "platform-8x8-two-interfaces", "platform-8x8-one-interface"
#: The size fixture's 8x8 image with one interface, ledgered since #584 gave each 8x8 STREAM_PORT_INPUT a cluster.
FIXTURE1 = "8x8-one-interface"
#: the size fixture's 8x8 images built --with-gptp (#884's ruling of 2026-11-21, item 4), and sizeof(struct gptp_mbx)
#: in each, one and two interfaces (gptp/gptp_mbx.h)
GPTP1, GPTP2 = "8x8-one-interface-gptp", "8x8-two-interfaces-gptp"
IMG_GPTP_1, IMG_GPTP_2 = 1_104, 2_152
#: sizeof(struct ctrl_plat) in the platform's image at each point (plat/ctrl_plat.h), as ctrl_plat_image.py links
#: it: 1x1 with one and two interfaces, 8x8 with one and two (each two-interface one 64 B more with contract 2.5,
#: #884); and the 8x8 one-interface image built --with-gptp,
#: its point PRODUCT_GPTP (the gPTP adapter a member, CTRL_PLAT_GPTP; #884).
PLAT_1X1_1, PLAT_1X1_2, PLAT_8X8_1, PLAT_8X8_2 = 18_240, 20_032, 19_264, 22_080
PRODUCT_GPTP, PLAT_8X8_1_GPTP = "platform-8x8-one-interface-gptp", 20_480
#: the 8x8 two-interface image built --with-gptp, a PTP block an interface (#962, design (a)), and its ctrl_plat
PLATFORM_GPTP, PLAT_8X8_2_GPTP = "platform-8x8-two-interfaces-gptp", 24_256


class Case(NamedTuple):
    """What the ledger reads of an image, None leaving a symbol out: `nvm_stage`'s size, the size fixture's
    `image_allocation` in interfaces (8 bytes each), the platform's `ctrl_plat` size; the RAMB36 it plans; and the
    gPTP adapter's `image_gptp` size, None leaving it out."""

    stage: int
    interfaces: int | None
    plat: int | None
    tiles: float
    gptp: int | None = None


#: Each ledgered point's own image, at its ledgered tiles.
OWN = {FIXTURE: Case(STAGE_8X8, 2, None, 62.5), PLATFORM: Case(STAGE_8X8, None, PLAT_8X8_2, 65.5),
       PRODUCT: Case(STAGE_8X8, None, PLAT_8X8_1, 61.0), FIXTURE1: Case(STAGE_8X8, 1, None, 59.0),
       GPTP1: Case(STAGE_8X8, 1, None, 62.0, IMG_GPTP_1), GPTP2: Case(STAGE_8X8, 2, None, 66.5, IMG_GPTP_2),
       PRODUCT_GPTP: Case(STAGE_8X8, None, PLAT_8X8_1_GPTP, 64.5),
       PLATFORM_GPTP: Case(STAGE_8X8, None, PLAT_8X8_2_GPTP, 69.0)}
#: What the ledger must hold for each: the symbols that make an image that point, and its tiles.
HELD = {FIXTURE: (((ctrl_memory.STAGE_SYMBOL, STAGE_8X8), ("image_allocation", 16)), 62.5),
        PLATFORM: (((ctrl_memory.STAGE_SYMBOL, STAGE_8X8), ("ctrl_plat", PLAT_8X8_2)), 65.5),
        PRODUCT: (((ctrl_memory.STAGE_SYMBOL, STAGE_8X8), ("ctrl_plat", PLAT_8X8_1)), 61.0),
        FIXTURE1: (((ctrl_memory.STAGE_SYMBOL, STAGE_8X8), ("image_allocation", 8)), 59.0),
        GPTP1: (((ctrl_memory.STAGE_SYMBOL, STAGE_8X8), ("image_allocation", 8), ("image_gptp", IMG_GPTP_1)), 62.0),
        GPTP2: (((ctrl_memory.STAGE_SYMBOL, STAGE_8X8), ("image_allocation", 16), ("image_gptp", IMG_GPTP_2)), 66.5),
        PRODUCT_GPTP: (((ctrl_memory.STAGE_SYMBOL, STAGE_8X8), ("ctrl_plat", PLAT_8X8_1_GPTP)), 64.5),
        PLATFORM_GPTP: (((ctrl_memory.STAGE_SYMBOL, STAGE_8X8), ("ctrl_plat", PLAT_8X8_2_GPTP)), 69.0)}
#: (what, override, image), each refused by `budget`: the point half a tile past its tiles, its image's other
#: points at its tiles and within the budget, the other override's image, an image carrying one of its two
#: symbols, and names the ledger does not hold.
REFUSED = (
    ("its own image at 63.0 RAMB36, half a tile past its 62.5", FIXTURE, OWN[FIXTURE]._replace(tiles=63.0)),
    ("the size fixture's 1x1 one-interface image at 62.5", FIXTURE, Case(STAGE_1X1, 1, None, 62.5)),
    ("the size fixture's 1x1 two-interface image at 62.5", FIXTURE, Case(STAGE_1X1, 2, None, 62.5)),
    ("the size fixture's 8x8 one-interface image at 62.5", FIXTURE, Case(STAGE_8X8, 1, None, 62.5)),
    ("an 8x8 image with no image_allocation at 62.5", FIXTURE, Case(STAGE_8X8, None, None, 62.5)),
    ("the size fixture's 1x1 one-interface image within the budget", FIXTURE, Case(STAGE_1X1, 1, None, 56.0)),
    ("the platform's 8x8 two-interface image at 62.5", FIXTURE, OWN[PLATFORM]._replace(tiles=62.5)),
    ("its own image at 66.0 RAMB36, half a tile past its 65.5", PLATFORM, OWN[PLATFORM]._replace(tiles=66.0)),
    ("the platform's 1x1 one-interface image at 65.5", PLATFORM, Case(STAGE_1X1, None, PLAT_1X1_1, 65.5)),
    ("the platform's 1x1 two-interface image at 65.5", PLATFORM, Case(STAGE_1X1, None, PLAT_1X1_2, 65.5)),
    ("the platform's 8x8 one-interface image at 65.5", PLATFORM, Case(STAGE_8X8, None, PLAT_8X8_1, 65.5)),
    ("an image with the point's ctrl_plat and the 1x1 stage at 65.5", PLATFORM,
     Case(STAGE_1X1, None, PLAT_8X8_2, 65.5)),
    ("an 8x8 image with no ctrl_plat at 65.5", PLATFORM, Case(STAGE_8X8, None, None, 65.5)),
    ("the platform's 1x1 one-interface image within the budget", PLATFORM, Case(STAGE_1X1, None, PLAT_1X1_1, 56.0)),
    ("the size fixture's 8x8 two-interface image at 65.5", PLATFORM, OWN[FIXTURE]._replace(tiles=65.5)),
    ("its own image at 61.5 RAMB36, half a tile past its 61.0", PRODUCT, OWN[PRODUCT]._replace(tiles=61.5)),
    ("the platform's 1x1 one-interface image at 61.0", PRODUCT, Case(STAGE_1X1, None, PLAT_1X1_1, 61.0)),
    ("the platform's 1x1 two-interface image at 61.0", PRODUCT, Case(STAGE_1X1, None, PLAT_1X1_2, 61.0)),
    ("the platform's 8x8 two-interface image at 61.0", PRODUCT, OWN[PLATFORM]._replace(tiles=61.0)),
    ("an image with the point's ctrl_plat and the 1x1 stage at 61.0", PRODUCT,
     Case(STAGE_1X1, None, PLAT_8X8_1, 61.0)),
    ("an 8x8 image with no ctrl_plat at 61.0", PRODUCT, Case(STAGE_8X8, None, None, 61.0)),
    ("the size fixture's 8x8 one-interface image at 61.0", PRODUCT, Case(STAGE_8X8, 1, None, 61.0)),
    ("its own image at 59.5 RAMB36, half a tile past its 59.0", FIXTURE1, OWN[FIXTURE1]._replace(tiles=59.5)),
    ("the size fixture's 8x8 two-interface image at 59.0", FIXTURE1, OWN[FIXTURE]._replace(tiles=59.0)),
    ("the size fixture's 1x1 one-interface image at 59.0", FIXTURE1, Case(STAGE_1X1, 1, None, 59.0)),
    ("an 8x8 image with no image_allocation at 59.0", FIXTURE1, Case(STAGE_8X8, None, None, 59.0)),
    ("the platform's 8x8 one-interface image at 59.0", FIXTURE1, OWN[PRODUCT]._replace(tiles=59.0)),
    ("the platform's 8x8 one-interface gPTP image at 61.0", PRODUCT, OWN[PRODUCT_GPTP]._replace(tiles=61.0)),
    ("the size fixture's 8x8 two-interface image, a name the ledger does not hold", "1x1-one-interface",
     OWN[FIXTURE]),
    ("the image of the point it names, a name the ledger does not hold", "1x1-one-interface",
     Case(STAGE_1X1, 1, None, 56.5)),
    ("the platform's 8x8 two-interface image, a name the ledger does not hold", "platform-1x1-one-interface",
     OWN[PLATFORM]),
    ("the platform's 1x1 one-interface image, a name the ledger does not hold", "platform-1x1-one-interface",
     Case(STAGE_1X1, None, PLAT_1X1_1, 56.5)),
    ("its own image at 62.5 RAMB36, half a tile past its 62.0", GPTP1, OWN[GPTP1]._replace(tiles=62.5)),
    ("the size fixture's 8x8 one-interface image without gPTP at 62.0", GPTP1, Case(STAGE_8X8, 1, None, 62.0)),
    ("its image with an image_gptp of another size at 62.0", GPTP1, OWN[GPTP1]._replace(gptp=IMG_GPTP_1 + 64)),
    ("the 8x8 two-interface gPTP image at 62.0", GPTP1, OWN[GPTP2]._replace(tiles=62.0)),
    ("its own image at 67.0 RAMB36, half a tile past its 66.5", GPTP2, OWN[GPTP2]._replace(tiles=67.0)),
    ("the size fixture's 8x8 two-interface image without gPTP at 66.5", GPTP2, OWN[FIXTURE]._replace(tiles=66.5)),
    ("the 8x8 one-interface gPTP image at 66.5", GPTP2, OWN[GPTP1]._replace(tiles=66.5)),
    ("its own image at 65.0 RAMB36, half a tile past its 64.5", PRODUCT_GPTP, OWN[PRODUCT_GPTP]._replace(tiles=65.0)),
    ("the platform's 8x8 one-interface image without gPTP at 64.5", PRODUCT_GPTP, OWN[PRODUCT]._replace(tiles=64.5)),
    ("an image with the point's ctrl_plat and the 1x1 stage at 64.5", PRODUCT_GPTP,
     Case(STAGE_1X1, None, PLAT_8X8_1_GPTP, 64.5)),
    ("the size fixture's 8x8 one-interface gPTP image at 64.5", PRODUCT_GPTP, OWN[GPTP1]._replace(tiles=64.5)),
    ("its own image at 69.5 RAMB36, half a tile past its 69.0", PLATFORM_GPTP,
     OWN[PLATFORM_GPTP]._replace(tiles=69.5)),
    ("the platform's 8x8 two-interface image without gPTP at 69.0", PLATFORM_GPTP,
     OWN[PLATFORM]._replace(tiles=69.0)),
    ("the platform's 8x8 one-interface gPTP image at 69.0", PLATFORM_GPTP, OWN[PRODUCT_GPTP]._replace(tiles=69.0)),
)


def refusals(write: Callable[[Case], Path]) -> list[tuple[str, str, Callable[[], object]]]:
    """The `budget` rows of test_ctrl_memory.refusal_arms for the ledger: each point's own image planned without
    its override, then every REFUSED case under its override. Each attempt writes its image when it runs."""
    def attempt(case: Case, name: str | None = None) -> Callable[[], object]:
        """Plan `case` under the override `name`, looking `ctrl_memory` up when it runs, so a mutant is graded."""
        return lambda: ctrl_memory.plan(ctrl_memory.read_elf(write(case)), ledgered=name)
    return [*(("budget", f"the {name} point's image, {own.tiles} RAMB36, planned without its override", attempt(own))
              for name, own in OWN.items()),
            *(("budget", f"the {name} point's image with a ctrl_plat of another size, planned without an override",
               attempt(own._replace(plat=own.plat + 64))) for name, own in OWN.items() if name == PRODUCT),
            *(("budget", f"the {name} override on {what}", attempt(case, name)) for what, name, case in REFUSED)]


def facts(write: Callable[[Case], Path]) -> Iterator[tuple[bool, str]]:
    """(holds, what): each override plans its own image to its tiles, and `plan --ledgered-point` accepts that
    image and refuses, exit 2, every REFUSED case under the same override."""
    for name, own in OWN.items():
        what = f"the {name} override plans its own point's image"
        try:
            summary = ctrl_memory.plan(ctrl_memory.read_elf(write(own)), ledgered=name).summary()
        except Exception as exc:     # a refusal here is the failure this fact exists to name
            yield False, f"{what}: raised {type(exc).__name__} ({exc})"
            continue
        got = tuple(summary.get(key) for key in ("tiles", "budget_tiles", "ledgered", "ledgered_tiles"))
        yield got == (own.tiles, 56, name, own.tiles), (f"{what}: {own.tiles} RAMB36, against the 56-RAMB36 budget "
                                                        f"and its ledgered {own.tiles} ({got})")
        others = [case for _, override, case in REFUSED if override == name]
        codes = []
        for case in (own, *others):
            with contextlib.redirect_stdout(None), contextlib.redirect_stderr(None):
                codes.append(ctrl_memory.main(["plan", str(write(case)), "--ledgered-point", name]))
        yield codes == [0] + [2] * len(others), (f"`plan --ledgered-point {name}` accepts its point's image and "
                                                 f"refuses the {len(others)} cases its override must (exit codes "
                                                 f"{codes})")


def product_facts(write: Callable[[Case], Path], build: Callable[[Path], object]) -> Iterator[tuple[bool, str]]:
    """(holds, what): the product SoC build (`build`: milan_soc.add_ctrl_memory on a written image, its plan or the
    Refusal it raised) plans the product image at its entry's tiles by its symbols, and refuses it half a tile past
    and with a ctrl_plat of another size, each by `budget`."""
    own = OWN[PRODUCT]
    got = build(write(own))
    yield ((getattr(got, "ledgered", None), getattr(got, "tiles", None)) == (PRODUCT, own.tiles),
           f"the product SoC build plans the {PRODUCT} point's image at its {own.tiles} RAMB36 by its symbols ({got})")
    for what, case in (("half a tile past", own._replace(tiles=own.tiles + 0.5)),
                       ("with a ctrl_plat of another size", own._replace(plat=own.plat + 64))):
        got = build(write(case))
        yield (isinstance(got, ctrl_memory.Refusal) and got.rule == "budget",
               f"the product SoC build refuses the {PRODUCT} point's image {what} ({got})")
    # a SoC built --sw-gptp plans its gPTP image at that image's own entry, before the size fixture's (#884)
    for name in (GPTP1, GPTP2, PRODUCT_GPTP, PLATFORM_GPTP):
        own = OWN[name]
        got = build(write(own))
        yield ((getattr(got, "ledgered", None), getattr(got, "tiles", None)) == (name, own.tiles),
               f"the SoC build plans the {name} point's image at its {own.tiles} RAMB36 by its symbols ({got})")
        got = build(write(own._replace(tiles=own.tiles + 0.5)))
        yield (isinstance(got, ctrl_memory.Refusal) and got.rule == "budget",
               f"the SoC build refuses the {name} point's image half a tile past ({got})")


def planted() -> list[tuple[str, dict[str, ctrl_memory.Ledgered]]]:
    """The ledger as it is, each copy with one entry widened to another point or image, or past its ruled tiles.

    Every one must turn the test red with the ledger's pin set aside, by a fact above or a REFUSED row.
    """
    held = ctrl_memory.LEDGERED
    stage = (ctrl_memory.STAGE_SYMBOL, STAGE_8X8)
    edits = (("the platform's entry without its staging buffer", PLATFORM, {"symbols": (("ctrl_plat", PLAT_8X8_2),)}),
             ("the platform's entry without ctrl_plat", PLATFORM, {"symbols": (stage,)}),
             ("the platform's entry at the 8x8 one-interface ctrl_plat", PLATFORM,
              {"symbols": (stage, ("ctrl_plat", PLAT_8X8_1))}),
             ("the platform's entry at 66.0 RAMB36", PLATFORM, {"tiles": 66.0}),
             ("the size fixture's entry without image_allocation", FIXTURE, {"symbols": (stage,)}),
             ("the size fixture's entry at the platform's 65.5", FIXTURE, {"tiles": 65.5}),
             ("the size fixture's one-interface entry without image_allocation", FIXTURE1, {"symbols": (stage,)}),
             ("the size fixture's one-interface entry at 59.5 RAMB36", FIXTURE1, {"tiles": 59.5}),
             ("the size fixture's one-interface entry at the two-interface allocation", FIXTURE1,
              {"symbols": (stage, ("image_allocation", 16))}),
             ("the product entry without ctrl_plat", PRODUCT, {"symbols": (stage,)}),
             ("the product entry at the 1x1 one-interface ctrl_plat and stage", PRODUCT,
              {"symbols": ((ctrl_memory.STAGE_SYMBOL, STAGE_1X1), ("ctrl_plat", PLAT_1X1_1))}),
             ("the product entry at 61.5 RAMB36", PRODUCT, {"tiles": 61.5}),
             ("the product entry at the two-interface ctrl_plat", PRODUCT,
              {"symbols": (stage, ("ctrl_plat", PLAT_8X8_2))}),
             ("the one-interface gPTP entry without image_gptp", GPTP1, {"symbols": (stage, ("image_allocation", 8))}),
             ("the one-interface gPTP entry at 62.5 RAMB36", GPTP1, {"tiles": 62.5}),
             ("the two-interface gPTP entry without image_gptp", GPTP2,
              {"symbols": (stage, ("image_allocation", 16))}),
             ("the two-interface gPTP entry at 67.0 RAMB36", GPTP2, {"tiles": 67.0}),
             ("the product gPTP entry at the product image's ctrl_plat", PRODUCT_GPTP,
              {"symbols": (stage, ("ctrl_plat", PLAT_8X8_1))}),
             ("the product gPTP entry at 65.0 RAMB36", PRODUCT_GPTP, {"tiles": 65.0}),
             ("the two-interface platform gPTP entry at the two-interface image's ctrl_plat", PLATFORM_GPTP,
              {"symbols": (stage, ("ctrl_plat", PLAT_8X8_2))}),
             ("the two-interface platform gPTP entry at 69.5 RAMB36", PLATFORM_GPTP, {"tiles": 69.5}))
    return [(what, {**held, name: dataclasses.replace(held[name], **change)}) for what, name, change in edits]


#: Each planted defect of the mapper's override: (what, the edit of ctrl_memory_ooc.main, its replacement).
_OVERRIDE = "ledgered=points.get(tag))"
MAPPER_MUTANTS = (("the mapper's override ignored", _OVERRIDE, "ledgered=None)"),
                  ("the mapper's override on every image", _OVERRIDE, "ledgered=next(iter(points.values()), None))"),
                  ("the mapper's stray override accepted", "if stray:", "if False:"))


def mapper() -> types.ModuleType:
    """syn/ooc/ctrl_memory_ooc.py, imported when first asked for: it needs LiteX, which nothing else here does."""
    path = str(Path(__file__).resolve().parents[2] / "syn/ooc")
    if path not in sys.path:
        sys.path.insert(0, path)
    return importlib.import_module("ctrl_memory_ooc")


def _mapped(tmp: Path, label: str, *argv: str) -> tuple[object, dict]:
    """The mapper's main, looked up when it runs, on argv into its own directory: (exit status, its plans)."""
    out = tmp / f"ooc-{label}"
    shutil.rmtree(out, ignore_errors=True)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            status: object = mapper().main([str(out), *argv])
        except SystemExit as exc:     # argparse refuses an override whose tag names no image by exiting
            status = exc.code
    plans = out / "ctrl_memory_plan.json"
    return status, json.loads(plans.read_text()) if plans.exists() else {}


def mapper_facts(write: Callable[[Case], Path], tmp: Path) -> Iterator[tuple[bool, str]]:
    """(holds, what): the mapper refuses the platform's point without `--ledgered`, maps it at its tiles with it
    beside an image of exactly the budget planned with no override, and refuses the override on that other image
    and on a tag that names no image, each exit 2."""
    own, within = OWN[PLATFORM], write(Case(STAGE_1X1, None, None, 56.0))
    status, _ = _mapped(tmp, "bare", f"p={write(own)}")
    yield status == 2, f"the mapper refuses the {PLATFORM} image without --ledgered (exit {status})"
    status, plans = _mapped(tmp, "held", f"w={within}", f"p={write(own)}", "--ledgered", f"p={PLATFORM}")
    held = {tag: (plan.get("tiles"), plan.get("ledgered")) for tag, plan in plans.items()}
    yield (status == 0 and held == {"w": (56.0, None), "p": (own.tiles, PLATFORM)},
           f"--ledgered p={PLATFORM} maps that image at {own.tiles} RAMB36 and the other at 56.0 with no override "
           f"(exit {status}, {held})")
    for label, tag, what in (("other", "w", "on another image"), ("stray", "x", "whose tag names no image")):
        status, _ = _mapped(tmp, label, f"w={within}", "--ledgered", f"{tag}={PLATFORM}")
        yield status == 2, f"the mapper refuses the {PLATFORM} override {what} (exit {status})"


def mapper_arms(problems: list[str], check: Callable[[list[str], bool, str], None], tmp: Path,
                write: Callable[[Case], Path], rebuild: Callable[[str, str], Callable[..., object]]) -> None:
    """The mapper's facts through test_ctrl_memory.py's `check`; then, only when every fact held, each
    MAPPER_MUTANTS edit of its main, rebuilt by `rebuild(old, new)`, must turn a fact red."""
    before = len(problems)
    for holds, what in mapper_facts(write, tmp):
        check(problems, holds, what)
    if len(problems) != before:
        check(problems, False, "the mapper's mutants are not graded: its facts fail unmutated")
        return
    module = mapper()
    original = module.main
    for name, old, new in MAPPER_MUTANTS:
        try:
            rebuilt = rebuild(old, new)
        except LookupError as exc:
            check(problems, False, f"MUTANT '{name}': {exc}")
            continue
        module.main = rebuilt
        try:
            red = [what for holds, what in mapper_facts(write, tmp) if not holds]
        except Exception as exc:     # a mutant that breaks the mapper outright is caught too
            red = [f"the arm raised {type(exc).__name__}: {exc}"]
        finally:
            module.main = original
        check(problems, bool(red), f"MUTANT '{name}' (ooc override) is caught by the mapper's facts: "
                                   f"{red[0] if red else 'nothing went red'}")
