"""2D engineering drawing in third-angle projection, true to size.

Views with visible and hidden (dashed) edges; overall sizes; positions of holes and openings from the left and
lower edge (a row of values, no dimension lines); notes in ASME Y14.5 style; hatched sections.
Everything is one list of lines and texts in mm, written three times: SVG, PDF (both vector) and PNG.
"""
import math
from pathlib import Path

import numpy as np
from callouts import helvetica, hole_note, layout, number, opening_note, shaft_note

# toward the viewer, up, sheet x and y as (world axis, sign), the side of the part it looks at, place on the sheet
VIEWS = {
    "front": ((0, -1, 0), (0, 0, 1), (0, 1), (2, 1), "-y", (1, 1)),
    "back": ((0, 1, 0), (0, 0, 1), (0, -1), (2, 1), "+y", (3, 1)),
    "right": ((1, 0, 0), (0, 0, 1), (1, 1), (2, 1), "+x", (2, 1)),
    "left": ((-1, 0, 0), (0, 0, 1), (1, -1), (2, 1), "-x", (0, 1)),
    "top": ((0, 0, 1), (0, 1, 0), (0, 1), (1, 1), "+z", (1, 0)),
    "bottom": ((0, 0, -1), (0, -1, 0), (0, 1), (1, -1), "-z", (1, 2)),
    "iso": ((1, -1, 1), (0, 0, 1), None, None, None, (2, 0)),
}
CUT = {"x": "right", "y": "front", "z": "top"}  # a section across this axis is seen like this view
LINES = {"visible": ("#111", 0.35, None), "hidden": ("#888", 0.18, (1.2, 0.8)), "thin": ("#333", 0.13, None),
         "note": ("#063", 0.18, None), "hatch": ("#666", 0.13, None), "plane": ("#111", 0.5, (6, 1, 1.5, 1)), "frame": ("#111", 0.4, None)}
INK = {"note": "#063", "small": "#555", "on part": "#555"}


# ------------------------------------------------------------------ one view
class _View:
    """Lines and texts around a view whose lower left corner is (0, 0)."""

    def __init__(self):
        self.lines, self.texts = [], []

    def line(self, pts, kind):
        self.lines.append(([(float(x), float(y)) for x, y in pts], kind))

    def text(self, x, y, text, size=3.0, anchor="middle", upright=False, ink=None):
        self.texts.append((float(x), float(y), str(text), size, anchor, upright, ink))

    def extent(self):
        xs, ys = [0.0], [0.0]
        for pts, _ in self.lines:
            xs += [p[0] for p in pts]
            ys += [p[1] for p in pts]
        for x, y, t, s, anchor, upright, _ in self.texts:
            w = layout(t, s)[0]
            a = {"start": 0, "middle": -w / 2, "end": -w}[anchor]
            box = ((x - s, x + 0.3 * s), (y + a, y + a + w)) if upright else ((x + a, x + a + w), (y - 0.3 * s, y + s))
            xs += box[0]
            ys += box[1]
        return min(xs), min(ys), max(xs), max(ys)


def _curves(edges):
    from perceive import _trace
    out = []
    for e in edges:
        try:
            out.append([(p.X, p.Y) for p in _trace(e, 0.02)])
        except Exception:  # noqa: BLE001, S112 - one bad edge must not cost the drawing
            continue
    return out


def _arrow(v, tip, way, kind="thin", size=2.2):
    x, y = tip
    u = np.array(way, float) / np.linalg.norm(way)
    n = np.array([-u[1], u[0]])
    a, b = np.array(tip) - size * u + 0.32 * size * n, np.array(tip) - size * u - 0.32 * size * n
    v.line([a, (x, y), b, a], kind)


def _size(v, a, b, text, upright=False):
    """A dimension line with its value; the arrows come from outside when there is no room between them."""
    a, b = np.array(a, float), np.array(b, float)
    n, wide = math.dist(a, b), helvetica(text, 3.0)
    way = (b - a) / n
    if n > wide + 6:
        v.line([a, b], "thin")
        _arrow(v, a, -way)
        _arrow(v, b, way)
        at = (a + b) / 2
    else:
        v.line([a - 5 * way, a], "thin")
        v.line([b, b + (6 + wide) * way], "thin")
        _arrow(v, a, way)
        _arrow(v, b, -way)
        at = b + (4.5 + wide / 2) * way
    v.text(at[0] - (1 if upright else 0), at[1] + (0 if upright else 1), text, upright=upright)


def _spread(at, step):
    """Label places near `at`, in order, at least `step` apart."""
    out = []
    for p in at:
        out.append(max(p, out[-1] + step) if out else p)
    shift = (out[-1] - at[-1]) / 2 if out else 0  # share the crowding between both ends
    out = [p - shift for p in out]
    for i in range(len(out) - 2, -1, -1):
        out[i] = min(out[i], out[i + 1] - step)
    return out


def _merge(values, tol=0.02):
    out = []
    for v in sorted(values):
        if not out or v - out[-1] > tol:
            out.append(v)
    return out


def _plain_view(shape, name, report, lo, hi, dims, holes, openings):
    toward, up, (ia, sa), (ib, sb), side, _ = VIEWS[name]
    v = _View()
    a0, b0 = min(sa * lo[ia], sa * hi[ia]), min(sb * lo[ib], sb * hi[ib])
    w, h = hi[ia] - lo[ia], hi[ib] - lo[ib]
    on = lambda p: (sa * p[ia] - a0, sb * p[ib] - b0)  # noqa: E731 - a point of the part on this view
    far = 4 * float(np.linalg.norm(np.array(hi) - lo)) + 100
    seen, hidden = shape.drawing_view(tuple(far * c for c in toward), up, (0, 0, 0))
    for kind, edges in (("hidden", hidden), ("visible", seen)):
        for pts in _curves(edges):
            v.line([(x - a0, y - b0) for x, y in pts], kind)

    xs, ys, notes = {0.0, w}, {0.0, h}, []  # positions to give, and notes to put beside the view
    if holes:
        for f in report.get("cylindrical_features", []):
            if f["type"] not in ("hole", "boss/shaft") or abs(f["axis"][3 - ia - ib]) < 0.99:
                continue
            if f["type"] != "hole" and any(g["type"] == "hole" and {tuple(on(p)) for p in g["at"]} == {tuple(on(p)) for p in f["at"]}
                                           for g in report["cylindrical_features"] if abs(g["axis"][3 - ia - ib]) > 0.99):
                continue  # the hole down its middle gives the position
            at = [on(p) for p in f["at"]]
            xs |= {round(x, 2) for x, _ in at}
            ys |= {round(y, 2) for _, y in at}
            for x, y in at:
                r = f["diameter"] / 2 + 0.8
                v.line([(x - r, y), (x + r, y)], "thin")
                v.line([(x, y - r), (x, y + r)], "thin")
            x, y = max(at, key=lambda p: (p[0], p[1]))
            text = hole_note(f) if f["type"] == "hole" else shaft_note(f)
            notes.append((y, (x + 0.7 * f["diameter"] / 2, y + 0.7 * f["diameter"] / 2), text))
            dims.append({"view": name, "callout": text, "at": f["at"][0]})
    if openings:
        from annotate import alike
        found = [o for o in ((report.get("openings_by_side") or {}).get(side) or {}).get("openings", []) if o["kind"] != "open side"]
        round_ones = {round(f["diameter"], 2) for f in report.get("cylindrical_features", [])
                      if f["type"] == "hole" and abs(f["axis"][3 - ia - ib]) > 0.99}
        edge_x, edge_y = set(), set()
        for g in alike(found, round_ones):
            boxes = []
            for o in g["items"]:
                (u0, u1), (z0, z1) = o["bounds"]["xyz"[ia]], o["bounds"]["xyz"[ib]]
                (x0, x1), (y0, y1) = sorted((sa * u0 - a0, sa * u1 - a0)), sorted((sb * z0 - b0, sb * z1 - b0))
                boxes.append((x0, x1, y0, y1))
                size = o["size"] if ia < ib else o["size"][::-1]
                dims.append({"view": name, "opening": f"{size[0]:g} x {size[1]:g}", "bounds": o["bounds"]})
            if g["size"].endswith("mm2") or len(boxes) > 8:
                note = opening_note(g["kind"], g["size"], len(boxes))
            else:
                note = None
                for x0, x1, y0, y1 in boxes:
                    edge_x |= {round(x0, 2), round(x1, 2)}
                    edge_y |= {round(y0, 2), round(y1, 2)}
                inside = f"{number(boxes[0][1] - boxes[0][0])} X {number(boxes[0][3] - boxes[0][2])}"
                fit = next((s for s in (2.2, 1.8, 1.5) if helvetica(inside, s) < boxes[0][1] - boxes[0][0] - 0.6
                            and boxes[0][3] - boxes[0][2] > 1.3 * s), None)
                if fit:
                    for x0, x1, y0, y1 in boxes:
                        v.text((x0 + x1) / 2, (y0 + y1) / 2 - 0.35 * fit, inside, fit, ink="on part")
                else:
                    note = opening_note(g["kind"], g["size"], len(boxes))
            if note:
                x0, x1, y0, y1 = max(boxes)
                notes.append(((y0 + y1) / 2, (x1, (y0 + y1) / 2), note))
        if len(xs | edge_x) <= max(14, w / 5):  # as many as the sheet has room for
            xs |= edge_x
        if len(ys | edge_y) <= max(14, h / 5):
            ys |= edge_y
    xs, ys = _merge(xs), _merge(ys)
    dims.append({"view": name, "overall": [round(w, 3), round(h, 3)], "axes": ["xyz"[ia], "xyz"[ib]],
                 "positions": {"xyz"[ia]: [round(x, 2) + 0.0 for x in xs], "xyz"[ib]: [round(y, 2) + 0.0 for y in ys]}})

    # positions: a value under or beside the view for every place, from the zero edge
    deep = max(helvetica(number(round(x, 2)), 2.6) for x in xs + ys) + 5.5
    many_x, many_y = len(xs) > 2, len(ys) > 2
    if many_x:
        for x, q in zip(xs, _spread(xs, 3.4)):
            v.line([(x, -1), (x, -2.2), (q, -4)], "thin")
            v.text(q + 0.9, -4.8, number(round(x, 2)), 2.6, "end", True)
    if many_y:
        for y, q in zip(ys, _spread(ys, 3.4)):
            v.line([(-1, y), (-2.2, y), (-4, q)], "thin")
            v.text(-4.8, q - 0.9, number(round(y, 2)), 2.6, "end")
    # overall sizes, outside those
    d = deep + 5 if many_x else 9
    for x in (0, w):
        v.line([(x, -deep if many_x else -1), (x, -d - 1.5)], "thin")
    _size(v, (0, -d), (w, -d), number(round(w, 2)))
    d = deep + 5 if many_y else 9
    for y in (0, h):
        v.line([(-deep if many_y else -1, y), (-d - 1.5, y)], "thin")
    _size(v, (-d, 0), (-d, h), number(round(h, 2)), upright=True)
    # notes in a column to the right, leaders to the feature
    notes.sort(key=lambda n: n[0])
    for (_, tip, text), y in zip(notes, _spread([n[0] for n in notes], 5) if notes else []):
        v.line([tip, (w + 6, y), (w + 8, y)], "note")
        v.text(w + 8.6, y - 1, text, 2.8, "start", ink="note")
    return v, on, (w, h)


def _iso_view(shape):
    v = _View()
    seen, _ = shape.drawing_view((2000, -2000, 2000), (0, 0, 1), (0, 0, 0))
    curves = _curves(seen)
    x0, y0 = (min(p[k] for c in curves for p in c) for k in (0, 1))
    for c in curves:
        v.line([((x - x0) * 0.75, (y - y0) * 0.75) for x, y in c], "visible")
    top = max(p[1] for c in curves for p in c)
    v.text(0, (top - y0) * 0.75 + 4, "ISOMETRIC VIEW, NOT TO SCALE", anchor="start", ink="small")
    return v


# ------------------------------------------------------------------ sections
def _hatch(loops, step=2.0):
    """45 degree lines inside closed outlines (holes included, even-odd)."""
    segs = np.array([(*p, *q) for loop in loops for p, q in zip(loop, loop[1:] + loop[:1])], float)
    c0, c1 = segs[:, 1] - segs[:, 0], segs[:, 3] - segs[:, 2]  # which 45 degree line each end is on
    out = []
    for c in np.arange(math.floor(min(c0.min(), c1.min()) / step) + 0.5, max(c0.max(), c1.max()) / step) * step:
        cross = (c0 <= c) != (c1 <= c)
        t = (c - c0[cross]) / (c1[cross] - c0[cross])
        x = np.sort(segs[cross, 0] + t * (segs[cross, 2] - segs[cross, 0]))
        out += [((x[i], x[i] + c), (x[i + 1], x[i + 1] + c)) for i in range(0, len(x) - 1, 2) if x[i + 1] - x[i] > 0.05]
    return out


def _section(shape, axis, at, letter, lo, hi):
    from build123d import Box, Pos
    from perceive import _faces, _plane_rect, _trace, _vt
    if axis not in CUT:
        raise ValueError(f"section axis must be x, y or z, not {axis!r}")
    k = "xyz".index(axis)
    if not lo[k] < at < hi[k]:
        raise ValueError(f"section at {axis} = {at:g} misses the part, which runs from {lo[k]:g} to {hi[k]:g}")
    toward, up, (ia, sa), (ib, sb), _, _ = VIEWS[CUT[axis]]
    a0, b0 = min(sa * lo[ia], sa * hi[ia]), min(sb * lo[ib], sb * hi[ib])
    keep_lo, keep_hi = [c - 1 for c in lo], [c + 1 for c in hi]
    if toward[k] > 0:  # look at the cut face, not at its back
        keep_hi[k] = at
    else:
        keep_lo[k] = at
    half = shape & Pos(*[(p + q) / 2 for p, q in zip(keep_lo, keep_hi)]) * Box(*[q - p for p, q in zip(keep_lo, keep_hi)])
    v = _View()
    far = 4 * math.dist(lo, hi) + 100
    for pts in _curves(half.drawing_view(tuple(far * c for c in toward), up, (0, 0, 0))[0]):
        v.line([(x - a0, y - b0) for x, y in pts], "visible")
    faces, lines = _faces(shape & _plane_rect(shape, axis, at)[0]), []
    for f in faces:
        loops = []
        for wire in [f.outer_wire(), *f.inner_wires()]:
            loop = []
            for e in wire.edges():
                pts = [(sa * _vt(p)[ia], sb * _vt(p)[ib]) for p in _trace(e, 0.02)]
                loop.append(pts)
            loops += _chain(loop)
        lines += _hatch(loops)
    for p, q in lines:
        v.line([(p[0] - a0, p[1] - b0), (q[0] - a0, q[1] - b0)], "hatch")
    w = hi[ia] - lo[ia]
    v.text(w / 2, -6, f"SECTION {letter}-{letter}", 3.5)
    v.text(w / 2, -10, f"{axis.upper()} = {at:g}", 2.6, ink="small")
    world = [((sa * p[0], sb * p[1]), (sa * q[0], sb * q[1])) for p, q in lines]
    return v, {"name": f"{letter}-{letter}", "axis": axis, "at": at, "material_mm2": round(sum(f.area for f in faces), 2),
               "hatch": [([round(float(c), 3) for c in p], [round(float(c), 3) for c in q]) for p, q in world]}


def _chain(pieces):
    """Join edges, given as point lists in any order and direction, into closed outlines."""
    left, loops = [list(p) for p in pieces if len(p) > 1], []
    while left:
        loop = left.pop(0)
        while math.dist(loop[0], loop[-1]) > 1e-4:
            for i, p in enumerate(left):
                if math.dist(p[0], loop[-1]) < 1e-3:
                    loop += left.pop(i)[1:]
                    break
                if math.dist(p[-1], loop[-1]) < 1e-3:
                    loop += left.pop(i)[::-1][1:]
                    break
            else:
                break
        loops.append(loop[:-1])
    return loops


def _plane_line(v, on, size, view, axis, at, letter):
    """Where a section is cut, drawn on a view that sees the plane edge-on."""
    toward, _, (ia, _), _, _, _ = VIEWS[view]
    look = -np.array(VIEWS[CUT[axis]][0], float)
    p = [0.0, 0.0, 0.0]
    p["xyz".index(axis)] = at
    x, y = on(p)
    w, h = size
    o, d = np.array(on((0, 0, 0))), np.array(on(tuple(look)))
    way = d - o
    ends = [(x, -2.5), (x, h + 2.5)] if "xyz"[ia] == axis else [(-2.5, y), (w + 2.5, y)]
    v.line(ends, "plane")
    for e, out in zip(ends, (-1, 1)):
        tip = np.array(e) + 5 * way
        v.line([e, tip], "visible")
        _arrow(v, tip, way, "visible")
        # beside the arrow, on the side away from the part
        v.text(tip[0] + (0 if way[0] else 2.8 * out), tip[1] - 1.2 + (3.2 * out if way[0] else 0), letter, 3.5)


# ------------------------------------------------------------------ the sheet
def draw(shape, out_dir: Path, report, views=None, title=None, openings=True, holes=True, sections=None):
    """Write drawing.svg, drawing.pdf and drawing.png; return their paths and every number on the sheet."""
    views = list(views or ["front", "top", "right"])
    if unknown := [v for v in views if v not in VIEWS]:
        raise ValueError(f"unknown views {unknown}; views are {', '.join(VIEWS)}")
    if len(sections or []) > 8:
        raise ValueError("at most 8 sections on one drawing")
    bb = shape.bounding_box()
    lo, hi = [bb.min.X, bb.min.Y, bb.min.Z], [bb.max.X, bb.max.Y, bb.max.Z]
    dims, cells, plain, cuts = [], {}, {}, []
    for name in views:
        if name == "iso":
            cells[VIEWS[name][5]] = (name, _iso_view(shape))
        else:
            v, on, size = _plain_view(shape, name, report, lo, hi, dims, holes, openings)
            cells[VIEWS[name][5]] = (name, v)
            plain[name] = (v, on, size)
    for i, s in enumerate(sections or []):
        letter = "ABCDEFGH"[i]
        v, facts = _section(shape, str(s.get("axis", "")).lower(), float(s["at"]), letter, lo, hi)
        cells[(i, 3)] = (f"section {letter}", v)
        cuts.append(facts)
        for name in {"x": ("top", "front", "bottom", "back"), "y": ("top", "right", "left", "bottom"), "z": ("front", "right", "left", "back")}[facts["axis"]]:
            if name in plain:
                _plane_line(*plain[name], name, facts["axis"], facts["at"], letter)
                break
    for name, (v, _, _) in plain.items():  # above everything else
        v.text(0, v.extent()[3] + 3, f"{name.upper()} VIEW", anchor="start", ink="small")
    # columns and rows as wide as their widest view; views in one column or row stay in line
    edge, gap = 12.0, 9.0
    ext = {c: v.extent() for c, (_, v) in cells.items()}
    x0, y0, x, y = {}, {}, edge, edge + 12
    for c in sorted({c for c, _ in cells}):
        x0[c] = x + max(-ext[k][0] for k in cells if k[0] == c)
        x = x0[c] + max(ext[k][2] for k in cells if k[0] == c) + gap
    for r in sorted({r for _, r in cells}, reverse=True):
        y0[r] = y + max(-ext[k][1] for k in cells if k[1] == r)
        y = y0[r] + max(ext[k][3] for k in cells if k[1] == r) + gap
    foot = [title or out_dir.name, "DIMENSIONS ARE IN MILLIMETERS", "THIRD-ANGLE PROJECTION", "SCALE 1:1"]
    W = max(x - gap + edge, 2 * edge + helvetica("   |   ".join(foot), 3.2) + 6)
    H = y - gap + edge
    sheet, where = _View(), {}
    for (c, r), (name, v) in cells.items():
        dx, dy = x0[c], y0[r]
        where[name] = [round(dx, 2), round(dy, 2)]
        for pts, kind in v.lines:
            sheet.line([(px + dx, py + dy) for px, py in pts], kind)
        for px, py, *rest in v.texts:
            sheet.texts.append((px + dx, py + dy, *rest))
    m = edge / 2
    sheet.line([(m, m), (W - m, m), (W - m, H - m), (m, H - m), (m, m)], "frame")
    sheet.line([(m, m + 9), (W - m, m + 9)], "frame")
    sheet.text(edge, m + 3.2, "   |   ".join(foot), 3.2, "start")
    files = {k: str(out_dir / f"drawing.{k}") for k in ("svg", "pdf", "png")}
    Path(files["svg"]).write_text(_svg(sheet, W, H, title or out_dir.name))
    Path(files["pdf"]).write_bytes(_pdf(sheet, W, H))
    _png(sheet, W, H).save(files["png"])
    return {"files": files, "sheet_mm": [round(W, 1), round(H, 1)], "dimensions": dims, "views": where, "sections": cuts}


def _backing(texts):
    """White boxes (x, y, width, height) behind texts that stand on the part itself, so no line crosses them."""
    for x, y, t, s, _, _, ink in texts:
        if ink == "on part":
            w = layout(t, s)[0]
            yield x - w / 2 - 0.2 * s, y - 0.18 * s, w + 0.4 * s, 1.08 * s


def _placed(texts):
    """Texts as plain runs and strokes in their own frame: (x, y, upright, ink, size, runs, strokes, text)."""
    for x, y, t, s, anchor, upright, ink in texts:
        w, runs, strokes = layout(t, s)
        a = {"start": 0, "middle": -w / 2, "end": -w}[anchor]
        yield (x, y, upright, INK.get(ink, "#111"), s, [(rx + a, ry, rt, rs) for rx, ry, rt, rs in runs],
               [[(u + a, v) for u, v in line] for line in strokes], t)


def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _svg(sheet, W, H, title):
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.1f}mm" height="{H:.1f}mm" viewBox="0 0 {W:.2f} {H:.2f}" '
           f'font-family="Helvetica, Arial, sans-serif"><title>{_esc(title)}</title><rect width="{W:.2f}" height="{H:.2f}" fill="white"/>']
    for pts, kind in sheet.lines:
        ink, w, dash = LINES[kind]
        out.append(f'<polyline points="{" ".join(f"{x:.3f},{H - y:.3f}" for x, y in pts)}" fill="none" stroke="{ink}" stroke-width="{w}" '
                   f'stroke-linejoin="round"' + (f' stroke-dasharray="{",".join(map(str, dash))}"' if dash else "") + "/>")
    out += [f'<rect x="{x:.2f}" y="{H - y - h:.2f}" width="{w:.2f}" height="{h:.2f}" fill="white"/>' for x, y, w, h in _backing(sheet.texts)]
    for x, y, upright, ink, s, runs, strokes, _ in _placed(sheet.texts):
        turn = " rotate(-90)" if upright else ""
        body = "".join(f'<text x="{rx:.3f}" y="{-ry:.3f}" font-size="{rs:.2f}" textLength="{helvetica(t, rs):.3f}" '
                       f'xml:space="preserve">{_esc(t)}</text>' for rx, ry, t, rs in runs)
        body += "".join(f'<polyline points="{" ".join(f"{u:.3f},{-v:.3f}" for u, v in line)}" fill="none" stroke="{ink}" '
                        f'stroke-width="{0.075 * s:.3f}"/>' for line in strokes)
        out.append(f'<g class="t" data-at="{x:.2f} {y:.2f}" transform="translate({x:.3f} {H - y:.3f}){turn}" fill="{ink}">{body}</g>')
    return "\n".join([*out, "</svg>"])


def _rgb(ink):
    c = ink.lstrip("#")
    c = "".join(2 * k for k in c) if len(c) == 3 else c
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _pdf(sheet, W, H):
    """A one-page PDF written by hand: lines, and text in the built-in Helvetica."""
    k = 72 / 25.4
    color = lambda ink, op: " ".join(f"{c / 255:.3f}" for c in _rgb(ink)) + f" {op}"  # noqa: E731
    path = lambda pts: " ".join(f"{x:.3f} {y:.3f} {'l' if i else 'm'}" for i, (x, y) in enumerate(pts)) + " S"  # noqa: E731
    page = [f"{k:.6f} 0 0 {k:.6f} 0 0 cm 1 J 1 j"]  # from here on in mm
    for pts, kind in sheet.lines:
        ink, w, dash = LINES[kind]
        page.append(f"{color(ink, 'RG')} {w} w [{' '.join(map(str, dash or ()))}] 0 d {path(pts)}")
    page.append("[] 0 d 1 1 1 rg")
    page += [f"{x:.3f} {y:.3f} {w:.3f} {h:.3f} re f" for x, y, w, h in _backing(sheet.texts)]
    for x, y, upright, ink, s, runs, strokes, _ in _placed(sheet.texts):
        page.append(f"q {'0 1 -1 0' if upright else '1 0 0 1'} {x:.3f} {y:.3f} cm {color(ink, 'rg')} {color(ink, 'RG')} {0.075 * s:.3f} w")
        for rx, ry, t, rs in runs:
            safe = t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            page.append(f"BT /F1 {rs:.3f} Tf {rx:.3f} {ry:.3f} Td ({safe}) Tj ET")
        page += [path(line) for line in strokes]
        page.append("Q")
    stream = "\n".join(page).encode("cp1252", "replace")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {W * k:.2f} {H * k:.2f}] /Contents 5 0 R "
               "/Resources << /Font << /F1 4 0 R >> >> >>".encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
               b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream)]
    out, places = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n", []
    for i, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, body)
    table = b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % p for p in places)
    return out + table + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, len(out))


def _png(sheet, W, H, width=1800):
    from annotate import _font
    from callouts import picture_text, picture_width
    from PIL import Image, ImageDraw
    s = 2 * min(8.0, width / W)  # drawn at twice the size, then reduced: clean thin lines
    img = Image.new("RGB", (round(W * s), round(H * s)), (255, 255, 255))
    d = ImageDraw.Draw(img)
    font = lambda size: _font(max(8, round(size)))  # noqa: E731
    for pts, kind in sheet.lines:
        ink, w, dash = LINES[kind]
        p = [(x * s, (H - y) * s) for x, y in pts]
        for piece in _dashes(p, [c * s for c in dash]) if dash else [p]:
            d.line(piece, fill=_rgb(ink), width=max(2, round(w * s)), joint="curve")
    for x, y, w, h in _backing(sheet.texts):
        d.rectangle([x * s, (H - y - h) * s, (x + w) * s, (H - y) * s], fill=(255, 255, 255))
    for x, y, t, size, anchor, upright, ink in sheet.texts:
        size *= s
        w = picture_width(d, t, size, font)
        a = {"start": 0, "middle": -w / 2, "end": -w}[anchor]
        if upright:
            tile = Image.new("RGBA", (int(w) + 4, int(1.4 * size)), (255, 255, 255, 0))
            picture_text(ImageDraw.Draw(tile), (2, 0), t, size, font, _rgb(INK.get(ink, "#111")))
            tile = tile.rotate(90, expand=True)
            img.paste(tile, (round(x * s - 0.95 * size), round((H - y) * s - a - w - 2)), tile)
        else:
            picture_text(d, (x * s + a, (H - y) * s - 0.95 * size), t, size, font, _rgb(INK.get(ink, "#111")))
    return img.resize((img.width // 2, img.height // 2), Image.LANCZOS)


def _dashes(pts, pattern):
    """Cut a polyline into dashes: [((x, y), (x, y))]."""
    on, k, left = True, 0, pattern[0]
    for a, b in zip(pts, pts[1:]):
        n, done = math.dist(a, b), 0.0
        while n - done > 1e-9:
            step = min(left, n - done)
            if on:
                yield tuple(tuple(p + (q - p) * t / n for p, q in zip(a, b)) for t in (done, done + step))
            done, left = done + step, left - step
            if left <= 1e-9:
                k = (k + 1) % len(pattern)
                on, left = not on, pattern[k]
