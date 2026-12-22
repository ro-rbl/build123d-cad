"""How close are two parts, and how far can one move or turn before it touches the other?

The exact distance between two whole solids takes 10 s and more on gear-like parts, so nothing here
calls it:
  min_gap  exact distances between single faces, most promising pairs first, until no other pair of
           faces can be closer
  travel   first contact of two surface meshes along a direction (corner on face, face on corner, edge
           on edge). Found on a coarse mesh, measured again on fine meshes of the touching faces, then
           confirmed with the exact overlap just before and just after.
  turn     the same search in (height, radius, angle) coordinates, where turning is a straight move too

A shape is never changed; all lengths are mm.
"""
import itertools
import math
import time

import numpy as np

COARSE = (0.012, 0.005, 0.002)  # how far a mesh may be off the true surface: the finest that stays small enough
MANY = 25_000                   # triangles
FINE = 0.00005                  # the same, for measuring a contact that was found
NEARBY = 1.0                    # ... which is done this far around it
BAND = 0.03                    # contacts this close to the first one are measured again
CHECK = 0.02                   # the exact overlap is tested this far before and after a contact
TOUCH = 1e-6                   # mm3: less overlap than this is touching, not colliding
PARALLEL = 3e-4                # a face this close to parallel with the motion cannot stop it


# ------------------------------------------------------------------ meshes
def mesh(faces, tol, ang=0.3, whole=None):
    """Corners, outward triangles and the face number of each triangle, for [(number, face), ...].

    `tol` is absolute (build123d's own tessellate treats it as relative to the edge length). Give the
    `whole` shape if these are all its faces: meshing it once is far faster, and seams match."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_Orientation
    from OCP.TopLoc import TopLoc_Location
    if whole is not None:
        BRepMesh_IncrementalMesh(whole.wrapped, tol, False, ang, False)
    V, T, F, off = [], [], [], 0
    for i, f in faces:
        if whole is None:
            BRepMesh_IncrementalMesh(f.wrapped, tol, False, ang, False)
        loc = TopLoc_Location()
        poly = BRep_Tool.Triangulation_s(f.wrapped, loc)
        if poly is None:
            continue
        tr, flip = loc.Transformation(), f.wrapped.Orientation() == TopAbs_Orientation.TopAbs_REVERSED
        for k in range(1, poly.NbNodes() + 1):
            p = poly.Node(k).Transformed(tr)
            V.append((p.X(), p.Y(), p.Z()))
        for k in range(1, poly.NbTriangles() + 1):  # not poly.Triangles(): that costs 11 ms per face
            t = poly.Triangle(k)
            a, b, c = t.Value(1) + off - 1, t.Value(2) + off - 1, t.Value(3) + off - 1
            T.append((a, c, b) if flip else (a, b, c))
            F.append(i)
        off += poly.NbNodes()
    return np.array(V, float).reshape(-1, 3), np.array(T, int).reshape(-1, 3), np.array(F, int)


class Part:
    """A shape with its faces and coarse mesh, so several searches share one mesh."""

    def __init__(self, shape):
        from OCP.BRepTools import BRepTools
        self.shape = shape
        self.faces = list(shape.faces())
        self.tol = None
        BRepTools.Clean_s(shape.wrapped)  # a finer mesh from earlier would be kept as it is
        for tol in COARSE:
            m = mesh(list(enumerate(self.faces)), tol, whole=shape)
            if self.tol is not None and len(m[1]) > MANY:
                break
            self.tol, self.coarse = tol, m

    def fine(self, ids):
        return mesh([(i, self.faces[i]) for i in ids], FINE, 0.1)


def _part(x):
    return x if isinstance(x, Part) else Part(x)


def _inset(V, T, along, eps):
    """Pull every corner into the material by eps, square to the motion.

    Parts that only slide along each other then no longer touch, and nothing moves along the motion,
    so the measured travel keeps its value."""
    corner = np.unique(np.round(V, 5), axis=0, return_inverse=True)[1].ravel()
    P = V[T]
    n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-300
    acc = np.zeros((corner.max() + 1, 3))
    for k in range(3):  # weight by the angle at the corner: independent of how a face is triangulated
        e, g = P[:, (k + 1) % 3] - P[:, k], P[:, (k + 2) % 3] - P[:, k]
        c = (e * g).sum(1) / (np.linalg.norm(e, axis=1) * np.linalg.norm(g, axis=1) + 1e-300)
        np.add.at(acc, corner[T[:, k]], n * np.arccos(np.clip(c, -1, 1))[:, None])
    s = acc[corner]
    s = s - (s * along).sum(1, keepdims=True) * along
    size = np.linalg.norm(s, axis=1, keepdims=True)
    return V - np.where(size > 1e-6, eps * s / (size + 1e-300), 0.0)


# ------------------------------------------------------------------ contact search
# Everything below works in (u, v, w) coordinates in which the moving part b goes along +w.
def _side(tri, fid, sign):
    """The triangles that look along the motion (sign +1) or against it (-1)."""
    e, g = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    det = e[:, 0] * g[:, 1] - e[:, 1] * g[:, 0]
    with np.errstate(divide="ignore", invalid="ignore"):
        cos = sign * det / np.linalg.norm(np.cross(e, g), axis=1)
    keep = cos > PARALLEL
    return tri[keep], fid[keep], det[keep], cos[keep]


def _corners(tri, fid):
    p = tri.reshape(-1, 3)
    i = np.unique(np.round(p, 6), axis=0, return_index=True)[1]
    return p[i], np.repeat(fid, 3)[i]


def _edges(tri, fid):
    p, q = tri.reshape(-1, 3), tri[:, [1, 2, 0]].reshape(-1, 3)
    a, b = np.round(p, 6), np.round(q, 6)
    swap = (a[:, 0] > b[:, 0]) | ((a[:, 0] == b[:, 0]) & ((a[:, 1] > b[:, 1]) | (
        (a[:, 1] == b[:, 1]) & (a[:, 2] > b[:, 2]))))
    key = np.where(swap[:, None], np.hstack([b, a]), np.hstack([a, b]))
    i = np.unique(key, axis=0, return_index=True)[1]
    return p[i], q[i], np.repeat(fid, 3)[i]


def _near(lo, hi, tlo, thi, reach, size=192):
    """Yield (rows, candidate rows): compact groups of boxes with every target box they can meet.
    reach() = (how far behind, how far ahead) along w is still of interest."""
    if not len(lo) or not len(tlo):
        return
    mid = (lo[:, :2] + hi[:, :2]) / 2
    cell = np.floor((mid - mid.min(0)) / (np.ptp(mid, axis=0) + 1e-9) * 24).astype(int)
    order = np.argsort(cell[:, 0] * 64 + cell[:, 1], kind="stable")
    for s in range(0, len(order), size):
        q = order[s:s + size]
        a, b = lo[q].min(0), hi[q].max(0)
        back, ahead = reach()
        c = np.nonzero((tlo[:, 0] <= b[0]) & (thi[:, 0] >= a[0]) & (tlo[:, 1] <= b[1]) & (thi[:, 1] >= a[1])
                       & (thi[:, 2] >= a[2] - back) & (tlo[:, 2] <= b[2] + ahead))[0]
        if len(c):
            yield q, c


def contacts(tb, fb, ta, fa, start, limit, slack, band):
    """Where the leading side of b meets the facing side of a: [(move, face of b, face of a, (u, v))],
    nearest first, one entry per pair of faces, from `start` up to the first contact + band."""
    tb, fb, db, cb = _side(tb, fb, +1)
    ta, fa, da, ca = _side(ta, fa, -1)
    best, hits = limit, []

    def note(gap, ok, rows_b, rows_a, place):
        nonlocal best
        i, j = np.nonzero(ok & (gap <= best + band) & (gap >= start))
        if len(i):
            g = np.maximum(gap[i, j], 0.0)
            best = min(best, float(g.min()))
            hits.append((g, rows_b(i, j), rows_a(i, j), place(i, j)))

    def corner_on_face(p, fp, tri, ft, det, cos, s):
        """s = +1: corners of b, faces of a. s = -1: corners of a, faces of b."""
        e, g = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
        reach = (lambda: (0.5, best + band)) if s > 0 else (lambda: (best + band, 0.5))
        for q, c in _near(p, p, tri.min(1), tri.max(1), reach):
            dx, dy = p[q, 0][:, None] - tri[c, 0, 0], p[q, 1][:, None] - tri[c, 0, 1]
            m = (dx * g[c, 1] - dy * g[c, 0]) / det[c]
            n = (e[c, 0] * dy - e[c, 1] * dx) / det[c]
            gap = s * (tri[c, 0, 2] + m * e[c, 2] + n * g[c, 2] - p[q, 2][:, None])
            ok = (m >= -1e-9) & (n >= -1e-9) & (m + n <= 1 + 1e-9) & (gap * cos[c] >= -slack) & (gap > -0.5)
            of_p, of_t = (lambda i, j: fp[q[i]]), (lambda i, j: ft[c[j]])  # noqa: B023 - used at once
            note(gap, ok, *((of_p, of_t) if s > 0 else (of_t, of_p)), lambda i, j: p[q[i], :2])  # noqa: B023

    corner_on_face(*_corners(tb, fb), ta, fa, da, ca, +1)
    corner_on_face(*_corners(ta, fa), tb, fb, db, cb, -1)

    p, p2, fp = _edges(tb, fb)
    k, k2, fk = _edges(ta, fa)
    r, s = p2 - p, k2 - k
    for q, c in _near(np.minimum(p, p2), np.maximum(p, p2), np.minimum(k, k2), np.maximum(k, k2),
                      lambda: (0.5, best + band)):
        rx, ry, rw = (r[q, i][:, None] for i in range(3))
        sx, sy, sw = (s[c, i] for i in range(3))
        den = rx * sy - ry * sx
        dx, dy = k[c, 0] - p[q, 0][:, None], k[c, 1] - p[q, 1][:, None]
        with np.errstate(divide="ignore", invalid="ignore"):
            t, m = (dx * sy - dy * sx) / den, (dx * ry - dy * rx) / den
            gap = (k[c, 2] + m * sw) - (p[q, 2][:, None] + t * rw)
            cos = np.abs(den) / np.sqrt((ry * sw - rw * sy) ** 2 + (rw * sx - rx * sw) ** 2 + den ** 2)
            ok = (t >= -1e-9) & (t <= 1 + 1e-9) & (m >= -1e-9) & (m <= 1 + 1e-9) & (cos > PARALLEL) \
                & (gap * cos >= -slack) & (gap > -0.5)
        note(gap, ok, lambda i, j: fp[q[i]], lambda i, j: fk[c[j]],  # noqa: B023 - used at once
             lambda i, j: p[q[i], :2] + t[i, j][:, None] * r[q[i], :2])  # noqa: B023

    if not hits:
        return []
    g, b, a, uv = (np.concatenate(x) for x in zip(*hits))
    out = {}
    for i in np.argsort(g, kind="stable"):
        if g[i] > best + band:
            break
        out.setdefault((int(b[i]), int(a[i])), (float(g[i]), uv[i]))
    return [(w, *pair, at) for pair, (w, at) in out.items()]


class _Straight:
    """Motion along a fixed direction. `unit` = mm of surface movement per step of the answer."""
    unit = 1.0

    def __init__(self, direction):
        self.d = np.array(direction, float) / np.linalg.norm(direction)
        u = np.cross(self.d, np.eye(3)[np.argmin(np.abs(self.d))])
        u /= np.linalg.norm(u)
        self.M = np.column_stack([u, np.cross(self.d, u), self.d])

    def along(self, V):
        return np.broadcast_to(self.d, V.shape)

    def flat(self, tri, fid, tol, fixed):
        return tri @ self.M, fid

    def place(self, shape, t):
        from build123d import Pos
        return Pos(*(self.d * t)) * shape


def _wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


def _split(L, fid, tol):
    """Cut triangles, given as (height, x, y) corners, until their edges are straight in (radius, angle) too."""
    for _ in range(16):
        P = L[:, :, 1:]
        Q = P[:, [1, 2, 0]]
        m = (P + Q) / 2
        r0, r1, rm = (np.hypot(x[..., 0], x[..., 1]) for x in (P, Q, m))
        a0, a1, am = (np.arctan2(x[..., 1], x[..., 0]) for x in (P, Q, m))
        off = np.maximum(np.abs(rm - (r0 + r1) / 2), rm * np.abs(_wrap(am - a0 - _wrap(a1 - a0) / 2)))
        off[np.linalg.norm(P - Q, axis=2) < 10 * tol] = 0
        k, bad = off.argmax(1), off.max(1) > tol
        if not bad.any() or len(L) > 400_000:
            break
        i, k = np.nonzero(bad)[0], k[bad]
        A, B, C = L[i, k], L[i, (k + 1) % 3], L[i, (k + 2) % 3]
        M = (A + B) / 2
        L = np.concatenate([L[~bad], np.stack([A, M, C], 1), np.stack([M, B, C], 1)])
        fid = np.concatenate([fid[~bad], fid[i], fid[i]])
    return L, fid


class _Turn:
    """Turning about an axis. Angles are measured in mm along the circle of radius `r`, about where the parts
    can meet, so that tolerances keep their meaning."""

    def __init__(self, axis, about, sign, r):
        n = "xyz".index(axis)
        self.M = np.eye(3)[:, [n, (n + 1) % 3, (n + 2) % 3]]  # height, and two directions across the axis
        self.axis, self.c, self.sign, self.r = axis, np.array(about, float), sign, r

    def along(self, V):
        d = np.cross(self.M[:, 0] * self.sign, V - self.c)
        return d / (np.linalg.norm(d, axis=1, keepdims=True) + 1e-12)

    def flat(self, tri, fid, tol, fixed):
        L = (tri - self.c) @ self.M
        n = np.cross(L[:, 1] - L[:, 0], L[:, 2] - L[:, 0])
        keep = np.abs(n[:, 0]) < (1 - 1e-9) * np.linalg.norm(n, axis=1)  # a face square to the axis stops nothing
        L, fid = _split(L[keep], fid[keep], tol)
        h, r, a = L[..., 0], np.hypot(L[..., 1], L[..., 2]), np.arctan2(L[..., 2], L[..., 1])
        for k in range(3):  # a corner on the axis has no angle of its own
            on = r[:, k] < 1e-9
            a[on, k] = a[on, (k + 1) % 3]
        a[:, 1:] = a[:, :1] + _wrap(a[:, 1:] - a[:, :1])
        w = a * self.sign * self.r
        P = np.stack([h, r, w] if self.sign > 0 else [r, h, w], axis=2)
        if not fixed:
            return P, fid
        turns = [np.array([0, 0, k * 2 * math.pi * self.r]) for k in (-1, 0, 1)]
        return np.concatenate([P + t for t in turns]), np.concatenate([fid] * 3)

    def place(self, shape, t):
        from build123d import Pos, Rot
        deg = math.degrees(t / self.r) * self.sign
        return Pos(*self.c) * Rot(*(deg if k == self.axis else 0 for k in "xyz")) * Pos(*-self.c) * shape


def _search(way, a_mesh, b_mesh, start, limit, tol, inset, near=None):
    """Contacts of two meshes; with `near`, only around those places on the (u, v) plane."""
    V, T, F = b_mesh
    tb = way.flat(_inset(V, T, way.along(V), inset)[T], F, tol, False)
    ta = way.flat(a_mesh[0][a_mesh[1]], a_mesh[2], tol, True)
    if near is not None:
        def around(tri, fid):
            lo, hi = tri[:, :, :2].min(1), tri[:, :, :2].max(1)
            keep = np.zeros(len(tri), bool)
            for p in near:
                keep |= ((lo <= p + NEARBY) & (hi >= p - NEARBY)).all(1)
            return tri[keep], fid[keep]
        tb, ta = around(*tb), around(*ta)
    return contacts(*tb, *ta, start, limit, 2.5 * tol, BAND)


def overlap_volume(a, b):
    """Exact volume the two shapes share."""
    try:
        return float((a & b).volume)
    except Exception as e:  # noqa: BLE001 - surface, never hide: the caller shows the text
        raise RuntimeError(f"boolean intersection failed: {e}") from e


def _first_touch(way, a, b, limit, base, slow=False):
    """Move of b (in w units, mm) at which it first collides with a, or None within the limit.
    `base` = the volume they share at the start, if the caller already knows it. `slow`: the exact overlap of
    these parts is slow (threads), so it is only used to make sure that no earlier contact was missed; a
    contact that merely grazes then counts as one."""
    base = overlap_volume(a.shape, b.shape) if base is None else base
    hit = lambda w: overlap_volume(a.shape, way.place(b.shape, w)) > base + TOUCH  # noqa: E731

    def halve(lo, hi):
        while hi - lo > 0.0005:
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if hit(mid) else (mid, hi)
        return lo

    free, start, tol = 0.0, -np.inf, max(a.tol, b.tol)
    for _ in range(6):
        found = _search(way, a.coarse, b.coarse, start, limit, tol, 2.5 * tol)
        if not found:
            return halve(free, limit) if hit(limit) else None
        w, first = found[0][0], found[:8]
        again = _search(way, a.fine({f[2] for f in first}), b.fine({f[1] for f in first}),
                        start, min(limit, w + 2 * BAND), FINE, FINE / 5, near=[f[3] for f in first])
        # the slimmer part of the first search meets shallow faces (threads, tapers) too late, never too early
        if again and again[0][0] <= w + BAND:
            w = again[0][0]
        sure = (free + w) / 2 if slow else w - CHECK  # close to a contact the exact overlap is at its slowest
        if sure > free and hit(sure):
            return halve(free, sure)  # the meshes missed an earlier contact
        if w + CHECK > limit or slow or hit(w + CHECK):
            return w if w <= limit else None
        free = start = w + CHECK           # they only graze each other there: look further on
    return halve(free, limit) if hit(limit) else None


def travel(a, b, direction, limit=10.0, base=None, slow=False):
    """How far b can move along `direction` before it collides with a. None = free up to `limit`."""
    w = _first_touch(_Straight(direction), _part(a), _part(b), limit, base, slow)
    return None if w is None else round(w, 3) + 0.0


def turn(a, b, axis="z", about=(0, 0, 0), base=None, slow=False):
    """How far b can turn about an axis through `about` before it hits a, in degrees: {"+": ..., "-": ...}.
    "+" is counter-clockwise looking against the axis. None = all the way round."""
    a, b = _part(a), _part(b)
    base = overlap_volume(a.shape, b.shape) if base is None else base
    n = "xyz".index(axis)
    across = [(n + 1) % 3, (n + 2) % 3]
    r = min(np.linalg.norm(p.coarse[0][:, across] - np.array(about, float)[across], axis=1).max() for p in (a, b))
    out = {}
    for name, sign in (("+", 1), ("-", -1)):
        w = _first_touch(_Turn(axis, about, sign, r), a, b, 2 * math.pi * r, base, slow)
        out[name] = None if w is None else round(math.degrees(w / r), 3) + 0.0
    return out


# ------------------------------------------------------------------ closest distance
_AXES = np.array([v for v in itertools.product((-1, 0, 1), repeat=3) if v > (0, 0, 0)], float)
_AXES /= np.linalg.norm(_AXES, axis=1, keepdims=True)


def _spans(part, group=32):
    """Extent of small groups of triangles along 13 directions, grown by the mesh error: a tight, cheap outline.
    Also the face each group belongs to."""
    V, T, F = part.coarse
    s = (V @ _AXES.T)[T]
    order = np.lexsort((np.floor(s[:, 0, 0]), np.floor(s[:, 0, 4]), np.floor(s[:, 0, 12]), F))
    F, s = F[order], s[order]
    new = np.nonzero(np.r_[True, F[1:] != F[:-1]])[0]
    starts = np.unique(np.concatenate([np.arange(a, b, group) for a, b in zip(new, np.r_[new[1:], len(F)])]))
    return (np.minimum.reduceat(s.min(1), starts) - part.tol, np.maximum.reduceat(s.max(1), starts) + part.tol, F[starts])


def min_gap(a, b, budget_s=20.0):
    """(distance, closest point on a, closest point on b, sure) between two parts that do not overlap. `sure` is
    False if time ran out before every pair of faces that might be closer was measured."""
    a, b = _part(a), _part(b)
    (alo, ahi, af), (blo, bhi, bf) = _spans(a), _spans(b)
    bound = np.full((len(a.faces), len(b.faces)), np.inf)  # never above the true distance of two faces
    for s in range(0, len(alo), 128):
        rows = slice(s, s + 128)
        d = np.maximum(blo[None] - ahi[rows, None], alo[rows, None] - bhi[None]).max(2)
        np.minimum.at(bound, (af[rows][:, None], bf[None]), d)
    # among pairs that may touch, try the ones whose corners are closest first
    pick = lambda p: [p.coarse[0][np.unique(p.coarse[1][p.coarse[2] == i])][:400:7] for i in range(len(p.faces))]  # noqa: E731
    pa, pb = pick(a), pick(b)
    order = np.argsort(bound, axis=None)
    first = []
    for o in order[:400]:
        i, j = np.unravel_index(o, bound.shape)
        d = np.linalg.norm(pa[i][:, None] - pb[j][None], axis=2).min() if len(pa[i]) and len(pb[j]) else np.inf
        first.append((d, o))
    order = [o for _, o in sorted(first)] + list(order[400:])
    best, end, sure = (math.inf, None, None), time.process_time() + budget_s, True
    for n, o in enumerate(order):
        i, j = np.unravel_index(o, bound.shape)
        if bound[i, j] >= best[0]:
            if n >= 400:
                break
            continue
        if time.process_time() > end and math.isfinite(best[0]):
            sure = False
            break
        d, p, q = a.faces[i].distance_to_with_closest_points(b.faces[j])
        if d < best[0]:
            best = (d, p, q)
        if best[0] <= 0:
            break
    d, p, q = best
    return round(d, 4) + 0.0, [round(c, 3) + 0.0 for c in (p.X, p.Y, p.Z)], [round(c, 3) + 0.0 for c in (q.X, q.Y, q.Z)], sure
