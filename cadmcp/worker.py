"""CAD worker: runs in its own process so a crash or hang never takes down the MCP server.

  python worker.py build  <model_dir>      # runs model_dir/model.py, writes step/stl/inspect.json
  python worker.py render <model_dir> <px> # writes model_dir/views.png from model.step

Writes exactly one line to stdout: a JSON object. Everything else that prints (the CAD engine does, from
C++, sometimes only when the process ends) goes to stderr.
"""
import contextlib
import io
import json
import math
import os
import re
import sys
import traceback
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import importers  # noqa: E402
import perceive  # noqa: E402

# ---------------------------------------------------------------- error hints
HINTS = [
    (r"BRep_API: command not done|StdFail_NotDone|Failed creating a fillet|fillet",
     ("A fillet/chamfer/boolean failed in OpenCascade. Usual cause: radius larger than an "
      "adjacent face or the selection includes edges that cannot be filleted together. "
      "Reduce the radius, fillet fewer edges at once, or fillet before adding features.")),
    (r"list index out of range|IndexError",
     ("A selector probably returned nothing (e.g. .edges().filter_by(...)[0] on an empty list). "
      "Print len(...) of the selection or call inspect on a simpler version.")),
    (r"No pending|pending",
     "BuildPart has pending sketch/curve objects that were never extruded/revolved."),
    (r"NameError",
     "A name is undefined. build123d is star-imported; check spelling (e.g. Align.MIN, Axis.Z, Mode.SUBTRACT)."),
    (r"Null TopoDS_Shape|null shape|is_null",
     ("An operation produced an empty shape: often a subtraction removed everything, or a sketch "
      "was not closed.")),
]


def hints_for(text):
    return [h for pat, h in HINTS if re.search(pat, text, re.IGNORECASE)]


# ---------------------------------------------------------------- build
def find_result(ns):
    from build123d import BuildPart, Shape
    if "result" in ns:
        r = ns["result"]
        return r.part if isinstance(r, BuildPart) else r
    builders = [v for v in ns.values() if isinstance(v, BuildPart)]
    if len(builders) == 1:
        return builders[0].part
    shapes = [v for k, v in ns.items() if isinstance(v, Shape) and not k.startswith("_")]
    if len(shapes) == 1:
        return shapes[0]
    raise ValueError(
        "Could not find the model. Assign the final shape to a variable named `result` "
        f"(found {len(builders)} BuildPart contexts and {len(shapes)} loose shapes).")


def cylinder_info(face):
    """Classify a cylindrical face: hole / boss / concave-fillet / convex-fillet."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    s = BRepAdaptor_Surface(face.wrapped)
    cyl = s.Cylinder()
    ax = cyl.Axis()
    a = np.array([ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z()])
    o = np.array([ax.Location().X(), ax.Location().Y(), ax.Location().Z()])
    u0, u1 = s.FirstUParameter(), s.LastUParameter()
    v0, v1 = s.FirstVParameter(), s.LastVParameter()
    full = (u1 - u0) >= 2 * math.pi - 1e-3
    c = face.center()
    p = np.array([c.X, c.Y, c.Z])
    n = face.normal_at(c)
    n = np.array([n.X, n.Y, n.Z])
    v = (p - o) - np.dot(p - o, a) * a
    concave = np.dot(n, v) < 0  # normal points at the axis -> material is outside
    if full:
        kind = "hole" if concave else "boss/shaft"
    else:
        kind = "fillet_concave" if concave else "fillet_convex"
    axis = tuple(round(float(x), 3) + 0.0 for x in a)
    if axis[0] < 0 or (axis[0] == 0 and (axis[1] < 0 or (axis[1] == 0 and axis[2] < 0))):
        axis = tuple(-x + 0.0 for x in axis)
    on_axis = p - v  # point on the axis at the face's mid-height: the hole/boss centre
    return kind, cyl.Radius(), axis, abs(v1 - v0), tuple(round(float(x), 2) + 0.0 for x in on_axis)


def inspect_shape(shape):
    from build123d import GeomType
    bb = shape.bounding_box()
    solids = shape.solids()
    faces = shape.faces()
    ftypes = {}
    for f in faces:
        ftypes[f.geom_type.name] = ftypes.get(f.geom_type.name, 0) + 1

    features = {}
    for f in faces:
        if f.geom_type != GeomType.CYLINDER:
            continue
        try:
            kind, r, axis, length, pos = cylinder_info(f)
        except Exception as e:  # noqa: BLE001 - one odd face must not kill the whole report
            features.setdefault("unclassified", []).append(str(e))
            continue
        key = (kind, round(r, 3), axis, round(length, 2))
        features.setdefault(key, []).append(pos)

    feat_list = []
    for key, positions in features.items():
        if key == "unclassified":
            continue
        kind, r, axis, length = key
        item = {"type": kind, "count": len(positions), "axis": list(axis)}
        if kind in ("hole", "boss/shaft"):
            item["diameter"] = round(2 * r, 3)
            item["length"] = length
        else:
            item["radius"] = round(r, 3)
        item["at"] = positions[:6]
        feat_list.append(item)
    feat_list.sort(key=lambda d: (d["type"], -d["count"]))

    warnings = []
    if not shape.is_valid:
        warnings.append("Shape is NOT valid (OpenCascade check failed): booleans/fillets may have produced bad geometry.")
    if len(solids) > 1:
        vols = sorted((round(s.volume, 2) for s in solids), reverse=True)
        warnings.append(f"{len(solids)} separate solids (volumes {vols}). If this should be one part, something is floating or not fused.")
    if len(solids) == 0:
        warnings.append("No solids: result is a surface/wire, not a closed body.")
    vol = shape.volume if solids else 0.0
    if solids and vol <= 1e-9:
        warnings.append("Volume is zero.")

    com = None
    if solids:
        try:
            cm = shape.center(center_of=__import__("build123d").CenterOf.MASS)
            com = [round(cm.X, 3), round(cm.Y, 3), round(cm.Z, 3)]
        except Exception:  # noqa: BLE001, S110 - center of mass is optional; report null
            pass

    return {
        "valid": bool(shape.is_valid),
        "solids": len(solids),
        "volume_mm3": round(vol, 3),
        "area_mm2": round(shape.area, 3),
        "bbox_size": [round(bb.size.X, 3), round(bb.size.Y, 3), round(bb.size.Z, 3)],
        "bbox_min": [round(bb.min.X, 3), round(bb.min.Y, 3), round(bb.min.Z, 3)],
        "bbox_max": [round(bb.max.X, 3), round(bb.max.Y, 3), round(bb.max.Z, 3)],
        "center_of_mass": com,
        "counts": {"faces": len(faces), "edges": len(shape.edges()), "vertices": len(shape.vertices())},
        "face_types": ftypes,
        "cylindrical_features": feat_list,
        "warnings": warnings,
    }


def cmd_build(model_dir: Path):
    src = (model_dir / "model.py").read_text()
    ns = {"__name__": "__model__"}

    def load_import(filename, scale=1.0, rotate=(0, 0, 0), move=(0, 0, 0)):
        """Load an imported file kept in this model's folder (read-only parse, never run)."""
        f = (model_dir / filename).resolve()
        if f.parent != model_dir.resolve():
            raise ValueError("load_import only reads files inside this model's own folder")
        return importers.place(importers.load_file(f), scale, tuple(rotate), tuple(move))

    def load_model(name):
        """The last good built shape of another model, e.g. an imported board, for fits/booleans."""
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
            raise ValueError(f"bad model name {name!r}")
        f = model_dir.parent / name / "model.step"
        if not f.exists():
            raise FileNotFoundError(f"model {name!r} has no successful build")
        from build123d import import_step
        return import_step(str(f))

    ns["load_import"] = load_import
    ns["load_model"] = load_model
    out = io.StringIO()
    try:
        exec("from build123d import *", ns)  # noqa: S102 - running the agent's model code is this worker's job; isolated process
        code = compile(src, "model.py", "exec")
        with contextlib.redirect_stdout(out):
            exec(code, ns)  # noqa: S102 - see above
        shape = find_result(ns)
        if shape is None or not (shape.faces() or shape.edges()):
            raise ValueError("the final shape is empty: a subtraction or intersection left nothing")
    except Exception as e:  # noqa: BLE001 - any model error becomes a structured report for the agent
        tb = traceback.extract_tb(e.__traceback__)
        user_lines = [f for f in tb if f.filename == "model.py"]
        line = user_lines[-1].lineno if user_lines else None
        msg = f"{type(e).__name__}: {e}"
        src_lines = src.splitlines()
        ctx = None
        if line:
            lo, hi = max(1, line - 2), min(len(src_lines), line + 2)
            ctx = "\n".join(f"{'>>' if i == line else '  '} {i:3d} | {src_lines[i-1]}" for i in range(lo, hi + 1))
        return {"ok": False, "error": msg, "line": line, "context": ctx,
                "model_output": out.getvalue().splitlines()[-30:],
                "hints": hints_for(msg + traceback.format_exc()),
                "traceback_tail": traceback.format_exc().strip().splitlines()[-6:]}

    from build123d import export_step, export_stl
    report = inspect_shape(shape)
    report["model_output"] = out.getvalue().splitlines()[-30:]
    if isinstance(ns.get("report"), dict):
        report["model_report"] = json.loads(json.dumps(ns["report"], default=str))
    try:
        report |= perceive.checks(shape)
    except Exception as e:  # noqa: BLE001 - perception is extra; never fail a good build on it
        report["warnings"].append(f"perception failed: {type(e).__name__}: {e}")
    export_step(shape, str(model_dir / "model.step"))
    export_stl(shape, str(model_dir / "model.stl"))
    (model_dir / "inspect.json").write_text(json.dumps(report, indent=1))
    report["ok"] = True
    report["files"] = {"step": str(model_dir / "model.step"), "stl": str(model_dir / "model.stl")}
    return report


# ---------------------------------------------------------------- render
VIEWS = [  # name, direction from object to camera, up hint, axis labels
    ("Iso", (1, -1, 1), (0, 0, 1), ""),
    ("Front", (0, -1, 0), (0, 0, 1), "X right, Z up"),
    ("Top", (0, 0, 1), (0, 1, 0), "X right, Y up"),
    ("Right", (1, 0, 0), (0, 0, 1), "Y right, Z up"),
]


def tessellate_by_face(shape, tol):
    verts, tris, fids = [], [], []
    off = 0
    for i, f in enumerate(shape.faces()):
        v, t = f.tessellate(tol, 0.3)
        if not t:
            continue
        verts.extend((p.X, p.Y, p.Z) for p in v)
        tris.extend((a + off, b + off, c + off) for a, b, c in t)
        fids.extend([i] * len(t))
        off += len(v)
    return np.array(verts, float), np.array(tris, int), np.array(fids, int)


def rasterize(V, T, fid, d, up, scale, center, px, return_z=False, face_colors=None):
    d = np.array(d, float); d /= np.linalg.norm(d)
    f = -d
    r = np.cross(f, up); r /= np.linalg.norm(r)
    u = np.cross(r, f)
    P = V - center
    sx = P @ r * scale + px / 2
    sy = px / 2 - P @ u * scale
    sz = P @ f
    zbuf = np.full((px, px), np.inf)
    shade = np.ones((px, px))
    ids = np.full((px, px), -1)
    tri = T
    n = np.cross(V[tri[:, 1]] - V[tri[:, 0]], V[tri[:, 2]] - V[tri[:, 0]])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
    light = 0.6 * d + 0.5 * u + 0.3 * r
    light /= np.linalg.norm(light)
    lum = 0.30 + 0.70 * np.abs(n @ light)
    X, Y, Z = sx[tri], sy[tri], sz[tri]
    for k in range(len(tri)):
        x, y, z = X[k], Y[k], Z[k]
        x0, x1 = max(int(x.min()), 0), min(int(x.max()) + 1, px - 1)
        y0, y1 = max(int(y.min()), 0), min(int(y.max()) + 1, px - 1)
        if x0 > x1 or y0 > y1:
            continue
        den = (y[1] - y[2]) * (x[0] - x[2]) + (x[2] - x[1]) * (y[0] - y[2])
        if abs(den) < 1e-12:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        w0 = ((y[1] - y[2]) * (gx - x[2]) + (x[2] - x[1]) * (gy - y[2])) / den
        w1 = ((y[2] - y[0]) * (gx - x[2]) + (x[0] - x[2]) * (gy - y[2])) / den
        w2 = 1 - w0 - w1
        m = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        if not m.any():
            continue
        depth = w0 * z[0] + w1 * z[1] + w2 * z[2]
        sub = zbuf[y0:y1 + 1, x0:x1 + 1]
        m &= depth < sub
        sub[m] = depth[m]
        shade[y0:y1 + 1, x0:x1 + 1][m] = lum[k]
        ids[y0:y1 + 1, x0:x1 + 1][m] = fid[k]
    # B-rep edges = face-id boundaries; silhouettes = object/background boundaries
    edge = np.zeros((px, px), bool)
    for a, b in ((ids[1:, :], ids[:-1, :]), (ids[:, 1:], ids[:, :-1])):
        diff = a != b
        if a.shape[0] < px:
            edge[1:, :] |= diff; edge[:-1, :] |= diff
        else:
            edge[:, 1:] |= diff; edge[:, :-1] |= diff
    img = np.ones((px, px, 3))
    obj = ids >= 0
    if face_colors is None:
        img[obj] = shade[obj, None] * np.array([0.50, 0.68, 0.92])
    else:  # one RGB (0..1) per face id: lets several parts or a cut face have their own colour
        img[obj] = shade[obj, None] * np.asarray(face_colors, float)[ids[obj]]
    img[edge] = (0.08, 0.10, 0.15)
    img = (img * 255).astype(np.uint8)
    return (img, zbuf) if return_z else img


def cmd_render(model_dir: Path, px: int):
    from build123d import import_step
    from PIL import Image, ImageDraw
    shape = import_step(str(model_dir / "model.step"))
    bb = shape.bounding_box()
    diag = max(bb.diagonal, 1e-6)
    V, T, fid = tessellate_by_face(shape, tol=diag / 800)
    center = np.array([bb.center().X, bb.center().Y, bb.center().Z])
    scale = px * 0.86 / diag  # same scale in every view: sizes are comparable across views
    tiles = []
    for name, d, up, lab in VIEWS:
        im = Image.fromarray(rasterize(V, T, fid, d, np.array(up, float), scale, center, px))
        dr = ImageDraw.Draw(im)
        dr.text((8, 6), f"{name}  {lab}", fill=(20, 20, 20))
        tiles.append(im)
    head = 26
    sheet = Image.new("RGB", (px * 2 + 6, px * 2 + 6 + head), (200, 200, 200))
    for i, im in enumerate(tiles):
        sheet.paste(im, ((i % 2) * (px + 6), head + (i // 2) * (px + 6)))
    ImageDraw.Draw(sheet).text(
        (8, 7), f"{model_dir.name}   bbox {bb.size.X:.2f} x {bb.size.Y:.2f} x {bb.size.Z:.2f} mm   "
        f"(dark lines = B-rep face edges; all views same scale)", fill=(0, 0, 0))
    out = model_dir / "views.png"
    sheet.save(out)
    return {"ok": True, "png": str(out), "triangles": len(T)}


def _load(model_dir: Path):
    from build123d import import_step
    f = model_dir / "model.step"
    if not f.exists():
        raise FileNotFoundError(f"no built model at {model_dir.name}: call build first")
    return import_step(str(f))


def _report(model_dir: Path, shape):
    """The saved build report. One written by an older version gets today's openings and walls, in memory
    only: the file is left alone."""
    f = model_dir / "inspect.json"
    rep = json.loads(f.read_text()) if f.exists() else {}
    return rep if rep.get("checks") == perceive.walls.CHECKS else rep | perceive.checks(shape)


def cmd_perceive(mode, args):
    """describe/section/ray/fit/labels/drawing; args is a JSON object."""
    a = json.loads(args)
    if mode == "animate":
        import animate
        parts = []
        reports = {}
        for prt in a["parts"]:
            pd = Path(prt["dir"])
            parts.append({"name": pd.name, "shape": _load(pd), "move": prt.get("move")})
            if a.get("auto", True):
                reports[pd.name] = _report(pd, parts[-1]["shape"])
        from annotate import VIEW_DIRS
        res = animate.run(a["mode"], parts, Path(a["out"]), VIEW_DIRS[a.get("view", "iso")][0],
                          a.get("frames", 36), a.get("labels"), a.get("auto", True), reports,
                          a.get("axis", "y"), int(a.get("px", 600)), int(a.get("fps", 12)))
        return {"ok": True, **res}
    if mode in ("labels", "drawing"):
        import annotate
        d = Path(a["dir"])
        shape = _load(d)
        rep = _report(d, shape)
        if mode == "labels":
            png = d / f"labeled_{a['view']}.png"
            placed = annotate.render_labeled(shape, png, a["view"], a.get("labels"), a.get("auto", True),
                                             rep, int(a.get("px", 900)))
            return {"ok": True, "png": str(png), "labels": placed}
        res = annotate.drawing(shape, d, rep, tuple(a["views"]), a.get("title"),
                               a.get("openings", True), a.get("holes", True))
        return {"ok": True, **res}
    if mode == "describe":
        return {"ok": True, **perceive.describe(_load(Path(a["dir"])))}
    if mode == "section":
        return {"ok": True, **perceive.section(_load(Path(a["dir"])), a["axis"], float(a["at"]))}
    if mode == "ray":
        return {"ok": True, **perceive.ray(_load(Path(a["dir"])), a["origin"], a["direction"])}
    if mode == "fit":
        from build123d import Pos, Rot
        sa, sb = _load(Path(a["a"])), _load(Path(a["b"]))
        about, move = a.get("about") or [0, 0, 0], a.get("move_b") or [0, 0, 0]
        if a.get("rotate_b"):  # about the given point, X then Y then Z, before the move
            sb = Pos(*about) * Rot(*a["rotate_b"]) * Pos(*(-c for c in about)) * sb
        if any(move):
            sb = Pos(*move) * sb
        return {"ok": True, **perceive.fit(sa, sb, tuple(a["directions"]), float(a["limit"]), a.get("turn"),
                                           [x + y for x, y in zip(about, move)])}
    raise ValueError(f"unknown mode {mode}")


if __name__ == "__main__":
    reply = os.dup(1)  # the real stdout, kept for the one JSON line
    os.dup2(2, 1)      # anything else written to stdout from here on ends up in stderr
    mode, d = sys.argv[1], Path(sys.argv[2])
    try:
        if mode == "build":
            res = cmd_build(d)
        elif mode == "render":
            res = cmd_render(d, int(sys.argv[3]))
        else:
            res = cmd_perceive(mode, sys.argv[2])
    except Exception as e:  # noqa: BLE001 - worker must always print a JSON result
        res = {"ok": False, "error": f"worker crashed: {type(e).__name__}: {e}",
               "traceback_tail": traceback.format_exc().strip().splitlines()[-6:]}
    with os.fdopen(reply, "w") as f:
        f.write(json.dumps(res) + "\n")
