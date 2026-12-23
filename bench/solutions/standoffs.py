L, W, T = 60.0, 40.0, 3.0
PX, PY = 50.0, 30.0
OD, H = 6.0, 6.0
PILOT, DEPTH = 2.1, 5.0      # M2.5 cutting its own thread: 80 to 90 % of 2.5
low, high = (Align.CENTER, Align.CENTER, Align.MIN), (Align.CENTER, Align.CENTER, Align.MAX)
part = Box(L, W, T, align=low)
spots = [(x * PX / 2, y * PY / 2) for x in (-1, 1) for y in (-1, 1)]
for x, y in spots:
    part += Pos(x, y, T) * Cylinder(OD / 2, H, align=low)
for x, y in spots:
    part -= Pos(x, y, T + H) * Cylinder(PILOT / 2, DEPTH, align=high)
result = part
