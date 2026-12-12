# build123d-cad MCP server (v0.1)

Lets an agent build parametric CAD (build123d, units mm), get a numeric report, and see renders.

## Tools
| Tool | What it does |
|---|---|
| `build(name, code \| path)` | Runs the model in an isolated process with a timeout. Code must set `result`. Returns bbox, volume, validity, holes / bosses / fillets with sizes and **axis positions**, and warnings (floating bodies, invalid shape). Writes `model.step` + `model.stl`. On failure: the error, the line number with code context, and a fix hint. |
| `inspect(name)` | Last good report, no rebuild. |
| `render_views(name, size_px)` | 2x2 sheet (Iso/Front/Top/Right), same scale, B-rep edges drawn. |
| `list_models()` / `get_source(name)` | Housekeeping. |

Models live in `$CAD_MODELS_DIR` (default `cad_models/` in the repo root, git-ignored).

## Setup and test
```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python cadmcp/test_client.py     # 15 end-to-end checks over stdio
```
It writes its models to `cad_models_test/`, which is safe to delete.

## Register with Claude Code
```bash
claude mcp add build123d-cad -s user -- /ABS/PATH/.venv/bin/python /ABS/PATH/cadmcp/server.py
```

## Known limits
- Feature recognition covers cylinders only (holes, bosses, fillets). No countersinks, threads, pockets, wall-thickness or overhang checks yet.
- The renderer is a pure-numpy z-buffer: fine up to tens of thousands of triangles, slower beyond.
- No intent checks yet (e.g. "must fit M3", "printable without supports").
