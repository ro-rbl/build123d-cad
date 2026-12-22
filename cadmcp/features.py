"""Round features of a part: holes, shafts and rounded corners, with what belongs together kept together.

  - a hole whose wall is several faces (many programs export a cylinder as two halves) is one hole
  - through holes and blind holes are told apart
  - a counterbore or countersink belongs to its hole
"""
import math

import numpy as np


class _Round:
    """One cylinder or cone face: its axis, and the radius at both ends."""

    def __init__(self, face):
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        s = BRepAdaptor_Surface(face.wrapped)
        self.cone = face.geom_type.name == "CONE"
        g = s.Cone() if self.cone else s.Cylinder()
        d, o = g.Axis().Direction(), g.Axis().Location()
        a, o = np.array([d.X(), d.Y(), d.Z()]), np.array([o.X(), o.Y(), o.Z()])
        self.angle = g.SemiAngle() if self.cone else 0.0
        r = g.RefRadius() if self.cone else g.Radius()
        v = np.array([s.FirstVParameter(), s.LastVParameter()])
        ends, radii = o @ a + v * math.cos(self.angle), r + v * math.sin(self.angle)
        first = a[np.argmax(np.abs(a) > 1e-9)]
        if first < 0:  # one direction per axis, whichever way the face was made
            a, ends = -a, -ends
        k = np.argsort(ends)
        self.axis, self.ends, self.radii = a + 0.0, ends[k], np.abs(radii[k])
        self.foot = o - (o @ a) * a  # where the axis passes closest to the origin
        self.round = s.LastUParameter() - s.FirstUParameter()
        p = face.position_at(0.5, 0.5)
        n, p = face.normal_at(p), np.array([p.X, p.Y, p.Z])
        self.hollow = bool(np.array([n.X, n.Y, n.Z]) @ (p - self.foot - (p @ a) * a) < 0)

    def key(self):
        return (self.cone, self.hollow, round(float(self.radii[0]), 3), round(self.angle, 4),
                *np.round(self.axis, 4), *(np.round(self.foot, 3) + 0.0))

    def at(self, s):
        return self.foot + s * self.axis


def _whole(faces):
    """Split faces on one axis into complete rounds (joined from their pieces) and left-over arcs."""
    done, arcs, group = [], [], []

    def close():
        if not group:
            return
        lo, hi = min(f.ends[0] for f in group), max(f.ends[1] for f in group)
        filled = sum(f.round * (f.ends[1] - f.ends[0]) for f in group) / (2 * math.pi * max(hi - lo, 1e-12))
        if filled > 0.999 or any(f.round > 2 * math.pi - 1e-3 for f in group):
            one = min(group, key=lambda f: f.ends[0])
            one.radii = np.array([min(group, key=lambda f: f.ends[0]).radii[0], max(group, key=lambda f: f.ends[1]).radii[1]])
            one.ends, one.round = np.array([lo, hi]), 2 * math.pi
            done.append(one)
        else:
            arcs.extend(group)
        group.clear()

    for f in sorted(faces, key=lambda f: (f.ends[0], f.ends[1])):
        if group and f.ends[0] > max(g.ends[1] for g in group) - 1e-4:
            close()
        group.append(f)
    close()
    return done, arcs


def cylinders(shape):
    """Holes, shafts and rounded corners, equal ones grouped, every position kept."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_State
    by_axis = {}
    for f in shape.faces():
        if f.geom_type.name in ("CYLINDER", "CONE"):
            r = _Round(f)
            by_axis.setdefault(r.key(), []).append(r)
    rounds, arcs = [], []
    for faces in by_axis.values():
        whole, rest = _whole(faces)
        rounds += whole
        arcs += rest
    solid = BRepClass3d_SolidClassifier(shape.wrapped)

    def filled(p):
        solid.Perform(gp_Pnt(*map(float, p)), 1e-6)
        return solid.State() == TopAbs_State.TopAbs_IN

    same = lambda a, b: abs(a.axis @ b.axis) > 1 - 1e-6 and np.linalg.norm(a.foot - b.foot) < 1e-3  # noqa: E731
    holes = [r for r in rounds if r.hollow and not r.cone]
    cones = [r for r in rounds if r.hollow and r.cone]

    def floor(h, end):
        """Is there material across this end of a hole, just inside its wall?"""
        out = -1 if end == 0 else 1
        for c in cones:  # a drill's pointed tip
            if same(h, c) and abs(c.ends[1 - end] - h.ends[end]) < 1e-3 and c.radii[end] < 0.05 * h.radii[0]:
                return True
        u = np.cross(h.axis, np.eye(3)[np.argmin(np.abs(h.axis))])
        u /= np.linalg.norm(u)
        w, r = np.cross(h.axis, u), 0.9 * h.radii[0]
        c = h.at(h.ends[end] + out * max(0.02, 0.01 * r))
        return sum(filled(c + r * (math.cos(t) * u + math.sin(t) * w)) for t in np.arange(8) * math.pi / 4) >= 4

    out, absorbed = [], set()
    for h in holes:
        h.closed = [floor(h, 0), floor(h, 1)]
        h.extra = {}
    for h in holes:
        for end in (0, 1):
            for c in cones:  # widens from exactly the hole's end
                if same(h, c) and abs(c.ends[1 - end] - h.ends[end]) < 1e-3 and abs(c.radii[1 - end] - h.radii[0]) < 1e-3 \
                        and c.radii[end] > h.radii[0]:
                    h.extra["countersink"] = {"diameter": round(2 * float(c.radii[end]), 3) + 0.0,
                                              "angle": round(math.degrees(2 * abs(c.angle)), 1)}
            for b in holes:  # a wider hole whose floor is this hole's mouth
                if b is not h and same(h, b) and h.radii[0] < b.radii[0] <= 3 * h.radii[0] and b.closed[1 - end] \
                        and abs(b.ends[1 - end] - h.ends[end]) < 1e-3:
                    h.extra["counterbore"] = {"diameter": round(2 * float(b.radii[0]), 3) + 0.0,
                                              "depth": round(float(b.ends[1] - b.ends[0]), 2) + 0.0}
                    absorbed.add(id(b))

    groups = {}
    for r in rounds + arcs:
        if r.cone or id(r) in absorbed:
            continue
        full = r.round > 2 * math.pi - 1e-3
        item = {"type": ("hole" if r.hollow else "boss/shaft") if full else ("fillet_concave" if r.hollow else "fillet_convex"),
                "axis": [round(float(x), 3) + 0.0 for x in r.axis]}
        if full:
            item |= {"diameter": round(2 * float(r.radii[0]), 3), "length": round(float(r.ends[1] - r.ends[0]), 2),
                     "through": r.hollow and not any(r.closed)} | (r.extra if r.hollow else {})
        else:
            item["radius"] = round(float(r.radii[0]), 3)
        length = round(float(r.ends[1] - r.ends[0]), 2)
        g = groups.setdefault((repr(item), length), item | {"count": 0, "at": []})
        g["count"] += 1
        g["at"].append([round(float(x), 2) + 0.0 for x in r.at(r.ends.mean())])
    return sorted(groups.values(), key=lambda g: (g["type"], -g["count"]))
