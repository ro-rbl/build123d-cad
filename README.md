# build123d-cad MCP server (v0.5)

Lets an agent build parametric CAD (build123d, units mm) and *perceive* it as exact numbers: openings, wall thickness, sections, rays and part-to-part fit. Renders are for confirming the overall look, not for measuring.

## Tools
| Tool | What it does |
|---|---|
| `build(name, code \| path)` | Runs the model in an isolated process with a timeout. Code must set `result`. Returns bbox, volume, validity, holes / bosses / fillets with sizes and **axis positions**, and warnings (floating bodies, invalid shape). Writes `model.step` + `model.stl`. On failure: the error, the line number with code context, and a fix hint. |
| | The report also lists **every opening through each bounding-box side** (holes, notches, open faces) with exact world bounds, the **thinnest wall** and where it is, anything the model `print()`s, and a `report` dict if the model sets one. A failed rebuild keeps the last good STEP/STL/report. |
| `describe(name)` | Structured read of the part: envelope, openings per side, wall thickness (min, location, every wall < 1.2 mm), section profile at 4 heights. |
| `section(name, axis, at)` | Exact planar cut: material regions with bounds, area, holes. |
| `ray(name, origin, direction)` | Material stretches along a ray: thickness at a point, what a screw passes through. |
| `fit(a, b, move_b?, directions?, limit?)` | Part b against part a: interference volume, minimum gap, free travel along each direction (the clearance in that direction). |
| `import_model(name, path, scale?, rotate?, move?)` | Bring in an outside part from a **local** file: `.step/.stp` and `.brep` keep exact geometry, `.stl` is sewn into a solid. The file is checked (type, size up to 200 MB, header bytes), copied into the model folder and only parsed, never run. URLs are refused: download the file yourself. Then any model can use it with `load_model("name")`, and `fit`/`describe` work on it like any other part. |
| `render_labeled(name, view?, labels?, auto?)` | One shaded view with callouts: text box, leader, dot on the point. `labels=[{"text": "USB-C", "at": [x, y, z]}]` for your own; `auto` labels hole/boss groups, openings and thin walls from the report. Labels sit in the margins, never on the part; the reply says which points are hidden from that view (dashed leader). |
| `drawing(name, views?, title?)` | Third-angle 2D drawing (front/top/right) with hidden lines dashed, overall dimensions, hole callouts and the size of every opening. Writes `drawing.svg` (vector, true 1:1 mm), `drawing.pdf` and `drawing.png`, and lists every dimension it drew. |
| `animate(name, mode, parts?, labels?, ...)` | GIF (and MP4 with ffmpeg) at a fixed scale: `turntable` (camera orbits), `explode` (`parts=[{"name": "lid", "move": [0, 0, 35]}]` slide out and back, one colour per part), `section` (a cut plane sweeps along `axis`, cut faces orange). Labels ride on their part; boxes stay in the margins, a box greys out while its point is hidden. Returns a 4-keyframe strip and where every label points in each keyframe. |
| `inspect(name)` | Last good report, no rebuild. |
| `render_views(name, size_px)` | 2x2 sheet (Iso/Front/Top/Right), same scale, B-rep edges drawn. |
| `list_models()` / `get_source(name)` | Housekeeping. |

Models live in `$CAD_MODELS_DIR` (default `cad_models/` in the repo root, git-ignored).

## Setup and test
```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python cadmcp/test_client.py     # 53 end-to-end checks over stdio
```
It writes its models to `cad_models_test/`, which is safe to delete.

## Register with Claude Code
```bash
claude mcp add build123d-cad -s user -- /ABS/PATH/.venv/bin/python /ABS/PATH/cadmcp/server.py
```

## Known limits
- Feature recognition: cylinders (holes, bosses, corner radii) plus openings through the outer sides. Pockets that do not break an outer side are visible through `section`, not listed automatically. No threads/countersink recognition yet.
- Wall thickness probes one point per planar face along its inward normal; curved walls are not probed.
- No printability (overhang/bridge) check and no requirement checks (`check(name, rules)`) yet.
- The renderer is a pure-numpy z-buffer: fine up to tens of thousands of triangles, slower beyond.
- A running MCP client keeps the server process it started: restart the client (or reconnect the server) to get new tools.

## Claude Desktop extension
`extension/` packages this server as a one-click Claude Desktop extension (`.mcpb`).
```bash
extension/pack.sh        # copies cadmcp/*.py + requirements.txt in, validates, writes build123d-cad.mcpb
```
Double-click `build123d-cad.mcpb` (or Claude Desktop → Settings → Extensions → Install) to install. The extension runs `uv` to create its Python environment on first launch, which takes a few minutes once. Models go to `~/Documents/build123d-cad` unless you change the folder in the extension's settings. It runs model code locally as Python, so it is for this Mac only and is not a remote connector.
