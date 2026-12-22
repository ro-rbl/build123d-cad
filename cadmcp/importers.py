"""Read-only loading of outside CAD files (STEP, BREP, STL) into build123d shapes.

Nothing in an imported file is ever executed: STEP/BREP are parsed by OpenCascade's readers,
STL is parsed here as plain triangles and sewn into a solid.
"""
import struct
from pathlib import Path

KINDS = {".step": "step", ".stp": "step", ".brep": "brep", ".brp": "brep", ".stl": "stl"}
MAX_BYTES = 200 * 1024 * 1024
MAX_STL_TRIANGLES = 300_000


def kind_of(path: Path) -> str:
    k = KINDS.get(path.suffix.lower())
    if not k:
        raise ValueError(f"unsupported file type {path.suffix!r}: use .step/.stp, .brep or .stl")
    return k


def sniff(path: Path, kind: str) -> str | None:
    """Return an error if the bytes do not look like the claimed format, else None."""
    head = path.open("rb").read(512)
    if kind == "step":
        return None if b"ISO-10303-21" in head else "not a STEP file (no ISO-10303-21 header)"
    if kind == "brep":
        return None if (b"CASCADE Topology" in head or b"DBRep_DrawableShape" in head) \
            else "not an OpenCascade BREP file"
    size = path.stat().st_size
    if size >= 84:
        n = struct.unpack("<I", path.open("rb").read(84)[80:84])[0]
        if size == 84 + 50 * n:
            return None
    if head.lstrip().lower().startswith(b"solid") and b"facet" in path.open("rb").read(4096).lower():
        return None
    return "not a valid STL file (neither binary STL nor ASCII 'solid ... facet')"


def _stl_triangles(path: Path):
    b = path.read_bytes()
    if len(b) >= 84:
        n = struct.unpack("<I", b[80:84])[0]
        if len(b) == 84 + 50 * n:
            for i in range(n):
                v = struct.unpack("<12f", b[84 + 50 * i: 84 + 50 * i + 48])[3:]
                yield v[0:3], v[3:6], v[6:9]
            return
    pts = []
    for line in b.decode("ascii", "replace").splitlines():
        t = line.split()
        if t[:1] == ["vertex"]:
            pts.append(tuple(float(x) for x in t[1:4]))
            if len(pts) == 3:
                yield tuple(pts)
                pts = []


def load_stl(path: Path, tol=1e-4):
    """Sew an STL's triangles into a solid (or a shell if the mesh is not closed)."""
    from build123d import Shell, Solid
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon,
                                    BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing)
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    sew = BRepBuilderAPI_Sewing(tol)
    n = 0
    for a, b, c in _stl_triangles(path):
        n += 1
        if n > MAX_STL_TRIANGLES:
            raise ValueError(f"STL has more than {MAX_STL_TRIANGLES} triangles; decimate it first")
        poly = BRepBuilderAPI_MakePolygon(gp_Pnt(*a), gp_Pnt(*b), gp_Pnt(*c), True)
        if not poly.IsDone():
            continue  # degenerate triangle
        f = BRepBuilderAPI_MakeFace(poly.Wire(), True)
        if f.IsDone():
            sew.Add(f.Face())
    if n == 0:
        raise ValueError("STL contains no triangles")
    sew.Perform()
    shells = []
    ex = TopExp_Explorer(sew.SewedShape(), TopAbs_SHELL)
    while ex.More():
        shells.append(TopoDS.Shell(ex.Current()))
        ex.Next()
    if not shells:
        raise ValueError("STL could not be sewn into a shell")
    ms = BRepBuilderAPI_MakeSolid()
    for s in shells:
        ms.Add(s)
    solid = Solid(ms.Solid())
    if solid.is_valid and solid.volume > 0:
        return solid
    if solid.is_valid and solid.volume < 0:  # inward-facing normals
        return Solid(ms.Solid().Reversed())
    return Shell(shells[0])  # open mesh: usable for gap/render, not for volume


def load_file(path: Path):
    from build123d import import_brep, import_step
    kind = kind_of(path)
    if kind == "stl":
        return load_stl(path)
    shape = import_step(str(path)) if kind == "step" else import_brep(str(path))
    if shape is None or not (shape.faces() or shape.edges()):
        raise ValueError(f"no readable geometry in this {kind.upper()} file: it is empty or corrupt")
    return shape


def place(shape, scale=1.0, rotate=(0, 0, 0), move=(0, 0, 0)):
    """Scale about the origin, rotate (degrees about X then Y then Z), then translate."""
    from build123d import Pos, Rot
    if scale != 1.0:
        shape = shape.scale(scale)
    if any(rotate):
        shape = Rot(*rotate) * shape
    if any(move):
        shape = Pos(*move) * shape
    return shape
