# build123d-cad MCP server (v0.6)

Lets an agent build parametric CAD (build123d, units mm) and *perceive* it as exact numbers: holes, openings, wall thickness, fits, printability. Renders are for confirming the overall look, not for measuring.

## Tools
| Tool | What it does |
|---|---|
| `build(name, code \| path \| base, params?)` | Runs the model in its own process with a timeout. Code must set `result`. Returns size, volume, validity, holes (through or blind, with counterbore and countersink), bosses, every opening through each side, the thinnest wall, sharp edges, warnings, anything the model `print()`s and its `report` dict. Writes STEP and STL. On failure: the error, the line, a hint, and the CAD engine's own message. A failed rebuild keeps the last good model. |
| | **Variants:** `params={"WALL": 1.2}` changes constants at the top of the source; `base="other"` starts from another model. **Several parts:** `result = {"tray": tray, "lid": lid}` gives each part its own report and files, and says how each pair sits together. Every tool takes a part as `"name/tray"`. |
| `check(name, rules?)` | Requirements as data: sizes, walls, holes, screw sizes, openings, fits, printability. Each one is PASS or FAIL with the measured value. They are saved, and every later build measures them again. |
| `fit(a, b, move_b?, rotate_b?, about?, directions?, turn?)` | Part b against part a: shared volume and where, smallest gap and where, how far b can travel each way, and with `turn="z"` how far it can turn (the play of a gear against its mate). |
| `printability(name, up?, max_overhang?, max_bridge?, nozzle?)` | Prints without supports? Lists overhangs, bridges and parts that start in mid-air, walls too thin for the nozzle, and which of the six ways up needs the least support. |
| `describe(name)` | Everything about a part in one read: openings per side, every wall under 1.2 mm, sharp edges, four cross-sections. |
| `section(name, axis, at)` / `ray(name, origin, direction)` | Exact planar cut / the material along a line (what a screw passes through). |
| `import_model(name, path, scale?, rotate?, move?)` | Bring in an outside part from a **local** STEP, BREP or STL file. The file is checked, copied and only parsed, never run; URLs are refused. Any model can then use it with `load_model("name")`. |
| `drawing(name, views?, sections?, title?)` | Third-angle 2D drawing, true to size: any of front, back, left, right, top, bottom, iso, plus hatched sections. Positions of holes and openings from the left and lower edge, notes in ASME Y14.5 style (`4X Ø2.9 THRU`). SVG and PDF are vector; a PNG comes with them. |
| `render_labeled(name, view?, labels?, auto?)` | One shaded view with callouts in the margins. The reply says where each label points and whether that point can be seen. |
| `animate(name, mode, parts?, labels?, ...)` | GIF (and MP4 with ffmpeg): `turntable`, `explode`, or `section` (a cut sweeps through the part). |
| `render_views(name)` | 2x2 sheet (iso, front, top, right). Parts of one model get a color each. |
| `inspect(name)` / `list_models()` / `get_source(name)` | Last good report / all models / the current source. |

Models live in `$CAD_MODELS_DIR` (default `cad_models/` in the repo root, git-ignored). `history.jsonl` in each model folder logs every build with its result and time.

## Setup and test
```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python cadmcp/test_client.py           # all 271 checks, two groups at a time, 2 to 5 minutes
.venv/bin/python cadmcp/test_client.py fit walls # only some groups
```
The tests use temporary folders and never touch your models.

## Threads and standard parts
`bd_warehouse` (in `requirements.txt`) brings ISO threads, screws, heat-set inserts, bearings and gears. Threaded parts are slow: allow `timeout_s=300`. Below M6, heat-set inserts or self-cutting screws work better than printed threads.

## Benchmark
`bench/tasks.json` holds twelve tasks with rules a machine can check, from a spacer to a pair of gears. Give an agent the `ask` texts, let it build models named `bench_<task>`, then score them:
```bash
.venv/bin/python bench/score.py               # score the models an agent built
.venv/bin/python bench/score.py --solutions   # test the benchmark itself against its reference solutions
```

## Register with Claude Code
```bash
claude mcp add build123d-cad -s user -- /ABS/PATH/.venv/bin/python /ABS/PATH/cadmcp/server.py
```

## Known limits
- Holes, shafts and rounded corners are recognized; so are openings that reach an outer side. A pocket that stays inside the part shows only in `section`. Threads are not recognized as threads: their crests show up as thin walls.
- Openings are read 0.25 mm inside each side, and ones smaller than 0.5 mm² are skipped.
- `fit` takes a few seconds on gears and about a minute on threads. If it runs out of time for the gap, it says so.
- Printability judges geometry only: no warping, stringing or strength.
- Reports saved by v0.5 or older have weaker wall and opening checks. `inspect` warns about them; rebuild the model or use `describe`.
- Every tool call starts a new process, which loads the CAD library first: about 2 seconds, much longer when the computer is out of memory.
- A running MCP client keeps the server process it started: start a new session to get new tools.

## Claude Desktop extension
`extension/` packages this server as a one-click Claude Desktop extension (`.mcpb`).
```bash
extension/pack.sh        # copies the server + requirements.txt in, validates, writes build123d-cad.mcpb
```
Double-click `build123d-cad.mcpb` (or Claude Desktop → Settings → Extensions → Install) to install. The extension runs `uv` to create its Python environment on first launch, which takes a few minutes once. Models go to `~/Documents/build123d-cad` unless you change the folder in the extension's settings. It runs model code locally as Python, so it is for this Mac only and is not a remote connector.
