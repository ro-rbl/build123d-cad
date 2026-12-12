"""End-to-end test: launch server.py over stdio with a real MCP client and assert on replies."""
import asyncio
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters

HERE = Path(__file__).resolve().parent
PLATE = """
L, W, T = 60, 40, 5
with BuildPart() as part:
    Box(L, W, T)
    fillet(part.edges().filter_by(Axis.Z), radius=4)
    with Locations((0, 0, T / 2)):
        Cylinder(8, 10, align=(Align.CENTER, Align.CENTER, Align.MIN))
    with GridLocations(L - 12, W - 12, 2, 2):
        Hole(1.7)
result = part.part
"""
BIG_FILLET = """
with BuildPart() as p:
    Box(10, 10, 2)
    fillet(p.edges().filter_by(Axis.Z), radius=8)
result = p.part
"""
TYPO = """
with BuildPart() as p:
    Box(10, 10, 2)
    Cylindr(2, 5)
result = p.part
"""
FLOATING = """
with BuildPart() as p:
    Box(10, 10, 10)
    with Locations((30, 0, 0)):
        Box(5, 5, 5)
result = p.part
"""
BRACKET = """
with BuildPart() as p:
    with BuildSketch(Plane.XZ):
        with BuildLine():
            Polyline((0, 0), (40, 0), (40, 4), (4, 4), (4, 30), (0, 30), close=True)
        make_face()
    extrude(amount=20)
    fillet(p.edges().filter_by(Axis.Y).filter_by_position(Axis.X, 3.9, 4.1).filter_by_position(Axis.Z, 3.9, 4.1), radius=3)
result = p.part
"""
LOOP = "while True: pass"

failures = []


def check(cond, label, text=""):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        failures.append(label)
        print("   got:", text[:800])


def txt(res):
    return "\n".join(getattr(c, "text", f"<{c.type}>") for c in res.content)


async def main():
    params = StdioServerParameters(command=sys.executable, args=[str(HERE / "server.py")],
                                   env={"CAD_MODELS_DIR": str(HERE.parent / "cad_models_test")})
    async with Client(params) as c:
        tools = sorted(t.name for t in (await c.list_tools()).tools)
        check(tools == ["build", "get_source", "inspect", "list_models", "render_views"], f"tools {tools}")

        r = txt(await c.call_tool("build", {"name": "plate", "code": PLATE}))
        print(r)
        check("OK 'plate'" in r and "solids=1" in r, "plate builds", r)
        check("bbox 60.0 x 40.0 x 15.0" in r, "plate bbox", r)
        check("4x hole" in r and "D3.4" in r, "4 holes D3.4 found", r)
        check("[-24.0, -14.0, 0.0]" in r and "[24.0, 14.0, 0.0]" in r, "hole positions on axis (+-24, +-14)", r)
        check("4x fillet_convex" in r and "R4.0" in r, "4 convex R4 fillets", r)

        r = txt(await c.call_tool("build", {"name": "bigfillet", "code": BIG_FILLET}))
        print(r)
        check("BUILD FAILED" in r and "Hint:" in r and "line 4" in r, "too-big fillet fails with hint + line", r)

        r = txt(await c.call_tool("build", {"name": "typo", "code": TYPO}))
        print(r)
        check("NameError" in r and "line 4" in r and ">>" in r, "typo reports NameError at line 4 with context", r)

        r = txt(await c.call_tool("build", {"name": "floating", "code": FLOATING}))
        print(r)
        check("2 separate solids" in r, "floating body warning", r)

        r = txt(await c.call_tool("build", {"name": "bracket", "code": BRACKET}))
        print(r)
        check("OK 'bracket'" in r and "fillet_concave" in r and "R3.0" in r, "bracket inside fillet = concave R3", r)

        r = txt(await c.call_tool("build", {"name": "loop", "code": LOOP, "timeout_s": 5}))
        check("Timed out after 5s" in r, "infinite loop times out", r)

        r = txt(await c.call_tool("build", {"name": "../evil", "code": PLATE}))
        check("Invalid model name" in r and "name must be" in r, "path-traversal name rejected with reason", r)

        res = await c.call_tool("render_views", {"name": "bracket", "size_px": 400})
        kinds = [x.type for x in res.content]
        check("image" in kinds, f"render returns image content {kinds}", txt(res))

        r = txt(await c.call_tool("inspect", {"name": "plate"}))
        check("4x hole" in r, "inspect returns cached report", r)
        r = txt(await c.call_tool("list_models", {}))
        print(r)
        check("plate: built" in r and "typo: not built" in r, "list_models statuses", r)

    print(f"\n{'ALL PASSED' if not failures else 'FAILURES: ' + str(failures)}")
    sys.exit(1 if failures else 0)


asyncio.run(main())
