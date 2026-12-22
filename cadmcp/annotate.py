"""Labels and drawings.

render_labeled(...)  one shaded view with callouts (text box + leader line + dot), labels placed in
                     side margins so they never cover the part; returns where each label points
                     and whether that point is visible.
drawing(...)         2D engineering drawing: third-angle front/top/right views with visible and
                     hidden (dashed) edges, overall dimensions, hole callouts and opening sizes.
                     One list of primitives is written to SVG (vector, mm units), PNG and PDF.
"""
import json
import math
from pathlib import Path

import numpy as np

VIEW_DIRS = {  # direction from object to camera, up
    "iso": ((1, -1, 1), (0, 0, 1)), "iso_back": ((-1, 1, 1), (0, 0, 1)),
    "iso_left": ((-1, -1, 1), (0, 0, 1)), "iso_below": ((1, -1, -1), (0, 0, 1)),
    "front": ((0, -1, 0), (0, 0, 1)), "back": ((0, 1, 0), (0, 0, 1)),
    "right": ((1, 0, 0), (0, 0, 1)), "left": ((-1, 0, 0), (0, 0, 1)),
    "top": ((0, 0, 1), (0, 1, 0)), "bottom": ((0, 0, -1), (0, 1, 0)),
}
COLORS = [(214, 69, 0), (0, 110, 160), (120, 60, 170), (0, 130, 70), (180, 30, 90), (90, 90, 0)]


def _font(px):
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size=px)
    except TypeError:  # very old Pillow
        return ImageFont.load_default()


def camera(d, up):
    d = np.array(d, float); d /= np.linalg.norm(d)
    f = -d
    r = np.cross(f, np.array(up, float)); r /= np.linalg.norm(r)
    u = np.cross(r, f)
    return r, u, f


# ------------------------------------------------------------------ auto labels
def alike(openings, hole_d=()):
    """Group openings of one side that are the same shape: same kind, same area. Copies turned around a
    rim have different bounding boxes, so those are named by their area. Round holes are left out: they
    are labelled from the cylinder list."""
    groups = []
    for o in openings:
        w, h = o["size"]
        if abs(w - h) < 0.05 and round(w, 2) in hole_d:
            continue
        for g in groups:
            if g["full_kind"] == o["kind"] and abs(g["area"] - o["area"]) <= max(0.02, 0.003 * g["area"]):
                g["items"].append(o)
                break
        else:
            groups.append({"full_kind": o["kind"], "kind": o["kind"].split()[0], "area": o["area"], "items": [o]})
    for g in groups:
        sizes = {tuple(o["size"]) for o in g["items"]}
        w, h = g["items"][0]["size"]
        g["size"] = f"{w:g} x {h:g}" if len(sizes) == 1 else f"{g['area']:g} mm2"
    return groups


def _once(labels):
    """One label per gap. A slot cut right through shows on two opposite sides, and one that runs out of an
    edge shows on that side as well: keep the group with the most members."""
    kept = [o for o in labels if o["kind"] != "opening"]
    found = [o for o in labels if o["kind"] == "opening"]
    for o in sorted(found, key=lambda o: -len(o["points"])):
        seen = [b for k in kept if k["kind"] == "opening" and (k["axis_of"] != o["axis_of"] or k["bounds"] is not o["bounds"])
                for b in k["bounds"]]
        inside = lambda p: any(all(b[a][0] - 0.3 <= p["xyz".index(a)] <= b[a][1] + 0.3 for a in b) for b in seen)  # noqa: E731,B023
        if not all(inside(p) for p in o["points"]):
            kept.append(o)
    return [o for o in labels if any(o is k for k in kept)]


def auto_labels(report, max_labels=12):
    """Anchors from the build report: hole/boss groups, openings, thinnest wall."""
    out = []
    for f in report.get("cylindrical_features", []):
        if f["type"] not in ("hole", "boss/shaft"):
            continue
        n, dia, ln = f["count"], f.get("diameter"), f.get("length")
        word = "hole" if f["type"] == "hole" else "boss"
        text = f"{n}x {word} D{dia:g}" + (f" x {ln:g}" if ln else "")
        out.append({"text": text, "points": f["at"], "axis": f["axis"], "half": (ln or 0) / 2,
                    "kind": word})
    hole_d = {round(f["diameter"], 2) for f in report.get("cylindrical_features", []) if f["type"] == "hole"}
    for side, v in (report.get("openings_by_side") or {}).items():
        plane_axis, plane_at = v["probe_plane"].split(" = ")
        for g in alike([o for o in v["openings"] if o["kind"] != "open side"], hole_d):
            pts = []
            for o in g["items"]:
                p = {plane_axis: float(plane_at)} | {k: (lo + hi) / 2 for k, (lo, hi) in o["bounds"].items()}
                pts.append([p["x"], p["y"], p["z"]])
            out.append({"text": f"{side} {g['kind']} {g['size']}", "points": pts, "kind": "opening",
                        "axis_of": plane_axis, "bounds": [o["bounds"] for o in g["items"]]})
    out = _once(out)
    wm = report.get("wall_min") or {}
    if wm.get("t") is not None and wm["t"] < 1.2:
        out.append({"text": f"thinnest wall {wm['t']:g}", "points": [wm["at"]], "kind": "wall"})
    for e in (report.get("sharp_edges") or [])[:1]:
        out.append({"text": f"sharp edge {e['angle']:g} deg", "points": [e["at"]], "kind": "wall"})
    # one box per identical text (e.g. three "-y notch 11 x 3"), several leaders
    merged = {}
    for o in out:
        if o["text"] in merged and "axis" not in o:
            merged[o["text"]]["points"] += o["points"]
        else:
            merged.setdefault(o["text"], dict(o, points=list(o["points"])))
    out = list(merged.values())
    # hole and boss on the same axes -> one label ("4x boss D6 x 4 + hole D2.2 x 5")
    final = []
    for o in out:
        twin = next((f for f in final if f.get("axis") and o.get("axis") and f["axis"] == o["axis"]
                     and _same_axes(f["points"], o["points"], o["axis"])), None)
        if twin:
            twin["text"] += " + " + o["text"].split(" ", 1)[1]
        else:
            final.append(o)
    return final[:max_labels]


def _same_axes(pa, pb, axis, tol=0.05):
    """Same set of axis lines (positions compared with the along-axis component removed)."""
    a = np.array(axis, float)
    flat = lambda ps: sorted(tuple(np.round(np.array(p) - np.dot(p, a) * a, 2)) for p in ps)  # noqa: E731
    fa, fb = flat(pa), flat(pb)
    return len(fa) == len(fb) and all(np.allclose(x, y, atol=tol) for x, y in zip(fa, fb))


# ------------------------------------------------------------------ labelled render
def render_labeled(shape, out_png: Path, view="iso", labels=None, auto=True, report=None, px=900):
    from PIL import Image, ImageDraw
    from worker import rasterize, tessellate_by_face  # same renderer as render_views
    if view not in VIEW_DIRS:
        raise ValueError(f"unknown view {view!r}; use one of {sorted(VIEW_DIRS)}")
    d, up = VIEW_DIRS[view]
    bb = shape.bounding_box()
    diag = max(bb.diagonal, 1e-6)
    V, T, fid = tessellate_by_face(shape, tol=diag / 800)
    center = np.array([bb.center().X, bb.center().Y, bb.center().Z])
    scale = px * 0.86 / diag
    img, zbuf = rasterize(V, T, fid, d, np.array(up, float), scale, center, px, return_z=True)
    r, u, f = camera(d, up)

    def proj(p):
        q = np.array(p, float) - center
        return q @ r * scale + px / 2, px / 2 - q @ u * scale, q @ f

    def visible(sx, sy, depth):
        x, y = int(sx), int(sy)
        if not (0 <= x < px and 0 <= y < px):
            return False
        win = zbuf[max(y - 2, 0):y + 3, max(x - 2, 0):x + 3]
        return bool((depth <= win + diag * 0.01).any())

    items = []
    user_pts = [np.array(lab["at"], float) for lab in labels or []]
    near_user = lambda p: any(np.linalg.norm(p - q) < 3.0 for q in user_pts)  # noqa: E731
    for lab in (auto_labels(report or {}) if auto else []):
        if lab["kind"] == "opening":  # the user's own name for this opening wins
            lab["points"] = [p for p in lab["points"] if not near_user(np.array(p, float))]
            if not lab["points"]:
                continue
        pts = []
        for p in lab["points"]:
            p = np.array(p, float)
            if lab.get("axis"):  # put hole/boss anchors on the end nearer the camera
                a = np.array(lab["axis"], float)
                ends = [p + a * lab["half"], p - a * lab["half"]]
                p = min(ends, key=lambda e: proj(e)[2])
            sx, sy, dep = proj(p)
            if visible(sx, sy, dep):
                pts.append((sx, sy, p))
        if pts:
            text = lab["text"]
            if lab["kind"] == "opening" and len(lab["points"]) > 1:
                text = f"{len(lab['points'])}x {text}"
            items.append({"text": text, "pts": pts[:6], "hidden": False, "auto": True})
    for lab in labels or []:
        p = np.array(lab["at"], float)
        sx, sy, dep = proj(p)
        items.append({"text": str(lab["text"]), "pts": [(sx, sy, p)], "hidden": not visible(sx, sy, dep),
                      "auto": False})

    # layout: boxes in left/right margins, sorted by anchor height, pushed apart
    margin, fs, pad = int(px * 0.36), max(13, px // 50), 6
    font = _font(fs)
    W = px + 2 * margin
    head = fs * 2 + 12
    sheet = Image.new("RGB", (W, px + head), (255, 255, 255))
    sheet.paste(Image.fromarray(img), (margin, head))
    dr = ImageDraw.Draw(sheet)
    sides = {"L": [], "R": []}
    for i, it in enumerate(items):
        ax = sum(p[0] for p in it["pts"]) / len(it["pts"])
        ay = sum(p[1] for p in it["pts"]) / len(it["pts"])
        it["color"] = COLORS[i % len(COLORS)]
        it["ay"] = ay
        sides["L" if ax < px / 2 else "R"].append(it)
    for side, its in sides.items():
        its.sort(key=lambda it: it["ay"])
        h = fs + 2 * pad
        y = head + 4
        ys = []
        for it in its:
            y = max(y, head + it["ay"] - h / 2)
            ys.append(y)
            y += h + 6
        over = (ys[-1] + h) - (px + head - 4) if ys else 0
        if over > 0:  # shift the stack up, then keep order
            ys = [max(head + 4 + k * (h + 6), yy - over) for k, yy in enumerate(ys)]
        for it, y in zip(its, ys):
            tw = dr.textlength(it["text"], font=font)
            tw = min(tw, margin - 24)
            x0 = 8 if side == "L" else W - 8 - tw - 2 * pad
            box = (x0, y, x0 + tw + 2 * pad, y + h)
            dr.rectangle(box, fill=(255, 255, 255), outline=it["color"], width=2)
            dr.text((x0 + pad, y + pad - 1), it["text"], fill=(20, 20, 20), font=font)
            bx = box[2] if side == "L" else box[0]
            by = (box[1] + box[3]) / 2
            for sx, sy, _ in it["pts"]:
                ex, ey = sx + margin, sy + head
                _line(dr, (bx, by), (ex, ey), it["color"], 2, dashed=it["hidden"])
                dr.ellipse((ex - 4, ey - 4, ex + 4, ey + 4), fill=it["color"])
    title = f"{out_png.parent.name}  view: {view}   bbox {bb.size.X:.2f} x {bb.size.Y:.2f} x {bb.size.Z:.2f} mm"
    dr.text((8, 6), title, fill=(0, 0, 0), font=font)
    dr.text((8, 8 + fs), "dashed leader = point is hidden from this view", fill=(110, 110, 110),
            font=_font(max(11, fs - 3)))
    sheet.save(out_png)
    return [{"text": it["text"], "points": [[round(float(c), 3) for c in p[2]] for p in it["pts"]],
             "visible": not it["hidden"], "auto": it["auto"]} for it in items]


def _line(dr, a, b, color, width, dashed=False, dash=8, gap=6):
    if not dashed:
        dr.line([a, b], fill=color, width=width)
        return
    (x0, y0), (x1, y1) = a, b
    L = math.hypot(x1 - x0, y1 - y0)
    if L < 1e-6:
        return
    t = 0.0
    while t < L:
        t1 = min(t + dash, L)
        dr.line([(x0 + (x1 - x0) * t / L, y0 + (y1 - y0) * t / L),
                 (x0 + (x1 - x0) * t1 / L, y0 + (y1 - y0) * t1 / L)], fill=color, width=width)
        t = t1 + gap


# ------------------------------------------------------------------ drawing
# (name, camera direction, up, world axis shown as sheet-x, world axis shown as sheet-y, side key)
DRAW_VIEWS = {
    "front": ((0, -200, 0), (0, 0, 1), 0, 2, "-y"),
    "top": ((0, 0, 200), (0, 1, 0), 0, 1, "+z"),
    "right": ((200, 0, 0), (0, 0, 1), 1, 2, "+x"),
}


def _edge_polys(edges):
    polys = []
    for e in edges:
        try:
            n = 2 if e.geom_type.name == "LINE" else max(8, min(96, int(e.length / 0.4)))
            pts = [e.position_at(i / (n - 1)) for i in range(n)]
        except Exception:  # noqa: BLE001 - one bad edge must not kill the drawing
            continue
        polys.append([(p.X, p.Y) for p in pts])
    return polys


def _view_edges(shape, name):
    vp, up, _, _, _ = DRAW_VIEWS[name]
    vis, hid = shape.drawing_view(vp, up, (0, 0, 0))
    return _edge_polys(vis), _edge_polys(hid)


def drawing(shape, out_dir: Path, report, views=("front", "top", "right"), title=None,
            openings=True, holes=True):
    """Third-angle drawing in mm. Returns a dict with file paths and every dimension drawn."""
    bb = shape.bounding_box()
    lo = [bb.min.X, bb.min.Y, bb.min.Z]
    hi = [bb.max.X, bb.max.Y, bb.max.Z]
    gap, edge = 28.0, 18.0  # space between views (dims live here), sheet border
    size = {n: (hi[DRAW_VIEWS[n][2]] - lo[DRAW_VIEWS[n][2]], hi[DRAW_VIEWS[n][3]] - lo[DRAW_VIEWS[n][3]])
            for n in views}
    fw, fh = size.get("front", (0, 0))
    tw, th = size.get("top", (0, 0))
    rw, rh = size.get("right", (0, 0))
    # sheet positions (lower-left corner of each view, y up)
    col0 = edge + gap
    row0 = edge + gap + 16  # leave room for the title block
    pos = {}
    if "front" in views:
        pos["front"] = (col0, row0)
    if "top" in views:
        pos["top"] = (col0, row0 + (fh + gap if "front" in views else 0))
    if "right" in views:
        pos["right"] = (col0 + (fw + gap if "front" in views else 0), row0)
    W = max(pos[n][0] + size[n][0] for n in views) + gap + edge
    H = max(pos[n][1] + size[n][1] for n in views) + 10 + edge
    prims, dims = [], []

    def to_sheet(n, a, b):
        _, _, ia, ib, _ = DRAW_VIEWS[n]
        return pos[n][0] + a - lo[ia], pos[n][1] + b - lo[ib]

    for n in views:
        vis, hid = _view_edges(shape, n)
        for kind, polys in (("hid", hid), ("vis", vis)):
            for poly in polys:
                prims.append(("poly", [to_sheet(n, a, b) for a, b in poly], kind))
        x0, y0 = pos[n]
        w, h = size[n]
        _, _, ia, ib, side = DRAW_VIEWS[n]
        prims.append(("text", x0, y0 + h + 4.5, n.upper() + " VIEW", 3.0, "start", "label"))
        # overall dims: width under the view, height to the left
        _hdim(prims, x0, x0 + w, y0, y0 - 9, f"{w:.2f}".rstrip("0").rstrip("."))
        _vdim(prims, y0, y0 + h, x0, x0 - 9, f"{h:.2f}".rstrip("0").rstrip("."))
        dims.append({"view": n, "overall": [round(w, 3), round(h, 3)],
                     "axes": ["xyz"[ia], "xyz"[ib]]})
        # hole callouts for holes whose axis points at the viewer
        if holes:
            for fgrp in report.get("cylindrical_features", []):
                if fgrp["type"] != "hole":
                    continue
                if abs(fgrp["axis"][3 - ia - ib]) < 0.99:
                    continue
                p = fgrp["at"][0]
                sx, sy = to_sheet(n, p[ia], p[ib])
                r = fgrp["diameter"] / 2
                txt = f"{fgrp['count']}x D{fgrp['diameter']:g}"
                prims.append(("leader", sx + r * 0.7, sy + r * 0.7, sx + r + 7, sy + r + 7, txt))
                dims.append({"view": n, "callout": txt, "at": p})
        # opening sizes on the side this view looks at
        if openings:
            hole_d = {round(f["diameter"], 2) for f in report.get("cylindrical_features", [])
                      if f["type"] == "hole" and abs(f["axis"][3 - ia - ib]) > 0.99}
            ob = (report.get("openings_by_side") or {}).get(side)
            outside = []
            for g in alike([o for o in (ob or {}).get("openings", []) if o["kind"] != "open side"], hole_d):
                txt, os_, rects = g["size"], g["items"], []
                for o in os_:
                    ra = dict(o["bounds"])
                    (u0, u1), (v0, v1) = ra["xyz"[ia]], ra["xyz"[ib]]
                    rects.append((u0, u1, v0, v1))
                    dims.append({"view": n, "opening": f"{o['size'][0]:g} x {o['size'][1]:g}", "bounds": o["bounds"]})
                u0, u1, v0, v1 = rects[0]
                fs_in = next((f for f in (2.2, 1.8, 1.5)
                              if len(txt) * f * 0.55 < (u1 - u0) - 0.6 and (v1 - v0) > f * 1.3), None)
                if fs_in:  # every opening gets its size written inside it
                    for (a0, a1, b0, b1) in rects:
                        cx, cy = to_sheet(n, (a0 + a1) / 2, (b0 + b1) / 2)
                        prims.append(("text", cx, cy - fs_in * 0.4, txt, fs_in, "middle", "note"))
                else:  # too small: one callout for the group, stacked outside the view
                    a0, a1, b0, b1 = max(rects)
                    sx, sy = to_sheet(n, a1, (b0 + b1) / 2)
                    outside.append((sx, sy, (f"{len(os_)}x " if len(os_) > 1 else "") + txt))
            for k, (sx, sy, label) in enumerate(outside):
                lx, ly = x0 + w + 6, min(y0 + h - 2, sy + 4) - 5 * k
                prims.append(("leader", sx, sy, lx, ly, label))
    # title block
    t = title or out_dir.name
    prims.append(("rect", edge * 0.5, edge * 0.5, W - edge * 0.5, H - edge * 0.5, "frame"))
    prims.append(("text", edge, edge * 0.5 + 7, f"{t}   |   units mm   |   third-angle projection   |   "
                  f"bbox {bb.size.X:.2f} x {bb.size.Y:.2f} x {bb.size.Z:.2f}", 3.2, "start", "title"))
    files = {"svg": str(out_dir / "drawing.svg"), "png": str(out_dir / "drawing.png"),
             "pdf": str(out_dir / "drawing.pdf")}
    Path(files["svg"]).write_text(_to_svg(prims, W, H))
    img = _to_png(prims, W, H, px_per_mm=min(8.0, 1800 / W))
    img.save(files["png"])
    _to_png(prims, W, H, px_per_mm=200 / 25.4 * 1.5).save(files["pdf"], resolution=300)
    return {"files": files, "sheet_mm": [round(W, 1), round(H, 1)], "dimensions": dims}


def _hdim(prims, xa, xb, y_obj, y_dim, txt):
    prims.append(("ext", xa, y_obj - 1, xa, y_dim - 1.5))
    prims.append(("ext", xb, y_obj - 1, xb, y_dim - 1.5))
    prims.append(("dim", xa, y_dim, xb, y_dim))
    prims.append(("text", (xa + xb) / 2, y_dim + 1.0, txt, 3.0, "middle", "dim"))


def _vdim(prims, ya, yb, x_obj, x_dim, txt):
    prims.append(("ext", x_obj - 1, ya, x_dim - 1.5, ya))
    prims.append(("ext", x_obj - 1, yb, x_dim - 1.5, yb))
    prims.append(("dim", x_dim, ya, x_dim, yb))
    prims.append(("text", x_dim - 1.0, (ya + yb) / 2, txt, 3.0, "middle", "vdim"))


STROKE = {"vis": ("#111", 0.35, None), "hid": ("#888", 0.18, "1.2,0.8"), "ext": ("#333", 0.13, None),
          "dim": ("#333", 0.13, None), "lead": ("#0a5", 0.18, None), "frame": ("#111", 0.4, None)}


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _to_svg(prims, W, H):
    y = lambda v: H - v  # noqa: E731 - sheet is y-up, SVG is y-down
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.1f}mm" height="{H:.1f}mm" '
           f'viewBox="0 0 {W:.2f} {H:.2f}" font-family="Helvetica, Arial, sans-serif">',
           '<defs><marker id="a" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="5" '
           'markerHeight="5" orient="auto-start-reverse"><path d="M0,1 L10,5 L0,9 z" fill="#333"/>'
           '</marker></defs>', f'<rect width="{W:.2f}" height="{H:.2f}" fill="white"/>']
    for p in prims:
        k = p[0]
        if k == "poly":
            col, w, dash = STROKE[p[2]]
            pts = " ".join(f"{a:.3f},{y(b):.3f}" for a, b in p[1])
            da = f' stroke-dasharray="{dash}"' if dash else ""
            out.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="{w}"{da}/>')
        elif k in ("ext", "dim"):
            col, w, _ = STROKE[k]
            mk = ' marker-start="url(#a)" marker-end="url(#a)"' if k == "dim" else ""
            out.append(f'<line x1="{p[1]:.3f}" y1="{y(p[2]):.3f}" x2="{p[3]:.3f}" y2="{y(p[4]):.3f}" '
                       f'stroke="{col}" stroke-width="{w}"{mk}/>')
        elif k == "leader":
            _, x0, y0, x1, y1, txt = p
            out.append(f'<polyline points="{x0:.3f},{y(y0):.3f} {x1:.3f},{y(y1):.3f} {x1 + 2:.3f},{y(y1):.3f}" '
                       f'fill="none" stroke="#0a5" stroke-width="0.18"/>')
            out.append(f'<text x="{x1 + 2.5:.3f}" y="{y(y1) + 1:.3f}" font-size="2.8" fill="#063">{_esc(txt)}</text>')
        elif k == "rect":
            out.append(f'<rect x="{p[1]:.2f}" y="{y(p[4]):.2f}" width="{p[3] - p[1]:.2f}" height="{p[4] - p[2]:.2f}" '
                       f'fill="none" stroke="#111" stroke-width="0.4"/>')
        elif k == "text":
            _, x, yy, txt, fs, anchor, role = p
            if role == "vdim":
                out.append(f'<text x="{x:.3f}" y="{y(yy):.3f}" font-size="{fs}" text-anchor="middle" '
                           f'transform="rotate(-90 {x:.3f} {y(yy):.3f})">{_esc(txt)}</text>')
            else:
                col = "#555" if role in ("label", "note") else "#111"
                out.append(f'<text x="{x:.3f}" y="{y(yy):.3f}" font-size="{fs}" text-anchor="{anchor}" '
                           f'fill="{col}">{_esc(txt)}</text>')
    out.append("</svg>")
    return "\n".join(out)


def _to_png(prims, W, H, px_per_mm):
    from PIL import Image, ImageDraw
    s = px_per_mm
    img = Image.new("RGB", (int(W * s) + 1, int(H * s) + 1), (255, 255, 255))
    dr = ImageDraw.Draw(img)
    P = lambda a, b: (a * s, (H - b) * s)  # noqa: E731
    hexc = _hex
    for p in prims:
        k = p[0]
        if k == "poly":
            col, w, dash = STROKE[p[2]]
            pts = [P(a, b) for a, b in p[1]]
            for a, b in zip(pts, pts[1:]):
                _line(dr, a, b, hexc(col), max(1, int(w * s)), dashed=bool(dash), dash=1.2 * s, gap=0.8 * s)
        elif k in ("ext", "dim"):
            col, w, _ = STROKE[k]
            a, b = P(p[1], p[2]), P(p[3], p[4])
            dr.line([a, b], fill=hexc(col), width=max(1, int(w * s)))
            if k == "dim":
                _arrow(dr, b, a, s)
                _arrow(dr, a, b, s)
        elif k == "leader":
            _, x0, y0, x1, y1, txt = p
            dr.line([P(x0, y0), P(x1, y1), P(x1 + 2, y1)], fill=(0, 140, 80), width=max(1, int(0.18 * s)))
            dr.text(P(x1 + 2.5, y1 + 1.6), txt, fill=(0, 90, 50), font=_font(int(2.8 * s)))
        elif k == "rect":
            dr.rectangle([P(p[1], p[4]), P(p[3], p[2])], outline=(17, 17, 17), width=max(1, int(0.4 * s)))
        elif k == "text":
            _, x, yy, txt, fs, anchor, role = p
            font = _font(max(8, int(fs * s)))
            col = (85, 85, 85) if role in ("label", "note") else (17, 17, 17)
            if role == "vdim":
                tw = dr.textlength(txt, font=font)
                tile = Image.new("RGBA", (int(tw) + 4, int(fs * s * 1.4)), (255, 255, 255, 0))
                ImageDraw.Draw(tile).text((2, 0), txt, fill=col, font=font)
                tile = tile.rotate(90, expand=True)
                cx, cy = P(x, yy)
                img.paste(tile, (int(cx - tile.width), int(cy - tile.height / 2)), tile)
            else:
                tw = dr.textlength(txt, font=font)
                cx, cy = P(x, yy)
                cx -= tw / 2 if anchor == "middle" else 0
                dr.text((cx, cy - fs * s), txt, fill=col, font=font)
    return img


def _hex(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _arrow(dr, tip, tail, s):
    (x1, y1), (x0, y0) = tip, tail
    L = math.hypot(x1 - x0, y1 - y0)
    if L < 1e-6:
        return
    ux, uy = (x1 - x0) / L, (y1 - y0) / L
    a, w = 2.2 * s, 0.7 * s
    bx, by = x1 - ux * a, y1 - uy * a
    dr.polygon([(x1, y1), (bx - uy * w, by + ux * w), (bx + uy * w, by - ux * w)], fill=(51, 51, 51))


def dump(obj):
    return json.dumps(obj, indent=1)
