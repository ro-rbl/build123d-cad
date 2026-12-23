OD, H = 24.0, 14.0
FLATS, DEPTH = 8.2, 10.0
GROOVES, GROOVE_R = 12, 1.5
low = (Align.CENTER, Align.CENTER, Align.MIN)
part = Cylinder(OD / 2, H, align=low) - extrude(RegularPolygon(FLATS / 2, 6, major_radius=False), DEPTH)
for i in range(GROOVES):
    part -= Rot(0, 0, (i + 0.5) * 360 / GROOVES) * Pos(OD / 2 + 0.5, 0, 0) * Cylinder(GROOVE_R, H, align=low)
result = part
