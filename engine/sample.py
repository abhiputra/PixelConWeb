"""
engine/sample.py
----------------
Draws the SAMPLE picture, so the app has something to show without a file.

Chosen to be hard on every stage: a smooth sky (dither), thin ink outlines
(lines, sample), a small red scarf in a big blue scene (palette) and tiny
lights in the eyes (clean).
"""

import numpy as np
from PIL import Image, ImageDraw

INK = (24, 18, 38)


def draw_sample(width: int = 960, height: int = 720) -> Image.Image:
    # Draw at double size and shrink: that gives real anti-aliasing to deal with.
    w, h = width * 2, height * 2
    t = np.linspace(0, 1, h)[:, None, None]
    top, middle, bottom = (np.array(c, float) for c in ((52, 58, 122), (226, 128, 152), (255, 214, 160)))
    sky = np.where(t < 0.6, top + (middle - top) * t / 0.6, middle + (bottom - middle) * (t - 0.6) / 0.4)
    image = Image.fromarray(np.broadcast_to(sky, (h, w, 3)).astype(np.uint8).copy())
    d = ImageDraw.Draw(image)

    def oval(x, y, rx, ry, fill, line=0):
        d.ellipse([x - rx, y - ry, x + rx, y + ry], fill=fill, outline=INK if line else None, width=line)

    oval(1460, 420, 190, 190, (255, 244, 214))
    rng = np.random.default_rng(4)
    x = 0
    while x < w:                                    # city
        bw, bh = int(rng.integers(90, 200)), int(rng.integers(220, 560))
        d.rectangle([x, h - bh, x + bw, h], fill=(58, 52, 104))
        for wy in range(h - bh + 30, h - 30, 56):
            for wx in range(x + 20, x + bw - 24, 44):
                if rng.random() < 0.45:
                    d.rectangle([wx, wy, wx + 18, wy + 26], fill=(255, 206, 120))
        x += bw + int(rng.integers(0, 24))

    # character
    skin, hair, coat = (250, 214, 196), (44, 40, 78), (238, 236, 244)
    d.polygon([(420, h), (470, 1130), (640, 1010), (900, 1010), (1070, 1130), (1120, h)],
              fill=coat, outline=INK, width=9)
    d.line([(770, 1090), (770, h)], fill=INK, width=6)
    oval(770, 640, 330, 340, hair, 9)
    d.polygon([(450, 640), (400, 1040), (560, 980)], fill=hair, outline=INK, width=9)
    d.polygon([(1090, 640), (1140, 1040), (980, 980)], fill=hair, outline=INK, width=9)
    oval(770, 720, 235, 250, skin, 7)
    d.polygon([(520, 700), (560, 430), (980, 430), (1020, 700), (940, 590), (880, 690),
               (800, 580), (720, 690), (640, 590)], fill=hair)
    for ex in (670, 870):                           # eyes
        oval(ex, 770, 42, 56, (252, 252, 255), 6)
        oval(ex, 778, 30, 44, (62, 132, 214))
        oval(ex, 784, 14, 24, INK)
        oval(ex - 11, 756, 10, 12, (255, 255, 255))
        d.arc([ex - 52, 700, ex + 52, 800], 200, 340, fill=INK, width=9)
    d.arc([735, 850, 805, 900], 20, 160, fill=(150, 60, 70), width=6)
    d.rounded_rectangle([560, 965, 980, 1075], 50, fill=(206, 44, 58), outline=INK, width=8)
    d.polygon([(860, 1060), (960, 1060), (990, 1320), (890, 1330)], fill=(206, 44, 58), outline=INK, width=8)
    return image.resize((width, height), Image.Resampling.LANCZOS)
