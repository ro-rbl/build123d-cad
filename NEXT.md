# NEXT

State 2026-12-12: `build123d-cad` MCP server v0.1 registered at user scope (`claude mcp get build123d-cad` → Connected). 15/15 end-to-end checks pass. Repo: private GitHub `ro-rbl/build123d-cad`.

## Outstanding
- [x] Tools load in a fresh session (2026-12-12: build, inspect, render_views, list_models, get_source each called in the real-part session).
- [x] Real-part test done: Pi 4 enclosure, sources in `models/`, findings in `FRICTION.md`.
- [ ] **v0.2, ranked by the real-part test (see FRICTION.md):**
      1. interference / clearance check + model-published `report` dict
      2. pocket / through-cut recognition in the report + section tool
      3. multi-part models with shared params, overrides, per-part export
      also: atomic rebuild (don't delete last good STEP/STL), scale bar on renders
- [ ] **Pi 4 enclosure: unverified assumptions, not on drawing RP-008343-DS-1.**
      These are: PCB thickness 1.5 mm (the lid pillars clamp on the PCB top, so this sets the real lid-to-base vertical gap; the fit check proves the model, not a real board), microSD centre y = 28 mm, the cutout window sizes, and the connector overhang.
      Resume: measure a real board, or test-print `cad_models/pi4_base/model.stl` (regenerate with `build(name="pi4_base", path="models/pi4_base.py")`).

## Run tests
```bash
cd ~/build123d-cad && with-timeout 300 .venv/bin/python cadmcp/test_client.py
```

## Rebuild the environment
```bash
cd ~/build123d-cad && uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
```
