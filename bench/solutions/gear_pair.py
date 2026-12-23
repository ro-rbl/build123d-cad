import math
M, PA, WIDTH, BORE = 1.0, 20.0, 5.0, 5.2
N1, N2 = 20, 30
THIN = 0.06                 # each tooth, at the pitch circle
low = (Align.CENTER, Align.CENTER, Align.MIN)


def gear(n):
    rp, rb = M * n / 2, M * n / 2 * math.cos(math.radians(PA))
    ra, rf = rp + M, rp - 1.25 * M
    inv = lambda r: math.sqrt(max((r / rb) ** 2 - 1, 0)) - math.acos(min(rb / r, 1))
    half = (math.pi * M / 2 - THIN) / (2 * rp)
    at = lambda r, a: (r * math.cos(a), r * math.sin(a))
    start = max(rb, rf)
    radii = [start + (ra - start) * (k / 8) ** 1.5 for k in range(9)]
    lines = []
    for i in range(n):
        c, nxt = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
        left = [at(r, c - half - inv(rp) + inv(r)) for r in radii]
        right = [at(r, c + half + inv(rp) - inv(r)) for r in reversed(radii)]
        foot = half + inv(rp) - inv(start)
        lines += [Polyline(at(rf, c - foot), left[0]), Spline(*left), Polyline(left[-1], right[0]), Spline(*right),
                  Polyline(right[-1], at(rf, c + foot)), Polyline(at(rf, c + foot), at(rf, nxt - foot))]
    return extrude(make_face(lines), WIDTH) - Cylinder(BORE / 2, WIDTH, align=low)


result = {"small": gear(N1), "big": Pos(M * (N1 + N2) / 2, 0, 0) * Rot(0, 0, 180 / N2) * gear(N2)}
