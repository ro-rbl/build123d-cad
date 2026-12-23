L, W, H = 60.0, 40.0, 25.0
WALL, PLAY = 2.0, 0.25
LID, SKIRT, SKIRT_H = 2.0, 1.6, 4.0
low, high = (Align.CENTER, Align.CENTER, Align.MIN), (Align.CENTER, Align.CENTER, Align.MAX)
inner = lambda less, h: Box(L - 2 * WALL - 2 * less, W - 2 * WALL - 2 * less, h, align=high)
box = Box(L, W, H, align=low) - Pos(0, 0, H) * inner(0, H - WALL)
lid = Pos(0, 0, H) * (Box(L, W, LID, align=low) + inner(PLAY, SKIRT_H) - inner(PLAY + SKIRT, SKIRT_H))
result = {"box": box, "lid": lid}
