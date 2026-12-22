"""Geometry checks that need no server: shapes are built here and measured in this process.

Run through test_client.py (groups: motion). Every expected number is worked out from the shape's own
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

    # ---- turning
    hole, bar = Box(20, 20, 4) - Box(4.2, 4.2, 4), Box(4, 4, 8)
    want = math.degrees(math.asin(2.1 / (2 * math.sqrt(2)))) - 45      # corner of the bar meets the flat
    r = M.turn(hole, bar, "z")
    check(near(r["+"], want, 0.01) and near(r["-"], want, 0.01),
          f"turn: 4.0 square bar in a 4.2 square hole turns {want:.3f} deg each way", str(r))
    post, arm = Pos(6, 3, 0) * Box(3, 2, 4, align=LOW), Pos(5, -1, 0) * Box(5, 2, 4, align=LOW)
    want = math.degrees(math.atan2(3, 9) - math.asin(1 / math.hypot(9, 3)))  # arm's top face meets corner (9, 3)
    r = M.turn(post, arm, "z")
    check(near(r["+"], want, 0.01), f"turn: an arm swings {want:.3f} deg into a post's corner", str(r))
    check(r["-"] is None, "turn: and swings freely the other way", str(r))
    r = M.turn(bore, shaft, "z")
    check(r == {"+": None, "-": None}, "turn: a round shaft in a round bore turns freely", str(r))
    off = Pos(50, 20, 0)
    r = M.turn(off * hole, off * bar, "z", about=(50, 20, 0))
    want = math.degrees(math.asin(2.1 / (2 * math.sqrt(2)))) - 45
    check(near(r["+"], want, 0.01), "turn: about an axis away from the origin", str(r))
