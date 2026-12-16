"""Draw the app icon from the arm model, as the window's 3D view draws it.

    UV_PROJECT_ENVIRONMENT=.venv-build uv run --managed-python --group build python packaging/make_icon.py

Writes packaging/icon/icon.png (1024 px), icon.icns (macOS) and icon.ico (Windows).
"""

from __future__ import annotations

import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ur_robot_bridge import kinematics  # noqa: E402

OUT = ROOT / "packaging" / "icon"
SS = 4  # supersampling
SIZE = 1024
S = SIZE * SS

# The window's dark theme.
BG_TOP = (44, 44, 41)
BG_BOTTOM = (22, 22, 21)
LINE = (92, 92, 86)
ARM = (176, 176, 170)
ARM_EDGE = (120, 120, 114)
JOINT = (210, 210, 204)
TOOL = (236, 236, 234)
ACCENT = (124, 156, 240)

# The arm reaching into the middle of the box, tool pointing down, as in the window.
TCP = (0.0, 0.0, 0.194, 0.0, 0.0, 0.0)
GOAL = (0.0, -0.65, 0.30, math.pi, 0.0, 0.0)
SEED = (math.radians(-90), math.radians(-100), math.radians(-110), math.radians(-60), math.radians(90), 0.0)
Q = kinematics.inverse_near(GOAL, SEED, TCP, iterations=200)
BOX = ((-0.40, -0.90, 0.15), (0.40, -0.40, 0.65))
YAW = math.radians(-40)
PITCH = math.radians(22)


def camera(points):
    off = (math.cos(PITCH) * math.cos(YAW), math.cos(PITCH) * math.sin(YAW), math.sin(PITCH))
    f = tuple(-c for c in off)
    r = _unit(_cross(f, (0, 0, 1)))
    u = _cross(r, f)
    center = tuple((min(p[i] for p in points) + max(p[i] for p in points)) / 2 for i in range(3))
    eye = tuple(center[i] - f[i] * 4.0 for i in range(3))

    def raw(p):
        v = tuple(p[i] - eye[i] for i in range(3))
        z = _vdot(v, f)
        return _vdot(v, r) / z, -_vdot(v, u) / z, z

    xs, ys = zip(*[raw(p)[:2] for p in points])
    span = max(max(xs) - min(xs), max(ys) - min(ys))
    scale = S * 0.60 / span
    mx, my = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2

    def P(p):
        x, y, z = raw(p)
        return S / 2 + (x - mx) * scale - S * 0.01, S / 2 + (y - my) * scale + S * 0.03, z, scale / z

    return P


def rounded_mask(size, radius):
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    return mask


def draw() -> Image.Image:
    # Apple's grid: an 824 px rounded square inside 1024, with room for the shadow.
    inset = round(100 * SS)
    tile = S - 2 * inset
    radius = round(185 * SS)

    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        (inset, inset + 12 * SS, inset + tile, inset + tile + 12 * SS), radius=radius, fill=(0, 0, 0, 110)
    )
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(18 * SS)))

    bg = Image.new("RGBA", (tile, tile))
    g = ImageDraw.Draw(bg)
    for y in range(tile):
        t = y / tile
        g.line((0, y, tile, y), fill=tuple(round(BG_TOP[i] * (1 - t) + BG_BOTTOM[i] * t) for i in range(3)) + (255,))
    art = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    _scene(ImageDraw.Draw(art))
    bg.alpha_composite(art.crop((inset, inset, inset + tile, inset + tile)))
    img.paste(bg, (inset, inset), rounded_mask(tile, radius))
    return img.resize((SIZE, SIZE), Image.LANCZOS)


def _scene(d: ImageDraw.ImageDraw) -> None:
    arm = kinematics.chain(Q, TCP)
    lo, hi = BOX
    corners = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    P = camera(arm + corners + [(0, 0, 0)])

    # Floor grid under the arm and the box, fading out.
    for i in range(-5, 6):
        v = i * 0.15
        for a, b in (((v, -1.05, 0), (v, 0.25, 0)), ((-0.9, v - 0.4, 0), (0.9, v - 0.4, 0))):
            _line(d, P, a, b, LINE + (45,), 1.4)

    # The workspace box.
    edges = [(a, b) for a in corners for b in corners if a < b and sum(a[k] != b[k] for k in range(3)) == 1]
    for a, b in edges:
        _line(d, P, a, b, (150, 150, 144, 150), 2.4)

    # Base disc.
    base = [(0.09 * math.cos(t), 0.09 * math.sin(t), 0.0) for t in [k * math.pi / 24 for k in range(49)]]
    d.polygon([P(p)[:2] for p in base], fill=ARM_EDGE + (255,))

    # Arm links, far first, as thick rounded strokes with a darker edge.
    segs = [(arm[i - 1], arm[i], i) for i in range(1, len(arm))]
    segs.sort(key=lambda s: -P(_mid(s[0], s[1]))[2])
    for a, b, i in segs:
        tool = i == len(arm) - 1
        k = P(_mid(a, b))[3]
        w = (0.034 if tool else 0.095) * k
        if not tool:
            _capsule(d, P, a, b, w + 0.014 * k, ARM_EDGE)
        _capsule(d, P, a, b, w, TOOL if tool else ARM)
    for p in arm[1:-1]:
        k = P(p)[3]
        _disc(d, P(p), 0.050 * k, JOINT)

    # The tool point, in the window's tool colour.
    tip = P(arm[-1])
    _disc(d, tip, 0.046 * tip[3] + 6 * SS, ACCENT + (90,))
    _disc(d, tip, 0.032 * tip[3], ACCENT)


def _line(d, P, a, b, color, width):
    pa, pb = P(a), P(b)
    d.line((pa[0], pa[1], pb[0], pb[1]), fill=color, width=round(width * SS))


def _capsule(d, P, a, b, width, color):
    pa, pb = P(a), P(b)
    d.line((pa[0], pa[1], pb[0], pb[1]), fill=color, width=round(width))
    for p in (pa, pb):
        _disc(d, p, width / 2, color)


def _disc(d, p, r, color):
    d.ellipse((p[0] - r, p[1] - r, p[0] + r, p[1] + r), fill=color)


def _mid(a, b):
    return tuple((a[i] + b[i]) / 2 for i in range(3))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _vdot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _unit(v):
    n = math.sqrt(_vdot(v, v))
    return tuple(c / n for c in v)


def write_icns(png: Image.Image) -> None:
    if shutil.which("iconutil") is None:
        print("iconutil not found, skipping icon.icns")
        return
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "icon.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            png.resize((size, size), Image.LANCZOS).save(iconset / f"icon_{size}x{size}.png")
            png.resize((size * 2, size * 2), Image.LANCZOS).save(iconset / f"icon_{size}x{size}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(OUT / "icon.icns")], check=True)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    icon = draw()
    icon.save(OUT / "icon.png")
    write_icns(icon)
    icon.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
