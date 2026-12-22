"""Plain involute gear, only for the tests: a shape whose play is known from its own dimensions."""
import math

from build123d import Polyline, Spline, Vector, extrude, make_face


def gear(teeth, module, thinned, width=4.0, pressure=20.0):
    """Full-depth involute gear, axis z, standing on z = 0. Every tooth is `thinned` mm narrower at the pitch
    circle than half a pitch."""
    rp, rb = module * teeth / 2, module * teeth / 2 * math.cos(math.radians(pressure))
    ra, rf = rp + module, rp - 1.25 * module
    inv = lambda r: math.sqrt(max((r / rb) ** 2 - 1, 0)) - math.acos(min(rb / r, 1))  # noqa: E731
    half = (math.pi * module / 2 - thinned) / (2 * rp)  # half a tooth, as an angle at the pitch circle
    at = lambda r, a: (r * math.cos(a), r * math.sin(a))  # noqa: E731
    radii = [rb + (ra - rb) * (k / 8) ** 1.5 for k in range(9)]
    lines = []
    for i in range(teeth):
        c = 2 * math.pi * i / teeth
        left = [at(r, c - half - inv(rp) + inv(r)) for r in radii]
        right = [at(r, c + half + inv(rp) - inv(r)) for r in reversed(radii)]
        foot = lambda s, r: at(r, c + s * (half + inv(rp)))  # noqa: E731,B023 - used at once
        lines += [Polyline(foot(-1, rf), left[0]), Spline(*left), Polyline(left[-1], right[0]), Spline(*right),
                  Polyline(right[-1], foot(1, rf)),
                  Polyline(foot(1, rf), at(rf, c + 2 * math.pi / teeth - half - inv(rp)))]
    return extrude(make_face(lines), width)
