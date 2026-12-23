"""build123d CAD MCP server: lets an agent build, inspect and look at parametric CAD models.

Run: <venv>/bin/python server.py      (stdio transport)
Env: CAD_MODELS_DIR  where models are kept (default: ./cad_models next to this file's parent)
"""
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.utilities.types import Image

HERE = Path(__file__).resolve().parent
WORKER = HERE / "worker.py"
sys.path.insert(0, str(HERE))
import importers  # noqa: E402
from importlib.util import find_spec  # noqa: E402

from variants import set_constants  # noqa: E402
from walls import CHECKS  # noqa: E402
MODELS = Path(os.environ.get("CAD_MODELS_DIR", HERE.parent / "cad_models")).resolve()
MODELS.mkdir(parents=True, exist_ok=True)

THREADS = (
    " Threads and standard parts come from bd_warehouse, which is installed: IsoThread (bd_warehouse.thread), screws, "
    "nuts, washers and heat-set inserts (fastener), bearings, gears. A printed thread pair: give the inside thread "
    "0.4 mm more major diameter and shift it half a pitch along the axis; pass timeout_s=300, helical faces are slow. "
    "Below M6 use heat-set inserts or self-cutting screws instead of printed threads."
) if find_spec("bd_warehouse") else ""

mcp = MCPServer(
    "build123d-cad",
    instructions=(
        "Parametric CAD with build123d (Python, units = mm). Workflow: write the model with `build` (the code must "
        "leave the final shape in a variable named `result`, or a dict of named parts), state the requirements once "
        "with `check` (every later build measures them again), read the numeric report, fix, repeat. Trust the "
        "numbers, not the pictures: `describe`, `section` and `ray` for details, `fit` for two parts against each "
        "other (gap, travel, turning play), `printability` for overhangs and which way up. Change constants with "
        "build(params={...}) instead of sending the source again. `render_views` and `render_labeled` confirm the "
        "overall look, `drawing` makes a dimensioned 2D drawing (SVG/PDF), `animate` a GIF/MP4. "
        "A model can publish its own measurements by setting a dict named `report`; print() output is returned too. "
        "Outside parts (STEP/BREP/STL, downloaded by the user) come in with `import_model`; "
        "any model can then use `load_model(\"name\")` to fit or combine with it. "
        "Outputs STEP and STL per model." + THREADS
    ),
)

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def tool():
    """Plain text replies. A structured reply reaches the agent as one JSON string, every line break written \\n."""
    return mcp.tool(structured_output=False)


def _model_dir(name: str) -> Path:
    """Folder of a model, or of one part of it: "box/lid"."""
    if _name_error(name):
        raise ValueError(_name_error(name))
    model, _, part = name.partition("/")
    return MODELS / model / "parts" / part if part else MODELS / model


def _name_error(name: str, whole: bool = False) -> str | None:
    """Message for an invalid model name, returned to the agent instead of raising
    (a raised error reaches the client only as a generic 'Error executing tool')."""
    model, slash, part = name.partition("/")
    if NAME_RE.match(model) and (not slash or NAME_RE.match(part)):
        if whole and slash:
            return f"'{part}' is a part of '{model}': rebuild '{model}' to change it"
        return None
    return f"Invalid model name {name!r}: name must be 1-64 chars of letters, digits, _ or -"


def _run_worker(args: list[str], timeout: int) -> dict:
    try:
        p = subprocess.run([sys.executable, str(WORKER), *args], capture_output=True,
                           text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"Timed out after {timeout}s. The model may be too heavy "
                "(very many features, tiny fillets on complex edges) or stuck in a loop."}
    try:
        r = json.loads(p.stdout)
    except ValueError:  # it died before it could answer
        how = signal.Signals(-p.returncode).name if p.returncode < 0 else f"exit code {p.returncode}"
        why = {"SIGKILL": "The system stopped it, usually because memory ran out: close other programs or simplify the model.",
               "SIGTERM": "Something outside stopped it. Try again.", "SIGINT": "Something outside stopped it. Try again."}.get(
            how, "Usually the CAD engine failed on a hard boolean, fillet or import: undo or simplify the last step you added.")
        r = {"ok": False, "error": f"The CAD process crashed ({how}). {why}",
             "stderr_tail": p.stderr.strip().splitlines()[-8:]}
    if said := _engine_errors(p.stderr):
        r["engine_messages"] = said
    return r


def _engine_errors(stderr: str) -> list:
    """Error lines the CAD engine printed itself: often the only place the real reason is given."""
    out = []
    for line in re.sub(r"\x1b\[[0-9;]*m", "", stderr).splitlines():
        text = " ".join(line.replace("*", " ").split())
        if re.search(r"\bERR\b|\bFAIL\b", line) and text not in out:
            out.append(text[:300])
    return out[:5]


def _fmt_assembly(name: str, r: dict) -> str:
    out = [f"OK '{name}'  {len(r['parts'])} parts: {', '.join(r['parts'])}",
           "bbox {} x {} x {} mm   volume {} mm3".format(*r["bbox_size"], r["volume_mm3"])]
    for p in r["pairs"]:
        how = f"OVERLAP of {p['overlap_mm3']} mm3" if p["overlap_mm3"] > 1e-4 else \
            "touching" if p["gap"] == 0 else f"no overlap, {p['gap']:g} mm apart"
        out.append(f"  {p['a']} + {p['b']}: {how}" + (f" ({p['note']})" if p.get("note") else ""))
    if any(p["overlap_mm3"] > 1e-4 for p in r["pairs"]):
        out.append(f"  call fit with \"{name}/<part>\" names to see where")
    if r.get("model_report"):
        out.append("model report: " + json.dumps(r["model_report"]))
    if r.get("model_output"):
        out.append("model output (print):\n  " + "\n  ".join(r["model_output"]))
    if r.get("files"):
        out.append(f"files: {r['files']['step']} , {r['files']['stl']} (all parts), and one of each in parts/<name>/")
    for p, part in (r.get("reports") or {}).items():
        out += ["", _fmt_report(f"{name}/{p}", part | {"ok": True})]
    return "\n".join(out)


def _fmt_report(name: str, r: dict) -> str:
    if r.get("ok") and r.get("parts"):
        return _fmt_assembly(name, r)
    if not r.get("ok"):
        out = [f"BUILD FAILED for '{name}': {r.get('error')}"]
        if r.get("line"):
            out.append(f"At model.py line {r['line']}:\n{r.get('context', '')}")
        for h in r.get("hints", []):
            out.append(f"Hint: {h}")
        if r.get("engine_messages"):
            out.append("The CAD engine said:\n  " + "\n  ".join(r["engine_messages"]))
        if r.get("model_output"):
            out.append("model output (print) before the error:\n  " + "\n  ".join(r["model_output"]))
        if r.get("traceback_tail"):
            out.append("Traceback tail:\n" + "\n".join(r["traceback_tail"]))
        if r.get("stderr_tail"):
            out.append("stderr:\n" + "\n".join(r["stderr_tail"]))
        return "\n".join(out)
    sx, sy, sz = r["bbox_size"]
    out = [f"OK '{name}'  valid={r['valid']}  solids={r['solids']}",
           f"bbox {sx} x {sy} x {sz} mm   (min {r['bbox_min']}  max {r['bbox_max']})",
           f"volume {r['volume_mm3']} mm3   area {r['area_mm2']} mm2   center of mass {r['center_of_mass']}",
           f"topology {r['counts']}   face types {r['face_types']}"]
    feats = r.get("cylindrical_features", [])
    if feats:
        out.append("cylindrical features:")
        for f in feats:
            size = f"D{f['diameter']} len {f['length']}" if "diameter" in f else f"R{f['radius']}"
            if "through" in f and f["type"] == "hole":
                size += " through" if f["through"] else " blind"
            if c := f.get("counterbore"):
                size += f", counterbore D{c['diameter']} x {c['depth']} deep"
            if c := f.get("countersink"):
                size += f", countersink D{c['diameter']} x {c['angle']} deg"
            more = f" (+{f['count'] - 6} more)" if f["count"] > 6 else ""
            out.append(f"  {f['count']}x {f['type']:<15} {size:<18} axis {f['axis']}  at {f['at'][:6]}{more}")
    out.extend(_fmt_openings(r.get("openings_by_side")))
    out.extend(_fmt_walls(r))
    if q := r.get("requirements"):
        out.append(f"requirements: {'all ' + str(q['of']) if q['met'] == q['of'] else str(q['met']) + ' of ' + str(q['of'])} met"
                   + (f" ({q['fits']} fit rule{'s' if q['fits'] > 1 else ''} not run; call check)" if q["fits"] else ""))
        out.extend(f"  {x}" for x in q["failed"])
    if r.get("model_report"):
        out.append("model report: " + json.dumps(r["model_report"]))
    if r.get("model_output"):
        out.append("model output (print):\n  " + "\n  ".join(r["model_output"]))
    for w in r.get("warnings", []):
        out.append(f"WARNING: {w}")
    if r.get("engine_messages"):
        out.append("WARNING: the CAD engine reported problems, so check the result:\n  "
                   + "\n  ".join(r["engine_messages"]))
    if r.get("files"):
        out.append(f"files: {r['files']['step']} , {r['files']['stl']}")
    return "\n".join(out)


def _fmt_walls(r: dict) -> list:
    out, wm = [], r.get("wall_min") or {}
    if wm.get("t") is not None:
        line = f"thinnest wall: {wm['t']} mm at {wm['at']}"
        if n := wm.get("thin_count"):
            line += f"; {n} place{'s' if n > 1 else ''} under {wm['thin_threshold']} mm (describe lists them)"
        if wm.get("partial"):
            why = f"no time to measure {wm['unmeasured']} more" if wm.get("unmeasured") else f"{wm['probed']} of {wm['of']} faces checked"
            line += f"  (PARTIAL: {why}, there may be a thinner one)"
        out.append(line)
    if edges := r.get("sharp_edges"):
        e = edges[0]
        out.append(f"sharp edges, where the material tapers to nothing: {len(edges)}{'+' if len(edges) >= 20 else ''}, "
                   f"the sharpest {e['angle']} deg at {e['at']}, {e['length']} mm long")
    return out


def _fmt_openings(ob) -> list:
    if not ob:
        return []
    out = ["openings through each bounding-box side (exact, world mm):"]
    for side, v in ob.items():
        out.append(f"  {side}: {v['count']} at {v['probe_plane']}")
        shown, more = [], {}
        for o in v["openings"]:  # a gear's 24 tooth gaps: show 8, count the rest
            alike = [k for k in more if k[0] == o["kind"] and abs(k[1] - o["area"]) <= max(0.02, 0.003 * k[1])]
            key = alike[0] if alike else (o["kind"], o["area"])
            more[key] = more.get(key, 0) + 1
            if more[key] <= 8:
                shown.append((key, o))
        for n, (key, o) in enumerate(shown):
            b = "  ".join(f"{k} {lo}..{hi}" for k, (lo, hi) in o["bounds"].items())
            out.append(f"     {o['kind']:<20} {b}   size {o['size'][0]} x {o['size'][1]}")
            if more[key] > 8 and not any(k == key for k, _ in shown[n + 1:]):
                out.append(f"       +{more[key] - 8} more like these ({key[1]} mm2 each; describe lists them all)")
        if v.get("unsure"):
            out.append(f"     NOTE: {v['unsure']}; check this side with section")
    return out


def _perceive(mode: str, args: dict, timeout: int = 120) -> str:
    r = _run_worker([mode, json.dumps(args)], timeout)
    if not r.get("ok"):
        return f"{mode} failed: {r.get('error')}\n" + "\n".join(r.get("traceback_tail", []))
    r.pop("ok")
    return json.dumps(r, indent=1)


def _parts(name: str) -> list:
    """Names of the parts of a built model that has several, else an empty list."""
    f = _model_dir(name) / "inspect.json"
    return json.loads(f.read_text()).get("parts") or [] if f.exists() else []


def _built(name: str, one_part: bool = False) -> str | None:
    if err := _name_error(name):
        return err
    if not (_model_dir(name) / "model.step").exists():
        return f"No built model '{name}'. Call build first."
    if one_part and (parts := _parts(name)):
        return f"'{name}' has several parts; use one of them: {', '.join(f'{name}/{p}' for p in parts)}"
    return None


@tool()
def describe(name: str) -> str:
    """Read the model as structured numbers instead of pictures: envelope, every opening through
    each side (holes, notches, open faces, with exact world bounds), wall thickness (min, where,
    and every wall under 1.2 mm), and the section profile at 4 heights."""
    if err := _built(name):
        return err
    return _perceive("describe", {"dir": str(_model_dir(name))})


@tool()
def section(name: str, axis: str, at: float) -> str:
    """Exact planar cut normal to world axis ('x'|'y'|'z') at coordinate `at`: each material
    region with its bounds, area and holes. Use it to check a wall, a pocket or a cross-profile."""
    if err := _built(name):
        return err
    if axis.lower() not in ("x", "y", "z"):
        return "axis must be 'x', 'y' or 'z'"
    return _perceive("section", {"dir": str(_model_dir(name)), "axis": axis.lower(), "at": at})


@tool()
def ray(name: str, origin: list[float], direction: list[float]) -> str:
    """Cast a ray: returns every stretch of material along it as [enter, exit, length] distances
    from origin. Use it for 'how thick is this here', 'what does a 25 mm screw pass through'."""
    if err := _built(name):
        return err
    return _perceive("ray", {"dir": str(_model_dir(name)), "origin": origin, "direction": direction})


@tool()
def check(name: str, rules: dict | None = None) -> str:
    """Check a built model against its requirements, and keep them: every later build of this model measures
    them again and reports what fails. State them once, right after the first build. Call without `rules` to run
    the saved ones, including fits.

    A number means equal within "tol" (default 0.02); [low, high] is a range, null = open. All lengths in mm.
      "valid": true, "solids": 1, "volume": [null, 20000]
      "size": [90, [null, 60], null]    x, y, z extent;  "min" / "max": lowest / highest x, y, z
      "wall": 0.8                       no wall thinner;  "sharp_edges": 0   at most this many
      "holes": [{"d": 3.4, "count": 4, "through": true, "at": [[24, 14], ...]}]   also depth, axis "x|y|z",
               counterbore, countersink (their diameters); "at" = position across the hole's axis
      "shafts": [{"d": 6, "count": 4, "height": 4, "at": [...]}]
      "screws": [{"size": "M3", "count": 4, "use": "clearance"}]   or "tapped" (metal), "plastic" (self-cutting)
      "openings": [{"side": "+x", "size": [15, 3], "count": 2, "at": [[9, 6.5], ...]}]   "at" = centers
      "report": {"backlash_mm": 0.12}   numbers the model publishes in its own `report`
      "print": {"up": "-z"}             prints that way up without supports; also max_overhang, max_bridge, nozzle
      "fits": [{"with": "base", "gap": 0.3, "travel": {"-z": 0.3}}]   this part against another model, or another
               part of the same one; also move, rotate,
               about, overlap, turn {"axis": "z", "total": [0.3, 0.8]} (degrees, both ways together)"""
    if err := _built(name, one_part=True):
        return err
    d = _model_dir(name)
    if rules is None and not (d.parents[1] / f"rules.{d.name}.json" if "/" in name else d / "rules.json").exists():
        return f"'{name}' has no saved requirements yet: call check with rules."
    r = _run_worker(["check", json.dumps({"dir": str(_model_dir(name)), "rules": rules})], 300)
    if not r.get("ok"):
        return f"check failed: {r.get('error')}"
    head = "all {of} requirements met" if r["met"] == r["of"] else "{met} of {of} requirements met"
    return "\n".join([head.format(**r), *sorted(r["lines"], key=lambda x: x[:4] == "PASS")])


@tool()
def printability(name: str, up: str = "+z", max_overhang: float = 45.0, max_bridge: float = 10.0,
                 nozzle: float = 0.4) -> str:
    """Will it 3D-print (FDM) without supports, standing with `up` ('+z', '-z', '+x', ...) pointing up?

    Lists every area steeper than max_overhang degrees from vertical: bridges (held on both sides, fine up to
    max_bridge mm), overhangs (held on one side, with how far they reach out) and parts that start in mid-air,
    each with its size, height above the bed and position. Also the area lying on the bed, walls under two lines
    of the nozzle, and the support each of the six ways up would need, best first."""
    if err := _built(name, one_part=True):
        return err
    if up not in ("+x", "-x", "+y", "-y", "+z", "-z"):
        return "up must be one of +x -x +y -y +z -z"
    r = _run_worker(["print", json.dumps({"dir": str(_model_dir(name)), "up": up, "max_overhang": max_overhang,
                                          "max_bridge": max_bridge, "nozzle": nozzle})], 180)
    if not r.get("ok"):
        return f"printability failed: {r.get('error')}"
    out = [f"{'needs supports' if r['needs_support'] else 'prints without supports'} with {up} up "
           f"(overhang limit {max_overhang:g} deg, bridge limit {max_bridge:g} mm)"]
    for x in r["regions"][:12]:
        out.append(f"  {'NEEDS SUPPORT' if x['needs_support'] else 'fine'}: {x['words']}")
    if len(r["regions"]) > 12:
        out.append(f"  +{len(r['regions']) - 12} more")
    out.append(f"on the bed: {r['bed_contact_mm2']} mm2")
    out.extend(f"NOTE: {n}" for n in r["notes"])
    t = (r.get("wall") or {}).get("t")
    if t is not None and t < 2 * nozzle:
        out.append(f"NOTE: the thinnest wall, {t} mm at {r['wall']['at']}, is {t / nozzle:.1f} lines of a {nozzle:g} mm nozzle"
                   + (": the slicer may leave it out" if t < nozzle else ""))
    out.append("least support first: " + "; ".join(
        f"{b['up']} up: {b['support_mm2']:g} mm2 (bed {b['bed_contact_mm2']:g} mm2, {b['height_mm']:g} mm tall)" for b in r["best"]))
    return "\n".join(out)


@tool()
def fit(a: str, b: str, move_b: list[float] | None = None, rotate_b: list[float] | None = None,
        about: list[float] | None = None, directions: list[str] | None = None, limit: float = 10.0,
        turn: str | None = None) -> str:
    """Fit check of part b against part a, both where they were built. First b can be turned by
    rotate_b=[rx, ry, rz] degrees about the point `about` (default the origin), then moved by move_b. Several
    angles work like Rot(rx, ry, rz) in a model: each next turn is about the part's own, already turned axis.
    a and b may be the same model, e.g. two equal gears.

    Returns the volume they share (and the box it is in, if they collide), the smallest gap with the two
    closest points, and how far b can travel along each direction ('+x','-x','+y','-y','+z','-z';
    default -z, +-x, +-y; [] for none) before it hits a, up to `limit` mm.
    turn='x'|'y'|'z' also measures how far b can turn each way, in degrees, about that axis through `about`
    (moved along with b): the play of a gear against its mate, or of a key in its slot. '+' is
    counter-clockwise looking against the axis; 'free' = all the way round."""
    for n in (a, b):
        if err := _built(n):
            return err
    dirs = ["-z", "+x", "-x", "+y", "-y"] if directions is None else directions
    if bad := [d for d in dirs if d not in ("+x", "-x", "+y", "-y", "+z", "-z")]:
        return f"unknown directions {bad}; use +x -x +y -y +z -z"
    if turn not in (None, "x", "y", "z"):
        return "turn must be 'x', 'y' or 'z'"
    for label, v in (("move_b", move_b), ("rotate_b", rotate_b), ("about", about)):
        if v is not None and len(v) != 3:
            return f"{label} must be three numbers"
    return _perceive("fit", {"a": str(_model_dir(a)), "b": str(_model_dir(b)), "move_b": move_b, "rotate_b": rotate_b,
                             "about": about, "directions": dirs, "limit": limit, "turn": turn}, timeout=300)


@tool()
def build(name: str, code: str | None = None, path: str | None = None, base: str | None = None,
          params: dict | None = None, timeout_s: int = 90) -> str:
    """Build a build123d model and return a numeric report (bbox, volume, validity, holes/bosses/
    fillets with sizes and positions, openings, thinnest wall, warnings). Pass the Python source as `code`, or
    `path` to a .py file. `from build123d import *` is already done. The final shape must be assigned to
    `result` (or be the only BuildPart in the script). Exports model.step and model.stl.

    Several parts in one model, sharing their constants: result = {"tray": tray, "lid": lid}. Each part gets its
    own report and files, every other tool takes it as "name/tray", and the report says how the parts sit together.

    Variants without sending the source again: params={"WALL": 1.2} changes constants at the top of the source;
    base="other_model" starts from that model's source. params alone rebuilds `name` with those values.

    Re-building with the same name replaces the model (previous source kept as model.prev.py); a failed rebuild
    keeps the last good model and saves the failing source as model.failed.py."""
    if err := _name_error(name, whole=True):
        return err
    if base is None and code is None and path is None and params:
        if not (_model_dir(name) / "model.py").exists():
            return f"There is no model '{name}' to change yet: pass code, path or base."
        base = name
    if sum(x is not None for x in (code, path, base)) != 1:
        return "Give exactly one of `code`, `path` or `base` (or only `params`, to change this model)."
    if base is not None:
        if err := _name_error(base, whole=True):
            return err
        f = _model_dir(base) / "model.py"
        if not f.exists():
            return f"No model '{base}' to start from."
        src = f.read_text()
    elif code is not None:
        src = code
    else:
        f = Path(path).expanduser()
        if not f.is_file():
            return f"No such file: {f}"
        src = f.read_text()
    head = ""
    if params:
        try:
            src, said = set_constants(src, params)
        except (ValueError, SyntaxError) as e:
            return f"Nothing built: {e}"
        head = f"parameters changed: {', '.join(said)}\n"
    return head + _build_src(name, src, timeout_s)[1]


def _build_src(name: str, src: str, timeout_s: int) -> tuple[bool, str]:
    """Build `src` as model `name`: (did it work, report text)."""
    d = _model_dir(name)
    d.mkdir(parents=True, exist_ok=True)
    cur = d / "model.py"
    # keep the last good outputs (and their source) aside; restore them if this build fails
    keep = d / ".last_good"
    shutil.rmtree(keep, ignore_errors=True)
    keep.mkdir()
    if cur.exists():
        shutil.copy2(cur, d / "model.prev.py")
        if (d / "model.step").exists():
            shutil.copy2(cur, keep / "model.py")
    cur.write_text(src)
    outputs = ("model.step", "model.stl", "inspect.json", "views.png", "parts")
    for f in outputs:
        if (d / f).exists():
            (d / f).replace(keep / f)
    began = time.time()
    r = _run_worker(["build", str(d)], timeout_s)
    entry = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "ok": bool(r.get("ok")), "seconds": round(time.time() - began, 1)}
    with (d / "history.jsonl").open("a") as log:  # one line per build: how many it took, and how long
        log.write(json.dumps(entry | ({} if r.get("ok") else {"error": str(r.get("error"))[:200]})) + "\n")
    text = _fmt_report(name, r)
    if not r.get("ok"):
        for f in outputs:  # what it had already written when it failed
            shutil.rmtree(d / f) if (d / f).is_dir() else (d / f).unlink(missing_ok=True)
        restored = [f for f in outputs if (keep / f).exists()]
        for f in restored:
            (keep / f).replace(d / f)
        if restored:
            # model.py must always match the outputs: put the good source back
            cur.replace(d / "model.failed.py")
            if (keep / "model.py").exists():
                (keep / "model.py").replace(cur)
            text += ("\nThe last good build is kept: STEP/STL/report and model.py are unchanged. "
                     "The failing source is saved as model.failed.py.")
    shutil.rmtree(keep, ignore_errors=True)
    return bool(r.get("ok")), text


@tool()
def import_model(name: str, path: str, scale: float = 1.0, rotate: list[float] | None = None,
                 move: list[float] | None = None, timeout_s: int = 180) -> str:
    """Import an outside CAD file (.step/.stp, .brep, or .stl) from a local path as a model.

    The file is checked (type, size, header), copied into the model's own folder and parsed only:
    nothing in it is executed. STEP/BREP keep exact geometry; STL triangles are sewn into a
    solid (or a shell if the mesh is open). Units are taken as mm: pass scale=25.4 for an inch
    file. rotate=[rx, ry, rz] degrees (as Rot(rx, ry, rz) in a model), then move=[x, y, z] place it, e.g.
    to sit a board on your standoffs. Returns the normal build report; then use describe/fit/render.
    Other models can use it with `load_model("<name>")`. Download files yourself: this tool
    takes local paths only, never URLs."""
    if err := _name_error(name, whole=True):
        return err
    if re.match(r"^[a-z][a-z0-9+.-]*://", path.strip(), re.I):
        return ("import_model takes a local file path, not a URL. Download the file yourself "
                "(check the source and license), then pass its path.")
    src = Path(path).expanduser()
    if not src.is_file():
        return f"No such file: {src}"
    try:
        kind = importers.kind_of(src)
    except ValueError as e:
        return str(e)
    size = src.stat().st_size
    if size > importers.MAX_BYTES:
        return f"File is {size / 1e6:.0f} MB; the limit is {importers.MAX_BYTES / 1e6:.0f} MB."
    if bad := importers.sniff(src, kind):
        return f"Refused {src.name}: {bad}."
    d = _model_dir(name)
    old_src = d / "model.py"
    if old_src.exists() and "load_import(" not in old_src.read_text():
        return (f"Model '{name}' exists and was not made by import_model; pick another name "
                "so the hand-written model is not replaced.")
    d.mkdir(parents=True, exist_ok=True)
    stored = "import" + src.suffix.lower()
    aside = d / ".import_prev"  # the file behind the last good import, until the new one has built
    aside.mkdir(exist_ok=True)
    for old in d.glob("import.*"):
        old.replace(aside / old.name)
    shutil.copy2(src, d / stored)
    digest = hashlib.sha256((d / stored).read_bytes()).hexdigest()[:16]
    rot = [float(x) for x in (rotate or [0, 0, 0])]
    mov = [float(x) for x in (move or [0, 0, 0])]
    code = (f"# Imported by import_model: {src.name} ({kind}, {size} bytes, sha256 {digest}...)\n"
            f"# Edit SCALE/ROTATE/MOVE and rebuild to re-place it.\n"
            f"SCALE = {float(scale)!r}\nROTATE = {rot!r}   # degrees, as in Rot(x, y, z)\n"
            f"MOVE = {mov!r}\n"
            f"result = load_import({stored!r}, SCALE, ROTATE, MOVE)\n")
    ok, text = _build_src(name, code, timeout_s)
    if not ok and (d / "model.step").exists():  # the last good part was kept: put its file back too
        for old in aside.iterdir():
            (d / stored).unlink(missing_ok=True)
            old.replace(d / old.name)
    shutil.rmtree(aside, ignore_errors=True)
    return (f"Imported {src.name} as '{name}' ({kind}, {size} bytes).\n" if ok
            else f"Could not import {src.name}:\n") + text


def _newest_failure(name):
    """What the newest build said if it failed, else ""."""
    d = _model_dir(name.partition("/")[0])
    log, good = d / "history.jsonl", d / "inspect.json"
    if not log.exists() or good.exists() and good.stat().st_mtime > log.stat().st_mtime:
        return ""  # servers from before v0.6 build without writing the log
    last = json.loads(log.read_text().splitlines()[-1])
    return "" if last["ok"] else f"The newest build ({last['at'].replace('T', ' ')}) failed: {last['error']}"


@tool()
def inspect(name: str) -> str:
    """Return the last successful build report for a model (no rebuild)."""
    if err := _name_error(name):
        return err
    f = _model_dir(name) / "inspect.json"
    failed = _newest_failure(name)
    if not f.exists():
        return f"No successful build for '{name}'. " + (failed or "Call build first.")
    r = json.loads(f.read_text())
    r["ok"] = True
    for p in r.get("parts") or []:
        r.setdefault("reports", {})[p] = json.loads((f.parent / "parts" / p / "inspect.json").read_text())
    text = _fmt_report(name, r)
    if r.get("checks") != CHECKS:
        text += ("\nWARNING: this report was made by an older version. Its thinnest wall skipped curved faces and its "
                 "openings can include notches that do not exist. Rebuild the model, or use describe, for correct ones.")
    if failed:
        text += f"\nWARNING: this is the last good build. {failed}"
    return text


@tool()
def render_views(name: str, size_px: int = 450) -> list:
    """Render the model as a 2x2 sheet (Iso, Front, Top, Right), all at the same scale, with
    B-rep face edges drawn as dark lines. size_px is the size of each view (200-900)."""
    if err := _name_error(name):
        return [err]
    d = _model_dir(name)
    if not (d / "model.step").exists():
        return [f"No built model '{name}'. Call build first."]
    size_px = max(200, min(900, int(size_px)))
    r = _run_worker(["render", str(d), str(size_px)], 180)
    if not r.get("ok"):
        return [f"Render failed: {r.get('error')}\n" + "\n".join(r.get("traceback_tail", []))]
    return [Image(path=r["png"]), f"{r['png']}  ({r['triangles']} triangles)"]


@tool()
def render_labeled(name: str, view: str = "iso", labels: list[dict] | None = None,
                   auto: bool = True, size_px: int = 900) -> list:
    """One shaded view with callout labels (text box, leader line, dot on the point).

    view: iso, iso_back, iso_left, iso_below, front, back, left, right, top, bottom.
    labels: your own callouts, each {"text": "USB-C", "at": [x, y, z]} in world mm.
    auto: also label hole/boss groups, openings through the sides and walls under 1.2 mm, taken
    from the build report (only the ones visible from this view).
    Write labels in Simplified Technical English: short, one meaning ("USB-C POWER INLET"). The automatic ones
    follow ASME Y14.5: "4X Ø2.9 THRU", "Ø2.2 ↧5" (depth), "2X NOTCH 15 X 3", "MINIMUM WALL 0.5".
    Labels sit in the side margins so they never cover the part. The reply lists every label
    with the 3D point it marks and whether that point is visible; a hidden point gets a dashed
    leader. Saved as labeled_<view>.png in the model folder."""
    if err := _built(name):
        return [err]
    size_px = max(400, min(1400, int(size_px)))
    for lab in labels or []:
        if not isinstance(lab, dict) or "text" not in lab or len(lab.get("at", [])) != 3:
            return ['each label must be {"text": "...", "at": [x, y, z]}']
    r = _run_worker(["labels", json.dumps({"dir": str(_model_dir(name)), "view": view, "labels": labels,
                                           "auto": auto, "px": size_px})], 180)
    if not r.get("ok"):
        return [f"render_labeled failed: {r.get('error')}\n" + "\n".join(r.get("traceback_tail", []))]
    lines = [f"{r['png']}"]
    for lab in r["labels"]:
        vis = "visible" if lab["visible"] else "HIDDEN from this view"
        src = "auto" if lab["auto"] else "yours"
        lines.append(f"  [{src}] {lab['text']!r} -> {lab['points']}  ({vis})")
    return [Image(path=r["png"]), "\n".join(lines)]


@tool()
def drawing(name: str, views: list[str] | None = None, sections: list[dict] | None = None,
            title: str | None = None, openings: bool = True, holes: bool = True) -> list:
    """2D engineering drawing of a built model, third-angle projection, true to size.

    views: any of front, back, left, right, top, bottom, iso (default front, top, right).
    sections: [{"axis": "y", "at": 28}] adds hatched section A-A cut at y = 28, and marks it on a view.
    Every view gets hidden edges (dashed), overall sizes, the positions of holes and openings from the left and
    lower edge, and notes in ASME Y14.5 style: "4X Ø2.9 THRU", "Ø2.2 ↧5" (depth).
    Writes drawing.svg and drawing.pdf (both vector) and drawing.png to the model folder; returns the PNG and
    every number on the sheet."""
    if err := _built(name):
        return [err]
    for s in sections or []:
        if not isinstance(s, dict) or "axis" not in s or not isinstance(s.get("at"), (int, float)):
            return ['each section must be {"axis": "x"|"y"|"z", "at": number}']
    r = _run_worker(["drawing", json.dumps({"dir": str(_model_dir(name)), "views": views, "title": title,
                                            "sections": sections, "openings": openings, "holes": holes})], 240)
    if not r.get("ok"):
        return [f"drawing failed: {r.get('error')}\n" + "\n".join(r.get("traceback_tail", []))]
    lines = [f"files: {r['files']['svg']} , {r['files']['pdf']} , {r['files']['png']}",
             f"sheet {r['sheet_mm'][0]} x {r['sheet_mm'][1]} mm, scale 1:1 in the SVG and PDF"]
    for d in r["dimensions"]:
        if "overall" in d:
            (a, b), at = d["axes"], d["positions"]
            lines.append(f"  {d['view']}: overall {a} {d['overall'][0]} x {b} {d['overall'][1]}")
            if len(at[a]) > 2 or len(at[b]) > 2:
                lines.append(f"  {d['view']}: positions from the left edge {a} {', '.join(f'{v:g}' for v in at[a])}; "
                             f"from the lower edge {b} {', '.join(f'{v:g}' for v in at[b])}")
        elif "callout" in d:
            lines.append(f"  {d['view']}: {d['callout']} (first at {d['at']})")
        else:
            lines.append(f"  {d['view']}: opening {d['opening']} at {d['bounds']}")
    for c in r["sections"]:
        lines.append(f"  section {c['name']} at {c['axis']} = {c['at']:g}: {c['material_mm2']} mm2 of material")
    return [Image(path=r["files"]["png"]), "\n".join(lines)]


@tool()
def animate(name: str, mode: str = "turntable", parts: list[dict] | None = None, view: str = "iso",
            frames: int = 36, labels: list[dict] | None = None, auto: bool = True, axis: str = "y",
            size_px: int = 600, fps: int = 12) -> list:
    """Animate a built model and save it as GIF (plus MP4 when ffmpeg is installed).

    mode:
      turntable  camera orbits `name` once.
      explode    `name` plus `parts` = [{"name": "pi4_lid", "move": [0, 0, 35]}, ...]: each part
                 slides along its move vector and back; give `name` a move by listing it in parts.
                 If `name` has several parts itself, name them here: [{"name": "lid", "move": [0, 0, 20]}].
                 Each part and its labels share a color; auto labels name the parts.
      section    a cut plane sweeps through `name` along `axis` (x|y|z) and back; cut face orange.
    labels: [{"text": "USB-C", "at": [x, y, z], "part": "pi4_base"}] in world mm at rest; a label
    moves with its part. Boxes stay fixed in the margins, leaders follow the points and turn dashed
    while hidden. view: iso, iso_back, iso_left, iso_below, front, back, left, right.
    Returns a keyframe strip (4 frames) to check the motion, the file paths, and for each
    keyframe where every label points and whether it is visible."""
    if err := _built(name):
        return [err]
    if mode not in ("turntable", "explode", "section"):
        return ["mode must be turntable, explode or section"]
    if view in ("top", "bottom") or view not in ("iso", "iso_back", "iso_left", "iso_below", "front",
                                                    "back", "left", "right"):
        return ["view must be iso, iso_back, iso_left, iso_below, front, back, left or right"]
    if axis not in ("x", "y", "z"):
        return ["axis must be x, y or z"]
    own = _parts(name)  # a model with several parts brings them all
    plist = {f"{name}/{p}" if own else name: None for p in own or [name]}
    for p in parts or []:
        if not isinstance(p, dict) or "name" not in p:
            return ['each part must be {"name": "...", "move": [x, y, z]}']
        full = f"{name}/{p['name']}" if p["name"] in own else p["name"]
        if err := _built(full):
            return [err]
        mv = p.get("move")
        if mv is not None and len(mv) != 3:
            return [f"move for {p['name']} must be [x, y, z]"]
        plist[full] = mv
    plist = [{"dir": str(_model_dir(n)), "move": mv} for n, mv in plist.items()]
    if mode == "explode" and not any(p["move"] for p in plist):
        return ["explode needs at least one part with a move, e.g. parts=[{\"name\": \"lid\", \"move\": [0, 0, 30]}]"]
    for lab in labels or []:
        if not isinstance(lab, dict) or "text" not in lab or len(lab.get("at", [])) != 3:
            return ['each label must be {"text": "...", "at": [x, y, z], "part": "<optional model>"}']
    args = {"mode": mode, "parts": plist, "out": str(_model_dir(name)), "view": view,
            "frames": frames, "labels": labels, "auto": auto, "axis": axis,
            "px": max(300, min(900, int(size_px))), "fps": max(4, min(30, int(fps)))}
    r = _run_worker(["animate", json.dumps(args)], 600)
    if not r.get("ok"):
        return [f"animate failed: {r.get('error')}\n" + "\n".join(r.get("traceback_tail", []))]
    f = r["files"]
    lines = [f"gif: {f['gif']}"]
    if "mp4" in f:
        lines.append(f"mp4: {f['mp4']}")
    elif "mp4_error" in f:
        lines.append(f"mp4 failed: {f['mp4_error']}")
    else:
        lines.append("mp4: skipped (ffmpeg not found)")
    lines.append(f"{r['frames']} frames at {r['fps']} fps, {r['size'][0]} x {r['size'][1]} px; "
                 f"keyframe strip: {f['keyframes']}")
    for kf in r["keyframes"]:
        lines.append(f"  frame {kf['frame']}: {kf['caption']}")
        for lab in kf["labels"]:
            lines.append(f"     {lab['text']!r} at {lab['at']} {'visible' if lab['visible'] else 'HIDDEN'}")
    return [Image(path=f["keyframes"]), "\n".join(lines)]


@tool()
def list_models() -> str:
    """List models with their last build status."""
    rows = []
    for d in sorted(p for p in MODELS.iterdir() if p.is_dir()):
        ok = (d / "inspect.json").exists()
        if ok:
            r = json.loads((d / "inspect.json").read_text())
            what = f"{len(r['parts'])} parts: {', '.join(r['parts'])}, " if r.get("parts") else ""
            rows.append(f"{d.name}: built, {what}bbox {r['bbox_size']}, volume {r['volume_mm3']}")
        else:
            rows.append(f"{d.name}: not built / last build failed")
    return "\n".join(rows) or f"No models yet in {MODELS}"


@tool()
def get_source(name: str) -> str:
    """Return the current model.py source for a model."""
    if err := _name_error(name):
        return err
    f = _model_dir(name.partition("/")[0]) / "model.py"
    return f.read_text() if f.exists() else f"No model '{name}'."


if __name__ == "__main__":
    mcp.run()
