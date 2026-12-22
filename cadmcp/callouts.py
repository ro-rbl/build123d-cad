"""What notes say and how they are drawn.

Notes follow ASME Y14.5: "4X" for four places, the diameter sign before the value, THRU or a depth, no
trailing zeros. Free text is Simplified Technical English (ASD-STE100): short, one meaning per word.

Most fonts lack the drafting symbols, so those are drawn as strokes, the same in SVG, PDF and PNG.
"""
import math

# strokes in a box as high as a capital letter (y up): width, lines
_ARC = [(0.5 + 0.42 * math.cos(k * math.pi / 12), 0.5 + 0.42 * math.sin(k * math.pi / 12)) for k in range(25)]
SYMBOLS = {
    "Ø": (1.0, [_ARC, [(0.14, -0.06), (0.86, 1.06)]]),                                    # diameter
    "↧": (1.0, [[(0.12, 1), (0.88, 1)], [(0.5, 1), (0.5, 0)], [(0.26, 0.36), (0.5, 0), (0.74, 0.36)]]),  # depth
    "⌴": (1.4, [[(0.1, 0.85), (0.1, 0.05), (1.3, 0.05), (1.3, 0.85)]]),                   # counterbore
    "⌵": (1.2, [[(0.1, 0.95), (0.6, 0.05), (1.1, 0.95)]]),                                # countersink
}
SYMBOLS["⌀"] = SYMBOLS["Ø"]
CAP = 0.72  # height of a capital letter, as a part of the font size
_WIDE = {**dict.fromkeys("0123456789", 556), **dict.fromkeys(" .,:;/\\!I|", 278), **dict.fromkeys("ijl", 222),
         **dict.fromkeys("ft[]", 278), **dict.fromkeys("()r-`", 333), **dict.fromkeys("ABEKPSVXY&", 667), **dict.fromkeys("CDHNRUw", 722),
         **dict.fromkeys("FTZ", 611), **dict.fromkeys("GOQ", 778), **dict.fromkeys("Mm", 833), **dict.fromkeys("J ckvsxyz", 500),
         " ": 278, "W": 944, "+": 584, "=": 584, "<": 584, ">": 584, "°": 400, "±": 584, "%": 889, "*": 389, "'": 191, '"': 355, "_": 556, "#": 556}


def helvetica(text, size):
    """Width of a plain run in Helvetica (Arial has the same widths)."""
    return sum(_WIDE.get(c, 556) for c in text) * size / 1000


def layout(text, size, measure=helvetica):
    """(width, plain runs [(x, y, text, size)], strokes [[(x, y), ...]]) with the baseline at y = 0, y up."""
    x, runs, strokes, plain = 0.0, [], [], ""

    def flush():
        nonlocal x, plain
        if plain:
            runs.append((x, 0.0, plain, size))
            x += measure(plain, size)
            plain = ""
    for c in str(text):
        if c in SYMBOLS:
            flush()
            wide, lines = SYMBOLS[c]
            k = CAP * size
            strokes += [[(x + u * k, v * k) for u, v in line] for line in lines]
            x += (wide + 0.08) * k
        elif c == "²":
            flush()
            runs.append((x, 0.32 * size, "2", 0.6 * size))
            x += measure("2", 0.6 * size)
        else:
            plain += c
    flush()
    return x, runs, strokes


# ------------------------------------------------------------------ on a PIL picture
def _pil(draw, font_of):
    return lambda t, s: draw.textlength(t, font=font_of(s))


def picture_width(draw, text, size, font_of):
    return layout(text, size, _pil(draw, font_of))[0]


def picture_text(draw, xy, text, size, font_of, fill):
    """Like draw.text at the top left corner `xy`, with the symbols."""
    _, runs, strokes = layout(text, size, _pil(draw, font_of))
    x0, base = xy[0], xy[1] + 0.95 * size
    for x, y, t, s in runs:
        draw.text((x0 + x, base - y - 0.95 * s), t, fill=fill, font=font_of(s))
    for line in strokes:
        draw.line([(x0 + u, base - v) for u, v in line], fill=fill, width=max(1, round(size / 13)), joint="curve")


# ------------------------------------------------------------------ what notes say
def number(v):
    """Metric style: no trailing zeros, a zero before the point."""
    return f"{round(float(v), 3) + 0.0:g}"


def _places(n):
    return f"{n}X " if n > 1 else ""


def hole_note(f):
    text = f"{_places(f['count'])}Ø{number(f['diameter'])} " + ("THRU" if f.get("through") else f"↧{number(f['length'])}")
    if c := f.get("counterbore"):
        text += f" ⌴ Ø{number(c['diameter'])} ↧{number(c['depth'])}"
    if c := f.get("countersink"):
        text += f" ⌵ Ø{number(c['diameter'])} X {number(c['angle'])}°"
    return text


def shaft_note(f):
    return f"{_places(f['count'])}Ø{number(f['diameter'])} BOSS, {number(f['length'])} HIGH"


def opening_note(kind, size, n):
    """`size` is "15 x 3", or "3.63 mm2" for equal shapes that stand at different angles."""
    word = "NOTCH" if kind == "notch" else "OPENING"
    if size.endswith("mm2"):
        return f"{_places(n)}{word}, {size[:-1]}²{' EACH' if n > 1 else ''}"
    return f"{_places(n)}{word} {size.replace('x', 'X')}"
