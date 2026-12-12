# NEXT

State 2026-12-12: `build123d-cad` MCP server v0.1 registered at user scope (`claude mcp get build123d-cad` → Connected). 15/15 end-to-end checks pass. Repo: private GitHub `ro-rbl/build123d-cad`.

## Outstanding
- [x] Tools load in a fresh session (2026-12-12: build, inspect, render_views, list_models, get_source each called in the real-part session).
- [x] Real-part test done: Pi 4 enclosure, sources in `models/`, findings in `FRICTION.md`.
- [x] v0.2 perception (branch `v0.2-perception`): `describe`, `section`, `ray`, `fit`; openings + thinnest wall in every build report; `report` dict + print output; atomic rebuild. 29/29 tests.
- [ ] **Start a new Claude Code session** so it sees the new tools (a running session keeps the old server process). The registered server runs `cadmcp/server.py` from whichever branch is checked out, so the tools exist only while `v0.2-perception` (or main after the merge) is checked out.
      Resume: new session → `describe` on `pi4_base`.
- [x] Merged `v0.2-perception` into main (fast-forward, 29/29 on main).
- [ ] Next on the roadmap, in order: requirement checks `check(name, rules)`; multi-part models with shared params + overrides; printability (overhang/bridge) check; parts library (`bd_warehouse` threads/fasteners, board footprints); benchmark set of 20-30 parts with machine-checkable requirements.
- [ ] Viewer artifact (https://claude.ai/artifact/JtkYWryXm5v48wzgNvYdBe) still shows the pre-fix meshes (knife-edge sliver at the USB 2.0 corner, 0.2 mm SD notch on the lid). Resume: regenerate `viewer/*.json` from the new STLs and republish.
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
- [ ] Bambu Studio was opened with the pre-fix STLs: reload `cad_models/pi4_base/model.stl` and `cad_models/pi4_lid/model.stl` before slicing.
