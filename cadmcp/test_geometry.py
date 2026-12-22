"""Geometry checks that need no server: shapes are built here and measured in this process.

Run through test_client.py (groups: motion, turning, openings, walls). Every expected number is worked out from the shape's own
dimensions, never copied from the code's output.
"""
import math

from build123d import Align, Axis, Box, Cylinder, Polyline, Pos, Rot, extrude, make_face

LOW = (Align.MIN, Align.MIN, Align.MIN)


def near(got, want, tol=0.001):
    return got is not None and abs(got - want) <= tol


def motion(check):
    import motion as M

    # ---- straight travel
    wall, cube = Pos(0, -10, -10) * Box(0.2, 20, 20, align=LOW), Pos(-5, -1, -1) * Box(2, 2, 2, align=LOW)
    t = M.travel(wall, cube, (1, 0, 0))
    check(t == 3.0, "travel: a 0.2 mm wall 3 mm away stops the part at exactly 3", str(t))
    t = M.travel(wall, cube, (-1, 0, 0))
    check(t is None, "travel: nothing in the way within the limit is None", str(t))

    lower, upper = Box(20, 2, 2), Pos(0, 0, 5) * Box(2, 20, 2)
    t = M.travel(lower, upper, (0, 0, -1))
    check(t == 3.0, "travel: crossed bars meet edge over edge (no corner lands on a face)", str(t))
    lower, upper = Rot(0, 90, 0) * Cylinder(1, 20), Pos(0, 0, 5) * Rot(90, 0, 0) * Cylinder(1, 20)
    t = M.travel(lower, upper, (0, 0, -1))
    check(near(t, 3.0), "travel: crossed round bars, 3 mm apart", str(t))

    bore, shaft = Box(10, 10, 10) - Cylinder(2.1, 10), Cylinder(2, 14)
    got = [M.travel(bore, shaft, d) for d in ((1, 0, 0), (0, -1, 0), (0.6, 0.8, 0))]
    check(all(near(t, 0.1) for t in got), "travel: 4.0 shaft in a 4.2 bore moves 0.1 sideways", str(got))
    t = M.travel(bore, shaft, (0, 0, 1))
    check(t is None, "travel: the same shaft slides freely along its axis", str(t))

    # a block resting on a plate (touching), a pocket whose rim is flush with the plate, then a 1 mm step
    plate = Box(40, 10, 5, align=LOW) - Pos(12, 2, 3) * Box(4, 6, 2, align=LOW) + Pos(24, 0, 5) * Box(4, 10, 1, align=LOW)
    block = Pos(2, 3, 5) * Box(4, 4, 4, align=LOW)
    t = M.travel(plate, block, (1, 0, 0), limit=30)
    check(t == 18.0, "travel: a resting block slides over a pocket and stops at the step", str(t))
    t = M.travel(plate, block, (0, 0, -1))
    check(t == 0.0, "travel: a resting block cannot move down", str(t))
    t = M.travel(plate, block, (0, 1, 0))
    check(t is None, "travel: a resting block slides off sideways freely", str(t))

    # ---- closest distance
    g, p, q = M.min_gap(bore, shaft)
    check(near(g, 0.1), "min_gap: shaft in bore is 0.1", str(g))
    g, p, q = M.min_gap(wall, cube)
    check(g == 3.0 and near(p[0] - q[0], 3.0), "min_gap: gives the distance and the two closest points", f"{g} {p} {q}")
    g, p, q = M.min_gap(plate, block)
    check(g == 0.0, "min_gap: touching parts are 0 apart", str(g))


def turning(check):
    import motion as M
    bore, shaft = Box(10, 10, 10) - Cylinder(2.1, 10), Cylinder(2, 14)
    hole, bar = Box(20, 20, 4) - Box(4.2, 4.2, 4), Box(4, 4, 8)
    want = math.degrees(math.asin(2.1 / (2 * math.sqrt(2)))) - 45      # corner of the bar meets the flat
    r = M.turn(hole, bar, "z")
    check(near(r["+"], want, 0.01) and near(r["-"], want, 0.01),
          f"turn: 4.0 square bar in a 4.2 square hole turns {want:.3f} deg each way", str(r))
    post, arm = Pos(6, 3, 0) * Box(3, 2, 4, align=LOW), Pos(5, -1, 0) * Box(5, 2, 4, align=LOW)
    want = math.degrees(math.atan2(3, 9) - math.asin(1 / math.hypot(9, 3)))  # arm's top face meets corner (9, 3)
    r = M.turn(post, arm, "z")
    check(near(r["+"], want, 0.01), f"turn: an arm swings {want:.3f} deg into a post's corner", str(r))
    want = 360 - math.degrees(math.atan2(5, 6) + math.asin(1 / math.hypot(6, 5)))  # then corner (6, 5), from behind
    check(near(r["-"], want, 0.01), f"turn: the other way it gets {want:.2f} deg round to the post's back", str(r))
    r = M.turn(bore, shaft, "z")
    check(r == {"+": None, "-": None}, "turn: a round shaft in a round bore turns freely", str(r))
    off = Pos(50, 20, 0)
    r = M.turn(off * hole, off * bar, "z", about=(50, 20, 0))
    want = math.degrees(math.asin(2.1 / (2 * math.sqrt(2)))) - 45
    check(near(r["+"], want, 0.01), "turn: about an axis away from the origin", str(r))
    # a gear pair with a known answer: 1.0 module, 24 teeth, each tooth 0.06 thinner than half a pitch, so the
    # pair has 0.12 of play at the 12 mm pitch radius
    import involute
    a, b = involute.gear(24, 1.0, 0.06), Pos(24, 0, 0) * Rot(0, 0, 7.5) * involute.gear(24, 1.0, 0.06)
    g, _, _ = M.min_gap(a, b)
    check(near(g, 0.06 * math.cos(math.radians(20)), 0.0005), "min_gap: involute gears with 0.12 backlash", str(g))
    r = M.turn(a, b, "z", about=(24, 0, 0))
    play = math.radians(r["+"] + r["-"]) * 12
    check(near(play, 0.12, 0.002), "turn: involute gears have 0.12 mm of play at the pitch circle", f"{r} = {play:.4f} mm")


def _build(path, **changes):
    """Run a model source from models/ in this process, with some top-level constants changed."""
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "models" / path).read_text()
    for k, v in changes.items():
        src, n = re.subn(rf"(?m)^{k} = [^#\n]*", f"{k} = {v!r} ", src)
        assert n == 1, f"{k} not found once in {path}"
    ns = {}
    exec("from build123d import *", ns)
    exec(src, ns)
    return ns["result"]


def _spans(side):
    """[(kind word, first axis range, second axis range)] of one side's openings, in report order."""
    return [(o["kind"].split()[0], *map(tuple, o["bounds"].values())) for o in (side or {}).get("openings", [])]


def openings(check):
    from build123d import RegularPolygon
    from perceive import openings as find

    # ---- outlines that are not rectangles have no notches at their corners
    for label, shape in {"hex bar": extrude(RegularPolygon(5, 6), 10), "disc": Cylinder(13, 4),
                         "triangle": extrude(RegularPolygon(8, 3), 6), "turned square": Rot(0, 0, 30) * Box(20, 20, 5)}.items():
        got = {k: _spans(v) for k, v in find(shape).items() if v["count"]}
        check(got == {}, f"openings: a plain {label} has none", str(got))
    ring = Cylinder(13, 4) - Cylinder(2, 4)
    got = _spans(find(ring).get("+z"))
    check(got == [("hole", (-2.0, 2.0), (-2.0, 2.0))], "openings: a disc with a bore has just the bore", str(got))

    # ---- real notches in a round outline are still found, all of them
    slotted = Cylinder(13, 4)
    for i in range(8):
        slotted -= Rot(0, 0, 45 * i) * Pos(12, 0, 0) * Box(4, 2, 4)
    side = find(slotted)["+z"]
    check(side["count"] == 8 and {o["kind"] for o in side["openings"]} == {"notch (open to edge)"},
          "openings: 8 slots in a disc's rim are 8 notches", str(_spans(side)))
    check(len({o["area"] for o in side["openings"]}) == 1, "openings: and all 8 have the same area",
          str([o["area"] for o in side["openings"]]))
    first = [o for o in side["openings"] if o["bounds"]["y"] == [-1.0, 1.0] and o["bounds"]["x"][0] == 10.0]
    check(len(first) == 1 and near(first[0]["bounds"]["x"][1], math.sqrt(13 ** 2 - 1), 0.01),
          "openings: a slot reaches from its floor to the rim", str(_spans(side)))

    # ---- what was right before stays exactly as it was: the Pi 4 enclosure
    base, lid = find(_build("pi4_base.py")), find(_build("pi4_lid.py"))
    z = (5.0, 8.0)
    check(_spans(base["+x"]) == [("notch", (1.5, 16.5), z), ("notch", (19.5, 34.5), z), ("notch", (37.25, 54.25), z)],
          "openings: Pi base, the 3 USB/Ethernet notches", str(_spans(base["+x"])))
    check(_spans(base["-x"]) == [("notch", (20.0, 36.0), (3.0, 8.0))], "openings: Pi base, the microSD notch", str(base["-x"]))
    check(_spans(base["-y"]) == [("notch", (5.7, 16.7), z), ("notch", (20.5, 31.5), z), ("notch", (34.0, 45.0), z),
                                 ("notch", (49.5, 58.5), z)], "openings: Pi base, the 4 front notches", str(_spans(base["-y"])))
    # open through the notches at x = -2.3, x = 87.3 and y = -2.3; the wall at +y has none, so there it ends at the
    # lip's inner face: board 56 + outer offset 2.3 - lip 0.85 = 57.45 (v0.5 said 58.3: a phantom corner)
    check(_spans(base["+z"]) == [("open", (-2.3, 87.3), (-2.3, 57.45))] and not base.get("-z", {}).get("count"),
          "openings: Pi base, open top and closed floor", str(_spans(base["+z"])))
    top = _spans(lid["+z"])
    vents = [("hole", (16.25 + 4 * i, 18.25 + 4 * i), (21.5, 43.5)) for i in range(7)]
    screws = [("hole", (x - 1.45, x + 1.45), (y - 1.45, y + 1.45)) for x in (3.5, 61.5) for y in (3.5, 52.5)]
    check(sorted(top) == sorted(vents + screws), "openings: Pi lid, 7 vents and 4 screw holes", str(top))
    check([len(_spans(lid.get(k))) for k in ("+x", "-x", "-y", "+y", "-z")] == [3, 0, 4, 0, 1],
          "openings: Pi lid, the other sides", str({k: _spans(v) for k, v in lid.items()}))


def walls(check):
    from build123d import Circle, Plane, Polygon, Rectangle, Sketch, Spline, Vector, trace
    from walls import wall_thickness as find

    def thinnest(label, shape, want, tol=0.002):
        r = find(shape)
        check(near(r["min"], want, tol) and not r["partial"], f"walls: {label} = {want:g}", str({k: r[k] for k in ("min", "min_at", "partial")}))
        return r

    # ---- curved walls: the bug (only flat faces were measured)
    thinnest("tube, 10.0 outside and 9.5 inside radius", Cylinder(10, 5) - Cylinder(9.5, 5), 0.5)
    rib = extrude(trace(Spline((0, 0), (8, 5), (16, -3), (25, 4)), line_width=0.6), 6)
    thinnest("S-shaped rib drawn 0.6 wide", rib, 0.6, 0.01)
    block = Box(20, 20, 10) - Pos(7.2, 0, 0) * Cylinder(2, 10)
    thinnest("hole of radius 2 centred 2.8 from the side", block, 0.8)
    pin = Cylinder(2, 10) - (Cylinder(3, 1) - Cylinder(1.4, 1))
    thinnest("4.0 pin with a groove down to 2.8", pin, 2.8)

    # ---- the thin end counts, not the middle
    thinnest("plate tapering from 2.0 to 0.6", extrude(Polygon((0, 0), (30, 0), (30, 0.6), (0, 2), align=None), 10), 0.6)
    groove = Box(30, 10, 3) - Pos(0, 0, 1.5) * extrude(Plane.XZ * Polygon((-1.5, 0), (1.5, 0), (0, -2.7), align=None), 5, both=True)
    thinnest("plate 3.0 with a V groove 2.7 deep", groove, 0.3)

    # ---- what is not a wall
    split = Cylinder(5, 6) - Cylinder(4, 6) - Pos(4.5, 0, 0) * Box(3, 0.3, 6)
    thinnest("split ring 1.0 thick (its 0.3 slot is air)", split, 1.0)
    r = thinnest("60 degree prism (its corners are not walls)", extrude(Polygon((0, 0), (20, 0), (10, 17.3205), align=None), 4), 4.0)
    check(r["sharp_edges"] == [], "walls: 60 degree corners are not sharp edges", str(r["sharp_edges"]))
    r = find(Box(10, 10, 10))
    check(r["min"] == 10.0 and r["thin"] == [], "walls: a cube is as thick as it is", str(r))

    # ---- the Pi enclosure: lip halves are (2.0 - 0.3) / 2 = 0.85; v0.5 said 0.78 for the base
    for part in ("pi4_base.py", "pi4_lid.py"):
        r = thinnest(f"{part}, lip halves", _build(part), 0.85)
        check(r["sharp_edges"] == [], f"walls: {part} has no sharp edges", str(r["sharp_edges"]))
    # the real defect the first version found: cutouts starting at the board edge clip the R3.3 inner corner
    r = find(_build("pi4_base.py", CUT_INSIDE=0.0))
    corner = 3 - math.sqrt(3.3 ** 2 - 3 ** 2)  # where the R3.3 corner (centre 82, 3) crosses x = 85
    hits = [e for e in r["sharp_edges"] if abs(e["at"][0] - 85) < 0.01 and abs(e["at"][1] - corner) < 0.01]
    want = math.degrees(math.acos(3 / 3.3))
    check(len(hits) >= 1 and abs(hits[0]["angle"] - want) < 0.5,
          f"walls: the old Pi base's sliver is a {want:.1f} degree sharp edge at the USB corner", str(r["sharp_edges"][:4]))
    check(near(r["min"], 0.85), "walls: and does not hide the real thinnest wall", str(r["min"]))

    # ---- the report's thin list names each thin place once
    r = find(rib)
    check(len(r["thin"]) == 1 and r["thin"][0]["t"] == r["min"], "walls: one entry for the rib, not one per sample", str(r["thin"]))
