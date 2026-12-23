"""CAD worker: runs in its own process so a crash or hang never takes down the MCP server.

  python worker.py build  <model_dir>      # runs model_dir/model.py, writes step/stl/inspect.json
  python worker.py render <model_dir> <px> # writes model_dir/views.png from model.step

Writes exactly one line to stdout: a JSON object. Everything else that prints (the CAD engine does, from
C++, sometimes only when the process ends) goes to stderr.
"""
import contextlib
import io
import itertools
import json
import os
import re
import sys
import traceback
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import features  # noqa: E402
import importers  # noqa: E402
import perceive  # noqa: E402
import rules  # noqa: E402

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
    (r"SystemExit", "The model called exit() or quit(). Leave that out: the source must run to its end."),
]


def hints_for(text):
    return [h for pat, h in HINTS if re.search(pat, text, re.IGNORECASE)]


# ---------------------------------------------------------------- build
def find_result(ns):
    from build123d import BuildPart, Shape
    if "result" in ns:
        r = ns["result"]
        if isinstance(r, dict):  # several named parts
            if not r or not all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", str(k)) for k in r):
                raise ValueError("a result with several parts must be a dict: names (letters, digits, _ or -) to shapes")
            return {str(k): v.part if isinstance(v, BuildPart) else v for k, v in r.items()}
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


def inspect_shape(shape):
    bb = shape.bounding_box()
    solids = shape.solids()
    faces = shape.faces()
    ftypes = {}
    for f in faces:
        ftypes[f.geom_type.name] = ftypes.get(f.geom_type.name, 0) + 1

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
            com = [round(c, 3) + 0.0 for c in (cm.X, cm.Y, cm.Z)]  # + 0.0: no -0.0
        except Exception:  # noqa: BLE001, S110 - center of mass is optional; report null
            pass

    return {
        "valid": bool(shape.is_valid),
        "solids": len(solids),
        "volume_mm3": round(vol, 3),
        "area_mm2": round(shape.area, 3),
        "bbox_size": [round(bb.size.X, 3), round(bb.size.Y, 3), round(bb.size.Z, 3)],
        "bbox_min": [round(c, 3) + 0.0 for c in (bb.min.X, bb.min.Y, bb.min.Z)],
        "bbox_max": [round(c, 3) + 0.0 for c in (bb.max.X, bb.max.Y, bb.max.Z)],
        "center_of_mass": com,
        "counts": {"faces": len(faces), "edges": len(shape.edges()), "vertices": len(shape.vertices())},
        "face_types": ftypes,
        "cylindrical_features": features.cylinders(shape),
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
        """The last good built shape of another model, or of a part ("box/lid"), for fits and booleans."""
        d = _model(model_dir.parent, name)
        if d is None:
            raise FileNotFoundError(f"model {name!r} has no successful build")
        return _load(d)

    ns["load_import"] = load_import
    ns["load_model"] = load_model
    out = io.StringIO()
    try:
        exec("from build123d import *", ns)  # noqa: S102 - running the agent's model code is this worker's job; isolated process
        code = compile(src, "model.py", "exec")
        with contextlib.redirect_stdout(out):
            exec(code, ns)  # noqa: S102 - see above
        shape = find_result(ns)
        for label, part in (shape.items() if isinstance(shape, dict) else [("", shape)]):
            if part is None or not (part.faces() or part.edges()):
                raise ValueError(f"{f'part {label!r}' if label else 'the final shape'} is empty: "
                                 "a subtraction or intersection left nothing")
    except (Exception, SystemExit) as e:  # noqa: BLE001 - any model error becomes a structured report for the agent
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

    extra = {"model_output": out.getvalue().splitlines()[-30:]}
    if isinstance(ns.get("report"), dict):
        extra["model_report"] = json.loads(json.dumps(ns["report"], default=str))
    if not isinstance(shape, dict):
        return {"ok": True, **_write(model_dir, shape, extra)}
    return {"ok": True, **_write_assembly(model_dir, shape, extra)}


def _write(d: Path, shape, extra):
    """Report on one part and write its files."""
    from build123d import export_step, export_stl
    report = inspect_shape(shape) | extra
    try:
        report |= perceive.checks(shape)
    except Exception as e:  # noqa: BLE001 - perception is extra; never fail a good build on it
        report["warnings"].append(f"perception failed: {type(e).__name__}: {e}")
    d.mkdir(parents=True, exist_ok=True)
    export_step(shape, str(d / "model.step"))
    export_stl(shape, str(d / "model.stl"))
    (d / "inspect.json").write_text(json.dumps(report, indent=1))
    saved = _rules_file(d)  # requirements given to `check` are measured again on every build
    if saved.exists():
        wanted = json.loads(saved.read_text())
        left = wanted.pop("fits", [])  # these need other parts and more time
        met, of, lines = rules.run(wanted, report, shape) if set(wanted) - {"tol"} else (0, 0, [])
        report["requirements"] = {"met": met, "of": of, "failed": [x for x in lines if x.startswith("FAIL")], "fits": len(left)}
    return report | {"files": {"step": str(d / "model.step"), "stl": str(d / "model.stl")}}


def _write_assembly(d: Path, parts, extra):
    """Every part like a model of its own (name/part), the whole together, and how each pair sits."""
    import motion
    from build123d import Compound, export_step, export_stl
    reports = {k: _write(d / "parts" / k, s, {}) for k, s in parts.items()}
    pairs = []
    for a, b in itertools.combinations(parts, 2):
        v = motion.overlap_volume(parts[a], parts[b])
        gap, _, _, sure = motion.min_gap(parts[a], parts[b]) if v <= 1e-4 else (0.0, None, None, True)
        pairs.append({"a": a, "b": b, "overlap_mm3": round(v, 4), "gap": gap} | ({} if sure else {"note": perceive.UNSURE_GAP}))
    for k, s in parts.items():
        s.label = k
    whole = Compound(label=d.name, children=list(parts.values()))
    bb = whole.bounding_box()
    export_step(whole, str(d / "model.step"))
    export_stl(whole, str(d / "model.stl"))
    size = lambda v: [round(c, 3) + 0.0 for c in (v.X, v.Y, v.Z)]  # noqa: E731
    each = list(reports.values())
    volume = sum(r["volume_mm3"] for r in each)
    count = lambda key: dict(sum((Counter(r[key]) for r in each), Counter()))  # noqa: E731
    middle = [round(sum(r["volume_mm3"] * r["center_of_mass"][k] for r in each) / volume, 3) + 0.0 for k in range(3)] \
        if volume and all(r["center_of_mass"] for r in each) else None
    whole = {"checks": perceive.walls.CHECKS, "parts": list(parts), "pairs": pairs, "bbox_size": size(bb.size), "bbox_min": size(bb.min),
             "bbox_max": size(bb.max), "volume_mm3": round(volume, 3),
             # servers from before v0.6 print these as well
             "valid": all(r["valid"] for r in each), "solids": sum(r["solids"] for r in each), "center_of_mass": middle,
             "area_mm2": round(sum(r["area_mm2"] for r in each), 3), "counts": count("counts"), "face_types": count("face_types")} | extra
    (d / "inspect.json").write_text(json.dumps(whole, indent=1))
    return whole | {"reports": reports, "files": {"step": str(d / "model.step"), "stl": str(d / "model.stl")}}


# ---------------------------------------------------------------- render
VIEWS = [  # name, direction from object to camera, up hint, axis labels
    ("Iso", (1, -1, 1), (0, 0, 1), ""),
    ("Front", (0, -1, 0), (0, 0, 1), "X right, Z up"),
    ("Top", (0, 0, 1), (0, 1, 0), "X right, Y up"),
    ("Right", (1, 0, 0), (0, 0, 1), "Y right, Z up"),
]


def tessellate_by_face(shape, tol):
    """Corners, triangles and the face number of each triangle; `tol` in mm."""
    from motion import mesh
    return mesh(list(enumerate(shape.faces())), tol, whole=shape)


PART_COLORS = [(0.50, 0.68, 0.92), (1.00, 0.45, 0.16), (0.45, 0.78, 0.50), (0.80, 0.60, 0.90),
               (0.95, 0.80, 0.30), (0.60, 0.60, 0.65)]


def part_ink(k):
    """The color of part k for its label: the same hue, strong enough for a line on white."""
    c = np.array(PART_COLORS[k % len(PART_COLORS)])
    c = c - 0.6 * c.min()
    return tuple(int(v) for v in np.round(150 * c / c.max()))


def tessellate_scene(shapes, tol):
    """Several shapes as one mesh, with a color per face."""
    Vs, Ts, Fs, colors, v, f = [], [], [], [], 0, 0
    for k, x in enumerate(shapes):
        V, T, fid = tessellate_by_face(x, tol)
        Vs.append(V)
        Ts.append(T + v)
        Fs.append(fid + f)
        n = len(x.faces())
        colors += [PART_COLORS[k % len(PART_COLORS)]] * n
        v, f = v + len(V), f + n
    return np.vstack(Vs), np.vstack(Ts), np.concatenate(Fs), np.array(colors)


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
    else:  # one RGB (0..1) per face id: lets several parts or a cut face have their own color
        img[obj] = shade[obj, None] * np.asarray(face_colors, float)[ids[obj]]
    img[edge] = (0.08, 0.10, 0.15)
    img = (img * 255).astype(np.uint8)
    return (img, zbuf, ids) if return_z else img


def cmd_render(model_dir: Path, px: int):
    from build123d import Compound
    from PIL import Image, ImageDraw
    scene = _scene(model_dir)
    bb = Compound(children=[x for _, x in scene]).bounding_box() if len(scene) > 1 else scene[0][1].bounding_box()
    diag = max(bb.diagonal, 1e-6)
    V, T, fid, colors = tessellate_scene([x for _, x in scene], tol=diag / 800)
    center = np.array([bb.center().X, bb.center().Y, bb.center().Z])
    scale = px * 0.86 / diag  # same scale in every view: sizes are comparable across views
    tiles = []
    for name, d, up, lab in VIEWS:
        im = Image.fromarray(rasterize(V, T, fid, d, np.array(up, float), scale, center, px, face_colors=colors))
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


def _model(root: Path, name):
    """Folder of a built model, or of a part of one ("box/lid"); None if there is none."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}(/[A-Za-z0-9_-]{1,64})?", name):
        raise ValueError(f"bad model name {name!r}")
    model, _, part = name.partition("/")
    d = root / model / "parts" / part if part else root / model
    return d if (d / "model.step").exists() else None


def _root(d: Path):
    """The folder all models are in, from a model's or a part's folder."""
    return d.parents[2] if d.parent.name == "parts" else d.parent


def _rules_file(d: Path):
    """Saved requirements. A part's are kept beside its model: the parts folder is replaced on every build."""
    return d.parents[1] / f"rules.{d.name}.json" if d.parent.name == "parts" else d / "rules.json"


def _load(model_dir: Path):
    from build123d import import_step
    f = model_dir / "model.step"
    if not f.exists():
        raise FileNotFoundError(f"no built model at {model_dir.name}: call build first")
    return import_step(str(f))


def _scene(model_dir: Path):
    """[(name, shape)]: the parts of an assembly, or the model itself."""
    parts = json.loads((model_dir / "inspect.json").read_text()).get("parts") if (model_dir / "inspect.json").exists() else None
    return [(p, _load(model_dir / "parts" / p)) for p in parts] if parts else [(model_dir.name, _load(model_dir))]


def _report(model_dir: Path, shape):
    """The saved build report. One written by an older version gets today's holes, openings and walls, in memory
    only: the file is left alone."""
    f = model_dir / "inspect.json"
    rep = json.loads(f.read_text()) if f.exists() else {}
    if rep.get("checks") == perceive.walls.CHECKS:
        return rep
    return (rep or inspect_shape(shape)) | perceive.checks(shape) | {"cylindrical_features": features.cylinders(shape)}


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
                                             rep, int(a.get("px", 900)), _scene(d))
            return {"ok": True, "png": str(png), "labels": placed}
        import drawing
        try:
            res = drawing.draw(shape, d, rep, a.get("views"), a.get("title"), a.get("openings", True), a.get("holes", True),
                               a.get("sections"))
        except ValueError as e:  # a view or section that cannot be drawn: say why, plainly
            return {"ok": False, "error": str(e)}
        for cut in res["sections"]:
            del cut["hatch"]
        return {"ok": True, **res}
    if mode == "print":
        import printing
        d = Path(a["dir"])
        shape = _load(d)
        r = printing.printability(shape, a["up"], a["max_overhang"], a["max_bridge"], a["nozzle"])
        for x in r["regions"]:
            x["words"] = rules.describe_region(x)
        return {"ok": True, **r, "wall": _report(d, shape).get("wall_min")}
    if mode == "check":
        d = Path(a["dir"])
        saved, shape = _rules_file(d), _load(d)
        if a.get("rules") is None:
            wanted = json.loads(saved.read_text())
        else:
            wanted = a["rules"]
            try:
                rules.validate(wanted)
            except ValueError as e:
                return {"ok": False, "error": str(e)}

        def partner(name):
            own = d.parent / name  # a part names the other parts of its model without the model's name
            if d.parent.name == "parts" and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) and (own / "model.step").exists():
                return _load(own)
            other = _model(_root(d), name)
            return other and _load(other)
        met, of, lines = rules.run(wanted, _report(d, shape), shape, partner)
        if not of:
            return {"ok": False, "error": "there is nothing to check in these rules"}
        if a.get("rules") is not None:
            saved.write_text(json.dumps(wanted, indent=1))
        return {"ok": True, "met": met, "of": of, "lines": lines}
    if mode == "describe":
        return {"ok": True, **perceive.describe(_load(Path(a["dir"])))}
    if mode == "section":
        return {"ok": True, **perceive.section(_load(Path(a["dir"])), a["axis"], float(a["at"]))}
    if mode == "ray":
        return {"ok": True, **perceive.ray(_load(Path(a["dir"])), a["origin"], a["direction"])}
    if mode == "fit":
        sb, about = perceive.placed(_load(Path(a["b"])), a.get("move_b"), a.get("rotate_b"), a.get("about"))
        return {"ok": True, **perceive.fit(_load(Path(a["a"])), sb, tuple(a["directions"]), float(a["limit"]), a.get("turn"), about)}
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
