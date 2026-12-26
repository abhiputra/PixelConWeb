"""
engine/stages.py
----------------
PixelForge v1.5, cut into the smallest steps that can stand alone.

No image math lives here. Every stage is a thin wrapper around ONE function of
core/, the engine of the desktop app, which is copied into this project
unchanged. Running all stages gives the same picture as core.pipeline's
run_pipeline(), pixel for pixel; tests/test_parity.py checks that.

A stage takes the work so far plus the settings and returns NEW work. It never
modifies its input, and doesn't know what runs before or after it.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
from PIL import Image

from core import cells, dither as dithering, fx, palette as palettes
from core.pixelate import get_pixel_resolution
from core.shader_engine import compile_shader
from core.vn_dialog import render_vn_dialog
from engine.settings import Settings

MAX_SIDE = 2048         # same as the desktop app
MAX_GRID = 540          # more blocks than this is no longer pixel art, and slow


class Skipped(Exception):
    """A stage that can't run. The picture passes through, the message is shown."""


@dataclass(frozen=True)
class Work:
    """
    What travels through the pipeline.

    `pixels` keeps the real block colors, also after `index` says which palette
    color each block gets: dithering has to know the color BEFORE snapping.
    `image` is the finished picture, once effects start to paint on it.
    """
    pixels: np.ndarray                  # (H, W, 3) uint8
    palette: list | None = None         # [(r, g, b), ...]
    index: np.ndarray | None = None     # (H, W) numbers into palette
    image: np.ndarray | None = None     # (H, W, 3) uint8

    def picture(self) -> np.ndarray:
        if self.image is not None:
            return self.image
        if self.index is not None:
            return np.array(self.palette, dtype=np.uint8)[self.index]
        return self.pixels


# ─── First half: one pixel per block ─────────────────────────────────────────

def fit(work: Work, s: Settings) -> Work:
    image = Image.fromarray(work.pixels)
    if max(image.size) <= MAX_SIDE:
        return work
    image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    return Work(np.asarray(image))


def lines(work: Work, s: Settings) -> Work:
    return Work(cells.thicken_lines(work.pixels, s.line_weight))


def sample(work: Work, s: Settings) -> Work:
    height, width = work.pixels.shape[:2]
    grid = get_pixel_resolution((width, height), s.pixel_size)
    if max(grid) > MAX_GRID:
        needed = -(-max(width, height) // MAX_GRID)
        raise ValueError(f"{grid[0]}×{grid[1]} blok terlalu detail. Pakai Block Size {needed} atau lebih.")
    return Work(cells.sample_cells(work.pixels, grid, s.sampling))


def adjust(work: Work, s: Settings) -> Work:
    return Work(fx.adjust(work.pixels, s.brightness, s.contrast, s.saturation))


def choose_palette(work: Work, s: Settings) -> Work:
    if s.palette == "custom":
        colors = s.custom_palette
    elif s.palette == "auto":
        _, colors = palettes.quantize_palette(Image.fromarray(work.pixels), s.colors, s.method)
    else:
        colors = palettes.PRESET_PALETTES[s.palette]
    # Snapped to the nearest color, only to have something to look at. `pixels`
    # stays untouched: snapping that too would leave nothing to dither.
    index = dithering.quantize_grid(work.pixels, colors, "none", tone=_tone(s))
    return replace(work, palette=colors, index=index)


def dither(work: Work, s: Settings) -> Work:
    index = dithering.quantize_grid(work.pixels, work.palette, s.dither, s.strength, tone=_tone(s))
    return replace(work, index=index)


def clean(work: Work, s: Settings) -> Work:
    # Cleaning is the last part of quantize_grid(), so this runs the dithering
    # again with it switched on. That costs a few milliseconds.
    index = dithering.quantize_grid(
        work.pixels, work.palette, s.dither, s.strength, tone=_tone(s), clean=True
    )
    return replace(work, index=index)


def _tone(s: Settings) -> bool:
    return s.palette in palettes.TONE_PALETTES


def palette_cycle(work: Work, s: Settings) -> Work:
    return replace(work, image=fx.palette_cycle(work.picture(), work.palette, s.palette_cycle_shift))


def dither_fade(work: Work, s: Settings) -> Work:
    return replace(work, image=fx.dither_fade(work.picture(), s.dither_fade_amount))


# ─── Second half: the enlarged picture ───────────────────────────────────────

def enlarge(work: Work, s: Settings) -> Work:
    return replace(work, image=work.picture().repeat(s.pixel_size, axis=0).repeat(s.pixel_size, axis=1))


def vhs(work: Work, s: Settings) -> Work:
    return replace(work, image=fx.vhs_tape(work.image, s.vhs_intensity))


def scanlines(work: Work, s: Settings) -> Work:
    return replace(work, image=fx.crt_scanlines(work.image, s.scanlines_intensity, s.scanlines_spacing))


def bloom(work: Work, s: Settings) -> Work:
    return replace(work, image=fx.bloom(work.image, s.bloom_radius, s.bloom_intensity))


def glitch(work: Work, s: Settings) -> Work:
    return replace(work, image=fx.rgb_glitch(work.image, s.glitch_h_offset, s.glitch_intensity))


def chroma(work: Work, s: Settings) -> Work:
    return replace(work, image=fx.chromatic_aberration(work.image, s.chroma_ab_offset))


def ghost(work: Work, s: Settings) -> Work:
    return replace(work, image=fx.ghost_trail(work.image, s.ghost_offset_x, s.ghost_offset_y, s.ghost_alpha))


def vignette(work: Work, s: Settings) -> Work:
    return replace(work, image=fx.vignette(work.image, s.vignette_intensity))


def grain(work: Work, s: Settings) -> Work:
    return replace(work, image=fx.film_grain(work.image, s.noise_intensity))


def grade(work: Work, s: Settings) -> Work:
    image = fx.color_grade(Image.fromarray(work.image), s.grade_saturation, s.grade_contrast)
    return replace(work, image=np.asarray(image))


def shader(work: Work, s: Settings) -> Work:
    try:
        compiled = compile_shader(s.shader_source)
        image = compiled.run(Image.fromarray(work.image), s.shader_params)
    except Exception as error:      # someone else's code: anything can happen
        raise Skipped(f"Shader dilewati: {error}") from error
    return replace(work, image=np.asarray(image))


def dialog(work: Work, s: Settings) -> Work:
    return replace(work, image=np.asarray(render_vn_dialog(Image.fromarray(work.image), s.vn)))
