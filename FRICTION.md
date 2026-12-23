# FRICTION — real-part test of build123d-cad MCP v0.1

Session 2026-12-12. Task: 2-part FDM enclosure for a Raspberry Pi 4 Model B
(base + lid), using only `build`, `inspect`, `render_views`, `list_models`,
`get_source`. Server code was not changed during the session.

Each entry: what I was trying to do → what happened → what I did instead →
tool change that would have fixed it.

## Build-call tally (every `build` call, failed ones included)

| model    | build calls | failed | notes |
|----------|-------------|--------|-------|
| pi4_base | 1 | 0 | valid single solid on first call |
| pi4_lid  | 1 | 0 | valid single solid on first call |
| pi4_fit  | 2 | 0 | #1 passed; #2 after hardening (boolean errors are now failures, board params read from base) also passed |
| pi4_fit_negative | 2 | 2 | both deliberate: CLR=0.25 (the hit side must fire) and CLR=0.35 (the free side must fire). Both failed as intended |
| v0.2 rebuilds (via new tools) | base 3, lid 3 | 1 | after the sliver fix and lid SD fix; the failed one was the lid missing `CUT_INSIDE` (an edit error, which then triggered F6) |
| **total** | **12** | **3** | 0 unplanned failures. Also 3 `render_views`, 1 `list_models`, 1 `inspect`, 1 `get_source` |

## Entries

### F1. No way to report a custom measurement (fit / clearance check)
- **Trying to:** plan the lid-on-base fit check: measure the gap between lid and base and the interference volume when seated.
- **What happened:** the build tool has no assembly, interference or distance tool, and the worker keeps only the last stdout line (the JSON report), so `print()` in model code is silently discarded (`cadmcp/server.py` `_run_worker`). Found by reading the server before building, not by trial.
- **Instead:** a separate `pi4_fit` model that `exec`s the base and lid sources, computes intersections in code, and `assert`s the expectations. A failed assert reaches me through the BUILD FAILED path; a pass only shows up as "OK".
- **Fix:** (a) a `check_fit(a, b, transform)` / `interference(a, b)` tool that returns intersection volume and minimum distance; or (b) a `report = {...}` dict in the model namespace that the worker copies into the build report, so models can publish their own measurements.

### F2. Rectangular cutouts are invisible to the report
- **Trying to:** check the 8 connector / microSD cutout positions and sizes against the drawing values (rule 1: numbers from the report, not the render).
- **What happened:** the report lists only cylindrical features (standoffs D6.0, pilot holes D2.2, corner radii). The 8 box-shaped notches in the walls, which are the main point of the part, do not appear at all. The only clue is the face count.
- **Instead:** measured the notches in pixels on `render_views` (bbox 60.6 mm = 288 px → 4.75 px/mm): USB3 notch 14.7 mm wide and 3 mm deep (expected 15 and 3), USB2 / Ethernet spans 1.5–16.6 and 37.3–54.1 (expected 1.5–16.5 and 37.25–54.25). That is about ±0.3 mm, well short of proving anything at 0.3 mm clearance.
- **Fix:** add planar-pocket / through-cut recognition to the report: for each opening through a wall, its bounding box in world coordinates and which outer face it breaks. A cheaper fallback is a `section(name, plane, offset)` tool that returns the 2D loops of a cut as coordinates.

### F3. Renders have no scale or axis cues, and some faces are ambiguous
- **Trying to:** read which wall each view shows and how deep each notch is.
- **What happened:** the labels "Front X right, Z up" and "Right Y right, Z up" are correct, but there is no ruler, grid or axis triad. In the Right view, notches that line up with a notch in the far wall look deep and the others look shallow, because you see through one but not the other. It took a minute to work out that all three right-wall notches are actually the same depth.
- **Instead:** worked out the view direction from the labels (Right = looking along −X) and used pixel arithmetic against the bbox.
- **Fix:** a mm scale bar or tick grid on each view, an axis triad, and an optional `views=[...]` / `section=` argument so a single wall or a cut can be rendered alone.

### F2b. Minor: rounded-rectangle extrusions reported as "fillets"
- Corners of `RectangleRounded` extrusions show as `fillet_concave R3.3` / `fillet_convex R5.3`. They are useful (they confirm the 0.3 mm corner clearance: board R3 + 0.3), but the label suggests a fillet operation was applied. "corner radius" or just "cylindrical face" would mislead less.

### F4. Two parts that share 40 parameters, and the only way to share them is copy-paste
- **Trying to:** keep base and lid in step (same board frame, Z stack, cutout table, clearance) while keeping every dimension a named parameter at the top of each model.
- **What happened:** each `build` is a standalone script. There is no shared-parameter file, no import between models and no multi-part/assembly model. The parameter block and the `cutouts()` function are duplicated verbatim in `pi4_base` and `pi4_lid`, so one edit to a cutout size has to be made twice or the parts disagree silently.
- **Instead:** duplicated the block. The fit model `exec`s both sources from absolute `cad_models/<name>/model.py` paths, which also ties it to the server's storage layout.
- **Fix:** a `params` / `common.py` per project that the worker puts on `sys.path`, or `load_model("pi4_base")` available inside model code. Better still, one model may return `{"base": ..., "lid": ...}`, exported per part, with assembly checks between them (see F1).

### F5. Running a variant means resending or copying the whole source
- **Trying to:** check the check: rerun the fit model with `CLR = 0.25` and watch it fail.
- **What happened:** `build` has no parameter overrides. Changing one constant means resending the full source, or writing a modified copy to disk and passing `path`. Rebuilding under the same name would have replaced the passing `pi4_fit`.
- **Instead:** `sed` into a scratch copy and built it as a separate model, `pi4_fit_negative`.
- **Fix:** `build(name, overrides={"CLR": 0.25}, as_name=...)`, which rebinds top-level constants before executing. That makes sweeps and negative controls a single call.

### F6. A failed rebuild deletes the last good STEP/STL (latent: did not bite)
- **Seen in:** `server.py build()`, which unlinks `model.step`, `model.stl`, `inspect.json` and `views.png` *before* running the worker. A failing rebuild of a finished part therefore leaves no exports, and `inspect` returns nothing, while `model.py` already holds the broken source (the good one survives only as `model.prev.py`).
- **Did not bite** because I never rebuilt a finished part with a failing edit. In a longer iteration it would.
- **Fix:** build into a temp dir and swap in only on success. Otherwise keep the last good outputs and mark them stale.

### F7. An assembly gets a "something is floating" warning
- The fit model returns `Compound([base, lid])`, which is two solids on purpose, and the report warns: "2 separate solids ... something is floating or not fused." For an assembly that is noise. The board proxy cannot be shown in the render either, because one `result` gives one colour and no transparency.
- **Fix:** distinguish parts from bodies (see F4). Render multi-part results in different colours, with an optional transparent part.

### What worked well
- Both parts were valid single solids on the first call. The report's cylindrical-feature list confirmed every round feature without a render: standoffs D6.0 × 4.0 at the four drawing positions, pilot holes D2.2 × 5.0, lid pillars D6.0 × 17.5, screw holes D2.9 × 19.5 through, and corner radii R3.3 / R4.15 / R4.45 / R5.3. Those radii are what show the 0.3 mm board clearance and the 0.3 mm rabbet gap at the corners.
- The traceback with model.py line context made the assert-based fit check readable.
- `exec` of arbitrary Python in the worker is what made the workarounds possible at all.

### F8. "No supports needed" rests on reasoning, not a check
- **Trying to:** meet "no part needing supports where avoidable".
- **What happened:** no tool reports overhangs or bridges for a given print direction. The claim (base printed floor-down, lid printed top-down, every cutout an open notch, no bridges) is reasoned from how the parts are built, not measured.
- **Fix:** `printability(name, up=(0,0,1))`, listing downward-facing faces steeper than 45° and bridge spans, with areas and positions. It is not in the top 3 below because I could reason it out for boxy parts, but it was an old NEXT.md candidate and it would matter for anything curved.

### F9. Small: `get_source` returns JSON-escaped text; `inspect` forgets failures
- `get_source` returns the source as one JSON string full of `\n` escapes, so it is hard to read and diff by eye. (I checked it against `models/pi4_base.py` and it matches.)
- `inspect` on a model whose builds all failed says "No successful build ... Call build first." It does not return the last error, so the error lives only in the `build` reply.

## Top 3 for v0.2, ranked by time it would have saved here

1. **Interference / clearance check plus model-published metrics (F1).** The fit check was the biggest single piece of work: a 90-line harness, a bracket method (move ±(CLR∓0.01) and expect free/hit), and an extra negative-control build just to see that the asserts can fail. The first harness also had a silent hole: `except: return 0.0` would have counted any boolean failure as "no overlap". It was caught on review and fixed in fit build #2. A `check_fit(a, b, directions, clearance)` tool, or a `report` dict surfaced from model code, would make that one call with numbers in the reply.
2. **Pocket / through-cut recognition in the report (F2) plus a section tool.** 8 wall cutouts and 7 vent slots, the parts of an enclosure most likely to be wrong, could only be checked by pixel arithmetic at about ±0.3 mm. That violates rule 1 in spirit. Listing openings with world-space bboxes would turn this into reading a table.
3. **Multi-part models with shared parameters (F4, F5, F7).** Duplicating the parameter block cost little this time but is the main risk of drift between parts. The same change also fixes the assembly warning and the single-colour render, and with overrides it gives cheap variants.

Also worth doing, though it saved no time today: atomic rebuilds (F6), and a scale bar or axis triad on renders (F3).

## v0.2 follow-up (same day, after the test)

What the new perception tools did on the same Pi enclosure:
- **`fit`** replaced the 90-line assert harness, the bracket method and the two negative-control builds. One call returns interference 0.0, min gap 0.3, and free travel of 0.3 in -z, +-x and +-y (6.8 s).
- **Openings in the build report** list all 8 base cutouts and, for the lid, the 7 vent slots and 4 screw holes, with exact world bounds. This replaces the ±0.3 mm pixel arithmetic of F2.
- **The thinnest-wall check found a real defect the v0.1 tools could not see.** The USB 2.0 and Ethernet side cutouts started exactly at the board edge (x = 85) and clipped the R3.3 inner corner, leaving a **0.04 mm knife-edge sliver** in both base and lid. Fixed with `CUT_INSIDE = 1.0` (cutouts start 1 mm inside the board edge). After the fix the thinnest walls in the lid are the intended 0.85 mm rabbet halves. The base's 0.78 mm is a probe artifact, not a thin wall: the probe runs along y, obliquely through the curved lip corner, and the radial thickness there is 0.85. The fit is unchanged.
- **F6 happened for real during this work.** A rebuild of `pi4_lid` failed (a parameter the edit missed), the server deleted its last good STEP, and the next `fit` call had nothing to load. Fixed: builds are now atomic, and the last good outputs are restored on failure. There is a test for it.
- New friction: **a running MCP client does not pick up new tools.** This session kept the v0.1 server process, so the new tools were exercised through a stdio MCP client script, not this session's own tool list. Needs a reconnect.
- **The new report also showed a pointless 16 × 0.2 mm notch** on the lid's −x bottom edge (z 8.3–8.5), where the base-only microSD cutout clipped the lid wall. The SD cutout is now base-only. After that, the lid lists only the 3 USB/Ethernet notches, 4 front notches, 7 vents and 4 screw holes.
- **Review caught two flaws in the first v0.2 code, both fixed with tests.** (1) `travel` bisected after a single check at `limit`, so a part could pass straight through a thin wall and be reported free. It now uses conservative advancement: each step is the current min gap, and a test checks a 1 mm wall at 3 mm. (2) After two failed rebuilds in a row, `model.prev.py` had lost the good source. Now `model.py` always matches the kept outputs and the failing source goes to `model.failed.py`. Tests: 15 → 29.
- `models/pi4_fit.py` (the v0.1 assert harness) is superseded by `fit(pi4_base, pi4_lid)` and was not rerun on the final geometry.

## v0.6 follow-up (2026-12-22): what 16 round parts showed

A second project (gears, a moire disc, axles and clips) used v0.5. Boxes had hidden most of these faults; round parts did not.

| What went wrong | Example | Now |
|---|---|---|
| The thinnest wall skipped curved faces | moire disc: 1.6 mm reported, 0.5 mm true | every face is measured; an edge sharper than 40° is listed on its own line |
| Corners of the bounding box around a round part were listed as notches | 4 of the 10 "openings" of a gear | the part's own outline is the reference, not its box |
| A failed re-import deleted the good source file | | the old file is set aside, and put back if the new one does not build |
| Messages of the CAD engine hid the real error | "Worker produced no result", also for good STEP files with one bad reference | the engine writes elsewhere; its error lines are shown after a failure |
| `fit` never finished on two gears | no answer after 312 s | 4 to 12 s. Play measured on the four real gear pairs: 0.0800, 0.1202, 0.1600 and 0.2002 mm, designed 0.08, 0.12, 0.16 and 0.20 |
| A hole that another CAD program had saved as two halves was called a fillet | | halves are joined first |

What it means for the entries above: F1, F2 and F4 to F9 are closed: `fit`, `check`, openings, several parts per model, `params`, `printability`, and `inspect` now gives the last error. F3 is closed by `drawing` and `render_labeled`: `render_views` itself still has no scale bar.

F9 was worse than noted. Not only `get_source` but every reply without a picture (11 of 15 tools) reached the agent as one JSON string, all line breaks written as `\n`. All tools answer in plain text now.

Lessons for tests: every fault above passed 53 checks, because all test parts were made of boxes and full cylinders. The new checks use tapers, grooves, tubes, gears and split holes, with expected values from the geometry and never from the tool's own output.

