"""Will it print without supports? Overhangs, bridges and parts that start in mid-air, for one way up, and
which of the six ways up needs the least support.

Angles are measured from vertical: 0 is a wall, 45 is the usual limit, 90 is a flat ceiling. Steep triangles
that touch each other form a region. Where the edge of a region has material going down from it, the region is
held there; between two held sides it is a bridge, with only one it is an overhang.
"""
import math

import numpy as np

UPS = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}
BED = 0.05  # this close to the lowest point counts as lying on the bed


class _Mesh:
    def __init__(self, shape):
        from motion import mesh
        V, T, _ = mesh(list(enumerate(shape.faces())), 0.02, 0.05, whole=shape)
        first, corner = np.unique(np.round(V, 4), axis=0, return_index=True, return_inverse=True)[1:]
        self.V, T = V[first], corner.ravel()[T]
        T = T[(T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 2] != T[:, 0])]
        n = np.cross(self.V[T[:, 1]] - self.V[T[:, 0]], self.V[T[:, 2]] - self.V[T[:, 0]])
        size = np.linalg.norm(n, axis=1)
        keep = size > 1e-10
        self.T, self.n, self.area = T[keep], n[keep] / size[keep, None], size[keep] / 2
        # the two triangles at every edge
        e = np.sort(np.stack([self.T, np.roll(self.T, -1, axis=1)], axis=2).reshape(-1, 2), axis=1)
        owner = np.repeat(np.arange(len(self.T)), 3)
        order = np.lexsort((e[:, 1], e[:, 0]))
        e, owner = e[order], owner[order]
        pair = np.nonzero((e[1:] == e[:-1]).all(1))[0]
        self.edges, self.sides = e[pair], np.stack([owner[pair], owner[pair + 1]], axis=1)


def _connected(n, pairs):
    """Label 0..n-1 so that both ends of every pair get the same label."""
    label = np.arange(n)
    while len(pairs):
        low = np.minimum(label[pairs[:, 0]], label[pairs[:, 1]])
        new = label.copy()
        np.minimum.at(new, pairs[:, 0], low)
        np.minimum.at(new, pairs[:, 1], low)
        new = new[new]
        if (new == label).all():
            break
        label = new
    return label


def _to_segments(p, a, b):
    """Distance from every point to the nearest of the segments a-b, in the plane."""
    d = b - a
    t = np.clip(((p[:, None] - a) * d).sum(2) / ((d * d).sum(1) + 1e-18), 0, 1)
    return np.linalg.norm(p[:, None] - a - t[..., None] * d, axis=2).min(1)


def _spans(p, a, b, held, ways=16):
    """For every point the shortest straight line through it from held edge to held edge (inf if none)."""
    best = np.full(len(p), np.inf)
    for k in range(ways):
        w = np.array([math.cos(math.pi * k / ways), math.sin(math.pi * k / ways)])
        side = lambda q: q[..., 0] * -w[1] + q[..., 1] * w[0]  # noqa: E731,B023 - used at once
        pa, pb, pp = side(a), side(b), side(p)[:, None]
        cross = (pa <= pp) != (pb <= pp)
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (pp - pa) / (pb - pa)
            along = (a @ w) + t * ((b - a) @ w) - (p @ w)[:, None]
        ahead, behind = np.where(cross & (along > 0), along, np.inf), np.where(cross & (along <= 0), -along, np.inf)
        i, j = ahead.argmin(1), behind.argmin(1)
        rows = np.arange(len(p))
        both = np.isfinite(ahead[rows, i]) & np.isfinite(behind[rows, j]) & held[i] & held[j]
        best = np.where(both, np.minimum(best, ahead[rows, i] + behind[rows, j]), best)
    return best


def _regions(m, up, max_overhang):
    """Steep areas of the part for one way up, and the area that lies on the bed."""
    from walls import _samples
    u = np.array(UPS[up], float)
    e1 = np.roll(np.abs(u), 1)
    flat = np.column_stack([e1, np.cross(u, e1)])
    h = m.V @ u
    bed = h.min()
    angle = np.degrees(np.arcsin(np.clip(-(m.n @ u), -1, 1)))
    lying = h[m.T].max(1) < bed + BED
    steep = (angle > max_overhang + 0.5) & ~lying
    contact = float(m.area[lying & (angle > 85)].sum())
    label = _connected(len(m.T), m.sides[steep[m.sides].all(1)])
    out = []
    rim = steep[m.sides].sum(1) == 1  # edges between a steep triangle and one that is not
    edges, sides = m.edges[rim], m.sides[rim]
    inner = np.where(steep[sides[:, 0]], sides[:, 0], sides[:, 1])
    outer = np.where(steep[sides[:, 0]], sides[:, 1], sides[:, 0])
    a3, b3 = m.V[edges[:, 0]], m.V[edges[:, 1]]
    # which way the neighbour goes from the edge: down means it holds the region there
    third = m.T[outer].sum(1) - edges.sum(1)
    along = (b3 - a3) / (np.linalg.norm(b3 - a3, axis=1, keepdims=True) + 1e-18)
    into = m.V[third] - a3
    into -= (into * along).sum(1, keepdims=True) * along
    into /= np.linalg.norm(into, axis=1, keepdims=True) + 1e-18
    held = (into @ u < -0.05) | ((h[edges[:, 0]] < bed + BED) & (h[edges[:, 1]] < bed + BED))
    for g in np.unique(label[steep]):
        rows = np.nonzero(steep & (label == g))[0]
        area = float(m.area[rows].sum())
        if area < 0.05:
            continue
        mine = label[inner] == g
        a, b, hold = a3[mine] @ flat, b3[mine] @ flat, held[mine]
        corners = m.V[m.T[rows]]
        low = float((corners @ u).min() - bed)
        middle = (corners.mean(1) * m.area[rows, None]).sum(0) / area
        r = {"kind": "floating", "angle": round(float(angle[rows].max()), 1), "area": round(area, 1), "height": round(low, 2),
             "at": [round(float(c), 1) + 0.0 for c in middle],
             "shadow": float((m.area[rows] * -(m.n[rows] @ u)).sum())}
        if hold.any():
            pts = _samples(corners, np.zeros(len(rows), int), 400)[0] @ flat
            span = _spans(pts, a, b, hold)
            loose = ~np.isfinite(span)
            if loose.mean() < 0.05:
                r |= {"kind": "bridge", "span": round(float(span[~loose].max()), 2)}
            else:
                ends = np.concatenate([pts[loose], a[~hold], b[~hold]])
                r |= {"kind": "overhang", "reach": round(float(_to_segments(ends, a[hold], b[hold]).max()), 2)}
        elif low < BED:  # rests on a point or a line, like a ball
            foot = corners.reshape(-1, 3)[(corners.reshape(-1, 3) @ u).argmin()] @ flat
            far = np.linalg.norm(corners.reshape(-1, 3) @ flat - foot, axis=1).max()
            r |= {"kind": "overhang", "reach": round(float(far), 2)}
        out.append(r)
    return out, contact, float(h.max() - bed)


def printability(shape, up="+z", max_overhang=45.0, max_bridge=10.0, nozzle=0.4):
    """Judge one way up in full, and the other five by how much support they would need."""
    m = _Mesh(shape)

    def bad(r):
        return r["kind"] == "floating" or (r["reach"] > 1.25 * nozzle if r["kind"] == "overhang" else r["span"] > max_bridge)

    best, mine = [], None
    for way in UPS:
        regions, contact, tall = _regions(m, way, max_overhang)
        need = sum(r["shadow"] for r in regions if bad(r))
        best.append({"up": way, "support_mm2": round(need, 1) + 0.0, "bed_contact_mm2": round(contact, 1), "height_mm": round(tall, 2)})
        if way == up:
            mine = regions, contact
    best.sort(key=lambda b: (b["support_mm2"] > 0.5, round(b["support_mm2"]), -b["bed_contact_mm2"]))
    regions, contact = mine
    for r in regions:
        r["needs_support"] = bool(bad(r))
        r["shadow"] = round(r["shadow"], 1)
    regions.sort(key=lambda r: (not r["needs_support"], -r["area"]))
    notes = []
    if contact < 10:
        notes.append(f"only {contact:.1f} mm2 lies on the bed: it will need a brim or a flat to stand on")
    return {"up": up, "needs_support": any(r["needs_support"] for r in regions), "bed_contact_mm2": round(contact, 1),
            "regions": regions, "best": best, "notes": notes,
            "limits": {"max_overhang_deg": max_overhang, "max_bridge_mm": max_bridge, "nozzle_mm": nozzle}}
