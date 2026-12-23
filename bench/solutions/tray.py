L, W, H = 100.0, 60.0, 20.0
WALL, FLOOR = 2.0, 1.6
low = (Align.CENTER, Align.CENTER, Align.MIN)
result = Box(L, W, H, align=low) - Pos(0, 0, FLOOR) * Box(L - 2 * WALL, W - 2 * WALL, H, align=low)
