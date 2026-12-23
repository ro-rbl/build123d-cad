"""Geometry checks that need no server: shapes are built here and measured in this process.

Run through test_client.py (groups: motion, turning, openings, walls). Every expected number is worked out from the shape's own
dimensions, never copied from the code's output.
"""
import math

from build123d import Align, Box, Cylinder, Pos, Rot, extrude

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

    from build123d import Polygon
    slope = lambda *pts: extrude(Polygon(*pts, align=None), 5)  # noqa: E731
    ramp, plug = slope((0, 0), (40, 0), (40, 2), (0, 0.001)), slope((0, 1), (20, 2), (20, 3), (0, 3))
    # the plug's lower left corner, at height 1, meets the ramp where that is 1 high too: 0.001 + x * 1.999 / 40 = 1
    want = 0.999 / (1.999 / 40)
    got = [M.travel(ramp, plug, (1, 0, 0), limit=30, slow=k) for k in (False, True)]
    check(all(near(t, want, 0.005) for t in got), f"travel: a shallow ramp stops the part after {want:.2f}, on both paths", str(got))

    # ---- closest distance
    g, p, q, sure = M.min_gap(bore, shaft)
    check(near(g, 0.1), "min_gap: shaft in bore is 0.1", str(g))
    g, p, q, sure = M.min_gap(wall, cube)
    check(g == 3.0 and near(p[0] - q[0], 3.0), "min_gap: gives the distance and the two closest points", f"{g} {p} {q}")
    g, p, q, sure = M.min_gap(plate, block)
    check(g == 0.0, "min_gap: touching parts are 0 apart", str(g))
    g, p, q, sure = M.min_gap(bore, shaft, budget_s=0)
    check(not sure, "min_gap: says so when time ran out before it was certain", str(sure))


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
    g, _, _, sure = M.min_gap(a, b)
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
    from build123d import Plane, Polygon, Spline, trace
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
    thinnest("hole of radius 2 centered 2.8 from the side", block, 0.8)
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
    corner = 3 - math.sqrt(3.3 ** 2 - 3 ** 2)  # where the R3.3 corner (center 82, 3) crosses x = 85
    hits = [e for e in r["sharp_edges"] if abs(e["at"][0] - 85) < 0.01 and abs(e["at"][1] - corner) < 0.01]
    want = math.degrees(math.acos(3 / 3.3))
    check(len(hits) >= 1 and abs(hits[0]["angle"] - want) < 0.5,
          f"walls: the old Pi base's sliver is a {want:.1f} degree sharp edge at the USB corner", str(r["sharp_edges"][:4]))
    check(near(r["min"], 0.85), "walls: and does not hide the real thinnest wall", str(r["min"]))

    # ---- the report's thin list names each thin place once
    r = find(rib)
    check(len(r["thin"]) == 1 and r["thin"][0]["t"] == r["min"], "walls: one entry for the rib, not one per sample", str(r["thin"]))


def holes(check):
    from build123d import BuildPart, CounterBoreHole, CounterSinkHole, Hole, Locations, Plane, split
    from build123d import Keep
    from build123d.topology.shape_core import SkipClean
    from features import cylinders

    def find(shape, kind="hole"):
        return [f for f in cylinders(shape) if f["type"] == kind]

    with BuildPart() as p:
        Box(80, 40, 10)
        with Locations((-30, 0, 5)):
            Hole(2.5)
        with Locations((-15, 0, 5)):
            Hole(2, depth=6)
        with Locations((5, 0, 5)):
            CounterBoreHole(radius=1.7, counter_bore_radius=3.25, counter_bore_depth=3)
        with Locations((25, 0, 5)):
            CounterSinkHole(radius=1.7, counter_sink_radius=3.35, counter_sink_angle=90)
    got = {f["diameter"]: f for f in find(p.part)}
    check(got[5.0]["through"] is True and got[4.0]["through"] is False and got[4.0]["length"] == 6.0,
          "holes: through and blind are told apart", str(got))
    plain = [f for f in find(p.part) if f["diameter"] == 3.4]
    bored = [f for f in plain if f.get("counterbore")]
    sunk = [f for f in plain if f.get("countersink")]
    check(len(bored) == 1 and bored[0]["counterbore"] == {"diameter": 6.5, "depth": 3.0} and bored[0]["through"],
          "holes: a counterbore belongs to its hole", str(plain))
    check(len(sunk) == 1 and sunk[0]["countersink"] == {"diameter": 6.7, "angle": 90.0} and sunk[0]["through"],
          "holes: a countersink belongs to its hole", str(plain))
    check(not [f for f in find(p.part) if f["diameter"] == 6.5], "holes: and the counterbore is not listed as a second hole",
          str(find(p.part)))

    # a STEP from another program: every cylinder arrives as two halves
    half = Box(20, 20, 6) - Cylinder(3, 6)
    with SkipClean():
        two = split(half, Plane.XZ, keep=Keep.BOTH)
        parts = two.solids() if hasattr(two, "solids") else two
        joined = parts[0].fuse(parts[1])
    n = sum(f.geom_type.name == "CYLINDER" for f in joined.faces())
    got = find(joined)
    check(n == 2 and len(got) == 1 and got[0]["diameter"] == 6.0 and got[0]["count"] == 1 and got[0]["through"],
          "holes: one hole made of two half cylinders is one hole", f"{n} faces, {cylinders(joined)}")

    ring = Box(30, 30, 8) - Pos(0, 0, 3) * (Cylinder(8, 2) - Cylinder(5, 2))
    got = cylinders(ring)
    check([(f["type"], f["diameter"], f["through"]) for f in got] == [("boss/shaft", 10.0, False), ("hole", 16.0, False)],
          "holes: a ring-shaped groove is not a through hole", str(got))
    many = Box(100, 20, 4)
    for i in range(9):
        many -= Pos(-40 + 10 * i, 0, 0) * Cylinder(1.5, 4)
    got = find(many)
    check(len(got) == 1 and got[0]["count"] == 9 and len(got[0]["at"]) == 9, "holes: every position is kept, not six", str(got))
    round_corner = _build("pi4_base.py")
    got = {(f["type"], f.get("diameter", f.get("radius"))): f["count"] for f in cylinders(round_corner)}
    check(got == {("boss/shaft", 6.0): 4, ("hole", 2.2): 4, ("fillet_concave", 4.45): 4, ("fillet_concave", 3.3): 4,
                  ("fillet_convex", 5.3): 4}, "holes: Pi base, same list as before", str(got))
    check(not find(round_corner)[0]["through"] and find(_build("pi4_lid.py"))[0]["through"],
          "holes: Pi pilot holes are blind, lid screw holes go through", "")


def requirements(check):
    import perceive
    import rules
    import worker

    def facts(shape, **published):
        return worker.inspect_shape(shape) | perceive.checks(shape) | {"model_report": published}

    def run(wanted, report, shape=None, load=None):
        met, of, lines = rules.run(wanted, report, shape, load)
        return met, of, "\n".join(lines)

    plate = Box(60, 40, 5) + Pos(0, 0, 7.5) * Cylinder(8, 10)
    for x in (-24, 24):
        for y in (-14, 14):
            plate -= Pos(x, y, 0) * Cylinder(1.7, 5)
    box = Box(40, 20, 10, align=LOW) - Pos(38, 5, 6) * Box(4, 6, 4, align=LOW)
    p, b = facts(plate), facts(box, notch_w=6, name="box")

    # the thinnest wall is from a hole's edge to the side of the plate: 30 - 24 - 1.7
    good = {"valid": True, "solids": 1, "size": [60, 40, 15], "max": [None, None, 12.5], "volume": [13000, 14000], "wall": 4.3,
            "sharp_edges": 0, "shafts": [{"d": 16, "count": 1, "height": 10}], "screws": [{"size": "M3", "count": 4}],
            "holes": [{"d": 3.4, "count": 4, "through": True, "at": [[24, 14], [-24, 14], [24, -14], [-24, -14]]}]}
    met, of, text = run(good, p)
    check((met, of) == (15, 15), "rules: a part that meets all 15", text)
    met, of, text = run({"size": [60, 41, 15], "wall": 6, "screws": [{"size": "M4", "count": 4}],
                         "holes": [{"d": 3.4, "count": 5}, {"d": 3.4, "at": [[20, 14]]}, {"d": 5}]}, p)
    check((met, of) == (2, 8), "rules: counts what fails", text)
    for label, line in {"says what was wanted and what it is": "FAIL  size y: 40.0, wanted 41",
                        "a thin wall says where": "FAIL  thinnest wall: 4.3 at [",
                        "a misplaced hole says how far off": "none at [20, 14], the nearest is 4.0 mm away at [24.0, 14.0]",
                        "a missing hole lists the ones there are": "FAIL  holes D5: 0 (this part has D3.4 x4), wanted at least 1",
                        "a screw rule gives the diameter it needs": "FAIL  M4 clearance holes (4.3 to 4.8 mm): 0"}.items():
        check(line in text, f"rules: {label}", text)
    met, of, text = run({"tol": 0.5, "size": [60.4, None, None]}, p)
    check((met, of) == (1, 1), "rules: tol widens what counts as equal", text)

    met, of, text = run({"report": {"notch_w": 6, "name": "box"}, "openings": [{"side": "+x", "size": [6, 4], "count": 1, "at": [[8, 8]]}]}, b)
    check((met, of) == (4, 4), "rules: the model's own numbers, and openings", text)
    met, of, text = run({"report": {"notch_w": 7, "missing": 1}, "openings": [{"side": "+y"}, {"side": "+x", "at": [[9, 8]]}]}, b)
    check((met, of) == (1, 5) and "publishes no such number" in text and "1.0 mm away" in text, "rules: and when those are wrong", text)

    cup = Box(30, 30, 10, align=LOW) - Pos(1.5, 1.5, 1) * Box(27, 27, 10, align=LOW)
    lid = Pos(2, 2, 1.5) * Box(26, 26, 3, align=LOW)
    load = {"cup": cup}.get
    met, of, text = run({"fits": [{"with": "cup", "gap": 0.5, "travel": {"-z": 0.5, "+x": [0.4, 0.6]}}]}, facts(lid), lid, load)
    check((met, of) == (4, 4), "rules: fit against another part", text)
    met, of, text = run({"fits": [{"with": "cup", "move": [0.6, 0, 0]}, {"with": "saucer"}]}, facts(lid), lid, load)
    check(met == 0 and "overlap: 7.8 mm3" in text and "no built model 'saucer'" in text, "rules: a collision and a missing partner fail", text)

    # a 4.0 square bar in a 4.2 square hole, 30 mm from the origin: it turns where it is, not about the origin
    bar, hole = Box(4, 4, 8), Pos(30, 0, 0) * (Box(20, 20, 6) - Box(4.2, 4.2, 6))
    both = 2 * (math.degrees(math.asin(2.1 / (2 * math.sqrt(2)))) - 45)
    turn = {"axis": "z", "total": [both - 0.02, both + 0.02]}
    met, of, text = run({"fits": [{"with": "hole", "move": [30, 0, 0], "turn": turn}]}, facts(bar), bar, {"hole": hole}.get)
    check((met, of) == (2, 2), "rules: a moved part turns about its new place", text)
    there = Pos(30, 0, 0) * bar
    met, of, text = run({"fits": [{"with": "hole", "about": [30, 0, 0], "turn": turn}]}, facts(there), there, {"hole": hole}.get)
    check((met, of) == (2, 2), "rules: or about the point it is given", text)

    import motion
    real = motion.min_gap
    motion.min_gap = lambda a, b: (*real(a, b)[:3], False)  # as if the time had run out
    try:
        met, of, text = run({"fits": [{"with": "cup", "gap": 0.5}]}, facts(lid), lid, load)
    finally:
        motion.min_gap = real
    check((met, of) == (1, 2) and "in time" in text, "rules: a gap that was not fully measured does not pass", text)
    met, of, text = run({"holes": [{"d": 3.4}], "shafts": [{"d": 16, "axis": "z"}]}, p)
    check((met, of) == (2, 2), "rules: a hole that only has to be there is a requirement too", text)

    met, of, text = run({"print": {"up": "+z"}}, p, plate)
    check((met, of) == (1, 1), "rules: printable without supports, boss up", text)
    met, of, text = run({"print": {"up": "-z"}}, p, plate)
    check(met == 0 and "overhang" in text and "least with +z up" in text, "rules: and not boss down, with the reason", text)

    unsure = p | {"wall_min": p["wall_min"] | {"partial": True, "probed": 5, "of": 90}}
    met, of, text = run({"wall": 1}, unsure)
    check(met == 0 and "only 5 of 90 faces" in text, "rules: a wall that was not fully checked does not pass", text)
    for label, wrong in {"unknown rule": {"color": 1}, "unknown key": {"holes": [{"dia": 3}]}, "needs 'd'": {"holes": [{"count": 3}]},
                         "no clearance diameter": {"screws": [{"size": "M3.7"}]}, "must be an object": {},
                         "three values": {"size": 90}, "a list of positions": {"holes": [{"d": 3, "at": [24, 14]}]},
                         "two numbers": {"openings": [{"side": "+x", "size": 15}]}, "side must be": {"openings": [{"side": "right"}]},
                         "up must be": {"print": {"up": "down"}}, "print must be": {"print": True}, "report must be": {"report": ["mass"]}, "travel": {"fits": [{"with": "a", "travel": {"down": 1}}]},
                         "axis and total": {"fits": [{"with": "a", "turn": {"axis": "z"}}]}, "not a number": {"wall": "thick"}}.items():
        try:
            rules.validate(wrong)
            got = "accepted"
        except ValueError as e:
            got = str(e)
        except Exception as e:  # noqa: BLE001 - any other error would reach the agent as a crash
            got = f"crashed: {type(e).__name__}: {e}"
        check(label in got, f"rules: refused with a reason ({label})", got)


def printing(check):
    from build123d import Plane, Polygon, Sphere
    from printing import printability as look

    def one(label, shape, kind, up="+z", tol=0.02, **want):
        r = look(shape, up)
        found = [x for x in r["regions"] if x["kind"] == kind]
        ok = len(found) == 1 and all(near(found[0][k], v, 0.35 if k == "angle" else tol * abs(v) + 0.05) for k, v in want.items())
        check(ok, f"printing: {label}", str(r["regions"]))
        return r

    r = look(Box(10, 10, 10))
    check(r["needs_support"] is False and r["regions"] == [] and near(r["bed_contact_mm2"], 100), "printing: a cube just prints", str(r))

    legs = lambda gap: Pos(0, 0, 11.5) * Box(gap + 10, 20, 3) + Pos(-gap / 2 - 2.5, 0, 5) * Box(5, 20, 10) \
        + Pos(gap / 2 + 2.5, 0, 5) * Box(5, 20, 10)  # noqa: E731
    r = one("a table top 30 mm between its legs is a 30 mm bridge", legs(30), "bridge", span=30, area=600, angle=90)
    check(r["needs_support"] is True, "printing: too far to bridge without support", str(r["needs_support"]))
    r = one("8 mm between the legs is a bridge too", legs(8), "bridge", span=8, area=160)
    check(r["needs_support"] is False, "printing: and that one needs no support", str(r["needs_support"]))

    shelf = Box(5, 20, 30, align=LOW) + Pos(5, 0, 25) * Box(15, 20, 5, align=LOW)
    r = one("a shelf 15 mm out from its wall", shelf, "overhang", reach=15, area=300, angle=90, height=25)
    check(r["needs_support"] is True and r["best"][0]["support_mm2"] == 0 and r["best"][0]["up"] in ("-z", "+y", "-y", "+x", "-x"),
          "printing: says which way up needs none", str(r["best"]))
    peg = legs(8) + Pos(0, 0, 8.5) * Box(2, 2, 3)
    one("a peg hanging under the table starts in mid-air", peg, "floating", area=4, height=7)

    lean = lambda deg: extrude(Plane.XZ * Polygon((0, 0), (10, 0), (10 + 20 * math.tan(math.radians(deg)), 20), (0, 20), align=None), -10)  # noqa: E731
    r = look(lean(45))
    check(r["regions"] == [], "printing: a 45 degree slope is fine", str(r["regions"]))
    one("a 60 degree slope is not", lean(60), "overhang", angle=60, reach=20 * math.tan(math.radians(60)))

    tunnel = lambda d: Box(40, 20, 40) - Rot(90, 0, 0) * Cylinder(d / 2, 20)  # noqa: E731
    r = one("a 6 mm hole lying down bridges itself", tunnel(6), "bridge", tol=0.05, span=6 * math.sin(math.radians(45)))
    check(r["needs_support"] is False, "printing: and needs no support", str(r["regions"]))
    r = look(tunnel(24))
    check(r["needs_support"] is True, "printing: a 24 mm one does", str(r["regions"]))
    r = look(Pos(0, 0, 10) * Sphere(10))
    check(r["needs_support"] and r["bed_contact_mm2"] < 3 and any("bed" in x for x in r["notes"]),
          "printing: a ball barely touches the bed", str(r))

    # the Pi enclosure: designed to print base floor-down and lid top-down without supports
    r = look(_build("pi4_base.py"))
    check(r["needs_support"] is False, "printing: Pi base, floor down, no supports", str(r["regions"][:4]))
    lid = _build("pi4_lid.py")
    r = look(lid, "-z")
    check(r["needs_support"] is False, "printing: Pi lid, top down, no supports", str(r["regions"][:4]))
    r = look(lid, "+z")
    check(r["needs_support"] is True and r["best"][0]["up"] == "-z", "printing: Pi lid the other way up needs them, and is told to flip",
          str(r["best"]))


def callouts(check):
    from callouts import hole_note, number, opening_note, shaft_note

    base = {"count": 4, "diameter": 2.9, "length": 19.5, "through": True}
    for want, got in {
        "4X Ø2.9 THRU": hole_note(base),
        "Ø2.9 THRU": hole_note(base | {"count": 1}),
        "4X Ø2.2 ↧5": hole_note(base | {"diameter": 2.2, "length": 5.0, "through": False}),
        "2X Ø3.4 THRU ⌴ Ø6.5 ↧3": hole_note(base | {"count": 2, "diameter": 3.4, "counterbore": {"diameter": 6.5, "depth": 3.0}}),
        "Ø3.4 THRU ⌵ Ø6.7 X 90°": hole_note(base | {"count": 1, "diameter": 3.4, "countersink": {"diameter": 6.7, "angle": 90.0}}),
        "4X Ø6 BOSS, 4 HIGH": shaft_note({"count": 4, "diameter": 6.0, "length": 4.0}),
        "2X NOTCH 15 X 3": opening_note("notch", "15 x 3", 2),
        "7X OPENING 2 X 22": opening_note("hole", "2 x 22", 7),
        "24X NOTCH, 3.63 mm² EACH": opening_note("notch", "3.63 mm2", 24),
        "0.5 / 12 / 3.142": " / ".join(map(number, (0.50, 12.0, 3.14159))),
    }.items():
        check(got == want, f"callouts: {want}", got)


def drawings(check):
    import re
    import tempfile
    from pathlib import Path

    import perceive
    import worker
    from drawing import draw

    out = Path(tempfile.mkdtemp(prefix="cadtest-drawing-"))

    def make(shape, **kw):
        report = worker.inspect_shape(shape) | perceive.checks(shape)
        r = draw(shape, out, report, **kw)
        svg = (out / "drawing.svg").read_text()
        # what a reader sees: text runs joined per note, and where each stands
        notes = {"".join(re.findall(r">([^<]*)</text>", g)): tuple(map(float, re.search(r'data-at="([-\d.]+) ([-\d.]+)"', g).groups()))
                 for g in re.findall(r'<g class="t".*?</g>', svg)}
        return r, svg, notes

    plate = Box(60, 40, 5) + Pos(0, 0, 7.5) * Cylinder(8, 10)
    for x in (-24, 24):
        for y in (-14, 14):
            plate -= Pos(x, y, 0) * Cylinder(1.7, 5)
    r, svg, notes = make(plate, title="plate <1>")
    at = {d["view"]: d for d in r["dimensions"] if "positions" in d}
    check(at["top"]["positions"] == {"x": [0.0, 6.0, 30.0, 54.0, 60.0], "y": [0.0, 6.0, 20.0, 34.0, 40.0]},
          "drawing: hole and boss positions from the left and lower edge", str(at.get("top")))
    check(all(k in notes for k in ("6", "54", "34", "60", "40")) and "plate &lt;1&gt;" in svg, "drawing: positions and title are on the sheet",
          str(sorted(notes)))
    check(any("top" == d["view"] and d.get("callout") == "4X Ø3.4 THRU" for d in r["dimensions"]), "drawing: hole note", str(r["dimensions"]))
    # sessions that are already open keep their older server, but call this worker: it reads these keys
    known = ({"view", "axes", "overall"}, {"view", "callout", "at"}, {"view", "opening", "bounds"})
    check(all(any(k <= set(d) for k in known) for d in r["dimensions"]), "drawing: a server from before v0.6 can print every row",
          str([d for d in r["dimensions"] if not any(k <= set(d) for k in known)]))

    pdf = (out / "drawing.pdf").read_bytes()
    box = [float(x) for x in re.search(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", pdf).groups()]
    check(pdf.startswith(b"%PDF-") and b"/Image" not in pdf and b"/Helvetica" in pdf and b"(3.4 THRU)" in pdf,
          "drawing: the PDF is lines and text, not a picture", str(pdf[:80]))
    check(all(near(b * 25.4 / 72, s, 0.1) for b, s in zip(box, r["sheet_mm"])), "drawing: and is true to size", f"{box} {r['sheet_mm']}")

    # a notch at y = +10 on the -x side: seen from the left, y runs to the left
    body = Box(30, 40, 20) - Pos(-15, 10, 10) * Box(6, 8, 6)
    r, svg, notes = make(body, views=["front", "left", "right", "back", "bottom", "top", "iso"])
    check(set(r["views"]) == {"front", "left", "right", "back", "bottom", "top", "iso"}, "drawing: all seven views", str(r["views"]))
    v = r["views"]
    check(v["left"][0] < v["front"][0] < v["right"][0] < v["back"][0] and v["bottom"][1] < v["front"][1] < v["top"][1],
          "drawing: third-angle places, left of front, right of it, above and below", str(v))
    x, y = notes["NOTCH 8 X 3"] if "NOTCH 8 X 3" in notes else notes.get("8 X 3", (0, 0))
    check(v["left"][0] < x < v["left"][0] + 20, "drawing: a notch at +y shows on the left half of the left view", f"{x} {v['left']}")

    # a section: hatched exactly where there is material
    cup = Box(30, 30, 20, align=LOW) - Pos(2, 2, 3) * Box(26, 26, 20, align=LOW)
    r, svg, notes = make(cup, views=["front", "top"], sections=[{"axis": "y", "at": 15}])
    sec = r["sections"][0]
    check("SECTION A-A" in notes and notes.get("A") is not None and near(sec["material_mm2"], 30 * 20 - 26 * 17), "drawing: section A-A of a cup",
          str(sec))
    mids = [((a[0] + b[0]) / 2, 15, (a[1] + b[1]) / 2) for a, b in sec["hatch"]]
    check(len(mids) > 20 and all(cup.is_inside(m) for m in mids), "drawing: every hatch line lies in material", str(len(mids)))
    for wrong, word in (({"views": ["side"]}, "views"), ({"sections": [{"axis": "q", "at": 1}]}, "axis"), ({"sections": [{"axis": "x", "at": 99}]}, "misses"),
                        ({"sections": [{"axis": "x", "at": 1}] * 9}, "at most 8")):
        try:
            make(cup, **wrong)
            got = "accepted"
        except ValueError as e:
            got = str(e)
        check(word in got, f"drawing: refuses {wrong}", got)
    for f in out.iterdir():
        f.unlink()
    out.rmdir()
