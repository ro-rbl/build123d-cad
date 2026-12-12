# Raspberry Pi 4 Model B enclosure -- LID (print top-down, i.e. flipped, no supports)
# Screwed lid: 4x M2.5x25 pan-head screws go through the lid pillars, through the
# Pi's own mounting holes, into 2.2 mm pilot holes in the base standoffs.
# Units: mm. Same board frame as pi4_base (PCB lower-left corner at origin).
#
# SOURCED: Raspberry Pi 4 Model B mechanical drawing, RP-008343-DS-1
#   https://pip-assets.raspberrypi.com/categories/545-raspberry-pi-4-model-b/documents/RP-008343-DS-1-raspberry-pi-4-mechanical-drawing.pdf
BOARD_L = 85.0            # board length
BOARD_W = 56.0            # board width
BOARD_R = 3.0             # board corner radius
HOLE_INSET = 3.5          # hole centre from left and bottom edge
HOLE_DX = 58.0            # hole spacing along x
HOLE_DY = 49.0            # hole spacing along y
PAD_D = 6.0               # keep-out pad diameter around each hole
USBC_X = 3.5 + 7.7                # 11.2  USB-C power centre
HDMI0_X = USBC_X + 14.8           # 26.0  micro-HDMI 0
HDMI1_X = HDMI0_X + 13.5          # 39.5  micro-HDMI 1
AUDIO_X = HDMI1_X + 7.0 + 7.5     # 54.0  3.5 mm audio
USB2_Y = 9.0              # USB 2.0 stack centre
USB3_Y = 27.0             # USB 3.0 stack centre
ETH_Y = 45.75             # Ethernet centre
Z_USB = 16.0              # component heights above PCB top (Z= labels)
Z_ETH = 13.5
SOC_X = 3.5 + 25.75       # 29.25 SoC (CPU) centre
SOC_Y = 32.5
# ASSUMED (not printed on the drawing):
PCB_T = 1.5               # PCB thickness
SD_Y = 28.0               # microSD socket centre on the left edge, underside
USBC_W, USBC_TOP = 11.0, 5.5
HDMI_W, HDMI_TOP = 11.0, 6.0
AUDIO_W, AUDIO_TOP = 9.0, 8.0
USB_W, USB_TOP = 15.0, Z_USB + 0.5
ETH_W, ETH_TOP = 17.0, Z_ETH + 0.5
SD_W = 16.0
# Enclosure (must match pi4_base)
WALL = 2.0
CLR = 0.3
FLOOR = 2.0
STANDOFF_H = 4.0
LIP_H = 2.0
LIP_T = (WALL - CLR) / 2
HEADROOM = 1.5
CUT_BELOW_PCB = 1.0
SD_BELOW_PCB = 3.0
CUT_INSIDE = 1.0          # side cutouts start this far inside the board edge (no knife-edge at inner corners)
# Lid only
LID_T = 2.0               # top plate thickness
PILLAR_D = PAD_D          # clamp pillar OD = keep-out pad
SCREW_CLR_D = 2.9         # M2.5 clearance hole
VENT_N = 7                # vent slots over the SoC
VENT_W = 2.0
VENT_L = 22.0
VENT_PITCH = 4.0

# Derived Z stack
Z_PCB_BOT = FLOOR + STANDOFF_H        # 6.0
Z_PCB_TOP = Z_PCB_BOT + PCB_T         # 7.5
Z_CEIL = Z_PCB_TOP + Z_USB + HEADROOM # 25.0
Z_RING0 = Z_PCB_BOT + CLR             # 6.3  bottom of inner rabbet ring
Z_WALL0 = Z_PCB_BOT + LIP_H + CLR     # 8.3  bottom of full-thickness wall
OUT = CLR + WALL
CUT_Z0 = Z_PCB_BOT - CUT_BELOW_PCB
HOLES = [(HOLE_INSET + i * HOLE_DX, HOLE_INSET + j * HOLE_DY) for i in (0, 1) for j in (0, 1)]


def rr(off, h, z0):
    f = RectangleRounded(BOARD_L + 2 * off, BOARD_W + 2 * off, BOARD_R + off)
    return Pos(BOARD_L / 2, BOARD_W / 2, z0) * extrude(f, h)


def box(x0, x1, y0, y1, z0, z1):
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


def cutouts():
    c = []
    for cx, w, top in [(USBC_X, USBC_W, USBC_TOP), (HDMI0_X, HDMI_W, HDMI_TOP),
                       (HDMI1_X, HDMI_W, HDMI_TOP), (AUDIO_X, AUDIO_W, AUDIO_TOP)]:
        c.append(box(cx - w / 2, cx + w / 2, -OUT - 1, 0, CUT_Z0, Z_PCB_TOP + top))
    for cy, w, top in [(USB2_Y, USB_W, USB_TOP), (USB3_Y, USB_W, USB_TOP), (ETH_Y, ETH_W, ETH_TOP)]:
        c.append(box(BOARD_L - CUT_INSIDE, BOARD_L + OUT + 1, cy - w / 2, cy + w / 2, CUT_Z0, Z_PCB_TOP + top))
    c.append(box(-OUT - 1, 0, SD_Y - SD_W / 2, SD_Y + SD_W / 2,
                 Z_PCB_BOT - SD_BELOW_PCB, Z_PCB_BOT + LIP_H + 0.5))
    return c


lid = rr(OUT, LID_T, Z_CEIL)                                              # top plate
lid += rr(OUT, Z_CEIL - Z_WALL0, Z_WALL0) - rr(CLR, Z_CEIL - Z_WALL0, Z_WALL0)   # walls
lid += rr(CLR + LIP_T, LIP_H, Z_RING0) - rr(CLR, LIP_H, Z_RING0)          # inner rabbet ring
for x, y in HOLES:
    lid += Pos(x, y, Z_PCB_TOP) * Cylinder(PILLAR_D / 2, Z_CEIL - Z_PCB_TOP, align=(Align.CENTER, Align.CENTER, Align.MIN))
    lid -= Pos(x, y, Z_PCB_TOP) * Cylinder(SCREW_CLR_D / 2, Z_CEIL + LID_T - Z_PCB_TOP, align=(Align.CENTER, Align.CENTER, Align.MIN))
for i in range(VENT_N):
    vx = SOC_X + (i - (VENT_N - 1) / 2) * VENT_PITCH
    lid -= box(vx - VENT_W / 2, vx + VENT_W / 2, SOC_Y - VENT_L / 2, SOC_Y + VENT_L / 2, Z_CEIL - 1, Z_CEIL + LID_T + 1)
for c in cutouts():
    lid -= c

result = lid
