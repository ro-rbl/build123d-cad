CABLE, WALL, SLOT, DEEP = 6.0, 2.0, 4.5, 8.0
FOOT_L, FOOT_T, HOLE, HOLE_X = 26.0, 2.0, 3.4, 8.0
R = CABLE / 2 + WALL
RING_X, RING_Z = -FOOT_L / 2 + R, R          # the ring's lowest wall is the foot itself
low = (Align.CENTER, Align.CENTER, Align.MIN)
along_y = Pos(RING_X, 0, RING_Z) * Rot(90, 0, 0)
part = Box(FOOT_L, DEEP, FOOT_T, align=low) + along_y * Cylinder(R, DEEP) - along_y * Cylinder(CABLE / 2, DEEP)
part -= Pos(RING_X, 0, RING_Z) * Box(SLOT, DEEP, 3 * R, align=low)
part -= Pos(HOLE_X, 0, 0) * Cylinder(HOLE / 2, FOOT_T, align=low)
result = part
