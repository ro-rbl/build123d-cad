"""End-to-end tests: launch server.py over stdio with a real MCP client and assert on replies.

  python cadmcp/test_client.py               every group, 2 at a time
  python cadmcp/test_client.py -j 3          every group, 3 at a time
  python cadmcp/test_client.py fit import    only these groups, one after the other, full output

Each group starts its own server on its own empty models folder (a temp dir, deleted afterwards)
and builds the parts it needs, so groups can run side by side and in any order.
"""
import asyncio
import json
import math
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mcp import Client, StdioServerParameters

HERE = Path(__file__).resolve().parent
LOCAL = ("motion", "turning", "openings", "walls", "holes", "requirements", "printing", "callouts", "drawings")  # groups in test_geometry.py: no server, shapes are measured in this process
PLATE = """
L, W, T = 60, 40, 5
with BuildPart() as part:
    Box(L, W, T)
    fillet(part.edges().filter_by(Axis.Z), radius=4)
    with Locations((0, 0, T / 2)):
        Cylinder(8, 10, align=(Align.CENTER, Align.CENTER, Align.MIN))
    with GridLocations(L - 12, W - 12, 2, 2):
        Hole(1.7)
result = part.part
"""
BIG_FILLET = """
with BuildPart() as p:
    Box(10, 10, 2)
    fillet(p.edges().filter_by(Axis.Z), radius=8)
result = p.part
"""
TYPO = """
with BuildPart() as p:
    Box(10, 10, 2)
    Cylindr(2, 5)
result = p.part
"""
FLOATING = """
with BuildPart() as p:
    Box(10, 10, 10)
    with Locations((30, 0, 0)):
        Box(5, 5, 5)
result = p.part
"""
BRACKET = """
with BuildPart() as p:
    with BuildSketch(Plane.XZ):
        with BuildLine():
            Polyline((0, 0), (40, 0), (40, 4), (4, 4), (4, 30), (0, 30), close=True)
        make_face()
    extrude(amount=20)
    fillet(p.edges().filter_by(Axis.Y).filter_by_position(Axis.X, 3.9, 4.1).filter_by_position(Axis.Z, 3.9, 4.1), radius=3)
result = p.part
"""
LOOP = "while True: pass"
NOTCHBOX = """
b = Box(40, 20, 10, align=(Align.MIN, Align.MIN, Align.MIN))
b -= Pos(38, 5, 6) * Box(4, 6, 4, align=(Align.MIN, Align.MIN, Align.MIN))   # notch in +x wall, open to top
b -= Pos(10, 10, 0) * Cylinder(2, 10, align=(Align.CENTER, Align.CENTER, Align.MIN))  # through hole
print("hello from model")
report = {"notch_w": 6}
result = b
"""
CUP = """
result = Box(30, 30, 10, align=(Align.MIN, Align.MIN, Align.MIN)) - Pos(1.5, 1.5, 1) * Box(27, 27, 10, align=(Align.MIN, Align.MIN, Align.MIN))
"""
PLATE1 = """
result = Box(1, 20, 20, align=(Align.MIN, Align.CENTER, Align.CENTER))  # 1 mm wall at x 0..1
"""
CUBE2 = """
result = Pos(-5, 0, 0) * Box(2, 2, 2, align=(Align.MIN, Align.CENTER, Align.CENTER))  # x -5..-3, 3 mm from wall
"""
LIDBLOCK = """
result = Pos(2, 2, 1.5) * Box(26, 26, 3, align=(Align.MIN, Align.MIN, Align.MIN))  # 0.5 mm from cup walls, 0.5 above floor
"""


SQUARE_HOLE = "result = Box(20, 20, 4) - Box(4.2, 4.2, 4)"
SQUARE_BAR = "result = Box(4, 4, 8)"
TRAY = """
# a tray with a loose lid
WALL = 2.0      # wall thickness
CLR = 0.3       # gap all round
L, W, H = 40.0, 30.0, 12.0
INNER = L - 2 * WALL
low = (Align.MIN,) * 3
tray = Box(L, W, H, align=low) - Pos(WALL, WALL, WALL) * Box(INNER, W - 2 * WALL, H, align=low)
lid = Pos(WALL + CLR, WALL + CLR, H - 3 + CLR) * Box(INNER - 2 * CLR, W - 2 * WALL - 2 * CLR, 3, align=low)
"""
COG = """
result = Cylinder(13, 4) - Cylinder(2, 4)
for i in range(24):
    result -= Rot(0, 0, 15 * i) * Pos(12.5, 0, 0) * Box(3, 1.5, 4)
"""
PARTS = {"hole": SQUARE_HOLE, "bar": SQUARE_BAR, "cog": COG, "plate": PLATE, "notchbox": NOTCHBOX, "cup": CUP, "lidblock": LIDBLOCK, "wall1": PLATE1,
         "cube2": CUBE2}
failures = []


def check(cond, label, text=""):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        failures.append(label)
        print("   got:", text[:800])


def txt(res):
    return "\n".join(getattr(c, "text", f"<{c.type}>") for c in res.content)


def hues(png, *columns):
    """Hues, to 5 degrees, of what is colored in some columns of a picture, from the top down."""
    from colorsys import rgb_to_hsv
    from PIL import Image as PImage
    with PImage.open(png) as im:
        strips = [im.convert("RGB").crop((a, 0, b, im.height)) for a, b in columns]
    rows = [(y, c) for s in strips for y in range(s.height) for _, c in s.crop((0, y, s.width, y + 1)).getcolors(s.width)]
    return list(dict.fromkeys(round(72 * rgb_to_hsv(*c)[0]) * 5 for _, c in sorted(rows) if max(c) - min(c) > 60))


async def need(c, *names):
    """Build the shared parts a group relies on."""
    for n in names:
        await c.call_tool("build", {"name": n, "code": PARTS[n]})


async def group_core(c, tdir):
    tools = sorted(t.name for t in (await c.list_tools()).tools)
    check(tools == ["animate", "build", "check", "describe", "drawing", "fit", "get_source", "import_model", "inspect",
                   "list_models", "printability", "ray", "render_labeled", "render_views", "section"], f"tools {tools}")

    r = txt(await c.call_tool("build", {"name": "plate", "code": PLATE}))
    print(r)
    check("OK 'plate'" in r and "solids=1" in r, "plate builds", r)
    check("bbox 60.0 x 40.0 x 15.0" in r, "plate bbox", r)
    check("4x hole" in r and "D3.4" in r, "4 holes D3.4 found", r)
    check("[-24.0, -14.0, 0.0]" in r and "[24.0, 14.0, 0.0]" in r, "hole positions on axis (+-24, +-14)", r)
    check("4x fillet_convex" in r and "R4.0" in r, "4 convex R4 fillets", r)
    r = txt(await c.call_tool("build", {"name": "middle", "code": "result = Box(60, 40, 5) - Pos(24, 0, 0) * Cylinder(1.7, 5) - Pos(-24, 0, 0) * Cylinder(1.7, 5)"}))
    check("center of mass [0.0, 0.0, 0.0]" in r, "zero is written 0.0, not -0.0", r)

    r = txt(await c.call_tool("build", {"name": "sunk", "code": """
with BuildPart() as p:
    Box(40, 20, 6)
    with Locations((-10, 0, 3)):
        CounterSinkHole(radius=1.7, counter_sink_radius=3.35, counter_sink_angle=90)
    with Locations((10, 0, 3)):
        Hole(2, depth=4)
result = p.part"""}))
    check("D3.4 len 4.35 through, countersink D6.7 x 90.0 deg" in r and "D4.0 len 4.0 blind" in r,
          "report: through, blind and countersunk holes", r)

    r = txt(await c.call_tool("build", {"name": "bigfillet", "code": BIG_FILLET}))
    print(r)
    check("BUILD FAILED" in r and "Hint:" in r and "line 4" in r, "too-big fillet fails with hint + line", r)

    r = txt(await c.call_tool("build", {"name": "typo", "code": TYPO}))
    print(r)
    check("NameError" in r and "line 4" in r and ">>" in r, "typo reports NameError at line 4 with context", r)

    r = txt(await c.call_tool("build", {"name": "floating", "code": FLOATING}))
    print(r)
    check("2 separate solids" in r, "floating body warning", r)

    r = txt(await c.call_tool("build", {"name": "bracket", "code": BRACKET}))
    print(r)
    check("OK 'bracket'" in r and "fillet_concave" in r and "R3.0" in r, "bracket inside fillet = concave R3", r)

    r = txt(await c.call_tool("build", {"name": "loop", "code": LOOP, "timeout_s": 5}))
    check("Timed out after 5s" in r, "infinite loop times out", r)

    # the CAD engine prints straight to the process's stdout, sometimes only when it exits
    r = txt(await c.call_tool("build", {"name": "chatty", "code":
        "import atexit, os\natexit.register(lambda: os.write(1, b'late engine message\\n'))\nresult = Box(5, 5, 5)"}))
    check("OK 'chatty'" in r, "engine messages after the result cannot hide it", r)
    r = txt(await c.call_tool("build", {"name": "segv", "code": "import os\nos.kill(os.getpid(), 11)"}))
    check("crashed" in r and "SIGSEGV" in r, "a crashed build says it crashed, and how", r)
    r = txt(await c.call_tool("build", {"name": "empty", "code": "result = Box(5, 5, 5) - Box(9, 9, 9)"}))
    check("BUILD FAILED" in r and "empty" in r and "worker crashed" not in r, "a model with nothing left says so", r)

    r = txt(await c.call_tool("build", {"name": "../evil", "code": PLATE}))
    check("Invalid model name" in r and "name must be" in r, "path-traversal name rejected with reason", r)

    res = await c.call_tool("render_views", {"name": "bracket", "size_px": 400})
    kinds = [x.type for x in res.content]
    check("image" in kinds, f"render returns image content {kinds}", txt(res))

    r = txt(await c.call_tool("build", {"name": "notchbox", "code": NOTCHBOX}))
    print(r)
    check("+x: 1" in r and "y 5.0..11.0  z 6.0..10.0" in r and "notch" in r,
          "report lists +x notch with exact bounds", r)
    check("+z: 2" in r and "x 8.0..12.0  y 8.0..12.0" in r, "report lists through hole on +z", r)
    check("hello from model" in r and '"notch_w": 6' in r, "print output and report dict returned", r)

    r = txt(await c.call_tool("inspect", {"name": "plate"}))
    check("4x hole" in r, "inspect returns cached report", r)
    r = txt(await c.call_tool("list_models", {}))
    print(r)
    check("plate: built" in r and "typo: not built" in r, "list_models statuses", r)
    log = [json.loads(x) for x in (tdir / "typo" / "history.jsonl").read_text().splitlines()]
    check([x["ok"] for x in log] == [False] and log[0]["seconds"] > 0 and "NameError" in log[0]["error"],
          "every build is logged with its result and time", str(log))
    res = await c.call_tool("inspect", {"name": "typo"})
    check("Cylindr" in txt(res), "inspect: a model that never built shows its last error", txt(res))
    schemas = [t.name for t in (await c.list_tools()).tools if t.output_schema]
    check(res.structured_content is None and not schemas, "replies are plain text, not one JSON string full of \\n",
          f"{schemas} {res.structured_content}")


async def group_perceive(c, tdir):
    await need(c, "plate", "cup")
    r = txt(await c.call_tool("describe", {"name": "never_built"}))
    check("No built model" in r, "describe before build says so", r)
    r = txt(await c.call_tool("describe", {"name": "cup"}))
    check('"min": 1.0' in r and "open side" in r, "describe: floor 1.0 is thinnest, top is open", r)

    r = txt(await c.call_tool("section", {"name": "plate", "axis": "z", "at": 2.5}))
    check('"hole_count": 4' in r, "section through plate shows 4 holes", r)

    r = txt(await c.call_tool("ray", {"name": "cup", "origin": [15, 15, 20], "direction": [0, 0, -1]}))
    check(json.loads(r).get("material") == [[19.0, 20.0, 1.0]], "ray down the cup hits the 1 mm floor at 19..20", r)


async def group_repeats(c, tdir):
    """24 equal gaps around a rim are one thing to an agent, not 24 lines or 7 labels."""
    r = txt(await c.call_tool("build", {"name": "cog", "code": COG}))
    side = r[r.index("  +z:"):r.index("  -z:")]
    check("+z: 25 at" in side and side.count("notch (open to edge)") == 8 and "+16 more like these" in side,
          "report: 24 tooth gaps are 8 lines and a count", side)
    check(side.count("hole (closed)") == 1, "report: the bore is still listed on its own", side)
    r = txt(await c.call_tool("render_labeled", {"name": "cog"}))
    check(r.count("NOTCH") == 1 and "24X NOTCH, 2.97 mm² EACH" in r, "labels: one label for 24 equal gaps", r)
    r = txt(await c.call_tool("drawing", {"name": "cog", "views": ["top"]}))
    svg = (tdir / "cog" / "drawing.svg").read_text()
    check(svg.count("24X NOTCH") == 1 and ">4 THRU<" in svg, "drawing: one callout for 24 equal gaps, one for the bore", r)


async def group_report(c, tdir):
    """What the build report says about walls and edges, and how it treats reports saved by older versions."""
    r = txt(await c.call_tool("build", {"name": "tube", "code": "result = Cylinder(10, 5) - Cylinder(9.5, 5)"}))
    check("thinnest wall: 0.5 mm at" in r and "1 place under 1.2 mm" in r, "report: thinnest wall of a tube", r)
    r = txt(await c.call_tool("build", {"name": "wedge", "code":
        "result = extrude(Polygon((0, 0), (30, 0), (30, 10), align=None), 8)"}))
    check("sharp edges" in r and "18.4 deg" in r and "8.0 mm long" in r, "report: a knife edge is called out", r)
    r = txt(await c.call_tool("build", {"name": "block", "code": "result = Box(20, 20, 20)"}))
    check("sharp edge" not in r and "under 1.2" not in r, "report: a plain block has nothing to warn about", r)
    r = txt(await c.call_tool("describe", {"name": "tube"}))
    check(json.loads(r)["wall_thickness"]["min"] == 0.5, "describe: same wall check", r)

    # a report saved by v0.5: phantom notches, wall measured on flat faces only, no `checks` stamp
    f = tdir / "tube" / "inspect.json"
    now = json.loads(f.read_text())
    old = {k: v for k, v in now.items() if k not in ("checks", "sharp_edges")}
    old["cylindrical_features"] = [{k: v for k, v in x.items() if k != "through"} for x in now["cylindrical_features"]]
    old["wall_min"] = {"t": 5.0, "at": [9.6, 0.0, -2.5], "partial": False, "probed": 2, "of": 2}
    old["openings_by_side"] = {"+z": {"probe_plane": "z = 2.25", "count": 1, "openings": [
        {"kind": "notch (open to edge)", "bounds": {"x": [-10.0, 0.0], "y": [-10.0, 0.0]}, "size": [10.0, 10.0], "area": 21.5}]}}
    f.write_text(json.dumps(old))
    r = txt(await c.call_tool("inspect", {"name": "tube"}))
    check("older version" in r and "rebuild" in r.lower(), "inspect: warns that an old report's checks were weaker", r)
    r = txt(await c.call_tool("render_labeled", {"name": "tube"}))
    check("NOTCH" not in r and "MINIMUM WALL 0.5" in r, "labels: use today's checks, not an old report's", r)
    r = txt(await c.call_tool("check", {"name": "tube", "rules": {"wall": 0.5, "holes": [{"d": 19, "through": True}]}}))
    check(r.startswith("all 2 requirements met"), "check: works on a part whose report is from an older version", r)
    check(json.loads(f.read_text()) == old, "labels: leave the saved report as it was", "")
    r = txt(await c.call_tool("build", {"name": "tube", "code": "result = Cylinder(10, 5) - Cylinder(9.5, 5)"}))
    r = txt(await c.call_tool("inspect", {"name": "tube"}))
    check("older version" not in r and "thinnest wall: 0.5 mm" in r, "inspect: no warning after a rebuild", r)
    check("failed" not in r, "inspect: nothing about failures when the newest build worked", r)
    await c.call_tool("build", {"name": "tube", "code": "result = Cylindr(10, 5)"})
    r = txt(await c.call_tool("inspect", {"name": "tube"}))
    check("thinnest wall: 0.5 mm" in r and "newest build" in r and "Cylindr" in r, "inspect: says that a newer build failed, and why", r)
    f.write_text(f.read_text())  # a server from before v0.6 builds without writing the log
    r = txt(await c.call_tool("inspect", {"name": "tube"}))
    check("newest build" not in r, "inspect: a report newer than the failure is the newest build", r)


async def group_check(c, tdir):
    """Requirements: stated once, measured now, measured again on every rebuild. (The rules themselves are tested
    in test_geometry.py.)"""
    await need(c, "plate", "cup", "lidblock")

    async def run(name, rules=None):
        return txt(await c.call_tool("check", {"name": name} | ({"rules": rules} if rules is not None else {})))

    r = await run("plate")
    check("no saved requirements" in r, "check: without rules there must be saved ones", r)
    r = await run("plate", {"color": "red"})
    check("unknown rule color" in r and "holes" in r and not (tdir / "plate" / "rules.json").exists(),
          "check: an unknown rule lists the known ones and saves nothing", r)
    r = await run("cup", {"size": [None, None, None]})
    check("nothing" in r and not (tdir / "cup" / "rules.json").exists(), "check: rules that check nothing are refused", r)
    r = await run("plate", {"size": [60, 40, 15], "wall": 4.3, "holes": [{"d": 3.4, "count": 4, "through": True}]})
    check(r.startswith("all 6 requirements met") and "FAIL" not in r, "check: a part that meets everything", r)
    r = txt(await c.call_tool("build", {"name": "plate", "code": PLATE.replace("L, W, T = 60, 40, 5", "L, W, T = 60, 40, 4")}))
    check("requirements: 4 of 6 met" in r and "FAIL  size z: 14.0, wanted 15" in r and "FAIL  thinnest wall: 4.0" in r,
          "build: a change that breaks saved requirements says which", r)
    r = txt(await c.call_tool("build", {"name": "plate", "code": PLATE}))
    check("requirements: all 6 met" in r, "build: and when they are met again", r)
    r = await run("lidblock", {"solids": 1, "fits": [{"with": "cup", "gap": 0.5, "travel": {"-z": 0.5}}]})
    check(r.startswith("all 4 requirements met"), "check: fit against another part", r)
    r = await run("lidblock")
    check(r.startswith("all 4 requirements met"), "check: saved requirements run again without repeating them", r)


async def group_print(c, tdir):
    """The printability tool's reply. (The geometry behind it is tested in test_geometry.py.)"""
    await c.call_tool("build", {"name": "shelf", "code":
        "result = Box(5, 20, 30, align=(Align.MIN,)*3) + Pos(5, 0, 25) * Box(15, 20, 5, align=(Align.MIN,)*3)"})
    r = txt(await c.call_tool("printability", {"name": "shelf"}))
    check(r.startswith("needs supports with +z up") and "reaches 15.0 mm" in r and "25.0 mm above the bed" in r,
          "print: says what needs support and where", r)
    check("least support first: " in r and "+z up: 300 mm2" in r, "print: compares the six ways up", r)
    r = txt(await c.call_tool("printability", {"name": "shelf", "up": "-z"}))
    check(r.startswith("prints without supports with -z up"), "print: fine the other way up", r)
    r = txt(await c.call_tool("printability", {"name": "shelf", "up": "north"}))
    check("up must be" in r, "print: unknown direction refused", r)
    r = txt(await c.call_tool("build", {"name": "fin", "code": "result = Box(20, 0.5, 10)"}))
    r = txt(await c.call_tool("printability", {"name": "fin"}))
    check("0.5 mm" in r and "1.2 lines" in r, "print: warns about walls under two lines of the nozzle", r)
    r = txt(await c.call_tool("printability", {"name": "fin", "nozzle": 0.2}))
    check("lines" not in r, "print: which depends on the nozzle", r)


async def group_fit(c, tdir):
    await need(c, "cup", "lidblock", "wall1", "cube2")
    r = txt(await c.call_tool("fit", {"a": "cup", "b": "lidblock"}))
    print(r)
    check('"interference_mm3": 0.0' in r and '"min_gap": 0.5' in r, "fit: no interference, gap 0.5", r)
    fj = json.loads(r)
    check(fj["min_gap"] == 0.5 and fj["travel"] == {k: 0.5 for k in ["-z", "+x", "-x", "+y", "-y"]},
          "fit: exactly 0.5 mm travel in -z and +-x, +-y", r)
    r = txt(await c.call_tool("fit", {"a": "cup", "b": "lidblock", "move_b": [0.6, 0, 0]}))
    check('"interference_mm3": 0.0' not in r, "fit: moved 0.6 into wall reports interference", r)
    fj = json.loads(r)
    check(fj.get("overlap_box") == {"min": [28.5, 2.0, 1.5], "max": [28.6, 28.0, 4.5]},
          "fit: a collision says exactly where the parts overlap", r)
    r = txt(await c.call_tool("fit", {"a": "cup", "b": "lidblock"}))
    p, q = json.loads(r).get("gap_at") or ([0, 0, 0], [0, 0, 0])
    check(abs(sum((x - y) ** 2 for x, y in zip(p, q)) ** 0.5 - 0.5) < 1e-6,
          "fit: names the two closest points, 0.5 apart", r)
    r = txt(await c.call_tool("fit", {"a": "cup", "b": "lidblock", "move_b": [0, 0, -0.5]}))
    fj = json.loads(r)
    check(fj["min_gap"] == 0.0 and fj["travel"] == {"-z": 0.0, "+x": 0.5, "-x": 0.5, "+y": 0.5, "-y": 0.5},
          "fit: a part resting on another is still measured in every direction", r)
    r = txt(await c.call_tool("build", {"name": "cup", "code": TYPO}))
    check("last good build is kept" in r, "failed rebuild says last good build is kept", r)
    await c.call_tool("build", {"name": "cup", "code": TYPO})
    r = txt(await c.call_tool("get_source", {"name": "cup"}))
    check(r.strip() == CUP.strip(), "after two failed rebuilds model.py is still the good source", r)
    r = txt(await c.call_tool("fit", {"a": "cup", "b": "lidblock"}))
    check('"min_gap": 0.5' in r, "kept build still usable after failed rebuild", r)
    await c.call_tool("build", {"name": "cup", "code": CUP})

    r = txt(await c.call_tool("fit", {"a": "wall1", "b": "cube2", "directions": ["+x", "-x"]}))
    fj = json.loads(r)
    check(fj["travel"]["+x"] == 3.0 and fj["travel"]["-x"] == "> 10.0",
          "fit: travel stops at a thin wall (no tunnelling), free the other way", r)


async def group_fit_turned(c, tdir):
    """Turning a part before the check, and measuring how far it can turn."""
    await need(c, "hole", "bar")
    want = math.degrees(math.asin(2.1 / (2 * math.sqrt(2)))) - 45  # the bar's corner meets the hole's side
    r = txt(await c.call_tool("fit", {"a": "hole", "b": "bar", "turn": "z"}))
    fj = json.loads(r)
    check(fj["interference_mm3"] == 0.0 and all(abs(fj["turn"][k] - want) < 0.01 for k in ("+", "-")),
          f"fit: 4.0 square bar in a 4.2 square hole turns {want:.2f} deg each way", r)
    r = txt(await c.call_tool("fit", {"a": "hole", "b": "bar", "rotate_b": [0, 0, 2.5], "turn": "z"}))
    fj = json.loads(r)
    check(abs(fj["turn"]["+"] - (want - 2.5)) < 0.01 and abs(fj["turn"]["-"] - (want + 2.5)) < 0.01,
          "fit: turned 2.5 deg first, there is 2.5 less one way and 2.5 more the other", r)
    r = txt(await c.call_tool("fit", {"a": "hole", "b": "bar", "rotate_b": [0, 0, 10]}))
    check(json.loads(r)["interference_mm3"] > 0, "fit: turned 10 deg it collides", r)
    # turn b about its own corner, then move it: rotation comes first, about `about`
    r = txt(await c.call_tool("fit", {"a": "hole", "b": "bar", "rotate_b": [0, 0, 90], "about": [2, 2, 0],
                                      "move_b": [-4, 0, 0]}))
    check(json.loads(r)["min_gap"] == 0.1, "fit: rotate about a point, then move", r)
    r = txt(await c.call_tool("fit", {"a": "hole", "b": "bar", "turn": "up"}))
    check("turn must be" in r, "fit: unknown turning axis refused", r)
    r = txt(await c.call_tool("build", {"name": "round", "code": "result = Cylinder(2, 8)"}))
    r = txt(await c.call_tool("fit", {"a": "hole", "b": "round", "turn": "z", "directions": []}))
    check(json.loads(r)["turn"] == {"+": "free", "-": "free"}, "fit: a round bar turns freely", r)


async def group_variants(c, tdir):
    """Changing constants without sending the source again."""
    r = txt(await c.call_tool("build", {"name": "nofile", "path": str(tdir / "nothing.py")}))
    check("No such file" in r and "nothing.py" in r, "build: a wrong path is named", r)
    r = txt(await c.call_tool("build", {"name": "quits", "code": "result = Box(1, 1, 1)\nexit()"}))
    check("line 2" in r and "SystemExit" in r, "build: a model that calls exit() is told so, with the line", r)
    one = TRAY + "result = tray\n"
    await c.call_tool("build", {"name": "tray", "code": one})
    r = txt(await c.call_tool("build", {"name": "tray_thin", "base": "tray", "params": {"WALL": 1.2, "W": 25}}))
    check("OK 'tray_thin'" in r and "bbox 40.0 x 25.0 x 12.0" in r and "thinnest wall: 1.2 mm" in r,
          "variants: a copy with other constants", r)
    check("parameters changed: WALL 2.0 -> 1.2, W 30.0 -> 25" in r, "variants: says what was changed", r)
    src = txt(await c.call_tool("get_source", {"name": "tray_thin"}))
    check("WALL = 1.2      # wall thickness" in src and "L, W, H = 40.0, 25, 12.0" in src,
          "variants: the saved source has the new values and its comments", src)
    check(txt(await c.call_tool("get_source", {"name": "tray"})) == one, "variants: the original is untouched", "")
    r = txt(await c.call_tool("build", {"name": "tray", "params": {"INNER": 30}}))
    check("OK 'tray'" in r and "INNER L - 2 * WALL -> 30" in r, "variants: rebuild a model with one value changed, even a derived one", r)
    r = txt(await c.call_tool("build", {"name": "tray", "params": {"WALLS": 3}}))
    check("no constant WALLS" in r and "CLR, H, INNER, L, W, WALL" in r, "variants: an unknown name lists the ones there are", r)
    r = txt(await c.call_tool("build", {"name": "tray", "code": one, "base": "tray"}))
    check("exactly one of" in r, "variants: one source only", r)
    r = txt(await c.call_tool("build", {"name": "new_one", "params": {"WALL": 3}}))
    check("no model 'new_one'" in r, "variants: nothing to change yet", r)


async def group_assembly(c, tdir):
    """One model, several named parts."""
    r = txt(await c.call_tool("build", {"name": "box", "code": TRAY + "result = {'tray': tray, 'lid': lid}\n"}))
    check("OK 'box/tray'" in r and "OK 'box/lid'" in r and "floating" not in r, "assembly: a report for each part, no false alarm", r)
    check("tray + lid: no overlap, 0.3 mm apart" in r, "assembly: how the parts sit together", r)
    check(all((tdir / "box" / "parts" / p / f"model.{e}").exists() for p in ("tray", "lid") for e in ("step", "stl"))
          and (tdir / "box" / "model.step").exists(), "assembly: files for each part and for the whole", r)
    r = txt(await c.call_tool("fit", {"a": "box/tray", "b": "box/lid", "directions": ["+x", "-z"]}))
    fj = json.loads(r)
    check(fj["travel"] == {"+x": 0.3, "-z": 7.3}, "assembly: parts can be used by every tool", r)
    r = txt(await c.call_tool("list_models", {}))
    check("box: built, 2 parts: tray, lid" in r, "assembly: listed with its parts", r)
    r = txt(await c.call_tool("check", {"name": "box/lid", "rules": {"size": [35.4, None, None], "wall": 3}}))
    check(r.startswith("all 2 requirements met"), "assembly: requirements for one part", r)
    r = txt(await c.call_tool("check", {"name": "box/lid", "rules": {"fits": [{"with": "tray", "gap": 0.3}, {"with": "box/tray", "gap": 0.3}]}}))
    check(r.startswith("all 4 requirements met"), "assembly: a part can name its neighbor with or without the model", r)
    await c.call_tool("check", {"name": "box/lid", "rules": {"size": [35.4, None, None], "wall": 3}})
    r = txt(await c.call_tool("build", {"name": "box", "params": {"CLR": 0.5}}))
    check("box/lid" in r and "requirements: 1 of 2 met" in r and "tray + lid: no overlap, 0.5 mm apart" in r,
          "assembly: a rebuild measures them again", r)
    r = txt(await c.call_tool("build", {"name": "box", "params": {"CLR": -0.1}}))
    check("tray + lid: OVERLAP" in r, "assembly: colliding parts are called out", r)
    r = txt(await c.call_tool("build", {"name": "box", "code": "result = {'tray': Box(1, 1, 1), 'lid': Bx(2)}"}))
    check("kept" in r and "box/lid" in txt(await c.call_tool("inspect", {"name": "box/lid"})), "assembly: a failed rebuild keeps every part", r)
    r = txt(await c.call_tool("printability", {"name": "box"}))
    check("box/tray" in r and "box/lid" in r, "assembly: print checks are per part", r)
    r = txt(await c.call_tool("build", {"name": "user", "code": "result = load_model('box/tray')"}))
    check("OK 'user'" in r and "bbox 40.0 x 30.0 x 12.0" in r, "assembly: load_model takes a part", r)
    r = txt(await c.call_tool("build", {"name": "box/lid", "code": "result = Box(1, 1, 1)"}))
    check("part of" in r, "assembly: a part is changed by rebuilding its model", r)
    r = txt(await c.call_tool("build", {"name": "box", "code": "result = Box(5, 5, 5)"}))
    check("No built model" in txt(await c.call_tool("describe", {"name": "box/lid"})), "assembly: old parts are gone after a one-part rebuild", r)


async def group_assembly_late(c, tdir):
    """A model with several parts whose build fails, or runs short of time, after its parts were written."""
    parts = "result = {'tray': tray, 'lid': lid}\n"
    await c.call_tool("build", {"name": "box", "code": TRAY + parts})
    whole = json.loads((tdir / "box" / "inspect.json").read_text())
    # what a server from before v0.6 prints; by symmetry the whole balances at x = 20, y = 15
    old = {"valid", "solids", "bbox_size", "bbox_min", "bbox_max", "volume_mm3", "area_mm2", "center_of_mass", "counts", "face_types"}
    check(old <= set(whole) and whole["solids"] == 2 and whole["center_of_mass"][:2] == [20.0, 15.0] and whole["face_types"] == {"PLANE": 17},
          "assembly: a server from before v0.6 can print the report", str({k: whole.get(k, "missing") for k in old}))
    late = TRAY + "import motion\nmotion.overlap_volume = None\n" + parts
    r = txt(await c.call_tool("build", {"name": "box", "code": late}))
    lid = txt(await c.call_tool("inspect", {"name": "box/lid"}))
    check("kept" in r and "OK 'box/lid'" in lid and "overlap_volume" not in txt(await c.call_tool("get_source", {"name": "box"})),
          "assembly: a rebuild that fails late keeps the last good model", r)
    r = txt(await c.call_tool("describe", {"name": "box/tray"}))
    check('"envelope"' in r, "assembly: and its parts still work", r)
    r = txt(await c.call_tool("build", {"name": "late", "code": late}))
    seen = txt(await c.call_tool("describe", {"name": "late/lid"})) + txt(await c.call_tool("describe", {"name": "late"}))
    check("BUILD FAILED" in r and seen.count("No built model") == 2, "assembly: a first build that fails late leaves nothing half-built", r + seen)
    r = txt(await c.call_tool("build", {"name": "hurried", "code": TRAY + "import motion\nreal = motion.min_gap\n"
                                        "motion.min_gap = lambda a, b: (*real(a, b)[:3], False)\n" + parts}))
    check("0.3 mm apart" in r and "in time" in r, "assembly: says when a gap could not be fully measured", r)


async def group_assembly_seen(c, tdir):
    """Pictures of a model with several parts."""
    await c.call_tool("build", {"name": "box", "code": TRAY + "result = {'tray': tray, 'lid': lid}\n"})
    res = await c.call_tool("animate", {"name": "box", "mode": "explode", "parts": [{"name": "lid", "move": [0, 0, 20]}], "frames": 8, "size_px": 300})
    check("'lid'" in txt(res) and "'tray'" in txt(res), "assembly: explode its parts by name", txt(res))
    seen = hues(tdir / "box" / "anim_explode_keyframes.png", (0, 51), (201, 252))  # beside the part there are only labels
    check(seen == [20, 215], "assembly: labels have the color of their part, the orange lid above the blue tray", str(seen))
    res = await c.call_tool("render_views", {"name": "box", "size_px": 200})
    check("image" in [x.type for x in res.content], "assembly: renders as a whole", txt(res))
    await c.call_tool("build", {"name": "nest", "code":
        "result = {'post': Cylinder(3, 20), 'ring': Cylinder(8, 4) - Cylinder(3.5, 4), 'inside': Pos(0, 0, 0) * Cylinder(1, 1)}"})
    r = txt(await c.call_tool("render_labeled", {"name": "nest"}))
    check("'post'" in r and "'ring'" in r and "'inside'" not in r, "assembly: names the parts that can be seen, at a visible spot", r)
    seen = hues(tdir / "nest" / "labeled_iso.png", (0, 324), (1224, 1548))
    check(seen == [215, 20], "assembly: also in a still, the blue post above the orange ring", str(seen))


THREAD_PAIR = """
from bd_warehouse.thread import IsoThread
PITCH, GAP, LONG, TALL = 1.25, 0.2, 8.0, 5.0   # M8 coarse, GAP = radial play for printing
low = (Align.CENTER, Align.CENTER, Align.MIN)
outer = IsoThread(major_diameter=8, pitch=PITCH, length=LONG, external=True, end_finishes=("fade", "fade"))
inner = IsoThread(major_diameter=8 + 2 * GAP, pitch=PITCH, length=TALL, external=False, end_finishes=("fade", "fade"))
bolt = Cylinder(outer.min_radius, LONG, align=low) + outer
nut = Cylinder(6.5, TALL, align=low) - Cylinder(4 + GAP, TALL, align=low) + inner
result = {"bolt": bolt, "nut": Pos(0, 0, PITCH * 1.5) * nut}
"""


async def group_threads(c, tdir):
    """Needs bd_warehouse; without it everything else still works."""
    from importlib.util import find_spec
    if not find_spec("bd_warehouse"):
        print("SKIP threads: bd_warehouse is not installed in this environment")
        return
    r = txt(await c.call_tool("build", {"name": "m8", "code": THREAD_PAIR, "timeout_s": 300}))
    print(r)
    check(r.count("valid=True  solids=1") == 2, "threads: an M8 bolt and nut are one valid solid each", r)
    # flanks stand at 30 degrees, so 0.2 of radial play is 0.2 x sin 30 between them
    check("bolt + nut: no overlap, 0.0999 mm apart" in r or "bolt + nut: no overlap, 0.1 mm apart" in r,
          "threads: and run in each other with 0.1 mm between the flanks", r)


async def group_import(c, tdir):
    await need(c, "plate")
    pdir = tdir / "plate"
    r = txt(await c.call_tool("import_model", {"name": "imp_step", "path": str(pdir / "model.step")}))
    print(r)
    check("bbox 60.0 x 40.0 x 15.0" in r and "4x hole" in r and "D3.4" in r,
          "STEP import keeps exact size and 4 D3.4 holes", r)
    r = txt(await c.call_tool("import_model", {"name": "imp_stl", "path": str(pdir / "model.stl")}))
    print(r)
    check("solids=1" in r and "valid=True" in r and "bbox 60.0 x 40.0 x 15.0" in r,
          "STL import sews into one valid solid, same size", r)
    r = txt(await c.call_tool("import_model", {"name": "imp_moved", "path": str(pdir / "model.step"),
                                                "rotate": [0, 0, 90], "move": [100, 0, 0]}))
    check("bbox 40.0 x 60.0 x 15.0" in r and "min [80.0, -30.0, -2.5]" in r,
          "import rotate 90 about Z then move +100 x", r)
    # two angles: like Rot(90, 0, 90) in a model, so Z first in the part's own frame: (10, 2, 3) -> (-2, 10, 3) -> (-2, -3, 10)
    await c.call_tool("build", {"name": "peg", "code": "result = Pos(10, 2, 3) * Box(4, 1, 1)"})
    r = txt(await c.call_tool("import_model", {"name": "imp_turned", "path": str(tdir / "peg" / "model.step"), "rotate": [90, 0, 90]}))
    check("center of mass [-2.0, -3.0, 10.0]" in r, "import: several angles work like Rot(x, y, z) in a model", r)
    f = json.loads(txt(await c.call_tool("fit", {"a": "imp_turned", "b": "peg", "rotate_b": [90, 0, 90], "directions": []})))
    check(abs(f["interference_mm3"] - 4) < 1e-6, "import: fit turns a part the same way", str(f))
    r = txt(await c.call_tool("import_model", {"name": "imp_url", "path": "https://example.com/x.step"}))
    check("not a URL" in r, "URL is refused", r)
    fake = tdir / "fake.step"
    fake.write_text("print('hi')\n")
    r = txt(await c.call_tool("import_model", {"name": "imp_fake", "path": str(fake)}))
    check("Refused fake.step" in r and "ISO-10303-21" in r, "non-STEP bytes with .step name refused", r)
    corrupt = tdir / "corrupt.step"
    corrupt.write_text("ISO-10303-21;\nHEADER;\ngarbage\n")  # passes the header check, holds no part
    r = txt(await c.call_tool("import_model", {"name": "imp_step", "path": str(corrupt)}))
    check("no readable geometry" in r and "unexpected end of file" in r,
          "a corrupt STEP gives the reason, in the CAD engine's own words", r)
    check(r.startswith("Could not import corrupt.step"), "a failed import does not open with 'Imported'", r)
    src = txt(await c.call_tool("get_source", {"name": "imp_step"}))
    r = txt(await c.call_tool("build", {"name": "imp_step", "code": src}))
    check("OK 'imp_step'" in r and "4x hole" in r, "after a failed re-import the kept part still rebuilds", r)
    good = (pdir / "model.step").read_text()
    noisy = tdir / "noisy.step"
    noisy.write_text(good.replace("ENDSEC;\nEND-ISO", "#99999=CARTESIAN_POINT('',(#99998,0.,0.));\nENDSEC;\nEND-ISO"))
    r = txt(await c.call_tool("import_model", {"name": "imp_noisy", "path": str(noisy)}))
    check("OK 'imp_noisy'" in r and "4x hole" in r and "Unresolved Reference" in r,
          "a good part in a STEP with one bad reference imports, with the engine's warning", r)

    r = txt(await c.call_tool("import_model", {"name": "plate", "path": str(pdir / "model.step")}))
    check("was not made by import_model" in r, "import will not overwrite a hand-built model", r)
    r = txt(await c.call_tool("build", {"name": "uses_import",
                                         "code": "result = load_model('imp_step') - Box(10, 10, 100)"}))
    check("OK 'uses_import'" in r and "solids=1" in r, "load_model() makes an imported part usable in a build", r)
    r = txt(await c.call_tool("fit", {"a": "imp_stl", "b": "imp_moved", "directions": ["-x"], "limit": 60}))
    fj = json.loads(r)
    check(fj["min_gap"] == 50.0 and fj["travel"]["-x"] == 50.0,
          "fit works on a sewn STL solid: 50 mm gap, 50 mm travel to contact", r)


async def group_annotate(c, tdir):
    await need(c, "plate", "notchbox")
    res = await c.call_tool("render_labeled", {"name": "plate", "labels": [
        {"text": "top of boss", "at": [0, 0, 12.5]}, {"text": "under the plate", "at": [0, 0, -10]}]})
    r = txt(res)
    print(r)
    check("image" in [x.type for x in res.content], "render_labeled returns an image", r)
    check("'4X Ø3.4 THRU'" in r and "(visible)" in r, "auto label for the 4 holes, visible", r)
    r2 = txt(await c.call_tool("build", {"name": "post", "code": "result = Box(20, 20, 2) + Pos(0, 0, 4) * Cylinder(3, 6) - Pos(0, 0, 5) * Cylinder(1.1, 4)"}))
    r2 = txt(await c.call_tool("render_labeled", {"name": "post"}))
    check("'Ø6 BOSS, 6 HIGH, Ø2.2 ↧4'" in r2, "labels: a boss and the hole in it share one label", r2)
    check("'top of boss' -> [[0.0, 0.0, 12.5]]  (visible)" in r, "own label on a visible point", r)
    check("'under the plate' -> [[0.0, 0.0, -10.0]]  (HIDDEN" in r, "own label on a hidden point flagged", r)
    r = txt(await c.call_tool("render_labeled", {"name": "plate", "labels": [{"text": "no point"}]}))
    check("must be" in r, "malformed label refused", r)
    res = await c.call_tool("drawing", {"name": "notchbox", "title": "test box"})
    r = txt(res)
    print(r)
    check("image" in [x.type for x in res.content], "drawing returns an image", r)
    check("front: overall x 40.0 x z 10.0" in r and "top: overall x 40.0 x y 20.0" in r
          and "right: overall y 20.0 x z 10.0" in r, "drawing overall dims per view", r)
    check("top: Ø4 THRU" in r and "right: opening 6 x 4" in r, "hole callout and +x notch size", r)
    check("top: positions from the left edge x 0, 10, 38, 40; from the lower edge y 0, 5, 10, 11, 20" in r,
          "drawing: positions as numbers in the reply", r)
    nd = tdir / "notchbox"
    svg = (nd / "drawing.svg").read_text()
    check(svg.startswith("<svg") and "test box" in svg and (nd / "drawing.pdf").stat().st_size > 1000,
          "SVG (with title) and PDF written", svg[:200])
    r2 = txt(await c.call_tool("drawing", {"name": "notchbox", "views": ["front", "back", "iso"], "sections": [{"axis": "y", "at": 8}]}))
    check("section A-A at y = 8: 392.0 mm2 of material" in r2, "drawing: a section and its area", r2)
    r = txt(await c.call_tool("drawing", {"name": "notchbox", "views": ["side"]}))
    check("unknown views" in r and "bottom" in r, "unknown view refused", r)


async def group_animate(c, tdir):
    await need(c, "cup", "lidblock")
    res = await c.call_tool("animate", {"name": "cup", "mode": "explode", "frames": 12,
                                        "parts": [{"name": "lidblock", "move": [0, 0, 20]}],
                                        "labels": [{"text": "lid top", "at": [15, 15, 4.5], "part": "lidblock"}]})
    r = txt(res)
    print(r)
    check("image" in [x.type for x in res.content] and "anim_explode.gif" in r, "explode makes a GIF + keyframes", r)
    check("'lid top' at [15.0, 15.0, 24.5] visible" in r, "label rides with the moved part (+20 z at 100%)", r)
    gif = tdir / "cup" / "anim_explode.gif"
    from PIL import Image as PImage
    with PImage.open(gif) as g:  # Pillow merges identical held frames, so check total play time
        total = 0
        for k in range(getattr(g, "n_frames", 1)):
            g.seek(k)
            total += g.info.get("duration", 0)
        # GIF stores frame times in 1/100 s, so 83 ms becomes 80 ms
        check(total == 12 * (int(1000 / 12) // 10 * 10), f"GIF plays 12 frames' worth ({total} ms)")
    r = txt(await c.call_tool("animate", {"name": "cup", "mode": "section", "axis": "x", "frames": 8, "auto": False}))
    check("cut at x =" in r and "anim_section.gif" in r, "section sweep runs", r)
    r = txt(await c.call_tool("animate", {"name": "cup", "mode": "explode"}))
    check("needs at least one part with a move" in r, "explode without a move refused", r)
    r = txt(await c.call_tool("animate", {"name": "cup", "view": "top"}))
    check("view must be" in r, "top view refused for animation", r)


GROUPS = {k[len("group_"):]: v for k, v in list(globals().items()) if k.startswith("group_")}
GROUPS |= dict.fromkeys(LOCAL)


async def run_group(name):
    if name in LOCAL:
        import test_geometry
        getattr(test_geometry, name)(check)
        return
    tdir = Path(tempfile.mkdtemp(prefix=f"cadtest-{name}-"))
    try:
        params = StdioServerParameters(command=sys.executable, args=[str(HERE / "server.py")],
                                       env={"CAD_MODELS_DIR": str(tdir)})
        async with Client(params) as c:
            await GROUPS[name](c, tdir)
    finally:
        shutil.rmtree(tdir, ignore_errors=True)


def run_all(jobs):
    """Every group in its own process. A group that crashes counts as a failure."""
    def one(g):
        return g, subprocess.run([sys.executable, __file__, g], capture_output=True, text=True, check=False)
    n = 0
    with ThreadPoolExecutor(jobs) as ex:
        for g, p in ex.map(one, GROUPS):
            print(f"==== {g}")
            lines = p.stdout.splitlines()
            for i, line in enumerate(lines):
                if line.startswith("SKIP "):
                    print(line)
                if line.startswith(("PASS ", "FAIL ")):
                    print(line)
                    n += line.startswith("PASS ")
                    if line.startswith("FAIL "):
                        failures.append(f"{g}: {line[5:]}")
                        print("\n".join(lines[i + 1:i + 8]))
            if p.returncode and not any(f.startswith(g + ":") for f in failures):
                failures.append(f"{g}: crashed")
                print("\n".join((p.stdout + p.stderr).splitlines()[-15:]))
            sys.stdout.flush()  # seen at once, also when it goes to a file
    print(f"\n{n} checks passed")


if __name__ == "__main__":
    args = sys.argv[1:]
    jobs = int(args[args.index("-j") + 1]) if "-j" in args else 2
    chosen = [a for a in args if a in GROUPS]
    if unknown := [a for a in args if a not in GROUPS and a != "-j" and not a.isdigit()]:
        sys.exit(f"unknown group {unknown}; use {list(GROUPS)}")
    if chosen:
        for g in chosen:
            asyncio.run(run_group(g))
    else:
        run_all(jobs)
    print(f"\n{'ALL PASSED' if not failures else 'FAILURES: ' + str(failures)}")
    sys.exit(1 if failures else 0)
