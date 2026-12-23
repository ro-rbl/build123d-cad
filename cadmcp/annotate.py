"""Labeled renders: one shaded view with callouts (text box, leader line, dot).

Labels sit in the side margins, so they never cover the part; the reply says where each one points and
whether that point can be seen. What the automatic ones say is in callouts.py.
"""
import math
import re
from pathlib import Path

import numpy as np
from callouts import hole_note, number, opening_note, picture_text, picture_width, shaft_note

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
    are labeled from the cylinder list."""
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
        out.append({"text": hole_note(f) if f["type"] == "hole" else shaft_note(f), "points": f["at"], "axis": f["axis"],
                    "half": (f.get("length") or 0) / 2, "kind": f["type"]})
    hole_d = {round(f["diameter"], 2) for f in report.get("cylindrical_features", []) if f["type"] == "hole"}
    gaps = []
    for v in (report.get("openings_by_side") or {}).values():
        plane_axis, plane_at = v["probe_plane"].split(" = ")
        for g in alike([o for o in v["openings"] if o["kind"] != "open side"], hole_d):
            pts = []
            for o in g["items"]:
                p = {plane_axis: float(plane_at)} | {k: (lo + hi) / 2 for k, (lo, hi) in o["bounds"].items()}
                pts.append([p["x"], p["y"], p["z"]])
            gaps.append({"kind": "opening", "word": g["kind"], "size": g["size"], "points": pts,
                         "axis_of": plane_axis, "bounds": [o["bounds"] for o in g["items"]]})
    joined = {}  # the same notch on two sides is one label with leaders to both
    for g in _once(gaps):
        joined.setdefault((g["word"], g["size"]), g | {"points": []})["points"] += g["points"]
    out += joined.values()
    wm = report.get("wall_min") or {}
    if wm.get("t") is not None and wm["t"] < 1.2:
        out.append({"text": f"MINIMUM WALL {number(wm['t'])}", "points": [wm["at"]], "kind": "wall"})
    for e in (report.get("sharp_edges") or [])[:1]:
        out.append({"text": f"SHARP EDGE {number(e['angle'])}°", "points": [e["at"]], "kind": "wall"})
    # a hole down the middle of a boss shares its label: "4X Ø6 BOSS, 4 HIGH, Ø2.2 ↧5"
    final = []
    for o in out:
        twin = next((f for f in final if f.get("axis") and o.get("axis") and f["axis"] == o["axis"]
                     and _same_axes(f["points"], o["points"], o["axis"])), None)
        if twin:
            twin["text"] += ", " + re.sub(r"^\d+X ", "", o["text"])
        else:
            final.append(o)
    return final[:max_labels]


def label_text(label):
    """What a label says; an opening's count is known only once its points are settled."""
    return label.get("text") or opening_note(label["word"], label["size"], len(label["points"]))


def _same_axes(pa, pb, axis, tol=0.05):
    """Same set of axis lines (positions compared with the along-axis component removed)."""
    a = np.array(axis, float)
    flat = lambda ps: sorted(tuple(np.round(np.array(p) - np.dot(p, a) * a, 2)) for p in ps)  # noqa: E731
    fa, fb = flat(pa), flat(pb)
    return len(fa) == len(fb) and all(np.allclose(x, y, atol=tol) for x, y in zip(fa, fb))


# ------------------------------------------------------------------ labeled render
def render_labeled(shape, out_png: Path, view="iso", labels=None, auto=True, report=None, px=900, scene=None):
    """`scene` = [(name, shape)] for a model with several parts: one color each, and labels with their names in that color."""
    from PIL import Image, ImageDraw
    from worker import part_ink, rasterize, tessellate_scene  # same renderer as render_views
    if view not in VIEW_DIRS:
        raise ValueError(f"unknown view {view!r}; use one of {sorted(VIEW_DIRS)}")
    d, up = VIEW_DIRS[view]
    bb = shape.bounding_box()
    diag = max(bb.diagonal, 1e-6)
    scene = scene or [("", shape)]
    V, T, fid, colors = tessellate_scene([x for _, x in scene], tol=diag / 800)
    center = np.array([bb.center().X, bb.center().Y, bb.center().Z])
    scale = px * 0.86 / diag
    img, zbuf, ids = rasterize(V, T, fid, d, np.array(up, float), scale, center, px, return_z=True, face_colors=colors)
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
    found = auto_labels(report or {}) if auto else []
    if auto and len(scene) > 1:
        found, first = [], 0
        for n, (label, x) in enumerate(scene):  # point at the middle of what can be seen of each part
            last = first + len(x.faces())
            rows, cols = np.nonzero((ids >= first) & (ids < last))
            first = last
            if len(rows) > 20:
                k = np.hypot(rows - rows.mean(), cols - cols.mean()).argmin()
                i, j = rows[k], cols[k]
                p = center + (j + 0.5 - px / 2) / scale * r - (i + 0.5 - px / 2) / scale * u + zbuf[i, j] * f
                found.append({"text": label, "points": [p.tolist()], "kind": "part", "ink": part_ink(n)})
    for lab in found:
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
            items.append({"text": label_text(lab), "pts": pts[:6], "hidden": False, "auto": True, "color": lab.get("ink")})
    for lab in labels or []:
        p = np.array(lab["at"], float)
        sx, sy, dep = proj(p)
        items.append({"text": str(lab["text"]), "pts": [(sx, sy, p)], "hidden": not visible(sx, sy, dep),
                      "auto": False, "color": (60, 60, 60) if len(scene) > 1 else None})  # no part's color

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
        it["color"] = it["color"] or COLORS[i % len(COLORS)]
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
            tw = picture_width(dr, it["text"], fs, _font)
            tw = min(tw, margin - 24)
            x0 = 8 if side == "L" else W - 8 - tw - 2 * pad
            box = (x0, y, x0 + tw + 2 * pad, y + h)
            dr.rectangle(box, fill=(255, 255, 255), outline=it["color"], width=2)
            picture_text(dr, (x0 + pad, y + pad - 1), it["text"], fs, _font, (20, 20, 20))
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
