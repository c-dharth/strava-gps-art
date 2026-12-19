#!/usr/bin/env python3
"""
Turn an image, a preset, text, or hand-written points into a shape file.

A shape file is JSON:
  {"name": "...", "points": [[x, y], ...], "closed": true}
x and y are in 0..1, y grows DOWNWARD (like image pixels). The points form ONE
continuous line, because a run or ride is one continuous line.

Usage:
  python shape_tools.py image  photo.png  -o shape.json [--mode outline|lines] [--detail 0.01] [--invert]
  python shape_tools.py preset heart      -o shape.json
  python shape_tools.py text   "HI"       -o shape.json
  python shape_tools.py points pts.json   -o shape.json        # clean up hand-written points
  python shape_tools.py list-presets
Every command also writes <output>.png, a preview of the line.
"""
import argparse
import json
import math
import sys

import numpy as np


# ---------------------------------------------------------------- helpers
def normalize(points):
    """Scale to fit 0..1 keeping the aspect ratio, centred."""
    p = np.asarray(points, dtype=float)
    mn, mx = p.min(0), p.max(0)
    span = max(mx - mn)
    if span == 0:
        raise ValueError("shape has no size")
    p = (p - mn) / span
    p += (1 - (p.max(0))) / 2
    return p


def simplify(points, tol):
    """Ramer-Douglas-Peucker on a polyline, tol in normalized units."""
    pts = np.asarray(points, dtype=float)
    if len(pts) < 3:
        return pts
    keep = np.zeros(len(pts), bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        seg = pts[b] - pts[a]
        rel = pts[a + 1:b] - pts[a]
        n = np.hypot(*seg)
        if n == 0:
            d = np.hypot(rel[:, 0], rel[:, 1])
        else:
            d = np.abs(seg[0] * rel[:, 1] - seg[1] * rel[:, 0]) / n
        i = int(np.argmax(d))
        if d[i] > tol:
            m = a + 1 + i
            keep[m] = True
            stack += [(a, m), (m, b)]
    return pts[keep]


def join_strokes(strokes):
    """Chain several strokes into one line, nearest-end first.
    Returns the joined points and how many connector jumps were added."""
    strokes = [np.asarray(s, float) for s in strokes if len(s) >= 2]
    if not strokes:
        raise ValueError("no strokes found")
    strokes.sort(key=lambda s: -path_length(s))
    out = list(strokes.pop(0))
    jumps = 0
    while strokes:
        end = out[-1]
        best, best_d, rev = 0, 1e9, False
        for i, s in enumerate(strokes):
            for r, pt in ((False, s[0]), (True, s[-1])):
                d = np.hypot(*(pt - end))
                if d < best_d:
                    best, best_d, rev = i, d, r
        s = strokes.pop(best)
        out += list(s[::-1] if rev else s)
        jumps += 1
    return np.array(out), jumps


def path_length(p):
    p = np.asarray(p, float)
    return float(np.sum(np.hypot(*np.diff(p, axis=0).T))) if len(p) > 1 else 0.0


def save(points, out, name, closed, jumps=0):
    pts = normalize(points)
    if closed and np.hypot(*(pts[0] - pts[-1])) > 1e-6:
        pts = np.vstack([pts, pts[:1]])
    data = {"name": name, "closed": bool(closed), "connector_jumps": jumps,
            "points": [[round(float(x), 5), round(float(y), 5)] for x, y in pts]}
    with open(out, "w") as f:
        json.dump(data, f, indent=1)
    preview(pts, out.rsplit(".", 1)[0] + ".png", name)
    print(json.dumps({"shape_file": out, "points": len(pts), "closed": closed,
                      "connector_jumps": jumps,
                      "preview": out.rsplit(".", 1)[0] + ".png"}))


def preview(pts, path, title):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(4, 4), dpi=100)
    ax.plot(pts[:, 0], pts[:, 1], "-", color="#fc4c02", lw=2.5)
    ax.plot(*pts[0], "o", color="green", ms=8, label="start")
    ax.set_xlim(-0.05, 1.05); ax.set_ylim(1.05, -0.05)
    ax.set_aspect("equal"); ax.axis("off"); ax.set_title(title)
    fig.savefig(path, bbox_inches="tight"); plt.close(fig)


# ---------------------------------------------------------------- image
def from_image(path, mode, detail, invert, threshold):
    import cv2
    img = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    if img is None:
        raise SystemExit(f"could not read image: {path}")
    # transparent PNGs: treat alpha as the shape
    if img.ndim == 3 and img.shape[2] == 4 and img[:, :, 3].min() < 250:
        gray = 255 - img[:, :, 3]
    else:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    h, w = gray.shape
    scale = 800 / max(h, w)
    gray = cv2.resize(gray, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    if threshold is None:
        _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    else:
        _, mask = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY_INV)
    # assume the subject is the minority colour unless told otherwise
    if mask.mean() > 127:
        mask = 255 - mask
    if invert:
        mask = 255 - mask
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))

    size = max(mask.shape)
    if mode == "outline":
        cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if not cnts:
            raise SystemExit("no shape found; try --invert or --threshold")
        c = max(cnts, key=cv2.contourArea)
        pts = c[:, 0, :].astype(float) / size
        pts = simplify(np.vstack([pts, pts[:1]]), detail)
        return pts, True, 0
    # lines: skeletonize a line drawing, then trace strokes
    from skimage.morphology import skeletonize
    sk = skeletonize(mask > 0)
    strokes = trace_skeleton(sk)
    strokes = [simplify(np.array(s, float) / size, detail) for s in strokes
               if len(s) > size * 0.03]
    pts, jumps = join_strokes(strokes)
    return pts, False, jumps


def trace_skeleton(sk):
    """Walk a 1-px skeleton into polylines (x, y)."""
    sk = sk.copy().astype(bool)
    H, W = sk.shape
    nbrs = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]

    def neighbours(y, x):
        return [(y + dy, x + dx) for dy, dx in nbrs
                if 0 <= y + dy < H and 0 <= x + dx < W and sk[y + dy, x + dx]]

    ys, xs = np.nonzero(sk)
    pix = set(zip(ys.tolist(), xs.tolist()))
    ends = [p for p in pix if len(neighbours(*p)) == 1]
    strokes = []
    for start_list in (ends, None):
        while True:
            if start_list is not None:
                start_list = [p for p in start_list if sk[p]]
                if not start_list:
                    break
                cur = start_list.pop()
            else:
                ys, xs = np.nonzero(sk)
                if len(ys) == 0:
                    break
                cur = (int(ys[0]), int(xs[0]))
            line = [cur]
            sk[cur] = False
            while True:
                nb = neighbours(*cur)
                if not nb:
                    break
                cur = nb[0]
                sk[cur] = False
                line.append(cur)
            strokes.append([(x, y) for y, x in line])
        if start_list is None:
            break
    return strokes


# ---------------------------------------------------------------- presets
def p_heart(n=60):
    t = np.linspace(0, 2 * math.pi, n)
    x = 16 * np.sin(t) ** 3
    y = -(13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t))
    return np.c_[x, y]


def p_star(points=5):
    out = []
    for i in range(points * 2 + 1):
        r = 1 if i % 2 == 0 else 0.42
        a = -math.pi / 2 + i * math.pi / points
        out.append([r * math.cos(a), r * math.sin(a)])
    return np.array(out)


def p_circle(n=48):
    t = np.linspace(0, 2 * math.pi, n)
    return np.c_[np.cos(t), np.sin(t)]


def p_polygon(sides):
    t = np.linspace(-math.pi / 2, 1.5 * math.pi, sides + 1)
    return np.c_[np.cos(t), np.sin(t)]


PRESETS = {
    "heart": (p_heart, True),
    "star": (p_star, True),
    "circle": (p_circle, True),
    "triangle": (lambda: p_polygon(3), True),
    "square": (lambda: p_polygon(4), True),
    "hexagon": (lambda: p_polygon(6), True),
    "arrow": (lambda: np.array([[0, .35], [.6, .35], [.6, .1], [1, .5], [.6, .9],
                                [.6, .65], [0, .65], [0, .35]]), True),
    "lightning": (lambda: np.array([[.55, 0], [.15, .55], [.45, .55], [.3, 1],
                                    [.85, .4], [.55, .4], [.75, 0], [.55, 0]]), True),
    "house": (lambda: np.array([[.1, 1], [.1, .45], [.5, .05], [.9, .45], [.9, 1],
                                [.1, 1]]), True),
    "tree": (lambda: np.array([[.45, 1], [.45, .8], [.1, .8], [.35, .55], [.2, .55],
                               [.42, .3], [.3, .3], [.5, 0], [.7, .3], [.58, .3],
                               [.8, .55], [.65, .55], [.9, .8], [.55, .8], [.55, 1],
                               [.45, 1]]), True),
    "smile": (lambda: np.r_[p_circle(40),
                            [[.6, -.1]],
                            np.c_[.6 * np.cos(np.linspace(0, math.pi, 12)),
                                  .6 * np.sin(np.linspace(0, math.pi, 12)) - .1]], False),
}


# ---------------------------------------------------------------- text
def from_text(text, font_path=None):
    """Render text, take each letter's outline, chain them left to right."""
    import cv2
    from PIL import Image, ImageDraw, ImageFont
    font = None
    for fp in [font_path, "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
               "/Library/Fonts/Arial Bold.ttf", "C:/Windows/Fonts/arialbd.ttf"]:
        if fp:
            try:
                font = ImageFont.truetype(fp, 300)
                break
            except OSError:
                pass
    if font is None:
        font = ImageFont.load_default(size=300)
    box = font.getbbox(text)
    img = Image.new("L", (box[2] + 40, box[3] + 40), 0)
    ImageDraw.Draw(img).text((20, 20), text, fill=255, font=font)
    mask = np.array(img)
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    size = max(mask.shape)
    cnts = sorted(cnts, key=lambda c: c[:, 0, 0].min())  # left to right
    strokes = []
    for c in cnts:
        if cv2.contourArea(c) < 50:
            continue
        p = c[:, 0, :].astype(float) / size
        strokes.append(simplify(np.vstack([p, p[:1]]), 0.006))
    out = list(strokes[0])
    for s in strokes[1:]:   # keep reading order, start each letter nearest the last point
        i = int(np.argmin(np.hypot(*(s[:-1] - out[-1]).T)))
        s = np.vstack([s[i:-1], s[:i + 1]])
        out += list(s)
    return np.array(out), False, len(strokes) - 1


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["image", "preset", "text", "points", "list-presets"])
    ap.add_argument("arg", nargs="?")
    ap.add_argument("-o", "--out", default="shape.json")
    ap.add_argument("--mode", choices=["outline", "lines"], default="outline",
                    help="image: 'outline' traces the silhouette (best), 'lines' follows a line drawing")
    ap.add_argument("--detail", type=float, default=0.012,
                    help="simplify tolerance (0..1). Bigger = fewer corners = easier to run")
    ap.add_argument("--invert", action="store_true", help="image: swap shape and background")
    ap.add_argument("--threshold", type=int, help="image: fixed 0-255 threshold instead of auto")
    ap.add_argument("--font", help="text: path to a .ttf font")
    a = ap.parse_args()

    if a.cmd == "list-presets":
        print(", ".join(PRESETS)); return
    if not a.arg:
        ap.error("missing argument")
    if a.cmd == "image":
        pts, closed, jumps = from_image(a.arg, a.mode, a.detail, a.invert, a.threshold)
        name = a.arg.rsplit("/", 1)[-1]
    elif a.cmd == "preset":
        if a.arg not in PRESETS:
            sys.exit(f"unknown preset; choose from: {', '.join(PRESETS)}")
        fn, closed = PRESETS[a.arg]
        pts, jumps, name = fn(), 0, a.arg
    elif a.cmd == "text":
        pts, closed, jumps = from_text(a.arg, a.font)
        name = a.arg
    else:  # points
        with open(a.arg) as f:
            d = json.load(f)
        raw = d["points"] if isinstance(d, dict) else d
        closed = d.get("closed", False) if isinstance(d, dict) else False
        name = d.get("name", "custom") if isinstance(d, dict) else "custom"
        if raw and isinstance(raw[0][0], list):      # list of strokes
            pts, jumps = join_strokes(raw)
        else:
            pts, jumps = np.array(raw, float), 0
    save(pts, a.out, name, closed, jumps)


if __name__ == "__main__":
    main()
