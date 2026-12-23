L, W, H = 58.0, 34.0, 12.0
SEAT, SEAT_DEPTH, SHAFT = 22.1, 7.0, 12.0
HOLE, HEAD, HEAD_DEPTH, PITCH = 4.5, 8.0, 4.0, 40.0
low, high = (Align.CENTER, Align.CENTER, Align.MIN), (Align.CENTER, Align.CENTER, Align.MAX)
part = Box(L, W, H, align=low) - Cylinder(SHAFT / 2, H, align=low) - Pos(0, 0, H) * Cylinder(SEAT / 2, SEAT_DEPTH, align=high)
for x in (-PITCH / 2, PITCH / 2):
    part -= Pos(x, 0, 0) * Cylinder(HOLE / 2, H, align=low)
    part -= Pos(x, 0, H) * Cylinder(HEAD / 2, HEAD_DEPTH, align=high)
result = part
