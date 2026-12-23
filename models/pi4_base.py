# Raspberry Pi 4 Model B enclosure -- BASE (print floor-down, no supports)
# Units: mm. Board frame: PCB lower-left corner at (0,0), drawing top view,
# x along the 85 mm edge, y along the 56 mm edge, USB-C/HDMI/audio on y=0,
# USB/Ethernet on x=85, GPIO header along y=56.
#
# SOURCED: Raspberry Pi 4 Model B mechanical drawing, RP-008343-DS-1
#   https://pip-assets.raspberrypi.com/categories/545-raspberry-pi-4-model-b/documents/RP-008343-DS-1-raspberry-pi-4-mechanical-drawing.pdf
#   (redirect target of datasheets.raspberrypi.com/rpi4/raspberry-pi-4-mechanical-drawing.pdf)
BOARD_L = 85.0            # board length
BOARD_W = 56.0            # board width
BOARD_R = 3.0             # board corner radius
HOLE_INSET = 3.5          # hole center from left and bottom edge
HOLE_DX = 58.0            # hole spacing along x
HOLE_DY = 49.0            # hole spacing along y
BOARD_HOLE_D = 2.7        # board hole diameter (M2.5)
PAD_D = 6.0               # keep-out pad diameter around each hole
USBC_X = 3.5 + 7.7                # 11.2  USB-C power center (chain from hole line)
HDMI0_X = USBC_X + 14.8           # 26.0  micro-HDMI 0
HDMI1_X = HDMI0_X + 13.5          # 39.5  micro-HDMI 1
AUDIO_X = HDMI1_X + 7.0 + 7.5     # 54.0  3.5 mm audio (chain via camera connector at 46.5)
USB2_Y = 9.0              # USB 2.0 stack center, from bottom edge
USB3_Y = 27.0             # USB 3.0 stack center
ETH_Y = 45.75             # Ethernet center
Z_USB = 16.0              # component heights above PCB top (Z= labels)
Z_ETH = 13.5
# ASSUMED (not printed on the drawing):
PCB_T = 1.5               # PCB thickness
SD_Y = 28.0               # microSD socket center on the left (x=0) edge, underside
# Cutout windows (width, top above PCB top) -- sized for typical plug overmolds, assumed
USBC_W, USBC_TOP = 11.0, 5.5
HDMI_W, HDMI_TOP = 11.0, 6.0
AUDIO_W, AUDIO_TOP = 9.0, 8.0
USB_W, USB_TOP = 15.0, Z_USB + 0.5
ETH_W, ETH_TOP = 17.0, Z_ETH + 0.5
SD_W = 16.0
# Enclosure
WALL = 2.0                # wall thickness
CLR = 0.3                 # clearance board-to-wall and lid-to-base
FLOOR = 2.0               # base floor thickness
STANDOFF_H = 4.0          # standoff height above floor (underside clearance)
STANDOFF_D = PAD_D        # standoff OD = keep-out pad
PILOT_D = 2.2             # M2.5 thread-forming pilot hole
PILOT_DEPTH = 5.0         # pilot depth from standoff top (leaves 1 mm floor)
LIP_H = 2.0               # rabbet height
LIP_T = (WALL - CLR) / 2  # 0.85, each rabbet half
HEADROOM = 1.5            # above tallest component (USB, 16 mm) to lid ceiling
LID_T = 2.0               # lid top thickness
CUT_BELOW_PCB = 1.0       # connector cutouts start this far below PCB bottom
SD_BELOW_PCB = 3.0        # SD notch starts this far below PCB bottom
CUT_INSIDE = 1.0          # side cutouts start this far inside the board edge (no knife-edge at inner corners)

# Derived Z stack
Z_PCB_BOT = FLOOR + STANDOFF_H        # 6.0  (also the base wall top)
Z_PCB_TOP = Z_PCB_BOT + PCB_T         # 7.5
Z_CEIL = Z_PCB_TOP + Z_USB + HEADROOM # 25.0
OUT = CLR + WALL                      # outer offset from board edge
CUT_Z0 = Z_PCB_BOT - CUT_BELOW_PCB
HOLES = [(HOLE_INSET + i * HOLE_DX, HOLE_INSET + j * HOLE_DY) for i in (0, 1) for j in (0, 1)]


def rr(off, h, z0):
    """Board outline offset by `off`, extruded h from z0."""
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
    # microSD: open to the top of the base so the notch needs no bridge
    c.append(box(-OUT - 1, 0, SD_Y - SD_W / 2, SD_Y + SD_W / 2,
                 Z_PCB_BOT - SD_BELOW_PCB, Z_PCB_BOT + LIP_H + 0.5))
    return c


base = rr(OUT, Z_PCB_BOT, 0) - rr(CLR, Z_PCB_BOT - FLOOR, FLOOR)
base += rr(OUT, LIP_H, Z_PCB_BOT) - rr(OUT - LIP_T, LIP_H, Z_PCB_BOT)   # outer rabbet lip
for x, y in HOLES:
    base += Pos(x, y, FLOOR) * Cylinder(STANDOFF_D / 2, STANDOFF_H, align=(Align.CENTER, Align.CENTER, Align.MIN))
    base -= Pos(x, y, Z_PCB_BOT - PILOT_DEPTH) * Cylinder(PILOT_D / 2, PILOT_DEPTH, align=(Align.CENTER, Align.CENTER, Align.MIN))
for c in cutouts():
    base -= c

result = base
