"""
core/vn_dialog.py
-----------------
Visual Novel dialog box system — composited onto the image as a rendering layer.

This is NOT a UI component: it's a pure image processing function that
takes a PIL Image + config dict and returns a new PIL Image with the
dialog box drawn on top. The UI side (VNDialogEditor) calls this for preview
and export.

Think of it like the subtitle renderer in a media player — it operates
at the image level, not the widget level, so the output is what gets exported.

Sizes are NOT image pixels. They are pixels on an imaginary 640x360 "game
screen", which is then stretched over the picture (see dialog_scale). So font
size 14 looks the same on a 640 px picture as on an 8K upscale.

Config dict keys:
    text (str):            Dialog text content
    name (str):            Character name (empty = no name box)
    position (str):        "top" | "middle" | "bottom"
    opacity (float):       Box background opacity (0–1)
    border_style (str):    "double" | "pixel" | "rounded" | "none"
    font_style (str):      "pixel" (blocky, like an old console) | "smooth"
    border_color (tuple):  (R, G, B)
    text_color (tuple):    (R, G, B)
    name_color (tuple):    (R, G, B)
    box_color (tuple):     (R, G, B) — box fill color
    font_size (int):       Approximate font size (8–28), on the 640x360 screen
    margin (int):          Outer margin, on the 640x360 screen
    padding (int):         Inner text padding, on the 640x360 screen
    portrait_img (Image | None): Character portrait image
    arrow (bool):          Small "next" triangle in the corner (blinks in ANIMATE)
    typewriter (bool):     ANIMATE only: text appears letter by letter
    typing_speed (int):    Letters per second
"""

import math

from PIL import Image, ImageDraw, ImageFont
import os

# Default VN config
DEFAULT_VN_CONFIG = {
    "text": "...",
    "name": "",
    "position": "bottom",
    "opacity": 1.0,
    "border_style": "double",
    "font_style": "pixel",
    "border_color": (255, 255, 255),
    "text_color": (255, 255, 255),
    "name_color": (255, 255, 255),
    "box_color": (0, 0, 0),
    "font_size": 14,
    "margin": 16,
    "padding": 14,
    "portrait_img": None,
    "arrow": False,
    "typewriter": False,
    "typing_speed": 20,
}

SCREEN = (640, 360)       # the imaginary screen all dialog sizes are measured on

MAX_TYPING_SECONDS = 15   # longer texts are typed faster, to keep files small
HOLD_SECONDS = 2          # at least this long to read the finished text
BLINK_SECONDS = 0.8


def dialog_scale(size: tuple[int, int]) -> float:
    """
    Image pixels per dialog pixel, for a picture of `size`.

    The smaller of the two ratios, like fitting a window on a screen: a tall
    picture is limited by its width, a panorama by its height. With the width
    alone, the box would cover most of a panorama.
    """
    return min(size[0] / SCREEN[0], size[1] / SCREEN[1])


def _get_font(size: int):
    """Try to load a font, fall back to default."""
    try:
        # Try to find a bundled or system monospace font
        for path in [
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
            "C:/Windows/Fonts/cour.ttf",
            "/System/Library/Fonts/Courier New.ttf",
        ]:
            if os.path.exists(path):
                return ImageFont.truetype(path, size)
    except Exception:
        pass
    return ImageFont.load_default()


class _PixelFont:
    """
    Blocky text: letters are drawn small, in pure black and white, and then
    enlarged. The same idea as the pixelate step of the pipeline.

    MS Gothic is first choice because it contains hand-drawn pixel letters for
    small sizes. From size 20 on those run out and strokes would become thin
    lines, so the half size is drawn with blocks twice as big.
    """
    PATHS = [
        "C:/Windows/Fonts/msgothic.ttc",
        "C:/Windows/Fonts/lucon.ttf",
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "assets", "fonts", "JetBrainsMono-Regular.ttf"),
    ]

    def __init__(self, size: int, scale: float):
        block = 2 if size >= 20 else 1
        self._zoom = block * scale      # image pixels per letter pixel
        for path in self.PATHS:
            try:
                self._font = ImageFont.truetype(path, size // block)
                break
            except OSError:
                pass
        else:
            self._font = _get_font(size // block)

    def getlength(self, text: str) -> float:
        return self._font.getlength(text, mode="1") * self._zoom

    def draw(self, image: Image.Image, xy: tuple[int, int], text: str, fill: tuple):
        left, _, right, bottom = self._font.getbbox(text, mode="1")
        if right <= left or bottom <= 0:
            return
        # One empty row and column, so rounding down below cuts nothing off
        w, h = math.ceil(right - left) + 1, math.ceil(bottom) + 1
        small = Image.new("1", (w, h))
        ImageDraw.Draw(small).text((-left, 0), text, font=self._font, fill=1)

        # Whole blocks first, then averaged down to the exact size: that keeps
        # all strokes equally thick when the zoom isn't a whole number. `box`
        # keeps the zoom exact, or letters would shift while text is typed.
        zoom, blocks = self._zoom, math.ceil(self._zoom)
        size = max(1, int(w * zoom)), max(1, int(h * zoom))
        mask = small.convert("L").resize((w * blocks, h * blocks), Image.Resampling.NEAREST)
        mask = mask.resize(size, Image.Resampling.BOX, box=(
            0, 0, min(w * blocks, size[0] * blocks / zoom), min(h * blocks, size[1] * blocks / zoom)
        ))
        image.paste(fill, (xy[0] + round(left * zoom), xy[1]), mask)


def _draw_text(image: Image.Image, xy: tuple[int, int], text: str, font, fill: tuple):
    if isinstance(font, _PixelFont):
        font.draw(image, xy, text, fill)
    else:
        ImageDraw.Draw(image).text(xy, text, font=font, fill=fill)


def _draw_double_frame(draw: ImageDraw.Draw, box: tuple, line: int, border: tuple, fill: tuple):
    """
    A filled box with two lines around it: border, gap, border, fill. The outer
    corners are left out, one line width big, which reads as "rounded" in pixel art.
    """
    x0, y0, x1, y1 = box
    draw.rectangle([x0 + line, y0, x1 - line, y1], fill=border)
    draw.rectangle([x0, y0 + line, x1, y1 - line], fill=border)
    for i, color in enumerate((fill, border, fill), 1):
        d = i * line
        draw.rectangle([x0 + d, y0 + d, x1 - d, y1 - d], fill=color)


def _first_letters(line: str, count: int) -> tuple[str, int]:
    """(start of the line with `count` letters, how many are left for the next line)"""
    for end, char in enumerate(line):
        if not char.isspace():
            if count == 0:
                return line[:end], 0
            count -= 1
    return line, count


def _wrap_text(text: str, font, max_width: float) -> list[str]:
    """Wrap text to fit within max_width pixels."""
    words = text.split()
    lines = []
    current_line = []

    for word in words:
        test_line = " ".join(current_line + [word])
        if font.getlength(test_line) <= max_width or not current_line:
            current_line.append(word)
        else:
            lines.append(" ".join(current_line))
            current_line = [word]

    if current_line:
        lines.append(" ".join(current_line))

    return lines


def render_vn_dialog(image: Image.Image, config: dict) -> Image.Image:
    """
    Render a VN-style dialog box onto the image.
    Returns a new PIL Image (does not modify in place).
    """
    overlay = render_vn_overlay(image.size, config)
    return Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")


def _letters(text: str) -> int:
    """Letters to type. Spaces are free, so line breaks don't change the count."""
    return len("".join(text.split()))


def animate_vn(config: dict, fps: float, loop_frames: int):
    """
    The dialog box over time, for pixelmotion.Animation.

    Returns (repeats, overlay). Typing usually takes longer than one motion
    loop, so the motion plays `repeats` whole times per dialog: both start
    over at the same moment and the result still loops without a jump.
    """
    cfg = {**DEFAULT_VN_CONFIG, **config}
    letters = _letters(cfg["text"])
    typing = 0
    repeats = 1
    if cfg["typewriter"] and letters:
        seconds = min(letters / cfg["typing_speed"], MAX_TYPING_SECONDS)
        typing = math.ceil(seconds * fps)
        repeats = math.ceil((typing + HOLD_SECONDS * fps) / loop_frames)
    hold = loop_frames * repeats - typing
    blinks = max(1, round(hold / fps / BLINK_SECONDS))

    def state(i: int) -> tuple[int, bool]:
        """(letters shown, arrow shown) in frame i."""
        if i < typing:
            return i * letters // typing, False
        return letters, cfg["arrow"] and (i - typing) * blinks / hold % 1 < 0.5

    def overlay(size: tuple[int, int]):
        last = None

        def draw(i: int) -> Image.Image:
            nonlocal last
            now = state(i % (loop_frames * repeats))
            if last is None or last[0] != now:
                shown, arrow = now
                last = now, render_vn_overlay(size, {**cfg, "arrow": arrow}, shown)
            return last[1]   # same object as long as nothing changes

        return draw

    return repeats, overlay


def render_vn_overlay(
    size: tuple[int, int], config: dict, letters: "int | None" = None
) -> Image.Image:
    """
    Just the dialog box, on a transparent RGBA image of `size`.

    Everything in the box (text, margins, borders) grows with the picture, so
    the layout is the same at every resolution, with text drawn sharp instead
    of resized. `letters` shows only the first so many letters; the box keeps
    the size of the full text.
    """
    cfg = {**DEFAULT_VN_CONFIG, **config}
    w, h = size
    scale = dialog_scale(size)

    def px(value) -> int:
        return max(1, round(value * scale)) if value else 0

    # A double frame is 3 lines of 2 thick, so everything inside moves in by that
    frame = 6 if cfg["border_style"] == "double" else 0
    margin = px(cfg["margin"])
    padding = px(cfg["padding"] + frame)
    box_color = tuple(cfg["box_color"])
    border_color = tuple(cfg["border_color"])
    text_color = tuple(cfg["text_color"])
    name_color = tuple(cfg["name_color"])
    opacity = int(cfg["opacity"] * 255)
    font_size = cfg["font_size"]
    border_style = cfg["border_style"]

    # A pixel font keeps the same letters at every scale, only its blocks grow.
    # The name has the same size there, so all blocks in the box are equal.
    pixel_font = cfg["font_style"] == "pixel"
    font = _PixelFont(font_size, scale) if pixel_font else _get_font(px(font_size))
    name_font = font if pixel_font else _get_font(px(max(font_size - 2, 8)))

    # ── Portrait handling ────────────────────────────────────────────────
    portrait = cfg.get("portrait_img")
    portrait_w = 0
    if portrait is not None:
        portrait_h_target = px(90)
        portrait_ratio = portrait.width / portrait.height
        portrait_w = int(portrait_h_target * portrait_ratio)

    # ── Calculate box dimensions ─────────────────────────────────────────
    box_x = margin
    box_y_bottom = h - margin
    box_w = w - margin * 2
    text_area_w = box_w - padding * 2 - portrait_w - (px(8) if portrait_w else 0)

    # Measured at scale 1, so the line breaks are the same at every scale
    base_font = _PixelFont(font_size, 1) if pixel_font else _get_font(font_size)
    base_area_w = w / scale - (cfg["margin"] + cfg["padding"] + frame) * 2
    if portrait is not None:
        base_area_w -= 90 * portrait_ratio + 8
    wrapped_lines = _wrap_text(cfg["text"], base_font, base_area_w)

    # Glyph widths are rounded to whole pixels, so text doesn't grow exactly
    # with `scale`. Use a slightly smaller font if a line would stick out.
    def widest(f) -> float:
        return max((f.getlength(line) for line in wrapped_lines), default=0)

    if scale != 1 and not pixel_font:
        limit = max(text_area_w, widest(base_font) * scale)   # a too long word stays too long
        size_px = px(font_size)
        while size_px > 1 and widest(font) > limit:
            size_px -= 1
            font = _get_font(size_px)
    line_h = px(font_size + 4)
    text_block_h = len(wrapped_lines) * line_h

    # The name box sits on top of the main box, so it takes no room inside it
    name_pad = 4 + frame
    name_h = px(font_size + name_pad * 2) if cfg["name"] else 0
    box_h = text_block_h + padding * 2
    box_h = max(box_h, px(60))

    # Position
    pos = cfg["position"]
    if pos == "bottom":
        box_y = h - margin - box_h
    elif pos == "top":
        box_y = margin + name_h
    else:  # middle
        box_y = (h - box_h) // 2

    # ── Draw dialog box onto overlay ─────────────────────────────────────
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Box fill
    if border_style != "double":
        draw.rectangle(
            [box_x, box_y, box_x + box_w, box_y + box_h],
            fill=(*box_color, opacity),
        )

    # Border
    if border_style == "double":
        _draw_double_frame(
            draw, (box_x, box_y, box_x + box_w, box_y + box_h), px(2),
            (*border_color, 255), (*box_color, opacity),
        )

    elif border_style == "pixel":
        # Hard pixel border (2px), inner half fainter
        border_w = px(2)
        for thickness in range(border_w):
            draw.rectangle(
                [box_x + thickness, box_y + thickness,
                 box_x + box_w - thickness, box_y + box_h - thickness],
                outline=(*border_color, 200 - thickness * 2 // border_w * 60),
            )
        # Pixel corner decorations (4 corners)
        corner_size = px(4)
        for cx, cy in [
            (box_x, box_y), (box_x + box_w - corner_size, box_y),
            (box_x, box_y + box_h - corner_size),
            (box_x + box_w - corner_size, box_y + box_h - corner_size),
        ]:
            draw.rectangle([cx, cy, cx + corner_size, cy + corner_size],
                           fill=(*border_color, 255))

    elif border_style == "rounded":
        draw.rounded_rectangle(
            [box_x, box_y, box_x + box_w, box_y + box_h],
            radius=px(6), outline=(*border_color, 200), width=px(2),
        )

    # Name box (above main box)
    if cfg["name"]:
        name_w = round(name_font.getlength(cfg["name"])) + padding * 2
        name_box_h = name_h
        name_box_y = box_y - name_box_h + px(2)

        name_box = (box_x + px(8), name_box_y,
                    box_x + px(8) + name_w, name_box_y + name_box_h)
        name_fill = (*box_color, min(255, opacity + 20))
        if border_style == "double":
            _draw_double_frame(draw, name_box, px(2), (*border_color, 255), name_fill)
        else:
            draw.rectangle(name_box, fill=name_fill)
            if border_style != "none":
                draw.rectangle(name_box, outline=(*border_color, 180), width=px(1))
        _draw_text(
            overlay, (box_x + px(8) + padding, name_box_y + px(name_pad)),
            cfg["name"], name_font, (*name_color, 255)
        )

    # Portrait
    text_x_start = box_x + padding
    if portrait is not None:
        portrait_resized = portrait.resize(
            (portrait_w, portrait_h_target), Image.Resampling.NEAREST
        ).convert("RGBA")
        portrait_y = box_y + (box_h - portrait_h_target) // 2
        overlay.paste(portrait_resized, (box_x + padding, portrait_y), portrait_resized)
        text_x_start = box_x + padding + portrait_w + px(8)

    # Text, in the middle when the box is higher than the text needs
    text_y = box_y + (box_h - text_block_h) // 2
    for line in wrapped_lines:
        if letters is not None:
            line, letters = _first_letters(line, letters)
        _draw_text(overlay, (text_x_start, text_y), line, font, (*text_color, 255))
        text_y += line_h

    # "Next" triangle: rows of 7, 5, 3, 1 blocks, inside the bottom padding
    if cfg["arrow"]:
        block = px(2)
        left = box_x + box_w - padding - 7 * block
        top = box_y + box_h - px(4 + frame) - 4 * block
        for row in range(4):
            draw.rectangle(
                [left + row * block, top + row * block,
                 left + (7 - row) * block - 1, top + (row + 1) * block - 1],
                fill=(*text_color, 255),
            )

    return overlay
