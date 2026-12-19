"""Write a composed sheet as SVG, for a web page to show and to hang live
values on.

The SVG is drawn from the same Canvas the DXF is, so it matches the PDF:
border, title block, legend, symbols, lines and text. Units are sheet
millimetres: the viewBox is the sheet, origin top left, y down (the DXF's
y up is flipped). Text is real <text>, so it can be searched and stays
crisp when zoomed. Symbols are expanded in place rather than referenced,
so each one can be styled on its own.

Everything drawn for one model element is grouped:

- ``<g class="asset" data-asset=ID data-kind=KIND>`` for an asset;
- ``<g class="conn" data-conn=ID data-from=ASSET data-to=ASSET>`` for a
  cable or pipe;
- ``<g class="port" data-port=INTERFACE data-board=ASSET>`` for a
  protective device drawn from a board's port rather than from an asset;
- ``<g class="offsheet" data-ref=ASSET data-sheet=N>`` for an off-sheet
  connector standing for an asset drawn on another sheet.

Each of those carries ``data-anchor="x,y"`` (sheet mm, SVG coordinates)
and ``data-label`` (right, left, below, above or mid): where a short
two-line value label (about 8 x 3.6 mm) can go without covering the
symbol or any text or symbol near it. ``right``: the label's left edge at
the anchor, centred on it vertically; ``left``: its right edge, centred.
``below``: its top centre at the anchor. ``above``: its bottom left.
``mid`` (cables and pipes, at the middle of the run): centred on it.
Border, title block, revisions, notes and legend are in un-tagged groups
(``class="sheet-border"`` and so on).
"""
from __future__ import annotations

import collections
import json
import math
import os
from typing import Dict, List, Optional, Tuple
from xml.sax.saxutils import escape, quoteattr

from .canvas import Block, Canvas, Prim, text_box
from .dxf import LAYERS, LINETYPE_ALIASES, LINETYPES, SERVICE_COLOURS
from .symbols import SLD_BOARDS, SLD_INLINE

#: Model attributes copied into the index, for a viewer's first label.
RATING_KEYS = ("rating_a", "trip_a", "current_a", "power_kw", "power_kva",
               "voltage_v", "secondary_voltage_v", "dn_mm", "design_flow_ls")

#: Kinds whose live label goes beside the symbol, not under it.
BESIDE = set(SLD_INLINE) | {"breaker", "acb_breaker", "mccb_breaker",
                            "mcb_breaker"}

#: AutoCAD colour index to RGB, for the colours the layers use. ACI 7 is
#: black on a white sheet.
_ACI = {1: "#ff0000", 2: "#ffff00", 3: "#00ff00", 4: "#00ffff",
        5: "#0000ff", 6: "#ff00ff", 7: "#000000", 8: "#808080",
        22: "#a52900", 30: "#ff7f00", 140: "#00bfff", 210: "#ff00ff"}

#: The PDF and PNG prints (ezdxf's matplotlib backend) draw a lineweight
#: of w mm as w points, so lines print at 25.4/72 of their CAD weight. The
#: SVG does the same, to look like the print; widths of thick polylines
#: (busbars, headers) are geometry and stay as drawn.
PRINT_LW = 25.4 / 72
MIN_LW = 0.12 * PRINT_LW     # the print's minimum, 0.12 pt
DEFAULT_LW = 0.25            # mm, a layer's "default" lineweight (-3)
CAP = 0.716          # cap height of Arial as a fraction of its em
MTEXT_SPACING = 5 / 3


def _f(v: float, nd: int = 2) -> str:
    s = f"{v:.{nd}f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _aci(n: int) -> str:
    if n in _ACI:
        return _ACI[n]
    try:
        from ezdxf.colors import aci2rgb
        r, g, b = aci2rgb(n)
        return f"#{r:02x}{g:02x}{b:02x}"
    except Exception:              # noqa: BLE001 - any failure: plain black
        return "#000000"


def _layer_style(name: str) -> Tuple[str, float, Optional[str]]:
    """(colour, stroke width mm, dash array) for a layer, as the DXF has it."""
    colour, lt, lw = LAYERS.get(name, (7, "Continuous", -3))
    if name.startswith("P-LINE-") and name != "P-LINE-TEXT":
        colour, lt, lw = SERVICE_COLOURS.get(name[7:], 7), "Continuous", 50
    width = max(MIN_LW, (DEFAULT_LW if lw < 0 else lw / 100) * PRINT_LW)
    return _aci(colour), width, _dash(lt)


def _dash(lt: Optional[str]) -> Optional[str]:
    if not lt or lt == "Continuous":
        return None
    lt = LINETYPE_ALIASES.get(lt, lt)
    if lt not in LINETYPES:
        return None
    return " ".join(_f(abs(v)) for v in LINETYPES[lt][1][1:])


def _cls(layer: str) -> str:
    return "L-" + "".join(ch if ch.isalnum() or ch in "-_" else "_"
                          for ch in layer)


# ------------------------------------------------------------ flattening

def _xf(p, at, rot, s):
    """Block point p scaled by s, turned rot degrees, moved to at."""
    r = math.radians(rot)
    x, y = p[0] * s, p[1] * s
    return (at[0] + x * math.cos(r) - y * math.sin(r),
            at[1] + x * math.sin(r) + y * math.cos(r))


def flatten(prims: List[Prim], blocks: Dict[str, Block]) -> List[tuple]:
    """Inserts expanded into plain (kind, layer, data, from_insert) in sheet
    coordinates, y up, attribute values as text."""
    out = []
    for p in prims:
        if p.kind != "insert":
            out.append((p.kind, p.layer, p.data, False))
            continue
        d = p.data
        b = blocks.get(d["block"])
        if b is None:
            continue
        at, rot, s = d["at"], d.get("rotation", 0.0) or 0.0, d.get("scale", 1.0)
        for q in flatten(b.prims, blocks):
            kind, layer, e, _ = q
            layer = p.layer if layer == "0" else layer
            e = dict(e)
            if kind == "line":
                e["a"], e["b"] = _xf(e["a"], at, rot, s), _xf(e["b"], at, rot, s)
                if e.get("width"):
                    e["width"] = e["width"] * s
            elif kind in ("polyline", "solid"):
                e["pts"] = [_xf(v, at, rot, s) for v in e["pts"]]
                if e.get("width"):
                    e["width"] = e["width"] * s
            elif kind in ("circle", "arc"):
                e["c"], e["r"] = _xf(e["c"], at, rot, s), e["r"] * s
                if kind == "arc":
                    e["start"], e["end"] = e["start"] + rot, e["end"] + rot
            elif kind == "text":
                e["at"], e["height"] = _xf(e["at"], at, rot, s), e["height"] * s
                e["rotation"] = (e.get("rotation", 0.0) or 0.0) + rot
            out.append((kind, layer, e, True))
        vals = {k: str(v) for k, v in (d.get("attribs") or {}).items()
                if v not in (None, "")}
        for ad in b.attdefs:
            if ad.tag not in vals:
                continue
            out.append(("text", p.layer, {
                "at": _xf(ad.at, at, rot, s), "text": vals[ad.tag],
                "height": ad.height * s, "align": ad.align,
                "rotation": ad.rotation + rot}, True))
    return out


# ------------------------------------------------------------- emitting

class _Out:
    def __init__(self, height: float):
        self.H = height
        self.parts: List[str] = []

    def Y(self, y):
        return self.H - y

    def pt(self, p):
        return f"{_f(p[0])},{_f(self.Y(p[1]))}"

    def style(self, layer, d):
        bits = []
        if d.get("width"):
            bits.append(f"stroke-width:{_f(max(d['width'], MIN_LW), 3)}")
        dash = _dash(d.get("linetype"))
        if dash:
            bits.append(f"stroke-dasharray:{dash};stroke-linecap:butt")
        cls = f' class="{_cls(layer)}"'
        return cls + (f' style="{";".join(bits)}"' if bits else "")

    def emit(self, kind, layer, d):
        a = self.parts.append
        if kind == "line":
            (x1, y1), (x2, y2) = d["a"], d["b"]
            a(f'<line x1="{_f(x1)}" y1="{_f(self.Y(y1))}" x2="{_f(x2)}" '
              f'y2="{_f(self.Y(y2))}"{self.style(layer, d)}/>')
        elif kind == "polyline":
            tag = "polygon" if d.get("closed") else "polyline"
            pts = " ".join(self.pt(p) for p in d["pts"])
            a(f'<{tag} points="{pts}"{self.style(layer, d)}/>')
        elif kind == "circle":
            (x, y), r = d["c"], d["r"]
            a(f'<circle cx="{_f(x)}" cy="{_f(self.Y(y))}" r="{_f(r)}"'
              f'{self.style(layer, d)}/>')
        elif kind == "arc":
            (x, y), r = d["c"], d["r"]
            s, e = math.radians(d["start"]), math.radians(d["end"])
            sweep = (d["end"] - d["start"]) % 360 or 360
            p0 = (x + r * math.cos(s), y + r * math.sin(s))
            p1 = (x + r * math.cos(e), y + r * math.sin(e))
            large = 1 if sweep > 180 else 0
            # counter-clockwise with y up is sweep-flag 0 with y down
            a(f'<path d="M{self.pt(p0)}A{_f(r)} {_f(r)} 0 {large} 0 '
              f'{self.pt(p1)}"{self.style(layer, d)}/>')
        elif kind == "solid":
            pts = " ".join(self.pt(p) for p in d["pts"])
            a(f'<polygon points="{pts}" class="{_cls(layer)} fill"/>')
        elif kind == "text":
            self.text(layer, d)

    def text(self, layer, d):
        x, y = d["at"]
        X, Y = x, self.Y(y)
        h = d["height"]
        align = d.get("align") or "LEFT"
        if align == "MIDDLE":
            align = "MIDDLE_CENTER"
        anchor = ("middle" if "CENTER" in align or align == "MIDDLE_CENTER"
                  else "end" if "RIGHT" in align else "start")
        lines = str(d["text"]).split("\n")
        n = len(lines)
        step = h * MTEXT_SPACING
        if n > 1:
            # MTEXT: TOP puts the first line's cap height at y, MIDDLE
            # centres the block, anything else ends on the last baseline
            total = h + (n - 1) * step
            first = (h if align.startswith("TOP") else
                     h - total / 2 if align.startswith("MIDDLE") else
                     -(n - 1) * step)
        else:
            first = (h if align.startswith("TOP") else
                     h / 2 if align.startswith("MIDDLE") else
                     -0.3 * h if align.startswith("BOTTOM") else 0.0)
        rot = (d.get("rotation", 0.0) or 0.0) % 360
        tr = f' transform="rotate({_f(-rot)} {_f(X)} {_f(Y)})"' if rot else ""
        size = h / CAP
        head = (f'<text x="{_f(X)}" y="{_f(Y)}" font-size="{_f(size)}"'
                + (f' text-anchor="{anchor}"' if anchor != "start" else "")
                + f' class="{_cls(layer)}"{tr}>')
        if n == 1:
            body = (f'<tspan dy="{_f(first)}">{escape(lines[0])}</tspan>'
                    if first else escape(lines[0]))
        else:
            body = "".join(
                f'<tspan x="{_f(X)}" dy="{_f(first if i == 0 else step)}">'
                f'{escape(s)}</tspan>' for i, s in enumerate(lines))
        self.parts.append(head + body + "</text>")


# ---------------------------------------------------------------- anchors

#: Width of a capital in Arial as a fraction of cap height. The canvas's
#: CHAR_W (0.7) is a spacing rule of thumb; labels need the real extent.
SVG_CHAR_W = 0.9


def _tbox(d):
    """A text's extent as drawn in the SVG, a little wider than the
    canvas's estimate."""
    from .canvas import CHAR_W
    pts = text_box(d)
    ax, ay = d["at"]
    k = SVG_CHAR_W / CHAR_W
    if (d.get("rotation", 0) or 0) % 180 == 0:
        pts = [(ax + (x - ax) * k, y) for x, y in pts]
    else:
        pts = [(x, ay + (y - ay) * k) for x, y in pts]
    return pts


def _bbox(flat, text=True):
    xs, ys = [], []
    for kind, _, d, _ in flat:
        if kind == "line":
            pts = [d["a"], d["b"]]
        elif kind in ("polyline", "solid"):
            pts = d["pts"]
        elif kind in ("circle", "arc"):
            (x, y), r = d["c"], d["r"]
            pts = [(x - r, y - r), (x + r, y + r)]
        elif kind == "text" and text:
            pts = _tbox(d)
        else:
            continue
        xs += [p[0] for p in pts]
        ys += [p[1] for p in pts]
    if not xs:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def _midpoint(flat):
    """Halfway along the drawn line of a cable or pipe (its own lines and
    polylines, not its text or arrows)."""
    segs = []
    for kind, _, d, inner in flat:
        if inner:
            continue
        if kind == "line":
            segs.append((d["a"], d["b"]))
        elif kind == "polyline":
            pts = list(d["pts"]) + ([d["pts"][0]] if d.get("closed") else [])
            segs += list(zip(pts, pts[1:]))
    total = sum(math.dist(a, b) for a, b in segs)
    if total <= 0:
        return None
    left = total / 2
    for a, b in segs:
        L = math.dist(a, b)
        if L >= left:
            t = left / L if L else 0
            return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        left -= L
    return segs[-1][1]


#: The live label a viewer is expected to draw: two short lines.
LABEL_W, LABEL_H, LABEL_GAP = 8.0, 3.6, 0.8


class _Obstacles:
    """Boxes a label should keep clear of: every text, every symbol and
    every busbar on the sheet, bucketed on a grid so a sheet of a thousand
    symbols is quick to check."""
    CELL = 10.0

    def __init__(self):
        self.cells = collections.defaultdict(list)

    def _span(self, b):
        c = self.CELL
        for i in range(int(b[0] // c), int(b[2] // c) + 1):
            for j in range(int(b[1] // c), int(b[3] // c) + 1):
                yield (i, j)

    def add(self, b):
        if b and (b[2] - b[0]) * (b[3] - b[1]) < 4e4:   # not whole regions
            for k in self._span(b):
                self.cells[k].append(b)

    def hits(self, b):
        for k in self._span(b):
            for o in self.cells.get(k, ()):
                if not (b[2] <= o[0] or o[2] <= b[0] or
                        b[3] <= o[1] or o[3] <= b[1]):
                    return True
        return False


def _obstacles_of(prims, blocks):
    for p in prims:
        if p.kind == "text":
            pts = _tbox(p.data)
            yield (min(q[0] for q in pts), min(q[1] for q in pts),
                   max(q[0] for q in pts), max(q[1] for q in pts))
        elif p.kind == "insert":
            yield _bbox(flatten([p], blocks), text=False)
        elif p.kind == "polyline" and p.data.get("width"):
            yield _bbox([("polyline", p.layer, p.data, False)])


def _candidates(full, sym, order):
    """Label boxes (x0, y0, x1, y1, y up) and their anchors, by side. A
    label beside a symbol may also sit half a label lower or higher, clear
    of a busbar just above or below it."""
    g, W, H = LABEL_GAP, LABEL_W, LABEL_H
    cy = (sym[1] + sym[3]) / 2
    cx = (sym[0] + sym[2]) / 2
    out = []
    for side in order:
        if side in ("right", "left"):
            x0 = full[2] + g if side == "right" else full[0] - g - W
            ax = full[2] + g if side == "right" else full[0] - g
            for dy in (0.0, -H / 2, H / 2):
                y = cy + dy
                out.append((side, (ax, y), (x0, y - H / 2, x0 + W, y + H / 2)))
        elif side == "below":
            out.append((side, (cx, full[1] - g),
                        (cx - W / 2, full[1] - g - H, cx + W / 2, full[1] - g)))
        else:
            out.append((side, (full[0], full[3] + g),
                        (full[0], full[3] + g, full[0] + W, full[3] + g + H)))
    return out


def _anchor(key, kind, flat, size, obstacles=None):
    """(x, y) in SVG coordinates and the label side, for one group.

    A cable or pipe is labelled at the middle of its run. Anything else
    tries its sides in turn (breakers beside, boards above, equipment
    below) and takes the first where the label clears every text, symbol
    and busbar on the sheet; if none is clear, the first.
    """
    full = _bbox(flat)
    sym = _bbox(flat, text=False) or full
    if full is None:
        return None, None, None
    w, h = size
    if key[0] == "conn":
        p = _midpoint(flat) or ((full[0] + full[2]) / 2,
                                (full[1] + full[3]) / 2)
        side = "mid"
        box = (p[0] - LABEL_W / 2, p[1] - LABEL_H / 2,
               p[0] + LABEL_W / 2, p[1] + LABEL_H / 2)
    else:
        if key[0] == "port" or kind in BESIDE:
            order = ("right", "left", "below", "above")
        elif kind in SLD_BOARDS:
            order = ("above", "below", "right", "left")
        else:
            order = ("below", "right", "left", "above")
        cands = _candidates(full, sym, order)
        side, p, box = cands[0]
        for s_, p_, b_ in cands:
            inside = b_[0] >= 0 and b_[1] >= 0 and b_[2] <= w and b_[3] <= h
            if inside and not (obstacles and obstacles.hits(b_)):
                side, p, box = s_, p_, b_
                break
    x = min(max(p[0], 0.5), w - 0.5)
    y = min(max(h - p[1], 0.5), h - 0.5)
    return (round(x, 2), round(y, 2)), side, box


# ------------------------------------------------------------------ write

def _key(owner: Optional[dict]):
    if not owner:
        return ("misc", "")
    for k in ("conn", "port", "offsheet", "asset", "sheet"):
        if owner.get(k):
            return (k, owner[k])
    return ("misc", "")


def write(canvas: Canvas, blocks: Dict[str, Block], path: str,
          paper=(420.0, 297.0), model=None, attrs: Optional[dict] = None
          ) -> List[dict]:
    """Write a composed sheet to path as SVG. Returns a record per tagged
    group: {"type", "id", "anchor", "label", ...}.

    model (a drawings.model.Model) gives each asset's kind and each
    connection's ends; attrs go on the root element as data-* attributes.
    """
    w, h = paper
    groups: Dict[tuple, List[Prim]] = {}
    owners: Dict[tuple, dict] = {}
    for p in canvas.prims:
        k = _key(p.owner)
        groups.setdefault(k, []).append(p)
        owners.setdefault(k, p.owner or {})

    layers = sorted({p.layer for p in canvas.prims}
                    | {q.layer for b in blocks.values() for q in b.prims}
                    | set(LAYERS))
    css = [".sheet{fill:none;stroke-linecap:round;stroke-linejoin:round}",
           "text{font-family:Arial,Helvetica,sans-serif;white-space:pre}"]
    for name in layers:
        colour, lw, dash = _layer_style(name)
        rule = f"stroke:{colour};stroke-width:{_f(lw, 3)}"
        if dash:
            rule += f";stroke-dasharray:{dash};stroke-linecap:butt"
        css.append(f".{_cls(name)}{{{rule}}}")
        css.append(f"text.{_cls(name)},.fill.{_cls(name)}"
                   f"{{fill:{colour};stroke:none}}")

    root = {"kind": "", "sheet": "", "title": ""}
    root.update(attrs or {})
    data = "".join(f" data-{k}={quoteattr(str(v))}" for k, v in root.items()
                   if v not in (None, ""))
    out = _Out(h)
    out.parts.append('<?xml version="1.0" encoding="UTF-8"?>')
    out.parts.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{_f(w)}mm" '
        f'height="{_f(h)}mm" viewBox="0 0 {_f(w)} {_f(h)}"{data}>')
    if root.get("title"):
        out.parts.append(f"<title>{escape(str(root['title']))}</title>")
    out.parts.append("<style>" + "".join(css) + "</style>")
    out.parts.append(f'<rect class="paper" width="{_f(w)}" height="{_f(h)}" '
                     'fill="#fff"/>')
    out.parts.append('<g class="sheet">')

    obstacles = _Obstacles()
    for p in canvas.prims:
        if not (p.owner or {}).get("conn"):
            for b in _obstacles_of([p], blocks):
                obstacles.add(b)

    def kind_of(key):
        typ, ident = key
        if typ == "asset" and model:
            return model.kind(ident)
        if typ == "port" and model:
            return ((model.interfaces.get(ident) or {})
                    .get("attributes") or {}).get("device", "")
        return ""

    # anchors: cables and pipes first, at their middles; then everything
    # else around them, each label kept clear of those already placed
    flats = {k: flatten(v, blocks) for k, v in groups.items()}
    anchors = {}
    for first in (True, False):
        for key in groups:
            if key[0] in ("sheet", "misc") or (key[0] == "conn") != first:
                continue
            a, side, box = _anchor(key, kind_of(key), flats[key], (w, h),
                                   obstacles)
            anchors[key] = (a, side)
            if box:
                obstacles.add(box)

    records = []
    for key, prims in groups.items():
        typ, ident = key
        who = owners[key]
        flat = flats[key]
        attr = ""
        rec = None
        if typ == "sheet":
            attr = f' class="sheet-{escape(ident)}"'
        elif typ == "misc":
            attr = ' class="untagged"'
        else:
            kind = kind_of(key)
            anchor, side = anchors[key]
            rec = {"type": typ, "id": ident, "anchor": anchor, "label": side}
            if typ == "asset":
                rec["kind"] = kind
                attr = (f' class="asset" data-asset={quoteattr(ident)}'
                        f' data-kind={quoteattr(kind)}')
            elif typ == "conn":
                conn = model.connection(ident) if model else None
                fa = model.asset_of(conn.get("from", "")) if conn else None
                ta = model.asset_of(conn.get("to", "")) if conn else None
                rec.update(conn_type=(conn or {}).get("type", ""),
                           frm=fa, to=ta)
                attr = (f' class="conn" data-conn={quoteattr(ident)}'
                        + (f' data-type={quoteattr(rec["conn_type"])}'
                           if rec["conn_type"] else "")
                        + (f' data-from={quoteattr(fa)}' if fa else "")
                        + (f' data-to={quoteattr(ta)}' if ta else ""))
            elif typ == "port":
                rec.update(board=who.get("board"), kind=kind)
                attr = (f' class="port" data-port={quoteattr(ident)}'
                        f' data-board={quoteattr(str(who.get("board", "")))}')
            elif typ == "offsheet":
                rec.update(ref=who.get("ref"), sheet=who.get("sheet"))
                attr = (' class="offsheet"'
                        f' data-ref={quoteattr(str(who.get("ref") or ""))}'
                        f' data-sheet={quoteattr(str(who.get("sheet") or ""))}')
            if anchor:
                attr += (f' data-anchor="{_f(anchor[0])},{_f(anchor[1])}"'
                         f' data-label="{side}"')
            records.append(rec)
        out.parts.append(f"<g{attr}>")
        if rec and typ in ("asset", "conn", "port"):
            out.parts.append(f"<title>{escape(ident)}</title>")
        for kind, layer, d, _ in flat:
            out.emit(kind, layer, d)
        out.parts.append("</g>")
    out.parts.append("</g></svg>")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out.parts) + "\n")
    return records


# ------------------------------------------------------------------ index

def _ratings(attrs: dict) -> dict:
    return {k: attrs[k] for k in RATING_KEYS if k in attrs}


def index(model, records: List[dict], sheet: dict) -> dict:
    """The per-sheet JSON index: the sheet, then each tagged element with
    its kind, name, key ratings and label anchor."""
    out = dict(sheet)
    out.update(units="mm", origin="top-left, y down",
               assets=[], connections=[], ports=[], offsheet=[])
    for r in records:
        a = list(r["anchor"]) if r["anchor"] else None
        if r["type"] == "asset":
            o = model.assets.get(r["id"]) or {}
            out["assets"].append({
                "id": r["id"], "kind": r.get("kind", ""),
                "name": o.get("name", r["id"]),
                "ratings": _ratings(o.get("attributes") or {}),
                "anchor": a, "label": r["label"]})
        elif r["type"] == "conn":
            c = model.connection(r["id"]) or {}
            out["connections"].append({
                "id": r["id"], "kind": c.get("type", ""),
                "name": c.get("name", r["id"]),
                "from": r.get("frm"), "to": r.get("to"),
                "ratings": _ratings(c.get("attributes") or {}),
                "anchor": a, "label": r["label"]})
        elif r["type"] == "port":
            i = model.interfaces.get(r["id"]) or {}
            out["ports"].append({
                "id": r["id"], "kind": r.get("kind") or "cb",
                "board": r.get("board"),
                "name": (i.get("attributes") or {}).get("tag")
                or r["id"].split(".", 1)[-1],
                "ratings": _ratings(i.get("attributes") or {}),
                "anchor": a, "label": r["label"]})
        elif r["type"] == "offsheet":
            out["offsheet"].append({"id": r["id"], "ref": r.get("ref"),
                                    "sheet": r.get("sheet"), "anchor": a})
    return out


def update_map(path: str, model_name: str, sha: str, sheets: List[dict],
               kinds) -> dict:
    """Write the site map: each sheet, and for each asset, connection and
    port the sheets it is drawn on. Sheets of other kinds already in the
    file (a P&ID run after an SLD run) are kept."""
    old = {}
    if os.path.exists(path):
        try:
            with open(path) as fh:
                old = json.load(fh)
        except (OSError, ValueError):
            old = {}
    if old.get("sha256") != sha:
        old = {}
    keep = [s for s in old.get("sheets", []) if s.get("kind") not in kinds]
    out = {"model": model_name, "sha256": sha,
           "sheets": [{k: v for k, v in s.items() if k != "_ids"}
                      for s in keep + sheets],
           "assets": {}, "connections": {}, "ports": {}}
    for field in ("assets", "connections", "ports"):
        for ident, svgs in (old.get(field) or {}).items():
            kept = [s for s in svgs
                    if any(k["svg"] == s for k in keep)]
            if kept:
                out[field][ident] = kept
    for s in sheets:
        for field in ("assets", "connections", "ports"):
            for ident in s["_ids"][field]:
                lst = out[field].setdefault(ident, [])
                if s["svg"] not in lst:
                    lst.append(s["svg"])
    with open(path, "w") as fh:
        json.dump(out, fh, indent=1)
    return out
