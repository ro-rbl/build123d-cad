# build123d-cad

**CAD that an AI agent can measure.** An agent can write CAD code, but it cannot see what came out. This MCP server builds the model and answers with numbers: holes, openings, wall thickness, gaps between parts, whether it prints without supports. The agent reads them, fixes the model and tries again.

Models are Python code for [build123d](https://github.com/build123d/build123d). All lengths are in mm. Every model is saved as STEP and STL.

![A Raspberry Pi 4 case, taken apart and put together again](docs/pi4_case.gif)

The Raspberry Pi 4 case above was made with these tools. Its sources are in [`models/`](models).

## Example

The agent sends a model to `build`:
```python
T = 5
result = Box(60, 40, T)
for x in (-24, 24):
    result -= Pos(x, 0, 0) * Cylinder(1.7, T)
```
Then it states what the part must fulfill, with `check`. It learns that the holes are too close to the edge, and where:
```
5 of 6 requirements met
FAIL  thinnest wall: 4.3 at [-25.7, 0.0, 2.5], wanted at least 5
PASS  size x: 60.0, wanted 60
PASS  size y: 40.0, wanted 40
PASS  size z: 5.0, wanted 5
PASS  M3 clearance holes (3.2 to 3.6 mm): 2, wanted 2
PASS  needs supports with +z up: no, wanted no
```
The requirements are saved, and every later build measures them again.

## Install

You need [uv](https://docs.astral.sh/uv/) and git. Tested on macOS with Apple silicon only.

```bash
git clone https://github.com/ro-rbl/build123d-cad.git
cd build123d-cad
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

**Claude Code**, from the same folder:
```bash
claude mcp add build123d-cad -s user -- "$PWD/.venv/bin/python" "$PWD/cadmcp/server.py"
```

**Other MCP clients** take the same two paths in their settings:
```json
{
  "mcpServers": {
    "build123d-cad": {
      "command": "/path/to/build123d-cad/.venv/bin/python",
      "args": ["/path/to/build123d-cad/cadmcp/server.py"]
    }
  }
}
```

Start a new session afterwards, and ask for a part. Models are saved in `cad_models/` in this folder; set `CAD_MODELS_DIR` to use another one. For MP4 animations, install `ffmpeg` too.

## Safety

**This server runs the code your agent writes, as Python, with your own rights. There is no sandbox.** Each build has its own process and a time limit. That protects you from crashes and endless loops, not from harmful code. Use it only where you would let the agent run Python anyway.

Imported CAD files are only read, never run, and nothing is downloaded: `import_model` takes files that are already on your computer.

## Tools

| Tool | What it does |
|---|---|
| `build(name, code \| path \| base, params?)` | Runs the model in its own process with a time limit. The code must set `result`. The reply gives size, volume, validity, holes (through or blind, with counterbore and countersink), bosses, every opening through each side, the thinnest wall, sharp edges, warnings, and what the model `print()`s or puts in a `report` dict. After a failure: the error, the line, a hint, and the CAD engine's own message. A failed rebuild keeps the last good model. |
| | **Variants:** `params={"WALL": 1.2}` changes constants at the top of the source; `base="other"` starts from another model. |
| | **Several parts:** `result = {"tray": tray, "lid": lid}` gives each part its own report and files, and says how each pair sits together. Every tool takes a part as `"name/tray"`. |
| `check(name, rules?)` | Requirements as data: sizes, walls, holes, screw sizes, openings, fits, printability. Each one is PASS or FAIL with the measured value. |
| `fit(a, b, move_b?, rotate_b?, about?, directions?, turn?)` | Part b against part a: shared volume and where, smallest gap and where, how far b can travel each way, and with `turn="z"` how far it can turn (the play of a gear against its mate). |
| `printability(name, up?, max_overhang?, max_bridge?, nozzle?)` | Does it print without supports? Lists overhangs, bridges, parts that start in mid-air and walls too thin for the nozzle, and says which of the six ways up needs the least support. |
| `describe(name)` | Everything about a part in one read: openings per side, every wall under 1.2 mm, sharp edges, four cross-sections. |
| `section(name, axis, at)` | An exact cut through the part. |
| `ray(name, origin, direction)` | The material along a line, for example what a screw passes through. |
| `import_model(name, path, scale?, rotate?, move?)` | Brings in a part from a STEP, BREP or STL file on your computer. Any model can then use it with `load_model("name")`. |
| `drawing(name, views?, sections?, title?)` | 2D drawing in third-angle projection, true to size: front, back, left, right, top, bottom, iso, and hatched sections. Gives the positions of holes and openings, with notes in ASME Y14.5 style (`4X Ø2.9 THRU`). SVG, PDF and PNG. |
| `render_labeled(name, view?, labels?, auto?)` | One shaded view with labels in the margins. The reply says where each label points and whether that point can be seen. |
| `animate(name, mode, parts?, labels?, ...)` | GIF, and MP4 with ffmpeg: `turntable`, `explode`, or `section` (a cut sweeps through the part). |
| `render_views(name)` | Four views on one sheet. |
| `inspect(name)`, `list_models()`, `get_source(name)` | The last good report, all models, the current source. |

![Drawing of the case's lid, made with the drawing tool](docs/pi4_lid_drawing.png)

**Threads and standard parts** come from [`bd_warehouse`](https://github.com/gumyr/bd_warehouse): ISO threads, screws, heat-set inserts, bearings and gears. Threaded parts are slow: allow `timeout_s=300`. Below M6, heat-set inserts or self-cutting screws work better than printed threads.

## Known limits

- Holes, shafts and rounded corners are recognized; so are openings that reach an outer side. A pocket that stays inside the part shows only in `section`. Threads are not recognized as threads: their crests show up as thin walls.
- Openings are read 0.25 mm inside each side, and ones smaller than 0.5 mm² are skipped.
- `fit` takes a few seconds on gears and about a minute on threads. If it runs out of time for the gap, it says so.
- Printability judges geometry only: no warping, stringing or strength.
- Every call starts a new process, which loads the CAD library first: about 2 seconds, much longer when the computer is short of memory.
- It needs build123d 0.14. Version 0.15 replaced its CAD binding and does not work yet; see [NEXT.md](NEXT.md).
- An open session keeps the server it started: after an update, start a new session.

## Tests and benchmark

```bash
.venv/bin/python cadmcp/test_client.py            # all 282 checks, two groups at a time, 2 to 5 minutes
.venv/bin/python cadmcp/test_client.py fit walls  # only some groups
```
The tests use temporary folders and never touch your models.

`bench/tasks.json` holds twelve tasks with rules a machine can check, from a spacer to a pair of gears. Give an agent the `ask` texts, let it build models named `bench_<task>`, then score them:
```bash
.venv/bin/python bench/score.py               # score the models an agent built
.venv/bin/python bench/score.py --solutions   # test the benchmark itself against its reference solutions
```

[FRICTION.md](FRICTION.md) tells what went wrong when an agent used the first versions on real parts, and what was changed. [NEXT.md](NEXT.md) lists what is still open.

## Claude Desktop extension

`extension/` packs this server as a one-click extension for Claude Desktop on a Mac. Packing needs Node.js:
```bash
extension/pack.sh        # writes build123d-cad.mcpb
```
Double-click `build123d-cad.mcpb` to install it. On first launch it sets up its own Python environment with `uv`, which takes a few minutes once. Models go to `~/Documents/build123d-cad`; you can change the folder in the extension's settings.

## License

[MIT](LICENSE). build123d, Open CASCADE and bd_warehouse are installed as dependencies and have their own licenses. This project is not affiliated with Raspberry Pi Ltd, Anthropic or the build123d project. The case follows the dimensions of the public mechanical drawing RP-008343-DS-1.
