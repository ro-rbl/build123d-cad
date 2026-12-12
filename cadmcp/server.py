"""build123d CAD MCP server: lets an agent build, inspect and look at parametric CAD models.

Run: <venv>/bin/python server.py      (stdio transport)
Env: CAD_MODELS_DIR  where models are kept (default: ./cad_models next to this file's parent)
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.utilities.types import Image

HERE = Path(__file__).resolve().parent
WORKER = HERE / "worker.py"
MODELS = Path(os.environ.get("CAD_MODELS_DIR", HERE.parent / "cad_models")).resolve()
MODELS.mkdir(parents=True, exist_ok=True)

mcp = MCPServer(
    "build123d-cad",
    instructions=(
        "Parametric CAD with build123d (Python, units = mm). Workflow: write the model with "
        "`build` (the code must leave the final shape in a variable named `result`), read the "
        "numeric report, call `render_views` to look at it, fix, repeat. Check every numeric "
        "requirement (sizes, hole diameters, positions) against the report, not the picture. "
        "Outputs STEP and STL per model."
    ),
)

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _model_dir(name: str) -> Path:
    if not NAME_RE.match(name):
        raise ValueError("name must be 1-64 chars of letters, digits, _ or -")
    return MODELS / name


def _name_error(name: str) -> str | None:
    """Message for an invalid model name, returned to the agent instead of raising
    (a raised error reaches the client only as a generic 'Error executing tool')."""
    if NAME_RE.match(name):
        return None
    return f"Invalid model name {name!r}: name must be 1-64 chars of letters, digits, _ or -"


def _run_worker(args: list[str], timeout: int) -> dict:
    try:
        p = subprocess.run([sys.executable, str(WORKER), *args], capture_output=True,
                           text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"Timed out after {timeout}s. The model may be too heavy "
                "(very many features, tiny fillets on complex edges) or stuck in a loop."}
    lines = [l for l in p.stdout.strip().splitlines() if l.strip()]
    try:
        return json.loads(lines[-1])
    except Exception:  # noqa: BLE001 - empty or non-JSON output: report stderr instead
        return {"ok": False, "error": "Worker produced no result.",
                "stderr_tail": p.stderr.strip().splitlines()[-8:],
                "stdout_tail": lines[-5:]}


def _fmt_report(name: str, r: dict) -> str:
    if not r.get("ok"):
        out = [f"BUILD FAILED for '{name}': {r.get('error')}"]
        if r.get("line"):
            out.append(f"At model.py line {r['line']}:\n{r.get('context', '')}")
        for h in r.get("hints", []):
            out.append(f"Hint: {h}")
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
            more = " ..." if f["count"] > len(f["at"]) else ""
            out.append(f"  {f['count']}x {f['type']:<15} {size:<18} axis {f['axis']}  at {f['at']}{more}")
    for w in r.get("warnings", []):
        out.append(f"WARNING: {w}")
    if r.get("files"):
        out.append(f"files: {r['files']['step']} , {r['files']['stl']}")
    return "\n".join(out)


@mcp.tool()
def build(name: str, code: str | None = None, path: str | None = None, timeout_s: int = 90) -> str:
    """Build a build123d model and return a numeric report (bbox, volume, validity, holes/bosses/
    fillets with sizes and positions, warnings). Pass the Python source as `code`, or `path` to a
    .py file. `from build123d import *` is already done. The final shape must be assigned to
    `result` (or be the only BuildPart in the script). Exports model.step and model.stl.
    Re-building with the same name replaces the model; the previous source is kept as model.prev.py."""
    if (code is None) == (path is None):
        return "Give exactly one of `code` or `path`."
    if err := _name_error(name):
        return err
    src = code if code is not None else Path(path).expanduser().read_text()
    d = _model_dir(name)
    d.mkdir(parents=True, exist_ok=True)
    cur = d / "model.py"
    if cur.exists():
        cur.replace(d / "model.prev.py")
    cur.write_text(src)
    for stale in ("model.step", "model.stl", "inspect.json", "views.png"):
        (d / stale).unlink(missing_ok=True)
    return _fmt_report(name, _run_worker(["build", str(d)], timeout_s))


@mcp.tool()
def inspect(name: str) -> str:
    """Return the last successful build report for a model (no rebuild)."""
    if err := _name_error(name):
        return err
    f = _model_dir(name) / "inspect.json"
    if not f.exists():
        return f"No successful build for '{name}'. Call build first."
    r = json.loads(f.read_text())
    r["ok"] = True
    return _fmt_report(name, r)


@mcp.tool()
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


@mcp.tool()
def list_models() -> str:
    """List models with their last build status."""
    rows = []
    for d in sorted(p for p in MODELS.iterdir() if p.is_dir()):
        ok = (d / "inspect.json").exists()
        if ok:
            r = json.loads((d / "inspect.json").read_text())
            rows.append(f"{d.name}: built, bbox {r['bbox_size']}, volume {r['volume_mm3']}")
        else:
            rows.append(f"{d.name}: not built / last build failed")
    return "\n".join(rows) or f"No models yet in {MODELS}"


@mcp.tool()
def get_source(name: str) -> str:
    """Return the current model.py source for a model."""
    if err := _name_error(name):
        return err
    f = _model_dir(name) / "model.py"
    return f.read_text() if f.exists() else f"No model '{name}'."


if __name__ == "__main__":
    mcp.run()
