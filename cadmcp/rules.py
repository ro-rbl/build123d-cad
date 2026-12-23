"""Requirements for a part, as data: each one becomes PASS or FAIL with the measured value next to it.

A number means equal within `tol`; [low, high] is a range, null = open on that side.
"""
import math

TOL = 0.02
ITEMS = {
    "holes": {"d", "count", "depth", "through", "axis", "at", "counterbore", "countersink"},
    "shafts": {"d", "count", "height", "axis", "at"},
    "screws": {"size", "count", "use"},
    "openings": {"side", "size", "count", "at"},
    "fits": {"with", "move", "rotate", "about", "overlap", "gap", "travel", "turn"},
}
PRINT = {"up", "max_overhang", "max_bridge", "nozzle"}
SIDES = ("+x", "-x", "+y", "-y", "+z", "-z")
KNOWN = {"valid", "solids", "size", "min", "max", "volume", "wall", "sharp_edges", "report", "print", "tol", *ITEMS}
# diameters in mm. clearance: ISO 273, fine to coarse. tapped: the usual tapping drill, for metal.
SCREWS = {
    "clearance": {"M1.6": (1.7, 2.0), "M2": (2.2, 2.6), "M2.5": (2.7, 3.1), "M3": (3.2, 3.6), "M4": (4.3, 4.8),
                  "M5": (5.3, 5.8), "M6": (6.4, 7.0), "M8": (8.4, 10.0), "M10": (10.5, 12.0), "M12": (13.0, 14.5)},
    "tapped": {"M2": (1.6, 1.7), "M2.5": (2.05, 2.15), "M3": (2.5, 2.6), "M4": (3.3, 3.45), "M5": (4.2, 4.35),
               "M6": (5.0, 5.15), "M8": (6.8, 7.0), "M10": (8.5, 8.7), "M12": (10.2, 10.4)},
}
# a screw that cuts its own thread in printed plastic: 80 to 90 % of its diameter (rule of thumb, not a standard)
SCREWS["plastic"] = {k: (round(0.8 * float(k[1:]), 2), round(0.9 * float(k[1:]), 2)) for k in SCREWS["clearance"]}


def validate(rules):
    """Raise ValueError with a usable message if the rules are not ones we know."""
    if not isinstance(rules, dict) or not rules:
        raise ValueError(f"rules must be an object with at least one of: {', '.join(sorted(KNOWN))}")
    if extra := sorted(set(rules) - KNOWN):
        raise ValueError(f"unknown rule {', '.join(extra)}; use {', '.join(sorted(KNOWN))}")
    for kind, keys in ITEMS.items():
        items = rules.get(kind, [])
        if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
            raise ValueError(f"{kind} must be a list of objects")
        for i in items:
            if extra := sorted(set(i) - keys):
                raise ValueError(f"unknown key {', '.join(extra)} in {kind}; use {', '.join(sorted(keys))}")
    for kind, like in (("print", '{"up": "-z"}'), ("report", '{"mass_g": [10, 12]}')):
        if not isinstance(rules.get(kind, {}), dict):
            raise ValueError(f"{kind} must be an object, like {like}")
    if extra := sorted(set(rules.get("print", {})) - PRINT):
        raise ValueError(f"unknown key {', '.join(extra)} in print; use {', '.join(sorted(PRINT))}")
    for key, need in (("holes", "d"), ("shafts", "d"), ("screws", "size"), ("openings", "side"), ("fits", "with")):
        if any(need not in i for i in rules.get(key, [])):
            raise ValueError(f"every entry in {key} needs {need!r}")
    for i in rules.get("screws", []):
        use = i.get("use", "clearance")
        if use not in SCREWS:
            raise ValueError(f"screws use must be one of {', '.join(SCREWS)}")
        if i["size"] not in SCREWS[use]:
            raise ValueError(f"no {use} diameter for {i['size']}; known: {', '.join(SCREWS[use])}")
    _values(rules)


def _values(rules):
    """The same for the values: a wrong one must not reach the agent as a crash."""
    def need(ok, why):
        if not ok:
            raise ValueError(why)
    are = lambda x, n: isinstance(x, (list, tuple)) and len(x) == n  # noqa: E731
    numbers = [rules.get("volume"), rules.get("wall")]
    for key in ("size", "min", "max"):
        need(are(rules.get(key, [None] * 3), 3), f"{key} must be three values, for x, y and z (null = not checked)")
        numbers += rules.get(key, [])
    for kind in ITEMS:
        for i in rules.get(kind, []):
            numbers += [i.get(k) for k in ("d", "depth", "height", "counterbore", "countersink", "gap", "overlap")]
            at = i.get("at", [])
            need(isinstance(at, list) and all(isinstance(p, (list, tuple)) for p in at),
                 f"at in {kind} must be a list of positions, like [[24, 14], [-24, 14]]")
    for i in rules.get("openings", []):
        need(i["side"] in SIDES, f"side must be one of {', '.join(SIDES)}")
        need(are(i.get("size", [0, 0]), 2) and all(isinstance(x, (int, float)) for x in i.get("size", [])), "size in openings must be two numbers")
    for i in rules.get("fits", []):
        travel, turn = i.get("travel", {}), i.get("turn", {})
        need(isinstance(travel, dict) and set(travel) <= set(SIDES), 'travel must be like {"-z": 0.3}, with directions ' + ", ".join(SIDES))
        need(not turn or isinstance(turn, dict) and turn.get("axis") in ("x", "y", "z") and "total" in turn,
             'turn needs axis and total, like {"axis": "z", "total": [0.3, 0.8]}')
        numbers += [*travel.values(), turn.get("total")]
    need(rules.get("print", {}).get("up", "+z") in SIDES, f"up must be one of {', '.join(SIDES)}")
    for n in numbers:
        if n is not None:
            _spec(n, 0)


def _spec(want, tol):
    """(low, high, words) for a number or a [low, high] range."""
    if isinstance(want, (list, tuple)) and len(want) == 2:
        lo, hi = want
        words = f"at most {hi:g}" if lo is None else f"at least {lo:g}" if hi is None else f"{lo:g} to {hi:g}"
        return -math.inf if lo is None else lo - 1e-6, math.inf if hi is None else hi + 1e-6, words
    if isinstance(want, bool) or not isinstance(want, (int, float)):
        raise ValueError(f"{want!r} is not a number or a [low, high] range")
    return want - tol, want + tol, f"{want:g}"


class _Sheet:
    def __init__(self, tol):
        self.tol, self.lines, self.met = tol, [], 0

    def add(self, ok, what, got, want=None):
        self.met += bool(ok)
        self.lines.append(f"{'PASS' if ok else 'FAIL'}  {what}: {got}" + (f", wanted {want}" if want is not None else ""))

    def number(self, what, got, want, note=""):
        lo, hi, words = _spec(want, self.tol)
        self.add(got is not None and lo <= got <= hi, what, f"{got}{note}", words)


def _across(axis):
    """The two coordinates that place a hole along one of the main axes, or all three for a slanted one."""
    for k in range(3):
        if abs(axis[k]) > 0.999:
            return [i for i in range(3) if i != k]
    return [0, 1, 2]


def _places(sheet, what, wanted, found, tol):
    """`wanted` positions against `found` ones: [(coordinates to compare, point)]."""
    missing = []
    for w in wanted:
        best = None
        for keep, p in found:
            q = [p[k] for k in keep] if len(w) == len(keep) else p
            off = math.dist(*zip(*[(a, b) for a, b in zip(w, q) if a is not None])) if len(w) == len(q) else math.inf
            if best is None or off < best[0]:
                best = (off, q)
        if best is None:
            missing.append(f"none at {w}")
        elif best[0] > tol + 0.006:  # positions are kept to 0.01
            missing.append(f"none at {w}, the nearest is {best[0]:.1f} mm away at {best[1]}")
    sheet.add(not missing, f"{what} position{'s' if len(wanted) > 1 else ''}",
              "; ".join(missing) or ("all in place" if len(wanted) > 1 else "in place"))


def describe_region(r):
    """One steep area of printing.py in words."""
    what = {"bridge": lambda: f"bridge of {r['span']} mm", "floating": lambda: "starts in mid-air",
            "overhang": lambda: f"overhang of {r['angle']} deg, reaches {r['reach']} mm out"}[r["kind"]]()
    return f"{what}, {r['area']} mm2, {r['height']} mm above the bed, around {r['at']}"


def _have(features, kind):
    return ", ".join(f"D{f['diameter']:g} x{f['count']}" for f in features if f["type"] == kind) or "none"


def _rounds(sheet, items, features, kind, word, length):
    for i in items:
        lo, hi, words = _spec(i["d"], sheet.tol)
        what = f"{word} D{words}"
        hits = [f for f in features if f["type"] == kind and lo <= f["diameter"] <= hi]
        if "axis" in i:
            hits = [f for f in hits if abs(f["axis"]["xyz".index(i["axis"])]) > 0.999]
            what += f" along {i['axis']}"
        n = sum(f["count"] for f in hits)
        if "count" in i or not n:
            have = "" if n else f" (this part has {_have(features, kind)})"
            sheet.add(n == i.get("count", -1), what, f"{n}{have}", i.get("count", "at least 1"))
        if not n:
            continue
        for f in hits:
            if length in i:
                sheet.number(f"{what} {length}", f["length"], i[length])
            if "through" in i:
                sheet.add(f["through"] == i["through"], f"{what} through", "yes" if f["through"] else "no, blind",
                          "yes" if i["through"] else "blind")
            for extra in ("counterbore", "countersink"):
                if extra in i:
                    sheet.number(f"{what} {extra}", (f.get(extra) or {}).get("diameter"), i[extra])
        if "at" in i:
            _places(sheet, what, i["at"], [(_across(f["axis"]), p) for f in hits for p in f["at"]], sheet.tol)


def run(rules, report, shape=None, load=None):
    """Check a build report (and, for `fits`, the shape itself) against rules: (met, total, lines)."""
    validate(rules)
    s, features = _Sheet(rules.get("tol", TOL)), report.get("cylindrical_features", [])
    if "valid" in rules:
        s.add(report["valid"] == rules["valid"], "valid", str(report["valid"]).lower(), str(rules["valid"]).lower())
    if "solids" in rules:
        s.add(report["solids"] == rules["solids"], "solids", report["solids"], rules["solids"])
    for rule, key, word in (("size", "bbox_size", "size"), ("min", "bbox_min", "lowest"), ("max", "bbox_max", "highest")):
        for k, want in enumerate(rules.get(rule, [])):
            if want is not None:
                s.number(f"{word} {'xyz'[k]}", report[key][k], want)
    if "volume" in rules:
        s.number("volume", report["volume_mm3"], rules["volume"])
    if "wall" in rules:
        w, want = report.get("wall_min") or {}, rules["wall"]
        t, lo = w.get("t"), _spec(want if isinstance(want, list) else [want, None], 0)
        note = f" at {w.get('at')}" if t is not None else ""
        if w.get("partial"):
            note += f", but {w['unmeasured']} more could not be measured in time" if w.get("unmeasured") else \
                f", but only {w.get('probed')} of {w.get('of')} faces could be checked"
        s.add(t is not None and lo[0] - 1e-3 <= t <= lo[1] and not w.get("partial"), "thinnest wall", f"{t}{note}", lo[2])
    if "sharp_edges" in rules:
        e = report.get("sharp_edges") or []
        s.add(len(e) <= rules["sharp_edges"], "sharp edges",
              f"{len(e)}" + (f", {e[0]['angle']} deg at {e[0]['at']}" if e else ""), f"at most {rules['sharp_edges']}")
    _rounds(s, rules.get("holes", []), features, "hole", "holes", "depth")
    _rounds(s, rules.get("shafts", []), features, "boss/shaft", "shafts", "height")
    for i in rules.get("screws", []):
        lo, hi = SCREWS[i.get("use", "clearance")][i["size"]]
        n = sum(f["count"] for f in features if f["type"] == "hole" and lo - 1e-6 <= f["diameter"] <= hi + 1e-6)
        want = i.get("count")
        s.add(n == want if want is not None else n > 0, f"{i['size']} {i.get('use', 'clearance')} holes ({lo:g} to {hi:g} mm)",
              f"{n}" + ("" if n == want else f" (this part has {_have(features, 'hole')})"), want if want is not None else "at least 1")
    for i in rules.get("openings", []):
        side = (report.get("openings_by_side") or {}).get(i["side"]) or {}
        hits, what = side.get("openings", []), f"openings on {i['side']}"
        if "size" in i:
            hits = [o for o in hits if all(abs(a - b) <= s.tol + 0.006 for a, b in zip(o["size"], i["size"]))]
            what += f" {i['size'][0]:g} x {i['size'][1]:g}"
        n = len(hits)
        s.add(n == i["count"] if "count" in i else n > 0, what, n, i.get("count", "at least 1"))
        if "at" in i and n:
            _places(s, what, i["at"], [([0, 1], [(a + b) / 2 for a, b in o["bounds"].values()]) for o in hits], s.tol)
    mine = report.get("model_report") or {}
    for key, want in (rules.get("report") or {}).items():
        if key not in mine:
            s.add(False, f"report {key}", "the model publishes no such number", want)
        elif isinstance(mine[key], (int, float)) and not isinstance(mine[key], bool):
            s.number(f"report {key}", mine[key], want)
        else:
            s.add(mine[key] == want, f"report {key}", mine[key], want)
    if "print" in rules:
        from printing import printability
        r = printability(shape, **rules["print"])
        worst = [x for x in r["regions"] if x["needs_support"]]
        why = "no" if not worst else f"yes: {describe_region(worst[0])}" + (f" and {len(worst) - 1} more" if worst[1:] else "") \
            + f"; least with {r['best'][0]['up']} up"
        s.add(not worst, f"needs supports with {r['up']} up", why, "no")
    for i in rules.get("fits", []):
        _fit(s, i, shape, load)
    return s.met, len(s.lines), s.lines


def _fit(s, i, shape, load):
    from perceive import fit
    what, other = f"fit with {i['with']}", load(i["with"])
    if other is None:
        s.add(False, what, f"no built model '{i['with']}'")
        return
    travel, turn = i.get("travel") or {}, i.get("turn") or {}
    r = fit(other, _placed(shape, i), directions=tuple(travel), turn=turn.get("axis"))
    want = i.get("overlap", 0)
    s.add(_spec(want, 1e-4)[0] <= r["interference_mm3"] <= _spec(want, 1e-4)[1], f"{what}, overlap",
          f"{r['interference_mm3']} mm3" + (f" in {r['overlap_box']}" if r.get("overlap_box") else ""), f"{_spec(want, 0)[2]}")
    if "gap" in i:
        s.number(f"{what}, gap", r["min_gap"], i["gap"])
    for d, want in travel.items():
        got = r["travel"][d]
        s.number(f"{what}, travel {d}", math.inf if isinstance(got, str) else got, want)
    if turn:
        got = [math.inf if x == "free" else x for x in r["turn"].values()]
        s.number(f"{what}, turn about {turn['axis']} (both ways, deg)", round(sum(got), 3), turn["total"])


def _placed(shape, i):
    from build123d import Pos, Rot
    about, move = i.get("about") or [0, 0, 0], i.get("move") or [0, 0, 0]
    if i.get("rotate"):
        shape = Pos(*about) * Rot(*i["rotate"]) * Pos(*(-c for c in about)) * shape
    if any(move):
        shape = Pos(*move) * shape
    return shape
