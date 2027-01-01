#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Generate the census of clock-domain crossings: a .drawio master, .svg, .png.

Nothing in the drawing is written by hand. Both halves are parsed:

    hdl/**/*.sv      every instance of the four crossing primitives, with the
                     clock nets its port map connects
    sw/litex/*.py    every call that builds a crossing with a LiteX or Migen
                     part, in the product files: not test_* and gen_*
                     (scripts/soc_crossings.py)

A crossing built some other way cannot appear, and the drawing says so.

Usage:
    python3 docs/diagrams/cdc_census.gen.py              write the three files
    python3 docs/diagrams/cdc_census.gen.py --check      compare, write nothing
    python3 docs/diagrams/cdc_census.gen.py --selftest   planted changes must be seen
"""
import hashlib
import html
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

from png_artifact import render_svg_png, reviewed_png_current, update_pixel_manifest  # noqa: E402
from soc_crossings import SocCrossing, product_sources, soc_crossings  # noqa: E402

BASE = REPO / "docs" / "diagrams" / "cdc_census"
MANIFEST = REPO / "docs" / "diagrams" / "PNG_MANIFEST.json"
ARTIFACT_NAME = "docs/diagrams/cdc_census.png"
SOURCE_NAME = "docs/diagrams/cdc_census.drawio"
DRAWIO_HASH_KEY = "Milan-Drawio-SHA256"
SVG_HASH_KEY = "Milan-SVG-SHA256"
RASTER_WIDTH = 1900

#: primitive -> (the two clock ports, one-line contract)
PRIMS = {
    "cdc_pulse":     (("src_clk", "dest_clk"), "single-cycle pulse, toggle + synchroniser"),
    "cdc_handshake": (("src_clk", "dest_clk"), "wide payload, req/ack handshake"),
    "cdc_pair_fifo": (("wclk_i", "rclk_i"),    "async FIFO, gray-coded pointers"),
    "ptp_csr_sync":  (("aclk", "ts_clk"),      "CSR to PHC: value + toggled apply strobe"),
}


def esc(s: object) -> str:
    """One value as XML/SVG text: escaped, attribute-safe, str()-ed first."""
    return html.escape(str(s), quote=True)


def die(what: str) -> NoReturn:
    """Abort rather than draw a census the parse could not fill.

    A crossing this generator silently missed is exactly the defect the
    drawing exists to catch, so an unparsable source is a stop, never a
    shorter picture.
    """
    raise SystemExit(f"cdc_census.gen.py: cannot parse {what} — the source shape "
                     f"changed; fix this generator, do not hand-draw the census.")


def strip_comments(txt: str) -> str:
    """The SystemVerilog without its comments, so that an instance inside one
    is not counted as a live crossing. Every line keeps its number."""
    return re.sub(r"/\*.*?\*/|//[^\n]*", lambda comment: " " + "\n" * comment[0].count("\n"), txt, flags=re.S)


def uses(prim: str, body: str) -> list[int]:
    """Where `body` names this primitive, its own declaration left out."""
    declared = {m.end() for m in re.finditer(rf"\b(?:module|endmodule\s*:)\s+{prim}\b", body)}
    return [m.start() for m in re.finditer(rf"\b{prim}\b", body) if m.end() not in declared]


def bracket_end(text: str, at: int) -> int:
    """The offset after the round bracket that opens at `at`, others inside it included. 0 where none opens there, or
    where it does not close."""
    if not text.startswith("(", at):
        return 0
    depth = 0
    for mark in re.compile(r"[()]").finditer(text, at):
        depth += 1 if mark[0] == "(" else -1
        if depth == 0:
            return mark.end()
    return 0


def instance(body: str, at: int) -> tuple[str, str] | None:
    """(name, port map) of the instance whose primitive's name ends at `at`, or None for another form than
    `prim [#(...)] name (...);`. None too for one with a text in it: a text can hold a bracket or a port's name."""
    start = at
    if parameters := re.compile(r"\s*#\s*").match(body, at):
        at = bracket_end(body, parameters.end())
    name = re.compile(r"\s*(\w+)\s*").match(body, at)
    end = bracket_end(body, name.end()) if at and name else 0
    if not end or '"' in body[start:end] or not re.compile(r"\s*;").match(body, end):
        return None
    return name[1], body[name.end():end]


def net_of(port: str, port_map: str) -> str | None:
    """The net that `.port (net)` connects, empty for a port connected to nothing. None where the port is not written so
    exactly once, or only inside another port: a function called there can have an argument of the same name."""
    connections = list(re.finditer(rf"\.{port}\s*(?=\()", port_map))
    if len(connections) != 1:
        return None
    before = port_map[:connections[0].start()]
    if before.count("(") - before.count(")") != 1:
        return None
    opens = connections[0].end()
    return port_map[opens + 1:bracket_end(port_map, opens) - 1].strip()


def place(path: Path, root: Path, body: str, offset: int) -> str:
    """An offset in a file's text as `file:line`."""
    count = body.count("\n", 0, offset) + 1
    return f"{path.relative_to(root)}:{count}"


# --------------------------------------------------------------------------
# RTL side
# --------------------------------------------------------------------------
def rtl_crossings(root: Path) -> list[tuple[str, str, str, str, str, str]]:
    """[(module, instance, primitive, clk_a, clk_b, relpath)] over hdl/ below `root`."""
    rows = []
    for sv in sorted((root / "hdl").rglob("*.sv")):
        body = strip_comments(sv.read_text(errors="ignore"))
        m = re.search(r"^\s*module\s+(\w+)", body, re.M)
        owner = m.group(1) if m else sv.stem
        for prim, (ports, _doc) in PRIMS.items():
            for start in uses(prim, body):
                where = place(sv, root, body, start)
                found = instance(body, start + len(prim))
                if not found:
                    die(f"the use of {prim} at {where}")
                inst, port_map = found
                clocks = []
                for port in ports:
                    net = net_of(port, port_map)
                    if net is None:
                        die(f"the clock port {port} of {prim} {inst} at {where}, which must be written once, "
                            "as .port(net)")
                    if not net:
                        raise SystemExit(f"cdc_census.gen.py: the clock port {port} of {prim} {inst} at {where} is "
                                         "connected to nothing")
                    clocks.append(net)
                rows.append((owner, inst, prim, *clocks, str(sv.relative_to(root))))
    if not rows:
        die("any CDC primitive instantiation under hdl/")
    return sorted(rows)


# palette (fill, stroke)
BLUE = ("#E3F2FD", "#1565C0")
GREEN = ("#E8F5E9", "#2E7D32")
ORANGE = ("#FFF3E0", "#EF6C00")
PURPLE = ("#F3E5F5", "#6A1B9A")
GREY = ("#ECEFF1", "#455A64")
GOLD = ("#FFF8E1", "#F9A825")
RED = ("#FFEBEE", "#C62828")

PRIM_COLOUR = {"cdc_pulse": GREEN, "cdc_handshake": PURPLE,
               "cdc_pair_fifo": BLUE, "ptp_csr_sync": ORANGE}

COL_W, COL_GAP, MARGIN = 430, 26, 60
COLS = 3
HDR_H, LINE_H = 30, 16
#: The SoC box: its rows, and the height around them for the frame, the claim box and the margins.
SOC_LINE_H, SOC_FRAME_H, BELOW_CARDS_H = 18, 28, 250
W = MARGIN * 2 + COLS * COL_W + (COLS - 1) * COL_GAP


class Census:
    """The crossings of one tree, and where the drawing puts them."""

    def __init__(self, rtl: list[tuple[str, str, str, str, str, str]],
                 soc: list[SocCrossing]) -> None:
        self.rtl, self.soc = rtl, soc
        self.by_owner: dict[str, list[tuple[str, str, str, str]]] = {}
        for owner, inst, prim, ca, cb, _rel in rtl:
            self.by_owner.setdefault(owner, []).append((inst, prim, ca, cb))
        self.owners = sorted(self.by_owner, key=lambda o: (-len(self.by_owner[o]), o))
        self.place, self.stack_h = self._layout()
        self.height = 250 + self.stack_h + self.soc_h + BELOW_CARDS_H

    @property
    def soc_h(self) -> int:
        """The pixel height of the box with the SoC's rows."""
        return SOC_FRAME_H + len(self.soc) * SOC_LINE_H

    def owner_h(self, owner: str) -> int:
        """The pixel height one module's card needs: header, a line per crossing,
        and the bottom padding."""
        return HDR_H + len(self.by_owner[owner]) * LINE_H + 14

    def _layout(self) -> tuple[dict[str, tuple[int, int]], int]:
        """({owner: (x, y)}, tallest column) - cards dealt to the shortest column
        so the census stays one screen wide as crossings are added."""
        heights = [0] * COLS
        place = {}
        for owner in self.owners:
            column = heights.index(min(heights))
            place[owner] = (MARGIN + column * (COL_W + COL_GAP), 250 + heights[column])
            heights[column] += self.owner_h(owner) + 14
        return place, max(heights)


def svg(census: Census) -> str:
    """The rendered census: legend, one card per owning module, the SoC half
    and the claim about what the parse cannot see."""
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{census.height}" '
         f'viewBox="0 0 {W} {census.height}" font-family="Helvetica,Arial,sans-serif">',
         f'<rect width="{W}" height="{census.height}" fill="#FAFAFA"/>']
    o.append('<text x="40" y="52" font-size="30" font-weight="bold" fill="#263238">'
             f'Clock-domain crossings - the census ({len(census.rtl)} in the RTL, '
             f'{len(census.soc)} in the SoC sources)</text>')
    o.append('<text x="40" y="82" font-size="15" fill="#546E7A">GENERATED: every '
             'cdc_pulse / cdc_handshake / cdc_pair_fifo / ptp_csr_sync '
             'instantiation parsed out of hdl/**/*.sv with the clock nets its own '
             'port map connects, plus</text>')
    o.append('<text x="40" y="104" font-size="15" fill="#546E7A">'
             'every call in the product files of sw/litex (not test_*, gen_*) that builds a crossing with a '
             'LiteX or Migen part. The docs gate compares this drawing with the sources.</text>')

    # the primitive legend
    lx = MARGIN
    o.append(f'<text x="{lx}" y="{150}" font-size="17" font-weight="bold" '
             f'fill="#78909C">THE FOUR CROSSING PRIMITIVES OF THE RTL</text>')
    for i, (prim, (ports, doc)) in enumerate(PRIMS.items()):
        fill, stroke = PRIM_COLOUR[prim]
        n = sum(1 for r in census.rtl if r[2] == prim)
        x = lx + i * (COL_W * 3 + COL_GAP * 2) / 4
        o.append(f'<rect x="{x:.0f}" y="166" width="{(COL_W*3+COL_GAP*2)/4-14:.0f}" '
                 f'height="58" rx="8" fill="{fill}" stroke="{stroke}" '
                 f'stroke-width="2"/>')
        o.append(f'<text x="{x+12:.0f}" y="188" font-size="14" font-weight="bold" '
                 f'fill="#212121">{esc(prim)}  x{n}</text>')
        o.append(f'<text x="{x+12:.0f}" y="208" font-size="11.5" fill="#37474F">'
                 f'{esc(doc)}</text>')

    # one card per owning module
    for owner in census.owners:
        x, y = census.place[owner]
        h = census.owner_h(owner)
        o.append(f'<rect x="{x}" y="{y}" width="{COL_W}" height="{h}" rx="9" '
                 f'fill="#FFFFFF" stroke="#B0BEC5" stroke-width="1.8"/>')
        o.append(f'<text x="{x+12}" y="{y+21}" font-size="14" font-weight="bold" '
                 f'fill="#263238">{esc(owner)}</text>')
        for i, (inst, prim, ca, cb) in enumerate(census.by_owner[owner]):
            fill, stroke = PRIM_COLOUR[prim]
            ty = y + HDR_H + i * LINE_H + 12
            o.append(f'<rect x="{x+12}" y="{ty-10}" width="9" height="9" rx="2" '
                     f'fill="{fill}" stroke="{stroke}" stroke-width="1.4"/>')
            o.append(f'<text x="{x+28}" y="{ty}" font-size="11" '
                     f'font-family="monospace" fill="#37474F">'
                     f'{esc(inst)}: {esc(ca)} -&gt; {esc(cb)}</text>')

    # the SoC-generated half
    sy = 250 + census.stack_h + 20
    o.append(f'<text x="{MARGIN}" y="{sy}" font-size="17" font-weight="bold" '
             f'fill="#78909C">BUILT BY THE SOC SOURCES (sw/litex)</text>')
    bw = (W - 2 * MARGIN)
    o.append(f'<rect x="{MARGIN}" y="{sy+16}" width="{bw}" height="{census.soc_h}" '
             f'rx="9" fill="{GREY[0]}" stroke="{GREY[1]}" stroke-width="2"/>')
    for i, row in enumerate(census.soc):
        o.append(f'<text x="{MARGIN+16}" y="{sy+38+i*SOC_LINE_H}" font-size="11.5" '
                 f'font-family="monospace" fill="#263238">{esc(row.kind)}</text>')
        o.append(f'<text x="{MARGIN+196}" y="{sy+38+i*SOC_LINE_H}" font-size="11.5" '
                 f'font-family="monospace" fill="#37474F">{esc(row.name)}</text>')
        o.append(f'<text x="{MARGIN+470}" y="{sy+38+i*SOC_LINE_H}" font-size="11.5" '
                 f'fill="#546E7A">{esc(row.note)} ({esc(row.source)})</text>')

    # the claim
    cy = sy + 16 + census.soc_h + 22
    o.append(f'<rect x="{MARGIN}" y="{cy}" width="{bw}" height="98" rx="9" '
             f'fill="{RED[0]}" stroke="{RED[1]}" stroke-width="2"/>')
    o.append(f'<text x="{MARGIN+16}" y="{cy+26}" font-size="14.5" font-weight="bold" '
             f'fill="#B71C1C">What this census can and cannot show</text>')
    for i, s in enumerate([
        "It shows every use of the four primitives in hdl/**/*.sv, and every call in the product files of sw/litex "
        "(not test_*, gen_*) of a part that scripts/soc_crossings.py reads.",
        "It CANNOT show a crossing built some other way: inside a LiteX core, such as the FIFOs of LiteEth, or as "
        "a bare assignment between two clocked processes.",
        "RTL simulation cannot show metastability safety. The constraint files and the synthesis CDC report "
        "are for that."]):
        o.append(f'<text x="{MARGIN+16}" y="{cy+50+i*18}" font-size="12" '
                 f'fill="#B71C1C">{esc(s)}</text>')

    o.append('</svg>')
    return "\n".join(o)


@dataclass
class Box:
    """One draw.io vertex's mxGeometry, in the parent's coordinates."""
    x: float
    y: float
    w: float
    h: float


@dataclass
class Face:
    """How one draw.io vertex is painted and set: the mxCell style, grouped.

    Four of the five used to be adjacent positional arguments of the same two
    types, so `vertex(..., fill, stroke, fs, bold)` was four values a caller
    could permute without the generator noticing.
    """
    fill: str
    stroke: str
    fs: int = 12
    bold: bool = False
    align: str = "left"


def drawio(census: Census) -> str:
    """The editable master: one draw.io vertex per module card and per crossing."""
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']

    def vertex(nid: str, box: Box, label: str, face: Face,
               parent: str = "1") -> None:
        """Append one styled mxCell vertex to the cell list being built."""
        style = (f"rounded=1;whiteSpace=wrap;html=1;fillColor={face.fill};"
                 f"strokeColor={face.stroke};"
                 f"fontSize={face.fs};align={face.align};verticalAlign=top;"
                 f"spacingLeft=8;spacingTop=4;"
                 + ("fontStyle=1;" if face.bold else ""))
        cells.append(f'<mxCell id="{nid}" value="{esc(label)}" style="{style}" vertex="1" '
                     f'parent="{parent}"><mxGeometry x="{box.x}" y="{box.y}" width="{box.w}" '
                     f'height="{box.h}" as="geometry"/></mxCell>')

    vertex("title", Box(40, 20, 1500, 44),
           f"Clock-domain crossings - the census ({len(census.rtl)} in the RTL, "
           f"{len(census.soc)} in the SoC sources). GENERATED from hdl/**/*.sv + "
           f"sw/litex/*.py.", Face("none", "none", 20, True))
    for i, (prim, (_ports, doc)) in enumerate(PRIMS.items()):
        fill, stroke = PRIM_COLOUR[prim]
        n = sum(1 for r in census.rtl if r[2] == prim)
        vertex(f"p{i}", Box(MARGIN + i * 340, 160, 320, 60),
               f"{prim}  x{n}\n{doc}", Face(fill, stroke))
    # module cards, each carrying its crossings as child vertices
    for oi, owner in enumerate(census.owners):
        x, y = census.place[owner]
        h = census.owner_h(owner)
        vertex(f"m{oi}", Box(x, y, COL_W, h), owner,
               Face("#FFFFFF", "#B0BEC5", 13, True))
        for i, (inst, prim, ca, cb) in enumerate(census.by_owner[owner]):
            fill, stroke = PRIM_COLOUR[prim]
            vertex(f"m{oi}_{i}", Box(10, HDR_H + i * LINE_H - 2, COL_W - 20, LINE_H),
                   f"{inst}: {ca} -> {cb}", Face(fill, stroke, 10),
                   parent=f"m{oi}")
    sy = 250 + census.stack_h + 36
    vertex("soc", Box(MARGIN, sy, W - 2 * MARGIN, census.soc_h),
           "BUILT BY THE SOC SOURCES (sw/litex)\n"
           + "\n".join(f"{r.kind}  {r.name}  -  {r.note} ({r.source})" for r in census.soc),
           Face(GREY[0], GREY[1]))
    vertex("claim", Box(MARGIN, sy + census.soc_h + 12, W - 2 * MARGIN, 92),
           "What this census can and cannot show: it shows every use of the four primitives in hdl/**/*.sv, "
           "and every call in the product files of sw/litex (not test_*, gen_*) of a part that "
           "scripts/soc_crossings.py reads. It CANNOT show a crossing built some other way: inside a LiteX "
           "core, such as the FIFOs of LiteEth, or as a bare assignment between two clocked processes. RTL "
           "simulation cannot show metastability safety. The constraint files and the synthesis CDC report "
           "are for that.",
           Face(RED[0], RED[1]))
    body = "\n".join(cells)
    return (f'<mxfile host="app.diagrams.net"><diagram name="cdc-census">'
            f'<mxGraphModel dx="1600" dy="1000" grid="0" gridSize="10" guides="1" '
            f'tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" '
            f'pageWidth="{W}" pageHeight="{census.height}" math="0" shadow="0"><root>{body}</root>'
            f'</mxGraphModel></diagram></mxfile>')


def read_census(root: Path) -> Census:
    """The census of the sources below `root`."""
    try:
        return Census(rtl_crossings(root), soc_crossings(root))
    except ValueError as error:
        die(str(error))


def png_fields(svg_text: str, drawio_text: str) -> dict[str, str]:
    """The text the PNG carries, so that a gate can tell which two files it shows."""
    return {key: hashlib.sha256(text.encode("utf-8")).hexdigest()
            for key, text in ((SVG_HASH_KEY, svg_text), (DRAWIO_HASH_KEY, drawio_text))}


def write(census: Census) -> None:
    """Write the three files, and record the new raster for review."""
    svg_text, drawio_text = svg(census), drawio(census)
    BASE.with_suffix(".svg").write_text(svg_text, encoding="utf-8")
    BASE.with_suffix(".drawio").write_text(drawio_text, encoding="utf-8")
    render_svg_png(svg_text, BASE.with_suffix(".png"), RASTER_WIDTH, png_fields(svg_text, drawio_text))
    update_pixel_manifest(MANIFEST, ARTIFACT_NAME, SOURCE_NAME,
                          BASE.with_suffix(".png"), BASE.with_suffix(".drawio"))


def png_current(svg_text: str, drawio_text: str, png: Path) -> bool:
    """Whether `png` is the reviewed raster of these two files."""
    fields = png_fields(svg_text, drawio_text)
    with tempfile.TemporaryDirectory(prefix="cdc-census-png-") as directory:
        size = render_svg_png(svg_text, Path(directory) / "census.png", RASTER_WIDTH, fields)
    return reviewed_png_current(MANIFEST, ARTIFACT_NAME, SOURCE_NAME, png,
                                BASE.with_suffix(".drawio"), (size.width, size.height), fields)


def stale_texts(census: Census) -> list[str]:
    """The committed text files that differ from what this census draws."""
    drawn = {".svg": svg(census), ".drawio": drawio(census)}
    return [suffix for suffix, text in drawn.items()
            if not BASE.with_suffix(suffix).is_file()
            or BASE.with_suffix(suffix).read_text(encoding="utf-8") != text]


@dataclass(frozen=True)
class Plant:
    """One change to a copy of the sources. `refused` is the text the generator
    must stop with; without it the drawing must differ from the committed one."""
    label: str
    path: str
    old: str
    new: str
    refused: str = ""


DATAPATH = "hdl/milan/milan_datapath.sv"
SOC = "sw/litex/milan_soc.py"
PULSE = "  cdc_pulse zf_tick_cdc ("
RMON = "hdl/common/eth_event_counter/KL_mac_rmon_events.sv"
FF2 = "#(.DEST_SYNC_FF(2)) evt_cdc"
IRQ = "self.specials += MultiReg(held, csr_irq)"
PLANTS = (
    Plant("an RTL crossing added", DATAPATH, PULSE,
          "  cdc_pulse added_cdc (.src_clk (clk_audio_i), .dest_clk (axis_clk));\n" + PULSE),
    Plant("an RTL crossing taken out", DATAPATH, PULSE, "  own_pulse zf_tick_cdc ("),
    Plant("an RTL crossing on another clock", DATAPATH,
          ".dest_clk (axis_clk), .dest_rst_n (axis_resetn),\n    .dest_pulse (zf_tick_w)",
          ".dest_clk (clk_audio_i), .dest_rst_n (axis_resetn),\n    .dest_pulse (zf_tick_w)"),
    Plant("a parameter list that does not close", RMON, FF2, "#(.DEST_SYNC_FF((2)) evt_cdc",
          refused=f"the use of cdc_pulse at {RMON}:"),
    Plant("a bracket in a text that nothing closes", RMON, FF2, '#(.DEST_SYNC_FF(2), .NAME("(")) evt_cdc',
          refused=f"the use of cdc_pulse at {RMON}:"),
    Plant("a text with brackets that pair with the list's own", RMON, FF2, '#(.DEST_SYNC_FF(2), .NAME(")(")) evt_cdc',
          refused=f"the use of cdc_pulse at {RMON}:"),
    Plant("an array of instances", RMON, FF2, FF2 + " [1:0]", refused=f"the use of cdc_pulse at {RMON}:"),
    Plant("two instances in one statement", RMON, FF2, "#(.DEST_SYNC_FF(2)) one_cdc (), evt_cdc",
          refused=f"the use of cdc_pulse at {RMON}:"),
    Plant("a clock port connected to nothing", DATAPATH, ".src_clk (clk_audio_i), .src_rst_n (axis_resetn),\n"
          "    .src_pulse (zf_apulse_r)", ".src_clk (), .src_rst_n (axis_resetn),\n    .src_pulse (zf_apulse_r)",
          refused="the clock port src_clk of cdc_pulse zf_tick_cdc at hdl/milan/milan_datapath.sv:"),
    Plant("the second clock port connected to nothing", DATAPATH,
          ".dest_clk (axis_clk), .dest_rst_n (axis_resetn),\n    .dest_pulse (zf_tick_w)",
          ".dest_clk (), .dest_rst_n (axis_resetn),\n    .dest_pulse (zf_tick_w)",
          refused="the clock port dest_clk of cdc_pulse zf_tick_cdc at hdl/milan/milan_datapath.sv:"),
    Plant("a function's argument with a clock port's name", DATAPATH, ".src_pulse (zf_apulse_r)",
          ".src_pulse (gate(.dest_clk (clk_audio_i), .en (zf_apulse_r)))",
          refused="the clock port dest_clk of cdc_pulse zf_tick_cdc at hdl/milan/milan_datapath.sv:"),
    Plant("a clock port's name only in a function's argument", DATAPATH,
          ".src_clk (clk_audio_i), .src_rst_n (axis_resetn),\n    .src_pulse (zf_apulse_r)",
          ".src_clk, .src_rst_n (axis_resetn),\n    .src_pulse (gate(.src_clk (clk_audio_i)))",
          refused="the clock port src_clk of cdc_pulse zf_tick_cdc at hdl/milan/milan_datapath.sv:"),
    Plant("a clock port connected twice", DATAPATH, ".src_pulse (zf_apulse_r)",
          ".src_pulse (zf_apulse_r), .src_clk (axis_clk)",
          refused="the clock port src_clk of cdc_pulse zf_tick_cdc at hdl/milan/milan_datapath.sv:"),
    Plant("a text at a port", DATAPATH, ".src_pulse (zf_apulse_r)", '.src_pulse (gate("in", zf_apulse_r))',
          refused="the use of cdc_pulse at hdl/milan/milan_datapath.sv:"),
    Plant("a primitive used inside another one", "hdl/common/cdc_handshake.sv", "\nendmodule",
          "\n  cdc_pulse extra (.src_clk (src_clk), .dest_clk (dest_clk));\nendmodule"),
    Plant("a clock port connected by its name alone", DATAPATH, ".src_clk (clk_audio_i), .src_rst_n (axis_resetn),\n"
          "    .src_pulse (zf_apulse_r)", ".src_clk, .src_rst_n (axis_resetn),\n    .src_pulse (zf_apulse_r)",
          refused="of cdc_pulse zf_tick_cdc at hdl/milan/milan_datapath.sv:"),
    Plant("a SoC crossing added", SOC, IRQ, f"{IRQ}; self.specials += MultiReg(added, there)"),
    Plant("a SoC crossing taken out", SOC, IRQ, "pass"),
    Plant("a SoC crossing to another domain", SOC, IRQ,
          'self.specials += MultiReg(held, csr_irq, odomain="milan")'),
    Plant("a reset crossing taken out of a PHY", "sw/litex/milan_rgmii.py",
          "AsyncResetSynchronizer(self.cd_eth_tx, reset),", ""),
    Plant("a stream call with a bracket before its direction", SOC, '"ctl_rx_cdc", [("data", 8)]',
          '"other_cdc", [("data", len(held))]'),
    Plant("a held word into another domain", SOC, "told, milan_cd, reset=0b110)", "told, 'sys', reset=0b110)"),
    Plant("a stream whose direction is a variable", SOC, "milan_cd, to_datapath=False)\n        tx =",
          "milan_cd, to_datapath=way)\n        tx =", refused="the direction of _axis_dp_cdc"),
    Plant("a part without a reader", SOC, IRQ, "self.irq_cdc = BusSynchronizer(1, dp.milan_cd, 'sys')",
          refused="BusSynchronizer crosses a clock domain"),
    Plant("a stream part outside its helper", SOC, IRQ,
          "self.irq_cdc = stream.ClockDomainCrossing([('data', 1)], 'milan', 'sys')",
          refused="ClockDomainCrossing crosses a clock domain"),
    Plant("a stream whose direction is a text", SOC, "milan_cd, to_datapath=False)\n        tx =",
          'milan_cd, to_datapath="False")\n        tx =', refused="the direction of _axis_dp_cdc"),
    Plant("a part imported under another name", SOC, "from migen.genlib.cdc import MultiReg",
          "from migen.genlib.cdc import MultiReg, MultiReg as Sync", refused="MultiReg under another name"),
    Plant("a part assigned to another name", SOC, IRQ, "Sync = MultiReg", refused="MultiReg under another name"),
    Plant("an unpacked argument", SOC, IRQ, 'self.specials += MultiReg(held, csr_irq, **{"odomain": "milan"})',
          refused="MultiReg with an unpacked argument"),
    Plant("a part looked up by a text", SOC, IRQ, 'self.specials += getattr(cdc, "MultiReg")(held, csr_irq)',
          refused="MultiReg under another name"),
    Plant("a stream call that builds a wire", SOC, 'milan_cd, to_datapath=False)\n        tx =',
          '"sys", to_datapath=False)\n        tx =', refused="_axis_dp_cdc without the datapath's domain"),
    Plant("the stream helper to a domain in quotes", SOC, 'cd_from=milan_cd, cd_to="sys"',
          'cd_from="milan_cd", cd_to="sys"', refused="the domains inside _axis_dp_cdc"),
    Plant("the stream helper to another domain", SOC, 'cd_from=milan_cd, cd_to="sys"',
          'cd_from=milan_cd, cd_to="macsys"', refused="the domains inside _axis_dp_cdc"),
    Plant("the stream helper turned round", SOC, "    if to_datapath:  ", "    if not to_datapath:  ",
          refused="the domains inside _axis_dp_cdc"),
)


def copy_sources(root: Path, census: Census) -> None:
    """Copy the files with a crossing, the primitives and the SoC sources below `root`."""
    primitives = [path for path in (REPO / "hdl").rglob("*.sv") if path.stem in PRIMS]
    paths = {row[5] for row in census.rtl}
    paths |= {str(path.relative_to(REPO)) for path in [*primitives, *product_sources(REPO)]}
    for relative in paths:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / relative, target)


def plant_fault(root: Path, plant: Plant) -> str:
    """Why the generator missed the planted change, or an empty text."""
    path = root / plant.path
    original = path.read_text(encoding="utf-8")
    if original.count(plant.old) != 1:
        return f"its place occurs {original.count(plant.old)} times in {plant.path}"
    path.write_text(original.replace(plant.old, plant.new), encoding="utf-8")
    try:
        stale = stale_texts(read_census(root))
    except SystemExit as stop:
        return "" if plant.refused and plant.refused in str(stop) else f"stopped with: {stop}"
    finally:
        path.write_text(original, encoding="utf-8")
    if plant.refused:
        return "the generator drew it and did not stop"
    return "" if stale == [".svg", ".drawio"] else f"only {stale} counted as out of date"


def nested_brackets_fault(root: Path) -> str:
    """Why brackets inside brackets are not read in the use of one of the primitives, or an empty text. They stand in
    the parameter list, at a clock and at another port."""
    path = root / "hdl/nested.sv"
    path.parent.mkdir(parents=True)
    for prim, ((port_a, port_b), _doc) in PRIMS.items():
        path.write_text(f"module nested;\n  {prim} #(.WIDTH($bits(pick(a, (b)))), .DEPTH((1))) u_x (\n"
                        f"    .{port_a} (tree(c[(d)]).q), .{port_b} (e), .value (f & (g | (h & i))));\nendmodule\n",
                        encoding="utf-8")
        try:
            rows = rtl_crossings(root)
        except SystemExit as stop:
            return f"{prim} refused: {stop}"
        if rows != [("nested", "u_x", prim, "tree(c[(d)]).q", "e", "hdl/nested.sv")]:
            return f"{prim} read as {rows}"
    return ""


def below_page(census: Census) -> list[str]:
    """The boxes and texts of the SVG that end below its page."""
    shapes = re.findall(r'<(?:rect|text) x="[^"]*" y="([^"]*)"(?: width="[^"]*" height="([^"]*)")?',
                        svg(census))
    return [y for y, height in shapes if float(y) + float(height or 0) > census.height]


def selftest() -> int:
    """The committed drawing passes on a copy of the sources; every planted
    change to that copy, and a PNG of other content, is seen."""
    census = read_census(REPO)
    faults = []
    for rows in (1, 200):
        long = Census(census.rtl, census.soc[:1] * rows)
        if below_page(long):
            faults.append(f"a census with {rows} SoC rows runs off its page")
    with tempfile.TemporaryDirectory(prefix="cdc-census-") as directory:
        root = Path(directory)
        if fault := nested_brackets_fault(root / "nested"):
            faults.append(f"brackets inside brackets: {fault}")
        copy_sources(root, census)
        if stale_texts(read_census(root)):
            faults.append("unchanged copy: the drawing counts as out of date")
        comment = Plant("an instance inside a comment", DATAPATH, PULSE,
                        "  /* cdc_pulse old_cdc (.src_clk (a), .dest_clk (b)); */\n" + PULSE)
        if plant_fault(root, comment) != "only [] counted as out of date":
            faults.append("an instance inside a comment changes the drawing")
        faults += [f"{plant.label}: {fault}" for plant in PLANTS if (fault := plant_fault(root, plant))]
        drawn = svg(census), drawio(census)
        reworded, blank = drawn[0].replace(">stream<", "><"), root / "blank.png"
        render_svg_png(reworded, blank, RASTER_WIDTH, png_fields(*drawn))
        if png_current(*drawn, blank):
            faults.append("a PNG without the stream rows' first column counts as current")
        if png_current(reworded, drawn[1], BASE.with_suffix(".png")):
            faults.append("the PNG counts as current after a change of the SVG alone")
    for fault in faults:
        print(f"cdc census selftest: {fault}")
    print(f"cdc census selftest: {'FAIL' if faults else 'OK'} ({len(PLANTS)} planted changes, 2 rasters)")
    return 1 if faults else 0


def main() -> int:
    """Write the drawing, or compare it with the sources, or test the comparison."""
    arguments = sys.argv[1:]
    if arguments == ["--selftest"]:
        return selftest()
    if arguments not in ([], ["--check"]):
        print("usage: cdc_census.gen.py [--check|--selftest]")
        return 2
    census = read_census(REPO)
    summary = (f"{len(census.rtl)} crossings in {len(census.owners)} RTL modules, "
               f"{len(census.soc)} in the SoC sources")
    if not arguments:
        write(census)
        print(f"wrote cdc_census.svg, .drawio and .png ({summary})")
        return 0
    stale = stale_texts(census)
    if not png_current(svg(census), drawio(census), BASE.with_suffix(".png")):
        stale.append(".png")
    if stale:
        print(f"cdc census: out of date: {', '.join(stale)}; run docs/diagrams/cdc_census.gen.py")
        return 1
    print(f"cdc census: OK ({summary})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
