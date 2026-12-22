"""Geometry perception for agents: exact, numeric answers instead of pictures.

describe(shape)            -> structured summary: envelope, openings per side, wall thickness
section(shape, axis, at)   -> 2D loops of a planar cut, in world coordinates
ray(shape, origin, dir)    -> material intervals along a ray
fit(a, b, ...)             -> shared volume, smallest gap, free travel along each axis (see motion.py)

All lengths in mm. Everything returns plain JSON-able data.
"""
import math

from build123d import Axis, Face, Plane, Pos, Rectangle, Vector, Wire

def _vt(v):
    return (v.X, v.Y, v.Z)


AXES = {"x": 0, "y": 1, "z": 2}
DIRS = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0),
        "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}


def r3(v, nd=3):
    return [round(float(c), nd) + 0.0 for c in (v.X, v.Y, v.Z)] if isinstance(v, Vector) else \
        [round(float(c), nd) + 0.0 for c in v]


def _plane(axis, at):
    """Plane normal to world `axis` ('x'|'y'|'z') at coordinate `at`."""
    if axis == "x":
        return Plane(origin=(at, 0, 0), x_dir=(0, 1, 0), z_dir=(1, 0, 0))
    if axis == "y":
        return Plane(origin=(0, at, 0), x_dir=(1, 0, 0), z_dir=(0, -1, 0))  # local v = +world z
    return Plane(origin=(0, 0, at), x_dir=(1, 0, 0), z_dir=(0, 0, 1))


def _box_desc(bb, axis):
    """In-plane extents of a face bbox: drop the normal axis."""
    lo, hi = r3(bb.min, 2), r3(bb.max, 2)
    keep = [i for i in range(3) if i != AXES[axis]]
    names = "xyz"
    return {names[i]: [lo[i], hi[i]] for i in keep}, [round(hi[i] - lo[i], 2) for i in keep]


def _plane_rect(shape, axis, at, margin=1.0):
    bb = shape.bounding_box()
    lo, hi = [bb.min.X, bb.min.Y, bb.min.Z], [bb.max.X, bb.max.Y, bb.max.Z]
    keep = [i for i in range(3) if i != AXES[axis]]
    pl = _plane(axis, at)
    # plane-local x/y map to the kept world axes in order (see _plane)
    w = hi[keep[0]] - lo[keep[0]] + 2 * margin
    h = hi[keep[1]] - lo[keep[1]] + 2 * margin
    cu = (hi[keep[0]] + lo[keep[0]]) / 2
    cv = (hi[keep[1]] + lo[keep[1]]) / 2
    return pl * Pos(cu, cv, 0) * Rectangle(w, h), pl


def _faces(x):
    if x is None:
        return []
    try:
        return [f for f in x.faces() if f.area > 1e-9]
    except Exception:  # noqa: BLE001 - empty / odd boolean results count as no faces
        return []


# ------------------------------------------------------------------ section
def section(shape, axis="z", at=0.0, max_loops=40):
    """Exact planar cut. Returns material regions with outer bbox, area and holes."""
    axis = axis.lower()
    rect, _ = _plane_rect(shape, axis, at)
    regions = []
    for f in _faces(shape & rect):
        box, size = _box_desc(f.bounding_box(), axis)
        holes = []
        for w in f.inner_wires():
            hb, hs = _box_desc(w.bounding_box(), axis)
            holes.append({"bounds": hb, "size": hs})
        regions.append({"area": round(f.area, 3), "bounds": box, "size": size,
                        "holes": holes[:max_loops], "hole_count": len(holes)})
    regions.sort(key=lambda r: -r["area"])
    return {"plane": f"{axis} = {at}", "regions": regions[:max_loops],
            "region_count": len(regions),
            "material_area": round(sum(r["area"] for r in regions), 3)}


# ------------------------------------------------------------------ openings
def _hull(points):
    """Convex outline of 2D points, counter-clockwise, corners only."""
    pts = sorted({(round(float(u), 7), round(float(v), 7)) for u, v in points})

    def half(ps):
        h = []
        for p in ps:
            while len(h) > 1 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - \
                    (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 1e-9:
                h.pop()
            h.append(p)
        return h[:-1]
    return half(pts) + half(pts[::-1])


def _trace(edge, tol=0.01):
    """Points along an edge, close enough that straight lines between them stay within `tol` of it."""
    if edge.geom_type.name == "LINE":
        return [edge.position_at(0), edge.position_at(1)]

    def between(a, pa, b, pb, depth):
        m = (a + b) / 2
        pm = edge.position_at(m)
        if depth > 3 and (pm - (pa + pb) / 2).length < tol or depth > 9:
            return [pb]
        return between(a, pa, m, pm, depth + 1) + between(m, pm, b, pb, depth + 1)
    first, last = edge.position_at(0), edge.position_at(1)
    straight = max((edge.position_at(k / 4) - (first + (last - first) * (k / 4))).length for k in (1, 2, 3)) < tol
    return [first, last] if straight else [first] + between(0.0, first, 1.0, last, 0)


def _on_outline(p, hull, tol=1e-3):
    """Is a 2D point on the boundary of a convex outline?"""
    for (ax, ay), (bx, by) in zip(hull, hull[1:] + hull[:1]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / (dx * dx + dy * dy)))
        if math.hypot(p[0] - ax - t * dx, p[1] - ay - t * dy) < tol:
            return True
    return False


def openings(shape, probe=0.25, min_area=0.5):
    """Openings through each of the 6 bounding-box sides.

    Cut the part with a plane `probe` mm inside each side. Whatever the convex outline of that cut
    spans but the material does not fill is an opening: a hole, a notch reaching the edge, or an open
    side such as a tray top. The outline is the part's own (round, hexagonal, ...), not a rectangle.
    """
    bb = shape.bounding_box()
    lo, hi = [bb.min.X, bb.min.Y, bb.min.Z], [bb.max.X, bb.max.Y, bb.max.Z]
    out = {}
    for name, d in DIRS.items():
        axis = "xyz"[[abs(c) for c in d].index(1)]
        i = AXES[axis]
        at = hi[i] - probe if d[i] > 0 else lo[i] + probe
        mat = _faces(shape & _plane_rect(shape, axis, at, margin=0.0)[0])
        keep = [k for k in range(3) if k != i]
        flat = lambda v: (_vt(v)[keep[0]], _vt(v)[keep[1]])  # noqa: E731,B023 - used at once
        hull = _hull(flat(p) for f in mat for e in f.outer_wire().edges() for p in _trace(e))
        if len(hull) < 3:
            continue
        corners = []
        for u, v in hull:
            p = [at, at, at]
            p[keep[0]], p[keep[1]] = u, v
            corners.append(tuple(p))
        outline = Face(Wire.make_polygon(corners, close=True))
        gaps = _faces(outline - mat)
        items = []
        for g in gaps:
            if g.area < min_area:
                continue
            box, size = _box_desc(g.bounding_box(), axis)
            if g.area > 0.5 * outline.area:
                kind = "open side"
            elif any(_on_outline(flat(e.position_at(0.5)), hull) for e in g.outer_wire().edges()):
                kind = "notch (open to edge)"
            else:
                kind = "hole (closed)"
            items.append({"kind": kind, "bounds": box, "size": size, "area": round(g.area, 2)})
        items.sort(key=lambda o: tuple(v[0] for v in o["bounds"].values()))
        # material + gaps must fill the outline (curved rims stick out of it by a sliver)
        missing = outline.area - sum(f.area for f in mat) - sum(g.area for g in gaps)
        if items or missing > 0.01 * outline.area:
            out[name] = {"probe_plane": f"{axis} = {round(at, 3)}", "count": len(items), "openings": items}
        if missing > 0.01 * outline.area:
            out[name]["unsure"] = f"{missing:.1f} mm2 of this side could not be classified"
    return out


# ------------------------------------------------------------------ rays / thickness
def ray(shape, origin, direction):
    """Material intervals [enter, exit] (distances from origin) along a ray."""
    o = Vector(*origin)
    d = Vector(*direction).normalized()
    hits = shape.find_intersection_points(Axis(o, d))
    ts = sorted({round((p - o).dot(d), 6) for p, _ in hits if (p - o).dot(d) > -1e-9})
    spans = []
    for t0, t1 in zip(ts, ts[1:]):
        mid = o + d * ((t0 + t1) / 2)
        if shape.is_inside(mid):
            spans.append([round(t0, 3), round(t1, 3), round(t1 - t0, 3)])
    return {"origin": r3(o), "dir": r3(d), "material": spans,
            "first_hit": round(ts[0], 3) if ts else None}


def _point_on(f):
    """A point guaranteed on the face: centroid of its largest tessellation triangle
    (a face's bbox centre can lie off an L-shaped or holed face)."""
    try:
        vs, ts = f.tessellate(0.2, 0.5)
    except Exception:  # noqa: BLE001 - a face that cannot mesh is skipped
        return None
    if not ts:
        return None
    def area(t):
        a, b, c = (vs[i] for i in t)
        return (b - a).cross(c - a).length
    a, b, c = (vs[i] for i in max(ts, key=area))
    return (a + b + c) / 3


def wall_thickness(shape, samples_per_face=1, max_faces=400, thin=1.2, budget_s=15.0):
    """Thickness measured from planar faces inward along -normal (one probe per face centre).

    Largest faces are probed first, within a time budget (meshes from STL have thousands of tiny
    faces). Returns min, and every face thinner than `thin`, with location; `partial` is true if
    the budget or face cap stopped it before every planar face was probed."""
    import time
    from build123d import GeomType
    res = []
    planar = sorted((f for f in shape.faces() if f.geom_type == GeomType.PLANE and f.area >= 0.05),
                    key=lambda f: -f.area)
    t_end = time.monotonic() + budget_s
    probed = 0
    for f in planar[:max_faces]:
        if time.monotonic() > t_end:
            break
        probed += 1
        c = _point_on(f)
        if c is None:
            continue
        n = f.normal_at(c)
        start = c - n * 1e-4
        if not shape.is_inside(start):
            continue
        hits = shape.find_intersection_points(Axis(start, -n))
        ds = sorted((p - start).dot(-n) for p, _ in hits if (p - start).dot(-n) > 1e-6)
        if ds:
            res.append((round(ds[0] + 1e-4, 3), r3(c, 2), r3(n, 3)))
    partial = probed < len(planar)
    if not res:
        return {"min": None, "thin": [], "partial": partial}
    res.sort()
    vals = [t for t, _, _ in res]
    return {"min": vals[0], "min_at": res[0][1], "min_normal": res[0][2],
            "median": vals[len(vals) // 2], "faces_probed": len(vals),
            "planar_faces": len(planar), "partial": partial,
            "thin_threshold": thin,
            "thin": [{"t": t, "at": p, "normal": n} for t, p, n in res if t < thin][:20]}


# ------------------------------------------------------------------ pairs
def fit(a, b, directions=("-z", "+x", "-x", "+y", "-y"), limit=10.0):
    """Seated check for b on a: shared volume, smallest gap and where it is, free travel per direction."""
    import motion
    common = a & b
    v = float(common.volume)
    if v > 1e-4:  # already colliding: say where, there is no travel to measure
        bb = common.bounding_box()
        return {"interference_mm3": round(v, 4), "min_gap": 0.0,
                "overlap_box": {"min": r3(bb.min), "max": r3(bb.max)},
                "travel": {name: 0.0 for name in directions},
                "note": "parts already overlap when seated; travel is 0 in every direction"}
    pa, pb = motion.Part(a), motion.Part(b)
    g, p, q = motion.min_gap(pa, pb)
    out = {"interference_mm3": round(v, 4), "min_gap": g, "gap_at": [p, q], "travel": {}}
    for name in directions:
        t = motion.travel(pa, pb, DIRS[name], limit, base=v)
        out["travel"][name] = t if t is not None else f"> {limit}"
    return out


# ------------------------------------------------------------------ describe
def describe(shape, probe=0.25):
    bb = shape.bounding_box()
    return {
        "envelope": {"size": r3(bb.size), "min": r3(bb.min), "max": r3(bb.max)},
        "openings_by_side": openings(shape, probe=probe),
        "wall_thickness": wall_thickness(shape),
        "z_slices": {f"z={round(z, 2)}": _slice_summary(shape, "z", z)
                     for z in _levels(bb.min.Z, bb.max.Z)},
    }


def _levels(z0, z1, n=4):
    return [z0 + (z1 - z0) * (k + 0.5) / n for k in range(n)]


def _slice_summary(shape, axis, at):
    s = section(shape, axis, at, max_loops=6)
    return {"material_area": s["material_area"], "regions": s["region_count"],
            "largest": s["regions"][0]["size"] if s["regions"] else None,
            "holes_in_largest": s["regions"][0]["hole_count"] if s["regions"] else 0}


def _isfinite(x):
    return isinstance(x, (int, float)) and math.isfinite(x)
