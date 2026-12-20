"""Animations with labels that follow the part.

modes
  turntable  camera orbits the part once (same elevation as the iso view)
  explode    each part slides along its own `move` vector and back (ping-pong), others hold still
  section    a cut plane sweeps through the part along `axis`; the cut face is drawn orange

Every frame uses the same scale and centre, so nothing zooms or jitters. Label boxes are laid out
once in the side margins and stay put; only their leader lines follow the points, and a leader
turns dashed while its point is hidden. Output: GIF (always), MP4 (if ffmpeg is on PATH), and a
keyframe strip PNG so an agent can check the motion without playing the file.
"""
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np

from annotate import COLORS, _font, _line, auto_labels, camera
from worker import rasterize, tessellate_by_face

PART_COLORS = [(0.50, 0.68, 0.92), (1.00, 0.45, 0.16), (0.45, 0.78, 0.50), (0.80, 0.60, 0.90),
               (0.95, 0.80, 0.30), (0.60, 0.60, 0.65)]
CUT_COLOR = (1.0, 0.42, 0.10)
ISO_EL = math.asin(1 / math.sqrt(3))  # elevation of the (1,-1,1) iso view


def _ease(t):
    return 0.5 - 0.5 * math.cos(math.pi * max(0.0, min(1.0, t)))


def _explode_t(i, n):
    """0 -> 1 -> 0 with holds: 10% hold, 35% out, 10% hold, 35% back, 10% hold."""
    u = i / max(n, 1)
    if u < 0.10:
        return 0.0
    if u < 0.45:
        return _ease((u - 0.10) / 0.35)
    if u < 0.55:
        return 1.0
    if u < 0.90:
        return 1.0 - _ease((u - 0.55) / 0.35)
    return 0.0


def _dir(view_dir, az=0.0):
    d = np.array(view_dir, float)
    d /= np.linalg.norm(d)
    if az:
        c, s = math.cos(az), math.sin(az)
        d = np.array([c * d[0] - s * d[1], s * d[0] + c * d[1], d[2]])
    return d


def _tess(shape, diag):
    V, T, fid = tessellate_by_face(shape, tol=diag / 600)
    return V, T, fid, len(shape.faces())


def run(mode, parts, out_dir: Path, view_dir=(1, -1, 1), frames=36, labels=None, auto=True,
        reports=None, axis="y", px=600, fps=12):
    """parts: list of {"name", "shape", "move": [x,y,z]}; the first is the main part."""
    from PIL import Image, ImageDraw
    if mode not in ("turntable", "explode", "section"):
        raise ValueError("mode must be turntable, explode or section")
    frames = max(8, min(120, int(frames)))
    up = (0, 0, 1)

    # fixed framing: union of every part at rest and fully moved
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for p in parts:
        bb = p["shape"].bounding_box()
        for off in ((0, 0, 0), p.get("move") or (0, 0, 0)):
            lo = np.minimum(lo, np.array([bb.min.X, bb.min.Y, bb.min.Z]) + off)
            hi = np.maximum(hi, np.array([bb.max.X, bb.max.Y, bb.max.Z]) + off)
    center = (lo + hi) / 2
    diag = float(np.linalg.norm(hi - lo)) or 1.0
    scale = px * 0.86 / diag

    static = None
    if mode != "section":
        static = []
        for k, p in enumerate(parts):
            V, T, fid, nf = _tess(p["shape"], diag)
            static.append((V, T, fid, nf, PART_COLORS[k % len(PART_COLORS)]))

    # labels: (text, point at rest, index of the part it rides on)
    labs = []
    names = [p["name"] for p in parts]
    if auto and mode == "explode":
        for k, p in enumerate(parts):
            bb = p["shape"].bounding_box()
            labs.append((p["name"], np.array([bb.center().X, bb.center().Y, bb.max.Z]), k))
    elif auto:
        for a in auto_labels((reports or {}).get(names[0], {}), max_labels=6):
            n = len(a["points"])
            text = f"{n}x {a['text']}" if a["kind"] == "opening" and n > 1 else a["text"]
            labs.append((text, np.array(a["points"][0], float), 0))
    for lab in labels or []:
        k = names.index(lab["part"]) if lab.get("part") in names else 0
        labs.append((str(lab["text"]), np.array(lab["at"], float), k))

    def frame_geometry(i):
        """V, T, fid, colors, per-part offsets, camera dir for frame i."""
        d = _dir(view_dir, 2 * math.pi * i / frames if mode == "turntable" else 0.0)
        offs = [np.zeros(3) for _ in parts]
        if mode == "explode":
            t = _explode_t(i, frames)
            offs = [np.array(p.get("move") or (0, 0, 0), float) * t for p in parts]
        if mode == "section":
            shape = parts[0]["shape"]
            k = "xyz".index(axis)
            span = hi[k] - lo[k]
            u = i / max(frames - 1, 1)
            # keep the half on the far side from the camera, so the cut face looks at the viewer;
            # ping-pong: start with the whole part, sweep across, come back
            depth = 0.02 + 0.96 * (1 - abs(1 - 2 * u))
            from build123d import Box, Pos
            box_lo, box_hi = lo - 1, hi + 1
            if d[k] < 0:  # camera on the low side: remove the low side
                cut = lo[k] + span * depth
                box_lo[k] = cut
            else:
                cut = hi[k] - span * depth
                box_hi[k] = cut
            c = (box_lo + box_hi) / 2
            half = Pos(*c) * Box(*(box_hi - box_lo))
            cut_shape = shape & half
            V, T, fid = tessellate_by_face(cut_shape, tol=diag / 600)
            cols = []
            for f in cut_shape.faces():
                fc = f.center()
                on = abs([fc.X, fc.Y, fc.Z][k] - cut) < 1e-3 and f.geom_type.name == "PLANE"
                cols.append(CUT_COLOR if on else PART_COLORS[0])
            return V, T, fid, np.array(cols or [PART_COLORS[0]]), offs, d, cut
        Vs, Ts, Fs, cols, base_v, base_f = [], [], [], [], 0, 0
        for (V, T, fid, nf, col), off in zip(static, offs):
            Vs.append(V + off)
            Ts.append(T + base_v)
            Fs.append(fid + base_f)
            cols += [col] * nf
            base_v += len(V)
            base_f += nf
        return (np.vstack(Vs), np.vstack(Ts), np.concatenate(Fs), np.array(cols), offs, d, None)

    margin = int(px * 0.34) if labs else 0
    fs = max(12, px // 45)
    font = _font(fs)
    head = fs * 2 + 10
    W, H = px + 2 * margin, px + head
    pad = 5

    def project(p, d):
        r, u, f = camera(d, up)
        q = p - center
        return q @ r * scale + px / 2, px / 2 - q @ u * scale, q @ f

    # lay label boxes out once, from frame 0
    boxes = []
    if labs:
        _, _, _, _, offs0, d0, _ = frame_geometry(0)
        tmp = ImageDraw.Draw(Image.new("RGB", (10, 10)))
        sides = {"L": [], "R": []}
        for j, (text, pt, k) in enumerate(labs):
            sx, sy, _ = project(pt + offs0[k], d0)
            sides["L" if sx < px / 2 else "R"].append((sy, j))
        for side, its in sides.items():
            its.sort()
            h = fs + 2 * pad
            y = head + 4
            for sy, j in its:
                y = max(y, head + sy - h / 2)
                tw = min(tmp.textlength(labs[j][0], font=font), margin - 20)
                x0 = 8 if side == "L" else W - 8 - tw - 2 * pad
                boxes.append((j, side, (x0, y, x0 + tw + 2 * pad, y + h)))
                y += h + 6
            over = max((b[2][3] for b in boxes if b[1] == side), default=0) - (H - 4)
            if over > 0:
                boxes = [(j, sd, (b[0], b[1] - over, b[2], b[3] - over)) if sd == side else (j, sd, b)
                         for j, sd, b in boxes]

    imgs, keyframes, track = [], [], []
    key_ids = sorted({0, frames // 4, frames // 2, (3 * frames) // 4})
    for i in range(frames):
        V, T, fid, cols, offs, d, cut = frame_geometry(i)
        img, zbuf = rasterize(V, T, fid, d, np.array(up, float), scale, center, px, return_z=True,
                              face_colors=cols)
        sheet = Image.new("RGB", (W, H), (255, 255, 255))
        sheet.paste(Image.fromarray(img), (margin, head))
        dr = ImageDraw.Draw(sheet)
        cap = {"turntable": f"turntable  {round(360 * i / frames)} deg",
               "explode": f"explode  {round(100 * _explode_t(i, frames))}%   (grey label = point hidden)",
               "section": f"section along {axis}  cut at {axis} = {cut:.2f}" if cut is not None else ""}[mode]
        dr.text((8, 4), f"{names[0]}   {cap}", fill=(0, 0, 0), font=font)
        row = []
        for j, side, box in boxes:
            text, pt, k = labs[j]
            col = COLORS[j % len(COLORS)]
            p = pt + offs[k]
            sx, sy, dep = project(p, d)
            x, y = int(sx), int(sy)
            vis = 0 <= x < px and 0 <= y < px and bool(
                (dep <= zbuf[max(y - 2, 0):y + 3, max(x - 2, 0):x + 3] + diag * 0.01).any())
            if mode == "section" and cut is not None:
                kk = "xyz".index(axis)
                if (d[kk] < 0 and p[kk] < cut - 1e-6) or (d[kk] >= 0 and p[kk] > cut + 1e-6):
                    vis = False  # the point has been cut away in this frame
            # a hidden point: grey the box, no leader (lines across the part are unreadable)
            dr.rectangle(box, fill=(255, 255, 255), outline=col if vis else (200, 200, 200), width=2)
            dr.text((box[0] + pad, box[1] + pad - 1), text, fill=(20, 20, 20) if vis else (170, 170, 170),
                    font=font)
            if vis:
                bx = box[2] if side == "L" else box[0]
                by = (box[1] + box[3]) / 2
                ex, ey = sx + margin, sy + head
                _line(dr, (bx, by), (ex, ey), col, 2)
                dr.ellipse((ex - 4, ey - 4, ex + 4, ey + 4), fill=col)
            row.append({"text": text, "at": [round(float(c), 3) for c in p], "visible": vis})
        imgs.append(sheet)
        if i in key_ids:
            keyframes.append(sheet.copy())
            track.append({"frame": i, "caption": cap, "labels": row})

    out_dir.mkdir(parents=True, exist_ok=True)
    gif = out_dir / f"anim_{mode}.gif"
    pal = [im.convert("P", palette=Image.ADAPTIVE, colors=128) for im in imgs]
    pal[0].save(gif, save_all=True, append_images=pal[1:], duration=int(1000 / fps), loop=0,
                optimize=False, disposal=2)
    files = {"gif": str(gif)}
    if shutil.which("ffmpeg"):
        mp4 = out_dir / f"anim_{mode}.mp4"
        fdir = out_dir / ".frames"
        fdir.mkdir(exist_ok=True)
        for k, im in enumerate(imgs):
            im.save(fdir / f"f{k:04d}.png")
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-i", str(fdir / "f%04d.png"),
               "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2:color=white", "-pix_fmt", "yuv420p",
               "-c:v", "libx264", "-crf", "20", str(mp4)]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
        for f in fdir.glob("f*.png"):
            f.unlink()
        fdir.rmdir()
        if res.returncode == 0:
            files["mp4"] = str(mp4)
        else:
            files["mp4_error"] = res.stderr.strip()[-300:]
    # keyframe strip for checking the motion without playing it
    kw = max(1, len(keyframes))
    strip = Image.new("RGB", (W * kw // 2 + 4 * kw, H // 2), (200, 200, 200))
    for n, k in enumerate(keyframes):
        strip.paste(k.resize((W // 2, H // 2)), (n * (W // 2 + 4), 0))
    sp = out_dir / f"anim_{mode}_keyframes.png"
    strip.save(sp)
    files["keyframes"] = str(sp)
    return {"files": files, "frames": frames, "fps": fps, "size": [W, H], "keyframes": track}
