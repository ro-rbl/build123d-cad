SIZE, T, BORE = 40.0, 3.0, 37.0
PITCH, HOLE = 32.0, 3.4
plate = Box(SIZE, SIZE, T) - Cylinder(BORE / 2, T)
for x in (-1, 1):
    for y in (-1, 1):
        plate -= Pos(x * PITCH / 2, y * PITCH / 2, 0) * Cylinder(HOLE / 2, T)
result = plate
