LONG, TALL, W, T = 40.0, 30.0, 25.0, 4.0
R, HOLE = 3.0, 5.5
profile = Polyline((0, 0), (LONG, 0), (LONG, T), (T, T), (T, TALL), (0, TALL), close=True)
part = extrude(Plane.XZ * make_face(profile), W / 2, both=True)
part = fillet(part.edges().filter_by(Axis.Y).filter_by_position(Axis.X, T - 0.1, T + 0.1).filter_by_position(Axis.Z, T - 0.1, T + 0.1), R)
part -= Pos((T + LONG) / 2, 0, T / 2) * Cylinder(HOLE / 2, 2 * T)
part -= Pos(T / 2, 0, (T + TALL) / 2) * Rot(0, 90, 0) * Cylinder(HOLE / 2, 2 * T)
result = part
