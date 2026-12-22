"""Thinnest walls and sharp edges, on flat and curved faces alike.

Every face is sampled on a mesh and a ray goes straight into the material from each sample; the face it
leaves through is the other side of the wall. The mesh only finds the walls: each reported value is the
exact distance between the two faces.

Near an ordinary corner a ray also leaves after a short way, through the neighbouring face. That is not
a wall. Edges where the material really runs out to a point are listed separately, from their angle.
"""
import math
import time

import numpy as np

CHECKS = 3      # goes into every report; raise it when the hole, wall or opening checks change
SHARP = 40.0    # degrees of material: an edge with less than this is a sharp edge
ALONG = 0.94    # cos 20 deg: the two sides of a wall face away from each other at least this well


# ------------------------------------------------------------------ rays through a mesh
def _cast(O, D, tri, group=32):
    """First triangle each ray meets: (distance, triangle), or (inf, -1)."""
    D = np.where(np.abs(D) < 1e-12, 1e-12, D)
    mid = tri.mean(1)
    cell = ((mid - mid.min(0)) / (np.ptp(mid, axis=0) + 1e-9) * 63).astype(np.int64)
    key = np.zeros(len(tri), np.int64)
    for bit in range(6):  # neighbours in space become neighbours in the list, so a group's box is small
        for k in range(3):
            key |= ((cell[:, k] >> bit) & 1) << (3 * bit + k)
    order = np.argsort(key, kind="stable")
    tri = tri[order]
    A, E, G = tri[:, 0], tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    starts = np.arange(0, len(tri), group)
    lo, hi = np.minimum.reduceat(tri.min(1), starts), np.maximum.reduceat(tri.max(1), starts)
    dist, hit = np.full(len(O), np.inf), np.full(len(O), -1)
    for s in range(0, len(O), 256):
        o, d = O[s:s + 256], D[s:s + 256]
        a, b = (lo[None] - o[:, None]) / d[:, None], (hi[None] - o[:, None]) / d[:, None]
        r, g = np.nonzero(np.maximum(a, b).min(2) >= np.maximum(np.minimum(a, b).max(2), 0))
        t = (g[:, None] * group + np.arange(group)).ravel()
        r = np.repeat(r, group)[t < len(tri)]
        t = t[t < len(tri)]
        h = np.cross(d[r], G[t])
        det = (E[t] * h).sum(1)
        with np.errstate(divide="ignore", invalid="ignore"):
            q = o[r] - A[t]
            u = (q * h).sum(1) / det
            c = np.cross(q, E[t])
            v = (d[r] * c).sum(1) / det
            w = (G[t] * c).sum(1) / det
            ok = (np.abs(det) > 1e-14) & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9) & (w > 1e-3)
        r, t, w = r[ok], t[ok], w[ok]
        first = np.lexsort((w, r))
        r, t, w = r[first], t[first], w[first]
        new = np.r_[True, r[1:] != r[:-1]] if len(r) else np.zeros(0, bool)
        dist[s + r[new]], hit[s + r[new]] = w[new], order[t[new]]
    return dist, hit


def _samples(tri, fid, limit):
    """Points on the triangles: every centre, and a grid on large ones. At least one per face."""
    size = np.linalg.norm(np.stack([tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 1], tri[:, 0] - tri[:, 2]]), axis=2).max(0)
    diag = np.linalg.norm(tri.reshape(-1, 3).max(0) - tri.reshape(-1, 3).min(0))
    n = np.clip(np.ceil(size / max(diag / 60, 0.5)), 1, 8).astype(int)
    pts, own = [], []
    for k in np.unique(n):
        rows = np.nonzero(n == k)[0]
        grid = [((i + 1 / 3) / k, (j + 1 / 3) / k) for i in range(k) for j in range(k - i)]
        for u, v in grid:
            pts.append(tri[rows, 0] + u * (tri[rows, 1] - tri[rows, 0]) + v * (tri[rows, 2] - tri[rows, 0]))
            own.append(rows)
    pts, own = np.concatenate(pts), np.concatenate(own)
    if len(pts) > limit:  # keep one per face, then an even spread of the rest
        one = np.unique(fid[own], return_index=True)[1]
        rest = np.setdiff1d(np.arange(len(pts)), one)
        keep = np.r_[one[:limit], rest[np.linspace(0, len(rest) - 1, max(limit - len(one), 0)).astype(int)]]
        pts, own = pts[keep], own[keep]
    return pts, own


# ------------------------------------------------------------------ edges
def _edges(faces):
    """Every edge that joins two different faces: [((face, oriented edge), (face, oriented edge))]."""
    from build123d import Edge
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    seen = {}
    for i, f in enumerate(faces):
        ex = TopExp_Explorer(f.wrapped, TopAbs_EDGE)
        while ex.More():
            e = TopoDS.Edge(ex.Current())
            seen.setdefault(Edge(e), []).append((i, e))
            ex.Next()
    return [(v[0], v[1]) for v in seen.values() if len(v) == 2 and v[0][0] != v[1][0]]


class _Joint:
    """The two faces at an edge, and how many degrees of material lie between them along it:
    90 at a box edge, 180 where they join smoothly, 270 in an inside corner."""
    _surfaces = {}

    def __init__(self, faces, one, two):
        from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Curve2d, BRepAdaptor_Surface
        from OCP.TopAbs import TopAbs_Orientation
        self.sides = []
        self.curve = BRepAdaptor_Curve(one[1])
        for i, e in (one, two):
            f = faces[i].wrapped
            if i not in self._surfaces:
                self._surfaces[i] = BRepAdaptor_Surface(f, False)
            out = -1 if f.Orientation() == TopAbs_Orientation.TopAbs_REVERSED else 1
            way = -1 if e.Orientation() == TopAbs_Orientation.TopAbs_REVERSED else 1
            self.sides.append((self._surfaces[i], BRepAdaptor_Curve2d(e, f), out, way))

    def angle(self, at):
        from OCP.gp import gp_Pnt, gp_Vec
        t = self.curve.FirstParameter() + at * (self.curve.LastParameter() - self.curve.FirstParameter())
        p, along, du, dv = gp_Pnt(), gp_Vec(), gp_Vec(), gp_Vec()
        got = []
        for surface, flat, out, way in self.sides:
            uv = flat.Value(t)
            surface.D1(uv.X(), uv.Y(), p, du, dv)
            got.append((np.cross((du.X(), du.Y(), du.Z()), (dv.X(), dv.Y(), dv.Z())) * out, way))
        self.curve.D1(t, p, along)
        along = np.array((along.X(), along.Y(), along.Z()))
        if not along.any() or not all(n.any() for n, _ in got):
            return None, None  # a cone's tip or a sphere's pole
        # each face lies to the left of its own oriented edge
        (n1, into1), (_, into2) = [(n, np.cross(n, way * along)) for n, way in got]
        into1, into2, n1 = (v / np.linalg.norm(v) for v in (into1, into2, n1))
        return math.degrees(math.atan2(-into2 @ n1, into2 @ into1)) % 360, [p.X(), p.Y(), p.Z()]


def sharp_edges(faces, joints):
    """Edges with less than SHARP degrees of material: they taper to nothing and print badly."""
    from build123d import Edge
    _Joint._surfaces = {}
    out = []
    for one, two in joints:
        worst = (360.0, None)
        try:
            joint = _Joint(faces, one, two)
            for at in (0.5, 0.1, 0.9):
                a, p = joint.angle(at)
                if a is not None and a < worst[0]:
                    worst = (a, p)
        except Exception:  # noqa: BLE001, S112 - an edge without a usable curve has no angle
            continue
        if worst[0] < SHARP:
            out.append({"angle": round(worst[0], 1), "at": [round(c, 2) + 0.0 for c in worst[1]],
                        "length": round(Edge(one[1]).length, 2), "_faces": frozenset((one[0], two[0]))})
    return sorted(out, key=lambda e: e["angle"])


# ------------------------------------------------------------------ walls
class _Exact:
    """Exact answers about single points and faces of the solid."""

    def __init__(self, shape, faces):
        from OCP.BRepClass3d import BRepClass3d_SolidClassifier
        self.faces, self.solid = faces, BRepClass3d_SolidClassifier(shape.wrapped)

    def in_air(self, p):
        from OCP.gp import gp_Pnt
        from OCP.TopAbs import TopAbs_State
        self.solid.Perform(gp_Pnt(*p), 1e-6)
        return self.solid.State() == TopAbs_State.TopAbs_OUT

    def between(self, i, j):
        """Shortest distance between two faces, its middle, how squarely it meets either face."""
        d, p, q = self.faces[i].distance_to_with_closest_points(self.faces[j])
        if d < 1e-6:
            return 0.0, None, None, 0.0
        way = (q - p) / d
        square = max(abs(self.faces[i].normal_at(p).dot(way)), abs(self.faces[j].normal_at(q).dot(way)))
        return d, p, q, square

    def through(self, i, j, near, t):
        """Thickness straight in from the point of face i nearest to `near`, out through face j."""
        from build123d import Axis, Vertex
        _, p, _ = self.faces[i].distance_to_with_closest_points(Vertex(*near))
        n = self.faces[i].normal_at(p)
        ways = [(q - p).dot(-n) for q, _ in self.faces[j].find_intersection_points(Axis(p, -n))]
        ways = [w for w in ways if w > 1e-4]
        return (min(ways, key=lambda w: abs(w - t)), p) if ways else (None, p)


def _bounds(V, T, F, n, tol):
    """Extent of every face along 13 directions: how close two faces can be, at best."""
    from motion import _AXES
    s = V @ _AXES.T
    lo, hi = np.full((n, len(_AXES)), np.inf), np.full((n, len(_AXES)), -np.inf)
    for k in range(3):
        np.minimum.at(lo, F, s[T[:, k]])
        np.maximum.at(hi, F, s[T[:, k]])
    return lo - tol, hi + tol


def wall_thickness(shape, thin=1.2, budget_s=15.0, rays=12000):
    """Thinnest wall of a solid, every wall under `thin`, and its sharp edges.

    `partial` is true if there was no time to measure every candidate, or more faces than rays."""
    from motion import mesh
    end = time.process_time() + budget_s  # work, not waiting: a busy computer must not change the answer
    nothing = {"min": None, "min_at": None, "min_normal": None, "median": None, "thin": [], "thin_count": 0, "sharp_edges": [], "partial": False,
               "unmeasured": 0, "faces_probed": 0, "faces": 0, "thin_threshold": thin}
    if not shape.solids():
        return nothing
    faces = list(shape.faces())
    bb = shape.bounding_box()
    tol = min(0.05, max(0.005, bb.diagonal / 4000))
    V, T, F = mesh(list(enumerate(faces)), tol, whole=shape)
    if not len(T):
        return nothing
    faceted = len(T) == len(faces)  # a mesh turned into a solid: every triangle is a face
    tri = V[T]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    size = np.linalg.norm(n, axis=1)
    keep = size > 1e-9
    tri, F2, n = tri[keep], F[keep], n[keep] / size[keep, None]
    pts, own = _samples(tri, F2, rays)
    dist, hit = _cast(pts - 1e-4 * n[own], -n[own], tri)
    ok = hit >= 0
    pts, own, dist, hit = pts[ok], own[ok], dist[ok], hit[ok]
    facing = -(n[own] * n[hit]).sum(1)  # 1 = the two sides look exactly away from each other
    ok = facing > (0.7 if faceted else 0.05)
    pts, a, b, dist, facing = pts[ok], F2[own[ok]], F2[hit[ok]], dist[ok], facing[ok]
    if not len(dist):
        return nothing | {"faces": len(faces)}

    joints = [] if faceted else _edges(faces)
    joined = {frozenset((x[0], y[0])) for x, y in joints}
    edges = sharp_edges(faces, joints)
    sharp = {e.pop("_faces") for e in edges}

    # one candidate per pair of faces: its shortest ray, and its shortest ray through a real wall
    pair = np.minimum(a, b) * len(faces) + np.maximum(a, b)
    order = np.lexsort((dist, facing < ALONG, pair))
    first = order[np.r_[True, pair[order][1:] != pair[order][:-1]]]
    lo, hi = _bounds(V, T, F, len(faces), tol)
    least = np.maximum(lo[b[first]] - hi[a[first]], lo[a[first]] - hi[b[first]]).max(1)
    exact, found, best, left = _Exact(shape, faces), [], math.inf, 0
    todo = np.lexsort((dist[first], np.maximum(least, 0)))
    for n, k in enumerate(todo):
        s, i, j = first[k], int(a[first[k]]), int(b[first[k]])
        if least[k] >= max(best, thin):
            continue
        if time.process_time() > end:
            left = int((least[todo[n:]] < max(best, thin)).sum())
            break
        both, flat = frozenset((i, j)), facing[s] >= ALONG
        if both in sharp:
            continue  # listed as a sharp edge
        t = at = None
        if i != j and both not in joined:
            d, p, q, square = exact.between(i, j)
            if d > 1e-3 and (flat or square > 0.98) and not exact.in_air([(x + y) / 2 for x, y in zip(p, q)]):
                t, at = d, p
        if t is None and flat:  # two sides of one face, or joined, or closest across a gap of air
            t, at = exact.through(i, j, pts[s], dist[s])
        if t is not None:
            best = min(best, t)
            found.append((t, at, i))
    if not found:
        return nothing | {"faces": len(faces), "sharp_edges": edges[:20], "partial": left > 0, "unmeasured": left}
    found.sort(key=lambda f: f[0])

    def entry(t, p, i):
        m = faces[i].normal_at(p)
        return {"t": round(t, 3) + 0.0, "at": [round(c, 2) + 0.0 for c in (p.X, p.Y, p.Z)],
                "normal": [round(c, 3) + 0.0 for c in (m.X, m.Y, m.Z)]}
    walls = [entry(*f) for f in found if f[0] < thin][:20]
    top = entry(*found[0])
    probed = len(np.unique(F2[own]))
    return {"min": top["t"], "min_at": top["at"], "min_normal": top["normal"],
            "median": round(float(np.median(dist[facing >= ALONG])) if (facing >= ALONG).any() else top["t"], 3),
            "faces_probed": probed, "faces": len(faces), "partial": left > 0 or (faceted and probed < len(faces)), "unmeasured": left,
            "thin_threshold": thin, "thin_count": sum(f[0] < thin for f in found), "thin": walls,
            "sharp_edges": edges[:20]}
