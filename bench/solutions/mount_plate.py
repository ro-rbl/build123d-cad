L, W, T, R = 80.0, 50.0, 4.0, 5.0
HOLE, INSET = 4.5, 8.0
plate = extrude(RectangleRounded(L, W, R), T)
for x in (-1, 1):
    for y in (-1, 1):
        plate -= Pos(x * (L / 2 - INSET), y * (W / 2 - INSET), T / 2) * Cylinder(HOLE / 2, T)
result = plate
