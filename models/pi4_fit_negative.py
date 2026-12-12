# Fit check: base + lid + Pi 4 proxy. All checks are asserts (print() output is discarded
# by the worker, so a failed assert is the only way a number reaches the agent).
import copy

SRC_DIR = "/Users/ro/build123d-cad/cad_models"
CLR = 0.35                 # stated clearance under test
EPS = 0.01                # bracket half-width: CLR-EPS must be free, CLR+EPS must collide
VOL_TOL = 1e-4            # mm3: anything below counts as "no overlap" (touching faces)
SWEEP = 40.0              # vertical sweep length for insertion checks
# Connector bodies (drawing centres and Z heights; widths/overhang pixel-estimated)
# (name, x0, x1, y0, y1, height above PCB top)
CONNECTORS = [
    ("usbc",  11.2 - 4.5, 11.2 + 4.5, -0.5, 7.0, 3.2),
    ("hdmi0", 26.0 - 3.5, 26.0 + 3.5, -1.0, 7.0, 3.0),
    ("hdmi1", 39.5 - 3.5, 39.5 + 3.5, -1.0, 7.0, 3.0),
    ("audio", 54.0 - 3.5, 54.0 + 3.5, -2.8, 12.0, 6.0),
    ("usb2",  70.0, 85.0 + 2.3, 9.0 - 6.65, 9.0 + 6.65, 16.0),
    ("usb3",  70.0, 85.0 + 2.3, 27.0 - 6.65, 27.0 + 6.65, 16.0),
    ("eth",   66.7, 85.0 + 2.6, 45.75 - 7.65, 45.75 + 7.65, 13.5),
]


errors = []


def load(name):
    g = {}
    exec("from build123d import *", g)
    exec(open(f"{SRC_DIR}/{name}/model.py").read(), g)
    return g


def ov(a, b, what=""):
    """Intersection volume. A boolean failure is an ERROR, never 'no overlap'."""
    try:
        return (a & b).volume
    except Exception as e:  # noqa: BLE001
        errors.append(f"boolean failed ({what}): {type(e).__name__}: {e}")
        return float("nan")


def box(x0, x1, y0, y1, z0, z1):
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


gb = load("pi4_base")
base = gb["result"]
lid = load("pi4_lid")["result"]
# board geometry taken from the base model, so the check follows its parameters
BOARD_L, BOARD_W, BOARD_R, PCB_T = gb["BOARD_L"], gb["BOARD_W"], gb["BOARD_R"], gb["PCB_T"]
Z_PCB_BOT, Z_PCB_TOP = gb["Z_PCB_BOT"], gb["Z_PCB_TOP"]
HOLES, BOARD_HOLE_D = gb["HOLES"], gb["BOARD_HOLE_D"]

# 1. seated: no interference
v = ov(base, lid)
if v > VOL_TOL:
    errors.append(f"seated lid/base overlap {v:.4f} mm3")

# 2. lid-to-base clearance bracket in 5 directions (down, +-x, +-y)
for d in [(0, 0, -1), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0)]:
    free = ov(base, Pos(*[c * (CLR - EPS) for c in d]) * lid)
    hit = ov(base, Pos(*[c * (CLR + EPS) for c in d]) * lid)
    if free > VOL_TOL:
        errors.append(f"lid moved {CLR-EPS} along {d} already overlaps ({free:.4f} mm3): gap < {CLR}")
    if hit <= VOL_TOL:
        errors.append(f"lid moved {CLR+EPS} along {d} still free: gap > {CLR}")

# 3. board: PCB with holes + connector bodies
pcb = Pos(BOARD_L / 2, BOARD_W / 2, Z_PCB_BOT) * extrude(RectangleRounded(BOARD_L, BOARD_W, BOARD_R), PCB_T)
for x, y in HOLES:
    pcb -= Pos(x, y, Z_PCB_BOT) * Cylinder(BOARD_HOLE_D / 2, PCB_T, align=(Align.CENTER, Align.CENTER, Align.MIN))
for nm, x0, x1, y0, y1, h in [("pcb", 0, 0, 0, 0, 0)] + CONNECTORS:
    part = pcb if nm == "pcb" else box(x0, x1, y0, y1, Z_PCB_TOP, Z_PCB_TOP + h)
    for other, oname in [(base, "base"), (lid, "lid")]:
        v = ov(part, other)
        if v > VOL_TOL:
            errors.append(f"{nm} overlaps {oname} when seated: {v:.4f} mm3")
    if nm != "pcb":
        # board drops into base from above; lid drops over board from above
        up = box(x0, x1, y0, y1, Z_PCB_TOP, Z_PCB_TOP + h + SWEEP)
        dn = box(x0, x1, y0, y1, Z_PCB_TOP - SWEEP, Z_PCB_TOP + h)
        if ov(up, base) > VOL_TOL:
            errors.append(f"{nm}: board cannot be lowered into base ({ov(up, base):.3f} mm3)")
        if ov(dn, lid) > VOL_TOL:
            errors.append(f"{nm}: lid cannot be lowered over it ({ov(dn, lid):.3f} mm3)")

# board-to-enclosure clearance bracket (horizontal)
enc = base + lid
for d in [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0)]:
    free = ov(enc, Pos(*[c * (CLR - EPS) for c in d]) * pcb)
    hit = ov(enc, Pos(*[c * (CLR + EPS) for c in d]) * pcb)
    if free > VOL_TOL or hit <= VOL_TOL:
        errors.append(f"board clearance along {d}: free@{CLR-EPS}={free:.4f} hit@{CLR+EPS}={hit:.4f}")

assert not errors, "FIT FAIL:\n" + "\n".join(errors)
result = Compound([base, lid])
