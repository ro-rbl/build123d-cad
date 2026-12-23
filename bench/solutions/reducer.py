import math
R1, R2, H, WALL = 10.0, 15.0, 40.0, 2.0
out = WALL / math.cos(math.atan((R2 - R1) / H))   # the wall is measured square to the slope
profile = Polyline((R1, 0), (R1 + out, 0), (R2 + out, H), (R2, H), close=True)
result = revolve(Plane.XZ * make_face(profile), Axis.Z)
